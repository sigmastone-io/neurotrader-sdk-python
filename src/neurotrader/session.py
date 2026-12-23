# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The program's side of the engine's remote protocol, version 2, without a network.

A message comes in as text and a reply goes out as text. The two bindings in ``server`` only carry them. Every session
is one algorithm instance in one run, and the engine gives it its id.
"""

from __future__ import annotations

import json
import sys
import threading
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TypeAlias

from .algorithm import Algorithm
from .errors import Refusal
from .indicators import declaration
from .market import Ticker
from .rules import read_rules
from .step import Step
from .trading import Action, CancelOrder, CloseOrder, SubmitOrder

PROTOCOL_VERSION = 2

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
REFUSED = -32000
UNKNOWN_SESSION = -32001
UNSUPPORTED_VERSION = -32002

Factory: TypeAlias = Callable[[], Algorithm]
"""Makes one algorithm. A class whose arguments all have defaults is one."""


class _ProtocolError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class _Session:
    algorithm: Algorithm
    seq: int = 0
    # The engine has one call in flight for a session. Over HTTP a step that ran into the engine's time limit may still
    # be running when the next one arrives, and the two must not share the instance.
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass(frozen=True, slots=True)
class Answer:
    """``reply`` is ``None`` for a notification, which is never answered."""

    reply: str | None
    log: list[dict[str, str]]


class Program:
    """Every session of one program.

    A session stays until the engine ends it. The program does not expire one, because a live run on daily candles is
    silent for a day.
    """

    def __init__(self, factory: Factory) -> None:
        self._factory = factory
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()

    @property
    def sessions(self) -> int:
        """How many sessions are open."""
        return len(self._sessions)

    def make(self) -> Algorithm:
        algorithm = self._factory()
        if not isinstance(algorithm, Algorithm):
            raise TypeError(f"serve needs something that makes an Algorithm, and it made {algorithm!r}")
        return algorithm

    def answer(self, data: str | bytes, *, log_in_reply: bool) -> Answer:
        """Handles one message. Over HTTP the log has no other way to travel than in the reply."""
        log: list[dict[str, str]] = []
        try:
            message = _parse(data)
        except _ProtocolError as error:
            # Answered even without an id: what cannot be read cannot be known to be a notification.
            return Answer(_error(None, error.code, str(error), []), log)
        request_id = message.get("id")
        try:
            result = self._dispatch(message["method"], message.get("params") or {}, log)
            if log_in_reply and log:
                result = {**result, "log": log}
            body = {"jsonrpc": "2.0", "id": request_id, "result": result}
            # Written inside the try, because a state or a parameter may hold something that is not JSON.
            text = json.dumps(body, allow_nan=False, separators=(",", ":"))
        except _ProtocolError as error:
            text = _error(request_id, error.code, str(error), log if log_in_reply else [])
        except Refusal as refusal:
            text = _error(request_id, REFUSED, str(refusal), log if log_in_reply else [])
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            reason = f"{type(error).__name__}: {error}"
            text = _error(request_id, INTERNAL_ERROR, reason, log if log_in_reply else [])
        return Answer(None if request_id is None else text, log)

    def _dispatch(self, method: str, params: Mapping[str, Any], log: list[dict[str, str]]) -> dict[str, Any]:
        key = params.get("session")
        if not isinstance(key, str):
            raise _ProtocolError(INVALID_PARAMS, "session is missing")
        if method == "initialize":
            return self._initialize(key, params, log)
        if method == "terminate":
            with self._lock:
                self._sessions.pop(key, None)
            return {}
        handler = _METHODS.get(method)
        if handler is None:
            raise _ProtocolError(METHOD_NOT_FOUND, f"no such method: {method}")
        session = self._sessions.get(key)
        if session is None:
            raise _ProtocolError(UNKNOWN_SESSION, "unknown session")
        with session.lock:
            try:
                return handler(session, params)
            finally:
                log.extend(session.algorithm._buffer.drain())

    def _initialize(self, key: str, params: Mapping[str, Any], log: list[dict[str, str]]) -> dict[str, Any]:
        offered = params.get("protocol")
        if not isinstance(offered, list) or PROTOCOL_VERSION not in offered:
            message = f"this program speaks protocol version {PROTOCOL_VERSION}, and was offered {offered}"
            raise _ProtocolError(UNSUPPORTED_VERSION, message)
        seed = params.get("seed")
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise _ProtocolError(INVALID_PARAMS, "seed must be an integer")
        algorithm = self.make()
        algorithm.seed(seed)
        result: dict[str, Any] = {
            "protocol": PROTOCOL_VERSION,
            "name": algorithm.display_name(),
            "description": algorithm.summary(),
        }
        document = declaration(algorithm.indicators())
        if document is not None:
            result["indicators"] = document
        with self._lock:
            if key in self._sessions:
                raise _ProtocolError(INVALID_PARAMS, "this session is already open")
            self._sessions[key] = _Session(algorithm)
        log.extend(algorithm._buffer.drain())
        return result


def _parse(data: str | bytes) -> dict[str, Any]:
    try:
        message = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise _ProtocolError(PARSE_ERROR, f"not JSON: {error}") from None
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        raise _ProtocolError(INVALID_REQUEST, "not a JSON-RPC request")
    if not isinstance(message.get("params"), (dict, type(None))):
        raise _ProtocolError(INVALID_REQUEST, "params must be an object")
    return message


def _error(request_id: Any, code: int, message: str, log: list[dict[str, str]]) -> str:
    error: dict[str, Any] = {"code": code, "message": message}
    if log:
        error["data"] = {"log": log}
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "error": error}, separators=(",", ":"))


def _tickers(params: Mapping[str, Any]) -> tuple[Ticker, ...]:
    wire = params.get("tickers")
    if not isinstance(wire, list):
        raise _ProtocolError(INVALID_PARAMS, "tickers must be a list")
    return tuple(Ticker.from_wire(ticker) for ticker in wire)


def _validate(session: _Session, params: Mapping[str, Any]) -> dict[str, Any]:
    session.algorithm.validate(session.algorithm._arrange(_tickers(params)))
    return {}


def _setup(session: _Session, params: Mapping[str, Any]) -> dict[str, Any]:
    rules = params.get("rules")
    if not isinstance(rules, dict):
        raise _ProtocolError(INVALID_PARAMS, "rules must be an object")
    session.algorithm._rules = read_rules(rules)
    session.algorithm.setup(session.algorithm._arrange(_tickers(params)))
    return {}


def _step(session: _Session, params: Mapping[str, Any]) -> dict[str, Any]:
    seq = params.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise _ProtocolError(INVALID_PARAMS, "seq must be an integer")
    if seq <= session.seq:
        raise _ProtocolError(INVALID_PARAMS, f"step {seq} was already answered")
    session.seq = seq
    return {"actions": [action.to_wire() for action in decide(session.algorithm, Step(params))]}


def decide(algorithm: Algorithm, step: Step) -> list[Action]:
    """Runs one step, and checks that what came back is a list of actions."""
    returned = algorithm.step(step)
    if returned is None:
        return []
    if isinstance(returned, (SubmitOrder, CancelOrder, CloseOrder)):
        raise TypeError("step() must return a list of actions; put this one in a list")
    actions = list(returned)
    for action in actions:
        if not isinstance(action, (SubmitOrder, CancelOrder, CloseOrder)):
            raise TypeError(f"step() must return actions such as buy(ticker, quantity), not {action!r}")
    return actions


def _parameters(session: _Session, _: Mapping[str, Any]) -> dict[str, Any]:
    return {"parameters": session.algorithm.parameters()}


def _store_state(session: _Session, _: Mapping[str, Any]) -> dict[str, Any]:
    return {"state": capture(session.algorithm)}


def _restore_state(session: _Session, params: Mapping[str, Any]) -> dict[str, Any]:
    restore(session.algorithm, params.get("state"))
    return {}


def capture(algorithm: Algorithm) -> dict[str, Any] | None:
    """What a pause keeps: the author's state, and the position of the generator if it was used."""
    state: dict[str, Any] = {}
    own = algorithm.store_state()
    if own is not None:
        state["state"] = own
    if algorithm._random is not None:
        version, internal, gauss = algorithm._random.getstate()
        state["random"] = [version, list(internal), gauss]
    return state or None


def restore(algorithm: Algorithm, state: Any) -> None:
    """Puts back what :func:`capture` returned."""
    if state is None:
        return
    if not isinstance(state, dict) or not state or not state.keys() <= {"state", "random"}:
        raise Refusal("the saved state was not written by this package")
    if "random" in state:
        try:
            version, internal, gauss = state["random"]
            algorithm.random.setstate((version, tuple(internal), gauss))
        except (TypeError, ValueError) as error:
            raise Refusal(f"the saved position of the random generator cannot be read: {error}") from None
    if "state" in state:
        algorithm.restore_state(state["state"])


_METHODS: dict[str, Callable[[_Session, Mapping[str, Any]], dict[str, Any]]] = {
    "validate": _validate,
    "setup": _setup,
    "step": _step,
    "parameters": _parameters,
    "store_state": _store_state,
    "restore_state": _restore_state,
}

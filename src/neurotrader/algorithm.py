# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The class an author writes."""

from __future__ import annotations

import inspect
import logging
import math
import uuid
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from random import Random
from typing import Annotated, Any, ClassVar, Literal, Self, get_args, get_origin, get_type_hints

from .errors import Refusal
from .indicators import Indicator, declaration
from .market import Ticker
from .rules import NO_RULES, InstrumentRules
from .slots import Slot, assign, check
from .step import Step
from .trading import Action

CATEGORIES = frozenset(
    {
        "ai",
        "stochastic",
        "technical_analysis",
        "event_driven",
        "fundamental",
        "volatility_based",
        "simple_baseline",
        "test",
    }
)


@dataclass(frozen=True, slots=True)
class Param:
    """What the engine's catalog says about one parameter, written into its annotation::

        def __init__(self, period: Annotated[int, nt.Param(2, 200, "Candles in the window")] = 20) -> None: ...

    ``minimum`` and ``maximum`` are the range of values that are sensible to try. The engine offers a parameter sweep
    over that range.
    """

    minimum: float | None = None
    maximum: float | None = None
    description: str | None = None
    title: str | None = None


class _LogBuffer(logging.Handler):
    """Keeps what an algorithm logs until the session sends it to the engine."""

    LIMIT = 10_000

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(logging.Formatter("%(message)s"))
        self._entries: deque[dict[str, str]] = deque()
        self._dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        if len(self._entries) >= self.LIMIT:
            self._dropped += 1
            return
        try:
            message = self.format(record)
        except Exception:
            self.handleError(record)
            return
        self._entries.append({"level": _level(record.levelno), "target": record.name, "message": message})

    def drain(self) -> list[dict[str, str]]:
        entries = list(self._entries)
        self._entries.clear()
        if self._dropped:
            message = f"{self._dropped} more lines were logged in one call and dropped"
            entries.append({"level": "warn", "target": "neurotrader", "message": message})
            self._dropped = 0
        return entries


def _level(number: int) -> str:
    if number >= logging.ERROR:
        return "error"
    if number >= logging.WARNING:
        return "warn"
    if number >= logging.INFO:
        return "info"
    if number >= logging.DEBUG:
        return "debug"
    return "trace"


class Algorithm:
    """One trading algorithm. Subclass it and write :meth:`step`; everything else has a default.

    The engine makes an instance for every run, and calls it from one thread at a time: :meth:`validate`, then
    :meth:`setup`, then :meth:`step` at every time boundary. Keep state on the instance and never in a global, because
    several runs may use the program at once.

    The parameters are the arguments of the constructor. They need no call to ``super().__init__()``.
    """

    id: ClassVar[str] = ""
    """A UUID that never changes, by which the engine knows the algorithm as a plugin. ``python -m uuid`` prints one.
    A program behind ``Remote`` does not need it."""

    name: ClassVar[str] = ""
    """What a user reads. The class name stands in for it where it is left out."""

    description: ClassVar[str] = ""
    """A sentence for the user. The first line of the class's docstring stands in for it."""

    categories: ClassVar[Iterable[str]] = ()
    """Any of ``CATEGORIES``, for the engine's catalog."""

    slots: ClassVar[Sequence[Slot]] = ()
    """The instruments the algorithm takes, where it takes certain ones. :meth:`validate` and :meth:`setup` then get one
    ticker for each slot, in this order, and tickers that do not fit are refused before either is called."""

    log: logging.Logger
    """Writes to the engine's log. It is an ordinary logger, ready before the constructor runs."""

    _arguments: dict[str, Any]
    _buffer: _LogBuffer
    _seed: int | None
    _random: Random | None
    _rules: Mapping[str, InstrumentRules] | None

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        # Done here and not in __init__, so that a subclass that forgets super().__init__() loses nothing.
        self = super().__new__(cls)
        try:
            bound = cls._signature().bind(*args, **kwargs)
        except TypeError as error:
            raise TypeError(f"{cls.__name__}: {error}") from None
        bound.apply_defaults()
        self._arguments = dict(bound.arguments)
        self._buffer = _LogBuffer()
        # Not taken from logging.getLogger, which would give every instance the same one.
        # Its level lets everything through, because the engine filters its own log. Without a level of its own it would
        # follow the root logger, which drops everything below a warning.
        self.log = logging.Logger(cls.__name__, level=1)
        self.log.parent = logging.getLogger("neurotrader")
        self.log.addHandler(self._buffer)
        self._seed = None
        self._random = None
        self._rules = None
        return self

    # What an author writes.

    def validate(self, tickers: Sequence[Ticker]) -> None:
        """Raise :class:`Refusal` if the algorithm cannot trade these tickers. Called before a run starts."""

    def indicators(self) -> Iterable[Indicator]:
        """The indicators the engine is to compute. Asked once for each instance, before :meth:`validate`."""
        return ()

    def setup(self, tickers: Sequence[Ticker]) -> None:
        """Called once before the first step, with the tickers in the order of :attr:`slots`, or in the engine's."""

    def step(self, step: Step) -> Iterable[Action] | None:
        """Decide. Return the orders to place and to cancel, in order, or nothing.

        What is returned is worked on after this candle, so no order can trade on the candle that led to it.
        """
        raise NotImplementedError(f"{type(self).__name__} has no step method")

    def parameters(self) -> Mapping[str, Any] | None:
        """What the record of the run says about the configuration: the constructor's arguments, unless overridden."""
        return dict(self._arguments) or None

    def store_state(self) -> Any:
        """What a paused run has to remember, as JSON values. ``None`` means nothing.

        The engine keeps open orders and indicators itself, and the package keeps the position of :attr:`random`.
        """
        return None

    def restore_state(self, state: Any) -> None:
        """Take back what :meth:`store_state` returned. Called after :meth:`setup` when a run resumes.

        Raise :class:`Refusal` for a state that cannot be read, so that the run does not go on half restored.
        """
        raise Refusal(f"{self.display_name()} stores no state and was given one to restore")

    # What an author uses.

    def rules(self, ticker: Ticker | str) -> InstrumentRules:
        """What the venue allows in an order of ``ticker``: the tick, the step and the smallest order.

        Available from :meth:`setup` on. Neurotrader holds every order to the same rules. An instrument whose venue
        published none has empty ones, and an operation that needs a missing rule raises :class:`RulesError`.
        """
        if self._rules is None:
            raise RuntimeError("self.rules is known from setup() on")
        return self._rules.get(ticker.id if isinstance(ticker, Ticker) else ticker, NO_RULES)

    @property
    def random(self) -> Random:
        """The generator for every random decision. The engine chooses its seed and records it, so that a run can be
        repeated. Available from :meth:`validate` on. A pause saves its position and a resume restores it."""
        if self._random is None:
            if self._seed is None:
                raise RuntimeError("self.random has no seed yet: use it from validate() on, or call seed() in a test")
            self._random = Random(self._seed)
        return self._random

    def seed(self, seed: int) -> None:
        """Set the seed of :attr:`random`. The engine does this; call it yourself only in a test."""
        self._seed = seed
        self._random = None

    # What describes the algorithm to the engine.

    def _arrange(self, tickers: Sequence[Ticker]) -> Sequence[Ticker]:
        """The tickers as the author's methods get them."""
        if not self.slots:
            return tickers
        check(type(self).__name__, self.slots)
        return assign(self.display_name(), self.slots, tickers)

    @classmethod
    def display_name(cls) -> str:
        return cls.name or cls.__name__

    @classmethod
    def summary(cls) -> str:
        if cls.description:
            return cls.description
        # Read from the class itself, since an undocumented subclass would otherwise inherit the text above.
        text = inspect.cleandoc(cls.__dict__.get("__doc__") or "")
        return text.partition("\n")[0]

    @classmethod
    def definition(cls) -> dict[str, Any]:
        """The entry of the engine's catalog. Raises an error that says what is missing or wrong."""
        try:
            identity = str(uuid.UUID(cls.id))
        except ValueError:
            raise ValueError(f"{cls.__name__}.id must be a UUID, not {cls.id!r}; python -m uuid prints one") from None
        if isinstance(cls.categories, str):
            raise TypeError(f"{cls.__name__}.categories must be a list, not the string {cls.categories!r}")
        unknown = sorted(set(cls.categories) - CATEGORIES)
        if unknown:
            raise ValueError(f"{cls.__name__}.categories holds {unknown}; there are: {sorted(CATEGORIES)}")
        check(cls.__name__, cls.slots)
        return {
            "id": identity,
            "name": cls.display_name(),
            "description": cls.summary(),
            "category": sorted(set(cls.categories)),
            "parameter_schema": cls.parameter_schema(),
            "indicators": cls._default_declaration(),
            "slots": [slot.to_wire() for slot in cls.slots] or None,
        }

    @classmethod
    def parameter_schema(cls) -> dict[str, Any] | None:
        """The constructor's arguments as a JSON Schema, or ``None`` if it takes none."""
        arguments = cls._signature().parameters
        if not arguments:
            return None
        hints = get_type_hints(cls.__init__, include_extras=True)
        properties: dict[str, Any] = {}
        required: list[str] = []
        for name, argument in arguments.items():
            if argument.kind in (argument.VAR_POSITIONAL, argument.VAR_KEYWORD, argument.POSITIONAL_ONLY):
                raise TypeError(f"{cls.__name__}: the parameter {argument} has no name the engine could set it by")
            if name not in hints:
                raise TypeError(f"{cls.__name__}: the parameter {name} needs a type annotation")
            properties[name] = _property(f"{cls.__name__}: the parameter {name}", hints[name], argument.default)
            if argument.default is argument.empty:
                required.append(name)
        schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
        if required:
            schema["required"] = required
        return schema

    @classmethod
    def from_parameters(cls, parameters: Mapping[str, Any] | None) -> Self:
        """An instance made from a JSON object, as the engine makes one. A value that does not fit is refused."""
        given = dict(parameters or {})
        schema = cls.parameter_schema() or {"properties": {}}
        properties = schema["properties"]
        unknown = sorted(set(given) - set(properties))
        if unknown:
            raise Refusal(f"{cls.display_name()} has no parameter {', '.join(unknown)}")
        missing = [name for name in schema.get("required", ()) if name not in given]
        if missing:
            raise Refusal(f"{cls.display_name()} needs the parameter {', '.join(missing)}")
        values = {name: _accept(name, properties[name], value) for name, value in given.items()}
        return cls(**values)

    @classmethod
    def _signature(cls) -> inspect.Signature:
        if cls.__init__ is object.__init__:
            return inspect.Signature()
        signature = inspect.signature(cls.__init__)
        return signature.replace(parameters=list(signature.parameters.values())[1:])

    @classmethod
    def _default_declaration(cls) -> dict[str, Any] | None:
        if any(argument.default is argument.empty for argument in cls._signature().parameters.values()):
            return None
        return declaration(cls().indicators())


_JSON_TYPES: dict[type, str] = {bool: "boolean", int: "integer", float: "number", str: "string"}


def _property(where: str, hint: Any, default: Any) -> dict[str, Any]:
    param = Param()
    if get_origin(hint) is Annotated:
        hint, *notes = get_args(hint)
        param = next((note for note in notes if isinstance(note, Param)), param)
    entry: dict[str, Any]
    if get_origin(hint) is Literal:
        choices = list(get_args(hint))
        kinds = {type(choice) for choice in choices}
        if len(kinds) != 1 or (kind := _JSON_TYPES.get(kinds.pop())) is None:
            raise TypeError(f"{where} mixes the types of its choices: {choices}")
        entry = {"type": kind, "enum": choices}
    elif hint in _JSON_TYPES:
        entry = {"type": _JSON_TYPES[hint]}
    else:
        raise TypeError(f"{where} must be an int, float, bool, str or a Literal of those, not {hint}")
    for key, value in (("title", param.title), ("description", param.description)):
        if value is not None:
            entry[key] = value
    if param.minimum is not None or param.maximum is not None:
        if entry["type"] not in ("integer", "number") or "enum" in entry:
            raise TypeError(f"{where} has a range, which only a number can have")
        if param.minimum is not None:
            entry["minimum"] = param.minimum
        if param.maximum is not None:
            entry["maximum"] = param.maximum
    if default is not inspect.Parameter.empty:
        try:
            entry["default"] = _accept("the default", entry, default)
        except Refusal as refusal:
            raise ValueError(f"{where}: {refusal}") from None
    return entry


def _accept(name: str, entry: Mapping[str, Any], value: Any) -> Any:
    """The value as the constructor gets it, or a refusal that names what the schema allows."""
    kind = entry["type"]
    number = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    fits = {
        "boolean": isinstance(value, bool),
        "string": isinstance(value, str),
        "number": number,
        # JSON has one kind of number, so 20.0 from a client is the integer 20.
        "integer": number and value == value // 1,
    }[kind]
    if not fits:
        raise Refusal(f"{name} must be of type {kind}, not {value!r}")
    if kind == "integer":
        value = int(value)
    elif kind == "number":
        value = float(value)
    if "enum" in entry and value not in entry["enum"]:
        raise Refusal(f"{name} must be one of {entry['enum']}, not {value!r}")
    if "minimum" in entry and value < entry["minimum"]:
        raise Refusal(f"{name} must be at least {entry['minimum']}, not {value}")
    if "maximum" in entry and value > entry["maximum"]:
        raise Refusal(f"{name} must be at most {entry['maximum']}, not {value}")
    return value

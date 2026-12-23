# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The engine's side of the protocol, as far as the tests need it."""

from __future__ import annotations

import decimal
import itertools
import json
from collections.abc import Iterator
from typing import Any

import pytest

from neurotrader import Ticker
from neurotrader.session import Factory, Program

BTC = "00000000-0000-0000-0000-00000000000b"
EUR = "00000000-0000-0000-0000-00000000000e"
BTCEUR: dict[str, Any] = {
    "id": "00000000-0000-0000-0000-0000000000be",
    "symbol": "BTCEUR",
    "base": BTC,
    "quote": EUR,
    "market": "binance",
}


@pytest.fixture(autouse=True)
def no_decimal_of_a_float() -> Iterator[None]:
    """Makes ``Decimal(x)`` of a float an error, and so an amount that was ever a float without its shortest form."""
    with decimal.localcontext() as context:
        context.traps[decimal.FloatOperation] = True
        yield


def candle(close: str) -> dict[str, Any]:
    return {
        "open_time": "2026-10-09T14:00:00Z",
        "close_time": "2026-10-09T14:59:59.999Z",
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": 1.0,
        "quote_asset_volume": 1.0,
        "number_of_trades": 1,
        "taker_buy_base_asset_volume": 1.0,
        "taker_buy_quote_asset_volume": 1.0,
    }


def step(seq: int, close: str | None = "100.00", **changes: Any) -> dict[str, Any]:
    return {
        "seq": seq,
        "candles": {} if close is None else {BTCEUR["id"]: candle(close)},
        "holdings": {EUR: {"free": "1000.00", "frozen": "0"}},
        "open_orders": [],
        "fills": [],
        "account": {
            "assets": "1000.00",
            "liabilities": "0",
            "equity": "1000.00",
            "margin_level": None,
            "margin_call": False,
            "liquidated": False,
            "borrowings": {},
            "terms": None,
            "settlement": None,
        },
        **changes,
    }


class Engine:
    """Calls a program as the engine does."""

    def __init__(self, factory: Factory) -> None:
        self.program = Program(factory)
        self._ids = itertools.count(1)

    def send(self, method: str, session: str = "s", **params: Any) -> dict[str, Any]:
        request = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": {"session": session, **params}}
        answer = self.program.answer(json.dumps(request), log_in_reply=True)
        assert answer.reply is not None
        reply: dict[str, Any] = json.loads(answer.reply)
        assert reply["id"] == request["id"]
        return reply

    def call(self, method: str, session: str = "s", **params: Any) -> Any:
        reply = self.send(method, session, **params)
        assert "error" not in reply, reply
        return reply["result"]

    def error(self, method: str, session: str = "s", **params: Any) -> dict[str, Any]:
        error: dict[str, Any] = self.send(method, session, **params)["error"]
        return error

    def open(self, session: str = "s", seed: int = 1, rules: Any = None) -> Any:
        result = self.call("initialize", session, protocol=[2], seed=seed, engine={"version": "test"})
        self.call("validate", session, tickers=[BTCEUR])
        self.call("setup", session, tickers=[BTCEUR], rules=rules or {})
        return result


@pytest.fixture
def ticker() -> Ticker:
    return Ticker.from_wire(BTCEUR)

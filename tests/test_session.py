# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import pytest
from conftest import BTC, BTCEUR, EUR, Engine, step

import neurotrader as nt


class Recorder(nt.Algorithm):
    """Keeps every step and returns what a test tells it to."""

    def __init__(self) -> None:
        self.steps: list[nt.Step] = []
        self.answer: Any = None

    def setup(self, tickers: Sequence[nt.Ticker]) -> None:
        self.ticker = tickers[0]

    def step(self, step: nt.Step) -> Any:
        self.steps.append(step)
        return self.answer


def recorded() -> tuple[Engine, Recorder]:
    algorithm = Recorder()
    engine = Engine(lambda: algorithm)
    engine.open()
    return engine, algorithm


def test_the_handshake_names_the_program_and_its_indicators() -> None:
    class Declares(nt.Algorithm):
        """One average."""

        name = "demo"

        def indicators(self) -> list[nt.Indicator]:
            return [nt.sma("a", 3)]

    assert Engine(Declares).open() == {
        "protocol": 2,
        "name": "demo",
        "description": "One average.",
        "indicators": {
            "version": 1,
            "indicators": [{"name": "a", "kind": "sma", "params": {"period": 3}, "source": "first"}],
        },
    }


def test_a_version_it_does_not_speak_is_refused_by_code() -> None:
    error = Engine(Recorder).error("initialize", protocol=[1, 3], seed=1)
    assert error["code"] == -32002


def test_a_step_shows_the_account_and_the_market() -> None:
    engine, algorithm = recorded()
    fill = {
        "order_id": "o",
        "parent_id": "p",
        "ticker": BTCEUR["id"],
        "side": "buy",
        "price": "1.0",
        "quantity": "2.0",
        "fee": "0.1",
        "fee_asset": EUR,
        "timestamp": "2026-10-09T14:00:00Z",
    }
    margin = {
        "assets": "10.0",
        "liabilities": "5.0",
        "equity": "5.0",
        "margin_level": 2.0,
        "margin_call": True,
        "liquidated": False,
        "borrowings": {EUR: {"borrowed": "4.0", "interest": "1.0"}},
        "terms": {
            "leverage_levels": [2.0, 3.0],
            "margin_call_level": 1.3,
            "normal_level": 1.5,
            "liquidation_level": 1.1,
        },
        "settlement": {"settled": "7.5", "unsettled": "2.5"},
    }
    assert engine.call("step", **step(1, "50.10", fills=[fill], account=margin)) == {"actions": []}
    seen = algorithm.steps[0]
    candle = seen.candle(algorithm.ticker)
    assert candle is not None
    assert (seen.number, str(candle.close), candle.close_f64, candle.number_of_trades) == (1, "50.10", 50.1, 1)
    assert candle.close_time.utcoffset() is not None
    assert seen.holding(EUR).free == 1000
    assert seen.holding(BTC) == nt.Holding()
    assert seen.fills[0].parent_id == "p"
    assert seen.account.borrowings[EUR].total == 5
    assert seen.account.terms is not None
    assert seen.account.terms.leverage_levels == (2.0, 3.0)
    assert seen.account.settlement == nt.Settlement(Decimal("7.5"), Decimal("2.5"))
    assert seen.open_orders == ()


def test_the_rules_arrive_with_setup() -> None:
    class Reads(Recorder):
        def validate(self, tickers: Sequence[nt.Ticker]) -> None:
            with pytest.raises(RuntimeError, match=r"from setup\(\) on"):
                self.rules(tickers[0])

        def setup(self, tickers: Sequence[nt.Ticker]) -> None:
            super().setup(tickers)
            self.sold = self.rules(self.ticker).floor_quantity(Decimal("0.00029"))

    algorithm = Reads()
    engine = Engine(lambda: algorithm)
    engine.open(rules={BTCEUR["id"]: {"quantity_step": "0.00001", "notional_applies_to_market": False}})
    assert str(algorithm.sold) == "0.00029"
    assert algorithm.rules(algorithm.ticker.id).price_tick is None
    assert algorithm.rules("another") == nt.InstrumentRules()

    engine = Engine(Recorder)
    engine.call("initialize", protocol=[2], seed=1)
    assert engine.error("setup", tickers=[BTCEUR])["code"] == -32602


def test_a_step_without_a_candle_and_with_fields_it_does_not_know() -> None:
    engine, algorithm = recorded()
    engine.call("step", **step(1, None, future="field"))
    assert algorithm.steps[0].candle(algorithm.ticker) is None


def test_an_indicator_that_warms_up_is_none_and_one_not_declared_is_an_error() -> None:
    engine, algorithm = recorded()
    engine.call("step", **step(1, indicators={"a": None, "bb.upper@BTCEUR": 1.5}))
    seen = algorithm.steps[0]
    assert seen.indicator("a") is None
    assert seen.indicator("bb.upper", algorithm.ticker) == 1.5
    with pytest.raises(nt.UnknownSeriesError, match=r"called 'b'; there are: a, bb\.upper@BTCEUR"):
        seen.indicator("b")


def test_actions_leave_in_the_order_they_were_returned() -> None:
    engine, algorithm = recorded()
    algorithm.answer = (action for action in [nt.cancel("o"), nt.buy(algorithm.ticker, 1)])
    actions = engine.call("step", **step(1))["actions"]
    assert [action["type"] for action in actions] == ["cancel_order", "submit_order"]


@pytest.mark.parametrize("answer", [nt.cancel("o"), ["buy"], 3])
def test_an_answer_that_is_no_list_of_actions_is_a_defect(answer: Any, capsys: pytest.CaptureFixture[str]) -> None:
    engine, algorithm = recorded()
    algorithm.answer = answer
    assert engine.error("step", **step(1))["code"] == -32603
    assert "Traceback" in capsys.readouterr().err


def test_a_refusal_carries_its_message_and_a_defect_its_type(capsys: pytest.CaptureFixture[str]) -> None:
    class Fails(nt.Algorithm):
        def validate(self, tickers: Sequence[nt.Ticker]) -> None:
            raise nt.Refusal("needs two pairs")

        def setup(self, tickers: Sequence[nt.Ticker]) -> None:
            self.log.warning("about to fail")
            raise KeyError("missing")

    engine = Engine(Fails)
    engine.call("initialize", protocol=[2], seed=1)
    refusal = engine.error("validate", tickers=[BTCEUR])
    assert (refusal["code"], refusal["message"]) == (-32000, "needs two pairs")
    assert capsys.readouterr().err == ""
    defect = engine.error("setup", tickers=[BTCEUR], rules={})
    assert (defect["code"], defect["message"]) == (-32603, "KeyError: 'missing'")
    assert defect["data"]["log"] == [{"level": "warn", "target": "Fails", "message": "about to fail"}]
    assert "Traceback" in capsys.readouterr().err


def test_a_step_is_answered_once_and_a_session_ends() -> None:
    engine, _ = recorded()
    engine.call("step", **step(1))
    assert engine.error("step", **step(1))["code"] == -32602
    engine.call("step", **step(3))
    notification = json.dumps({"jsonrpc": "2.0", "method": "terminate", "params": {"session": "s"}})
    assert engine.program.answer(notification, log_in_reply=True).reply is None
    assert engine.program.sessions == 0
    assert engine.error("step", **step(4))["code"] == -32001


def test_what_is_not_a_request_is_answered_by_code() -> None:
    engine = Engine(Recorder)
    for data, code in [("{", -32700), ("[]", -32600), ('{"method":"step","params":3}', -32600)]:
        reply = engine.program.answer(data, log_in_reply=True).reply
        assert reply is not None
        assert json.loads(reply)["error"]["code"] == code
    assert engine.error("dance")["code"] == -32601


class Roller(nt.Algorithm):
    """Logs one random number in each step and counts them."""

    def __init__(self) -> None:
        self.count = 0

    def step(self, step: nt.Step) -> None:
        self.count += 1
        self.log.info("%s", self.random.random())

    def store_state(self) -> Any:
        return {"count": self.count}

    def restore_state(self, state: Any) -> None:
        self.count = state["count"]


def rolls(engine: Engine, session: str, steps: range) -> list[str]:
    return [engine.call("step", session, **step(number))["log"][0]["message"] for number in steps]


def test_a_resumed_run_draws_the_numbers_it_would_have_drawn() -> None:
    engine = Engine(Roller)
    engine.open("whole", seed=2**64 - 1)
    whole = rolls(engine, "whole", range(1, 5))

    engine.open("paused", seed=2**64 - 1)
    before = rolls(engine, "paused", range(1, 3))
    state = engine.call("store_state", "paused")["state"]
    engine.open("resumed", seed=2**64 - 1)
    engine.call("restore_state", "resumed", state=state)
    assert before + rolls(engine, "resumed", range(1, 3)) == whole
    assert engine.call("store_state", "resumed")["state"]["state"] == {"count": 4}


def test_two_sessions_share_nothing() -> None:
    engine = Engine(Roller)
    engine.open("one", seed=1)
    engine.open("two", seed=2)
    assert rolls(engine, "one", range(1, 4)) != rolls(engine, "two", range(1, 4))
    assert engine.error("initialize", "one", protocol=[2], seed=1)["code"] == -32602


def test_a_state_the_program_did_not_write_is_refused() -> None:
    engine, _ = recorded()
    assert engine.call("store_state")["state"] is None
    for state in ({"somebody": "else"}, {"state": 1}, {"random": [3, [1], None]}, 7):
        assert engine.error("restore_state", state=state)["code"] == -32000


def test_a_state_that_is_not_json_is_a_defect(capsys: pytest.CaptureFixture[str]) -> None:
    class Bad(nt.Algorithm):
        def store_state(self) -> Any:
            return float("nan")

    engine = Engine(Bad)
    engine.open()
    assert engine.error("store_state")["code"] == -32603
    capsys.readouterr()


def test_a_flood_of_log_lines_is_cut_and_says_so() -> None:
    class Loud(nt.Algorithm):
        def step(self, step: nt.Step) -> None:
            for number in range(10_005):
                self.log.debug("%d", number)

    engine = Engine(Loud)
    engine.open()
    log = engine.call("step", **step(1))["log"]
    assert len(log) == 10_001
    assert log[-1]["message"].startswith("5 more lines")

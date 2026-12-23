# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

import neurotrader as nt
from neurotrader.testing import Run, candle, rules, ticker

BTCEUR = ticker("BTC", "EUR")
ETHEUR = ticker("ETH", "EUR")


class Watching(nt.Algorithm):
    """Keeps what it saw."""

    def indicators(self) -> list[nt.Indicator]:
        return [nt.sma("fast", 2), nt.bollinger("bands"), nt.rsi("strength", source="all")]

    def validate(self, tickers: object) -> None:
        assert isinstance(tickers, tuple)
        if not tickers:
            raise nt.Refusal("no ticker")

    def step(self, step: nt.Step) -> list[nt.Action]:
        self.seen = step
        return [nt.buy(BTCEUR, 1)] if step.candle(BTCEUR) else []


def test_a_step_is_what_the_test_says() -> None:
    algorithm = Watching()
    run = Run(algorithm, BTCEUR, ETHEUR)
    orders = run.step(
        {BTCEUR: "100.50", ETHEUR: candle(10, open=Decimal(9))},
        indicators={"fast": 5.0, "bands.upper": 7.0, "strength@ETHEUR": 50.0},
        holdings={BTCEUR.quote: 0.1, BTCEUR.base: nt.Holding(Decimal(1), Decimal(1))},
    )
    assert orders == [nt.buy(BTCEUR, 1)]
    seen = algorithm.seen
    assert (seen.indicator("fast"), seen.indicator("bands.upper"), seen.indicator("bands.lower")) == (5.0, 7.0, None)
    assert (seen.indicator("strength", ETHEUR), seen.indicator("strength", BTCEUR)) == (50.0, None)
    with pytest.raises(nt.UnknownSeriesError):
        seen.indicator("slow")
    assert seen.holding(BTCEUR.base).total == 2
    assert seen.account.equity == Decimal("201.1")
    other = seen.candle(ETHEUR)
    assert other is not None
    assert [other.low, other.high] == [9, 10]

    assert run.step(None) == []
    assert algorithm.seen.number == 2
    run.step(1.0)
    last = algorithm.seen.candle(BTCEUR)
    assert last is not None
    assert last.open_time == datetime(2026, 1, 1, 2, tzinfo=UTC)


def test_what_the_algorithm_does_not_declare_cannot_be_given() -> None:
    with pytest.raises(ValueError, match=r"no series slow; there are: fast, bands\.upper"):
        Run(Watching(), BTCEUR).step(1.0, indicators={"slow": 1.0})
    with pytest.raises(nt.Refusal, match="no ticker"):
        Run(Watching())


def test_the_same_symbols_are_the_same_assets() -> None:
    assert ticker("BTC", "EUR") == BTCEUR
    assert BTCEUR.quote == ETHEUR.quote != BTCEUR.base


def test_the_rules_are_those_of_the_ticker() -> None:
    algorithm = Watching()
    stock = rules(price_tick=0.01, price_tick_below=("1", "0.0001"), quantity_step=1, notional_applies_to_market=True)
    Run(algorithm, BTCEUR, ETHEUR, rules={ETHEUR: stock})
    assert algorithm.rules(BTCEUR).is_empty
    assert algorithm.rules(ETHEUR) == nt.InstrumentRules(
        price_tick=Decimal("0.01"),
        price_tick_below=nt.FinerTick(Decimal(1), Decimal("0.0001")),
        quantity_step=Decimal(1),
        notional_applies_to_market=True,
    )

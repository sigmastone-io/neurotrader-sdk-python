# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import neurotrader as nt
from neurotrader.testing import Run, candle, ticker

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
        return [nt.buy(BTCEUR, 1.0)] if step.candle(BTCEUR) else []


def test_a_step_is_what_the_test_says() -> None:
    algorithm = Watching()
    run = Run(algorithm, BTCEUR, ETHEUR)
    orders = run.step(
        {BTCEUR: 100.0, ETHEUR: candle(10.0, open=9.0)},
        indicators={"fast": 5.0, "bands.upper": 7.0, "strength@ETHEUR": 50.0},
        holdings={BTCEUR.quote: 1000.0, BTCEUR.base: nt.Holding(1.0, 1.0)},
    )
    assert orders == [nt.buy(BTCEUR, 1.0)]
    seen = algorithm.seen
    assert (seen.indicator("fast"), seen.indicator("bands.upper"), seen.indicator("bands.lower")) == (5.0, 7.0, None)
    assert (seen.indicator("strength", ETHEUR), seen.indicator("strength", BTCEUR)) == (50.0, None)
    with pytest.raises(nt.UnknownSeriesError):
        seen.indicator("slow")
    assert seen.holding(BTCEUR.base).total == 2.0
    assert seen.account.equity == 1200.0
    other = seen.candle(ETHEUR)
    assert other is not None
    assert (other.low, other.high) == (9.0, 10.0)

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

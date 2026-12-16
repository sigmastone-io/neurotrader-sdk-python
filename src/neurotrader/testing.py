# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Try an algorithm in a test, without Neurotrader.

A test says what the algorithm sees at each step, the values of its indicators included, and looks at the orders that
come back::

    import neurotrader.testing as nt_testing

    BTCEUR = nt_testing.ticker("BTC", "EUR")


    def test_it_buys_when_the_averages_cross():
        run = nt_testing.Run(Crossover(), BTCEUR)
        run.step(100.0, indicators={"fast": 1.0, "slow": 2.0}, holdings={BTCEUR.quote: 1000.0})
        orders = run.step(100.0, indicators={"fast": 3.0, "slow": 2.0}, holdings={BTCEUR.quote: 1000.0})
        assert len(orders) == 1

Nothing is executed. The account is what the test says it is, at every step.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_OID, uuid5

from .algorithm import Algorithm
from .indicators import Indicator, Symbol
from .market import AssetClass, Candle, Ticker
from .session import decide
from .step import Step
from .trading import Account, Action, Fill, Holding, Order

_HOUR = timedelta(hours=1)

_OUTPUTS = {
    "bollinger": ("upper", "middle", "lower"),
    "macd": ("macd", "signal", "histogram"),
    "donchian": ("upper", "lower"),
}
"""The series of the indicators that have several. Every other kind has one, with the name of the indicator."""


def ticker(
    base: str,
    quote: str,
    market: str = "test",
    *,
    base_class: AssetClass = "crypto",
    quote_class: AssetClass = "fiat",
    base_id: str | None = None,
    quote_id: str | None = None,
) -> Ticker:
    """A ticker of two assets named by their symbols. The same symbols always give the same ids.

    Give ``base_id`` or ``quote_id`` for a slot of the algorithm that takes one asset only.
    """
    symbol = f"{base}{quote}"
    ids = (str(uuid5(NAMESPACE_OID, name)) for name in (f"{market}:{symbol}", base, quote))
    own, first, second = ids
    return Ticker(own, symbol, base_id or first, quote_id or second, market, base_class, quote_class)


def candle(
    close: float,
    *,
    open: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: float = 1.0,
    open_time: datetime = datetime(2026, 1, 1, tzinfo=UTC),
) -> Candle:
    """A candle of one hour. Where only the close is given, the price did not move."""
    open = close if open is None else open
    return Candle(
        open_time=open_time,
        close_time=open_time + _HOUR - timedelta(milliseconds=1),
        open=open,
        high=max(open, close) if high is None else high,
        low=min(open, close) if low is None else low,
        close=close,
        volume=volume,
        quote_asset_volume=volume * close,
        number_of_trades=1,
        taker_buy_base_asset_volume=volume / 2,
        taker_buy_quote_asset_volume=volume * close / 2,
    )


class Run:
    """One run of an algorithm, whose steps the test makes.

    Making it calls ``validate`` and ``setup``, as Neurotrader does before the first step.
    """

    def __init__(self, algorithm: Algorithm, *tickers: Ticker, seed: int = 1) -> None:
        self.algorithm = algorithm
        self.tickers = tickers
        self._number = 0
        algorithm.seed(seed)
        self._series = [series for entry in algorithm.indicators() for series in _series(entry, tickers)]
        algorithm.validate(algorithm._arrange(tickers))
        algorithm.setup(algorithm._arrange(tickers))

    def step(
        self,
        candles: float | Candle | Mapping[Ticker, float | Candle] | None,
        *,
        indicators: Mapping[str, float | None] | None = None,
        holdings: Mapping[str, float | Holding] | None = None,
        open_orders: Sequence[Order] = (),
        fills: Sequence[Fill] = (),
        account: Account | None = None,
    ) -> list[Action]:
        """Makes one step, and returns the orders.

        ``candles`` is the candle of the first ticker, or its close. With several tickers it is a candle or a close for
        each of them that has one, and ``None`` is a step without any.

        An indicator that is declared and not given is still warming up. ``holdings`` is by asset id, such as
        ``ticker.quote``, and a number is an amount that is free.
        """
        given = dict(indicators or {})
        unknown = given.keys() - set(self._series)
        if unknown:
            known = ", ".join(self._series) or "none"
            raise ValueError(f"the algorithm declares no series {', '.join(sorted(unknown))}; there are: {known}")
        if candles is None:
            candles = {}
        elif not isinstance(candles, Mapping):
            candles = {self.tickers[0]: candles}

        self._number += 1
        opened = datetime(2026, 1, 1, tzinfo=UTC) + (self._number - 1) * _HOUR
        step = Step({"seq": self._number, "indicators": {series: given.get(series) for series in self._series}})
        prices = {
            ticker.id: value if isinstance(value, Candle) else candle(float(value), open_time=opened)
            for ticker, value in candles.items()
        }
        owned = {
            asset: amount if isinstance(amount, Holding) else Holding(float(amount))
            for asset, amount in (holdings or {}).items()
        }
        # The parts that a step otherwise reads from what the engine sent.
        parts: dict[str, Any] = {
            "candles": prices,
            "holdings": owned,
            "open_orders": tuple(open_orders),
            "fills": tuple(fills),
            "account": account or self._spot_account(owned, prices),
        }
        step.__dict__.update(parts)
        return decide(self.algorithm, step)

    def _spot_account(self, holdings: Mapping[str, Holding], candles: Mapping[str, Candle]) -> Account:
        """An account that owes nothing, valued in the quote asset of the first ticker."""
        worth = 0.0
        if self.tickers:
            quote = self.tickers[0].quote
            prices = {
                ticker.base: candles[ticker.id].close
                for ticker in self.tickers
                if ticker.quote == quote and ticker.id in candles
            }
            prices[quote] = 1.0
            worth = sum(holding.total * prices.get(asset, 0.0) for asset, holding in holdings.items())
        return Account(
            assets=worth,
            liabilities=0.0,
            equity=worth,
            margin_level=None,
            margin_call=False,
            liquidated=False,
            borrowings={},
            terms=None,
        )


def _series(entry: Indicator, tickers: Sequence[Ticker]) -> list[str]:
    """The series one indicator has, by the names that Neurotrader gives them."""
    outputs = [f"{entry.name}.{output}" for output in _OUTPUTS.get(entry.kind, ())] or [entry.name]
    if isinstance(entry.source, Symbol) or entry.source == "first":
        return outputs
    return [f"{output}@{ticker.symbol}" for ticker in tickers for output in outputs]

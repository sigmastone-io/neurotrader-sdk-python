# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Try an algorithm in a test, without Neurotrader.

A test says what the algorithm sees at each step, the values of its indicators included, and looks at the orders that
come back::

    import neurotrader.testing as nt_testing

    BTCEUR = nt_testing.ticker("BTC", "EUR")


    def test_it_buys_when_the_averages_cross():
        rules = nt_testing.rules(price_tick="0.01", quantity_step="0.00001", notional_min="5")
        run = nt_testing.Run(Crossover(), BTCEUR, rules={BTCEUR: rules})
        run.step("100", indicators={"fast": 1.0, "slow": 2.0}, holdings={BTCEUR.quote: "1000"})
        (order,) = run.step("100", indicators={"fast": 3.0, "slow": 2.0}, holdings={BTCEUR.quote: "1000"})
        assert order.quantity == Decimal("9.9")

Nothing is executed. The account is what the test says it is, at every step.

An amount may be written here as text, as a ``Decimal`` or as a number. A float stands for the number it is printed as,
so ``0.1`` is one tenth.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, TypeAlias
from uuid import NAMESPACE_OID, uuid5

from ._amounts import add, amount, from_f64, multiply, read
from .algorithm import Algorithm
from .indicators import Indicator, Symbol
from .market import AssetClass, Candle, Ticker
from .rules import FinerTick, InstrumentRules
from .session import decide
from .step import Step
from .trading import Account, Action, Fill, Holding, Order

Amount: TypeAlias = Decimal | float | str
"""An amount as a test may write it."""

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


def _amount(value: Amount) -> Decimal:
    if isinstance(value, str):
        return read(value)
    return from_f64(value) if isinstance(value, float) else amount("an amount", value)


def rules(
    *,
    price_tick: Amount | None = None,
    price_tick_below: tuple[Amount, Amount] | None = None,
    price_min: Amount | None = None,
    price_max: Amount | None = None,
    quantity_step: Amount | None = None,
    quantity_min: Amount | None = None,
    quantity_max: Amount | None = None,
    notional_min: Amount | None = None,
    notional_max: Amount | None = None,
    notional_applies_to_market: bool = False,
    base_places: int | None = None,
    quote_places: int | None = None,
) -> InstrumentRules:
    """The rules of an instrument, for ``Run``. What is left out is a rule the venue did not publish.

    ``price_tick_below`` is the price below which a finer tick applies, and that tick.
    """

    def given(value: Amount | None) -> Decimal | None:
        return None if value is None else _amount(value)

    return InstrumentRules(
        price_tick=given(price_tick),
        price_tick_below=None if price_tick_below is None else FinerTick(*map(_amount, price_tick_below)),
        price_min=given(price_min),
        price_max=given(price_max),
        quantity_step=given(quantity_step),
        quantity_min=given(quantity_min),
        quantity_max=given(quantity_max),
        notional_min=given(notional_min),
        notional_max=given(notional_max),
        notional_applies_to_market=notional_applies_to_market,
        base_places=base_places,
        quote_places=quote_places,
    )


def candle(
    close: Amount,
    *,
    open: Amount | None = None,
    high: Amount | None = None,
    low: Amount | None = None,
    volume: float = 1.0,
    open_time: datetime = datetime(2026, 1, 1, tzinfo=UTC),
) -> Candle:
    """A candle of one hour. Where only the close is given, the price did not move."""
    last = _amount(close)
    first = last if open is None else _amount(open)
    return Candle(
        open_time=open_time,
        close_time=open_time + _HOUR - timedelta(milliseconds=1),
        open=first,
        high=max(first, last) if high is None else _amount(high),
        low=min(first, last) if low is None else _amount(low),
        close=last,
        volume=volume,
        quote_asset_volume=volume * float(last),
        number_of_trades=1,
        taker_buy_base_asset_volume=volume / 2,
        taker_buy_quote_asset_volume=volume * float(last) / 2,
    )


class Run:
    """One run of an algorithm, whose steps the test makes.

    Making it calls ``validate`` and ``setup``, as Neurotrader does before the first step. ``rules`` are those of each
    ticker that has any, made with :func:`rules`.
    """

    def __init__(
        self,
        algorithm: Algorithm,
        *tickers: Ticker,
        seed: int = 1,
        rules: Mapping[Ticker, InstrumentRules] | None = None,
    ) -> None:
        self.algorithm = algorithm
        self.tickers = tickers
        self._number = 0
        algorithm.seed(seed)
        self._series = [series for entry in algorithm.indicators() for series in _series(entry, tickers)]
        algorithm.validate(algorithm._arrange(tickers))
        algorithm._rules = {ticker.id: given for ticker, given in (rules or {}).items()}
        algorithm.setup(algorithm._arrange(tickers))

    def step(
        self,
        candles: Amount | Candle | Mapping[Ticker, Amount | Candle] | None,
        *,
        indicators: Mapping[str, float | None] | None = None,
        holdings: Mapping[str, Amount | Holding] | None = None,
        open_orders: Sequence[Order] = (),
        fills: Sequence[Fill] = (),
        account: Account | None = None,
    ) -> list[Action]:
        """Makes one step, and returns the orders.

        ``candles`` is the candle of the first ticker, or its close. With several tickers it is a candle or a close for
        each of them that has one, and ``None`` is a step without any.

        An indicator that is declared and not given is still warming up. ``holdings`` is by asset id, such as
        ``ticker.quote``, and an amount alone is free.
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
            ticker.id: value if isinstance(value, Candle) else candle(value, open_time=opened)
            for ticker, value in candles.items()
        }
        owned = {
            asset: held if isinstance(held, Holding) else Holding(_amount(held))
            for asset, held in (holdings or {}).items()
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
        worth = Decimal(0)
        if self.tickers:
            quote = self.tickers[0].quote
            prices = {
                ticker.base: candles[ticker.id].close
                for ticker in self.tickers
                if ticker.quote == quote and ticker.id in candles
            }
            prices[quote] = Decimal(1)
            for asset, holding in holdings.items():
                if asset in prices:
                    worth = add(worth, multiply(holding.total, prices[asset]))
        return Account(
            assets=worth,
            liabilities=Decimal(0),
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

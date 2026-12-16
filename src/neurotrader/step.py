# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""One step of a run: everything the algorithm may look at to decide."""

from __future__ import annotations

from collections.abc import Mapping
from functools import cached_property
from typing import Any

from .errors import UnknownSeriesError
from .market import Candle, Ticker
from .trading import Account, Fill, Holding, Order

_NOTHING = Holding()


class Step:
    """One time boundary of the run.

    A step is a boundary and not a candle. With several tickers, one of them may have no candle here, and then
    :meth:`candle` answers ``None`` for it.

    Each part is read when it is first asked for. A backtest makes millions of steps, and most of them look at one
    candle and two indicators.
    """

    def __init__(self, wire: Mapping[str, Any]) -> None:
        self._wire = wire

    @property
    def number(self) -> int:
        """The engine's count of the steps of this run, from 1. It starts again after a pause."""
        number: int = self._wire["seq"]
        return number

    @cached_property
    def candles(self) -> Mapping[str, Candle]:
        """The candles that closed at this boundary, by ticker id."""
        return {ticker: Candle.from_wire(candle) for ticker, candle in self._wire["candles"].items()}

    def candle(self, ticker: Ticker | str) -> Candle | None:
        """The candle of one ticker, or ``None`` if none closed at this boundary."""
        return self.candles.get(ticker.id if isinstance(ticker, Ticker) else ticker)

    @cached_property
    def holdings(self) -> Mapping[str, Holding]:
        """What the account holds, by asset id."""
        return {asset: Holding.from_wire(holding) for asset, holding in self._wire["holdings"].items()}

    def holding(self, asset: str) -> Holding:
        """What the account holds of one asset, such as ``ticker.quote``. An asset it does not hold is a zero."""
        return self.holdings.get(asset, _NOTHING)

    @cached_property
    def open_orders(self) -> tuple[Order, ...]:
        """The algorithm's orders that still work at the broker, in the broker's order.

        They are supplied because an algorithm knows what it asked for and not what became of it.
        """
        return tuple(Order.from_wire(order) for order in self._wire["open_orders"])

    @cached_property
    def fills(self) -> tuple[Fill, ...]:
        """What the broker executed for the algorithm since its previous step."""
        return tuple(Fill.from_wire(fill) for fill in self._wire.get("fills", ()))

    @cached_property
    def account(self) -> Account:
        """Equity, liabilities and the margin terms."""
        return Account.from_wire(self._wire["account"])

    @property
    def indicators(self) -> Mapping[str, float | None]:
        """Every declared series by its full name, such as ``bb.upper@BTCEUR``."""
        values: Mapping[str, float | None] = self._wire.get("indicators") or {}
        return values

    def indicator(self, name: str, ticker: Ticker | None = None) -> float | None:
        """The value of one declared series. It includes the candle of this step.

        ``None`` means that the indicator is still warming up. It is not ``NaN``, because in Python a comparison with
        ``NaN`` is silently false, while a comparison with ``None`` fails where it is written.

        An indicator with several outputs names each of them, as in ``"bb.upper"``. One declared with ``source="all"``
        has a series for each ticker, and ``ticker`` says which.
        """
        series = name if ticker is None else f"{name}@{ticker.symbol}"
        try:
            return self.indicators[series]
        except KeyError:
            known = ", ".join(self.indicators) or "none, since indicators() declares nothing"
            raise UnknownSeriesError(f"no indicator series is called {series!r}; there are: {known}") from None

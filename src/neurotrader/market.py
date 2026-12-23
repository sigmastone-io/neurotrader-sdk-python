# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""What the algorithm is told about the market: its tickers and their candles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, TypeAlias

from ._amounts import read

AssetClass: TypeAlias = Literal["fiat", "crypto", "stock", "etf", "fund"]


@dataclass(frozen=True, slots=True)
class Ticker:
    """One instrument the algorithm reads, and may trade.

    ``base`` and ``quote`` are the ids of the two assets, which is what holdings are keyed by. Buying one unit of a
    ticker pays its price in ``quote`` and receives one unit of ``base``. The classes are ``None`` where Neurotrader
    does not say them.
    """

    id: str
    symbol: str
    base: str
    quote: str
    market: str
    base_class: AssetClass | None = None
    quote_class: AssetClass | None = None

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Ticker:
        return cls(
            id=wire["id"],
            symbol=wire["symbol"],
            base=wire["base"],
            quote=wire["quote"],
            market=str(wire["market"]),
            base_class=wire.get("base_class"),
            quote_class=wire.get("quote_class"),
        )

    def __str__(self) -> str:
        return self.symbol


@dataclass(frozen=True, slots=True)
class Candle:
    """One closed candle. The engine never hands over a candle that is still forming.

    Each price is given twice: ``close`` is the exact number, for the size and the price of an order, and ``close_f64``
    is the float nearest to it, for a calculation with indicators. Volumes are statistics, and always floats.
    """

    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: float
    quote_asset_volume: float
    number_of_trades: int
    taker_buy_base_asset_volume: float
    taker_buy_quote_asset_volume: float

    @property
    def open_f64(self) -> float:
        return float(self.open)

    @property
    def high_f64(self) -> float:
        return float(self.high)

    @property
    def low_f64(self) -> float:
        return float(self.low)

    @property
    def close_f64(self) -> float:
        return float(self.close)

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Candle:
        return cls(
            open_time=datetime.fromisoformat(wire["open_time"]),
            close_time=datetime.fromisoformat(wire["close_time"]),
            open=read(wire["open"]),
            high=read(wire["high"]),
            low=read(wire["low"]),
            close=read(wire["close"]),
            volume=wire["volume"],
            quote_asset_volume=wire["quote_asset_volume"],
            number_of_trades=wire["number_of_trades"],
            taker_buy_base_asset_volume=wire["taker_buy_base_asset_volume"],
            taker_buy_quote_asset_volume=wire["taker_buy_quote_asset_volume"],
        )

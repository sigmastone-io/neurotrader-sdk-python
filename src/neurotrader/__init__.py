# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Write trading algorithms for Neurotrader in Python.

Subclass :class:`Algorithm`, write ``step``, and call :func:`serve`.
"""

from .algorithm import Algorithm, Param
from .errors import Refusal, UnknownSeriesError
from .indicators import (
    Indicator,
    Source,
    Symbol,
    atr,
    bollinger,
    donchian,
    ema,
    indicator,
    macd,
    roc,
    rsi,
    sma,
)
from .market import AssetClass, Candle, Ticker
from .server import Server, serve
from .slots import Asset, Slot
from .step import Step
from .trading import (
    Account,
    Action,
    CancelOrder,
    CloseOrder,
    Fill,
    GoodTillDate,
    Holding,
    Liability,
    Limit,
    MarginTerms,
    Market,
    Order,
    OrderStatus,
    OrderType,
    Side,
    StopLimit,
    StopLoss,
    StopMarket,
    SubmitOrder,
    TakeProfit,
    TimeInForce,
    buy,
    cancel,
    close,
    sell,
)

__version__ = "0.1.0"

__all__ = [
    "Account",
    "Action",
    "Algorithm",
    "Asset",
    "AssetClass",
    "CancelOrder",
    "Candle",
    "CloseOrder",
    "Fill",
    "GoodTillDate",
    "Holding",
    "Indicator",
    "Liability",
    "Limit",
    "MarginTerms",
    "Market",
    "Order",
    "OrderStatus",
    "OrderType",
    "Param",
    "Refusal",
    "Server",
    "Side",
    "Slot",
    "Source",
    "Step",
    "StopLimit",
    "StopLoss",
    "StopMarket",
    "SubmitOrder",
    "Symbol",
    "TakeProfit",
    "Ticker",
    "TimeInForce",
    "UnknownSeriesError",
    "atr",
    "bollinger",
    "buy",
    "cancel",
    "close",
    "donchian",
    "ema",
    "indicator",
    "macd",
    "roc",
    "rsi",
    "sell",
    "serve",
    "sma",
]

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Write trading algorithms for Neurotrader in Python.

Subclass :class:`Algorithm`, write ``step``, and call :func:`serve`.
"""

from ._amounts import from_f64, to_f64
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
from .rules import FinerTick, InstrumentRules, Rounding, RulesError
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
    Settlement,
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

# The version of the release of Neurotrader that this package is made for (README, "Versions"). A plugin reports it, and
# Neurotrader refuses one of another release. CHANGELOG.md has an entry for it, and the tag of a release is `v` and this
# text. A file made by the packaging tools spells the same version 0.1.0b6.
__version__ = "0.1.0-beta.6.post1"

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
    "FinerTick",
    "GoodTillDate",
    "Holding",
    "Indicator",
    "InstrumentRules",
    "Liability",
    "Limit",
    "MarginTerms",
    "Market",
    "Order",
    "OrderStatus",
    "OrderType",
    "Param",
    "Refusal",
    "Rounding",
    "RulesError",
    "Server",
    "Settlement",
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
    "from_f64",
    "indicator",
    "macd",
    "roc",
    "rsi",
    "sell",
    "serve",
    "sma",
    "to_f64",
]

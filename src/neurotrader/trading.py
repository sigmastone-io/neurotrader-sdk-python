# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Orders, what becomes of them, and the account they are placed from."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, TypeAlias

from .market import Ticker


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderStatus(StrEnum):
    PENDING = "pending"
    OPEN = "open"
    TRIGGERED = "triggered"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELED = "canceled"
    REJECTED = "rejected"
    EXPIRED = "expired"


def _positive(name: str, value: float) -> float:
    """A finite positive number, or an error on the author's own line.

    The engine refuses the same values, but there the message arrives in a log, one step later. ``float`` is applied so
    that a NumPy scalar is accepted and leaves as a plain number.
    """
    if isinstance(value, (bool, str)):
        raise TypeError(f"{name} must be a number, not {value!r}")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(f"{name} must be a finite number above zero, not {number}")
    return number


@dataclass(frozen=True, slots=True)
class Market:
    """Trades at once, at whatever price there is."""

    def to_wire(self) -> dict[str, Any]:
        return {"type": "market"}


@dataclass(frozen=True, slots=True)
class Limit:
    """Trades at ``price`` or better."""

    price: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", _positive("price", self.price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "limit", "price": self.price}


@dataclass(frozen=True, slots=True)
class StopMarket:
    """Becomes a market order once the price reaches ``stop_price``."""

    stop_price: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "stop_price", _positive("stop_price", self.stop_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_market", "stop_price": self.stop_price}


@dataclass(frozen=True, slots=True)
class StopLimit:
    """Becomes a limit order at ``limit_price`` once the price reaches ``stop_price``."""

    stop_price: float
    limit_price: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "stop_price", _positive("stop_price", self.stop_price))
        object.__setattr__(self, "limit_price", _positive("limit_price", self.limit_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_limit", "stop_price": self.stop_price, "limit_price": self.limit_price}


@dataclass(frozen=True, slots=True)
class TakeProfit:
    """Closes a position at a gain once the price reaches ``trigger_price``."""

    trigger_price: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_price", _positive("trigger_price", self.trigger_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "take_profit", "trigger_price": self.trigger_price}


@dataclass(frozen=True, slots=True)
class StopLoss:
    """Closes a position at a loss once the price reaches ``trigger_price``."""

    trigger_price: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_price", _positive("trigger_price", self.trigger_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_loss", "trigger_price": self.trigger_price}


OrderType: TypeAlias = Market | Limit | StopMarket | StopLimit | TakeProfit | StopLoss

_ORDER_TYPES: dict[str, type[OrderType]] = {
    "market": Market,
    "limit": Limit,
    "stop_market": StopMarket,
    "stop_limit": StopLimit,
    "take_profit": TakeProfit,
    "stop_loss": StopLoss,
}


class TimeInForce(StrEnum):
    """How long an order stays in force. :class:`GoodTillDate` is the one form that carries a date."""

    GOOD_TILL_CANCELED = "good_till_canceled"
    IMMEDIATE_OR_CANCEL = "immediate_or_cancel"
    FILL_OR_KILL = "fill_or_kill"
    DAY = "day"

    def to_wire(self) -> dict[str, Any]:
        return {"type": self.value}


@dataclass(frozen=True, slots=True)
class GoodTillDate:
    """The order is withdrawn at ``until``, which needs a time zone because a bare time names no moment."""

    until: datetime

    def __post_init__(self) -> None:
        if self.until.utcoffset() is None:
            raise ValueError("until needs a time zone, for example datetime(2026, 1, 1, tzinfo=timezone.utc)")

    def to_wire(self) -> dict[str, Any]:
        return {"type": "good_till_date", "until": self.until.isoformat()}


def _order_type(wire: Mapping[str, Any]) -> OrderType:
    fields = {key: value for key, value in wire.items() if key != "type"}
    return _ORDER_TYPES[wire["type"]](**fields)


def _time_in_force(wire: Mapping[str, Any]) -> TimeInForce | GoodTillDate:
    if wire["type"] == "good_till_date":
        return GoodTillDate(datetime.fromisoformat(wire["until"]))
    return TimeInForce(wire["type"])


@dataclass(frozen=True, slots=True)
class Order:
    """An order the algorithm has outstanding, as the broker reports it.

    ``filled_quantity``, ``filled_notional`` and ``fees`` are the sums of its executions so far.
    """

    id: str
    parent_id: str | None
    oco_group: str | None
    ticker: str
    side: Side
    order_type: OrderType
    quantity: float
    status: OrderStatus
    time_in_force: TimeInForce | GoodTillDate
    created_at: datetime
    updated_at: datetime
    filled_quantity: float
    filled_notional: float
    fees: float
    leverage: float

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Order:
        filled = wire["filled"]
        return cls(
            id=wire["id"],
            parent_id=wire.get("parent_id"),
            oco_group=wire.get("oco_group"),
            ticker=wire["ticker"],
            side=Side(wire["side"]),
            order_type=_order_type(wire["order_type"]),
            quantity=wire["quantity"],
            status=OrderStatus(wire["status"]),
            time_in_force=_time_in_force(wire["time_in_force"]),
            created_at=datetime.fromisoformat(wire["created_at"]),
            updated_at=datetime.fromisoformat(wire["updated_at"]),
            filled_quantity=filled["quantity"],
            filled_notional=filled["notional"],
            fees=filled["fees"],
            leverage=wire.get("leverage", 1.0),
        )


@dataclass(frozen=True, slots=True)
class Fill:
    """One execution of one of the algorithm's orders.

    ``parent_id`` is set when the broker made the order itself, as it does when a stop fires. It then names the order
    that the algorithm placed.
    """

    order_id: str
    parent_id: str | None
    ticker: str
    side: Side
    price: float
    quantity: float
    fee: float
    fee_asset: str
    timestamp: datetime

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Fill:
        return cls(
            order_id=wire["order_id"],
            parent_id=wire.get("parent_id"),
            ticker=wire["ticker"],
            side=Side(wire["side"]),
            price=wire["price"],
            quantity=wire["quantity"],
            fee=wire["fee"],
            fee_asset=wire["fee_asset"],
            timestamp=datetime.fromisoformat(wire["timestamp"]),
        )


@dataclass(frozen=True, slots=True)
class Holding:
    """How much of one asset the account has.

    ``frozen`` is held by the broker against orders that rest in the book. Only ``free`` can be spent.
    """

    free: float = 0.0
    frozen: float = 0.0

    @property
    def total(self) -> float:
        return self.free + self.frozen

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Holding:
        return cls(free=wire["free"], frozen=wire["frozen"])


@dataclass(frozen=True, slots=True)
class Liability:
    """What is owed in one asset."""

    borrowed: float
    interest: float

    @property
    def total(self) -> float:
        return self.borrowed + self.interest


@dataclass(frozen=True, slots=True)
class MarginTerms:
    """What a margin account offers, and the margin levels at which the broker acts."""

    leverage_levels: tuple[float, ...]
    margin_call_level: float
    normal_level: float
    liquidation_level: float


@dataclass(frozen=True, slots=True)
class Account:
    """The account beyond its balances, valued in the primary quote asset of the run.

    ``margin_level`` is ``None`` while nothing is owed, and ``terms`` is ``None`` on a spot account.
    """

    assets: float
    liabilities: float
    equity: float
    margin_level: float | None
    margin_call: bool
    liquidated: bool
    borrowings: Mapping[str, Liability]
    terms: MarginTerms | None

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Account:
        terms = wire.get("terms")
        return cls(
            assets=wire["assets"],
            liabilities=wire["liabilities"],
            equity=wire["equity"],
            margin_level=wire.get("margin_level"),
            margin_call=wire["margin_call"],
            liquidated=wire["liquidated"],
            borrowings={
                asset: Liability(borrowed=owed["borrowed"], interest=owed["interest"])
                for asset, owed in wire["borrowings"].items()
            },
            terms=None
            if terms is None
            else MarginTerms(
                leverage_levels=tuple(terms["leverage_levels"]),
                margin_call_level=terms["margin_call_level"],
                normal_level=terms["normal_level"],
                liquidation_level=terms["liquidation_level"],
            ),
        )


@dataclass(frozen=True, slots=True)
class SubmitOrder:
    """Places an order. :func:`buy` and :func:`sell` are the short way to write one.

    The engine gives the order its id, so the algorithm learns it from ``step.open_orders`` or from a fill.
    """

    ticker: str
    side: Side
    quantity: float
    order_type: OrderType = Market()
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED
    leverage: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity", _positive("quantity", self.quantity))
        leverage = _positive("leverage", self.leverage)
        if leverage < 1.0:
            raise ValueError(f"leverage must be at least 1, not {leverage}")
        object.__setattr__(self, "leverage", leverage)
        if not isinstance(self.order_type, OrderType):
            raise TypeError(f"order_type must be an order type such as Limit(100.0), not {self.order_type!r}")
        if not isinstance(self.time_in_force, (TimeInForce, GoodTillDate)):
            raise TypeError(f"time_in_force must be a TimeInForce or a GoodTillDate, not {self.time_in_force!r}")

    def to_wire(self) -> dict[str, Any]:
        return {
            "type": "submit_order",
            "order": {
                "ticker": self.ticker,
                "side": self.side.value,
                "order_type": self.order_type.to_wire(),
                "quantity": self.quantity,
                "time_in_force": self.time_in_force.to_wire(),
                "leverage": self.leverage,
            },
        }


@dataclass(frozen=True, slots=True)
class CancelOrder:
    """Withdraws an order that has not traded in full, and releases what it froze."""

    order_id: str

    def to_wire(self) -> dict[str, Any]:
        return {"type": "cancel_order", "order_id": self.order_id}


@dataclass(frozen=True, slots=True)
class CloseOrder:
    """Closes an open order and takes the gain or the loss."""

    order_id: str

    def to_wire(self) -> dict[str, Any]:
        return {"type": "close_order", "order_id": self.order_id}


Action: TypeAlias = SubmitOrder | CancelOrder | CloseOrder
"""What ``step`` may return. An order cannot be changed, so moving one is a cancel followed by a new order, in that
order: the broker works through the list from the front, and the cancel releases the money the new order needs."""


def buy(
    ticker: Ticker | str,
    quantity: float,
    order_type: OrderType = Market(),
    *,
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED,
    leverage: float = 1.0,
) -> SubmitOrder:
    """An order to buy ``quantity`` units of the ticker's base asset, at market unless ``order_type`` says otherwise."""
    return SubmitOrder(_id(ticker), Side.BUY, quantity, order_type, time_in_force, leverage)


def sell(
    ticker: Ticker | str,
    quantity: float,
    order_type: OrderType = Market(),
    *,
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED,
    leverage: float = 1.0,
) -> SubmitOrder:
    """The same as :func:`buy`, for an order that sells."""
    return SubmitOrder(_id(ticker), Side.SELL, quantity, order_type, time_in_force, leverage)


def cancel(order: Order | str) -> CancelOrder:
    """Withdraws ``order``, given as the order or as its id."""
    return CancelOrder(order.id if isinstance(order, Order) else order)


def close(order: Order | str) -> CloseOrder:
    """Closes ``order``, given as the order or as its id."""
    return CloseOrder(order.id if isinstance(order, Order) else order)


def _id(ticker: Ticker | str) -> str:
    return ticker.id if isinstance(ticker, Ticker) else ticker

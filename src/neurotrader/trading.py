# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Orders, what becomes of them, and the account they are placed from."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, TypeAlias

from ._amounts import add, from_f64, multiply, positive, read, subtract, write
from .market import Ticker

_ZERO = Decimal(0)
_ONE = Decimal(1)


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


def _leverage(value: float) -> float:
    """A leverage is a ratio and not an amount, so it is a float. A NumPy number leaves as a plain one."""
    if isinstance(value, (bool, str)):
        raise TypeError(f"leverage must be a number, not {value!r}")
    number = float(value)
    if not math.isfinite(number) or number < 1.0:
        raise ValueError(f"leverage must be a finite number of at least 1, not {number}")
    return number


@dataclass(frozen=True, slots=True)
class Market:
    """Trades at once, at whatever price there is."""

    def to_wire(self) -> dict[str, Any]:
        return {"type": "market"}


@dataclass(frozen=True, slots=True)
class Limit:
    """Trades at ``price`` or better."""

    price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "price", positive("price", self.price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "limit", "price": write(self.price)}


@dataclass(frozen=True, slots=True)
class StopMarket:
    """Becomes a market order once the price reaches ``stop_price``."""

    stop_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "stop_price", positive("stop_price", self.stop_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_market", "stop_price": write(self.stop_price)}


@dataclass(frozen=True, slots=True)
class StopLimit:
    """Becomes a limit order at ``limit_price`` once the price reaches ``stop_price``."""

    stop_price: Decimal
    limit_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "stop_price", positive("stop_price", self.stop_price))
        object.__setattr__(self, "limit_price", positive("limit_price", self.limit_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_limit", "stop_price": write(self.stop_price), "limit_price": write(self.limit_price)}


@dataclass(frozen=True, slots=True)
class TakeProfit:
    """Closes a position at a gain once the price reaches ``trigger_price``."""

    trigger_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_price", positive("trigger_price", self.trigger_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "take_profit", "trigger_price": write(self.trigger_price)}


@dataclass(frozen=True, slots=True)
class StopLoss:
    """Closes a position at a loss once the price reaches ``trigger_price``."""

    trigger_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_price", positive("trigger_price", self.trigger_price))

    def to_wire(self) -> dict[str, Any]:
        return {"type": "stop_loss", "trigger_price": write(self.trigger_price)}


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
    fields = {key: read(value) for key, value in wire.items() if key != "type"}
    return _ORDER_TYPES[wire["type"]](**fields)


def _time_in_force(wire: Mapping[str, Any]) -> TimeInForce | GoodTillDate:
    if wire["type"] == "good_till_date":
        return GoodTillDate(datetime.fromisoformat(wire["until"]))
    return TimeInForce(wire["type"])


@dataclass(frozen=True, slots=True)
class Order:
    """An order the algorithm has outstanding, as the broker reports it.

    ``filled_quantity``, ``filled_notional`` and ``fees`` are the exact sums of its executions so far. The order is
    filled once ``filled_quantity`` is ``quantity``.
    """

    id: str
    parent_id: str | None
    oco_group: str | None
    ticker: str
    side: Side
    order_type: OrderType
    quantity: Decimal
    status: OrderStatus
    time_in_force: TimeInForce | GoodTillDate
    created_at: datetime
    updated_at: datetime
    filled_quantity: Decimal
    filled_notional: Decimal
    fees: Decimal
    leverage: float

    @property
    def remaining_quantity(self) -> Decimal:
        """What has not traded yet."""
        return max(subtract(self.quantity, self.filled_quantity), _ZERO)

    @property
    def average_fill_price(self) -> float | None:
        """The mean price of the executions, or ``None`` before the first. A mean need not lie on a tick, so it is a
        float."""
        return float(self.filled_notional) / float(self.filled_quantity) if self.filled_quantity else None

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
            quantity=read(wire["quantity"]),
            status=OrderStatus(wire["status"]),
            time_in_force=_time_in_force(wire["time_in_force"]),
            created_at=datetime.fromisoformat(wire["created_at"]),
            updated_at=datetime.fromisoformat(wire["updated_at"]),
            filled_quantity=read(filled["quantity"]),
            filled_notional=read(filled["notional"]),
            fees=read(filled["fees"]),
            leverage=wire["leverage"],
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
    price: Decimal
    quantity: Decimal
    fee: Decimal
    fee_asset: str
    timestamp: datetime

    @property
    def notional(self) -> Decimal:
        """The exact price times quantity."""
        return multiply(self.price, self.quantity)

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Fill:
        return cls(
            order_id=wire["order_id"],
            parent_id=wire.get("parent_id"),
            ticker=wire["ticker"],
            side=Side(wire["side"]),
            price=read(wire["price"]),
            quantity=read(wire["quantity"]),
            fee=read(wire["fee"]),
            fee_asset=wire["fee_asset"],
            timestamp=datetime.fromisoformat(wire["timestamp"]),
        )


@dataclass(frozen=True, slots=True)
class Holding:
    """How much of one asset the account has.

    ``frozen`` is held by the broker against orders that rest in the book. Only ``free`` can be spent.
    """

    free: Decimal = _ZERO
    frozen: Decimal = _ZERO

    @property
    def total(self) -> Decimal:
        return add(self.free, self.frozen)

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Holding:
        return cls(free=read(wire["free"]), frozen=read(wire["frozen"]))


@dataclass(frozen=True, slots=True)
class Liability:
    """What is owed in one asset."""

    borrowed: Decimal
    interest: Decimal

    @property
    def total(self) -> Decimal:
        return add(self.borrowed, self.interest)


_NOTHING_OWED = Liability(_ZERO, _ZERO)


@dataclass(frozen=True, slots=True)
class MarginTerms:
    """What a margin account offers, and the margin levels at which the broker acts."""

    leverage_levels: tuple[float, ...]
    margin_call_level: float
    normal_level: float
    liquidation_level: float

    def offers(self, leverage: float) -> bool:
        """Whether an order may ask for ``leverage``. It may always ask for 1, which borrows nothing."""
        return leverage == 1.0 or leverage in self.leverage_levels


@dataclass(frozen=True, slots=True)
class Settlement:
    """The cash of an account whose sales settle later, as the cash account of a stock broker does.

    Only ``settled`` can be spent. ``unsettled`` is what sales brought in and has not settled yet.
    """

    settled: Decimal
    unsettled: Decimal


@dataclass(frozen=True, slots=True)
class Account:
    """The account beyond its balances, valued in the primary quote asset of the run.

    ``margin_level`` is ``None`` while nothing is owed, and ``terms`` is ``None`` on a spot account. ``settlement`` is
    ``None`` where trades settle at once, as they do in crypto and in a simulation.
    """

    assets: Decimal
    liabilities: Decimal
    equity: Decimal
    margin_level: float | None
    margin_call: bool
    liquidated: bool
    borrowings: Mapping[str, Liability]
    terms: MarginTerms | None
    settlement: Settlement | None = None

    def liability(self, asset: str) -> Liability:
        """What is owed in one asset. An asset in which nothing is owed is a zero."""
        return self.borrowings.get(asset, _NOTHING_OWED)

    def borrowing_capacity(self, leverage: float) -> Decimal:
        """How much more the account can borrow with an order at ``leverage``, in the primary quote asset of the run.

        A loan is accepted while the liabilities stay within ``equity * (leverage - 1)``. Zero on a spot account, for a
        leverage that is not on offer, and while equity is not above zero.
        """
        if self.terms is None or not self.terms.offers(leverage) or leverage <= 1.0 or self.equity <= 0:
            return _ZERO
        bound = multiply(self.equity, subtract(from_f64(leverage), _ONE))
        return max(subtract(bound, self.liabilities), _ZERO)

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> Account:
        terms, settlement = wire.get("terms"), wire.get("settlement")
        return cls(
            assets=read(wire["assets"]),
            liabilities=read(wire["liabilities"]),
            equity=read(wire["equity"]),
            margin_level=wire.get("margin_level"),
            margin_call=wire["margin_call"],
            liquidated=wire["liquidated"],
            borrowings={
                asset: Liability(borrowed=read(owed["borrowed"]), interest=read(owed["interest"]))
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
            settlement=None
            if settlement is None
            else Settlement(settled=read(settlement["settled"]), unsettled=read(settlement["unsettled"])),
        )


@dataclass(frozen=True, slots=True)
class SubmitOrder:
    """Places an order. :func:`buy` and :func:`sell` are the short way to write one.

    The engine gives the order its id, so the algorithm learns it from ``step.open_orders`` or from a fill.
    """

    ticker: str
    side: Side
    quantity: Decimal
    order_type: OrderType = Market()
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED
    leverage: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "quantity", positive("quantity", self.quantity))
        object.__setattr__(self, "leverage", _leverage(self.leverage))
        if not isinstance(self.order_type, OrderType):
            raise TypeError(f"order_type must be an order type such as Limit(price), not {self.order_type!r}")
        if not isinstance(self.time_in_force, (TimeInForce, GoodTillDate)):
            raise TypeError(f"time_in_force must be a TimeInForce or a GoodTillDate, not {self.time_in_force!r}")

    def to_wire(self) -> dict[str, Any]:
        return {
            "type": "submit_order",
            "order": {
                "ticker": self.ticker,
                "side": self.side.value,
                "order_type": self.order_type.to_wire(),
                "quantity": write(self.quantity),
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
    quantity: Decimal | int,
    order_type: OrderType = Market(),
    *,
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED,
    leverage: float = 1.0,
) -> SubmitOrder:
    """An order to buy ``quantity`` units of the ticker's base asset, at market unless ``order_type`` says otherwise.

    The rules of the instrument give the quantity: ``self.rules(ticker).affordable(cash, price)``.
    """
    return SubmitOrder(_id(ticker), Side.BUY, positive("quantity", quantity), order_type, time_in_force, leverage)


def sell(
    ticker: Ticker | str,
    quantity: Decimal | int,
    order_type: OrderType = Market(),
    *,
    time_in_force: TimeInForce | GoodTillDate = TimeInForce.GOOD_TILL_CANCELED,
    leverage: float = 1.0,
) -> SubmitOrder:
    """The same as :func:`buy`, for an order that sells."""
    return SubmitOrder(_id(ticker), Side.SELL, positive("quantity", quantity), order_type, time_in_force, leverage)


def cancel(order: Order | str) -> CancelOrder:
    """Withdraws ``order``, given as the order or as its id."""
    return CancelOrder(order.id if isinstance(order, Order) else order)


def close(order: Order | str) -> CloseOrder:
    """Closes ``order``, given as the order or as its id."""
    return CloseOrder(order.id if isinstance(order, Order) else order)


def _id(ticker: Ticker | str) -> str:
    return ticker.id if isinstance(ticker, Ticker) else ticker

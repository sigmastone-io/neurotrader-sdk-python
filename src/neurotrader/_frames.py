# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The binary form of a step, which a plugin receives where a program behind ``Remote`` receives JSON.

The layouts are the fixed records of the Rust SDK (``src/abi/record.rs``), and that repository records a frame of each
kind with its values, which the tests here read. Every number is little-endian and every id is the 16 bytes of a UUID.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import cached_property, lru_cache
from struct import Struct
from typing import Any
from uuid import UUID

from .market import Candle
from .step import Step
from .trading import (
    Account,
    Action,
    CancelOrder,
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
)

_HEADER = Struct("<IIII")
_CANDLE = Struct("<16sqq8dQ24x")
_HOLDING = Struct("<16sdd16x")
_ORDER = Struct("<16s16s16s16s6d3qBBBB4xd8x")
_ACCOUNT = Struct("<7d8dIBBBBdd")
_LIABILITY = _HOLDING
_FILL = Struct("<16s16s16s16s3dqB23x")
_ACTION = Struct("<16s16s16s3dqBBBB4xd16x")

_NO_ID = bytes(16)
_NAN = math.nan
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)

_SIDES = (Side.BUY, Side.SELL)
_STATUSES = tuple(OrderStatus)
_TIMES_IN_FORCE = (
    TimeInForce.GOOD_TILL_CANCELED,
    TimeInForce.IMMEDIATE_OR_CANCEL,
    TimeInForce.FILL_OR_KILL,
    None,
    TimeInForce.DAY,
)
_GOOD_TILL_DATE = 3
_SUBMIT, _CANCEL, _CLOSE = 1, 2, 3


class FrameError(ValueError):
    """A frame that does not hold what its header says."""


# A run names the same few assets and tickers at every step, and making the text of an id takes longer than reading a
# candle. Orders have new ids all the time, which is what the limit is for.
@lru_cache(maxsize=4096)
def _text(identity: bytes) -> str:
    return str(UUID(bytes=identity))


@lru_cache(maxsize=4096)
def _bytes(identity: str) -> bytes:
    return UUID(identity).bytes


def _optional(identity: bytes) -> str | None:
    return None if identity == _NO_ID else _text(identity)


def _time(microseconds: int) -> datetime:
    return _EPOCH + timedelta(microseconds=microseconds)


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


class FrameStep(Step):
    """A step that reads its parts out of the engine's frame, each when it is first asked for."""

    def __init__(self, frame: bytes, number: int, columns: Sequence[str], fills: tuple[Fill, ...]) -> None:
        if len(frame) < _HEADER.size:
            raise FrameError("a step without a header")
        candles, holdings, orders, liabilities = _HEADER.unpack_from(frame)
        self._frame = frame
        self._number = number
        self._columns = columns
        self._fills = fills
        self._holdings = _HEADER.size + candles * _CANDLE.size
        self._orders = self._holdings + holdings * _HOLDING.size
        self._account = self._orders + orders * _ORDER.size
        self._liabilities = self._account + _ACCOUNT.size
        self._indicators = self._liabilities + liabilities * _LIABILITY.size
        expected = self._indicators + 8 * len(columns)
        if len(frame) != expected:
            raise FrameError(
                f"a step of {len(frame)} bytes where its header and {len(columns)} indicators need {expected}"
            )

    @property
    def number(self) -> int:
        return self._number

    @cached_property
    def candles(self) -> Mapping[str, Candle]:
        candles = {}
        for at in range(_HEADER.size, self._holdings, _CANDLE.size):
            ticker, opened, closed, o, h, low, c, volume, quote, taker_base, taker_quote, trades = _CANDLE.unpack_from(
                self._frame, at
            )
            candles[_text(ticker)] = Candle(
                _time(opened), _time(closed), o, h, low, c, volume, quote, trades, taker_base, taker_quote
            )
        return candles

    @cached_property
    def holdings(self) -> Mapping[str, Holding]:
        holdings = {}
        for at in range(self._holdings, self._orders, _HOLDING.size):
            asset, free, frozen = _HOLDING.unpack_from(self._frame, at)
            holdings[_text(asset)] = Holding(free, frozen)
        return holdings

    @cached_property
    def open_orders(self) -> tuple[Order, ...]:
        return tuple(_order(self._frame, at) for at in range(self._orders, self._account, _ORDER.size))

    @property
    def fills(self) -> tuple[Fill, ...]:
        return self._fills

    @cached_property
    def account(self) -> Account:
        fields = _ACCOUNT.unpack_from(self._frame, self._account)
        assets, liabilities, equity, level, call_level, normal_level, liquidation_level = fields[:7]
        ladder = fields[7:15]
        count, margin_call, margin_account, liquidated = fields[15:19]
        borrowings = {}
        for at in range(self._liabilities, self._indicators, _LIABILITY.size):
            asset, borrowed, interest = _LIABILITY.unpack_from(self._frame, at)
            borrowings[_text(asset)] = Liability(borrowed, interest)
        terms = MarginTerms(ladder[:count], call_level, normal_level, liquidation_level) if margin_account else None
        return Account(
            assets=assets,
            liabilities=liabilities,
            equity=equity,
            margin_level=_finite(level),
            margin_call=bool(margin_call),
            liquidated=bool(liquidated),
            borrowings=borrowings,
            terms=terms,
        )

    @cached_property
    def indicators(self) -> Mapping[str, float | None]:
        values = _floats(len(self._columns)).unpack_from(self._frame, self._indicators)
        # A value that is not itself is NaN, which is how the engine writes a series that is still warming up.
        return {column: None if value != value else value for column, value in zip(self._columns, values, strict=True)}


@lru_cache(maxsize=64)
def _floats(count: int) -> Struct:
    return Struct(f"<{count}d")


def _order(frame: bytes, at: int) -> Order:
    fields: tuple[Any, ...] = _ORDER.unpack_from(frame, at)
    identity, parent, group, ticker, quantity, trigger, limit, filled, notional, fees = fields[:10]
    created, updated, expiry, side, kind, status, in_force, leverage = fields[10:]
    return Order(
        id=_text(identity),
        parent_id=_optional(parent),
        oco_group=_optional(group),
        ticker=_text(ticker),
        side=_SIDES[side],
        order_type=_order_type(kind, trigger, limit),
        quantity=quantity,
        status=_STATUSES[status],
        time_in_force=_TIMES_IN_FORCE[in_force] or GoodTillDate(_time(expiry)),
        created_at=_time(created),
        updated_at=_time(updated),
        filled_quantity=filled,
        filled_notional=notional,
        fees=fees,
        # Zero is how a frame written before there was leverage reads, and it means none.
        leverage=leverage if leverage >= 1.0 else 1.0,
    )


def _order_type(kind: int, trigger: float, limit: float) -> OrderType:
    match kind:
        case 0:
            return Market()
        case 1:
            return Limit(limit)
        case 2:
            return StopMarket(trigger)
        case 3:
            return StopLimit(trigger, limit)
        case 4:
            return TakeProfit(trigger)
        case 5:
            return StopLoss(trigger)
    raise FrameError(f"an order of the unknown type {kind}")


def read_fills(frame: bytes) -> tuple[Fill, ...]:
    """The executions the engine reports before a step."""
    if len(frame) < _HEADER.size:
        raise FrameError("fills without a header")
    count = _HEADER.unpack_from(frame)[0]
    if len(frame) != _HEADER.size + count * _FILL.size:
        raise FrameError(f"fills of {len(frame)} bytes, where the header says there are {count}")
    fills = []
    for order, parent, ticker, fee_asset, price, quantity, fee, at, side in _FILL.iter_unpack(
        memoryview(frame)[_HEADER.size :]
    ):
        fills.append(
            Fill(
                order_id=_text(order),
                parent_id=_optional(parent),
                ticker=_text(ticker),
                side=_SIDES[side],
                price=price,
                quantity=quantity,
                fee=fee,
                fee_asset=_text(fee_asset),
                timestamp=_time(at),
            )
        )
    return tuple(fills)


_HOLD = _HEADER.pack(0, 0, 0, 0)


def write_actions(actions: Sequence[Action]) -> bytes:
    """The reply to a step. It carries no indicator values, because the engine computed them itself."""
    if not actions:
        return _HOLD
    return b"".join((_HEADER.pack(len(actions), 0, 0, 0), *map(_action, actions)))


def _action(action: Action) -> bytes:
    if isinstance(action, SubmitOrder):
        kind, trigger, limit = _type_fields(action.order_type)
        in_force, expiry = _in_force_fields(action.time_in_force)
        return _ACTION.pack(
            _NO_ID,
            _NO_ID,
            _bytes(action.ticker),
            action.quantity,
            trigger,
            limit,
            expiry,
            _SUBMIT,
            _SIDES.index(action.side),
            kind,
            in_force,
            action.leverage,
        )
    kind = _CANCEL if isinstance(action, CancelOrder) else _CLOSE
    return _ACTION.pack(_bytes(action.order_id), _NO_ID, _NO_ID, 0.0, _NAN, _NAN, 0, kind, 0, 0, 0, 1.0)


def _type_fields(order_type: OrderType) -> tuple[int, float, float]:
    match order_type:
        case Market():
            return 0, _NAN, _NAN
        case Limit(price):
            return 1, _NAN, price
        case StopMarket(stop_price):
            return 2, stop_price, _NAN
        case StopLimit(stop_price, limit_price):
            return 3, stop_price, limit_price
        case TakeProfit(trigger_price):
            return 4, trigger_price, _NAN
        case StopLoss(trigger_price):
            return 5, trigger_price, _NAN


def _in_force_fields(in_force: TimeInForce | GoodTillDate) -> tuple[int, int]:
    if isinstance(in_force, GoodTillDate):
        return _GOOD_TILL_DATE, (in_force.until - _EPOCH) // _MICROSECOND
    return _TIMES_IN_FORCE.index(in_force), 0

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The binary form of a step, which a plugin receives where a program behind ``Remote`` receives JSON.

The layouts are the fixed records of the Rust SDK (``src/abi/record.rs``), and that repository records a frame of each
kind with its values, which the tests here read. Every number is little-endian and every id is the 16 bytes of a UUID.

An amount is 16 bytes: a word that holds the scale (bits 16 to 23) and the sign (bit 31), and then the 96 bits of the
whole number. They are read here as three numbers, the word, the low 64 bits and the high 32.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cached_property, lru_cache
from struct import Struct
from typing import Any, TypeAlias
from uuid import UUID

from ._amounts import MAX_SCALE, build, split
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
    Settlement,
    Side,
    StopLimit,
    StopLoss,
    StopMarket,
    SubmitOrder,
    TakeProfit,
    TimeInForce,
)

_HEADER = Struct("<IIII")
_AMOUNT = "IQI"
# The prices of a candle come as floats too, which are skipped: Candle makes them from the exact ones.
_CANDLE = Struct(f"<16sqq{_AMOUNT * 4}32x4dQ24x")
_HOLDING = Struct(f"<16s{_AMOUNT * 2}16x")
_ORDER = Struct(f"<16s16s16s16s{_AMOUNT * 6}3qBBBB4xd16x")
_ACCOUNT = Struct(f"<{_AMOUNT * 5}4d8dIBBBB16x")
_LIABILITY = _HOLDING
_FILL = Struct(f"<16s16s16s16s{_AMOUNT * 3}qB23x")
_ACTION = Struct(f"<16s16s16s{_AMOUNT * 3}qBBBB4xd16x")

_Words: TypeAlias = tuple[int, int, int]
_SIGN = 1 << 31
_ABSENT: _Words = (0xFFFF_FFFF, 0, 0)
_ZERO: _Words = (0, 0, 0)

_NO_ID = bytes(16)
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


def _read(flags: int, low: int, high: int) -> Decimal:
    scale = flags >> 16 & 0xFF
    if flags & ~(_SIGN | 0xFF_0000) or scale > MAX_SCALE:
        raise FrameError(f"a word that is not the scale and the sign of an amount: {flags:#010x}")
    whole = high << 64 | low
    return build(-whole if flags & _SIGN else whole, scale)


def _read_all(words: Sequence[int]) -> Iterator[Decimal]:
    return (_read(*words[at : at + 3]) for at in range(0, len(words), 3))


def _write(value: Decimal) -> _Words:
    whole, scale = split(value)
    size = abs(whole)
    return scale << 16 | (_SIGN if whole < 0 else 0), size & 0xFFFF_FFFF_FFFF_FFFF, size >> 64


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
            ticker, opened, closed, *words = _CANDLE.unpack_from(self._frame, at)
            o, h, low, c = _read_all(words[:12])
            volume, quote, taker_base, taker_quote, trades = words[12:]
            candles[_text(ticker)] = Candle(
                _time(opened), _time(closed), o, h, low, c, volume, quote, trades, taker_base, taker_quote
            )
        return candles

    @cached_property
    def holdings(self) -> Mapping[str, Holding]:
        holdings = {}
        for at in range(self._holdings, self._orders, _HOLDING.size):
            asset, *words = _HOLDING.unpack_from(self._frame, at)
            holdings[_text(asset)] = Holding(*_read_all(words))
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
        assets, liabilities, equity, settled, unsettled = _read_all(fields[:15])
        level, call_level, normal_level, liquidation_level = fields[15:19]
        ladder = fields[19:27]
        count, margin_call, margin_account, liquidated, has_settlement = fields[27:]
        borrowings = {}
        for at in range(self._liabilities, self._indicators, _LIABILITY.size):
            asset, *words = _LIABILITY.unpack_from(self._frame, at)
            borrowings[_text(asset)] = Liability(*_read_all(words))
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
            settlement=Settlement(settled, unsettled) if has_settlement else None,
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
    identity, parent, group, ticker = fields[:4]
    quantity, filled, notional, fees = _read_all((*fields[4:7], *fields[13:22]))
    created, updated, expiry, side, kind, status, in_force, leverage = fields[22:]
    return Order(
        id=_text(identity),
        parent_id=_optional(parent),
        oco_group=_optional(group),
        ticker=_text(ticker),
        side=_SIDES[side],
        order_type=_order_type(kind, fields[7:10], fields[10:13]),
        quantity=quantity,
        status=_STATUSES[status],
        time_in_force=_TIMES_IN_FORCE[in_force] or GoodTillDate(_time(expiry)),
        created_at=_time(created),
        updated_at=_time(updated),
        filled_quantity=filled,
        filled_notional=notional,
        fees=fees,
        leverage=leverage if leverage >= 1.0 else 1.0,
    )


def _order_type(kind: int, trigger: _Words, limit: _Words) -> OrderType:
    match kind:
        case 0:
            return Market()
        case 1:
            return Limit(_read(*limit))
        case 2:
            return StopMarket(_read(*trigger))
        case 3:
            return StopLimit(_read(*trigger), _read(*limit))
        case 4:
            return TakeProfit(_read(*trigger))
        case 5:
            return StopLoss(_read(*trigger))
    raise FrameError(f"an order of the unknown type {kind}")


def read_fills(frame: bytes) -> tuple[Fill, ...]:
    """The executions the engine reports before a step."""
    if len(frame) < _HEADER.size:
        raise FrameError("fills without a header")
    count = _HEADER.unpack_from(frame)[0]
    if len(frame) != _HEADER.size + count * _FILL.size:
        raise FrameError(f"fills of {len(frame)} bytes, where the header says there are {count}")
    fills = []
    for order, parent, ticker, fee_asset, *words, at, side in _FILL.iter_unpack(memoryview(frame)[_HEADER.size :]):
        price, quantity, fee = _read_all(words)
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
            *_write(action.quantity),
            *trigger,
            *limit,
            expiry,
            _SUBMIT,
            _SIDES.index(action.side),
            kind,
            in_force,
            action.leverage,
        )
    kind = _CANCEL if isinstance(action, CancelOrder) else _CLOSE
    return _ACTION.pack(_bytes(action.order_id), _NO_ID, _NO_ID, *_ZERO, *_ABSENT, *_ABSENT, 0, kind, 0, 0, 0, 1.0)


def _type_fields(order_type: OrderType) -> tuple[int, _Words, _Words]:
    match order_type:
        case Market():
            return 0, _ABSENT, _ABSENT
        case Limit(price):
            return 1, _ABSENT, _write(price)
        case StopMarket(stop_price):
            return 2, _write(stop_price), _ABSENT
        case StopLimit(stop_price, limit_price):
            return 3, _write(stop_price), _write(limit_price)
        case TakeProfit(trigger_price):
            return 4, _write(trigger_price), _ABSENT
        case StopLoss(trigger_price):
            return 5, _write(trigger_price), _ABSENT


def _in_force_fields(in_force: TimeInForce | GoodTillDate) -> tuple[int, int]:
    if isinstance(in_force, GoodTillDate):
        return _GOOD_TILL_DATE, (in_force.until - _EPOCH) // _MICROSECOND
    return _TIMES_IN_FORCE.index(in_force), 0

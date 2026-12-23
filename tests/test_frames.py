# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The binary form of a step, against frames the Rust SDK recorded.

``tests/frames`` is a copy of that repository's ``frames``. Both sides read the same bytes, so a layout that moved on
one side fails here or there.
"""

from __future__ import annotations

import json
import struct
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from neurotrader import (
    CancelOrder,
    CloseOrder,
    GoodTillDate,
    Limit,
    Market,
    OrderStatus,
    Settlement,
    Side,
    StopLimit,
    StopLoss,
    StopMarket,
    TakeProfit,
    TimeInForce,
    buy,
    sell,
)
from neurotrader._frames import FrameError, FrameStep, read_fills, write_actions

FRAMES = Path(__file__).parent / "frames"


def recorded(name: str) -> tuple[bytes, Any]:
    return (FRAMES / f"{name}.bin").read_bytes(), json.loads((FRAMES / f"{name}.json").read_text("utf-8"))


def texts(*amounts: Decimal) -> list[str]:
    """As the recording writes them, so that a place that was lost shows."""
    return [format(value, "f") for value in amounts]


def microseconds(moment: datetime) -> int:
    return round((moment - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds() * 1_000_000)


def test_every_field_of_a_recorded_step() -> None:
    frame, expected = recorded("step_request")
    step = FrameStep(frame, 7, ["fast", "slow", "signal"], ())
    assert step.number == 7

    assert list(step.candles) == [candle["ticker"] for candle in expected["candles"]]
    for wire in expected["candles"]:
        candle = step.candle(wire["ticker"])
        assert candle is not None
        assert microseconds(candle.open_time) == wire["open_time_us"]
        assert microseconds(candle.close_time) == wire["close_time_us"]
        for field in ("open", "high", "low", "close"):
            assert texts(getattr(candle, field)) == [wire[field]], field
        for field in (
            "open_f64",
            "high_f64",
            "low_f64",
            "close_f64",
            "volume",
            "quote_asset_volume",
            "number_of_trades",
            "taker_buy_base_asset_volume",
            "taker_buy_quote_asset_volume",
        ):
            assert getattr(candle, field) == wire[field], field

    assert {asset: texts(holding.free, holding.frozen) for asset, holding in step.holdings.items()} == {
        wire["asset"]: [wire["free"], wire["frozen"]] for wire in expected["holdings"]
    }

    (order,), (wire,) = step.open_orders, expected["orders"]
    assert (order.id, order.parent_id, order.oco_group, order.ticker) == (
        wire["id"],
        wire["parent"],
        wire["oco_group"],
        wire["ticker"],
    )
    assert order.side is Side.SELL
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert order.order_type == StopLimit(Decimal(str(wire["trigger_price"])), Decimal(str(wire["limit_price"])))
    assert isinstance(order.time_in_force, GoodTillDate)
    assert microseconds(order.time_in_force.until) == wire["tif_expiry_us"]
    assert (microseconds(order.created_at), microseconds(order.updated_at)) == (wire["created_us"], wire["updated_us"])
    assert texts(order.quantity, order.filled_quantity, order.filled_notional, order.fees) == [
        wire["quantity"],
        wire["filled_quantity"],
        wire["filled_notional"],
        wire["fees"],
    ]
    assert order.leverage == wire["leverage"]

    account, wire = step.account, expected["account"]
    assert texts(account.assets, account.liabilities, account.equity) == [
        wire["assets"],
        wire["liabilities"],
        wire["equity"],
    ]
    assert account.margin_level == wire["margin_level"]
    assert account.settlement == Settlement(Decimal("2500.00"), Decimal("750.00"))
    assert account.margin_call is True
    assert account.liquidated is False
    assert account.terms is not None
    assert list(account.terms.leverage_levels) == wire["leverage_levels"]
    for field in ("margin_call_level", "normal_level", "liquidation_level"):
        assert getattr(account.terms, field) == wire[field], field
    assert {asset: texts(owed.borrowed, owed.interest) for asset, owed in account.borrowings.items()} == {
        wire["asset"]: [wire["borrowed"], wire["interest"]] for wire in expected["liabilities"]
    }

    values = [None if value == "NaN" else value for value in expected["indicators"]]
    assert [step.indicator(name) for name in ("fast", "slow", "signal")] == values


def test_a_step_with_nothing_in_it() -> None:
    step = FrameStep(recorded("step_request_empty")[0], 1, [], ())
    assert (step.candles, step.holdings, step.open_orders, step.fills, step.indicators) == ({}, {}, (), (), {})
    assert step.account.terms is None
    assert step.account.settlement is None
    assert step.account.margin_level is None


def test_the_recorded_fills() -> None:
    frame, expected = recorded("fills")
    fills = read_fills(frame)
    assert [
        {
            "order": fill.order_id,
            "parent": fill.parent_id,
            "ticker": fill.ticker,
            "side": [Side.BUY, Side.SELL].index(fill.side),
            "price": format(fill.price, "f"),
            "quantity": format(fill.quantity, "f"),
            "fee": format(fill.fee, "f"),
            "fee_asset": fill.fee_asset,
            "time_us": microseconds(fill.timestamp),
        }
        for fill in fills
    ] == expected["fills"]


ACTION = 136


def test_the_recorded_actions_are_written_byte_for_byte() -> None:
    frame, expected = recorded("step_reply")
    cancelled, placed, closed = expected["actions"]
    until = datetime.fromtimestamp(placed["tif_expiry_us"] / 1_000_000, UTC)
    order = sell(
        placed["ticker"],
        Decimal(str(placed["quantity"])),
        StopLimit(Decimal(str(placed["trigger_price"])), Decimal(str(placed["limit_price"]))),
        time_in_force=GoodTillDate(until),
        leverage=placed["leverage"],
    )
    written = write_actions([CancelOrder(cancelled["order_id"]), order, CloseOrder(closed["order_id"])])
    # The one thing the package has no way to say: an author cannot put an order in a group where one cancels the other.
    group = slice(16 + ACTION + 16, 16 + ACTION + 32)
    frame = frame[: group.start] + bytes(16) + frame[group.stop :]
    assert written == frame


def test_holding_still_is_an_empty_reply() -> None:
    assert write_actions([]) == bytes(16)


FOUR, FIVE = Decimal("4.0"), Decimal("5.00")


def amount_at(frame: bytes, at: int) -> Decimal | None:
    flags, low, high = struct.unpack_from("<IQI", frame, at)
    if flags == 0xFFFF_FFFF:
        return None
    assert not flags & 0x7F00_FFFF
    return Decimal((flags >> 31, tuple(map(int, str(high << 64 | low))), -(flags >> 16 & 0xFF)))


@pytest.mark.parametrize(
    ("order_type", "tag", "trigger", "limit"),
    [
        (Market(), 0, None, None),
        (Limit(FIVE), 1, None, FIVE),
        (StopMarket(FOUR), 2, FOUR, None),
        (StopLimit(FOUR, FIVE), 3, FOUR, FIVE),
        (TakeProfit(FIVE), 4, FIVE, None),
        (StopLoss(FOUR), 5, FOUR, None),
    ],
)
def test_every_order_type(order_type: Any, tag: int, trigger: Decimal | None, limit: Decimal | None) -> None:
    frame = write_actions([buy("10000000-0000-4000-8000-000000000001", 2, order_type)])
    assert [amount_at(frame, 16 + 48 + 16 * place) for place in range(3)] == [2, trigger, limit]
    assert frame[16 + 104 : 16 + 108] == bytes([1, 0, tag, 0])


@pytest.mark.parametrize(
    "text",
    [
        "1",
        "0.0001",
        "100.50",
        "79228162514264337593543950335",
        "7.9228162514264337593543950335",
        "18446744073709551616",
    ],
)
def test_an_amount_keeps_all_its_digits_and_places(text: str) -> None:
    frame = write_actions([buy("10000000-0000-4000-8000-000000000001", Decimal(text))])
    written = amount_at(frame, 16 + 48)
    assert written is not None
    assert texts(written) == [text]


@pytest.mark.parametrize("flags", [0xFFFF_FFFF, 29 << 16, 1, 1 << 24])
def test_a_word_that_is_no_scale_and_sign_is_an_error(flags: int) -> None:
    frame = bytearray(recorded("fills")[0])
    struct.pack_into("<I", frame, 16 + 64, flags)
    with pytest.raises(FrameError, match="amount"):
        read_fills(bytes(frame))


@pytest.mark.parametrize(
    ("in_force", "tag"),
    [
        (TimeInForce.GOOD_TILL_CANCELED, 0),
        (TimeInForce.IMMEDIATE_OR_CANCEL, 1),
        (TimeInForce.FILL_OR_KILL, 2),
        (TimeInForce.DAY, 4),
    ],
)
def test_every_time_in_force(in_force: TimeInForce, tag: int) -> None:
    frame = write_actions([buy("10000000-0000-4000-8000-000000000001", 2, time_in_force=in_force)])
    assert frame[16 + 107] == tag


def test_a_frame_of_the_wrong_length_is_an_error() -> None:
    frame, _ = recorded("step_request")
    for broken, columns in ((frame[:-8], 3), (frame, 2), (frame[:10], 3), (b"", 0)):
        with pytest.raises(FrameError):
            FrameStep(broken, 1, [str(column) for column in range(columns)], ())
    with pytest.raises(FrameError):
        read_fills(recorded("fills")[0][:-1])

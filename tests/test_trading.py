# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from conftest import step

import neurotrader as nt


@pytest.mark.parametrize(
    ("order_type", "wire"),
    [
        (nt.Market(), {"type": "market"}),
        (nt.Limit(Decimal("1.50")), {"type": "limit", "price": "1.50"}),
        (nt.StopMarket(Decimal(2)), {"type": "stop_market", "stop_price": "2"}),
        (nt.StopLimit(Decimal(2), Decimal(3)), {"type": "stop_limit", "stop_price": "2", "limit_price": "3"}),
        (nt.TakeProfit(Decimal(4)), {"type": "take_profit", "trigger_price": "4"}),
        (nt.StopLoss(Decimal(5)), {"type": "stop_loss", "trigger_price": "5"}),
    ],
)
def test_every_order_type_is_written_as_the_protocol_names_it(
    ticker: nt.Ticker, order_type: nt.OrderType, wire: dict[str, Any]
) -> None:
    order = nt.sell(ticker, Decimal("2.00"), order_type).to_wire()["order"]
    assert order == {
        "ticker": ticker.id,
        "side": "sell",
        "order_type": wire,
        "quantity": "2.00",
        "time_in_force": {"type": "good_till_canceled"},
        "leverage": 1.0,
    }


def test_a_date_travels_with_its_time_zone(ticker: nt.Ticker) -> None:
    until = nt.GoodTillDate(datetime(2026, 10, 10, tzinfo=UTC))
    order = nt.buy(ticker, 1, time_in_force=until, leverage=3).to_wire()["order"]
    assert order["time_in_force"] == {"type": "good_till_date", "until": "2026-10-10T00:00:00+00:00"}
    assert order["leverage"] == 3.0
    with pytest.raises(ValueError, match="time zone"):
        nt.GoodTillDate(datetime(2026, 10, 10))


@pytest.mark.parametrize(
    ("quantity", "message"),
    [
        ("0", "quantity must be above zero"),
        ("-1", "quantity must be above zero"),
        ("NaN", "does not fit"),
        ("Infinity", "does not fit"),
        ("1E+29", "does not fit"),
        ("1E+999999", "does not fit"),
        ("79228162514264337593543950336", "does not fit"),
        ("1E-29", "does not fit"),
        ("0.12345678901234567890123456789", "does not fit"),
    ],
)
def test_a_quantity_that_is_no_amount_fails_where_the_order_is_made(
    ticker: nt.Ticker, quantity: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        nt.buy(ticker, Decimal(quantity))


@pytest.mark.parametrize(
    ("quantity", "written"),
    [
        ("1E+3", "1000"),
        ("1.10", "1.10"),
        ("0.0000000000000000000000000001", "0.0000000000000000000000000001"),
        # More zeros than an amount has places for, and none of them lost says anything.
        ("1.50000000000000000000000000000000", "1.5000000000000000000000000000"),
        ("100.00000000000000000000000000000", "100.00000000000000000000000000"),
    ],
)
def test_a_quantity_leaves_as_plain_text(ticker: nt.Ticker, quantity: str, written: str) -> None:
    assert nt.buy(ticker, Decimal(quantity)).to_wire()["order"]["quantity"] == written


def test_a_float_is_not_an_amount(ticker: nt.Ticker) -> None:
    with pytest.raises(TypeError, match=r"quantity must be a Decimal, not the float 0\.1.*from_f64"):
        nt.buy(ticker, 0.1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="price must be a Decimal"):
        nt.Limit(100.0)  # type: ignore[arg-type]


def test_prices_leverage_and_types_are_checked_too(ticker: nt.Ticker) -> None:
    with pytest.raises(ValueError, match="price"):
        nt.Limit(Decimal(0))
    with pytest.raises(ValueError, match="leverage"):
        nt.buy(ticker, 1, leverage=0.5)
    with pytest.raises(TypeError, match="order_type"):
        nt.buy(ticker, 1, 100)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="quantity"):
        nt.buy(ticker, "1")  # type: ignore[arg-type]


def test_an_order_is_read_back_whole() -> None:
    order = nt.Order.from_wire(
        {
            "id": "o",
            "parent_id": None,
            "oco_group": None,
            "ticker": "t",
            "side": "buy",
            "order_type": {"type": "stop_limit", "stop_price": "2.0", "limit_price": "3.0"},
            "quantity": "1.0",
            "status": "partially_filled",
            "time_in_force": {"type": "good_till_date", "until": "2026-10-10T00:00:00Z"},
            "created_at": "2026-10-09T14:00:00.123456Z",
            "updated_at": "2026-10-09T14:00:00Z",
            "filled": {"quantity": "0.3", "notional": "0.6", "fees": "0.1"},
            "leverage": 2.0,
        }
    )
    assert order.order_type == nt.StopLimit(Decimal(2), Decimal(3))
    assert order.time_in_force == nt.GoodTillDate(datetime(2026, 10, 10, tzinfo=UTC))
    assert (order.status, order.filled_quantity) == (nt.OrderStatus.PARTIALLY_FILLED, Decimal("0.3"))
    assert (order.remaining_quantity, order.average_fill_price) == (Decimal("0.7"), 2.0)
    assert nt.cancel(order).to_wire() == {"type": "cancel_order", "order_id": "o"}
    assert nt.close("o").to_wire() == {"type": "close_order", "order_id": "o"}


def test_an_amount_that_is_no_text_is_an_error() -> None:
    for value in (1.0, 1, None, "1e3", "NaN", "", " 1", "\u0661", "0.00000000000000000000000000001"):
        with pytest.raises(ValueError, match="amount"):
            nt.Holding.from_wire({"free": value, "frozen": "0"})


def test_the_sums_are_exact() -> None:
    large = Decimal("79228162514264337593543950.334")
    assert nt.Holding(large, Decimal("0.001")).total == Decimal("79228162514264337593543950.335")
    assert nt.Liability(Decimal("0.1"), Decimal("0.2")).total == Decimal("0.3")


def test_what_an_account_can_borrow() -> None:
    wire = {
        **step(1)["account"],
        "liabilities": "100.5",
        "terms": {
            "leverage_levels": [2.0, 3.3],
            "margin_call_level": 1.3,
            "normal_level": 1.5,
            "liquidation_level": 1.1,
        },
    }
    account = nt.Account.from_wire(wire)
    assert account.borrowing_capacity(3.3) == Decimal("2199.5")
    assert account.borrowing_capacity(2.0) == Decimal("899.5")
    assert [account.borrowing_capacity(level) for level in (1.0, 5.0)] == [0, 0]
    assert nt.Account.from_wire({**wire, "terms": None}).borrowing_capacity(2.0) == 0
    assert nt.Account.from_wire({**wire, "liabilities": "5000"}).borrowing_capacity(2.0) == 0
    assert account.liability("nothing").total == 0

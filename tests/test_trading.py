# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

import neurotrader as nt


@pytest.mark.parametrize(
    ("order_type", "wire"),
    [
        (nt.Market(), {"type": "market"}),
        (nt.Limit(1), {"type": "limit", "price": 1.0}),
        (nt.StopMarket(2), {"type": "stop_market", "stop_price": 2.0}),
        (nt.StopLimit(2, 3), {"type": "stop_limit", "stop_price": 2.0, "limit_price": 3.0}),
        (nt.TakeProfit(4), {"type": "take_profit", "trigger_price": 4.0}),
        (nt.StopLoss(5), {"type": "stop_loss", "trigger_price": 5.0}),
    ],
)
def test_every_order_type_is_written_as_the_protocol_names_it(
    ticker: nt.Ticker, order_type: nt.OrderType, wire: dict[str, Any]
) -> None:
    order = nt.sell(ticker, 2, order_type).to_wire()["order"]
    assert order == {
        "ticker": ticker.id,
        "side": "sell",
        "order_type": wire,
        "quantity": 2.0,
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


@pytest.mark.parametrize("quantity", [0, -1, float("nan"), float("inf")])
def test_a_quantity_that_is_no_amount_fails_where_the_order_is_made(ticker: nt.Ticker, quantity: float) -> None:
    with pytest.raises(ValueError, match="quantity must be a finite number above zero"):
        nt.buy(ticker, quantity)


def test_prices_leverage_and_types_are_checked_too(ticker: nt.Ticker) -> None:
    with pytest.raises(ValueError, match="price"):
        nt.Limit(float("nan"))
    with pytest.raises(ValueError, match="leverage"):
        nt.buy(ticker, 1, leverage=0.5)
    with pytest.raises(TypeError, match="order_type"):
        nt.buy(ticker, 1, 100.0)  # type: ignore[arg-type]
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
            "order_type": {"type": "stop_limit", "stop_price": 2.0, "limit_price": 3.0},
            "quantity": 1.0,
            "status": "partially_filled",
            "time_in_force": {"type": "good_till_date", "until": "2026-10-10T00:00:00Z"},
            "created_at": "2026-10-09T14:00:00.123456Z",
            "updated_at": "2026-10-09T14:00:00Z",
            "filled": {"quantity": 0.5, "notional": 1.0, "fees": 0.1},
            "leverage": 2.0,
        }
    )
    assert order.order_type == nt.StopLimit(2.0, 3.0)
    assert order.time_in_force == nt.GoodTillDate(datetime(2026, 10, 10, tzinfo=UTC))
    assert (order.status, order.filled_quantity) == (nt.OrderStatus.PARTIALLY_FILLED, 0.5)
    assert nt.cancel(order).to_wire() == {"type": "cancel_order", "order_id": "o"}
    assert nt.close("o").to_wire() == {"type": "close_order", "order_id": "o"}

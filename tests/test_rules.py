# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The exact operations. The cases are those of the Rust SDK, so that both give the same answers."""

from __future__ import annotations

import decimal
import pickle
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from neurotrader import FinerTick, InstrumentRules, Rounding, RulesError

D = Decimal

BTCUSDT = InstrumentRules.from_wire(
    {
        "price_tick": "0.01",
        "price_min": "0.01",
        "price_max": "1000000",
        "quantity_step": "0.00001",
        "quantity_min": "0.00001",
        "quantity_max": "9000",
        "notional_min": "5",
        "notional_max": "9000000",
        "notional_applies_to_market": True,
        "base_places": 8,
        "quote_places": 8,
    }
)
STOCK = InstrumentRules(price_tick=D("0.01"), price_tick_below=FinerTick(D(1), D("0.0001")), quantity_step=D(1))
NONE = InstrumentRules()


def test_the_two_cases_of_the_report() -> None:
    assert BTCUSDT.floor_quantity(D("0.0001999999999")) == D("0.00019")
    assert BTCUSDT.floor_quantity(D("0.00029")) == D("0.00029")
    assert BTCUSDT.sellable(D("0.00029"), D(50600)) == D("0.00029")
    assert str(BTCUSDT.price(50599.99999999999, Rounding.NEAREST)) == "50600.00"
    # The stop of the report, computed as its author did.
    assert BTCUSDT.price(55_000.0 * (1.0 - 2.0 * (1.0 - 48_000.0 / 50_000.0)), Rounding.NEAREST) == 50600


@pytest.mark.parametrize(
    ("rules", "value", "rounding", "expected"),
    [
        (BTCUSDT, D("50000.005"), Rounding.DOWN, "50000.00"),
        (BTCUSDT, D("50000.005"), Rounding.UP, "50000.01"),
        (BTCUSDT, D("50000.005"), Rounding.NEAREST, "50000.01"),
        (BTCUSDT, D("50000.01"), Rounding.UP, "50000.01"),
        (BTCUSDT, 50000.004, Rounding.NEAREST, "50000.00"),
        (BTCUSDT, 50000, Rounding.NEAREST, "50000.00"),
        (BTCUSDT, D("-0.005"), Rounding.NEAREST, "-0.01"),
        (BTCUSDT, D("-0.005"), Rounding.DOWN, "-0.01"),
        (BTCUSDT, D("-0.005"), Rounding.UP, "0.00"),
        (STOCK, D("0.12345"), Rounding.DOWN, "0.1234"),
        (STOCK, D("1.2345"), Rounding.DOWN, "1.23"),
        (STOCK, D("0.99996"), Rounding.UP, "1.0000"),
    ],
)
def test_a_price_goes_to_the_tick_in_the_direction_named(
    rules: InstrumentRules, value: Decimal | float, rounding: Rounding, expected: str
) -> None:
    assert str(rules.price(value, rounding)) == expected


def test_what_is_on_the_tick() -> None:
    assert BTCUSDT.is_on_tick(D("50000.01"))
    assert not BTCUSDT.is_on_tick(D("50000.005"))
    assert STOCK.is_on_tick(D("0.9999"))
    assert not STOCK.is_on_tick(D("1.0001"))
    assert (STOCK.tick_at(D("0.99")), STOCK.tick_at(D(1))) == (D("0.0001"), D("0.01"))
    assert STOCK.floor_quantity(D("12.9")) == 12


@pytest.mark.parametrize(
    ("balance", "expected"),
    [("0.000009", None), ("0.00009999", None), ("0.0001", "0.0001"), ("9500.123456789", "9000"), ("0", None)],
)
def test_dust_is_not_sellable(balance: str, expected: str | None) -> None:
    assert BTCUSDT.sellable(D(balance), D(50000)) == (None if expected is None else D(expected))


@pytest.mark.parametrize(
    ("cash", "price", "expected"),
    [("1000", "50000", "0.02"), ("1000", "50600.01", "0.01976"), ("4.99", "50000", None), ("-1", "50000", None)],
)
def test_what_cash_affords(cash: str, price: str, expected: str | None) -> None:
    assert BTCUSDT.affordable(D(cash), D(price)) == (None if expected is None else D(expected))


@pytest.mark.parametrize(
    ("cash", "price"),
    [
        ("1000", "3"),
        ("0.07", "0.007"),
        ("123456.789", "0.123456789"),
        ("99999.99999999", "33333.33333333"),
    ],
)
def test_what_cash_affords_is_the_largest_quantity_it_pays_for(cash: str, price: str) -> None:
    step = D("0.00001")
    quantity = InstrumentRules(quantity_step=step).affordable(D(cash), D(price))
    assert quantity is not None
    assert Fraction(quantity) * Fraction(D(price)) <= Fraction(D(cash))
    assert (Fraction(quantity) + Fraction(step)) * Fraction(D(price)) > Fraction(D(cash))


def test_the_notional_is_the_exact_product() -> None:
    assert NONE.notional(D("1.5"), D(10)) == 15
    # 30 digits, which the 28 of the usual context would round.
    assert str(NONE.notional(D("1.00000000000001"), D("1.00000000000001"))) == "1.0000000000000200000000000001"
    with pytest.raises(RulesError, match="does not fit"):
        NONE.notional(D("0.000000000000001"), D("0.00000000000001"))


@pytest.mark.parametrize(
    ("operation", "reason"),
    [
        (lambda: NONE.price(D(1), Rounding.DOWN), "no_tick"),
        (lambda: NONE.is_on_tick(D(1)), "no_tick"),
        (lambda: NONE.floor_quantity(D(1)), "no_step"),
        (lambda: NONE.sellable(D(1), D(1)), "no_step"),
        (lambda: NONE.affordable(D(1), D(1)), "no_step"),
        (lambda: BTCUSDT.affordable(D(1), D(0)), "price_not_positive"),
        (lambda: BTCUSDT.price(float("nan"), Rounding.DOWN), "not_a_number"),
        (lambda: BTCUSDT.price(1e-300, Rounding.DOWN), "not_a_number"),
        (lambda: InstrumentRules(quantity_step=D(0)).floor_quantity(D(1)), "overflow"),
        (lambda: InstrumentRules(quantity_step=D(1)).affordable(D(10) ** 28, D("0.001")), "overflow"),
    ],
)
def test_an_operation_without_an_answer_says_why(operation: Callable[[], Any], reason: str) -> None:
    with pytest.raises(RulesError) as raised:
        operation()
    assert raised.value.reason == reason
    assert pickle.loads(pickle.dumps(raised.value)).reason == reason


def test_a_float_is_only_ever_a_price_to_be_rounded() -> None:
    with pytest.raises(TypeError, match="quantity must be"):
        BTCUSDT.sellable(0.1, D(1))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="cash"):
        BTCUSDT.affordable(0.1, D(1))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="sideways"):
        BTCUSDT.price(D(1), "sideways")  # type: ignore[arg-type]


def test_the_context_of_the_author_changes_nothing() -> None:
    def answers() -> list[Any]:
        return [
            BTCUSDT.floor_quantity(D("1234567.123456789")),
            BTCUSDT.price(D("123456.785"), Rounding.NEAREST),
            BTCUSDT.affordable(D("123456.789"), D("12.3456789")),
            BTCUSDT.sellable(D("1234.567891234"), D("50600.01")),
            BTCUSDT.is_on_tick(D("123456.78")),
            NONE.notional(D("1234.56789"), D("9876.54321")),
        ]

    expected = answers()
    with decimal.localcontext() as context:
        context.prec, context.rounding = 2, decimal.ROUND_UP
        context.traps[decimal.Inexact] = True
        assert answers() == expected

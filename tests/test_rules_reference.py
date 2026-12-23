# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The operations on the rules of an instrument, against the cases every SDK is held to.

``tests/frames/rules.json`` is a copy of the Rust SDK's ``frames/rules.json``. A script there writes it from the
definitions of the operations and uses nothing of an SDK. The Rust and C++ packages read the same file, so the three
give one answer. An answer is compared as text, so the places of an amount are part of it.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from neurotrader import InstrumentRules, Rounding, RulesError

_DOCUMENT = json.loads((Path(__file__).parent / "frames" / "rules.json").read_text(encoding="ascii"))
_INSTRUMENTS = {name: InstrumentRules.from_wire(wire) for name, wire in _DOCUMENT["instruments"].items()}
_CASES: list[dict[str, Any]] = _DOCUMENT["cases"]


def _text(amount: Decimal | None) -> str | None:
    return None if amount is None else format(amount, "f")


def _answer(rules: InstrumentRules, case: dict[str, Any]) -> Any:
    operation = case["operation"]
    if operation == "floor_quantity":
        return _text(rules.floor_quantity(Decimal(case["quantity"])))
    if operation == "price":
        value = case["value_f64"] if "value_f64" in case else Decimal(case["value"])
        return _text(rules.price(value, Rounding(case["rounding"])))
    if operation == "is_on_tick":
        return rules.is_on_tick(Decimal(case["price"]))
    if operation == "notional":
        return _text(rules.notional(Decimal(case["quantity"]), Decimal(case["price"])))
    if operation == "sellable":
        return _text(rules.sellable(Decimal(case["balance"]), Decimal(case["price"])))
    if operation == "affordable":
        return _text(rules.affordable(Decimal(case["cash"]), Decimal(case["price"])))
    raise AssertionError(f"{operation} is not an operation of the rules")


def test_the_file_is_whole() -> None:
    assert len(_CASES) > 100


@pytest.mark.parametrize("case", _CASES, ids=lambda case: json.dumps(case))
def test_a_case_has_the_answer_the_definition_gives(case: dict[str, Any]) -> None:
    rules = _INSTRUMENTS[case["instrument"]]
    if "error" in case:
        with pytest.raises(RulesError) as refused:
            _answer(rules, case)
        assert refused.value.reason == case["error"]
    else:
        assert _answer(rules, case) == case["result"]

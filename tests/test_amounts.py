# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The two conversions between a float and an amount, and that there is no third."""

from __future__ import annotations

import ast
from decimal import Decimal, FloatOperation
from pathlib import Path

import pytest

import neurotrader as nt

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (0.1, "0.1"),
        (0.1 + 0.2, "0.30000000000000004"),
        (50599.99999999999, "50599.99999999999"),
        (1e-7, "0.0000001"),
        (1e22, "10000000000000000000000"),
        (-2.5, "-2.5"),
    ],
)
def test_a_float_becomes_the_number_it_is_printed_as(number: float, expected: str) -> None:
    assert format(nt.from_f64(number), "f") == expected
    assert nt.to_f64(nt.from_f64(number)) == number


@pytest.mark.parametrize("number", [float("nan"), float("inf"), 1e30, 1e-30, 1e300, 5e-324])
def test_a_float_that_is_no_amount_is_an_error(number: float) -> None:
    with pytest.raises(ValueError, match=r"decimal form|does not fit"):
        nt.from_f64(number)


def test_only_a_number_is_converted() -> None:
    for value in ("0.1", True, None, Decimal(1)):
        with pytest.raises(TypeError):
            nt.from_f64(value)  # type: ignore[arg-type]


def test_a_decimal_of_a_float_is_an_error_in_these_tests() -> None:
    with pytest.raises(FloatOperation):
        Decimal(0.1)  # noqa: RUF032


def unsafe(source: str) -> list[int]:
    """The lines that make a ``Decimal`` of what is not plainly text, an integer or the ``repr`` of a float."""
    lines: list[int] = []

    def visit(node: ast.AST, known: frozenset[str]) -> None:
        if isinstance(node, ast.FunctionDef):
            arguments = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
            known = frozenset(
                a.arg for a in arguments if isinstance(a.annotation, ast.Name) and a.annotation.id == "str"
            )
        if isinstance(node, ast.Attribute) and node.attr in (
            "from_float",
            "create_decimal",
            "create_decimal_from_float",
        ):
            lines.append(node.lineno)
        if isinstance(node, ast.Call) and "Decimal" in (getattr(node.func, "id", ""), getattr(node.func, "attr", "")):
            match node.args:
                case [ast.Constant(value=str() | int())]:
                    pass
                case [ast.Call(func=ast.Name(id="repr"))]:
                    pass
                case [ast.Name(id=name)] if name in known:
                    pass
                case _:
                    lines.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, known)

    visit(ast.parse(source), frozenset())
    return lines


def test_no_decimal_is_made_of_a_float() -> None:
    files = [path for folder in ("src", "examples") for path in (ROOT / folder).rglob("*.py")]
    assert len(files) > 10
    assert {str(path): found for path in files if (found := unsafe(path.read_text("utf-8")))} == {}


def test_the_search_finds_one() -> None:
    for source in ("Decimal(0.1)", "Decimal(x)", "decimal.Decimal(x)", "Decimal(float(x))", "Decimal.from_float(x)"):
        assert unsafe(source) == [1], source
    assert unsafe("def read(x: float): return Decimal(x)") == [1]
    assert unsafe("def read(x: str): return Decimal(x)\nDecimal('0.1'); Decimal(1); Decimal(repr(x))") == []

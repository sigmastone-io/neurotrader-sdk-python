# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Amounts: a price, a quantity, a balance or a fee, as the ``decimal.Decimal`` an author gets and sends.

An amount is a whole number of 96 bits and a scale from 0 to 28, which is what the engine and the other SDKs hold. A
``Decimal`` can hold more than that, so everything an author sends passes :func:`amount`, which refuses what does not
fit and never rounds it.

The operators of ``Decimal`` round to the precision of the current context, 28 digits unless the author changed it, and
an amount can have 29. The arithmetic of this package is therefore done on whole numbers, and gives the same answer
under every context.
"""

from __future__ import annotations

import math
import operator
import re
from decimal import Context, Decimal
from functools import lru_cache
from typing import Any

MAX_SCALE = 28
MAX_WHOLE = 2**96 - 1

# Wide enough for every amount, so that nothing made with it is ever rounded.
_WIDE = Context(prec=60)

# ASCII digits in plain notation, which is all that the engine writes and reads.
_PLAIN = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")


def from_f64(value: float) -> Decimal:
    """The shortest decimal that reads back as the same float, which is the number a person sees when it is printed.

    ``from_f64(0.1)`` is ``Decimal("0.1")``, where ``Decimal(0.1)`` has 55 decimal places. Raises :class:`ValueError`
    for a value that is not a finite number, or that is too large or too fine for an amount.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"from_f64 converts a float, not {value!r}")
    # float() first, because a NumPy number has a repr of its own.
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{number} has no decimal form")
    return amount("the number", Decimal(repr(number)))


def to_f64(value: Decimal) -> float:
    """The float nearest to ``value``, for an indicator or a statistic. It is what ``float(value)`` gives."""
    return float(value)


def make(whole: int, scale: int) -> Decimal | None:
    """``whole`` with ``scale`` decimal places, or ``None`` if no amount has that value.

    The places are kept where they fit. Zeros at the end are dropped only as far as they have to be.
    """
    if scale < 0:
        whole, scale = whole * 10**-scale, 0
    while scale > MAX_SCALE or (scale > 0 and abs(whole) > MAX_WHOLE):
        whole, rest = divmod(whole, 10)
        if rest:
            return None
        scale -= 1
    if abs(whole) > MAX_WHOLE:
        return None
    return build(whole, scale)


def build(whole: int, scale: int) -> Decimal:
    """The same for a number that is known to fit."""
    return _WIDE.scaleb(whole, -scale)


def split(value: Decimal) -> tuple[int, int]:
    """The whole number, with its sign, and the scale of an amount. The opposite of :func:`build`."""
    sign, digits, exponent = value.as_tuple()
    assert isinstance(exponent, int)
    whole = int("".join(map(str, digits)))
    return (-whole if sign else whole), -exponent


def amount(name: str, value: Any) -> Decimal:
    """``value`` as an amount, or an error on the author's own line that says what is wrong with it."""
    if isinstance(value, Decimal):
        # Far outside what fits, and refused before 10 is raised to it.
        if not value.is_finite() or (value and abs(value.adjusted()) > 100):
            raise ValueError(f"{name} does not fit in an amount: {value}")
        whole, scale = split(value) if value else (0, min(max(-_exponent(value), 0), MAX_SCALE))
        made = make(whole, scale)
        if made is None:
            raise ValueError(
                f"{name} does not fit in an amount, which has at most {MAX_SCALE} decimal places and 28 digits: "
                f"{value}. The rules of the instrument round it, as in rules.floor_quantity(...)"
            )
        return made
    if isinstance(value, float):
        raise TypeError(
            f"{name} must be a Decimal, not the float {value!r}. The rules of the instrument make a price of a float, "
            "and from_f64(...) converts any other"
        )
    if isinstance(value, (bool, str)):
        raise TypeError(f"{name} must be a Decimal, not {value!r}")
    try:
        whole = operator.index(value)
    except TypeError:
        raise TypeError(f"{name} must be a Decimal, not {value!r}") from None
    made = make(whole, 0)
    if made is None:
        raise ValueError(f"{name} does not fit in an amount: {whole}")
    return made


def _exponent(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    assert isinstance(exponent, int)
    return exponent


def positive(name: str, value: Any) -> Decimal:
    """An amount above zero."""
    made = amount(name, value)
    if made <= 0:
        raise ValueError(f"{name} must be above zero, not {made}")
    return made


# The amounts of the wire. Both directions are text, because a JSON number is a float to most readers.


@lru_cache(maxsize=1024)
def _parse(text: str) -> Decimal:
    if not _PLAIN.fullmatch(text):
        raise ValueError(f"not an amount: {text!r}")
    return amount("an amount", Decimal(text))


def read(value: Any) -> Decimal:
    """An amount out of a JSON document, where it is text."""
    if not isinstance(value, str):
        raise ValueError(f"an amount must be text, not {value!r}")
    return _parse(value)


def write(value: Decimal) -> str:
    """An amount as text, in plain notation and with its places."""
    return format(value, "f")


# Exact arithmetic, for the few sums this package makes itself.


def aligned(a: Decimal, b: Decimal) -> tuple[int, int, int]:
    """Both as whole numbers of the same scale, and that scale."""
    (first, first_scale), (second, second_scale) = split(a), split(b)
    scale = max(first_scale, second_scale)
    return first * 10 ** (scale - first_scale), second * 10 ** (scale - second_scale), scale


def _fitting(whole: int, scale: int) -> Decimal:
    made = make(whole, scale)
    if made is None:
        raise OverflowError("the result does not fit in an amount")
    return made


def add(a: Decimal, b: Decimal) -> Decimal:
    first, second, scale = aligned(a, b)
    return _fitting(first + second, scale)


def subtract(a: Decimal, b: Decimal) -> Decimal:
    first, second, scale = aligned(a, b)
    return _fitting(first - second, scale)


def multiply(a: Decimal, b: Decimal) -> Decimal:
    (first, first_scale), (second, second_scale) = split(a), split(b)
    return _fitting(first * second, first_scale + second_scale)

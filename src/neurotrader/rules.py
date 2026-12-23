# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The rules a venue holds the orders of one instrument to, and the operations an algorithm sizes an order with.

A venue publishes a tick for prices, a step for quantities, and the smallest order it takes. It refuses an order that
breaks one of them. An algorithm reads the rules of an instrument from ``self.rules(ticker)``.

The operations have the names and the definitions of the Rust SDK. They are computed on whole numbers, so they are
exact, and the context of the ``decimal`` module does not change them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, TypeAlias

from ._amounts import aligned, amount, from_f64, make, multiply, read, split

Reason: TypeAlias = Literal["no_tick", "no_step", "not_a_number", "price_not_positive", "overflow"]

_MESSAGES: dict[Reason, str] = {
    "no_tick": "the instrument has no price tick",
    "no_step": "the instrument has no quantity step",
    "not_a_number": "the value has no decimal form",
    "price_not_positive": "a price must be above zero",
    "overflow": "the result does not fit in a decimal",
}


class RulesError(ValueError):
    """An operation on an instrument has no answer. ``reason`` is a word that does not change, for a program."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(_MESSAGES[reason])
        self.reason: Reason = reason

    def __reduce__(self) -> tuple[type[RulesError], tuple[Reason]]:
        return type(self), (self.reason,)


class Rounding(StrEnum):
    """Which multiple of a tick a price goes to."""

    DOWN = "down"
    """The multiple that is not above the value."""

    UP = "up"
    """The multiple that is not below the value."""

    NEAREST = "nearest"
    """The closest multiple. A value half way between two goes to the one further from zero."""


@dataclass(frozen=True, slots=True)
class FinerTick:
    """The finer tick of a low price. US stocks move in cents from one dollar up, and in hundredths of a cent below."""

    below: Decimal
    """The price below which the finer tick applies."""

    tick: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "below", amount("below", self.below))
        object.__setattr__(self, "tick", amount("tick", self.tick))


_AMOUNTS = (
    "price_tick",
    "price_min",
    "price_max",
    "quantity_step",
    "quantity_min",
    "quantity_max",
    "notional_min",
    "notional_max",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentRules:
    """The rules of one instrument, as its venue publishes them.

    A value the venue did not publish is ``None``, and nothing is assumed for it. An operation that needs a tick or a
    step the instrument does not have raises :class:`RulesError`. ``InstrumentRules()`` is an instrument without rules.
    """

    price_tick: Decimal | None = None
    """The price of an order must be a multiple of this."""

    price_tick_below: FinerTick | None = None
    """The tick of a low price, where the venue has another one for it."""

    price_min: Decimal | None = None
    price_max: Decimal | None = None

    quantity_step: Decimal | None = None
    """The quantity of an order must be a multiple of this."""

    quantity_min: Decimal | None = None
    quantity_max: Decimal | None = None

    notional_min: Decimal | None = None
    """The smallest price times quantity of an order."""

    notional_max: Decimal | None = None

    notional_applies_to_market: bool = False
    """Whether the smallest notional holds for a market order too, which is judged at the last price."""

    base_places: int | None = None
    """How many decimal places a balance of the base asset has."""

    quote_places: int | None = None
    """How many decimal places a balance of the quote asset has."""

    def __post_init__(self) -> None:
        for name in _AMOUNTS:
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, amount(name, value))

    @classmethod
    def from_wire(cls, wire: Mapping[str, Any]) -> InstrumentRules:
        finer = wire.get("price_tick_below")
        given: dict[str, Any] = {name: read(wire[name]) for name in _AMOUNTS if wire.get(name) is not None}
        return cls(
            **given,
            price_tick_below=None if finer is None else FinerTick(read(finer["below"]), read(finer["tick"])),
            notional_applies_to_market=wire.get("notional_applies_to_market", False),
            base_places=wire.get("base_places"),
            quote_places=wire.get("quote_places"),
        )

    @property
    def is_empty(self) -> bool:
        """Whether the venue published neither a tick nor a step."""
        return self.price_tick is None and self.quantity_step is None

    def tick_at(self, price: Decimal) -> Decimal:
        """The tick that applies at ``price``: the finer one below its threshold, the ordinary one from there up."""
        price, finer = amount("price", price), self.price_tick_below
        if finer is not None and price < finer.below:
            return finer.tick
        if self.price_tick is None:
            raise RulesError("no_tick")
        return self.price_tick

    def floor_quantity(self, quantity: Decimal) -> Decimal:
        """The largest multiple of the step that is not above ``quantity``.

        A quantity is never rounded up. A buy then never spends more than was meant, and a sell never delivers more
        than is held.
        """
        return _to_multiple(amount("quantity", quantity), self._step(), Rounding.DOWN)

    def price(self, value: Decimal | float, rounding: Rounding) -> Decimal:
        """The multiple of the tick at ``value``, in the direction given.

        This is how a value that came from an indicator or from a division becomes the price of an order, and the one
        operation that takes a float: ``rules.price(50599.99999999999, Rounding.NEAREST)`` is ``50600.00`` on a tick
        of 0.01. The broker refuses a price that is off the tick and never moves one, so the direction is chosen here.
        """
        rounding = Rounding(rounding)
        if isinstance(value, float):
            try:
                value = from_f64(value)
            except ValueError:
                raise RulesError("not_a_number") from None
        value = amount("value", value)
        return _to_multiple(value, self.tick_at(value), rounding)

    def is_on_tick(self, price: Decimal) -> bool:
        """Whether ``price`` is a multiple of the tick that applies at it."""
        price = amount("price", price)
        whole, tick, _ = aligned(price, self.tick_at(price))
        return tick > 0 and whole % tick == 0

    def notional(self, quantity: Decimal, price: Decimal) -> Decimal:
        """The exact product of a quantity and a price."""
        try:
            return multiply(amount("quantity", quantity), amount("price", price))
        except OverflowError:
            raise RulesError("overflow") from None

    def sellable(self, balance: Decimal, price: Decimal) -> Decimal | None:
        """What one order can sell of ``balance`` at ``price``: the balance floored to the step, and at most the largest
        quantity.

        This is the answer to "sell everything". ``None`` says that the venue takes no order this small, because it is
        under the smallest quantity or the smallest notional. What is left under one step stays in the account.
        """
        price = amount("price", price)
        return self._orderable(self._capped(self.floor_quantity(balance)), price)

    def affordable(self, cash: Decimal, price: Decimal) -> Decimal | None:
        """The largest quantity on the step whose cost at ``price`` is not above ``cash``, and at most the largest
        quantity. ``None`` says that the venue takes no order this small.

        A fee is not in this figure. An algorithm that buys with everything keeps a margin for it.
        """
        cash, price = amount("cash", cash), amount("price", price)
        if price <= 0:
            raise RulesError("price_not_positive")
        step = self._step()
        (money, money_scale), (cost, cost_scale), (unit, unit_scale) = split(cash), split(price), split(step)
        if unit <= 0:
            raise RulesError("overflow")
        # The number of whole steps in cash / (price * step), with every scale brought to the same side.
        steps = money * 10 ** (cost_scale + unit_scale) // (cost * unit * 10**money_scale)
        return self._orderable(self._capped(_fitting(steps * unit, unit_scale)), price)

    def _step(self) -> Decimal:
        if self.quantity_step is None:
            raise RulesError("no_step")
        return self.quantity_step

    def _capped(self, quantity: Decimal) -> Decimal:
        if self.quantity_max is not None and quantity > self.quantity_max:
            return self.floor_quantity(self.quantity_max)
        return quantity

    def _orderable(self, quantity: Decimal, price: Decimal) -> Decimal | None:
        if quantity <= 0 or (self.quantity_min is not None and quantity < self.quantity_min):
            return None
        if self.notional_min is not None:
            # Compared as whole numbers, because the exact product can have more places than an amount.
            (units, units_scale), (cost, cost_scale), (least, least_scale) = map(
                split, (quantity, price, self.notional_min)
            )
            if units * cost * 10**least_scale < least * 10 ** (units_scale + cost_scale):
                return None
        return quantity


NO_RULES = InstrumentRules()


def read_rules(wire: Mapping[str, Any]) -> dict[str, InstrumentRules]:
    """The rules of every instrument by ticker id, as the engine sends them with ``setup``."""
    return {ticker: InstrumentRules.from_wire(rules) for ticker, rules in wire.items()}


def _fitting(whole: int, scale: int) -> Decimal:
    made = make(whole, scale)
    if made is None:
        raise RulesError("overflow")
    return made


def _to_multiple(value: Decimal, step: Decimal, rounding: Rounding) -> Decimal:
    """A multiple of ``step``, with the places of the step."""
    whole, unit, _ = aligned(value, step)
    if unit <= 0:
        raise RulesError("overflow")
    # The quotient is floored for a negative number too, so the rest is never below zero.
    count, rest = divmod(whole, unit)
    if rounding is Rounding.UP:
        count += rest > 0
    elif rounding is Rounding.NEAREST:
        count += 2 * rest > unit or (2 * rest == unit and whole > 0)
    unit, scale = split(step)
    return _fitting(count * unit, scale)

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Instrument slots: which instruments an algorithm takes, and how the tickers it is given reach them.

An algorithm that reads more than one instrument has to know which ticker is which. It says so once, in
``Algorithm.slots``, and then gets its tickers in that order, or the run is refused with a sentence that says why. The
rule and the sentences are the ones of the Rust SDK (``src/quant/algorithm/slots.rs``), so that every algorithm refuses
in the same words.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias, get_args

from .errors import Refusal
from .market import AssetClass, Ticker

Role: TypeAlias = Literal["signal", "traded"]
"""``signal`` is read for a condition and never traded. ``traded`` is read and has orders placed on it."""

MAX_SLOTS = 8


@dataclass(frozen=True, slots=True)
class Asset:
    """One asset by its id. The symbol and the name are what a refusal calls it, and are not compared."""

    id: str
    symbol: str
    name: str

    def __str__(self) -> str:
        return f"{self.name} ({self.symbol})"


Requirement: TypeAlias = AssetClass | Asset | None
"""What one side of an instrument has to be: of a class such as ``"crypto"``, one asset, or anything."""


@dataclass(frozen=True, slots=True)
class Slot:
    """One instrument an algorithm takes.

    ``label`` is what a refusal calls the slot, as in "its signal instrument". The key stands in for it.
    """

    key: str
    role: Role = "traded"
    base: Requirement = None
    quote: Requirement = None
    label: str = ""

    def __post_init__(self) -> None:
        if not self.key.strip():
            raise ValueError("a slot needs a key")
        if self.role not in get_args(Role):
            raise ValueError(f"the role of a slot is 'signal' or 'traded', not {self.role!r}")
        for side in (self.base, self.quote):
            if side is not None and not isinstance(side, Asset) and side not in _CLASSES:
                raise ValueError(f"a slot requires an Asset or one of {', '.join(_CLASSES)}, not {side!r}")

    def to_wire(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "role": self.role,
            "label": self._label,
            "base": _requirement(self.base),
            "quote": _requirement(self.quote),
        }

    @property
    def _label(self) -> str:
        return self.label or self.key

    def _takes(self) -> str:
        base, quote = _phrase(self.base), _phrase(self.quote)
        if base and quote:
            return f"{base} priced in {quote}"
        return base or (f"an instrument priced in {quote}" if quote else "any instrument")

    def _misfit(self, ticker: Ticker) -> str | None:
        """Why the ticker cannot fill this slot, or ``None`` if it can."""
        for required, asset, found, another, prefix in (
            (self.base, ticker.base, ticker.base_class, "is another asset", "is"),
            (self.quote, ticker.quote, ticker.quote_class, "is priced in another currency", "is priced in"),
        ):
            if isinstance(required, Asset):
                if required.id.lower() != asset.lower():
                    return another
            elif required is not None and found != required:
                if found is None:
                    return "is of an asset whose class is not known"
                return f"{prefix} {_CLASSES.get(found, found)}"
        return None


_CLASSES: dict[str, str] = {
    "fiat": "a fiat currency",
    "crypto": "a crypto asset",
    "stock": "a share",
    "etf": "an exchange-traded fund",
    "fund": "a fund",
}


def _requirement(required: Requirement) -> dict[str, Any]:
    if required is None:
        return {"requires": "any"}
    if isinstance(required, Asset):
        return {"requires": "asset", "asset": {"id": required.id, "symbol": required.symbol, "name": required.name}}
    return {"requires": "class", "class": required}


def _phrase(required: Requirement) -> str:
    return "" if required is None else str(required) if isinstance(required, Asset) else _CLASSES[required]


def check(name: str, slots: Sequence[Slot]) -> None:
    """Raises an error if the declaration is not one. That is a mistake of the author's and not of the user's."""
    if len(slots) > MAX_SLOTS:
        raise ValueError(f"{name} declares {len(slots)} instrument slots; at most {MAX_SLOTS} are allowed")
    keys = set()
    for slot in slots:
        if not isinstance(slot, Slot):
            raise TypeError(f"{name}.slots holds {slot!r}, which is not a Slot")
        if slot.key in keys:
            raise ValueError(f"{name} declares the instrument slot {slot.key} twice")
        keys.add(slot.key)


def assign(name: str, slots: Sequence[Slot], tickers: Sequence[Ticker]) -> tuple[Ticker, ...]:
    """The tickers in the order of the slots, or a refusal that begins with the algorithm's name.

    Every slot gets one ticker and every ticker one slot. Where that is possible in several ways, the order in which the
    tickers were given decides.
    """
    for at, first in enumerate(tickers):
        for second in tickers[at + 1 :]:
            # The user meant one of them, and which is not for the algorithm to guess.
            if (first.base, first.quote) == (second.base, second.quote):
                raise Refusal(
                    f"{name} was given {first.symbol} and {second.symbol}, which are the same instrument; give it one."
                )

    order = _matching(slots, tickers)
    if order is not None and len(tickers) == len(slots):
        return tuple(tickers[at] for at in order)

    fits_none = next((ticker for ticker in tickers if all(slot._misfit(ticker) for slot in slots)), None)
    if order is not None:
        given = f"{name} has {_count(len(slots), 'role')} and was given {_count(len(tickers), 'instrument')}"
        if fits_none is not None:
            raise Refusal(f"{given}; {fits_none.symbol} fills none of them.")
        raise Refusal(f"{given}; give it {_number(len(slots))}.")

    # The first slot that cannot be filled together with the slots before it.
    failing = next(at for at in range(len(slots)) if _matching(slots[: at + 1], tickers) is None)
    slot = slots[failing]
    candidates = [ticker.symbol for ticker in tickers if slot._misfit(ticker) is None]
    if candidates:
        raise Refusal(
            f"{name} has no instrument left for its {slot._label} role, which takes {slot._takes()}: "
            f"{_list(candidates)} {'is' if len(candidates) == 1 else 'are'} needed by another role."
        )
    offered = fits_none or (tickers[failing] if len(tickers) >= len(slots) else None)
    if offered is None:
        raise Refusal(f"{name} was given no instrument for its {slot._label} role, which takes {slot._takes()}.")
    raise Refusal(
        f"{name} takes {slot._takes()} as its {slot._label} instrument; {offered.symbol} {slot._misfit(offered)}."
    )


def _matching(slots: Sequence[Slot], tickers: Sequence[Ticker]) -> list[int] | None:
    """The positions of the tickers in slot order: for each slot the earliest that leaves the others fillable."""

    def search(taken: list[int]) -> list[int] | None:
        if len(taken) == len(slots):
            return taken
        for at, ticker in enumerate(tickers):
            if at not in taken and slots[len(taken)]._misfit(ticker) is None:
                found = search([*taken, at])
                if found is not None:
                    return found
        return None

    return search([])


def _number(n: int) -> str:
    words = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
    return words[n] if n < len(words) else str(n)


def _count(n: int, what: str) -> str:
    return f"{_number(n)} {what if n == 1 else what + 's'}"


def _list(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""Declarations of the indicators an algorithm wants.

Nothing here computes a value. The engine computes every declared indicator, for every language, so a moving average is
the same number whether the algorithm is written in Python or is one of the engine's own. The engine also warms the
indicators of a live run and keeps them across a pause.

The functions below cover the kinds the engine knows today. :func:`indicator` takes any kind by its name, so a kind that
a later engine adds can be used without a new version of this package.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias

DECLARATION_VERSION = 1


@dataclass(frozen=True, slots=True)
class Symbol:
    """One ticker, named by its symbol and its market, because a symbol alone does not identify one."""

    symbol: str
    market: str


Source: TypeAlias = Literal["first", "all"] | Symbol
"""Which ticker feeds an indicator: the algorithm's first, each of them with an indicator of its own, or one by name."""


@dataclass(frozen=True, slots=True)
class Indicator:
    """One declared indicator. The functions of this module make these."""

    name: str
    kind: str
    params: Mapping[str, Any] = field(default_factory=dict)
    source: Source = "first"
    label: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("an indicator needs a name")
        for separator in ".@":
            if separator in self.name:
                raise ValueError(
                    f"{separator!r} separates the parts of a series name and cannot be in an indicator's name: "
                    f"{self.name!r}"
                )
        if not isinstance(self.source, Symbol) and self.source not in ("first", "all"):
            raise ValueError(f"source must be 'first', 'all' or a Symbol, not {self.source!r}")

    def to_wire(self) -> dict[str, Any]:
        wire: dict[str, Any] = {"name": self.name, "kind": self.kind, "params": dict(self.params)}
        if isinstance(self.source, Symbol):
            wire["source"] = {"symbol": self.source.symbol, "market": self.source.market}
        else:
            wire["source"] = self.source
        if self.label is not None:
            wire["label"] = self.label
        return wire


def declaration(indicators: Iterable[Indicator]) -> dict[str, Any] | None:
    """The document the engine reads, or ``None`` where nothing is declared."""
    entries = list(indicators)
    names: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Indicator):
            raise TypeError(f"indicators() must return indicators such as sma('fast', 9), not {entry!r}")
        if entry.name in names:
            raise ValueError(f"two indicators are called {entry.name!r}")
        names.add(entry.name)
    if not entries:
        return None
    return {"version": DECLARATION_VERSION, "indicators": [entry.to_wire() for entry in entries]}


def _window(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} is a number of candles and must be an integer, not {value!r}")
    if value < 1:
        raise ValueError(f"{name} must be at least 1, not {value}")
    return value


def indicator(name: str, kind: str, *, source: Source = "first", label: str | None = None, **params: Any) -> Indicator:
    """An indicator of any kind the engine knows. The engine refuses an unknown kind by name before a run starts."""
    return Indicator(name, kind, params, source, label)


def sma(name: str, period: int, *, source: Source = "first", label: str | None = None) -> Indicator:
    """The simple moving average of the close over ``period`` candles."""
    return Indicator(name, "sma", {"period": _window("period", period)}, source, label)


def ema(
    name: str, period: int, *, multiplier: float | None = None, source: Source = "first", label: str | None = None
) -> Indicator:
    """The exponential moving average. ``multiplier`` is its smoothing factor, ``2 / (period + 1)`` if left out."""
    params: dict[str, Any] = {"period": _window("period", period)}
    if multiplier is not None:
        if not 0.0 < multiplier <= 1.0:
            raise ValueError(f"multiplier is a smoothing factor above 0 and at most 1, not {multiplier}")
        params["multiplier"] = float(multiplier)
    return Indicator(name, "ema", params, source, label)


def bollinger(
    name: str, period: int = 20, multiplier: float = 2.0, *, source: Source = "first", label: str | None = None
) -> Indicator:
    """Bollinger bands, ``multiplier`` standard deviations wide. The series are ``upper``, ``middle`` and ``lower``."""
    if not 0.0 < multiplier < float("inf"):
        raise ValueError(f"multiplier is a positive number of standard deviations, not {multiplier}")
    params = {"period": _window("period", period), "multiplier": float(multiplier)}
    return Indicator(name, "bollinger", params, source, label)


def rsi(name: str, period: int = 14, *, source: Source = "first", label: str | None = None) -> Indicator:
    """The relative strength index, from 0 to 100."""
    return Indicator(name, "rsi", {"period": _window("period", period)}, source, label)


def roc(name: str, period: int = 10, *, source: Source = "first", label: str | None = None) -> Indicator:
    """The rate of change of the close over ``period`` candles, in percent."""
    return Indicator(name, "roc", {"period": _window("period", period)}, source, label)


def macd(
    name: str,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
    *,
    source: Source = "first",
    label: str | None = None,
) -> Indicator:
    """The moving average convergence divergence. The series are ``macd``, ``signal`` and ``histogram``."""
    params = {
        "fast_period": _window("fast_period", fast_period),
        "slow_period": _window("slow_period", slow_period),
        "signal_period": _window("signal_period", signal_period),
    }
    if fast_period >= slow_period:
        raise ValueError(f"fast_period ({fast_period}) must be shorter than slow_period ({slow_period})")
    return Indicator(name, "macd", params, source, label)


def donchian(name: str, period: int = 20, *, source: Source = "first", label: str | None = None) -> Indicator:
    """The highest high and the lowest low of ``period`` candles. The series are ``upper`` and ``lower``."""
    return Indicator(name, "donchian", {"period": _window("period", period)}, source, label)


def atr(name: str, period: int = 14, *, source: Source = "first", label: str | None = None) -> Indicator:
    """The average true range, in the price's own unit."""
    return Indicator(name, "atr", {"period": _window("period", period)}, source, label)

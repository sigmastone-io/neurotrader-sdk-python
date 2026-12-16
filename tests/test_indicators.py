# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import pytest

import neurotrader as nt
from neurotrader.indicators import declaration


def test_every_kind_is_declared_with_the_parameters_the_engine_reads() -> None:
    document = declaration(
        [
            nt.sma("a", 9),
            nt.ema("b", 9),
            nt.ema("c", 9, multiplier=0.5),
            nt.bollinger("d"),
            nt.rsi("e"),
            nt.roc("f"),
            nt.macd("g"),
            nt.donchian("h"),
            nt.atr("i"),
            nt.indicator("j", "future", depth=3),
        ]
    )
    assert document is not None
    assert document["version"] == 1
    assert [(entry["kind"], entry["params"]) for entry in document["indicators"]] == [
        ("sma", {"period": 9}),
        ("ema", {"period": 9}),
        ("ema", {"period": 9, "multiplier": 0.5}),
        ("bollinger", {"period": 20, "multiplier": 2.0}),
        ("rsi", {"period": 14}),
        ("roc", {"period": 10}),
        ("macd", {"fast_period": 12, "slow_period": 26, "signal_period": 9}),
        ("donchian", {"period": 20}),
        ("atr", {"period": 14}),
        ("future", {"depth": 3}),
    ]


def test_the_source_is_a_rule_or_one_ticker_by_name() -> None:
    assert nt.sma("a", 1).to_wire()["source"] == "first"
    assert nt.sma("a", 1, source="all").to_wire()["source"] == "all"
    named = nt.sma("a", 1, source=nt.Symbol("BTCEUR", "binance"), label="Average").to_wire()
    assert named["source"] == {"symbol": "BTCEUR", "market": "binance"}
    assert named["label"] == "Average"
    with pytest.raises(ValueError, match="source"):
        nt.sma("a", 1, source="last")  # type: ignore[arg-type]


def test_mistakes_fail_where_they_are_written() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        nt.sma("a", 0)
    with pytest.raises(TypeError, match="integer"):
        nt.sma("a", 9.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="shorter"):
        nt.macd("a", 26, 12)
    with pytest.raises(ValueError, match="separates"):
        nt.sma("a.b", 9)
    with pytest.raises(ValueError, match="two indicators"):
        declaration([nt.sma("a", 1), nt.sma("a", 2)])
    with pytest.raises(TypeError, match="must return indicators"):
        declaration(["sma"])  # type: ignore[list-item]
    assert declaration([]) is None

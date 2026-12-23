# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""An example: long while the price is above its moving average, and out below it.

The rule is simple on purpose, because the file is here to show the parts of an algorithm. Change it into your own.
"""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Annotated

import neurotrader as nt

# An order is sized from the close it was decided on and trades at the next open. This much of the money is spent and
# the rest is left over, because a purchase that the account cannot pay in full is rejected.
COMMITTED = Decimal("0.99")

# Neurotrader holds an amount to eight decimal places where the venue of an instrument published no step.
SMALLEST_STEP = Decimal("0.00000001")


class Trend(nt.Algorithm):
    """Buys when the price crosses above its moving average, and sells when it crosses back below."""

    # Neurotrader knows the algorithm by this id, in saved setups and in finished runs. Never change it.
    id = "5b0f6a0e-7c43-4a35-9d5e-2f1f0c8a6b17"
    name = "Trend"
    categories = ("technical_analysis",)
    slots = (nt.Slot("traded"),)

    def __init__(self, period: Annotated[int, nt.Param(2, 200, "Window of the average, in candles")] = 20) -> None:
        self.period = period
        # Which side of the average the price was on. None until there is an average to compare with.
        self.above: bool | None = None

    def indicators(self) -> list[nt.Indicator]:
        return [nt.sma("trend", self.period)]

    def setup(self, tickers: Sequence[nt.Ticker]) -> None:
        self.ticker = tickers[0]
        # The step an order is sized with where the venue published none.
        rules = self.rules(self.ticker)
        self.sizes = rules if rules.quantity_step else replace(rules, quantity_step=SMALLEST_STEP)

    def step(self, step: nt.Step) -> list[nt.Action]:
        candle, average = step.candle(self.ticker), step.indicator("trend")
        if candle is None or average is None:
            return []

        before, self.above = self.above, candle.close_f64 > average
        if before is None or before == self.above:
            return []
        # An order that still works at the broker has the money already.
        if step.open_orders:
            return []

        if self.above:
            cash = step.holding(self.ticker.quote).free
            quantity = self.sizes.affordable(cash * COMMITTED, candle.close)
            return [nt.buy(self.ticker, quantity)] if quantity else []
        held = step.holding(self.ticker.base).free
        quantity = self.sizes.sellable(held, candle.close)
        # None is dust: less than the venue takes in one order.
        return [nt.sell(self.ticker, quantity)] if quantity else []

    # What a paused run has to remember. The indicators and the open orders are kept for you.

    def store_state(self) -> dict[str, bool | None]:
        return {"above": self.above}

    def restore_state(self, state: dict[str, bool | None]) -> None:
        self.above = state["above"]

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""A moving-average crossover.

Run it, then add the algorithm Remote to a simulation in Neurotrader with the address it prints::

    python examples/crossover.py --fast 9 --slow 21
"""

from __future__ import annotations

import argparse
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


class Crossover(nt.Algorithm):
    """Buys when the fast average rises above the slow one, and sells when it falls below."""

    id = "0d4be6c5-1c0c-4f4c-8f3a-6a1c5b1f2e90"
    name = "SMA Crossover (Python)"
    categories = ("technical_analysis",)

    def __init__(
        self,
        fast: Annotated[int, nt.Param(2, 100, "Candles in the fast average")] = 9,
        slow: Annotated[int, nt.Param(3, 400, "Candles in the slow average")] = 21,
    ) -> None:
        self.fast, self.slow = fast, slow
        self.above: bool | None = None

    def validate(self, tickers: Sequence[nt.Ticker]) -> None:
        if len(tickers) != 1:
            raise nt.Refusal(f"trades exactly one pair, got {len(tickers)}")
        if self.fast >= self.slow:
            raise nt.Refusal("the fast average must be shorter than the slow one")

    def indicators(self) -> list[nt.Indicator]:
        return [nt.sma("fast", self.fast), nt.sma("slow", self.slow)]

    def setup(self, tickers: Sequence[nt.Ticker]) -> None:
        self.ticker = tickers[0]
        # The step an order is sized with where the venue published none.
        rules = self.rules(self.ticker)
        self.sizes = rules if rules.quantity_step else replace(rules, quantity_step=SMALLEST_STEP)

    def step(self, step: nt.Step) -> list[nt.Action]:
        candle = step.candle(self.ticker)
        fast, slow = step.indicator("fast"), step.indicator("slow")
        if candle is None or fast is None or slow is None:
            return []

        before, self.above = self.above, fast > slow
        if before is None or before == self.above:
            return []

        if self.above:
            quantity = self.sizes.affordable(step.holding(self.ticker.quote).free * COMMITTED, candle.close)
            order = nt.buy
        else:
            quantity = self.sizes.sellable(step.holding(self.ticker.base).free, candle.close)
            order = nt.sell
        # None is an order too small for the venue.
        if quantity is None:
            return []
        self.log.info("the averages crossed at %s", candle.close)
        return [order(self.ticker, quantity)]

    def store_state(self) -> dict[str, bool | None]:
        return {"above": self.above}

    def restore_state(self, state: object) -> None:
        if not isinstance(state, dict) or "above" not in state:
            raise nt.Refusal("the saved state was not written by this algorithm")
        self.above = state["above"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serves a moving-average crossover to Neurotrader.")
    parser.add_argument("--fast", type=int, default=9)
    parser.add_argument("--slow", type=int, default=21)
    parser.add_argument("--port", type=int, default=9000, help="0 takes any free port")
    parser.add_argument("--transport", choices=["http", "websocket"], default="http")
    options = parser.parse_args()
    nt.serve(
        lambda: Crossover(options.fast, options.slow),
        port=options.port,
        transport=options.transport,
    )

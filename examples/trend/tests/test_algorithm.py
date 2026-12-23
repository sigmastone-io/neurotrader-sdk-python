# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The example's tests. Each says what the algorithm sees at a step, and looks at the orders that come back."""

import unittest
from decimal import Decimal

from algorithm import Trend

from neurotrader.testing import Run, rules, ticker

BTCEUR = ticker("BTC", "EUR")
RULES = rules(price_tick="0.01", quantity_step="0.001", notional_min="5")


class TrendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.trend = Run(Trend(), BTCEUR, rules={BTCEUR: RULES})

    def step(self, price: str, average: float | None):
        """One step with the money to buy something."""
        return self.trend.step(price, indicators={"trend": average}, holdings={BTCEUR.quote: "1000"})

    def test_it_waits_for_the_average(self) -> None:
        self.assertEqual(self.step("100", None), [])
        self.assertEqual(self.step("100", 90.0), [], "there was nothing before it to cross from")

    def test_it_buys_a_crossing_once(self) -> None:
        self.step("100", 110.0)
        (order,) = self.step("120", 110.0)
        self.assertEqual(order.side, "buy")
        # 99% of the money is 990, which pays for 8.25 at 120.
        self.assertEqual(order.quantity, Decimal("8.25"))
        self.assertEqual(self.step("130", 110.0), [])

    def test_it_sells_all_the_venue_takes(self) -> None:
        self.step("120", 110.0)
        (order,) = self.trend.step("100", indicators={"trend": 110.0}, holdings={BTCEUR.base: "2.0009"})
        self.assertEqual((order.side, order.quantity), ("sell", Decimal("2")))

    def test_it_keeps_what_is_too_small_to_sell(self) -> None:
        self.step("120", 110.0)
        self.assertEqual(self.trend.step("100", indicators={"trend": 110.0}, holdings={BTCEUR.base: "0.049"}), [])


if __name__ == "__main__":
    unittest.main()

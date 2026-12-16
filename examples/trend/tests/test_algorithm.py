# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The example's tests. Each says what the algorithm sees at a step, and looks at the orders that come back."""

import unittest

from algorithm import Trend

from neurotrader.testing import Run, ticker

BTCEUR = ticker("BTC", "EUR")


class TrendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.trend = Run(Trend(), BTCEUR)

    def step(self, price: float, average: float | None):
        """One step with the money to buy something."""
        return self.trend.step(price, indicators={"trend": average}, holdings={BTCEUR.quote: 1000.0})

    def test_it_waits_for_the_average(self) -> None:
        self.assertEqual(self.step(100.0, None), [])
        self.assertEqual(self.step(100.0, 90.0), [], "there was nothing before it to cross from")

    def test_it_buys_a_crossing_once(self) -> None:
        self.step(100.0, 110.0)
        (order,) = self.step(120.0, 110.0)
        self.assertEqual(order.side, "buy")
        self.assertLess(order.quantity * 120.0, 1000.0)
        self.assertEqual(self.step(130.0, 110.0), [])

    def test_it_sells_all_it_holds(self) -> None:
        self.step(120.0, 110.0)
        (order,) = self.trend.step(100.0, indicators={"trend": 110.0}, holdings={BTCEUR.base: 2.0})
        self.assertEqual((order.side, order.quantity), ("sell", 2.0))


if __name__ == "__main__":
    unittest.main()

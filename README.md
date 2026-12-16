# neurotrader

Write trading algorithms for Neurotrader in Python.

You write a class. Neurotrader gives it candles, the state of its account and the values of its indicators, and it
answers with orders. Neurotrader does everything else: it simulates or places the orders, counts the fees, computes the
indicators and records the run. The same class works in a simulation and in a live run.

```
pip install neurotrader
```

The package needs Python 3.11 or later and nothing else.

## A first algorithm

```python
import neurotrader as nt


class Crossover(nt.Algorithm):
    """Buys when the fast average rises above the slow one, and sells when it falls below."""

    def __init__(self, fast: int = 9, slow: int = 21) -> None:
        self.fast, self.slow = fast, slow
        self.above = None

    def indicators(self):
        return [nt.sma("fast", self.fast), nt.sma("slow", self.slow)]

    def setup(self, tickers):
        self.ticker = tickers[0]

    def step(self, step):
        candle = step.candle(self.ticker)
        fast, slow = step.indicator("fast"), step.indicator("slow")
        if candle is None or fast is None or slow is None:
            return []

        before, self.above = self.above, fast > slow
        if before is None or before == self.above:
            return []
        if self.above:
            return [nt.buy(self.ticker, step.holding(self.ticker.quote).free * 0.99 / candle.close)]
        held = step.holding(self.ticker.base).free
        return [nt.sell(self.ticker, held)] if held > 0 else []


nt.serve(Crossover)
```

Run the file. It prints an address:

```
Serving Crossover at http://127.0.0.1:9000/
```

In Neurotrader, add the algorithm **Remote** to a simulation and enter that address. Keep the program running for as long
as the simulation or the live run does. `examples/crossover.py` is the same algorithm in full.

## What you can write

| Method | When it is called | What it is for |
|---|---|---|
| `indicators` | once for each run | name the indicators you want |
| `validate` | before a run starts | refuse tickers or parameters you cannot trade, with `raise nt.Refusal("...")` |
| `setup` | once, before the first step | keep the tickers |
| `step` | at every time boundary | decide, and return a list of orders |
| `store_state`, `restore_state` | when a run is paused and resumed | keep what only your algorithm knows |

Only `step` is required. Every run gets an instance of its own, so keep state on `self` and never in a global.

## In a step

| | |
|---|---|
| `step.candle(ticker)` | the candle that just closed, or `None` if this ticker has none here |
| `step.indicator("fast")` | the value of an indicator, or `None` while it warms up |
| `step.holding(ticker.quote)` | `free` and `frozen` of one asset |
| `step.open_orders` | your orders that still work at the broker |
| `step.fills` | what was executed since the previous step |
| `step.account` | equity, liabilities and the margin terms |

An order trades after the step that returned it, never on the candle that led to it.

## Orders

```python
nt.buy(ticker, 0.5)  # at market
nt.buy(ticker, 0.5, nt.Limit(100.0))
nt.sell(ticker, 0.5, nt.StopLoss(90.0))
nt.sell(ticker, 0.5, nt.StopLimit(90.0, 89.5), time_in_force=nt.TimeInForce.DAY)
nt.cancel(order)
```

The order types are `Market`, `Limit`, `StopMarket`, `StopLimit`, `TakeProfit` and `StopLoss`. A quantity or a price that
is not a finite number above zero raises an error on the line that makes the order.

An order cannot be changed. To move one, return a cancel and then the new order, in that sequence: the cancel releases
the money that the new order needs.

## Indicators

Neurotrader computes the indicators, so their values are the same as in its own algorithms. There are `sma`, `ema`,
`bollinger`, `rsi`, `roc`, `macd`, `donchian` and `atr`. An indicator with several outputs names each of them:

```python
def indicators(self):
    return [nt.bollinger("bands", 20, 2.0), nt.rsi("strength", source="all")]


# in step
step.indicator("bands.upper")
step.indicator("strength", self.ticker)  # source="all" gives every ticker an indicator of its own
```

## Instruments

An algorithm that takes certain instruments, or more than one, says which:

```python
class Filtered(nt.Algorithm):
    slots = (nt.Slot("filter", "signal", base="crypto"), nt.Slot("traded", quote="fiat"))

    def setup(self, tickers):
        self.filter, self.traded = tickers
```

`validate` and `setup` then get one ticker for each slot, in this order. Neurotrader refuses other tickers before the run
starts, and says why. A side of an instrument can require a class (`fiat`, `crypto`, `stock`, `etf` or `fund`) or one asset
(`nt.Asset(id, "EUR", "Euro")`). Without `slots`, the tickers come as the user chose them.

## Parameters

The arguments of the constructor are the parameters. Notes in the annotation say which values make sense:

```python
from typing import Annotated


def __init__(self, period: Annotated[int, nt.Param(2, 200, "Candles in the window")] = 20) -> None:
    self.period = period
```

To serve other values than the defaults, pass a function: `nt.serve(lambda: Crossover(fast=5))`.

## Random numbers and the log

Take every random number from `self.random`. Neurotrader chooses its seed and records it, so the run can be repeated. A
pause keeps its position.

`self.log` is an ordinary Python logger that writes to the log of the engine.

## Faster backtests

Every step is a message between two programs. The WebSocket transport costs less for each of them:

```
pip install neurotrader[websocket]
```

```python
nt.serve(Crossover, transport="websocket")
```

## As a plugin

The program above has to run for as long as Neurotrader uses it. Neurotrader can also load the class itself, as a plugin.
It then appears under its own name in the list of algorithms, with its parameters, and nothing has to be started.

A plugin needs an `id`, a UUID that never changes. `python -m uuid` prints one:

```python
class Crossover(nt.Algorithm):
    id = "6f1c7c1e-2f0b-4b0e-9a53-0d6c8a1f5b7d"
    name = "SMA crossover"
```

Put the file in a folder of its own. Neurotrader looks at the Python files at the top of the folder, or of its `src`
folder if there is one, and offers every algorithm that has an `id`. The plugin is named after the folder, or after the
`name` in a `pyproject.toml`. Three things are different from a program of your own:

- `nt.serve` does nothing there, so the same file works in both forms.
- What you print goes to the log of the engine.
- Import your own files at the top of a file and not inside a function. A plugin that runs inside the engine shares its
  interpreter with other plugins, and can no longer find them later.

Two commands work on the plugin without Neurotrader. Run them in its folder:

```
python -m neurotrader build
python -m neurotrader test
```

`build` imports the files as Neurotrader does, names the algorithms it found, and writes the archive `dist/<name>.zip`,
which you can upload. `test` runs the project's tests: classes of `unittest.TestCase` in files called `test_*.py`, at the
top of the folder or in `tests`.

## Testing an algorithm

`neurotrader.testing` makes the steps of a run from what your test says, and gives you the orders:

```python
import unittest

from crossover import Crossover
from neurotrader.testing import Run, ticker

BTCEUR = ticker("BTC", "EUR")


class CrossoverTest(unittest.TestCase):
    def test_it_buys_when_the_averages_cross(self):
        run = Run(Crossover(), BTCEUR)
        money = {BTCEUR.quote: 1000.0}
        self.assertEqual(run.step(100.0, indicators={"fast": 1.0, "slow": 2.0}, holdings=money), [])
        self.assertEqual(len(run.step(100.0, indicators={"fast": 3.0, "slow": 2.0}, holdings=money)), 1)
```

Nothing is executed. The account and the indicators are what the test says they are, at every step.

## Who can reach your program

Nothing checks who calls your program. It therefore listens only on your own computer, and refuses requests that come
from a web page. Pass another `host` to `serve` only in a network you trust.

## Development

```
python -m venv .venv
pip install -e . --group dev
pytest
mypy
ruff check . && ruff format --check .
```

## Licence

[Mozilla Public License 2.0](LICENSE). It applies to the files of this package. An algorithm you write with it is your
own work, and you may license it as you like.

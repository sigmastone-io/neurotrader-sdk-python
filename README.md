# neurotrader

Write trading algorithms for Neurotrader in Python.

Neurotrader is a desktop application that tests trading algorithms on historical market data and runs them on a live
market. This package is its SDK for Python. It is for authors of algorithms, and it works together with an installed
Neurotrader, which runs the algorithm.

You write a class. Neurotrader gives it candles, the state of its account and the values of its indicators, and it
answers with orders. Neurotrader does everything else: it simulates or places the orders, counts the fees, computes the
indicators and records the run. The same class works in a simulation and in a live run.

```
pip install neurotrader==0.1.0b6.post1
```

The package needs Python 3.11 or later and nothing else. This release is made for Neurotrader 0.1.0-beta.6. If you have
another release of Neurotrader, install the release of the package that has the same version. The section
[Versions](#versions) explains how the two belong together.

## A first algorithm

```python
from decimal import Decimal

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
        self.sizes = self.rules(self.ticker)
        if self.sizes.quantity_step is None:
            self.sizes = nt.InstrumentRules(quantity_step=Decimal("0.00000001"))

    def step(self, step):
        candle = step.candle(self.ticker)
        fast, slow = step.indicator("fast"), step.indicator("slow")
        if candle is None or fast is None or slow is None:
            return []

        before, self.above = self.above, fast > slow
        if before is None or before == self.above:
            return []
        if self.above:
            cash = step.holding(self.ticker.quote).free * Decimal("0.99")
            quantity = self.sizes.affordable(cash, candle.close)
            return [nt.buy(self.ticker, quantity)] if quantity else []
        quantity = self.sizes.sellable(step.holding(self.ticker.base).free, candle.close)
        return [nt.sell(self.ticker, quantity)] if quantity else []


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
| `setup` | once, before the first step | keep the tickers, and read the rules of each |
| `step` | at every time boundary | decide, and return a list of orders |
| `store_state`, `restore_state` | when a run is paused and resumed | keep what only your algorithm knows |

Only `step` is required. Every run gets an instance of its own, so keep state on `self` and never in a global.

## In a step

| | |
|---|---|
| `step.candle(ticker)` | the candle that just closed, or `None` if this ticker has none here. `close` is exact, `close_f64` is a float |
| `step.indicator("fast")` | the value of an indicator, or `None` while it warms up |
| `step.holding(ticker.quote)` | `free` and `frozen` of one asset |
| `step.open_orders` | your orders that still work at the broker |
| `step.fills` | what was executed since the previous step |
| `step.account` | equity, liabilities and the margin terms |

An order trades after the step that returned it, never on the candle that led to it.

## Amounts

A price, a quantity, a balance and a fee are amounts. Each of them is a `decimal.Decimal`, the exact number that the venue
wrote. A `float` cannot hold most of these numbers: 0.00029 divided into steps of 0.00001 is 29 steps, and a `float` counts
28. An indicator, a volume, a leverage and a margin level are statistics, and they are floats.

Decide with floats and size with decimals:

- A comparison may mix the two: `candle.close > step.indicator("fast")` is correct.
- A calculation may not. Python raises a `TypeError` for `candle.close - step.indicator("fast")`, so take
  `candle.close_f64` there.
- An order takes no `float`. The rules of the instrument, below, make a price or a quantity of what you computed.

`nt.from_f64(x)` converts a `float` to the shortest decimal that reads back as the same number, so 0.1 becomes 0.1.
`nt.to_f64(d)` goes the other way. Do not write `Decimal(x)` for a `float`: `Decimal(0.1)` has 55 decimal places. Write
your own constants as text, as in `Decimal("0.99")`.

An amount has at most 28 decimal places. An order with a number that does not fit is an error, and nothing is rounded
without your saying so. The result of a division usually has too many places, which is one more reason to size an order
with the rules.

## The rules of an instrument

A venue accepts a price only on a certain grid, the tick, and a quantity only in whole steps. It also has a smallest order.
`self.rules(ticker)` returns these rules, from `setup` on:

| | |
|---|---|
| `rules.affordable(cash, price)` | the largest quantity that `cash` pays for, or `None` if it is too small for the venue |
| `rules.sellable(balance, price)` | what one order can sell of `balance`, or `None` if it is too small for the venue |
| `rules.floor_quantity(quantity)` | the quantity rounded down to the step |
| `rules.price(value, nt.Rounding.NEAREST)` | the price on the tick nearest to `value`, which may be a float. `DOWN` and `UP` choose the direction |
| `rules.is_on_tick(price)` | whether the venue accepts the price |
| `rules.notional(quantity, price)` | the exact price of a quantity |

The rules themselves are there too: `price_tick`, `quantity_step`, `quantity_min`, `notional_min` and others. All of these
calculations are exact.

Neurotrader holds every order to the same rules, in a simulation as well. It rounds a quantity down to the step, and refuses
a price that is off the tick or an order that is too small.

Not every venue publishes its rules. A rule that is missing is `None`, and an operation that needs it raises
`nt.RulesError`. The example above chooses a step of its own for that case.

## Orders

```python
rules = self.rules(ticker)
half = Decimal("0.5")
stop = rules.price(candle.close_f64 * 0.95, nt.Rounding.DOWN)

nt.buy(ticker, half)  # at market
nt.buy(ticker, half, nt.Limit(candle.close))
nt.sell(ticker, half, nt.StopLoss(stop))
nt.sell(ticker, half, nt.StopLimit(stop, stop), time_in_force=nt.TimeInForce.DAY)
nt.cancel(order)
```

The order types are `Market`, `Limit`, `StopMarket`, `StopLimit`, `TakeProfit` and `StopLoss`. A quantity or a price that
is not an amount above zero raises an error on the line that makes the order.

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
pip install "neurotrader[websocket]==0.1.0b6.post1"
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
from decimal import Decimal

from crossover import Crossover
from neurotrader.testing import Run, rules, ticker

BTCEUR = ticker("BTC", "EUR")
RULES = rules(price_tick="0.01", quantity_step="0.00001", notional_min="5")


class CrossoverTest(unittest.TestCase):
    def test_it_buys_when_the_averages_cross(self):
        run = Run(Crossover(), BTCEUR, rules={BTCEUR: RULES})
        money = {BTCEUR.quote: "1000"}
        self.assertEqual(run.step("100", indicators={"fast": 1.0, "slow": 2.0}, holdings=money), [])
        (order,) = run.step("100", indicators={"fast": 3.0, "slow": 2.0}, holdings=money)
        self.assertEqual(order.quantity, Decimal("9.9"))
```

An amount in a test may be text, a `Decimal` or a number. Leave `rules` out to try an instrument whose venue published
none.

Nothing is executed. The account and the indicators are what the test says they are, at every step.

## Who can reach your program

Nothing checks who calls your program. It therefore listens only on your own computer, and refuses requests that come
from a web page. Pass another `host` to `serve` only in a network you trust.

## Versions

A release of the package has the version of the release of Neurotrader that it is made for. The package 0.1.0-beta.6 is
made for Neurotrader 0.1.0-beta.6. Each release is a tag of this repository, such as `v0.1.0-beta.6`. PyPI and pip
write the same version in a shorter form, `0.1.0b6`. The first release on
[PyPI](https://pypi.org/project/neurotrader/) is `0.1.0b6.post1`.

**A plugin does not have to be built again for another release of Neurotrader.** A plugin in Python is a set of source
files. Neurotrader brings its own copy of this package and runs your files with that copy, so the two always fit. A
release may still change what your files are written against, for example the name of a method. After you update
Neurotrader, install the release of the package that is made for it, run the tests of your project and correct what the
changelog lists under "Breaking".

**A program of your own uses the copy that you installed.** Neurotrader and the program speak a protocol that has its own
version, which is 2 in this release. Neurotrader names the versions it speaks when it opens a session, and the program
refuses a session that offers none of its own.

The package may be released again before the next release of Neurotrader. Its version then gets a suffix, as in
`0.1.0-beta.6.post1`, and it still belongs to Neurotrader 0.1.0-beta.6. Such a release corrects a mistake and never
changes the plugin interface, the protocol or the result of a calculation.

### The version of the plugin interface

Neurotrader and a plugin exchange binary records. The layout of the records has a version of its own, which is 3 in this
release. The [Rust SDK](https://github.com/sigmastone-io/neurotrader-sdk#versions) defines it and says when it changes. A
new version is a breaking change, and it is made only together with a release of Neurotrader. You meet this number only
if a copy of Neurotrader is damaged or was put together by hand, because Neurotrader brings the package that it needs.

### What may change before version 1.0

Until version 1.0, every release may change what an algorithm is written against. [CHANGELOG.md](https://github.com/sigmastone-io/neurotrader-sdk-python/blob/dev/CHANGELOG.md) lists what
changed in each release, with the changes that can break your code under the heading "Breaking". Compatibility between
releases begins with version 1.0.

## Development

```
python -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e . --group dev
.venv/bin/python -m pytest
.venv/bin/python -m mypy
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
```

On Windows, the interpreter of the environment is `.venv\Scripts\python`. The option `--group` needs pip 25.1 or
later, which is why pip is upgraded first.

## Related repositories

The package is one of three SDKs for Neurotrader algorithms.
[neurotrader-sdk](https://github.com/sigmastone-io/neurotrader-sdk) is the SDK for Rust, and it defines the binary
records that all three read and write. The files in `tests/frames/` are copies of its recorded payloads.
[neurotrader-sdk-cpp](https://github.com/sigmastone-io/neurotrader-sdk-cpp) is the SDK for C++. An algorithm in Python
needs no skeleton project. `examples/trend` in this repository is a complete plugin with a test, and it is the project
that Neurotrader starts a new algorithm in Python from.

## Documentation and help

The documentation of Neurotrader is at <https://docs.neurotrader.sigmastone.io>. Two of its pages are about this
package. [Algorithms in Python](https://docs.neurotrader.sigmastone.io/developer/python-algorithms/) describes an
algorithm in Python in full, and
[Remote algorithms](https://docs.neurotrader.sigmastone.io/developer/remote-algorithms/) describes the protocol
between Neurotrader and a program that serves an algorithm.
[Plugin upload](https://docs.neurotrader.sigmastone.io/guides/plugin-upload/) shows how a plugin is added to the
application.

If you find a defect in the package or a gap in this documentation, open an issue at
<https://github.com/sigmastone-io/neurotrader-sdk-python/issues>. A question about the application itself goes to
support@sigmastone.io. Do not report a security problem in an issue, because an issue is public.
[SECURITY.md](https://github.com/sigmastone-io/neurotrader-sdk-python/blob/dev/SECURITY.md) describes how to report one in private.

## Contributing

[CONTRIBUTING.md](https://github.com/sigmastone-io/neurotrader-sdk-python/blob/dev/CONTRIBUTING.md) says how to propose a change, which rules a change follows and what belongs in the
package. At present we take proposals as issues, and we do not yet merge pull requests from outside Sigmastone.
Everyone who takes part is expected to follow the [code of conduct](https://github.com/sigmastone-io/neurotrader-sdk-python/blob/dev/CODE_OF_CONDUCT.md).

## Licence

[Mozilla Public License 2.0](https://github.com/sigmastone-io/neurotrader-sdk-python/blob/dev/LICENSE). It applies to the files of this package. An algorithm you write with it is your
own work, and you may license it as you like.

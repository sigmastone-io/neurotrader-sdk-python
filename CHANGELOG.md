# Changelog

This file lists the changes of the Python SDK for Neurotrader that an author of an algorithm can notice. A release of the
package has the version of the release of Neurotrader that it is made for. The section [Versions](README.md#versions) of
the README explains the versions.

The changes under "Breaking" can stop your code from working or change what it does.

## 0.1.0-beta.6.post1

This is the first release of the package on PyPI. It belongs to Neurotrader 0.1.0-beta.6, and its code is the code of
0.1.0-beta.6.

### Changed

- The package is installed with `pip install neurotrader==0.1.0b6.post1`, and no longer from the repository.

## 0.1.0-beta.6

This is the first release of the package that has a tag. The changes are those since the package that came with
Neurotrader 0.1.0-beta.5.

### Breaking

- A price, a quantity, a balance, a fee and a loan are a `decimal.Decimal` and no longer a `float`. An order refuses a
  `float`. `nt.from_f64` makes a `Decimal` from one.
- A price of a candle exists in two forms. `candle.close` is the `Decimal` that an order is made from, and
  `candle.close_f64` is the `float` that a calculation reads. The open, the high and the low have the same two forms.
- The package speaks version 2 of the remote protocol and no longer version 1. A program that uses this release works
  with Neurotrader 0.1.0-beta.6 and not with an earlier one.
- The package writes version 3 of the plugin interface. This concerns you only if you put a runtime for Neurotrader
  together yourself, because Neurotrader brings its own copy of the package.

### Added

- `self.rules(ticker)` returns the rules of an instrument from `setup` on, in a simulation and in a run at a broker. The
  rules are the price tick, the quantity step and the smallest and largest order. The operations `floor_quantity`,
  `price`, `is_on_tick`, `notional`, `sellable` and `affordable` size an order that the venue accepts.
- `neurotrader.testing.rules` states the rules of an instrument in a test.

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from typing import Any

import pytest
from conftest import BTCEUR, Engine

import neurotrader as nt
from neurotrader.slots import assign
from neurotrader.testing import Run, ticker

BTCEUR_T = ticker("BTC", "EUR")
ETHEUR = ticker("ETH", "EUR")
BTCETH = ticker("BTC", "ETH", quote_class="crypto")
APPLE = ticker("AAPL", "USD", base_class="stock")
BITCOIN = nt.Asset(BTCEUR_T.base, "BTC", "Bitcoin")
EURO = nt.Asset(BTCEUR_T.quote, "EUR", "Euro")
ANY = (nt.Slot("signal", "signal"), nt.Slot("traded"))


def test_slots_that_take_anything_are_filled_by_position() -> None:
    assert assign("A", ANY, [ETHEUR, BTCEUR_T]) == (ETHEUR, BTCEUR_T)


def test_a_slot_takes_the_first_ticker_that_leaves_the_others_fillable() -> None:
    slots = (nt.Slot("signal", "signal", base="crypto"), nt.Slot("traded", base=BITCOIN))
    assert assign("A", slots, [BTCEUR_T, ETHEUR]) == (ETHEUR, BTCEUR_T)


@pytest.mark.parametrize(
    ("slots", "tickers", "message"),
    [
        (ANY, [BTCEUR_T, BTCEUR_T], "A was given BTCEUR and BTCEUR, which are the same instrument; give it one."),
        (
            ANY,
            [BTCEUR_T],
            "A has no instrument left for its traded role, "
            "which takes any instrument: BTCEUR is needed by another role.",
        ),
        (ANY, [], "A was given no instrument for its signal role, which takes any instrument."),
        (ANY, [BTCEUR_T, ETHEUR, APPLE], "A has two roles and was given three instruments; give it two."),
        (
            (nt.Slot("traded", base="crypto"),),
            [BTCEUR_T, APPLE],
            "A has one role and was given two instruments; AAPLUSD fills none of them.",
        ),
        (
            (nt.Slot("traded", base="crypto", quote=EURO),),
            [APPLE],
            "A takes a crypto asset priced in Euro (EUR) as its traded instrument; AAPLUSD is a share.",
        ),
        (
            (nt.Slot("traded", quote="fiat", label="hedged"),),
            [BTCETH],
            "A takes an instrument priced in a fiat currency as its hedged instrument; "
            "BTCETH is priced in a crypto asset.",
        ),
        (
            (nt.Slot("a", base=BITCOIN), nt.Slot("b", base=BITCOIN)),
            [BTCEUR_T, ETHEUR],
            "A has no instrument left for its b role, which takes Bitcoin (BTC): BTCEUR is needed by another role.",
        ),
    ],
)
def test_a_set_that_does_not_fit_is_refused_in_a_sentence(
    slots: tuple[nt.Slot, ...], tickers: list[nt.Ticker], message: str
) -> None:
    with pytest.raises(nt.Refusal) as refused:
        assign("A", slots, tickers)
    assert str(refused.value) == message


class Filtered(nt.Algorithm):
    id = "0d4be6c5-1c0c-4f4c-8f3a-6a1c5b1f2e90"
    slots = (nt.Slot("filter", "signal", base=nt.Asset(ETHEUR.base, "ETH", "Ether")), nt.Slot("traded", quote="fiat"))

    def validate(self, tickers: Any) -> None:
        self.validated = tickers

    def setup(self, tickers: Any) -> None:
        self.filter, self.traded = tickers

    def step(self, step: nt.Step) -> None:
        return None


def test_an_algorithm_gets_its_tickers_in_slot_order() -> None:
    algorithm = Filtered()
    Run(algorithm, BTCEUR_T, ETHEUR)
    assert algorithm.validated == (ETHEUR, BTCEUR_T)
    assert (algorithm.filter, algorithm.traded) == (ETHEUR, BTCEUR_T)
    with pytest.raises(nt.Refusal, match="Filtered has no instrument left for its traded role"):
        Run(Filtered(), ETHEUR)


def test_the_catalog_says_which_instruments_an_algorithm_takes() -> None:
    assert Filtered.definition()["slots"] == [
        {
            "key": "filter",
            "role": "signal",
            "label": "filter",
            "base": {"requires": "asset", "asset": {"id": ETHEUR.base, "symbol": "ETH", "name": "Ether"}},
            "quote": {"requires": "any"},
        },
        {
            "key": "traded",
            "role": "traded",
            "label": "traded",
            "base": {"requires": "any"},
            "quote": {"requires": "class", "class": "fiat"},
        },
    ]


def test_a_remote_program_refuses_as_well() -> None:
    class Shares(nt.Algorithm):
        slots = (nt.Slot("traded", base="stock"),)

    engine = Engine(Shares)
    engine.call("initialize", protocol=[1], seed=1, engine={"version": "test"})
    refused = engine.error("validate", tickers=[{**BTCEUR, "base_class": "crypto", "quote_class": "fiat"}])
    assert refused["message"] == "Shares takes a share as its traded instrument; BTCEUR is a crypto asset."
    # An engine from before the classes were sent.
    assert "BTCEUR is of an asset whose class is not known" in engine.error("validate", tickers=[BTCEUR])["message"]


def test_a_declaration_that_is_not_one_is_the_authors_mistake() -> None:
    with pytest.raises(ValueError, match="role of a slot"):
        nt.Slot("a", "both")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="a slot requires"):
        nt.Slot("a", base="coin")  # type: ignore[arg-type]

    class Twice(Filtered):
        slots = (nt.Slot("a"), nt.Slot("a"))

    with pytest.raises(ValueError, match="declares the instrument slot a twice"):
        Twice.definition()

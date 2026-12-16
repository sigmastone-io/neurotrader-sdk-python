# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

from typing import Annotated, Any, Literal

import pytest

import neurotrader as nt


class Example(nt.Algorithm):
    """Does nothing.

    More about it.
    """

    id = "0D4BE6C5-1C0C-4F4C-8F3A-6A1C5B1F2E90"
    categories = ("test",)

    def __init__(
        self,
        period: Annotated[int, nt.Param(2, 50, "Candles", title="Period")] = 9,
        size: float = 1,
        mode: Literal["slow", "fast"] = "slow",
        quiet: bool = False,
    ) -> None:
        self.period, self.size, self.mode, self.quiet = period, size, mode, quiet

    def indicators(self) -> list[nt.Indicator]:
        return [nt.sma("a", self.period)]


def test_the_constructor_is_the_parameter_schema() -> None:
    assert Example.definition() == {
        "id": "0d4be6c5-1c0c-4f4c-8f3a-6a1c5b1f2e90",
        "name": "Example",
        "description": "Does nothing.",
        "category": ["test"],
        "parameter_schema": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "integer",
                    "title": "Period",
                    "description": "Candles",
                    "minimum": 2,
                    "maximum": 50,
                    "default": 9,
                },
                "size": {"type": "number", "default": 1.0},
                "mode": {"type": "string", "enum": ["slow", "fast"], "default": "slow"},
                "quiet": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "indicators": {
            "version": 1,
            "indicators": [{"name": "a", "kind": "sma", "params": {"period": 9}, "source": "first"}],
        },
        "slots": None,
    }


def test_an_instance_is_made_from_json() -> None:
    made = Example.from_parameters({"period": 20.0, "mode": "fast"})
    assert (made.period, made.mode, made.size) == (20, "fast", 1)
    assert made.parameters() == {"period": 20, "size": 1, "mode": "fast", "quiet": False}
    assert Example.from_parameters(None).period == 9


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ({"perod": 9}, "has no parameter perod"),
        ({"period": 9.5}, "must be of type integer"),
        ({"period": True}, "must be of type integer"),
        ({"period": float("inf")}, "must be of type integer"),
        ({"period": 1}, "at least 2"),
        ({"period": 51}, "at most 50"),
        ({"mode": "x"}, "one of"),
        ({"quiet": 1}, "must be of type boolean"),
        ({"size": float("inf")}, "must be of type number"),
    ],
)
def test_a_parameter_that_does_not_fit_is_refused(parameters: dict[str, Any], message: str) -> None:
    with pytest.raises(nt.Refusal, match=message):
        Example.from_parameters(parameters)


def test_a_required_parameter_is_named() -> None:
    class Needs(nt.Algorithm):
        def __init__(self, period: int) -> None: ...

    schema = Needs.parameter_schema()
    assert schema is not None
    assert schema["required"] == ["period"]
    with pytest.raises(nt.Refusal, match="needs the parameter period"):
        Needs.from_parameters({})


def test_a_definition_that_cannot_be_shown_says_why() -> None:
    class NoId(nt.Algorithm):
        pass

    class Untyped(nt.Algorithm):
        id = Example.id

        def __init__(self, period=9) -> None: ...  # type: ignore[no-untyped-def]

    class BadDefault(nt.Algorithm):
        id = Example.id

        def __init__(self, period: Annotated[int, nt.Param(10, 20)] = 9) -> None: ...

    class BadCategory(nt.Algorithm):
        id = Example.id
        categories = ("magic",)

    with pytest.raises(ValueError, match="must be a UUID"):
        NoId.definition()
    with pytest.raises(TypeError, match="type annotation"):
        Untyped.definition()
    with pytest.raises(ValueError, match="the default must be at least 10"):
        BadDefault.definition()
    with pytest.raises(ValueError, match="magic"):
        BadCategory.definition()


def test_the_base_class_does_not_describe_its_subclasses() -> None:
    class Plain(nt.Algorithm):
        pass

    assert Plain.summary() == ""
    assert Plain.parameter_schema() is None
    assert Plain().parameters() is None


def test_randomness_follows_the_seed_and_needs_one() -> None:
    algorithm = Example()
    with pytest.raises(RuntimeError, match="no seed"):
        _ = algorithm.random
    algorithm.seed(7)
    first = [algorithm.random.random() for _ in range(3)]
    algorithm.seed(7)
    assert [algorithm.random.random() for _ in range(3)] == first

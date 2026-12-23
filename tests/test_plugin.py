# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The plugin form, called as the engine's bridge calls it."""

from __future__ import annotations

import json
import logging
import os
import shutil
import struct
import sys
import textwrap
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from conftest import BTCEUR

from neurotrader import plugin, server
from neurotrader.plugin import (
    INVALID_HANDLE,
    OK,
    RAISED,
    REFUSED,
    UNKNOWN_ALGORITHM,
    UNKNOWN_METHOD,
    PackageError,
    Plugin,
)

ID = "7b0e6a3e-6f5b-4f7e-9a65-0f1d5c1f3a11"
VALIDATE, SETUP, STEP, PARAMETERS, INDICATORS, STORE, RESTORE, FILLS = range(1, 9)

Lines = list[tuple[int, str, str]]


@pytest.fixture(autouse=True)
def interpreter(monkeypatch: pytest.MonkeyPatch) -> Iterator[Lines]:
    """Starts the plugin form, and puts the interpreter back as it was. What reaches the engine's log is returned."""
    lines: Lines = []
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(server, "IN_ENGINE", False)
    monkeypatch.setattr(plugin, "LOG", plugin._Log())
    plugin.start(lambda *line: lines.append(line))
    for name in ("mine", "one", "two", "crossover"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield lines
    logging.getLogger().removeHandler(plugin.LOG)
    for name in ("mine", "one", "two", "crossover"):
        sys.modules.pop(name, None)


def package(directory: Path, **files: str) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = directory / (name.replace("__", "/") + (".toml" if name == "pyproject" else ".py"))
        path.parent.mkdir(exist_ok=True)
        path.write_text(textwrap.dedent(text), "utf-8")
    return str(directory)


def algorithm(body: str = "def step(self, step): return None", *, identity: str = ID, name: str = "Mine") -> str:
    lines = textwrap.indent(textwrap.dedent(body), "    ")
    return f"import neurotrader as nt\n\nclass {name}(nt.Algorithm):\n    id = {identity!r}\n{lines}\n"


class Bridge:
    """One instance of the first algorithm of a package."""

    def __init__(self, plugin: Plugin, parameters: Any = None, seed: int = 1) -> None:
        self.plugin = plugin
        identity = json.loads(plugin.manifest())["algorithms"][0]["id"]
        given = b"" if parameters is None else json.dumps(parameters).encode()
        status, self.handle = plugin.new(uuid.UUID(identity).bytes, given, seed)
        assert status == OK

    def raw(self, method: int, payload: bytes = b"") -> tuple[int, bytes]:
        return self.plugin.call(self.handle, method, payload)

    def call(self, method: int, payload: Any = None) -> Any:
        status, reply = self.raw(method, b"" if payload is None else json.dumps(payload).encode())
        assert status == OK, reply
        return json.loads(reply) if reply else None

    def setup(self, *columns: str, rules: Any = None) -> None:
        self.call(VALIDATE, [BTCEUR])
        series = [{"entry": c, "ticker": None, "column": c} for c in columns]
        self.call(SETUP, {"tickers": [BTCEUR], "rules": rules or {}, "series": series})

    def step(self, *values: float, close: str = "100.0") -> bytes:
        status, reply = self.raw(STEP, frame(close, *values))
        assert status == OK, reply
        return reply


def amount(text: str) -> bytes:
    _, digits, exponent = Decimal(text).as_tuple()
    assert isinstance(exponent, int)
    return struct.pack("<IQI", -exponent << 16, int("".join(map(str, digits))), 0)


def frame(close: str, *values: float) -> bytes:
    ticker, quote = uuid.UUID(BTCEUR["id"]).bytes, uuid.UUID(BTCEUR["quote"]).bytes
    return b"".join(
        (
            struct.pack("<IIII", 1, 1, 0, 0),
            struct.pack("<16sqq", ticker, 0, 59_999_999),
            amount(close) * 4,
            struct.pack("<8dQ24x", *[float(close)] * 4, 1.0, 1.0, 1.0, 1.0, 1),
            quote + amount("1000.00") + amount("0") + bytes(16),
            b"".join(map(amount, ("1000.00", "0", "1000.00", "0", "0"))),
            struct.pack("<12dI4B16x", float("inf"), *[0.0] * 11, 0, 0, 0, 0, 0),
            struct.pack(f"<{len(values)}d", *values),
        )
    )


def test_the_example_runs_as_a_plugin_unchanged(tmp_path: Path, interpreter: Lines) -> None:
    shutil.copy(Path(__file__).parents[1] / "examples" / "crossover.py", tmp_path)
    loaded = Plugin(str(tmp_path))
    manifest = json.loads(loaded.manifest())
    assert manifest["name"] == tmp_path.name
    assert manifest["abi_version"] == 3
    (definition,) = manifest["algorithms"]
    assert definition["name"] == "SMA Crossover (Python)"
    assert definition["host_indicators"] is True
    assert definition["parameter_schema"]["properties"]["fast"]["default"] == 9

    bridge = Bridge(loaded, {"fast": 2, "slow": 4})
    assert bridge.call(PARAMETERS) == {"fast": 2, "slow": 4}
    assert [entry["name"] for entry in bridge.call(INDICATORS)["indicators"]] == ["fast", "slow"]
    bridge.setup("fast", "slow", rules={BTCEUR["id"]: {"quantity_step": "0.01", "notional_min": "5"}})
    assert bridge.step(float("nan"), float("nan")) == bytes(16)
    assert bridge.step(1.0, 2.0) == bytes(16)
    reply = bridge.step(3.0, 2.0, close="300.0")
    assert struct.unpack_from("<I", reply) == (1,)
    # 990 pays for 3.3 at 300.
    assert reply[16 + 48 : 16 + 64] == amount("3.30")
    assert (3, "Crossover", "the averages crossed at 300.0") in interpreter

    state = bridge.call(STORE)
    resumed = Bridge(loaded, {"fast": 2, "slow": 4})
    resumed.setup("fast", "slow")
    resumed.call(RESTORE, state)
    assert resumed.step(1.0, 2.0) == bytes(16)  # it holds nothing to sell
    assert resumed.call(STORE) == {"state": {"above": False}}


def test_a_refusal_carries_its_message(tmp_path: Path) -> None:
    body = """
    def __init__(self, period: int = 3): ...
    def validate(self, tickers): raise nt.Refusal("trades nothing")
    """
    loaded = Plugin(package(tmp_path, mine=algorithm(body)))
    assert Bridge(loaded).raw(VALIDATE, json.dumps([BTCEUR]).encode()) == (REFUSED, b"trades nothing")
    status, message = Bridge(loaded, {"period": "x"}).raw(PARAMETERS)
    assert (status, message) == (REFUSED, b"period must be of type integer, not 'x'")


def test_an_exception_names_its_line_and_its_traceback_is_logged_once(tmp_path: Path, interpreter: Lines) -> None:
    body = """
    def step(self, step):
        return 1 / 0
    """
    bridge = Bridge(Plugin(package(tmp_path, mine=algorithm(body))))
    bridge.setup()
    for _ in range(3):
        assert bridge.raw(STEP, frame("1.0")) == (RAISED, b"ZeroDivisionError: division by zero (mine.py, line 7)")
    ((level, target, text),) = interpreter
    assert (level, target) == (1, "Mine")
    assert "return 1 / 0" in text


def test_leaving_the_program_does_not_leave_the_engine(tmp_path: Path) -> None:
    body = """
    def step(self, step):
        raise SystemExit(3)
    """
    bridge = Bridge(Plugin(package(tmp_path, mine=algorithm(body))))
    bridge.setup()
    assert bridge.raw(STEP, frame("1.0"))[0] == RAISED


def test_an_order_on_a_ticker_it_does_not_read_is_an_error(tmp_path: Path) -> None:
    other = "00000000-0000-0000-0000-000000000099"
    bridge = Bridge(Plugin(package(tmp_path, mine=algorithm(f"def step(self, step): return [nt.buy('{other}', 1)]"))))
    bridge.setup()
    status, message = bridge.raw(STEP, frame("1.0"))
    assert status == RAISED
    assert other in message.decode()


def test_fills_arrive_with_the_next_step_and_once(tmp_path: Path) -> None:
    body = """
    def __init__(self): self.seen = []
    def step(self, step): self.seen.append([str(fill.price) for fill in step.fills])
    def store_state(self): return self.seen
    """
    bridge = Bridge(Plugin(package(tmp_path, mine=algorithm(body))))
    bridge.setup()
    assert bridge.raw(FILLS, (Path(__file__).parent / "frames" / "fills.bin").read_bytes()) == (OK, b"")
    bridge.step()
    bridge.step()
    assert bridge.call(STORE) == {"state": [["98.25", "5.5"], []]}


def test_the_seed_decides_and_a_resume_goes_on(tmp_path: Path) -> None:
    body = """
    def __init__(self): self.drawn = []
    def step(self, step): self.drawn.append(self.random.random())
    def store_state(self): return self.drawn
    def restore_state(self, state): self.drawn = state
    """
    loaded = Plugin(package(tmp_path, mine=algorithm(body)))

    def run(seed: int, pause: bool) -> Any:
        bridge = Bridge(loaded, seed=seed)
        bridge.setup()
        bridge.step()
        if pause:
            state, bridge = bridge.call(STORE), Bridge(loaded, seed=seed)
            bridge.setup()
            bridge.call(RESTORE, state)
        bridge.step()
        return bridge.call(STORE)["state"]

    assert run(1, pause=False) == run(1, pause=True)
    assert run(1, pause=False) != run(2, pause=False)


def test_everything_it_says_goes_to_the_log(
    tmp_path: Path, interpreter: Lines, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdout", plugin._Lines(3, "print"))  # pytest has put its own there since start()
    text = algorithm("""
    def __init__(self): self.log.warning("made")
    def step(self, step):
        print("one", end=" ")
        print("line")
        self.log.info("a %s", "value")
        logging.getLogger("library").error("trouble")
    """)
    bridge = Bridge(Plugin(package(tmp_path, mine="import logging\n" + text)))
    interpreter.clear()
    bridge.setup()
    assert interpreter == [(2, "Mine", "made")]
    interpreter.clear()
    bridge.step()
    assert interpreter == [(3, "print", "one line"), (3, "Mine", "a value"), (1, "library", "trouble")]


def test_lines_wait_for_the_engine_to_say_where_they_go() -> None:
    log, lines = plugin._Log(), []
    log.write(3, "a", "early")
    log.connect(lambda *line: lines.append(line))
    log.write(3, "a", "late")
    assert lines == [(3, "a", "early"), (3, "a", "late")]


def test_unknown_things_have_a_status(tmp_path: Path) -> None:
    loaded = Plugin(package(tmp_path, mine=algorithm()))
    assert loaded.new(bytes(16), b"", 1) == (UNKNOWN_ALGORITHM, 0)
    bridge = Bridge(loaded)
    assert bridge.raw(99) == (UNKNOWN_METHOD, b"")
    assert loaded.free(bridge.handle) == OK
    assert loaded.free(bridge.handle) == INVALID_HANDLE
    assert bridge.raw(STEP) == (INVALID_HANDLE, b"")


# What a package may look like.


def test_a_project_is_named_by_its_description_and_may_have_several_files(tmp_path: Path) -> None:
    loaded = Plugin(
        package(
            tmp_path,
            pyproject='[project]\nname = "my-strategies"\n',
            helper="LIMIT = 5\n",
            src__one="from neurotrader import Algorithm\nimport two\n" + algorithm(),
            src__two=algorithm(identity=str(uuid.uuid4()), name="Other"),
        )
    )
    manifest = json.loads(loaded.manifest())
    assert manifest["name"] == "my-strategies"
    assert [entry["name"] for entry in manifest["algorithms"]] == ["Mine", "Other"]


def test_two_packages_with_the_same_file_names_share_an_interpreter(tmp_path: Path) -> None:
    def make(directory: str, quantity: int, identity: str) -> Plugin:
        body = "def store_state(self): return helper.VALUE"
        return Plugin(
            package(
                tmp_path / directory,
                helper=f"VALUE = {quantity}\n",
                strategy="import helper\n" + algorithm(body, identity=identity),
            ),
            shared=True,
        )

    before = list(sys.path)
    first, second = make("a", 1, ID), make("b", 2, str(uuid.uuid4()))
    assert [Bridge(loaded).call(STORE) for loaded in (first, second)] == [{"state": 1}, {"state": 2}]
    assert sys.path == before
    assert not {"helper", "strategy"} & sys.modules.keys()


def test_a_file_that_serves_without_the_guard_still_loads(tmp_path: Path) -> None:
    Plugin(package(tmp_path, mine=algorithm() + "\nnt.serve(Mine)\n"))


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({}, "no Python file"),
        ({"mine": "x = 1\n"}, "defines no algorithm"),
        ({"mine": algorithm(identity="")}, "Mine needs an id"),
        ({"json": algorithm()}, "json.py has the name of a module that Python already has"),
        ({"one": algorithm(), "two": algorithm(name="Two")}, "Mine and Two have the same id"),
        ({"mine": algorithm(), "pyproject": "["}, "pyproject.toml cannot be read"),
    ],
)
def test_a_package_that_cannot_be_used_says_why(tmp_path: Path, files: dict[str, str], message: str) -> None:
    with pytest.raises(PackageError, match=message):
        Plugin(package(tmp_path, **files), shared=True)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("import neurotrader\nimport not_there\n", "No module named 'not_there' (mine.py, line 2)"),
        ("import neurotrader\ndef broken(:\n", "(mine.py, line 2)"),
    ],
)
def test_a_file_that_fails_is_described_by_its_line(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises((ImportError, SyntaxError)) as raised:
        Plugin(package(tmp_path, mine=text), shared=True)
    assert message in plugin.describe(raised.value)


def test_the_engine_gets_the_plugin_or_the_reason(tmp_path: Path, interpreter: Lines) -> None:
    found, reason = plugin.load(package(tmp_path / "good", mine=algorithm()), True)
    assert found is not None
    assert reason == ""
    assert json.loads(found.manifest())["name"] == "good"

    for name, text, message in [
        ("exits", "raise SystemExit(3)", "SystemExit: 3 (mine.py, line 1)"),
        ("interrupted", "raise KeyboardInterrupt", "KeyboardInterrupt (mine.py, line 1)"),
        ("empty", "x = 1", "defines no algorithm"),
    ]:
        found, reason = plugin.load(package(tmp_path / name, mine=text), True)
        assert found is None
        assert message in reason


def test_a_missing_package_is_named_with_what_there_is(tmp_path: Path) -> None:
    _, reason = plugin.load(package(tmp_path, mine="import nobody_has_this"), False)
    assert "No module named 'nobody_has_this' (mine.py, line 1). A plugin can import the standard library" in reason


def test_starting_prepares_the_interpreter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The process is the engine's: nothing may start it a second time, and the machine's processors are shared out."""
    monkeypatch.setattr(sys, "executable", "engine")
    monkeypatch.setenv("OMP_NUM_THREADS", "4")
    monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
    plugin.start()
    assert sys.executable == ""
    assert os.environ["OPENBLAS_NUM_THREADS"] == "1"
    assert os.environ["OMP_NUM_THREADS"] == "4", "a choice that was made stays"

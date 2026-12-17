# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The commands, each in a Python of its own, as an author runs them."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ALGORITHM = """
import neurotrader as nt

class Mine(nt.Algorithm):
    id = "0d4be6c5-1c0c-4f4c-8f3a-6a1c5b1f2e90"
    def step(self, step):
        return [nt.buy(self.ticker, 1.0)]
    def setup(self, tickers):
        self.ticker = tickers[0]

print("imported")
nt.serve(Mine)
"""

TEST = """
import unittest
from mine import Mine
from neurotrader.testing import Run, ticker

class Buys(unittest.TestCase):
    def test_it_buys(self):
        self.assertEqual(len(Run(Mine(), ticker("BTC", "EUR")).step(100.0)), EXPECTED)
"""


def write(folder: Path, **files: str) -> None:
    for name, text in files.items():
        path = folder / f"{name.replace('__', '/')}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")


def run(folder: Path, command: str) -> tuple[int, str]:
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent / "src")}
    done = subprocess.run(
        [sys.executable, "-m", "neurotrader", command], cwd=folder, env=environment, capture_output=True, text=True
    )
    return done.returncode, done.stdout + done.stderr


def test_a_plugin_is_checked_and_packed(tmp_path: Path) -> None:
    folder = tmp_path / "my plugin"
    write(folder, mine=ALGORITHM, rules__deep="", tests__test_mine=TEST, build__old="", env__x="", mine2="")
    (folder / "my-venv").mkdir()
    (folder / "my-venv" / "pyvenv.cfg").write_text("")
    (folder / ".hidden").write_text("")
    code, output = run(folder, "build")
    assert code == 0, output
    assert "Mine (0d4be6c5-1c0c-4f4c-8f3a-6a1c5b1f2e90)" in output
    assert "print: imported" in output
    archive = folder / "dist" / "my-plugin.zip"
    with zipfile.ZipFile(archive) as packed:
        assert packed.namelist() == ["mine.py", "mine2.py", "rules/deep.py", "tests/test_mine.py"]
    before = archive.read_bytes()
    assert run(folder, "build")[0] == 0
    assert archive.read_bytes() == before, "the same files are the same archive"


def test_a_plugin_that_does_not_load_is_not_packed(tmp_path: Path) -> None:
    write(tmp_path, mine="import neurotrader\n1 / 0\n")
    code, output = run(tmp_path, "build")
    assert code == 1
    assert "The plugin cannot be loaded: ZeroDivisionError: division by zero (mine.py, line 2)" in output
    assert "Traceback" in output
    assert not (tmp_path / "dist").exists()


def test_the_tests_of_a_project_run(tmp_path: Path) -> None:
    write(tmp_path, mine=ALGORITHM)
    code, output = run(tmp_path, "test")
    assert code == 1
    assert "There are no tests" in output

    write(tmp_path, tests__test_mine=TEST.replace("EXPECTED", "1"))
    code, output = run(tmp_path, "test")
    assert code == 0, output
    assert "test_it_buys" in output
    write(tmp_path, tests__test_mine=TEST.replace("EXPECTED", "2"))
    assert run(tmp_path, "test")[0] == 1
    assert not list(tmp_path.rglob("__pycache__"))


def test_the_example_plugin_builds_and_passes_its_tests(tmp_path: Path) -> None:
    """Neurotrader starts a project written by hand from this example, and the assistant reads it."""
    project = tmp_path / "trend"
    shutil.copytree(
        Path(__file__).parent.parent / "examples/trend", project, ignore=shutil.ignore_patterns("__pycache__")
    )
    for command in ("build", "test"):
        ran = subprocess.run(
            [sys.executable, "-B", "-m", "neurotrader", command], cwd=project, capture_output=True, text=True
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr
    assert [path.name for path in (project / "dist").iterdir()] == ["trend.zip"]

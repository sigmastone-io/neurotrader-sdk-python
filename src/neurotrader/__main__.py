# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""``python -m neurotrader``: check, try and pack a plugin without Neurotrader.

``build`` imports the files as Neurotrader does and writes the archive that can be uploaded there. ``test`` runs the
project's tests.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import traceback
import unittest
import zipfile
from collections.abc import Iterator, Sequence
from pathlib import Path

from . import __version__, plugin, server

# What lies in a project's folder and is not part of the plugin. Neurotrader leaves out the same when it packs a folder
# itself, as does everything whose name begins with a dot.
_LEFT_OUT = {"__pycache__", "__MACOSX", "venv", "env", "node_modules", "site-packages"}
_LEFT_OUT_AT_THE_TOP = {"build", "dist", "assistant"}


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m neurotrader", description="Work on a plugin for Neurotrader.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("build", "check the plugin, and write the archive to upload to the folder dist"),
        ("test", "run the tests in the folder tests, and in files called test_*.py"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("folder", nargs="?", default=".", type=Path, help="the project, if it is another folder")
    given = parser.parse_args(arguments)
    folder: Path = given.folder.resolve()
    if not folder.is_dir():
        parser.error(f"{given.folder} is not a folder")
    # Python takes a compiled copy for current when the second and the size of its source are the same, so a file edited
    # twice within a second could be tested as it was before. It also keeps __pycache__ out of the author's folder.
    sys.dont_write_bytecode = True
    return _build(folder) if given.command == "build" else _test(folder)


def _build(folder: Path) -> int:
    say = sys.stdout
    logging.getLogger().setLevel(logging.INFO)
    plugin.start(lambda level, target, message: print(f"{target}: {message}", file=say))
    try:
        made = plugin.Plugin(str(folder))
        manifest = json.loads(made.manifest())
    except BaseException as error:  # the author's files may end the program
        if not isinstance(error, plugin.PackageError):
            print("".join(traceback.format_exception(error)).rstrip(), file=say)
        print(f"The plugin cannot be loaded: {plugin.describe(error)}", file=say)
        return 1
    for algorithm in manifest["algorithms"]:
        print(f"{algorithm['name']} ({algorithm['id']})", file=say)

    name = re.sub(r"[^A-Za-z0-9._-]+", "-", manifest["name"]).strip("-.") or "plugin"
    archive = folder / "dist" / f"{name}.zip"
    archive.parent.mkdir(exist_ok=True)
    # Only the last one: whoever takes the archive from here takes the one there is.
    for old in archive.parent.glob("*.zip"):
        old.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as packed:
        for file in sorted(_files(folder, folder)):
            # With a time that never changes, so that the same files are the same archive.
            entry = zipfile.ZipInfo(file)
            entry.compress_type = zipfile.ZIP_DEFLATED
            packed.writestr(entry, (folder / file).read_bytes())
    print(f"Wrote dist/{archive.name}", file=say)
    return 0


def _files(root: Path, folder: Path) -> Iterator[str]:
    for path in folder.iterdir():
        if path.name.startswith(".") or path.name in _LEFT_OUT or path.is_symlink():
            continue
        if path.is_file():
            yield path.relative_to(root).as_posix()
        elif (folder != root or path.name not in _LEFT_OUT_AT_THE_TOP) and not (path / "pyvenv.cfg").is_file():
            yield from _files(root, path)


def _test(folder: Path) -> int:
    # A file that serves its algorithm at its end is imported by a test like any other.
    server.IN_ENGINE = True
    root = folder / "src" if (folder / "src").is_dir() else folder
    sys.path.insert(0, str(root))
    tests = folder / "tests"
    suite = unittest.defaultTestLoader.discover(
        str(tests if tests.is_dir() else folder), top_level_dir=str(tests if tests.is_dir() else folder)
    )
    if suite.countTestCases() == 0:
        print("There are no tests. They are classes of unittest.TestCase, in files called test_*.py.")
        return 1
    return 0 if unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The plugin form: the engine imports the author's files and calls the class itself.

An author does not use this module. The engine's bridge does: a native library that has the functions of every plugin,
runs the interpreter, and passes each call to a :class:`Plugin`. Everything that is about Python is here and not in the
bridge, so that it can be tested without an engine. ``doc/31. plugin-languages.md`` of the engine is the design.
"""

from __future__ import annotations

import importlib
import io
import itertools
import json
import logging
import os
import re
import sys
import threading
import tomllib
import traceback
import types
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

from . import __version__, server
from ._frames import FrameError, FrameStep, read_fills, write_actions
from .algorithm import Algorithm
from .errors import Refusal
from .indicators import declaration
from .market import Ticker
from .rules import read_rules
from .session import capture, decide, restore
from .trading import Fill, SubmitOrder

ABI_VERSION = 3

# The statuses and methods of the Rust SDK (src/abi/status.rs and src/abi/method.rs).
OK = 0
UNKNOWN_METHOD = -2
UNKNOWN_ALGORITHM = -3
INVALID_HANDLE = -4
INVALID_INPUT = -5
REFUSED = -6
RAISED = -7

Sink = Callable[[int, str, str], None]
"""Writes one line to the engine's log: a level from 1 (error) to 5 (trace), where it came from, and the text."""


class PackageError(Exception):
    """The author's files cannot be used as a plugin. The message is for the author."""


class _Log(logging.Handler):
    """Everything the interpreter says, on its way to the engine's log.

    Lines wait here until the engine has said where they go, which it does after it has read the manifest.
    """

    WAITING = 1_000

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(logging.Formatter("%(message)s"))
        self._sink: Sink | None = None
        self._waiting: deque[tuple[int, str, str]] = deque(maxlen=self.WAITING)

    def connect(self, sink: Sink) -> None:
        self._sink = sink
        while self._waiting:
            sink(*self._waiting.popleft())

    def write(self, level: int, target: str, message: str) -> None:
        if self._sink is None:
            self._waiting.append((level, target, message))
        else:
            self._sink(level, target, message)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.write(_level(record.levelno), record.name, self.format(record))
        except Exception:
            self.handleError(record)


def _level(number: int) -> int:
    for level, least in enumerate((logging.ERROR, logging.WARNING, logging.INFO, logging.DEBUG), start=1):
        if number >= least:
            return level
    return 5


class _Lines(io.TextIOBase):
    """A standard stream whose lines go to the engine's log, because a plugin has no terminal."""

    LONGEST = 100_000

    def __init__(self, level: int, target: str) -> None:
        self._level = level
        self._target = target
        self._rest = ""

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        *lines, self._rest = (self._rest + text).split("\n")
        if len(self._rest) > self.LONGEST:
            lines.append(self._rest)
            self._rest = ""
        for line in lines:
            if line:
                LOG.write(self._level, self._target, line)
        return len(text)


LOG = _Log()


def start(sink: Sink | None = None) -> None:
    """Prepares the interpreter. Called once in a process, before the first package is loaded."""
    server.IN_ENGINE = True
    # A library that starts a program of its own asks here which one is Python. The engine is not.
    sys.executable = ""
    # Many runs compute at once, one on each processor, and NumPy would otherwise start as many threads in each of them.
    for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(variable, "1")
    sys.stdout = _Lines(3, "print")
    sys.stderr = _Lines(2, "stderr")
    root = logging.getLogger()
    if LOG not in root.handlers:
        root.addHandler(LOG)
    if sink is not None:
        LOG.connect(sink)


def connect(address: int) -> None:
    """Sends the log to the engine's function at ``address``."""
    import ctypes

    text, size = ctypes.c_char_p, ctypes.c_size_t
    function = ctypes.CFUNCTYPE(None, ctypes.c_uint32, text, size, text, size)(address)

    def sink(level: int, target: str, message: str) -> None:
        where, what = target.encode(errors="replace"), message.encode(errors="replace")
        function(level, where, len(where), what, len(what))

    LOG.connect(sink)


_LOADING = threading.Lock()


class Plugin:
    """One author's package, and the instances the engine has made of its algorithms."""

    def __init__(self, directory: str, *, shared: bool = False) -> None:
        """Imports the package at ``directory``.

        ``shared`` says that other plugins use this interpreter. Two authors may both have called a file ``strategy``,
        so the modules of each are then taken out of the interpreter's common list once they are imported. The classes
        keep them alive. What stops working is importing one of the package's own files later, inside a function.
        """
        with _LOADING:
            self.name, classes = _import_package(Path(directory), shared)
        self._classes: dict[str, type[Algorithm]] = {}
        definitions = []
        for cls in classes:
            definition = cls.definition()
            identity = definition["id"]
            if identity in self._classes:
                raise PackageError(
                    f"{self._classes[identity].__name__} and {cls.__name__} have the same id, {identity}"
                )
            self._classes[identity] = cls
            definitions.append({**definition, "host_indicators": True})
        self._manifest = {
            "name": self.name,
            "abi_version": ABI_VERSION,
            "sdk_version": __version__,
            "algorithms": definitions,
        }
        self._instances: dict[int, _Instance] = {}
        self._handles = itertools.count(1)

    def manifest(self) -> bytes:
        return _json(self._manifest)

    def new(self, identity: bytes, parameters: bytes, seed: int) -> tuple[int, int]:
        """A status and a handle.

        The algorithm itself is made at the first call, because this one has no way to say why it was refused.
        """
        cls = self._classes.get(str(UUID(bytes=identity)))
        if cls is None:
            return UNKNOWN_ALGORITHM, 0
        handle = next(self._handles)
        self._instances[handle] = _Instance(cls, parameters, seed)
        return OK, handle

    def call(self, handle: int, method: int, payload: bytes) -> tuple[int, bytes]:
        """A status and a payload, which is a message for every status but ``OK``. Nothing is ever raised."""
        instance = self._instances.get(handle)
        if instance is None:
            return INVALID_HANDLE, b""
        function = _METHODS.get(method)
        if function is None:
            return UNKNOWN_METHOD, b""
        try:
            return OK, function(instance, payload)
        except Refusal as refusal:
            return REFUSED, str(refusal).encode(errors="replace")
        except FrameError as error:
            return INVALID_INPUT, str(error).encode(errors="replace")
        except BaseException as error:  # sys.exit() in a strategy must not be able to end the engine
            instance.report(error)
            return RAISED, describe(error).encode(errors="replace")

    def free(self, handle: int) -> int:
        return INVALID_HANDLE if self._instances.pop(handle, None) is None else OK


def load(directory: str, shared: bool) -> tuple[Plugin | None, str]:
    """The plugin at ``directory``, or why there is none. Nothing is ever raised."""
    try:
        return Plugin(directory, shared=shared), ""
    except BaseException as error:  # the author's files run here, and sys.exit() is as good as any other failure
        if not isinstance(error, PackageError):
            LOG.write(1, Path(directory).name, "".join(traceback.format_exception(error)).rstrip())
        return None, describe(error)


class _Instance:
    """One algorithm in one run."""

    def __init__(self, cls: type[Algorithm], parameters: bytes, seed: int) -> None:
        self._cls = cls
        self._parameters = parameters
        self._seed = seed
        self._algorithm: Algorithm | None = None
        self._tickers: frozenset[str] = frozenset()
        self._columns: list[str] = []
        self._fills: tuple[Fill, ...] = ()
        self._steps = 0
        self._reported: set[str] = set()

    @property
    def algorithm(self) -> Algorithm:
        if self._algorithm is None:
            parameters = json.loads(self._parameters) if self._parameters else None
            algorithm = self._cls.from_parameters(parameters)
            # Its own handler keeps lines for a reply, and there is none here. They go to the root logger's handler.
            algorithm.log.handlers = []
            algorithm.seed(self._seed)
            self._algorithm = algorithm
        return self._algorithm

    def report(self, error: BaseException) -> None:
        """Puts the traceback in the log, once for each kind of failure: a strategy that fails at one step often fails
        at the next million as well, and the engine reports every one of them in a line of its own."""
        text = "".join(traceback.format_exception(error)).rstrip()
        if text not in self._reported and len(self._reported) < 20:
            self._reported.add(text)
            LOG.write(1, self._cls.display_name(), text)

    def validate(self, payload: bytes) -> bytes:
        self.algorithm.validate(self.algorithm._arrange(_tickers(json.loads(payload))))
        return b""

    def setup(self, payload: bytes) -> bytes:
        request = json.loads(payload)
        tickers = _tickers(request["tickers"])
        self._columns = [series["column"] for series in request["series"]]
        self._tickers = frozenset(ticker.id for ticker in tickers)
        self.algorithm._rules = read_rules(request["rules"])
        self.algorithm.setup(self.algorithm._arrange(tickers))
        return b""

    def step(self, payload: bytes) -> bytes:
        self._steps += 1
        fills, self._fills = self._fills, ()
        actions = decide(self.algorithm, FrameStep(payload, self._steps, self._columns, fills))
        for action in actions:
            if isinstance(action, SubmitOrder) and action.ticker not in self._tickers:
                raise ValueError(f"step() returned an order on {action.ticker}, which this algorithm does not read")
        return write_actions(actions)

    def fills(self, payload: bytes) -> bytes:
        self._fills += read_fills(payload)
        return b""

    def parameters(self, _: bytes) -> bytes:
        parameters = self.algorithm.parameters()
        return b"" if parameters is None else _json(parameters)

    def indicators(self, _: bytes) -> bytes:
        document = declaration(self.algorithm.indicators())
        return b"" if document is None else _json(document)

    def store_state(self, _: bytes) -> bytes:
        state = capture(self.algorithm)
        return b"" if state is None else _json(state)

    def restore_state(self, payload: bytes) -> bytes:
        restore(self.algorithm, json.loads(payload))
        return b""


_METHODS: dict[int, Callable[[_Instance, bytes], bytes]] = {
    1: _Instance.validate,
    2: _Instance.setup,
    3: _Instance.step,
    4: _Instance.parameters,
    5: _Instance.indicators,
    6: _Instance.store_state,
    7: _Instance.restore_state,
    8: _Instance.fills,
}


def _json(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode()


def _tickers(wire: Sequence[Any]) -> tuple[Ticker, ...]:
    return tuple(Ticker.from_wire(ticker) for ticker in wire)


def describe(error: BaseException) -> str:
    """An exception in one line, with the place in the author's code where it came from."""
    if isinstance(error, PackageError):
        return str(error)
    what = "".join(traceback.format_exception_only(error)).strip().splitlines()[-1]
    if isinstance(error, SyntaxError) and error.filename:
        return f"{what} ({Path(error.filename).name}, line {error.lineno})"
    ours = str(Path(__file__).parent)
    frames = [
        frame for frame in traceback.extract_tb(error.__traceback__) if not frame.filename.startswith((ours, "<"))
    ]
    if frames:
        what = f"{what} ({Path(frames[-1].filename).name}, line {frames[-1].lineno})"
    if isinstance(error, ModuleNotFoundError):
        # The usual case is a package that is installed in the author's own Python.
        what += ". A plugin can import the standard library, NumPy, and the files that come with it"
    return what


# What lies beside an algorithm in a project and is not one.
_NOT_ALGORITHMS = re.compile(r"(setup|conftest|test|tests|test_.*|.*_test|examples?|docs?)$")


def _import_package(directory: Path, shared: bool) -> tuple[str, list[type[Algorithm]]]:
    """The name of the package, and the algorithms its modules define."""
    project: dict[str, Any] = {}
    description = directory / "pyproject.toml"
    if description.is_file():
        try:
            project = tomllib.loads(description.read_text("utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            raise PackageError(f"pyproject.toml cannot be read: {error}") from None
    root = directory / "src" if (directory / "src").is_dir() else directory
    modules = sorted(_modules(root))
    if not modules:
        raise PackageError("the package has no Python file at its top, where the engine looks for algorithms")

    before = set(sys.modules)
    # First, so that a file of the author's is found before an installed package of the same name.
    sys.path.insert(0, str(root))
    importlib.invalidate_caches()
    try:
        imported = [importlib.import_module(name) for name in modules]
    finally:
        own = {name for name in set(sys.modules) - before if _is_under(sys.modules[name], root)}
        if shared:
            sys.path.remove(str(root))
            for name in own:
                del sys.modules[name]

    for module in imported:
        # An installed or built-in module of that name was there first, and the author's file was never read.
        if not _is_under(module, root):
            raise PackageError(
                f"{module.__name__}.py has the name of a module that Python already has; rename the file"
            )
    name = str(project.get("project", {}).get("name") or directory.name)
    return name, _algorithms(imported, own)


def _modules(root: Path) -> Iterable[str]:
    for path in root.iterdir():
        name = path.stem if path.suffix == ".py" else path.name
        if path.is_dir() and not (path / "__init__.py").is_file():
            continue
        if path.is_file() and path.suffix != ".py":
            continue
        if name.isidentifier() and not name.startswith("_") and not _NOT_ALGORITHMS.fullmatch(name):
            yield name


def _is_under(module: types.ModuleType, root: Path) -> bool:
    file = getattr(module, "__file__", None)
    return file is not None and Path(file).resolve().is_relative_to(root.resolve())


def _algorithms(imported: Sequence[types.ModuleType], own: set[str]) -> list[type[Algorithm]]:
    found: list[type[Algorithm]] = []
    for module in imported:
        for value in vars(module).values():
            # A class from an installed package is somebody else's algorithm, which the author built on.
            if (
                isinstance(value, type)
                and issubclass(value, Algorithm)
                and value.__module__ in own
                and value not in found
            ):
                found.append(value)
    if not found:
        raise PackageError("the package defines no algorithm: there is no subclass of neurotrader.Algorithm in it")
    # Looked up in the class itself, because a subclass inherits the id of its base and would be listed as it.
    named = [cls for cls in found if cls.__dict__.get("id")]
    if not named:
        raise PackageError(f"{found[0].__name__} needs an id, a UUID that never changes; python -m uuid prints one")
    return named

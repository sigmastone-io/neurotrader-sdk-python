# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

"""The two ways the engine reaches a program: HTTP and WebSocket.

The protocol has no authentication. The server therefore listens on the loopback address unless told otherwise, and it
refuses what a browser sends, so that a web page the user has open cannot drive the algorithm. A browser names the page
in the ``Origin`` header of every ``POST`` and of every WebSocket, and the engine sends none.
"""

from __future__ import annotations

import ipaddress
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import TYPE_CHECKING, Literal, Self

from .session import Factory, Program

if TYPE_CHECKING:
    from websockets.sync.server import Server as WebSocketServer
    from websockets.sync.server import ServerConnection

SUBPROTOCOL = "neurotrader.algorithm"

MAX_MESSAGE = 64 * 1024 * 1024
"""Far above any step. It bounds what one request can make the program hold."""

Transport = Literal["http", "websocket"]

IN_ENGINE = False
"""Set where the engine itself imports the file, see :mod:`neurotrader.plugin`. :func:`serve` then does nothing: a file
that calls it without the guard ``if __name__ == "__main__"`` would otherwise never finish loading."""


class Server:
    """Serves an algorithm in the background. Use it as a context manager, or call :meth:`start` and :meth:`stop`.

    :func:`serve` is the short form for a program that does nothing else.
    """

    def __init__(
        self, factory: Factory, *, host: str = "127.0.0.1", port: int = 9000, transport: Transport = "http"
    ) -> None:
        if transport not in ("http", "websocket"):
            raise ValueError(f"transport must be 'http' or 'websocket', not {transport!r}")
        self.program = Program(factory)
        # One instance is made and thrown away, so that a mistake shows here and not when a run starts.
        algorithm = self.program.make()
        algorithm.indicators()
        self.name = algorithm.display_name()
        self._host = host
        self._port = port
        self._transport = transport
        self._server: ThreadingHTTPServer | WebSocketServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """The address to give to ``Remote``."""
        if self._server is None:
            raise RuntimeError("the server has not been started")
        socket = self._server.socket
        host, port = socket.getsockname()[:2]
        scheme = "http" if self._transport == "http" else "ws"
        return f"{scheme}://{f'[{host}]' if ':' in host else host}:{port}/"

    def start(self) -> None:
        if self._server is not None:
            raise RuntimeError("the server is already started")
        self._server = self._http() if self._transport == "http" else self._websocket()
        self._thread = threading.Thread(target=self._server.serve_forever, name="neurotrader-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is None or self._thread is None:
            return
        self._server.shutdown()
        self._thread.join()
        if isinstance(self._server, ThreadingHTTPServer):
            self._server.server_close()
        self._server = None
        self._thread = None

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.stop()

    def _http(self) -> ThreadingHTTPServer:
        program = self.program

        class Handler(_HttpHandler):
            pass

        Handler.program = program
        server = _HttpServer((self._host, self._port), Handler)
        return server

    def _websocket(self) -> WebSocketServer:
        try:
            from websockets.sync.server import serve
            from websockets.typing import Subprotocol
        except ImportError:
            raise RuntimeError("the WebSocket transport needs a package: pip install neurotrader[websocket]") from None
        return serve(
            self._connection,
            self._host,
            self._port,
            origins=[None],
            subprotocols=[Subprotocol(SUBPROTOCOL)],
            compression=None,
            max_size=MAX_MESSAGE,
            # Engines up to 1.0.0-beta.4 read their side only while they wait for a reply. Between two steps of a live
            # run they do not answer a ping, and the server would take a healthy connection for a dead one.
            ping_interval=None,
        )

    def _connection(self, connection: ServerConnection) -> None:
        for frame in connection:
            if not isinstance(frame, str):
                connection.close(1003, "this program speaks JSON; set the encoding of Remote to json")
                return
            answer = self.program.answer(frame, log_in_reply=False)
            for entry in answer.log:
                notification = {"jsonrpc": "2.0", "method": "log", "params": entry}
                connection.send(json.dumps(notification, separators=(",", ":")))
            if answer.reply is not None:
                connection.send(answer.reply)


class _HttpServer(ThreadingHTTPServer):
    # On Windows this option would let a second program take the same port, and the engine would reach either of them.
    allow_reuse_address = os.name != "nt"


class _HttpHandler(BaseHTTPRequestHandler):
    program: Program

    protocol_version = "HTTP/1.1"  # keeps the connection between two steps
    wbufsize = -1  # the headers and the body leave together
    disable_nagle_algorithm = True

    def do_POST(self) -> None:
        if self.headers.get("Origin") is not None:
            self.send_error(403, "Requests from a web page are not accepted")
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(415, "This program speaks JSON; set the encoding of Remote to json")
            return
        try:
            length = int(self.headers["Content-Length"])
        except (TypeError, ValueError):
            self.send_error(411)
            return
        if not 0 <= length <= MAX_MESSAGE:
            self.send_error(413)
            return
        body = (self.program.answer(self.rfile.read(length), log_in_reply=True).reply or "").encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Says nothing. A line for every step would bury what the algorithm prints."""


def serve(factory: Factory, *, host: str = "127.0.0.1", port: int = 9000, transport: Transport = "http") -> None:
    """Serves an algorithm to the engine until Ctrl+C, and prints the address to give to ``Remote``.

    ``factory`` makes one algorithm, and is called for every run. A class is enough where every argument has a default.
    To set them, pass ``lambda: Crossover(fast=5)``.

    ``port=0`` takes any free port. ``transport="websocket"`` needs the extra ``neurotrader[websocket]``, and is faster
    for a backtest. A ``host`` other than the loopback address lets every machine that can reach it use the algorithm.
    """
    if IN_ENGINE:
        return
    with Server(factory, host=host, port=port, transport=transport) as server:
        print(f"Serving {server.name} at {server.url}", flush=True)
        if not _is_loopback(host):
            print("Other machines can reach this address, and nothing checks who they are.", file=sys.stderr)
        print("Add the algorithm Remote to a simulation and give it this address. Ctrl+C stops.", flush=True)
        # Waits in short pieces, because Windows does not deliver Ctrl+C to a wait without an end.
        stopped = threading.Event()
        try:
            while not stopped.wait(0.5):
                pass
        except KeyboardInterrupt:
            pass


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

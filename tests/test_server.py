# SPDX-FileCopyrightText: 2026 Sigmastone OÜ
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import http.client
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from conftest import BTC, BTCEUR, step
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect
from websockets.typing import Origin, Subprotocol

import neurotrader as nt

sys.path.insert(0, str(Path(__file__).parents[1] / "examples"))

from crossover import Crossover

JSON = {"Content-Type": "application/json"}
SUBPROTOCOLS = [Subprotocol("neurotrader.algorithm")]


def request(method: str, params: dict[str, Any], number: int | None = 1) -> str:
    message = {"jsonrpc": "2.0", "method": method, "params": {"session": "s", **params}}
    return json.dumps(message if number is None else {**message, "id": number})


def crossing() -> list[tuple[str, dict[str, Any]]]:
    """A run in which the fast average crosses the slow one upwards, then downwards."""
    holding = {BTC: {"free": "2.05", "frozen": "0"}}
    return [
        ("initialize", {"protocol": [2], "seed": 1}),
        ("validate", {"tickers": [BTCEUR]}),
        ("setup", {"tickers": [BTCEUR], "rules": {BTCEUR["id"]: {"quantity_step": "0.1"}}}),
        ("step", step(1, indicators={"fast": None, "slow": None})),
        ("step", step(2, indicators={"fast": 1.0, "slow": 2.0})),
        ("step", step(3, "7.0", indicators={"fast": 3.0, "slow": 2.0})),
        ("step", step(4, "10.0", indicators={"fast": 1.0, "slow": 2.0}, holdings=holding)),
    ]


def check(results: list[dict[str, Any]]) -> None:
    warming, level, up, down = (result["actions"] for result in results[3:])
    assert warming == level == []
    assert (up[0]["order"]["side"], up[0]["order"]["quantity"]) == ("buy", "141.4")
    assert (down[0]["order"]["side"], down[0]["order"]["quantity"]) == ("sell", "2.0")


def open_http(server: nt.Server) -> http.client.HTTPConnection:
    address = urlsplit(server.url)
    assert address.hostname is not None
    return http.client.HTTPConnection(address.hostname, address.port, timeout=10)


def test_a_run_over_http_keeps_one_connection() -> None:
    with nt.Server(Crossover, port=0) as server:
        connection = open_http(server)
        results = []
        sockets = set()
        for method, params in crossing():
            connection.request("POST", "/", request(method, params), JSON)
            sockets.add(connection.sock)
            response = connection.getresponse()
            assert response.status == 200
            results.append(json.loads(response.read())["result"])
        check(results)
        assert len(sockets) == 1
        assert results[5]["log"][0]["message"] == "the averages crossed at 7.0"

        connection.request("POST", "/", request("terminate", {}, None), JSON)
        assert connection.getresponse().read() == b""
        assert server.program.sessions == 0
        connection.close()


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({**JSON, "Origin": "https://example.com"}, 403),
        ({"Content-Type": "text/plain"}, 415),
        ({"Content-Type": "application/msgpack"}, 415),
        ({**JSON, "Content-Length": "x"}, 411),
        ({**JSON, "Content-Length": str(2**40)}, 413),
    ],
)
def test_what_the_engine_would_not_send_is_refused(headers: dict[str, str], status: int) -> None:
    with nt.Server(Crossover, port=0) as server:
        connection = open_http(server)
        connection.putrequest("POST", "/")
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == status
        response.read()
        connection.close()


def test_a_run_over_a_websocket_sends_its_log_beside_the_replies() -> None:
    with (
        nt.Server(Crossover, port=0, transport="websocket") as server,
        connect(server.url, subprotocols=SUBPROTOCOLS) as socket,
    ):
        assert socket.subprotocol == "neurotrader.algorithm"
        results = []
        log = []
        for method, params in crossing():
            socket.send(request(method, params))
            while "id" not in (message := json.loads(socket.recv(timeout=10))):
                log.append(message)
            results.append(message["result"])
        check(results)
        assert [entry["method"] for entry in log] == ["log", "log"]
        assert "log" not in results[5]


def test_a_websocket_refuses_a_web_page_and_another_encoding() -> None:
    with nt.Server(Crossover, port=0, transport="websocket") as server:
        with pytest.raises(InvalidStatus):
            connect(server.url, origin=Origin("https://example.com"), subprotocols=SUBPROTOCOLS)
        with connect(server.url, subprotocols=SUBPROTOCOLS) as socket:
            socket.send(b"\x80")
            with pytest.raises(ConnectionClosed, match="JSON"):
                socket.recv(timeout=10)


def test_a_mistake_shows_when_the_server_is_made() -> None:
    with pytest.raises(TypeError, match="makes an Algorithm"):
        nt.Server(lambda: "x")  # type: ignore[arg-type,return-value]
    with pytest.raises(ValueError, match="transport"):
        nt.Server(Crossover, transport="carrier pigeon")  # type: ignore[arg-type]


def test_a_port_is_not_shared() -> None:
    with nt.Server(Crossover, port=0) as server, pytest.raises(OSError):
        nt.Server(Crossover, port=urlsplit(server.url).port or 0).start()

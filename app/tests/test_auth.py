import asyncio

import httpx2
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

import server
from tests._fake import ME, build, mcp_session


@pytest.mark.parametrize(
    "header, key",
    [("ak_1", "ak_1"), ("Bearer ak_1", "ak_1"), ("bearer  ak_1 ", "ak_1"), ("  ak_1  ", "ak_1")],
)
def test_strip_scheme(header, key):
    assert server.strip_scheme(header) == key


def _send(header: str | None) -> httpx2.Request:
    """Run KarakeepKeyAuth over a request with `header` as the captured client
    Authorization, and return the outgoing request."""
    reset = server._incoming_auth.set(header)
    try:
        return next(server.KarakeepKeyAuth().auth_flow(httpx2.Request("GET", "http://k/api/v1/tags")))
    finally:
        server._incoming_auth.reset(reset)


@pytest.mark.parametrize("header", ["ak_1", "Bearer ak_1"])
def test_key_is_forwarded_as_bearer(header):
    assert _send(header).headers["Authorization"] == "Bearer ak_1"


@pytest.mark.parametrize("header", [None, "", "Bearer "])
def test_missing_key_raises(header):
    with pytest.raises(RuntimeError, match="No client Authorization"):
        _send(header)


def _wrapped_app():
    async def echo(request):
        return PlainTextResponse(server._incoming_auth.get() or "")

    async def ok(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[
        Route(server.DEFAULT_PATH, echo, methods=["GET", "POST"]),
        Route(server.HEALTH_PATH, ok, methods=["GET"]),
        Route(server.FAVICON_PATH, ok, methods=["GET"]),
    ])
    return server.TokenCaptureMiddleware(app)


def test_missing_auth_on_mcp_returns_401():
    r = TestClient(_wrapped_app()).post(server.DEFAULT_PATH)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path", [server.HEALTH_PATH, server.FAVICON_PATH])
def test_health_and_favicon_open_without_auth(path):
    assert TestClient(_wrapped_app()).get(path).status_code == 200


def test_auth_header_captured_into_contextvar():
    r = TestClient(_wrapped_app()).post(server.DEFAULT_PATH, headers={"Authorization": "Bearer ak_1"})
    assert r.text == "Bearer ak_1"


def test_favicon_sends_to_karakeeps(monkeypatch):
    monkeypatch.setenv(server.PUBLIC_URL_ENV, "https://karakeep.example")
    app = build(lambda r: httpx2.Response(404)).http_app(path=server.DEFAULT_PATH)
    r = TestClient(server.wrap_app(app, "token")).get(server.FAVICON_PATH, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://karakeep.example/favicon.ico"


def test_full_chain_forwards_the_key():
    """Client sends `Authorization: Bearer <key>`; TokenCaptureMiddleware
    captures it and KarakeepKeyAuth forwards it, driven through the real ASGI
    app end-to-end."""
    captured = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured["auth"] = request.headers.get("Authorization")
        if request.url.path == "/api/v1/users/me":
            return httpx2.Response(200, json=ME)
        return httpx2.Response(404, json={"message": "Not found"})

    inner = build(handler).http_app(path=server.DEFAULT_PATH)

    async def run():
        async with mcp_session(inner, server.wrap_app(inner, "token"), "Bearer ak_secret") as c:
            return await c.call_tool("getCurrentUser", {})

    assert asyncio.run(run()).data["name"] == "Alice"
    assert captured["auth"] == "Bearer ak_secret"

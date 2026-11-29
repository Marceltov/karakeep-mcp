"""OAuth through Sesamcp's sign-in against a fake Karakeep. The library's own
tests cover the OAuth machinery; these cover how this server plugs into it: the
pasted API key, email and password exchanged for a key, a revoke that deletes
only a key this server minted, and both mode."""

import asyncio
import base64
import hashlib
import json
import secrets

import httpx2
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from key_value.aio.stores.memory import MemoryStore

import server
from tests._fake import BASE, ME, asgi_factory, build, mcp_session

OAUTH_VARS = {"MCP_BASE_URL": "https://mcp.example", "MCP_OAUTH_SECRET": "s3cret-s3cret"}
REDIRECT = "http://localhost:9/cb"


@pytest.mark.parametrize(
    "mode, env, expected",
    [
        (None, {}, "token"),              # unset + no OAuth vars: tokens only
        (None, OAUTH_VARS, "both"),       # unset + vars: default is both
        ("token", {}, "token"),
        ("oauth", OAUTH_VARS, "oauth"),
        ("BOTH", OAUTH_VARS, "both"),
    ],
)
def test_resolve_auth_mode(monkeypatch, mode, env, expected):
    for var in ("MCP_AUTH_MODE", *OAUTH_VARS):
        monkeypatch.delenv(var, raising=False)
    if mode:
        monkeypatch.setenv("MCP_AUTH_MODE", mode)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert server.resolve_auth_mode() == expected


@pytest.mark.parametrize("mode", ["oauth", "both", "bogus"])
def test_resolve_auth_mode_fails_loudly_when_explicit(monkeypatch, mode):
    for var in OAUTH_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("MCP_AUTH_MODE", mode)
    with pytest.raises(RuntimeError, match="MCP_"):
        server.resolve_auth_mode()


def test_plain_http_base_url_fails_at_startup(monkeypatch):
    # OAuth issuers must be HTTPS (localhost excepted); catch it while building,
    # so main() shows startup_error instead of serve() crashing later.
    monkeypatch.setenv("MCP_BASE_URL", "http://192.168.1.50:8081")
    with pytest.raises(RuntimeError, match="MCP_BASE_URL.*HTTPS"):
        server.validate_base_url()


def test_localhost_http_base_url_is_allowed(monkeypatch):
    monkeypatch.setenv("MCP_BASE_URL", "http://localhost:8081/")
    assert server.validate_base_url() == "http://localhost:8081"


def test_encrypted_store_round_trips(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OAUTH_STORE_DIR", tmp_path)
    monkeypatch.setenv("MCP_OAUTH_SECRET", "s3cret-s3cret")
    store = server.build_oauth_store()

    async def go():
        await store.put("k", {"secret": "needle-value"}, collection="c")
        return await store.get("k", collection="c")

    assert asyncio.run(go()) == {"secret": "needle-value"}
    stored = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert stored and b"needle-value" not in stored  # encrypted at rest


def test_build_oauth_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "OAUTH_STORE_DIR", tmp_path)
    for k, v in OAUTH_VARS.items():
        monkeypatch.setenv(k, v)
    theme = server.PageTheme(light=server.THEME_LIGHT, dark=server.THEME_DARK)
    both = server.build_oauth_provider("both", theme=theme)
    oauth = server.build_oauth_provider("oauth", theme=theme)
    assert both.verify_static is not None and oauth.verify_static is None
    assert str(both.base_url).rstrip("/") == "https://mcp.example"
    assert both.token_prefix == server.OAUTH_TOKEN_PREFIX


@pytest.fixture(autouse=True)
def local_base_url(monkeypatch):
    monkeypatch.setenv("MCP_BASE_URL", "http://localhost")


def fake_karakeep(calls: list, seen: dict):
    """A Karakeep that knows one person: API key `ak_alice`, or alice@example.com /
    pw, which exchanges for a new key `ak_minted` (id k9). `seen["scoped"]` makes
    `ak_alice` a key without the user-account scope."""
    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        auth = request.headers.get("Authorization")
        path = request.url.path
        if path == "/api/trpc/apiKeys.exchange":
            body = json.loads(request.content)["json"]
            if (body["email"], body["password"]) != ("alice@example.com", "pw"):
                return httpx2.Response(401, json={"error": {"json": {
                    "message": "Invalid credentials", "data": {"code": "UNAUTHORIZED"}}}})
            # Karakeep: key names are unique per person (a duplicate is a 500).
            names = seen.setdefault("key_names", [])
            if body["keyName"] in names:
                return httpx2.Response(500, json={"error": {"json": {
                    "message": "UNIQUE constraint failed: apiKey.name, apiKey.userId",
                    "data": {"code": "INTERNAL_SERVER_ERROR"}}}})
            names.append(body["keyName"])
            return httpx2.Response(200, json={"result": {"data": {"json": {"id": "k9", "key": "ak_minted"}}}})
        if path == "/api/trpc/apiKeys.revoke":
            seen["revoked"] = (json.loads(request.content)["json"]["id"], auth)
            return httpx2.Response(200, json={"result": {"data": {"json": None}}})
        if path == "/api/v1/users/me":
            seen["auth"] = auth
            if auth not in ("Bearer ak_alice", "Bearer ak_minted"):
                return httpx2.Response(401, json={"message": "Unauthorized"})
            if seen.get("scoped"):
                return httpx2.Response(403, json={"message": "Missing scope"})
            return httpx2.Response(200, json=ME)
        return httpx2.Response(404)
    return handler


def flow_app(mode="oauth", seen=None):
    """FastMCP app on a fake Karakeep -> (inner, app wrapped for `mode`, calls, seen)."""
    calls, seen = [], seen if seen is not None else {}
    handler = fake_karakeep(calls, seen)
    provider = server.build_oauth_provider(
        mode,
        karakeep=httpx2.AsyncClient(base_url=BASE, transport=httpx2.MockTransport(handler)),
        store=MemoryStore(),
        theme=server.PageTheme(light=server.THEME_LIGHT, dark=server.THEME_DARK),
    )
    provider.failed_login_delay = 0
    inner = build(handler, auth=provider).http_app(path=server.DEFAULT_PATH)
    return inner, server.wrap_app(inner, mode), calls, seen


def run(inner, steps, app=None):
    """Run `steps(http)` against `app` (default `inner`) with `inner`'s lifespan up."""
    async def go():
        async with inner.router.lifespan_context(inner):
            async with asgi_factory(app or inner)() as http:
                return await steps(http)
    return asyncio.run(go())


async def begin_login(http) -> dict:
    """register -> authorize; returns what the rest of the flow needs."""
    r = await http.post("/register", json={
        "client_name": "itest", "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    })
    client_id = r.json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = await http.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "s1",
    })
    pending = httpx2.URL(r.headers["location"]).params["id"]
    return {"client_id": client_id, "verifier": verifier, "pending": pending}


async def finish_login(http, flow: dict, form: dict) -> dict:
    """POST /login with `form` -> /token; returns the token response."""
    r = await http.post("/login", data={"id": flow["pending"], **form})
    assert r.status_code == 302, r.text
    back = httpx2.URL(r.headers["location"])
    assert back.params["state"] == "s1"
    r = await http.post("/token", data={
        "grant_type": "authorization_code", "code": back.params["code"],
        "redirect_uri": REDIRECT, "client_id": flow["client_id"], "code_verifier": flow["verifier"],
    })
    return r.json()


async def me(app, authorization: str):
    transport = StreamableHttpTransport(
        url="http://localhost/mcp", headers={"Authorization": authorization},
        httpx_client_factory=asgi_factory(app),
    )
    async with Client(transport) as c:
        return await c.call_tool("getCurrentUser", {})


def test_full_oauth_flow_with_a_pasted_key():
    """register -> authorize -> /login -> token -> MCP tool call, all in-process;
    the tool's Karakeep call must carry the key the person pasted."""
    inner, app, calls, seen = flow_app()

    async def steps(http):
        r = await http.post(server.DEFAULT_PATH, json={})
        assert r.status_code == 401 and "resource_metadata" in r.headers["www-authenticate"]
        flow = await begin_login(http)
        bad = await http.post("/login", data={"id": flow["pending"], "api_key": "wrong"})
        assert bad.status_code == 401 and "does not accept this API key" in bad.text
        tokens = await finish_login(http, flow, {"api_key": "Bearer ak_alice"})
        return await me(app, f"Bearer {tokens['access_token']}")

    assert run(inner, steps).data["name"] == "Alice"
    assert seen["auth"] == "Bearer ak_alice"
    assert not [c for c in calls if "apiKeys" in c.url.path]


def test_a_key_without_the_account_scope_is_explained():
    inner, _, _, _ = flow_app(seen={"scoped": True})

    async def steps(http):
        flow = await begin_login(http)
        return await http.post("/login", data={"id": flow["pending"], "api_key": "ak_alice"})

    r = run(inner, steps)
    assert r.status_code == 401 and "User account: Read" in r.text


def test_email_and_password_mint_a_key_named_claude():
    inner, app, _, seen = flow_app()

    async def steps(http):
        flow = await begin_login(http)
        bad = await http.post("/login", data={"id": flow["pending"], "email": "alice@example.com", "password": "no"})
        assert bad.status_code == 401 and "Wrong email or password" in bad.text
        tokens = await finish_login(http, flow, {"email": "alice@example.com", "password": "pw"})
        return await me(app, f"Bearer {tokens['access_token']}")

    run(inner, steps)
    assert seen["key_names"][0].startswith("Claude") and seen["auth"] == "Bearer ak_minted"


def test_a_second_password_login_mints_a_second_key():
    """Each device that signs in with the password gets its own key; Karakeep
    refuses a second key of the same name."""
    inner, _, _, seen = flow_app()
    login = {"email": "alice@example.com", "password": "pw"}

    async def steps(http):
        for _ in range(2):
            flow = await begin_login(http)
            assert (await finish_login(http, flow, login))["access_token"]

    run(inner, steps)
    first, second = seen["key_names"]
    assert first != second and first.startswith("Claude") and second.startswith("Claude")


def test_login_page_shows_the_key_first_and_the_password_collapsed(monkeypatch):
    monkeypatch.setenv(server.PUBLIC_URL_ENV, "https://karakeep.example")
    inner, _, _, _ = flow_app()

    async def steps(http):
        flow = await begin_login(http)
        return (await http.get("/login", params={"id": flow["pending"]})).text

    page = run(inner, steps)
    assert "Karakeep API key" in page and "https://karakeep.example/settings/api-keys" in page
    assert "Bookmarks, Lists, Tags, Highlights: Read/write" in page
    details = page[page.index("<details"):page.index("</details>")]
    assert 'name="password"' in details and 'name="api_key"' not in details


def test_empty_login_form_is_not_sent_to_karakeep():
    inner, _, calls, _ = flow_app()

    async def steps(http):
        flow = await begin_login(http)
        return await http.post("/login", data={"id": flow["pending"]})

    r = run(inner, steps)
    assert r.status_code == 401 and "API key, or your email and password" in r.text
    assert calls == []


def _revoke(form):
    inner, _, calls, seen = flow_app()

    async def steps(http):
        flow = await begin_login(http)
        tokens = await finish_login(http, flow, form)
        r = await http.post("/revoke", data={"token": tokens["refresh_token"], "client_id": flow["client_id"]})
        assert r.status_code == 200
        dead = await http.post(server.DEFAULT_PATH, json={},
                               headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert dead.status_code == 401

    run(inner, steps)
    return seen


def test_revoke_deletes_the_key_it_minted():
    assert _revoke({"email": "alice@example.com", "password": "pw"})["revoked"] == ("k9", "Bearer ak_minted")


def test_revoke_leaves_a_pasted_key_alone():
    assert "revoked" not in _revoke({"api_key": "ak_alice"})


def test_refresh_rotates_and_keeps_the_key():
    inner, app, _, seen = flow_app()

    async def steps(http):
        flow = await begin_login(http)
        first = await finish_login(http, flow, {"api_key": "ak_alice"})
        r = await http.post("/token", data={"grant_type": "refresh_token",
                                            "refresh_token": first["refresh_token"], "client_id": flow["client_id"]})
        stale = await http.post(server.DEFAULT_PATH, json={},
                                headers={"Authorization": f"Bearer {first['access_token']}"})
        assert stale.status_code == 401
        return await me(app, f"Bearer {r.json()['access_token']}")

    run(inner, steps)
    assert seen["auth"] == "Bearer ak_alice"


@pytest.mark.parametrize("header", ["ak_alice", "Bearer ak_alice"])
def test_both_mode_accepts_token_mode_headers(header):
    """Claude Code on the LAN may send the key itself instead of OAuth; in both
    mode that must reach Karakeep, as it does in token mode."""
    inner, app, _, seen = flow_app("both")

    async def go():
        async with mcp_session(inner, app, header) as c:
            return await c.call_tool("getCurrentUser", {})

    asyncio.run(go())
    assert seen["auth"] == "Bearer ak_alice"


def test_oauth_mode_rejects_a_raw_key():
    inner, app, calls, _ = flow_app("oauth")

    async def steps(http):
        return await http.post(server.DEFAULT_PATH, json={}, headers={"Authorization": "Bearer ak_raw"})

    assert run(inner, steps, app).status_code == 401
    assert calls == []


def test_stale_prefixed_token_is_rejected_even_in_both_mode():
    # An expired/revoked OAuth token must 401 (so the client refreshes), not be
    # forwarded to Karakeep as if it were a raw API key.
    inner, app, calls, _ = flow_app("both")

    async def steps(http):
        return await http.post(server.DEFAULT_PATH, json={},
                               headers={"Authorization": f"Bearer {server.OAUTH_TOKEN_PREFIX}gone"})

    assert run(inner, steps, app).status_code == 401
    assert calls == []


def test_theme_takes_karakeeps_logo(monkeypatch):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 50"><path/></svg>'
    monkeypatch.setattr(server.httpx2, "get", lambda url, **kw: httpx2.Response(
        200, content=svg, request=httpx2.Request("GET", url)))
    theme = server.karakeep_theme()
    assert theme.logo.startswith("data:image/svg+xml;base64,") and theme.logo_ratio == 4


def test_theme_without_karakeep_keeps_the_colours(monkeypatch):
    def down(url, **kw):
        raise httpx2.ConnectError("refused", request=httpx2.Request("GET", url))

    monkeypatch.setattr(server.httpx2, "get", down)
    theme = server.karakeep_theme()
    assert theme.logo is None and theme.light["accent"] == "#0f172a"

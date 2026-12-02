"""Drive the OAuth 2.1 browser flow against the live stack (both mode)."""

import base64
import hashlib
import secrets

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from tests.live._client import EMAIL, MCP_URL, PASSWORD, api_keys, call, key, mint_key, payload, run_async

BASE = str(httpx.URL(MCP_URL).copy_with(path="/", query=None)).rstrip("/")
REDIRECT = "http://localhost:9/cb"


def _pending(http: httpx.Client) -> tuple[str, str, str]:
    """register -> authorize; returns (client_id, verifier, pending login id)."""
    client_id = http.post("/register", json={
        "client_name": "live-oauth", "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }).json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = http.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "s",
    })
    return client_id, verifier, httpx.URL(r.headers["location"]).params["id"]


def _login(http: httpx.Client, form: dict) -> dict:
    """The whole flow with `form` on the login page; returns the tokens + client_id."""
    client_id, verifier, pending = _pending(http)
    r = http.post("/login", data={"id": pending, **form})
    back = httpx.URL(r.headers["location"])
    # RFC 9207: the redirect names the issuer, so a client can't be mixed up.
    assert back.params["iss"].rstrip("/") == BASE
    tokens = http.post("/token", data={
        "grant_type": "authorization_code", "code": back.params["code"], "redirect_uri": REDIRECT,
        "client_id": client_id, "code_verifier": verifier,
    }).json()
    return {**tokens, "client_id": client_id}


async def _me(access_token: str):
    transport = StreamableHttpTransport(MCP_URL, headers={"Authorization": f"Bearer {access_token}"})
    async with Client(transport) as c:
        return payload(await c.call_tool("getCurrentUser", {}))


def test_a_pasted_key_signs_in():
    with httpx.Client(base_url=BASE) as http:
        tokens = _login(http, {"api_key": key()})
    assert run_async(_me(tokens["access_token"]))["email"] == EMAIL


def test_refresh_rotates_and_old_access_token_is_rejected():
    with httpx.Client(base_url=BASE) as http:
        tokens = _login(http, {"api_key": key()})
        r = http.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                      "client_id": tokens["client_id"]})
        assert r.status_code == 200 and r.json()["access_token"] != tokens["access_token"]
        stale = http.post("/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert stale.status_code == 401


def test_wrong_password_is_said_and_keeps_the_login_open():
    with httpx.Client(base_url=BASE) as http:
        _, _, pending = _pending(http)
        bad = http.post("/login", data={"id": pending, "email": EMAIL, "password": "wrong"})
        assert bad.status_code == 401 and "Wrong email or password" in bad.text
        assert http.post("/login", data={"id": pending, "api_key": "nope"}).status_code == 401


def test_password_login_mints_a_key_that_revoke_deletes():
    """Email and password become a key named after the app (and the date) in the person's settings;
    revoking the connector deletes exactly that key, and no other."""
    with httpx.Client(base_url=BASE) as http:
        tokens = _login(http, {"email": EMAIL, "password": PASSWORD})
        assert run_async(_me(tokens["access_token"]))["email"] == EMAIL
        before = {k["id"]: k["name"] for k in api_keys()}
        assert any(name.startswith("live-oauth, ") for name in before.values())
        r = http.post("/revoke", data={"token": tokens["refresh_token"], "client_id": tokens["client_id"]})
        assert r.status_code == 200
        dead = http.post("/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert dead.status_code == 401
    after = {k["id"]: k["name"] for k in api_keys()}
    assert len(after) == len(before) - 1 and set(after) < set(before)
    # The tests' own key still works.
    assert payload(run_async(call("getCurrentUser")))["email"] == EMAIL


def test_revoke_leaves_a_pasted_key_alone():
    pasted = mint_key("itest pasted")
    with httpx.Client(base_url=BASE) as http:
        tokens = _login(http, {"api_key": pasted["key"]})
        http.post("/revoke", data={"token": tokens["refresh_token"], "client_id": tokens["client_id"]})
    assert pasted["id"] in {k["id"] for k in api_keys()}


def test_a_file_too_big_for_the_model_goes_up_by_url():
    """create_upload gives a URL that takes the file once; uploadAsset then takes its upload_id."""
    from tests.live.test_assets_user import PNG

    with httpx.Client(base_url=BASE) as http:
        tokens = _login(http, {"api_key": key()})

    async def go():
        transport = StreamableHttpTransport(MCP_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        async with Client(transport) as c:
            made = payload(await c.call_tool("create_upload", {"filename": "by-url.png", "size": len(PNG)}))
            async with httpx.AsyncClient() as http:
                sent = await http.put(made["upload_url"], content=PNG)
            asset = payload(await c.call_tool("uploadAsset", {"upload_id": made["upload_id"]}))
            return made, sent, asset

    made, sent, asset = run_async(go())
    assert made["upload_url"].startswith(f"{BASE}/uploads/")
    assert sent.status_code == 201
    assert asset["contentType"] == "image/png" and asset["size"] == len(PNG)

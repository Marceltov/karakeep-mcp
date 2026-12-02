"""Shared helpers for the live integration tests (see conftest.py for the skip)."""

import asyncio
import json
import uuid

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

# Pinned to the in-repo throwaway stack (docker-compose.yaml, seeded by
# dev/seed/seed.py). Deliberately NOT overridable from the environment: these
# tests create and delete bookmarks, and a developer's shell may well carry
# KARAKEEP_URL / KARAKEEP_API_KEY for a *real* instance (docker-compose.live.yaml
# reads exactly those).
MCP_URL = "http://localhost:9291/mcp"
KARAKEEP_URL = "http://localhost:9290"
HEALTH_URL = str(httpx.URL(MCP_URL).copy_with(path="/health", query=None))
# Committed dev fixture credentials (see dev/seed/seed.py).
EMAIL = "dev@example.com"
PASSWORD = "karakeep-mcp"

_reachable: bool | None = None
_key: str | None = None


def stack_reachable() -> bool:
    """True if the MCP /health endpoint answers 200. Cached so the network
    probe runs once per session."""
    global _reachable
    if _reachable is None:
        try:
            _reachable = httpx.get(HEALTH_URL, timeout=2.0).status_code == 200
        except httpx.HTTPError:
            _reachable = False
    return _reachable


def mint_key(name: str = "live tests") -> dict:
    """A new API key of the dev account, minted from its password: {id, key}.
    Karakeep refuses a second key of the same name, so the name gets a suffix."""
    response = httpx.post(
        f"{KARAKEEP_URL}/api/trpc/apiKeys.exchange",
        json={"json": {"keyName": f"{name} {uuid.uuid4().hex[:8]}", "email": EMAIL, "password": PASSWORD}},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["result"]["data"]["json"]


def key() -> str:
    """The dev account's API key for the tests, minted once."""
    global _key
    if _key is None:
        _key = mint_key()["key"]
    return _key


def api_keys() -> list[dict]:
    """The dev account's API keys, as Karakeep's settings page lists them. Karakeep
    lists them only to a browser session, so this signs in as the web app does."""
    with httpx.Client(base_url=KARAKEEP_URL, timeout=30, headers={"Origin": KARAKEEP_URL}) as web:
        web.post("/api/auth/sign-in/email", json={"email": EMAIL, "password": PASSWORD}).raise_for_status()
        response = web.get("/api/trpc/apiKeys.list")
        response.raise_for_status()
        return response.json()["result"]["data"]["json"]["keys"]


def client() -> Client:
    return Client(StreamableHttpTransport(MCP_URL, headers={"Authorization": f"Bearer {key()}"}))


def run_async(coro):
    return asyncio.run(coro)


async def call(tool: str, args: dict | None = None):
    async with client() as c:
        return await c.call_tool(tool, args or {})


def payload(result):
    """The JSON a tool returned. FastMCP leaves `.data` as None for a top-level
    array and wraps scalars as {"result": ...}, so fall back to the text."""
    data = result.data
    if data is None and result.content:
        try:
            data = json.loads(result.content[0].text)
        except (json.JSONDecodeError, AttributeError, IndexError):
            data = None
    if isinstance(data, dict) and set(data) == {"result"}:
        return data["result"]
    return data


async def find_bookmark(c, title: str) -> dict:
    """A seeded bookmark by its exact title."""
    page = payload(await c.call_tool("listBookmarks", {"includeContent": False, "limit": 100}))
    found = [b for b in page["bookmarks"] if b["title"] == title]
    assert found, f"seeded bookmark {title!r} not found"
    return found[0]

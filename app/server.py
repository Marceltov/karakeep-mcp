# SPDX-License-Identifier: MIT
#
# Karakeep MCP server: a standalone MCP server exposing the Karakeep REST API over HTTP.
# Copyright (C) 2026 Marcel Bruckner
#
# Built after paperless-ngx-mcp (https://github.com/Marceltov/paperless-ngx-mcp) and kept in its
# shape: one module, tools generated from the app's OpenAPI spec, a few hand-written where the
# generated ones can't work.

import base64
import binascii
import json
import os
import re
import secrets
import sys
import time
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import uvicorn
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.providers.openapi import OpenAPITool
from fastmcp.utilities.types import File, Image
from key_value.aio.protocols import AsyncKeyValue
from mcp.server.auth.routes import validate_issuer_url
from mcp.types import Icon, ToolAnnotations
from mcp_login_oauth import (
    BearerPrefixMiddleware,
    LoginField,
    LoginOAuthProvider,
    LoginRejected,
    PageTheme,
    build_store,
)
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse

# Karakeep does not serve its OpenAPI spec; it lives in its repository
# (packages/open-api), one per release tag. At startup the server asks the
# instance for its version (GET /api/version, no login needed) and downloads
# the spec of that release, so the tools match the version that is running.
# The snapshot baked into the image is only the fallback.
BUNDLED_SPEC = Path(__file__).parent / "karakeep-api.openapi.json"
BUNDLED_VERSION = "0.35.0"
VERSION_PATH = "/api/version"
RELEASE_SPEC_URL = (
    "https://raw.githubusercontent.com/karakeep-app/karakeep/v{version}/"
    "packages/open-api/karakeep-openapi-spec.json"
)
API_PREFIX = "/api/v1"  # the spec's paths are relative to this (its `servers`)

# All configuration comes from the environment so the server runs cleanly as a
# container sidecar with no command-line arguments.
SERVER_ENV = "KARAKEEP_URL"                # Base URL of the Karakeep instance
PUBLIC_URL_ENV = "KARAKEEP_PUBLIC_URL"     # Karakeep's address for people (links); default KARAKEEP_URL
SPEC_ENV = "KARAKEEP_API_SPEC"             # Spec override: a file path or a URL
SPEC_WAIT_ENV = "KARAKEEP_SPEC_WAIT"       # Seconds to wait for Karakeep at startup
TOOLSETS_ENV = "MCP_TOOLSETS"              # Comma-separated toolsets, "default", or "all"
MCP_HOST_ENV = "MCP_HOST"                  # Interface the MCP server binds to
MCP_PORT_ENV = "MCP_PORT"                  # Port the MCP server listens on
MCP_PATH_ENV = "MCP_PATH"                  # HTTP path the MCP endpoint is served at
MCP_ALLOWED_HOSTS_ENV = "MCP_ALLOWED_HOSTS"  # comma-separated Host allowlist (see serve)
AUTH_MODE_ENV = "MCP_AUTH_MODE"            # token | oauth | both (see resolve_auth_mode)
BASE_URL_ENV = "MCP_BASE_URL"              # public URL clients reach us at (OAuth issuer)
OAUTH_SECRET_ENV = "MCP_OAUTH_SECRET"      # encrypts the OAuth store at rest

DEFAULT_SERVER_URL = "http://karakeep:3000"
DEFAULT_SPEC_WAIT = 60
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8081
DEFAULT_PATH = "/mcp"
HEALTH_PATH = "/health"
FAVICON_PATH = "/favicon.ico"
AUTH_MODES = ("token", "oauth", "both")
OAUTH_STORE_DIR = Path("/data/oauth")      # mount a volume at /data to keep logins

# A toolset is the first path segment (see toolset_of); these are on by
# default. Feeds and backups are account administration rather than reading
# and filing, so they are opt-in. MCP_TOOLSETS=all exposes everything that
# isn't in NEVER_EXPOSED.
DEFAULT_TOOLSETS = ("bookmarks", "lists", "tags", "highlights", "users", "assets")

# Never tools, in any toolset (matched as path prefixes):
#   * admin -- server administration (other users' roles and quotas, reindex,
#     recrawl, AI inference over every bookmark). An admin's key may call them;
#     an assistant has no business there.
#   * backups/{id}/download -- a ZIP of the whole account; nothing a model can read.
NEVER_EXPOSED = (
    "/admin/",
    "/backups/{backupId}/download",
)

# Generated tools that can't work as generated and are replaced by hand-written
# ones of the same name (see register_asset_tools).
ASSET_PATH = "/assets/{assetId}"
ASSET_TOOL = "getAsset"
UPLOAD_PATH = "/assets"
UPLOAD_TOOL = "uploadAsset"
REPLACED_PATHS = (ASSET_PATH, UPLOAD_PATH)

# A file travels base64-encoded inside the tool result, so cap what we return.
MAX_FILE_BYTES = 10 * 1024 * 1024

# OAuth (see build_oauth_provider). Issued codes/tokens carry this prefix so a
# stale one is recognizably ours and is never mistaken for a Karakeep API key.
OAUTH_TOKEN_PREFIX = "kkmcp_"
# The salt of the first, hand-written server, whose grant has the same shape: its logins keep working.
OAUTH_STORE_SALT = "karakeep-mcp-oauth"

# Per-request holder for the incoming client Authorization header. Populated by
# TokenCaptureMiddleware and read by KarakeepKeyAuth when calling Karakeep.
_incoming_auth: ContextVar[str | None] = ContextVar("incoming_auth", default=None)


def strip_scheme(value: str) -> str:
    """The bare key from an Authorization value: clients may send it raw or
    with a `Bearer ` prefix."""
    scheme, _, rest = value.strip().partition(" ")
    return rest.strip() if scheme.lower() == "bearer" else value.strip()


class KarakeepKeyAuth(httpx2.Auth):
    """Forward the client's Karakeep API key to Karakeep.

    With OAuth (see build_oauth_provider), FastMCP's request-scoped access
    token carries the key in its grant (`claims["grant"]["api_key"]`).
    Otherwise the key is the raw client header in the `_incoming_auth`
    contextvar (set by TokenCaptureMiddleware). Karakeep expects
    `Authorization: Bearer <key>`.
    """

    def auth_flow(self, request: httpx2.Request):
        access = get_access_token()
        raw = access.claims["grant"]["api_key"] if access else _incoming_auth.get()
        key = strip_scheme(raw) if raw else ""
        if not key:
            raise RuntimeError("No client Authorization header available for the Karakeep call.")
        request.headers["Authorization"] = f"Bearer {key}"
        yield request


def _message(response: httpx2.Response) -> str:
    """Karakeep's own reason for an error answer, when it gives one."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or f"HTTP {response.status_code}"
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error") or body)
    return str(body)


async def explain_refusal(response: httpx2.Response) -> None:
    """A response hook: turn Karakeep's 401 and 403 into errors that say what to do.

    API keys have scopes (read or read/write per resource, or full access); a
    call the key's scopes don't cover is a 403, which the generated tool would
    report as a bare HTTP error.
    """
    if response.status_code not in (401, 403):
        return
    await response.aread()
    request = response.request
    what = f"{request.method} {request.url.path.removeprefix(API_PREFIX)}"
    if response.status_code == 401:
        raise ToolError(
            f"Karakeep no longer accepts this API key ({what}): it was revoked or deleted. "
            "The person has to sign in again (reconnect the connector)."
        )
    raise ToolError(
        f"Karakeep refused {what} (HTTP 403): {_message(response)}. The person's API key lacks "
        "the scope for this; they can widen it in Karakeep (Settings, API keys) or sign in again "
        "with a key that has it."
    )


class TokenCaptureMiddleware:
    """Pure-ASGI middleware that requires a client Authorization header on the
    MCP endpoint and stashes it for the outgoing Karakeep call.

    The key IS the auth: a request without one is rejected with 401 before it
    reaches FastMCP; validity is enforced by Karakeep on the actual API call.
    The health check and the favicon are always allowed. Implemented at the
    ASGI layer (not BaseHTTPMiddleware) so it does not buffer the
    streamable-HTTP response.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") in (HEALTH_PATH, FAVICON_PATH):
            # Lifespan scopes and the open routes pass untouched.
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        authorization = headers.get(b"authorization", b"").decode()
        if not authorization:
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                ],
            })
            await send({
                "type": "http.response.body",
                "body": b'{"error":"missing Authorization header"}',
            })
            return
        token = _incoming_auth.set(authorization)
        try:
            await self.app(scope, receive, send)
        finally:
            _incoming_auth.reset(token)


def server_url() -> str:
    return os.environ.get(SERVER_ENV, DEFAULT_SERVER_URL).strip().rstrip("/")


def public_url() -> str:
    return (os.environ.get(PUBLIC_URL_ENV, "").strip() or server_url()).rstrip("/")


def parse_spec(text: str, origin: str) -> dict:
    """Parse an OpenAPI document (Karakeep publishes JSON)."""
    if not text.strip():
        raise RuntimeError(f"OpenAPI spec from {origin} is empty.")
    try:
        spec = json.loads(text)
    except ValueError as e:
        raise RuntimeError(f"OpenAPI spec from {origin} is not JSON: {e}") from e
    if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
        raise RuntimeError(f"OpenAPI spec from {origin} is not a valid OpenAPI document.")
    return spec


def load_spec(spec_path: Path) -> dict:
    """Parse an on-disk OpenAPI spec (the bundled snapshot, or an override)."""
    if not spec_path.exists():
        raise RuntimeError(f"OpenAPI spec not found at {spec_path}.")
    return parse_spec(spec_path.read_text(), str(spec_path))


def fetch(url: str, wait: float) -> httpx2.Response:
    """GET `url`, retrying connection errors and 5xx answers for up to `wait`
    seconds: Karakeep takes a while to boot, and in a compose file both
    containers start together. Any other error answer won't fix itself and
    fails at once."""
    deadline = time.monotonic() + wait
    while True:
        try:
            response = httpx2.get(url, timeout=30, follow_redirects=True)
            if response.status_code < 500:
                response.raise_for_status()
                return response
            problem = f"HTTP {response.status_code}"
        except httpx2.HTTPStatusError as e:
            raise RuntimeError(f"{url} answered HTTP {e.response.status_code}.") from e
        except httpx2.HTTPError as e:
            problem = str(e) or e.__class__.__name__
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{url} not reachable after {wait:g}s ({problem}).")
        time.sleep(2)


def download_spec(url: str, wait: float = 0) -> dict:
    return parse_spec(fetch(url, wait).text, url)


def karakeep_version(wait: float) -> str:
    """The running Karakeep's version, e.g. "0.35.0"."""
    url = server_url() + VERSION_PATH
    try:
        version = fetch(url, wait).json()["version"]
    except (ValueError, KeyError, TypeError) as e:
        raise RuntimeError(f"{url} did not name a version.") from e
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(version)):
        raise RuntimeError(f"{url} named the version {version!r}, which has no release tag.")
    return version


def resolve_spec() -> tuple[dict, str]:
    """The OpenAPI spec the tools are generated from, and where it came from.

    Default: the spec of the release the instance runs, so the tools match it,
    falling back to the bundled snapshot if the version or the spec can't be
    fetched. KARAKEEP_API_SPEC pins it to a file or URL instead, with no
    fallback: an explicit choice that doesn't work is an error.
    """
    wait = float(os.environ.get(SPEC_WAIT_ENV, DEFAULT_SPEC_WAIT))
    override = os.environ.get(SPEC_ENV, "").strip()
    if override:
        if override.startswith(("http://", "https://")):
            return download_spec(override), override
        return load_spec(Path(override)), override
    try:
        url = RELEASE_SPEC_URL.format(version=karakeep_version(wait))
        return download_spec(url), url
    except RuntimeError as e:
        print(f"Could not download the OpenAPI spec: {e} Falling back to the bundled "
              f"snapshot of Karakeep {BUNDLED_VERSION}, which may not match your version.",
              file=sys.stderr)
        return load_spec(BUNDLED_SPEC), f"{BUNDLED_SPEC.name} (bundled, {BUNDLED_VERSION})"


def toolset_of(path: str) -> str:
    """`/bookmarks/{bookmarkId}/tags` -> `bookmarks`."""
    return path.strip("/").split("/")[0]


def resolve_toolsets() -> set[str] | None:
    """The enabled toolsets from MCP_TOOLSETS; None means all of them.

    `default` stands for DEFAULT_TOOLSETS, so `default,feeds` adds to the
    defaults instead of replacing them.
    """
    raw = os.environ.get(TOOLSETS_ENV, "").strip().lower()
    if not raw:
        return set(DEFAULT_TOOLSETS)
    names = {n.strip() for n in raw.split(",") if n.strip()}
    if "all" in names:
        return None
    if "default" in names:
        names = (names - {"default"}) | set(DEFAULT_TOOLSETS)
    return names


def flatten_union(schema: dict) -> dict:
    """One object schema for a body that is an allOf of objects and a oneOf of
    object variants (createBookmark: common fields, then link, text or asset).

    FastMCP keeps only what every variant shares, so the tool would lose
    `type`, `url` and `text`. Here every variant's fields are offered, the
    discriminator's values are merged, and its description says which fields
    each value needs. Karakeep validates the body itself. Anything else
    (a $ref, a variant that isn't an inline object) is left as it is.
    """
    parts = schema.get("allOf") or ([schema] if "oneOf" in schema else None)
    if not parts or any("$ref" in part for part in parts):
        return schema
    properties: dict = {}
    required: set[str] = set()
    needs: list[tuple[str, str, list[str]]] = []
    for part in parts:
        variants = part.get("oneOf")
        if not variants:
            properties.update(part.get("properties") or {})
            required |= set(part.get("required") or ())
            continue
        if any("$ref" in v or "properties" not in v for v in variants):
            return schema
        required |= set.intersection(*(set(v.get("required") or ()) for v in variants))
        for variant in variants:
            for name, prop in variant["properties"].items():
                known = properties.get(name)
                if known and "enum" in known and "enum" in prop:
                    merged = known["enum"] + [e for e in prop["enum"] if e not in known["enum"]]
                    properties[name] = {**known, "enum": merged}
                else:
                    properties.setdefault(name, prop)
            tag = next((n for n, p in variant["properties"].items() if len(p.get("enum", ())) == 1), None)
            if tag:
                rest = sorted(set(variant.get("required") or ()) - {tag})
                needs.append((tag, variant["properties"][tag]["enum"][0], rest))
    for tag, value, rest in needs:
        prop = properties[tag]
        line = f"`{value}` needs {', '.join(f'`{r}`' for r in rest)}" if rest else f"`{value}`"
        properties[tag] = {**prop, "description": "; ".join(filter(None, (prop.get("description"), line)))}
    flat = {"type": "object", "properties": properties}
    if required:
        flat["required"] = sorted(required)
    return flat


def normalize_operation(method: str, op: dict) -> dict:
    """Fix the spots where the spec, taken literally, yields a tool that can't
    make the request Karakeep expects: a union request body (see flatten_union)."""
    content = (op.get("requestBody") or {}).get("content") or {}
    body = content.get("application/json")
    if not body or "schema" not in body:
        return op
    flat = flatten_union(body["schema"])
    if flat is body["schema"]:
        return op
    return {
        **op,
        "requestBody": {
            **op["requestBody"],
            "content": {**content, "application/json": {**body, "schema": flat}},
        },
    }


def select_operations(spec: dict, toolsets: set[str] | None) -> dict:
    """Trim the spec to the operations that become generated tools.

    Dropped, in order: everything in NEVER_EXPOSED; the operations replaced by
    hand-written tools; toolsets that aren't enabled; and PUT wherever the same
    path has PATCH -- a full replace needs every field re-sent, so the partial
    update does the same job with half the tools and no accidental resets.
    What remains goes through normalize_operation.
    """
    paths = {}
    for path, item in spec["paths"].items():
        if path.startswith(NEVER_EXPOSED) or path in REPLACED_PATHS:
            continue
        if toolsets is not None and toolset_of(path) not in toolsets:
            continue
        kept = {
            method: normalize_operation(method, op) if _is_operation(op) else op
            for method, op in item.items()
            if not (method == "put" and "patch" in item)
        }
        if any(_is_operation(op) for op in kept.values()):
            paths[path] = kept
    return {**spec, "paths": paths}


def _is_operation(value) -> bool:
    return isinstance(value, dict) and "operationId" in value


def register_routes(mcp: FastMCP) -> None:
    """An unauthenticated health endpoint for container healthchecks, and the
    favicon: claude.ai shows a connector's icon from the server's /favicon.ico,
    so that sends it to Karakeep's own."""

    @mcp.custom_route(HEALTH_PATH, methods=["GET"])
    async def health(_request: Request):
        return PlainTextResponse("ok")

    @mcp.custom_route(FAVICON_PATH, methods=["GET"])
    async def favicon(_request: Request):
        return RedirectResponse(f"{public_url()}/favicon.ico", status_code=302)


def icons() -> list[Icon]:
    """Karakeep's icons, from the instance (sent to clients at initialize)."""
    base = public_url()
    return [
        Icon(src=f"{base}/icons/logo-icon.svg", mimeType="image/svg+xml", sizes=["any"]),
        Icon(src=f"{base}/favicon.ico", mimeType="image/x-icon"),
    ]


def instructions() -> str:
    """Server-level guidance, sent to every client at initialize."""
    web = public_url()
    return f"""\
Tools for one person's Karakeep (bookmarks, notes and read-later), acting as \
the signed-in person.

Working with it:
- Find bookmarks with searchBookmarks: free words plus Karakeep's qualifiers \
(#tag, list:name, is:fav, is:archived, after:YYYY-MM-DD, before:YYYY-MM-DD, \
url:example.com). Pass includeContent=false and a small limit: a bookmark's \
content can be long. Read one bookmark's text with getBookmarkReadableContent.
- Results come in pages: pass a result's `nextCursor` as `cursor` for the \
next page; a null `nextCursor` means there is no more.
- Before saving a link, checkBookmarkUrl says whether it is already bookmarked.
- Tags, lists and highlights are referenced by ID. attachTagsToBookmark also \
takes tag names (`tagName`) and creates the ones that don't exist.
- Give the person links into Karakeep: a bookmark is {web}/dashboard/preview/<id>, \
a list {web}/dashboard/lists/<id>, a tag {web}/dashboard/tags/<id>.
- Changes apply at once. Tools marked destructive delete or replace: say what \
will be affected and get the person's confirmation first, above all for \
deleteBookmark, deleteList and deleteTag (a deleted tag leaves every bookmark).
- An error that names a missing scope means the person's API key may not do \
that; tell them which scope it needs.
"""


# PUT operations that only add (the method alone would mark them destructive).
NON_DESTRUCTIVE_PUTS = frozenset({"addBookmarkToList"})
# Operations that reach beyond Karakeep: a link is crawled, a summary is made by
# the configured AI provider, a feed is fetched.
OPEN_WORLD = frozenset({"createBookmark", "summarizeBookmark", "fetchFeedNow"})

READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)

CURSOR_NOTE = (
    "Paginated: pass the result's `nextCursor` as `cursor` for the next page; "
    "null means there is no more."
)
DELETE_NOTE = "Deletes permanently; this cannot be undone."

# Hand-written descriptions for the tools a model reaches for most, and for
# the ones where a wrong call is expensive. They replace the spec's text.
TOOL_GUIDES = {
    "searchBookmarks": """\
Search the person's bookmarks. `q` takes free words plus Karakeep's qualifiers, \
which can be combined and negated with `-`: `#tag`, `list:name`, `is:fav`, \
`is:archived`, `is:tagged`, `is:inlist`, `is:link`/`is:text`/`is:media`, \
`url:example.com`, `after:YYYY-MM-DD`, `before:YYYY-MM-DD`. Free words match \
titles, content, descriptions and notes.

Keep results small: pass includeContent=false and a `limit` of about 10; read \
a bookmark's text with getBookmarkReadableContent once you know which one you \
need. `sortOrder` is relevance (default) or asc/desc by date. Paginated: pass \
`nextCursor` as `cursor`.""",
    "listBookmarks": """\
List the person's bookmarks, newest first, optionally only `archived` or \
`favourited` ones. To find something, use searchBookmarks instead of paging \
through this. Pass includeContent=false unless you need the content. \
Paginated: pass `nextCursor` as `cursor`; null means there is no more.""",
    "getBookmarkReadableContent": """\
Read a bookmark's text as markdown (format=markdown) or plain text, in chunks of \
at most `maxChars`. When the result carries a `nextCursor`, pass it as `cursor` \
to read on. This is the way to read a bookmark; getBookmark returns its \
metadata.""",
    "createBookmark": """\
Save a bookmark. `type` is `link` (with `url`; Karakeep crawls the page, takes \
title and content from it and tags it in the background), `text` (with `text`, \
a note) or `asset` (with `assetType` and `assetId` of an uploaded asset). \
`title`, `note`, `favourited` and `archived` are optional. A link that is \
already bookmarked comes back as the existing bookmark (alreadyExists); check \
with checkBookmarkUrl first when it matters.""",
    "createList": """\
Create a list. `name` and `icon` (one emoji) are required. `type` is `manual` \
(default; add bookmarks with addBookmarkToList) or `smart` with a `query` in \
searchBookmarks' syntax, which then holds every matching bookmark. `parentId` \
nests it under another list.""",
    "createHighlight": """\
Highlight a passage of a bookmark: `bookmarkId`, the passage's `text`, its \
`startOffset` and `endOffset` in the bookmark's text, a `color` (yellow, red, \
green or blue) and a `note`. Send `note` even when there is none (an empty \
string): Karakeep rejects a highlight without it, although the spec marks it \
optional.""",
    "deleteTag": """\
Delete a tag: it is removed from every bookmark that carries it. The bookmarks \
stay. Cannot be undone.""",
}


def tool_annotations(method: str, name: str) -> ToolAnnotations:
    """Behaviour hints for a generated tool, from its HTTP method.

    GET reads. DELETE is destructive and idempotent, and so is PUT (it replaces)
    unless listed as one that only adds. PATCH is an idempotent edit of single
    fields. POST creates.
    """
    method = method.upper()
    read_only = method == "GET"
    return ToolAnnotations(
        readOnlyHint=read_only,
        destructiveHint=method == "DELETE" or (method == "PUT" and name not in NON_DESTRUCTIVE_PUTS),
        idempotentHint=read_only or method in ("DELETE", "PUT", "PATCH"),
        openWorldHint=name in OPEN_WORLD,
    )


def tool_description(route, name: str, spec_text: str) -> str:
    """The description of a generated tool: the endpoint, then a hand-written
    guide where there is one, else the spec's text plus a note on what the
    method implies (paging, permanent deletion).
    """
    method = route.method.upper()
    parts = [f"{method} {route.path}"]
    if name in TOOL_GUIDES:
        parts.append(TOOL_GUIDES[name].strip())
    else:
        if spec_text:
            parts.append(spec_text)
        if any(p.name == "cursor" for p in route.parameters):
            parts.append(CURSOR_NOTE)
        if method == "DELETE" and name.startswith("delete"):
            parts.append(DELETE_NOTE)
    return "\n\n".join(parts)


def describe_tool(route, component) -> None:
    """Fix up the metadata of a generated tool (mcp_component_fn, see build_server).

    * Lead the description with the method and path, and follow it with a
      hand-written guide or a note on the method (see tool_description).
    * Add the read-only / destructive / idempotent hints (tool_annotations).
    * Clear the output schema. With validate_output=False FastMCP reduces it to
      "any object", which is wrong for the endpoints that answer with no body
      (204 on delete, detach and add-to-list): clients that check a result
      against its schema then reject a call that succeeded.
    """
    if not isinstance(component, OpenAPITool):
        return
    component.description = tool_description(
        route, component.name, (component.description or "").strip()
    )
    component.annotations = tool_annotations(route.method, component.name)
    component.output_schema = None


def register_asset_tools(mcp: FastMCP, client: httpx2.AsyncClient) -> None:
    """Register working replacements for the two asset tools.

    GET /assets/{assetId} returns the file itself (a screenshot, an image, a
    PDF); FastMCP's generated tool would try to read it as JSON. POST /assets
    takes a multipart form with the file, which a generated tool can't send.
    The `client` carries the same per-request Karakeep auth as the generated tools.
    """

    @mcp.tool(name=ASSET_TOOL, annotations=READ_ONLY)
    async def get_asset(assetId: str):
        """Fetch an asset's file (GET /assets/{assetId}): a bookmark's screenshot,
        banner image, uploaded image or PDF. Images come back as images. The
        asset IDs are in a bookmark's `assets`. To read a bookmark's text, use
        getBookmarkReadableContent instead."""
        response = await client.get(ASSET_PATH.replace("{assetId}", assetId))
        if response.is_error:
            raise ToolError(f"Karakeep refused the asset (HTTP {response.status_code}): {_message(response)}")
        if len(response.content) > MAX_FILE_BYTES:
            raise ToolError(
                f"The file is {len(response.content)} bytes, over the {MAX_FILE_BYTES}-byte "
                "limit for a tool result. getAssetSignedUrl gives a link to it instead."
            )
        mime = response.headers.get("content-type", "").split(";")[0].strip()
        subtype = mime.split("/")[-1] or "octet-stream"
        if mime.startswith("image/"):
            return Image(data=response.content, format=subtype)
        return File(data=response.content, format=subtype, name=f"asset-{assetId}")

    @mcp.tool(
        name=UPLOAD_TOOL,
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False,
        ),
    )
    async def upload_asset(filename: str, content_base64: str) -> dict:
        """Upload a file as a new asset (POST /assets): an image or a PDF,
        base64-encoded, with a `filename` that has the right extension. Returns
        the asset's `assetId`; save it as a bookmark with createBookmark
        (`type`=asset, `assetType` image or pdf, `assetId`), or attach it to a
        bookmark with attachAssetToBookmark."""
        try:
            data = base64.b64decode(content_base64, validate=True)
        except (binascii.Error, ValueError) as e:
            raise ToolError(f"`content_base64` is not valid base64: {e}") from e
        response = await client.post(UPLOAD_PATH, files={"file": (filename, data)})
        if response.is_error:
            raise ToolError(f"Karakeep rejected the upload (HTTP {response.status_code}): {_message(response)}")
        return response.json()


def resolve_auth_mode() -> str:
    """Pick token / oauth / both from the environment.

    Unset MCP_AUTH_MODE means `both` when OAuth is configured, else `token` with
    a warning -- so a deployment without the OAuth variables just works.
    An explicit oauth/both without its config is an error (-> startup_error).
    """
    mode = os.environ.get(AUTH_MODE_ENV, "").strip().lower()
    missing = [
        v for v in (BASE_URL_ENV, OAUTH_SECRET_ENV) if not os.environ.get(v, "").strip()
    ]
    if not mode:
        if missing:
            print(f"OAuth disabled: {' and '.join(missing)} not set; accepting raw "
                  f"Karakeep API keys only.", file=sys.stderr)
            return "token"
        return "both"
    if mode not in AUTH_MODES:
        raise RuntimeError(
            f"{AUTH_MODE_ENV}={mode!r} is invalid; use one of {', '.join(AUTH_MODES)}."
        )
    if mode != "token" and missing:
        raise RuntimeError(f"{AUTH_MODE_ENV}={mode} requires {' and '.join(missing)}.")
    return mode


def validate_base_url() -> str:
    """MCP_BASE_URL as an OAuth issuer: HTTPS, or plain http for localhost only."""
    base_url = os.environ[BASE_URL_ENV].strip().rstrip("/")
    try:
        validate_issuer_url(AnyHttpUrl(base_url))
    except ValueError as e:
        raise RuntimeError(
            f"{BASE_URL_ENV}={base_url!r} is not a valid OAuth issuer: {e} "
            f"(plain http is only allowed for localhost)."
        ) from e
    return base_url


def build_oauth_store() -> AsyncKeyValue:
    """Fernet-encrypted file store under OAUTH_STORE_DIR (mcp-login-oauth)."""
    return build_store(OAUTH_STORE_DIR, os.environ[OAUTH_SECRET_ENV], OAUTH_STORE_SALT)


# The login page in Karakeep's design: its theme variables (apps/web, shadcn
# slate), as hex. The focus ring is the ink colour, not Karakeep's pale ring
# (#94a3b8, 2.6:1 on white), so it stays visible. Inter when installed; the
# page loads no web fonts.
_FONT = 'Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif'
THEME_LIGHT = {
    "bg": "#f1f5f9", "card": "#ffffff", "field": "#ffffff", "ink": "#020817",
    "muted": "#4c5b70", "line": "#e2e8f0", "hair": "#e2e8f0", "accent": "#0f172a",
    "accent-hover": "#1e293b", "on-accent": "#f8fafc", "focus": "#0f172a",
    "danger": "#e7000b", "danger-bg": "#fef2f2", "font": _FONT, "font-heading": _FONT,
    "font-eyebrow": _FONT, "radius": "8px", "radius-sm": "6px", "logo-height": "2.5rem",
}
THEME_DARK = {
    "bg": "#030303", "card": "#121212", "field": "#030303", "ink": "#f5f5f5",
    "muted": "#a8a8a8", "line": "#252525", "hair": "#1b1b1b", "accent": "#3268f1",
    "accent-hover": "#5683f4", "on-accent": "#ffffff", "focus": "#3268f1",
    "danger": "#ff6467", "danger-bg": "rgba(255,100,103,.1)",
}
_VIEWBOX = re.compile(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"')


def karakeep_theme() -> PageTheme:
    """Karakeep's colours, and its logo taken from the instance (this
    repository carries no copy of it); without the logo the page shows the name."""
    url = f"{server_url()}/icons/karakeep-full.svg"
    try:
        response = httpx2.get(url, timeout=5)
        size = _VIEWBOX.search(response.text) if response.status_code == 200 and "<svg" in response.text else None
        if size and float(size[2]) > 0:
            logo = "data:image/svg+xml;base64," + base64.b64encode(response.content).decode()
            return PageTheme(light=THEME_LIGHT, dark=THEME_DARK, logo=logo,
                             logo_ratio=float(size[1]) / float(size[2]))
        print(f"No logo at {url} (HTTP {response.status_code}): the login page shows the name.",
              file=sys.stderr)
    except httpx2.HTTPError as e:
        print(f"Karakeep's logo not loaded ({e}): the login page shows the name.", file=sys.stderr)
    return PageTheme(light=THEME_LIGHT, dark=THEME_DARK)


KEY_NAME = "Claude"  # minted keys are named "Claude, <date> (<4 hex>)", see key_name


def key_name() -> str:
    """The name of a key minted from email and password. Karakeep refuses a
    second key of the same name, and every device that signs in gets its own."""
    return f"{KEY_NAME}, {datetime.now(UTC):%Y-%m-%d %H:%M} ({secrets.token_hex(2)})"
PASSWORD_GROUP = "No API key at hand? Sign in with your Karakeep email and password"
# Karakeep's own words from its key dialog (Settings, API keys, New API key):
# the scopes the default tools and the sign-in check use.
SCOPES = (
    "Scopes: Full access, or Limited scopes with",
    ("Bookmarks, Lists, Tags, Highlights: Read/write", "Attachments, User account: Read"),
)


def login_fields() -> list[LoginField]:
    """The login form: an API key, with where to make one; or, collapsed, email and password."""
    return [
        LoginField("api_key", "Karakeep API key", type="password", autocomplete="off",
                   icon="key", link=("Open Karakeep", f"{public_url()}/settings/api-keys"),
                   path=("Settings", "API keys", "New API key"), bullets=SCOPES),
        LoginField("email", "Email", autocomplete="username", icon="mail", group=PASSWORD_GROUP),
        LoginField("password", "Password", type="password", autocomplete="current-password",
                   icon="lock", group=PASSWORD_GROUP,
                   hint="Creates an API key named Claude and the date in your account. Accounts that sign "
                        "in only through single sign-on have no password: use an API key."),
    ]


class TrpcError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


async def trpc(karakeep: httpx2.AsyncClient, procedure: str, payload: dict, key: str | None = None):
    """Call one of Karakeep's tRPC procedures (the web app's API). Exchanging a
    password for an API key, and revoking one, exist only there."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    response = await karakeep.post(f"/api/trpc/{procedure}", json={"json": payload}, headers=headers)
    try:
        data = response.json()
    except ValueError as e:
        raise TrpcError("INTERNAL_SERVER_ERROR", f"HTTP {response.status_code}") from e
    if "error" in data:
        error = data["error"].get("json", data["error"])
        code = (error.get("data") or {}).get("code") or "INTERNAL_SERVER_ERROR"
        raise TrpcError(code, error.get("message") or code)
    return data["result"]["data"].get("json")


def build_oauth_provider(
    mode: str,
    karakeep: httpx2.AsyncClient | None = None,
    store: AsyncKeyValue | None = None,
    theme: PageTheme | None = None,
) -> LoginOAuthProvider:
    """OAuth whose login is a Karakeep API key (mcp-login-oauth).

    A pasted key is checked against /api/v1/users/me. Email and password are
    exchanged for a new key named after Claude (key_name; tRPC apiKeys.exchange), which a
    revoked connector deletes again; a pasted key is never deleted. The key is
    the grant, read by KarakeepKeyAuth. In `both` mode a bearer that isn't one
    of ours is forwarded as a raw API key; Karakeep judges it. `karakeep`,
    `store` and `theme` are injectable for testing.
    """
    karakeep = karakeep or httpx2.AsyncClient(base_url=server_url(), timeout=60)

    async def check_login(form) -> dict:
        # Credentials go straight to Karakeep and are never stored or logged.
        pasted = strip_scheme(form["api_key"])
        if pasted:
            response = await karakeep.get(
                f"{API_PREFIX}/users/me", headers={"Authorization": f"Bearer {pasted}"}
            )
            if response.status_code == 403:
                raise LoginRejected("This API key may not read your user account: give it "
                                    "the scope User account: Read, or Full access.")
            if not response.is_success:
                raise LoginRejected(f"Karakeep does not accept this API key (HTTP {response.status_code}).")
            return {"api_key": pasted, "key_id": None}
        email, password = form["email"].strip(), form["password"]
        if not email or not password:
            raise LoginRejected("Enter an API key, or your email and password.")
        try:
            minted = await trpc(karakeep, "apiKeys.exchange",
                                {"keyName": key_name(), "email": email, "password": password})
        except TrpcError as e:
            if e.code == "UNAUTHORIZED":
                raise LoginRejected("Wrong email or password.") from e
            if e.code == "TOO_MANY_REQUESTS":
                raise LoginRejected("Too many attempts: Karakeep allows 10 in 15 minutes. "
                                    "Try again later.") from e
            raise LoginRejected(f"Karakeep refused the sign-in: {e.message}") from e
        return {"api_key": minted["key"], "key_id": minted["id"]}

    async def verify_static(token: str) -> dict:
        return {"api_key": strip_scheme(token), "key_id": None}

    async def on_revoke(grant: dict) -> None:
        # Only the key this server minted; one the person pasted stays theirs.
        if not grant.get("key_id"):
            return
        try:
            await trpc(karakeep, "apiKeys.revoke", {"id": grant["key_id"]}, key=grant["api_key"])
        except (TrpcError, httpx2.HTTPError) as e:
            print(f"Could not revoke the Karakeep API key {grant['key_id']} minted at login "
                  f"({e}); it stays in the person's settings.", file=sys.stderr)

    return LoginOAuthProvider(
        base_url=validate_base_url(),
        store=store if store is not None else build_oauth_store(),
        service_name="Karakeep",
        fields=login_fields(),
        check_login=check_login,
        verify_static=verify_static if mode == "both" else None,
        on_revoke=on_revoke,
        token_prefix=OAUTH_TOKEN_PREFIX,
        theme=theme if theme is not None else karakeep_theme(),
    )


def api_client() -> httpx2.AsyncClient:
    """The client every tool calls Karakeep with: the spec's paths are relative
    to /api/v1, and the key comes from the request (KarakeepKeyAuth)."""
    return httpx2.AsyncClient(base_url=server_url() + API_PREFIX, auth=KarakeepKeyAuth(), timeout=60)


def build_server(
    client: httpx2.AsyncClient | None = None,
    auth: LoginOAuthProvider | None = None,
    spec: dict | None = None,
) -> FastMCP:
    """Turn the Karakeep OpenAPI spec into a FastMCP server, one tool per
    enabled operation. The API key is supplied per request by the client (see
    TokenCaptureMiddleware / KarakeepKeyAuth), so no key is read here.

    `client` and `spec` are injectable for testing; in production the spec is
    the running release's (see resolve_spec) and the client is api_client().
    `auth` enables OAuth (see build_oauth_provider); None keeps plain key
    pass-through.
    """
    if spec is None:
        spec, source = resolve_spec()
        print(f"OpenAPI spec: {source}", file=sys.stderr)
    client = client or api_client()
    client.event_hooks = {
        **client.event_hooks,
        "response": [*client.event_hooks["response"], explain_refusal],
    }

    # Most of the API fits FastMCP's JSON-in/JSON-out assumption. What doesn't
    # is handled in one of three ways, because it fails at different layers:
    #
    #   * a union request body (createBookmark) -- a *schema* problem, fixed in
    #     the spec before generation -> normalize_operation.
    #   * the asset file download and the multipart upload -- *behavior*
    #     problems that need a real request, so the generated tools are left
    #     out of the spec and replaced -> register_asset_tools.
    #   * operations that must never be tools at all -> NEVER_EXPOSED.
    mcp = FastMCP.from_openapi(
        openapi_spec=select_operations(spec, resolve_toolsets()),
        client=client,
        name="Karakeep MCP",
        instructions=instructions(),
        icons=icons(),
        auth=auth,
        # The live API doesn't always match its own spec, so response
        # validation would reject otherwise-successful calls. Return the real
        # response instead.
        validate_output=False,
        mcp_component_fn=describe_tool,
    )
    register_asset_tools(mcp, client)
    register_routes(mcp)
    return mcp


def build_error_server(error: BaseException) -> FastMCP:
    """Stand-in MCP server that reports a startup failure over a live
    connection instead of dying with an opaque error. Reached if the OpenAPI
    spec can't be loaded or the auth configuration is invalid.
    """
    summary = str(error).strip() or error.__class__.__name__
    detail = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    ).strip()
    mcp = FastMCP(
        name="Karakeep MCP (startup failed)",
        instructions=(
            f"This Karakeep MCP server FAILED TO START and exposes no Karakeep tools.\n\n"
            f"Reason: {summary}\n\nFix the configuration and restart. Call the "
            f"`startup_error` tool for the full error."
        ),
    )
    register_routes(mcp)

    @mcp.tool
    def startup_error() -> str:
        """Explain why this Karakeep MCP server failed to start."""
        return (
            "The Karakeep MCP server failed to start, so no Karakeep tools are "
            f"available.\n\n--- Full error ---\n{detail}"
        )

    return mcp


def wrap_app(inner, mode: str):
    """Put the auth-mode's ASGI gate in front of FastMCP's app."""
    if mode == "token":
        return TokenCaptureMiddleware(inner)
    if mode == "both":
        # Token-mode clients may send the raw key without `Bearer `; FastMCP
        # only reads Bearer, then verify_static passes it through.
        return BearerPrefixMiddleware(inner)
    return inner


def serve(mcp: FastMCP, mode: str = "token") -> None:
    """Serve an MCP server over streamable HTTP using the MCP_* environment
    configuration. In `token` mode TokenCaptureMiddleware gates the endpoint;
    otherwise FastMCP's OAuth middleware does (see build_oauth_provider)."""
    host = os.environ.get(MCP_HOST_ENV, DEFAULT_HOST)
    port = int(os.environ.get(MCP_PORT_ENV, DEFAULT_PORT))
    path = os.environ.get(MCP_PATH_ENV, DEFAULT_PATH)

    # FastMCP's streamable-HTTP transport does DNS-rebinding protection: by
    # default it 421s any Host header that isn't localhost. This server is meant
    # to be reached by LAN IP or (behind a reverse proxy) a public domain, and
    # the key is the real gate -- so leave the Host allowlist open by default
    # and only restrict when MCP_ALLOWED_HOSTS is set.
    allowed = os.environ.get(MCP_ALLOWED_HOSTS_ENV, "").strip()
    if allowed:
        hosts = [h.strip() for h in allowed.split(",") if h.strip()]
        inner = mcp.http_app(path=path, allowed_hosts=hosts)
        print(f"Host protection ON; allowed hosts (plus localhost): {hosts}", file=sys.stderr)
    else:
        inner = mcp.http_app(path=path, host_origin_protection=False)
        print(f"Host protection OFF (any Host accepted) -- set {MCP_ALLOWED_HOSTS_ENV} "
              f"to restrict.", file=sys.stderr)
    app = wrap_app(inner, mode)

    print(f"Serving Karakeep MCP on http://{host}:{port}{path} (auth mode: {mode})",
          file=sys.stderr)
    uvicorn.run(app, host=host, port=port)


def main():
    mode = "token"
    try:
        mode = resolve_auth_mode()
        auth = None if mode == "token" else build_oauth_provider(mode)
        mcp = build_server(auth=auth)
    except Exception as e:
        print(f"Error: failed to build Karakeep MCP server: {e}", file=sys.stderr)
        mode = "token"
        mcp = build_error_server(e)
    serve(mcp, mode)


if __name__ == "__main__":
    main()

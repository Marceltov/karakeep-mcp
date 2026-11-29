# SPDX-License-Identifier: AGPL-3.0-only
#
# Karakeep MCP server: a standalone MCP server exposing the Karakeep REST API over HTTP.
# Copyright (C) 2026 Marcel Bruckner
#
# Runs on Sesamcp (https://github.com/Marceltov/sesamcp): the spec loading, tool selection and
# descriptions, the per-person credential on every call, the sign-in and the server frame come from
# there. This module keeps what is Karakeep's: where its spec is, its toolsets and guides, the asset
# tools, and the sign-in that mints a key from email and password.

import base64
import binascii
import os
import re
import secrets
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.types import File, Image
from key_value.aio.protocols import AsyncKeyValue
from mcp.types import Icon, ToolAnnotations
from sesamcp import server as frame
from sesamcp.signin import LoginField, LoginOAuthProvider, LoginRejected, PageTheme, build_store
from sesamcp.tools.auth import GrantAuth, TokenCaptureMiddleware, _incoming_auth, strip_scheme  # noqa: F401
from sesamcp.tools.refusal import message as _message
from sesamcp.tools.select import flatten_union, resolve_toolsets as _resolve_toolsets  # noqa: F401
from sesamcp.tools.select import select_operations as _select_operations
from sesamcp.tools.spec import SpecError, SpecSource, fetch as _fetch, load_spec, parse_spec  # noqa: F401
from sesamcp.tools.spec import resolve_spec as _resolve_spec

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


def headers_for(grant: dict) -> dict[str, str]:
    """Karakeep expects `Authorization: Bearer <key>`; the key is the grant's (or the raw header's)."""
    return {"Authorization": f"Bearer {grant['api_key']}"}


def KarakeepKeyAuth() -> GrantAuth:  # noqa: N802 — the name the tests and api_client use
    """Every call to Karakeep carries the signed-in person's key (sesamcp's GrantAuth)."""
    return GrantAuth(headers_for, static_variable="api_key")


explain_refusal = frame.refusal_hook("Karakeep", API_PREFIX)


def server_url() -> str:
    return os.environ.get(SERVER_ENV, DEFAULT_SERVER_URL).strip().rstrip("/")


def public_url() -> str:
    return (os.environ.get(PUBLIC_URL_ENV, "").strip() or server_url()).rstrip("/")


def fetch(url: str, wait: float, transport=None) -> httpx2.Response:
    """GET `url`, retrying while Karakeep boots (sesamcp.tools.spec.fetch)."""
    return _fetch(url, wait, transport=transport, sleep=time.sleep)


def karakeep_version(wait: float, transport=None) -> str:
    """The running Karakeep's version, e.g. "0.35.0"."""
    url = server_url() + VERSION_PATH
    try:
        version = fetch(url, wait, transport).json()["version"]
    except (ValueError, KeyError, TypeError) as e:
        raise SpecError(f"{url} did not name a version.") from e
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(version)):
        raise SpecError(f"{url} named the version {version!r}, which has no release tag.")
    return version


def resolve_spec(transport=None) -> tuple[dict, str]:
    """The OpenAPI spec the tools are generated from, and where it came from.

    Default: the spec of the release the instance runs, falling back to the bundled snapshot.
    KARAKEEP_API_SPEC pins it to a file or URL instead, with no fallback."""
    wait = float(os.environ.get(SPEC_WAIT_ENV, DEFAULT_SPEC_WAIT))
    override = os.environ.get(SPEC_ENV, "").strip()
    if override:
        source = SpecSource(url=override, wait=wait) if override.startswith(("http://", "https://")) \
            else SpecSource(file=Path(override))
        return _resolve_spec(source, transport=transport)
    try:
        url = RELEASE_SPEC_URL.format(version=karakeep_version(wait, transport))
        return _resolve_spec(SpecSource(url=url, wait=0), transport=transport)
    except SpecError as e:
        print(f"Could not download the OpenAPI spec: {e} Falling back to the bundled "
              f"snapshot of Karakeep {BUNDLED_VERSION}, which may not match your version.", file=sys.stderr)
        return load_spec(BUNDLED_SPEC), f"{BUNDLED_SPEC.name} (bundled, {BUNDLED_VERSION})"


def resolve_toolsets() -> set[str] | None:
    """MCP_TOOLSETS: `default`, `all`, or a list (`default,feeds` adds to the defaults)."""
    return _resolve_toolsets(DEFAULT_TOOLSETS, os.environ.get(TOOLSETS_ENV, ""))


def select_operations(spec: dict, toolsets: set[str] | None) -> dict:
    """The spec trimmed to the generated tools (sesamcp.tools.select)."""
    return _select_operations(spec, toolsets=toolsets, never_exposed=NEVER_EXPOSED, replaced=REPLACED_PATHS)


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
    """OAuth whose login is a Karakeep API key (Sesamcp's sign-in).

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



def resolve_auth_mode() -> str:
    """token / oauth / both from MCP_AUTH_MODE (sesamcp.server.resolve_auth_mode)."""
    return frame.resolve_auth_mode(os.environ)


def validate_base_url() -> str:
    """MCP_BASE_URL as an OAuth issuer: HTTPS, or plain http for localhost only."""
    return frame.validate_base_url(os.environ[BASE_URL_ENV])


def build_oauth_store() -> AsyncKeyValue:
    """Fernet-encrypted file store under OAUTH_STORE_DIR."""
    return build_store(OAUTH_STORE_DIR, os.environ[OAUTH_SECRET_ENV], OAUTH_STORE_SALT)


def api_client() -> httpx2.AsyncClient:
    """The client every tool calls Karakeep with: the spec's paths are relative to /api/v1."""
    return httpx2.AsyncClient(base_url=server_url() + API_PREFIX, timeout=60)


def build_server(
    client: httpx2.AsyncClient | None = None,
    auth: LoginOAuthProvider | None = None,
    spec: dict | None = None,
) -> FastMCP:
    """Karakeep's spec as tools (sesamcp.server.build_server), plus the asset tools.

    `client` and `spec` are injectable for testing; in production the spec is the running release's
    (see resolve_spec) and the client is api_client(). `auth` enables OAuth; None keeps plain key
    pass-through."""
    if spec is None:
        spec, source = resolve_spec()
        print(f"OpenAPI spec: {source}", file=sys.stderr)
    return frame.build_server(
        name="Karakeep MCP", service_name="Karakeep", spec=spec, headers_for=headers_for,
        static_variable="api_key", client=client or api_client(), auth=auth,
        toolsets=resolve_toolsets(), never_exposed=NEVER_EXPOSED, replaced=REPLACED_PATHS,
        guides=TOOL_GUIDES, permission_hint="Settings, API keys",
        annotation_sets={"non_destructive": NON_DESTRUCTIVE_PUTS, "open_world": OPEN_WORLD},
        instructions=instructions(), icons=icons(), favicon=f"{public_url()}/favicon.ico",
        extra=register_asset_tools)


def build_error_server(error: BaseException) -> FastMCP:
    """A stand-in that reports a startup failure over a live connection."""
    return frame.build_error_server("Karakeep MCP", error)


def wrap_app(inner, mode: str):
    """The auth mode's gate in front of FastMCP's app (as sesamcp.server.build_http_app does)."""
    if mode == "token":
        return TokenCaptureMiddleware(inner)
    if mode == "both":
        from sesamcp.signin import BearerPrefixMiddleware
        return BearerPrefixMiddleware(inner)
    return inner


def main():
    mode = "token"
    try:
        mode = resolve_auth_mode()
        auth = None if mode == "token" else build_oauth_provider(mode)
        mcp = build_server(auth=auth)
    except Exception as e:  # noqa: BLE001 — every cause is shown by the error server
        print(f"Error: failed to build Karakeep MCP server: {e}", file=sys.stderr)
        mode = "token"
        mcp = build_error_server(e)
    frame.serve(mcp, mode)


if __name__ == "__main__":
    main()

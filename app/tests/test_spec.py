import asyncio
import json

import httpx2
import pytest

import server
from tests._fake import SPEC, build

MINI = {"openapi": "3.0.0", "info": {"version": "1.0.0"}, "paths": {"/tags": {}}}
SPEC_URL = server.RELEASE_SPEC_URL.format(version="0.36.1")


def _serve(monkeypatch, responder):
    """A transport for the spec download (sesamcp's fetch) that records the URLs asked for."""
    calls = _Calls()

    def handler(request):
        calls.append(str(request.url))
        result = responder(len(calls), request)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(server.time, "sleep", lambda _s: None)
    calls.transport = httpx2.MockTransport(handler)
    return calls


class _Calls(list):
    transport = None


def _karakeep(_n, request):
    """A Karakeep 0.36.1 and GitHub's copy of that release's spec."""
    if request.url.path == server.VERSION_PATH:
        return httpx2.Response(200, json={"version": "0.36.1"}, request=request)
    return httpx2.Response(200, text=json.dumps(MINI), request=request)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in (server.SPEC_ENV, server.SPEC_WAIT_ENV, server.TOOLSETS_ENV, server.SERVER_ENV):
        monkeypatch.delenv(var, raising=False)


def test_spec_is_the_running_releases(monkeypatch):
    monkeypatch.setenv(server.SERVER_ENV, "https://karakeep.example/")
    calls = _serve(monkeypatch, _karakeep)
    spec, source = server.resolve_spec(calls.transport)
    assert spec == MINI and source == SPEC_URL
    assert calls == ["https://karakeep.example/api/version", SPEC_URL]
    assert "/v0.36.1/packages/open-api/" in SPEC_URL


def test_version_is_retried_while_karakeep_boots(monkeypatch):
    def booting(n, request):
        if n == 1:
            raise httpx2.ConnectError("refused", request=request)
        if n == 2:
            return httpx2.Response(502, request=request)
        return _karakeep(n, request)

    calls = _serve(monkeypatch, booting)
    assert server.karakeep_version(wait=60, transport=calls.transport) == "0.36.1"
    assert len(calls) == 3


@pytest.mark.parametrize("answer", [
    lambda r: httpx2.ConnectError("refused", request=r),                 # Karakeep down
    lambda r: httpx2.Response(200, json={"version": "nightly"}, request=r),  # no release tag
    lambda r: httpx2.Response(404, request=r) if "github" in str(r.url)
    else httpx2.Response(200, json={"version": "0.99.0"}, request=r),    # release without a spec
])
def test_falls_back_to_the_bundled_spec(monkeypatch, capsys, answer):
    monkeypatch.setenv(server.SPEC_WAIT_ENV, "0")

    calls = _serve(monkeypatch, lambda _n, request: answer(request))
    spec, source = server.resolve_spec(calls.transport)
    assert spec == SPEC and "bundled" in source
    assert "Falling back to the bundled snapshot" in capsys.readouterr().err


def test_a_refused_request_is_not_retried(monkeypatch):
    calls = _serve(monkeypatch, lambda _n, r: httpx2.Response(403, request=r))
    with pytest.raises(RuntimeError, match="HTTP 403"):
        server.fetch("http://karakeep:3000/api/version", wait=60, transport=calls.transport)
    assert len(calls) == 1


def test_explicit_spec_override_has_no_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv(server.SPEC_ENV, str(tmp_path / "missing.json"))
    with pytest.raises(RuntimeError, match="not found"):
        server.resolve_spec()
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(MINI))
    monkeypatch.setenv(server.SPEC_ENV, str(path))
    assert server.resolve_spec() == (MINI, str(path))


@pytest.mark.parametrize("text", ["", "[]", "just: yaml"])
def test_parse_spec_rejects_non_specs(text):
    with pytest.raises(RuntimeError, match="OpenAPI spec"):
        server.parse_spec(text, "test")


def test_bundled_spec_is_karakeeps():
    assert SPEC["info"]["title"] == "Karakeep API"
    assert SPEC["servers"][0]["url"].endswith(server.API_PREFIX)


def _tool_names(monkeypatch, toolsets: str | None = None) -> set[str]:
    if toolsets is not None:
        monkeypatch.setenv(server.TOOLSETS_ENV, toolsets)
    mcp = build(lambda request: httpx2.Response(404))
    return {t.name for t in asyncio.run(mcp.list_tools())}


HAND_WRITTEN = {server.ASSET_TOOL, server.UPLOAD_TOOL}


def test_default_toolsets_leave_out_feeds_and_backups(monkeypatch):
    names = _tool_names(monkeypatch)
    assert {"searchBookmarks", "createList", "attachTagsToBookmark", "createHighlight",
            "getCurrentUser", "getAssetSignedUrl"} <= names
    assert not any("Feed" in n or "Backup" in n for n in names)


def test_toolsets_can_be_narrowed_or_opened(monkeypatch):
    generated = _tool_names(monkeypatch, "tags") - HAND_WRITTEN
    assert generated == {"listTags", "createTag", "getTag", "deleteTag", "updateTag", "getTagBookmarks"}
    assert {"listFeeds", "fetchFeedNow", "listBackups"} <= _tool_names(monkeypatch, "all")


def test_default_keyword_adds_to_the_defaults(monkeypatch):
    defaults = _tool_names(monkeypatch)
    extended = _tool_names(monkeypatch, "default,feeds")
    assert extended - defaults == {"listFeeds", "createFeed", "getFeed", "updateFeed", "deleteFeed",
                                   "fetchFeedNow"}


def test_admin_and_backup_download_are_never_tools(monkeypatch):
    names = _tool_names(monkeypatch, "all")
    assert not any(n.startswith("admin") for n in names)
    assert "downloadBackup" not in names


def _operation(path: str, method: str) -> dict:
    return server.select_operations(SPEC, None)["paths"][path][method]


def test_create_bookmark_offers_every_variants_fields():
    schema = _operation("/bookmarks", "post")["requestBody"]["content"]["application/json"]["schema"]
    props = schema["properties"]
    assert {"type", "url", "text", "assetType", "assetId", "title", "note", "favourited"} <= set(props)
    assert props["type"]["enum"] == ["link", "text", "asset"]
    assert "`link` needs `url`" in props["type"]["description"]
    assert "`text` needs `text`" in props["type"]["description"]
    assert schema["required"] == ["type"]


def test_create_bookmark_tool_takes_type_url_and_text(monkeypatch):
    monkeypatch.setenv(server.TOOLSETS_ENV, "bookmarks")
    tools = {t.name: t for t in asyncio.run(build(lambda r: httpx2.Response(404)).list_tools())}
    assert {"type", "url", "text"} <= set(tools["createBookmark"].parameters["properties"])


@pytest.mark.parametrize("schema", [
    {"type": "object", "properties": {"name": {"type": "string"}}},
    {"$ref": "#/components/schemas/X"},
    {"allOf": [{"$ref": "#/components/schemas/X"}]},
    {"oneOf": [{"$ref": "#/components/schemas/A"}, {"$ref": "#/components/schemas/B"}]},
])
def test_flatten_union_leaves_other_schemas_alone(schema):
    assert server.flatten_union(schema) is schema

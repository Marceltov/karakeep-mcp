import asyncio
import base64

import httpx2
import pytest
from fastmcp.exceptions import ToolError

import server
from tests._fake import SPEC, build

PDF = b"%PDF-1.4\n\xff\xfe binary, not UTF-8 \x00"


def _call(handler, tool, args):
    reset = server._incoming_auth.set("Bearer ak_1")
    try:
        return asyncio.run(build(handler).call_tool(tool, args))
    finally:
        server._incoming_auth.reset(reset)


def _tools():
    return {t.name: t for t in asyncio.run(build(lambda r: httpx2.Response(404)).list_tools())}


def test_generated_tools_call_the_api_under_api_v1_with_the_key():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.update(url=str(request.url), auth=request.headers["Authorization"])
        return httpx2.Response(200, json={"bookmarks": [], "nextCursor": None})

    _call(handler, "searchBookmarks", {"q": "is:fav #read", "limit": 5, "includeContent": False})
    assert seen["auth"] == "Bearer ak_1"
    url = httpx2.URL(seen["url"])
    assert url.path == "/api/v1/bookmarks/search"
    assert dict(url.params) == {"q": "is:fav #read", "limit": "5", "includeContent": "false"}


def test_create_bookmark_sends_the_link_variant():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = request.content
        return httpx2.Response(201, json={"id": "b1"})

    _call(handler, "createBookmark", {"type": "link", "url": "https://example.com/a", "title": "A"})
    assert b'"type":"link"' in seen["body"].replace(b" ", b"")
    assert b'"url":"https://example.com/a"' in seen["body"].replace(b" ", b"")


def test_empty_answers_pass_through():
    # Karakeep answers 204 with no body to deletes and list membership changes.
    result = _call(lambda r: httpx2.Response(204), "addBookmarkToList", {"listId": "l1", "bookmarkId": "b1"})
    assert not result.is_error


def test_a_missing_scope_is_explained():
    def handler(request):
        return httpx2.Response(403, json={"code": "FORBIDDEN", "message": "Missing scope: lists:readwrite"})

    with pytest.raises(ToolError, match=r"(?s)POST /lists \(HTTP 403\): Missing scope: lists:readwrite.*Settings, API keys"):
        _call(handler, "createList", {"name": "Read later", "icon": "📚"})


def test_a_revoked_key_says_sign_in_again():
    with pytest.raises(ToolError, match="sign in again"):
        _call(lambda r: httpx2.Response(401, json={"message": "Unauthorized"}), "listTags", {})


def _file_handler(seen: dict, body: bytes, content_type: str):
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["path"] = request.url.path
        return httpx2.Response(200, content=body, headers={"content-type": content_type})
    return handler


def test_get_asset_returns_the_file():
    # The generated tool would crash decoding these bytes as JSON.
    seen = {}
    result = _call(_file_handler(seen, PDF, "application/pdf"), server.ASSET_TOOL, {"assetId": "a7"})
    resource = result.content[0].resource
    assert base64.b64decode(resource.blob) == PDF
    assert resource.mime_type == "application/pdf"
    assert seen["path"] == "/api/v1/assets/a7"


def test_get_asset_returns_an_image_as_an_image():
    result = _call(_file_handler({}, b"\x89PNG....", "image/png"), server.ASSET_TOOL, {"assetId": "a7"})
    assert result.content[0].type == "image" and result.content[0].mime_type == "image/png"


def test_oversized_asset_is_refused(monkeypatch):
    monkeypatch.setattr(server, "MAX_FILE_BYTES", 4)
    with pytest.raises(ToolError, match="getAssetSignedUrl"):
        _call(_file_handler({}, PDF, "application/pdf"), server.ASSET_TOOL, {"assetId": "a7"})


def test_upload_sends_a_multipart_form():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.update(path=request.url.path, type=request.headers["content-type"], body=request.content)
        return httpx2.Response(200, json={"assetId": "a9", "contentType": "application/pdf", "size": 30})

    result = _call(handler, server.UPLOAD_TOOL,
                   {"filename": "paper.pdf", "content_base64": base64.b64encode(PDF).decode()})
    assert result.structured_content["assetId"] == "a9"
    assert seen["path"] == "/api/v1/assets" and seen["type"].startswith("multipart/form-data")
    assert b'name="file"; filename="paper.pdf"' in seen["body"] and PDF in seen["body"]


def test_upload_rejects_bad_base64():
    with pytest.raises(ToolError, match="not valid base64"):
        _call(lambda r: httpx2.Response(200, json={}), server.UPLOAD_TOOL,
              {"filename": "a.pdf", "content_base64": "not base64!"})


def test_upload_reports_karakeeps_refusal():
    with pytest.raises(ToolError, match="Unsupported asset type"):
        _call(lambda r: httpx2.Response(400, json={"message": "Unsupported asset type"}),
              server.UPLOAD_TOOL, {"filename": "a.exe", "content_base64": "eA=="})


def _hints(tool):
    a = tool.annotations
    return (a.read_only_hint, a.destructive_hint, a.idempotent_hint, a.open_world_hint)


@pytest.mark.parametrize(
    "name, hints",
    [
        ("searchBookmarks", (True, False, True, False)),
        ("getAsset", (True, False, True, False)),
        ("createBookmark", (False, False, False, True)),   # Karakeep crawls the link
        ("createTag", (False, False, False, False)),
        ("updateBookmark", (False, False, True, False)),
        ("deleteBookmark", (False, True, True, False)),
        ("addBookmarkToList", (False, False, True, False)),  # a PUT that only adds
        ("replaceAssetOnBookmark", (False, True, True, False)),
        ("summarizeBookmark", (False, False, False, True)),
    ],
)
def test_behaviour_hints(name, hints):
    assert _hints(_tools()[name]) == hints


def test_every_tool_carries_consistent_hints():
    for name, tool in _tools().items():
        hints = tool.annotations
        assert hints is not None, name
        assert not (hints.read_only_hint and hints.destructive_hint), name
        if name.startswith(("get", "list", "search", "check")):
            assert hints.read_only_hint, name
        if name.startswith("delete"):
            assert hints.destructive_hint, name


def test_listed_names_exist_in_the_spec():
    # A renamed operation would silently lose its hint or its guide.
    ids = {
        op["operationId"]
        for ops in SPEC["paths"].values()
        for op in ops.values()
        if isinstance(op, dict) and "operationId" in op
    }
    assert server.NON_DESTRUCTIVE_PUTS | server.OPEN_WORLD | set(server.TOOL_GUIDES) <= ids


def test_descriptions_name_the_endpoint_and_carry_no_output_schema():
    tools = _tools()
    assert tools["listTags"].description.startswith("GET /tags\n\n")
    assert tools["deleteBookmark"].description.startswith("DELETE /bookmarks/{bookmarkId}")
    assert "cannot be undone" in tools["deleteBookmark"].description
    assert "cannot be undone" not in tools["detachTagsFromBookmark"].description
    assert "nextCursor" in tools["listTags"].description
    assert "nextCursor" not in tools["getTag"].description
    # Karakeep answers 204 with no body in places; a declared schema would make
    # clients reject those. (The hand-written upload returns a real object.)
    for name, tool in tools.items():
        if name != server.UPLOAD_TOOL:
            assert tool.output_schema is None, name


def test_search_says_how_to_narrow():
    search = _tools()["searchBookmarks"].description
    for hint in ("#tag", "list:name", "is:fav", "after:", "includeContent=false", "getBookmarkReadableContent"):
        assert hint in search


def test_instructions_link_into_the_web_app(monkeypatch):
    monkeypatch.setenv(server.PUBLIC_URL_ENV, "https://karakeep.example/")
    text = build(lambda r: httpx2.Response(404)).instructions
    assert "https://karakeep.example/dashboard/preview/<id>" in text
    assert "confirmation" in text and "nextCursor" in text


def test_server_carries_karakeeps_icons(monkeypatch):
    monkeypatch.setenv(server.PUBLIC_URL_ENV, "https://karakeep.example")
    mcp = build(lambda r: httpx2.Response(404))
    assert [i.src for i in mcp.icons] == [
        "https://karakeep.example/icons/logo-icon.svg", "https://karakeep.example/favicon.ico"]


def test_error_server_reports_the_failure():
    mcp = server.build_error_server(RuntimeError("spec exploded"))
    assert "spec exploded" in mcp.instructions
    assert [t.name for t in asyncio.run(mcp.list_tools())] == ["startup_error"]
    result = asyncio.run(mcp.call_tool("startup_error", {}))
    assert "spec exploded" in result.content[0].text


def test_create_highlight_says_note_is_needed():
    # Karakeep 0.35 rejects a highlight without `note` (ZodError), though the
    # spec marks it optional.
    assert "`note`" in _tools()["createHighlight"].description

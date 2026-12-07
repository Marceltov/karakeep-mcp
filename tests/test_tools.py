import base64
import json

import httpx2
import pytest

from tests import kit


async def call(tmp_path, answer, tool, **arguments):
    seen = []

    def karakeep(request):
        seen.append(request)
        return answer
    async with kit.client(kit.app(tmp_path, karakeep)) as c:
        result = await c.call_tool(tool, arguments, raise_on_error=False)
    return result, seen


async def test_tools_call_api_v1_with_the_persons_key(tmp_path):
    _, (request,) = await call(tmp_path, httpx2.Response(200, json={"bookmarks": []}), "searchBookmarks", q="rust", limit=5)
    assert request.url.path == "/api/v1/bookmarks/search" and dict(request.url.params) == {"q": "rust", "limit": "5"}
    assert request.headers["authorization"] == "Bearer ak2_key"


async def test_create_bookmark_sends_the_link_variant(tmp_path):
    _, (request,) = await call(tmp_path, httpx2.Response(201, json={"id": "b"}), "createBookmark", type="link", url="https://a.example")
    assert json.loads(request.content) == {"type": "link", "url": "https://a.example"}


async def test_create_bookmark_offers_every_variants_fields(tmp_path):
    schema = (await kit.tools(kit.app(tmp_path)))["createBookmark"].input_schema
    assert {"type", "url", "text", "assetType", "assetId", "title"} <= set(schema["properties"])


async def test_empty_answers_pass_through(tmp_path):
    result, _ = await call(tmp_path, httpx2.Response(204), "deleteBookmark", bookmarkId="b")
    assert not result.is_error


@pytest.mark.parametrize("status,body,said", [
    (403, {"message": "Missing scope tags:readwrite"}, "Missing scope tags:readwrite"),
    (403, {}, "Settings, API keys"), (401, {}, "sign in again")])
async def test_a_refusal_says_what_to_do(tmp_path, status, body, said):
    result, _ = await call(tmp_path, httpx2.Response(status, json=body), "listTags")
    assert result.is_error and said in result.content[0].text


async def test_get_asset_returns_the_file(tmp_path):
    for mime, kind in [("image/png", "image"), ("application/pdf", "resource")]:
        result, (request,) = await call(tmp_path, httpx2.Response(200, content=b"\x89x", headers={"content-type": mime}),
                                        "getAsset", assetId="a1")
        assert result.content[0].type == kind and request.url.path == "/api/v1/assets/a1"


async def test_upload_sends_a_multipart_form(tmp_path):
    result, (request,) = await call(tmp_path, httpx2.Response(200, json={"assetId": "a"}), "uploadAsset",
                                    filename="r.pdf", content_base64=base64.b64encode(b"%PDF").decode())
    assert not result.is_error and b'name="file"; filename="r.pdf"' in request.content and b"%PDF" in request.content


async def test_upload_reports_karakeeps_refusal(tmp_path):
    result, _ = await call(tmp_path, httpx2.Response(400, json={"message": "Unsupported asset type"}), "uploadAsset",
                           filename="a.exe", content_base64="eA==")
    assert result.is_error and "Unsupported asset type" in result.content[0].text


@pytest.mark.parametrize("name, hints", [
    ("searchBookmarks", (True, False, True, False)), ("getAsset", (True, False, True, False)),
    ("createBookmark", (False, False, False, True)), ("createTag", (False, False, False, False)),
    ("uploadAsset", (False, False, False, False)),
    ("updateBookmark", (False, False, True, False)), ("deleteBookmark", (False, True, True, False)),
    ("addBookmarkToList", (False, False, True, False)), ("removeBookmarkFromList", (False, False, True, False)),
    ("replaceAssetOnBookmark", (False, True, True, False)), ("summarizeBookmark", (False, False, False, True))])
async def test_behaviour_hints(tmp_path, name, hints):
    a = (await kit.tools(kit.app(tmp_path)))[name].annotations
    assert (a.read_only_hint, a.destructive_hint, a.idempotent_hint, a.open_world_hint) == hints


def test_every_listed_name_is_an_operation():
    spec = json.loads((kit.CONFIG / "karakeep-api.openapi.json").read_text())
    ids = {op["operationId"] for item in spec["paths"].values() for op in item.values() if "operationId" in op}
    openapi = kit.service().openapi
    assert {*openapi.guides, *openapi.not_destructive, *openapi.open_world} <= ids


async def test_descriptions(tmp_path):
    tools = await kit.tools(kit.app(tmp_path))
    assert tools["listTags"].description.startswith("GET /tags\n\n") and "nextCursor" in tools["listTags"].description
    assert "cannot be undone" in tools["deleteBookmark"].description
    assert "cannot be undone" in tools["deleteTag"].description
    assert "cannot be undone" not in tools["detachTagsFromBookmark"].description
    assert "getAssetSignedUrl" in tools["getAsset"].description
    assert "`note`" in tools["createHighlight"].description  # 0.35 refuses a highlight without it
    for hint in ("#tag", "list:name", "is:fav", "after:", "includeContent=false", "getBookmarkReadableContent"):
        assert hint in tools["searchBookmarks"].description


@pytest.mark.parametrize("env,web", [({}, "https://karakeep.example"), ({"KARAKEEP_PUBLIC_URL": ""}, "http://karakeep:3000")])
def test_links_and_icons_point_at_the_public_address(env, web):
    service = kit.service(**env)
    assert f"{web}/dashboard/preview/<id>" in service.instructions and "confirmation" in service.instructions
    assert [str(i.src) for i in service.icons] == [f"{web}/icons/logo-icon.svg", f"{web}/favicon.ico"]
    assert str(service.favicon) == f"{web}/favicon.ico" and service.fields[0].link.url == f"{web}/settings/api-keys"


# --- which tools ---------------------------------------------------------------------------------

async def test_feeds_backups_and_admin_are_no_default_tools(tmp_path):
    names = set(await kit.tools(kit.app(tmp_path)))
    assert {"searchBookmarks", "getAsset", "uploadAsset"} <= names
    assert not {n for n in names if "Feed" in n or "Backup" in n or n.startswith("admin")}


async def test_toolsets_can_be_opened_but_admin_and_the_backup_file_never(tmp_path):
    names = set(await kit.tools(kit.app(tmp_path, toolsets="all")))
    assert "fetchFeedNow" in names and "deleteBackup" in names
    assert not {n for n in names if n.startswith("admin")} and "downloadBackup" not in names


async def test_the_spec_is_the_running_releases_or_the_bundled_one(tmp_path, capsys):
    asked = []
    assert "searchBookmarks" in await kit.tools(kit.app(tmp_path, spec=kit.spec_web(asked=asked)))
    assert "/v0.35.0/" in asked[-1]
    # SesaMCP names only the host of a URL in its log (0.3.2).
    assert "raw.githubusercontent.com" in capsys.readouterr().err
    assert "searchBookmarks" in await kit.tools(kit.app(tmp_path, spec=kit.spec_web("9.9.9", found=False)))
    assert "bundled" in capsys.readouterr().err

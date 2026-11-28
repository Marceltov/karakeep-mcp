"""Assets (the hand-written upload and download) and the account."""

import base64

from tests.live._client import EMAIL, call, client, payload, run_async

# A 1x1 PNG.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


def test_asset_round_trip():
    async def go():
        async with client() as c:
            def upload(name):
                return c.call_tool("uploadAsset", {"filename": name, "content_base64": base64.b64encode(PNG).decode()})

            first = payload(await upload("itest.png"))
            image = await c.call_tool("getAsset", {"assetId": first["assetId"]})
            signed = payload(await c.call_tool("getAssetSignedUrl", {"assetId": first["assetId"]}))
            saved = payload(await c.call_tool("createBookmark", {
                "type": "asset", "assetType": "image", "assetId": first["assetId"], "title": "itest image"}))
            note = payload(await c.call_tool("createBookmark", {"type": "text", "text": "itest banner"}))
            try:
                banner = payload(await upload("banner.png"))
                attached = payload(await c.call_tool("attachAssetToBookmark", {
                    "bookmarkId": note["id"], "id": banner["assetId"], "assetType": "bannerImage"}))
                other = payload(await upload("banner2.png"))
                await c.call_tool("replaceAssetOnBookmark", {
                    "bookmarkId": note["id"], "assetId__path": banner["assetId"], "assetId": other["assetId"]})
                replaced = payload(await c.call_tool("getBookmark", {"bookmarkId": note["id"], "includeContent": False}))
                await c.call_tool("detachAssetFromBookmark", {"bookmarkId": note["id"], "assetId": other["assetId"]})
                detached = payload(await c.call_tool("getBookmark", {"bookmarkId": note["id"], "includeContent": False}))
            finally:
                await c.call_tool("deleteBookmark", {"bookmarkId": saved["id"]})
                await c.call_tool("deleteBookmark", {"bookmarkId": note["id"]})
            return first, image, signed, saved, attached, replaced, detached, other

    first, image, signed, saved, attached, replaced, detached, other = run_async(go())
    assert first["contentType"] == "image/png" and first["size"] == len(PNG)
    assert image.content[0].type == "image" and base64.b64decode(image.content[0].data) == PNG
    assert first["assetId"] in signed["signedUrl"]
    assert saved["content"]["type"] == "asset"
    assert attached["assetType"] == "bannerImage"
    assert [a["id"] for a in replaced["assets"]] == [other["assetId"]]
    assert detached["assets"] == []


def test_the_account_and_its_counts():
    me = payload(run_async(call("getCurrentUser")))
    stats = payload(run_async(call("getCurrentUserStats")))
    assert me["email"] == EMAIL
    assert stats["numBookmarks"] >= 3 and stats["numLists"] >= 2

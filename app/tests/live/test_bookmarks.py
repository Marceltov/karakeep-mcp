"""Bookmarks: reading the seeded ones, and a text bookmark's whole life."""

import asyncio
import time

from tests.live._client import call, client, find_bookmark, payload, run_async


def test_seeded_bookmarks_are_listed_without_content():
    page = payload(run_async(call("listBookmarks", {"includeContent": False, "limit": 100})))
    titles = {b["title"] for b in page["bookmarks"]}
    assert {"Sourdough starter notes", "Borrow checker, explained"} <= titles
    assert "nextCursor" in page


def test_search_takes_words_and_qualifiers():
    async def search(q):
        # Karakeep indexes in the background; a fresh instance may lag a moment.
        deadline = time.monotonic() + 60
        while True:
            async with client() as c:
                found = payload(await c.call_tool("searchBookmarks", {"q": q, "includeContent": False, "limit": 10}))
            titles = {b["title"] for b in found["bookmarks"]}
            if titles or time.monotonic() > deadline:
                return titles
            await asyncio.sleep(2)

    assert "Sourdough starter notes" in run_async(search("sourdough"))
    assert run_async(search("is:fav")) == {"Sourdough starter notes"}
    assert "Borrow checker, explained" in run_async(search("#rust"))


def test_reading_a_bookmark_in_chunks():
    async def go():
        async with client() as c:
            seeded = await find_bookmark(c, "Borrow checker, explained")
            meta = payload(await c.call_tool("getBookmark", {"bookmarkId": seeded["id"], "includeContent": False}))
            first = payload(await c.call_tool("getBookmarkReadableContent",
                                              {"bookmarkId": seeded["id"], "format": "markdown", "maxChars": 30}))
            rest = payload(await c.call_tool("getBookmarkReadableContent",
                                             {"bookmarkId": seeded["id"], "cursor": first["nextCursor"]}))
            lists = payload(await c.call_tool("getBookmarkLists", {"bookmarkId": seeded["id"]}))
            highlights = payload(await c.call_tool("getBookmarkHighlights", {"bookmarkId": seeded["id"]}))
            return meta, first, rest, lists, highlights

    meta, first, rest, lists, highlights = run_async(go())
    assert {t["name"] for t in meta["tags"]} == {"reading", "rust"}
    assert len(first["content"]) <= 30 and first["nextCursor"]
    assert (first["content"] + rest["content"]).startswith("A value has one owner.")
    assert [entry["name"] for entry in lists["lists"]] == ["Read later"]
    assert [h["text"] for h in highlights["highlights"]] == ["A value has one owner."]


def test_text_bookmark_round_trip():
    async def go():
        async with client() as c:
            created = payload(await c.call_tool("createBookmark",
                                                {"type": "text", "title": "itest note", "text": "itest body"}))
            bookmark_id = created["id"]
            try:
                updated = payload(await c.call_tool("updateBookmark",
                                                    {"bookmarkId": bookmark_id, "note": "itest", "favourited": True}))
                attached = payload(await c.call_tool("attachTagsToBookmark",
                                                     {"bookmarkId": bookmark_id, "tags": [{"tagName": "itest-tag"}]}))
                tagged = payload(await c.call_tool("getBookmark", {"bookmarkId": bookmark_id, "includeContent": False}))
                detached = payload(await c.call_tool("detachTagsFromBookmark",
                                                     {"bookmarkId": bookmark_id, "tags": [{"tagName": "itest-tag"}]}))
            finally:
                await c.call_tool("deleteBookmark", {"bookmarkId": bookmark_id})
            tags = payload(await c.call_tool("listTags", {"nameContains": "itest-tag"}))
            for tag in tags["tags"]:
                await c.call_tool("deleteTag", {"tagId": tag["id"]})
            return updated, attached, tagged, detached

    updated, attached, tagged, detached = run_async(go())
    assert updated["note"] == "itest" and updated["favourited"] is True
    assert attached["attached"] == detached["detached"]
    assert [t["name"] for t in tagged["tags"]] == ["itest-tag"]


def test_a_link_is_saved_once_and_found_by_check_url():
    url = "https://example.com/karakeep-mcp-itest"

    async def go():
        async with client() as c:
            before = payload(await c.call_tool("checkBookmarkUrl", {"url": url}))
            created = payload(await c.call_tool("createBookmark", {"type": "link", "url": url}))
            try:
                again = payload(await c.call_tool("createBookmark", {"type": "link", "url": url}))
                after = payload(await c.call_tool("checkBookmarkUrl", {"url": url}))
            finally:
                await c.call_tool("deleteBookmark", {"bookmarkId": created["id"]})
            return before, created, again, after

    before, created, again, after = run_async(go())
    assert before["bookmarkId"] is None
    assert again["id"] == created["id"] and again.get("alreadyExists") is True
    assert after["bookmarkId"] == created["id"]

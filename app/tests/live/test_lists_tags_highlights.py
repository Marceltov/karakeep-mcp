"""Lists, tags and highlights: a create / read / change / delete round trip for each."""

from tests.live._client import client, find_bookmark, payload, run_async


def test_list_round_trip_with_a_bookmark():
    async def go():
        async with client() as c:
            bookmark = await find_bookmark(c, "Packing list for the coast")
            created = payload(await c.call_tool("createList", {"name": "itest list", "icon": "🧪"}))
            list_id = created["id"]
            try:
                await c.call_tool("addBookmarkToList", {"listId": list_id, "bookmarkId": bookmark["id"]})
                inside = payload(await c.call_tool("getListBookmarks", {"listId": list_id, "includeContent": False}))
                await c.call_tool("removeBookmarkFromList", {"listId": list_id, "bookmarkId": bookmark["id"]})
                emptied = payload(await c.call_tool("getListBookmarks", {"listId": list_id, "includeContent": False}))
                changed = payload(await c.call_tool("updateList", {"listId": list_id, "description": "itest"}))
                fetched = payload(await c.call_tool("getList", {"listId": list_id}))
            finally:
                await c.call_tool("deleteList", {"listId": list_id})
            remaining = payload(await c.call_tool("listLists", {}))
            return bookmark, inside, emptied, changed, fetched, remaining, list_id

    bookmark, inside, emptied, changed, fetched, remaining, list_id = run_async(go())
    assert [b["id"] for b in inside["bookmarks"]] == [bookmark["id"]]
    assert emptied["bookmarks"] == []
    assert changed["description"] == fetched["description"] == "itest"
    assert list_id not in {entry["id"] for entry in remaining["lists"]}


def test_smart_list_holds_what_its_query_matches():
    async def go():
        async with client() as c:
            lists = payload(await c.call_tool("listLists", {}))["lists"]
            smart = next(entry for entry in lists if entry["name"] == "Recipes")
            created = payload(await c.call_tool("createList", {"name": "itest smart", "icon": "🧪",
                                                               "type": "smart", "query": "#travel"}))
            try:
                held = payload(await c.call_tool("getListBookmarks", {"listId": smart["id"], "includeContent": False}))
            finally:
                await c.call_tool("deleteList", {"listId": created["id"]})
            return smart, created, held

    smart, created, held = run_async(go())
    assert smart["type"] == "smart" and smart["query"] == "#recipes"
    assert created["type"] == "smart" and created["query"] == "#travel"
    assert [b["title"] for b in held["bookmarks"]] == ["Sourdough starter notes"]


def test_tag_round_trip():
    async def go():
        async with client() as c:
            created = payload(await c.call_tool("createTag", {"name": "itest tag"}))
            tag_id = created["id"]
            try:
                renamed = payload(await c.call_tool("updateTag", {"tagId": tag_id, "name": "itest tag renamed"}))
                fetched = payload(await c.call_tool("getTag", {"tagId": tag_id}))
                tagged = payload(await c.call_tool("getTagBookmarks", {"tagId": tag_id, "includeContent": False}))
            finally:
                await c.call_tool("deleteTag", {"tagId": tag_id})
            listed = payload(await c.call_tool("listTags", {"nameContains": "itest"}))
            return renamed, fetched, tagged, listed, tag_id

    renamed, fetched, tagged, listed, tag_id = run_async(go())
    assert renamed["name"] == fetched["name"] == "itest tag renamed"
    assert fetched["numBookmarks"] == 0 and tagged["bookmarks"] == []
    assert tag_id not in {t["id"] for t in listed["tags"]}


def test_highlight_round_trip():
    async def go():
        async with client() as c:
            bookmark = await find_bookmark(c, "Packing list for the coast")
            created = payload(await c.call_tool("createHighlight", {
                "bookmarkId": bookmark["id"], "startOffset": 0, "endOffset": 11,
                "text": "Rain jacket", "color": "blue", "note": ""}))
            highlight_id = created["id"]
            try:
                changed = payload(await c.call_tool("updateHighlight", {"highlightId": highlight_id, "note": "itest"}))
                fetched = payload(await c.call_tool("getHighlight", {"highlightId": highlight_id}))
                every = payload(await c.call_tool("listHighlights", {}))
            finally:
                await c.call_tool("deleteHighlight", {"highlightId": highlight_id})
            after = payload(await c.call_tool("listHighlights", {}))
            return changed, fetched, every, after, highlight_id

    changed, fetched, every, after, highlight_id = run_async(go())
    assert changed["note"] == fetched["note"] == "itest" and fetched["color"] == "blue"
    assert highlight_id in {h["id"] for h in every["highlights"]}
    assert highlight_id not in {h["id"] for h in after["highlights"]}

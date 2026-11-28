"""Read-only smoke test of an MCP server pointed at a REAL Karakeep.

For docker-compose.live.yaml: it checks that the tools generated from that
instance's release spec work on real data. It only ever calls tools that read,
so it is safe to run against bookmarks you care about.

    cd app && uv run --env-file ../.env.live python ../dev/live-smoke.py

Needs KARAKEEP_API_KEY (an API key of that instance); MCP_URL defaults to the
live stack on localhost:9292.
"""

import asyncio
import json
import os
import sys

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

MCP_URL = os.environ.get("MCP_URL", "http://localhost:9292/mcp")
KEY = os.environ.get("KARAKEEP_API_KEY", "").strip()

# Read-only calls; the bookmark ID for the per-bookmark ones is taken from the
# first result of listBookmarks.
LISTS = [
    ("getCurrentUser", {}),
    ("getCurrentUserStats", {}),
    ("listBookmarks", {"includeContent": False, "limit": 3}),
    ("searchBookmarks", {"q": "is:fav", "includeContent": False, "limit": 3}),
    ("listLists", {}),
    ("listTags", {"limit": 3}),
    ("listHighlights", {"limit": 3}),
]
PER_BOOKMARK = ["getBookmark", "getBookmarkLists", "getBookmarkHighlights", "getBookmarkReadableContent"]


async def main() -> int:
    if not KEY:
        print("Set KARAKEEP_API_KEY in .env.live.", file=sys.stderr)
        return 2
    failures = 0
    transport = StreamableHttpTransport(MCP_URL, headers={"Authorization": f"Bearer {KEY}"})
    async with Client(transport) as client:
        first = None
        for name, args in LISTS:
            try:
                result = await client.call_tool(name, args)
                text = result.content[0].text if result.content else ""
                print(f"ok    {name}: {text[:100]}")
                if name == "listBookmarks":
                    bookmarks = json.loads(text).get("bookmarks", [])
                    first = bookmarks[0]["id"] if bookmarks else None
            except Exception as e:  # noqa: BLE001 -- report every failure, keep going
                failures += 1
                print(f"FAIL  {name}: {e}")
        if first is None:
            print("no bookmarks; skipping the per-bookmark tools")
        for name in PER_BOOKMARK if first else []:
            args = {"bookmarkId": first}
            if name == "getBookmarkReadableContent":
                args["maxChars"] = 200
            if name == "getBookmark":
                args["includeContent"] = False
            try:
                await client.call_tool(name, args)
                print(f"ok    {name}")
            except Exception as e:  # noqa: BLE001
                failures += 1
                print(f"FAIL  {name}: {e}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

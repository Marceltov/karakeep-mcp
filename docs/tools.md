# Tools

Tools are generated from the OpenAPI spec of your Karakeep release, one per API operation, and named after the spec's operation IDs: `searchBookmarks`, `createBookmark`, `attachTagsToBookmark`, `getListBookmarks`, and so on. Each tool's description starts with its HTTP method and path, so `PATCH /bookmarks/{bookmarkId}` tells you (and the model) what it does.

## Toolsets

A toolset is the first path segment: everything under `/bookmarks/` is the `bookmarks` toolset. `MCP_TOOLSETS` picks which ones become tools.

On by default (40 tools on Karakeep 0.35):

| Toolset | What it covers |
| ------- | -------------- |
| `bookmarks` | List, search, read in chunks, save (link, text or asset), edit, delete; tags, lists, highlights and assets of one bookmark; check whether a URL is saved; AI summary |
| `lists` | Manual and smart lists: create, read, change, delete, add and remove bookmarks |
| `tags` | Create, list, read, rename, delete, and the bookmarks with a tag |
| `highlights` | Create, list, read, change and delete |
| `users` | The signed-in account and its counts |
| `assets` | Upload a file, fetch it, or get a signed link to it |

Off by default: `feeds` (RSS subscriptions) and `backups` (account backups).

```ini
# Only reading and filing
MCP_TOOLSETS=bookmarks,lists,tags

# The defaults plus RSS feeds
MCP_TOOLSETS=default,feeds

# Everything (50 tools)
MCP_TOOLSETS=all
```

Setting `MCP_TOOLSETS` replaces the default list unless it contains `default`. Every tool takes up room in the model's context, so more is not better: turn on what you use.

Toolsets decide which tools exist. What a tool may do is still decided by Karakeep and the scopes of the API key: a key with read-only scopes gets Karakeep's `403` from `createBookmark`, which the tool reports with the scope it lacks.

## What is left out, in every toolset

- **Server administration** (`/admin/…`): changing other users' roles and quotas, recrawling, reindexing, AI inference over every bookmark. An admin's key could call them; an assistant has no business there.
- **The backup download**: a ZIP of the whole account, nothing a model can read. Listing and creating backups is in the `backups` toolset.

## Files

No tool is written by hand: SesaMCP handles files for every generated tool.

| Tool | How |
| ---- | --- |
| `getAsset` | The endpoint returns the file itself: an image comes back as an image, anything else as a file. `getAssetSignedUrl` gives a link instead. |
| `uploadAsset` | The endpoint takes a multipart form: the tool takes the file as base64 (`content_base64` with `filename`), or the `upload_id` of `create_upload`. The result's `assetId` goes into `createBookmark` (`type`=asset) or `attachAssetToBookmark`. |
| `create_upload` | SesaMCP's, for a file too large to pass through the model, for people signed in through OAuth: a URL that takes the file once (`curl -T file <url>`) within 15 minutes; `uploadAsset` then takes its `upload_id`. Waiting files are kept under `/data/oauth/uploads` until a restart. |

Every answer, a file, a list or JSON, is limited to 10 MiB; a larger one is refused with that reason.

## Hints and descriptions

- **Behaviour hints.** `GET` tools are read-only; `DELETE` and the `PUT` that replaces an asset are destructive; `addBookmarkToList` is not. `createBookmark`, `summarizeBookmark` and `fetchFeedNow` reach outside Karakeep (a crawl, the AI provider, a feed).
- **Guides.** A few tools carry a hand-written description in place of the spec's: `searchBookmarks` (the query qualifiers), `listBookmarks`, `getBookmarkReadableContent`, `createBookmark`, `createList`, `createHighlight` (Karakeep needs `note`, although the spec marks it optional) and `deleteTag`.
- **Paging.** Tools that page say so: pass the result's `nextCursor` as `cursor`.
- **Server instructions.** Sent once at initialize: search with qualifiers instead of paging, keep `includeContent=false`, how to link to a bookmark, list or tag in Karakeep, and to ask before deleting.

## Tips for prompts

- "Find what I saved about sourdough" uses `searchBookmarks`; "#recipes is:fav" narrows to favourites with a tag.
- "Read me that article" reads it with `getBookmarkReadableContent`, in chunks.
- "Make a smart list of everything tagged travel" creates a list with `type`=smart and the query `#travel`.

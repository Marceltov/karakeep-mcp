---
status: accepted
date: 2026-11-28
decision-makers: Marcel Bruckner
---

# Tools generated from the running release's OpenAPI spec, in paperless-ngx-mcp's shape

## Context and Problem Statement

The first server in this repository (2026-11-27, its history since replaced) had 30 hand-written tools: every result carried `guidance` and a link into the web app, as the engineering conventions' page *MCP first* asks of apps with a built-in MCP. In claude.ai, Claude then found what the hand-written tools had left out and the spec had: smart lists (`type`, `query`), `public` on a list, `getList`'s fields, the bookmark fields `updateBookmark` takes. Every Karakeep release would widen that gap.

Marcel's other MCP servers for an app's API (paperless-ngx-mcp, invoiceninja-mcp, teamscale-mcp) all generate their tools with `FastMCP.from_openapi` from the app's spec, trim it with toolsets and a never-exposed list, and give the guidance once in the server instructions. karakeep-mcp followed a convention written for another kind of project instead of its siblings. How should it build its tools?

## Considered Options

1. Keep the hand-written tools and add what is missing.
2. Generate the tools from Karakeep's spec, starting again from paperless-ngx-mcp's repository.

## Decision Outcome

Option 2. The repository was started again from paperless-ngx-mcp at abd6de1, with a new history from 0.1.0: one module (`app/server.py`), its tests, dev stack, `run-tests.sh`, workflows and docs, each adapted to Karakeep. What the first server had and is kept: the login (API key, or email and password exchanged for a key, ADR 0003), the login page in Karakeep's design, the connector icons and the favicon redirect, the login store's salt and token prefix, so its sign-ins keep working.

- **The spec.** Karakeep doesn't serve one (404 on `/api/v1/openapi.json` and the like); it is in its repository, one per release tag. The server asks the instance for its version (`GET /api/version`, no login) and downloads `packages/open-api/karakeep-openapi-spec.json` at tag `v<version>` from GitHub, falling back to a bundled snapshot (0.35.0). This is invoiceninja-mcp's ADR 0001 (a spec matching the instance version), not paperless's download from the instance.
- **Toolsets.** On by default: `bookmarks`, `lists`, `tags`, `highlights`, `users`, `assets` (40 tools on 0.35). Off: `feeds`, `backups` (50 with `all`).
- **Never tools:** `/admin/…` (server administration) and the backup download (a ZIP).
- **Repairs:** `createBookmark`'s body is an `allOf` with a `oneOf` of link, text and asset; FastMCP kept only the common fields and lost `type`, `url` and `text`. `flatten_union` merges the variants before generation. The output schema is cleared (empty 204 answers), as in paperless.
- **Hand-written:** `getAsset` (returns the file) and `uploadAsset` (multipart), as paperless's file tools.
- **Errors:** a response hook turns Karakeep's 403 into a message naming the missing scope, and 401 into "sign in again".
- **Guidance:** server instructions (search qualifiers, paging, `includeContent=false`, the web links `/dashboard/preview/<id>`, `/dashboard/lists/<id>`, `/dashboard/tags/<id>`, confirm before deleting) and seven tool guides.

Option 1 keeps a second copy of Karakeep's API to maintain by hand, and the per-result `guidance` it exists for is not what its siblings do: the conventions' *MCP first* page is about apps that build their own MCP surface, and does not hold for a server in front of someone else's API.

### Consequences

- Good: the tools are Karakeep's API as the running release describes it; smart lists, `public`, feeds and every field are there.
- Good: one shape across the MCP servers: what is learned in one applies to the others.
- Good: the dev stack runs a real Karakeep 0.35 with Meilisearch; every default tool has a live test except `summarizeBookmark` (needs an AI provider). 111 tests, 22 of them live.
- Bad: results carry no per-call `guidance` and no `url`; Claude builds links from the pattern in the instructions.
- Bad: tool names changed (`search-bookmarks` → `searchBookmarks`); prompts that named the old tools need the new names.
- Bad: starting the server needs GitHub (or falls back to the snapshot); a host without internet access pins `KARAKEEP_API_SPEC`.
- Neutral: the default port is 8081, like paperless's, not 8000.

### Confirmation

`run-tests.sh` on a fresh stack: 111 passed (2026-11-28). Against the live stack the exploratory run called all 40 default tools; two findings went into the code: `createHighlight` needs `note` although the spec marks it optional (a guide says so), and a second password sign-in failed (ADR 0003).

## More Information

Dropped from the first server with the fresh start, because paperless-ngx-mcp doesn't have them; each can come back as its own change:

- `docs/values.md` and the roadmap page (`docs_hooks`), `SECURITY.md`, Dependabot with auto-merge, the CodeQL, audit and `ci.yml` workflows (paperless's `publish.yml` runs the tests and builds the image), Ruff, the `src/` layout with a package build.
- `VERIFY_TLS` and the truststore context: paperless-ngx-mcp uses httpx2's defaults.

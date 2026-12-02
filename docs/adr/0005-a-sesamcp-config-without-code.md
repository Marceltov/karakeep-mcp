---
status: accepted
date: 2026-11-29
decision-makers: Marcel Bruckner
---

# A Sesamcp config, without code of its own

Supersedes the module of ADR 0004; its licence stays.

## Context and Problem Statement

ADR 0004 moved this server onto Sesamcp but kept 560 lines of Python, and Sesamcp had parameters that existed only for them. A tool that turns an API into MCP tools without code should not need code for Karakeep.

## Decision Outcome

The repository is `config/sesamcp.yaml`, the bundled spec, the logo, and tests. The image is `FROM ghcr.io/marceltov/sesamcp:0.3.2` (0.3.2 fixes security problems of every earlier release); the tests use the same version from PyPI. Every line of `server.py` has its replacement or its reason to go:

| `server.py` | Now |
|---|---|
| spec of the running release, bundled fallback, boot wait | `openapi.spec` (`wait` from `KARAKEEP_SPEC_WAIT`) |
| `KARAKEEP_API_SPEC` | dropped: mount your own `/config/sesamcp.yaml` |
| the version must look like `1.2.3` | dropped: another version has no release tag, the download fails, the bundled spec is used |
| toolsets, never exposed, guides, hints, icons, favicon, instructions, permission hint | the same names in the config |
| `getAsset` | file answers; the guide names `getAssetSignedUrl` for a file over the limit |
| `uploadAsset` | file uploads; also `POST /upload/uploadAsset` |
| key checked at `/users/me`; a 403 names the scope | `login.verify`, `messages` |
| password traded for a key, in tRPC | `login.exchange`; the refusals by code in `messages` |
| key name `Claude, <date> <time> (<hex>)` | `{client_name}, {date} ({random})`: the app that connects, without the time |
| `Bearer ` in front of a pasted key | dropped: the form asks for the key; spaces around it are trimmed |
| revoke a minted key, never a pasted one | `revoke` uses `{key_id}`, which only a minted key has |
| theme; the logo loaded from the instance | `theme`; the logo is in the image (Karakeep is AGPL-3.0, as this repository) |
| token prefix `kkmcp_`, its store salt | dropped: everyone signs in again |
| `MCP_AUTH_MODE` (token, oauth, both) | dropped: OAuth, and a raw API key, always. `MCP_BASE_URL` and `MCP_OAUTH_SECRET` are required |
| `MCP_PATH` | dropped: `/mcp` |
| `MCP_HOST`, `MCP_PORT`, `MCP_ALLOWED_HOSTS`, `/health`, `/favicon.ico` | Sesamcp's, unchanged |
| the error server for a wrong auth configuration | dropped: the container stops with the reason in its log. A missing spec still gives `startup_error` |
| runs as root | runs as user 10001: an existing `/data` volume needs that owner |
| — | `MCP_PROXY_HOPS` (default 1): wrong sign-ins are limited per address, behind that many proxies |
| — | `create_upload`: a URL that takes a file too large for the model, for `uploadAsset` |
| `MAX_FILE_BYTES` (10 MB, files only) | Sesamcp's 10 MiB limit, on every answer |

### Consequences

- Good: an improvement to Sesamcp is a new base image, nothing more.
- Good: a DELETE with a guide says it cannot be undone; `removeBookmarkFromList` and `detachTagsFromBookmark` are no longer marked destructive, because putting the bookmark or tag back undoes them. `detachAssetFromBookmark` still is.
- Bad: a stale `kkmcp_` token is passed to Karakeep as a raw key, so an old connector shows tools whose calls fail with "sign in again" until it is reconnected by hand.
- Bad: keys minted by the old server are known only to its store. Delete them in *Settings → API keys*.

### Confirmation

On Sesamcp 0.3.2: 43 unit tests on the app production serves, and the whole suite (60) against a throwaway Karakeep 0.35.0 with the image: sign-in both ways, refresh, revoke, every default tool but `summarizeBookmark` (it needs an AI provider), `create_upload` included.

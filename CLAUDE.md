# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A standalone MCP server that turns the [Karakeep](https://karakeep.app) REST API into MCP tools. It runs as a **container sidecar** next to a Karakeep instance, takes the OpenAPI spec of the release that instance runs, and serves the generated tools over streamable **HTTP**. Clients either present their own Karakeep API key in the `Authorization` header (forwarded per request) or sign in through OAuth, with an API key or with email and password that Karakeep exchanges for a key, stored per client.

It is built after [paperless-ngx-mcp](https://github.com/Marceltov/paperless-ngx-mcp) and deliberately mirrors its structure (ADR 0002): keep it that way, and change both when a pattern improves. The entire server is one module: `app/server.py`.

## Commands

Development uses `uv` (in `app/`) and Docker Compose (at the repo root).

```bash
# Full suite against a fresh, disposable stack (recommended): down -v, build, seed,
# wait for health, pytest, down -v. Falls back to uv's container image without uv.
./run-tests.sh
./run-tests.sh tests/live -q     # extra args pass through to pytest
./run-tests.sh -k asset          # a single test by keyword

# Manual test run (from app/). Live tests auto-skip when the stack is down.
cd app && uv run pytest

# Seeded dev stack: Karakeep on :9290 (dev@example.com / karakeep-mcp), MCP on :9291.
docker compose up -d --build     # rebuild after any change under app/
docker compose down -v           # reset: the instance lives in volumes

# Live stack: only the MCP, against a REAL Karakeep (see .env.live.example), on :9292.
docker compose --env-file .env.live -f docker-compose.live.yaml up -d --build
cd app && uv run --env-file ../.env.live python ../dev/live-smoke.py   # read-only
```

Docs: `uvx --with mkdocs-material --with 'mkdocs<2' mkdocs serve` (CI builds with `--strict`). User-facing docs live in `docs/`; the README only links there, so document new config and features in `docs/`. `examples/` holds the compose examples embedded in `docs/compose-examples.md`.

Workflows: `publish.yml` runs `./run-tests.sh` and pushes `:<branch>` on every branch push and the versioned tags plus a GitHub release on `v*`; `pages.yml` publishes the docs on pushes to `main`.

## Rules that are easy to break

- **Live tests are pinned to the dev stack** (`localhost:9290` / `:9291`, in `app/tests/live/_client.py`) and must never read their target from the environment: `.env.live` puts a real instance's `KARAKEEP_URL` and key in a developer's shell, and the tests create and delete bookmarks. `test_live_target.py` guards this.
- **Against the live stack, only read.** `dev/live-smoke.py` calls listing and reading tools only; keep it that way.
- **Revoke deletes only a key this server minted** (`key_id` in the grant). Never delete a key the person pasted.
- **Minted keys need unique names** (`key_name()`): Karakeep refuses a second key of the same name with a 500.
- **Every default tool needs a live test**, or an entry with a reason in `_UNTESTED` in `test_coverage.py`.
- **Use `httpx2`, not `httpx`, in the server and the seed.** FastMCP 4 deprecates `httpx` clients in `from_openapi`; plain `httpx` is a dev dependency for the live tests.
- **Never expose `/admin/…`** (`NEVER_EXPOSED`).

## Architecture

`build_server()` is the core. `resolve_spec()` asks `KARAKEEP_URL/api/version` (no login; retried while Karakeep boots, `KARAKEEP_SPEC_WAIT`), downloads `RELEASE_SPEC_URL` for that version from GitHub (Karakeep serves no spec), falls back to the bundled `app/karakeep-api.openapi.json` (`BUNDLED_VERSION`), or uses `KARAKEEP_API_SPEC` (file or URL, no fallback). The spec's paths are relative to `/api/v1`, so `api_client()`'s base URL ends there.

`select_operations()` trims the spec before `FastMCP.from_openapi` sees it:

- `NEVER_EXPOSED` path prefixes are dropped in every configuration.
- `REPLACED_PATHS` (`/assets`, `/assets/{assetId}`) are dropped and replaced by hand-written tools of the same name (`register_asset_tools`: `uploadAsset` multipart, `getAsset` returning `Image`/`File`, capped at `MAX_FILE_BYTES`).
- Toolsets (`toolset_of`: first path segment) not in `MCP_TOOLSETS` / `DEFAULT_TOOLSETS` are dropped; `all` keeps everything, `default` expands to `DEFAULT_TOOLSETS`.
- `PUT` is dropped wherever the path also has `PATCH`.
- `normalize_operation()` flattens a union body (`flatten_union`: createBookmark's `allOf` + `oneOf` of link/text/asset), which FastMCP would cut down to the common fields.

`describe_tool` (the `mcp_component_fn`) clears every generated output schema (204 answers), sets the description (`tool_description`: `METHOD /path`, then `TOOL_GUIDES` or the spec text plus a paging/delete note) and the annotations (`tool_annotations`: from the method, with `NON_DESTRUCTIVE_PUTS` and `OPEN_WORLD` by operation ID). `instructions()` is the server-level guidance, with the web-app link patterns from `KARAKEEP_PUBLIC_URL`. `explain_refusal` (a response hook) turns 401/403 into errors that say what to do. `validate_output=False` because live responses don't always match the spec.

### Auth model

In `token` mode the server holds no secret: `TokenCaptureMiddleware` (pure ASGI) requires an `Authorization` header, else `401`, and stashes it in `_incoming_auth`; `/health` and `/favicon.ico` are open. `KarakeepKeyAuth` reads it (or, with OAuth, `get_access_token().claims["grant"]["api_key"]`) and sends `Authorization: Bearer <key>`.

`MCP_AUTH_MODE` (`token|oauth|both`) picks the gate (`resolve_auth_mode`, `wrap_app`). OAuth, the token gate, spec loading, tool selection and descriptions come from [Sesamcp](https://github.com/Marceltov/sesamcp), pinned by git tag; this server keeps Karakeep's parts: `build_oauth_provider` supplies `login_fields()` (API key with link, path and scopes; email and password collapsed), `check_login` (key checked at `/api/v1/users/me`; password exchanged by tRPC `apiKeys.exchange`), `on_revoke` (tRPC `apiKeys.revoke`, minted keys only) and the theme (`karakeep_theme`: Karakeep's colours and its logo fetched from the instance). In `both`, `verify_static` forwards a non-`kkmcp_` bearer as a raw key. The store is Fernet-encrypted under `/data/oauth` with salt `OAUTH_STORE_SALT` (the first, hand-written server's, so its sign-ins carried over).

### Startup resilience

If the auth configuration is invalid or a pinned spec can't be loaded, `main()` falls back to `build_error_server()`, which completes the MCP handshake but exposes only a `startup_error` tool.

## Test layout

- `app/tests/_fake.py`: the bundled spec, a mock-Karakeep client, and an in-process MCP session helper for the unit tests.
- `test_auth.py`, `test_spec.py`, `test_tools.py`, `test_oauth.py`: unit tests, no network.
- `live/`: against the dev stack; `_client.py` has the pinned target and helpers (`payload`, `find_bookmark`, `mint_key`, `api_keys`).
- `test_coverage.py`, `test_live_target.py`: guards.

## Dev fixture

The dev Karakeep (`docker-compose.yaml`, with Meilisearch for search) is created empty and filled by the one-shot `seed` service running `dev/seed/seed.py`: it signs up `dev@example.com` through Better Auth, mints a key, and creates 3 text bookmarks with tags, a manual and a smart list, and a highlight. The MCP container depends on the seed completing. The credentials are committed dev fixtures; never reuse them.

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A standalone MCP server that turns the [Karakeep](https://karakeep.app) REST API into MCP tools. It runs as a **container sidecar** next to a Karakeep instance, takes the OpenAPI spec of the release that instance runs, and serves the generated tools over streamable **HTTP**. Clients either present their own Karakeep API key in the `Authorization` header (forwarded per request) or sign in through OAuth, with an API key or with email and password that Karakeep exchanges for a key, stored per client.

It has **no code of its own**: the image is [SesaMCP](https://sesamcp.marceltov.de)'s Go service with `config/` in it (ADR 0005, 0006). What the config can't express becomes a feature of SesaMCP, never code here.

## Commands

Development uses `uv` and Docker Compose (at the repo root).

```bash
# Full suite against a fresh, disposable stack (recommended): down -v, build, seed,
# wait for health, pytest, down -v. Falls back to uv's container image without uv.
./run-tests.sh
./run-tests.sh tests/live -q     # extra args pass through to pytest
./run-tests.sh -k asset          # a single test by keyword

# Manual test run . Live tests auto-skip when the stack is down.
uv run pytest

# Seeded dev stack: Karakeep on :9290 (dev@example.com / karakeep-mcp), MCP on :9291.
docker compose up -d --build     # rebuild after any change under config/
docker compose down -v           # reset: the instance lives in volumes

# Live stack: only the MCP, against a REAL Karakeep (see .env.live.example), on :9292.
docker compose --env-file .env.live -f docker-compose.live.yaml up -d --build
uv run --env-file .env.live python dev/live-smoke.py   # read-only
```

Docs: `uvx --with mkdocs-material --with 'mkdocs<2' mkdocs serve` (CI builds with `--strict`). User-facing docs live in `docs/`; the README only links there, so document new config and features in `docs/`. `examples/` holds the compose examples embedded in `docs/compose-examples.md`.

Workflows: `publish.yml` runs `./run-tests.sh` and pushes `:<branch>` on every branch push and the versioned tags plus a GitHub release on `v*`; `pages.yml` publishes the docs on pushes to `main`.

## Rules that are easy to break

- **Live tests are pinned to the dev stack** (`localhost:9290` / `:9291`, in `tests/live/_client.py`) and must never read their target from the environment: `.env.live` puts a real instance's `KARAKEEP_URL` and key in a developer's shell, and the tests create and delete bookmarks. `test_live_target.py` guards this.
- **Against the live stack, only read.** `dev/live-smoke.py` calls listing and reading tools only; keep it that way.
- **Revoke deletes only a key this server minted** (`key_id` in the grant). Never delete a key the person pasted.
- **Minted keys need unique names** (`{random}` in the config): Karakeep refuses a second key of the same name with a 500.
- **Every default tool needs a live test**, or an entry with a reason in `_UNTESTED` in `test_coverage.py`.
- **Never expose `/admin/…`** (`openapi.never_exposed`).
- **The image has no shell, Python or curl** (SesaMCP's Go service, `FROM scratch`): no `RUN` in the Dockerfile, no healthcheck or command of ours that needs one. The seed runs in uv's image. Check a config change with `docker run --rm -v $PWD/config:/c:ro -e KARAKEEP_URL=http://k ghcr.io/marceltov/sesamcp:<tag> sesamcp check /c/sesamcp.yaml`.
- **The unit tests run SesaMCP's Python package, the image its Go service.** Keep `sesamcp` in `pyproject.toml` at the image's version; only the live tests run the image.

## Layout

- `config/sesamcp.yaml`: the server. Where the spec comes from, the toolsets, guides and hints, the sign-in (a pasted key is checked at `/api/v1/users/me`, a password is traded at tRPC `apiKeys.exchange`), the revoke, the theme and the instructions.
- `config/karakeep-api.openapi.json`: the spec used when the running release's can't be downloaded. `config/logo.svg`: Karakeep's logo, from its repository (AGPL-3.0).
- `tests/kit.py`: the app, built by SesaMCP's Python package from the same config, with a stand-in for Karakeep. `test_tools.py`, `test_sign_in.py`: no network.
- `tests/live/`: against the dev stack; `_client.py` has the pinned target. `test_coverage.py`, `test_live_target.py`: guards.

## Dev fixture

The dev Karakeep (`docker-compose.yaml`, with Meilisearch for search) is created empty and filled by the one-shot `seed` service running `dev/seed/seed.py`: it signs up `dev@example.com` through Better Auth, mints a key, and creates 3 text bookmarks with tags, a manual and a smart list, and a highlight. The MCP container depends on the seed completing. The credentials are committed dev fixtures; never reuse them.

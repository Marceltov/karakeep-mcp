---
status: accepted
date: 2026-12-07
decision-makers: Marcel Bruckner
---

# On SesaMCP's Go service

Replaces the version in ADR 0005; the rest of it stays.

## Context and Problem Statement

From 0.6.0, SesaMCP's image `ghcr.io/marceltov/sesamcp` is its service in Go: one static binary on an empty image, no shell, no Python, no curl. It reads the same config file and the same environment as the Python service, and keeps its sign-in store apart, in `SESAMCP_DATA/go`. The Python image used about 80 MiB per instance, the Go one 3 to 21 MiB. Up to 0.5 the image was the Python service, and the tests ran the config through the Python package of the same version.

## Decision Outcome

The image is `FROM ghcr.io/marceltov/sesamcp:0.6.0`, still `config/` and nothing else. Nothing in the repository runs inside it but `sesamcp`:

- The dev stack's `seed` ran `python /seed/seed.py` in the MCP image. It runs in uv's image now (`uv run --script`), with its one dependency declared in the script.
- The image brings its own `HEALTHCHECK` (`sesamcp healthcheck`); there is none of ours to change.
- `sesamcp check config/sesamcp.yaml` in the image accepts the config: no `openapi.headers` `match` patterns, so RE2 changes nothing.

The unit tests stay on the Python package, now `sesamcp==0.6.0` from PyPI: they build the app from the config with a stand-in for Karakeep, which the Go binary can't be given. They check the config against the contract both services share. The service that is shipped, the Go one, is what the live tests run against: `run-tests.sh` builds the image and calls every default tool, both sign-ins, refresh and revoke through it.

### Consequences

- Good: an instance takes a few MiB instead of about 80; started with the bundled spec, idle, it used 5 MiB.
- Good: no shell in the image, nothing to run in it but the service.
- Bad: everyone connects again, once. The Go service does not read the Python one's store; a client that registers itself only needs a reconnect. Keys made from a password under 0.2 stay in the person's Karakeep (the new server doesn't know them, so disconnecting doesn't delete them): delete them under *Settings → API keys*.
- Bad: the unit tests run the Python service, the image the Go one. A difference between the two shows only in the live tests.
- Neutral: OpenAPI mode has no MCP sessions: every request stands alone, without an `Mcp-Session-Id`. MCP clients need nothing else.

### Confirmation

On SesaMCP 0.6.0: `sesamcp check` in the image accepts the config; the built image, started without a reachable Karakeep, falls back to the bundled spec and answers `/health` with `ok`; 43 unit tests on the Python package and the whole suite (60) against a throwaway Karakeep 0.35.0 with the Go image.

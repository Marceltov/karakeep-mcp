---
status: accepted
date: 2026-11-29
decision-makers: Marcel Bruckner
---

# Runs on Sesamcp, under the AGPL

## Context and Problem Statement

karakeep-mcp, paperless-ngx-mcp and invoiceninja-mcp each carried the same frame: loading the spec, picking the operations, describing the tools, sending the person's credential on every call, the token gate, the error server, and the sign-in from mcp-login-oauth. Sesamcp is that frame as one library and service, licensed AGPL-3.0 with a commercial licence beside it. Should this server use it, and under which licence?

## Decision Outcome

It runs on Sesamcp 0.1.2 and is licensed AGPL-3.0 (it was MIT).

`app/server.py` keeps what is Karakeep's: the release spec URL and its version check, the toolsets, guides and hint sets, the asset tools, the sign-in that checks a key or mints one through tRPC, and the theme. Everything else is Sesamcp's (`sesamcp.server.build_server`, `sesamcp.tools.*`, `sesamcp.signin`). The module went from 1000 to about 560 lines. The names the tests use (`resolve_spec`, `KarakeepKeyAuth`, `wrap_app`, …) stay, as thin wrappers.

The token prefix `kkmcp_` and the store salt stay, so existing sign-ins keep working.

### Consequences

- Good: a fix to the frame lands in every server at once; moving here found two (a DELETE that only detaches no longer says it "cannot be undone"; a 403 says where to widen the key: *Settings, API keys*), fixed in Sesamcp 0.1.1.
- Good: the client's own headers can't reach Karakeep (Sesamcp sets `forward_client_headers=False` as well as replacing `Authorization`).
- Neutral: the 401 text is Sesamcp's ("revoked or expired") instead of "revoked or deleted".
- Bad: an AGPL server can't be embedded in a closed product without the commercial licence. For a self-hosted bridge to one's own Karakeep that costs nothing.
- The spec tests now drive Sesamcp's download through a transport instead of patching `httpx2.get`.

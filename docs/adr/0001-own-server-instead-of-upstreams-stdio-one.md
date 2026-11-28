---
status: accepted
date: 2026-11-27
decision-makers: Marcel Bruckner
---

# Our own server, not upstream's stdio one

## Context and Problem Statement

A household runs one Karakeep with an account per person and wants Claude (claude.ai, the Claude apps, Claude Code) to use it, each person with their own bookmarks. claude.ai reaches an MCP server only over HTTP, with an OAuth login.

Karakeep ships an MCP server (`ghcr.io/karakeep-app/karakeep-mcp`, `apps/mcp` in karakeep-app/karakeep). It speaks only stdio (`serveStdio(createMcpServer)`) and builds one Karakeep client at start-up from `KARAKEEP_API_KEY`, so one process is one Karakeep user, and nothing on a request can change that.

## Considered Options

1. Upstream's server behind an HTTP bridge with one fixed key and a login in front.
2. Upstream's server behind a bridge that starts one process per session, with that session's key.
3. Our own FastMCP server on Karakeep's REST API, with mcp-login-oauth as the login.

## Decision Outcome

Option 3. Each login's grant is the person's Karakeep API key (pasted, or created by Karakeep's `apiKeys.exchange` from email and password); every tool calls `/api/v1` with it. The tools are generated from Karakeep's OpenAPI spec and named after its operation IDs ([ADR 0002](0002-tools-generated-from-the-releases-spec.md)).

Option 1 lets everyone who can sign in act as the one key's owner. Option 2 needs a bridge of our own that spawns and reaps a Node process per session; that is our own code too, and a process per person costs more memory than one Python server.

### Consequences

- Good: each person sees only their own bookmarks, and Karakeep, not this server, decides that.
- Good: the server instructions can say how to search, page and link into the web app, which a wrapped stdio server leaves to upstream.
- Good: one small process for every user (about 77 MiB idle).
- Neutral: a new endpoint reaches Claude with Karakeep's release, as with upstream's server, because the tools come from the running release's spec ([ADR 0002](0002-tools-generated-from-the-releases-spec.md)).
- Bad: the email-and-password login depends on `apiKeys.exchange`, a tRPC endpoint that is not part of Karakeep's documented REST API and may change with any release.

---
hide:
  - toc
---

# How it works

The Karakeep MCP server takes the OpenAPI spec of the Karakeep release you run, turns its operations into MCP tools, and forwards each call to Karakeep with the signed-in person's API key: the one the client sent, or, with OAuth, the one kept for that person at login.

```mermaid
--8<-- "docs/diagrams/architecture.mmd"
```

It runs as a container sidecar and talks to Karakeep over the internal Docker network or the LAN. Clients reach it through a TLS-terminating reverse proxy or directly over a trusted LAN.

## Tools from the OpenAPI spec

```mermaid
sequenceDiagram
  autonumber
  actor O as Container runtime
  box rgba(76, 165, 62, 0.1)
    participant M as Karakeep MCP server
  end
  participant K as Karakeep
  participant G as GitHub
  O->>M: Start
  M->>K: GET /api/version
  Note over M,K: Retried while Karakeep boots,<br>up to KARAKEEP_SPEC_WAIT seconds
  K-->>M: {"version": "0.35.0"}
  M->>G: The spec at release tag v0.35.0
  G-->>M: OpenAPI spec, 55 operations
  M->>M: Keep the enabled toolsets,<br>drop admin and the backup download
  M->>M: Flatten createBookmark's union body
  M->>M: from_openapi → 38 tools<br>+ 2 written by hand
  Note over M: Version or spec unavailable:<br>use the bundled snapshot.
  M->>M: Serve /mcp behind the<br>auth-mode gate
```

The trimming is what makes the result usable:

- **Toolsets.** Only the operations under the enabled path prefixes are kept, see [Tools](tools.md#toolsets).
- **Never tools.** Server administration (`/admin/…`) and the backup download are dropped in every configuration.
- **`PUT` next to `PATCH`** is dropped: the partial update does the same job.
- **One repair.** `createBookmark` takes a body that is a union of link, text and asset bookmarks; FastMCP would keep only the fields they share and lose `type`, `url` and `text`. The server merges the variants into one object before generating the tool, and the `type` parameter says which fields each value needs.
- **Output schemas are cleared.** Karakeep answers some calls with an empty body; a declared schema would make strict clients reject calls that succeeded.

Two operations need real code and are replaced by hand-written tools of the same name: the multipart upload (`uploadAsset`) and the download of an asset's file (`getAsset`), which comes back as an image or a file.

A refused call comes back as an error that says what to do: a `403` names the missing scope and where to add it, a `401` says to sign in again.

## API key

The client's key passes through unchanged; the server stores nothing.

```mermaid
sequenceDiagram
  autonumber
  participant C as MCP client
  box rgba(76, 165, 62, 0.1)
    participant M as Karakeep MCP server
  end
  participant K as Karakeep
  C->>M: tools/call<br>Authorization: Bearer <API key>
  M->>K: REST call<br>Authorization: Bearer <API key>
  K-->>M: JSON, as that person
  M-->>C: Tool result
```

## OAuth

```mermaid
sequenceDiagram
  autonumber
  participant C as MCP client
  actor P as Person
  box rgba(76, 165, 62, 0.1)
    participant M as Karakeep MCP server
  end
  participant K as Karakeep
  C->>M: Register, authorize
  M-->>P: Login page in Karakeep's look
  alt API key
    P->>M: Paste the key
    M->>K: GET /api/v1/users/me
  else Email and password
    P->>M: Email and password
    M->>K: apiKeys.exchange<br>(a new key "Claude, <date>")
  end
  K-->>M: OK, or why not
  M->>M: Keep the key, encrypted (/data/oauth)
  M-->>C: Authorization code → access and refresh tokens (kkmcp_…)
  C->>M: tools/call with the access token
  M->>K: REST call with the kept key
```

Disconnecting (revoking the refresh token) drops the server's tokens and, for a key made from the password, deletes that key in Karakeep. A pasted key is left alone. The OAuth machinery (registration, PKCE, rotation, the pages) is [mcp-login-oauth](https://github.com/Marceltov/mcp-login-oauth).

## Startup errors and health

A configuration the server can't start with (an invalid `MCP_AUTH_MODE`, OAuth without its variables, a pinned spec that can't be read) doesn't crash the container: it serves a single `startup_error` tool that explains what is wrong, so the client shows the reason. `GET /health` answers `ok` without authentication, for container health checks.

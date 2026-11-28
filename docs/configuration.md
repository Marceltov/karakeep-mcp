# Configuration

All configuration is through environment variables, so the server runs cleanly as a sidecar. The [compose examples](compose-examples.md) keep them in an env file next to the compose file.

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `KARAKEEP_URL` | `http://karakeep:3000` | Base URL of Karakeep, as this container reaches it. |
| `KARAKEEP_PUBLIC_URL` | *(= `KARAKEEP_URL`)* | Karakeep's address in a browser. The links Claude gives you, the login page's *Open Karakeep* link, the logo and the connector icon use it. |
| `MCP_TOOLSETS` | *(unset = defaults)* | Comma-separated toolsets to expose, or `all`. `default` stands for the default toolsets, so `default,feeds` adds to them. See [Tools](tools.md#toolsets). |
| `KARAKEEP_API_SPEC` | *(unset = the running release's)* | Pin the OpenAPI spec to a file path or URL. See [The OpenAPI spec](#the-openapi-spec). |
| `KARAKEEP_SPEC_WAIT` | `60` | Seconds to wait for Karakeep to answer at startup. |
| `MCP_HOST` | `0.0.0.0` | Interface the MCP server binds to. |
| `MCP_PORT` | `8081` | Port the MCP server listens on. |
| `MCP_PATH` | `/mcp` | HTTP path the MCP endpoint is served at. |
| `MCP_ALLOWED_HOSTS` | *(unset = any)* | Comma-separated `Host` allowlist (DNS-rebinding protection). See [Security](security.md#host-allowlist). |
| `MCP_AUTH_MODE` | *(unset = automatic)* | Usually leave unset: setting `MCP_BASE_URL` and `MCP_OAUTH_SECRET` turns on OAuth next to API keys (`both`), otherwise the server accepts API keys only (`token`). Set `oauth` to reject raw API keys. See [Choosing a mode](#choosing-a-mode). |
| `MCP_BASE_URL` | *(unset)* | Public URL clients reach this server at, e.g. `https://karakeep-mcp.example.com`. The OAuth issuer: must be HTTPS (plain `http` only for `localhost`). Required for `oauth` and `both`. |
| `MCP_OAUTH_SECRET` | *(unset)* | Encrypts the OAuth store at `/data/oauth` (mount a volume at `/data`). Required for `oauth` and `both`; changing it signs every OAuth client out. |

## The OpenAPI spec

Karakeep does not serve its OpenAPI spec; it is in Karakeep's repository, one per release. At startup the server asks your Karakeep for its version (`GET /api/version`, no login needed) and downloads that release's spec from GitHub, so the tools match the version you run:

```
OpenAPI spec: https://raw.githubusercontent.com/karakeep-app/karakeep/v0.35.0/packages/open-api/karakeep-openapi-spec.json
```

- **Karakeep still booting.** Connection errors and `5xx` answers are retried for `KARAKEEP_SPEC_WAIT` seconds, which covers both containers starting together.
- **Download fails** (no internet, a version without a release tag, GitHub down). The server falls back to the snapshot bundled in the image, Karakeep 0.35.0's, and says so in the log. Tools then describe that version.
- **After a Karakeep update.** Restart the Karakeep MCP server to pick up the new spec; it is read once, at startup.
- **Pinning.** Set `KARAKEEP_API_SPEC` to a file (mounted into the container) or a URL to use exactly that spec, for example on a host without internet access. There is no fallback then: a pinned spec that can't be loaded starts the server in the [`startup_error` state](security.md#startup-errors).

## OAuth details

With `MCP_BASE_URL` and `MCP_OAUTH_SECRET` set, clients that support the MCP authorization spec need only the URL. On first connect they open a login page served by this server, in Karakeep's look, which asks for one of:

- **A Karakeep API key**, made under *Settings → API keys → New API key*, with *Full access* or with the scopes *Bookmarks, Lists, Tags, Highlights: Read/write* and *Attachments, User account: Read*. The server checks it against Karakeep and keeps it, encrypted.
- **Your Karakeep email and password**, collapsed below. They go to Karakeep once and are never stored: Karakeep creates an API key named *Claude* and the date in your account, and that key is what is kept. Disconnecting the connector deletes that key again. Accounts that sign in to Karakeep only through single sign-on have no password and use an API key. Karakeep allows ten such sign-ins in fifteen minutes.

A key you pasted is never deleted by the server; revoke it in Karakeep when you no longer need it. Raw API keys in the `Authorization` header keep working in the default `both` mode. Mount a volume at `/data` (see the [compose examples](compose-examples.md)) so sign-ins survive the container being recreated; without it everyone signs in again after an update, and nothing else is lost.

An invalid `MCP_AUTH_MODE`, or an explicit `oauth`/`both` without its variables, starts the server in the [`startup_error` state](security.md#startup-errors).

### Choosing a mode

You rarely need `MCP_AUTH_MODE`. Adding the two OAuth variables is enough to turn OAuth on, and API keys keep working next to it.

Set it explicitly when:

- **The server is open to the internet and you only want OAuth.** In the default `both` mode, any bearer token the server didn't issue is passed to Karakeep as an API key. `oauth` turns that off, so clients can only get in through a sign-in you can revoke on this server.
- **You want a mistake to stop the server.** With `oauth` or `both` set explicitly, a missing `MCP_BASE_URL` or `MCP_OAUTH_SECRET` starts the server in the [`startup_error` state](security.md#startup-errors). When the mode is worked out automatically, the server quietly falls back to key-only and logs a warning.

`token` turns OAuth off without deleting its variables.

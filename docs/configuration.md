# Configuration

All configuration is through environment variables, so the server runs cleanly as a sidecar. The [compose examples](compose-examples.md) keep them in an env file next to the compose file.

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `KARAKEEP_URL` | required | Base URL of Karakeep, as this container reaches it. |
| `KARAKEEP_PUBLIC_URL` | *(= `KARAKEEP_URL`)* | Karakeep's address in a browser. The links Claude gives you, the login page's *Open Karakeep* link, the logo and the connector icon use it. |
| `MCP_TOOLSETS` | *(unset = defaults)* | Comma-separated toolsets to expose, or `all`. `default` stands for the default toolsets, so `default,feeds` adds to them. See [Tools](tools.md#toolsets). |
| `KARAKEEP_SPEC_WAIT` | `60` | Seconds to wait for Karakeep to answer at startup. |
| `MCP_HOST` | `0.0.0.0` | Interface the MCP server binds to. |
| `MCP_PORT` | `8081` | Port the MCP server listens on. |
| `MCP_ALLOWED_HOSTS` | *(unset = any)* | Comma-separated `Host` allowlist (DNS-rebinding protection). See [Security](security.md#host-allowlist). |
| `MCP_BASE_URL` | required | Public URL clients reach this server at, e.g. `https://karakeep-mcp.example.com`. The OAuth issuer: HTTPS, or plain `http` for `localhost`. |
| `MCP_OAUTH_SECRET` | required | Encrypts the OAuth store at `/data/oauth` (mount a volume at `/data`, writable for user 10001). Changing it signs everyone out. |

## The OpenAPI spec

Karakeep does not serve its OpenAPI spec; it is in Karakeep's repository, one per release. At startup the server asks your Karakeep for its version (`GET /api/version`, no login needed) and downloads that release's spec from GitHub, so the tools match the version you run:

```
OpenAPI spec: https://raw.githubusercontent.com/karakeep-app/karakeep/v0.35.0/packages/open-api/karakeep-openapi-spec.json
```

- **Karakeep still booting.** Connection errors and `5xx` answers are retried for `KARAKEEP_SPEC_WAIT` seconds, which covers both containers starting together.
- **Download fails** (no internet, a version without a release tag, GitHub down). The server falls back to the snapshot bundled in the image, Karakeep 0.35.0's, and says so in the log. Tools then describe that version.
- **After a Karakeep update.** Restart the Karakeep MCP server to pick up the new spec; it is read once, at startup.
- **Another spec, other tools, other texts.** Everything but these variables is in [`config/sesamcp.yaml`](https://github.com/Marceltov/karakeep-mcp/blob/main/config/sesamcp.yaml). Mount your own copy at `/config/sesamcp.yaml`; [Sesamcp's documentation](https://sesamcp.marceltov.de/configuration/) explains every key.

## OAuth details

Clients that support the MCP authorization spec need only the URL. On first connect they open a login page served by this server, in Karakeep's look, which asks for one of:

- **A Karakeep API key**, made under *Settings → API keys → New API key*, with *Full access* or with the scopes *Bookmarks, Lists, Tags, Highlights: Read/write* and *Attachments, User account: Read*. The server checks it against Karakeep and keeps it, encrypted.
- **Your Karakeep email and password**, collapsed below. They go to Karakeep once and are never stored: Karakeep creates an API key named after the connecting app and the date in your account, and that key is what is kept. Disconnecting the connector deletes that key again. Accounts that sign in to Karakeep only through single sign-on have no password and use an API key. Karakeep allows ten such sign-ins in fifteen minutes.

A key you pasted is never deleted by the server; revoke it in Karakeep when you no longer need it. Raw API keys in the `Authorization` header work next to it. Mount a volume at `/data` (see the [compose examples](compose-examples.md)) so sign-ins survive the container being recreated; without it everyone signs in again after an update, and nothing else is lost.

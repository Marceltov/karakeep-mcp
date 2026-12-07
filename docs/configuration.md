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
| `MCP_PROXY_HOPS` | `1` | How many reverse proxies stand in front of the server (1 to 9). Wrong sign-ins are limited per address, and this says which entry of `X-Forwarded-For` is the client's. A number that is probably too low is warned about once in the log. |
| `MCP_BASE_URL` | required | Public URL clients reach this server at, e.g. `https://karakeep-mcp.example.com`. The OAuth issuer: HTTPS, or plain `http` for `localhost`. |
| `MCP_OAUTH_SECRET` | required | Encrypts the OAuth store at `/data/oauth` (mount a volume at `/data`, writable for user 10001). Changing it signs everyone out. |

## The OpenAPI spec

Karakeep does not serve its OpenAPI spec; it is in Karakeep's repository, one per release. At startup the server asks your Karakeep for its version (`GET /api/version`, no login needed) and downloads that release's spec from GitHub, so the tools match the version you run:

```
OpenAPI spec: https://raw.githubusercontent.com
```

The log names only the host of a URL, never the whole URL.

- **Karakeep still booting.** Connection errors and `5xx` answers are retried for `KARAKEEP_SPEC_WAIT` seconds, which covers both containers starting together.
- **Download fails** (no internet, a version without a release tag, GitHub down). The server falls back to the snapshot bundled in the image, Karakeep 0.35.0's, and says so in the log. Tools then describe that version.
- **After a Karakeep update.** Restart the Karakeep MCP server to pick up the new spec; it is read once, at startup.
- **Another spec, other tools, other texts.** Everything but these variables is in [`config/sesamcp.yaml`](https://github.com/Marceltov/karakeep-mcp/blob/main/config/sesamcp.yaml). Mount your own copy at `/config/sesamcp.yaml`; [SesaMCP's documentation](https://sesamcp.marceltov.de/configuration/) explains every key.

## OAuth details

Clients that support the MCP authorization spec need only the URL. On first connect they open a login page served by this server, in Karakeep's look, which asks for one of:

- **A Karakeep API key**, made under *Settings → API keys → New API key*, with *Full access* or with the scopes *Bookmarks, Lists, Tags, Highlights: Read/write* and *Attachments, User account: Read*. The server checks it against Karakeep and keeps it, encrypted.
- **Your Karakeep email and password**, collapsed below. They go to Karakeep once and are never stored: Karakeep creates an API key named after the connecting app and the date in your account, and that key is what is kept. Disconnecting the connector deletes that key again. Accounts that sign in to Karakeep only through single sign-on have no password and use an API key. Karakeep allows ten such sign-ins in fifteen minutes.

A key you pasted is never deleted by the server; revoke it in Karakeep when you no longer need it. Raw API keys in the `Authorization` header work next to it. Mount a volume at `/data` (see the [compose examples](compose-examples.md)) so sign-ins survive the container being recreated; without it everyone signs in again after an update, and nothing else is lost.

## Upgrading from 0.2

0.3 runs on SesaMCP 0.6.0, whose image is its service in Go (ADR 0006): a few MiB of memory instead of about 80. The environment, the port, the `/data` volume and the user stay. What changes:

- **Everyone connects again, once.** The new server keeps its sign-ins in `/data/oauth/go` and doesn't read the old ones. Claude.ai's connectors and Claude Code only need a *Reconnect*. Keys 0.2 made from a password stay in the person's Karakeep, under *Settings → API keys*; delete them there. Raw API keys sent in the `Authorization` header work unchanged. The old files in `/data/oauth` can be deleted once everyone is back; keeping them lets you return to 0.2 with its sign-ins.
- **No shell, no Python, no curl in the image.** A `healthcheck` of your own that runs `curl` or `python` fails: leave it out (the image has its own) or use `["CMD", "sesamcp", "healthcheck"]`.
- **`LOG_LEVEL`** takes `DEBUG`, `INFO`, `WARNING` (or `WARN`) and `ERROR`.
- **No MCP sessions.** Every request stands alone, without an `Mcp-Session-Id`; MCP clients need nothing else.

## Upgrading from 0.1

0.2 is a different server: [SesaMCP](https://sesamcp.marceltov.de) 0.3.2 with this repository's config (ADR 0005). Before starting it in place of 0.1:

- **The volume.** The server runs as user 10001 (group 999), no longer as root. Give the volume at `/data` that owner, for example `docker run --rm -v <volume>:/data alpine chown -R 10001:999 /data`, or it can't write the store and doesn't start.
- **`MCP_BASE_URL` and `MCP_OAUTH_SECRET` are required.** There is no token-only mode any more; keep the values you have.
- **`MCP_AUTH_MODE`, `MCP_PATH` and `KARAKEEP_API_SPEC` are gone.** The endpoint is always `/mcp`, and raw API keys keep working next to OAuth. Another spec means mounting your own `/config/sesamcp.yaml`.
- **`MCP_PROXY_HOPS`** (new, default 1): set it when more than one reverse proxy stands in front.
- **Everyone connects again.** Sign-ins of 0.1 (tokens starting `kkmcp_`) aren't read by 0.2: a connector keeps showing its tools, but every call says to sign in again until it is reconnected. Keys 0.1 made from a password stay in the person's Karakeep, under *Settings → API keys*, named `Claude, <date> <time> (…)`; delete them there. Raw API keys sent in the `Authorization` header work unchanged.

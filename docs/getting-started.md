# Quick start

You need a running Karakeep and Docker. No checkout, no build.

## 1. Add the Karakeep MCP server to your compose file

One service next to Karakeep, pulling the prebuilt image:

```yaml
services:
  # ... your existing Karakeep service, here called `web` ...

  karakeep-mcp:
    image: ghcr.io/marceltov/karakeep-mcp:latest
    restart: unless-stopped
    environment:
      # Service name and port of Karakeep on the same compose network.
      KARAKEEP_URL: http://web:3000
      # Karakeep's address in a browser, for the links Claude gives you.
      KARAKEEP_PUBLIC_URL: https://karakeep.example.com
      # OAuth, for claude.ai and the Claude apps (see step 2).
      MCP_BASE_URL: https://karakeep-mcp.example.com
      MCP_OAUTH_SECRET: ${KARAKEEP_MCP_OAUTH_SECRET}
    volumes:
      - karakeep-mcp:/data
    ports:
      - "8081:8081"

volumes:
  karakeep-mcp:
```

```bash
docker compose up -d karakeep-mcp
docker compose logs karakeep-mcp | head
```

The log names the spec it generated the tools from, for example `OpenAPI spec: https://raw.githubusercontent.com/karakeep-app/karakeep/v0.35.0/…`: the server asked your Karakeep for its version and took that release's spec. More variants are in the [compose examples](compose-examples.md); every setting is in [Configuration](configuration.md).

`MCP_OAUTH_SECRET` encrypts the sign-ins the server keeps; make one with `openssl rand -base64 32` and keep it in your password manager.

## 2. Make it reachable

On a network you trust, `http://<host>:8081/mcp` with an API key in the `Authorization` header is enough. For claude.ai, the Claude apps and anything outside your LAN, put it behind a reverse proxy with TLS, on its own host name: see [Reverse proxy and TLS](reverse-proxy.md). OAuth needs that HTTPS address as `MCP_BASE_URL`.

## 3. Connect your MCP client

- [Claude.ai](claude-ai.md) (and with it the desktop and mobile apps): a custom connector with the URL `https://karakeep-mcp.example.com/mcp`.
- [Claude Code](claude-code.md): `claude mcp add karakeep --scope user --transport http https://karakeep-mcp.example.com/mcp`, then `/mcp` to sign in.

Signing in asks for a **Karakeep API key** (Karakeep → *Settings → API keys → New API key*), or your Karakeep email and password, which create a key for you.

## Next steps

- [Tools](tools.md): what is on by default, and how to add feeds and backups.
- [Security](security.md): what the server keeps, and what the tools can't do.

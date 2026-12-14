<h1 align="center"><a href="https://github.com/Marceltov/karakeep-mcp">Karakeep MCP server</a></h1>

<p align="center">
  <a href="https://karakeep-mcp.marceltov.de/">
    <img alt="Documentation" src="https://img.shields.io/badge/docs-karakeep--mcp.marceltov.de-2f7a27">
  </a>
  <a href="https://github.com/Marceltov/karakeep-mcp/pkgs/container/karakeep-mcp">
    <img alt="GHCR image" src="https://img.shields.io/github/v/release/Marceltov/karakeep-mcp?logo=docker&logoColor=white&label=ghcr.io%2Fmarceltov%2Fkarakeep-mcp&color=2496ED">
  </a>
  <a href="LICENSE">
    <img alt="License: AGPL-3.0" src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg">
  </a>
</p>

A standalone [MCP](https://modelcontextprotocol.io) server that exposes the
[Karakeep](https://karakeep.app) REST API as MCP tools, each person signed in as
themselves. It runs as a **container sidecar** next to your Karakeep. At startup it asks
Karakeep for its version, takes that release's OpenAPI spec and turns it into tools
with `FastMCP.from_openapi`, so they match the version you run: by default the
**40 tools** for bookmarks, lists, tags, highlights, assets and the account
(`searchBookmarks`, `createBookmark`, `attachTagsToBookmark`, `getListBookmarks`, …),
or 50 with `MCP_TOOLSETS=all`. A client sees about 16 of them: `search_tools` and three call
tools find and run the rest ([discovery](https://karakeep-mcp.marceltov.de/tools/#discovery)). It is served over streamable **HTTP**, so any MCP client
connects to it by URL, with a Karakeep API key or an OAuth login.

It is built after [paperless-ngx-mcp](https://github.com/Marceltov/paperless-ngx-mcp)
and shares its design.

## Documentation

**Full documentation: [karakeep-mcp.marceltov.de](https://karakeep-mcp.marceltov.de/)**

- [Quick start](https://karakeep-mcp.marceltov.de/getting-started/): add the container, connect a client
- [Connect a client](https://karakeep-mcp.marceltov.de/connecting/): OAuth or API key, Claude.ai, Claude Code
- [Tools](https://karakeep-mcp.marceltov.de/tools/): the default toolsets and how to change them
- [Configuration](https://karakeep-mcp.marceltov.de/configuration/), [reverse proxy and TLS](https://karakeep-mcp.marceltov.de/reverse-proxy/) and [security](https://karakeep-mcp.marceltov.de/security/)
- [How it works](https://karakeep-mcp.marceltov.de/how-it-works/): architecture and request flows

## Quick start

Add the service next to your Karakeep in `docker-compose.yaml`:

```yaml
  karakeep-mcp:
    image: ghcr.io/marceltov/karakeep-mcp:latest
    restart: unless-stopped
    environment:
      KARAKEEP_URL: http://web:3000
      KARAKEEP_PUBLIC_URL: https://karakeep.example.com
      MCP_BASE_URL: https://karakeep-mcp.example.com
      MCP_OAUTH_SECRET: ${KARAKEEP_MCP_OAUTH_SECRET}
    volumes:
      - karakeep-mcp:/data
    ports:
      - "8081:8081"
```

Then connect, for example Claude Code:

```bash
claude mcp add karakeep --scope user --transport http https://karakeep-mcp.example.com/mcp
```

and run `/mcp` to sign in with a Karakeep API key. See [Connect a client](https://karakeep-mcp.marceltov.de/connecting/) for claude.ai.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): a seeded dev stack, `./run-tests.sh`, and a live stack against your own Karakeep.

## License

[AGPL-3.0](LICENSE). Runs on [SesaMCP](https://github.com/Marceltov/sesamcp), the sign-in and the OpenAPI-to-tools frame it shares with the other servers.

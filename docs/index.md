---
hide:
  - toc
---

<div class="tm-hero" markdown>

# Your Karakeep, as tools for Claude

<p class="tm-hero__lead">The Karakeep MCP server runs next to your Karakeep and turns your AI assistant into a front end for your bookmarks: ask Claude on your phone, desktop or claude.ai, or any other MCP client, to find, read, save, tag and file them, through Karakeep's REST API, each person as themselves.</p>

[Set it up](getting-started.md){ .md-button .md-button--primary } [Connect a client](connecting.md){ .md-button }

</div>

Once the container is reachable, connecting Claude Code from any machine takes one command, then `/mcp` to sign in with a Karakeep API key:

```bash
claude mcp add karakeep --scope user --transport http \
  https://karakeep-mcp.example.com/mcp
```

## What it does

- **Your assistant becomes the front end.** Instead of opening Karakeep, you ask: "what did I save about sourdough?", "put everything tagged #rust into Read later", "save this link and tag it travel". Claude searches, reads and files the bookmarks for you.
- **Each person as themselves.** Everyone signs in with their own Karakeep API key (or email and password), so Claude sees exactly the bookmarks that person sees in Karakeep.
- **Always matches your Karakeep version.** The tools are generated at startup from the OpenAPI spec of the Karakeep release you run, not from a list frozen into the image. Update Karakeep, restart the sidecar, and new fields and endpoints are there.
- **A toolset sized for an assistant.** By default the 40 tools for bookmarks, lists, tags, highlights, assets and the account; feeds and backups stay off until you [turn them on](tools.md), server administration is never a tool.
- **Works from any device.** Served over HTTP, so Claude on your laptop, phone or the web reaches it through a reverse proxy, and app clients sign in with OAuth.
- **Runs as a sidecar.** One small container next to Karakeep.

```mermaid
--8<-- "docs/diagrams/architecture.mmd"
```

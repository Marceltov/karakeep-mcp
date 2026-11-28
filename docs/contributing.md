# Contributing

The repository has a ready-to-run development stack: a throwaway Karakeep seeded with sample bookmarks, plus the MCP server built from local source.

```bash
git clone https://github.com/Marceltov/karakeep-mcp.git
cd karakeep-mcp
docker compose up -d --build
curl http://localhost:9291/health   # -> ok
```

- Karakeep: <http://localhost:9290>, `dev@example.com`, password `karakeep-mcp`
- MCP: `http://localhost:9291/mcp`, with OAuth on

Both are dev-only fixtures. The instance lives in Docker volumes; `docker compose down -v` throws it away, and the next `up` seeds a fresh one.

Run the tests against a clean stack with:

```bash
./run-tests.sh
```

To try a change on real data, there is a second stack that runs only the MCP server against a Karakeep you already have. See [CONTRIBUTING.md](https://github.com/Marceltov/karakeep-mcp/blob/main/CONTRIBUTING.md) for that, the seed data and the test layout.

This documentation is built from [`docs/`](https://github.com/Marceltov/karakeep-mcp/tree/main/docs) with Material for MkDocs. Preview it locally with:

```bash
uvx --with mkdocs-material --with 'mkdocs<2' mkdocs serve
```

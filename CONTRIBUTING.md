# Contributing

Everything runs in Docker; `uv` runs the tests. There are two development stacks.

## The seeded dev stack

A throwaway Karakeep with sample data, plus the MCP server built from local source. Use it for anything that writes.

```bash
docker compose up -d --build        # rebuild after any change under config/
curl http://localhost:9291/health   # -> ok
```

| | URL | Credentials |
| - | --- | ----------- |
| Karakeep | <http://localhost:9290> | `dev@example.com` / `karakeep-mcp` |
| MCP server | `http://localhost:9291/mcp` | an API key of that account, or the OAuth login |

These are **committed dev fixtures** for the disposable instance. Never reuse them anywhere real.

Connect Claude Code to it with OAuth:

```bash
claude mcp add karakeep-dev --transport http http://localhost:9291/mcp
```

### The seed

On first start the one-shot `seed` service runs [`dev/seed/seed.py`](dev/seed/seed.py) in uv's image (the MCP image has no Python). It signs up the dev account (the first account becomes the instance's admin), mints an API key from its password, and creates three text bookmarks with tags, a manual list *Read later*, a smart list *Recipes* (`#recipes`) and a highlight. The MCP container starts only after the seed has finished, so a healthy MCP means a seeded Karakeep.

The seed skips an instance where the account exists. To get back to the pristine state, throw the volumes away:

```bash
docker compose down -v && docker compose up -d --build
```

## The live stack

Only the MCP server, built from local source, against a Karakeep you already run, to try a change on real data:

```bash
cp .env.live.example .env.live      # set KARAKEEP_URL, and KARAKEEP_API_KEY for the smoke test
docker compose --env-file .env.live -f docker-compose.live.yaml up -d --build
uv run --env-file .env.live python dev/live-smoke.py
```

The smoke test calls reading tools only. Tools called through this stack by hand change real bookmarks.

## Tests

```bash
./run-tests.sh            # fresh stack, the whole suite, teardown
uv run pytest   # against whatever is running; live tests skip without the stack
```

- Unit tests (`tests/test_*.py`) run the config in SesaMCP's Python package against a mock Karakeep and need no network. The image is SesaMCP's Go service: only the live tests run it.
- Live tests (`tests/live/`) run against the dev stack. Every default tool needs one, or an entry with a reason in `_UNTESTED` in `test_coverage.py`.
- The live tests' target is pinned to the dev stack and never read from the environment (`test_live_target.py`).

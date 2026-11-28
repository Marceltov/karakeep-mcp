# Connect a client

## Choosing an auth method

| Method | Best for | How the client authenticates |
| ------ | -------- | ---------------------------- |
| **OAuth** | Remote access and app clients (claude.ai, Claude desktop and mobile, IDEs, anything that can open a browser) | Only the URL is configured. On first connect a browser page asks once for a Karakeep API key, or your email and password. Nothing secret is pasted into client config. |
| **API key** | Headless clients (scripts, CI, agents with no browser) and the local network | A Karakeep API key goes in the `Authorization: Bearer …` header on every request. |

Both work side by side in the default `both` mode once OAuth is configured (`MCP_BASE_URL` and `MCP_OAUTH_SECRET`, see [OAuth details](configuration.md#oauth-details)). Without those variables the server accepts API keys only. OAuth needs an **HTTPS** public URL (plain `http` only for `localhost`), so it goes with a [reverse proxy](reverse-proxy.md). An API key over plain HTTP is for networks you trust.

Either way the client acts as **you** in Karakeep: it sees and can change what you can, within the scopes of your API key.

## Pick your client

- [Claude.ai](claude-ai.md): a custom connector on the web, which the desktop and mobile apps then use too. OAuth only.
- [Claude Code](claude-code.md): one `claude mcp add` command, with OAuth or an API key.

Any other MCP client that speaks streamable HTTP works the same way: give it the `/mcp` URL, and either let it run the OAuth login or set the `Authorization` header.

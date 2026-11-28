# Claude Code

## OAuth

```bash
claude mcp add karakeep --scope user --transport http \
  https://karakeep-mcp.example.com/mcp
```

Then run `/mcp` in Claude Code, pick `karakeep` and authenticate: a browser opens the login page, where you paste a Karakeep API key or enter your email and password.

## API key

On a network you trust, or for a headless client, send a Karakeep API key with every request instead (*Settings → API keys → New API key* in Karakeep):

```bash
claude mcp add karakeep --scope user --transport http \
  http://192.168.1.50:8081/mcp \
  --header "Authorization: Bearer <API key>"
```

The key ends up in Claude Code's configuration file in plain text. Prefer OAuth where you can, or keep the key in an environment variable:

```bash
claude mcp add karakeep --scope user --transport http \
  http://192.168.1.50:8081/mcp \
  --header 'Authorization: Bearer ${KARAKEEP_API_KEY}'
```

## User or project scope

`--scope user` makes the server available in every project. `--scope project` writes it to the project's `.mcp.json` instead, to share with everyone who works on the repository; use OAuth there, never a key. `.mcp.json` in this repository is an example of that file.

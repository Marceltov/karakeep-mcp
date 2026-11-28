# Compose examples

Both examples keep the settings in an env file next to the compose file; [Configuration](configuration.md) lists every variable.

## In Karakeep's compose file

The Karakeep MCP server as one more service, reaching Karakeep by its service name:

```yaml
--8<-- "examples/same-project/docker-compose.yaml"
```

```ini
--8<-- "examples/same-project/karakeep-mcp.env.example"
```

## As a separate compose project

On another host, or kept apart from Karakeep's own compose file, reaching Karakeep by its address:

```yaml
--8<-- "examples/separate-project/docker-compose.yaml"
```

```ini
--8<-- "examples/separate-project/.env.example"
```

## Turning on OAuth

Set `MCP_BASE_URL` to the HTTPS address clients reach the server at and `MCP_OAUTH_SECRET` to a random value (`openssl rand -base64 32`), and mount a volume at `/data` so sign-ins survive an update. Without those two variables the server accepts API keys only.

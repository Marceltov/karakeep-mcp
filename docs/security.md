# Security

The Karakeep MCP server is a gate in front of Karakeep's API: every call carries a person's own Karakeep API key, and Karakeep decides what that key may do.

## Keys in transit

Use HTTPS between the client and the server (a [reverse proxy](reverse-proxy.md)); OAuth requires it. Plain HTTP with an API key is for networks you trust. Between the server and Karakeep the key travels as `Authorization: Bearer`, on the Docker network or the LAN.

## What the server keeps

For a client that sends an API key, nothing: the key is forwarded per request. For an OAuth sign-in, the store at `/data/oauth` holds per client the person's Karakeep API key and the server's own tokens, encrypted with a key derived from `MCP_OAUTH_SECRET`. Email and password go to Karakeep once and are never stored or logged. Losing the store costs everyone one new sign-in.

## Keys made from a password

Signing in with email and password creates an API key named after the connecting app and the date in that person's Karakeep (*Settings → API keys*), one per sign-in. Disconnecting the connector deletes it. A key the person pasted is never deleted by the server.

## Host allowlist

FastMCP's DNS-rebinding protection is off by default, because the server is meant to be reached by LAN address or a public name and the key is the gate. Set `MCP_ALLOWED_HOSTS` to the names you serve it under to turn it on.

## OAuth secrets

`MCP_OAUTH_SECRET` encrypts the store; keep it in your password manager and the deployment's secret store, never in the compose file. Changing it signs everyone out. Tokens the server issues start with `sesamcp_`, so one that is stale is recognised as the server's and refused, never passed to Karakeep as an API key.

## What the tools can't do

- **Administer the server**: no `/admin/…` operation is a tool, in any configuration.
- **Download a backup**: the ZIP of an account is not a tool.
- **Exceed the key**: a key with limited scopes keeps its limits; the tools report the missing scope.

## Startup errors

A missing variable or a wrong config stops the container with the reason in its log. When no OpenAPI spec can be loaded, the server runs with one `startup_error` tool that explains it. `GET /health` answers `ok` without authentication.

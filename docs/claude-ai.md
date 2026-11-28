# Claude.ai

Claude.ai connects through a custom connector that signs in with [OAuth](connecting.md#choosing-an-auth-method), so the server needs `MCP_BASE_URL` and `MCP_OAUTH_SECRET` set and an HTTPS public URL. A connector you add on the web is also available in the Claude desktop and mobile apps.

!!! warning "Sign in to claude.ai first"

    Make sure you are already signed in to claude.ai before adding the connector. If claude.ai asks you to sign in partway through, it can drop the finished OAuth login, and the connector stays unauthenticated with no tools. Remove that connector and add it again; the second attempt goes straight through.

1. In a new chat, open the **+** menu below the message box and choose *Connectors → Add connector → Add custom connector*. *Settings → Connectors* has the same button.
2. Enter a name (for example `Karakeep`) and the URL `https://karakeep-mcp.example.com/mcp`, then click **Continue**.
3. Claude.ai detects the server's OAuth support. Keep the detected choices, **Sign in now** and **Register automatically**, and click **Add**. No request headers are needed.
4. The login page opens. Paste a Karakeep API key (the page links to *Settings → API keys* in your Karakeep and lists the scopes it needs), or open the section below it and enter your Karakeep email and password. Click **Authorize**; you are sent back to claude.ai.
5. In a chat, open **+ → Connectors** and switch the connector on to use its tools.
6. Check that the tools arrived: open the connector under *Settings → Connectors*. **Tool permissions** should list them (40 with the default [toolsets](tools.md)). If the list is empty, the login didn't finish; see the warning above.

    The same list lets you choose per tool whether Claude may always use it, must ask first, or may never use it, for example asking first for the `delete…` tools.

Removing the connector in claude.ai disconnects it. A key that was made from your password is deleted with it; a key you pasted stays in Karakeep.

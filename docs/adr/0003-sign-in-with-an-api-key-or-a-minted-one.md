---
status: accepted
date: 2026-11-28
decision-makers: Marcel Bruckner
---

# Sign in with an API key, or with email and password that mint one

## Context and Problem Statement

Each person signs in as themselves (ADR 0001). Karakeep's API takes API keys with scopes; accounts that come from single sign-on have no password. claude.ai can't send a static header, so the sign-in is an OAuth login page (mcp-login-oauth). What does that page ask for, and what happens to what it gets?

## Decision Outcome

The page asks first for a **Karakeep API key**, with a link to *Settings → API keys* in that Karakeep, the path *Settings, API keys, New API key* and the scopes the default tools need (*Full access*, or *Bookmarks, Lists, Tags, Highlights: Read/write* and *Attachments, User account: Read*). The key is checked with `GET /api/v1/users/me`; a 403 says which scope is missing. Collapsed below: **email and password**, which `apiKeys.exchange` (tRPC) trades for a new key in that person's account. The grant is `{api_key, key_id}`; `key_id` is set only for a minted key, and revoking the connector deletes that key (`apiKeys.revoke`), never a pasted one.

A minted key is named `Claude, <date> <time> (<4 hex>)`. Karakeep's key names are unique per person: in the first server every key was named `Claude`, so the second password sign-in (a second device, or Claude Code next to claude.ai) failed with Karakeep's 500 `UNIQUE constraint failed: apiKey.name, apiKey.userId`, found by the dev stack's live tests on 2026-11-28.

Static keys in the header keep working in `both` mode and are passed through for Karakeep to judge, as paperless-ngx-mcp does with its tokens.

### Consequences

- Good: no password is stored, and a single-sign-on account signs in with a key.
- Good: a person sees in Karakeep's settings which keys Claude holds, one per device, and a disconnected connector leaves no key behind.
- Bad: `apiKeys.exchange` and `apiKeys.revoke` are tRPC procedures, not Karakeep's documented REST API; a release may change them. The live tests exercise both.

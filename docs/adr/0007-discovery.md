---
status: accepted
date: 2026-12-14
decision-makers: Marcel Bruckner
---

# Discovery: a few tools that find the rest

## Context and Problem Statement

Every tool's name, description and input schema goes to the model with each conversation. With the default toolsets that is 40 tools, before the conversation has started. SesaMCP offers discovery since its ADR 0008: the client lists `search_tools` and one call tool per kind, and finds the operations when it needs them. Should this server use it?

## Decision Drivers

* Context: a connector that is rarely used should cost little in the conversations that don't use it.
* The everyday work (find, read, save, tag and file a bookmark) should stay one call.
* A client must still ask before a tool that destroys.

## Considered Options

* Discovery, with the everyday tools also listed by name (`direct`)
* Discovery without `direct`
* Every tool listed, fewer toolsets

## Decision Outcome

Chosen: **discovery with `direct`**. `config/sesamcp.yaml` sets `discovery: true` and lists 11 operations as tools of their own: searching, listing and reading bookmarks, checking a URL, saving and updating a bookmark, tagging it, adding it to a list, and listing lists and tags. A client sees about 16 tools instead of 40; the other operations are found with `search_tools` and called with `call_read`, `call_write` or `call_destructive`, which take only operations of their kind. SesaMCP goes to 0.7.0, the version that runs discovery for the Invoice Ninja connectors.

### Consequences

* Good, because each conversation carries well under half of the tool definitions.
* Good, because the everyday tools keep their names; deleting goes through `call_destructive`, which a client asks before.
* Bad, because an operation outside `direct` takes one more step (`search_tools`, then a call tool).
* Neutral: someone who wants every tool listed sets `discovery: false` in their own config.

## Pros and Cons of the Options

### Discovery without `direct`

* Good, because the list is shortest (4 tools).
* Bad, because even saving a bookmark would take two steps.

### Every tool listed, fewer toolsets

* Good, because no step is added.
* Bad, because the everyday work spans most of the default toolsets: the gain would be small.

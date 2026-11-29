"""Guard: live tests must only ever target the in-repo throwaway stack.

A developer's shell may carry KARAKEEP_URL / KARAKEEP_API_KEY for a *real*
instance (docker-compose.live.yaml reads exactly those); if the live tests
honored them they would create and delete bookmarks in someone's actual Karakeep.
"""

import importlib

from tests.live import _client


def test_live_tests_ignore_real_instance_env(monkeypatch):
    monkeypatch.setenv("KARAKEEP_URL", "https://real.example")
    monkeypatch.setenv("KARAKEEP_API_KEY", "real-key")
    monkeypatch.setenv("KARAKEEP_MCP_URL", "https://real.example/mcp")
    try:
        client = importlib.reload(_client)
        assert client.MCP_URL == "http://localhost:9291/mcp"
        assert client.KARAKEEP_URL == "http://localhost:9290"
    finally:
        monkeypatch.undo()
        importlib.reload(_client)

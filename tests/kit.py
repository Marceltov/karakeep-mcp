"""The app from the config, by SesaMCP's Python package (the image runs its Go service), with a stand-in for Karakeep."""

import os
from pathlib import Path

import httpx
import httpx2
from sesamcp import testing
from sesamcp.app import build_service_app
from sesamcp.config import Config, load_service_config
from sesamcp.login import build_hooks

CONFIG = Path(__file__).parent.parent / "config"
ENV = {"KARAKEEP_URL": "http://karakeep:3000", "KARAKEEP_PUBLIC_URL": "https://karakeep.example"}


def service(**env):
    return load_service_config(CONFIG / "sesamcp.yaml", {**ENV, **env})


def spec_web(version="0.35.0", found=True, asked=None):
    """Karakeep's version route, and GitHub with that release's spec; `asked` collects the URLs asked for."""
    spec = (CONFIG / "karakeep-api.openapi.json").read_text()

    def answer(request):
        if asked is not None:
            asked.append(str(request.url))
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": version})
        assert request.url.host == "raw.githubusercontent.com"
        return httpx2.Response(200, text=spec) if found else httpx2.Response(404)
    return httpx2.MockTransport(answer)


def app(tmp_path, karakeep=lambda r: httpx2.Response(200, json={}), toolsets="", spec=None):
    config = Config(service=service(), base_url="https://mcp.example", oauth_secret="s")
    return build_service_app(config, tmp_path / "oauth", env={"MCP_TOOLSETS": toolsets},
                             api_transport=httpx2.MockTransport(karakeep), spec_transport=spec or spec_web())


def client(app):
    return testing.client(app, "Bearer ak2_key")


async def tools(app):
    async with client(app) as c:
        return {t.name: t for t in await c.list_tools()}


def hooks(handler):
    return build_hooks(service(), httpx.AsyncClient(transport=httpx.MockTransport(handler)))

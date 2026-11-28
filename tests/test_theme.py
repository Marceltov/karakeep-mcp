import base64

import httpx
import respx

from karakeep_mcp.auth import build_provider
from karakeep_mcp.config import load_settings
from karakeep_mcp.karakeep import KarakeepClient
from karakeep_mcp.theme import DARK, LIGHT, karakeep_theme

URL = "https://karakeep.example"
LOGO = f"{URL}/icons/karakeep-full.svg"
SVG = '<?xml version="1.0"?><svg viewBox="0 0 598 166" xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z"/></svg>'


def settings(tmp_path, **env):
    return load_settings({"KARAKEEP_URL": URL, "DATA_DIR": str(tmp_path), **env})


@respx.mock
def test_logo_comes_from_karakeep_as_a_data_uri(tmp_path):
    respx.get(LOGO).mock(return_value=httpx.Response(200, text=SVG, headers={"content-type": "image/svg+xml"}))
    theme = karakeep_theme(settings(tmp_path))
    assert theme.logo == "data:image/svg+xml;base64," + base64.b64encode(SVG.encode()).decode()
    assert theme.logo_ratio == 598 / 166
    assert (theme.light, theme.dark) == (LIGHT, DARK)


@respx.mock
def test_without_the_logo_the_colours_stay(tmp_path):
    respx.get(LOGO).mock(return_value=httpx.Response(404, text="<html>not found</html>"))
    theme = karakeep_theme(settings(tmp_path))
    assert theme.logo is None and theme.light["accent"] == "#0f172a"


@respx.mock
def test_unreachable_karakeep_does_not_stop_the_server(tmp_path):
    respx.get(LOGO).mock(side_effect=httpx.ConnectError("down"))
    assert karakeep_theme(settings(tmp_path)).logo is None


@respx.mock
def test_the_login_page_is_in_karakeeps_design(tmp_path):
    respx.get(LOGO).mock(return_value=httpx.Response(200, text=SVG))
    s = settings(tmp_path, MCP_BASE_URL="https://mcp.example", MCP_OAUTH_SECRET="s" * 32)
    provider = build_provider(s, KarakeepClient(s))
    assert provider.theme.light == LIGHT and provider.theme.logo

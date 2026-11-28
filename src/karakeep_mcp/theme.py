"""The login page in Karakeep's design: its colours (Karakeep's web app, light and dark), and its logo, taken from the
Karakeep this server fronts, so this repository carries no copy of it."""

import base64
import logging
import re

import httpx
from mcp_login_oauth import PageTheme

from .config import Settings, ssl_context

log = logging.getLogger(__name__)

# Karakeep's own theme variables (apps/web, shadcn slate), as hex. The focus ring is the ink colour, not Karakeep's
# pale ring (#94a3b8, 2.6:1 on white), so it stays visible. Inter when installed; the page loads no web fonts.
_FONT = 'Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif'
LIGHT = {
    "bg": "#f1f5f9",
    "card": "#ffffff",
    "field": "#ffffff",
    "ink": "#020817",
    "muted": "#4c5b70",
    "line": "#e2e8f0",
    "hair": "#e2e8f0",
    "accent": "#0f172a",
    "accent-hover": "#1e293b",
    "on-accent": "#f8fafc",
    "focus": "#0f172a",
    "danger": "#e7000b",
    "danger-bg": "#fef2f2",
    "font": _FONT,
    "font-heading": _FONT,
    "font-eyebrow": _FONT,
    "radius": "8px",
    "radius-sm": "6px",
    "logo-height": "2.5rem",
}
DARK = {
    "bg": "#030303",
    "card": "#121212",
    "field": "#030303",
    "ink": "#f5f5f5",
    "muted": "#a8a8a8",
    "line": "#252525",
    "hair": "#1b1b1b",
    "accent": "#3268f1",
    "accent-hover": "#5683f4",
    "on-accent": "#ffffff",
    "focus": "#3268f1",
    "danger": "#ff6467",
    "danger-bg": "rgba(255,100,103,.1)",
}
_VIEWBOX = re.compile(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"')


def karakeep_theme(settings: Settings, transport: httpx.BaseTransport | None = None) -> PageTheme:
    """Karakeep's colours, and its logo when Karakeep serves it; without the logo the page shows the name."""
    try:
        with httpx.Client(base_url=settings.karakeep_url, verify=ssl_context(settings), timeout=5, transport=transport) as http:
            response = http.get("/icons/karakeep-full.svg")
        size = _VIEWBOX.search(response.text) if response.status_code == 200 and "<svg" in response.text else None
        if size and float(size[2]) > 0:
            logo = "data:image/svg+xml;base64," + base64.b64encode(response.content).decode()
            return PageTheme(light=LIGHT, dark=DARK, logo=logo, logo_ratio=float(size[1]) / float(size[2]))
        log.warning("Karakeep serves no logo at /icons/karakeep-full.svg (%s): the login page shows the name", response.status_code)
    except httpx.HTTPError as e:
        log.warning("Karakeep's logo not loaded (%s): the login page shows the name", e)
    return PageTheme(light=LIGHT, dark=DARK)

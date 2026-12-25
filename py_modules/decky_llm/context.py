"""What the plugin tells the model about the player's setup.

A screenshot alone makes for generic answers: the model has to guess which
game it is looking at, and once it guesses it rarely commits to game-specific
knowledge. So each question carries a short context block -- the running game
(from Steam, via the frontend), the player's playtime in it, and the device and
OS (read here, once).

The block is prepended to the question sent to the provider only; the
transcript shows the question as typed.
"""

from __future__ import annotations

import functools
import os
import re
from typing import Any, Dict, List, Optional

DMI_DIR = "/sys/devices/virtual/dmi/id"
OS_RELEASE = "/etc/os-release"

#: DMI names that do not say what the device is called.
KNOWN_DEVICES = {
    ("valve", "jupiter"): "Valve Steam Deck (LCD)",
    ("valve", "galileo"): "Valve Steam Deck OLED",
}

#: Vendor strings as firmware reports them, and as people say them.
VENDOR_NAMES = {
    "asustek computer inc.": "ASUS",
    "lenovo": "Lenovo",
    "micro-star international co., ltd.": "MSI",
    "gpd": "GPD",
    "ayaneo": "AYANEO",
}

MAX_GAME_NAME = 120


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _dedupe_tokens(product: str) -> str:
    """`ROG Ally X RC72LA RC72LA_RC72LA` -> `ROG Ally X RC72LA`: firmware
    often repeats the model code."""
    seen, kept = set(), []
    for token in product.split():
        parts = [p for p in token.split("_") if p]
        if parts and all(p.lower() in seen for p in parts):
            continue
        seen.update(p.lower() for p in parts)
        kept.append(token)
    return " ".join(kept)


@functools.lru_cache(maxsize=1)
def device_name(dmi_dir: str = DMI_DIR) -> str:
    vendor = _read(os.path.join(dmi_dir, "sys_vendor"))
    product = _read(os.path.join(dmi_dir, "product_name"))
    known = KNOWN_DEVICES.get((vendor.lower(), product.lower()))
    if known:
        return known
    vendor = VENDOR_NAMES.get(vendor.lower(), vendor)
    product = _dedupe_tokens(product)
    if product.lower().startswith(vendor.lower()):
        vendor = ""
    return " ".join(part for part in (vendor, product) if part) or "unknown device"


@functools.lru_cache(maxsize=1)
def os_name(os_release: str = OS_RELEASE) -> str:
    values: Dict[str, str] = {}
    for line in _read(os_release).splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip().strip('"')
    if values.get("PRETTY_NAME"):
        return values["PRETTY_NAME"]
    name = " ".join(v for v in (values.get("NAME"), values.get("VERSION_ID")) if v)
    return name or "Linux"


def _clean_game(game: Any) -> Optional[Dict[str, Any]]:
    """Accept only what we expect from the frontend: a name, maybe an app id
    and playtime. Anything else is dropped rather than echoed to the model."""
    if not isinstance(game, dict):
        return None
    name = game.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    name = re.sub(r"\s+", " ", name).strip()[:MAX_GAME_NAME]
    appid = game.get("appid")
    minutes = game.get("playtimeMinutes")
    return {
        "name": name,
        "appid": appid if isinstance(appid, int) and appid > 0 else None,
        "steam": bool(game.get("steam", True)),
        "minutes": minutes if isinstance(minutes, int) and minutes > 0 else None,
    }


def describe(game: Any, mode: Optional[str] = None) -> str:
    """The context block prepended to a question."""
    lines = ["[Context from the plugin, not typed by the player]"]
    cleaned = _clean_game(game)
    if cleaned:
        line = f"Game: {cleaned['name']}"
        if cleaned["appid"] and cleaned["steam"]:
            line += f" (Steam app {cleaned['appid']})"
        elif not cleaned["steam"]:
            line += " (non-Steam game)"
        lines.append(line)
        if cleaned["minutes"]:
            hours = cleaned["minutes"] / 60
            played = f"{hours:.0f} h" if hours >= 1 else f"{cleaned['minutes']} min"
            lines.append(f"Player's total playtime in this game: {played}")
    else:
        lines.append("Game: unknown (Steam reports no running game)")
    device = f"Device: {device_name()}, {os_name()}"
    if mode:
        device += f", {mode}"
    lines.append(device)
    return "\n".join(lines)


def guide_url_for(game: Any, guides: Any) -> str:
    """This game's guide link from settings, matched case-insensitively."""
    cleaned = _clean_game(game)
    if not cleaned or not isinstance(guides, dict):
        return ""
    wanted = cleaned["name"].casefold()
    for name, url in guides.items():
        if isinstance(name, str) and name.strip().casefold() == wanted and isinstance(url, str):
            return url.strip()
    return ""


def guide_host(url: str) -> str:
    """`https://www.ign.com/wikis/x` -> `ign.com`, for allowed_domains."""
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def describe_lookups(domains: List[str], guide_url: str = "", only: bool = False) -> str:
    """How Claude should use guide lookups, for the context block."""
    sites = ", ".join(domains)
    where = (
        f"You may only use these sites: {sites}."
        if only
        else f"Prefer these sites: {sites}; use another site when it has the better page."
    )
    lines = [
        "Game guides: you can search the web and read pages. Look things up for "
        "game-specific facts you are not sure of -- quest steps, puzzle "
        "solutions, where to go, item and enemy details -- rather than guessing. "
        "Skip lookups when the screenshot and what you know already answer the "
        f"question. {where} If you used pages, end with one short line "
        "'Sources: site, site'.",
    ]
    if guide_url:
        lines.append(f"Guide for this game: {guide_url} -- start there.")
    return "\n".join(lines)


def game_label(game: Any) -> str:
    cleaned = _clean_game(game)
    return cleaned["name"] if cleaned else ""

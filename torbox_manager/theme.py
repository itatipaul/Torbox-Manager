"""Theme palettes and CSS helpers for TorBox Manager."""
from __future__ import annotations

import re

# The base stylesheet is intentionally dark.  Light mode replaces every
# semantic colour token so components keep their existing status semantics.
LIGHT = {
    "bg_app": "#f6f7f9",
    "bg_surface": "#ffffff",
    "bg_raised": "#eceef1",
    "border": "#dde0e4",
    "border_strong": "#c4c9cf",
    "text": "#17191c",
    "text_muted": "#545b65",
    "text_faint": "#6b727c",
    "accent": "#047857",
    "accent_hover": "#065f46",
    "accent_ink": "#ffffff",
    "accent_tint": "rgba(4, 120, 87, 0.12)",
    "info": "#1d4ed8",
    "info_tint": "rgba(29, 78, 216, 0.11)",
    "warn": "#8f5f00",
    "warn_tint": "rgba(143, 95, 0, 0.12)",
    "danger": "#c62828",
    "danger_tint": "rgba(198, 40, 40, 0.10)",
    "violet": "#6d46d6",
    "violet_tint": "rgba(109, 70, 214, 0.11)",
    "olive": "#66661f",
    "olive_tint": "rgba(102, 102, 31, 0.12)",
}

# Darker accent variants maintain readable contrast on light surfaces.
LIGHT_ACCENTS = {
    "green": ("#047857", "#065f46"),
    "blue": ("#1d4ed8", "#1e40af"),
    "purple": ("#6d28d9", "#5b21b6"),
    "orange": ("#a35f00", "#854d0e"),
    "rose": ("#be123c", "#9f1239"),
}

_COLOR_RE = re.compile(r"(@define-color\s+([\w-]+)\s+)[^;]+;")


def light_css(css: str, accent: str | None = None, accent_hover: str | None = None) -> str:
    """Return the application's stylesheet with semantic light-mode colours."""
    palette = dict(LIGHT)
    if accent:
        palette["accent"] = accent
        palette["accent_tint"] = _rgba(accent, 0.12)
    if accent_hover:
        palette["accent_hover"] = accent_hover
    return _COLOR_RE.sub(
        lambda match: f"{match.group(1)}{palette[match.group(2)]};"
        if match.group(2) in palette else match.group(0),
        css,
    )


def _rgba(hex_colour: str, alpha: float) -> str:
    value = hex_colour.lstrip("#")
    red, green, blue = (int(value[index:index + 2], 16) for index in (0, 2, 4))
    return f"rgba({red}, {green}, {blue}, {alpha:.2f})"

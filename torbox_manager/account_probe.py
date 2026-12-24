"""Read-only account data check, shown by the Account page's "Check account data" button.

Collects only field NAMES, types, counts and sizes: never the API key, email, names, hashes, links or other text.
The output is safe to paste into a bug report. It answers two questions the Account card depends on:
which fields/endpoints give AirLock usage and 30-day usage, and what the per-item `airlocked` flag really looks like.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

import requests

from .account_stats import format_size

# Extra GET-only endpoints worth trying (none of them is documented publicly; a 404 simply means "not there").
CANDIDATES: tuple[tuple[str, dict[str, str]], ...] = (
    ("user/stats", {}),
    ("user/stats", {"general": "true", "bandwidth": "true"}),
    ("user/stats", {"bandwidth": "true"}),
    ("user/usage", {}),
    ("user/bandwidth", {}),
    ("user/airlock", {}),
)
LISTS = ("torrents/mylist", "usenet/mylist", "webdl/mylist")
MAX_LINES_PER_ENDPOINT = 40


def describe(value: Any, path: str = "data", out: list[str] | None = None, depth: int = 0) -> list[str]:
    """Shape of a JSON value: names, types, numbers. Text values are reduced to their length."""
    out = [] if out is None else out
    if depth > 5 or len(out) > 400: return out
    if isinstance(value, dict):
        out.append(f"{path}: object ({len(value)} keys)")
        for key, sub in value.items(): describe(sub, f"{path}.{key}", out, depth + 1)
    elif isinstance(value, list):
        out.append(f"{path}: list ({len(value)} items)")
        if value: describe(value[0], f"{path}[0]", out, depth + 1)
    elif isinstance(value, bool) or value is None:
        out.append(f"{path}: {value!r}")
    elif isinstance(value, (int, float)):
        low = path.lower()
        out.append(f"{path}: number" if any(s in low for s in ("id", "hash")) else f"{path}: number = {value}")
    elif isinstance(value, str):
        out.append(f"{path}: text (length {len(value)})")
    return out


def _fetch(client, path: str, params: dict[str, str]):
    try:
        response = client.session.get(f"{client.base_url}/{path}", params=params, timeout=(6, 15))
    except requests.RequestException as exc:
        return None, f"request failed ({type(exc).__name__})"
    try: body = response.json()
    except ValueError: body = None
    return response, body


def _airlock_items(client) -> list[str]:
    lines: list[str] = []
    seen_values: Counter[str] = Counter()
    flagged_sizes: list[int] = []
    total = 0
    airlock_keys: Counter[str] = Counter()
    for path in LISTS:
        try: rows = client._all_pages(path, True)
        except Exception as exc:
            lines.append(f"{path}: could not load ({type(exc).__name__})"); continue
        total += len(rows)
        for row in rows:
            for key, value in row.items():
                if "airlock" in key.lower():
                    airlock_keys[key] += 1
                    seen_values[f"{key}={value!r}"] += 1
                    truthy = value is True or value == 1 or (isinstance(value, str) and value.strip().lower() in {"1", "true", "yes", "on"})
                    if truthy and isinstance(row.get("size"), (int, float)): flagged_sizes.append(int(row["size"]))
    lines.append(f"items loaded: {total}")
    lines.append(f"item fields containing 'airlock': {dict(airlock_keys) or 'none'}")
    lines.append("values seen:" + ("" if seen_values else " none"))
    lines.extend(f"  {value}: {count} item(s)" for value, count in sorted(seen_values.items()))
    lines.append(f"items with a truthy airlock flag: {len(flagged_sizes)}, total size {format_size(sum(flagged_sizes))}")
    if flagged_sizes: lines.append("their sizes: " + ", ".join(format_size(s) for s in sorted(flagged_sizes, reverse=True)[:10]))
    return lines


def _library_windows(client) -> list[str]:
    """30-day totals of the library by each date field, to see which one reproduces TorBox's own 30 Day Usage figure."""
    from datetime import date
    from .account_stats import library_usage_points, window_total
    from .models import DownloadKind, normalize_download
    items = []
    for path, kind in (("torrents/mylist", DownloadKind.TORRENT), ("usenet/mylist", DownloadKind.USENET), ("webdl/mylist", DownloadKind.WEB)):
        try: items.extend(normalize_download(row, kind) for row in client._all_pages(path, True))
        except Exception as exc: return [f"could not load {path} ({type(exc).__name__})"]
    today = date.today()
    lines = [f"library items: {len(items)}; today: {today}"]
    for field in ("created_at", "cached_at", "updated_at"):
        points = library_usage_points(items, field)
        recent = sum(1 for day, _size in points if 0 <= (today - day).days < 30)
        lines.append(f"{field}: on {len(points)} items; last 30 days: {recent} items, {format_size(window_total(points))}")
    return lines


def run_probe(client) -> str:
    out: list[str] = ["TorBox Manager account data check", ""]
    response, body = _fetch(client, "user/me", {"settings": "true", "download_stats": "true"})
    out.append("== user/me")
    if response is None: out.append(str(body))
    else:
        out.append(f"HTTP {response.status_code}")
        data = body.get("data") if isinstance(body, dict) else None
        out.extend(describe(data)[:150] if isinstance(data, (dict, list)) else ["(no data object)"])
    out += ["", "== AirLock flag on your items"] + _airlock_items(client)
    out += ["", "== library totals for the last 30 days, by date field (compare with TorBox's 30 Day Usage)"] + _library_windows(client)
    out += ["", "== other read-only endpoints"]
    for path, params in CANDIDATES:
        label = path + (("?" + "&".join(f"{k}={v}" for k, v in params.items())) if params else "")
        response, body = _fetch(client, path, params)
        if response is None: out.append(f"{label}: {body}"); continue
        out.append(f"{label}: HTTP {response.status_code}")
        if isinstance(body, dict):
            if body.get("error"): out.append(f"  error code: {str(body.get('error'))[:60]}")
            data = body.get("data")
            if isinstance(data, (dict, list)): out.extend("  " + line for line in describe(data)[:MAX_LINES_PER_ENDPOINT])
    out += ["", "Contains no API key, email, names or links."]
    return "\n".join(out)

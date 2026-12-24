"""Pure helpers for the Account card: AirLock usage, size formatting, referral link, usage chart data.

No GTK here, so everything is unit-testable. Sizes use 1024-based steps with GB/TB labels, like TorBox's website.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any
import math

from .models import StatusGroup

GB = 1024 ** 3
TB = 1024 ** 4
# TorBox's AirLock guide: Essential 300 GB, Standard 500 GB, Pro 1 TB, Free none. Keyed by the API plan id.
AIRLOCK_LIMITS = {0: 0, 1: 300 * GB, 2: TB, 3: 500 * GB}
REFERRAL_URL = "https://torbox.app/subscription?referral={code}"
DOT_COUNT = 24


def format_size(value: float | int | None) -> str:
    """'0B', '512MB', '80.01GB', '1TB': up to two decimals, no trailing zeros, no space (as on torbox.app)."""
    if value is None: return "—"
    amount = max(0.0, float(value))
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if amount < 1024 or unit == "PB":
            if unit == "B": return f"{int(amount)}B"
            text = f"{amount:.2f}".rstrip("0").rstrip(".")
            return f"{text}{unit}"
        amount /= 1024
    return "—"


def airlock_limit(plan: int | None) -> int:
    return AIRLOCK_LIMITS.get(int(plan or 0), 0)


def airlock_used(downloads: Iterable[Any]) -> int:
    """Bytes of items TorBox flags as AirLocked (the same `airlocked` flag the Airlocked filter uses)."""
    return sum(max(0, int(getattr(d, "size", 0) or 0)) for d in downloads
               if getattr(d, "status_group", None) == StatusGroup.AIRLOCKED)


def airlock_percent(used: int, limit: int) -> float:
    if limit <= 0: return 0.0
    return min(100.0, max(0.0, used * 100.0 / limit))


def airlock_dots(used: int, limit: int, count: int = DOT_COUNT) -> int:
    """How many of `count` dots are filled. Any usage shows at least one dot; a full allowance fills all."""
    if limit <= 0 or used <= 0: return 0
    return max(1, min(count, math.ceil(used * count / limit)))


def referral_link(code: str | None) -> str:
    code = (code or "").strip()
    return REFERRAL_URL.format(code=code) if code else ""


# ---- usage chart -------------------------------------------------------------------------

def _to_date(value: Any) -> date | None:
    if isinstance(value, datetime): return value.date()
    if isinstance(value, date): return value
    if isinstance(value, (int, float)) and value > 0:
        try: return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, tz=timezone.utc).date()
        except (OverflowError, OSError, ValueError): return None
    if isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00")
        try: return datetime.fromisoformat(text).date()
        except ValueError:
            try: return date.fromisoformat(text[:10])
            except ValueError: return None
    return None


def usage_points_from_stats(stats: Any) -> list[tuple[date, int]]:
    """Daily (date, bytes) points from a stats payload, if it has a recognisable shape; otherwise [].

    Accepts {date: bytes} mappings and lists of {date|day|timestamp|time: ..., bytes|total|value|usage|download: ...}.
    """
    points: list[tuple[date, int]] = []
    def number(v: Any) -> int | None:
        if isinstance(v, bool): return None
        if isinstance(v, (int, float)) and v >= 0: return int(v)
        return None
    if isinstance(stats, Mapping):
        for key, value in stats.items():
            day, amount = _to_date(key), number(value)
            if day and amount is not None: points.append((day, amount))
        if points: return sorted(points)
        for key in ("usage", "bandwidth", "daily", "days", "history", "data"):
            nested = stats.get(key)
            if nested is not None and nested is not stats:
                found = usage_points_from_stats(nested)
                if found: return found
        return []
    if isinstance(stats, list):
        for row in stats:
            if not isinstance(row, Mapping): continue
            day = next((d for k in ("date", "day", "timestamp", "time", "created_at") if (d := _to_date(row.get(k)))), None)
            amount = next((a for k in ("bytes", "total_bytes", "total", "value", "usage", "download", "downloaded") if (a := number(row.get(k))) is not None), None)
            if day and amount is not None: points.append((day, amount))
    return sorted(points)


def library_usage_points(downloads: Iterable[Any], field: str = "created_at") -> list[tuple[date, int]]:
    """(day, size in bytes) for each library item, by the day in `field` (default: when it was added).

    Used as an estimate of "data downloaded in the last 30 days" when TorBox sends no usage figures: the sum of the
    sizes of items added in that window. Queued items (nothing downloaded yet) and items without that date are skipped.
    """
    points: list[tuple[date, int]] = []
    for item in downloads:
        if getattr(item, "status_group", None) == StatusGroup.QUEUED: continue
        when = getattr(item, field, None)
        if not isinstance(when, datetime): continue
        day = when.astimezone(timezone.utc).date() if when.tzinfo else when.date()
        points.append((day, max(0, int(getattr(item, "size", 0) or 0))))
    return sorted(points)


def window_total(points: Iterable[tuple[date, int]], today: date | None = None, days: int = 30) -> int:
    today = today or date.today(); start = today - timedelta(days=days - 1)
    return sum(amount for day, amount in points if start <= day <= today)


def weekly_totals(points: Iterable[tuple[date, int]], today: date | None = None, days: int = 30) -> list[tuple[date, int]]:
    """Group daily points of the last `days` days into weeks (starting Monday): [(week_start, bytes), ...], oldest first,
    including empty weeks so the line runs across the whole period."""
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    first_week = start - timedelta(days=start.weekday())
    weeks: dict[date, int] = {}
    cursor = first_week
    while cursor <= today:
        weeks[cursor] = 0; cursor += timedelta(days=7)
    for day, amount in points:
        if start <= day <= today:
            weeks[day - timedelta(days=day.weekday())] += amount
    return sorted(weeks.items())


def nice_ticks(maximum: float, target: int = 5) -> list[float]:
    """Axis ticks from 0 up to (at least) `maximum`, with a human step (1, 2, 2.5, 5 x 10^n) in 1024-based units."""
    if maximum <= 0: return [0.0]
    unit = 1
    for candidate in (1, 1024, 1024 ** 2, 1024 ** 3, 1024 ** 4, 1024 ** 5):
        if maximum / candidate >= 1: unit = candidate
    raw = (maximum / unit) / target
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    # 1% tolerance, so a maximum of 80.01 GB gets ticks 0..80 (step 20) like torbox.app instead of 0..100 (step 25)
    step = next((m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw * 0.99), 10 * magnitude) * unit
    ticks = [0.0]
    while ticks[-1] < maximum * 0.99: ticks.append(ticks[-1] + step)
    return ticks


def smooth_curve(xs: list[float], ys: list[float]) -> list[tuple[float, float, float, float, float, float]]:
    """Bezier segments (c1x, c1y, c2x, c2y, x, y), one per interval, through the points with a monotone cubic
    (Fritsch-Carlson) interpolation: smooth like torbox.app's chart, but never overshooting above/below the data
    (so a flat zero line can't dip under zero). The curve starts at (xs[0], ys[0])."""
    n = len(xs)
    if n < 2 or n != len(ys): return []
    dx = [xs[i + 1] - xs[i] for i in range(n - 1)]
    slope = [(ys[i + 1] - ys[i]) / dx[i] if dx[i] else 0.0 for i in range(n - 1)]
    tangent = [slope[0]] + [0.0 if slope[i - 1] * slope[i] <= 0 else (slope[i - 1] + slope[i]) / 2 for i in range(1, n - 1)] + [slope[-1]]
    for i in range(n - 1):
        if slope[i] == 0: tangent[i] = tangent[i + 1] = 0.0; continue
        a, b = tangent[i] / slope[i], tangent[i + 1] / slope[i]
        norm = a * a + b * b
        if norm > 9:
            scale = 3 / math.sqrt(norm); tangent[i], tangent[i + 1] = scale * a * slope[i], scale * b * slope[i]
    return [(xs[i] + dx[i] / 3, ys[i] + tangent[i] * dx[i] / 3, xs[i + 1] - dx[i] / 3, ys[i + 1] - tangent[i + 1] * dx[i] / 3, xs[i + 1], ys[i + 1])
            for i in range(n - 1)]

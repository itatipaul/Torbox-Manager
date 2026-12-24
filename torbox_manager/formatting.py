"""Pure display helpers shared by the UI and tests (no GTK imports)."""
from __future__ import annotations
from datetime import datetime


def fmt_datetime(value: datetime | None) -> str:
    """Format an aware timestamp in the user's local time zone."""
    if value is None:
        return ""
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


def fmt_size(size: int) -> str:
    if size <= 0:
        return "Unknown size"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def fmt_speed(speed: float) -> str:
    if speed <= 0:
        return ""
    return f"{fmt_size(int(speed))}/s"


def fmt_eta(seconds: int | float | None) -> str:
    """Compact human duration: 45s, 3m 20s, 1h 05m, 2d 3h."""
    if seconds is None or seconds < 0:
        return ""
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    if s < 86400:
        return f"{s // 3600}h {(s % 3600) // 60:02d}m"
    return f"{s // 86400}d {(s % 86400) // 3600}h"


def transfer_fraction(transfer) -> float | None:
    """0..1 progress, or None when the total size is not known yet."""
    total = getattr(transfer, "total_size", 0) or getattr(transfer, "expected_size", 0)
    if not total:
        return None
    return max(0.0, min(1.0, transfer.received / total))


def transfer_status_text(transfer, queue: tuple[int, int, int] | None = None) -> str:
    """One-line status such as '42% · 5.1 MB/s · 3m 20s left' or the error text.

    `queue` is TransferManager.queue_status(): (position, active, limit) for a transfer that is
    waiting for a free download slot.
    """
    state = transfer.state
    if state == "queued" and queue:
        position, active, limit = queue
        return f"Waiting for a free slot · {active} of {limit} downloads active · #{position} in line"
    if state == "failed":
        return transfer.error or "Failed"
    if state == "complete":
        return "Complete · " + fmt_size(transfer.received)
    if state == "cancelled":
        return "Cancelled"
    frac = transfer_fraction(transfer)
    parts = []
    if state == "queued":
        parts.append("Queued")
    elif state == "paused":
        parts.append("Paused")
    if frac is not None:
        parts.append(f"{frac * 100:.0f}%")
    elif transfer.received:
        parts.append(fmt_size(transfer.received))
    if state == "downloading":
        speed = fmt_speed(transfer.speed)
        if speed:
            parts.append(speed)
        eta = fmt_eta(transfer.eta)
        if eta:
            parts.append(f"{eta} left")
    return " · ".join(parts) or state.title()

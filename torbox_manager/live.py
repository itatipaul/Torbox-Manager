"""Active-download data for the Overview panel. No GTK, so it can be tested directly."""
from __future__ import annotations
from dataclasses import dataclass
from .formatting import transfer_fraction
from .models import StatusGroup


@dataclass
class LiveItem:
    key: str
    name: str
    local: bool               # True: downloading to this PC. False: TorBox's cloud.
    fraction: float | None    # None while the total size is unknown
    down: float
    up: float = 0.0


def live_items(downloads, transfers) -> list[LiveItem]:
    """Active by state, not speed, so a stalled download stays listed."""
    items = [LiveItem(f"pc:{t.id}", t.name, True, transfer_fraction(t), max(0.0, t.speed or 0.0))
             for t in transfers if t.state == "downloading"]
    items += [LiveItem(f"cloud:{d.kind.value}:{d.id}", d.name, False, max(0.0, min(1.0, d.progress)),
                       d.download_speed, d.upload_speed)
              for d in downloads if d.status_group == StatusGroup.DOWNLOADING]
    return items

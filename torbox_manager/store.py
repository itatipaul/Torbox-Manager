"""Thread-safe-in-practice main-thread data store used by the GTK UI."""
from __future__ import annotations
from datetime import datetime, timezone
from .models import Download, UserInfo

class Store:
    def __init__(self):
        self.items: dict[tuple[str, int], Download] = {}
        self.user = UserInfo()
        self.last_update: datetime | None = None
        self.down_history: list[float] = []
        self.up_history: list[float] = []
    def apply(self, downloads: list[Download], user: UserInfo | None = None) -> None:
        self.items = {(d.kind.value, d.id): d for d in downloads}
        if user is not None: self.user = user
        down, up = self.total_speeds()
        self.down_history.append(down); self.up_history.append(up)
        del self.down_history[:-60]; del self.up_history[:-60]
        self.last_update = datetime.now(timezone.utc)
    def total_speeds(self) -> tuple[float, float]:
        return (sum(d.download_speed for d in self.items.values()), sum(d.upload_speed for d in self.items.values()))
    def clear(self) -> None:
        self.items.clear(); self.user = UserInfo(); self.last_update = None
        self.down_history.clear(); self.up_history.clear()

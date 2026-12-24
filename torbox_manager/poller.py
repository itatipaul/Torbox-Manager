"""Polling worker. All callbacks are handed to GTK via caller-provided dispatch."""
from __future__ import annotations
import threading, time
from .api import TorBoxClient, TorBoxError

MIN_REFRESH_GAP = 2.0  # seconds; refresh_now() can never hammer the API faster than this

class Poller:
    def __init__(self, client: TorBoxClient, on_data, on_status, active_interval: int = 30, idle_interval: int = 120):
        self.client, self.on_data, self.on_status = client, on_data, on_status
        self.active_interval, self.idle_interval = max(15, active_interval), max(60, idle_interval)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_fresh = float("-inf")   # monotonic() can be < 180 s right after boot: never compare against 0
        self._last_poll = 0.0
        self._force_fresh = False
    def start(self) -> None:
        if self._thread and self._thread.is_alive(): return
        self._stop.clear(); self._wake.clear()
        self._thread = threading.Thread(target=self._run, name="torbox-poller", daemon=True)
        self._thread.start()
    def stop(self) -> None:
        self._stop.set(); self._wake.set()
        if self._thread and self._thread is not threading.current_thread(): self._thread.join(timeout=2)
    def refresh_now(self, *, bypass_cache: bool = False) -> None:
        """Wake the loop for an immediate poll, optionally bypassing TorBox cache."""
        if bypass_cache: self._force_fresh = True
        self._wake.set()
    def _sleep(self, delay: float) -> bool:
        """Wait up to `delay` seconds. Returns False if stopped. An early wake-up is honored after MIN_REFRESH_GAP."""
        self._wake.wait(delay)
        if self._stop.is_set(): return False
        if self._wake.is_set():
            self._wake.clear()
            gap = MIN_REFRESH_GAP - (time.monotonic() - self._last_poll)
            if gap > 0 and self._stop.wait(gap): return False
        return True
    def _run(self) -> None:
        delay = 0
        while self._sleep(delay):
            try:
                now = time.monotonic()
                force_fresh = self._force_fresh
                fresh = force_fresh or now - self._last_fresh >= 180
                self._last_poll = now
                downloads, user = self.client.get_downloads(bypass_cache=fresh)
                if force_fresh: self._force_fresh = False
                if fresh: self._last_fresh = now
                self.on_data(downloads, user)
                self.on_status("online", "")
                active = any(d.download_speed or d.upload_speed or d.status_group.value in ("downloading", "seeding") for d in downloads)
                delay = self.active_interval if active else self.idle_interval
            except TorBoxError as exc:
                if exc.auth_error:
                    self.on_status("auth_error", str(exc)); return
                status = "rate_limited" if exc.status == 429 else ("offline" if exc.status == 0 else "error")
                self.on_status(status, str(exc))
                delay = min(max(exc.retry_after or 10, 10), 300) if exc.status == 429 else min(max(delay * 2, 5), 120)
            except Exception as exc:  # keep the UI alive for unexpected schema/network issues
                self.on_status("error", str(exc))
                delay = min(max(delay * 2, 5), 120)

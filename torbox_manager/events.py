"""Pure download state-transition detection with first-poll suppression."""
from __future__ import annotations
from dataclasses import dataclass
import time
from .models import Download, StatusGroup

@dataclass(frozen=True)
class DownloadEvent:
    kind: str
    download_id: int
    name: str
    state: str
    event: str

class TransitionDetector:
    def __init__(self, stalled_after: float = 15 * 60):
        self.stalled_after = stalled_after; self.reset()
    def reset(self):
        self._first = True
        self._states: dict[tuple[str,int], tuple[str,StatusGroup]] = {}
        self._stalled_since: dict[tuple[str,int], float] = {}
        self._sent: set[tuple[str,int,str]] = set()
    def observe(self, downloads: list[Download], now: float | None = None) -> list[DownloadEvent]:
        now = time.monotonic() if now is None else now
        current = {(d.kind.value,d.id): d for d in downloads}
        if self._first:
            self._first = False
            for key,d in current.items():
                state=(d.state or d.status_group.value).casefold()
                self._states[key]=(state,d.status_group)
                if "stall" in state: self._stalled_since[key]=now
            return []
        events=[]
        for key,d in current.items():
            state=(d.state or d.status_group.value).casefold()
            previous=self._states.get(key)
            if "stall" in state:
                self._stalled_since.setdefault(key,now)
                if now-self._stalled_since[key] >= self.stalled_after:
                    self._emit_once(events,key,d,"stalled")
            else:
                self._stalled_since.pop(key,None)
                self._sent.discard((key[0],key[1],"stalled"))
            if previous:
                old_state,old_group=previous
                is_failed=any(w in state for w in ("failed","error"))
                was_failed=any(w in old_state for w in ("failed","error"))
                if is_failed and not was_failed: self._emit_once(events,key,d,"failed")
                elif d.status_group == StatusGroup.READY and old_group != StatusGroup.READY:
                    self._emit_once(events,key,d,"completed")
                if not is_failed: self._sent.discard((key[0],key[1],"failed"))
                if d.status_group != StatusGroup.READY: self._sent.discard((key[0],key[1],"completed"))
            self._states[key]=(state,d.status_group)
        # Remove deleted identities to prevent stale stalled timers or state reuse.
        for key in set(self._states)-set(current):
            self._states.pop(key,None); self._stalled_since.pop(key,None)
            self._sent = {marker for marker in self._sent if marker[:2] != key}
        return events
    def _emit_once(self,events,key,d,event):
        dedupe=(key[0],key[1],event)
        if dedupe in self._sent:return
        self._sent.add(dedupe)
        events.append(DownloadEvent(key[0],key[1],d.name,d.state or d.status_group.value,event))

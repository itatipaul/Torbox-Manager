"""Shared app models and tolerant TorBox payload normalization."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pathlib import PurePosixPath

class DownloadKind(str, Enum):
    TORRENT = "torrent"
    USENET = "usenet"
    WEB = "web"
class StatusGroup(str, Enum):
    ACTIVE = "active"
    READY = "ready"
    DOWNLOADING = "downloading"
    SEEDING = "seeding"
    QUEUED = "queued"
    INACTIVE = "inactive"
    AIRLOCKED = "airlocked"
@dataclass
class DownloadFile:
    id: int
    name: str
    size: int = 0
    mimetype: str = ""
    short_name: str = ""
    is_video: bool = False
@dataclass
class Download:
    id: int
    kind: DownloadKind
    name: str
    hash: str = ""
    size: int = 0
    progress: float = 0.0
    state: str = ""
    status_group: StatusGroup = StatusGroup.READY
    active: bool = False
    cached: bool = False
    download_finished: bool = False
    download_present: bool = False
    download_speed: float = 0.0
    upload_speed: float = 0.0
    eta: int | None = None
    seeds: int = 0
    peers: int = 0
    ratio: float = 0.0
    created_at: datetime | None = None
    cached_at: datetime | None = None
    updated_at: datetime | None = None
    expires_at: datetime | None = None
    tags: list[str] = field(default_factory=list)
    files: list[DownloadFile] = field(default_factory=list)
    @property
    def is_ready(self) -> bool:
        state = (self.state or "").casefold()
        if self.cached or self.download_finished or self.download_present: return True
        return self.status_group in (StatusGroup.READY, StatusGroup.SEEDING) and (self.progress >= 1 or any(x in state for x in ("completed", "cached", "finished", "ready", "seed")))
@dataclass(frozen=True)
class AddResult:
    """Outcome of creating a download on TorBox."""
    kind: DownloadKind
    id: int | None = None
    name: str = ""
    queued: bool = False
    cached: bool = False
    detail: str = ""
@dataclass
class UserInfo:
    email: str = ""
    plan: int = 0
    active_slots: int = 0
    total_slots: int = 0
    username: str = ""
    is_subscribed: bool | None = None
    premium_expires_at: datetime | None = None
    total_downloaded: int | None = None
    total_bytes_downloaded: int | None = None
    total_bytes_uploaded: int | None = None
    torrents_downloaded: int | None = None
    web_downloads_downloaded: int | None = None
    usenet_downloads_downloaded: int | None = None
    additional_concurrent_slots: int | None = None
    long_term_storage: bool | None = None
    download_stats: dict[str, Any] = field(default_factory=dict)
    referral_code: str = ""
PLAN_NAMES = {0: "Free", 1: "Essential", 2: "Pro", 3: "Standard"}

def _first(row: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return default

def _number(value: Any, default: float = 0) -> float:
    try: return float(value) if value is not None else default
    except (TypeError, ValueError): return default

def _flag(value: Any) -> bool:
    """Normalize boolean fields from JSON and form-like API responses."""
    if isinstance(value, bool): return value
    if isinstance(value, (int, float)): return value != 0
    if isinstance(value, str): return value.strip().casefold() in {"1", "true", "yes", "on"}
    return False

def _date(value: Any) -> datetime | None:
    if not value: return None
    if isinstance(value, (int, float)):
        try: return datetime.fromtimestamp(value, tz=timezone.utc)
        except (ValueError, OSError, OverflowError): return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (ValueError, TypeError): return None

def status_group(state: str, queued: bool = False, progress: float = 0) -> StatusGroup:
    """Map documented and qBittorrent-like states to sidebar categories."""
    if queued: return StatusGroup.QUEUED
    s = (state or "").strip().lower().replace("_", " ")
    if "airlock" in s: return StatusGroup.AIRLOCKED
    if any(x in s for x in ("download", "metadl", "check", "stalled", "meta dl")): return StatusGroup.DOWNLOADING
    if any(x in s for x in ("seed", "upload")): return StatusGroup.SEEDING
    if any(x in s for x in ("queue", "pending")): return StatusGroup.QUEUED
    if any(x in s for x in ("complete", "cached", "finished", "ready")): return StatusGroup.READY
    if any(x in s for x in ("pause", "inactive", "error", "failed")): return StatusGroup.INACTIVE
    return StatusGroup.READY if progress >= 1 else StatusGroup.INACTIVE

def normalize_download(row: dict[str, Any], kind: DownloadKind, queued: bool = False) -> Download:
    raw_state = str(_first(row, "download_state", "state", "status", default=""))
    queued = queued or bool(row.get("queued", False))
    # Airlock is an explicit item flag, not a mutually exclusive transfer state.
    # Prefer it before queue classification so the sidebar cannot lose the count
    # when a response also reports the item as queued or cached.
    airlocked = _flag(row.get("airlocked"))
    if airlocked: raw_state = "airlocked"
    progress = _number(_first(row, "progress", "percent", "completion", default=0))
    if progress > 1: progress /= 100
    progress = min(max(progress, 0), 1)
    raw_id = _first(row, "torrent_id", "usenet_id", "web_id", "id", "queued_id", default=0)
    try: ident = int(raw_id)
    except (TypeError, ValueError): ident = 0
    name = str(_first(row, "name", "title", "filename", "src", "magnet", "link", default=f"{kind.value.title()} {ident}"))
    files = []
    for i, f in enumerate(_first(row, "files", "file_list", default=[]) or []):
        if not isinstance(f, dict): continue
        try: fid = int(_first(f, "id", "file_id", default=i))
        except (ValueError, TypeError): fid = i
        fname = str(_first(f, "name", "short_name", default=""))
        short = str(_first(f, "short_name", default=fname))
        mime = str(_first(f, "mimetype", "mime_type", default=""))
        suffix = PurePosixPath(fname).suffix.casefold()
        video = mime.casefold().startswith("video/") or suffix in {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".mpeg", ".mpg", ".ts", ".m2ts", ".wmv", ".flv"}
        files.append(DownloadFile(fid, fname, int(_number(_first(f, "size", "size_bytes"))), mime, short, video))
    tags = _first(row, "tags", default=[]) or []
    if isinstance(tags, str): tags = [tags]
    return Download(id=ident, kind=kind, name=name, hash=str(_first(row, "hash", "info_hash", default="")),
        size=int(_number(_first(row, "size", "size_bytes", "total_size"))), progress=progress, state=raw_state,
        status_group=status_group(raw_state, False if airlocked else queued, progress),
        active=_flag(row.get("active")) or status_group(raw_state, False if airlocked else queued, progress) in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING),
        cached=_flag(row.get("cached")), download_finished=_flag(row.get("download_finished")), download_present=_flag(row.get("download_present")),
        download_speed=_number(_first(row, "download_speed", "downloadSpeed", "speed", default=0)),
        upload_speed=_number(_first(row, "upload_speed", "uploadSpeed", default=0)),
        eta=int(_number(_first(row, "eta", "time_remaining"))) or None,
        seeds=int(_number(_first(row, "seeds", "seeders"))), peers=int(_number(_first(row, "peers", "leechers"))),
        ratio=_number(_first(row, "ratio")), created_at=_date(_first(row, "created_at", "created", "date_added", "added_at")),
        cached_at=_date(_first(row, "cached_at", "cache_date", "cached_on")),
        updated_at=_date(_first(row, "updated_at", "last_updated", "updated")),
        expires_at=_date(_first(row, "expires_at", "expiration")), tags=[str(t) for t in tags], files=files)

def normalize_user(row: dict[str, Any]) -> UserInfo:
    """Map account fields without assuming undocumented slot fields exist."""
    try: plan = int(_first(row, "plan", "plan_id", default=0))
    except (TypeError, ValueError): plan = 0
    stats = _first(row, "download_stats", "stats", default={}) or {}
    settings = _first(row, "settings", default={}) or {}
    active = _first(row, "active_slots", "slots_used", default=_first(stats, "active_slots", "slots_used", default=0))
    total = _first(row, "total_slots", "max_slots", default=_first(settings, "total_slots", "max_slots", default=0))
    def optional_int(value: Any) -> int | None:
        if value is None: return None
        try: return int(value)
        except (TypeError, ValueError, OverflowError): return None
    return UserInfo(
        email=str(_first(row, "email", default="")), username=str(_first(row, "username", "user_name", default="")),
        plan=plan, active_slots=int(_number(active)), total_slots=int(_number(total)),
        is_subscribed=_first(row, "is_subscribed"), premium_expires_at=_date(_first(row, "premium_expires_at")),
        total_downloaded=optional_int(_first(row, "total_downloaded")),
        total_bytes_downloaded=optional_int(_first(row, "total_bytes_downloaded")),
        total_bytes_uploaded=optional_int(_first(row, "total_bytes_uploaded")),
        torrents_downloaded=optional_int(_first(row, "torrents_downloaded")),
        web_downloads_downloaded=optional_int(_first(row, "web_downloads_downloaded")),
        usenet_downloads_downloaded=optional_int(_first(row, "usenet_downloads_downloaded")),
        additional_concurrent_slots=optional_int(_first(row, "additional_concurrent_slots")),
        long_term_storage=_first(row, "long_term_storage"),
        download_stats=dict(stats) if isinstance(stats, dict) else {},
        referral_code=str(_first(row, "user_referral", "referral_code", "referral", default="") or "").strip())

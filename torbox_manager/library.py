"""Pure filtering and sorting operations used by the library UI."""
from __future__ import annotations
from .models import Download, DownloadKind, StatusGroup

SORTS = ("Default", "Name", "Size", "Added Date", "Cached Date", "Last Updated", "Progress", "Ratio", "Download Speed", "Upload Speed", "ETA")

def filter_downloads(downloads: list[Download], filter_key: str | list[str] | tuple[str, ...] | set[str] = "all", query: str = "", sort_by: str = "Default", descending: bool | None = None) -> list[Download]:
    rows = list(downloads)
    filters = {filter_key} if isinstance(filter_key, str) else set(filter_key or ())
    filters.discard("all")
    types = filters & {kind.value for kind in DownloadKind}
    if types:
        rows = [d for d in rows if d.kind.value in types]
    statuses = filters - {kind.value for kind in DownloadKind}
    if "active" in statuses:
        statuses.discard("active")
        statuses.update(("downloading", "seeding"))
    known_statuses = statuses & ({group.value for group in StatusGroup} | {"cached", "uncached", "processing"})
    if known_statuses:
        def status_matches(d: Download) -> bool:
            if d.status_group.value in known_statuses: return True
            if "cached" in known_statuses and d.cached: return True
            if "uncached" in known_statuses and not d.cached: return True
            if "processing" in known_statuses and "process" in (d.state or "").casefold(): return True
            return False
        rows = [d for d in rows if status_matches(d)]
    q = (query or "").strip().casefold()
    if q:
        def matches(d: Download) -> bool:
            corpus = " ".join([d.name, d.hash, d.kind.value, d.state, *d.tags]).casefold()
            return q in corpus
        rows = [d for d in rows if matches(d)]
    if sort_by == "Name": key = lambda d: d.name.casefold()
    elif sort_by == "Size": key = lambda d: d.size
    elif sort_by == "Added Date": key = lambda d: d.created_at.timestamp() if d.created_at else None
    elif sort_by == "Cached Date": key = lambda d: d.cached_at.timestamp() if d.cached_at else None
    elif sort_by == "Last Updated": key = lambda d: d.updated_at.timestamp() if d.updated_at else None
    elif sort_by == "Progress": key = lambda d: d.progress
    elif sort_by == "Ratio": key = lambda d: d.ratio
    elif sort_by == "Download Speed": key = lambda d: d.download_speed
    elif sort_by == "Upload Speed": key = lambda d: d.upload_speed
    elif sort_by == "ETA": key = lambda d: d.eta
    else: key = lambda d: d.created_at.timestamp() if d.created_at else None
    present = [d for d in rows if key(d) is not None]
    missing = [d for d in rows if key(d) is None]
    if descending is None: descending = sort_by not in ("Name", "ETA")
    present.sort(key=lambda d: (d.name.casefold(), d.kind.value, d.id))
    present.sort(key=key, reverse=bool(descending))
    return present + missing

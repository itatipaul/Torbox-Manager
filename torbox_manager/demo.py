"""Fake data source for --demo. No network, no API key."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .models import (
    Download, DownloadFile, DownloadKind, StatusGroup, UserInfo,
)

_NAMES = [
    ("Dune.Part.Two.2024.2160p.WEB-DL", DownloadKind.TORRENT, "2160p", 4.6),
    ("Severance.S02E07.1080p", DownloadKind.TORRENT, "1080p", 1.8),
    ("The.Bear.S03.COMPLETE.1080p", DownloadKind.TORRENT, "1080p", 12.4),
    ("FLAC.Discography.2024", DownloadKind.TORRENT, "FLAC", 3.1),
    ("Ubuntu.24.04.iso", DownloadKind.WEB, None, 2.8),
    ("Oppenheimer.2023.1080p.BluRay", DownloadKind.USENET, "1080p", 8.2),
    ("Arcane.S02E01-E09.2160p", DownloadKind.TORRENT, "2160p", 18.7),
    ("Debian.12.5.netinst", DownloadKind.WEB, None, 0.6),
]

_STATUS_PLAN = [
    (StatusGroup.DOWNLOADING, 6, 12),
    (StatusGroup.SEEDING, 14, 40),
    (StatusGroup.READY, 0, 0),
    (StatusGroup.QUEUED, 0, 0),
    (StatusGroup.INACTIVE, 0, 0),
    (StatusGroup.AIRLOCKED, 0, 0),
]


def _fake_files(dl_id: int, count: int, total: int) -> list[DownloadFile]:
    out = []
    for i in range(count):
        out.append(DownloadFile(
            id=dl_id * 100 + i,
            name=f"file_{i + 1:02d}.mkv" if i % 3 else f"sample_{i}.txt",
            size=total // max(count, 1),
            mimetype="video/x-matroska" if i % 3 else "text/plain",
        ))
    return out


def demo_downloads() -> list[Download]:
    now = datetime.now(timezone.utc)
    rows: list[Download] = []
    for idx, (name, kind, quality, size_gb) in enumerate(_NAMES):
        group, seed_min, seed_max = _STATUS_PLAN[idx % len(_STATUS_PLAN)]
        progress = {
            StatusGroup.DOWNLOADING: random.uniform(0.2, 0.95),
            StatusGroup.SEEDING: 1.0,
            StatusGroup.READY: 1.0,
            StatusGroup.QUEUED: 0.0,
            StatusGroup.INACTIVE: random.choice([0.0, 1.0]),
            StatusGroup.AIRLOCKED: 1.0,
        }[group]
        files = _fake_files(idx, random.randint(1, 6), int(size_gb * 1024**3))
        _d = random.choice([1, 2, 4, 8, None])
        expires = now + timedelta(days=_d) if _d else None
        rows.append(Download(
            id=idx + 1, kind=kind, name=name,
            hash="".join(random.choices("0123456789abcdef", k=40)),
            size=int(size_gb * 1024**3), progress=progress,
            state=group.value, status_group=group,
            download_speed=random.uniform(0, 25) * 1024**2 if group == StatusGroup.DOWNLOADING else 0,
            upload_speed=random.uniform(0, 3) * 1024**2 if group == StatusGroup.SEEDING else 0,
            eta=random.randint(20, 400) if group == StatusGroup.DOWNLOADING else None,
            seeds=random.randint(seed_min, seed_max),
            peers=random.randint(0, 30),
            ratio=round(random.uniform(0, 3), 2),
            created_at=now - timedelta(hours=random.randint(1, 240)),
            expires_at=expires,
            tags=random.sample(["Movies", "4K", "Keep", "Music"], k=random.randint(0, 2)),
            files=files,
        ))
    return rows


def demo_user() -> UserInfo:
    return UserInfo(email="demo@torbox.app", plan=2, active_slots=4, total_slots=10)

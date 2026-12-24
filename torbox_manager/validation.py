"""Pure validation and classification of things a user can add (no GTK, no network)."""
from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ITEMS = 100
_HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
_B32 = re.compile(r"^[A-Za-z2-7]{32}$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


class ItemKind(str, Enum):
    MAGNET = "magnet"
    TORRENT_FILE = "torrent_file"
    NZB_LINK = "nzb_link"
    NZB_FILE = "nzb_file"
    WEB_LINK = "web_link"


@dataclass(frozen=True)
class AddItem:
    kind: ItemKind
    value: str          # normalized magnet / URL / absolute file path
    source: str = ""    # exactly what the user supplied (for retrying failed lines)

    @property
    def label(self) -> str:
        return display_label(self)


def extract_btih(text: str) -> str | None:
    """Return the lowercase 40-hex info-hash of a magnet link or bare hash, else None."""
    text = (text or "").strip()
    if _HEX40.match(text):
        return text.lower()
    if _B32.match(text):
        return _b32_to_hex(text)
    if not text.lower().startswith("magnet:?"):
        return None
    for xt in parse_qs(text[len("magnet:?"):], keep_blank_values=True).get("xt", []):
        if xt.lower().startswith("urn:btih:"):
            value = xt[len("urn:btih:"):]
            if _HEX40.match(value):
                return value.lower()
            if _B32.match(value):
                return _b32_to_hex(value)
    return None


def _b32_to_hex(value: str) -> str | None:
    try:
        return base64.b32decode(value.upper()).hex()
    except (binascii.Error, ValueError):
        return None


def validate_magnet(text: str) -> str:
    """Return a normalized magnet link (a bare hash is converted) or raise ValueError."""
    text = (text or "").strip()
    btih = extract_btih(text)
    if btih is None:
        raise ValueError("That is not a valid magnet link or info hash (BitTorrent v1 hash required).")
    if text.lower().startswith("magnet:?"):
        return text
    return f"magnet:?xt=urn:btih:{btih}"


def validate_web_link(text: str) -> str:
    text = (text or "").strip()
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("Links must start with http:// or https://")
    if parts.username or parts.password:
        raise ValueError("Links with embedded credentials are not supported.")
    return text


def looks_like_nzb_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.path.lower().endswith(".nzb") or "nzb" in parts.path.lower().split("/")[-1]


def validate_torrent_bytes(data: bytes) -> None:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("That .torrent file is empty or larger than 10 MB.")
    if not (data.startswith(b"d") and data.endswith(b"e") and b"4:info" in data[:MAX_UPLOAD_BYTES]):
        raise ValueError("That file does not look like a valid .torrent file.")


def validate_nzb_bytes(data: bytes) -> None:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("That .nzb file is empty or larger than 10 MB.")
    if b"<nzb" not in data[:4096].lower():
        raise ValueError("That file does not look like a valid .nzb file.")


def read_upload(path: str | Path) -> tuple[ItemKind, str, bytes]:
    """Read and validate a local .torrent/.nzb file. Returns (kind, filename, bytes)."""
    p = Path(path).expanduser()
    suffix = p.suffix.lower()
    if suffix not in (".torrent", ".nzb"):
        raise ValueError("Only .torrent and .nzb files can be uploaded.")
    try:
        if not p.is_file():
            raise ValueError(f"File not found: {p.name}")
        if p.stat().st_size > MAX_UPLOAD_BYTES:
            raise ValueError(f"{p.name} is larger than 10 MB.")
        data = p.read_bytes()
    except OSError:
        raise ValueError(f"Could not read {p.name}.") from None
    if suffix == ".torrent":
        validate_torrent_bytes(data)
        return ItemKind.TORRENT_FILE, p.name, data
    validate_nzb_bytes(data)
    return ItemKind.NZB_FILE, p.name, data


def _local_path(line: str) -> str | None:
    if line.lower().startswith("file://"):
        return unquote(urlsplit(line).path)
    if line.startswith(("/", "~/", "./")):
        return str(Path(line).expanduser())
    return None


def classify_line(line: str) -> AddItem:
    """Turn one pasted line into an AddItem or raise ValueError with a friendly message."""
    source = line.strip()
    local = _local_path(source)
    if local is not None:
        suffix = Path(local).suffix.lower()
        if suffix == ".torrent":
            return AddItem(ItemKind.TORRENT_FILE, local, source)
        if suffix == ".nzb":
            return AddItem(ItemKind.NZB_FILE, local, source)
        raise ValueError("Only .torrent and .nzb files can be added from disk.")
    if source.lower().startswith("magnet:") or extract_btih(source):
        return AddItem(ItemKind.MAGNET, validate_magnet(source), source)
    if _SCHEME.match(source):
        link = validate_web_link(source)
        return AddItem(ItemKind.NZB_LINK if looks_like_nzb_url(link) else ItemKind.WEB_LINK, link, source)
    raise ValueError("Not recognized. Use a magnet link, info hash, http(s) link, or a .torrent/.nzb path.")


def parse_text(text: str) -> tuple[list[AddItem], list[tuple[str, str]]]:
    """Parse pasted text (one item per line). Returns (items, [(line, error), ...])."""
    items: list[AddItem] = []
    errors: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if len(items) + len(errors) >= MAX_ITEMS:
            errors.append((line[:60], f"Only {MAX_ITEMS} items can be added at once."))
            break
        try:
            item = classify_line(line)
        except ValueError as exc:
            errors.append((line, str(exc)))
            continue
        key = (extract_btih(item.value) or item.value) if item.kind == ItemKind.MAGNET else item.value   # same torrent = same hash
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    return items, errors


def display_label(item: AddItem) -> str:
    """Short label safe to show on screen: never includes query strings (they may hold tokens)."""
    if item.kind == ItemKind.MAGNET:
        name = parse_qs(item.value[len("magnet:?"):]).get("dn", [""])[0] if item.value.lower().startswith("magnet:?") else ""
        return name[:80] or (extract_btih(item.value) or "magnet")[:12] + "…"
    if item.kind in (ItemKind.TORRENT_FILE, ItemKind.NZB_FILE):
        return Path(item.value).name
    parts = urlsplit(item.value)
    shown = f"{parts.hostname}{parts.path}"
    return shown if len(shown) <= 70 else shown[:67] + "…"

def clean_download_name(name: str) -> str:
    """A new display name for a TorBox item: one non-empty line."""
    cleaned = str(name or "").strip()
    if not cleaned: raise ValueError("Enter a name")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned): raise ValueError("The name must be a single line of plain text")
    if len(cleaned) > 255: raise ValueError("The name is too long (255 characters at most)")
    return cleaned

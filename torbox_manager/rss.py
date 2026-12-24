"""Opt-in RSS feed storage and safe, bounded feed retrieval."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

MAX_FEEDS = 100
MAX_BYTES = 1_000_000
MAX_ENTRIES = 100
TIMEOUT = (3.05, 5.0)


def config_path() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")).expanduser()
    return root / "torbox-manager" / "feeds.json"


def validate_feed_url(url: str) -> str:
    """Normalize a feed URL and reject credentials, local names, and private IPs."""
    value = url.strip()
    if len(value) > 2048:
        raise ValueError("Feed URL is too long")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as exc:
        raise ValueError("Invalid feed URL") from exc
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError("Feed URL must use HTTP or HTTPS")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Feed URLs must not contain embedded credentials")
    if parts.fragment:
        value = value.split("#", 1)[0]
        parts = urlsplit(value)
    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or "." not in host:
        raise ValueError("Local and single-label feed hosts are not allowed")
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Invalid feed URL port")
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            answers = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("Feed host could not be resolved") from exc
        addresses = {ipaddress.ip_address(answer[4][0].split("%", 1)[0]) for answer in answers}
    if not addresses or any(not (ip.is_global and not ip.is_multicast) for ip in addresses):
        raise ValueError("Feed URLs must resolve only to public IP addresses")
    return value


@dataclass(frozen=True)
class FeedEntry:
    title: str
    link: str
    summary: str
    published: str


def _text(parent: ET.Element, names: tuple[str, ...]) -> str:
    for name in names:
        child = parent.find(name)
        if child is not None:
            value = "".join(child.itertext()).strip()
            if value:
                return value
    return ""


def parse_feed(data: bytes, base_url: str = "") -> list[FeedEntry]:
    """Parse RSS 2/Atom content without external entity resolution."""
    if len(data) > MAX_BYTES:
        raise ValueError("Feed exceeds the 1 MB size limit")
    upper = data.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError("Feed XML document types and entities are not supported")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("The URL did not return a valid RSS or Atom feed") from exc
    items = root.findall(".//item")
    if not items:
        items = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "entry"]
    entries: list[FeedEntry] = []
    for item in items[:MAX_ENTRIES]:
        title = _text(item, ("title", "{http://www.w3.org/2005/Atom}title")) or "(untitled)"
        link = _text(item, ("link",))
        if not link:
            for candidate in item:
                if candidate.tag.rsplit("}", 1)[-1] == "link":
                    rel = candidate.attrib.get("rel", "alternate")
                    if rel == "alternate":
                        link = candidate.attrib.get("href", "").strip()
                        if link: break
        summary = _text(item, ("description", "content:encoded", "summary", "{http://www.w3.org/2005/Atom}summary", "{http://www.w3.org/2005/Atom}content"))
        published = _text(item, ("pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published", "{http://www.w3.org/2005/Atom}updated"))
        safe_link = ""
        if link:
            resolved = urljoin(base_url, link)
            try:
                parts = urlsplit(resolved)
                if parts.scheme.casefold() in {"http", "https"} and parts.hostname and parts.username is None and parts.password is None:
                    safe_link = resolved
            except ValueError:
                pass
        entries.append(FeedEntry(title[:500], safe_link, summary[:4000], published[:200]))
    return entries


def fetch_feed(url: str, session=requests) -> list[FeedEntry]:
    """Fetch one feed, requiring a public destination and refusing redirects."""
    safe_url = validate_feed_url(url)
    response = session.get(safe_url, timeout=TIMEOUT, stream=True, allow_redirects=False,
                           headers={"User-Agent": "TorBox-Manager/ RSS reader"})
    try:
        if response.is_redirect or response.is_permanent_redirect or response.status_code in (301, 302, 303, 307, 308):
            raise ValueError("Feed redirects are not followed; add the final feed URL instead")
        response.raise_for_status()
        chunks = []
        size = 0
        for chunk in response.iter_content(65536):
            if not chunk: continue
            size += len(chunk)
            if size > MAX_BYTES: raise ValueError("Feed exceeds the 1 MB size limit")
            chunks.append(chunk)
        return parse_feed(b"".join(chunks), safe_url)
    finally:
        response.close()


class FeedStore:
    """Private per-user JSON feed list, independent of TorBox account state."""
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else config_path()
        self.urls = self.load()

    def load(self) -> list[str]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(payload, list): return []
            safe = []
            for raw in payload[:MAX_FEEDS]:
                if isinstance(raw, str):
                    try: safe.append(validate_feed_url(raw))
                    except ValueError: continue
            return list(dict.fromkeys(safe))
        except (OSError, ValueError, json.JSONDecodeError):
            return []

    def add(self, url: str) -> None:
        safe = validate_feed_url(url)
        if safe in self.urls: raise ValueError("This feed is already in your list")
        if len(self.urls) >= MAX_FEEDS: raise ValueError("Feed list limit reached")
        self.urls.append(safe)
        self.save()

    def remove(self, url: str) -> None:
        self.urls = [value for value in self.urls if value != url]
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.path.parent, 0o700)
        fd, temporary = tempfile.mkstemp(prefix=".feeds-", dir=self.path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(self.urls, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            os.chmod(self.path, 0o600)
        finally:
            try: os.unlink(temporary)
            except FileNotFoundError: pass

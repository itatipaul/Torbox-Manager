"""Local-only conversion from a BitTorrent metainfo file to a magnet URI."""
from __future__ import annotations
import hashlib
from urllib.parse import urlencode

MAX_TORRENT_BYTES = 10 * 1024 * 1024


class _BencodeError(ValueError):
    pass


def torrent_to_magnet(data: bytes) -> str:
    """Build a magnet URI from torrent metainfo locally; never performs network I/O."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("Choose a non-empty .torrent file")
    if len(data) > MAX_TORRENT_BYTES:
        raise ValueError("Torrent file is larger than the 10 MiB safety limit")
    raw = bytes(data)
    info_slice: list[bytes] = []
    count = [0]

    def parse(pos: int, depth: int = 0):
        if depth > 100 or pos >= len(raw):
            raise _BencodeError("Invalid or too deeply nested bencode")
        count[0] += 1
        if count[0] > 1_000_000:
            raise _BencodeError("Torrent contains too many bencode values")
        token = raw[pos:pos + 1]
        if token == b"i":
            end = raw.find(b"e", pos + 1)
            if end < 0: raise _BencodeError("Invalid integer")
            val = raw[pos + 1:end]
            if not val or (val.startswith(b"0") and len(val) > 1) or val == b"-0": raise _BencodeError("Invalid integer")
            try: return int(val), end + 1
            except ValueError: raise _BencodeError("Invalid integer") from None
        if token == b"l":
            arr, cur = [], pos + 1
            while cur < len(raw) and raw[cur:cur + 1] != b"e":
                value, cur = parse(cur, depth + 1); arr.append(value)
            if cur >= len(raw): raise _BencodeError("Unterminated list")
            return arr, cur + 1
        if token == b"d":
            obj, cur = {}, pos + 1
            while cur < len(raw) and raw[cur:cur + 1] != b"e":
                key, cur = parse(cur, depth + 1)
                if not isinstance(key, bytes): raise _BencodeError("Dictionary keys must be byte strings")
                start = cur
                value, cur = parse(cur, depth + 1)
                if key == b"info": info_slice.append(raw[start:cur])
                obj[key] = value
            if cur >= len(raw): raise _BencodeError("Unterminated dictionary")
            return obj, cur + 1
        if 48 <= raw[pos] <= 57:
            colon = raw.find(b":", pos)
            if colon < 0: raise _BencodeError("Invalid byte string")
            length_raw = raw[pos:colon]
            if not length_raw or (length_raw.startswith(b"0") and len(length_raw) > 1): raise _BencodeError("Invalid byte string length")
            try: length = int(length_raw)
            except ValueError: raise _BencodeError("Invalid byte string length") from None
            end = colon + 1 + length
            if length < 0 or end > len(raw): raise _BencodeError("Truncated byte string")
            return raw[colon + 1:end], end
        raise _BencodeError("Invalid bencode token")

    try:
        root, end = parse(0)
        if end != len(raw) or not isinstance(root, dict) or len(info_slice) != 1 or not isinstance(root.get(b"info"), dict):
            raise _BencodeError("Missing torrent info dictionary")
        info = root[b"info"]
        name = info.get(b"name.utf-8") or info.get(b"name") or b""
        if not isinstance(name, bytes): name = b""
        params = []
        meta_version = info.get(b"meta version")
        if meta_version == 2:
            params.append(("xt", "urn:btmh:1220" + hashlib.sha256(info_slice[0]).hexdigest()))
        if not meta_version or b"pieces" in info:
            params.append(("xt", "urn:btih:" + hashlib.sha1(info_slice[0]).hexdigest()))
        if not params: raise _BencodeError("Unsupported torrent metadata version")
        if name:
            params.append(("dn", name.decode("utf-8", errors="replace")))
        trackers = []
        announce = root.get(b"announce")
        if isinstance(announce, bytes): trackers.append(announce)
        tiers = root.get(b"announce-list", [])
        if isinstance(tiers, list):
            for tier in tiers:
                if isinstance(tier, list): trackers.extend(x for x in tier if isinstance(x, bytes))
        seen = set()
        for tracker in trackers:
            value = tracker.decode("utf-8", errors="replace")
            if value and value not in seen:
                seen.add(value); params.append(("tr", value))
        return "magnet:?" + urlencode(params)
    except _BencodeError as exc:
        raise ValueError(f"Could not read torrent metainfo: {exc}") from None

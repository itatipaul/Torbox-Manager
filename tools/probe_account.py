#!/usr/bin/env python3
"""Read-only probe: shows WHICH fields TorBox returns for your account, so the Account card can show the
30-day usage chart (and anything else) from real data.

Run:   TORBOX_API_KEY=your_key python3 tools/probe_account.py      (or just run it and paste the key when asked)

Only GET requests. Prints field NAMES, types and non-sensitive numbers only: never your API key, email, tokens or
any string values. Safe to paste the output.
"""
from __future__ import annotations
import getpass, os, sys
import requests

BASE = "https://api.torbox.app/v1/api"

def describe(value, path="data", depth=0, out=None):
    out = [] if out is None else out
    if isinstance(value, dict):
        out.append(f"{path}: object ({len(value)} keys)")
        for key, sub in value.items():
            describe(sub, f"{path}.{key}", depth + 1, out)
    elif isinstance(value, list):
        out.append(f"{path}: list ({len(value)} items)")
        if value: describe(value[0], f"{path}[0]", depth + 1, out)
    elif isinstance(value, bool) or value is None:
        out.append(f"{path}: {value!r}")
    elif isinstance(value, (int, float)):
        low = path.lower()
        out.append(f"{path}: number = {value}" if not any(s in low for s in ("id", "hash")) else f"{path}: number")
    elif isinstance(value, str):
        out.append(f"{path}: text (length {len(value)})")
    return out

def get(session, path, params=None):
    try:
        resp = session.get(f"{BASE}/{path}", params=params or {}, timeout=(6, 15))
    except requests.RequestException as exc:
        return None, f"request failed ({type(exc).__name__})"
    try: body = resp.json()
    except ValueError: body = None
    return resp, body

def main() -> int:
    key = os.environ.get("TORBOX_API_KEY") or getpass.getpass("TorBox API key (input hidden): ").strip()
    if not key: print("No key given."); return 1
    session = requests.Session(); session.headers.update({"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "TorBoxManager-probe"})

    print("== user/me (settings=true, download_stats=true)")
    resp, body = get(session, "user/me", {"settings": "true", "download_stats": "true"})
    if resp is None: print(body); return 1
    print(f"HTTP {resp.status_code}")
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, (dict, list)):
        for line in describe(data): print("  " + line)
    else: print("  (no data object)")

    print("\n== other read-only endpoints (just status and shape)")
    for path in ("user/stats", "user/usage", "user/bandwidth", "user/airlock", "user/referraldata", "user/subscription"):
        resp, body = get(session, path)
        if resp is None: print(f"{path}: {body}"); continue
        shape = ""
        if isinstance(body, dict):
            payload = body.get("data")
            shape = " | " + (", ".join(f"{k}" for k in payload) if isinstance(payload, dict) else f"{type(payload).__name__}")[:300]
            if body.get("error"): shape += f" | error={body.get('error')}"
        print(f"{path}: HTTP {resp.status_code}{shape}")
    print("\nPaste everything above. Nothing in it contains your key, email or tokens.")
    return 0

if __name__ == "__main__":
    sys.exit(main())

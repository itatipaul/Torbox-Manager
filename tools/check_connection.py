#!/usr/bin/env python3
"""Checks the connection to TorBox the way TorBox Manager uses it, and says where it breaks.

Run:  python3 tools/check_connection.py
Needs only the `requests` package. Sends no API key and prints no secrets or URLs with tokens.
"""
from __future__ import annotations
import socket, sys, time
import requests

HOST = "api.torbox.app"
BASE = f"https://{HOST}/v1/api"
IDLE_SECONDS = 6   # about the gap between sign-in polls

def step(title: str):
    print(f"\n== {title}", flush=True)

def timed(fn):
    started = time.monotonic()
    try: return fn(), time.monotonic() - started, None
    except Exception as exc: return None, time.monotonic() - started, exc

def describe(exc) -> str:
    return f"{type(exc).__name__}"

def main() -> int:
    problems: list[str] = []

    step("1. DNS")
    infos, took, exc = timed(lambda: socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM))
    if exc:
        print(f"FAILED ({describe(exc)}) after {took:.1f}s: cannot resolve {HOST}"); return 1
    families = {socket.AF_INET: "IPv4", socket.AF_INET6: "IPv6"}
    found = sorted({families.get(i[0], str(i[0])) for i in infos})
    print(f"ok in {took:.2f}s: {', '.join(found)} ({len(infos)} addresses)")

    step("2. TCP connect (each address family)")
    for family, name in families.items():
        addr = next((i for i in infos if i[0] == family), None)
        if not addr: print(f"{name}: no address"); continue
        def connect(addr=addr):
            sock = socket.socket(addr[0], socket.SOCK_STREAM); sock.settimeout(6)
            try: sock.connect(addr[4])
            finally: sock.close()
        _, took, exc = timed(connect)
        if exc:
            print(f"{name}: FAILED ({describe(exc)}) after {took:.1f}s"); problems.append(f"{name} connections to TorBox fail" + (" (if IPv4 works, disabling IPv6 on this network or machine often fixes slow starts)" if name == "IPv6" else " (check your VPN, firewall or proxy)"))
        else: print(f"{name}: ok in {took:.2f}s")

    step("3. API reachable (fresh connection)")
    resp, took, exc = timed(lambda: requests.get(f"{BASE}/", timeout=(6, 12), headers={"Connection": "close"}))
    if exc: print(f"FAILED ({describe(exc)}) after {took:.1f}s"); problems.append("HTTPS requests to api.torbox.app fail (proxy, VPN, certificate or firewall problem)")
    else: print(f"HTTP {resp.status_code} in {took:.2f}s")

    step("4. Start a sign-in (GET)")
    session = requests.Session()
    resp, took, exc = timed(lambda: session.get(f"{BASE}/user/auth/device/start", params={"app": "TorBoxManager"}, timeout=(6, 12)))
    device_code = None
    if exc: print(f"FAILED ({describe(exc)}) after {took:.1f}s"); problems.append("cannot start a sign-in")
    else:
        try: device_code = resp.json()["data"]["device_code"]
        except Exception: pass
        print(f"HTTP {resp.status_code} in {took:.2f}s" + ("" if device_code else " (no device code in the answer)"))
    if not device_code:
        print("\nCannot test polling without a device code."); return 1

    poll = lambda s, **kw: s.post(f"{BASE}/user/auth/device/token", json={"device_code": device_code}, timeout=(6, 12), **kw)
    healthy = lambda r: r is not None and r.status_code in (200, 400)   # 400 DEVICE_CODE_NOT_USED = "not approved yet": exactly what we expect

    step(f"5. Poll on the SAME connection after {IDLE_SECONDS}s idle (old behaviour)")
    time.sleep(IDLE_SECONDS)
    resp, took, exc = timed(lambda: poll(session))
    reused_ok = healthy(resp)
    print(f"ok: HTTP {resp.status_code} in {took:.2f}s" if reused_ok else f"FAILED ({describe(exc) if exc else 'HTTP ' + str(resp.status_code)}) after {took:.1f}s")

    step("6. Poll on a FRESH connection (new behaviour)")
    fresh = requests.Session(); fresh.headers["Connection"] = "close"
    resp, took, exc = timed(lambda: poll(fresh))
    fresh_ok = healthy(resp)
    print(f"ok: HTTP {resp.status_code} in {took:.2f}s" if fresh_ok else f"FAILED ({describe(exc) if exc else 'HTTP ' + str(resp.status_code)}) after {took:.1f}s")

    print("\n== Summary")
    if not reused_ok and fresh_ok:
        print("Idle connections are being dropped on your network. TorBox Manager now uses a fresh connection for sign-in, so this build should work.")
    elif not reused_ok and not fresh_ok:
        problems.append("the sign-in status check fails even on a fresh connection")
    if problems:
        for p in problems: print(f"- {p}")
        print("\nSend this whole output so the cause can be pinpointed.")
        return 1
    print("Everything responded normally.")
    return 0

if __name__ == "__main__":
    sys.exit(main())

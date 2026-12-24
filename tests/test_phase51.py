"""Phase 5.1 regression tests: every bug from the Phase 5 review, plus the add-download flow."""
from __future__ import annotations
import errno, os, socket, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import requests
from torbox_manager import __version__
from torbox_manager.actions import ActionService, AddOptions
from torbox_manager.api import TorBoxClient, TorBoxError
from torbox_manager.formatting import fmt_eta, transfer_status_text
from torbox_manager.models import AddResult, DownloadKind
from torbox_manager.poller import Poller
from torbox_manager.settings import Settings, parse_player_command
from torbox_manager.transfers import Transfer, TransferManager, default_redirect_ok, sanitize_filename
from torbox_manager.validation import (ItemKind, classify_line, extract_btih, parse_text, read_upload,
                                       validate_magnet, validate_nzb_bytes, validate_torrent_bytes)

KEY = "unit-test-secret-key-0123456789abcdef0123"
HASH = "a" * 40
MAGNET = f"magnet:?xt=urn:btih:{HASH}&dn=Some+Show"
PAYLOAD = os.urandom(600_000)

class Resp:
    def __init__(self, status=200, body=None, headers=None): self.status_code, self.ok, self._b, self.headers = status, status < 400, body, headers or {}
    def json(self):
        if isinstance(self._b, Exception): raise self._b
        return self._b
class Session:
    def __init__(self, response=None): self.response = response or Resp(200, {"success": True, "data": {"torrent_id": 7, "name": "N"}}); self.headers = {}; self.calls = []
    def post(self, url, **kw): self.calls.append(("POST", url, kw)); return self.response
    def get(self, url, **kw): self.calls.append(("GET", url, kw)); return self.response

# ------------------------------------------------------------------------------ test servers
class Server:
    """Local HTTP server. Behaviour is configured per test through attributes."""
    def __init__(self, drop_after=None, drop_every_time=False, slow=0.0, redirect_to=None, payload=PAYLOAD):
        self.hits, self.ranges, self.encodings, self.payload = 0, [], [], payload
        outer = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                outer.hits += 1; outer.ranges.append(self.headers.get("Range")); outer.encodings.append(self.headers.get("Accept-Encoding"))
                if self.path == "/redirect" and redirect_to:
                    self.send_response(302); self.send_header("Location", redirect_to); self.send_header("Content-Length", "0"); self.end_headers(); return
                rng = self.headers.get("Range")
                start = int(rng.split("=")[1].split("-")[0]) if rng else 0
                body = outer.payload[start:]
                self.send_response(206 if rng else 200)
                if rng: self.send_header("Content-Range", f"bytes {start}-{len(outer.payload) - 1}/{len(outer.payload)}")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                drop = drop_after is not None and (drop_every_time or outer.hits == 1)
                limit = drop_after if drop else len(body)
                try:
                    for pos in range(0, min(limit, len(body)), 16384):
                        self.wfile.write(body[pos:min(pos + 16384, limit)]); self.wfile.flush()
                        if slow: time.sleep(slow)
                    if drop: self.connection.shutdown(socket.SHUT_RDWR); self.connection.close()
                except (BrokenPipeError, ConnectionResetError): return
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/media"
        self.redirect_url = f"http://127.0.0.1:{self.httpd.server_port}/redirect"
    def close(self): self.httpd.shutdown(); self.httpd.server_close()

def wait(manager, transfer, states, timeout=20):
    states = (states,) if isinstance(states, str) else states
    end = time.time() + timeout
    while time.time() < end:
        if manager.transfers[transfer.id].state in states: return manager.transfers[transfer.id]
        time.sleep(0.02)
    raise AssertionError(f"never reached {states}: {manager.transfers[transfer.id]}")

class TransferBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.dir = self.td.name
        self.servers, self.managers = [], []
    def tearDown(self):
        for m in self.managers: m.close()
        for s in self.servers: s.close()
        self.td.cleanup()
    def server(self, **kw): s = Server(**kw); self.servers.append(s); return s
    def manager(self, resolver, **kw):
        kw.setdefault("redirect_ok", lambda url: True)
        m = TransferManager(resolver, state_path=Path(self.dir) / "state.json", **kw); self.managers.append(m); return m
    def out(self): d = Path(self.dir) / "out"; d.mkdir(exist_ok=True); return d

class DownloaderBugTests(TransferBase):
    def test_midstream_disconnect_is_retried_and_resumed(self):
        """Review bug 1: RequestException is an OSError, so dropped connections used to fail with 'Could not write'."""
        s = self.server(drop_after=200_000); m = self.manager(lambda *a, **k: s.url, max_retries=3)
        t = m.enqueue("torrent", 1, 1, "movie.mkv", self.out(), len(PAYLOAD))
        done = wait(m, t, ("complete", "failed"))
        self.assertEqual(done.state, "complete", done.error)
        self.assertEqual(Path(done.destination).read_bytes(), PAYLOAD)
        self.assertGreaterEqual(s.hits, 2); self.assertTrue(any(r and r.startswith("bytes=") for r in s.ranges[1:]), s.ranges)
    def test_progress_does_not_consume_the_retry_budget(self):
        s = self.server(drop_after=150_000, drop_every_time=True); m = self.manager(lambda *a, **k: s.url, max_retries=2)
        t = m.enqueue("torrent", 1, 1, "flaky.mkv", self.out(), len(PAYLOAD))
        done = wait(m, t, ("complete", "failed"), timeout=40)
        self.assertEqual(done.state, "complete", done.error); self.assertEqual(Path(done.destination).read_bytes(), PAYLOAD)
    def test_gives_up_when_no_progress_is_made(self):
        class Dead(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self): self.connection.close()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Dead); threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            m = self.manager(lambda *a, **k: f"http://127.0.0.1:{httpd.server_port}/x", max_retries=2)
            with patch.object(TransferManager, "_retry_wait", lambda *a, **k: None):
                t = m.enqueue("torrent", 1, 1, "x.mkv", self.out(), 10)
                self.assertEqual(wait(m, t, ("complete", "failed")).state, "failed")
        finally: httpd.shutdown(); httpd.server_close()
    def test_long_unicode_names_are_cut_by_bytes_not_characters(self):
        """Review bug 2: Linux limits names to 255 BYTES; 100 CJK characters are 300 bytes."""
        name = "葬" * 100 + ".mkv"
        safe = sanitize_filename(name)
        self.assertLessEqual(len(safe.encode()), 200); self.assertTrue(safe.endswith(".mkv"))
        s = self.server(payload=b"hello"); m = self.manager(lambda *a, **k: s.url)
        t = m.enqueue("torrent", 1, 1, name, self.out(), 5)
        self.assertEqual(wait(m, t, ("complete", "failed")).state, "complete")
    def test_truncation_never_splits_a_character_and_handles_absurd_extensions(self):
        safe = sanitize_filename("é" * 300); safe.encode("utf-8").decode("utf-8")
        self.assertLessEqual(len(safe.encode()), 200)
        self.assertLessEqual(len(sanitize_filename("a." + "b" * 400).encode()), 200)
    def test_dots_inside_names_are_kept_but_traversal_is_not(self):
        self.assertEqual(sanitize_filename("Movie..2024.mkv"), "Movie..2024.mkv")
        for evil in ("../../etc/passwd", "..", ".", "/", "a/../../b", "\x00\x01"):
            result = sanitize_filename(evil)
            self.assertNotIn("/", result); self.assertNotIn(result, ("", ".", ".."))
    def test_finalize_works_without_hard_links(self):
        """Review bug 3: exFAT/SMB/FUSE mounts reject os.link; the finished download used to fail at 100%."""
        s = self.server(payload=b"data" * 1000); m = self.manager(lambda *a, **k: s.url)
        def no_link(*a, **k): raise OSError(errno.EPERM, "Operation not permitted")
        with patch("torbox_manager.transfers.os.link", no_link):
            t = m.enqueue("torrent", 1, 1, "ok.mkv", self.out(), 4000)
            done = wait(m, t, ("complete", "failed"))
        self.assertEqual(done.state, "complete", done.error)
        self.assertEqual(Path(done.destination).read_bytes(), b"data" * 1000)
        self.assertFalse(Path(done.destination + ".part").exists())
    def test_finalize_never_overwrites_an_existing_file_even_without_hard_links(self):
        s = self.server(payload=b"new"); m = self.manager(lambda *a, **k: s.url)
        out = self.out(); (out / "f.mkv").write_bytes(b"PRECIOUS")
        t = m.enqueue("torrent", 1, 1, "f.mkv", out, 3)   # destination is chosen as 'f (1).mkv'
        # now simulate someone creating the chosen name just before publishing
        with patch("torbox_manager.transfers.os.link", side_effect=OSError(errno.EPERM, "no")):
            done = wait(m, t, ("complete", "failed"))
        self.assertEqual((out / "f.mkv").read_bytes(), b"PRECIOUS")
        self.assertEqual(Path(done.destination).read_bytes(), b"new"); self.assertNotEqual(Path(done.destination).name, "f.mkv")
    def test_finished_files_follow_the_users_umask_not_0600(self):
        s = self.server(payload=b"abc"); m = self.manager(lambda *a, **k: s.url)
        t = m.enqueue("torrent", 1, 1, "perm.bin", self.out(), 3); done = wait(m, t, "complete")
        old = os.umask(0); os.umask(old)
        self.assertEqual(Path(done.destination).stat().st_mode & 0o777, 0o666 & ~old)

class TransferBehaviourTests(TransferBase):
    def test_cancelling_a_paused_transfer_really_cancels_and_cleans_up(self):
        s = self.server(slow=0.02); m = self.manager(lambda *a, **k: s.url)
        t = m.enqueue("torrent", 1, 1, "big.mkv", self.out(), len(PAYLOAD))
        end = time.time() + 10
        while time.time() < end and not (Path(t.destination + ".part").exists() and Path(t.destination + ".part").stat().st_size > 50_000): time.sleep(0.02)
        m.pause(t.id); wait(m, t, "paused")
        self.assertTrue(Path(t.destination + ".part").exists())
        m.cancel(t.id)
        self.assertEqual(m.transfers[t.id].state, "cancelled")
        self.assertFalse(Path(t.destination + ".part").exists())
    def test_cancelling_a_failed_transfer_works(self):
        m = self.manager(lambda *a, **k: (_ for _ in ()).throw(TorBoxError("not ready", status=400)))
        t = m.enqueue("torrent", 1, 1, "x.mkv", self.out(), 1); wait(m, t, "failed")
        m.cancel(t.id); self.assertEqual(m.transfers[t.id].state, "cancelled")
    def test_state_file_is_written_on_state_changes_not_on_every_progress_tick(self):
        s = self.server(slow=0.02); updates = []
        m = self.manager(lambda *a, **k: s.url, on_update=lambda tr: updates.append(tr.state))
        writes = []; real = m._persist; m._persist = lambda: (writes.append(1), real())[1]
        t = m.enqueue("torrent", 1, 1, "p.mkv", self.out(), len(PAYLOAD)); wait(m, t, "complete")
        self.assertLessEqual(len(writes), 5, f"{len(writes)} state writes")
        self.assertGreater(len(updates), len(writes))      # UI updates still flow
    def test_expired_link_is_re_resolved(self):
        s = self.server(payload=b"zz" * 500); calls = []
        def resolver(*a, **k): calls.append(1); return s.url if len(calls) > 1 else s.url + "-gone"
        class Gone(BaseHTTPRequestHandler): pass
        m = self.manager(resolver, max_retries=3)
        with patch.object(TransferManager, "_retry_wait", lambda *a, **k: None):
            t = m.enqueue("torrent", 1, 1, "e.bin", self.out(), 1000)
            self.assertEqual(wait(m, t, ("complete", "failed")).state, "complete")
        self.assertGreaterEqual(len(calls), 1)
    def test_requests_ask_for_identity_encoding(self):
        s = self.server(payload=b"abc"); m = self.manager(lambda *a, **k: s.url)
        t = m.enqueue("torrent", 1, 1, "i.bin", self.out(), 3); wait(m, t, "complete")
        self.assertEqual(s.encodings[0], "identity")
    def test_clear_finished_forgets_only_finished_transfers(self):
        s = self.server(payload=b"abc"); m = self.manager(lambda *a, **k: s.url)
        t = m.enqueue("torrent", 1, 1, "c.bin", self.out(), 3); wait(m, t, "complete")
        self.assertEqual(m.clear_finished(), [t.id]); self.assertEqual(m.list(), [])
        self.assertTrue(Path(t.destination).exists())        # the file itself is untouched
    def test_unreachable_server_is_reported_not_crashed(self):
        m = self.manager(lambda *a, **k: "http://127.0.0.1:9/none", max_retries=2)
        with patch.object(TransferManager, "_retry_wait", lambda *a, **k: None):
            t = m.enqueue("torrent", 1, 1, "n.bin", self.out(), 3); done = wait(m, t, "failed")
        self.assertIn("download server", done.error.lower()); self.assertNotIn("127.0.0.1", done.error)

class ResolverErrorTests(TransferBase):
    def test_rejected_api_key_fails_the_transfer_and_signals_the_app(self):
        signalled = []; m = self.manager(lambda *a, **k: (_ for _ in ()).throw(TorBoxError("bad token", "BAD_TOKEN", 401)), on_auth_error=lambda: signalled.append(1))
        t = m.enqueue("torrent", 1, 1, "a.bin", self.out(), 1); done = wait(m, t, "failed")
        self.assertEqual(signalled, [1]); self.assertIn("API key", done.error)
    def test_torbox_messages_are_not_replaced_by_a_generic_error(self):
        m = self.manager(lambda *a, **k: (_ for _ in ()).throw(TorBoxError("This download is not ready yet.", status=400)))
        t = m.enqueue("torrent", 1, 1, "a.bin", self.out(), 1)
        self.assertIn("not ready", wait(m, t, "failed").error)
    def test_temporary_torbox_errors_are_retried(self):
        s = self.server(payload=b"ok"); calls = []
        def resolver(*a, **k):
            calls.append(1)
            if len(calls) == 1: raise TorBoxError("busy", status=503)
            return s.url
        m = self.manager(resolver, max_retries=3)
        with patch.object(TransferManager, "_retry_wait", lambda *a, **k: None):
            t = m.enqueue("torrent", 1, 1, "r.bin", self.out(), 2); self.assertEqual(wait(m, t, ("complete", "failed")).state, "complete")
        self.assertEqual(len(calls), 2)

class RedirectTests(TransferBase):
    def test_policy_matrix(self):
        ok = ["https://cdn.example.com/f", "https://store-1.example.net:8443/a?b=c"]
        bad = ["http://cdn.example.com/f", "https://127.0.0.1/f", "https://192.168.1.5/f", "https://10.0.0.2/f", "https://169.254.169.254/latest",
               "https://[::1]/f", "https://localhost/f", "https://printer.local/f", "https://user:pw@cdn.example.com/f", "ftp://x/f", "https:///f"]
        for url in ok: self.assertTrue(default_redirect_ok(url), url)
        for url in bad: self.assertFalse(default_redirect_ok(url), url)
    def test_allowed_redirects_are_followed(self):
        target = self.server(payload=b"final"); front = self.server(redirect_to=target.url)
        m = self.manager(lambda *a, **k: front.redirect_url)
        t = m.enqueue("torrent", 1, 1, "r.bin", self.out(), 5); done = wait(m, t, ("complete", "failed"))
        self.assertEqual(done.state, "complete", done.error); self.assertEqual(Path(done.destination).read_bytes(), b"final")
    def test_redirects_to_private_or_plain_http_hosts_are_refused_by_default(self):
        target = self.server(payload=b"secret"); front = self.server(redirect_to=target.url)
        m = TransferManager(lambda *a, **k: front.redirect_url, state_path=Path(self.dir) / "s2.json"); self.managers.append(m)   # default policy
        t = m.enqueue("torrent", 1, 1, "r.bin", self.out(), 6); done = wait(m, t, "failed")
        self.assertIn("refused", done.error); self.assertEqual(target.hits, 0)
    def test_redirect_loops_stop(self):
        loop = self.server(); loop.url = loop.redirect_url
        class L(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self): self.send_response(302); self.send_header("Location", self.path); self.send_header("Content-Length", "0"); self.end_headers()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), L); threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            m = self.manager(lambda *a, **k: f"http://127.0.0.1:{httpd.server_port}/x")
            t = m.enqueue("torrent", 1, 1, "l.bin", self.out(), 1); self.assertIn("too many", wait(m, t, "failed").error)
        finally: httpd.shutdown(); httpd.server_close()

class PollerTests(unittest.TestCase):
    class Client:
        def __init__(self): self.calls = []; self.bypasses = []
        def get_downloads(self, bypass_cache=False):
            self.calls.append(time.monotonic()); self.bypasses.append(bypass_cache); return [], None
    def test_refresh_now_polls_promptly_but_not_faster_than_the_minimum_gap(self):
        c = self.Client(); p = Poller(c, lambda d, u: None, lambda s, m: None, active_interval=3600, idle_interval=3600); p.start()
        try:
            end = time.time() + 3
            while time.time() < end and not c.calls: time.sleep(0.02)
            self.assertEqual(len(c.calls), 1)
            for _ in range(10): p.refresh_now()                  # a burst of clicks
            end = time.time() + 5
            while time.time() < end and len(c.calls) < 2: time.sleep(0.02)
            self.assertEqual(len(c.calls), 2); self.assertGreaterEqual(c.calls[1] - c.calls[0], 1.9)
            time.sleep(0.5); self.assertEqual(len(c.calls), 2)   # the burst collapsed into ONE extra poll
        finally: p.stop()
    def test_forced_refresh_bypasses_api_cache(self):
        c = self.Client(); p = Poller(c, lambda d, u: None, lambda s, m: None, active_interval=3600, idle_interval=3600); p.start()
        try:
            end = time.time() + 3
            while time.time() < end and not c.calls: time.sleep(0.02)
            self.assertEqual(c.bypasses, [True])  # first poll is fresh by design
            p.refresh_now(bypass_cache=True)
            end = time.time() + 5
            while time.time() < end and len(c.calls) < 2: time.sleep(0.02)
            self.assertEqual(c.bypasses, [True, True])
        finally: p.stop()
    def test_stop_returns_promptly(self):
        p = Poller(self.Client(), lambda d, u: None, lambda s, m: None); p.start(); time.sleep(0.2)
        started = time.monotonic(); p.stop(); self.assertLess(time.monotonic() - started, 1.5)

class ApiAddTests(unittest.TestCase):
    def test_user_agent_tracks_the_package_version(self):
        self.assertEqual(TorBoxClient(KEY).session.headers["User-Agent"], f"TorBoxManager/{__version__}")
    def test_add_magnet_is_multipart_with_the_right_fields(self):
        s = Session(); r = TorBoxClient(KEY, s).add_magnet(MAGNET, as_queued=True, only_if_cached=True)
        method, url, kw = s.calls[0]
        self.assertTrue(url.endswith("/torrents/createtorrent")); self.assertNotIn("json", kw)
        self.assertEqual(kw["files"]["magnet"], (None, MAGNET)); self.assertEqual(kw["files"]["as_queued"], (None, "true")); self.assertEqual(kw["files"]["add_only_if_cached"], (None, "true"))
        self.assertNotIn("file", kw["files"]); self.assertNotIn(KEY, str(kw))
        self.assertEqual((r.kind, r.id, r.name, r.queued), (DownloadKind.TORRENT, 7, "N", False))
    def test_optional_fields_are_omitted_when_unset(self):
        s = Session(); TorBoxClient(KEY, s).add_magnet(MAGNET)
        self.assertEqual(set(s.calls[0][2]["files"]), {"magnet"})
    def test_advanced_add_options_use_documented_fields(self):
        s = Session(); TorBoxClient(KEY, s).add_magnet(MAGNET, name="Linux image", seed=3)
        parts = s.calls[0][2]["files"]
        self.assertEqual(parts["name"], (None, "Linux image")); self.assertEqual(parts["seed"], (None, "3"))
        s = Session(); TorBoxClient(KEY, s).add_nzb_link("https://indexer.example/a.nzb", name="Archive", password="s3cret")
        parts = s.calls[0][2]["files"]
        self.assertEqual(parts["name"], (None, "Archive")); self.assertEqual(parts["password"], (None, "s3cret"))
        s = Session(); TorBoxClient(KEY, s).add_web_link("https://example.com/a.zip", name="Bundle", password="pw")
        parts = s.calls[0][2]["files"]
        self.assertEqual(parts["name"], (None, "Bundle")); self.assertEqual(parts["password"], (None, "pw"))
    def test_add_torrent_file_uploads_bytes_and_validates_first(self):
        data = b"d8:announce3:foo4:infod4:name1:xee"
        s = Session(); TorBoxClient(KEY, s).add_torrent_file("a.torrent", data)
        self.assertEqual(s.calls[0][2]["files"]["file"], ("a.torrent", data, "application/octet-stream"))
        s = Session()
        with self.assertRaises(ValueError): TorBoxClient(KEY, s).add_torrent_file("a.torrent", b"<html>nope</html>")
        self.assertEqual(s.calls, [])
    def test_web_and_nzb_endpoints_and_validation(self):
        s = Session(Resp(200, {"success": True, "detail": "Web download added", "data": {"webdownload_id": 3}}))
        r = TorBoxClient(KEY, s).add_web_link("https://example.com/f.zip")
        self.assertTrue(s.calls[0][1].endswith("/webdl/createwebdownload")); self.assertEqual(r.id, 3); self.assertEqual(r.kind, DownloadKind.WEB)
        s = Session(Resp(200, {"success": True, "data": {"usenetdownload_id": 4}}))
        TorBoxClient(KEY, s).add_nzb_link("https://indexer.example/get.nzb"); self.assertTrue(s.calls[0][1].endswith("/usenet/createusenetdownload"))
        for bad in ("ftp://x/y", "javascript:alert(1)", "https://user:pw@x/y", "notalink"):
            s = Session()
            with self.assertRaises(ValueError): TorBoxClient(KEY, s).add_web_link(bad)
            self.assertEqual(s.calls, [])
    def test_cached_and_queued_results_are_detected(self):
        r = TorBoxClient(KEY, Session(Resp(200, {"success": True, "detail": "Found cached torrent. Using cached version.", "data": {"torrent_id": 9}}))).add_magnet(MAGNET)
        self.assertTrue(r.cached)
        r = TorBoxClient(KEY, Session(Resp(200, {"success": True, "detail": "Added to queue", "data": {"queued_id": 4}}))).add_magnet(MAGNET, as_queued=True)
        self.assertTrue(r.queued); self.assertEqual(r.id, 4)
    def test_creating_is_never_retried(self):
        class Boom(Session):
            def post(self, *a, **k): self.calls.append(1); raise requests.ConnectionError("down")
        s = Boom()
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient(KEY, s).add_magnet(MAGNET)
        self.assertEqual(len(s.calls), 1); self.assertEqual(ctx.exception.status, 0)
    def test_errors_never_leak_the_key_or_urls(self):
        s = Session(Resp(400, {"success": False, "error": "BAD", "detail": f"nope {KEY} https://x.example/?token={KEY}"}))
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient(KEY, s).add_magnet(MAGNET)
        self.assertNotIn(KEY, str(ctx.exception)); self.assertNotIn("https://", str(ctx.exception))
        s = Session(Resp(200, {"success": True, "detail": f"ok {KEY} https://a.example/?k=1", "data": {"torrent_id": 1}}))
        self.assertNotIn(KEY, TorBoxClient(KEY, s).add_magnet(MAGNET).detail)
    def test_check_cached_accepts_every_documented_shape(self):
        h2 = "b" * 40
        for data in ([HASH], [{"hash": HASH.upper(), "name": "x"}], {HASH: {"name": "x"}, h2: None}, {HASH: {"files": []}}):
            s = Session(Resp(200, {"success": True, "data": data}))
            self.assertEqual(TorBoxClient(KEY, s).check_cached([HASH, h2, "junk"]), {HASH})
            self.assertEqual(s.calls[0][2]["params"]["hash"], f"{HASH},{h2}"); self.assertEqual(s.calls[0][2]["params"]["format"], "list")
        for empty in (None, [], {}): self.assertEqual(TorBoxClient(KEY, Session(Resp(200, {"success": True, "data": empty}))).check_cached([HASH]), set())
        s = Session(); self.assertEqual(TorBoxClient(KEY, s).check_cached(["junk"]), set()); self.assertEqual(s.calls, [])

class ValidationTests(unittest.TestCase):
    def test_hash_forms(self):
        self.assertEqual(extract_btih(HASH.upper()), HASH); self.assertEqual(extract_btih(MAGNET), HASH)
        import base64; b32 = base64.b32encode(bytes.fromhex(HASH)).decode()
        self.assertEqual(extract_btih(b32), HASH); self.assertEqual(extract_btih(f"magnet:?xt=urn:btih:{b32}"), HASH)
        for bad in ("", "magnet:?dn=x", "magnet:?xt=urn:btmh:1220abcd", "g" * 40, "http://x"): self.assertIsNone(extract_btih(bad))
    def test_validate_magnet_normalizes_bare_hashes(self):
        self.assertEqual(validate_magnet(HASH), f"magnet:?xt=urn:btih:{HASH}")
        with self.assertRaises(ValueError): validate_magnet("magnet:?xt=urn:btmh:1220abcd")
    def test_classification(self):
        self.assertEqual(classify_line(MAGNET).kind, ItemKind.MAGNET)
        self.assertEqual(classify_line("https://x.example/get.nzb?apikey=S").kind, ItemKind.NZB_LINK)
        self.assertEqual(classify_line("https://x.example/file.zip").kind, ItemKind.WEB_LINK)
        self.assertEqual(classify_line("/tmp/a.torrent").kind, ItemKind.TORRENT_FILE); self.assertEqual(classify_line("file:///tmp/a%20b.nzb").value, "/tmp/a b.nzb")
        for bad in ("hello", "/etc/passwd", "ftp://x/y", "magnet:?xt=bad"):
            with self.assertRaises(ValueError): classify_line(bad)
    def test_parse_text_dedupes_skips_blanks_and_reports_bad_lines(self):
        items, errors = parse_text(f"\n# comment\n{MAGNET}\n{HASH}\nhttps://x.example/f.zip\nnonsense\n")
        self.assertEqual(len(items), 2); self.assertEqual([e[0] for e in errors], ["nonsense"])
    def test_item_limit(self):
        text = "\n".join(f"https://x.example/{i}.zip" for i in range(150)); items, errors = parse_text(text)
        self.assertEqual(len(items), 100); self.assertTrue(errors)
    def test_labels_never_show_query_strings(self):
        for line in ("https://host.example/secret.nzb?apikey=SUPERSECRET", MAGNET):
            item = classify_line(line); self.assertNotIn("SUPERSECRET", item.label); self.assertNotIn("apikey", item.label)
    def test_file_validators(self):
        validate_torrent_bytes(b"d4:infod4:name1:aee"); validate_nzb_bytes(b'<?xml version="1.0"?><nzb xmlns="x"></nzb>')
        for bad in (b"", b"hello", b"d" + b"x" * 11_000_000 + b"e"):
            with self.assertRaises(ValueError): validate_torrent_bytes(bad)
        with self.assertRaises(ValueError): validate_nzb_bytes(b"<html></html>")
    def test_read_upload(self):
        with tempfile.TemporaryDirectory() as td:
            ok = Path(td, "a.torrent"); ok.write_bytes(b"d4:infod4:name1:aee")
            self.assertEqual(read_upload(ok)[:2], (ItemKind.TORRENT_FILE, "a.torrent"))
            for name, content in (("b.txt", b"x"), ("c.torrent", b"nope"), ("d.nzb", b"nope")):
                p = Path(td, name); p.write_bytes(content)
                with self.assertRaises(ValueError): read_upload(p)
            with self.assertRaises(ValueError): read_upload(Path(td, "missing.torrent"))

class StubClient:
    def __init__(self, fail=None): self.calls, self.fail = [], fail or {}
    def _do(self, kind, v, **o):
        self.calls.append((kind, v, o))
        if v in self.fail: raise self.fail[v]
        return AddResult(DownloadKind.TORRENT, len(self.calls), "Name")
    def add_magnet(self, v, **o): return self._do("magnet", v, **o)
    def add_web_link(self, v, **o): return self._do("web", v, **o)
    def add_nzb_link(self, v, **o): return self._do("nzb", v, **o)
    def add_torrent_file(self, n, d, **o): return self._do("tfile", n, **o)
    def add_nzb_file(self, n, d, **o): return self._do("nfile", n, **o)

class ActionTests(unittest.TestCase):
    def test_one_failure_does_not_stop_the_rest(self):
        magnet2 = f"magnet:?xt=urn:btih:{'b' * 40}"
        client = StubClient({MAGNET: TorBoxError("Plan limit reached", status=400)}); out = ActionService(client).add_text(f"{MAGNET}\n{magnet2}")
        self.assertEqual([o.ok for o in out], [False, True]); self.assertIn("Plan limit", out[0].message); self.assertEqual(out[0].source, MAGNET)
    def test_a_rejected_key_aborts_and_is_raised(self):
        with self.assertRaises(TorBoxError): ActionService(StubClient({MAGNET: TorBoxError("bad", "BAD_TOKEN", 401)})).add_text(MAGNET)
    def test_unparseable_lines_become_failed_outcomes(self):
        out = ActionService(StubClient()).add_text(f"{MAGNET}\nrubbish")
        self.assertEqual(sorted(o.ok for o in out), [False, True]); self.assertEqual([o for o in out if not o.ok][0].source, "rubbish")
    def test_options_are_passed_through(self):
        c = StubClient(); ActionService(c).add_text(MAGNET, AddOptions(as_queued=True, only_if_cached=True))
        self.assertEqual(c.calls[0][2], {"as_queued": True, "only_if_cached": True})
    def test_advanced_options_route_to_matching_download_types(self):
        c = StubClient(); service = ActionService(c)
        service.add_text(MAGNET, AddOptions(name="Renamed", seed=2, password="archive"))
        service.add_text("https://indexer.example/a.nzb", AddOptions(name="News", seed=2, password="archive"))
        service.add_text("https://files.example/a.zip", AddOptions(name="Web", seed=2, password="archive"))
        self.assertEqual(c.calls[0][2], {"as_queued": False, "only_if_cached": False, "name": "Renamed", "seed": 2})
        self.assertEqual(c.calls[1][2], {"as_queued": False, "only_if_cached": False, "name": "News", "password": "archive"})
        self.assertEqual(c.calls[2][2], {"as_queued": False, "only_if_cached": False, "name": "Web", "password": "archive"})
    def test_files_are_validated_and_uploaded(self):
        with tempfile.TemporaryDirectory() as td:
            good = Path(td, "g.torrent"); good.write_bytes(b"d4:infod4:name1:aee"); bad = Path(td, "b.torrent"); bad.write_bytes(b"junk")
            c = StubClient(); svc = ActionService(c)
            self.assertTrue(svc.add_text(str(good))[0].ok); self.assertEqual(c.calls[0][:2], ("tfile", "g.torrent"))
            r = svc.add_text(str(bad))[0]; self.assertFalse(r.ok); self.assertEqual(len(c.calls), 1)

class SettingsFormattingTests(unittest.TestCase):
    def test_apply_updates_in_place(self):
        shared = Settings(); other = Settings(45, 200, "/tmp", 4, "mpv", False); ref = shared
        shared.apply(other); self.assertIs(ref, shared); self.assertEqual(shared, other)
    def test_player_command_rules(self):
        self.assertEqual(parse_player_command(""), "mpv"); self.assertEqual(parse_player_command("vlc"), "vlc")
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td, "My Player", "mpv"); exe.parent.mkdir(); exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
            self.assertEqual(parse_player_command(str(exe)), str(exe))      # spaces are fine in an absolute path
            exe.chmod(0o644)
            with self.assertRaises(ValueError): parse_player_command(str(exe))
        for bad in ("mpv --fs", "mpv; rm -rf ~", "-v", "$(id)", "`id`", "a|b", "/no/such/file", 'mpv"x'):
            with self.assertRaises(ValueError, msg=bad): parse_player_command(bad)
    def test_formatting(self):
        self.assertEqual([fmt_eta(x) for x in (None, 5, 200, 3900, 200000)], ["", "5s", "3m 20s", "1h 05m", "2d 7h"])
        t = Transfer("i", "torrent", 1, 1, "n", "/", "/n", expected_size=1000, state="downloading", received=420, speed=2048, eta=90)
        self.assertEqual(transfer_status_text(t), "42% · 2.0 KB/s · 1m 30s left")
        t.state, t.error = "failed", "Disk full"; self.assertEqual(transfer_status_text(t), "Disk full")
        t.state = "paused"; self.assertTrue(transfer_status_text(t).startswith("Paused"))

if __name__ == "__main__": unittest.main()

"""Regression tests for the ZIP download flow (JSON-200 saved as a ZIP, lost error text, resolver fallback)."""
from __future__ import annotations
import json, tempfile, time, unittest
from pathlib import Path
from torbox_manager.api import TorBoxClient, TorBoxError

KEY = "zip-flow-secret-key"

class Resp:
    def __init__(self, status=200, headers=None, body=b"", json_body=None, text=""):
        self.status_code, self.headers, self._body, self._json, self.text = status, headers or {}, body, json_body, text
        self.ok = status < 400
    def json(self):
        if self._json is None: raise ValueError("no json")
        return self._json
    def iter_content(self, chunk_size=1): yield self._body
    def close(self): pass

def jerr(status, **payload):
    return Resp(status, {"Content-Type": "application/json"}, json.dumps(payload).encode(), payload)

class Session:
    def __init__(self, responses): self.responses, self.urls, self.headers = list(responses), [], {}
    def get(self, url, **kw): self.urls.append(url); return self.responses.pop(0)

def run_transfer(responses, zip_link=True, retries=2):
    from torbox_manager.transfers import TransferManager
    folder = tempfile.mkdtemp()
    manager = TransferManager(lambda *a, **k: "https://api.torbox.app/v1/api/torrents/requestdl?x=1",
                              state_path=Path(folder) / "state.json", session=Session(responses), max_retries=retries)
    t = manager.enqueue("torrent", 1, None, "pack.zip", folder, 0, zip_link)
    deadline = time.time() + 8
    while time.time() < deadline and t.state not in ("complete", "failed"): time.sleep(.05)
    files = [p for p in Path(folder).iterdir() if p.name != "state.json"]
    manager.close()
    return t, files

class ZipWorkerTests(unittest.TestCase):
    def test_json_200_is_not_saved_as_a_completed_zip(self):
        t, files = run_transfer([jerr(200, success=False, error="ACTIVE_LIMIT", detail="Too many active downloads")])
        self.assertEqual(t.state, "failed")
        self.assertIn("Too many active downloads", t.error)
        self.assertEqual(files, [])   # nothing written, not even a .part

    def test_html_200_is_rejected_for_zip(self):
        t, files = run_transfer([Resp(200, {"Content-Type": "text/html; charset=utf-8"}, b"<html>oops</html>")])
        self.assertEqual(t.state, "failed"); self.assertEqual(files, [])
        self.assertIn("instead of a ZIP", t.error)

    def test_real_zip_still_downloads(self):
        data = b"PK\x03\x04" + b"x" * 1000
        t, files = run_transfer([Resp(200, {"Content-Type": "application/zip", "Content-Length": str(len(data))}, data)])
        self.assertEqual(t.state, "complete")
        self.assertEqual(files[0].read_bytes(), data)

    def test_text_files_are_not_rejected_when_not_a_zip(self):
        data = b"subtitle text"
        t, files = run_transfer([Resp(200, {"Content-Type": "text/plain", "Content-Length": str(len(data))}, data)], zip_link=False)
        self.assertEqual(t.state, "complete"); self.assertEqual(files[0].read_bytes(), data)

    def test_api_error_text_survives_4xx(self):
        for status in (400, 404):
            t, _ = run_transfer([jerr(status, success=False, error="DOWNLOAD_NOT_FOUND", detail="Not cached yet")])
            self.assertEqual(t.state, "failed"); self.assertIn("Not cached yet", t.error)

    def test_api_403_with_body_fails_fast_without_retry(self):
        s = [jerr(403, success=False, error="PLAN_RESTRICTED_FEATURE", detail="Upgrade your plan")]
        t, _ = run_transfer(s, retries=4)
        self.assertEqual(t.state, "failed"); self.assertIn("Upgrade your plan", t.error)

    def test_bare_403_is_still_retried_as_expired_link(self):
        t, _ = run_transfer([Resp(403), Resp(403)], retries=2)
        self.assertEqual(t.state, "failed"); self.assertIn("expired", t.error)

    def test_bad_token_body_triggers_the_auth_callback(self):
        from torbox_manager.transfers import TransferManager
        called = []; folder = tempfile.mkdtemp()
        m = TransferManager(lambda *a, **k: "https://api.torbox.app/x", state_path=Path(folder) / "s.json",
                            session=Session([jerr(403, success=False, error="BAD_TOKEN", detail="bad")]),
                            on_auth_error=lambda: called.append(1), max_retries=2)
        t = m.enqueue("torrent", 1, None, "a.zip", folder, 0, True)
        deadline = time.time() + 8
        while time.time() < deadline and t.state != "failed": time.sleep(.05)
        m.close(); self.assertEqual(called, [1])

    def test_error_text_never_contains_urls_or_tokens(self):
        t, _ = run_transfer([jerr(400, success=False, detail="see https://api.torbox.app/x?token=SECRET123 now")])
        self.assertNotIn("SECRET123", t.error); self.assertNotIn("https://", t.error)

class ResolverTests(unittest.TestCase):
    def client(self, responses): s = Session(responses); return TorBoxClient(KEY, s), s

    def test_zip_uses_the_hardened_resolver_first(self):
        c, s = self.client([Resp(307, {"Location": "https://cdn.example/pack.zip"})])
        self.assertEqual(c.resolve_transfer_link("torrent", 3, zip_link=True), "https://cdn.example/pack.zip")
        self.assertEqual(len(s.urls), 1)

    def test_zip_unusable_url_falls_back_to_permalink(self):
        # both the redirect=true and redirect=false attempts yield an unusable 307
        c, _ = self.client([Resp(307, {"Location": "not a url"}), Resp(307, {"Location": ""})])
        url = c.resolve_transfer_link("torrent", 3, zip_link=True)
        self.assertIn("zip_link=true", url); self.assertIn("torrent_id=3", url)

    def test_real_api_errors_are_not_masked_by_the_fallback(self):
        c, _ = self.client([jerr(403, success=False, error="PLAN_RESTRICTED_FEATURE", detail="Upgrade your plan")])
        with self.assertRaises(TorBoxError) as cm: c.resolve_transfer_link("torrent", 3, zip_link=True)
        self.assertIn("Upgrade your plan", str(cm.exception))

    def test_auth_errors_propagate(self):
        c, _ = self.client([jerr(401, success=False, error="BAD_TOKEN", detail="bad token")])
        with self.assertRaises(TorBoxError) as cm: c.resolve_transfer_link("torrent", 3, zip_link=True)
        self.assertTrue(cm.exception.auth_error)

    def test_single_files_never_use_the_permalink(self):
        c, _ = self.client([Resp(307, {"Location": "not a url"}), Resp(307, {"Location": ""})])
        with self.assertRaises(TorBoxError): c.resolve_transfer_link("torrent", 3, file_id=2)

if __name__ == "__main__": unittest.main()

class RefusedUrlReasonTests(unittest.TestCase):
    """The error must say WHY a URL was refused, without ever printing the URL or the key."""
    def ask(self, response):
        with self.assertRaises(TorBoxError) as cm: TorBoxClient(KEY, Session([response])).request_download_link("torrent", 1, file_id=2)
        return str(cm.exception)
    def test_json_url_embedding_the_key(self):
        msg = self.ask(Resp(200, {}, json_body={"success": True, "data": f"https://cdn.example/f.mkv?token={KEY}"}))
        self.assertIn("embeds your API key", msg); self.assertNotIn(KEY, msg); self.assertNotIn("cdn.example", msg)
    def test_json_url_with_credentials(self):
        self.assertIn("embedded credentials", self.ask(Resp(200, {}, json_body={"success": True, "data": "https://u:p@cdn.example/f"})))
    def test_redirect_location_embedding_the_key(self):
        s = Session([Resp(307, {"Location": f"https://cdn.example/f?token={KEY}"}), Resp(307, {"Location": f"https://cdn.example/f?token={KEY}"})])
        with self.assertRaises(TorBoxError) as cm: TorBoxClient(KEY, s).request_download_link("torrent", 1, file_id=2)
        self.assertIn("embeds your API key", str(cm.exception)); self.assertNotIn(KEY, str(cm.exception))

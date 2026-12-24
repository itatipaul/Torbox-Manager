from __future__ import annotations
import json, os, stat, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from torbox_manager.api import TorBoxClient, TorBoxError
from torbox_manager.models import DownloadKind, StatusGroup, normalize_download, normalize_user
from torbox_manager.store import Store
from torbox_manager.settings import KeyStore
from torbox_manager.formatting import fmt_datetime
FIX = Path(__file__).parent / "fixtures"
def fixture(name): return json.loads((FIX / name).read_text())
class Response:
    def __init__(self, body, status=200, headers=None): self._body, self.status_code, self.headers = body, status, headers or {}; self.ok = 200 <= status < 300
    def json(self): return self._body
class FakeSession:
    def __init__(self, responses): self.responses=list(responses); self.headers={}; self.calls=[]
    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        result=self.responses.pop(0)
        if isinstance(result, Exception): raise result
        return result
class NormalizationTests(unittest.TestCase):
    def test_three_kind_shapes_and_percent_progress(self):
        t=normalize_download(fixture("torrent.json"), DownloadKind.TORRENT)
        u=normalize_download(fixture("usenet.json"), DownloadKind.USENET)
        w=normalize_download(fixture("webdl.json"), DownloadKind.WEB)
        self.assertEqual(t.name, "linux.iso"); self.assertEqual(t.progress, .5)
        self.assertEqual(t.status_group, StatusGroup.DOWNLOADING); self.assertEqual(t.files[0].size, 1073741824)
        self.assertEqual(u.progress, 1); self.assertEqual(u.status_group, StatusGroup.READY)
        self.assertEqual(w.status_group, StatusGroup.READY)
    def test_queue_overrides_state_and_user_fields(self):
        self.assertEqual(normalize_download({"id": 1, "state": "completed"}, DownloadKind.TORRENT, True).status_group, StatusGroup.QUEUED)
        user=normalize_user(fixture("user.json"))
        self.assertEqual((user.email,user.plan,user.active_slots,user.total_slots), ("fixture@example.invalid",2,0,0))
    def test_unrecognized_fields_are_tolerated(self):
        item=normalize_download({"id":"bad", "progress":None}, DownloadKind.WEB)
        self.assertEqual(item.id, 0); self.assertEqual(item.status_group, StatusGroup.INACTIVE)
    def test_added_timestamp_aliases_normalize_and_format_in_local_time(self):
        expected=datetime(2026,12,13,4,30,tzinfo=timezone.utc)
        for field in ("created_at", "date_added", "added_at"):
            item=normalize_download({"id":1,field:"2026-12-13T04:30:00Z"},DownloadKind.TORRENT)
            self.assertEqual(item.created_at,expected)
            self.assertEqual(fmt_datetime(item.created_at),expected.astimezone().strftime("%Y-%m-%d %H:%M"))
        self.assertEqual(fmt_datetime(None),"")
class ApiTests(unittest.TestCase):
    def test_user_me_unwraps_standard_envelope(self):
        session=FakeSession([Response({"success":True,"data":fixture("user.json")})])
        client=TorBoxClient("secret",session=session)
        self.assertEqual(client.user_me().email,"fixture@example.invalid")
        self.assertEqual(session.calls[0][0], "https://api.torbox.app/v1/api/user/me")
        self.assertTrue(session.headers["Authorization"].startswith("Bearer "))
    def test_error_code_and_retry_after(self):
        session=FakeSession([Response({"success":False,"error":"RATE_LIMIT_EXCEEDED","detail":"Slow down"},429,{"Retry-After":"17"})])
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient("secret",session=session).user_me()
        self.assertEqual(ctx.exception.status,429); self.assertEqual(ctx.exception.retry_after,17)
        self.assertTrue(ctx.exception.retryable)
    def test_invalid_key_classification(self):
        session=FakeSession([Response({"success":False,"error":"BAD_TOKEN","detail":"invalid"},401)])
        with self.assertRaises(TorBoxError) as ctx: TorBoxClient("secret",session=session).user_me()
        self.assertTrue(ctx.exception.auth_error)
    def test_three_queues_are_requested_by_type(self):
        # 3 lists + 3 queues + account. Each empty list is a single response.
        import threading
        class RouteSession:
            def __init__(self): self.headers={}; self.calls=[]; self.lock=threading.Lock()
            def get(self, url, params=None, timeout=None):
                with self.lock: self.calls.append((url, params))
                if url.endswith("/user/me"): return Response({"success":True,"data":fixture("user.json")})
                return Response({"success":True,"data":[]})
        session=RouteSession()
        rows,user=TorBoxClient("secret",session=session).get_downloads()
        self.assertEqual(rows,[]); self.assertEqual(user.plan,2)
        # Requests are deliberately concurrent; assert all queue types were requested, not thread scheduling order.
        self.assertCountEqual([c[1]["type"] for c in session.calls if c[1] and "type" in c[1]], ["torrent","usenet","webdl"])
class StoreAndSecretsTests(unittest.TestCase):
    def test_store_snapshot_speed_and_history(self):
        store=Store(); d=normalize_download({"torrent_id":1,"state":"downloading","download_speed":12},DownloadKind.TORRENT)
        store.apply([d],normalize_user(fixture("user.json")))
        self.assertEqual(store.total_speeds(),(12,0)); self.assertEqual(len(store.items),1); self.assertIsNotNone(store.last_update)
        store.clear(); self.assertFalse(store.items)
    def test_file_fallback_is_private(self):
        with tempfile.TemporaryDirectory() as td, patch.object(KeyStore,"_secret_tool",side_effect=FileNotFoundError()):
            store=KeyStore(); store.path=Path(td)/"config"/"api-key"
            self.assertEqual(store.set("test-secret"),"file")
            self.assertEqual(stat.S_IMODE(store.path.stat().st_mode),0o600)
            self.assertEqual(store.get(),"test-secret")
            store.clear(); self.assertIsNone(store.get())
if __name__ == "__main__": unittest.main()

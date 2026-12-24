"""get_downloads runs its 7 requests concurrently without changing the result."""
from __future__ import annotations
import threading, time, unittest
from torbox_manager.api import TorBoxClient, TorBoxError

KEY = "parallel-test-key"

class Resp:
    def __init__(self, status, data): self.status_code, self._data, self.headers, self.ok = status, data, {}, status < 400
    def json(self): return {"success": self.ok, "data": self._data, "detail": "boom" if not self.ok else ""}

class Session:
    """Answers each list endpoint after `delay` seconds and records how many were in flight at once."""
    def __init__(self, delay=0.2, failures=None):
        self.delay, self.failures, self.headers = delay, failures or {}, {}
        self.lock, self.active, self.peak, self.paths = threading.Lock(), 0, 0, []
    def get(self, url, params=None, **kw):
        path = url.split("/v1/api/")[-1]; params = params or {}
        with self.lock:
            self.active += 1; self.peak = max(self.peak, self.active); self.paths.append(path)
        try:
            time.sleep(self.delay)
            key = path + (":" + params["type"] if "type" in params else "")
            if key in self.failures: return Resp(self.failures[key], None)
            if path == "user/me": return Resp(200, {"email": "a@b.c", "plan": 1})
            ids = {"torrents/mylist": 1, "usenet/mylist": 2, "webdl/mylist": 3,
                   "queued/getqueued:torrent": 4, "queued/getqueued:usenet": 5, "queued/getqueued:webdl": 6}
            return Resp(200, [{"id": ids[key], "name": f"item{ids[key]}"}])
        finally:
            with self.lock: self.active -= 1

class ParallelLoadTests(unittest.TestCase):
    def test_result_order_is_unchanged(self):
        downloads, user = TorBoxClient(KEY, Session(delay=0.01)).get_downloads()
        self.assertEqual([(d.kind.value, d.id) for d in downloads],
                         [("torrent", 1), ("usenet", 2), ("web", 3), ("torrent", 4), ("usenet", 5), ("web", 6)])
        self.assertEqual(user.email, "a@b.c")

    def test_requests_overlap_and_total_time_drops(self):
        session = Session(delay=0.25); started = time.monotonic()
        TorBoxClient(KEY, session).get_downloads()
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(session.peak, 3)          # really concurrent
        self.assertLessEqual(session.peak, 4)             # but capped (gentle on rate limits)
        self.assertLess(elapsed, 1.2)                     # sequential would be 7 x 0.25 = 1.75 s

    def test_first_failure_in_fixed_order_is_raised(self):
        session = Session(delay=0.01, failures={"torrents/mylist": 500, "usenet/mylist": 401})
        with self.assertRaises(TorBoxError) as cm: TorBoxClient(KEY, session).get_downloads()
        self.assertEqual(cm.exception.status, 500)

    def test_auth_error_still_surfaces(self):
        with self.assertRaises(TorBoxError) as cm: TorBoxClient(KEY, Session(delay=0.01, failures={"user/me": 401})).get_downloads()
        self.assertTrue(cm.exception.auth_error)

    def test_error_does_not_wait_for_slow_requests(self):
        session = Session(delay=1.0, failures={"torrents/mylist": 500}); started = time.monotonic()
        with self.assertRaises(TorBoxError): TorBoxClient(KEY, session).get_downloads()
        self.assertLess(time.monotonic() - started, 1.6)   # not 1 s per batch of queued requests

if __name__ == "__main__": unittest.main()

"""The account data check must reveal field shapes and the AirLock flag, and never any private value."""
from __future__ import annotations
import unittest
import requests
from torbox_manager.account_probe import describe, run_probe

SECRETS = ["me@example.com", "SecretReferralCode", "My.Private.Movie.2024", "deadbeefdeadbeef", "https://cdn.example/x?token=zzz", "the-api-key"]
GB = 1024 ** 3

class Resp:
    def __init__(self, status, body): self.status_code, self._body = status, body
    def json(self):
        if self._body is None: raise ValueError("no json")
        return self._body

class Session:
    def __init__(self, routes): self.routes, self.calls = routes, []
    def get(self, url, params=None, timeout=None):
        path = url.split("/v1/api/")[-1]; self.calls.append((path, params))
        value = self.routes.get(path)
        if isinstance(value, Exception): raise value
        return value if value is not None else Resp(404, {"success": False, "error": "NOT_FOUND"})

class Client:
    base_url = "https://api.torbox.app/v1/api"
    def __init__(self, routes, rows):
        self.session, self._rows = Session(routes), rows
    def _all_pages(self, path, bypass, extra=None): return self._rows.get(path, [])

ME = {"success": True, "data": {"email": SECRETS[0], "plan": 2, "total_downloaded": 37, "user_referral": SECRETS[1], "auth_id": 123456789,
      "download_stats": [{"date": "2026-12-12", "bytes": 5 * GB}], "settings": {"seed_torrents": 1}}}
ROWS = {"torrents/mylist": [{"id": 1, "name": SECRETS[2], "hash": SECRETS[3], "size": 3 * GB, "airlocked": True, "link": SECRETS[4], "created_at": "2099-01-01T00:00:00Z"},
                            {"id": 2, "name": "x", "size": 9 * GB, "airlocked": False}],
        "usenet/mylist": [{"id": 3, "name": "y", "size": 2 * GB, "airlocked": 1}], "webdl/mylist": []}

class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.client = Client({"user/me": Resp(200, ME), "user/stats": Resp(200, {"success": True, "data": {"bandwidth": [{"date": "2026-12-12", "total": 7}], "airlock_used": 0}})}, ROWS)
        self.text = run_probe(self.client)
    def test_shows_field_names_and_numbers(self):
        for expected in ("data.plan: number = 2", "data.total_downloaded: number = 37", "data.download_stats: list (1 items)",
                         "data.download_stats[0].bytes: number = 5368709120", "data.user_referral: text (length 18)"):
            self.assertIn(expected, self.text)
    def test_reports_the_airlock_flag_and_sizes(self):
        self.assertIn("items loaded: 3", self.text); self.assertIn("{'airlocked': 3}", self.text)
        self.assertIn("items with a truthy airlock flag: 2, total size 5GB", self.text)
        for line in ("  airlocked=True: 1 item(s)", "  airlocked=False: 1 item(s)", "  airlocked=1: 1 item(s)"): self.assertIn(line, self.text)
    def test_library_totals_are_reported_per_date_field(self):
        self.assertIn("== library totals for the last 30 days", self.text)
        self.assertIn("created_at: on 1 items;", self.text)          # only the first fake row has a date (far future: outside the window)
        self.assertIn("cached_at: on 0 items;", self.text)
    def test_candidate_endpoints_report_status_and_shape(self):
        self.assertIn("user/stats: HTTP 200", self.text); self.assertIn("airlock_used: number = 0", self.text)
        self.assertIn("user/usage: HTTP 404", self.text); self.assertIn("error code: NOT_FOUND", self.text)
        self.assertIn("user/stats?general=true&bandwidth=true", self.text)
    def test_no_private_values_leak(self):
        for secret in SECRETS: self.assertNotIn(secret, self.text)
        self.assertNotIn("123456789", self.text)           # numeric ids are reduced to "number"
    def test_network_errors_are_reported_not_raised(self):
        client = Client({"user/me": requests.ConnectionError("boom https://x?token=zzz")}, {})
        text = run_probe(client)
        self.assertIn("request failed (ConnectionError)", text); self.assertNotIn("zzz", text)
    def test_describe_limits_depth(self):
        deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}
        self.assertLessEqual(len(describe(deep)), 8)

if __name__ == "__main__": unittest.main()

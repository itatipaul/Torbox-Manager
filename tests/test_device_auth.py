from __future__ import annotations
import threading
import unittest
import requests
from torbox_manager.device_auth import (MAX_TRANSIENT_FAILURES, DeviceAuthError, DeviceAuthTransient,
                                        DeviceCode, TorBoxDeviceAuth)


class Response:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self.ok = status < 400
        self.body = body
        self.headers = headers or {}
    def json(self): return self.body


class Session:
    def __init__(self, get=None, posts=()):
        self.get_response = get
        self.post_responses = list(posts)
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.get_response
    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        item = self.post_responses.pop(0)
        if isinstance(item, Exception): raise item
        return item


class FastCancel:
    """Event-shaped object whose wait returns immediately for polling unit tests."""
    def is_set(self): return False
    def wait(self, _timeout): return False


class DeviceAuthTests(unittest.TestCase):
    def test_start_requests_app_identity_and_parses_device_code(self):
        response = Response(200, {"success": True, "data": {
            "device_code": "private-device-code", "code": "123456", "interval": 5,
            "expires_in": 600, "verification_url": "https://torbox.app/oauth/device",
            "verification_url_complete": "https://torbox.app/oauth/device?code=123456",
            "friendly_verification_url": "https://tor.box/link"}})
        session = Session(get=response)
        device = TorBoxDeviceAuth(session).start()
        self.assertEqual(device.code, "123456")
        self.assertEqual(device.device_code, "private-device-code")
        self.assertEqual(device.interval, 5)
        self.assertEqual(device.expires_in, 600)
        self.assertEqual(device.verification_url_complete, "https://torbox.app/oauth/device?code=123456")
        self.assertEqual(session.calls[0][2]["params"], {"app": "TorBoxManager"})
        self.assertNotIn("password", str(session.calls))

    def test_poll_treats_not_yet_authorized_as_pending_and_reads_access_token(self):
        pending = Response(400, {"success": False, "error": "DEVICE_CODE_NOT_USED", "detail": "pending"})
        approved = Response(200, {"success": True, "data": {"access_token": "account-token", "token_type": "Bearer"}})
        session = Session(posts=[pending, approved])
        auth = TorBoxDeviceAuth(session)
        self.assertIsNone(auth.token_once("device-id"))
        self.assertEqual(auth.token_once("device-id"), "account-token")
        self.assertEqual(session.calls[0][2]["json"], {"device_code": "device-id"})

    def test_wait_polls_until_approved(self):
        pending = Response(400, {"success": False, "error": "DEVICE_CODE_NOT_USED", "detail": "pending"})
        approved = Response(200, {"success": True, "data": {"access_token": "granted-token"}})
        auth = TorBoxDeviceAuth(Session(posts=[pending, approved]))
        device = DeviceCode("id", "123456", 2, 300, "https://torbox.app/oauth/device", "", "")
        self.assertEqual(auth.wait_for_approval(device, FastCancel()), "granted-token")

    def test_cancelled_wait_does_not_poll(self):
        cancel = threading.Event(); cancel.set()
        auth = TorBoxDeviceAuth(Session())
        device = DeviceCode("id", "123456", 2, 300, "https://torbox.app/oauth/device", "", "")
        with self.assertRaisesRegex(DeviceAuthError, "cancelled"):
            auth.wait_for_approval(device, cancel)

    def test_used_or_invalid_device_code_is_not_reported_as_pending(self):
        auth = TorBoxDeviceAuth(Session(posts=[Response(400, {
            "success": False, "error": "DEVICE_CODE_USED", "detail": "Start again"})]))
        with self.assertRaisesRegex(DeviceAuthError, "Start again"):
            auth.token_once("already-used")


class ResilientPollingTests(unittest.TestCase):
    PENDING = Response(400, {"success": False, "error": "DEVICE_CODE_NOT_USED", "detail": "pending"})
    APPROVED = Response(200, {"success": True, "data": {"access_token": "granted-token"}})
    def device(self): return DeviceCode("id", "123456", 0, 300, "https://torbox.app/oauth/device", "", "")   # interval 0: no real waiting
    def wait(self, posts):
        return TorBoxDeviceAuth(Session(posts=posts)).wait_for_approval(self.device(), threading.Event())

    def test_dropped_connections_do_not_end_the_sign_in(self):
        posts = [requests.ConnectionError("boom"), requests.Timeout("slow"), self.PENDING, self.APPROVED]
        self.assertEqual(self.wait(posts), "granted-token")
    def test_rate_limit_and_server_errors_are_retried(self):
        posts = [Response(429, {}, {"Retry-After": "0"}), Response(502, None), Response(503, None), self.APPROVED]
        self.assertEqual(self.wait(posts), "granted-token")
    def test_failure_counter_resets_after_a_good_poll(self):
        flaky = [requests.ConnectionError("x")] * (MAX_TRANSIENT_FAILURES - 1)
        self.assertEqual(self.wait(flaky + [self.PENDING] + flaky + [self.APPROVED]), "granted-token")
    def test_gives_up_after_repeated_failures_and_says_why(self):
        with self.assertRaises(DeviceAuthError) as cm:
            self.wait([requests.ConnectionError("secret https://x?token=abc")] * MAX_TRANSIENT_FAILURES)
        self.assertIn("ConnectionError", str(cm.exception)); self.assertNotIn("abc", str(cm.exception))
        self.assertNotIsInstance(cm.exception, DeviceAuthTransient)
    def test_real_api_errors_still_fail_immediately(self):
        bad = Response(400, {"success": False, "error": "DEVICE_CODE_USED", "detail": "Start again"})
        with self.assertRaisesRegex(DeviceAuthError, "Start again"): self.wait([bad])
    def test_cancel_during_backoff_stops_quickly(self):
        cancel = threading.Event(); cancel.set()
        with self.assertRaisesRegex(DeviceAuthError, "cancelled"):
            TorBoxDeviceAuth(Session(posts=[])).wait_for_approval(self.device(), cancel)

    def test_progress_callback_reports_failures_then_recovery(self):
        events = []
        posts = [requests.ConnectionError("x"), requests.Timeout("y"), self.APPROVED]
        token = TorBoxDeviceAuth(Session(posts=posts)).wait_for_approval(self.device(), threading.Event(),
                                                                          on_retry=lambda n, why: events.append((n, why)))
        self.assertEqual(token, "granted-token")
        self.assertEqual(events, [(1, "ConnectionError"), (2, "Timeout"), (0, "")])
    def test_a_failing_progress_callback_never_breaks_sign_in(self):
        def boom(*_): raise RuntimeError("ui gone")
        token = TorBoxDeviceAuth(Session(posts=[requests.ConnectionError("x"), self.APPROVED])).wait_for_approval(
            self.device(), threading.Event(), on_retry=boom)
        self.assertEqual(token, "granted-token")
    def test_own_session_uses_a_fresh_connection_per_request(self):
        auth = TorBoxDeviceAuth()
        self.assertEqual(auth.session.headers["Connection"], "close")
        self.assertTrue(auth.session.headers["User-Agent"].startswith("TorBoxManager/"))
    def test_default_timeouts_are_short_so_failures_surface_quickly(self):
        connect, read = TorBoxDeviceAuth().timeout
        self.assertLessEqual(connect, 10); self.assertLessEqual(read, 15)

if __name__ == "__main__": unittest.main()

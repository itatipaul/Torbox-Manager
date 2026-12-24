from __future__ import annotations
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from torbox_manager.webhook import WebhookConfig, WebhookConfigStore, WebhookDispatcher, validate_webhook_url


def public_dns(host, port, type):
    return [(None, None, None, None, ("93.184.216.34", port))]


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = WebhookConfigStore(Path(self.tmp.name) / "webhook.json")
        self.store.resolver = public_dns

    def test_url_requires_https_public_targets_and_rejects_ambiguous_authority(self):
        self.assertEqual(validate_webhook_url("https://hooks.example.test/path", resolver=public_dns), "https://hooks.example.test/path")
        for url in ("http://hooks.example/", "https://localhost/hook", "https://foo.local/hook",
                    "https://user:pass@hooks.example/", "https://hooks.example/?key=x",
                    "https://127.0.0.1/hook", "https://[::1]/hook", "https:///missing"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_webhook_url(url, resolver=public_dns)

    def test_all_dns_answers_must_be_public(self):
        def mixed(host, port, type):
            return public_dns(host, port, type) + [(None, None, None, None, ("10.0.0.8", port))]
        with self.assertRaises(ValueError):
            validate_webhook_url("https://hooks.example/", resolver=mixed)

    def test_config_defaults_off_and_persists_with_private_permissions(self):
        self.assertEqual(self.store.load(), WebhookConfig())
        self.store.save(WebhookConfig(True, "https://hooks.example/hook"))
        self.assertEqual(stat.S_IMODE(self.store.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.store.path.parent.stat().st_mode), 0o700)
        self.assertEqual(self.store.load(), WebhookConfig(True, "https://hooks.example/hook"))

    def test_disabled_or_unrecognized_event_never_sends(self):
        client = Mock()
        dispatcher = WebhookDispatcher(self.store, client, resolver=public_dns)
        self.assertFalse(dispatcher.dispatch(Mock(event="completed")))
        self.store.save(WebhookConfig(True, "https://hooks.example/hook"))
        self.assertFalse(dispatcher.dispatch(Mock(event="progress")))
        client.post.assert_not_called()

    def test_sends_whitelisted_payload_with_timeout_and_redirects_disabled(self):
        self.store.save(WebhookConfig(True, "https://hooks.example/hook"))
        client = Mock()
        client.post.return_value.status_code = 204
        event = SimpleNamespace(event="completed", download_id=42, kind="torrent", name="release", state="Finished", secret="should-not-leak")
        dispatcher = WebhookDispatcher(self.store, client, resolver=public_dns)
        self.assertTrue(dispatcher.dispatch(event))
        kwargs = client.post.call_args.kwargs
        self.assertEqual(kwargs["timeout"], (3, 5))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["json"], {"event": "completed", "download": {"id": 42, "kind": "torrent", "name": "release", "state": "Finished"}})
        self.assertNotIn("secret", json.dumps(kwargs["json"]))

    def test_failed_request_configuration_rejected_before_send_and_redirect_is_not_success(self):
        self.store.save(WebhookConfig(True, "https://hooks.example/hook"))
        client = Mock()
        client.post.return_value.status_code = 302
        self.assertFalse(WebhookDispatcher(self.store, client, resolver=public_dns).dispatch(
            SimpleNamespace(event="failed", download_id=1, kind="usenet", name="x", state="error")))
        self.assertEqual(client.post.call_count, 1)

    def test_request_errors_are_suppressed_without_echoing_url(self):
        self.store.save(WebhookConfig(True, "https://hooks.example/private"))
        client = Mock()
        client.post.side_effect = __import__("requests").ConnectionError("connection failed")
        event = SimpleNamespace(event="stalled", download_id=2, kind="torrent", name="x", state="stalled")
        self.assertFalse(WebhookDispatcher(self.store, client, resolver=public_dns).dispatch(event))


if __name__ == "__main__":
    unittest.main()

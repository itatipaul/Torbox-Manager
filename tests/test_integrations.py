"""Offline tests for optional third-party service integrations."""
from __future__ import annotations
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from torbox_manager.integrations import IntegrationClient, IntegrationProfile, IntegrationStore, validate_base_url


class Response:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self.ok = status < 400
        self._body = body or {}
    def json(self): return self._body


class FakeSession:
    def __init__(self, response=None): self.response = response or Response(200, {"version": "1.2.3"}); self.calls = []
    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.response


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = IntegrationStore(root / "integrations.json", root / "secrets")
        # Keep these tests offline and exercise the private-file fallback.
        self.secret_tool = patch.object(self.store, "_secret_tool", return_value=subprocess.CompletedProcess([], 1, "", ""))
        self.secret_tool.start(); self.addCleanup(self.secret_tool.stop)
        self.addCleanup(self.tmp.cleanup)

    def configure(self, service, **kwargs):
        profile = IntegrationProfile(base_url=f"http://127.0.0.1:8899/{service}", **kwargs)
        self.store.save_profile(service, profile)
        self.store.set_secret(service, "private-test-token")

    def test_url_validation_rejects_credentials_query_and_non_http(self):
        self.assertEqual(validate_base_url("https://host.example/proxy/"), "https://host.example/proxy")
        for value in ("ftp://example.com", "http://user:pass@host/", "http://host/?token=x", "http:///missing"):
            with self.subTest(value=value), self.assertRaises(ValueError): validate_base_url(value)

    def test_profile_json_excludes_secrets_and_files_have_private_modes(self):
        self.configure("sonarr", scan_path="/media/complete")
        raw = self.store.config_path.read_text()
        self.assertNotIn("private-test-token", raw)
        self.assertEqual(stat.S_IMODE(self.store.config_path.stat().st_mode), 0o600)
        secret_path = self.store._secret_path("sonarr")
        self.assertEqual(stat.S_IMODE(secret_path.stat().st_mode), 0o600)
        self.assertEqual(secret_path.read_text(), "private-test-token")
        self.assertEqual(stat.S_IMODE(self.store.secrets_dir.stat().st_mode), 0o700)

    def test_sonarr_test_uses_read_only_health_endpoint_and_api_header(self):
        self.configure("sonarr")
        session = FakeSession()
        message = IntegrationClient(self.store, session).test_connection("sonarr")
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "GET")
        self.assertTrue(url.endswith("/sonarr/api/v3/system/status"))
        self.assertEqual(kwargs["headers"]["X-Api-Key"], "private-test-token")
        self.assertEqual(kwargs["timeout"], (4, 12))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertIn("version 1.2.3", message)

    def test_sonarr_and_radarr_send_the_documented_completed_download_scan(self):
        for service, command in (("sonarr", "DownloadedEpisodesScan"), ("radarr", "DownloadedMoviesScan")):
            with self.subTest(service=service):
                self.configure(service, scan_path="/srv/downloads/ready")
                session = FakeSession()
                message = IntegrationClient(self.store, session).perform_action(service)
                method, url, kwargs = session.calls[0]
                self.assertEqual(method, "POST")
                self.assertTrue(url.endswith("/api/v3/command"))
                self.assertEqual(kwargs["json"], {"name": command, "path": "/srv/downloads/ready"})
                self.assertIn("scan queued", message)

    def test_arr_scan_requires_absolute_service_visible_path(self):
        self.configure("radarr", scan_path="relative")
        session = FakeSession()
        with self.assertRaisesRegex(ValueError, "absolute"):
            IntegrationClient(self.store, session).perform_action("radarr")
        self.assertEqual(session.calls, [])

    def test_plex_refreshes_only_a_configured_numeric_section(self):
        self.configure("plex", section_id="7")
        session = FakeSession()
        IntegrationClient(self.store, session).perform_action("plex")
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/plex/library/sections/7/refresh"))
        self.assertEqual(kwargs["headers"]["X-Plex-Token"], "private-test-token")

    def test_jellyfin_triggers_explicit_library_scan_with_token_header(self):
        self.configure("jellyfin")
        session = FakeSession()
        IntegrationClient(self.store, session).perform_action("jellyfin")
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith("/jellyfin/Library/Refresh"))
        self.assertEqual(kwargs["headers"]["X-Emby-Token"], "private-test-token")

    def test_prowlarr_tests_and_lists_indexers_without_claiming_torbox_support(self):
        self.configure("prowlarr")
        session = FakeSession(Response(200, [{"name": "Example Indexer"}]))
        client = IntegrationClient(self.store, session)
        self.assertIn("successful", client.test_connection("prowlarr"))
        result = client.perform_action("prowlarr")
        self.assertIn("1 configured indexer", result)
        self.assertIn("does not connect Prowlarr to TorBox", result)
        self.assertEqual(session.calls[1][0], "GET")
        self.assertTrue(session.calls[1][1].endswith("/api/v1/indexer"))

    def test_redirects_and_http_errors_are_sanitized(self):
        self.configure("sonarr")
        redirect = FakeSession(Response(302, {"message": "private-test-token"}))
        with self.assertRaisesRegex(RuntimeError, "redirects are blocked") as caught:
            IntegrationClient(self.store, redirect).test_connection("sonarr")
        self.assertNotIn("private-test-token", str(caught.exception))
        failure = FakeSession(Response(401, {"message": "private-test-token"}))
        with self.assertRaisesRegex(RuntimeError, "rejected the credential") as caught:
            IntegrationClient(self.store, failure).test_connection("sonarr")
        self.assertNotIn("private-test-token", str(caught.exception))

    def test_missing_credential_fails_before_request(self):
        self.store.save_profile("jellyfin", IntegrationProfile("http://localhost:8096"))
        session = FakeSession()
        with self.assertRaisesRegex(ValueError, "credential"):
            IntegrationClient(self.store, session).test_connection("jellyfin")
        self.assertFalse(session.calls)


if __name__ == "__main__":
    unittest.main()

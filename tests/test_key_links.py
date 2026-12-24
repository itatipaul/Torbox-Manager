"""Links that contain the API key: refused by default, allowed only on request, never leaked in messages."""
from __future__ import annotations
import json, os, subprocess, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
from torbox_manager.api import TorBoxClient, TorBoxError
from torbox_manager.settings import Settings

KEY = "unit-test-secret-key"
ROOT = Path(__file__).resolve().parents[1]

class Resp:
    def __init__(self, status, body=None, headers=None): self.status_code, self._b, self.headers, self.ok = status, body, headers or {}, status < 400
    def json(self):
        if self._b is None: raise ValueError
        return self._b
class Session:
    def __init__(self, *responses): self.responses, self.headers = list(responses), {}
    def get(self, url, params=None, **kw): return self.responses.pop(0)

def json_link(url): return Resp(200, {"success": True, "data": url})
KEYED = f"https://cdn.example/dl/x?token={KEY}"

class KeyLinkTests(unittest.TestCase):
    def ask(self, *responses, **kw): return TorBoxClient(KEY, Session(*responses)).request_download_link("torrent", 1, file_id=2, **kw)
    def test_refused_by_default_and_flagged_for_the_ui(self):
        with self.assertRaises(TorBoxError) as cm: self.ask(json_link(KEYED))
        self.assertTrue(cm.exception.key_in_link); self.assertNotIn(KEY, str(cm.exception)); self.assertIn("Preferences", str(cm.exception))
    def test_allowed_per_call(self):
        self.assertEqual(self.ask(json_link(KEYED), allow_key_in_url=True), KEYED)
    def test_allowed_by_the_client_preference_and_per_call_override_wins(self):
        client = TorBoxClient(KEY, Session(json_link(KEYED), json_link(KEYED))); client.allow_key_links = True
        self.assertEqual(client.request_download_link("torrent", 1, file_id=2), KEYED)
        with self.assertRaises(TorBoxError): client.request_download_link("torrent", 1, file_id=2, allow_key_in_url=False)
    def test_redirect_form_is_covered_too(self):
        redirect = lambda: Resp(307, None, {"Location": KEYED})
        with self.assertRaises(TorBoxError) as cm: self.ask(redirect(), redirect())
        self.assertTrue(cm.exception.key_in_link)
        self.assertEqual(self.ask(redirect(), allow_key_in_url=True), KEYED)
    def test_other_refusals_are_never_bypassed_or_flagged(self):
        for bad in ("https://user:pw@cdn.example/x", "ftp://cdn.example/x", "https://cdn.example/a b"):
            with self.assertRaises(TorBoxError) as cm: self.ask(json_link(bad), allow_key_in_url=True)
            self.assertFalse(cm.exception.key_in_link, bad)
    def test_zip_fallback_resolver_respects_the_preference(self):
        client = TorBoxClient(KEY, Session(json_link(KEYED))); client.allow_key_links = True
        self.assertEqual(client.resolve_transfer_link("torrent", 1, zip_link=True), KEYED)

class SettingsTests(unittest.TestCase):
    def test_default_off_and_non_bool_values_are_reset(self):
        self.assertFalse(Settings().allow_key_links)
        s = Settings(); s.allow_key_links = "yes"; self.assertFalse(Settings._normalize(s).allow_key_links)
    def test_workspace_preferences_normalize_and_round_trip(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}):
            s = Settings(library_view="list", last_page="transfers", sidebar_visible=False)
            s.save()
            loaded = Settings.load()
            self.assertEqual(loaded.library_view, "list")
            self.assertEqual(loaded.last_page, "transfers")
            self.assertFalse(loaded.sidebar_visible)
        invalid = Settings(library_view="poster", last_page="secret-page", sidebar_visible="no")
        Settings._normalize(invalid)
        self.assertEqual(invalid.library_view, "grid")
        self.assertEqual(invalid.last_page, "dashboard")
        self.assertTrue(invalid.sidebar_visible)

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}):
            s = Settings(); s.allow_key_links = True; s.save()
            self.assertTrue(Settings.load().allow_key_links)

def gtk_ready():
    try:
        import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); from gi.repository import Gtk, Adw  # noqa: F401
    except Exception: return False
    return bool(shutil.which("xvfb-run"))

@unittest.skipUnless(gtk_ready(), "needs GTK 4, libadwaita and xvfb-run")
class PlayFlowEndToEnd(unittest.TestCase):
    def test_play_and_copy_through_the_real_window(self):
        out = subprocess.run(["xvfb-run", "-a", sys.executable, str(ROOT / "tests" / "play_flow_check.py"), str(ROOT)],
                             capture_output=True, text=True, timeout=120, env={**os.environ, "GDK_BACKEND": "x11"})
        failed = [line for line in out.stdout.splitlines() if line.startswith("FAIL")]
        self.assertEqual(failed, [], out.stdout[-1500:] + out.stderr[-500:])
        self.assertIn("DONE 13 / 13", out.stdout)

if __name__ == "__main__": unittest.main()

class VisualPreferenceTests(unittest.TestCase):
    def test_invalid_visual_preferences_fall_back_safely(self):
        settings = Settings(theme="neon", accent="ultraviolet")
        Settings._normalize(settings)
        self.assertEqual(settings.theme, "dark")
        self.assertEqual(settings.accent, "green")

    def test_valid_visual_preferences_are_preserved(self):
        settings = Settings(theme="system", accent="purple")
        Settings._normalize(settings)
        self.assertEqual(settings.theme, "system")
        self.assertEqual(settings.accent, "purple")

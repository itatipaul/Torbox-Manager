"""Offline coverage for the account and automation feature set."""
from __future__ import annotations
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from torbox_manager.models import normalize_user
from torbox_manager.settings import Settings


class AccountNormalizationTests(unittest.TestCase):
    def test_documented_subscription_and_lifetime_usage_fields(self):
        user = normalize_user({
            "email": "member@example.test", "plan": 2, "is_subscribed": True,
            "premium_expires_at": "2027-01-02T03:04:05Z", "total_downloaded": 42,
            "total_bytes_downloaded": 1024, "total_bytes_uploaded": 512,
            "torrents_downloaded": 30, "web_downloads_downloaded": 7,
            "usenet_downloads_downloaded": 5, "additional_concurrent_slots": 3,
            "long_term_storage": True,
        })
        self.assertEqual(user.plan, 2)
        self.assertTrue(user.is_subscribed)
        self.assertEqual(user.premium_expires_at, datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        self.assertEqual((user.total_downloaded, user.total_bytes_downloaded, user.total_bytes_uploaded), (42, 1024, 512))
        self.assertEqual((user.torrents_downloaded, user.web_downloads_downloaded, user.usenet_downloads_downloaded), (30, 7, 5))
        self.assertEqual(user.additional_concurrent_slots, 3)
        self.assertTrue(user.long_term_storage)

    def test_missing_or_malformed_usage_is_unknown_not_invented(self):
        user = normalize_user({"plan": "bad", "total_bytes_downloaded": "invalid"})
        self.assertEqual(user.plan, 0)
        self.assertIsNone(user.premium_expires_at)
        self.assertIsNone(user.total_bytes_downloaded)
        self.assertIsNone(user.total_downloaded)
        self.assertEqual(user.download_stats, {})

    def test_nested_download_stats_are_preserved_if_returned(self):
        user = normalize_user({"download_stats": {"daily": 12, "period": "30d"}})
        self.assertEqual(user.download_stats, {"daily": 12, "period": "30d"})


class AutomationSettingsTests(unittest.TestCase):
    def test_rules_are_off_by_default(self):
        settings = Settings()
        self.assertFalse(settings.automation_auto_resume)
        self.assertFalse(settings.automation_auto_download_ready)
        self.assertEqual(settings.automation_downloaded, [])

    def test_rules_and_download_dedup_markers_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            settings = Settings(automation_auto_resume=True, automation_auto_download_ready=True,
                                automation_downloaded=["a" * 64])
            with patch.object(Settings, "_path", return_value=path):
                settings.save()
                loaded = Settings.load()
            self.assertTrue(loaded.automation_auto_resume)
            self.assertTrue(loaded.automation_auto_download_ready)
            self.assertEqual(loaded.automation_downloaded, ["a" * 64])

    def test_malformed_automation_preferences_are_normalized(self):
        settings = Settings(automation_auto_resume="yes", automation_auto_download_ready=1,
                            automation_downloaded="not-a-list")
        Settings._normalize(settings)
        self.assertFalse(settings.automation_auto_resume)
        self.assertFalse(settings.automation_auto_download_ready)
        self.assertEqual(settings.automation_downloaded, [])


if __name__ == "__main__":
    unittest.main()

"""Account card logic: AirLock usage/limits, size formatting, referral link, usage chart data."""
from __future__ import annotations
import unittest
from datetime import date, datetime, timezone
from torbox_manager.account_stats import (GB, TB, airlock_dots, airlock_limit, airlock_percent, airlock_used, format_size,
                                          library_usage_points, nice_ticks, referral_link, smooth_curve, usage_points_from_stats,
                                          weekly_totals, window_total)
from torbox_manager.models import Download, DownloadKind, StatusGroup, normalize_user

def dl(size, group): return Download(id=1, kind=DownloadKind.TORRENT, name="x", size=size, status_group=group)

class FormatTests(unittest.TestCase):
    def test_matches_torbox_web_style(self):
        self.assertEqual([format_size(v) for v in (0, 512, 1536, 80.01 * GB, TB, 300 * GB)],
                         ["0B", "512B", "1.5KB", "80.01GB", "1TB", "300GB"])
    def test_none_and_negative(self):
        self.assertEqual(format_size(None), "—"); self.assertEqual(format_size(-5), "0B")

class AirlockTests(unittest.TestCase):
    def test_limits_follow_the_plan_ids(self):
        self.assertEqual([airlock_limit(p) for p in (0, 1, 2, 3, None, 99)], [0, 300 * GB, TB, 500 * GB, 0, 0])
    def test_used_sums_only_airlocked_items(self):
        items = [dl(10 * GB, StatusGroup.AIRLOCKED), dl(5 * GB, StatusGroup.AIRLOCKED), dl(900 * GB, StatusGroup.READY), dl(7 * GB, StatusGroup.SEEDING)]
        self.assertEqual(airlock_used(items), 15 * GB)
    def test_percent_is_clamped_and_safe_without_a_limit(self):
        self.assertEqual(airlock_percent(0, TB), 0.0); self.assertEqual(airlock_percent(TB // 2, TB), 50.0)
        self.assertEqual(airlock_percent(2 * TB, TB), 100.0); self.assertEqual(airlock_percent(5, 0), 0.0)
    def test_dots(self):
        self.assertEqual([airlock_dots(u, TB) for u in (0, 1, TB // 2, TB, 2 * TB)], [0, 1, 12, 24, 24])
        self.assertEqual(airlock_dots(5, 0), 0)

class ReferralTests(unittest.TestCase):
    def test_link_and_empty(self):
        self.assertEqual(referral_link(" ABC123 "), "https://torbox.app/subscription?referral=ABC123")
        self.assertEqual(referral_link(""), ""); self.assertEqual(referral_link(None), "")
    def test_user_model_reads_the_code(self):
        self.assertEqual(normalize_user({"email": "a@b.c", "plan": 2, "user_referral": "XYZ"}).referral_code, "XYZ")
        self.assertEqual(normalize_user({"email": "a@b.c"}).referral_code, "")

class UsageChartDataTests(unittest.TestCase):
    TODAY = date(2026, 12, 13)
    def test_mapping_and_list_shapes_are_understood(self):
        mapping = {"2026-12-12": 5, "2026-12-13": 7}
        rows = [{"date": "2026-12-12", "bytes": 5}, {"day": "2026-12-13T08:00:00Z", "total": 7}]
        expected = [(date(2026, 12, 12), 5), (date(2026, 12, 13), 7)]
        self.assertEqual(usage_points_from_stats(mapping), expected)
        self.assertEqual(usage_points_from_stats(rows), expected)
        self.assertEqual(usage_points_from_stats({"usage": rows}), expected)
    def test_unrecognised_shapes_give_nothing(self):
        for junk in (None, {}, [], "x", {"a": "b"}, [{"foo": 1}], {"2026-12-12": "lots"}, {"2026-12-12": True}):
            self.assertEqual(usage_points_from_stats(junk), [])
    def test_weekly_grouping_covers_the_whole_period_and_ignores_old_days(self):
        points = [(date(2026, 12, 13), 3), (date(2026, 12, 8), 4), (date(2026, 11, 20), 6), (date(2026, 9, 1), 999)]
        weeks = weekly_totals(points, today=self.TODAY)
        self.assertEqual(weeks[0][0], date(2026, 11, 9))                      # Monday on/before the 30-day start (Nov 14)
        self.assertEqual(weeks[-1], (date(2026, 12, 7), 7))                   # Dec 8 + Dec 13 land in the week of Dec 7
        self.assertEqual(sum(v for _d, v in weeks), 13)                       # the Sept day is outside the window
        self.assertTrue(all(b[0] - a[0] == (b[0] - a[0]).__class__(days=7) for a, b in zip(weeks, weeks[1:])))
    def test_ticks_match_the_web_axis(self):
        self.assertEqual([format_size(t) for t in nice_ticks(80.01 * GB)], ["0B", "20GB", "40GB", "60GB", "80GB"])
        self.assertEqual(nice_ticks(0), [0.0])
        for maximum in (1, 999, 3 * GB, 80.01 * GB, 1.2 * TB):
            self.assertGreaterEqual(nice_ticks(maximum)[-1], maximum * 0.99)

class LibraryEstimateTests(unittest.TestCase):
    def item(self, size, created, group=StatusGroup.READY, **kw):
        d = dl(size, group); d.created_at = created; 
        for k, v in kw.items(): setattr(d, k, v)
        return d
    def test_points_use_the_chosen_date_and_skip_queued_and_undated(self):
        items = [self.item(5 * GB, datetime(2026, 12, 10, 23, 30, tzinfo=timezone.utc)),
                 self.item(2 * GB, datetime(2026, 12, 12, 8, 0)),                      # naive datetime
                 self.item(9 * GB, datetime(2026, 12, 11, tzinfo=timezone.utc), StatusGroup.QUEUED),
                 self.item(7 * GB, None)]
        self.assertEqual(library_usage_points(items), [(date(2026, 12, 10), 5 * GB), (date(2026, 12, 12), 2 * GB)])
        self.assertEqual(library_usage_points(items, "cached_at"), [])
    def test_window_total_counts_only_the_last_30_days(self):
        pts = [(date(2026, 12, 13), 3), (date(2026, 11, 14), 4), (date(2026, 11, 13), 100), (date(2026, 12, 14), 1000)]
        self.assertEqual(window_total(pts, today=date(2026, 12, 13)), 7)      # Nov 14 is day 30; Nov 13 and a future date are out

class SmoothCurveTests(unittest.TestCase):
    def test_passes_through_every_point(self):
        xs, ys = [0, 10, 20, 30, 40], [0, 0, 94, 20, 0]
        segments = smooth_curve(xs, ys)
        self.assertEqual([(s[4], s[5]) for s in segments], list(zip(xs[1:], ys[1:])))
    def test_never_overshoots_the_data(self):
        xs, ys = [0, 10, 20, 30, 40, 50], [0, 0, 94, 94.5, 3, 0]
        top, bottom = max(ys), min(ys)
        for c1x, c1y, c2x, c2y, _x, _y in smooth_curve(xs, ys):
            self.assertTrue(bottom <= c1y <= top and bottom <= c2y <= top, (c1y, c2y))
    def test_flat_stretches_stay_flat(self):
        for c1x, c1y, c2x, c2y, x, y in smooth_curve([0, 1, 2], [0, 0, 5])[:1]: self.assertEqual((c1y, c2y, y), (0, 0, 0))
    def test_degenerate_inputs(self):
        self.assertEqual(smooth_curve([], []), []); self.assertEqual(smooth_curve([1], [1]), []); self.assertEqual(smooth_curve([1, 2], [1]), [])
        self.assertEqual(len(smooth_curve([0, 1], [3, 4])), 1)

if __name__ == "__main__": unittest.main()

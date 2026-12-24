import unittest
from datetime import datetime, timezone, timedelta
from torbox_manager.library import filter_downloads
from torbox_manager.models import Download, DownloadKind, StatusGroup

class LibraryFilterTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        self.rows = [
            Download(1, DownloadKind.TORRENT, "Alpha Linux", hash="aa11", size=200, progress=.4,
                     state="downloading", status_group=StatusGroup.DOWNLOADING, created_at=now, tags=["OS"]),
            Download(2, DownloadKind.USENET, "Bravo Archive", size=400, progress=1,
                     state="completed", status_group=StatusGroup.READY, created_at=now-timedelta(days=1)),
            Download(3, DownloadKind.WEB, "Charlie URL", size=100, progress=0,
                     state="paused", status_group=StatusGroup.INACTIVE, created_at=now-timedelta(days=2)),
            Download(4, DownloadKind.TORRENT, "Delta Seed", size=300, progress=1,
                     state="uploading", status_group=StatusGroup.SEEDING, created_at=now-timedelta(days=3)),
        ]
    def test_search_matches_name_hash_type_state_and_tag(self):
        self.assertEqual([d.id for d in filter_downloads(self.rows, query="aa11")], [1])
        self.assertEqual([d.id for d in filter_downloads(self.rows, query="OS")], [1])
        self.assertEqual([d.id for d in filter_downloads(self.rows, query="usenet")], [2])
    def test_filters_status_and_type(self):
        self.assertEqual([d.id for d in filter_downloads(self.rows, "active")], [1, 4])
        self.assertEqual([d.id for d in filter_downloads(self.rows, "torrent")], [1, 4])
        self.assertEqual([d.id for d in filter_downloads(self.rows, "inactive")], [3])
        self.assertEqual([d.id for d in filter_downloads(self.rows, "queued")], [])
    def test_sorts_name_size_and_progress(self):
        self.assertEqual([d.name for d in filter_downloads(self.rows, sort_by="Name")], ["Alpha Linux", "Bravo Archive", "Charlie URL", "Delta Seed"])
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="Size")], [2, 4, 1, 3])
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="Progress")], [2, 4, 1, 3])
    def test_combines_search_and_filter(self):
        self.assertEqual([d.id for d in filter_downloads(self.rows, "torrent", "delta")], [4])
        self.assertEqual(filter_downloads(self.rows, "web", "nothing"), [])
    def test_multiselect_filters_combine_type_and_status(self):
        self.assertEqual([d.id for d in filter_downloads(self.rows, {"torrent", "seeding"})], [4])
        self.assertEqual({d.id for d in filter_downloads(self.rows, {"torrent", "usenet"})}, {1, 2, 4})
        self.assertEqual({d.id for d in filter_downloads(self.rows, {"active", "inactive"})}, {1, 3, 4})
    def test_extended_sorts_use_available_model_fields(self):
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="Ratio")], [1, 2, 3, 4])
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="Name", descending=False)], [1, 2, 3, 4])
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="ETA")], [1, 2, 3, 4])
        self.assertEqual([d.id for d in filter_downloads(self.rows, sort_by="Cached Date")], [1, 2, 3, 4])
if __name__ == "__main__": unittest.main()

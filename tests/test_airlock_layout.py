import unittest
from torbox_manager.api import TorBoxClient, TorBoxError
from torbox_manager.models import DownloadKind, StatusGroup, normalize_download
from torbox_manager.ui.layout import library_layout_mode, library_grid_columns


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self.ok = status < 400
        self.headers = {}
        self.body = body or {"success": True, "data": {"updated": True}}

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, response=None):
        self.headers = {}
        self.response = response or FakeResponse()
        self.puts = []

    def put(self, url, **kwargs):
        self.puts.append((url, kwargs))
        return self.response


class AirlockApiTests(unittest.TestCase):
    def test_supported_edit_endpoint_and_payload_for_each_download_kind(self):
        routes = {
            DownloadKind.TORRENT: ("torrents/edittorrent", "torrent_id"),
            DownloadKind.USENET: ("usenet/editusenetdownload", "usenet_download_id"),
            DownloadKind.WEB: ("webdl/editwebdownload", "webdl_id"),
        }
        for kind, (path, id_field) in routes.items():
            with self.subTest(kind=kind):
                session = FakeSession()
                client = TorBoxClient("k" * 40, session=session)
                result = client.set_download_airlocked(kind, 42, True)
                self.assertEqual(result, {"updated": True})
                url, kwargs = session.puts[0]
                self.assertTrue(url.endswith("/" + path))
                self.assertEqual(kwargs["json"], {id_field: 42, "airlocked": True})
                self.assertNotIn("name", kwargs["json"])
                self.assertNotIn("tags", kwargs["json"])
                self.assertEqual(kwargs["timeout"], client.timeout)
                self.assertFalse(kwargs["allow_redirects"])

    def test_tags_use_the_existing_edit_endpoint_for_each_resource_kind(self):
        routes = {
            DownloadKind.TORRENT: ("torrents/edittorrent", "torrent_id"),
            DownloadKind.USENET: ("usenet/editusenetdownload", "usenet_download_id"),
            DownloadKind.WEB: ("webdl/editwebdownload", "webdl_id"),
        }
        for kind, (path, id_field) in routes.items():
            with self.subTest(kind=kind):
                session = FakeSession(); client = TorBoxClient("k" * 40, session=session)
                client.set_download_tags(kind, 9, ["  movies ", "series", "movies", ""])
                url, kwargs = session.puts[0]
                self.assertTrue(url.endswith("/" + path))
                self.assertEqual(kwargs["json"], {id_field: 9, "tags": ["movies", "series"]})

    def test_tags_reject_bad_values_and_limits(self):
        client = TorBoxClient("k" * 40, session=FakeSession())
        with self.assertRaises(ValueError): client.set_download_tags("torrent", 1, "movies")
        with self.assertRaises(ValueError): client.set_download_tags("torrent", 1, ["x" * 65])
        with self.assertRaises(ValueError): client.set_download_tags("torrent", 1, [str(i) for i in range(51)])

    def test_invalid_inputs_and_api_errors(self):
        session = FakeSession(FakeResponse(403, {"success": False, "error": "AIRLOCK_LIMIT_REACHED", "detail": "No Airlock capacity"}))
        client = TorBoxClient("k" * 40, session=session)
        with self.assertRaises(ValueError): client.set_download_airlocked("torrent", 1, "true")
        with self.assertRaises(ValueError): client.set_download_airlocked("torrent", 0, True)
        with self.assertRaises(TorBoxError) as caught: client.set_download_airlocked("torrent", 1, True)
        self.assertEqual(caught.exception.code, "AIRLOCK_LIMIT_REACHED")
        self.assertEqual(len(session.puts), 1)

    def test_redirect_response_is_not_treated_as_success(self):
        session = FakeSession(FakeResponse(307, {"detail": "Redirect"}))
        client = TorBoxClient("k" * 40, session=session)
        with self.assertRaises(TorBoxError): client.set_download_airlocked("web", 7, False)

    def test_airlocked_payload_maps_to_airlocked_state(self):
        download = normalize_download({"id": 5, "name": "Kept", "airlocked": True}, DownloadKind.TORRENT)
        self.assertEqual(download.status_group, StatusGroup.AIRLOCKED)

    def test_explicit_airlock_flag_wins_over_queue_and_json_like_values(self):
        for value in (1, "true", "TRUE", "yes"):
            with self.subTest(value=value):
                download = normalize_download({"id": 6, "name": "Kept", "airlocked": value, "queued": True}, DownloadKind.TORRENT)
                self.assertEqual(download.status_group, StatusGroup.AIRLOCKED)

        not_airlocked = normalize_download({"id": 7, "name": "Normal", "airlocked": "false", "queued": True}, DownloadKind.TORRENT)
        self.assertEqual(not_airlocked.status_group, StatusGroup.QUEUED)

    def test_responsive_layout_switches_below_breakpoint(self):
        self.assertEqual(library_layout_mode(1200), "side-by-side")
        self.assertEqual(library_layout_mode(900), "side-by-side")
        self.assertEqual(library_layout_mode(899), "stacked")


if __name__ == "__main__":
    unittest.main()


class TestResponsiveLibraryGrid:
    def test_grid_uses_one_column_when_narrow(self):
        assert library_grid_columns(180) == 1

    def test_grid_adds_columns_as_width_grows(self):
        assert library_grid_columns(390) == 2
        assert library_grid_columns(400) == 2
        assert library_grid_columns(800) == 4

    def test_grid_caps_columns_on_wide_windows(self):
        assert library_grid_columns(2400) == 6

    def test_grid_handles_invalid_or_tiny_width(self):
        assert library_grid_columns(0) == 1
        assert library_grid_columns(-100) == 1

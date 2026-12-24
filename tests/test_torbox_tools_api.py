from __future__ import annotations
import unittest
from unittest.mock import patch

from torbox_manager.api import TorBoxClient, TorBoxError


def sample_torrent():
    info = b"d4:name4:test6:pieces20:" + b"x" * 20 + b"e"
    return b"d4:info" + info + b"e"


class Response:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code = status; self.ok = status < 400
        self._body = body; self.content = content; self.headers = {}
    def json(self):
        if self._body is None: raise ValueError("not json")
        return self._body


class Session:
    def __init__(self): self.gets = []; self.puts = []; self.headers = {}
    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        if url.endswith("/usenet/provider/connection"):
            return Response(body={"success": True, "data": {"host": "news.example", "port": 563}})
        if url.endswith("/user/me"):
            return Response(body={"success": True, "data": {"settings": {
                "cdn_selection": "weur", "google_drive_folder_id": "folder-1",
                "pixeldrain_api_key": "provider-secret", "webhook_url": "https://hook.example/secret",
                "webhook_notifications": True, "webdav_flatten": False,
                "webdav_use_folder_view": True}}})
        return Response(body={"success": True, "data": {"username": "user", "password": "pw"}})
    def put(self, url, **kwargs):
        self.puts.append((url, kwargs))
        return Response(body={"success": True, "data": {"updated": True}})


class TorBoxToolsApiTests(unittest.TestCase):
    def test_magnet_conversion_uses_public_endpoint_and_validates_torrent_response(self):
        session = Session()
        client = TorBoxClient("api-key-secret", session=session)
        response = Response(content=sample_torrent())
        with patch("torbox_manager.api.requests.post", return_value=response) as post:
            result = client.magnet_to_torrent_file("magnet:?xt=urn:btih:" + "a" * 40)
        self.assertEqual(result, response.content)
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/torrents/magnettofile"))
        self.assertNotIn("api-key-secret", str(kwargs))
        self.assertEqual(kwargs["json"]["magnet"], "magnet:?xt=urn:btih:" + "a" * 40)
        self.assertFalse(kwargs["allow_redirects"])

    def test_magnet_conversion_refuses_bad_binary_response(self):
        client = TorBoxClient("k", session=Session())
        with patch("torbox_manager.api.requests.post", return_value=Response(content=b"not a torrent")):
            with self.assertRaisesRegex(TorBoxError, "valid torrent"):
                client.magnet_to_torrent_file("magnet:?xt=urn:btih:" + "a" * 40)

    def test_usenet_provider_details_call_documented_static_and_account_paths(self):
        session = Session(); client = TorBoxClient("api-key-secret", session=session)
        connection, account = client.usenet_provider_details()
        self.assertEqual(connection, {"host": "news.example", "port": 563})
        self.assertEqual(account, {"username": "user", "password": "pw"})
        self.assertTrue(session.gets[0][0].endswith("/usenet/provider/connection"))
        self.assertTrue(session.gets[1][0].endswith("/usenet/provider/account"))
        self.assertEqual(session.gets[0][1]["timeout"], client.timeout)

    def test_integration_settings_load_masks_secret_values_and_uses_settings_parameter(self):
        session = Session(); client = TorBoxClient("api-key-secret", session=session)
        settings = client.get_integration_settings()
        self.assertEqual(settings["cdn_selection"], "weur")
        self.assertEqual(settings["google_drive_folder_id"], "folder-1")
        self.assertTrue(settings["configured_secrets"]["pixeldrain_api_key"])
        self.assertTrue(settings["configured_secrets"]["webhook_url"])
        self.assertNotIn("provider-secret", str(settings))
        self.assertNotIn("hook.example", str(settings))
        self.assertTrue(session.gets[0][0].endswith("/user/me"))
        self.assertEqual(session.gets[0][1]["params"], {"settings": "true"})

    def test_integration_settings_update_sends_only_supplied_fields(self):
        session = Session(); client = TorBoxClient("api-key-secret", session=session)
        result = client.update_integration_settings({"cdn_selection": "weur", "webdav_flatten": True})
        self.assertIs(result, True)
        url, kwargs = session.puts[0]
        self.assertTrue(url.endswith("/user/settings/editsettings"))
        self.assertEqual(kwargs["json"], {"cdn_selection": "weur", "webdav_flatten": True})
        self.assertEqual(kwargs["timeout"], client.timeout)

    def test_integration_settings_reject_unknown_and_invalid_values(self):
        client = TorBoxClient("api-key-secret", session=Session())
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            client.update_integration_settings({"arbitrary": "value"})
        with self.assertRaisesRegex(ValueError, "boolean"):
            client.update_integration_settings({"webdav_flatten": "yes"})
        with self.assertRaisesRegex(ValueError, "at least one"):
            client.update_integration_settings({})

    def test_settings_errors_do_not_echo_provider_api_keys_or_webhook_urls(self):
        class RejectingSession(Session):
            def put(self, url, **kwargs):
                self.puts.append((url, kwargs))
                return Response(status=400, body={"detail": "invalid provider-secret at https://hook.example/secret"})
        client = TorBoxClient("api-key-secret", session=RejectingSession())
        with self.assertRaises(TorBoxError) as caught:
            client.update_integration_settings({"pixeldrain_api_key": "provider-secret", "webhook_url": "https://hook.example/secret"})
        self.assertNotIn("provider-secret", str(caught.exception))
        self.assertNotIn("hook.example", str(caught.exception))

    def test_cdn_options_use_dynamic_region_ids_from_public_route(self):
        client = TorBoxClient("api-key-secret", session=Session())
        response = Response(body={"success": True, "data": [
            {"region": "weur", "name": "nexus-1", "closest": True},
            {"region": "erth", "name": "cloudflare", "closest": False},
            {"region": "bad value", "name": "ignored"}]})
        with patch("torbox_manager.api.requests.get", return_value=response) as get:
            options = client.get_cdn_options()
        self.assertEqual([x["id"] for x in options], ["weur", "erth"])
        self.assertTrue(options[0]["closest"])
        self.assertTrue(get.call_args.args[0].endswith("/speedtest"))
        self.assertFalse(get.call_args.kwargs["allow_redirects"])


if __name__ == "__main__": unittest.main()

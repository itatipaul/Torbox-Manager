"""Renaming a download: only the ID and name are sent to TorBox."""
from unittest.mock import MagicMock

import pytest

from torbox_manager.api import TorBoxClient, TorBoxError


def client(body=None, status=200):
    session = MagicMock(headers={})
    response = MagicMock(ok=status < 400, status_code=status, headers={})
    response.json.return_value = body or {"success": True, "data": None}
    session.put.return_value = response
    return TorBoxClient("secret", session=session), session


@pytest.mark.parametrize("kind,path,id_field", [
    ("torrent", "torrents/edittorrent", "torrent_id"),
    ("usenet", "usenet/editusenetdownload", "usenet_download_id"),
    ("web", "webdl/editwebdownload", "webdl_id"),
])
def test_rename_sends_only_id_and_name(kind, path, id_field):
    api, session = client()
    api.rename_download(kind, 7, "  New name ")
    assert session.put.call_args.args[0].endswith(path)
    assert session.put.call_args.kwargs["json"] == {id_field: 7, "name": "New name"}


@pytest.mark.parametrize("name", ["", "   ", "a\nb", "x" * 256])
def test_bad_names_are_not_sent(name):
    api, session = client()
    with pytest.raises(ValueError):
        api.rename_download("torrent", 7, name)
    session.put.assert_not_called()


def test_torbox_refusal_is_reported():
    api, _ = client({"success": False, "detail": "Not allowed"}, 400)
    with pytest.raises(TorBoxError, match="Not allowed"):
        api.rename_download("web", 7, "New")

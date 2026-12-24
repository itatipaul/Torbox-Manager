from __future__ import annotations
import hashlib
import unittest
from unittest.mock import patch

from torbox_manager.torrent_tools import torrent_to_magnet


def torrent(name=b"Sample"):
    info = b"d4:name" + str(len(name)).encode() + b":" + name + b"6:pieces20:" + (b"x" * 20) + b"e"
    tracker = b"https://tracker.test/announce"
    return b"d8:announce" + str(len(tracker)).encode() + b":" + tracker + b"4:info" + info + b"e"


class TorrentToolsTests(unittest.TestCase):
    def test_v1_hash_is_exact_hash_of_raw_info_dictionary(self):
        data = torrent()
        info = data[data.index(b"4:info") + len(b"4:info"): -1]
        result = torrent_to_magnet(data)
        self.assertIn("urn%3Abtih%3A" + hashlib.sha1(info).hexdigest(), result)
        self.assertIn("dn=Sample", result)
        self.assertIn("tr=https%3A%2F%2Ftracker.test%2Fannounce", result)

    def test_converter_rejects_empty_invalid_and_oversize_files(self):
        for data in (b"", b"not a torrent", b"x" * (10 * 1024 * 1024 + 1)):
            with self.subTest(size=len(data)), self.assertRaises(ValueError): torrent_to_magnet(data)

    def test_v2_info_hash_uses_btmh(self):
        info = b"d12:meta versioni2e4:name2:v2e"
        data = b"d4:info" + info + b"e"
        result = torrent_to_magnet(data)
        self.assertIn("urn%3Abtmh%3A1220" + hashlib.sha256(info).hexdigest(), result)

    def test_missing_info_dictionary_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "info"):
            torrent_to_magnet(b"d4:name4:teste")


if __name__ == "__main__": unittest.main()

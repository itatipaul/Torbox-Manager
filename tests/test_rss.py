import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from torbox_manager import rss


class Response:
    status_code = 200
    is_redirect = False
    is_permanent_redirect = False
    def __init__(self, chunks): self.chunks = chunks; self.closed = False
    def raise_for_status(self): pass
    def iter_content(self, chunk_size): return iter(self.chunks)
    def close(self): self.closed = True


class RSS(unittest.TestCase):
    def test_url_validation_public_http_and_rejections(self):
        with patch.object(rss.socket, "getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 80))]):
            self.assertEqual(rss.validate_feed_url("http://example.org/feed#x"), "http://example.org/feed")
            for value in ("ftp://example.org/feed", "http://user:pw@example.org/feed", "http://localhost/rss", "http://printer/rss", "http://127.0.0.1/feed"):
                with self.subTest(value=value), self.assertRaises(ValueError): rss.validate_feed_url(value)
        with patch.object(rss.socket, "getaddrinfo", return_value=[(None, None, None, None, ("10.0.0.4", 80))]), self.assertRaises(ValueError):
            rss.validate_feed_url("http://example.org/feed")

    def test_rss_and_atom_entries(self):
        xml = b'<rss><channel><item><title>News</title><link>/story</link><description>Summary</description><pubDate>Today</pubDate></item></channel></rss>'
        item = rss.parse_feed(xml, "https://example.org/rss")
        self.assertEqual((item[0].title, item[0].link, item[0].summary), ("News", "https://example.org/story", "Summary"))
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom</title><link href="https://example.org/a"/><summary>Text</summary></entry></feed>'
        self.assertEqual(rss.parse_feed(atom)[0].title, "Atom")
        with self.assertRaises(ValueError): rss.parse_feed(b"not xml")

    def test_rejects_xml_entities_and_non_http_article_links(self):
        with self.assertRaisesRegex(ValueError, "entities"):
            rss.parse_feed(b'<!DOCTYPE rss [<!ENTITY x "boom">]><rss/>')
        xml = b'<rss><channel><item><title>Unsafe</title><link>javascript:alert(1)</link></item></channel></rss>'
        self.assertEqual(rss.parse_feed(xml, "https://example.org/feed")[0].link, "")

    def test_private_atomic_persistence_and_invalid_entries_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config" / "feeds.json"
            store = rss.FeedStore(path)
            with patch.object(rss.socket, "getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 80))]):
                store.add("https://example.org/rss")
                self.assertEqual(rss.FeedStore(path).urls, ["https://example.org/rss"])
                with self.assertRaises(ValueError): store.add("https://example.org/rss")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_fetch_stream_limit_and_redirect_refusal(self):
        class FakeSession:
            def __init__(self, response): self.response = response; self.kwargs = None
            def get(self, url, **kwargs): self.kwargs = kwargs; return self.response
        xml = b'<rss><channel><item><title>A</title></item></channel></rss>'
        resp = Response([xml]); session = FakeSession(resp)
        with patch.object(rss, "validate_feed_url", return_value="https://example.org/rss"):
            self.assertEqual(rss.fetch_feed("https://example.org/rss", session)[0].title, "A")
        self.assertEqual(session.kwargs["timeout"], rss.TIMEOUT)
        self.assertFalse(session.kwargs["allow_redirects"])
        self.assertTrue(resp.closed)
        redirect = Response([]); redirect.status_code = 301; redirect.is_redirect = True
        with patch.object(rss, "validate_feed_url", return_value="https://example.org/rss"), self.assertRaises(ValueError):
            rss.fetch_feed("https://example.org/rss", FakeSession(redirect))
        too_big = Response([b"x" * (rss.MAX_BYTES + 1)])
        with patch.object(rss, "validate_feed_url", return_value="https://example.org/rss"), self.assertRaises(ValueError):
            rss.fetch_feed("https://example.org/rss", FakeSession(too_big))


if __name__ == "__main__": unittest.main()

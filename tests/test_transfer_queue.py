"""Queue-position status shown on the Transfers page for transfers waiting for a free slot."""
from __future__ import annotations
import tempfile, threading, time, unittest
from pathlib import Path
from torbox_manager.formatting import transfer_status_text
from torbox_manager.transfers import Transfer, TransferManager

class Blocking:
    """200 response that holds the worker until `gate` is set."""
    def __init__(self, gate): self.status_code, self.gate = 200, gate; self.headers = {"Content-Length": "4"}
    def iter_content(self, chunk_size=1): self.gate.wait(5); yield b"data"
    def close(self): pass

class Session:
    def __init__(self, gate): self.gate, self.headers = gate, {}
    def get(self, url, **kw): return Blocking(self.gate)

def wait_for(predicate, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if predicate(): return True
        time.sleep(.02)
    return False

class QueueStatusTests(unittest.TestCase):
    def setUp(self):
        self.gate, self.folder = threading.Event(), tempfile.mkdtemp()
        self.m = TransferManager(lambda *a, **k: "https://cdn.example/f", state_path=Path(self.folder) / "s.json",
                                 session=Session(self.gate), max_workers=1, max_retries=1)
        self.ids = [self.m.enqueue("torrent", n, None, f"f{n}.bin", self.folder, 4, False).id for n in (1, 2, 3)]
    def tearDown(self): self.gate.set(); self.m.close()

    def test_waiting_transfers_report_position_active_and_limit(self):
        self.assertTrue(wait_for(lambda: self.m.transfers[self.ids[0]].state == "downloading"))
        self.assertIsNone(self.m.queue_status(self.ids[0]))             # running: not waiting
        self.assertEqual(self.m.queue_status(self.ids[1]), (1, 1, 1))   # next in line
        self.assertEqual(self.m.queue_status(self.ids[2]), (2, 1, 1))

    def test_status_clears_once_slots_free_up(self):
        self.assertTrue(wait_for(lambda: self.m.transfers[self.ids[0]].state == "downloading"))
        self.gate.set()
        self.assertTrue(wait_for(lambda: all(self.m.transfers[i].state == "complete" for i in self.ids)))
        self.assertTrue(all(self.m.queue_status(i) is None for i in self.ids))

    def test_unknown_id_is_none(self): self.assertIsNone(self.m.queue_status("nope"))

class StatusTextTests(unittest.TestCase):
    def t(self, **kw): return Transfer("i", "torrent", 1, None, "n", "/", "/n", **kw)
    def test_queued_waiting_text(self):
        self.assertEqual(transfer_status_text(self.t(state="queued"), (2, 2, 2)),
                         "Waiting for a free slot · 2 of 2 downloads active · #2 in line")
    def test_queued_without_queue_info_is_unchanged(self):
        self.assertEqual(transfer_status_text(self.t(state="queued")), "Queued")
    def test_failed_shows_the_error(self):
        self.assertEqual(transfer_status_text(self.t(state="failed", error="TorBox: Upgrade your plan")), "TorBox: Upgrade your plan")
    def test_queue_info_is_ignored_for_non_queued_states(self):
        self.assertTrue(transfer_status_text(self.t(state="paused"), (1, 2, 2)).startswith("Paused"))

if __name__ == "__main__": unittest.main()

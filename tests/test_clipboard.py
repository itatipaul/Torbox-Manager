"""Regression: GTK 4's Gdk.Clipboard has no set_text(); copy_text must really put text on the clipboard."""
from __future__ import annotations
import os, re, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class NoBrokenClipboardCalls(unittest.TestCase):
    def test_no_set_text_on_a_clipboard_anywhere(self):
        offenders = [f"{p.relative_to(ROOT)}:{n}" for p in (ROOT / "torbox_manager").rglob("*.py")
                     for n, line in enumerate(p.read_text().splitlines(), 1)
                     if re.search(r"clipboard\(\)\s*\.set_text\(", line)]
        self.assertEqual(offenders, [], "Gdk.Clipboard.set_text() does not exist in GTK 4; use ui.clipboard.copy_text")

SCRIPT = r'''
import sys
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
from torbox_manager.ui.clipboard import copy_text
win = Gtk.Window(); win.present()
ctx = GLib.MainContext.default()
for _ in range(20): ctx.iteration(False)
ok = copy_text(win, "copied-by-test")
got = []
win.get_display().get_clipboard().read_text_async(None, lambda c, r: got.append(c.read_text_finish(r)))
for _ in range(200):
    ctx.iteration(False)
    if got: break
print("RESULT", ok, got[0] if got else None)
print("EMPTY", copy_text(win, ""))
'''

def gtk_available() -> bool:
    try:
        import gi; gi.require_version("Gtk", "4.0"); from gi.repository import Gtk  # noqa: F401
    except Exception: return False
    return bool(subprocess.run(["which", "xvfb-run"], capture_output=True).stdout.strip())

@unittest.skipUnless(gtk_available(), "needs GTK 4 and xvfb-run")
class CopyTextRoundTrip(unittest.TestCase):
    def test_text_lands_on_the_clipboard(self):
        out = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", SCRIPT, str(ROOT)], capture_output=True, text=True,
                             timeout=60, env={**os.environ, "GDK_BACKEND": "x11"})
        self.assertIn("RESULT True copied-by-test", out.stdout, out.stderr[-500:])
        self.assertIn("EMPTY False", out.stdout)

if __name__ == "__main__": unittest.main()

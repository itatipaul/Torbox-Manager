"""Every symbolic icon the UI asks for must resolve, even on icon-theme versions that lack some of them."""
from __future__ import annotations
import os, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import re, sys, pathlib
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk
names = set()
for f in pathlib.Path(sys.argv[1], "torbox_manager").rglob("*.py"):
    names |= set(re.findall(r'["\']([a-z][a-z0-9-]*-symbolic)["\']', f.read_text()))
theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
theme.add_search_path(str(pathlib.Path(sys.argv[1], "torbox_manager", "data", "icons")))   # what the app does at startup
print("MISSING", sorted(n for n in names if not theme.has_icon(n)))
print("COUNT", len(names))
'''

def gtk_ready() -> bool:
    try:
        import gi; gi.require_version("Gtk", "4.0"); from gi.repository import Gtk  # noqa: F401
    except Exception: return False
    return bool(shutil.which("xvfb-run"))

@unittest.skipUnless(gtk_ready(), "needs GTK 4 and xvfb-run")
class IconNamesResolve(unittest.TestCase):
    def test_no_missing_symbolic_icons(self):
        out = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", SCRIPT, str(ROOT)], capture_output=True, text=True, timeout=60,
                             env={**os.environ, "GDK_BACKEND": "x11"})
        self.assertIn("MISSING []", out.stdout, out.stdout + out.stderr[-400:])
        self.assertNotIn("COUNT 0", out.stdout)

if __name__ == "__main__": unittest.main()

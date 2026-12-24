"""Runs the headless GTK smoke test when GTK 4 + libadwaita + xvfb-run are available; otherwise skips."""
import shutil, subprocess, sys, unittest
from pathlib import Path

class UiSmoke(unittest.TestCase):
    def test_real_widgets(self):
        try:
            import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); from gi.repository import Gtk, Adw  # noqa: F401
        except (ImportError, ValueError): self.skipTest("GTK 4 / libadwaita Python bindings not installed")
        if not shutil.which("xvfb-run"): self.skipTest("xvfb-run not installed")
        r = subprocess.run(["xvfb-run", "-a", sys.executable, str(Path(__file__).with_name("ui_smoke.py"))], capture_output=True, text=True, timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-1500:])

if __name__ == "__main__": unittest.main()

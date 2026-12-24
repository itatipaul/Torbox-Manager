"""AppImage desktop integration and the shipped icon set."""
from __future__ import annotations
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock
from torbox_manager import integration as it

ROOT = Path(__file__).resolve().parents[1]

class IconSetTests(unittest.TestCase):
    def test_every_size_exists_and_is_a_png_of_that_size(self):
        base = it.icons_source()
        self.assertTrue((base / "scalable" / "apps" / f"{it.APP_ID}.svg").is_file())
        for size in it.ICON_SIZES:
            png = base / size / "apps" / f"{it.APP_ID}.png"
            self.assertTrue(png.is_file(), size)
            data = png.read_bytes(); self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            self.assertEqual(f"{width}x{height}", size)

class DesktopEntryTests(unittest.TestCase):
    def test_exec_quoting(self):
        self.assertEqual(it._quote_exec("/opt/TorBox.AppImage"), "/opt/TorBox.AppImage")
        self.assertEqual(it._quote_exec("/home/me/My Apps/TorBox.AppImage"), '"/home/me/My Apps/TorBox.AppImage"')
        self.assertEqual(it._quote_exec('/x/a"b'), '"/x/a\\"b"')
    def test_entry_has_the_matching_icon_and_window_class(self):
        text = it.desktop_entry("/x/TorBox.AppImage")
        for line in (f"Icon={it.APP_ID}", f"StartupWMClass={it.APP_ID}", "Exec=/x/TorBox.AppImage %U"): self.assertIn(line, text)
    @unittest.skipUnless(shutil.which("desktop-file-validate"), "needs desktop-file-utils")
    def test_entry_passes_the_official_validator(self):
        for path in ("/x/TorBox.AppImage", "/home/me/My Apps/TorBox.AppImage"):
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / it.DESKTOP_FILE; f.write_text(it.desktop_entry(path))
                out = subprocess.run(["desktop-file-validate", str(f)], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
    def test_packaged_desktop_file_is_valid_and_consistent(self):
        if not shutil.which("desktop-file-validate"): self.skipTest("needs desktop-file-utils")
        out = subprocess.run(["desktop-file-validate", str(ROOT / "packaging" / it.DESKTOP_FILE)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

class IntegrateTests(unittest.TestCase):
    def setUp(self): self.home = Path(tempfile.mkdtemp())
    def tearDown(self): shutil.rmtree(self.home, ignore_errors=True)
    def test_installs_entry_and_all_icons_then_is_idempotent(self):
        self.assertTrue(it.integrate("/x/T.AppImage", self.home, refresh=False))
        self.assertIn("Exec=/x/T.AppImage %U", (self.home / "applications" / it.DESKTOP_FILE).read_text())
        self.assertTrue((self.home / "icons/hicolor/scalable/apps" / f"{it.APP_ID}.svg").is_file())
        for size in it.ICON_SIZES: self.assertTrue((self.home / "icons/hicolor" / size / "apps" / f"{it.APP_ID}.png").is_file())
        self.assertFalse(it.integrate("/x/T.AppImage", self.home, refresh=False))     # nothing changed
    def test_moving_the_appimage_updates_the_launcher(self):
        it.integrate("/old/T.AppImage", self.home, refresh=False)
        self.assertTrue(it.integrate("/new/T.AppImage", self.home, refresh=False))
        self.assertIn("Exec=/new/T.AppImage %U", (self.home / "applications" / it.DESKTOP_FILE).read_text())
    def test_unintegrate_removes_everything_it_added(self):
        it.integrate("/x/T.AppImage", self.home, refresh=False)
        self.assertTrue(it.unintegrate(self.home, refresh=False))
        self.assertEqual([p for p in self.home.rglob("*") if p.is_file()], [])
        self.assertFalse(it.unintegrate(self.home, refresh=False))

class AutoIntegrateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        patcher = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "data"), "XDG_CONFIG_HOME": str(self.tmp / "cfg")}); patcher.start()
        self.addCleanup(patcher.stop); self.addCleanup(shutil.rmtree, self.tmp, True)
        refresh = mock.patch.object(it, "_refresh_caches"); refresh.start(); self.addCleanup(refresh.stop)
    def test_does_nothing_outside_an_appimage(self):
        self.assertFalse(it.auto_integrate({})); self.assertFalse((self.tmp / "data").exists())
    def test_integrates_when_run_as_an_appimage(self):
        self.assertTrue(it.auto_integrate({"APPIMAGE": "/x/T.AppImage"}))
        self.assertTrue((self.tmp / "data/applications" / it.DESKTOP_FILE).is_file())
    def test_env_var_and_marker_opt_out(self):
        self.assertFalse(it.auto_integrate({"APPIMAGE": "/x/T.AppImage", it.OPT_OUT_ENV: "1"}))
        it.set_opt_out(True); self.assertFalse(it.auto_integrate({"APPIMAGE": "/x/T.AppImage"}))
        it.set_opt_out(False); self.assertTrue(it.auto_integrate({"APPIMAGE": "/x/T.AppImage"}))

if __name__ == "__main__": unittest.main()

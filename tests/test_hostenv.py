"""Programs started from an AppImage must get the user's original environment back; elsewhere nothing changes."""
from __future__ import annotations
import unittest
from torbox_manager.hostenv import UNSET, env_changes, host_env, in_appimage

APPIMAGE_ENV = {
    "APPDIR": "/tmp/.mount_x", "APPIMAGE": "/home/me/T.AppImage",
    "XDG_DATA_DIRS": "/tmp/.mount_x/usr/share:/usr/share", "APPIMAGE_ORIG_XDG_DATA_DIRS": "/usr/local/share:/usr/share",
    "GI_TYPELIB_PATH": "/tmp/.mount_x/usr/lib/girepository-1.0", "APPIMAGE_ORIG_GI_TYPELIB_PATH": UNSET,
    "GSETTINGS_SCHEMA_DIR": "/tmp/.mount_x/usr/share/glib-2.0/schemas", "APPIMAGE_ORIG_GSETTINGS_SCHEMA_DIR": UNSET,
    "PATH": "/usr/bin", "HOME": "/home/me",
}

class HostEnvTests(unittest.TestCase):
    def test_not_in_an_appimage_nothing_changes(self):
        env = {"PATH": "/usr/bin", "XDG_DATA_DIRS": "/usr/share", "APPIMAGE_ORIG_XDG_DATA_DIRS": "/stale"}
        self.assertFalse(in_appimage(env)); self.assertEqual(env_changes(env), ({}, [])); self.assertEqual(host_env(env), env)
    def test_originals_are_restored_and_private_variables_removed(self):
        child = host_env(APPIMAGE_ENV)
        self.assertEqual(child["XDG_DATA_DIRS"], "/usr/local/share:/usr/share")
        for name in ("GI_TYPELIB_PATH", "GSETTINGS_SCHEMA_DIR", "APPDIR", "APPIMAGE_ORIG_XDG_DATA_DIRS", "APPIMAGE_ORIG_GI_TYPELIB_PATH"):
            self.assertNotIn(name, child)
        self.assertEqual((child["PATH"], child["HOME"], child["APPIMAGE"]), ("/usr/bin", "/home/me", "/home/me/T.AppImage"))
    def test_does_not_modify_its_input(self):
        snapshot = dict(APPIMAGE_ENV); host_env(APPIMAGE_ENV); self.assertEqual(APPIMAGE_ENV, snapshot)
    def test_env_changes_for_launch_contexts(self):
        to_set, to_unset = env_changes(APPIMAGE_ENV)
        self.assertEqual(to_set, {"XDG_DATA_DIRS": "/usr/local/share:/usr/share"})
        self.assertIn("GI_TYPELIB_PATH", to_unset); self.assertIn("APPDIR", to_unset)
    def test_untouched_variables_are_left_alone(self):
        env = {**APPIMAGE_ENV, "SSL_CERT_FILE": "/user/own/bundle.pem"}        # user's own value, no ORIG record -> keep
        self.assertEqual(host_env(env)["SSL_CERT_FILE"], "/user/own/bundle.pem")

if __name__ == "__main__": unittest.main()

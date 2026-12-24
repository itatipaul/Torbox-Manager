"""Environment for programs the app starts (browser, file manager, mpv, secret-tool).

Inside an AppImage, AppRun points a few variables at the bundle (typelibs, GSettings schemas, icon/data dirs...)
and records each original value as APPIMAGE_ORIG_<NAME> ("__unset__" if it had none). Leaking those into the
user's browser or player can break them, so children get the original values back. Outside an AppImage this
changes nothing. No GTK imports, so it is unit-testable.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

UNSET = "__unset__"
MANAGED = ("XDG_DATA_DIRS", "GI_TYPELIB_PATH", "GSETTINGS_SCHEMA_DIR", "GDK_PIXBUF_MODULE_FILE", "GIO_MODULE_DIR",
           "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE", "LD_LIBRARY_PATH", "GTK_PATH", "GIO_EXTRA_MODULES")
PRIVATE = ("APPDIR",)


def in_appimage(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return bool(env.get("APPDIR")) and bool(env.get("APPIMAGE"))


def env_changes(environ: Mapping[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """(variables to set, variables to remove) so a child sees the user's original environment."""
    env = os.environ if environ is None else environ
    if not in_appimage(env): return {}, []
    to_set: dict[str, str] = {}; to_unset: list[str] = []
    for name in MANAGED:
        saved = env.get(f"APPIMAGE_ORIG_{name}")
        if saved is None: continue                      # AppRun did not touch this variable
        if saved == UNSET: to_unset.append(name)
        else: to_set[name] = saved
    to_unset += [name for name in PRIVATE if name in env]
    to_unset += [key for key in env if key.startswith("APPIMAGE_ORIG_")]
    return to_set, to_unset


def host_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """A copy of the environment as the user's session had it (a plain copy when not in an AppImage)."""
    env = dict(os.environ if environ is None else environ)
    to_set, to_unset = env_changes(env)
    env.update(to_set)
    for name in to_unset: env.pop(name, None)
    return env

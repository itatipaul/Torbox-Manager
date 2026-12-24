"""Open links and folders with the user's default applications, without leaking an AppImage's private environment."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio

from ..hostenv import env_changes


def open_uri(uri: str) -> None:
    """Gio.AppInfo.launch_default_for_uri with a launch context carrying the user's original environment.
    Raises GLib.Error on failure, like the call it wraps."""
    context = None
    display = Gdk.Display.get_default()
    if display is not None:
        context = display.get_app_launch_context()
        to_set, to_unset = env_changes()
        for name, value in to_set.items(): context.setenv(name, value)
        for name in to_unset: context.unsetenv(name)
    Gio.AppInfo.launch_default_for_uri(uri, context)

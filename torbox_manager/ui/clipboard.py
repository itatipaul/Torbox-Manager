"""Copy text to the clipboard in a way that works on GTK 4.

GTK 4's Gdk.Clipboard has no set_text() (that was GTK 3's Gtk.Clipboard): calling it raises AttributeError, so
nothing was ever copied. Use a content provider instead.
"""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk


def copy_text(widget, text: str) -> bool:
    """Put `text` on the clipboard of `widget`'s display. Returns False if that was not possible."""
    if not text: return False
    try:
        display = widget.get_display()
        if display is None: return False
        clipboard = display.get_clipboard()
        try:
            clipboard.set_content(Gdk.ContentProvider.new_for_value(text))
        except Exception:
            clipboard.set(text)          # older PyGObject: GValue-based setter
        return True
    except Exception:
        return False

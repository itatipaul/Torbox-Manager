"""Small reusable widgets."""
from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw  # noqa: E402


class Chip(Gtk.Label):
    def __init__(self, text: str, style_class: str = "muted", **kwargs):
        super().__init__(label=text, **kwargs)
        self.add_css_class("chip")
        self.add_css_class(style_class)
        self.set_valign(Gtk.Align.CENTER)


class Dot(Gtk.Box):
    def __init__(self, style_class: str):
        super().__init__(width_request=8, height_request=8)
        self.add_css_class("dot")
        self.add_css_class(style_class)
        self.set_valign(Gtk.Align.CENTER)


class SpeedGraph(Gtk.DrawingArea):
    def __init__(self, points: int = 60):
        super().__init__()
        self.set_content_height(28)
        self._points = [0.0] * points
        self.set_draw_func(self._draw)

    def push(self, value: float):
        self._points = self._points[1:] + [value]
        self.queue_draw()

    def _draw(self, area, cr, width, height, _data=None):
        cr.set_source_rgba(240 / 255, 164 / 255, 58 / 255, 0.85)
        peak = max(self._points) or 1.0
        bar_w = max(width / len(self._points), 1.0)
        for i, v in enumerate(self._points):
            h = (v / peak) * height
            cr.rectangle(i * bar_w, height - h, max(bar_w - 1, 1), h)
        cr.fill()

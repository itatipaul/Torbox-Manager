"""Small custom-drawn widgets for the Account card: AirLock dot bar and the 30-day usage line chart."""
from __future__ import annotations

from datetime import date

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ..account_stats import DOT_COUNT, format_size, nice_ticks, smooth_curve

ACCENT = (0.063, 0.725, 0.506)        # @accent  #10b981
DOT_OFF = (0.20, 0.22, 0.25)
MUTED = (0.54, 0.56, 0.60)            # @text_muted fallback
GRID = (0.14, 0.15, 0.18)


def _accent(widget: Gtk.Widget) -> tuple[float, float, float]:
    """The chosen accent, set as this widget's CSS colour."""
    try:
        rgba = widget.get_color()      # GTK 4.10+
        return rgba.red, rgba.green, rgba.blue
    except AttributeError:
        return ACCENT


class DotBar(Gtk.DrawingArea):
    """A row of dots; the first `filled` of `count` are accent coloured."""
    def __init__(self, count: int = DOT_COUNT):
        super().__init__(hexpand=True)
        self.add_css_class("account-graphic")
        self.count, self.filled = count, 0
        self.set_content_height(12)
        self.set_draw_func(self._draw)

    def set_filled(self, filled: int) -> None:
        self.filled = max(0, min(self.count, int(filled))); self.queue_draw()

    def _draw(self, area, cr, width, height):
        radius = 3.0
        slot = width / self.count
        for index in range(self.count):
            cr.set_source_rgb(*(_accent(area) if index < self.filled else DOT_OFF))
            cr.arc(slot * index + slot / 2, height / 2, radius, 0, 6.2832); cr.fill()


class UsageChart(Gtk.DrawingArea):
    """Line chart of weekly totals with a left axis of nice byte ticks (0B, 20GB, ...)."""
    LEFT, RIGHT, TOP, BOTTOM = 46.0, 6.0, 8.0, 8.0

    def __init__(self):
        super().__init__(hexpand=True)
        self.add_css_class("account-graphic")
        self.points: list[tuple[date, int]] = []
        self.set_content_height(150)
        self.set_draw_func(self._draw)

    def set_points(self, points: list[tuple[date, int]]) -> None:
        self.points = list(points); self.queue_draw()

    def _draw(self, area, cr, width, height):
        values = [v for _d, v in self.points]
        ticks = nice_ticks(max(values) if values else 0)
        top = ticks[-1] or 1.0
        plot_l, plot_r = self.LEFT, width - self.RIGHT
        plot_t, plot_b = self.TOP, height - self.BOTTOM
        def y_for(value: float) -> float:
            return plot_b - (min(value, top) / top) * (plot_b - plot_t)
        cr.select_font_face("Sans"); cr.set_font_size(11); cr.set_line_width(1)
        label_rgb = MUTED
        for tick in ticks:
            y = y_for(tick)
            cr.set_source_rgb(*GRID); cr.move_to(plot_l, y + 0.5); cr.line_to(plot_r, y + 0.5); cr.stroke()
            text = format_size(tick)
            extents = cr.text_extents(text)
            cr.set_source_rgb(*label_rgb); cr.move_to(plot_l - 6 - extents.width, y + extents.height / 2 - 1); cr.show_text(text)
        if len(self.points) < 2: return
        step = (plot_r - plot_l) / (len(self.points) - 1)
        xs = [plot_l + step * i for i in range(len(self.points))]
        ys = [y_for(v) for _d, v in self.points]
        cr.set_source_rgb(*_accent(area)); cr.set_line_width(2.2); cr.set_line_join(1); cr.set_line_cap(1)
        cr.move_to(xs[0], ys[0])
        for c1x, c1y, c2x, c2y, x, y in smooth_curve(xs, ys): cr.curve_to(c1x, c1y, c2x, c2y, x, y)
        cr.stroke()

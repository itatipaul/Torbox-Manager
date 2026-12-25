"""Live Transfers panel on the Overview page. Rows are updated in place."""
from __future__ import annotations
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango
from ..formatting import fmt_speed


def _rate(value: float) -> str:
    return fmt_speed(value) or "0 B/s"


def _label(css: str, **kwargs) -> Gtk.Label:
    label = Gtk.Label(**kwargs); label.add_css_class(css)
    return label


class _Row(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=10)
        self.name = _label("download-title", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.speed = _label("download-speed", xalign=1)
        top.append(self.name); top.append(self.speed); self.append(top)
        self.bar = Gtk.ProgressBar(); self.bar.add_css_class("download-progress"); self.append(self.bar)
        self.detail = _label("download-meta", xalign=0); self.append(self.detail)

    def update(self, item):
        self.name.set_text(item.name); self.name.set_tooltip_text(item.name)
        up = f"  ↑ {_rate(item.up)}" if item.up else ""
        self.speed.set_text(f"↓ {_rate(item.down)}{up}")
        where = "To this PC" if item.local else "TorBox cloud"
        if item.fraction is None:
            self.bar.pulse(); self.detail.set_text(where)
        else:
            self.bar.set_fraction(item.fraction); self.detail.set_text(f"{where}, {item.fraction:.0%}")


class LivePanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("visual-panel")
        header = Gtk.Box(spacing=10)
        header.append(_label("section-label", label="Live transfers", xalign=0, hexpand=True))
        self.total = _label("speed-value", xalign=1); header.append(self.total); self.append(header)
        self.split = _label("count", xalign=0, wrap=True); self.append(self.split)
        self.rows: dict[str, _Row] = {}
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.append(self.list)
        self.empty = _label("download-meta", label="No active downloads", xalign=0); self.append(self.empty)
        self.update([], 0, 0, 0)

    def update(self, items, cloud_down: float, local_down: float, up: float):
        self.total.set_text(f"↓ {_rate(cloud_down + local_down)}   ↑ {_rate(up)}")
        self.split.set_text(f"TorBox cloud ↓ {_rate(cloud_down)}, to this PC ↓ {_rate(local_down)}, cloud upload ↑ {_rate(up)}")
        wanted = {item.key for item in items}
        for key in [k for k in self.rows if k not in wanted]:
            self.list.remove(self.rows.pop(key))
        for item in items:
            row = self.rows.get(item.key)
            if row is None:
                row = self.rows[item.key] = _Row(); self.list.append(row)
            row.update(item)
        self.list.set_visible(bool(items)); self.empty.set_visible(not items)

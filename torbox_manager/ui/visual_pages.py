"""Visual dashboard and lightweight activity feed for TorBox Manager."""
from __future__ import annotations
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk, Pango
from ..models import StatusGroup
from .live_panel import LivePanel


def _card(title: str, value: str, subtitle: str, icon: str) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, hexpand=True)
    box.add_css_class("visual-stat-card")
    top = Gtk.Box(spacing=8)
    image = Gtk.Image.new_from_icon_name(icon); image.add_css_class("visual-stat-icon")
    top.append(image)
    label = Gtk.Label(label=title, xalign=0); label.add_css_class("visual-stat-title"); top.append(label)
    box.append(top)
    number = Gtk.Label(label=value, xalign=0); number.add_css_class("visual-stat-value"); box.append(number)
    detail = Gtk.Label(label=subtitle, xalign=0, wrap=True); detail.add_css_class("download-meta"); box.append(detail)
    box.value_label = number
    box.detail_label = detail
    return box


class DashboardPage(Gtk.Box):
    def __init__(self, on_open_library=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16, hexpand=True, vexpand=True)
        self.set_margin_top(22); self.set_margin_bottom(20); self.set_margin_start(24); self.set_margin_end(24)
        heading = Gtk.Box(spacing=10)
        title = Gtk.Label(label="Overview", xalign=0); title.add_css_class("library-title"); heading.append(title)
        heading.append(Gtk.Box(hexpand=True))
        self.updated = Gtk.Label(label="Waiting for TorBox…"); self.updated.add_css_class("count"); heading.append(self.updated)
        self.append(heading)
        self.cards = Gtk.Grid(column_spacing=12, row_spacing=12, hexpand=True)
        self.total = _card("LIBRARY ITEMS", "0", "Across torrents, Usenet and web", "folder-download-symbolic")
        self.active = _card("ACTIVE", "0", "Downloading or seeding in TorBox’s cloud", "emblem-synchronizing-symbolic")
        self.ready = _card("READY", "0", "Available to download", "emblem-ok-symbolic")
        self.failed = _card("NEEDS ATTENTION", "0", "Inactive or paused items", "dialog-warning-symbolic")
        for i, card in enumerate((self.total, self.active, self.ready, self.failed)):
            self.cards.attach(card, i, 0, 1, 1)
        self.append(self.cards)
        self.live = LivePanel()
        self.append(self.live)
        self.summary = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.summary.add_css_class("visual-panel")
        label = Gtk.Label(label="Library breakdown", xalign=0); label.add_css_class("section-label"); self.summary.append(label)
        self.breakdown = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        self.summary.append(self.breakdown)
        self.append(self.summary)
        activity_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
        activity_panel.add_css_class("visual-panel")
        activity_header = Gtk.Box(spacing=8)
        activity_title = Gtk.Label(label="Recent activity", xalign=0); activity_title.add_css_class("section-label"); activity_header.append(activity_title)
        activity_header.append(Gtk.Box(hexpand=True))
        self.activity_count = Gtk.Label(label="Latest events"); self.activity_count.add_css_class("count"); activity_header.append(self.activity_count)
        activity_panel.append(activity_header)
        self.activity_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        activity_panel.append(self.activity_list)
        self.append(activity_panel)
        self._on_open_library = on_open_library

    def update(self, downloads, user=None, last_update=None, events=None):
        total = len(downloads)
        active = sum(d.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING) for d in downloads)
        ready = sum(d.is_ready for d in downloads)
        attention = sum(d.status_group == StatusGroup.INACTIVE for d in downloads)
        self.total.value_label.set_text(str(total)); self.active.value_label.set_text(str(active))
        self.ready.value_label.set_text(str(ready)); self.failed.value_label.set_text(str(attention))
        if last_update: self.updated.set_text("Updated " + last_update.astimezone().strftime("%H:%M:%S"))
        else: self.updated.set_text("Waiting for TorBox…")
        child = self.breakdown.get_first_child()
        while child:
            nxt = child.get_next_sibling(); self.breakdown.remove(child); child = nxt
        for key, title, icon in (("torrent", "Torrents", "folder-symbolic"), ("usenet", "Usenet", "folder-remote-symbolic"), ("web", "Web downloads", "web-browser-symbolic")):
            count = sum(d.kind.value == key for d in downloads)
            line = Gtk.Box(spacing=10)
            line.append(Gtk.Image.new_from_icon_name(icon))
            name = Gtk.Label(label=title, xalign=0, hexpand=True); line.append(name)
            bar = Gtk.ProgressBar(fraction=(count / total if total else 0), hexpand=True); bar.add_css_class("visual-breakdown-bar"); line.append(bar)
            value = Gtk.Label(label=f"{count}  ·  {count / total:.0%}" if total else "0"); value.add_css_class("count"); line.append(value)
            self.breakdown.append(line)
        child = self.activity_list.get_first_child()
        while child:
            nxt = child.get_next_sibling(); self.activity_list.remove(child); child = nxt
        items = list(events or [])[:8]
        if not items:
            for d in sorted(downloads, key=lambda x: x.updated_at or x.created_at or __import__('datetime').datetime.min.replace(tzinfo=__import__('datetime').timezone.utc), reverse=True)[:8]:
                status = "Ready" if d.is_ready else d.status_group.value.replace("_", " ").title()
                items.append((status, d.name, d.kind.value.title()))
        if not items:
            empty = Gtk.Label(label="Your download activity will appear here.", xalign=0); empty.add_css_class("download-meta"); self.activity_list.append(empty)
        else:
            for event, name, detail in items:
                row = Gtk.Box(spacing=10); row.set_margin_top(5); row.set_margin_bottom(5)
                dot = Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if event.casefold() in ("completed", "ready") else "emblem-synchronizing-symbolic")
                row.append(dot)
                text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
                title = Gtk.Label(label=name, xalign=0, ellipsize=Pango.EllipsizeMode.END); title.add_css_class("download-title"); text.append(title)
                sub = Gtk.Label(label=f"{event}  ·  {detail}", xalign=0); sub.add_css_class("download-meta"); text.append(sub)
                row.append(text); self.activity_list.append(row)
        self.activity_count.set_text(f"{len(items)} events")


class GridCard(Gtk.Button):
    def __init__(self, download, callback, on_context=None):
        super().__init__(); self.download = download; self.add_css_class("library-grid-card")
        self._on_context = on_context
        if on_context:
            gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            gesture.connect("pressed", self._context_pressed)
            self.add_controller(gesture)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        icon_name = {"torrent":"folder-symbolic", "usenet":"folder-remote-symbolic", "web":"web-browser-symbolic"}.get(download.kind.value, "folder-symbolic")
        icon = Gtk.Image.new_from_icon_name(icon_name); icon.set_pixel_size(42); icon.add_css_class("library-grid-icon")
        art = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True, vexpand=True)
        art.add_css_class("library-grid-art"); art.append(icon)
        kind = Gtk.Label(label=download.kind.value.upper()); kind.add_css_class("download-meta"); art.append(kind)
        box.append(art)
        name = Gtk.Label(label=download.name, xalign=0, wrap=True, lines=2); name.add_css_class("download-title"); name.set_ellipsize(Pango.EllipsizeMode.END); box.append(name)
        progress = Gtk.ProgressBar(fraction=max(0, min(1, download.progress)), hexpand=True); progress.add_css_class("download-progress"); box.append(progress)
        status = Gtk.Label(label=f"{download.status_group.value.title()}  ·  {download.progress:.0%}", xalign=0); status.add_css_class("download-meta"); box.append(status)
        self.set_child(box); self.set_tooltip_text(f"{download.name}\n{download.status_group.value.title()}")
        self.connect("clicked", lambda *_: callback(download))
    def _context_pressed(self, _gesture, _presses, x, y):
        if not self._on_context: return
        popover = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu.set_margin_top(6); menu.set_margin_bottom(6); menu.set_margin_start(6); menu.set_margin_end(6)
        d = self.download; options = []
        if d.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING): options.append(("Pause", "pause"))
        elif d.status_group in (StatusGroup.INACTIVE, StatusGroup.QUEUED): options.append(("Resume", "resume"))
        if d.is_ready: options.append(("Add to Airlock", "airlock"))
        options.extend((("Rename…", "rename"), ("Delete…", "delete")))
        for label, action in options:
            button = Gtk.Button(label=label, has_frame=False, halign=Gtk.Align.FILL)
            button.connect("clicked", lambda _b, op=action: (popover.popdown(), self._on_context(self.download, op)))
            menu.append(button)
        popover.set_child(menu); popover.set_parent(self)
        popover.set_pointing_to(Gdk.Rectangle(x=int(x), y=int(y), width=1, height=1)); popover.popup()

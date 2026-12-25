"""Left sidebar."""
from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from pathlib import Path  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

_ICON_DIR = str(Path(__file__).resolve().parent.parent / "data" / "icons")


from ..models import Download, PLAN_NAMES, StatusGroup, UserInfo  # noqa: E402
from ..store import Store  # noqa: E402
from ..formatting import transfer_fraction  # noqa: E402
from .widgets import SpeedGraph  # noqa: E402


def _fmt_speed(bps: float) -> str:
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024 or unit == "GB/s":
            return f"{bps:.1f} {unit}" if unit != "B/s" else f"{int(bps)} {unit}"
        bps /= 1024


class Sidebar(Gtk.Box):
    def __init__(self, downloads: list[Download] | None = None, user: UserInfo | None = None, on_filter=None, on_navigate=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, width_request=178)
        self.add_css_class("tbm-sidebar")
        display = Gdk.Display.get_default()
        if display:
            theme = Gtk.IconTheme.get_for_display(display)
            if _ICON_DIR not in (theme.get_search_path() or []):
                theme.add_search_path(_ICON_DIR)
        self.set_hexpand(False)
        self._downloads = downloads or []
        self._user = user or UserInfo()
        self._store = None
        self.on_filter = on_filter
        self.on_navigate = on_navigate
        self.active_filter = "all"
        self.active_page = "dashboard"
        self.transfer_count = 0
        self._speed_labels = None
        self._speed_graph = None
        self._activity_label = None
        self._speed_history: list[float] = []
        self._active_local_transfers = []
        self._build()

    def update(self, store: Store) -> None:
        self._store = store
        self._downloads = list(store.items.values())
        self._user = store.user
        child = self.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.remove(child)
            child = nxt
        self._build()

    def update_transfer_speeds(self, download_bps: float, upload_bps: float, active_transfers=None) -> None:
        """Refresh sidebar rates, activity graph and active-transfer caption."""
        if active_transfers is not None:
            self._active_local_transfers = list(active_transfers)
        if self._speed_labels:
            self._speed_labels[0].set_text(f"↓ {_fmt_speed(download_bps)}")
            self._speed_labels[1].set_text(f"↑ {_fmt_speed(upload_bps)}")
        if self._activity_label:
            active = [t for t in self._active_local_transfers if t.state == "downloading"]
            if active:
                top = max(active, key=lambda t: float(t.speed or 0.0))
                progress = transfer_fraction(top)
                name = str(top.name or "Downloading")
                suffix = f"  {progress * 100:.0f}%" if progress is not None else "  Downloading"
                self._activity_label.set_text(f"{name[:22]}{suffix}")
                self._activity_label.set_tooltip_text(name)
            else:
                running = [d for d in self._downloads if d.download_speed]
                top = max(running, key=lambda d: d.download_speed, default=None)
                self._activity_label.set_text(
                    f"{top.name[:22]}  {top.progress * 100:.0f}%" if top else "No active transfers"
                )
                self._activity_label.set_tooltip_text(top.name if top else None)

    def sample(self, download_bps: float) -> None:
        """Add one point to the graph. Called once a second."""
        self._speed_history.append(max(0.0, float(download_bps or 0.0)))
        del self._speed_history[:-60]
        if self._speed_graph:
            self._speed_graph.push(self._speed_history[-1])

    def set_speed_tooltip(self, text: str) -> None:
        for label in self._speed_labels or []:
            label.set_tooltip_text(text)

    def _build(self):
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        inner.set_margin_top(8); inner.set_margin_bottom(8)
        inner.set_margin_start(8); inner.set_margin_end(8)

        for label, count, page in [
            ("Overview", 0, "dashboard"),
            ("Library", len(self._downloads), "library"),
            ("Transfers", self.transfer_count, "transfers"),
            ("Feeds", 0, "feeds"), ("WebDAV", 0, "webdav"),
            ("Automations", 0, "automations"), ("Tools", 0, "tools"),
        ]:
            inner.append(self._nav_row(label, count, page))

        inner.append(self._section("Status"))
        slot_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        slot_box.set_margin_start(10); slot_box.set_margin_end(10)
        used = self._user.active_slots
        total = self._user.total_slots
        slot_line = Gtk.Box(spacing=6)
        lbl = Gtk.Label(label=f"{used} active downloads" if not total else f"{used} of {total} slots used", xalign=0)
        lbl.add_css_class("count")
        slot_line.append(lbl)
        slot_box.append(slot_line)
        seg = Gtk.Box(spacing=2)
        for i in range(total):
            p = Gtk.Box(width_request=8, height_request=8)
            p.add_css_class("dot")
            p.add_css_class("active" if i < used else "queued")
            seg.append(p)
        slot_box.append(seg)
        inner.append(slot_box)

        for grp, label in [
            (StatusGroup.ACTIVE, "Active"),
            (StatusGroup.READY, "Ready"),
            (StatusGroup.DOWNLOADING, "Downloading"),
            (StatusGroup.SEEDING, "Seeding"),
            (StatusGroup.QUEUED, "Queued"),
            (StatusGroup.INACTIVE, "Inactive"),
            (StatusGroup.AIRLOCKED, "Airlocked"),
        ]:
            if grp == StatusGroup.ACTIVE:
                n = sum(1 for d in self._downloads
                        if d.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING))
            else:
                n = sum(1 for d in self._downloads if d.status_group == grp)
            inner.append(self._filter_row(label, grp.value, n))

        inner.append(self._section("Type"))
        for label, kind in [("Torrents", "torrent"), ("Usenet", "usenet"), ("Web", "web")]:
            n = sum(1 for d in self._downloads if d.kind.value == kind)
            inner.append(self._filter_row(label, kind, n))

        scroll.set_child(inner)
        self.append(scroll)
        self.append(self._speed_panel())
        self.append(self._account_footer())

    def _section(self, text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.add_css_class("section-label")
        return lbl

    def _nav_row(self, label: str, count: int, page: str | None) -> Gtk.Button:
        row = Gtk.Box(spacing=8)
        icon = {"dashboard": "overview"}.get(page, page)
        row.append(Gtk.Image.new_from_icon_name(f"tbm-{icon}-symbolic"))
        row.append(Gtk.Label(label=label, xalign=0, hexpand=True))
        if count:
            c = Gtk.Label(label=str(count)); c.add_css_class("count"); row.append(c)
        btn = Gtk.Button(child=row, has_frame=False)
        btn.add_css_class("nav-item")
        if page is None:                       # placeholders for features that do not exist yet
            btn.set_sensitive(False); btn.set_tooltip_text("Not available yet")
            return btn
        if page == self.active_page: btn.add_css_class("active")
        btn.connect("clicked", lambda *_: self._choose_page(page))
        return btn

    def _choose_page(self, page: str) -> None:
        self.active_page = page
        if page == "library": self._choose_filter("all")
        elif self.on_navigate: self.on_navigate(page)

    def _filter_row(self, label: str, style_class: str, count: int) -> Gtk.Button:
        row = Gtk.Box(spacing=8)
        if style_class in ("torrent", "usenet", "web"):
            row.append(Gtk.Image.new_from_icon_name(f"tbm-{style_class}-symbolic"))
        else:
            icon = Gtk.Image.new_from_icon_name(f"tbm-status-{style_class}-symbolic")
            icon.add_css_class("status-icon"); icon.add_css_class(style_class); row.append(icon)
        row.append(Gtk.Label(label=label, xalign=0, hexpand=True))
        c = Gtk.Label(label=str(count)); c.add_css_class("count"); row.append(c)
        btn = Gtk.Button(child=row, has_frame=False)
        btn.add_css_class("nav-item")
        if not count: btn.add_css_class("zero")     # quieter, but still clickable
        if self.active_page == "library" and style_class == self.active_filter: btn.add_css_class("active")
        btn.connect("clicked", lambda *_: self._choose_filter(style_class))
        return btn

    def _choose_filter(self, key: str) -> None:
        self.active_filter = key; self.active_page = "library"
        if self.on_filter: self.on_filter(key)

    def _speed_panel(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("speed-panel")
        dl = sum(d.download_speed for d in self._downloads)
        ul = sum(d.upload_speed for d in self._downloads)
        line = Gtk.Box(spacing=10)
        self._speed_labels = []
        for text in (f"↓ {_fmt_speed(dl)}", f"↑ {_fmt_speed(ul)}"):
            lbl = Gtk.Label(label=text)
            lbl.add_css_class("speed-value")
            self._speed_labels.append(lbl)
            line.append(lbl)
        box.append(line)

        graph = SpeedGraph(48)
        graph.set_content_height(34)
        self._speed_graph = graph
        history = self._speed_history
        for value in history[-48:]:
            graph.push(value)
        box.append(graph)

        active = [t for t in self._active_local_transfers if t.state == "downloading"]
        if active:
            top_transfer = max(active, key=lambda t: float(t.speed or 0.0))
            progress = transfer_fraction(top_transfer)
            suffix = f"  {progress * 100:.0f}%" if progress is not None else "  Downloading"
            label = f"{str(top_transfer.name or 'Downloading')[:22]}{suffix}"
            tooltip = str(top_transfer.name or "Downloading")
        else:
            running = [d for d in self._downloads if d.download_speed]
            top = max(running, key=lambda d: d.download_speed, default=None)
            label = f"{top.name[:22]}  {top.progress * 100:.0f}%" if top else "No active transfers"
            tooltip = top.name if top else None
        fastest = Gtk.Label(label=label, xalign=0)
        fastest.set_tooltip_text(tooltip)
        fastest.add_css_class("count")
        self._activity_label = fastest
        box.append(fastest)
        return box

    def _account_footer(self) -> Gtk.Button:
        row = Gtk.Box(spacing=8)
        row.add_css_class("account-footer")
        account_name = self._user.email or self._user.username or "TorBox account"
        av = Gtk.Label(label=account_name[0].upper())
        av.add_css_class("avatar"); av.set_size_request(28, 28)
        row.append(av)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        info.append(Gtk.Label(label=account_name, xalign=0))
        plan = Gtk.Label(label=PLAN_NAMES.get(self._user.plan, "Free"), xalign=0)
        plan.add_css_class("count"); info.append(plan)
        row.append(info)
        btn = Gtk.Button(child=row, has_frame=False)
        btn.set_tooltip_text("Account plan and usage details")
        if self.active_page == "account": btn.add_css_class("active")
        btn.connect("clicked", lambda *_: self._choose_page("account"))
        return btn

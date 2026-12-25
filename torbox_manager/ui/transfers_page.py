"""Transfers page: one persistent row per transfer, updated in place."""
from __future__ import annotations
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk, Pango
from .launch import open_uri
from ..formatting import transfer_fraction, transfer_status_text
from .widgets import SpeedGraph

ACTIVE_STATES = ("queued", "downloading")

class TransferRow(Gtk.ListBoxRow):
    def __init__(self, transfer, page: "TransfersPage"):
        super().__init__(); self.transfer = transfer; self._page = page; self.set_activatable(False)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_margin_top(10); root.set_margin_bottom(10); root.set_margin_start(12); root.set_margin_end(12)
        top = Gtk.Box(spacing=8)
        self.title = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE); self.title.add_css_class("download-title")
        top.append(self.title)
        self.pause_btn = Gtk.Button(label="Pause"); self.resume_btn = Gtk.Button(label="Resume")
        self.cancel_btn = Gtk.Button(label="Cancel"); self.open_btn = Gtk.Button(label="Open folder")
        self.pause_btn.connect("clicked", lambda *_: page.manager and page.manager.pause(self.transfer.id))
        self.resume_btn.connect("clicked", lambda *_: page.manager and page.manager.resume(self.transfer.id))
        self.cancel_btn.connect("clicked", lambda *_: page.manager and page.manager.cancel(self.transfer.id))
        self.open_btn.connect("clicked", self._open_folder)
        for button in (self.pause_btn, self.resume_btn, self.open_btn, self.cancel_btn): top.append(button)
        root.append(top)
        self.bar = Gtk.ProgressBar(hexpand=True); self.bar.add_css_class("download-progress"); root.append(self.bar)
        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True); self.status.add_css_class("download-meta"); root.append(self.status)
        self.set_child(root); self.update(transfer)
    def update(self, transfer) -> None:
        self.transfer = transfer
        self.title.set_text(transfer.name); self.title.set_tooltip_text(transfer.destination)
        fraction = transfer_fraction(transfer)
        if fraction is not None: self.bar.set_fraction(1.0 if transfer.state == "complete" else fraction)
        elif transfer.state == "downloading": self.bar.pulse()
        else: self.bar.set_fraction(1.0 if transfer.state == "complete" else 0.0)
        state = transfer.state
        queue = self._page.manager.queue_status(transfer.id) if (self._page.manager and state == "queued") else None
        self.status.set_text(transfer_status_text(transfer, queue))
        self.status.set_tooltip_text(transfer.error if state == "failed" and transfer.error else None)
        if state == "failed": self.status.add_css_class("download-error")
        else: self.status.remove_css_class("download-error")
        if queue: self.status.add_css_class("download-waiting")
        else: self.status.remove_css_class("download-waiting")
        self.resume_btn.set_label("Retry" if state == "failed" else "Resume")
        self.pause_btn.set_visible(state in ACTIVE_STATES)
        self.resume_btn.set_visible(state in ("paused", "failed"))
        self.cancel_btn.set_visible(state not in ("complete", "cancelled"))
        self.open_btn.set_visible(state == "complete")
    def _open_folder(self, *_):
        try: open_uri(Gio.File.new_for_path(self.transfer.folder).get_uri())
        except Exception: self._page.report("Could not open the folder.")

class TransfersPage(Gtk.Box):
    def __init__(self, on_report=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True)
        self.manager = None; self._rows: dict[str, TransferRow] = {}; self._on_report = on_report
        self.set_margin_top(18); self.set_margin_bottom(12); self.set_margin_start(20); self.set_margin_end(20)
        heading = Gtk.Box(spacing=10)
        title = Gtk.Label(label="Transfers", xalign=0); title.add_css_class("library-title"); heading.append(title)
        heading.append(Gtk.Box(hexpand=True))
        self.clear_btn = Gtk.Button(label="Clear finished"); self.clear_btn.connect("clicked", self._clear_finished); heading.append(self.clear_btn)
        self.append(heading)
        summary = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        summary.add_css_class("visual-panel")
        summary_top = Gtk.Box(spacing=8)
        self.summary_label = Gtk.Label(label="No active transfers", xalign=0, hexpand=True)
        self.summary_label.add_css_class("download-title"); summary_top.append(self.summary_label)
        self.speed_label = Gtk.Label(label="0 B/s", xalign=1); self.speed_label.add_css_class("header-transfer-monitor"); summary_top.append(self.speed_label)
        summary.append(summary_top)
        self.speed_graph = SpeedGraph(48); self.speed_graph.set_content_height(38); summary.append(self.speed_graph)
        self.append(summary)
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, show_separators=True); self.list.add_css_class("download-list")
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True); scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); scroll.set_child(self.list)
        self.stack.add_named(scroll, "list")
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True); empty.add_css_class("content-empty")
        icon = Gtk.Image.new_from_icon_name("folder-download-symbolic"); icon.set_pixel_size(42); empty.append(icon)
        t = Gtk.Label(label="No transfers"); t.add_css_class("title"); empty.append(t)
        s = Gtk.Label(label="Files you download from the Library appear here.", wrap=True); s.add_css_class("count"); empty.append(s)
        self.stack.add_named(empty, "empty"); self.append(self.stack); self._sync_empty()
    def report(self, message: str) -> None:
        if self._on_report: self._on_report(message)
    def set_manager(self, manager) -> None:
        self.manager = manager; self.rebuild()
    def rebuild(self) -> None:
        for row in list(self._rows.values()): self.list.remove(row)
        self._rows.clear()
        for transfer in (self.manager.list() if self.manager else []): self._add(transfer)
        self._sync_empty(); self._update_summary()
    def _add(self, transfer) -> TransferRow:
        row = TransferRow(transfer, self); self._rows[transfer.id] = row; self.list.insert(row, 0)   # newest first
        return row
    def update_transfer(self, transfer) -> bool:
        """Update or create the row. Returns True when the state changed (callers may refresh counters)."""
        row = self._rows.get(transfer.id)
        if row is None: self._add(transfer); self._sync_empty(); self._update_summary(); return True
        changed = row.transfer.state != transfer.state
        row.update(transfer)
        self._update_summary()
        if changed:   # a slot may have opened or closed: refresh the "#n in line" text of the queued rows
            for other in self._rows.values():
                if other is not row and other.transfer.state == "queued": other.update(other.transfer)
        return changed
    def _clear_finished(self, *_):
        if not self.manager: return
        for ident in self.manager.clear_finished():
            row = self._rows.pop(ident, None)
            if row is not None: self.list.remove(row)
        self._sync_empty(); self._update_summary()
    @staticmethod
    def _rate(value: float) -> str:
        amount = max(0.0, float(value or 0)); unit = "B/s"
        for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
            if amount < 1024 or unit == "GB/s": break
            amount /= 1024
        return f"{amount:.1f} {unit}"
    def _update_summary(self) -> None:
        transfers = list(self._rows.values())
        active = [r.transfer for r in transfers if r.transfer.state == "downloading"]
        speed = sum(max(0.0, float(t.speed or 0)) for t in active)
        self.speed_label.set_text(self._rate(speed))
        queued = sum(r.transfer.state == "queued" for r in transfers)
        self.summary_label.set_text(f"{len(active)} active · {queued} queued · {len(transfers)} total")
    def sample(self) -> None:
        """Refresh the rate and add one graph point. Called once a second."""
        self._update_summary()
        self.speed_graph.push(sum(max(0.0, float(r.transfer.speed or 0)) for r in self._rows.values() if r.transfer.state == "downloading"))
    def _sync_empty(self) -> None:
        self.stack.set_visible_child_name("list" if self._rows else "empty")
        self.clear_btn.set_sensitive(bool(self._rows))
    def unfinished_count(self) -> int:
        return sum(1 for r in self._rows.values() if r.transfer.state not in ("complete", "cancelled"))

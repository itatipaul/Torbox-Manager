"""Compact download row and the selected-item details panel."""
from __future__ import annotations
import re
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk, Pango
from ..formatting import fmt_datetime, fmt_eta, fmt_size, fmt_speed  # noqa: F401  (re-exported for compatibility)
from ..models import Download, StatusGroup
from .widgets import Chip

FILES_PAGE = 25   # files shown per page: torrents can contain thousands of files

def status_label(download: Download) -> str:
    if download.status_group == StatusGroup.QUEUED: return "Queued"
    if download.status_group == StatusGroup.AIRLOCKED: return "Airlocked"
    if download.status_group == StatusGroup.INACTIVE: return download.state or "Inactive"
    if download.status_group == StatusGroup.DOWNLOADING:
        return "Checking" if "check" in download.state.casefold() else "Downloading"
    if download.status_group == StatusGroup.SEEDING: return "Seeding"
    return "Ready"

_EXTENSIONS = {
    "video-x-generic-symbolic": ("mkv", "mp4", "avi", "mov", "webm", "m4v", "ts"),
    "audio-x-generic-symbolic": ("mp3", "flac", "m4a", "ogg", "opus", "wav"),
    "media-optical-symbolic": ("iso", "img"),
    "package-x-generic-symbolic": ("zip", "rar", "7z", "tar", "gz", "xz"),
    "x-office-document-symbolic": ("pdf", "epub", "mobi", "cbz", "cbr"),
    "image-x-generic-symbolic": ("jpg", "jpeg", "png", "gif", "webp"),
}

def content_icon(download: Download) -> str:
    """Pick an icon from the largest file, falling back to the download name."""
    largest = max(download.files, key=lambda f: f.size, default=None)
    name = (largest.name if largest else download.name).casefold()
    extension = name.rsplit(".", 1)[-1]
    icon = next((i for i, exts in _EXTENSIONS.items() if extension in exts), None)
    title = download.name.casefold()
    if icon in (None, "video-x-generic-symbolic"):
        if re.search(r"\bs\d{1,2}(e\d{1,3})?\b|\bseason\b", title): return "video-display-symbolic"
        if icon is None and re.search(r"\b(720p|1080p|2160p)\b", title): return "video-x-generic-symbolic"
    return icon or "folder-symbolic"

def _clear(box: Gtk.Box) -> None:
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling(); box.remove(child); child = nxt

class DownloadRow(Gtk.ListBoxRow):
    """One library row. update() rebuilds only this row's contents, so list selection survives refreshes."""
    def __init__(self, download: Download, on_checked=None, on_context=None):
        super().__init__(); self.download = download; self.sort_index = 0
        # The check box lives outside the rebuilt contents, so a poll never resets it.
        # Let each row fill the available list width. Without this, GTK can
        # size the horizontal child to its natural width and clip the leading
        # edge when long download names are present.
        self.set_hexpand(True)
        self._on_context = on_context
        gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        gesture.connect("pressed", self._context_pressed)
        self.add_controller(gesture)
        self._on_context = on_context
        gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        gesture.connect("pressed", self._context_pressed)
        self.add_controller(gesture)
        self._outer = Gtk.Box(hexpand=True)
        self.check = Gtk.CheckButton(visible=False, valign=Gtk.Align.CENTER, margin_start=10, tooltip_text="Select this download")
        self.check.connect("toggled", self._on_check, on_checked)
        self._outer.append(self.check); self._content = None; self.set_child(self._outer); self._build()
    def _context_pressed(self, gesture, _presses, x, y):
        if not self._on_context: return
        popover = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu.set_margin_top(6); menu.set_margin_bottom(6); menu.set_margin_start(6); menu.set_margin_end(6)
        d = self.download
        options = []
        if d.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING): options.append(("Pause", "pause"))
        elif d.status_group in (StatusGroup.INACTIVE, StatusGroup.QUEUED): options.append(("Resume", "resume"))
        if d.is_ready: options.append(("Add to Airlock", "airlock"))
        options.extend((("Rename…", "rename"), ("Delete…", "delete")))
        for label, action in options:
            button = Gtk.Button(label=label, has_frame=False, halign=Gtk.Align.FILL)
            button.connect("clicked", lambda _b, op=action: (popover.popdown(), self._on_context(self.download, op)))
            menu.append(button)
        popover.set_child(menu); popover.set_parent(self)
        rect = Gdk.Rectangle(x=int(x), y=int(y), width=1, height=1)
        popover.set_pointing_to(rect); popover.popup()
    def _context_pressed(self, gesture, _presses, x, y):
        if not self._on_context: return
        popover = Gtk.Popover()
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu.set_margin_top(6); menu.set_margin_bottom(6); menu.set_margin_start(6); menu.set_margin_end(6)
        d = self.download
        options = []
        if d.status_group in (StatusGroup.DOWNLOADING, StatusGroup.SEEDING): options.append(("Pause", "pause"))
        elif d.status_group in (StatusGroup.INACTIVE, StatusGroup.QUEUED): options.append(("Resume", "resume"))
        if d.is_ready: options.append(("Add to Airlock", "airlock"))
        options.extend((("Rename…", "rename"), ("Delete…", "delete")))
        for label, action in options:
            button = Gtk.Button(label=label, has_frame=False, halign=Gtk.Align.FILL)
            button.connect("clicked", lambda _b, op=action: (popover.popdown(), self._on_context(self.download, op)))
            menu.append(button)
        popover.set_child(menu); popover.set_parent(self)
        rect = Gdk.Rectangle(x=int(x), y=int(y), width=1, height=1)
        popover.set_pointing_to(rect); popover.popup()
    def _on_check(self, check, on_checked) -> None:
        if check.get_active(): self.add_css_class("checked")
        else: self.remove_css_class("checked")
        if on_checked: on_checked(self, check.get_active())
    def update(self, download: Download, force: bool = False) -> None:
        if not force and download == self.download: return
        self.download = download; self._build()
    def _build(self) -> None:
        download = self.download
        root=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2,hexpand=True)
        root.set_margin_top(5); root.set_margin_bottom(5); root.set_margin_start(12); root.set_margin_end(12)
        top=Gtk.Box(spacing=10)
        icon=Gtk.Image.new_from_icon_name(content_icon(download))
        icon.set_pixel_size(18); icon.set_valign(Gtk.Align.CENTER); top.append(icon)
        center=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=1,hexpand=True)
        title=Gtk.Label(label=download.name,xalign=0,hexpand=True,ellipsize=Pango.EllipsizeMode.END); title.add_css_class("download-title"); center.append(title)
        meta_text=f"{download.kind.value.title()} · {fmt_size(download.size)}"
        if download.created_at: meta_text += " · Added: " + fmt_datetime(download.created_at)
        if download.expires_at:
            from datetime import datetime, timezone
            remaining = download.expires_at - datetime.now(download.expires_at.tzinfo or timezone.utc)
            seconds = int(remaining.total_seconds())
            if seconds <= 0: expiry = "Expired"
            elif seconds < 86400: expiry = f"Expires in {max(1, seconds // 3600)} hours"
            else: expiry = f"Expires in {max(1, seconds // 86400)} days"
            meta_text += " · " + expiry
        if download.tags: meta_text += " · "+", ".join(download.tags)
        meta=Gtk.Label(label=meta_text,xalign=0,ellipsize=Pango.EllipsizeMode.END); meta.add_css_class("download-meta"); center.append(meta)
        bar=Gtk.ProgressBar(show_text=False,hexpand=True); bar.set_fraction(max(0,min(1,download.progress))); bar.add_css_class("download-progress")
        if download.status_group!=StatusGroup.QUEUED and not download.is_ready: center.append(bar)
        top.append(center)
        right=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2,halign=Gtk.Align.END,valign=Gtk.Align.CENTER)
        right.append(Chip(status_label(download),download.status_group.value))
        speed=fmt_speed(download.download_speed)
        if download.upload_speed: speed+=("  ↑ "+fmt_speed(download.upload_speed)) if speed else "↑ "+fmt_speed(download.upload_speed)
        if speed:
            speed_lbl=Gtk.Label(label=("↓ " if download.download_speed else "")+speed,xalign=1); speed_lbl.add_css_class("download-speed"); right.append(speed_lbl)
        elif download.eta and download.status_group==StatusGroup.DOWNLOADING:
            eta=Gtk.Label(label=f"ETA {fmt_eta(download.eta)}",xalign=1); eta.add_css_class("download-meta"); right.append(eta)
        top.append(right); root.append(top)
        if self._content is not None: self._outer.remove(self._content)
        self._content = root; self._outer.append(root)

class DetailsPanel(Gtk.Box):
    """Details for the selected download.

    update() refreshes the text lines every time, but rebuilds the control buttons and the
    file list only when their inputs change, so a periodic poll never resets scrolling,
    pagination or a half-finished click.
    callbacks: controls [(label, op)], control(d, op), file(d, f, action), zip(d), busy(d) -> bool
    """
    def __init__(self, download: Download, callbacks: dict | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6); self.add_css_class("download-details")
        self.callbacks = callbacks or {}; self.download = download
        self._heading = Gtk.Label(xalign=0, wrap=True); self._heading.add_css_class("title"); self.append(self._heading)
        self._info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3); self.append(self._info)
        self._controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6); self.append(self._controls)
        self._files = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4); self.append(self._files)
        self._controls_sig = self._files_sig = None
        self._file_rows: Gtk.Box | None = None; self._more: Gtk.Button | None = None; self._shown = 0
        self.update(download, self.callbacks)
    def update(self, download: Download, callbacks: dict | None = None) -> None:
        self.download = download
        if callbacks is not None: self.callbacks = callbacks
        self._heading.set_label(download.name)
        self._fill_info(download)
        busy = bool(self.callbacks.get("busy", lambda _d: False)(download))
        airlocked = download.status_group == StatusGroup.AIRLOCKED
        airlock_available = bool(self.callbacks.get("airlock")) and (download.is_ready or airlocked)
        controls_sig = (tuple(self.callbacks.get("controls", ())), busy, download.is_ready and bool(self.callbacks.get("zip")), airlock_available, airlocked,
                        bool(self.callbacks.get("rename")) and download.status_group != StatusGroup.QUEUED, bool(self.callbacks.get("tags")) and download.status_group != StatusGroup.QUEUED)
        if controls_sig != self._controls_sig: self._controls_sig = controls_sig; self._fill_controls(busy)
        files_sig = (download.is_ready and bool(self.callbacks.get("file")), tuple(f.id for f in download.files))
        if files_sig != self._files_sig: self._files_sig = files_sig; self._fill_files()
    def _fill_info(self, d: Download) -> None:
        _clear(self._info)
        lines=[f"Type: {d.kind.value.title()}",f"Status: {status_label(d)}",f"Size: {fmt_size(d.size)}",f"Progress: {d.progress*100:.1f}%"]
        if d.created_at: lines.append(f"Added: {fmt_datetime(d.created_at)}")
        if d.expires_at:
            from datetime import datetime, timezone
            remaining = d.expires_at - datetime.now(d.expires_at.tzinfo or timezone.utc)
            seconds = int(remaining.total_seconds())
            expiry = "Expired" if seconds <= 0 else (f"Expires in {max(1, seconds // 3600)} hours" if seconds < 86400 else f"Expires in {max(1, seconds // 86400)} days")
            lines.append(expiry + f" ({fmt_datetime(d.expires_at)})")
        if d.state: lines.append(f"TorBox state: {d.state}")
        if d.hash: lines.append(f"Hash: {d.hash}")
        if d.eta: lines.append(f"ETA: {fmt_eta(d.eta)}")
        if d.seeds or d.peers: lines.append(f"Seeds: {d.seeds} · Peers: {d.peers}")
        if d.ratio: lines.append(f"Ratio: {d.ratio:.2f}")
        if d.files: lines.append(f"Files: {len(d.files)}")
        for line in lines:
            label=Gtk.Label(label=line,xalign=0,wrap=True,selectable=line.startswith("Hash")); label.add_css_class("download-meta"); self._info.append(label)
    def _fill_controls(self, busy: bool) -> None:
        _clear(self._controls)
        cb = self.callbacks
        if cb.get("controls"):
            row=Gtk.Box(spacing=6)
            for label,operation in cb["controls"]:
                button=Gtk.Button(label=label); button.set_sensitive(not busy)
                if operation=="delete": button.add_css_class("destructive-action")
                button.connect("clicked",lambda _b,op=operation: cb.get("control",lambda *_:None)(self.download,op)); row.append(button)
            self._controls.append(row)
        # Queued items only have a queue ID, which TorBox's edit endpoints do not accept.
        if cb.get("rename") and self.download.status_group != StatusGroup.QUEUED:
            button=Gtk.Button(label="Rename…"); button.set_sensitive(not busy)
            button.connect("clicked", lambda *_: cb["rename"](self.download)); self._controls.append(button)
        if cb.get("tags") and self.download.status_group != StatusGroup.QUEUED:
            button=Gtk.Button(label="Edit tags…"); button.set_sensitive(not busy)
            button.connect("clicked", lambda *_: cb["tags"](self.download)); self._controls.append(button)
        if self.download.is_ready and cb.get("zip"):
            button=Gtk.Button(label="Download as ZIP"); button.connect("clicked",lambda *_: cb["zip"](self.download)); self._controls.append(button)
        is_airlocked = self.download.status_group == StatusGroup.AIRLOCKED
        if cb.get("airlock") and (self.download.is_ready or is_airlocked):
            label = "Remove from Airlock" if is_airlocked else "Add to Airlock"
            button = Gtk.Button(label=label); button.set_sensitive(not busy)
            button.connect("clicked", lambda _b, value=not is_airlocked: cb["airlock"](self.download, value))
            self._controls.append(button)
    def _fill_files(self) -> None:
        _clear(self._files); self._file_rows = None; self._more = None; self._shown = 0
        if not self.download.files: return
        self._files.append(Gtk.Separator())
        title=Gtk.Label(label=f"Files ({len(self.download.files)})",xalign=0); title.add_css_class("heading"); self._files.append(title)
        self._file_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6); self._files.append(self._file_rows)
        self._add_more_files()
    def _add_more_files(self, *_args) -> None:
        files = self.download.files
        end = min(len(files), self._shown + FILES_PAGE)
        for file in files[self._shown:end]: self._file_rows.append(self._file_row(file))
        self._shown = end
        if self._more is not None: self._files.remove(self._more); self._more = None
        remaining = len(files) - end
        if remaining > 0:
            self._more = Gtk.Button(label=f"Show {min(FILES_PAGE, remaining)} more ({remaining} remaining)")
            self._more.connect("clicked", self._add_more_files); self._files.append(self._more)
    def _file_row(self, file) -> Gtk.Widget:
        row=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        label=Gtk.Label(label=f"{file.short_name or file.name} · {fmt_size(file.size)}",xalign=0,ellipsize=Pango.EllipsizeMode.MIDDLE,tooltip_text=file.name)
        label.add_css_class("download-meta"); row.append(label)
        cb = self.callbacks
        if self.download.is_ready and cb.get("file"):
            buttons=Gtk.Box(spacing=4)
            actions=[("Copy link","copy"),("Open","open"),("Download","download")] + ([("Play","play")] if file.is_video else [])
            for text,action in actions:
                btn=Gtk.Button(label=text); btn.connect("clicked",lambda _b,a=action,f=file: cb["file"](self.download,f,a)); buttons.append(btn)
            row.append(buttons)
        return row

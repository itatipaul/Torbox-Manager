"""Opt-in, local automations for downloads polled by this desktop app."""
from __future__ import annotations
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


class AutomationsPage(Gtk.Box):
    def __init__(self, settings, on_changed=None, on_report=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.settings, self.on_changed, self.on_report = settings, on_changed, on_report
        self._signals = {}
        self.set_margin_top(24); self.set_margin_bottom(20); self.set_margin_start(24); self.set_margin_end(24)
        title = Gtk.Label(label="Automations", xalign=0); title.add_css_class("library-title"); self.append(title)
        intro = Gtk.Label(label="Rules run only while TorBox Manager is open and connected. Both are off by default; no rule deletes anything.", wrap=True, xalign=0)
        intro.add_css_class("download-meta"); self.append(intro)
        self.resume = self._rule("Auto-resume inactive downloads", "Resume supported torrent or Usenet items that enter an inactive state. Queued items and web downloads are left alone.", "automation_auto_resume")
        self.download = self._rule("Download ready items to this device", "When a TorBox item becomes ready, queue one ZIP download in your configured Download folder. This uses local disk space and your network.", "automation_auto_download_ready")
        folder = settings.download_folder.strip() or "No download folder configured. Set one in Preferences before enabling automatic downloads."
        self.folder_label = Gtk.Label(label=f"Download destination: {folder}", wrap=True, xalign=0)
        self.folder_label.add_css_class("count"); self.append(self.folder_label)
        note = Gtk.Label(label="Automatic downloads are remembered to prevent duplicates. To re-run a rule for an item, clear its marker in the settings file or download it manually.", wrap=True, xalign=0)
        note.add_css_class("count"); self.append(note)
        self.status = Gtk.Label(label="", xalign=0, wrap=True); self.append(self.status)

    def _rule(self, title, description, attr):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        heading = Gtk.Label(label=title, xalign=0); heading.add_css_class("title"); body.append(heading)
        text = Gtk.Label(label=description, wrap=True, xalign=0); text.add_css_class("download-meta"); body.append(text)
        row.append(body)
        switch = Gtk.Switch(active=bool(getattr(self.settings, attr, False)), valign=Gtk.Align.CENTER)
        self._signals[attr] = switch.connect("notify::active", self._toggle, attr); row.append(switch)
        self.append(row)
        return switch

    def _toggle(self, switch, _pspec, attr):
        old = bool(getattr(self.settings, attr, False)); new = switch.get_active()
        folder = Path(self.settings.download_folder).expanduser() if self.settings.download_folder else None
        if attr == "automation_auto_download_ready" and new and (folder is None or not folder.is_dir()):
            switch.set_active(False)
            if self.on_report: self.on_report("Choose an existing Download folder in Preferences before enabling this rule.")
            return
        setattr(self.settings, attr, new)
        try: self.settings.save()
        except OSError:
            setattr(self.settings, attr, old); switch.set_active(old)
            self.status.set_text("Could not save automation preferences.")
            return
        self.status.set_text("Enabled" if new else "Disabled")
        if self.on_changed: self.on_changed(self.settings)

    def update_settings(self, settings):
        self.settings = settings
        for switch, attr in ((self.resume, "automation_auto_resume"), (self.download, "automation_auto_download_ready")):
            switch.handler_block(self._signals[attr])
            switch.set_active(bool(getattr(settings, attr, False)))
            switch.handler_unblock(self._signals[attr])
        folder = settings.download_folder.strip() or "No download folder configured. Set one in Preferences before enabling automatic downloads."
        self.folder_label.set_text(f"Download destination: {folder}")

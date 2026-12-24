"""Editor for TorBox account-level integration preferences."""
from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ..api import INTEGRATION_SECRET_KEYS, INTEGRATION_SETTING_KEYS


class TorBoxIntegrationSettings(Gtk.Frame):
    def __init__(self, on_load=None, on_save=None):
        super().__init__()
        self.on_load, self.on_save = on_load, on_save
        self.loaded = False
        self._secret_saved: dict[str, bool] = {}
        self._entries: dict[str, Gtk.Entry] = {}
        self._remove: dict[str, Gtk.CheckButton] = {}
        self._status: dict[str, Gtk.Label] = {}
        self._cdn_ids: set[str] = {"auto"}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for setter in (box.set_margin_top, box.set_margin_bottom, box.set_margin_start, box.set_margin_end): setter(12)
        title = Gtk.Label(label="TorBox account integration settings", xalign=0); title.add_css_class("title"); box.append(title)
        note = Gtk.Label(label="These preferences are saved to your TorBox account and sync with its other clients. Load them before editing. Changes are sent only when you press Save to TorBox.", xalign=0, wrap=True)
        note.add_css_class("download-meta"); box.append(note)

        self.cdn = Gtk.ComboBoxText()
        self.cdn.append("auto", "Auto (recommended)")
        self.cdn.set_active_id("auto")
        self._field(box, "CDN Selection", self.cdn)
        self._entry(box, "google_drive_folder_id", "Google Drive · Folder ID")
        self._entry(box, "onedrive_save_path", "OneDrive · Path (for example /Movies)")
        self._entry(box, "pixeldrain_api_key", "Pixeldrain · API Key", secret=True)
        self._entry(box, "onefichier_api_key", "1Fichier · API Key", secret=True)
        self._entry(box, "gofile_api_key", "Gofile · API Key", secret=True)
        self._entry(box, "webhook_url", "Webhook URL", secret=True)
        self._toggle(box, "webhook_notifications", "Enable webhook notifications")
        self._toggle(box, "webdav_flatten", "WebDAV Flatten")
        self._toggle(box, "webdav_use_folder_view", "WebDAV Use Explorer View")

        buttons = Gtk.Box(spacing=8)
        self.load_button = Gtk.Button(label="Load from TorBox")
        self.load_button.connect("clicked", lambda *_: self.on_load() if self.on_load else None)
        buttons.append(self.load_button)
        self.save_button = Gtk.Button(label="Save to TorBox", sensitive=False)
        self.save_button.add_css_class("suggested-action")
        self.save_button.connect("clicked", self._save_clicked)
        buttons.append(self.save_button)
        box.append(buttons)
        self.operation_status = Gtk.Label(label="Not loaded", xalign=0, wrap=True)
        self.operation_status.add_css_class("count"); box.append(self.operation_status)
        self.set_child(box)

    @staticmethod
    def _field(box, label, widget):
        title = Gtk.Label(label=label, xalign=0, wrap=True); box.append(title); box.append(widget)

    def _entry(self, box, key, title, secret=False):
        entry = Gtk.Entry(visibility=not secret, hexpand=True)
        entry.set_placeholder_text("Leave blank to keep saved value" if secret else "")
        self._entries[key] = entry
        self._field(box, title, entry)
        if secret:
            state = Gtk.Label(label="Not checked", xalign=0); state.add_css_class("count")
            self._status[key] = state; box.append(state)
            remove = Gtk.CheckButton(label="Remove saved value")
            remove.set_sensitive(False); remove.set_visible(False)
            self._remove[key] = remove; box.append(remove)

    def _toggle(self, box, key, title):
        button = Gtk.CheckButton(label=title)
        self._entries[key] = button
        box.append(button)

    def set_status(self, text):
        self.operation_status.set_text((text or "")[:300])

    def set_busy(self, busy, status=None):
        self.load_button.set_sensitive(not busy)
        self.save_button.set_sensitive(self.loaded and not busy)
        if status is not None: self.set_status(status)

    def set_loaded(self, settings, cdn_options=()):
        settings = settings if isinstance(settings, dict) else {}
        for option in cdn_options or ():
            if not isinstance(option, dict): continue
            ident = option.get("id")
            if not isinstance(ident, str) or not ident: continue
            ident = ident.casefold()
            if ident in self._cdn_ids: continue
            name = str(option.get("name") or ident)[:80]
            label = f"{name} ({ident})"
            if option.get("closest"): label += " · closest"
            self.cdn.append(ident, label)
            self._cdn_ids.add(ident)
        current = settings.get("cdn_selection")
        selected = str(current).strip() if current else "auto"
        if selected.casefold() == "auto": selected = "auto"
        if selected not in self._cdn_ids:
            self.cdn.append(selected, f"Current value ({selected})")
            self._cdn_ids.add(selected)
        self.cdn.set_active_id(selected)

        plain_fields = ("google_drive_folder_id", "onedrive_save_path")
        for key in plain_fields:
            self._entries[key].set_text(str(settings.get(key) or ""))
        configured = settings.get("configured_secrets", {})
        configured = configured if isinstance(configured, dict) else {}
        self._secret_saved = {}
        for key, entry in ((k, self._entries[k]) for k in INTEGRATION_SECRET_KEYS):
            saved = bool(configured.get(key))
            self._secret_saved[key] = saved
            entry.set_text("")
            self._status[key].set_text("A value is saved in TorBox; leave blank to keep it." if saved else "No saved value reported by TorBox.")
            self._remove[key].set_active(False)
            self._remove[key].set_visible(saved)
            self._remove[key].set_sensitive(saved)
        for key in ("webhook_notifications", "webdav_flatten", "webdav_use_folder_view"):
            self._entries[key].set_active(bool(settings.get(key)))
        self.loaded = True
        self.save_button.set_sensitive(True)
        self.set_status("Loaded from TorBox. Secrets are not displayed.")

    def changes(self):
        if not self.loaded: raise ValueError("Load your TorBox settings before saving")
        changes = {}
        selected = self.cdn.get_active_id()
        if selected: changes["cdn_selection"] = selected
        changes["google_drive_folder_id"] = self._entries["google_drive_folder_id"].get_text().strip()
        path = self._entries["onedrive_save_path"].get_text().strip()
        if path and (not path.startswith("/") or path.endswith("/")):
            raise ValueError("OneDrive path must start with / and must not end with /")
        changes["onedrive_save_path"] = path
        for key in INTEGRATION_SECRET_KEYS:
            value = self._entries[key].get_text()
            if value:
                changes[key] = value
            elif self._remove[key].get_active():
                changes[key] = ""
        for key in ("webhook_notifications", "webdav_flatten", "webdav_use_folder_view"):
            changes[key] = self._entries[key].get_active()
        if changes["webhook_notifications"]:
            has_webhook = bool(self._entries["webhook_url"].get_text() or self._secret_saved.get("webhook_url"))
            if self._remove["webhook_url"].get_active(): has_webhook = False
            if not has_webhook:
                raise ValueError("Enter a webhook URL before enabling webhook notifications")
        return changes

    def mark_saved(self, changes):
        for key in INTEGRATION_SECRET_KEYS:
            if key not in changes: continue
            saved = bool(changes[key])
            self._secret_saved[key] = saved
            self._entries[key].set_text("")
            self._status[key].set_text("A value is saved in TorBox; leave blank to keep it." if saved else "No saved value reported by TorBox.")
            self._remove[key].set_active(False)
            self._remove[key].set_visible(saved)
            self._remove[key].set_sensitive(saved)

    def _save_clicked(self, *_):
        if self.on_save:
            try: self.on_save(self.changes())
            except ValueError as exc: self.set_status(str(exc))

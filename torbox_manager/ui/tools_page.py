"""Diagnostics and explicitly configured third-party API integrations."""
from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gio
from ..integrations import IntegrationProfile, SERVICE_META, validate_base_url
from .launch import open_uri
from .clipboard import copy_text
from .torbox_settings_page import TorBoxIntegrationSettings

RDT_GUIDE = "https://support.torbox.app/en/articles/10167535-how-to-setup-rdtclient-with-torbox-docker"

DESCRIPTIONS = {
    "sonarr": "API connection check and an explicit completed-episodes scan. Sonarr still needs RDTClient configured as its qBittorrent-compatible download client for TorBox.",
    "radarr": "API connection check and an explicit completed-movies scan. Radarr still needs RDTClient configured as its qBittorrent-compatible download client for TorBox.",
    "prowlarr": "API connection check and a read-only list of configured indexers. Prowlarr manages indexers; TorBox does not document a native Prowlarr indexer or download-client connector.",
    "plex": "Test Plex Media Server and explicitly refresh one library section. The path must already be visible to the Plex server.",
    "jellyfin": "Test Jellyfin and explicitly request a library scan. Media must already exist at a path visible to the Jellyfin server.",
}


class ToolsPage(Gtk.Box):
    def __init__(self, on_check=None, on_report=None, on_copy=None, integration_store=None,
                 on_integration_test=None, on_integration_action=None, on_magnet_to_torrent=None,
                 on_torrent_to_magnet=None, on_usenet_details=None,
                 on_load_torbox_settings=None, on_save_torbox_settings=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.on_check, self.on_report, self.on_copy = on_check, on_report, on_copy
        self.integration_store = integration_store
        self.on_integration_test, self.on_integration_action = on_integration_test, on_integration_action
        self.on_magnet_to_torrent, self.on_torrent_to_magnet = on_magnet_to_torrent, on_torrent_to_magnet
        self.on_usenet_details = on_usenet_details
        self.on_load_torbox_settings, self.on_save_torbox_settings = on_load_torbox_settings, on_save_torbox_settings
        self.integration_status: dict[str, Gtk.Label] = {}
        self.set_margin_top(18); self.set_margin_bottom(16); self.set_margin_start(22); self.set_margin_end(22)
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        title = Gtk.Label(label="Tools", xalign=0); title.add_css_class("library-title"); body.append(title)
        text = Gtk.Label(label="Account diagnostics, TorBox utilities and optional connections to your media services.", xalign=0, wrap=True)
        text.add_css_class("download-meta"); body.append(text)
        self.status = Gtk.Label(label="", xalign=0, wrap=True); body.append(self.status)
        self.torbox_settings = TorBoxIntegrationSettings(on_load=self._load_torbox_settings,
                                                         on_save=self._save_torbox_settings)
        body.append(self.torbox_settings)
        utility = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for label, icon, callback in (
            ("Check TorBox connection", "view-refresh-symbolic", self._check),
            ("Service status", "network-server-symbolic", lambda: self._open("https://status.torbox.app/")),
            ("Speed test", "preferences-system-performance-symbolic", lambda: self._open("https://www.torbox.app/speedtest")),
            ("Copy diagnostics", "edit-copy-symbolic", self._copy),
        ):
            button = Gtk.Button(label=label, icon_name=icon); button.connect("clicked", lambda _b, cb=callback: cb()); utility.append(button)
        body.append(utility)
        note = Gtk.Label(label="Diagnostics include app version, plan and download counts only; API keys and download URLs are never copied.", wrap=True, xalign=0)
        note.add_css_class("count"); body.append(note)
        utilities_heading = Gtk.Label(label="TorBox tools", xalign=0); utilities_heading.add_css_class("title"); body.append(utilities_heading)
        body.append(self._magnet_converter())
        body.append(self._torrent_converter())
        body.append(self._usenet_card())
        body.append(self._health_card())
        heading = Gtk.Label(label="Integrations", xalign=0); heading.add_css_class("title"); body.append(heading)
        boundary = Gtk.Label(label="These are user-configured service API actions, not automatic TorBox webhooks. Tests are read-only; scans and refreshes run only when you press their action button.", wrap=True, xalign=0)
        boundary.add_css_class("download-meta"); body.append(boundary)
        for service in SERVICE_META:
            body.append(self._integration_card(service))
        scroll.set_child(body); self.append(scroll)

    def _magnet_converter(self):
        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        title = Gtk.Label(label="Convert magnet link to torrent file", xalign=0); title.add_css_class("title"); box.append(title)
        note = Gtk.Label(label="TorBox receives the magnet for conversion. This public endpoint does not require adding it to your account; conversion can take a few minutes.", xalign=0, wrap=True)
        note.add_css_class("download-meta"); box.append(note)
        row = Gtk.Box(spacing=6)
        self.magnet_entry = Gtk.Entry(placeholder_text="magnet:?xt=urn:btih:…", hexpand=True)
        row.append(self.magnet_entry)
        convert = Gtk.Button(label="Convert and save .torrent")
        convert.connect("clicked", lambda *_: self._convert_magnet())
        row.append(convert); box.append(row)
        self.magnet_status = Gtk.Label(label="", xalign=0, wrap=True); box.append(self.magnet_status)
        frame.set_child(box); return frame

    def _torrent_converter(self):
        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        title = Gtk.Label(label="Convert torrent file to magnet link", xalign=0); title.add_css_class("title"); box.append(title)
        note = Gtk.Label(label="The info-hash and trackers are read locally; the torrent file is not uploaded.", xalign=0, wrap=True)
        note.add_css_class("download-meta"); box.append(note)
        row = Gtk.Box(spacing=6)
        choose = Gtk.Button(label="Choose .torrent file…")
        choose.connect("clicked", self._choose_torrent)
        row.append(choose)
        self.copy_magnet_button = Gtk.Button(label="Copy magnet link", sensitive=False)
        self.copy_magnet_button.connect("clicked", self._copy_magnet)
        row.append(self.copy_magnet_button); box.append(row)
        self.torrent_status = Gtk.Label(label="", xalign=0, wrap=True, selectable=True); box.append(self.torrent_status)
        frame.set_child(box); return frame

    def _usenet_card(self):
        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        title = Gtk.Label(label="TorBox Usenet provider", xalign=0); title.add_css_class("title"); box.append(title)
        note = Gtk.Label(label="Pro plan feature. TorBox says the first account-details request may create a Usenet account. Credentials are fetched only after you press the button and confirm.", xalign=0, wrap=True)
        note.add_css_class("download-meta"); box.append(note)
        button = Gtk.Button(label="View Usenet connection details", halign=Gtk.Align.START)
        button.connect("clicked", lambda *_: self.on_usenet_details() if self.on_usenet_details else self._report("Connect to TorBox first."))
        box.append(button)
        frame.set_child(box); return frame

    def _health_card(self):
        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        title = Gtk.Label(label="Torrent health checker", xalign=0); title.add_css_class("title"); box.append(title)
        note = Gtk.Label(label="Third-party service, not affiliated with TorBox. It can check live seed and peer counts for a torrent.", xalign=0, wrap=True)
        note.add_css_class("download-meta"); box.append(note)
        button = Gtk.Button(label="Open Torrent Health Checker / Enhancer", halign=Gtk.Align.START)
        button.connect("clicked", lambda *_: self._open("https://torboxtools.midnightignite.me/")); box.append(button)
        frame.set_child(box); return frame

    def _convert_magnet(self):
        value = self.magnet_entry.get_text().strip()
        self.magnet_status.set_text("Converting…")
        if self.on_magnet_to_torrent: self.on_magnet_to_torrent(value)
        else: self.magnet_status.set_text("TorBox conversion is unavailable.")

    def set_magnet_status(self, text): self.magnet_status.set_text(text or "")

    def _choose_torrent(self, *_):
        root = self.get_root()
        chooser = Gtk.FileChooserNative.new("Choose torrent file", root if isinstance(root, Gtk.Window) else None,
                                            Gtk.FileChooserAction.OPEN, "Convert", "Cancel")
        filt = Gtk.FileFilter(); filt.set_name("BitTorrent files"); filt.add_pattern("*.torrent"); chooser.add_filter(filt)
        def response(dialog, answer):
            file = dialog.get_file(); dialog.destroy()
            if answer == Gtk.ResponseType.ACCEPT and file and file.get_path():
                self.torrent_status.set_text("Reading locally…")
                self.copy_magnet_button.set_sensitive(False)
                if self.on_torrent_to_magnet: self.on_torrent_to_magnet(file.get_path())
        chooser.connect("response", response); chooser.show()

    def set_torrent_result(self, text):
        self.torrent_status.set_text(text or "")
        self.copy_magnet_button.set_sensitive(bool(text and text.startswith("magnet:?")))

    def _copy_magnet(self, *_):
        text = self.torrent_status.get_text()
        if text.startswith("magnet:?"):
            self._report("Magnet link copied to clipboard." if copy_text(self, text) else "Could not access the clipboard.")

    def _report(self, text):
        if self.on_report: self.on_report(text)

    def _integration_card(self, service):
        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_top(10); box.set_margin_bottom(10); box.set_margin_start(12); box.set_margin_end(12)
        title = Gtk.Label(label=SERVICE_META[service]["label"], xalign=0); title.add_css_class("title"); box.append(title)
        desc = Gtk.Label(label=DESCRIPTIONS[service], xalign=0, wrap=True); desc.add_css_class("download-meta"); box.append(desc)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        configure = Gtk.Button(label="Configure"); configure.connect("clicked", lambda *_: self._configure(service)); buttons.append(configure)
        test = Gtk.Button(label="Test connection"); test.connect("clicked", lambda *_: self._test(service)); buttons.append(test)
        action_label = SERVICE_META[service]["action"]
        if action_label:
            action = Gtk.Button(label=action_label)
            action.connect("clicked", lambda *_: self._action(service)); buttons.append(action)
        box.append(buttons)
        status = Gtk.Label(label="Not configured", xalign=0, wrap=True); status.add_css_class("count")
        self.integration_status[service] = status; box.append(status)
        if service == "sonarr":
            guide = Gtk.Button(label="Open TorBox RDTClient setup guide", halign=Gtk.Align.START)
            guide.connect("clicked", lambda *_: self._open(RDT_GUIDE)); box.append(guide)
        frame.set_child(box)
        return frame

    def _configure(self, service):
        root = self.get_root()
        dialog = Gtk.Dialog(title=f"Configure {SERVICE_META[service]['label']}",
                            transient_for=root if isinstance(root, Gtk.Window) else None, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.ACCEPT)
        dialog.add_button("Save & Test", Gtk.ResponseType.APPLY)
        box = dialog.get_content_area(); box.set_spacing(8)
        for setter in (box.set_margin_top, box.set_margin_bottom, box.set_margin_start, box.set_margin_end): setter(16)
        profile = self.integration_store.get_profile(service) if self.integration_store else IntegrationProfile()
        url = Gtk.Entry(text=profile.base_url, placeholder_text="http://localhost:8989 or https://service.example")
        url.set_hexpand(True)
        self._field(box, "Service base URL (include any reverse-proxy subpath)", url)
        credential = Gtk.Entry(visibility=False, placeholder_text="Leave blank to keep the saved credential")
        credential.set_hexpand(True)
        self._field(box, "API key / access token", credential)
        has_secret = bool(self.integration_store and self.integration_store.get_secret(service))
        secret_state = Gtk.Label(label="A credential is already stored securely." if has_secret else "No credential is stored yet.", xalign=0)
        secret_state.add_css_class("count"); box.append(secret_state)
        forget = Gtk.CheckButton(label="Forget this stored credential")
        if has_secret: box.append(forget)
        scan_path = None; section_id = None
        if service in ("sonarr", "radarr"):
            scan_path = Gtk.Entry(text=profile.scan_path, placeholder_text="/path/as/seen/by/the/Arr/server")
            self._field(box, "Completed-download path on the Arr server (not necessarily this computer)", scan_path)
        elif service == "plex":
            section_id = Gtk.Entry(text=profile.section_id, placeholder_text="e.g. 1")
            self._field(box, "Plex library section ID", section_id)
        note_text = "Plex section refresh does not transfer files." if service == "plex" else "The service must be able to access the files at its own configured filesystem path."
        if service in ("sonarr", "radarr", "jellyfin", "plex"):
            note = Gtk.Label(label=note_text, xalign=0, wrap=True); note.add_css_class("count"); box.append(note)
        error = Gtk.Label(label="", xalign=0, wrap=True); error.add_css_class("bad"); box.append(error)

        def response(d, answer):
            if answer == Gtk.ResponseType.CANCEL:
                d.destroy(); return
            try:
                url_value = validate_base_url(url.get_text())
                if not self.integration_store:
                    raise ValueError("Integration settings are unavailable")
                if forget.get_active():
                    self.integration_store.clear_profile(service)
                    d.destroy()
                    self.set_integration_status(service, "Not configured; saved profile and credential removed.")
                    return
                updated = IntegrationProfile(url_value,
                    scan_path.get_text().strip() if scan_path else "",
                    section_id.get_text().strip() if section_id else "")
                if service in ("sonarr", "radarr") and updated.scan_path and (not updated.scan_path.startswith("/") or "\x00" in updated.scan_path):
                    raise ValueError("Use an absolute POSIX path as seen by the service")
                if service == "plex" and updated.section_id and not updated.section_id.isdigit():
                    raise ValueError("Plex section ID must be numeric")
                if credential.get_text().strip():
                    self.integration_store.set_secret(service, credential.get_text())
                elif not self.integration_store.get_secret(service):
                    raise ValueError("Enter an API key/access token to configure this integration")
                self.integration_store.save_profile(service, updated)
            except (OSError, ValueError) as exc:
                error.set_text(str(exc)[:180]); return
            should_test = answer == Gtk.ResponseType.APPLY
            d.destroy()
            self.set_integration_status(service, "Configured. Credentials are stored outside the settings file.")
            if should_test: self._test(service)
        dialog.connect("response", response)
        dialog.present()

    @staticmethod
    def _field(box, title, widget):
        label = Gtk.Label(label=title, xalign=0, wrap=True); box.append(label); box.append(widget)

    def _test(self, service):
        if self.on_integration_test: self.on_integration_test(service)
        else: self.set_integration_status(service, "Configure this service to test it.")

    def _action(self, service):
        if self.on_integration_action: self.on_integration_action(service)
        else: self.set_integration_status(service, "Integration actions are unavailable.")

    def set_integration_status(self, service, text):
        label = self.integration_status.get(service)
        if label: label.set_text(text or "")

    def _check(self):
        if self.on_check: self.on_check()
        else: self.status.set_text("Connect to TorBox to run this check.")

    def set_status(self, text): self.status.set_text(text or "")

    def _load_torbox_settings(self):
        if self.on_load_torbox_settings: self.on_load_torbox_settings()
        else: self.torbox_settings.set_status("Connect to TorBox to load account settings.")

    def _save_torbox_settings(self, changes):
        if self.on_save_torbox_settings: self.on_save_torbox_settings(changes)
        else: self.torbox_settings.set_status("Connect to TorBox to save account settings.")

    def _open(self, uri):
        try: open_uri(uri)
        except Exception:
            if self.on_report: self.on_report("Could not open the link.")

    def _copy(self):
        if self.on_copy: self.on_copy()
        elif self.on_report: self.on_report("Diagnostic summary is unavailable.")

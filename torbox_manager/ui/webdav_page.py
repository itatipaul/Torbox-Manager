"""Read-only TorBox WebDAV browser implemented with GTK4 and GIO."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk, GLib

DAVS_URI = "davs://webdav.torbox.app/"


class WebDAVPage(Gtk.Box):
    """Mount and browse TorBox WebDAV. Auth uses username ``torbox`` and API key."""

    def __init__(self, token_provider, report=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, vexpand=True)
        self.token_provider = token_provider
        self._report = report
        self._mount = None
        self._root = None
        self._current = None
        self._generation = 0
        self._mount_generation = 0
        self._mount_cancellable = None
        self.set_margin_top(18); self.set_margin_bottom(12); self.set_margin_start(20); self.set_margin_end(20)
        header = Gtk.Box(spacing=8)
        title = Gtk.Label(label="WebDAV", xalign=0); title.add_css_class("library-title")
        header.append(title); header.append(Gtk.Box(hexpand=True))
        self.mount_button = Gtk.Button(label="Mount")
        self.mount_button.connect("clicked", self._mount_clicked)
        header.append(self.mount_button)
        self.refresh_button = Gtk.Button(label="Refresh")
        self.refresh_button.set_sensitive(False); self.refresh_button.connect("clicked", self._refresh_clicked)
        header.append(self.refresh_button)
        self.up_button = Gtk.Button(label="Up")
        self.up_button.set_sensitive(False); self.up_button.connect("clicked", self._up_clicked)
        header.append(self.up_button)
        self.disconnect_button = Gtk.Button(label="Disconnect")
        self.disconnect_button.set_sensitive(False); self.disconnect_button.connect("clicked", self._disconnect_clicked)
        header.append(self.disconnect_button); self.append(header)
        self.path_label = Gtk.Label(label=DAVS_URI, xalign=0, ellipsize=3); self.append(self.path_label)
        self.status = Gtk.Label(label="Read-only TorBox DAVS browser. Uses your TorBox API key; never requests account email or password.", xalign=0, wrap=True)
        self.status.add_css_class("dim-label"); self.append(self.status)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, show_separators=True)
        self.list.set_placeholder(Gtk.Label(label="Mount WebDAV to browse files."))
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); scroll.set_child(self.list)
        self.append(scroll)

    def _report_error(self, message):
        self.status.set_text(message)
        if callable(self._report):
            try: self._report(message)
            except Exception: pass

    def _mount_clicked(self, *_):
        try:
            token = self.token_provider() if callable(self.token_provider) else None
        except Exception as exc:
            self._report_error(f"Could not obtain the TorBox API key: {exc}"); return
        if not token:
            self._report_error("No TorBox API key is available. Connect your account, then try Mount."); return
        self.mount_button.set_sensitive(False); self.status.set_text("Connecting to read-only TorBox WebDAV…")
        try:
            root = Gio.File.new_for_uri(DAVS_URI)
            operation = Gio.MountOperation.new(None)
            operation.set_username("torbox")
            operation.set_password(str(token))
            operation.set_password_save(Gio.PasswordSave.NEVER)
            operation.set_anonymous(False)
            # Retain objects through the async completion callback.
            self._pending_file, self._pending_operation = root, operation
            self._mount_generation += 1
            generation = self._mount_generation
            self._mount_cancellable = Gio.Cancellable.new()
            root.mount_enclosing_volume(Gio.MountMountFlags.NONE, operation, self._mount_cancellable, self._mount_done, generation)
        except (AttributeError, TypeError) as exc:
            self.mount_button.set_sensitive(True)
            self._report_error("This runtime lacks GVfs/WebDAV DAVS support. Install/enable GVfs with its WebDAV backend (gvfs-backends) and retry.")
        except Exception as exc:
            self.mount_button.set_sensitive(True)
            self._report_error(f"Could not start WebDAV mount: {exc}")

    def _mount_done(self, source, result, generation):
        self.mount_button.set_sensitive(True)
        self._mount_cancellable = None
        self._pending_file = self._pending_operation = None
        try:
            source.mount_enclosing_volume_finish(result)
        except GLib.Error as exc:
            text = str(exc)
            if "not supported" in text.lower() or "no handler" in text.lower() or "unknown" in text.lower():
                self._report_error("GVfs/WebDAV DAVS support is missing. Install/enable GVfs with its WebDAV backend (commonly gvfs-backends), then retry.")
            elif "cancel" in text.lower():
                self.status.set_text("WebDAV connection cancelled.")
            else:
                self._report_error(f"WebDAV mount failed: {text}")
            return
        except Exception as exc:
            self._report_error(f"WebDAV mount failed: {exc}"); return
        if generation != self._mount_generation:
            try:
                mount = source.find_enclosing_mount(None)
                if mount: mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, Gio.MountOperation.new(None), None, self._unmount_done, None)
            except Exception: pass
            return
        self._mount = source.find_enclosing_mount(None)
        self._root = source
        self._current = source
        self.mount_button.set_label("Mounted")
        self.disconnect_button.set_sensitive(True); self.refresh_button.set_sensitive(True)
        self.status.set_text("Connected read-only to TorBox WebDAV.")
        self._enumerate(source)

    def _refresh_clicked(self, *_):
        if self._current: self._enumerate(self._current)

    def _up_clicked(self, *_):
        if not self._current or not self._root or self._current.equal(self._root): return
        parent = self._current.get_parent()
        if parent is not None: self._navigate(parent)

    def _navigate(self, file):
        self._current = file
        self._enumerate(file)

    def _enumerate(self, file):
        self._generation += 1
        generation = self._generation
        self._clear_rows()
        self.path_label.set_text(file.get_uri())
        self.status.set_text("Loading directory…")
        try:
            file.enumerate_children_async(
                "standard::name,standard::display-name,standard::type,standard::size,standard::content-type",
                Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, GLib.PRIORITY_DEFAULT, None,
                self._enumeration_started, (file, generation))
        except Exception as exc:
            self._report_error(f"Cannot browse this directory: {exc}")

    def _enumeration_started(self, file, result, state):
        target, generation = state
        if generation != self._generation: return
        try:
            enumerator = file.enumerate_children_finish(result)
            enumerator.next_files_async(100, GLib.PRIORITY_DEFAULT, None, self._next_files, (enumerator, target, generation))
        except GLib.Error as exc:
            self._report_error(f"Cannot list WebDAV directory: {exc}")

    def _next_files(self, enumerator, result, state):
        _, target, generation = state
        if generation != self._generation: return
        try:
            infos = enumerator.next_files_finish(result)
            if not infos:
                enumerator.close_async(GLib.PRIORITY_DEFAULT, None, lambda *_: None)
                self.status.set_text("Directory is empty." if self.list.get_first_child() is None else "Read-only WebDAV directory.")
                self._sync_navigation(); return
            for info in infos:
                child = target.get_child(info.get_name())
                self._append_entry(child, info)
            enumerator.next_files_async(100, GLib.PRIORITY_DEFAULT, None, self._next_files, state)
        except GLib.Error as exc:
            self._report_error(f"Cannot read WebDAV directory: {exc}")

    def _append_entry(self, file, info):
        is_dir = info.get_file_type() == Gio.FileType.DIRECTORY
        row = Gtk.ListBoxRow(); row.set_activatable(True)
        line = Gtk.Box(spacing=10)
        icon = Gtk.Image.new_from_icon_name("folder-symbolic" if is_dir else "text-x-generic-symbolic")
        line.append(icon)
        label = Gtk.Label(label=info.get_display_name() or info.get_name(), xalign=0, hexpand=True)
        label.set_ellipsize(3); line.append(label)
        if not is_dir:
            size = Gtk.Label(label=self._format_size(info.get_size()), xalign=1); size.add_css_class("dim-label"); line.append(size)
        row.set_child(line); row._webdav_file = file; row._webdav_is_dir = is_dir
        row.connect("activate", self._entry_activated)
        self.list.append(row)

    def _entry_activated(self, row):
        file = row._webdav_file
        if row._webdav_is_dir:
            self._navigate(file)
            return
        try:
            open_uri(file.get_uri())
        except Exception as exc:
            self._report_error(f"Could not open file with the default application: {exc}")

    def _disconnect_clicked(self, *_):
        self._mount_generation += 1
        if self._mount_cancellable:
            self._mount_cancellable.cancel()
            self._mount_cancellable = None
        self._pending_file = self._pending_operation = None
        mount = self._mount
        self._generation += 1
        self._mount = self._root = self._current = None
        self.mount_button.set_label("Mount")
        self.disconnect_button.set_sensitive(False); self.refresh_button.set_sensitive(False); self.up_button.set_sensitive(False)
        self.path_label.set_text(DAVS_URI); self._clear_rows()
        if mount is None:
            self.status.set_text("Disconnected."); return
        try:
            mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, Gio.MountOperation.new(None), None, self._unmount_done, None)
            self.status.set_text("Disconnecting from WebDAV…")
        except (AttributeError, Exception) as exc:
            self.status.set_text(f"Disconnected from the browser. The GVfs mount could not be cleanly unmounted: {exc}")

    def disconnect(self):
        """Disconnect (and cancel any pending mount), e.g. before switching accounts."""
        self._disconnect_clicked()

    def _unmount_done(self, mount, result, _data):
        try: mount.unmount_with_operation_finish(result)
        except GLib.Error as exc: self._report_error(f"Disconnected from browser; unmount reported: {exc}")
        else: self.status.set_text("Disconnected.")

    def _sync_navigation(self):
        self.up_button.set_sensitive(bool(self._current and self._root and not self._current.equal(self._root)))

    def _clear_rows(self):
        while (row := self.list.get_first_child()) is not None:
            self.list.remove(row)

    @staticmethod
    def _format_size(size):
        value = float(size or 0)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024 or unit == "TB":
                return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
            value /= 1024

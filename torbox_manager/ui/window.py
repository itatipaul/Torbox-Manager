"""Main window: library, transfers, add-downloads dialog and preferences."""
from __future__ import annotations
import threading
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib, Pango
from .. import __version__
from dataclasses import replace
from ..actions import ActionService, supported_controls
from ..api import TorBoxError
from ..integrations import IntegrationClient, IntegrationStore
from ..library import filter_downloads, SORTS
from ..models import PLAN_NAMES, StatusGroup
from ..settings import Settings, parse_player_command
from ..store import Store
from ..torrent_tools import torrent_to_magnet
from ..playback import PlayerUnavailableError, launch_player, watch_player
from ..webhook import WebhookConfig, WebhookConfigStore
from .launch import open_uri
from .layout import library_layout_mode, library_grid_columns
from ..validation import ItemKind, classify_line, read_upload
from .add_dialog import AddDialog
from .download_row import DetailsPanel, DownloadRow
from ..formatting import fmt_size
from ..theme import LIGHT_ACCENTS, light_css
from .onboarding import OnboardingPage
from .sidebar import Sidebar
from .transfers_page import TransfersPage
from .account_page import AccountPage
from .clipboard import copy_text
from .automations_page import AutomationsPage
from .tools_page import ToolsPage
from .webdav_page import WebDAVPage
from .feeds_page import FeedsPage
from .visual_pages import DashboardPage, GridCard
from ..live import live_items

OP_DONE = {"pause": "Paused", "resume": "Resumed", "delete": "Deleted", "reannounce": "Reannounced"}
OP_LABEL = (("pause", "Pause"), ("resume", "Resume"), ("delete", "Delete"), ("reannounce", "Reannounce"))

def _icon_label(icon_name: str, label: str) -> Gtk.Box:
    """Return a visible icon-plus-text child for controls in the header and toolbar."""
    child = Gtk.Box(spacing=6)
    child.append(Gtk.Image.new_from_icon_name(icon_name))
    child.append(Gtk.Label(label=label))
    return child

def _clear(box: Gtk.Box) -> None:
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling(); box.remove(child); child = nxt

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, store: Store, client_factory, settings=None, **kwargs):
        super().__init__(**kwargs)
        self.store = store
        self.client = None; self.actions = None; self.transfer_manager = None; self.settings = settings
        self.integration_store = IntegrationStore(); self.integration_client = IntegrationClient(self.integration_store)
        self.webhook_store = WebhookConfigStore()
        self.on_settings_saved = None      # callable(settings, poll_changed)
        self.on_refresh_requested = None   # callable(): ask the poller for an immediate refresh
        self.on_auth_error = None          # callable(): TorBox rejected the API key
        self.filter_key = "all"; self.dashboard_filters: set[str] = set(); self.query = ""
        self.sort_by = SORTS[0]; self.sort_descending = True; self._refresh_click_pending = False
        self._rows: dict[tuple[str, int], DownloadRow] = {}
        self._busy: set[tuple[str, int]] = set()
        self._bulk_busy = False
        self._selecting = False; self._checked: set[tuple[str, int]] = set()
        self._panel: DetailsPanel | None = None; self._panel_key = None
        self._chooser = None; self._sidebar_pending = False
        self._token_provider = lambda: None
        self.library_view = getattr(self.settings, "library_view", "grid") if self.settings else "grid"
        self._last_page = getattr(self.settings, "last_page", "dashboard") if self.settings else "dashboard"
        # Keep the minimum below a typical half-screen tile width. A 900px
        # minimum prevents GNOME/KDE from snapping the window to the left or
        # right half of the display, so the window manager maximizes it instead.
        self.set_default_size(1200, 760); self.set_size_request(620, 460); self.set_resizable(True); self.add_css_class("torbox-manager")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.onboarding = OnboardingPage(client_factory)
        self.stack.add_named(self._build_shell(), "shell")
        # The sign-in screen needs its own title bar for minimise, maximise, close and dragging.
        signin = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        signin_bar = Gtk.HeaderBar(); signin_bar.add_css_class("tbm-header"); signin_bar.set_show_title_buttons(True)
        signin_bar.set_title_widget(Gtk.Label(label="TorBox Manager"))
        signin.append(signin_bar); signin.append(self.onboarding)
        self.stack.add_named(signin, "onboarding")
        self.set_content(self.stack)
        self._install_keyboard_shortcuts()
        self._install_drop_targets()
        self._library_layout_mode = None
        self._activity_events = []
        self._visual_css = None
        self._appearance_theme_handler = None
        GLib.timeout_add(500, self._adapt_library_layout)
        GLib.timeout_add(1000, self._sample_speeds)

    def _install_keyboard_shortcuts(self):
        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", self._on_key_pressed)
        self.add_controller(controller)

    def _on_key_pressed(self, _controller, keyval, _keycode, state):
        key = Gdk.keyval_name(keyval) or ""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if key == "Escape" and self._selecting:
            self.select_button.set_active(False); return True
        if ctrl and key.lower() == "a":
            if not self._selecting: self.select_button.set_active(True)
            self._toggle_select_all(None); return True
        if key == "Delete" and self._selecting:
            self._bulk_control("delete"); return True
        if ctrl and key.lower() == "k":
            self._show_command_palette(); return True
        if ctrl and key.lower() == "b":
            self._toggle_sidebar(); return True
        if ctrl and key.lower() == ",":
            self.show_preferences(); return True
        if ctrl and key.lower() == "n":
            self.show_add_dialog(); return True
        if key == "F2":
            selected = self._selected_downloads()
            target = selected[0] if len(selected) == 1 else (self._panel.download if self._panel else None)
            if target is not None: self._rename_download(target); return True
        return False

    # ---- shell ---------------------------------------------------------------------------
    def show_shell(self):
        self.stack.set_visible_child_name("shell"); self.refresh()
        if self._last_page != "dashboard": self.show_page(self._last_page)
    def show_onboarding(self, message="", cancellable=False):
        self.onboarding.reset(message); self.onboarding.cancel_btn.set_visible(cancellable)
        self.onboarding.on_cancel = self.show_shell; self.stack.set_visible_child_name("onboarding"); self.onboarding.entry.grab_focus()
    def set_banner(self, text: str | None):
        self.banner.set_title(text or ""); self.banner.set_revealed(bool(text))
    def toast(self, text: str) -> None:
        toast = Adw.Toast.new(text[:200])
        try: toast.set_use_markup(False)       # names may contain & or <
        except AttributeError: pass
        self.toasts.add_toast(toast)
    def refresh(self):
        self._update_sidebar()
        self._refresh_library()
        if hasattr(self, "dashboard_page"):
            self.dashboard_page.update(list(self.store.items.values()), self.store.user, self.store.last_update, self._activity_events)
        self._update_global_transfer_speeds()
        if hasattr(self, "account_page"):
            self.account_page.update(self.store.user, list(self.store.items.values()))
        if hasattr(self, "automations_page") and self.settings:
            self.automations_page.update_settings(self.settings)
        when = self.store.last_update.astimezone().strftime("%H:%M:%S") if self.store.last_update else "Waiting for TorBox…"
        self.updated_label.set_text(f"Updated {when}" if self.store.last_update else when)
    def _local_transfers(self) -> list:
        manager = self.transfer_manager
        return [t for t in manager.list() if t.state == "downloading"] if manager else []

    def _combined_transfer_speeds(self) -> tuple[float, float]:
        """Combine TorBox-reported speeds with locally streamed file transfers."""
        dl, ul = self.store.total_speeds()
        return dl + sum(max(0.0, float(t.speed or 0.0)) for t in self._local_transfers()), ul

    def _update_global_transfer_speeds(self) -> None:
        dl, ul = self._combined_transfer_speeds()
        cloud = self.store.total_speeds()[0]
        local = max(0.0, dl - cloud)
        split = f"Cloud ↓ {self._format_rate(cloud)}   This PC ↓ {self._format_rate(local)}"
        if hasattr(self, "header_transfer_monitor"):
            self.header_transfer_monitor.set_text(f"↓ {self._format_rate(dl)}   ↑ {self._format_rate(ul)}")
            self.header_transfer_monitor.set_tooltip_text(split)
        active = self._local_transfers()
        if hasattr(self, "sidebar"):
            self.sidebar.update_transfer_speeds(dl, ul, active)
            self.sidebar.set_speed_tooltip(split)
        if hasattr(self, "dashboard_page"):
            self.dashboard_page.live.update(live_items(self.store.items.values(), active), cloud, local, ul)

    def _sample_speeds(self) -> bool:
        """Once a second: clear stalled speeds, refresh the labels, add one point to each graph."""
        if self.transfer_manager: self.transfer_manager.expire_stale_speeds()
        self._update_global_transfer_speeds()
        if hasattr(self, "sidebar"): self.sidebar.sample(self._combined_transfer_speeds()[0])
        if hasattr(self, "transfers_page"): self.transfers_page.sample()
        return True

    def _update_sidebar(self) -> None:
        self.sidebar.transfer_count = self.transfers_page.unfinished_count()
        self.sidebar.update(self.store)
        self._update_global_transfer_speeds()
    def _queue_sidebar_update(self) -> None:
        """Rebuild the sidebar on the next idle: never destroy a button inside its own click handler."""
        if self._sidebar_pending: return
        self._sidebar_pending = True
        def run():
            self._sidebar_pending = False; self._update_sidebar(); return False
        GLib.idle_add(run)
    def _navigate(self, page: str) -> None:
        if page == "transfers": self.show_transfers()
        elif page == "library": self.show_library()
        else: self.show_page(page)
    def _remember_page(self, page: str) -> None:
        self._last_page = page
        if self.settings:
            self.settings.last_page = page
            try: self.settings.save()
            except OSError: pass
    def show_page(self, page: str) -> None:
        if page == "dashboard":
            self.content.set_visible_child_name("dashboard"); self.sidebar.active_page = page; self._remember_page(page); self._queue_sidebar_update(); return
        if page not in {"account", "webdav", "automations", "tools", "feeds"}: return
        self.content.set_visible_child_name(page)
        self.sidebar.active_page = page
        self._remember_page(page)
        self._queue_sidebar_update()
    def show_library(self) -> None:
        self.content.set_visible_child_name("library"); self.sidebar.active_page = "library"; self._remember_page("library"); self._queue_sidebar_update()
    def show_transfers(self) -> None:
        self.content.set_visible_child_name("transfers"); self.sidebar.active_page = "transfers"; self._remember_page("transfers"); self._queue_sidebar_update()
    def _adapt_library_layout(self):
        """Stack download details beneath the library when the content column is narrow."""
        if not hasattr(self, "library_paned"): return True
        width = self.content.get_width()
        if width <= 0: return True
        mode = library_layout_mode(width)
        if mode == self._library_layout_mode: return True
        self._library_layout_mode = mode
        if mode == "stacked":
            self.library_paned.set_orientation(Gtk.Orientation.VERTICAL)
            height = max(480, self.content.get_height())
            self.library_paned.set_position(int(height * 0.58))
        else:
            self.library_paned.set_orientation(Gtk.Orientation.HORIZONTAL)
            self.library_paned.set_position(max(420, width - 360))
        return True
    def select_download(self, kind: str, ident: int) -> None:
        """Bring a download into view (used when the user clicks a desktop notification)."""
        self.present(); self._clear_filters(); self.show_library()
        row = self._rows.get((kind, int(ident)))
        if row is not None: self.download_list.select_row(row)

    # ---- library -------------------------------------------------------------------------
    def _set_filter(self, key: str):
        self.filter_key = key; self.dashboard_filters.clear(); self._sync_filter_checks()
        self.sidebar.active_filter = key; self.sidebar.active_page = "library"
        self.content.set_visible_child_name("library"); self._refresh_library(); self._queue_sidebar_update()
    @staticmethod
    def _sort_rows(a: DownloadRow, b: DownloadRow) -> int: return a.sort_index - b.sort_index
    _loading = False
    def begin_loading(self) -> None:
        """Show "Loading your library…" until the first poll answers (or fails)."""
        self._loading = True; self._refresh_library()
    def end_loading(self) -> None:
        if self._loading: self._loading = False; self._refresh_library()
    def _refresh_library(self):
        downloads = list(self.store.items.values())
        filter_selection = self.dashboard_filters if self.dashboard_filters else self.filter_key
        visible = filter_downloads(downloads, filter_selection, self.query, self.sort_by, self.sort_descending)
        total_size = sum(d.size for d in visible)
        self.results_label.set_text(f"{len(visible)} of {len(downloads)} downloads" + (f" · {fmt_size(total_size)}" if total_size else ""))
        if hasattr(self, "grid_box") and self.library_view == "grid": self._refresh_grid(visible)
        if not visible:
            self._clear_rows()
            title = "No downloads yet" if not downloads else "No matching downloads"
            subtitle = "Your TorBox downloads will appear here." if not downloads else "Try another search or clear the current filter."
            loading = self._loading and not downloads
            if loading: title, subtitle = "Loading your library…", "Fetching your downloads from TorBox. This usually takes a few seconds."
            self.empty_spinner.set_visible(loading); self.empty_spinner.set_spinning(loading); self.empty_clear.set_visible(not loading)
            self.empty_title.set_text(title); self.empty_subtitle.set_text(subtitle)
            self.library_stack.set_visible_child_name("empty"); self._show_details(None); self._update_bulk_controls()
            return
        self.library_stack.set_visible_child_name(self.library_view)
        wanted = {(d.kind.value, d.id): (index, d) for index, d in enumerate(visible)}
        for key in [k for k in self._rows if k not in wanted]:
            self.download_list.remove(self._rows.pop(key))      # removing the selected row clears the details pane
            self._checked.discard(key)                          # never act on a download that is no longer shown
        for key, (index, download) in wanted.items():
            row = self._rows.get(key)
            if row is None:
                row = DownloadRow(download, self._on_row_checked, self._show_download_context); self._rows[key] = row
                row.check.set_visible(self._selecting); self.download_list.append(row)
            else: row.update(download)                           # in place: selection and scroll position survive
            row.sort_index = index
        self.download_list.invalidate_sort()
        selected = self.download_list.get_selected_row()
        if selected is not None: self._show_details(selected.download)
        elif not self._selecting: self._show_details(None)
        self._update_bulk_controls()
    def _on_library_grid_width(self, widget, _param):
        """Reflow library cards as the available grid width changes."""
        width = widget.get_width()
        if width <= 0:
            return
        columns = library_grid_columns(width)
        if widget.get_max_children_per_line() != columns:
            widget.set_max_children_per_line(columns)

    def _refresh_grid(self, downloads):
        child = self.grid_box.get_first_child()
        while child:
            nxt = child.get_next_sibling(); self.grid_box.remove(child); child = nxt
        for download in downloads: self.grid_box.append(GridCard(download, self._on_grid_selected, self._show_download_context))

    def _on_grid_selected(self, download):
        self._show_details(download); self._panel_key = (download.kind.value, download.id)

    def _set_library_view(self, view):
        self.library_view = view
        if self.settings:
            self.settings.library_view = view
            try: self.settings.save()
            except OSError: pass
        self.library_stack.set_visible_child_name(view)
        self.view_toggle.set_label("Grid view" if view == "list" else "List view")
        self._refresh_library()

    def record_activity(self, event, name, detail=""):
        self._activity_events.insert(0, (str(event).title(), str(name), str(detail)))
        self._activity_events = self._activity_events[:30]
        if hasattr(self, "dashboard_page"):
            self.dashboard_page.update(list(self.store.items.values()), self.store.user, self.store.last_update, self._activity_events)

    def _clear_rows(self):
        for row in list(self._rows.values()): self.download_list.remove(row)
        self._rows.clear()
        self._checked.clear()
    def _on_search(self, entry):
        self.query = entry.get_text(); self._refresh_library()
    def _on_sort_choice(self, button, sort_name):
        if button.get_active():
            self.sort_by = sort_name
            self.sort_title.set_text(f"Sort · {sort_name}")
            self._refresh_library()
    def _toggle_sort_direction(self, button):
        self.sort_descending = button.get_active()
        self._refresh_library()
    def _on_dashboard_filter(self, *_args):
        if getattr(self, "_syncing_filters", False): return
        self.dashboard_filters = {key for key, button in self.filter_checks.items() if button.get_active()}
        self.filter_key = "all"
        self.sidebar.active_filter = "all"
        self.sidebar.active_page = "library"
        self._refresh_library(); self._queue_sidebar_update()
    def _sync_filter_checks(self):
        wanted = set(self.dashboard_filters)
        self._syncing_filters = True
        for key, button in getattr(self, "filter_checks", {}).items():
            button.set_active(key in wanted)
        self._syncing_filters = False
    def _request_library_refresh(self, *_args):
        if self._refresh_click_pending: return
        self._refresh_click_pending = True
        self.refresh_button.set_sensitive(False)
        self._request_refresh()
        self.toast("Library refresh requested.")
        GLib.timeout_add(1800, self._enable_refresh_button)
    def _enable_refresh_button(self):
        self._refresh_click_pending = False
        if hasattr(self, "refresh_button"): self.refresh_button.set_sensitive(True)
        return False
    def _on_row_selected(self, _list, row):
        if row is not None: self._show_details(row.download)
        self._update_bulk_controls()

    def _show_download_context(self, download, operation):
        if operation == "rename": self._rename_download(download)
        elif operation == "airlock": self._airlock_download(download, True)
        else: self._control_download(download, operation)

    def _show_download_context(self, download, operation):
        if operation == "rename": self._rename_download(download)
        elif operation == "airlock": self._airlock_download(download, True)
        else: self._control_download(download, operation)

    def _toggle_selection_mode(self, button):
        self._selecting = button.get_active()
        self.download_list.unselect_all()
        # While selecting, the check boxes hold the selection and a click anywhere on a row toggles it.
        self.download_list.set_selection_mode(Gtk.SelectionMode.NONE if self._selecting else Gtk.SelectionMode.SINGLE)
        for row in self._rows.values():
            if not self._selecting: row.check.set_active(False)
            row.check.set_visible(self._selecting)
        button.set_label("Done selecting" if self._selecting else "Select")
        self._update_bulk_controls()

    def _on_row_activated(self, _list, row):
        if not self._selecting: return
        row.check.set_active(not row.check.get_active()); self._show_details(row.download)

    def _on_row_checked(self, row, checked):
        key = (row.download.kind.value, row.download.id)
        if checked: self._checked.add(key)
        else: self._checked.discard(key)
        self._update_bulk_controls()

    def _all_checked(self) -> bool: return bool(self._rows) and len(self._checked) == len(self._rows)

    def _toggle_select_all(self, _button):
        """Check every download shown under the current search and filters, or uncheck them all."""
        check = not self._all_checked()
        if check: self.select_button.set_active(True)      # turns selection mode on if needed
        for row in self._rows.values(): row.check.set_active(check)

    def _selected_downloads(self):
        return [row.download for row in sorted(self._rows.values(), key=lambda r: r.sort_index)
                if (row.download.kind.value, row.download.id) in self._checked]

    def _update_bulk_controls(self):
        if not hasattr(self, "bulk_count"): return
        selected = self._selected_downloads()
        self.bulk_count.set_text(f"{len(selected)} selected")
        self.select_all_button.set_label("Deselect all" if self._all_checked() else "Select all")
        self.select_all_button.set_sensitive(bool(self._rows))
        for operation, button in self._bulk_buttons.items():
            if operation == "download": available = sum(d.is_ready for d in selected)
            elif operation == "airlock": available = sum(d.is_ready or d.status_group == StatusGroup.AIRLOCKED for d in selected)
            elif operation == "copy": available = sum(d.is_ready for d in selected)
            else: available = sum(operation in supported_controls(d) for d in selected)
            label = {"download": "Download ZIPs", "airlock": "Airlock", "copy": "Copy links"}.get(operation, operation.title())
            button.set_label(f"{label} ({available})")
            button.set_visible(bool(selected) and available > 0)
            button.set_sensitive(not self._bulk_busy and available > 0)

    def _bulk_control(self, operation):
        selected = self._selected_downloads()
        if operation == "download":
            selected = [d for d in selected if d.is_ready]
            if not selected or not self.transfer_manager: return
            self._choose_folder(lambda folder: self._bulk_download_zips(selected, folder)); return
        if operation == "copy":
            selected = [d for d in selected if d.is_ready]
            if selected: self._bulk_copy_links(selected)
            return
        if operation == "airlock":
            selected = [d for d in selected if d.is_ready or d.status_group == StatusGroup.AIRLOCKED]
            if selected: self._bulk_airlock(selected)
            return
        selected = [d for d in selected if operation in supported_controls(d)]
        if not selected or not self.actions or self._bulk_busy: return
        if operation == "delete":
            dialog = Adw.MessageDialog(transient_for=self, heading=f"Delete {len(selected)} downloads?",
                                       body="This removes the selected supported downloads from TorBox.")
            dialog.add_response("cancel", "Cancel"); dialog.add_response("delete", f"Delete {len(selected)}")
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            def response(d, answer):
                if answer == "delete": self._run_bulk_control(selected, operation)
                d.close()
            dialog.connect("response", response); dialog.present(); return
        self._run_bulk_control(selected, operation)

    def _bulk_download_zips(self, selected, folder):
        started = 0; failed = 0
        for download in selected:
            try:
                name = download.name.strip() or f"{download.kind.value}-{download.id}"
                self.transfer_manager.enqueue(download.kind, download.id, None, f"{download.id}-{name}.zip", folder, 0, True)
                started += 1
            except Exception: failed += 1
        self.toast(f"Queued {started} ZIP downloads" + (f"; {failed} failed" if failed else ""))
        if started: self.show_transfers()

    def _bulk_copy_links(self, selected):
        if not self.actions or self._bulk_busy: return
        self._bulk_busy = True; self._update_bulk_controls()
        def work():
            links = []; failures = 0
            for download in selected:
                try: links.append((download.name, self.actions.download_link(download, zip_link=True)))
                except Exception: failures += 1
            return links, failures
        def success(result):
            links, failures = result
            text = "\n".join(f"{name}\t{url}" for name, url in links)
            if text and copy_text(self, text): self.toast(f"Copied {len(links)} links" + (f"; {failures} failed" if failures else ""))
            else: self.toast("Could not copy download links")
        def done(): self._bulk_busy = False; self._update_bulk_controls()
        self._run_async(work, success, done)

    def _bulk_airlock(self, selected):
        to_add = [d for d in selected if d.status_group != StatusGroup.AIRLOCKED]
        to_remove = [d for d in selected if d.status_group == StatusGroup.AIRLOCKED]
        dialog = Adw.MessageDialog(transient_for=self, heading="Update Airlock for selected downloads?",
                                   body=f"Add {len(to_add)} items to Airlock and remove {len(to_remove)} items from Airlock.")
        dialog.add_response("cancel", "Cancel"); dialog.add_response("apply", "Apply")
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)
        def response(d, answer):
            if answer == "apply":
                self._bulk_busy = True; self._update_bulk_controls()
                def work():
                    ok = failed = 0
                    for item in selected:
                        try: self.actions.set_airlocked(item, item in to_add); ok += 1
                        except Exception: failed += 1
                    return ok, failed
                def success(result):
                    self.toast(f"Airlock updated: {result[0]} succeeded, {result[1]} failed")
                    self._request_refresh(bypass_cache=True)
                def done(): self._bulk_busy = False; self._update_bulk_controls()
                self._run_async(work, success, done)
            d.close()
        dialog.connect("response", response); dialog.present()

    def _run_bulk_control(self, selected, operation):
        self._bulk_busy = True; self._update_bulk_controls()
        def work():
            results = []
            for download in selected:
                try: self.actions.control(download, operation); results.append((download.name, True, ""))
                except TorBoxError as exc:
                    if exc.auth_error: raise
                    results.append((download.name, False, str(exc)))
                except Exception as exc: results.append((download.name, False, str(exc)))
            return results
        def success(results):
            done = sum(ok for _, ok, _ in results); failed = len(results) - done
            self.set_banner(None)
            self.toast(f"{operation.title()}: {done} succeeded" + (f", {failed} failed" if failed else ""))
            for row in self._rows.values(): row.check.set_active(False)
            self._request_refresh()
        def done():
            self._bulk_busy = False; self._update_bulk_controls()
        self._run_async(work, success, done)

    # ---- details -------------------------------------------------------------------------
    def _is_busy(self, download) -> bool: return (download.kind.value, download.id) in self._busy
    def _detail_callbacks(self, download) -> dict:
        if not self.client: return {}
        controls = [(label, op) for op, label in OP_LABEL if op in supported_controls(download)]
        return {"controls": controls, "control": self._control_download, "file": self._file_action,
                "zip": self._zip_action, "busy": self._is_busy, "airlock": self._airlock_download,
                "rename": self._rename_download, "tags": self._edit_tags}
    def _show_details(self, download):
        if download is None:
            self._panel = None; self._panel_key = None; _clear(self.detail_box)
            title = Gtk.Label(label="Download details", xalign=0); title.add_css_class("title"); self.detail_box.append(title)
            msg = Gtk.Label(label="Select a download to inspect its status and files.", wrap=True, xalign=0); msg.add_css_class("download-meta"); self.detail_box.append(msg)
            return
        key = (download.kind.value, download.id); callbacks = self._detail_callbacks(download)
        if self._panel is not None and self._panel_key == key:
            self._panel.update(download, callbacks); return
        _clear(self.detail_box)
        self._panel = DetailsPanel(download, callbacks); self._panel_key = key; self.detail_box.append(self._panel)
    def _redraw_details(self, download) -> None:
        key = (download.kind.value, download.id)
        if self._panel is not None and self._panel_key == key:
            row = self._rows.get(key); current = row.download if row else download
            self._panel.update(current, self._detail_callbacks(current))

    # ---- services & async actions ---------------------------------------------------------
    def set_services(self, client, transfer_manager, settings):
        self.client, self.transfer_manager, self.settings = client, transfer_manager, settings
        self.actions = ActionService(client) if client else None
        self.account_page.set_refresh_callback(self._request_refresh)
        self.automations_page.update_settings(settings)
        self.add_button.set_sensitive(client is not None)
        if transfer_manager is not self.transfers_page.manager: self.transfers_page.set_manager(transfer_manager)
        self._refresh_library()
        self.account_page.update(self.store.user, list(self.store.items.values()))
    def disconnect_webdav(self):
        if hasattr(self, "webdav_page"):
            self.webdav_page.disconnect()
    def on_transfer_update(self, transfer) -> None:
        changed = self.transfers_page.update_transfer(transfer)
        # Progress callbacks arrive throughout a download, not only on state changes.
        # Keep the header and sidebar totals in sync with the active local transfers.
        self._update_global_transfer_speeds()
        if changed: self._queue_sidebar_update()
    def _request_refresh(self, *, bypass_cache: bool = False) -> None:
        if self.on_refresh_requested: self.on_refresh_requested(bypass_cache)
    def _run_async(self, work, success=None, done=None, failure=None):
        def run():
            try: result, error = work(), None
            except Exception as exc: result, error = None, exc
            GLib.idle_add(self._action_result, result, error, success, done, failure)
        threading.Thread(target=run, daemon=True, name="torbox-action").start()
    def _diagnose_account(self):
        if not self.client:
            self.toast("Connect to TorBox first."); return
        from ..account_probe import run_probe
        self.account_page.diagnose_button.set_sensitive(False); self.account_page.diagnose_button.set_label("Checking…")
        def finish(*_):
            self.account_page.diagnose_button.set_sensitive(True); self.account_page.diagnose_button.set_label("Check account data")
        self._run_async(lambda: run_probe(self.client), self._show_probe_dialog, done=finish, failure=lambda exc: self.toast("Could not check account data."))
    def _show_probe_dialog(self, text: str) -> None:
        dialog = Adw.MessageDialog(transient_for=self, heading="Account data check",
                                   body="Contains only field names, types and sizes: no key, email, names or links.")
        label = Gtk.Label(label=text, xalign=0, selectable=True, wrap=False); label.add_css_class("monospace")
        scroll = Gtk.ScrolledWindow(min_content_height=260, max_content_height=420, min_content_width=520, propagate_natural_height=True)
        scroll.set_child(label); dialog.set_extra_child(scroll)
        dialog.add_response("close", "Close"); dialog.add_response("copy", "Copy")
        dialog.set_response_appearance("copy", Adw.ResponseAppearance.SUGGESTED)
        def response(d, selected):
            if selected == "copy": self.toast("Copied. Paste it into the chat." if copy_text(self, text) else "Could not access the clipboard.")
            d.close()
        dialog.connect("response", response); dialog.present()
    def _check_connection(self):
        if not self.client:
            self.tools_page.set_status("Connect to TorBox first."); return
        self.tools_page.set_status("Checking account connection…")
        def success(user):
            self.tools_page.set_status(f"Connected · {user.email or 'TorBox account'} · {PLAN_NAMES.get(user.plan, 'Plan ' + str(user.plan))}")
        self._run_async(self.client.user_me, success)
    def _integration_test(self, service):
        self.tools_page.set_integration_status(service, "Testing connection…")
        def work():
            try: return self.integration_client.test_connection(service), ""
            except Exception as exc: return "", str(exc)[:180]
        def finish(result):
            message, error = result
            self.tools_page.set_integration_status(service, error or message)
        self._run_async(work, finish)
    def _integration_action(self, service):
        self.tools_page.set_integration_status(service, "Sending explicit API action…")
        def work():
            try: return self.integration_client.perform_action(service), ""
            except Exception as exc: return "", str(exc)[:180]
        def finish(result):
            message, error = result
            self.tools_page.set_integration_status(service, error or message)
            if not error: self.toast(message)
        self._run_async(work, finish)
    def _convert_magnet_to_torrent(self, magnet):
        if not self.client:
            self.tools_page.set_magnet_status("Connect to TorBox first."); return
        self.tools_page.set_magnet_status("Converting magnet with TorBox…")
        def success(data):
            chooser = Gtk.FileChooserNative.new("Save converted torrent", self, Gtk.FileChooserAction.SAVE, "Save", "Cancel")
            chooser.set_current_name("converted.torrent")
            def response(dialog, answer):
                selected = dialog.get_file(); dialog.destroy()
                if answer != Gtk.ResponseType.ACCEPT or not selected or not selected.get_path():
                    self.tools_page.set_magnet_status("Conversion finished; save cancelled."); return
                try:
                    Path(selected.get_path()).write_bytes(data)
                    self.tools_page.set_magnet_status(f"Saved torrent file ({len(data):,} bytes).")
                except OSError:
                    self.tools_page.set_magnet_status("Could not save the converted torrent file.")
            chooser.connect("response", response); chooser.show()
        self._run_async(lambda: self.client.magnet_to_torrent_file(magnet), success)
    def _convert_torrent_to_magnet(self, path):
        def work():
            kind, _name, data = read_upload(path)
            if kind != ItemKind.TORRENT_FILE: raise ValueError("Choose a .torrent file")
            return torrent_to_magnet(data)
        def success(magnet):
            self.tools_page.set_torrent_result(magnet)
            self.toast("Torrent converted locally. Copy the magnet link when ready.")
        self._run_async(work, success)
    def _view_usenet_details(self):
        if not self.client:
            self.toast("Connect to TorBox first."); return
        dialog = Adw.MessageDialog(transient_for=self, heading="Request TorBox Usenet details?",
                                   body="This contacts TorBox using your API key. TorBox documents that the first account-details request may create your Usenet account. Any returned username/password will be shown only in a private dialog.")
        dialog.add_response("cancel", "Cancel"); dialog.add_response("continue", "Continue")
        dialog.set_response_appearance("continue", Adw.ResponseAppearance.SUGGESTED)
        def response(d, answer):
            d.close()
            if answer == "continue":
                self.toast("Loading Usenet connection details…")
                self._run_async(self.client.usenet_provider_details, self._show_usenet_details)
        dialog.connect("response", response); dialog.present()
    def _load_torbox_settings(self):
        if not self.client:
            self.tools_page.torbox_settings.set_status("Connect to TorBox first."); return
        page = self.tools_page.torbox_settings
        page.set_busy(True, "Loading settings from TorBox…")
        def success(result):
            settings, cdn_options = result
            page.set_loaded(settings, cdn_options)
        def done():
            if page.operation_status.get_text() == "Loading settings from TorBox…":
                page.set_status("Could not load settings. Check the app message and try again.")
            page.set_busy(False)
        self._run_async(lambda: (self.client.get_integration_settings(), self.client.get_cdn_options()), success, done)
    def _save_torbox_settings(self, changes):
        if not self.client:
            self.tools_page.torbox_settings.set_status("Connect to TorBox first."); return
        page = self.tools_page.torbox_settings
        page.set_busy(True, "Saving settings to TorBox…")
        def success(_result):
            page.mark_saved(changes)
            page.set_status("Saved to your TorBox account. Changes sync with TorBox clients.")
        def done():
            if page.operation_status.get_text() == "Saving settings to TorBox…":
                page.set_status("Could not save settings. Check the app message and try again.")
            page.set_busy(False)
        self._run_async(lambda: self.client.update_integration_settings(changes), success, done)
    @staticmethod
    def _format_usenet_details(connection, account, reveal=False):
        lines = []
        sensitive = ("password", "username", "user", "token", "secret", "credential", "auth")
        def visit(value, prefix=""):
            if isinstance(value, dict):
                for key, item in value.items():
                    name = str(key)
                    lowered = name.casefold()
                    if isinstance(item, (dict, list)):
                        visit(item, f"{prefix}{name} / ")
                    elif item is not None and not isinstance(item, bool):
                        text = str(item).strip()
                        if not text: continue
                        if any(word in lowered for word in sensitive) and not reveal: text = "•••••••• (hidden)"
                        lines.append(f"{prefix}{name}: {text[:300]}")
            elif isinstance(value, list):
                for item in value: visit(item, prefix)
        lines.append("SERVER CONNECTION")
        visit(connection)
        lines.append("")
        lines.append("ACCOUNT")
        visit(account)
        return "\n".join(lines)[:12000]
    def _show_usenet_details(self, details):
        connection, account = details
        dialog = Gtk.Dialog(title="TorBox Usenet connection details", transient_for=self, modal=True)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        box = dialog.get_content_area(); box.set_spacing(8)
        for setter in (box.set_margin_top, box.set_margin_bottom, box.set_margin_start, box.set_margin_end): setter(14)
        warning = Gtk.Label(label="Treat any credentials below like a password. They are not saved by TorBox Manager.", xalign=0, wrap=True)
        box.append(warning)
        reveal = Gtk.CheckButton(label="Show username/password fields")
        view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, monospace=True)
        view.get_buffer().set_text(self._format_usenet_details(connection, account))
        reveal.connect("toggled", lambda button: view.get_buffer().set_text(self._format_usenet_details(connection, account, button.get_active())))
        box.append(reveal)
        scroll = Gtk.ScrolledWindow(min_content_height=280, vexpand=True)
        scroll.set_child(view); box.append(scroll)
        dialog.connect("response", lambda d, _r: d.destroy()); dialog.set_default_size(560, 480); dialog.present()
    def _copy_diagnostics(self):
        display = self.get_display()
        if not display: return
        user = self.store.user
        text = "\n".join((
            f"TorBox Manager {__version__}",
            f"Plan: {PLAN_NAMES.get(user.plan, 'Plan ' + str(user.plan))}",
            f"Downloads loaded: {len(self.store.items)}",
            f"Active downloads: {sum(1 for d in self.store.items.values() if d.active)}",
            f"Transfers in progress: {self.transfers_page.unfinished_count()}",
            "API key: [not included]",
        ))
        self.toast("Diagnostic summary copied." if copy_text(self, text) else "Could not access the clipboard.")
    def _action_result(self, result, error, success, done=None, failure=None):
        try:
            if error is not None:
                handled = bool(failure(error)) if failure else False
                if isinstance(error, TorBoxError) and error.auth_error and self.on_auth_error: self.on_auth_error()
                elif not handled: self.set_banner(str(error)[:240])
            elif success: success(result)
        finally:
            if done: done()
        return False
    def _control_download(self, download, operation):
        if not self.client or self._is_busy(download): return
        if operation == "delete":
            dialog = Adw.MessageDialog(transient_for=self, heading="Delete download?", body=f"Remove ‘{download.name}’ from TorBox?")
            dialog.add_response("cancel", "Cancel"); dialog.add_response("delete", "Delete")
            dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
            def response(d, selected):
                if selected == "delete": self._perform_control(download, operation)
                d.close()
            dialog.connect("response", response); dialog.present(); return
        self._perform_control(download, operation)
    def _perform_control(self, download, operation):
        key = (download.kind.value, download.id)
        if key in self._busy: return
        self._busy.add(key); self._redraw_details(download)          # buttons grey out: no double-clicks
        def success(_r):
            self.set_banner(None); self.toast(f"{OP_DONE.get(operation, 'Done')} ‘{download.name}’"); self._request_refresh()
        def done():
            self._busy.discard(key); self._redraw_details(download)
        self._run_async(lambda: self.actions.control(download, operation), success, done)
    def _rename_download(self, download):
        if not self.actions or self._is_busy(download): return
        dialog = Adw.MessageDialog(transient_for=self, heading="Rename download", body="The new name is saved to your TorBox account.")
        entry = Gtk.Entry(text=download.name, activates_default=True, max_length=255, width_chars=40)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel"); dialog.add_response("rename", "Rename")
        dialog.set_response_appearance("rename", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("rename"); dialog.set_close_response("cancel")
        def validate(*_):
            text = entry.get_text().strip()
            dialog.set_response_enabled("rename", bool(text) and text != download.name)
        entry.connect("changed", validate); validate()
        def response(d, selected):
            if selected == "rename": self._perform_rename(download, entry.get_text().strip())
            d.close()
        dialog.connect("response", response); dialog.present(); entry.grab_focus()
    def _perform_rename(self, download, name):
        key = (download.kind.value, download.id)
        if key in self._busy: return
        self._busy.add(key); self._redraw_details(download)
        def success(_result):
            current = self.store.items.get(key)
            # A new object, not an in-place edit, so the row notices the change and redraws.
            if current is not None: self.store.items[key] = replace(current, name=name)
            self.set_banner(None); self.refresh(); self.toast(f"Renamed to ‘{name}’")
            self._request_refresh(bypass_cache=True)
        def done():
            self._busy.discard(key); self._redraw_details(download)
        self._run_async(lambda: self.actions.rename(download, name), success, done)
    def _edit_tags(self, download):
        if not self.actions or self._is_busy(download): return
        dialog = Adw.MessageDialog(transient_for=self, heading="Edit tags", body="Separate tags with commas. Leave blank to remove all tags.")
        entry = Gtk.Entry(text=", ".join(download.tags), activates_default=True, max_length=2048, width_chars=42)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel"); dialog.add_response("save", "Save tags")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        def response(d, selected):
            if selected == "save":
                tags = list(dict.fromkeys(t.strip() for t in entry.get_text().split(",") if t.strip()))
                self._perform_tags(download, tags)
            d.close()
        dialog.connect("response", response); dialog.present(); entry.grab_focus()

    def _perform_tags(self, download, tags):
        key = (download.kind.value, download.id)
        if key in self._busy: return
        self._busy.add(key); self._redraw_details(download)
        def success(_result):
            current = self.store.items.get(key)
            if current is not None: self.store.items[key] = replace(current, tags=list(tags))
            self.refresh(); self.toast("Tags updated"); self._request_refresh(bypass_cache=True)
        def done():
            self._busy.discard(key); self._redraw_details(download)
        self._run_async(lambda: self.actions.set_tags(download, tags), success, done)

    def _airlock_download(self, download, airlocked):
        if not self.actions or self._is_busy(download): return
        currently_airlocked = download.status_group == StatusGroup.AIRLOCKED
        if bool(airlocked) == currently_airlocked: return
        if airlocked:
            heading = "Add to Airlock?"
            body = ("Airlock keeps this item in permanent storage instead of normal inactivity retention. "
                    "It uses your plan's Airlock allowance; TorBox may reject the request if your plan or space limit does not allow it.")
            response_id, response_label = "airlock", "Add to Airlock"
        else:
            heading = "Remove from Airlock?"
            body = ("This item will return to normal retention and may expire after 30 days without activity. "
                    "The retention period may already be partly elapsed.")
            response_id, response_label = "remove", "Remove from Airlock"
        dialog = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
        dialog.add_response("cancel", "Cancel"); dialog.add_response(response_id, response_label)
        dialog.set_response_appearance(response_id, Adw.ResponseAppearance.SUGGESTED)
        def response(d, selected):
            if selected == response_id:
                key = (download.kind.value, download.id)
                previous_state = download.state
                previous_status_group = download.status_group
                self._busy.add(key)

                # Update the local model immediately so the sidebar count changes
                # without waiting for the next TorBox list response.
                if airlocked:
                    download.state = "airlocked"
                    download.status_group = StatusGroup.AIRLOCKED
                else:
                    download.state = "cached" if previous_state == "airlocked" else previous_state
                    download.status_group = StatusGroup.READY
                row = self._rows.get(key)
                if row is not None: row.update(row.download, force=True)
                self.refresh()
                self._redraw_details(download)

                def success(_result):
                    self.set_banner(None)
                    self.toast(("Added to" if airlocked else "Removed from") + f" Airlock: {download.name}")
                    self._request_refresh(bypass_cache=True)

                def failure(_error):
                    # Restore the exact pre-mutation state if TorBox rejects or
                    # cannot complete the request.
                    download.state = previous_state
                    download.status_group = previous_status_group
                    row = self._rows.get(key)
                    if row is not None: row.update(row.download, force=True)
                    self.refresh()

                def done():
                    self._busy.discard(key); self._redraw_details(download)
                self._run_async(
                    lambda: self.actions.set_airlocked(download, bool(airlocked)),
                    success, done, failure,
                )
            d.close()
        dialog.connect("response", response); dialog.present()
    def _file_action(self, download, file, action):
        if not self.client: return
        if action == "download":
            self._choose_folder(lambda folder: self._enqueue_download(download, file.id, file.name, file.size, folder, False)); return
        def success(url):
            if action == "copy": self._copy_link(url)
            elif action == "open":
                try: open_uri(url)
                except Exception: self.set_banner("Could not open the download link.")
            elif action == "play":
                command = self.settings.player_command if self.settings else "mpv"
                try:
                    process = launch_player(command, file.short_name or file.name, url)
                    watch_player(process, lambda code: GLib.idle_add(self.toast,
                        f"The player closed right away (exit code {code}). The link may have expired or the file can’t be played — try again."))
                    self.toast("Starting player…")
                except PlayerUnavailableError:
                    hint = (" This app is running in a sandbox that can’t see players installed on your system."
                            if Path("/.flatpak-info").exists() else "")
                    self.set_banner(f"Player ‘{command}’ was not found. Install it or choose a player in Preferences.{hint}")
                except (OSError, ValueError): self.set_banner("Could not start the configured video player. Check Preferences.")
        def fetch(allow=None): return lambda: self.actions.download_link(download, file_id=file.id, allow_key_in_url=allow)
        def failed(error):
            if not getattr(error, "key_in_link", False): return False
            self._ask_key_link(action, file.short_name or file.name,
                               once=lambda: self._run_async(fetch(True), success),
                               always=lambda: (self._allow_key_links(True), self._run_async(fetch(True), success)))
            return True
        self._run_async(fetch(), success, failure=failed)
    def _allow_key_links(self, value: bool) -> None:
        if self.settings is None: return
        self.settings.allow_key_links = value
        try: self.settings.save()
        except OSError: self.toast("Could not save the setting.")
        if self.client: self.client.allow_key_links = value
    def _ask_key_link(self, action: str, name: str, once, always) -> None:
        what = {"play": "It will be passed to your video player.", "copy": "It will be put on your clipboard.",
                "open": "It will be opened in your browser."}.get(action, "")
        dialog = Adw.MessageDialog(transient_for=self, heading="This link contains your API key",
            body=f"TorBox’s link for ‘{name}’ includes your account’s API key. {what}\n\nThat is how some TorBox links work, "
                 "but anyone who sees this link can use your TorBox account, so don’t share it.")
        dialog.add_response("cancel", "Cancel"); dialog.add_response("once", "Allow this time"); dialog.add_response("always", "Always allow")
        dialog.set_response_appearance("once", Adw.ResponseAppearance.SUGGESTED); dialog.set_default_response("once"); dialog.set_close_response("cancel")
        def response(d, selected):
            d.close()
            if selected == "once": once()
            elif selected == "always": always()
        dialog.connect("response", response); dialog.present()
    def _copy_link(self, url: str) -> None:
        """Copy a download link. The clipboard can silently refuse (Wayland focus rules, sandboxing,
        no clipboard manager), so the toast offers "Show link" to see and copy it by hand."""
        copied = copy_text(self, url)
        toast = Adw.Toast.new("Download link copied to the clipboard." if copied else "Couldn’t access the clipboard.")
        try: toast.set_use_markup(False)
        except AttributeError: pass
        toast.set_button_label("Show link"); toast.set_timeout(8)
        toast.connect("button-clicked", lambda *_: self._show_link_dialog(url))
        self.toasts.add_toast(toast)
    def _show_link_dialog(self, url: str) -> None:
        dialog = Adw.MessageDialog(transient_for=self, heading="Download link",
                                   body="This link is temporary and tied to your account. Don’t share it.")
        label = Gtk.Label(label=url, wrap=True, wrap_mode=Pango.WrapMode.CHAR, selectable=True, xalign=0, max_width_chars=60)
        label.add_css_class("monospace")
        scroll = Gtk.ScrolledWindow(min_content_height=90, max_content_height=180, propagate_natural_height=True)
        scroll.set_child(label); dialog.set_extra_child(scroll)
        dialog.add_response("close", "Close"); dialog.add_response("copy", "Copy")
        dialog.set_response_appearance("copy", Adw.ResponseAppearance.SUGGESTED)
        def response(d, selected):
            if selected == "copy": copy_text(self, url)
            d.close()
        dialog.connect("response", response); dialog.present()
    def _zip_action(self, download):
        self._choose_folder(lambda folder: self._enqueue_download(download, None, download.name + ".zip", 0, folder, True))
    def _enqueue_download(self, download, file_id, name, size, folder, zip_link):
        if not self.transfer_manager: self.set_banner("Download service is not available."); return
        try: self.transfer_manager.enqueue(download.kind, download.id, file_id, name, folder, size, zip_link)
        except Exception as exc: self.set_banner(str(exc)[:240]); return
        self.toast("Download started — see Transfers.")
    def _choose_folder(self, callback):
        path = self.settings.download_folder if self.settings else ""
        if path and Path(path).expanduser().is_dir(): callback(path); return
        chooser = Gtk.FileChooserNative.new("Choose download folder", self, Gtk.FileChooserAction.SELECT_FOLDER, "Choose", "Cancel")
        def response(dialog, result):
            selected = dialog.get_file()
            dialog.destroy(); self._chooser = None
            if result == Gtk.ResponseType.ACCEPT and selected and selected.get_path():
                folder = selected.get_path()
                if self.settings is not None and not self.settings.download_folder:      # remember the first choice
                    self.settings.download_folder = folder
                    try: self.settings.save()
                    except OSError: pass
                callback(folder)
        chooser.connect("response", response)
        self._chooser = chooser            # keep a reference: otherwise the dialog can vanish immediately
        chooser.show()

    # ---- adding downloads -----------------------------------------------------------------
    def show_add_dialog(self, text: str = "", files=()):
        if not self.actions: self.toast("Connect to TorBox first."); return
        AddDialog(self, self.actions, self._on_added, self._handle_auth, text, files).present()
    def _handle_auth(self) -> None:
        if self.on_auth_error: self.on_auth_error()
    def _on_added(self, outcomes) -> None:
        ok = [o for o in outcomes if o.ok]
        if ok: self.toast(ok[0].message if len(ok) == 1 else f"Added {len(ok)} items."); self._request_refresh()
    def quick_add(self, entries: list[str]) -> None:
        """Add magnets/links/files handed over by the desktop (browser magnet click, file open, drag-and-drop)."""
        if not self.actions: self.toast("Connect to TorBox first."); return
        items, problems = [], []
        for entry in (e.strip() for e in entries):
            if not entry: continue
            try:
                path = Path(entry).expanduser()
                items.append(classify_line(str(path.resolve()) if path.is_file() else entry))
            except (ValueError, OSError) as exc: problems.append(f"{entry[:40]}: {exc}")
        if problems: self.set_banner(problems[0] + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
        if not items: return
        def success(outcomes):
            self._on_added(outcomes)
            bad = [o for o in outcomes if not o.ok]
            if bad: self.set_banner(f"{bad[0].label}: {bad[0].message}"[:240] + (f" (+{len(bad) - 1} more failed)" if len(bad) > 1 else ""))
        self._run_async(lambda: self.actions.add_items(items), success)
    def _install_drop_targets(self) -> None:
        try:
            files = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY); files.connect("drop", self._on_drop_files); self.add_controller(files)
            text = Gtk.DropTarget.new(str, Gdk.DragAction.COPY); text.connect("drop", self._on_drop_text); self.add_controller(text)
        except (TypeError, AttributeError): pass     # drag-and-drop is a convenience; never block startup
    def _on_drop_files(self, _target, value, _x, _y) -> bool:
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        if paths: self.quick_add(paths)
        return bool(paths)
    def _on_drop_text(self, _target, value, _x, _y) -> bool:
        if isinstance(value, str) and value.strip(): self.show_add_dialog(value.strip()); return True
        return False

    # ---- command palette ------------------------------------------------------------------
    def _toggle_sidebar(self) -> None:
        visible = not self.sidebar.get_visible()
        self.sidebar.set_visible(visible)
        if self.settings:
            self.settings.sidebar_visible = visible
            try: self.settings.save()
            except OSError: pass

    def _show_command_palette(self) -> None:
        """Keyboard-first launcher for the app's common destinations and actions."""
        dialog = Gtk.Dialog(title="Command palette", transient_for=self, modal=True)
        dialog.set_default_size(520, 480)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        area = dialog.get_content_area(); area.set_spacing(8)
        area.set_margin_top(12); area.set_margin_bottom(12); area.set_margin_start(12); area.set_margin_end(12)
        search = Gtk.SearchEntry(placeholder_text="Type a command…")
        area.append(search)
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        listing.add_css_class("boxed-list")
        scroll = Gtk.ScrolledWindow(vexpand=True); scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); scroll.set_child(listing)
        area.append(scroll)
        commands = [
            ("Go to Overview", "dashboard", lambda: self.show_page("dashboard")),
            ("Open Library", "library downloads", self.show_library),
            ("Open Transfers", "downloads queue speed", self.show_transfers),
            ("Open Account", "plan usage analytics", lambda: self.show_page("account")),
            ("Open Feeds", "rss automation", lambda: self.show_page("feeds")),
            ("Open WebDAV", "mount files", lambda: self.show_page("webdav")),
            ("Open Automations", "rules", lambda: self.show_page("automations")),
            ("Open Tools and Integrations", "sonarr radarr plex jellyfin", lambda: self.show_page("tools")),
            ("Add downloads…", "magnet torrent nzb url", self.show_add_dialog),
            ("Refresh library", "sync reload", self._request_library_refresh),
            ("Switch library view", "grid list", lambda: self._set_library_view("list" if self.library_view == "grid" else "grid")),
            ("Toggle sidebar", "hide show navigation", self._toggle_sidebar),
            ("Preferences…", "settings appearance theme", self.show_preferences),
        ]
        rows = []
        def rebuild(*_):
            for row in rows:
                listing.remove(row)
            rows.clear()
            query = search.get_text().casefold().strip()
            for label, keywords, action in commands:
                if query and query not in (label + " " + keywords).casefold(): continue
                row = Gtk.ListBoxRow(activatable=True)
                button = Gtk.Button(label=label, has_frame=False, halign=Gtk.Align.FILL)
                button.connect("clicked", lambda _b, cb=action: (dialog.destroy(), cb()))
                row.set_child(button); listing.append(row); rows.append(row)
        search.connect("search-changed", rebuild)
        rebuild(); search.grab_focus()
        dialog.connect("response", lambda d, _r: d.destroy())
        dialog.present()

    # ---- preferences ----------------------------------------------------------------------
    def _apply_appearance(self):
        if not self.settings:
            return
        manager = Adw.StyleManager.get_default()
        schemes = {
            "dark": Adw.ColorScheme.FORCE_DARK,
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "system": Adw.ColorScheme.DEFAULT,
        }
        manager.set_color_scheme(schemes.get(self.settings.theme, Adw.ColorScheme.FORCE_DARK))

        # In System mode, rebuild our overrides whenever the desktop preference
        # changes.  Keep one handler for the lifetime of this window.
        if self._appearance_theme_handler is None:
            self._appearance_theme_handler = manager.connect(
                "notify::dark", lambda *_args: self._apply_appearance()
            )

        dark = manager.get_dark()
        dark_accents = {
            "green": "#10b981", "blue": "#60a5fa", "purple": "#a78bfa",
            "orange": "#f0a43a", "rose": "#fb7185",
        }
        accent = dark_accents["green"]
        accent_hover = accent
        if dark:
            accent = dark_accents.get(self.settings.accent, dark_accents["green"])
            accent_hover = accent
            css = ""
        else:
            accent, accent_hover = LIGHT_ACCENTS.get(self.settings.accent, LIGHT_ACCENTS["green"])
            stylesheet = Path(__file__).resolve().parent.parent / "data" / "style.css"
            try:
                base_css = stylesheet.read_text(encoding="utf-8")
            except OSError as exc:
                print(f"warning: could not load light theme stylesheet: {exc}")
                base_css = ""
            css = light_css(base_css, accent, accent_hover)

        css += (
            f"\n.tbm-sidebar .nav-item.active {{ background: alpha({accent}, 0.16); color: {accent}; }}"
            f"\n.download-progress progress {{ background: {accent}; }}"
            f"\n.visual-stat-value, .visual-stat-icon, .header-transfer-monitor {{ color: {accent}; }}"
            f"\n.account-accent, .account-big, button.account-copy, .account-graphic, .status-icon.ready {{ color: {accent}; }}"
            f"\n.onboarding button.suggested-action {{ background: {accent}; color: @accent_ink; }}"
            f"\n.onboarding button.link, .onboarding button.link label {{ color: {accent}; }}"
            f"\n.avatar {{ background: alpha({accent}, 0.16); color: {accent}; }}"
        )
        if self._visual_css is None:
            self._visual_css = Gtk.CssProvider()
        self._visual_css.load_from_data(css.encode())
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, self._visual_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2
            )

    def show_preferences(self):
        settings = self.settings or Settings()
        dialog = Gtk.Dialog(title="Preferences", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL); dialog.add_button("Save", Gtk.ResponseType.ACCEPT)
        box = dialog.get_content_area(); box.set_spacing(10); box.set_margin_top(16); box.set_margin_bottom(16); box.set_margin_start(16); box.set_margin_end(16)
        folder = Gtk.Entry(text=settings.download_folder, placeholder_text="Download folder path")
        player = Gtk.Entry(text=settings.player_command, placeholder_text="mpv")
        active = Gtk.SpinButton.new_with_range(15, 3600, 5); active.set_value(settings.active_interval)
        idle = Gtk.SpinButton.new_with_range(60, 7200, 30); idle.set_value(settings.idle_interval)
        workers = Gtk.SpinButton.new_with_range(1, 6, 1); workers.set_value(settings.concurrent_transfers)
        notify = Gtk.Switch(active=settings.notifications, halign=Gtk.Align.START)
        key_links = Gtk.Switch(active=settings.allow_key_links, halign=Gtk.Align.START)
        theme = Gtk.DropDown.new_from_strings(["Dark", "Light", "System"]); theme.set_selected({"dark":0,"light":1,"system":2}.get(settings.theme,0))
        accent = Gtk.DropDown.new_from_strings(["Green", "Blue", "Purple", "Orange", "Rose"]); accent.set_selected({"green":0,"blue":1,"purple":2,"orange":3,"rose":4}.get(settings.accent,0))
        key_links.set_tooltip_text("Some TorBox download links contain your API key. Anyone who sees such a link can use your account.")
        webhook_config = self.webhook_store.load()
        webhook_enabled = Gtk.Switch(active=webhook_config.enabled, halign=Gtk.Align.START)
        webhook_url = Gtk.Entry(text=webhook_config.url, placeholder_text="https://hooks.example.org/torbox-manager")
        webhook_note = Gtk.Label(label="When enabled, completion, failure, and stalled events send the download name, ID, type, and state to this HTTPS endpoint. Stored privately on this device.", wrap=True, xalign=0)
        webhook_note.add_css_class("download-meta")
        def section(title):
            heading = Gtk.Label(label=title, xalign=0); heading.add_css_class("section-label"); box.append(heading)
        section("Downloads")
        for title, widget in (("Download folder", folder), ("External video player (one executable, no arguments)", player), ("Concurrent transfers", workers)):
            box.append(Gtk.Label(label=title, xalign=0)); box.append(widget)
        section("Network and refresh")
        for title, widget in (("Active refresh interval (seconds)", active), ("Idle refresh interval (seconds)", idle)):
            box.append(Gtk.Label(label=title, xalign=0)); box.append(widget)
        section("Appearance")
        for title, widget in (("Theme", theme), ("Accent colour", accent)):
            box.append(Gtk.Label(label=title, xalign=0)); box.append(widget)
        section("Notifications and privacy")
        for title, widget in (("Desktop notifications", notify), ("Allow download links that contain my API key (play, copy, open, download)", key_links)):
            box.append(Gtk.Label(label=title, xalign=0)); box.append(widget)
        section("Integrations")
        for title, widget in (("Send lifecycle webhooks (off by default)", webhook_enabled), ("Webhook HTTPS URL", webhook_url)):
            box.append(Gtk.Label(label=title, xalign=0)); box.append(widget)
        shortcut = Gtk.Label(label="Shortcuts: Ctrl+K command palette · Ctrl+N add · Ctrl+B sidebar · Ctrl+, preferences · Ctrl+A select all · F2 rename · Delete remove · Esc exit selection", xalign=0, wrap=True)
        shortcut.add_css_class("download-meta"); box.append(shortcut)
        box.append(webhook_note)
        error = Gtk.Label(xalign=0, wrap=True); error.add_css_class("onboarding-status"); error.add_css_class("bad"); box.append(error)
        dialog.connect("response", lambda d, response: self._save_preferences(d, response, folder, player, active, idle, workers, notify, webhook_enabled, webhook_url, error, key_links, theme, accent))
        dialog.present()
    def _save_preferences(self, dialog, response, folder, player, active, idle, workers, notify, webhook_enabled, webhook_url, error, key_links=None, theme=None, accent=None):
        if response != Gtk.ResponseType.ACCEPT: dialog.destroy(); return
        folder_path = folder.get_text().strip()
        if folder_path and not Path(folder_path).expanduser().is_dir():
            error.set_text("Download folder must be an existing directory."); return     # dialog stays open: nothing is lost
        try: command = parse_player_command(player.get_text())
        except ValueError as exc: error.set_text(str(exc)); return
        try:
            self.webhook_store.save(WebhookConfig(webhook_enabled.get_active(), webhook_url.get_text().strip()))
        except (ValueError, OSError) as exc:
            error.set_text(f"Webhook settings were not saved: {exc}"); return
        new = Settings(int(active.get_value()), int(idle.get_value()), folder_path, int(workers.get_value()), command, notify.get_active())
        new.allow_key_links = key_links.get_active() if key_links is not None else (self.settings.allow_key_links if self.settings else False)
        new.library_view = self.library_view
        new.last_page = self._last_page
        new.sidebar_visible = self.sidebar.get_visible() if hasattr(self, "sidebar") else True
        new.theme = ("dark", "light", "system")[theme.get_selected()] if theme is not None else "dark"
        new.accent = ("green", "blue", "purple", "orange", "rose")[accent.get_selected()] if accent is not None else "green"
        if self.settings is None: self.settings = new; poll_changed = True
        else:
            new.automation_auto_resume = self.settings.automation_auto_resume
            new.automation_auto_download_ready = self.settings.automation_auto_download_ready
            new.automation_downloaded = list(self.settings.automation_downloaded)
            poll_changed = (self.settings.active_interval, self.settings.idle_interval) != (new.active_interval, new.idle_interval)
            self.settings.apply(new)       # in place: the application shares this very object
        try: self.settings.save()
        except OSError: error.set_text("Could not write the settings file."); return
        if self.transfer_manager: self.transfer_manager.configure_concurrency(self.settings.concurrent_transfers)
        if hasattr(self, "automations_page"): self.automations_page.update_settings(self.settings)
        self._apply_appearance()
        if self.on_settings_saved: self.on_settings_saved(self.settings, poll_changed)
        dialog.destroy(); self.toast("Preferences saved.")

    # ---- layout ---------------------------------------------------------------------------
    def _build_shell(self):
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.sidebar = Sidebar(on_filter=self._set_filter, on_navigate=self._navigate); split.append(self.sidebar)
        self.sidebar.set_visible(getattr(self.settings, "sidebar_visible", True) if self.settings else True)
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        main.append(self._header())
        self.banner = Adw.Banner(title="", revealed=False)
        try: self.banner.set_use_markup(False)    # error text and file names may contain & or <
        except AttributeError: pass
        main.append(self.banner)
        self.content = Gtk.Stack(hexpand=True, vexpand=True)
        self.dashboard_page = DashboardPage(on_open_library=self.show_library)
        dashboard_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        dashboard_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); dashboard_scroll.set_child(self.dashboard_page)
        self.content.add_named(dashboard_scroll, "dashboard")
        self.content.add_named(self._library_page(), "library")
        self.transfers_page = TransfersPage(on_report=self.toast); self.content.add_named(self.transfers_page, "transfers")
        self.account_page = AccountPage(on_refresh=self._request_refresh); self.content.add_named(self.account_page, "account")
        self.account_page.set_diagnose_callback(self._diagnose_account)
        self.webdav_page = WebDAVPage(lambda: self._token_provider(), report=self.toast); self.content.add_named(self.webdav_page, "webdav")
        self.feeds_page = FeedsPage(on_report=self.toast); self.content.add_named(self.feeds_page, "feeds")
        self.automations_page = AutomationsPage(self.settings or Settings(), on_changed=lambda _settings: None, on_report=self.toast)
        self.content.add_named(self.automations_page, "automations")
        self.tools_page = ToolsPage(on_check=self._check_connection, on_report=self.toast, on_copy=self._copy_diagnostics,
                                    integration_store=self.integration_store,
                                    on_integration_test=self._integration_test,
                                    on_integration_action=self._integration_action,
                                    on_magnet_to_torrent=self._convert_magnet_to_torrent,
                                    on_torrent_to_magnet=self._convert_torrent_to_magnet,
                                    on_usenet_details=self._view_usenet_details,
                                    on_load_torbox_settings=self._load_torbox_settings,
                                    on_save_torbox_settings=self._save_torbox_settings)
        self.content.add_named(self.tools_page, "tools")
        main.append(self.content); split.append(main)
        self.toasts = Adw.ToastOverlay(); self.toasts.set_child(split)
        return self.toasts
    @staticmethod
    def _format_rate(value):
        units = ("B/s", "KB/s", "MB/s", "GB/s"); value = max(0.0, float(value or 0))
        for unit in units:
            if value < 1024 or unit == units[-1]: return f"{value:.1f} {unit}"
            value /= 1024

    def _header(self):
        hb = Gtk.HeaderBar(); hb.add_css_class("tbm-header"); hb.set_show_title_buttons(True)
        left = Gtk.Box(spacing=6); left.append(Gtk.Image.new_from_icon_name("folder-download-symbolic"))
        title = Gtk.Label(label="TorBox Manager"); title.add_css_class("title"); left.append(title)
        ver = Gtk.Label(label=__version__); ver.add_css_class("count"); left.append(ver); hb.pack_start(left)
        self.add_button = Gtk.Button(child=_icon_label("list-add-symbolic", "Add downloads"), tooltip_text="Add downloads (Ctrl+N)", action_name="app.add"); self.add_button.set_sensitive(False)
        hb.pack_start(self.add_button)
        self.search_entry = Gtk.SearchEntry(placeholder_text="Search downloads", width_chars=32, hexpand=True)
        self.search_entry.connect("search-changed", self._on_search); hb.set_title_widget(self.search_entry)
        hb.pack_end(Gtk.Button(child=_icon_label("system-users-symbolic", "API key"), has_frame=False, tooltip_text="Change TorBox API key", action_name="app.switch-key"))
        self.header_transfer_monitor = Gtk.Label(label="↓ 0 B/s   ↑ 0 B/s", xalign=1); self.header_transfer_monitor.add_css_class("header-transfer-monitor"); hb.pack_end(self.header_transfer_monitor)
        hb.pack_end(Gtk.Button(child=_icon_label("folder-download-symbolic", "Transfers"), has_frame=False, tooltip_text="Transfers", action_name="app.transfers"))
        hb.pack_end(Gtk.Button(child=_icon_label("preferences-system-symbolic", "Preferences"), has_frame=False, tooltip_text="Preferences", action_name="app.preferences"))
        return hb
    def _library_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True)
        page.set_margin_top(18); page.set_margin_bottom(12); page.set_margin_start(20); page.set_margin_end(20)
        heading = Gtk.Box(spacing=10)
        title = Gtk.Label(label="Library", xalign=0); title.add_css_class("library-title"); heading.append(title)
        self.results_label = Gtk.Label(label="0 downloads", xalign=0); self.results_label.add_css_class("count"); heading.append(self.results_label)
        heading.append(Gtk.Box(hexpand=True))
        self.updated_label = Gtk.Label(label="Waiting for TorBox…"); self.updated_label.add_css_class("count"); heading.append(self.updated_label)
        self.sort_menu = Gtk.MenuButton(tooltip_text="Sort downloads")
        self.sort_menu.set_child(_icon_label("view-sort-descending-symbolic", "Sort"))
        self.sort_title = Gtk.Label(label=f"Sort · {self.sort_by}", xalign=1); self.sort_title.add_css_class("count")
        sort_popover = Gtk.Popover()
        sort_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sort_box.set_margin_top(8); sort_box.set_margin_bottom(8); sort_box.set_margin_start(8); sort_box.set_margin_end(8)
        sort_heading = Gtk.Label(label="Sort your library", xalign=0); sort_heading.add_css_class("section-label"); sort_box.append(sort_heading)
        sort_group = None
        self.sort_checks = {}
        for sort_name in SORTS:
            choice = Gtk.CheckButton(label=sort_name)
            if sort_group is None: sort_group = choice
            else: choice.set_group(sort_group)
            choice.set_active(sort_name == self.sort_by)
            choice.connect("toggled", self._on_sort_choice, sort_name)
            self.sort_checks[sort_name] = choice
            sort_box.append(choice)
        direction = Gtk.ToggleButton(label="Descending", active=True)
        direction.connect("toggled", self._toggle_sort_direction); sort_box.append(direction)
        sort_popover.set_child(sort_box); self.sort_menu.set_popover(sort_popover)
        heading.append(self.sort_menu)

        self.filter_menu = Gtk.MenuButton(tooltip_text="Filter downloads")
        self.filter_menu.set_child(_icon_label("view-filter-symbolic", "Filter"))
        filter_popover = Gtk.Popover()
        filter_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        filter_box.set_margin_top(8); filter_box.set_margin_bottom(8); filter_box.set_margin_start(10); filter_box.set_margin_end(10)
        filter_heading = Gtk.Label(label="Filter your library", xalign=0); filter_heading.add_css_class("section-label"); filter_box.append(filter_heading)
        self.filter_checks = {}
        filter_groups = (("Types", (("torrent", "Torrents"), ("web", "Web downloads"), ("usenet", "Usenet downloads"))),
                         ("Statuses", (("active", "Active"), ("inactive", "Inactive"), ("queued", "Queued"),
                                        ("downloading", "Downloading"), ("seeding", "Uploading / seeding"),
                                        ("processing", "Processing"), ("ready", "Download ready"),
                                        ("cached", "Cached"), ("uncached", "Uncached"), ("airlocked", "Airlocked"))))
        for group_title, options in filter_groups:
            label = Gtk.Label(label=group_title, xalign=0); label.add_css_class("count"); filter_box.append(label)
            for filter_key, text in options:
                check = Gtk.CheckButton(label=text)
                check.connect("toggled", self._on_dashboard_filter)
                self.filter_checks[filter_key] = check; filter_box.append(check)
        clear_filters = Gtk.Button(label="Clear filters")
        clear_filters.connect("clicked", self._clear_filters); filter_box.append(clear_filters)
        filter_popover.set_child(filter_box); self.filter_menu.set_popover(filter_popover)
        heading.append(self.filter_menu)
        self.view_toggle = Gtk.Button(label="List view" if self.library_view == "grid" else "Grid view", tooltip_text="Switch between compact list and visual grid")
        self.view_toggle.connect("clicked", lambda *_: self._set_library_view("grid" if self.library_view == "list" else "list")); heading.append(self.view_toggle)
        self.refresh_button = Gtk.Button(child=_icon_label("view-refresh-symbolic", "Refresh"), tooltip_text="Refresh library now")
        self.refresh_button.connect("clicked", self._request_library_refresh); heading.append(self.refresh_button)
        page.append(heading)
        bulk = Gtk.Box(spacing=6)
        self.select_button = Gtk.ToggleButton(label="Select")
        self.select_button.set_tooltip_text("Select multiple downloads for bulk actions")
        self.select_button.connect("toggled", self._toggle_selection_mode); bulk.append(self.select_button)
        self.select_all_button = Gtk.Button(label="Select all", sensitive=False)
        self.select_all_button.set_tooltip_text("Select every download shown by the current search and filters")
        self.select_all_button.connect("clicked", self._toggle_select_all); bulk.append(self.select_all_button)
        self.bulk_count = Gtk.Label(label="0 selected", xalign=0); self.bulk_count.add_css_class("count"); bulk.append(self.bulk_count)
        bulk.append(Gtk.Box(hexpand=True))
        self._bulk_buttons = {}
        for operation in ("pause", "resume", "delete", "download", "airlock", "copy"):
            button = Gtk.Button(label=operation.title())
            if operation == "delete": button.add_css_class("destructive-action")
            button.connect("clicked", lambda _b, op=operation: self._bulk_control(op))
            button.set_visible(False); self._bulk_buttons[operation] = button; bulk.append(button)
        page.append(bulk)
        self.library_stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.download_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, show_separators=True, hexpand=True)
        self.download_list.add_css_class("download-list"); self.download_list.connect("row-selected", self._on_row_selected)
        self.download_list.connect("row-activated", self._on_row_activated)
        self.download_list.set_sort_func(self._sort_rows)
        list_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True); list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); list_scroll.set_propagate_natural_width(False); list_scroll.set_child(self.download_list)
        self.library_stack.add_named(list_scroll, "list")
        self.grid_box = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1, max_children_per_line=3, row_spacing=12, column_spacing=12, homogeneous=True, hexpand=True)
        self.grid_box.set_valign(Gtk.Align.START)
        self.grid_box.connect("notify::width", self._on_library_grid_width)
        grid_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True); grid_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); grid_scroll.set_child(self.grid_box)
        self.library_stack.add_named(grid_scroll, "grid")
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        empty.add_css_class("content-empty")
        icon = Gtk.Image.new_from_icon_name("folder-download-symbolic"); icon.set_pixel_size(42); empty.append(icon)
        self.empty_title = Gtk.Label(label="No downloads yet"); self.empty_title.add_css_class("title"); empty.append(self.empty_title)
        self.empty_subtitle = Gtk.Label(label="Your TorBox downloads will appear here.", wrap=True, justify=Gtk.Justification.CENTER); self.empty_subtitle.add_css_class("count"); empty.append(self.empty_subtitle)
        self.empty_spinner = Gtk.Spinner(); self.empty_spinner.set_visible(False); empty.append(self.empty_spinner)
        clear = Gtk.Button(label="Clear search and filters"); clear.connect("clicked", self._clear_filters); empty.append(clear)
        self.empty_clear = clear
        self.library_stack.add_named(empty, "empty")
        self.library_stack.set_visible_child_name("empty")
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, hexpand=True, vexpand=True)
        paned.set_start_child(self.library_stack)
        self.detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.detail_box.set_margin_start(16); self.detail_box.set_margin_end(8); self.detail_box.set_margin_top(12); self.detail_box.set_margin_bottom(12)
        detail_scroll = Gtk.ScrolledWindow(min_content_width=0, max_content_width=380, hexpand=True, vexpand=True)
        detail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); detail_scroll.set_child(self.detail_box)
        paned.set_end_child(detail_scroll); paned.set_position(650)
        paned.set_shrink_start_child(True); paned.set_shrink_end_child(True)
        paned.set_resize_start_child(True); paned.set_resize_end_child(True)
        self.library_paned = paned
        page.append(paned)
        self._show_details(None)
        return page
    def _clear_filters(self, *_):
        self.filter_key = "all"; self.dashboard_filters.clear(); self._sync_filter_checks()
        self.query = ""; self.sidebar.active_filter = "all"
        self.search_entry.set_text(""); self._refresh_library()

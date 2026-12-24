"""Dialog for adding magnet links, hashes, .torrent/.nzb files and web links."""
from __future__ import annotations
import threading
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from ..actions import ActionService, AddOptions, AddOutcome
from ..api import TorBoxError
from ..validation import AddItem, classify_line, extract_btih, parse_text

class AddDialog(Gtk.Dialog):
    def __init__(self, parent, service: ActionService, on_added, on_auth_error=None, initial_text: str = "", initial_files=()):
        super().__init__(title="Add downloads", transient_for=parent, modal=True)
        self.set_default_size(560, -1)
        self.service, self._on_added, self._on_auth_error = service, on_added, on_auth_error
        self._files: list[str] = [str(f) for f in initial_files]
        self._alive, self._busy, self._timer, self._generation, self._chooser = True, False, 0, 0, None
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self._add_button = self.add_button("Add", Gtk.ResponseType.ACCEPT); self._add_button.add_css_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        box = self.get_content_area(); box.set_spacing(10)
        for side in ("top", "bottom", "start", "end"): getattr(box, f"set_margin_{side}")(16)
        hint = Gtk.Label(label="Paste magnet links, info hashes, NZB links or web links — one per line.", xalign=0, wrap=True); box.append(hint)
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, monospace=True)
        self.text.get_buffer().set_text(initial_text); self.text.get_buffer().connect("changed", self._on_text_changed)
        scroll = Gtk.ScrolledWindow(min_content_height=120, vexpand=True); scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(self.text); scroll.add_css_class("card"); box.append(scroll)
        files_row = Gtk.Box(spacing=8)
        choose = Gtk.Button(label="Choose .torrent / .nzb files…"); choose.connect("clicked", self._choose_files); files_row.append(choose)
        self._files_label = Gtk.Label(xalign=0, hexpand=True, ellipsize=3); self._files_label.add_css_class("count"); files_row.append(self._files_label)
        box.append(files_row)
        self.only_cached = Gtk.CheckButton(label="Only add if already cached (never start a slow download)")
        self.as_queued = Gtk.CheckButton(label="Add to the queue instead of starting immediately")
        box.append(self.only_cached); box.append(self.as_queued)
        name_row = Gtk.Box(spacing=8)
        name_row.append(Gtk.Label(label="Custom name", xalign=0))
        self.name_entry = Gtk.Entry(placeholder_text="Leave blank to use the TorBox name", hexpand=True)
        name_row.append(self.name_entry); box.append(name_row)
        seed_row = Gtk.Box(spacing=8)
        seed_row.append(Gtk.Label(label="Torrent seeding", xalign=0))
        self.seed_choice = Gtk.DropDown.new_from_strings(["Use TorBox default", "Auto", "Always seed", "Do not seed"])
        self.seed_choice.set_selected(0); seed_row.append(self.seed_choice); box.append(seed_row)
        password_row = Gtk.Box(spacing=8)
        password_row.append(Gtk.Label(label="Archive / link password", xalign=0))
        self.password_entry = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Optional; used for NZB and web links", hexpand=True)
        password_row.append(self.password_entry); box.append(password_row)
        self._cache_hint = Gtk.Label(xalign=0, wrap=True); self._cache_hint.add_css_class("count"); box.append(self._cache_hint)
        self._results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3); box.append(self._results)
        self._refresh_files_label()
        self.connect("response", self._on_response); self.connect("destroy", self._on_destroy)
        if initial_text: self._on_text_changed()
    # ---- plumbing -------------------------------------------------------------------
    def _on_destroy(self, *_):
        self._alive = False
        if self._timer: GLib.source_remove(self._timer); self._timer = 0
    def _on_response(self, _dialog, response):
        if response == Gtk.ResponseType.ACCEPT:
            if not self._busy: self._submit()
        else: self.destroy()
    def _text(self) -> str:
        buf = self.text.get_buffer(); return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
    def _refresh_files_label(self) -> None:
        names = [Path(f).name for f in self._files]
        self._files_label.set_text(", ".join(names) if names else "No files chosen")
        self._files_label.set_tooltip_text("\n".join(names) or None)
    def _choose_files(self, *_):
        chooser = Gtk.FileChooserNative.new("Choose files", self, Gtk.FileChooserAction.OPEN, "Add", "Cancel")
        chooser.set_select_multiple(True)
        flt = Gtk.FileFilter(); flt.set_name(".torrent and .nzb files")
        try: flt.add_suffix("torrent"); flt.add_suffix("nzb")     # GTK >= 4.4, case-insensitive
        except AttributeError:
            for pattern in ("*.torrent", "*.TORRENT", "*.nzb", "*.NZB"): flt.add_pattern(pattern)
        chooser.add_filter(flt)
        def response(native, result):
            if result == Gtk.ResponseType.ACCEPT:
                model = native.get_files()
                for i in range(model.get_n_items()):
                    path = model.get_item(i).get_path()
                    if path and path not in self._files: self._files.append(path)
                self._refresh_files_label()
            native.destroy(); self._chooser = None
        chooser.connect("response", response)
        self._chooser = chooser        # keep a reference: the portal dialog vanishes if the object is collected
        chooser.show()
    # ---- cached hint ------------------------------------------------------------------
    def _on_text_changed(self, *_):
        if self._timer: GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(700, self._start_cache_check)
    def _start_cache_check(self) -> bool:
        self._timer = 0
        hashes = list(dict.fromkeys(h for h in (extract_btih(line.strip()) for line in self._text().splitlines()) if h))[:50]
        self._generation += 1; generation = self._generation
        if not hashes: self._cache_hint.set_text(""); return GLib.SOURCE_REMOVE
        def work():
            try: cached = self.service.client.check_cached(hashes)
            except Exception: cached = None
            GLib.idle_add(self._show_cache, generation, len(hashes), cached)
        threading.Thread(target=work, daemon=True, name="torbox-cachecheck").start()
        return GLib.SOURCE_REMOVE
    def _show_cache(self, generation, total, cached) -> bool:
        if not self._alive or generation != self._generation or cached is None: return False
        self._cache_hint.set_text(f"Cached on TorBox: {len(cached)} of {total} — cached items are ready instantly." if cached
                                  else "Not cached yet — TorBox will download these first.")
        return False
    # ---- submit -----------------------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy; self._add_button.set_sensitive(not busy); self._add_button.set_label("Adding…" if busy else "Add")
    def _show_message(self, message: str) -> None:
        self._clear_results(); self._append_result(False, message)
    def _clear_results(self) -> None:
        child = self._results.get_first_child()
        while child:
            nxt = child.get_next_sibling(); self._results.remove(child); child = nxt
    def _append_result(self, ok: bool, text: str) -> None:
        label = Gtk.Label(label=("✓ " if ok else "✗ ") + text, xalign=0, wrap=True, selectable=True)
        label.add_css_class("onboarding-status"); label.add_css_class("ok" if ok else "bad"); self._results.append(label)
    def _submit(self) -> None:
        items, errors = parse_text(self._text())
        failures = [AddOutcome(line[:70], False, message, line) for line, message in errors]
        for path in self._files:
            try: items.append(classify_line(path))
            except ValueError as exc: failures.append(AddOutcome(Path(path).name, False, str(exc), path))
        if not items and not failures: self._show_message("Paste a link or choose a file first."); return
        if not items: self._finish(failures); return
        seed = {1: 1, 2: 2, 3: 3}.get(self.seed_choice.get_selected())
        options = AddOptions(as_queued=self.as_queued.get_active(), only_if_cached=self.only_cached.get_active(),
                             name=self.name_entry.get_text().strip() or None, seed=seed,
                             password=self.password_entry.get_text() or None)
        self._set_busy(True); self._clear_results()
        def work():
            try: outcomes = failures + self.service.add_items(items, options)
            except TorBoxError as exc:
                if exc.auth_error: GLib.idle_add(self._auth_failed); return
                outcomes = failures + [AddOutcome("Request", False, str(exc)[:200])]
            except Exception as exc:
                outcomes = failures + [AddOutcome("Request", False, str(exc)[:200])]
            GLib.idle_add(self._finish, outcomes)
        threading.Thread(target=work, daemon=True, name="torbox-add").start()
    def _auth_failed(self) -> bool:
        if self._alive: self.destroy()
        if self._on_auth_error: self._on_auth_error()
        return False
    def _finish(self, outcomes: list[AddOutcome]) -> bool:
        if any(o.ok for o in outcomes): self._on_added(outcomes)
        if not self._alive: return False
        self._set_busy(False)
        if outcomes and all(o.ok for o in outcomes): self.destroy(); return False
        self._clear_results()
        for outcome in outcomes: self._append_result(outcome.ok, f"{outcome.label}: {outcome.message}")
        failed = {o.source for o in outcomes if not o.ok}          # leave only the failures for a retry
        self.text.get_buffer().set_text("\n".join(l for l in self._text().splitlines() if l.strip() in failed))
        self._files = [f for f in self._files if f in failed]; self._refresh_files_label()
        return False

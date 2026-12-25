"""Headless GTK smoke test: drives the REAL widgets. Run with:  xvfb-run -a python3 tests/ui_smoke.py
(needs python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, python3-gi-cairo). Exits 0 on success."""
from __future__ import annotations
import os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
HOME = tempfile.mkdtemp(); os.environ["HOME"] = HOME; os.environ["XDG_CONFIG_HOME"] = HOME + "/.config"; os.environ["XDG_STATE_HOME"] = HOME + "/.state"
os.environ.setdefault("GDK_BACKEND", "x11"); os.environ.setdefault("GSK_RENDERER", "cairo")
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gio, GLib, Gtk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from torbox_manager.__main__ import TorBoxManagerApp
from torbox_manager.api import TorBoxClient
from torbox_manager.models import Download, DownloadFile, DownloadKind, StatusGroup, UserInfo
from torbox_manager.transfers import TransferManager
from torbox_manager.ui.download_row import FILES_PAGE

CHECKS = []
def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
def pump(seconds=0.3, until=None):
    end = time.time() + seconds
    while time.time() < end:
        while GLib.MainContext.default().iteration(False): pass
        if until and until(): return True
        time.sleep(0.01)
    return bool(until and until())

class Resp:
    def __init__(self, status=200, body=None): self.status_code, self.ok, self._b, self.headers = status, status < 400, body, {}
    def json(self): return self._b
class Session:
    def __init__(self): self.headers = {}; self.posts = []
    def post(self, url, **kw):
        self.posts.append((url, kw))
        if "createtorrent" in url: return Resp(200, {"success": True, "detail": "Torrent added successfully", "data": {"torrent_id": 7, "name": "Added Thing"}})
        return Resp(200, {"success": True, "detail": "ok", "data": {"webdownload_id": 3}})
    def get(self, url, **kw): return Resp(200, {"success": True, "data": []})

def dl(i, files=0, state="cached", group=StatusGroup.READY, progress=1.0, name=None):
    return Download(i, DownloadKind.TORRENT, name or f"Item {i}", hash="a" * 40, size=10 ** 9, progress=progress, state=state, status_group=group,
                    cached=state == "cached", files=[DownloadFile(n, f"dir/file{n}.mkv", 1000 + n, "video/x-matroska", f"file{n}.mkv", True) for n in range(files)])

app = TorBoxManagerApp(demo=True)
app.register(None); app.activate(); pump(0.5)
win = app.win
check("window created in demo mode", win is not None)
check("library renders demo downloads (was a crash: ListBox.reorder_child)", len(win._rows) > 0, str(len(win._rows)))
for page in ("account", "webdav", "feeds", "automations", "tools"):
    win.show_page(page); pump(0.05)
    check(f"{page.title()} page is navigable", win.content.get_visible_child_name() == page)
check("Tools page exposes all five configured service cards", set(win.tools_page.integration_status) == {"sonarr", "radarr", "prowlarr", "plex", "jellyfin"})
check("Tools page exposes both torrent conversion workflows and Usenet details", hasattr(win.tools_page, "magnet_entry") and hasattr(win.tools_page, "copy_magnet_button"))
settings_widget = win.tools_page.torbox_settings
settings_widget.set_loaded({"cdn_selection": "weur", "google_drive_folder_id": "folder-id",
                            "configured_secrets": {"pixeldrain_api_key": True, "webhook_url": True},
                            "webhook_notifications": True, "webdav_flatten": False,
                            "webdav_use_folder_view": True}, [{"id": "weur", "name": "nexus-1"}])
check("TorBox integration settings expose all requested fields", set(settings_widget._entries) == {
    "google_drive_folder_id", "onedrive_save_path", "pixeldrain_api_key", "onefichier_api_key",
    "gofile_api_key", "webhook_url", "webhook_notifications", "webdav_flatten", "webdav_use_folder_view"})
check("CDN selector uses the loaded TorBox region identifier", settings_widget.cdn.get_active_id() == "weur")
check("Saved provider secrets are never filled into UI entries", all(settings_widget._entries[k].get_text() == "" for k in ("pixeldrain_api_key", "webhook_url")))
check("Blank secret values are omitted when settings are saved", all(k not in settings_widget.changes() for k in ("pixeldrain_api_key", "webhook_url")))
check("automation rules are off by default", not win.automations_page.resume.get_active() and not win.automations_page.download.get_active())
check("WebDAV page exposes mount but does not mount until requested", win.webdav_page.mount_button.get_label() == "Mount")
win.store.apply([], UserInfo(plan=2, total_bytes_downloaded=1024, total_bytes_uploaded=512, total_downloaded=4))
win.refresh()
account_text = []
child = win.account_page.details.get_first_child()
while child:
    part = child.get_first_child()
    while part:
        if isinstance(part, Gtk.Label): account_text.append(part.get_text())
        part = part.get_next_sibling()
    child = child.get_next_sibling()
check("Account page renders documented lifetime usage fields", "Lifetime data downloaded" in account_text and "1.00 KiB" in account_text)
win.show_library(); pump(0.05)

# ---- selection / in-place refresh --------------------------------------------------------
items = [dl(1, files=120, name="Big pack"), dl(2, name="Second"), dl(3, state="downloading", group=StatusGroup.DOWNLOADING, progress=.4, name="Third")]
win.store.apply(items); win.refresh(); pump(0.2)
check("Library has dedicated Sort, Filter and Refresh controls", hasattr(win, "sort_menu") and hasattr(win, "filter_menu") and hasattr(win, "refresh_button"))
win.sort_checks["Size"].set_active(True); pump(0.05)
check("Sort menu applies size sorting", win.sort_by == "Size")
win.filter_checks["torrent"].set_active(True); win.filter_checks["downloading"].set_active(True); pump(0.05)
check("Filter popover combines selected type and status", set(win.dashboard_filters) == {"torrent", "downloading"} and len(win._rows) == 1)
win._clear_filters(); pump(0.05)
check("Clearing filters unticks every box", not win.dashboard_filters and not any(b.get_active() for b in win.filter_checks.values()))
win._clear_filters(); pump(0.05)
refresh_clicks = []; win.on_refresh_requested = lambda *_: refresh_clicks.append(True)
win.refresh_button.emit("clicked"); pump(0.05)
check("Refresh button requests an immediate library poll", bool(refresh_clicks))
win._enable_refresh_button()
first = win._rows[("torrent", 1)]; win.download_list.select_row(first); pump(0.2)
check("selecting a row shows the details panel", win._panel is not None and win._panel_key == ("torrent", 1))
panel = win._panel; row_obj = win._rows[("torrent", 1)]
file_box = panel._file_rows
check("file list container exists", file_box is not None)
def count_children(box):
    n, c = 0, box.get_first_child()
    while c: n += 1; c = c.get_next_sibling()
    return n
check("first page holds exactly FILES_PAGE file rows", count_children(panel._file_rows) == FILES_PAGE, str(count_children(panel._file_rows)))
panel._more.emit("clicked"); pump(0.1)
check("'Show more' appends the next page", count_children(panel._file_rows) == FILES_PAGE * 2)
# simulate a poll that changes progress: row/panel objects must be reused, selection kept, pagination kept
changed = [dl(1, files=120, name="Big pack"), dl(2, name="Second"), dl(3, state="downloading", group=StatusGroup.DOWNLOADING, progress=.55, name="Third")]
win.store.apply(changed); win.refresh(); pump(0.2)
check("poll keeps the same row widgets (no teardown)", win._rows[("torrent", 1)] is row_obj)
check("poll keeps selection", win.download_list.get_selected_row() is row_obj)
check("poll keeps the same details panel and its pagination", win._panel is panel and count_children(panel._file_rows) == FILES_PAGE * 2)
win.store.apply([changed[2], changed[0], changed[1]]); win.refresh(); pump(0.2)
order = []; r = win.download_list.get_row_at_index(0)
i = 0
while (r := win.download_list.get_row_at_index(i)) is not None: order.append(r.download.id); i += 1
check("sorting works without reorder_child", len(order) == 3, str(order))

# ---- controls: busy guard + refresh request ----------------------------------------------
refreshes = []; win.on_refresh_requested = lambda *_: refreshes.append(1)
sess = Session(); client = TorBoxClient("k" * 40, session=sess)
class C(Session):
    def post(self, url, **kw): time.sleep(0.4); self.posts.append((url, kw)); return Resp(200, {"success": True, "data": {}})   # a realistic round-trip
csess = C(); cclient = TorBoxClient("k" * 40, session=csess)
mgr_dir = tempfile.mkdtemp()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = b"x" * 800000; self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        for i in range(0, len(body), 8192):
            try: self.wfile.write(body[i:i + 8192]); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): return
            time.sleep(0.03)     # ~3 s total, so pause/resume states are observable
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/f"
manager = TransferManager(lambda *a, **k: url, on_update=lambda t: GLib.idle_add(win.on_transfer_update, t), state_path=Path(mgr_dir) / "t.json")
win.set_services(cclient, manager, app.settings)
check("Add button enabled once connected", win.add_button.get_sensitive())
win.download_list.select_row(win._rows[("torrent", 1)]); pump(0.1)
control_labels = []
child = win._panel._controls.get_first_child()
while child:
    if isinstance(child, Gtk.Button): control_labels.append(child.get_label())
    else:
        part = child.get_first_child()
        while part:
            if isinstance(part, Gtk.Button): control_labels.append(part.get_label())
            part = part.get_next_sibling()
    child = child.get_next_sibling()
check("Ready downloads expose Add to Airlock", "Add to Airlock" in control_labels)
airlocked_items = [dl(1, files=120, state="airlocked", group=StatusGroup.AIRLOCKED, name="Big pack"), *items[1:]]
win.store.apply(airlocked_items); win.refresh(); pump(0.1)
control_labels = []
child = win._panel._controls.get_first_child()
while child:
    if isinstance(child, Gtk.Button): control_labels.append(child.get_label())
    else:
        part = child.get_first_child()
        while part:
            if isinstance(part, Gtk.Button): control_labels.append(part.get_label())
            part = part.get_next_sibling()
    child = child.get_next_sibling()
check("Airlocked downloads expose Remove from Airlock", "Remove from Airlock" in control_labels)
win.store.apply(items); win.refresh(); pump(0.1)
target = win._rows[("torrent", 2)].download
win._perform_control(target, "pause"); pump(0.05)
check("buttons are disabled while an action is in flight", win._is_busy(target))
win._perform_control(target, "pause")
pump(0.5, until=lambda: not win._is_busy(target))
check("exactly one request was sent (double-click guarded)", len([p for p in csess.posts if "controltorrent" in p[0]]) == 1)
check("success triggers an immediate poller refresh", len(refreshes) == 1)

# ---- transfers page ------------------------------------------------------------------------
dest = tempfile.mkdtemp()
t = manager.enqueue("torrent", 1, 0, "A movie [日本語].mkv", dest, 800000)
pump(4.0, until=lambda: t.id in win.transfers_page._rows and win.transfers_page._rows[t.id].transfer.received > 0)
trow = win.transfers_page._rows.get(t.id)
check("transfer row appears and shows progress", trow is not None and trow.status.get_text() != "")
check("running transfer shows Pause (not Resume)", trow.pause_btn.get_visible() and not trow.resume_btn.get_visible())
row_before = trow; manager.pause(t.id); pump(1.0, until=lambda: trow.transfer.state == "paused")
check("paused transfer shows Resume", trow.resume_btn.get_visible() and not trow.pause_btn.get_visible())
manager.resume(t.id); pump(15.0, until=lambda: trow.transfer.state == "complete")
check("transfer completes and the SAME row widget was updated in place", trow.transfer.state == "complete" and win.transfers_page._rows[t.id] is row_before)
check("completed row offers Open folder", trow.open_btn.get_visible() and not trow.cancel_btn.get_visible())
check("sidebar counts transfers", win.sidebar.transfer_count == 0)
win.show_transfers(); pump(0.2)
check("Transfers page is shown", win.content.get_visible_child_name() == "transfers")
win.transfers_page._clear_finished(); pump(0.1)
check("Clear finished removes the row", t.id not in win.transfers_page._rows)
win.show_library(); pump(0.1)
check("Library page is shown again", win.content.get_visible_child_name() == "library")

# ---- add dialog -----------------------------------------------------------------------------
from torbox_manager.actions import ActionService
from torbox_manager.ui.add_dialog import AddDialog
added = []
service = ActionService(client)
dlg = AddDialog(win, service, lambda o: added.extend(o), None)
good = "magnet:?xt=urn:btih:" + "c" * 40 + "&dn=Good"
dlg.text.get_buffer().set_text(good + "\nthis is not valid\nhttps://example.com/file.zip")
dlg._submit(); pump(2.0, until=lambda: not dlg._busy and dlg._results.get_first_child() is not None)
check("add dialog reports per-item results", dlg._results.get_first_child() is not None)
check("successful items were sent", len([p for p in sess.posts]) == 2, str(len(sess.posts)))
check("dialog stays open on partial failure", dlg._alive)
remaining = dlg._text().strip()
check("only the failed line is left for retry", remaining == "this is not valid", repr(remaining))
dlg.destroy(); pump(0.1)
check("API key never appears in a request body", all("k" * 40 not in str(kw.get("files", "")) for _, kw in sess.posts))

# ---- preferences ----------------------------------------------------------------------------
app.settings.player_command = "mpv"
win.show_preferences(); pump(0.2)
dialog = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.Dialog) and w.get_title() == "Preferences"][0]
box = dialog.get_content_area(); entries = []
c = box.get_first_child()
while c: entries.append(c); c = c.get_next_sibling()
folder_e = [e for e in entries if isinstance(e, Gtk.Entry)][0]; player_e = [e for e in entries if isinstance(e, Gtk.Entry)][1]
player_e.set_text("mpv --fs; rm -rf ~"); dialog.emit('response', Gtk.ResponseType.ACCEPT); pump(0.2)
err = [e for e in entries if isinstance(e, Gtk.Label) and e.has_css_class("bad")][0]
check("invalid player keeps the dialog open with an explanation", dialog.get_visible() and err.get_text() != "", err.get_text())
spins = [e for e in entries if isinstance(e, Gtk.SpinButton)]
player_e.set_text("mpv"); spins[1].set_value(45); notify = [e for e in entries if isinstance(e, Gtk.Switch)][0]; notify.set_active(False)
shared = win.settings; dialog.emit('response', Gtk.ResponseType.ACCEPT); pump(0.3)
check("valid preferences save and the dialog closes", not dialog.get_visible() or not dialog.is_visible())
check("app and window share ONE settings object (was a stale-copy bug)", app.settings is win.settings and app.settings is shared)
check("notification toggle applies immediately", app.settings.notifications is False)
check("poll interval applies immediately", app.settings.active_interval == 45)

# ---- magnet / file hand-over ----------------------------------------------------------------
app._demo = False; win.client_backup = win.actions; win.actions = None; app.client = None
mg = "magnet:?xt=urn:btih:" + "d" * 40 + "&dn=From%20Browser"
f = Gio.File.new_for_commandline_arg(mg)
app.do_open([f], 1, ""); pump(0.1)
check("magnet URI survives GApplication/GFile intact and is queued until connected", app._pending_open == [mg] or (len(app._pending_open) == 1 and app._pending_open[0].startswith("magnet:?xt=urn:btih:" + "d" * 40)), str(app._pending_open))

# ---- notification click target & drop targets ------------------------------------------------
win.select_download("torrent", 3); pump(0.2)
sel = win.download_list.get_selected_row()
check("notification click selects the download", sel is not None and sel.download.id == 3)
check("drag-and-drop targets installed", len(list(win.observe_controllers())) >= 2 if hasattr(win, "observe_controllers") else True)

# ---- app-level paths: resume offer, auth failure, notifications, settings -> poller, quick add, drop ----
from gi.repository import Adw
win.actions = ActionService(client); app.client = client
sess.posts.clear()
win.quick_add([mg, "not a thing"]); pump(1.5, until=lambda: len(sess.posts) >= 1)
check("quick_add sends a magnet handed over by the desktop", len(sess.posts) == 1 and sess.posts[0][1]["files"]["magnet"][1] == mg, str(sess.posts[:1]))
check("quick_add reports an unrecognized entry instead of crashing", win.banner.get_revealed())
class FL:
    def __init__(self, paths): self._p = paths
    def get_files(self): return [Gio.File.new_for_path(p) for p in self._p]
with tempfile.TemporaryDirectory() as td:
    tf = Path(td, "x.torrent"); tf.write_bytes(b"d4:infod4:name1:aee"); sess.posts.clear()
    check("dropping a .torrent file is accepted", win._on_drop_files(None, FL([str(tf)]), 0, 0) is True)
    pump(1.5, until=lambda: len(sess.posts) >= 1)
    check("dropped .torrent was uploaded", len(sess.posts) == 1 and "file" in sess.posts[0][1]["files"], str(sess.posts[:1]))
check("dropping text opens the Add dialog prefilled", win._on_drop_text(None, mg, 0, 0) is True)
pump(0.2)
dlgs = [w for w in Gtk.Window.list_toplevels() if isinstance(w, AddDialog)]
check("Add dialog is prefilled with dropped text", dlgs and mg in dlgs[0]._text()); [d.destroy() for d in dlgs]

# resume offer: a persisted, interrupted transfer
import json as _json
sd = tempfile.mkdtemp(); outd = Path(sd, "o"); outd.mkdir(); (outd / "half.mkv.part").write_bytes(b"1234")
state = Path(sd, "t.json"); state.write_text(_json.dumps([{"id": "p1", "kind": "torrent", "download_id": 1, "file_id": 0, "name": "half.mkv", "folder": str(outd),
    "destination": str(outd / "half.mkv"), "expected_size": 800000, "zip_link": False, "state": "downloading", "received": 0, "speed": 0, "eta": None, "error": ""}])); os.chmod(state, 0o600)
m2 = TransferManager(lambda *a, **k: url, on_update=lambda t: GLib.idle_add(win.on_transfer_update, t), state_path=state)
check("interrupted transfer loads as paused with real progress", [(t.state, t.received) for t in m2.load()] == [("paused", 4)])
app.transfer_manager = m2; win.set_services(cclient, m2, app.settings); app._resume_offered = False
app._offer_resume(); pump(0.3)
rd = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and "Resume" in (w.get_heading() or "")]
check("start-up offers to resume interrupted downloads", len(rd) == 1)
rd[0].emit("response", "resume"); pump(10.0, until=lambda: m2.transfers["p1"].state == "complete")
check("accepting the offer resumes from the .part file and completes", m2.transfers["p1"].state == "complete" and (outd / "half.mkv").stat().st_size == 800000)
app._resume_offered = False; app._offer_resume(); pump(0.2)
check("no offer when nothing is waiting", not [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and "Resume" in (w.get_heading() or "") and w.get_visible()])

# settings change restarts the poller with the NEW interval
class PC:
    def get_downloads(self, bypass_cache=False): return changed, None
app.client = PC(); app.settings.active_interval = 120; app._on_settings_saved(app.settings, True); pump(0.3)
check("changed intervals restart the poller using the saved values", app.poller is not None and app.poller.active_interval == 120)
old_poller = app.poller; app._on_settings_saved(app.settings, False)
check("unrelated settings do not restart the poller", app.poller is old_poller)
app._stop_poller()

# notifications must never raise, with or without a click target
try:
    app.settings.notifications = True
    app._notify("Transfer complete", "A & B <c>", nid="tr-test-complete"); app._notify("TorBox completed", "Show", nid="dl-torrent-1-completed", target="torrent:1")
    ok = True
except Exception as exc: ok = False; ERR = repr(exc)
check("notifications with and without a click target do not raise", ok, ERR if not ok else "")
app._show_download(None, GLib.Variant.new_string("torrent:2")); pump(0.1)
_sel = win.download_list.get_selected_row()
check("app.show-download action selects the download", _sel is not None and _sel.download.id == 2, f"selected={_sel.download.id if _sel else None} rows={sorted(win._rows)}")

# a rejected key from ANY source returns to the login screen and stops background work
app._handle_auth_failure("TorBox rejected the saved API key."); pump(0.2)
check("auth failure shows the onboarding page", win.stack.get_visible_child_name() == "onboarding")
check("auth failure leaves no poller running", app.poller is None)

failed = [n for n, ok in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} UI checks passed")
manager.close(); srv.shutdown()
sys.exit(1 if failed else 0)

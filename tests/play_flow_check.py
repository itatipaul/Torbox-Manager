"""Run under xvfb by test_play_flow.py: Play/Copy through the real window, real link code, fake TorBox, recording player."""
import os, sys, tempfile, types, json
home = tempfile.mkdtemp(); os.environ["HOME"] = home; os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib
Adw.init()
from torbox_manager.store import Store
from torbox_manager.settings import Settings
from torbox_manager.api import TorBoxClient
from torbox_manager.demo import demo_downloads, demo_user
from torbox_manager.ui.window import MainWindow

KEY = "my-secret-api-key-123"
player = os.path.join(home, "mpv"); out = os.path.join(home, "out")
open(player, "w").write(f'#!/bin/sh\nprintf "%s\\n" "$@" > {out}.args\ncat > {out}.stdin\n'); os.chmod(player, 0o755)

class Resp:
    def __init__(s, status, body=None, headers=None): s.status_code, s._b, s.headers, s.ok = status, body, headers or {}, status < 400
    def json(s):
        if s._b is None: raise ValueError
        return s._b
class Session:
    def __init__(s, url): s.url, s.headers = url, {}
    def get(s, u, params=None, **kw): return Resp(200, {"success": True, "data": s.url})
NORMAL = "https://store-1.cdn.example/dl/abc?token=short-lived"
KEYED = f"https://store-1.cdn.example/dl/abc?token={KEY}"

def pump(n=25):
    ctx = GLib.MainContext.default()
    for _ in range(n):
        while ctx.pending(): ctx.iteration(False)
        import time; time.sleep(0.04)
def dialogs(): return [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and w.get_visible()]
def reset():
    for f in (out + ".args", out + ".stdin"):
        if os.path.exists(f): os.remove(f)
def launched():
    pump(20)
    return (open(out + ".args").read().split("\n")[:-1], open(out + ".stdin").read()) if os.path.exists(out + ".args") and os.path.exists(out + ".stdin") else None
checks = []
def check(name, ok, detail=""): checks.append((name, ok, detail)); print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" :: {detail}"))

app = Adw.Application(application_id="io.github.torboxmanager.playflow")
def on_activate(app):
    settings = Settings.load(); settings.player_command = player
    store = Store(); win = MainWindow(store, TorBoxClient, settings=settings, application=app); win.present(); pump(8)
    win.show_shell(); store.apply(demo_downloads(), demo_user()); win.refresh()
    download = next(d for d in store.items.values() if d.is_ready)
    file = types.SimpleNamespace(id=1, name="Movie.2024.mkv", short_name="Movie.2024.mkv", size=1000)
    def use(url):
        client = TorBoxClient(KEY, Session(url)); client.allow_key_links = settings.allow_key_links; win.set_services(client, None, settings)
    def act(action): reset(); win.set_banner(None); win._file_action(download, file, action); pump(20)

    use(NORMAL); act("play"); got = launched()
    check("normal link: no dialog", not dialogs())
    check("normal link: mpv gets the title with '=' and a stdin playlist", bool(got) and got[0] == ["--force-media-title=Movie.2024.mkv", "--playlist=-"], got)
    check("normal link: the URL arrives on stdin, not in argv", bool(got) and got[1].strip() == NORMAL and NORMAL not in " ".join(got[0]), got)

    use(KEYED); act("play")
    d = dialogs(); check("key link: a consent dialog appears (and no player yet)", len(d) == 1 and launched() is None)
    check("key link: no generic error banner behind the dialog", not win.banner.get_revealed(), win.banner.get_title())
    if d: d[0].emit("response", "cancel"); pump(10)
    check("cancel: nothing launched, setting unchanged", launched() is None and not settings.allow_key_links)

    act("play"); d = dialogs()
    if d: d[0].emit("response", "once"); pump(10)
    got = launched()
    check("allow this time: player launched with the key link", bool(got) and got[1].strip() == KEYED, got)
    check("allow this time: setting still off", not settings.allow_key_links)

    act("play"); check("asked again next time", len(dialogs()) == 1)
    for x in dialogs(): x.emit("response", "cancel")
    pump(6)

    act("copy"); d = dialogs(); check("copy with key link also asks", len(d) == 1)
    for x in d: x.emit("response", "cancel")
    pump(6)

    act("play"); d = dialogs()
    if d: d[0].emit("response", "always"); pump(10)
    got = launched()
    check("always allow: player launched", bool(got) and got[1].strip() == KEYED, got)
    check("always allow: saved to settings file", json.load(open(os.path.join(home, ".config/torbox-manager/settings.json"))).get("allow_key_links") is True)
    act("play"); got = launched()
    check("after always: no dialog, plays directly", not dialogs() and bool(got) and got[1].strip() == KEYED, got)
    app.quit()
app.connect("activate", on_activate); app.run([])
print("DONE", sum(1 for c in checks if c[1]), "/", len(checks))
sys.exit(0 if all(c[1] for c in checks) else 1)

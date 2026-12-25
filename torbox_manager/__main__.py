"""Launch the GTK app in live mode, or use --demo for offline sample data."""
from __future__ import annotations
import argparse, hashlib, logging, os, sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from .runtime import configure_gtk_input_method
configure_gtk_input_method()
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib
from . import __version__
from .api import TorBoxClient
from .demo import demo_downloads, demo_user
from .events import TransitionDetector
from .poller import Poller
from .settings import KeyStore, Settings
from .store import Store
from .transfers import TransferManager, Transfer
from .models import StatusGroup, DownloadKind
from .webhook import WebhookConfigStore, WebhookDispatcher
from .ui.window import MainWindow
APP_ID = "io.github.torboxmanager"
BANNERS = {"offline": "Offline, retrying…", "rate_limited": "TorBox is rate limiting requests. Slowing down…", "error": "TorBox returned an error. Retrying…"}

class PrivateRotatingFileHandler(RotatingFileHandler):
    """Ensure the active and rotated diagnostic logs remain user-private."""
    def doRollover(self) -> None:
        super().doRollover()
        for index in range(self.backupCount + 1):
            path = self.baseFilename if index == 0 else f"{self.baseFilename}.{index}"
            try: os.chmod(path, 0o600)
            except OSError: pass

def configure_logging() -> None:
    """Write warning-and-higher diagnostics to a private, rotating app log."""
    log_dir = Path.home() / ".local/state/torbox-manager"
    try:
        log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(log_dir, 0o700)
        log_path = log_dir / "torbox-manager.log"
        handler = PrivateRotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        os.chmod(log_path, 0o600)
        handler.setLevel(logging.WARNING)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.WARNING)
        root.addHandler(handler)
    except OSError as exc:
        # Logging must never prevent the UI from starting; do not print paths or secrets.
        print(f"warning: could not initialize the private diagnostic log ({type(exc).__name__})", file=sys.stderr)

class TorBoxManagerApp(Adw.Application):
    def __init__(self, demo=False):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self._demo = demo; self.store = Store(); self.keystore = KeyStore(); self.settings = Settings.load()
        self.webhook_dispatcher = WebhookDispatcher(WebhookConfigStore())
        self.win = None; self.poller = None; self.client = None; self.transfer_manager = None
        self._poll_generation = 0; self._transitions = TransitionDetector(); self._transfer_notified: set[tuple[str,str]] = set()
        self._active_api_key: str | None = None
        self._automation_resume_attempted: set[str] = set()
        self._automation_download_attempted: set[str] = set()
        self._pending_open: list[str] = []; self._resume_offered = False
    def do_startup(self):
        Adw.Application.do_startup(self); Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider(); css_path = Path(__file__).parent / "data" / "style.css"
        if css_path.exists():
            try: provider.load_from_path(str(css_path))
            except GLib.Error as exc: print(f"warning: {exc.message}", file=sys.stderr)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            # The app's own logo, found even when it isn't installed system-wide (run from source or as an AppImage).
            Gtk.IconTheme.get_for_display(display).add_search_path(str(Path(__file__).parent / "data" / "icons"))
            Gtk.Window.set_default_icon_name(APP_ID)
        actions = (("quit", None, lambda *_: self.quit()), ("switch-key", None, self._switch_key),
                   ("preferences", None, lambda *_: self.win.show_preferences() if self.win else None),
                   ("transfers", None, lambda *_: self.win.show_transfers() if self.win else None),
                   ("add", None, lambda *_: self.win.show_add_dialog() if self.win else None),
                   ("show-download", GLib.VariantType.new("s"), self._show_download))
        for name, param, callback in actions:
            action = Gio.SimpleAction.new(name, param); action.connect("activate", callback); self.add_action(action)
        self.set_accels_for_action("app.quit", ["<Primary>q"]); self.set_accels_for_action("app.add", ["<Primary>n"])
    def do_activate(self):
        if self.win: self.win.present(); return
        self.win = MainWindow(self.store, TorBoxClient, settings=self.settings, application=self)
        self.win._token_provider = lambda: self._active_api_key
        self.win._apply_appearance()
        self.win.onboarding.on_connected = self._on_connected; self.win.on_settings_saved = self._on_settings_saved
        self.win.on_refresh_requested = lambda bypass_cache=False: self.poller.refresh_now(bypass_cache=bypass_cache) if self.poller else None
        self.win.on_auth_error = lambda: self._handle_auth_failure("TorBox rejected the saved API key. It has been removed; paste the current key.")
        self.win.present()
        if self._demo:
            self.store.apply(demo_downloads(), demo_user()); self.win.show_shell(); return
        key = os.environ.get("TORBOX_API_KEY") or self.keystore.get()
        if key: self._start_live(key)
        else: self.win.show_onboarding()
    def do_open(self, files, n_files, hint):
        """magnet: URIs and .torrent/.nzb files handed over by the desktop or the command line."""
        self.do_activate()
        entries = [f.get_path() if f.is_native() and f.get_path() else f.get_uri() for f in files]
        self._queue_open([e for e in entries if e])
    def _queue_open(self, entries: list[str]):
        if self.client and self.win: self.win.quick_add(entries)
        elif self._demo and self.win: self.win.toast("Demo mode: nothing is sent to TorBox.")
        else: self._pending_open.extend(entries)      # added as soon as the user is connected
    def do_shutdown(self):
        if self.poller: self.poller.stop()
        if self.transfer_manager:
            for transfer in self.transfer_manager.list():
                if transfer.state in ("downloading", "queued"): self.transfer_manager.pause(transfer.id)
            self.transfer_manager.close()
        Adw.Application.do_shutdown(self)
    def _on_connected(self, key, user):
        if self._active_api_key and key != self._active_api_key: self._leave_account()
        backend = self.keystore.set(key); self.store.apply([], user); self._start_live(key)
        if backend == "file": self.win.set_banner("Secret Service unavailable; API key saved in a private 0600 config file.")
    def _resolve_link(self, kind, ident, file_id, zip_link=False):
        return self.client.resolve_transfer_link(kind, ident, file_id=file_id, zip_link=zip_link)
    def _start_live(self, key):
        self._active_api_key = key
        self.client = TorBoxClient(key)
        self.client.allow_key_links = self.settings.allow_key_links
        if self.transfer_manager is None:
            self.transfer_manager = TransferManager(
                self._resolve_link, on_update=lambda transfer: GLib.idle_add(self._on_transfer_update, transfer),
                max_workers=self.settings.concurrent_transfers,
                on_auth_error=lambda: GLib.idle_add(self._transfer_auth_failed))
            self.transfer_manager.load()
        self.win.set_services(self.client, self.transfer_manager, self.settings)
        self._start_poller()
        self.win.begin_loading()
        self.win.show_shell()
        if self._pending_open: entries, self._pending_open = self._pending_open, []; self.win.quick_add(entries)
        GLib.idle_add(self._offer_resume)
    def _start_poller(self):
        self._stop_poller(); generation = self._poll_generation
        self.poller = Poller(self.client, on_data=lambda d,u: GLib.idle_add(self._on_data,generation,d,u),
            on_status=lambda s,m: GLib.idle_add(self._on_status,generation,s,m),
            active_interval=self.settings.active_interval, idle_interval=self.settings.idle_interval)
        self.poller.start()
    def _offer_resume(self):
        """Once per session: ask before continuing downloads that were interrupted last time."""
        if self._resume_offered or not self.transfer_manager or not self.win: return False
        self._resume_offered = True
        waiting = [t for t in self.transfer_manager.list() if t.state == "paused"]
        if not waiting: return False
        dialog = Adw.MessageDialog(transient_for=self.win, heading="Resume unfinished downloads?",
                                   body=f"{len(waiting)} transfer{'s were' if len(waiting) != 1 else ' was'} interrupted last time.")
        dialog.add_response("later", "Not now"); dialog.add_response("resume", "Resume")
        dialog.set_response_appearance("resume", Adw.ResponseAppearance.SUGGESTED)
        def response(d, selected):
            if selected == "resume": self.transfer_manager.resume_all()
            d.close()
        dialog.connect("response", response); dialog.present()
        return False
    def _on_data(self, generation, downloads, user):
        if generation != self._poll_generation: return False
        events = self._transitions.observe(downloads)
        self.win.end_loading()
        self.store.apply(downloads, user); self.win.refresh()
        self._run_automations(downloads)
        for event in events:
            self.win.record_activity(event.event, event.name, event.kind)
            self._notify(f"TorBox {event.event}", event.name, nid=f"dl-{event.kind}-{event.download_id}-{event.event}", target=f"{event.kind}:{event.download_id}")
            self._dispatch_webhook(event)
        return False
    def _dispatch_webhook(self, event):
        """Send an explicitly enabled lifecycle webhook off the GTK main thread."""
        def deliver():
            try:
                self.webhook_dispatcher.dispatch(event)
            except Exception as exc:
                # URL validation/DNS failures can include endpoint data in exception text.
                logging.getLogger(__name__).warning("Lifecycle webhook delivery failed (%s)", type(exc).__name__)
        threading.Thread(target=deliver, daemon=True, name="torbox-webhook").start()
    def _run_automations(self, downloads):
        if not self.client or not self.settings or not self.win: return
        account = (self.store.user.email or "unknown-account").casefold()
        for download in downloads:
            marker = hashlib.sha256(f"{account}:{download.kind.value}:{download.id}".encode()).hexdigest()
            if not self.settings.automation_auto_resume or download.status_group != StatusGroup.INACTIVE:
                self._automation_resume_attempted.discard(marker)
            if self.settings.automation_auto_resume and download.status_group == StatusGroup.INACTIVE and download.kind in (DownloadKind.TORRENT, DownloadKind.USENET):
                if marker not in self._automation_resume_attempted:
                    self._automation_resume_attempted.add(marker)
                    client = self.client
                    def resume(c=client, d=download):
                        try:
                            c.control_download(d.kind, d.id, "resume")
                            GLib.idle_add(self.poller.refresh_now if self.poller else lambda: False)
                        except Exception as exc:
                            if getattr(exc, "auth_error", False):
                                GLib.idle_add(self._handle_auth_failure, "TorBox rejected the saved API key. Reconnect to continue.")
                            elif self.win: GLib.idle_add(self.win.toast, f"Auto-resume failed for {d.name[:48]}: {str(exc)[:120]}")
                    threading.Thread(target=resume, daemon=True, name="torbox-auto-resume").start()
            if not (self.settings.automation_auto_download_ready and download.is_ready and download.status_group != StatusGroup.QUEUED):
                continue
            if marker in self.settings.automation_downloaded or marker in self._automation_download_attempted: continue
            in_transfer = any(t.kind == download.kind.value and t.download_id == download.id and t.zip_link and t.state != "cancelled" for t in self.transfer_manager.list()) if self.transfer_manager else False
            if in_transfer: continue
            self._automation_download_attempted.add(marker)
            try:
                folder = self.settings.download_folder
                if not folder or not Path(folder).expanduser().is_dir():
                    self.win.toast("Auto-download skipped: choose an existing Download folder in Preferences."); continue
                self.transfer_manager.enqueue(download.kind, download.id, None, download.name + ".zip", folder, 0, True)
                self.settings.automation_downloaded.append(marker)
                self.settings.automation_downloaded = self.settings.automation_downloaded[-2000:]
                self.settings.save()
                self.win.toast(f"Auto-download queued: {download.name[:60]}")
            except Exception as exc:
                self.win.toast(f"Auto-download failed: {str(exc)[:160]}")
    def _on_status(self, generation, status, message):
        if generation != self._poll_generation: return False
        if status != "online": self.win.end_loading()   # an error banner explains the wait instead
        if status == "online": self.win.set_banner(None)
        elif status == "auth_error": self._handle_auth_failure("TorBox rejected the saved API key. It has been removed; paste the current key.")
        else: self.win.set_banner(BANNERS.get(status, BANNERS["error"]))
        return False
    def _handle_auth_failure(self, message: str):
        """One place for 'TorBox rejected the key': from the poller, a transfer, or an action."""
        self._stop_poller(); self.keystore.clear(); self._active_api_key = None; self._pause_active_transfers()
        if self.win: self.win.disconnect_webdav()
        self.win.set_banner(None); self.win.show_onboarding(message)
    def _transfer_auth_failed(self):
        if self.client: self._handle_auth_failure("TorBox rejected the saved API key. It has been removed; paste the current key.")
        return False
    def _pause_active_transfers(self):
        if self.transfer_manager:
            for transfer in self.transfer_manager.list():
                if transfer.state in ("downloading","queued"): self.transfer_manager.pause(transfer.id)
    def _notify(self, title, body, nid, target=None):
        """Desktop notification; clicking it opens the download (or the Transfers page)."""
        if not self.settings.notifications: return
        notification = Gio.Notification.new(title); notification.set_body(body)
        if target: notification.set_default_action_and_target("app.show-download", GLib.Variant.new_string(target))
        else: notification.set_default_action("app.transfers")
        self.send_notification(nid, notification)
    def _show_download(self, _action, parameter):
        kind, _, ident = (parameter.get_string() if parameter else "").partition(":")
        if self.win and ident.isdigit(): self.win.select_download(kind, int(ident))
    def _on_transfer_update(self, transfer: Transfer):
        if self.win:
            self.win.on_transfer_update(transfer)
            marker = getattr(transfer, "state", "")
            if marker in ("complete", "failed"):
                self.win.record_activity("Transfer " + marker, transfer.name, "Local transfer")
        if transfer.state in ("complete","failed"):
            marker=(transfer.id,transfer.state)
            if marker not in self._transfer_notified:
                self._transfer_notified.add(marker)
                body=transfer.name if transfer.state=="complete" else (transfer.error or transfer.name)
                self._notify("Transfer "+("complete" if transfer.state=="complete" else "failed"),body,nid=f"tr-{transfer.id}-{transfer.state}")
        return False
    def _on_settings_saved(self, settings, poll_changed=True):
        """`settings` is the same object the window edited, so notifications/intervals apply immediately."""
        if self.client: self.client.allow_key_links = settings.allow_key_links
        if poll_changed and self.client and not self._demo: self._start_poller()
    def _stop_poller(self):
        self._poll_generation+=1
        if self.poller:self.poller.stop();self.poller=None
    def _switch_key(self,*_):
        """Open sign-in without touching the current account; Cancel returns to it."""
        self.win.show_onboarding(cancellable=True)
    def _leave_account(self):
        self._stop_poller(); self._transitions.reset(); self._pause_active_transfers()
        self._active_api_key = None
        self._automation_resume_attempted.clear(); self._automation_download_attempted.clear()
        self.win.disconnect_webdav()
        self.keystore.clear();self.store.clear();self.win.set_banner(None)
def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser=argparse.ArgumentParser(prog="torbox-manager", description=f"Unofficial TorBox client {__version__}")
    parser.add_argument("--version",action="version",version=f"torbox-manager {__version__}")
    parser.add_argument("--demo",action="store_true",help="Run with fake data (no network or API key)")
    parser.add_argument("--integrate",action="store_true",help="Add the launcher entry and icon for this user (AppImage), then exit")
    parser.add_argument("--remove-integration",action="store_true",help="Remove the launcher entry and icons added for this user and stop adding them, then exit")
    parser.add_argument("files",nargs="*",help="magnet: links or .torrent/.nzb files to add to TorBox")
    args=parser.parse_args(argv)
    if args.integrate or args.remove_integration:
        from . import integration
        if args.remove_integration:
            integration.set_opt_out(True); print("Removed." if integration.unintegrate() else "Nothing to remove.")
        else:
            integration.set_opt_out(False); target = os.environ.get("APPIMAGE") or sys.argv[0]
            integration.integrate(os.path.abspath(target)); print(f"Launcher entry and icon added (starts {target}).")
        return 0
    GLib.set_prgname(APP_ID); GLib.set_application_name("TorBox Manager")   # window class / app id used by docks to find the logo
    try:
        from . import integration
        if integration.auto_integrate(): logging.getLogger(__name__).info("Added the launcher entry and icon for this AppImage")
    except Exception:
        logging.getLogger(__name__).warning("Could not add the launcher entry for this AppImage", exc_info=True)
    return TorBoxManagerApp(demo=args.demo).run([sys.argv[0],*args.files])
if __name__=="__main__":raise SystemExit(main())

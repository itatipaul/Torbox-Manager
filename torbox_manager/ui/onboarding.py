"""First-run API-key onboarding. Network validation never blocks GTK."""
from __future__ import annotations
import threading
from threading import Event
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib, Gio
from ..api import TorBoxError
from ..device_auth import DeviceAuthError, TorBoxDeviceAuth
from ..models import PLAN_NAMES, UserInfo
from .launch import open_uri
from .clipboard import copy_text

def friendly(exc: Exception) -> str:
    if isinstance(exc, TorBoxError):
        if exc.auth_error: return "TorBox rejected this API key. Check it and try again."
        if exc.status == 0: return "Could not reach TorBox. Check your internet connection."
        return exc.args[0]
    return "Could not validate this key. Please try again."

class OnboardingPage(Gtk.Box):
    def __init__(self, client_factory):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self._factory = client_factory
        self.on_connected = None
        self.on_cancel = None
        self._tested = None
        self._testing = False
        self._device_cancel: Event | None = None
        self._device_generation = 0
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, width_request=420, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        col.add_css_class("onboarding")
        col.set_valign(Gtk.Align.CENTER); col.set_vexpand(True)
        icon = Gtk.Image.new_from_icon_name("folder-download-symbolic"); icon.set_pixel_size(48); col.append(icon)
        title = Gtk.Label(label="Connect your TorBox account"); title.add_css_class("title"); col.append(title)
        intro = Gtk.Label(label="Sign in securely on TorBox, or connect with an API key.", wrap=True, justify=Gtk.Justification.CENTER)
        intro.add_css_class("count"); col.append(intro)
        self.device_btn = Gtk.Button(label="Sign in with TorBox")
        self.device_btn.add_css_class("suggested-action"); self.device_btn.connect("clicked", lambda *_: self._begin_device_login())
        col.append(self.device_btn)
        self.device_code_row = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.device_code_label = Gtk.Label(label="", selectable=True); self.device_code_label.add_css_class("title")
        self.device_code_row.append(self.device_code_label)
        self.copy_code_btn = Gtk.Button(label="Copy code"); self.copy_code_btn.connect("clicked", self._copy_device_code)
        self.device_code_row.append(self.copy_code_btn); self.device_code_row.set_visible(False); col.append(self.device_code_row)
        self.device_link = Gtk.LinkButton.new_with_label("https://torbox.app/oauth/device", "Open TorBox to approve")
        self.device_link.set_visible(False); col.append(self.device_link)
        self.device_cancel_btn = Gtk.Button(label="Cancel sign-in")
        self.device_cancel_btn.connect("clicked", lambda *_: self._cancel_device_login())
        self.device_cancel_btn.set_visible(False); col.append(self.device_cancel_btn)
        self.device_status = Gtk.Label(label="", wrap=True, xalign=0.5); self.device_status.add_css_class("onboarding-status"); col.append(self.device_status)
        separator = Gtk.Label(label="Or use an API key", xalign=0.5); separator.add_css_class("heading"); col.append(separator)
        col.append(Gtk.LinkButton.new_with_label("https://torbox.app/settings", "Open TorBox API key settings"))
        self.entry = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="API key")
        self.entry.connect("activate", lambda *_: self._test())
        self.entry.connect("changed", lambda *_: self._invalidate())
        col.append(self.entry)
        self.status = Gtk.Label(label="", wrap=True, xalign=0.5); self.status.add_css_class("onboarding-status"); col.append(self.status)
        self.connect_btn = Gtk.Button(label="Connect"); self.connect_btn.add_css_class("suggested-action")
        self.connect_btn.connect("clicked", lambda *_: self._test()); col.append(self.connect_btn)
        self.cancel_btn = Gtk.Button(label="Cancel", visible=False)
        self.cancel_btn.connect("clicked", lambda *_: self._cancel()); col.append(self.cancel_btn)
        for label in (self.status, self.device_status):      # empty messages take no space
            label.set_visible(False)
            label.connect("notify::label", lambda item, *_: item.set_visible(bool(item.get_label())))
        self.append(col)
    def _cancel(self):
        self._test_cancelled = self._testing
        self.reset()
        if self.on_cancel: self.on_cancel()
    def _invalidate(self, *_):
        self._tested = None
        self.status.set_text(""); self.status.remove_css_class("ok"); self.status.remove_css_class("bad")
    def reset(self, message=""):
        self._cancel_device_login()
        self.entry.set_text(""); self._tested = None
        self.status.set_text(message); self.status.remove_css_class("ok")
        if message: self.status.add_css_class("bad")
        else: self.status.remove_css_class("bad")
        self.device_status.remove_css_class("ok"); self.device_status.remove_css_class("bad")
        self.device_status.set_text(""); self.device_code_row.set_visible(False); self.device_link.set_visible(False)
    def _begin_device_login(self):
        if self._device_cancel is not None: return
        self._device_generation += 1; generation = self._device_generation
        cancel = Event(); self._device_cancel = cancel
        self.device_btn.set_sensitive(False); self.device_status.remove_css_class("bad")
        self.device_status.set_text("Requesting a sign-in code…")
        def work():
            try:
                auth = TorBoxDeviceAuth(); device = auth.start()
                GLib.idle_add(self._show_device_code, generation, device)
                token = auth.wait_for_approval(device, cancel, on_retry=lambda n, why: GLib.idle_add(self._device_retrying, generation, n, why))
                user = self._factory(token).user_me()
                GLib.idle_add(self._complete_device_login, generation, token, user, None)
            except Exception as exc:
                GLib.idle_add(self._complete_device_login, generation, None, None, exc)
        threading.Thread(target=work, name="torbox-device-login", daemon=True).start()
    def _show_device_code(self, generation, device):
        if generation != self._device_generation or self._device_cancel is None: return False
        self.device_code_label.set_text(device.code)
        url = device.verification_url_complete or device.verification_url
        self.device_link.set_uri(url)
        self.device_code_row.set_visible(True); self.device_link.set_visible(True); self.device_cancel_btn.set_visible(True)
        self.device_status.remove_css_class("bad")
        self.device_status.set_text(f"Enter this code on TorBox within {max(1, device.expires_in // 60)} minutes. Waiting for approval…")
        try: open_uri(url)
        except Exception: pass  # The visible link remains available if automatic browser launch is unavailable.
        return False
    def _device_retrying(self, generation, failures, reason):
        if generation != self._device_generation or self._device_cancel is None: return False
        if failures:
            self.device_status.set_text(f"Having trouble reaching TorBox ({reason or 'network error'}) — retrying ({failures}/5). Your code is still valid.")
        else:
            self.device_status.set_text("Waiting for approval…")
        return False
    def _copy_device_code(self, *_):
        if copy_text(self.device_code_label, self.device_code_label.get_text()):
            self.device_status.set_text("Code copied. Approve this sign-in on TorBox.")
    def _cancel_device_login(self):
        if self._device_cancel is not None:
            self._device_cancel.set(); self._device_cancel = None; self._device_generation += 1
        if hasattr(self, "device_btn"): self.device_btn.set_sensitive(True)
        if hasattr(self, "device_cancel_btn"): self.device_cancel_btn.set_visible(False)
        if hasattr(self, "device_code_row"): self.device_code_row.set_visible(False)
        if hasattr(self, "device_link"): self.device_link.set_visible(False)
    def _complete_device_login(self, generation, token, user, error):
        if generation != self._device_generation: return False
        self._device_cancel = None; self.device_btn.set_sensitive(True); self.device_cancel_btn.set_visible(False)
        if error:
            self.device_code_row.set_visible(False); self.device_link.set_visible(False)   # the code is dead: don't leave it on screen
            self.device_status.remove_css_class("ok")
            self.device_status.set_text(str(error) if isinstance(error, DeviceAuthError) else friendly(error))
            self.device_status.add_css_class("bad"); return False
        who = user.email or user.username or "your account"
        self.device_status.remove_css_class("bad"); self.device_status.add_css_class("ok")
        self.device_status.set_text(f"Connected as {who} · {PLAN_NAMES.get(user.plan, 'Free')}")
        if self.on_connected: self.on_connected(token, user)
        return False
    def _test(self):
        if self._testing: return
        self._cancel_device_login()
        key = self.entry.get_text().strip()
        if not key:
            self.status.set_text("Paste your API key first."); self.status.add_css_class("bad"); return
        self._testing = True; self._test_key = key; self._test_cancelled = False
        self.connect_btn.set_sensitive(False); self.entry.set_sensitive(False)
        self.status.remove_css_class("bad"); self.status.remove_css_class("ok"); self.status.set_text("Checking…")
        def work():
            try: result, error = self._factory(key).user_me(), None
            except Exception as exc: result, error = None, exc
            GLib.idle_add(self._complete_test, key, result, error)
        threading.Thread(target=work, name="torbox-key-test", daemon=True).start()
    def _complete_test(self, key, user, error):
        self._testing = False; self.connect_btn.set_sensitive(True); self.entry.set_sensitive(True)
        if getattr(self, "_test_cancelled", False): self.status.set_text(""); return False
        # Prevent a late result from authorizing a changed key.
        if self.entry.get_text().strip() != key:
            self._tested = None; self.status.set_text("Key changed; test it again."); return False
        if error:
            self._tested = None; self.status.set_text(friendly(error)); self.status.add_css_class("bad"); return False
        self._tested = (key, user)
        who = user.email or user.username or "your account"
        self.status.remove_css_class("bad"); self.status.add_css_class("ok")
        self.status.set_text(f"Connected as {who} · {PLAN_NAMES.get(user.plan, 'Free')}")
        self._save(); return False
    def _save(self):
        if self._tested and self.on_connected: self.on_connected(*self._tested)

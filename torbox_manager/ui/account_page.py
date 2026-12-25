"""Account overview page, intentionally independent of application navigation."""
from __future__ import annotations

from datetime import datetime, date
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..account_stats import (airlock_dots, airlock_limit, airlock_percent, airlock_used, format_size, library_usage_points,
                             referral_link, usage_points_from_stats, weekly_totals, window_total)
from ..models import StatusGroup
from .account_widgets import DotBar, UsageChart
from .clipboard import copy_text

try:
    from ..models import PLAN_NAMES
except Exception:  # Keep this page usable with compatible user objects.
    PLAN_NAMES = {0: "Free", 1: "Essential", 2: "Pro", 3: "Standard"}


def _get(obj, *names):
    for name in names:
        if isinstance(obj, dict) and name in obj and obj[name] is not None:
            return obj[name]
        value = getattr(obj, name, None) if obj is not None else None
        if value is not None:
            return value
    return None


def _text(value):
    if value is None or value == "":
        return "Unavailable"
    if isinstance(value, datetime):
        return value.astimezone().strftime("%b %d, %Y %H:%M %Z") if value.tzinfo else value.strftime("%b %d, %Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%b %d, %Y")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _bytes(value):
    if value is None: return "Unavailable"
    try: amount = float(value)
    except (TypeError, ValueError): return "Unavailable"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if amount < 1024 or unit == "PiB":
            return f"{int(amount)} {unit}" if unit == "B" else f"{amount:.2f} {unit}"
        amount /= 1024


class AccountPage(Gtk.Box):
    """TorBox-style account card (email, referral link, totals, AirLock usage, 30-day usage) plus full details.

    ``on_refresh`` is called when Refresh is clicked.
    """

    def __init__(self, on_refresh=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14, hexpand=True, vexpand=True)
        self.on_refresh = on_refresh
        self._referral_url = ""
        self.set_margin_top(20); self.set_margin_bottom(16); self.set_margin_start(22); self.set_margin_end(22)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        heading = Gtk.Box(spacing=10)
        title = Gtk.Label(label="Account", xalign=0, hexpand=True); title.add_css_class("library-title")
        heading.append(title)
        self.on_diagnose = None
        self.diagnose_button = Gtk.Button(label="Check account data")
        self.diagnose_button.set_tooltip_text("Shows which fields TorBox sends for your account (no key, email or names), so it can be copied into a bug report.")
        self.diagnose_button.connect("clicked", lambda *_: self.on_diagnose() if callable(self.on_diagnose) else None)
        heading.append(self.diagnose_button)
        self.refresh_button = Gtk.Button(label="Refresh")
        self.refresh_button.connect("clicked", self._refresh_clicked)
        heading.append(self.refresh_button); column.append(heading)
        self.status = Gtk.Label(label="Account details are unavailable until refreshed.", xalign=0, wrap=True)
        self.status.add_css_class("dim-label"); column.append(self.status)

        # Two equal panels that stack when the window is narrow.
        panels = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=14,
                             row_spacing=14, min_children_per_line=1, max_children_per_line=2, valign=Gtk.Align.START)
        panels.append(self._build_card())
        self.details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        self.details.add_css_class("account-card"); self.details.set_size_request(340, -1)
        panels.append(self.details)
        column.append(panels)
        # Heading and panels share one centred width so their edges line up.
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(Adw.Clamp(maximum_size=940, tightening_threshold=940, child=column)); self.append(scroll)
        self.update(None, [])

    # ---- card ----------------------------------------------------------------------------
    @staticmethod
    def _label(text="", *classes, xalign=0.0, hexpand=False, wrap=False):
        label = Gtk.Label(label=text, xalign=xalign, hexpand=hexpand, wrap=wrap)
        for name in classes: label.add_css_class(name)
        return label

    @staticmethod
    def _help(tooltip: str) -> Gtk.Image:
        image = Gtk.Image.new_from_icon_name("dialog-question-symbolic"); image.set_pixel_size(13)
        image.set_tooltip_text(tooltip); image.add_css_class("account-help"); return image

    def _row(self, title: str, value: Gtk.Widget, help_text: str | None = None) -> Gtk.Box:
        row = Gtk.Box(spacing=6)
        row.append(self._label(title, "account-row-title"))
        if help_text: row.append(self._help(help_text))
        spacer = Gtk.Box(hexpand=True); row.append(spacer); row.append(value)
        return row

    def _build_card(self) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.add_css_class("account-card"); card.set_size_request(340, -1)
        self.email = self._label("", "account-email", xalign=0.5, hexpand=True); card.append(self.email)

        self.copy_button = Gtk.Button(); self.copy_button.add_css_class("flat"); self.copy_button.add_css_class("account-copy")
        content = Gtk.Box(spacing=6)
        self.copy_label = Gtk.Label(label="Copy"); content.append(self.copy_label)
        content.append(Gtk.Image.new_from_icon_name("edit-copy-symbolic")); self.copy_button.set_child(content)
        self.copy_button.connect("clicked", self._copy_referral)
        card.append(Gtk.Separator()); card.append(self._row("Referral Link", self.copy_button))

        self.total_downloaded = self._label("—", "account-accent")
        card.append(Gtk.Separator()); card.append(self._row("Total Downloaded", self.total_downloaded))

        self.airlock_percent = self._label("—", "account-accent")
        card.append(Gtk.Separator())
        card.append(self._row("AirLocked Data", self.airlock_percent,
                              "Items kept in permanent AirLock storage, out of your plan's AirLock allowance. "
                              "Calculated from your items marked as AirLocked."))
        amounts = Gtk.Box(spacing=6)
        self.airlock_used = self._label("—", "account-big"); amounts.append(self.airlock_used)
        self.airlock_limit = self._label("", "account-muted"); amounts.append(self.airlock_limit)
        amounts.set_valign(Gtk.Align.BASELINE); card.append(amounts)
        self.dots = DotBar(); card.append(self.dots)

        self.usage_total = self._label("—", "account-accent")
        card.append(Gtk.Separator())
        usage_row = self._row("30 Day Usage", self.usage_total, "Data used over the last 30 days.")
        self.usage_title = usage_row.get_first_child(); self.usage_help = self.usage_title.get_next_sibling()
        card.append(usage_row)
        self.chart = UsageChart()
        overlay = Gtk.Overlay(); overlay.set_child(self.chart)
        self.chart_note = self._label("", "account-caption", xalign=0.5, wrap=True)
        self.chart_note.set_halign(Gtk.Align.CENTER); self.chart_note.set_valign(Gtk.Align.CENTER)
        self.chart_note.set_justify(Gtk.Justification.CENTER); self.chart_note.set_margin_start(50)
        overlay.add_overlay(self.chart_note); card.append(overlay)
        self.chart_caption = self._label("Grouped by week", "account-caption", xalign=0.5, hexpand=True)
        self.chart_caption.set_wrap(True); self.chart_caption.set_justify(Gtk.Justification.CENTER); card.append(self.chart_caption)
        return card

    def _copy_referral(self, *_):
        if not self._referral_url: return
        ok = copy_text(self.copy_button, self._referral_url)
        self.copy_label.set_text("Copied" if ok else "Copy failed"); GLib.timeout_add(1800, self._reset_copy_label)

    def _reset_copy_label(self):
        self.copy_label.set_text("Copy"); return False

    def _update_card(self, user, downloads) -> None:
        self.email.set_text(_get(user, "email") or "TorBox account")
        # referral
        self._referral_url = referral_link(_get(user, "referral_code"))
        self.copy_button.set_sensitive(bool(self._referral_url))
        self.copy_button.set_tooltip_text(self._referral_url or "TorBox did not return a referral code for this account.")
        # totals
        total = _get(user, "total_downloaded")
        self.total_downloaded.set_text(f"{total:,}" if isinstance(total, int) else "—")
        # AirLock
        plan = _get(user, "plan")
        limit = airlock_limit(plan if isinstance(plan, int) else 0)
        used = airlock_used(downloads)
        if user is None:
            self.airlock_percent.set_text("—"); self.airlock_used.set_text("—"); self.airlock_limit.set_text(""); self.dots.set_filled(0)
        elif limit <= 0:
            self.airlock_percent.set_text("Not in plan"); self.airlock_used.set_text(format_size(used))
            self.airlock_limit.set_text("AirLock is not included in your plan"); self.dots.set_filled(0)
        else:
            self.airlock_percent.set_text(f"{airlock_percent(used, limit):.1f}% used")
            self.airlock_used.set_text(format_size(used)); self.airlock_limit.set_text(f"of {format_size(limit)}")
            count = sum(1 for d in downloads if getattr(d, "status_group", None) == StatusGroup.AIRLOCKED)
            self.airlock_used.set_tooltip_text(f"Estimated: sum of the {count} item(s) your library marks as AirLocked. TorBox’s own counter may differ.")
            self.dots.set_filled(airlock_dots(used, limit))
        # 30-day usage
        points = usage_points_from_stats(_get(user, "download_stats")) if user is not None else []
        estimated = False
        if not points and user is not None:      # TorBox sent no usage figures: estimate from the items added in the window
            points = library_usage_points(downloads); estimated = bool(points)
        weeks = weekly_totals(points) if points else []
        self.usage_title.set_text("Added in last 30 days" if estimated else "30 Day Usage")
        self.usage_help.set_tooltip_text("Total size of items added to your library. This is not data you transferred."
                                         if estimated else "Data used over the last 30 days.")
        self.chart.set_points(weeks)
        if weeks:
            self.usage_total.set_text(format_size(window_total(points))); self.chart_note.set_text("")
            self.usage_total.set_tooltip_text("Estimated: total size of the items added to your library in the last 30 days." if estimated else None)
            self.chart_caption.set_text("Estimated from items added in the last 30 days · Grouped by week" if estimated else "Grouped by week")
        else:
            self.usage_total.set_text("—"); self.usage_total.set_tooltip_text(None); self.chart_caption.set_text("Grouped by week")
            self.chart_note.set_text("No downloads in your library to chart yet.")

    # ---- page ----------------------------------------------------------------------------
    def _refresh_clicked(self, *_):
        if callable(self.on_refresh):
            self.on_refresh()

    def set_diagnose_callback(self, callback) -> None:
        self.on_diagnose = callback

    def set_refresh_callback(self, callback) -> None:
        """Replace the callback used by the Refresh button."""
        self.on_refresh = callback

    def update(self, user, downloads) -> None:
        downloads = list(downloads or [])
        self._update_card(user, downloads)
        while (child := self.details.get_first_child()) is not None:
            self.details.remove(child)
        plan_value = _get(user, "plan", "plan_name", "subscription")
        if isinstance(plan_value, int):
            plan = PLAN_NAMES.get(plan_value, f"Plan {plan_value}")
        else:
            plan = _text(plan_value)
        expiry = _get(user, "premium_expires_at", "expires_at", "expiry", "expiration", "subscription_expires_at")
        active_count = sum(1 for d in downloads if bool(_get(d, "active", "is_active")))
        total_slots = _get(user, "total_slots")
        groups = [
            ("Plan", [
                ("Plan", plan),
                ("Subscribed", _text(_get(user, "is_subscribed"))),
                ("Plan expiry", _text(expiry)),
                ("Long-term storage", _text(_get(user, "long_term_storage"))),
            ]),
            ("Slots", [
                ("Active downloads", f"{active_count} / {len(downloads)}" if downloads else "0 (no downloads loaded)"),
                ("Active slots", _text(_get(user, "active_slots"))),
                ("Total slot capacity", _text(total_slots) if total_slots else "Not reported by TorBox"),
                ("Extra concurrent slots", _text(_get(user, "additional_concurrent_slots"))),
            ]),
            ("Lifetime", [
                ("Lifetime data downloaded", _bytes(_get(user, "total_bytes_downloaded"))),
                ("Lifetime data uploaded", _bytes(_get(user, "total_bytes_uploaded"))),
                ("Torrent downloads", _text(_get(user, "torrents_downloaded"))),
                ("Web downloads", _text(_get(user, "web_downloads_downloaded"))),
                ("Usenet downloads", _text(_get(user, "usenet_downloads_downloaded"))),
            ]),
        ]
        for index, (title, fields) in enumerate(groups):
            if index: self.details.append(Gtk.Separator())
            self.details.append(self._label(title, "account-email"))
            for label, value in fields:
                row = Gtk.Box(spacing=12)
                name = Gtk.Label(label=label, xalign=0, hexpand=True); name.add_css_class("dim-label")
                val = Gtk.Label(label=value, xalign=1, wrap=True); val.set_selectable(True)
                row.append(name); row.append(val); self.details.append(row)
        if user is None:
            self.status.set_text("Account details unavailable. Connect and refresh to load account data.")
        else:
            self.status.set_text("Account information provided by TorBox. Fields not supplied by the API are shown as unavailable.")

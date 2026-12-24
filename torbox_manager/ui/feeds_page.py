"""User-controlled RSS reader page. Refresh is always explicitly initiated."""
from __future__ import annotations
import threading
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
from ..rss import FeedStore, fetch_feed


class FeedsPage(Gtk.Box):
    def __init__(self, store: FeedStore | None = None, on_report=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.store = store or FeedStore()
        self.on_report = on_report
        self.set_margin_top(24); self.set_margin_bottom(20); self.set_margin_start(24); self.set_margin_end(24)
        title = Gtk.Label(label="RSS Feeds", xalign=0); title.add_css_class("library-title"); self.append(title)
        note = Gtk.Label(label="Feeds are optional and stored in your private user config. Refresh only fetches and displays entries; it never downloads linked content.", wrap=True, xalign=0)
        note.add_css_class("download-meta"); self.append(note)
        row = Gtk.Box(spacing=8)
        self.url_entry = Gtk.Entry(placeholder_text="https://example.org/feed.xml", hexpand=True)
        self.url_entry.connect("activate", lambda *_: self._add())
        self.add_button = Gtk.Button(label="Add feed"); self.add_button.add_css_class("suggested-action"); self.add_button.connect("clicked", lambda *_: self._add())
        row.append(self.url_entry); row.append(self.add_button); self.append(row)
        controls = Gtk.Box(spacing=8)
        self.refresh_button = Gtk.Button(label="Refresh feeds"); self.refresh_button.connect("clicked", lambda *_: self.refresh())
        controls.append(self.refresh_button)
        self.status = Gtk.Label(label="Add a feed URL to begin.", xalign=0, hexpand=True, wrap=True); controls.append(self.status)
        self.append(controls)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        scroll = Gtk.ScrolledWindow(vexpand=True); scroll.set_child(self.list_box); self.append(scroll)
        self._refresh_list()

    def _add(self):
        try:
            self.store.add(self.url_entry.get_text())
        except (ValueError, OSError) as exc:
            self.status.set_text(str(exc)); return
        self.url_entry.set_text(""); self.status.set_text("Feed added. Choose Refresh feeds to load entries."); self._refresh_list()

    def _refresh_list(self):
        child = self.list_box.get_first_child()
        while child:
            nxt = child.get_next_sibling(); self.list_box.remove(child); child = nxt
        if not self.store.urls:
            self.list_box.append(Gtk.Label(label="No feeds yet", xalign=0)); return
        for url in self.store.urls:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            top = Gtk.Box(spacing=8)
            heading = Gtk.Label(label=url, xalign=0, hexpand=True, wrap=True); heading.add_css_class("title"); top.append(heading)
            remove = Gtk.Button(label="Remove"); remove.connect("clicked", lambda _b, target=url: self._remove(target)); top.append(remove)
            card.append(top)
            entries = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            entries.set_margin_start(12)
            card.append(entries)
            setattr(card, "_entries_box", entries)
            self.list_box.append(card)

    def _remove(self, url):
        try: self.store.remove(url)
        except OSError as exc: self.status.set_text(f"Could not save feed list: {exc}"); return
        self.status.set_text("Feed removed."); self._refresh_list()

    def refresh(self):
        if not self.store.urls:
            self.status.set_text("Add at least one feed first."); return
        self.refresh_button.set_sensitive(False); self.status.set_text("Fetching feeds…")
        urls = list(self.store.urls)
        def work():
            results = []
            for url in urls:
                try: results.append((url, fetch_feed(url), ""))
                except Exception as exc: results.append((url, [], str(exc)[:240]))
            GLib.idle_add(self._show_results, results)
        threading.Thread(target=work, daemon=True, name="rss-fetch").start()

    def _show_results(self, results):
        self.refresh_button.set_sensitive(True)
        cards = {getattr(box, "_feed_url", None): box for box in []}
        # Rebuild in current configured order, so removals during a request are safe.
        self._refresh_list()
        children = []; child = self.list_box.get_first_child()
        while child: children.append(child); child = child.get_next_sibling()
        errors = 0
        by_url = {url: (entries, error) for url, entries, error in results}
        for card, url in zip(children, self.store.urls):
            entries_box = card._entries_box
            entries, error = by_url.get(url, ([], "Removed"))
            if error:
                errors += 1
                entries_box.append(Gtk.Label(label=f"Could not load: {error}", xalign=0, wrap=True))
                continue
            if not entries:
                entries_box.append(Gtk.Label(label="No recent entries.", xalign=0)); continue
            for entry in entries:
                article = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                label = Gtk.Label(label=entry.title, xalign=0, wrap=True); label.add_css_class("title"); article.append(label)
                if entry.published:
                    date = Gtk.Label(label=entry.published, xalign=0); date.add_css_class("count"); article.append(date)
                if entry.summary:
                    summary = Gtk.Label(label=entry.summary, xalign=0, wrap=True, selectable=True); summary.add_css_class("download-meta"); article.append(summary)
                if entry.link:
                    link = Gtk.LinkButton(uri=entry.link, label="Open article"); link.set_halign(Gtk.Align.START); article.append(link)
                entries_box.append(article)
        succeeded = len(results) - errors
        self.status.set_text(f"Updated {succeeded} feed(s)" + (f"; {errors} failed" if errors else "") + ".")
        return False

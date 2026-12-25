## Unreleased

- Changing the API key no longer signs you out until a new one is accepted; Cancel goes back.\n- Fixed filters staying ticked after being cleared.\n- Sign-in uses one Connect button and your accent colour; clearer usage and Active labels.\n- Sidebar status filters now have icons; empty statuses are dimmed.
- The sign-in screen now has minimise, maximise and close buttons.
- Account page now uses two aligned panels and follows the chosen accent colour.
- Added a Live transfers panel to Overview with per-download progress and speeds.
- Separated TorBox cloud and this-PC speeds; speed graphs now sample once a second.
- Stalled and retrying downloads no longer show an old speed.

## 0.9.0 — Public beta preparation

- Prepared the source tree for a public, Linux-first GPL-3.0 community release.
- Added GPL-3.0 license text, contribution guidance, security policy, code of conduct, issue templates, pull-request template, and CI workflow.
- Added a release checklist covering credential review, live-account verification, Linux packaging, and GitHub repository protections.
- Documented current account-feature coverage: referral-link copying is already present; transaction history remains planned; API-key regeneration stays in TorBox account settings because the documented endpoint requires a temporary website session token.
- No claim of new TorBox API functionality or live-account verification is made by this release-preparation snapshot.

## 0.8.0 — Workspace redesign

**Visual system and navigation**
- Refined graphite surfaces, warm amber default accent, stronger hierarchy, consistent panel/card styling, and retained selectable dark/light/system themes and accent colours.
- Added a searchable Ctrl+K command palette for navigation and common actions.
- Added Ctrl+B sidebar visibility toggle and persisted sidebar visibility.
- Added persistent last-opened page and library grid/list preference.

**Library and transfers**
- Added right-click download actions for pause/resume, rename, Airlock and delete (delete remains confirmation-gated).
- Kept both compact list and visual grid modes; existing search, filters, sorting, details and bulk actions remain intact.
- Added a live transfer overview with aggregate throughput, active/queued counts and a rolling speed graph. Existing per-transfer progress, speed, ETA, retry, pause/resume and cancel controls remain.

**Preferences and workflow**
- Reorganized preferences into Downloads, Network and refresh, Appearance, Notifications and privacy, and Integrations sections.
- Documented keyboard shortcuts in Preferences: Ctrl+K, Ctrl+N, Ctrl+B, Ctrl+, , Ctrl+A, F2, Delete and Esc.
- Existing toast notifications, drag-and-drop add flow, loading/empty states, account usage insights and responsive details layout are retained.

**Validation**
- Python compilation passed. Offline test suite: 258 passed, 8 skipped, 32 subtests passed.
- GTK visual launch could not be verified in this build environment because PyGObject/GTK bindings are not installed.

# Changelog

## 0.7.0
- Added a visual Overview dashboard with library statistics, type breakdowns and recent activity.
- Added an optional grid view to the existing Library; the compact list remains available.
- Added a live download/upload speed monitor to the header.
- Added a recent activity timeline for TorBox lifecycle and local transfer events.
- Added Dark, Light and System appearance modes plus five accent colour choices.


## 0.6.6 — Bulk library actions and metadata editing

- Added bulk ZIP downloads: selected ready items are queued as individual ZIP files in one chosen folder, with ID-prefixed filenames to avoid collisions.
- Added expiry countdowns to library rows and the details panel when TorBox supplies `expires_at`.
- Added tag editing for torrent, Usenet and web downloads using the existing edit endpoints; queued items remain excluded.
- Added F2 rename, Delete for selected items, Ctrl+A select all and Esc to exit selection mode.
- Added bulk Airlock toggle and bulk ZIP-link copying.
- Fixed Airlock row redraws after optimistic state changes and on rollback after a failed request.
- Fixed the queue-order test to account for intentionally concurrent requests; added tag API validation tests.
- Validation: 256 unit tests pass. Eight tests are skipped because optional GTK/Xvfb or desktop utilities are unavailable in this environment; the real GTK UI smoke test could not be executed here.


## Unreleased — ZIP download reliability

- Added: check boxes in selection mode and a Select all / Deselect all button. Select all covers the downloads shown by the current search and filters; hidden ones are unchecked.
- Added: rename a torrent, Usenet or web download from its details panel (saved to TorBox; not available while queued). Tests in `tests/test_rename.py`.

- Fixed: a TorBox error answered with HTTP 200 JSON (or an HTML page) could be saved as a "completed" `.zip`. ZIP transfers now reject JSON/text responses and show TorBox's own error text.
- Fixed: ZIP downloads bypassed the hardened link resolver. They now use it first (`TorBoxClient.resolve_transfer_link`) and only fall back to the browser-style permalink when TorBox returned a successful but unusable URL. Real API errors (plan limit, not cached, bad key) are no longer masked.
- Transfer errors from TorBox (HTTP 400/403/404 with a JSON body) now show the API's `detail` instead of "HTTP 400" or "link expired". Such errors fail immediately instead of being retried; bare 401/403/410 from the CDN are still retried with a fresh link. `BAD_TOKEN`/`NO_AUTH` bodies trigger the re-login flow. Error text is capped and stripped of URLs and tokens.
- Fixed: the first poll was not forced fresh when the machine had been up for less than 3 minutes (`monotonic()` compared against 0).
- Added `tests/test_zip_flow.py` (14 tests, mutation-checked).
- Transfers page: transfers waiting for a download slot now say so ("Waiting for a free slot · 2 of 2 downloads active · #2 in line") instead of a bare "Queued", and the text updates as slots free up. New `TransferManager.queue_status()`.
- Transfers page: failed transfers show their error in red (selectable, with the full text in a tooltip) and the button reads "Retry" instead of "Resume".
- Added `tests/test_transfer_queue.py` (7 tests).
- Download-link errors now say why TorBox's URL was refused (embeds your API key, embedded credentials, not http(s), ...) instead of "[redacted URL]"; the URL and key are never printed.
- Player: the child process is now reaped (no zombies), a quick non-zero exit shows a toast with the exit code, "Starting player…" confirms the launch, and the "player not found" message explains the Flatpak sandbox case.
- Sign-in: polling for approval now survives dropped connections, timeouts, rate limits and 5xx errors (retries with backoff, gives up after 6 consecutive failures and names the cause). A failed or cancelled sign-in no longer leaves a dead code and link on screen. The sign-in client now sends a TorBoxManager User-Agent.
- Startup/refresh speed: `get_downloads` now runs its 7 list requests concurrently (max 4 at once, fixed result order, first failure in that order is raised without waiting for the rest). Typically about 3-4x faster on a normal connection.
- The library shows "Loading your library…" with a spinner until the first poll answers or fails, instead of "No downloads yet".
- Added `tests/test_parallel_load.py` (5 tests).
- Sign-in polling now uses a fresh connection for every request (`Connection: close`) with shorter timeouts (6 s connect / 12 s read). A pooled keep-alive connection silently dropped by a router, VPN or proxy made the next POST fail or hang, and requests never retries POSTs. Retries start sooner (5 s, 10 s, 20 s...), give up after 5 failures, and the sign-in page shows "Having trouble reaching TorBox (Timeout) — retrying (2/5). Your code is still valid." instead of looking frozen.
- Added `tools/check_connection.py`: a standalone diagnostic (DNS, IPv4/IPv6, API, sign-in poll on a reused vs fresh connection) that says where the connection to TorBox breaks. Sends no API key.
- **Fixed: nothing could be copied.** GTK 4's `Gdk.Clipboard` has no `set_text()` (a GTK 3 habit), so every copy raised `AttributeError` before anything reached the clipboard. Affected: Copy link, Copy code on the sign-in page, Copy diagnostics, Copy magnet, and the new referral Copy. All now use `ui/clipboard.copy_text()` (content-provider based), verified by a real round trip under Xvfb (`tests/test_clipboard.py`), plus a static test that forbids the old call.
- Account page redesigned as a TorBox-style card: email, referral link with Copy, Total Downloaded, AirLocked Data (used / plan allowance, % and 24-dot bar, computed from your items flagged AirLocked; allowances Essential 300 GB, Standard 500 GB, Pro 1 TB), and a 30 Day Usage line chart grouped by week. The previous detail list moved into an expandable "Plan and account details". The chart draws when the account data contains daily usage; otherwise it says so. New `account_stats.py` (+12 tests), `ui/account_widgets.py`.
- **Fixed: the video player never worked.** mpv only accepts `--force-media-title=<title>`; the app passed the title as a separate argument, so mpv printed "option requires parameter" and exited at once, for every link. The mocked tests pinned the wrong form; a new test runs the real mpv (headless, against a local server) with exactly the app's arguments. mpv now also receives the link as a one-entry playlist on stdin, so a signed link never appears in the process list (`ps`).
- **Links that contain your API key** are still refused by default, but Play, Copy link and Open now ask instead of just failing: "Cancel / Allow this time / Always allow". "Always allow" is also a switch in Preferences (off by default); it applies to downloads too. The error text never contains the key. (`TorBoxError.key_in_link`, `TorBoxClient.allow_key_links`, `Settings.allow_key_links`.) End-to-end test through the real window: `tests/play_flow_check.py`.
- **Packaging.** `build-deb.sh` now installs the logo at every size (16-512 px + SVG), declares `adwaita-icon-theme` and `librsvg2-common` (symbolic icons did not render without the SVG loader), refreshes icon/desktop caches, and ships docs. New `build-appimage.sh` builds a self-contained AppImage (own Python, GTK 4, libadwaita, icons; relative library paths so nothing leaks into programs it starts). Tested: installed via apt and ran; AppImage ran with the host's GTK/GLib/libadwaita/typelibs/Python bindings hidden.
- Logo/icons: icon theme tree `data/icons/hicolor/` with PNGs; the app registers its own icon search path and default icon name, sets its program name, and an AppImage adds its launcher entry + icons under `~/.local/share` on start (`--integrate`, `--remove-integration`, `TORBOX_MANAGER_NO_INTEGRATION=1`). `--version` added.
- Fixed: two icons the UI uses (`view-filter-symbolic`, `preferences-system-performance-symbolic`) do not exist in Adwaita 46 and showed as broken-image placeholders; the app now ships light-fill fallbacks.
- Programs the app starts (browser/file manager via `ui/launch.open_uri`, `secret-tool`, the video player) get the user's original environment (`hostenv.py`), so an AppImage's private variables cannot break them.
- 30 Day Usage: when TorBox sends no usage figures, the card now estimates it as the total size of the items added to your library in the last 30 days (grouped by week, labelled "Estimated"). "Check account data" also lists the 30-day totals by date field (created_at / cached_at / updated_at) so the one matching torbox.app's figure can be identified.
- Usage chart is drawn as a smooth monotone curve (no overshoot below zero) with torbox.app-style axis steps (0-100 GB in 20 GB steps).
- Account page: "Check account data" button. Runs a read-only check in the app (field names/types/sizes only: no key, email, names or links) and shows it in a dialog with Copy. It reports the fields TorBox sends in `user/me`, what the per-item `airlocked` flag looks like on your items, and whether a few candidate stats endpoints exist, to wire the 30-day usage chart and AirLock figure to TorBox's own numbers. (`account_probe.py`, 6 tests.) The AirLock figure is labelled as an estimate.
- Added `tools/probe_account.py`: read-only; shows which fields TorBox returns for your account (names/types only, never key/email/strings), to wire the 30-day chart to real data.
- Copy link: the toast now says honestly when the clipboard could not be reached, and always offers a "Show link" button that opens the link in a selectable dialog with a Copy button.

## Unreleased

- Work around a reproducible GTK4/X11 startup crash with IBus by selecting GTK's simple input context before PyGObject is imported. Preserve other explicit input modules and provide `TORBOX_MANAGER_USE_SYSTEM_IM=1` to opt out.
- Added offline tests for the input-method configuration behavior.
- Added an opt-in RSS/Atom reader with private local feed storage, manual refresh, bounded responses, and no automatic downloads.
- Added explicitly enabled HTTPS lifecycle webhooks for completed, failed, and stalled TorBox downloads. Payloads are field-whitelisted; endpoint configuration is stored privately and delivery runs off the GTK main thread.
- Player launch now checks executable availability and gives a more actionable error when the configured player is missing.
- Library details now move below the download list when the content area narrows; the pane can shrink in either arrangement.
- Added confirmed Add to Airlock / Remove from Airlock controls using TorBox's documented edit endpoints for torrents, Usenet and web downloads.
- Native Arr download-client compatibility, built-in playback, self-update, and WebDAV mutation remain unimplemented; see README for technical constraints.

## 0.6.5 — Added timestamps in the library

- Library rows and download details now show the TorBox `created_at` value as `Added` in the user's local time zone.
- Added aliases and tests for available added-time fields. The timestamp describes the download item, not an individual file within it.

## 0.6.4 — Download-link response compatibility

- Fixed playback and download link resolution for TorBox responses that provide URL fields at the top level, use alternate URL field names, or return a plain-text URL.
- Accepts a validated HTTPS/HTTP URL from a 307 `Location` response without following that redirect in the API session; API-key-bearing links remain rejected.
- Added offline regression tests for response shapes and redirect handling. No live account was used to verify the reported case.

## 0.6.3 — TorBox account integration settings

- Added account settings for CDN selection, Google Drive folder ID, OneDrive save path, Pixeldrain/1Fichier/Gofile API keys, webhook URL and enablement, and WebDAV flatten/explorer preferences.
- Settings load from and save to TorBox, so they are stored with the account and available to TorBox clients. CDN regions come from TorBox's public speed-test endpoint.
- Provider keys and webhook URLs are treated as write-only in the UI, are not copied into local settings, and can be removed with an explicit control. Blank fields preserve existing values.
- Added offline tests for settings API calls, request validation, error redaction and CDN discovery. No live TorBox account was used for settings mutation checks.

## 0.6.2 — Library dashboard controls and TorBox tools

- Added Library sort choices for name, size, dates, progress, ratio, transfer speeds and ETA, with missing values kept after available values. Added combined type/status filters and a manual refresh control.
- Added magnet-to-torrent conversion through TorBox's public endpoint and local torrent-to-magnet conversion. The local conversion does not upload the torrent file.
- Added confirmed TorBox Usenet provider details retrieval, with credential-like fields masked by default. TorBox documents that the first account-details request may create a Usenet account.
- Added TorBox speed-test and status links, plus a clearly labeled link to the third-party torrent health checker.
- Added API and UI regression coverage. GTK bindings, a live TorBox account, and live third-party sites were unavailable for this release's verification.

## 0.6.1 — Third-party integrations

- Expanded Tools into a service dashboard for Sonarr, Radarr, Prowlarr, Plex and Jellyfin, with explicit configuration, read-only connection checks and supported scan/list actions.
- Sonarr/Radarr can queue a completed-download scan for a path visible to the Arr server. The UI explains that TorBox interoperability still uses the documented RDTClient/qBittorrent-compatible bridge.
- Prowlarr can list configured indexers but is not presented as a TorBox connector. Plex can refresh a configured section; Jellyfin can request a library scan. These actions do not transfer or expose TorBox cloud files.
- Added per-service Secret Service/private-file credentials, private endpoint profiles, URL validation, bounded requests, redirect blocking, and offline tests. No automatic hooks are enabled.
- GTK runtime and live third-party servers were unavailable for this release's verification.

## 0.6.0 — Account, Automations, Tools and WebDAV

- Replaced the Automations and Tools sidebar placeholders with working pages. Local automations are opt-in, disabled by default, active only while the app is open, and never delete TorBox items.
- Added an account page for plan/subscription, expiry, active downloads, extra concurrent slots, and API-provided lifetime byte/download totals; unavailable values remain explicitly unknown.
- Added read-only in-app WebDAV browsing and GIO/GVfs DAVS mounting with the existing TorBox API key (username `torbox`), with no TorBox account password collection.
- Added connectivity diagnostics, TorBox status and speed-test links, account-model and automation-settings regression tests, and documentation of data boundaries and live-test limitations.
- Updated implementation has not been live-tested against a TorBox account or an installed GVfs WebDAV backend.

## Unreleased — TorBox sign-in, bulk controls and advanced add options

- Added TorBox device-code sign-in: browser approval, code copy/display, cancellable polling and secure token storage through the existing key store; manual API-key entry remains as a fallback.
- Added selectable library rows with bulk pause, resume and confirmed delete for actions supported by each selected item.
- Added optional add name, torrent seeding preference (auto/seed/do not seed), and NZB/web password fields, routed to the documented API fields.
- Added device-auth/API/action regression tests and updated the API notes and README.

## 0.5.1 — Phase 5 review fixes, add-downloads, first real UI run

Found by actually launching the GTK UI (Xvfb) and probing the downloader. The library list crashed on the first
download it tried to display, in this release's predecessors (Phase 3 and later), so none of the UI had ever run.

**Crashes and data-path bugs**
- Library: `Gtk.ListBox` has no `reorder_child` (GTK 4), so the list could never render a download. Rows now use a sort function and update in place.
- Downloader: network errors were swallowed by `except OSError` (`requests` exceptions are `OSError`s), so a dropped connection failed the transfer instead of retrying/resuming. Progress now resets the retry budget.
- Downloader: file names were cut to 240 *characters*, but Linux allows 255 *bytes*; long Japanese/Chinese/Korean titles crashed `enqueue()`. Names are now cut to 200 bytes, keeping the extension.
- Downloader: finishing used `os.link()` only, which fails on exFAT/FAT and many network or FUSE mounts, after the whole file was downloaded. A safe exclusive-create + rename fallback was added; finished files now follow the umask instead of staying `0600`.
- Downloader: cancelling a paused or failed transfer did nothing (and left its `.part` file). Fixed.
- Downloader: `Accept-Encoding: identity` is sent so byte counts match; CDN redirects are followed safely (https, public hosts, max 3) instead of failing outright.
- Downloader: TorBox errors are shown instead of a generic message; temporary ones are retried; a rejected key during a transfer returns you to the login screen.
- Downloader: state file is written on state changes only (it was fsynced about 4 times per second per transfer).
- Settings: the window edited a private copy, so notification and interval changes did nothing until restart. The app and window now share one object; poller restarts only if intervals changed and no longer reads a private attribute.

**UI**
- Transfers is a real page (sidebar entry) with progress %, speed, ETA, Open folder and Clear finished; rows update in place instead of being rebuilt 4 times a second.
- Details panel: files are paged (25 at a time); the panel is no longer rebuilt on every poll.
- Pause/resume/delete disable their buttons while running and trigger an immediate refresh (`Poller.refresh_now`, rate-limited to one poll per 2 s).
- Folder chooser keeps a reference (it could vanish); first choice is remembered; Preferences stays open and explains invalid input; absolute player paths with spaces work.
- Toasts for confirmations; banner/toast text no longer interprets `&` and `<` as markup.
- Disabled placeholder sidebar entries instead of dead buttons; version label reads the package version; User-Agent matches it.

**New (the Phase 4 "add" half that was missing)**
- Add dialog, drag-and-drop, Ctrl+N; magnets, hashes, `.torrent`, `.nzb`, NZB and web links; "only if cached", "add to queue", cache hint.
- Desktop integration: `MimeType` handler for `magnet:`, `.torrent`, `.nzb`; `torbox-manager "magnet:…"` adds to the running app; `packaging/install-local.sh`.
- Notification clicks open the download; unfinished transfers are offered for resuming on start.

**Tests**: 26 → 72 offline tests plus a 36-check headless GTK smoke test. Every fix above was mutation-checked: re-introducing the bug makes a test fail.

## 0.5.0 — Phase 4 controls and Phase 5 actions/transfers

- Added supported TorBox pause, resume, delete and torrent reannounce actions.
- Added on-demand API link resolution for torrent, Usenet and web downloads; copy/open/download/play per file and ZIP download actions.
- Added a GTK-independent resumable downloader with ranged HTTP requests, retry/link re-resolution, pause/resume/cancel, safe unique filenames, `.part` files and token-free private queue persistence.
- Added external player argv construction without a shell, configurable settings UI, completion/failure/stall notifications, first-poll suppression and duplicate-event handling.
- Added official endpoint/security notes, offline tests and a Flatpak manifest draft.
- Hardened API error messages and returned-link checks against API-key leakage.
- Verified 26 offline unit tests. GTK UI launch and live-account verification were unavailable in the sandbox.

## 0.3.0 — Phase 3 library

Searchable, sortable download library with status/type filters and a per-download detail panel.

## 0.2.0 — Phase 2 account integration

Official API client, normalized download models, polling, onboarding and key storage.

## 0.8.2
- Make the Library grid responsive to the actual available width. Cards now reflow into one or more columns as the window is resized, with a minimum practical card width and a capped maximum column count.
- Allow a single-column layout in narrow windows and prevent card minimum-width styling from forcing horizontal overflow.

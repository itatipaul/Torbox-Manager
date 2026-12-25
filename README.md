# TorBox Manager

Unofficial native Linux desktop client for [TorBox](https://torbox.app). Not affiliated with TorBox.

> **Public beta / GPL-3.0.** This project is community-developed and is not an official TorBox application. Review [known limitations](#known-limitations) and [release verification](RELEASE_CHECKLIST.md) before relying on it.

## Project status

The project is being prepared for a public Linux-first release. Contributions, bug reports, and feature requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before participating.

## Screenshots

<img width="1920" height="1044" alt="image" src="https://github.com/user-attachments/assets/160e93d2-6bfa-4780-9788-087ae8bd7fd7" />

<img width="1920" height="997" alt="image" src="https://github.com/user-attachments/assets/cb3186fc-d557-475e-b300-bcd996af5587" />

<img width="1920" height="995" alt="image" src="https://github.com/user-attachments/assets/ce23c311-8e74-4409-baf5-2bb80d5acda0" />

<img width="1920" height="992" alt="image" src="https://github.com/user-attachments/assets/45ddb532-ba15-4dc6-a30e-f28de245fb7f" />

<img width="1920" height="994" alt="image" src="https://github.com/user-attachments/assets/fd45e050-441b-4ac7-b5d1-e8895dd2ba44" />

<img width="1920" height="999" alt="image" src="https://github.com/user-attachments/assets/8384e79c-5a4a-416d-bcbd-f7c4bcb208e0" />


## Run

```sh
python3 -m pip install --user .
python3 -m torbox_manager --demo      # fake data, no network
python3 -m torbox_manager             # connect with your TorBox API key
python3 -m torbox_manager "magnet:?xt=urn:btih:…"  # add a magnet (or a .torrent/.nzb path) and open the app
```

System packages: Python 3.11+, GTK 4, libadwaita, PyGObject **and its cairo bridge** (`python3-gi-cairo` on Debian/Ubuntu; it draws the speed graph). `secret-tool`/Secret Service is optional; without it the API key is stored in a user-only (`0600`) config file. Set `TORBOX_API_KEY` to use an environment-provided key for a single run. `mpv` is optional (used by "Play"). WebDAV mounting needs GVfs with a DAVS backend (commonly `gvfs-backends` on Debian/Ubuntu); the rest of the app works without it.

For a GTK4/X11 startup crash observed with IBus, the app selects GTK's built-in simple input context when `GTK_IM_MODULE` is unset or selects IBus. Other explicitly selected input-method modules are preserved. To opt out and use the desktop's system input-method configuration unchanged, launch with `TORBOX_MANAGER_USE_SYSTEM_IM=1` (for example, `TORBOX_MANAGER_USE_SYSTEM_IM=1 python3 -m torbox_manager`). The simple context may not provide all input-method features used for complex text entry.

To make magnet links and `.torrent`/`.nzb` files open in the app, run `packaging/install-local.sh --set-default` once.

## What it does

- **Overview dashboard**: library totals, active/ready/attention counts, a visual breakdown by download type and recent activity. The dashboard is the landing page. A Live transfers panel lists active TorBox cloud and this-PC downloads with progress and speed, shows the combined speeds with cloud and this-PC split out, and says when nothing is downloading. The Active card counts TorBox cloud items only.
- **Library**: torrents, Usenet and web downloads with search, configurable sorting, combined type/status filters, a manual refresh button, a details panel, and multi-select bulk pause/resume/delete, ZIP downloads, Airlock changes and link copying. You can also rename downloads, edit tags, see expiry countdowns, and use F2 / Delete / Ctrl+A / Esc shortcuts. Each download shows its TorBox added time in local time when available. Rows and the details panel update in place on every poll, so selection, scrolling and paging survive refreshes. Large torrents show their files 25 at a time. The sidebar filters by status with an icon for each one; empty statuses are dimmed.
- **Add downloads** (Ctrl+N, the **+** button, drag-and-drop, or a magnet/file opened from the desktop): magnet links, bare info hashes, `.torrent` / `.nzb` files, NZB links and web links; several at once, one per line. Optional name, torrent seeding preference, NZB/web password, "only if cached" and "add to queue". A cache hint shows how many pasted torrents are already cached. Failed lines stay in the box so you can fix and retry.
- **Controls**: pause, resume, reannounce and delete (only where TorBox supports them), rename, plus Add to Airlock / Remove from Airlock for ready items. Airlock actions require confirmation; TorBox enforces the account's plan and remaining Airlock space.
- **Get your files**: copy link, open, play with the configured external player, download a file or a ZIP. The app checks that the player is installed and reports an actionable error if it is missing. The built-in downloader resumes interrupted transfers, retries dropped connections and expired links, and writes `.part` files that become the final file only when complete (also on filesystems without hard links, such as exFAT or network mounts).
- **Transfers page**: live progress, speed and ETA, pause/resume/cancel, open folder, clear finished. Unfinished transfers are offered for resuming the next time you start.
- **Notifications** when a download finishes, fails or stalls; clicking one opens that download.
- **RSS feeds**: add/remove RSS or Atom URLs and manually refresh recent entries. Feeds are stored in a private local file; refresh only reads feed text and never automatically downloads linked content.
- **Optional lifecycle webhooks**: enable in Preferences to send completion, failure and stalled event metadata (download name, ID, type and state) to a configured HTTPS endpoint. Disabled by default; URL is stored in a private local file.
- **Account**: plan name/status, expiry, active items, extra slots and documented lifetime download/upload totals. Unknown capacity or usage fields are labelled unavailable; the page does not infer monthly quota. The card and the details sit in two panels that follow your accent colour. When TorBox sends no usage figures, the chart is labelled “Added in last 30 days” and estimated from library item sizes; it is not data you transferred.
- **Automations**: opt-in local rules to resume supported inactive torrent/Usenet items and/or queue a ZIP download when an item becomes ready. Rules run only while the app is open, are off by default, and never delete TorBox items.
- **Tools**: edit TorBox account integration settings for CDN selection, Google Drive, OneDrive, Pixeldrain, 1Fichier, Gofile, webhooks and WebDAV. Settings load from and save to your TorBox account, so TorBox clients share them. Provider API keys and webhook URLs are never shown after retrieval or stored in this app; leave secret fields blank to keep them. Also convert magnet links to `.torrent` files through TorBox, convert `.torrent` files to magnet links locally, view TorBox Usenet provider details, and open TorBox's speed-test page and a clearly identified third-party torrent health checker. Optional Sonarr/Radarr API checks and completed-download scans, Prowlarr API/indexer listing, and explicit Plex/Jellyfin library refresh actions are available after configuration.
- **Integrations**: Sonarr and Radarr still require the documented third-party RDTClient bridge configured as a qBittorrent-compatible download client; the manager is not a native TorBox download client. Arr scan paths and Plex/Jellyfin libraries must already be visible to those servers. Prowlarr listing does not create a TorBox indexer. No integration runs automatically or makes cloud files locally visible.
- **WebDAV**: mount and browse `https://webdav.torbox.app` via GIO/GVfs; authentication uses username `torbox` and the saved API key. The app does not ask for your TorBox email/password and provides no upload/delete controls.
- **Preferences**: refresh intervals, download folder, concurrent transfers, player command, notifications, Dark/Light/System appearance and five accent colours. Changes apply immediately.
- **Visual library and activity**: optional grid/poster-style cards alongside the compact list, live download/upload rate monitor in the header, and a session-local timeline for lifecycle and local-transfer events.
- **Sign in with TorBox**: approve access in the browser with a short device code. The app never asks for your TorBox password; pasting an API key remains available as a fallback. To switch accounts, click “API key”: you stay signed in until a different key is accepted, and Cancel goes back. Connecting a different key pauses active downloads.

## Privacy and security

Only TorBox services (API, WebDAV and the CDN links it returns), plus external services you configure and links you explicitly open, are contacted. No telemetry and no self-updater.

- The API key is stored in the Secret Service (or a private `0600` file), never shown in messages, never logged and never written to transfer state. TorBox's link endpoint takes the key as a `token` query parameter, so request URLs are built inside the API client and scrubbed from every error.
- Warning/error diagnostics are written to `~/.local/state/torbox-manager/torbox-manager.log` (private `0600` file, private `0700` directory, 2 MB rotation with three backups). Download-link failures record TorBox's HTTP status, error code and sanitized detail; API keys, request URLs and signed CDN URLs are not logged.
- The downloader uses its **own** HTTP session: the key is never sent to the CDN. Resolved links are used immediately and never stored.
- CDN redirects are followed at most 3 times, only to public `https://` hosts (never plain http, credentials in the URL, `localhost`, or private/loopback/link-local addresses). A DNS name that later resolves to a private address is not detected.
- File names from TorBox are reduced to one safe path component and cut to 200 UTF-8 bytes. Existing files are never overwritten.
- The player command must be one executable (a name, or an absolute path to an executable file); it is launched without a shell.
- RSS fetches and enabled webhooks reject non-public DNS answers and do not follow redirects. DNS is validated before connection but not pinned to the checked address; use feed URLs and webhook endpoints you trust.
- Lifecycle webhooks send only when enabled and never include API credentials or CDN URLs. They do send download name/state metadata to the configured third-party endpoint.
- Airlock keeps supported items outside the normal inactivity-retention window while they remain in Airlock. Removing an item returns it to normal retention, so the UI asks for confirmation and warns that its inactivity period may already be partly elapsed. Airlock does not protect against DMCA or server-side purges.
- Links shown on screen never include query strings (they may contain tokens).
- WebDAV credentials are passed to GVfs only for the TorBox DAVS mount and are not written to app settings or transfer state. The app's browser exposes navigation and file opening, not mutation controls.
- Third-party integration API keys/tokens are stored separately in Secret Service or in service-specific `0600` files under the private configuration directory. Service URLs and non-secret scan/section settings are in a private `0600` profile file. API requests have timeouts, block redirects, and never put credentials in URLs. Configured servers may be remote; use HTTPS over untrusted networks.

See [docs/API_NOTES.md](docs/API_NOTES.md) for endpoints and what has and has not been verified.

## Verification

```sh
python3 -m compileall -q torbox_manager tests
python3 -m unittest discover -s tests -v         # offline tests; GTK smoke wrapper skips if bindings are missing
xvfb-run -a python3 tests/ui_smoke.py            # the GTK smoke test on its own
```

The unit tests run offline against local HTTP servers. `tests/ui_smoke.py` drives the real GTK widgets headlessly (Xvfb): library rendering, selection and paging across polls, controls, the Transfers page, account usage, WebDAV and automation/tools navigation, TorBox integration settings and secret masking, Library sort/filter/refresh controls and all five service integration cards, the Add dialog, Preferences, magnet hand-over and notification targets. It is skipped automatically when GTK 4, libadwaita or `xvfb-run` are missing.

**Not verified:** no real TorBox account was used to test account-setting updates, download creation, cache checks, device-code sign-in or API-key WebDAV auth. No RDTClient/Arr stack, Plex/Jellyfin server or live WebDAV mount was used. Visual design was not reviewed on a real desktop, and desktop notifications and the portal file chooser need a real session bus. GTK/GVfs runtime bindings were unavailable in the build sandbox.

## Packaging

`packaging/io.github.torboxmanager.desktop` registers the app as a handler for `magnet:` links, `.torrent` and `.nzb` files. A draft Flatpak manifest is in `packaging/flatpak/` (not release-buildable until Python dependencies and the Hatchling build backend are pinned and vendored). Its only filesystem permission is `xdg-download`; everything else goes through the file-chooser portal. mpv is not bundled, so "Play" needs a host player outside the sandbox.

## Known limitations

- **Transaction history:** not yet available in the desktop UI. TorBox documents `GET /v1/api/user/transactions`; it is tracked for a future release.
- **Referral program:** the Account page already displays and copies the referral link when TorBox returns a referral code. Detailed reward/earnings information is not shown unless TorBox exposes those fields to the API.
- **API-key regeneration:** not available inside the app. TorBox documents that its token-refresh endpoint requires both the current API key and a temporary website `session_token`. Use [TorBox account settings](https://torbox.app/settings) to refresh the key; the app will never ask for your TorBox password or scrape browser storage.
Still not implemented: a native TorBox Arr download-client plugin, a TorBox-specific Prowlarr indexer, built-in media player, self-update, and WebDAV upload/delete. A TorBox-specific Prowlarr indexer is not a direct fit because TorBox is a download/storage service, not a searchable indexer; a native Arr adapter would also need a safe local materialization/import path because cloud files are not automatically present on the Arr server. WebDAV remains deliberately read-only, and requires the host GVfs DAVS backend; the app does not install system packages for you. These integrations and live TorBox behavior still need testing on a real desktop/account.

## Packages: .deb and AppImage

Both are built from this source tree. The logo (green rounded square with a download arrow, `torbox_manager/data/icons/`) is
included at every standard size so the taskbar, dock, menu and Alt-Tab show it. To use your own logo, replace
`torbox_manager/data/icons/hicolor/scalable/apps/io.github.torboxmanager.svg` and regenerate the PNGs:

```sh
for n in 16 22 24 32 48 64 128 256 512; do
  rsvg-convert -w $n -h $n torbox_manager/data/icons/hicolor/scalable/apps/io.github.torboxmanager.svg \
    -o torbox_manager/data/icons/hicolor/${n}x${n}/apps/io.github.torboxmanager.png
done
```

### .deb (Debian, Ubuntu, Mint, Pop!_OS...)

```sh
./build-deb.sh                      # -> dist/torbox-manager_<version>_all.deb
sudo apt install ./dist/torbox-manager_*_all.deb     # apt installs the dependencies; plain `dpkg -i` does not
```

### AppImage (any recent x86_64 Linux)

```sh
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 python3-requests \
     adwaita-icon-theme librsvg2-common shared-mime-info patchelf squashfs-tools desktop-file-utils curl rsync
./build-appimage.sh                 # -> dist/TorBox_Manager-<version>-x86_64.AppImage
chmod +x dist/TorBox_Manager-*.AppImage && ./dist/TorBox_Manager-*.AppImage
```

- Build on the **oldest** distribution you want to support. An AppImage runs only where the system C library is at least as new as
  the one it was built on (built on Ubuntu 24.04 = needs glibc 2.39: Ubuntu 24.04+, Debian 13+, Fedora 40+...).
- On start the AppImage adds a launcher entry and the logo under `~/.local/share` (that is how docks find the logo; nothing outside your
  home directory is touched). It keeps the entry pointing at the AppImage if you move it.
  Turn it off with `TORBOX_MANAGER_NO_INTEGRATION=1`, or run `./TorBox_Manager-*.AppImage --remove-integration` (also removes the entries);
  `--integrate` adds them back.
- On systems without FUSE 2, run with `--appimage-extract-and-run`.
- Optional helpers use the host system (not bundled): `mpv` (player), `libsecret-tools` (keyring).

## Workspace shortcuts

- `Ctrl+K` — open the command palette (search pages and common actions)
- `Ctrl+N` — add downloads
- `Ctrl+B` — show or hide the sidebar
- `Ctrl+,` — open Preferences
- `Ctrl+A` — select all visible library items (when the library is active)
- `F2` — rename the selected download
- `Delete` — delete selected library items (confirmation required)
- `Esc` — leave library selection mode

The app remembers the last page, library grid/list mode and sidebar visibility. Right-click a library item in either view for quick actions. The Transfers page includes an aggregate live-throughput graph alongside per-transfer progress and ETA.

TorBox does not provide poster artwork or a complete media metadata catalogue through the data this client currently consumes. The grid therefore uses download-type artwork and real download metadata rather than fabricating movie/series posters. Account usage charts are labelled as estimated when they are calculated from library items instead of account-provided usage statistics.

## Community and license

TorBox Manager is distributed under the **GNU General Public License v3.0**. See [LICENSE](LICENSE) for the complete terms. See [CONTRIBUTING.md](CONTRIBUTING.md) for development and pull-request guidance, [SECURITY.md](SECURITY.md) for vulnerability reporting, and [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) for public-release verification.

# TorBox API notes (verified 2026-12-12)

Source: TorBox's live OpenAPI 3.1 document at <https://api.torbox.app/openapi.json> and the official API reference pages linked below. The app uses the official public API host only.

## Sign in with TorBox

The onboarding screen uses TorBox's documented device-code flow; the app never asks for or handles the user's TorBox password. It calls unauthenticated `GET /v1/api/user/auth/device/start?app=TorBoxManager`, shows the returned `code`, and opens `verification_url_complete` (or `verification_url`) in the browser. It polls `POST /v1/api/user/auth/device/token` with `{"device_code":"…"}` at the returned interval until `DEVICE_CODE_NOT_USED` stops and `data.access_token` is returned. `expires_in` bounds the polling period. The returned token is validated with `user/me`, then stored by the existing `KeyStore` (Secret Service when available, otherwise a `0600` file). TorBox states this token is the user's API key and does not expire; resetting the key revokes it. Manual API-key entry remains available as a fallback.

Official references: [authentication and device flow](https://api-docs.torbox.app/docs/authentication), [start device authorization](https://api-docs.torbox.app/operations/start_device_code_authorization_process), [redeem device code](https://api-docs.torbox.app/operations/get_token_from_device_code_process).

## Request download links

All three link operations are `GET` and accept an API key as the **`token` query parameter**, not only the normal Authorization header. The optional `redirect` parameter defaults to `false`; TorBox documents `redirect=true` as the mode that redirects to the CDN. The client requests `redirect=true` on demand, disables automatic redirects, validates the returned CDN `Location`, and then uses that short-lived link for the user's requested action. It does not persist or follow the redirect in the API session. A guarded JSON/plain-text fallback remains for servers that return an alternate successful response shape; unexpected non-URL values are surfaced only after key and URL redaction.

| Resource | Endpoint | Required ID query | Optional file/ZIP query |
| --- | --- | --- | --- |
| Torrent | `/v1/api/torrents/requestdl` | `torrent_id` | `file_id`, `zip_link` |
| Usenet | `/v1/api/usenet/requestdl` | `usenet_id` | `file_id`, `zip_link` |
| Web download | `/v1/api/webdl/requestdl` | `web_id` | `file_id`, `zip_link` |

`file_id` defaults to zero in the current OpenAPI schema; the implementation omits it for a ZIP request and sends `zip_link=true`. `zip_link` takes precedence when both are present. TorBox documents HTTP 307 as the temporary redirect response; the client does not follow redirects with its API session and validates `Location` before use.

Official references: [torrent link](https://api-docs.torbox.app/operations/request_torrent_download_link), [Usenet link](https://api-docs.torbox.app/operations/request_usenet_download_link), [web link](https://api-docs.torbox.app/operations/request_web_download_link).

## Added timestamps

The official [combined download list](https://api-docs.torbox.app/operations/get_download_list) sorts download records by `created_at`, newest first. The UI displays that item-level timestamp as `Added` in local time when TorBox supplies it. It is the download's creation time, not a separate timestamp for each file inside a torrent or archive.

## Security handling

The request URL is constructed by `requests` using separate `params`; the key is never interpolated into logs or user-facing messages. Exceptions from the request operation are replaced with generic text, and API error details are scrubbed for the key and URLs. Resolved CDN URLs are short-lived and should not be persisted; transfer state stores only resource IDs and local paths. The downloader uses a separate session without the API key. It follows at most 3 CDN redirects, only to public `https://` hosts (see `default_redirect_ok`), never to plain http, URLs with credentials, `localhost` or private/loopback/link-local addresses.

## Phase 4 controls

Control operations use JSON POST bodies and the normal Authorization Bearer header: `/torrents/controltorrent` (`torrent_id`), `/usenet/controlusenetdownload` (`usenet_id`), and `/webdl/controlwebdownload` (`webdl_id`). The schema documents pause/resume/delete for torrents and Usenet, while web downloads support delete only. Torrent additionally supports reannounce.

### Airlock

Airlock toggles use the official edit endpoints with a minimal JSON body containing only the item ID and `airlocked: true|false`: `PUT /v1/api/torrents/edittorrent` (`torrent_id`), `PUT /v1/api/usenet/editusenetdownload` (`usenet_download_id`), and `PUT /v1/api/webdl/editwebdownload` (`webdl_id`). The client sends no name, tags, or hash fields, and does not retry these mutations. Details exposes Add/Remove only for ready items or items already classified Airlocked. Both actions ask for confirmation; adding may be rejected if the user's plan has no Airlock allowance or the remaining space is insufficient. Removing returns the file to normal inactivity retention; that countdown can already be partly elapsed.

Rename uses the same three edit endpoints with only the item ID and `name`, so tags and hashes are not changed. Queued items have no Rename button. Not yet verified against a live account.

Official references: [Edit Torrent Item](https://api-docs.torbox.app/operations/edit_torrent_item), [Edit Usenet Item](https://api-docs.torbox.app/operations/edit_usenet_item), [Edit Web Download Item](https://api-docs.torbox.app/operations/edit_web_download_item), and [TorBox AirLock](https://support.torbox.app/en/articles/15417147-torbox-airlock).

## Adding downloads (Phase 5.1)

Cross-checked against the official TorBox SDKs and API reference pages (the OpenAPI document itself was not reachable from the build environment, and no live account was used):

| Action | Endpoint | Body | Response `data` |
| --- | --- | --- | --- |
| Add torrent | `POST /v1/api/torrents/createtorrent` | multipart: `magnet` **or** `file`; optional `name`, `seed` (1 auto, 2 seed, 3 don't seed), `as_queued`, `add_only_if_cached` | `torrent_id`, `name`, `hash`, or `queued_id` when queued |
| Add NZB | `POST /v1/api/usenet/createusenetdownload` | multipart: `link` **or** `file`; optional `name`, `password`, `as_queued`, `add_only_if_cached` | `usenetdownload_id`, `hash`, or `queued_id` |
| Add web link | `POST /v1/api/webdl/createwebdownload` | multipart: `link`; optional `name`, `password`, `as_queued`, `add_only_if_cached` | `webdownload_id` |
| Cache check | `GET /v1/api/torrents/checkcached?hash=a,b&format=list` | none | list of hashes/objects (an object keyed by hash is also accepted) |

The client always sends multipart form data (even without a file) using the normal Authorization header, never retries these POSTs (a retry could add a duplicate), validates input before sending (magnet/hash format, `.torrent` must look bencoded, `.nzb` must contain `<nzb`, 10 MB upload cap, http(s) links without embedded credentials) and parses responses tolerantly: unknown shapes yield an unnamed result instead of an error. The Add dialog exposes optional name, seed preference, and password controls; name applies to each submitted item, seed is sent only for torrents, and password only for NZB/web items. Empty options are omitted.

**Live-account verification still needed:** no real account was used to test create requests or cache-check behavior. Official reference pages document the option names and values above, but a live run remains useful to validate account/plan-specific behavior and request compatibility.


## Phase 6 — Account, automations, tools and WebDAV

### Account data

The account page refreshes through `GET /v1/api/user/me?settings=true&download_stats=true`. The documented response includes `plan` (0 Free, 1 Essential, 2 Pro, 3 Standard), `is_subscribed`, `premium_expires_at`, `total_downloaded`, `total_bytes_downloaded`, `total_bytes_uploaded`, `torrents_downloaded`, `web_downloads_downloaded`, `usenet_downloads_downloaded`, `additional_concurrent_slots` and `long_term_storage`. It renders lifetime totals as lifetime data and does not fabricate monthly quotas or a total slot capacity; fields not returned are shown as unavailable. Active downloads are counted from the currently loaded library.

Official reference: [Get user data](https://api-docs.torbox.app/operations/get_user_data).

### WebDAV

The WebDAV page mounts `davs://webdav.torbox.app/` through GIO/GVfs. TorBox's documented API-key method uses username `torbox` and the API key as the DAV password. The app supplies the already-connected key to the mount operation in memory; it does not request or persist the TorBox email/password or a second copy of the API key. Browsing supports directory listing, navigation and opening a file with the desktop default handler; the app offers no write, upload or delete controls. A host GVfs DAVS/WebDAV backend is required (often packaged as `gvfs-backends`). TorBox says WebDAV reflects changes on an approximately 15-minute refresh cycle; tag folders may appear depending on account settings. A support note has a client-specific deletion caveat, so the in-app browser deliberately stays non-mutating.

Official references: [TorBox WebDAV](https://support.torbox.app/en/articles/14662867-torbox-webdav), [WebDAV over Cyberduck](https://support.torbox.app/en/articles/9917933-how-to-access-torbox-webdav-over-cyberduck), [API changelog](https://api-docs.torbox.app/docs/changelog).

### Automations and Tools

Automations are local polling rules, disabled by default and active only while this app is running: auto-resume eligible inactive torrents/Usenet, and optionally queue one ZIP transfer when a download becomes ready. Neither rule deletes a remote item. Auto-download uses the configured local Download folder and persists deduplication markers in the private settings file. Tools provides an API account connectivity check, the [TorBox status page](https://status.torbox.app/) and the [TorBox speed test](https://www.torbox.app/speedtest). The diagnostic copy action excludes API keys and CDN URLs.

**Live verification pending:** account totals and DAVS credentials were not tested against a real account, and the GIO mount path could not be run in this environment because PyGObject/GVfs were unavailable.

### Conversion, Usenet provider and external tools

Magnet-to-torrent conversion uses the unauthenticated `POST /v1/api/torrents/magnettofile` endpoint. The app sends the magnet only to this TorBox conversion endpoint; it does not add a download to the account. Returned data is checked as torrent metainfo and limited to 10 MiB before the user chooses where to save it. Torrent-to-magnet conversion is local: the app parses the `.torrent` file, calculates its v1 or v2 info-hash, and adds any tracker URLs without uploading the file.

The Usenet details action calls `GET /v1/api/usenet/provider/connection` and `GET /v1/api/usenet/provider/account`. The account endpoint requires the API key, and TorBox says the first request may create a Usenet account. The dialog requires confirmation before making that request and masks fields identified as credentials until the user chooses to reveal them. TorBox lists Usenet as a Pro feature; the app displays the returned service response rather than estimating or inventing account fields.

The speed-test control opens TorBox's [speed-test page](https://www.torbox.app/speedtest); it does not run a native benchmark. The torrent health checker opens the third-party [TorBox Tools checker](https://torboxtools.midnightignite.me/), which is not operated by TorBox or this app. The status control opens [TorBox status](https://status.torbox.app/).

Official references: [Magnet to file](https://api-docs.torbox.app/operations/magnet_to_file), [Usenet account details](https://api-docs.torbox.app/operations/get_news_server_account), and [Usenet connection information](https://api-docs.torbox.app/operations/get_news_server_connection_information).


## TorBox account integration preferences (0.6.3)

### Account settings API

The Tools page loads settings with authenticated `GET /v1/api/user/me?settings=true` and saves them with authenticated `PUT /v1/api/user/settings/editsettings`. The editor limits updates to `cdn_selection`, `google_drive_folder_id`, `onedrive_save_path`, `pixeldrain_api_key`, `onefichier_api_key`, `gofile_api_key`, `webhook_url`, `webhook_notifications`, `webdav_flatten`, and `webdav_use_folder_view`. It sends these selected fields only and does not include the unrelated `dashboard_filter` object, which the API requires in full when changed.

CDN choices are populated from the unauthenticated `GET /v1/api/speedtest` response (`data[].region`). The UI offers the recommended Auto choice plus current region identifiers. OneDrive paths must start with `/` and cannot end in `/`; an empty path selects the root folder. The API key fields and webhook URL are treated as write-only by this app: retrieved values are reduced to a saved/not-saved indicator, blank fields are omitted from updates, and removal requires an explicit checkbox. These credentials are not written to local settings. The user submits changes with the Save button; TorBox stores them on the account for use by other TorBox clients.

Official references: [Get user data](https://api-docs.torbox.app/operations/get_user_data), [Edit user settings](https://api-docs.torbox.app/operations/edit_user_settings), [Get speed-test files](https://api-docs.torbox.app/operations/get_speedtest_files), [TorBox CDN guide](https://support.torbox.app/en/articles/10199645-torbox-cdn-hyperdrive), and [TorBox WebDAV settings](https://support.torbox.app/en/articles/14662867-torbox-webdav).

**Live verification pending:** no account was used to test settings retrieval, CDN selection values, provider credential changes, or WebDAV preference updates.

## Optional service integrations (0.6.1)

These are explicitly configured third-party API calls, not automatic TorBox webhooks or native TorBox plugins. URLs, scan paths and section IDs are persisted in `integrations.json` (0600); API credentials are stored per service in Secret Service or service-specific private `0600` files. Calls use short timeouts, token headers (not query strings), and do not follow redirects. No third-party integrations are tested against live servers by the offline suite.

| Service | Read-only connection check | Explicit action | Boundary |
| --- | --- | --- | --- |
| Sonarr | `GET /api/v3/system/status`, `X-Api-Key` | `POST /api/v3/command` with `{"name":"DownloadedEpisodesScan","path":"…"}` | Requires the path as seen by the Sonarr server. TorBox documents RDTClient as the qBittorrent-compatible bridge; the manager is not a native Arr download client. |
| Radarr | `GET /api/v3/system/status`, `X-Api-Key` | `POST /api/v3/command` with `{"name":"DownloadedMoviesScan","path":"…"}` | Requires path visible to Radarr, extracted/importable media, and the RDTClient bridge for TorBox download-client interoperability. |
| Prowlarr | `GET /api/v1/system/status`, `X-Api-Key` | `GET /api/v1/indexer` and show a concise inventory | Prowlarr is not a TorBox indexer/download client; no TorBox-specific connector is claimed. |
| Plex | `GET /identity`, `X-Plex-Token` | `POST /library/sections/{sectionId}/refresh` | Refreshes one user-configured numeric section; media must already be visible to Plex. |
| Jellyfin | `GET /System/Info`, `X-Emby-Token` | `POST /Library/Refresh` | Requests a server-wide scan; media must already be visible to Jellyfin. |

Connection tests are read-only. Scan/refresh actions are manual and only invoked by the user. Arr scans do not create a completed download, extract a ZIP or supply an import path; Plex/Jellyfin scans do not make remote TorBox storage locally visible. Service behavior may vary by installed version/reverse-proxy configuration.

Official API/source references: [TorBox RDTClient setup guide](https://support.torbox.app/en/articles/10167535-how-to-setup-rdtclient-with-torbox-docker), [Sonarr API](https://sonarr.tv/docs/api/), [Radarr API](https://radarr.video/docs/api/), [Prowlarr API](https://prowlarr.com/docs/api/), [Prowlarr OpenAPI](https://raw.githubusercontent.com/Prowlarr/Prowlarr/develop/src/Prowlarr.Api.V1/openapi.json), [Plex PMS API](https://developer.plex.tv/pms/), and [Jellyfin API](https://api.jellyfin.org/).

## Local RSS/Atom reader and lifecycle webhooks

RSS/Atom feed URLs are user-added, stored in a private local configuration file, and fetched only on explicit refresh. Responses have bounded size/time, redirects are refused, and entity declarations are rejected. Feed article links are exposed only for HTTP(S); opening them is a separate user action. The host is checked for public DNS answers before fetching, but the resolved address is not pinned to the HTTP connection.

Lifecycle webhooks are disabled by default and configured separately from TorBox account settings. When enabled, the client sends HTTPS POST JSON for TorBox download `completed`, `failed`, or `stalled` transitions, with only event name and download ID/type/name/state. It blocks redirects, rejects non-public DNS results before sending, and uses bounded request timeouts. DNS addresses are not pinned through the HTTP connection. No webhook is sent by tests or unless the user enables it in Preferences.

Neither feature adds a TorBox search indexer or native Arr download-client API. TorBox is a cloud download/storage endpoint; Arr requires actual files on paths accessible to its own server. A native adapter would need an explicit cloud-to-local download/extraction/import design and compatibility testing against real Sonarr/Radarr versions. A TorBox-specific Prowlarr indexer is not applicable without a searchable TorBox release catalog.

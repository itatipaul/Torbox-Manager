"""Small official TorBox REST API client; no secrets are logged."""
from __future__ import annotations
from typing import Any
import logging, re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlencode, urlsplit
import requests
from . import __version__
from .models import AddResult, Download, DownloadKind, UserInfo, normalize_download, normalize_user
from .validation import clean_download_name, validate_magnet, validate_nzb_bytes, validate_torrent_bytes, validate_web_link

BASE_URL = "https://api.torbox.app/v1/api"
LIST_WORKERS = 4   # concurrent list requests: ~4x faster first load, still gentle on TorBox rate limits
logger = logging.getLogger(__name__)
INTEGRATION_SETTING_KEYS = (
    "cdn_selection", "google_drive_folder_id", "onedrive_save_path",
    "pixeldrain_api_key", "onefichier_api_key", "gofile_api_key",
    "webhook_url", "webhook_notifications", "webdav_flatten", "webdav_use_folder_view",
)
INTEGRATION_SECRET_KEYS = frozenset(("pixeldrain_api_key", "onefichier_api_key", "gofile_api_key", "webhook_url"))
class TorBoxError(Exception):
    def __init__(self, message: str, code: str = "", status: int = 0, retry_after: float | None = None, key_in_link: bool = False):
        super().__init__(message)
        self.code, self.status, self.retry_after = code, status, retry_after
        self.key_in_link = key_in_link      # TorBox's link was refused only because it contains the user's API key
    @property
    def auth_error(self) -> bool: return self.status == 401 or self.code in {"BAD_TOKEN", "NO_AUTH"}
    @property
    def retryable(self) -> bool: return self.status in (429, 500, 502, 503, 504) or self.status == 0

class TorBoxClient:
    def __init__(self, api_key: str, session: requests.Session | None = None, base_url: str = BASE_URL, timeout: float = 20):
        key = api_key.strip()
        if not key: raise ValueError("An API key is required")
        self._api_key = key
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": f"TorBoxManager/{__version__}"})
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.allow_key_links = False     # user preference: accept download links that contain the API key (off by default)
    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = self.session.get(f"{self.base_url}/{path.lstrip('/')}", params=params or {}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise TorBoxError("Could not reach TorBox. Check your connection.", status=0) from exc
        try: body = response.json()
        except ValueError: body = None
        if not response.ok:
            payload = body if isinstance(body, dict) else {}
            error = payload.get("error", "") or ""
            detail = payload.get("detail") or payload.get("message") or f"TorBox returned HTTP {response.status_code}"
            retry = response.headers.get("Retry-After")
            try: retry = float(retry) if retry else None
            except ValueError: retry = None
            safe = re.sub(r"https?://\S+", "[redacted URL]", str(detail).replace(self._api_key, "[redacted]"))
            error = str(error).replace(self._api_key, "[redacted]")
            raise TorBoxError(safe, str(error), response.status_code, retry)
        if isinstance(body, dict) and body.get("success") is False:
            detail = str(body.get("detail") or body.get("error") or "TorBox request failed")
            safe = re.sub(r"https?://\S+", "[redacted URL]", detail.replace(self._api_key, "[redacted]"))
            code = str(body.get("error") or "").replace(self._api_key, "[redacted]")
            raise TorBoxError(safe, code, response.status_code)
        if isinstance(body, dict) and "data" in body: return body["data"]
        return body
    def _all_pages(self, path: str, bypass_cache: bool, extra: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        result, offset, limit = [], 0, 1000
        while True:
            params = {"offset": offset, "limit": limit}
            if bypass_cache: params["bypass_cache"] = "true"
            if extra: params.update(extra)
            page = self._get(path, params)
            if isinstance(page, dict): page = [page]
            if not isinstance(page, list): raise TorBoxError(f"Unexpected list response from {path}")
            result.extend(x for x in page if isinstance(x, dict))
            if len(page) < limit: break
            offset += limit
        return result
    def user_me(self) -> UserInfo:
        data = self._get("user/me", {"settings": "true", "download_stats": "true"})
        if not isinstance(data, dict): raise TorBoxError("Unexpected account response")
        return normalize_user(data)
    def get_integration_settings(self) -> dict[str, Any]:
        """Read supported account integration preferences without returning stored secrets."""
        data = self._get("user/me", {"settings": "true"})
        if not isinstance(data, dict): raise TorBoxError("Unexpected account settings response")
        source = data.get("settings") if isinstance(data.get("settings"), dict) else data
        result: dict[str, Any] = {}
        configured: dict[str, bool] = {}
        for key in INTEGRATION_SETTING_KEYS:
            value = source.get(key)
            if key in INTEGRATION_SECRET_KEYS:
                configured[key] = bool(value)
            else:
                result[key] = value
        result["configured_secrets"] = configured
        return result

    def update_integration_settings(self, changes: dict[str, Any]) -> Any:
        """Update only supported account integration settings; never retry a mutating request."""
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Select at least one integration setting to save")
        unknown = set(changes) - set(INTEGRATION_SETTING_KEYS)
        if unknown: raise ValueError("Unsupported TorBox integration setting")
        payload: dict[str, Any] = {}
        for key, value in changes.items():
            if key in ("webhook_notifications", "webdav_flatten", "webdav_use_folder_view"):
                if not isinstance(value, bool): raise ValueError(f"{key} must be a boolean")
            elif not isinstance(value, str) or len(value) > (4096 if key in INTEGRATION_SECRET_KEYS else 2048):
                raise ValueError(f"Invalid value for {key}")
            payload[key] = value
        try:
            response = self.session.put(f"{self.base_url}/user/settings/editsettings", json=payload, timeout=self.timeout)
        except requests.RequestException:
            raise TorBoxError("Could not save integration settings to TorBox.", status=0) from None
        try: body = response.json()
        except ValueError: body = None
        if not response.ok or (isinstance(body, dict) and body.get("success") is False):
            details = body if isinstance(body, dict) else {}
            detail = str(details.get("detail") or details.get("message") or f"TorBox returned HTTP {response.status_code}")
            detail = detail.replace(self._api_key, "[redacted]")
            for key in INTEGRATION_SECRET_KEYS:
                secret = payload.get(key)
                if secret: detail = detail.replace(secret, "[redacted]")
            detail = re.sub(r"https?://\S+", "[redacted URL]", detail)
            code = str(details.get("error") or "").replace(self._api_key, "[redacted]")
            raise TorBoxError(detail, code, response.status_code)
        # The server may echo submitted settings, including credentials. Callers only need success.
        return True

    def get_cdn_options(self) -> list[dict[str, Any]]:
        """Get current CDN region IDs from TorBox's unauthenticated speed-test route."""
        try:
            response = requests.get(f"{self.base_url}/speedtest", timeout=self.timeout, allow_redirects=False)
            if not response.ok: return []
            body = response.json()
        except (requests.RequestException, ValueError):
            return []
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list): return []
        options = []
        for row in rows:
            if not isinstance(row, dict): continue
            region = row.get("region")
            name = row.get("name")
            if isinstance(region, str) and re.fullmatch(r"[a-z0-9_-]{2,16}", region.casefold()):
                options.append({"id": region.casefold(), "name": str(name)[:80] if name else region.upper(),
                                "closest": bool(row.get("closest"))})
        return options
    def get_downloads(self, bypass_cache: bool = False) -> tuple[list[Download], UserInfo]:
        """All downloads plus the account. The 7 independent requests run concurrently (results keep
        their fixed order: torrents, usenet, web, then queued; the first failure in that order is raised)."""
        specs = (("torrents/mylist", DownloadKind.TORRENT), ("usenet/mylist", DownloadKind.USENET), ("webdl/mylist", DownloadKind.WEB))
        queue_specs = (("torrent", DownloadKind.TORRENT), ("usenet", DownloadKind.USENET), ("webdl", DownloadKind.WEB))
        jobs = [lambda path=path: self._all_pages(path, bypass_cache) for path, _kind in specs]
        jobs += [lambda type_name=type_name: self._all_pages("queued/getqueued", bypass_cache, {"type": type_name}) for type_name, _kind in queue_specs]
        jobs.append(self.user_me)
        pool = ThreadPoolExecutor(max_workers=LIST_WORKERS, thread_name_prefix="torbox-list")
        try:
            futures = [pool.submit(job) for job in jobs]
            results = [future.result() for future in futures]
        finally:
            pool.shutdown(wait=False, cancel_futures=True)   # on an early error, don't wait for the remaining requests
        downloads: list[Download] = []
        for (_path, kind), rows in zip(specs, results[:3]):
            downloads.extend(normalize_download(row, kind) for row in rows)
        for (_type, kind), rows in zip(queue_specs, results[3:6]):
            downloads.extend(normalize_download(row, kind, queued=True) for row in rows)
        user = results[6]
        # The user/me response exposes extra_concurrent_slots, not an authoritative
        # total capacity. Report active count from returned records and leave total unknown.
        user.active_slots = sum(1 for d in downloads if d.active)
        return downloads, user
    def _raise_api_error(self, response: requests.Response, body: Any) -> None:
        payload = body if isinstance(body, dict) else {}
        code = str(payload.get("error") or "")
        detail = str(payload.get("detail") or payload.get("message") or f"TorBox returned HTTP {response.status_code}")
        # Never allow the API key to escape through an error body.
        detail = detail.replace(self._api_key, "[redacted]")
        # Error payloads should never surface request URLs, especially the token query.
        detail = re.sub(r"https?://\S+", "[redacted URL]", detail)
        code = code.replace(self._api_key, "[redacted]")
        retry = response.headers.get("Retry-After")
        try: retry = float(retry) if retry else None
        except ValueError: retry = None
        raise TorBoxError(detail, code, response.status_code, retry)

    def _post_body(self, path: str, payload: dict[str, Any] | None = None, *,
                   fields: dict[str, Any] | None = None, upload: tuple[str, str, bytes] | None = None,
                   timeout: float | None = None) -> Any:
        """POST JSON (payload) or multipart form data (fields/upload). Never retried: it mutates state."""
        kwargs: dict[str, Any] = {"timeout": timeout or self.timeout}
        if fields is not None or upload is not None:
            # Always multipart, even without a file: TorBox's create endpoints take form data.
            parts: dict[str, Any] = {k: (None, self._form_value(v)) for k, v in (fields or {}).items() if v is not None}
            if upload is not None:
                field, filename, data = upload
                parts[field] = (filename, data, "application/octet-stream")
            kwargs["files"] = parts
        else:
            kwargs["json"] = payload or {}
        try:
            response = self.session.post(f"{self.base_url}/{path.lstrip('/')}", **kwargs)
        except requests.RequestException:
            raise TorBoxError("Could not reach TorBox. Check your connection.", status=0) from None
        try: body = response.json()
        except ValueError: body = None
        if not response.ok:
            self._raise_api_error(response, body)
        if isinstance(body, dict) and body.get("success") is False:
            self._raise_api_error(response, body)
        return body

    @staticmethod
    def _form_value(value: Any) -> str:
        if isinstance(value, bool): return "true" if value else "false"
        return str(value)

    def _post(self, path: str, payload: dict[str, Any]) -> Any:
        body = self._post_body(path, payload)
        return body.get("data") if isinstance(body, dict) and "data" in body else body

    def set_download_airlocked(self, kind: DownloadKind | str, download_id: int, airlocked: bool) -> Any:
        """Change only the documented ``airlocked`` field; never retry this mutation."""
        if not isinstance(airlocked, bool): raise ValueError("Airlock state must be a boolean")
        return self._edit_download(kind, download_id, {"airlocked": airlocked})

    def rename_download(self, kind: DownloadKind | str, download_id: int, name: str) -> Any:
        """Change only the item's ``name`` on TorBox; tags and hashes are left alone."""
        return self._edit_download(kind, download_id, {"name": clean_download_name(name)})

    def set_download_tags(self, kind: DownloadKind | str, download_id: int, tags: list[str]) -> Any:
        """Replace an item's tags using the TorBox edit endpoint."""
        if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            raise ValueError("Tags must be a list of strings")
        cleaned = list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))
        if len(cleaned) > 50 or any(len(tag) > 64 for tag in cleaned):
            raise ValueError("Use at most 50 tags, each 64 characters or fewer")
        return self._edit_download(kind, download_id, {"tags": cleaned})

    def _edit_download(self, kind: DownloadKind | str, download_id: int, changes: dict[str, Any]) -> Any:
        kind = DownloadKind(kind)
        try: ident = int(download_id)
        except (TypeError, ValueError): raise ValueError("Download ID must be an integer") from None
        if ident <= 0: raise ValueError("Download ID must be positive")
        routes = {
            DownloadKind.TORRENT: ("torrents/edittorrent", "torrent_id"),
            DownloadKind.USENET: ("usenet/editusenetdownload", "usenet_download_id"),
            DownloadKind.WEB: ("webdl/editwebdownload", "webdl_id"),
        }
        path, id_field = routes[kind]
        try:
            response = self.session.put(f"{self.base_url}/{path}", json={id_field: ident, **changes},
                                        timeout=self.timeout, allow_redirects=False)
        except requests.RequestException:
            raise TorBoxError("Could not reach TorBox. Check your connection.", status=0) from None
        try: body = response.json()
        except ValueError: body = None
        if not response.ok or 300 <= response.status_code < 400 or (isinstance(body, dict) and body.get("success") is False):
            self._raise_api_error(response, body)
        return body.get("data") if isinstance(body, dict) and "data" in body else body

    # ---- adding downloads -------------------------------------------------------------
    _ADD_ID_KEYS = {DownloadKind.TORRENT: "torrent_id", DownloadKind.USENET: "usenetdownload_id", DownloadKind.WEB: "webdownload_id"}

    def _add_result(self, kind: DownloadKind, body: Any) -> AddResult:
        data = body.get("data") if isinstance(body, dict) else None
        data = data if isinstance(data, dict) else {}
        main, queued_id = data.get(self._ADD_ID_KEYS[kind]), data.get("queued_id")
        ident = main if main is not None else queued_id
        detail = str(body.get("detail") or "")[:160] if isinstance(body, dict) else ""
        detail = re.sub(r"https?://\S+", "[link]", detail.replace(self._api_key, "[redacted]"))
        try: ident = int(ident) if ident is not None else None
        except (TypeError, ValueError): ident = None
        return AddResult(kind, ident, str(data.get("name") or ""), queued=main is None and queued_id is not None,
                         cached="cached" in detail.casefold(), detail=detail)

    def _create_fields(self, *, name: str | None, as_queued: bool, only_if_cached: bool, **extra: Any) -> dict[str, Any]:
        fields: dict[str, Any] = dict(extra)
        if name: fields["name"] = name
        if as_queued: fields["as_queued"] = True
        if only_if_cached: fields["add_only_if_cached"] = True
        return fields

    def add_magnet(self, magnet: str, *, name: str | None = None, seed: int | None = None, as_queued: bool = False, only_if_cached: bool = False) -> AddResult:
        fields = self._create_fields(name=name, as_queued=as_queued, only_if_cached=only_if_cached, magnet=validate_magnet(magnet))
        if seed in (1, 2, 3): fields["seed"] = seed
        return self._add_result(DownloadKind.TORRENT, self._post_body("torrents/createtorrent", fields=fields, timeout=60))

    def add_torrent_file(self, filename: str, data: bytes, *, name: str | None = None, seed: int | None = None, as_queued: bool = False, only_if_cached: bool = False) -> AddResult:
        validate_torrent_bytes(data)
        fields = self._create_fields(name=name, as_queued=as_queued, only_if_cached=only_if_cached)
        if seed in (1, 2, 3): fields["seed"] = seed
        return self._add_result(DownloadKind.TORRENT, self._post_body("torrents/createtorrent", fields=fields, upload=("file", filename, data), timeout=60))

    def add_nzb_link(self, link: str, *, name: str | None = None, password: str | None = None, as_queued: bool = False, only_if_cached: bool = False) -> AddResult:
        fields = self._create_fields(name=name, as_queued=as_queued, only_if_cached=only_if_cached, link=validate_web_link(link))
        if password: fields["password"] = password
        return self._add_result(DownloadKind.USENET, self._post_body("usenet/createusenetdownload", fields=fields, timeout=60))

    def add_nzb_file(self, filename: str, data: bytes, *, name: str | None = None, password: str | None = None, as_queued: bool = False, only_if_cached: bool = False) -> AddResult:
        validate_nzb_bytes(data)
        fields = self._create_fields(name=name, as_queued=as_queued, only_if_cached=only_if_cached)
        if password: fields["password"] = password
        return self._add_result(DownloadKind.USENET, self._post_body("usenet/createusenetdownload", fields=fields, upload=("file", filename, data), timeout=60))

    def add_web_link(self, link: str, *, name: str | None = None, password: str | None = None, as_queued: bool = False, only_if_cached: bool = False) -> AddResult:
        fields = self._create_fields(name=name, as_queued=as_queued, only_if_cached=only_if_cached, link=validate_web_link(link))
        if password: fields["password"] = password
        return self._add_result(DownloadKind.WEB, self._post_body("webdl/createwebdownload", fields=fields, timeout=60))

    def check_cached(self, hashes: list[str]) -> set[str]:
        """Return the subset of info-hashes (lowercase hex) that TorBox already has cached."""
        wanted = list(dict.fromkeys(h.lower() for h in hashes if re.fullmatch(r"[0-9a-fA-F]{40}", h or "")))[:100]
        if not wanted: return set()
        data = self._get("torrents/checkcached", {"hash": ",".join(wanted), "format": "list"})
        found: set[str] = set()
        if data is None or data is False: return found
        if isinstance(data, dict):  # {hash: info-or-null}
            found = {str(k).lower() for k, v in data.items() if v}
        elif isinstance(data, list):  # ["hash", ...] or [{"hash": ...}, ...]
            for item in data:
                value = item.get("hash") if isinstance(item, dict) else item
                if isinstance(value, str): found.add(value.lower())
        else:
            raise TorBoxError("Unexpected cache-check response")
        return found & set(wanted)

    def magnet_to_torrent_file(self, magnet: str) -> bytes:
        """Convert a magnet using TorBox's public endpoint (the magnet is sent to TorBox)."""
        magnet = validate_magnet(magnet)
        try:
            response = requests.post(f"{self.base_url}/torrents/magnettofile", json={"magnet": magnet},
                                     timeout=(10, 180), allow_redirects=False,
                                     headers={"Accept": "application/x-bittorrent, application/octet-stream"})
        except requests.RequestException:
            raise TorBoxError("Could not reach TorBox's magnet conversion service.", status=0) from None
        if 300 <= response.status_code < 400:
            raise TorBoxError("TorBox magnet conversion returned a redirect; it was not followed.", status=response.status_code)
        if not response.ok:
            self._raise_api_error(response, None)
        data = response.content
        if len(data) > 10 * 1024 * 1024:
            raise TorBoxError("The converted torrent file is larger than the 10 MB safety limit.")
        try:
            validate_torrent_bytes(data)
        except ValueError:
            raise TorBoxError("TorBox did not return a valid torrent file.") from None
        return data

    def usenet_provider_details(self) -> tuple[Any, Any]:
        """Fetch static server settings and the current-account credentials on explicit user request."""
        connection = self._get("usenet/provider/connection")
        account = self._get("usenet/provider/account")
        return connection, account

    def control_download(self, kind: DownloadKind | str, download_id: int, operation: str) -> Any:
        """Pause/resume/delete where TorBox supports that operation for the type."""
        kind = DownloadKind(kind)
        routes = {
            DownloadKind.TORRENT: ("torrents/controltorrent", "torrent_id", {"pause", "resume", "delete", "reannounce"}),
            DownloadKind.USENET: ("usenet/controlusenetdownload", "usenet_id", {"pause", "resume", "delete"}),
            DownloadKind.WEB: ("webdl/controlwebdownload", "webdl_id", {"delete"}),
        }
        path, id_field, supported = routes[kind]
        if operation not in supported:
            raise ValueError(f"TorBox does not support {operation!r} for {kind.value} downloads")
        return self._post(path, {id_field: int(download_id), "operation": operation})

    def request_download_link(self, kind: DownloadKind | str, download_id: int,
                              file_id: int | None = None, zip_link: bool = False,
                              allow_key_in_url: bool | None = None) -> str:
        """Resolve an ephemeral CDN URL on demand; never cache it or expose request URL errors.

        A link that contains the account's API key is refused unless the user allowed it (`allow_key_in_url`, or
        the client-wide `allow_key_links` preference): anyone who sees such a link can use the account.
        """
        allow_key = self.allow_key_links if allow_key_in_url is None else allow_key_in_url
        kind = DownloadKind(kind)
        routes = {
            DownloadKind.TORRENT: ("torrents/requestdl", "torrent_id"),
            DownloadKind.USENET: ("usenet/requestdl", "usenet_id"),
            DownloadKind.WEB: ("webdl/requestdl", "web_id"),
        }
        path, id_field = routes[kind]
        # Ask TorBox to issue the short-lived CDN redirect directly. Keep automatic
        # redirects disabled so the API session never follows the CDN URL itself.
        params: dict[str, Any] = {"token": self._api_key, id_field: int(download_id), "redirect": "true"}
        if file_id is not None and not zip_link: params["file_id"] = int(file_id)
        if zip_link: params["zip_link"] = "true"
        try:
            response = self.session.get(f"{self.base_url}/{path}", params=params,
                                        timeout=self.timeout, allow_redirects=False)
        except requests.RequestException as exc:
            logger.warning("TorBox download-link request failed (%s)", type(exc).__name__)
            raise TorBoxError("Could not request a download link from TorBox.", status=0) from None
        # TorBox's documented redirect response contains the short-lived CDN URL in Location.
        # Never inspect or format response.url (it includes the API key query).
        if response.status_code in (301, 302, 303, 307, 308):
            link = response.headers.get("Location", "")
            if self._valid_download_url(link, allow_key): return link
            # Some ZIP responses currently return a malformed or non-CDN 307
            # Location. Ask the same endpoint for its JSON URL instead of
            # rejecting an otherwise usable download link outright.
            fallback_params = dict(params)
            fallback_params["redirect"] = "false"
            try:
                response = self.session.get(
                    f"{self.base_url}/{path}",
                    params=fallback_params,
                    timeout=self.timeout,
                    allow_redirects=False,
                )
            except requests.RequestException:
                raise TorBoxError("Could not request a download link from TorBox.", status=0) from None
            if response.status_code in (301, 302, 303, 307, 308):
                link = response.headers.get("Location", "")
                if self._valid_download_url(link, allow_key): return link
                problem = self._url_problem(link)
                logger.warning("TorBox redirected to a refused download URL: status=%d reason=%s", response.status_code, problem)
                raise self._refused_link_error("TorBox redirected to a download URL the app refused", problem, response.status_code)
        try: body = response.json()
        except ValueError: body = None
        if not response.ok or (isinstance(body, dict) and body.get("success") is False):
            payload = body if isinstance(body, dict) else {}
            code = str(payload.get("error") or "").replace(self._api_key, "[redacted]")
            detail = str(payload.get("detail") or payload.get("message") or f"TorBox returned HTTP {response.status_code}")
            detail = detail.replace(self._api_key, "[redacted]")
            detail = re.sub(r"https?://\S+", "[redacted URL]", detail)
            logger.warning("TorBox download-link failure: status=%d code=%s detail=%s",
                           response.status_code, code[:120], detail[:300])
            self._raise_api_error(response, body)
        data = body.get("data", body) if isinstance(body, dict) else body
        link = self._extract_download_url(data)
        if link is None and isinstance(body, dict) and data is not body:
            link = self._extract_download_url(body)
        if link is None and body is None:
            # A few API deployments return a bare URL as text instead of a JSON envelope.
            plain = getattr(response, "text", "")
            if isinstance(plain, str) and plain.strip().startswith(("https://", "http://")):
                link = plain.strip()
        if not self._valid_download_url(link, allow_key):
            if isinstance(link, str) and link.startswith(("http://", "https://")) and not any(ch.isspace() for ch in link):
                problem = self._url_problem(link)
                logger.warning("TorBox returned a refused download URL: status=%d reason=%s", response.status_code, problem)
                raise self._refused_link_error("TorBox returned a download URL the app refused", problem, response.status_code)
            kind_name = type(data).__name__ if data is not None else "missing data"
            detail = ""
            if isinstance(data, str):
                detail = data.strip().replace(self._api_key, "[redacted]")
                detail = detail.replace(unquote(self._api_key), "[redacted]")
                detail = re.sub(r"https?://[^\s\"'<>]+", "[redacted URL]", detail)
                detail = re.sub(r"(?i)([?&][^=&#\s]+)=([^&#\s]*)", r"\1=[redacted]", detail)
                detail = detail[:220]
            if not detail: detail = f"unexpected {kind_name} response"
            logger.warning("TorBox returned an unusable download link: status=%d detail=%s",
                           response.status_code, detail)
            raise TorBoxError(f"TorBox returned an unusable download URL: {detail}",
                              status=response.status_code)
        return link

    def resolve_transfer_link(self, kind: DownloadKind | str, download_id: int,
                              file_id: int | None = None, zip_link: bool = False) -> str:
        """Link resolver for the transfer worker.

        ZIPs go through the same hardened resolver as single files, so real TorBox errors
        (plan limit, not cached, bad key...) surface with their own message instead of being
        saved as a "completed" file. Only when TorBox answered *successfully* but with an
        unusable URL (status < 400) do we fall back to the browser-style permalink.
        """
        try:
            return self.request_download_link(kind, download_id, file_id=file_id, zip_link=zip_link)
        except TorBoxError as exc:
            if not zip_link or exc.auth_error or exc.status == 0 or exc.status >= 400: raise
            return self.download_permalink(kind, download_id, file_id=file_id, zip_link=True)

    def download_permalink(self, kind: DownloadKind | str, download_id: int,
                           file_id: int | None = None, zip_link: bool = False) -> str:
        """Build TorBox's browser-style requestdl permalink.

        The URL is intentionally short-lived and must not be persisted or shown
        in diagnostics. The transfer worker follows TorBox's 307 redirect itself,
        matching the TorBox web dashboard's ZIP-download flow.
        """
        kind = DownloadKind(kind)
        routes = {
            DownloadKind.TORRENT: ("torrents/requestdl", "torrent_id"),
            DownloadKind.USENET: ("usenet/requestdl", "usenet_id"),
            DownloadKind.WEB: ("webdl/requestdl", "web_id"),
        }
        path, id_field = routes[kind]
        params: dict[str, Any] = {
            "token": self._api_key,
            id_field: int(download_id),
            "redirect": "true",
        }
        if file_id is not None and not zip_link:
            params["file_id"] = int(file_id)
        if zip_link:
            params["zip_link"] = "true"
        return f"{self.base_url}/{path}?{urlencode(params)}"

    @staticmethod
    def _extract_download_url(value: Any) -> str | None:
        if isinstance(value, str): return value.strip()
        if isinstance(value, dict):
            for key in ("url", "link", "download_url", "download_link", "cdn_url"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip(): return candidate.strip()
            nested = value.get("data")
            if nested is not None: return TorBoxClient._extract_download_url(nested)
        return None

    KEY_PROBLEM = "it embeds your API key"
    def _refused_link_error(self, prefix: str, problem: str, status: int) -> "TorBoxError":
        key = problem == self.KEY_PROBLEM
        hint = " You can allow these links in Preferences." if key else ""
        return TorBoxError(f"{prefix}: {problem}.{hint}", status=status, key_in_link=key)
    def _url_problem(self, value: Any) -> str:
        """Why _valid_download_url refused `value`, in words. Never includes any part of the URL."""
        if not isinstance(value, str) or not value: return "it was empty"
        if any(ch.isspace() for ch in value): return "it contains whitespace"
        if self._api_key in value or self._api_key in unquote(value): return self.KEY_PROBLEM
        try: parsed = urlsplit(value)
        except ValueError: return "it is malformed"
        if parsed.scheme.casefold() not in ("http", "https"): return "it is not an http(s) URL"
        if not parsed.hostname: return "it has no host"
        if parsed.username is not None or parsed.password is not None: return "it contains embedded credentials"
        return "it failed validation"
    def _valid_download_url(self, value: Any, allow_key: bool = False) -> bool:
        if not isinstance(value, str) or not value or any(ch.isspace() for ch in value): return False
        if not allow_key and (self._api_key in value or self._api_key in unquote(value)): return False
        try:
            parsed = urlsplit(value)
            return (parsed.scheme.casefold() in ("http", "https") and bool(parsed.hostname)
                    and parsed.username is None and parsed.password is None)
        except ValueError:
            return False

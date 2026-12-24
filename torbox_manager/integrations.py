"""Optional local-service integrations for Sonarr, Radarr, Prowlarr, Plex and Jellyfin.

These are explicit API actions, not TorBox-native plugins. Credentials are kept out of
profile JSON; every network request is bounded and redirects are not followed.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass, asdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

from .hostenv import host_env


SERVICE_META = {
    "sonarr": {"label": "Sonarr", "api": "/api/v3", "health": "/system/status", "action": "Scan completed episodes"},
    "radarr": {"label": "Radarr", "api": "/api/v3", "health": "/system/status", "action": "Scan completed movies"},
    "prowlarr": {"label": "Prowlarr", "api": "/api/v1", "health": "/system/status", "action": "List configured indexers"},
    "plex": {"label": "Plex", "api": "", "health": "/identity", "action": "Refresh library section"},
    "jellyfin": {"label": "Jellyfin", "api": "", "health": "/System/Info", "action": "Scan library"},
}


@dataclass
class IntegrationProfile:
    base_url: str = ""
    # Arr services: filesystem path as seen by the Arr server.
    scan_path: str = ""
    # Plex: numeric section ID.
    section_id: str = ""


class IntegrationStore:
    SERVICE = "io.github.torboxmanager.integration"

    def __init__(self, config_path: Path | None = None, secrets_dir: Path | None = None):
        root = Path.home() / ".config" / "torbox-manager"
        self.config_path = config_path or root / "integrations.json"
        self.secrets_dir = secrets_dir or root / "integration-secrets"
        self._profiles: dict[str, IntegrationProfile] = {}
        self.load()

    def load(self) -> None:
        try:
            mode = stat.S_IMODE(self.config_path.stat().st_mode)
            if mode & 0o077:
                self._profiles = {}
                return
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                self._profiles = {}
                return
            result = {}
            for key, value in raw.items():
                if key in SERVICE_META and isinstance(value, dict):
                    result[key] = IntegrationProfile(
                        base_url=str(value.get("base_url", ""))[:500],
                        scan_path=str(value.get("scan_path", ""))[:1000],
                        section_id=str(value.get("section_id", ""))[:32],
                    )
            self._profiles = result
        except (OSError, ValueError, TypeError):
            self._profiles = {}

    def get_profile(self, service: str) -> IntegrationProfile:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        return self._profiles.get(service, IntegrationProfile())

    def save_profile(self, service: str, profile: IntegrationProfile) -> None:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        validate_base_url(profile.base_url)
        self._profiles[service] = IntegrationProfile(
            base_url=profile.base_url.strip().rstrip("/"),
            scan_path=profile.scan_path.strip()[:1000],
            section_id=profile.section_id.strip()[:32],
        )
        self._save()

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.config_path.parent, 0o700)
        except OSError:
            pass
        data = {key: asdict(value) for key, value in self._profiles.items()}
        fd, name = tempfile.mkstemp(prefix="integrations-", dir=self.config_path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out, indent=2)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(name, self.config_path)
            os.chmod(self.config_path, 0o600)
        except Exception:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise

    def _secret_path(self, service: str) -> Path:
        return self.secrets_dir / f"{service}.key"

    @staticmethod
    def _secret_tool(*args: str, input_text: str | None = None):
        return subprocess.run(["secret-tool", *args], input=input_text, capture_output=True,
                              text=True, timeout=5, check=False, env=host_env())

    def get_secret(self, service: str) -> str | None:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        try:
            result = self._secret_tool("lookup", "service", self.SERVICE, "account", service)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        path = self._secret_path(service)
        try:
            if stat.S_IMODE(path.stat().st_mode) & 0o077:
                return None
            return path.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def set_secret(self, service: str, value: str) -> str:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        value = value.strip()
        if not value:
            raise ValueError("Credential cannot be empty")
        try:
            result = self._secret_tool("store", f"--label=TorBox Manager {SERVICE_META[service]['label']} credential",
                                       "service", self.SERVICE, "account", service, input_text=value)
            if result.returncode == 0:
                try:
                    self._secret_path(service).unlink(missing_ok=True)
                except OSError:
                    pass
                return "secret-service"
        except (OSError, subprocess.SubprocessError):
            pass
        self.secrets_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.secrets_dir, 0o700)
        except OSError:
            pass
        path = self._secret_path(service)
        fd, name = tempfile.mkstemp(prefix=f"{service}-", dir=self.secrets_dir)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(value)
            os.replace(name, path)
            os.chmod(path, 0o600)
        except Exception:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise
        return "private-file"

    def clear_secret(self, service: str) -> None:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        try:
            self._secret_tool("clear", "service", self.SERVICE, "account", service)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            self._secret_path(service).unlink(missing_ok=True)
        except OSError:
            pass

    def clear_profile(self, service: str) -> None:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        self._profiles.pop(service, None)
        self.clear_secret(service)
        self._save()


def validate_base_url(value: str) -> str:
    value = (value or "").strip()
    if not value or any(ord(ch) < 32 for ch in value):
        raise ValueError("Enter the service base URL, for example http://localhost:8989")
    try:
        parsed = urlsplit(value)
        _ = parsed.port  # reject malformed ports
    except ValueError:
        raise ValueError("The service URL is invalid") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Use an http:// or https:// URL without embedded credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Do not include a query string or fragment in the service URL")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def _join(base: str, path: str) -> str:
    base = validate_base_url(base)
    return base + "/" + path.lstrip("/")


class IntegrationClient:
    """Bounded API operations; request exceptions never include endpoint/token values."""

    def __init__(self, store: IntegrationStore, session=requests):
        self.store, self.session = store, session

    def _request(self, service: str, method: str, path: str, *, json_body=None):
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        profile = self.store.get_profile(service)
        base = validate_base_url(profile.base_url)
        secret = self.store.get_secret(service)
        if not secret:
            raise ValueError(f"Set a credential for {SERVICE_META[service]['label']} first")
        headers = {"Accept": "application/json"}
        if service in ("sonarr", "radarr", "prowlarr"):
            headers["X-Api-Key"] = secret
        elif service == "plex":
            headers["X-Plex-Token"] = secret
        else:
            headers["X-Emby-Token"] = secret
        meta = SERVICE_META[service]
        api_base = _join(base, meta["api"]) if meta["api"] else base
        url = _join(api_base, path)
        try:
            response = self.session.request(method, url, headers=headers, json=json_body,
                                            timeout=(4, 12), allow_redirects=False)
        except requests.RequestException:
            raise RuntimeError(f"Could not reach {meta['label']}. Check the URL, network and TLS settings.") from None
        if 300 <= response.status_code < 400:
            raise RuntimeError(f"{meta['label']} redirected the request; redirects are blocked for credential safety.")
        if not response.ok:
            if response.status_code in (401, 403):
                raise RuntimeError(f"{meta['label']} rejected the credential (HTTP {response.status_code}).")
            raise RuntimeError(f"{meta['label']} returned HTTP {response.status_code}.")
        return response

    def test_connection(self, service: str) -> str:
        if service not in SERVICE_META:
            raise ValueError("Unknown integration")
        meta = SERVICE_META[service]
        response = self._request(service, "GET", meta["health"])
        title = meta["label"]
        version = ""
        try:
            body = response.json()
            if isinstance(body, dict):
                version = str(body.get("version", ""))[:40]
        except (ValueError, AttributeError):
            pass
        return f"{title} connection successful" + (f" · version {version}" if version else "")

    def perform_action(self, service: str) -> str:
        if service == "sonarr":
            profile = self.store.get_profile(service)
            path = profile.scan_path.strip()
            if not path or not path.startswith("/") or "\x00" in path:
                raise ValueError("Set an absolute completed-download path as seen by Sonarr")
            self._request(service, "POST", "/command", json_body={"name": "DownloadedEpisodesScan", "path": path})
            return "Sonarr completed-episodes scan queued"
        if service == "radarr":
            profile = self.store.get_profile(service)
            path = profile.scan_path.strip()
            if not path or not path.startswith("/") or "\x00" in path:
                raise ValueError("Set an absolute completed-download path as seen by Radarr")
            self._request(service, "POST", "/command", json_body={"name": "DownloadedMoviesScan", "path": path})
            return "Radarr completed-movies scan queued"
        if service == "plex":
            profile = self.store.get_profile(service)
            section = profile.section_id.strip()
            if not re.fullmatch(r"[1-9][0-9]{0,8}", section):
                raise ValueError("Set a numeric Plex library section ID first")
            self._request(service, "POST", f"/library/sections/{section}/refresh")
            return "Plex library refresh requested"
        if service == "jellyfin":
            self._request(service, "POST", "/Library/Refresh")
            return "Jellyfin library scan requested"
        if service == "prowlarr":
            response = self._request(service, "GET", "/indexer")
            try:
                values = response.json()
            except (ValueError, AttributeError):
                raise RuntimeError("Prowlarr returned an unreadable indexer list.") from None
            if not isinstance(values, list):
                raise RuntimeError("Prowlarr returned an unexpected indexer list.")
            labels = [str(item.get("name", ""))[:48] for item in values if isinstance(item, dict) and item.get("name")]
            preview = ", ".join(labels[:4])
            suffix = f": {preview}" if preview else ""
            if len(labels) > 4:
                suffix += f" and {len(labels) - 4} more"
            return f"Prowlarr: {len(values)} configured indexer(s){suffix}. This does not connect Prowlarr to TorBox."
        raise ValueError("Unknown integration")

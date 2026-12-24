"""Optional, explicitly enabled outbound lifecycle webhooks.

No request is made until the caller invokes ``dispatch``. Configuration is
kept in a private, atomically-written file; payloads contain only event metadata.
"""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests


@dataclass(frozen=True)
class WebhookConfig:
    enabled: bool = False
    url: str = ""


def validate_webhook_url(value: str, *, resolver=socket.getaddrinfo) -> str:
    """Validate HTTPS endpoint and reject localhost/private/reserved destinations."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Webhook URL is required.")
    value = value.strip()
    try:
        parts = urlsplit(value)
        if (parts.scheme.casefold() != "https" or not parts.hostname or
                parts.username is not None or parts.password is not None or
                parts.query or parts.fragment):
            raise ValueError
        host = parts.hostname.rstrip(".").casefold()
        if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
            raise ValueError
        port = parts.port or 443
        try:
            literal = ipaddress.ip_address(host)
            addresses = [literal]
        except ValueError:
            records = resolver(host, port, type=socket.SOCK_STREAM)
            addresses = [ipaddress.ip_address(record[4][0].split("%", 1)[0]) for record in records]
        if not addresses or any(not ip.is_global for ip in addresses):
            raise ValueError
        # Normalize away any embedded authority surprises; preserve path only.
        rendered_host = f"[{host}]" if ":" in host else host
        netloc = rendered_host if port == 443 else f"{rendered_host}:{port}"
        return urlunsplit(("https", netloc, parts.path or "/", "", ""))
    except (ValueError, OSError, socket.gaierror, IndexError) as exc:
        raise ValueError("Webhook URL must use HTTPS and resolve only to public IP addresses.") from exc


class WebhookConfigStore:
    """Persist only opt-in flag and URL in a mode-0600 JSON file."""
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else Path.home() / ".config" / "torbox-manager" / "webhook.json"
        self.resolver = socket.getaddrinfo

    def load(self) -> WebhookConfig:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
                return WebhookConfig()
            url = data.get("url", "")
            if not isinstance(url, str):
                return WebhookConfig()
            # Do not perform network DNS lookups on startup. Syntax validation is
            # repeated immediately before delivery, when SSRF policy is enforced.
            parts = urlsplit(url)
            if parts.scheme.casefold() != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
                return WebhookConfig()
            return WebhookConfig(data["enabled"], url)
        except (OSError, ValueError, TypeError):
            return WebhookConfig()

    def save(self, config: WebhookConfig) -> None:
        if not isinstance(config, WebhookConfig) or not isinstance(config.enabled, bool):
            raise ValueError("Invalid webhook configuration.")
        url = "" if not config.url.strip() else validate_webhook_url(config.url, resolver=self.resolver)
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        fd, temp_name = tempfile.mkstemp(prefix="webhook-", dir=path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump({"enabled": config.enabled, "url": url}, output)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_name, path)
            os.chmod(path, 0o600)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise


class WebhookDispatcher:
    """Explicitly invoked delivery; never logs URL, response body, or payload secrets."""
    ALLOWED_EVENTS = frozenset({"completed", "failed", "stalled"})

    def __init__(self, store: WebhookConfigStore, session=None, *, resolver=socket.getaddrinfo):
        self.store = store
        self.session = session or requests.Session()
        self.resolver = resolver

    def dispatch(self, event) -> bool:
        config = self.store.load()
        if not config.enabled:
            return False
        kind = getattr(event, "event", None)
        if kind not in self.ALLOWED_EVENTS:
            return False
        url = validate_webhook_url(config.url, resolver=self.resolver)
        # Deliberately whitelist fields; no API credentials, headers or raw model data.
        payload = {
            "event": kind,
            "download": {
                "id": int(event.download_id),
                "kind": str(event.kind)[:32],
                "name": str(event.name)[:256],
                "state": str(event.state)[:80],
            },
        }
        try:
            response = self.session.post(url, json=payload, timeout=(3, 5), allow_redirects=False)
        except requests.RequestException:
            # Never pass transport exceptions to UI/logging code: they can contain the URL.
            return False
        if 300 <= response.status_code < 400:
            return False
        return 200 <= response.status_code < 300

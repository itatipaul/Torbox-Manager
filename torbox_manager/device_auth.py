"""TorBox's public device-code sign-in flow for native clients."""
from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
import logging
import time
from threading import Event
from typing import Any
import requests

from . import __version__

logger = logging.getLogger(__name__)
BASE_URL = "https://api.torbox.app/v1/api"


class DeviceAuthError(Exception):
    pass


class DeviceAuthTransient(DeviceAuthError):
    """A temporary failure while checking sign-in status (network error, rate limit, 5xx): worth retrying."""
    def __init__(self, message: str, reason: str = "", retry_after: float = 0.0):
        super().__init__(message)
        self.reason, self.retry_after = reason, retry_after


MAX_TRANSIENT_FAILURES = 5   # consecutive failed polls before giving up (about a minute with backoff)
MAX_BACKOFF = 30.0


@dataclass(frozen=True)
class DeviceCode:
    device_code: str
    code: str
    interval: int
    expires_in: int
    verification_url: str
    verification_url_complete: str
    friendly_verification_url: str


class TorBoxDeviceAuth:
    """Start and complete device authorization without collecting account passwords."""
    def __init__(self, session: requests.Session | None = None, base_url: str = BASE_URL,
                 timeout: float | tuple[float, float] = (6.0, 12.0)):
        self.session = session or requests.Session()
        if session is None:
            # "Connection: close" = a fresh connection per request. Sign-in polls are seconds apart, and a pooled
            # keep-alive connection that a router/VPN/proxy silently dropped makes the next POST fail or hang.
            self.session.headers.update({"User-Agent": f"TorBoxManager/{__version__}", "Connection": "close"})
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    @staticmethod
    def _json(response: requests.Response) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError as exc:
            raise DeviceAuthError("TorBox returned an unreadable sign-in response.") from exc
        if not isinstance(body, dict):
            raise DeviceAuthError("TorBox returned an unexpected sign-in response.")
        return body

    def start(self) -> DeviceCode:
        try:
            response = self.session.get(f"{self.base_url}/user/auth/device/start",
                                        params={"app": "TorBoxManager"}, timeout=self.timeout)
        except requests.RequestException as exc:
            raise DeviceAuthError("Could not reach TorBox to start sign-in.") from exc
        body = self._json(response)
        if not response.ok or body.get("success") is False:
            raise DeviceAuthError(str(body.get("detail") or "Could not start TorBox sign-in."))
        data = body.get("data")
        if not isinstance(data, dict):
            raise DeviceAuthError("TorBox did not return a device code.")
        device_code = str(data.get("device_code") or "")
        user_code = str(data.get("code") or "")
        if not device_code or not user_code:
            raise DeviceAuthError("TorBox returned an incomplete device code.")
        return DeviceCode(
            device_code=device_code,
            code=user_code,
            interval=max(2, min(60, int(data.get("interval") or 5))),
            expires_in=max(1, min(900, int(data.get("expires_in") or 600))),
            verification_url=str(data.get("verification_url") or "https://torbox.app/oauth/device"),
            verification_url_complete=str(data.get("verification_url_complete") or ""),
            friendly_verification_url=str(data.get("friendly_verification_url") or "https://torbox.app/oauth/device"),
        )

    def token_once(self, device_code: str) -> str | None:
        """Return the approved access token, or None while user approval is pending."""
        try:
            response = self.session.post(f"{self.base_url}/user/auth/device/token",
                                         json={"device_code": device_code}, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("TorBox sign-in status check failed (%s)", type(exc).__name__)   # never log the exception text: it can hold URLs
            raise DeviceAuthTransient("Could not check TorBox sign-in status. Check your connection.",
                                      reason=type(exc).__name__) from exc
        status = getattr(response, "status_code", 0)
        if status == 429 or status >= 500:
            try: retry_after = float((getattr(response, "headers", None) or {}).get("Retry-After") or 0)
            except (TypeError, ValueError): retry_after = 0.0
            logger.warning("TorBox sign-in status check got HTTP %s", status)
            raise DeviceAuthTransient("TorBox is busy. Retrying…", reason=f"HTTP {status}", retry_after=min(retry_after, 60.0))
        body = self._json(response)
        error_code = str(body.get("error") or "")
        if response.status_code == 400 and error_code == "DEVICE_CODE_NOT_USED":
            return None
        if not response.ok or body.get("success") is False:
            raise DeviceAuthError(str(body.get("detail") or "TorBox sign-in could not be completed."))
        data = body.get("data")
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise DeviceAuthError("TorBox approved sign-in but did not return an access token.")
        return token.strip()

    def wait_for_approval(self, device: DeviceCode, cancel: Event,
                          on_retry: Callable[[int, str], None] | None = None) -> str:
        """Poll until approved. `on_retry(failures, reason)` is called after each failed poll and
        `on_retry(0, "")` once polling works again, so the UI can show progress instead of looking frozen."""
        deadline = time.monotonic() + device.expires_in
        failures = 0
        while not cancel.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DeviceAuthError("This sign-in code expired. Start sign-in again.")
            if cancel.wait(min(device.interval, remaining)):
                raise DeviceAuthError("Sign-in cancelled.")
            try:
                token = self.token_once(device.device_code)
            except DeviceAuthTransient as exc:
                # One dropped request, rate limit or 5xx must not kill a sign-in the user is still approving.
                failures += 1
                if failures >= MAX_TRANSIENT_FAILURES:
                    raise DeviceAuthError(f"Could not reach TorBox to check sign-in status ({exc.reason or 'network error'}). "
                                          "Check your connection, then sign in again.") from exc
                if on_retry:
                    try: on_retry(failures, exc.reason)
                    except Exception: pass
                wait = max(exc.retry_after, min(MAX_BACKOFF, device.interval * (2 ** (failures - 1))))
                if cancel.wait(min(wait, max(0.0, deadline - time.monotonic()))): break
                continue
            if failures and on_retry:
                try: on_retry(0, "")
                except Exception: pass
            failures = 0
            if token:
                if cancel.is_set(): raise DeviceAuthError("Sign-in cancelled.")
                return token
        raise DeviceAuthError("Sign-in cancelled.")

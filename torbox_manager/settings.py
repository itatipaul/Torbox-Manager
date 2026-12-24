"""User preferences and API-key storage; keys are never written to preferences."""
from __future__ import annotations
import json, os, re, stat, subprocess, tempfile
from dataclasses import dataclass, field, fields
from pathlib import Path

from .hostenv import host_env

@dataclass
class Settings:
    active_interval: int = 30
    idle_interval: int = 120
    download_folder: str = ""
    concurrent_transfers: int = 2
    player_command: str = "mpv"
    notifications: bool = True
    theme: str = "dark"
    accent: str = "orange"
    allow_key_links: bool = False      # accept TorBox download links that contain the account's API key
    automation_auto_resume: bool = False
    automation_auto_download_ready: bool = False
    automation_downloaded: list[str] = field(default_factory=list)
    library_view: str = "grid"
    last_page: str = "dashboard"
    sidebar_visible: bool = True
    @classmethod
    def _path(cls) -> Path:
        return Path.home() / ".config" / "torbox-manager" / "settings.json"
    @classmethod
    def _normalize(cls, settings: "Settings") -> "Settings":
        settings.active_interval = min(3600, max(15, int(settings.active_interval)))
        settings.idle_interval = min(7200, max(60, int(settings.idle_interval)))
        settings.concurrent_transfers = min(6, max(1, int(settings.concurrent_transfers)))
        settings.download_folder = settings.download_folder if isinstance(settings.download_folder, str) else ""
        settings.player_command = validate_player_command(settings.player_command if isinstance(settings.player_command, str) else "")
        if not isinstance(settings.notifications, bool): settings.notifications = True
        if settings.theme not in ("dark", "light", "system"): settings.theme = "dark"
        if settings.accent not in ("green", "blue", "purple", "orange", "rose"): settings.accent = "green"
        if not isinstance(settings.allow_key_links, bool): settings.allow_key_links = False
        if not isinstance(settings.automation_auto_resume, bool): settings.automation_auto_resume = False
        if not isinstance(settings.automation_auto_download_ready, bool): settings.automation_auto_download_ready = False
        if not isinstance(settings.automation_downloaded, list): settings.automation_downloaded = []
        if settings.library_view not in ("grid", "list"): settings.library_view = "grid"
        if settings.last_page not in ("dashboard", "library", "transfers", "account", "webdav", "feeds", "automations", "tools"): settings.last_page = "dashboard"
        if not isinstance(settings.sidebar_visible, bool): settings.sidebar_visible = True
        settings.automation_downloaded = [str(x)[:80] for x in settings.automation_downloaded if isinstance(x, str)][-2000:]
        return settings
    @classmethod
    def load(cls) -> "Settings":
        path = cls._path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict): return cls()
            known = {f.name for f in fields(cls)}
            values = {k: v for k, v in data.items() if k in known}
            return cls._normalize(cls(**values))
        except (OSError, ValueError, TypeError, OverflowError, json.JSONDecodeError): return cls()
    def apply(self, other: "Settings") -> None:
        """Copy every field in place so the app and window keep sharing ONE settings object."""
        for f in fields(self): setattr(self, f.name, getattr(other, f.name))
    def save(self) -> None:
        self._normalize(self)
        path = self._path(); path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try: os.chmod(path.parent, 0o700)
        except OSError: pass
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        fd, temp_name = tempfile.mkstemp(prefix="settings-", dir=path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(data, output, indent=2); output.write("\n"); output.flush(); os.fsync(output.fileno())
            os.replace(temp_name, path); os.chmod(path, 0o600)
        except Exception:
            try: os.unlink(temp_name)
            except OSError: pass
            raise

def parse_player_command(command: str) -> str:
    """Return the executable to run, or raise ValueError saying why it was refused.

    Exactly one executable is allowed (never a shell line or arguments): either a bare
    command name such as ``mpv`` or an absolute path to an existing executable file
    (spaces allowed). Anything with shell metacharacters or arguments is rejected.
    """
    command = (command or "").strip()
    if not command: return "mpv"
    if re.fullmatch(r"[A-Za-z0-9_.+][A-Za-z0-9_./+-]*", command): return command
    if os.path.isabs(command) and not re.search(r"[\x00-\x1f\"'`$;&|<>*?\\]", command):
        if os.path.isfile(command) and os.access(command, os.X_OK): return command
        raise ValueError("That path is not an executable file.")
    raise ValueError("Use one executable name (e.g. mpv) or the full path to it, without arguments. "
                     "For a command with arguments, point to a small wrapper script instead.")

def validate_player_command(command: str) -> str:
    """Lenient form used when loading saved settings: fall back to mpv instead of failing."""
    try: return parse_player_command(command)
    except ValueError: return "mpv"

class KeyStore:
    SERVICE = "io.github.torboxmanager"
    ACCOUNT = "torbox-api-key"
    def __init__(self): self.path = Path.home() / ".config" / "torbox-manager" / "api-key"
    def _secret_tool(self, *args: str, input_text: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["secret-tool", *args], input=input_text, capture_output=True, text=True, timeout=5, check=False, env=host_env())
    def get(self) -> str | None:
        try:
            p = self._secret_tool("lookup", "service", self.SERVICE, "account", self.ACCOUNT)
            if p.returncode == 0 and p.stdout.strip(): return p.stdout.strip()
        except (OSError, subprocess.SubprocessError): pass
        try:
            mode = stat.S_IMODE(self.path.stat().st_mode)
            if mode & 0o077: return None
            value = self.path.read_text().strip()
            return value or None
        except OSError: return None
    def set(self, key: str) -> str:
        try:
            p = self._secret_tool("store", "--label=TorBox Manager API key", "service", self.SERVICE, "account", self.ACCOUNT, input_text=key)
            if p.returncode == 0:
                try: self.path.unlink(missing_ok=True)
                except OSError: pass
                return "secret-service"
        except (OSError, subprocess.SubprocessError): pass
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try: os.chmod(self.path.parent, 0o700)
        except OSError: pass
        fd, temp_name = tempfile.mkstemp(prefix="api-key-", dir=self.path.parent)  # created 0600
        try:
            with os.fdopen(fd, "w") as f: f.write(key)
            os.replace(temp_name, self.path); os.chmod(self.path, 0o600)
        except OSError:
            try: os.unlink(temp_name)
            except OSError: pass
            raise
        return "file"
    def clear(self) -> None:
        try: self._secret_tool("clear", "service", self.SERVICE, "account", self.ACCOUNT)
        except (OSError, subprocess.SubprocessError): pass
        try: self.path.unlink(missing_ok=True)
        except OSError: pass

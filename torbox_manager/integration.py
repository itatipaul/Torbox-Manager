"""Desktop integration for the AppImage build: launcher entry + icons in the user's data directory.

Docks and taskbars find a window's logo through its desktop entry (matched by the app id), and an AppImage
isn't installed anywhere, so on start it registers itself under ~/.local/share (like AppImageLauncher would).
No root, nothing outside the user's XDG data home. A .deb install doesn't need this.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

APP_ID = "io.github.torboxmanager"
DESKTOP_FILE = f"{APP_ID}.desktop"
OPT_OUT_ENV = "TORBOX_MANAGER_NO_INTEGRATION"
ICON_SIZES = ("16x16", "22x22", "24x24", "32x32", "48x48", "64x64", "128x128", "256x256", "512x512")


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def opt_out_marker() -> Path:
    return config_home() / "torbox-manager" / "no-desktop-integration"


def icons_source() -> Path:
    return Path(__file__).resolve().parent / "data" / "icons" / "hicolor"


def _quote_exec(path: str) -> str:
    """Quote an Exec= program path per the Desktop Entry spec (spaces and special characters)."""
    escaped = path.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"' if any(c in path for c in ' \t\n"\'\\><~|&;$*?#()`') else path


def desktop_entry(exec_path: str) -> str:
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=TorBox Manager", "GenericName=TorBox client",
        "Comment=Unofficial client for TorBox: manage downloads, add magnets, torrents and NZBs",
        f"Exec={_quote_exec(exec_path)} %U", f"Icon={APP_ID}", "Terminal=false",
        "Categories=Network;FileTransfer;P2P;GTK;", "Keywords=torbox;torrent;usenet;magnet;nzb;debrid;",
        "MimeType=x-scheme-handler/magnet;application/x-bittorrent;application/x-nzb;",
        "StartupNotify=true", f"StartupWMClass={APP_ID}", "X-AppImage-Integrate=false", ""])


def _refresh_caches(home: Path) -> None:
    for command in (["update-desktop-database", "-q", str(home / "applications")],
                    ["gtk-update-icon-cache", "-q", "-t", "-f", str(home / "icons" / "hicolor")]):
        if shutil.which(command[0]):
            try: subprocess.run(command, timeout=10, check=False, capture_output=True)
            except (OSError, subprocess.SubprocessError): pass


def integrate(exec_path: str, home: Path | None = None, refresh: bool = True) -> bool:
    """Write/refresh the launcher entry and icons. Returns True if anything changed."""
    home = home or data_home()
    changed = False
    entry = home / "applications" / DESKTOP_FILE
    text = desktop_entry(exec_path)
    if not entry.exists() or entry.read_text(encoding="utf-8", errors="replace") != text:
        entry.parent.mkdir(parents=True, exist_ok=True); entry.write_text(text, encoding="utf-8"); entry.chmod(0o644); changed = True
    source = icons_source()
    targets = [("scalable", f"{APP_ID}.svg")] + [(size, f"{APP_ID}.png") for size in ICON_SIZES]
    for size, name in targets:
        src = source / size / "apps" / name
        dst = home / "icons" / "hicolor" / size / "apps" / name
        if not src.is_file(): continue
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(src, dst); dst.chmod(0o644); changed = True
    if changed and refresh: _refresh_caches(home)
    return changed


def unintegrate(home: Path | None = None, refresh: bool = True) -> bool:
    home = home or data_home()
    removed = False
    for path in [home / "applications" / DESKTOP_FILE] + [home / "icons" / "hicolor" / size / "apps" / f"{APP_ID}.{ext}"
                 for size, ext in [("scalable", "svg")] + [(s, "png") for s in ICON_SIZES]]:
        if path.exists():
            try: path.unlink(); removed = True
            except OSError: pass
    if removed and refresh: _refresh_caches(home)
    return removed


def set_opt_out(value: bool) -> None:
    marker = opt_out_marker()
    if value: marker.parent.mkdir(parents=True, exist_ok=True); marker.write_text("remove this file to re-enable\n")
    else:
        try: marker.unlink()
        except FileNotFoundError: pass


def auto_integrate(environ=None) -> bool:
    """On launch from an AppImage: keep the launcher entry and icons current. No-op elsewhere or when opted out."""
    env = os.environ if environ is None else environ
    appimage = env.get("APPIMAGE")
    if not appimage or env.get(OPT_OUT_ENV) or opt_out_marker().exists(): return False
    return integrate(appimage)

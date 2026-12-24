#!/bin/sh
# Registers TorBox Manager with the desktop for the current user: launcher entry, icon,
# and handler for magnet: links plus .torrent / .nzb files. Run from the project root after
# `python3 -m pip install --user .` so that `torbox-manager` is on your PATH.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(dirname -- "$here")
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
command -v torbox-manager >/dev/null 2>&1 || echo "warning: torbox-manager is not on PATH yet (try: python3 -m pip install --user .)" >&2
mkdir -p "$apps" "$icons"
install -m 0644 "$here/io.github.torboxmanager.desktop" "$apps/"
install -m 0644 "$root/torbox_manager/data/icons/hicolor/scalable/apps/io.github.torboxmanager.svg" "$icons/"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" 2>/dev/null || true
if [ "${1:-}" = "--set-default" ]; then
  xdg-mime default io.github.torboxmanager.desktop x-scheme-handler/magnet application/x-bittorrent application/x-nzb
  echo "TorBox Manager is now the default handler for magnet links, .torrent and .nzb files."
else
  echo "Installed. Run again with --set-default to make it the default for magnet links, .torrent and .nzb files."
fi

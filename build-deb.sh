#!/bin/sh
# Build an architecture-independent Debian package (.deb) from the project source tree.
#   ./build-deb.sh [output-dir]        (default: ./dist)
# Installs the app, a launcher entry, and the logo in every standard size so the taskbar/dock/menu show it.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$here
out=${1:-"$root/dist"}
version=$(cd "$root" && python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
mkdir -p "$out"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT HUP INT TERM
pkg="$stage/torbox-manager"
install -d "$pkg/DEBIAN" "$pkg/usr/lib/torbox-manager" "$pkg/usr/bin" \
  "$pkg/usr/share/applications" "$pkg/usr/share/doc/torbox-manager"
cp -R "$root/torbox_manager" "$pkg/usr/lib/torbox-manager/"
find "$pkg/usr/lib/torbox-manager" -type d -name __pycache__ -prune -exec rm -rf {} +
install -m 0755 /dev/stdin "$pkg/usr/bin/torbox-manager" <<'LAUNCHER'
#!/bin/sh
PYTHONPATH=/usr/lib/torbox-manager${PYTHONPATH:+:$PYTHONPATH}
export PYTHONPATH
exec /usr/bin/python3 -m torbox_manager "$@"
LAUNCHER
install -m 0644 "$root/packaging/io.github.torboxmanager.desktop" "$pkg/usr/share/applications/io.github.torboxmanager.desktop"
# Logo: scalable SVG plus PNGs (16..512) in the system icon theme, found by the desktop entry's Icon= and the window's app id.
(cd "$root/torbox_manager/data/icons" && find hicolor -type f \( -name '*.png' -o -name '*.svg' \)) | while read -r icon; do
  install -Dm 0644 "$root/torbox_manager/data/icons/$icon" "$pkg/usr/share/icons/$icon"
done
install -m 0644 "$root/README.md" "$pkg/usr/share/doc/torbox-manager/README.md"
gzip -9n -c "$root/CHANGELOG.md" > "$pkg/usr/share/doc/torbox-manager/changelog.gz"
chmod 0644 "$pkg/usr/share/doc/torbox-manager/changelog.gz"
for script in postinst postrm; do
  cat > "$pkg/DEBIAN/$script" <<'HOOK'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database -q /usr/share/applications || true; fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true; fi
exit 0
HOOK
  chmod 0755 "$pkg/DEBIAN/$script"
done
size=$(du -sk --exclude=DEBIAN "$pkg" | cut -f1)
cat > "$pkg/DEBIAN/control" <<CONTROL
Package: torbox-manager
Version: $version
Section: net
Priority: optional
Architecture: all
Installed-Size: $size
Depends: python3 (>= 3.11), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, python3-requests, adwaita-icon-theme, librsvg2-common
Recommends: libsecret-tools, gvfs-backends, mpv
Maintainer: TorBox Manager contributors
Description: Unofficial native GTK desktop client for TorBox
 Manage TorBox torrents, Usenet and web downloads, transfers, account settings,
 and supported integrations. Not affiliated with TorBox.
CONTROL
chmod 0644 "$pkg/DEBIAN/control"
output="$out/torbox-manager_${version}_all.deb"
dpkg-deb --build --root-owner-group "$pkg" "$output" >/dev/null
printf 'Built %s\n' "$output"

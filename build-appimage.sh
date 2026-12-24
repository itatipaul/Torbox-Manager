#!/bin/bash
# Build a self-contained AppImage (Python + GTK 4 + libadwaita + the app + the logo) from the system packages of the
# machine it runs on. Build on the OLDEST distribution you want to support: an AppImage only runs where the
# system C library (glibc) is at least as new as the one it was built against (Ubuntu 24.04 -> glibc 2.39).
#
#   sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 python3-requests \
#        adwaita-icon-theme librsvg2-common shared-mime-info patchelf squashfs-tools desktop-file-utils curl
#   ./build-appimage.sh [output-dir]          (default: ./dist)
#
# Env: APPIMAGETOOL=/path/to/appimagetool (otherwise downloaded), KEEP_WORK=1 keeps the build directory.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
out=${1:-"$here/dist"}
version=$(python3 -c 'import tomllib; print(tomllib.load(open("'"$here"'/pyproject.toml", "rb"))["project"]["version"])')
pyver=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
pybin=$(readlink -f "$(command -v python3)")
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH 2>/dev/null || gcc -print-multiarch)
syslib=/usr/lib/$multiarch
work=$(mktemp -d); [ "${KEEP_WORK:-}" = 1 ] || trap 'rm -rf "$work"' EXIT
app="$work/TorBoxManager.AppDir"
dist="$app/usr/lib/python3/dist-packages"
mkdir -p "$app/usr/bin" "$app/usr/lib" "$app/usr/share" "$dist" "$out"
need() { command -v "$1" >/dev/null || { echo "missing tool: $1" >&2; exit 1; }; }
for tool in patchelf ldd mksquashfs curl glib-compile-schemas gdk-pixbuf-query-loaders; do
  command -v "$tool" >/dev/null || [ "$tool" = gdk-pixbuf-query-loaders ] || need "$tool"
done
pixbuf_query=$(command -v gdk-pixbuf-query-loaders || ls "$syslib"/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders 2>/dev/null || true)
[ -n "$pixbuf_query" ] || { echo "missing tool: gdk-pixbuf-query-loaders (libgdk-pixbuf2.0-bin)" >&2; exit 1; }

echo "==> Python $pyver"
install -m 0755 "$pybin" "$app/usr/bin/python3"
mkdir -p "$app/usr/lib/python$pyver"
rsync -a --exclude='__pycache__' --exclude='test' --exclude='tests' --exclude='idlelib' --exclude='tkinter' --exclude='turtledemo' \
      --exclude='lib2to3' --exclude='ensurepip' --exclude='config-*' --exclude='site-packages' --exclude='dist-packages' \
      "/usr/lib/python$pyver/" "$app/usr/lib/python$pyver/"
rm -f "$app/usr/lib/python$pyver/lib-dynload/_tkinter"*.so

echo "==> Python packages"
for pkg in gi cairo requests urllib3 certifi idna chardet charset_normalizer; do
  for base in /usr/lib/python3/dist-packages "/usr/lib/python$pyver/site-packages" /usr/local/lib/python$pyver/dist-packages /usr/local/lib/python$pyver/site-packages; do
    [ -d "$base/$pkg" ] && { rsync -a --exclude='__pycache__' "$base/$pkg" "$dist/"; break; }
  done
done
cp -a /usr/lib/python3/dist-packages/_gi*.so /usr/lib/python3/dist-packages/_gi_cairo*.so "$dist/" 2>/dev/null || true
rsync -a --exclude='__pycache__' "$here/torbox_manager" "$dist/"
python3 - <<PY || true
import importlib.util, sys
for n in ("requests", "urllib3", "gi"): 
    print(n, "->", bool(importlib.util.find_spec(n)))
PY

echo "==> Typelibs, schemas, icons, pixbuf loaders"
mkdir -p "$app/usr/lib/girepository-1.0"
for t in Gtk-4.0 Gdk-4.0 Gsk-4.0 Adw-1 Gio-2.0 GLib-2.0 GObject-2.0 GModule-2.0 GdkPixbuf-2.0 Pango-1.0 PangoCairo-1.0 PangoFT2-1.0 PangoFc-1.0 \
         PangoOT-1.0 cairo-1.0 freetype2-2.0 HarfBuzz-0.0 Graphene-1.0 GdkWayland-4.0 GdkX11-4.0 xlib-2.0 xfixes-4.0 xrandr-1.3 xft-2.0 \
         fontconfig-2.0 GioUnix-2.0 GLibUnix-2.0 GL-1.0 Vulkan-1.0 libxml2-2.0 GIRepository-2.0; do
  [ -f "$syslib/girepository-1.0/$t.typelib" ] && cp "$syslib/girepository-1.0/$t.typelib" "$app/usr/lib/girepository-1.0/"
done
mkdir -p "$app/usr/share/glib-2.0/schemas" && cp /usr/share/glib-2.0/schemas/*.xml "$app/usr/share/glib-2.0/schemas/"
cp /usr/share/glib-2.0/schemas/*.override "$app/usr/share/glib-2.0/schemas/" 2>/dev/null || true
glib-compile-schemas "$app/usr/share/glib-2.0/schemas"
mkdir -p "$app/usr/share/icons"
rsync -a --exclude='cursors' --exclude='cursor.theme' /usr/share/icons/Adwaita "$app/usr/share/icons/"
[ -d /usr/share/icons/hicolor ] && install -Dm0644 /usr/share/icons/hicolor/index.theme "$app/usr/share/icons/hicolor/index.theme"
[ -d /usr/share/mime ] && rsync -a /usr/share/mime "$app/usr/share/"
loaders_src=$(ls -d "$syslib"/gdk-pixbuf-2.0/*/loaders)
mkdir -p "$app/usr/lib/gdk-pixbuf-2.0/loaders" && cp "$loaders_src"/*.so "$app/usr/lib/gdk-pixbuf-2.0/loaders/"
mkdir -p "$app/usr/lib/gio/modules"

echo "==> Shared libraries (bundled, relative load paths)"
excluded='^(ld-linux.*|libc|libm|libdl|libpthread|librt|libutil|libresolv|libnsl|libanl|libBrokenLocale|libthread_db|libcrypt|libnss_.*|libGL|libEGL|libGLX|libGLESv2|libGLdispatch|libOpenGL|libgbm|libdrm.*|libvulkan|libX11|libX11-xcb|libxcb|libxcb-.*|libXau|libXdmcp|libstdc\+\+|libgcc_s|libudev|libasound)\.so(\..*)?$'
declare -A seen=()
# Top-level libraries that nothing links against (loaded through GObject introspection): bundle them themselves,
# not only their dependencies, or the host's copy would be used.
toplevel=()
for lib in libgtk-4.so.1 libadwaita-1.so.0; do
  [ -e "$syslib/$lib" ] || { echo "missing system library: $lib" >&2; exit 1; }
  cp -L "$syslib/$lib" "$app/usr/lib/$lib"; chmod 0755 "$app/usr/lib/$lib"; seen[$lib]=1; toplevel+=("$app/usr/lib/$lib")
done
roots=("$app/usr/bin/python3" "$app"/usr/lib/python$pyver/lib-dynload/*.so "$dist"/gi/*.so "$dist"/cairo/*.so "$dist"/_gi*.so
       "$app"/usr/lib/gdk-pixbuf-2.0/loaders/*.so "${toplevel[@]}")
queue=("${roots[@]}")
while [ ${#queue[@]} -gt 0 ]; do
  f=${queue[0]}; queue=("${queue[@]:1}")
  while read -r path; do
    [ -n "$path" ] || continue
    base=$(basename "$path")
    [[ $base =~ $excluded ]] && continue
    [ -n "${seen[$base]:-}" ] && continue
    seen[$base]=1
    cp -L "$path" "$app/usr/lib/$base"; chmod 0755 "$app/usr/lib/$base"
    queue+=("$app/usr/lib/$base")
  done < <(ldd "$f" 2>/dev/null | awk '/=> \//{print $3}')
done
echo "    bundled ${#seen[@]} libraries"
# libraries loaded by name through GObject introspection or at run time rather than linked
for lib in libgirepository-1.0.so.1 libgirepository-2.0.so.0 libcairo-gobject.so.2 libgdk_pixbuf-2.0.so.0 libpangocairo-1.0.so.0 libpangoft2-1.0.so.0 librsvg-2.so.2; do
  [ -e "$syslib/$lib" ] && [ -z "${seen[$lib]:-}" ] && { cp -L "$syslib/$lib" "$app/usr/lib/$lib"; seen[$lib]=1
     while read -r path; do b=$(basename "$path"); [[ $b =~ $excluded ]] && continue; [ -e "$app/usr/lib/$b" ] || cp -L "$path" "$app/usr/lib/$b"; done < <(ldd "$syslib/$lib" | awk '/=> \//{print $3}'); }
done
# relative run paths: no LD_LIBRARY_PATH needed, so nothing leaks into the programs the app starts
patchelf --set-rpath '$ORIGIN/../lib' "$app/usr/bin/python3"
for f in "$app"/usr/lib/*.so*; do [ -f "$f" ] && [ ! -L "$f" ] && patchelf --set-rpath '$ORIGIN' "$f" 2>/dev/null || true; done
for f in "$app"/usr/lib/python$pyver/lib-dynload/*.so; do patchelf --set-rpath '$ORIGIN/../..' "$f"; done
for f in "$dist"/gi/*.so "$dist"/cairo/*.so; do patchelf --set-rpath '$ORIGIN/../../..' "$f"; done
for f in "$dist"/_gi*.so; do [ -f "$f" ] && patchelf --set-rpath '$ORIGIN/../..' "$f"; done
for f in "$app"/usr/lib/gdk-pixbuf-2.0/loaders/*.so; do patchelf --set-rpath '$ORIGIN/../..' "$f"; done

echo "==> Pixbuf loader cache (paths filled in at start-up)"
GDK_PIXBUF_MODULEDIR="$app/usr/lib/gdk-pixbuf-2.0/loaders" "$pixbuf_query" "$app"/usr/lib/gdk-pixbuf-2.0/loaders/*.so \
  | sed "s|$app|@APPDIR@|g" > "$app/usr/lib/gdk-pixbuf-2.0/loaders.cache.in"

echo "==> Launcher, desktop entry, logo"
cat > "$app/AppRun" <<'APPRUN'
#!/bin/bash
HERE="$(dirname "$(readlink -f "$0")")"
export APPDIR="$HERE"
# Remember the user's own values so programs we start (browser, player, secret-tool) get them back.
for name in XDG_DATA_DIRS GI_TYPELIB_PATH GSETTINGS_SCHEMA_DIR GDK_PIXBUF_MODULE_FILE GIO_MODULE_DIR REQUESTS_CA_BUNDLE SSL_CERT_FILE; do
  if [ -n "${!name+x}" ]; then export "APPIMAGE_ORIG_$name=${!name}"; else export "APPIMAGE_ORIG_$name=__unset__"; fi
done
export XDG_DATA_DIRS="$HERE/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GI_TYPELIB_PATH="$HERE/usr/lib/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
export GIO_MODULE_DIR="$HERE/usr/lib/gio/modules"
cache="${XDG_RUNTIME_DIR:-/tmp}/torbox-manager-pixbuf-$(id -u).cache"
sed "s|@APPDIR@|$HERE|g" "$HERE/usr/lib/gdk-pixbuf-2.0/loaders.cache.in" > "$cache" && export GDK_PIXBUF_MODULE_FILE="$cache"
# Distros keep the TLS certificate bundle in different places; Python's bundled path is the Debian one.
# (requests ignores SSL_CERT_FILE and reads only REQUESTS_CA_BUNDLE, so honour the former by passing it on.)
if [ -z "${REQUESTS_CA_BUNDLE:-}" ]; then
  for bundle in "${SSL_CERT_FILE:-}" /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/ca-bundle.pem /etc/ssl/cert.pem; do
    [ -n "$bundle" ] && [ -r "$bundle" ] && { export REQUESTS_CA_BUNDLE="$bundle"; break; }
  done
fi
export PYTHONDONTWRITEBYTECODE=1
exec "$HERE/usr/bin/python3" -s -m torbox_manager "$@"
APPRUN
chmod 0755 "$app/AppRun"
cat > "$app/usr/bin/torbox-manager" <<'WRAP'
#!/bin/sh
exec "$(dirname "$(readlink -f "$0")")/../../AppRun" "$@"
WRAP
chmod 0755 "$app/usr/bin/torbox-manager"
sed "s|^Exec=.*|Exec=torbox-manager %U|" "$here/packaging/io.github.torboxmanager.desktop" > "$app/io.github.torboxmanager.desktop"
echo "X-AppImage-Version=$version" >> "$app/io.github.torboxmanager.desktop"
icons="$here/torbox_manager/data/icons/hicolor"
cp "$icons/256x256/apps/io.github.torboxmanager.png" "$app/io.github.torboxmanager.png"
cp "$icons/256x256/apps/io.github.torboxmanager.png" "$app/.DirIcon"
(cd "$icons" && find . -type f | while read -r f; do install -Dm0644 "$icons/$f" "$app/usr/share/icons/hicolor/${f#./}"; done)

echo "==> Precompiling Python (the image is read-only at run time)"
python3 -m compileall -q -j0 --invalidation-mode unchecked-hash "$app/usr/lib/python$pyver" "$dist" >/dev/null || true

echo "==> Packing"
tool=${APPIMAGETOOL:-}
if [ -z "$tool" ]; then
  tool="$work/appimagetool"
  curl -fsSL -o "$tool" "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
  chmod +x "$tool"
fi
arch=$(uname -m)
file="$out/TorBox_Manager-$version-$arch.AppImage"
ARCH=$arch "$tool" --appimage-extract-and-run --no-appstream "$app" "$file" >/dev/null
printf 'Built %s (%s)\n' "$file" "$(du -h "$file" | cut -f1)"

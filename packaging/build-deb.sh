#!/bin/sh
# Quick binary .deb without debhelper: make install into a staging root + dpkg-deb.
set -eu
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' src/app.py)
PKG=ollama-kde
ROOT=build-deb/${PKG}_${VER}_all
rm -rf "$ROOT"
make install DESTDIR="$PWD/$ROOT" PREFIX=/usr >/dev/null
install -d "$ROOT/DEBIAN" "$ROOT/usr/share/doc/$PKG"
cp README.md "$ROOT/usr/share/doc/$PKG/"
SIZE=$(du -sk "$ROOT/usr" | cut -f1)
sed -e "s/@VERSION@/$VER/" -e "s/@SIZE@/$SIZE/" packaging/control.in > "$ROOT/DEBIAN/control"
find "$ROOT" -type d -exec chmod 0755 {} +
dpkg-deb --root-owner-group --build "$ROOT" "${PKG}_${VER}_all.deb"
echo "built: $PWD/${PKG}_${VER}_all.deb"

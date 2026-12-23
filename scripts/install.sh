#!/bin/bash
#
#  install.sh
#  Shard
#
#  Downloads the latest Shard release DMG, verifies its checksum, installs
#  Shard.app into /Applications, and removes the browser quarantine flag so
#  the app can launch without the Gatekeeper Open Anyway detour.
#
#  Usage:
#    curl -fsSL https://raw.githubusercontent.com/sherucon/Shard/main/scripts/install.sh | bash
#    SHARD_VERSION=0.1.0 bash scripts/install.sh
#    SHARD_INSTALL_DIR="$HOME/Applications" bash scripts/install.sh

set -euo pipefail

REPO="sherucon/Shard"
INSTALL_DIR="${SHARD_INSTALL_DIR:-/Applications}"
DEST="$INSTALL_DIR/Shard.app"

if [[ -n "${SHARD_VERSION:-}" ]]; then
    VERSION="${SHARD_VERSION#app-v}"
    TAG="app-v${VERSION}"
else
    LATEST_URL="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/${REPO}/releases/latest")"
    TAG="${LATEST_URL##*/}"
    if [[ "$TAG" != app-v* ]]; then
        echo "Could not resolve the latest Shard release (got '$TAG')." >&2
        exit 1
    fi
    VERSION="${TAG#app-v}"
fi

DMG_NAME="Shard-${VERSION}-arm64.dmg"
BASE_URL="https://github.com/${REPO}/releases/download/${TAG}"

if ! command -v curl >/dev/null || ! command -v hdiutil >/dev/null || ! command -v shasum >/dev/null; then
    echo "This installer needs curl, hdiutil, and shasum from macOS." >&2
    exit 1
fi

if [[ -x "$DEST/Contents/MacOS/Shard" ]] && pgrep -f "$DEST/Contents/MacOS/Shard" >/dev/null 2>&1; then
    echo "Shard is running. Quit Shard and run this installer again." >&2
    exit 1
fi

if ! mkdir -p "$INSTALL_DIR" 2>/dev/null || [[ ! -w "$INSTALL_DIR" ]]; then
    echo "Cannot write to $INSTALL_DIR." >&2
    echo "Run with SHARD_INSTALL_DIR=\"\$HOME/Applications\" or fix the folder permissions." >&2
    exit 1
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/shard-install.XXXXXX")"
MOUNT="$TMP/mnt"
MOUNTED=0
cleanup() {
    if [[ "$MOUNTED" -eq 1 ]]; then
        hdiutil detach "$MOUNT" -quiet >/dev/null 2>&1 || true
    fi
    rm -rf "$TMP"
}
trap cleanup EXIT

echo "Downloading Shard ${VERSION}..."
curl -fL --retry 3 -o "$TMP/$DMG_NAME" "$BASE_URL/$DMG_NAME"
curl -fL --retry 3 -o "$TMP/$DMG_NAME.sha256" "$BASE_URL/$DMG_NAME.sha256"
(cd "$TMP" && shasum -a 256 -c "$DMG_NAME.sha256")

mkdir -p "$MOUNT"
hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT" "$TMP/$DMG_NAME" >/dev/null
MOUNTED=1

STAGE="$INSTALL_DIR/.Shard.app.new.$$"
rm -rf "$STAGE"
ditto "$MOUNT/Shard.app" "$STAGE"
xattr -dr com.apple.quarantine "$STAGE" >/dev/null 2>&1 || true
rm -rf "$DEST"
mv "$STAGE" "$DEST"
xattr -dr com.apple.quarantine "$DEST" >/dev/null 2>&1 || true

INSTALLED_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$DEST/Contents/Info.plist" 2>/dev/null || echo "$VERSION")"
echo "Installed Shard ${INSTALLED_VERSION} to ${DEST}."

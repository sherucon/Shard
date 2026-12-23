#!/bin/bash
#
#  release.sh
#  Shard
#
#  This file is part of Shard, a GPL-3.0 fork of Whisky.
#
#  Builds, signs, and packages Shard for GitHub Releases.
#
#  Shard releases are signed with the self-signed "Shard Release Signing"
#  certificate in the maintainer's login keychain. This is not Apple
#  notarization: browser downloads still need the first-launch Open Anyway
#  step, while scripts/install.sh and the Homebrew cask provide smoother
#  install paths.
#
#  Prerequisites:
#    - Xcode 27+ with the macOS SDK
#    - "Shard Release Signing" code-signing identity in the login keychain
#    - Homebrew python3 and innoextract for scripts/prepare-bundled-tools.sh
#
#  Usage: scripts/release.sh <version>

set -euo pipefail

VERSION="${1:?usage: scripts/release.sh <version>}"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="$PROJECT_DIR/build/release"
DERIVED_DATA="$BUILD_DIR/DerivedData"
SIGN_IDENTITY="${SHARD_SIGN_IDENTITY:-Shard Release Signing}"
APP_NAME="Shard"
DMG_NAME="Shard-${VERSION}-arm64.dmg"
DMG_PATH="$BUILD_DIR/$DMG_NAME"

cd "$PROJECT_DIR"

if ! grep -q "MARKETING_VERSION = ${VERSION};" Whisky.xcodeproj/project.pbxproj; then
    echo "error: MARKETING_VERSION in Whisky.xcodeproj/project.pbxproj is not ${VERSION}" >&2
    exit 1
fi

if ! security find-identity -v -p codesigning | grep -Fq "\"$SIGN_IDENTITY\""; then
    echo "error: code-signing identity '$SIGN_IDENTITY' not found in the login keychain" >&2
    echo "Create the Shard Release Signing certificate or set SHARD_SIGN_IDENTITY." >&2
    exit 1
fi

"$PROJECT_DIR/scripts/prepare-bundled-tools.sh"

rm -rf "$DERIVED_DATA"
mkdir -p "$BUILD_DIR"

echo "==> Building Shard $VERSION (Release, arm64)"
SKIP_SWIFTLINT_BUILD_PHASE=YES \
xcodebuild \
    -project Whisky.xcodeproj \
    -scheme Whisky \
    -configuration Release \
    -derivedDataPath "$DERIVED_DATA" \
    -destination 'platform=macOS,arch=arm64' \
    CODE_SIGNING_ALLOWED=NO \
    clean build

APP_PATH="$DERIVED_DATA/Build/Products/Release/Shard.app"
if [[ ! -d "$APP_PATH" ]]; then
    echo "error: built app not found at $APP_PATH" >&2
    exit 1
fi

echo "==> Adding license and notice files to app resources"
cp "$PROJECT_DIR/LICENSE" "$PROJECT_DIR/NOTICE.md" "$APP_PATH/Contents/Resources/"

sign_macho_tree() {
    local root="$1"
    while IFS= read -r -d '' file; do
        if file -b "$file" | grep -q 'Mach-O'; then
            codesign --force --sign "$SIGN_IDENTITY" "$file" >/dev/null
        fi
    done < <(find "$root" -type f -print0)
}

echo "==> Signing bundled code with '$SIGN_IDENTITY'"
for nested in "$APP_PATH/Contents/Resources" "$APP_PATH/Contents/Frameworks"; do
    if [[ -d "$nested" ]]; then
        sign_macho_tree "$nested"
    fi
done

APPEX="$APP_PATH/Contents/PlugIns/WhiskyThumbnail.appex"
if [[ -d "$APPEX" ]]; then
    sign_macho_tree "$APPEX/Contents"
    codesign --force --sign "$SIGN_IDENTITY" \
        --entitlements "$PROJECT_DIR/WhiskyThumbnail/WhiskyThumbnail.entitlements" \
        "$APPEX" >/dev/null
fi

codesign --force --sign "$SIGN_IDENTITY" \
    --entitlements "$PROJECT_DIR/Whisky/Whisky.entitlements" \
    "$APP_PATH" >/dev/null

echo "==> Verifying signature"
codesign --verify --deep --strict --verbose=2 "$APP_PATH"
codesign -dv --verbose=2 "$APP_PATH" 2>&1 | grep -E 'Identifier=|Signature=|Authority=|TeamIdentifier=' || true

echo "==> Building DMG"
STAGING="$BUILD_DIR/dmg"
rm -rf "$STAGING"
mkdir -p "$STAGING"
ditto "$APP_PATH" "$STAGING/Shard.app"
ln -s /Applications "$STAGING/Applications"
cat > "$STAGING/Install Shard.txt" <<'EOF'
Install Shard
=============

1. Drag Shard.app into the Applications folder.
2. The first time you open Shard, macOS Gatekeeper will block it because Shard is not notarized by Apple.
3. Open System Settings > Privacy & Security, scroll to Security, and click "Open Anyway" next to Shard.
4. Confirm and open Shard again.

Smoother install options
------------------------

Terminal one-liner (installs to /Applications and skips Gatekeeper):

  curl -fsSL https://raw.githubusercontent.com/sherucon/Shard/main/scripts/install.sh | bash

Homebrew:

  brew tap sherucon/shard
  brew install --cask shard

Shard requires Apple Silicon and macOS 15 or newer.
The ShardWine runtime is downloaded on first setup.
For source, issues, and release notes: https://github.com/sherucon/Shard
EOF
cp "$PROJECT_DIR/LICENSE" "$PROJECT_DIR/NOTICE.md" "$STAGING/"

rm -f "$DMG_PATH"
hdiutil create \
    -volname "Shard" \
    -srcfolder "$STAGING" \
    -ov -format UDZO \
    "$DMG_PATH" >/dev/null
rm -rf "$STAGING"

(cd "$BUILD_DIR" && shasum -a 256 "$DMG_NAME" > "$DMG_NAME.sha256")

echo
echo "Built: $DMG_PATH"
echo "SHA-256: $(cut -d' ' -f1 "$BUILD_DIR/$DMG_NAME.sha256")"

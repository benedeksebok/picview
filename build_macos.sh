#!/bin/bash
# macOS build: .app előállítása, aláírása és DMG-be csomagolása.
# Előfeltétel: .venv, a requirements-build.txt függőségei és Keychain-aláíró identitás.
set -euo pipefail

# Minden útvonal a szkript helyéhez viszonyított, így bárhonnan futtatható.
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv/bin/python"
BUILD="$ROOT/build/macos"
ICONSET="$BUILD/PicView.iconset"
ICON="$ROOT/picview.icon/Assets/PicView.png"
DIST="$ROOT/dist"
# A DMG neve a buildet végző Mac architektúráját jelzi.
ARCH="$(uname -m)"

# Stabil kódaláíró identitás: ugyanaz minden build-nél, így a macOS-ben megadott
# engedélyek (Teljes lemezhozzáférés, Automation) megmaradnak.
# Felülírható:  CODESIGN_IDENTITY="Apple Development: Nev (XXXX)" ./build_macos.sh
SIGN_ID="${CODESIGN_IDENTITY:-PicView Local Signing}"
BUNDLE_ID_DEFAULT="hu.picview.app"
APP="$BUILD/dist/PicView.app"
PLIST="$APP/Contents/Info.plist"
PB=/usr/libexec/PlistBuddy

# A build az aláírás ellenőrzésével indul; hibás vagy hiányzó identitás esetén megáll.
if ! security find-identity -p codesigning | grep -q "$SIGN_ID"; then
    echo "Nincs '$SIGN_ID' nevű kódaláíró tanúsítvány a Keychainben." >&2
    echo "Keychain Access > Certificate Assistant > Create a Certificate (Self Signed Root, Code Signing)," >&2
    echo "vagy add meg: CODESIGN_IDENTITY=\"...\" ./build_macos.sh" >&2
    exit 1
fi

# A csomagoló környezetet külön kell létrehozni és telepíteni.
if [[ ! -x "$PYTHON" ]]; then
    echo "Missing .venv. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements-build.txt" >&2
    exit 1
fi

# Ikonkészlet és DMG kimeneti mappa előkészítése.
mkdir -p "$ICONSET" "$DIST"

# Az alapméretű ikonok létrehozása.
for size in 16 32 128 256 512; do
    sips -s format png -z "$size" "$size" "$ICON" \
        --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
done

# Retina ikonváltozatok létrehozása, majd egyetlen .icns fájlba csomagolás.
for size in 32 64 256 512 1024; do
    base=$((size / 2))
    sips -s format png -z "$size" "$size" "$ICON" \
        --out "$ICONSET/icon_${base}x${base}@2x.png" >/dev/null
done

iconutil -c icns -o "$BUILD/PicView.icns" "$ICONSET"
"$PYTHON" -m PyInstaller \
    --noconfirm \
    --clean \
    --distpath "$BUILD/dist" \
    --workpath "$BUILD/work" \
    "$ROOT/PicView.spec"

# Info.plist kiegészítése; a build-specifikáció változatlan marad.
set_plist() {  # kulcs, érték
    "$PB" -c "Set :$1 $2" "$PLIST" 2>/dev/null || "$PB" -c "Add :$1 string $2" "$PLIST"
}
if ! "$PB" -c "Print :CFBundleIdentifier" "$PLIST" >/dev/null 2>&1; then
    set_plist CFBundleIdentifier "$BUNDLE_ID_DEFAULT"
fi
set_plist NSDesktopFolderUsageDescription "Képek megnyitása és törlése"
set_plist NSDocumentsFolderUsageDescription "Képek megnyitása és törlése"
set_plist NSDownloadsFolderUsageDescription "Képek megnyitása és törlése"
set_plist NSRemovableVolumesUsageDescription "Képek megnyitása és törlése"
set_plist NSAppleEventsUsageDescription "Fájlok Kukába helyezése a Finderen keresztül"

# Aláírás csak az Info.plist módosítása után történik.
codesign --force --deep --sign "$SIGN_ID" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"
codesign -dv "$APP" 2>&1 | grep -E "Identifier|Authority|Signature" || true

# Tömörített DMG készítése az aktuális architektúrához.
DMG="$DIST/PicView-macOS-${ARCH}.dmg"
hdiutil create -volname PicView -srcfolder "$BUILD/dist/PicView.app" \
    -format UDZO -ov "$DMG"
echo "Created: $DMG"

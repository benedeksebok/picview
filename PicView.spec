# PyInstaller specifikáció: a build_macos.sh futtatja ezt a fájlt.
# A gyökér a specifikáció helye, nem a parancs aktuális munkakönyvtára.
import os

root = SPECPATH
# Ezt az ikont a build_macos.sh állítja elő az alkalmazás PNG-ikonjából.
icon = os.path.join(root, "build", "macos", "PicView.icns")

# Elemzi a belépési pontot és összegyűjti a külső ikonerőforrásokat.
a = Analysis(
    [os.path.join(root, "picview.py")],
    pathex=[root],
    binaries=[],
    datas=[(os.path.join(root, "picview.icon"), "picview.icon")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# Python-modulok archívuma.
pyz = PYZ(a.pure)

# GUI-alkalmazás futtatható állománya; a konzolablak nem jelenik meg.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PicView",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=True,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)

# Összegyűjti a futtatható állományt, függőségeit és adatfájljait.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="PicView",
)

# macOS alkalmazáscsomag metaadatai és támogatott képfájltípusai.
app = BUNDLE(
    coll,
    name="PicView.app",
    icon=icon,
    bundle_identifier="com.picview.viewer",
    info_plist={
        "CFBundleDisplayName": "PicView",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1",
        "LSApplicationCategoryType": "public.app-category.graphics-design",
        "NSHighResolutionCapable": True,
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "Image",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": [
                    "public.jpeg",
                    "public.png",
                    "com.compuserve.gif",
                    "com.microsoft.bmp",
                    "org.webmproject.webp",
                    "public.tiff",
                ],
            }
        ],
    },
)

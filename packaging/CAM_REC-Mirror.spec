from pathlib import Path


ROOT_DIR = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT_DIR / "phone-mirror.py")],
    pathex=[str(ROOT_DIR)],
    binaries=[],
    datas=[
        (str(ROOT_DIR / "direct-mirror.apk"), "."),
        (str(ROOT_DIR / "cam-rec-mirror.svg"), "."),
    ],
    hiddenimports=["pc_pairing_qr", "pc_remote", "qrcode"],
    hookspath=[],
    hooksconfig={
        "gi": {"icons": [], "themes": [], "languages": []},
        "gstreamer": {
            "include_plugins": [
                "app",
                "coreelements",
                "libav",
                "audioconvert",
                "audioresample",
                "audiomixer",
                "audioparsers",
                "autodetect",
                "volume",
                "videoconvertscale",
                "videoparsersbad",
            ]
        },
    },
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CAM_REC-Mirror",
    console=True,
    strip=False,
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="CAM_REC-Mirror",
)

# PyInstaller recipe for Linux: a folder (packaging/build-appimage.sh wraps it into Orbit-x86_64.AppImage).
#   pyinstaller packaging/Orbit-linux.spec
# Your data is NOT inside the AppImage; it lives in ~/.local/share/orbit (see forge/paths.py).
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is set by PyInstaller)

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("forge")
    + collect_submodules("Xlib")
    + ["python_multipart", "multipart", "segno", "pypdf", "PIL.ImageFont", "zxingcpp", "zstandard",
       "cryptography.hazmat.primitives.ciphers.aead", "pystray", "pystray._xorg"]
)

a = Analysis(  # noqa: F821
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "forge" / "static"), "forge/static"),
           (str(ROOT / "forge" / "orca_plugin"), "forge/orca_plugin")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "cv2", "numpy", "gi"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Orbit", console=True, upx=False)  # noqa: F821
coll = COLLECT(exe, a.binaries, a.datas, name="Orbit", upx=False)  # noqa: F821

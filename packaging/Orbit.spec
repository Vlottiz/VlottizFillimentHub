# PyInstaller recipe: builds a single Orbit(.exe).
#   pyinstaller packaging/Orbit.spec
# Your data is NOT inside the exe; it lives in the per-user folder (see forge/paths.py),
# so replacing the exe with a newer one keeps everything, including the AI.
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is set by PyInstaller)

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("forge")
    + ["python_multipart", "multipart", "segno", "pypdf", "PIL.ImageFont", "zxingcpp",
       "cryptography.hazmat.primitives.ciphers.aead", "pystray", "pystray._win32", "winreg"]
)

a = Analysis(  # noqa: F821
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "forge" / "static"), "forge/static"),
           (str(ROOT / "forge" / "orca_plugin"), "forge/orca_plugin")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "cv2", "numpy"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="Orbit",
    console=False,  # a desktop app: its own window and a tray icon (Quit is in the tray); messages go to orbit.log
    icon=str(ROOT / "packaging" / "orbit.ico"),
    upx=False,
)

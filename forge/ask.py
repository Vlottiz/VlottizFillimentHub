"""Small native pop-ups over Orca: "Not enough filament, print anyway?"

Windows uses a MessageBox. Linux uses zenity (GNOME and most desktops) or kdialog (KDE), whichever
is installed. Anywhere it can't be shown, the answer is Yes, so a missing dialog never stops a print.
"""
from __future__ import annotations

import os
import shutil
import subprocess


def short_text(job: str, short: list[dict]) -> str:
    lines = "\n".join(f"  T{s['slot']}: {s['spool']} has about {s['left_g']} g left; this print needs {s['needs_g']} g."
                      for s in short)
    return (f"Not enough filament for {job}:\n\n{lines}\n\nPrint anyway?\n\n"
            "Yes: export/send it as normal.\nNo: stop, so you can swap in a fuller spool first.")


def linux_command(text: str, which=shutil.which) -> list[str] | None:
    if which("zenity"):  # zenity reads the text as Pango markup
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return ["zenity", "--question", "--title=Orbit", "--icon-name=dialog-warning", "--no-wrap",
                "--ok-label=Print anyway", "--cancel-label=Stop", f"--text={text}"]
    if which("kdialog"):
        return ["kdialog", "--title", "Orbit", "--warningyesno", text, "--yes-label", "Print anyway",
                "--no-label", "Stop"]
    return None


def yes_no(text: str, run=subprocess.run, which=shutil.which) -> bool:
    """True for Yes (or when no box can be shown)."""
    if os.name == "nt":
        try:
            import ctypes
            # MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND; IDYES = 6
            return ctypes.windll.user32.MessageBoxW(None, text, "Orbit", 0x04 | 0x30 | 0x40000 | 0x10000) == 6
        except Exception:  # noqa: BLE001
            return True
    cmd = linux_command(text, which)
    if not cmd or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return True
    try:
        from .desktop import clean_env
        # zenity/kdialog: 0 = Yes, 1 = No; anything else (crashed, closed oddly) counts as Yes
        return run(cmd, timeout=600, env=clean_env()).returncode != 1
    except (OSError, subprocess.SubprocessError):
        return True


def message(text: str, run=subprocess.run, which=shutil.which) -> None:
    """An error message when there's no console (Windows MessageBox, zenity/kdialog on Linux)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "Orbit", 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        from .desktop import clean_env
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        cmd = (["zenity", "--error", "--title=Orbit", "--no-wrap", f"--text={safe}"] if which("zenity")
               else ["kdialog", "--title", "Orbit", "--error", text] if which("kdialog") else None)
        if cmd:
            try:
                run(cmd, timeout=600, env=clean_env())
                return
            except (OSError, subprocess.SubprocessError):
                pass
    print(text)


def print_anyway(job: str, short: list[dict], **kw) -> bool:
    return yes_no(short_text(job, short), **kw)

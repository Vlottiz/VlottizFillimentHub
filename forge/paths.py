"""Where Orbit keeps your data.

Everything (filament log, profiles, photos, backups, and the downloaded AI
engine and model) lives in one per-user folder *outside* the app, so you can
replace or update the app (zip, git or .exe) without losing anything or
downloading the AI again:

    Windows  %LOCALAPPDATA%\\Orbit
    macOS    ~/Library/Application Support/Orbit
    Linux    ~/.local/share/orbit   (or $XDG_DATA_HOME/orbit)

Before the app was called Orbit it was Filament Forge, with a "FilamentForge"
folder: that folder is renamed to the new one the first time Orbit starts (or
kept as it is if it can't be renamed, so nothing is ever lost).

Set FORGE_DATA_DIR to use a different folder.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def _base_dirs() -> tuple[Path, Path]:
    """(new folder, folder from before the rename)"""
    home = Path.home()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or home)
        return base / "Orbit", base / "FilamentForge"
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
        return base / "Orbit", base / "FilamentForge"
    base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "orbit", base / "filament-forge"


def default_data_dir() -> Path:
    override = os.environ.get("FORGE_DATA_DIR")
    if override:
        return Path(override)
    new, old = _base_dirs()
    return adopt_old_folder(old, new)


def adopt_old_folder(old: Path, new: Path) -> Path:
    """Use the new folder; if only the old one exists, rename it (instant on the same drive)."""
    try:
        if new.exists() or not old.is_dir():
            return new
        old.rename(new)
        return new
    except OSError:
        return old  # in use or not allowed: keep using it rather than starting empty


def app_dir() -> Path:
    """Folder the app runs from (the .exe's folder when packaged)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def migrate_old_data(old: Path, new: Path) -> list[str]:
    """Move data from the old in-app 'data' folder to the per-user folder.

    Only runs when the new folder has no database yet, so it never overwrites
    anything. Returns what was moved (for a message at startup).
    """
    try:
        if old.resolve() == new.resolve() or not (old / "forge.db").is_file() or (new / "forge.db").exists():
            return []
    except OSError:
        return []
    new.mkdir(parents=True, exist_ok=True)
    moved = []
    for item in old.iterdir():
        target = new / item.name
        if target.exists():
            continue
        shutil.move(str(item), str(target))  # a rename on the same drive, so the AI model moves instantly
        moved.append(item.name)
    return moved

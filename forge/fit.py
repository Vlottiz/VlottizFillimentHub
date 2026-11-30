"""Will it fit? The plate you just sliced in Orca, against the spools loaded in each toolhead.

When you slice, Orca writes the G-code to a temporary file before you export anything:
    <temp>/orcaslicer_model/<day>/<time>#<pid>#<id>/Metadata/.<pid>.<plate>.gcode
(on Linux and macOS under <temp>/orcaslicer_<uid>/). Its last lines say how many grams each
filament slot uses, so Orbit can check the spools straight after slicing, before you print.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from . import spools

TIGHT = 0.10      # less than 10% to spare: tight
MAX_AGE = 12 * 3600


def temp_roots() -> list[Path]:
    base = Path(tempfile.gettempdir())
    roots = [base / "orcaslicer_model"]
    if hasattr(os, "getuid"):
        roots.append(base / f"orcaslicer_{os.getuid()}" / "orcaslicer_model")
    if hasattr(os, "getuid"):  # Flatpak Orca: its temp folder is $XDG_RUNTIME_DIR/app/<app id>
        run = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "app"
        if run.is_dir():
            for app in run.iterdir():
                if "orcaslicer" in app.name.lower():
                    roots += [app / "orcaslicer_model", app / f"orcaslicer_{os.getuid()}" / "orcaslicer_model"]
    override = os.environ.get("ORCA_TEMP_DIR")
    if override:
        roots.insert(0, Path(override) / "orcaslicer_model")
    return [r for r in roots if r.is_dir()]


def latest_slice(roots: list[Path] | None = None, max_age: float = MAX_AGE) -> Path | None:
    """The newest sliced G-code Orca has written (within the last 12 hours)."""
    best, best_t = None, time.time() - max_age
    for root in roots if roots is not None else temp_roots():
        for f in root.glob("*/*/Metadata/.*.gcode"):
            try:
                t = f.stat().st_mtime
            except OSError:
                continue
            if t > best_t:
                best, best_t = f, t
    return best


def read_slice(path: Path) -> dict:
    raw = path.read_bytes() if path.stat().st_size <= spools.HEAD + spools.TAIL else _ends(path)
    usage = spools.parse_usage(spools.read_gcode_bytes(raw))
    return {**usage, "file": str(path), "sliced_at": path.stat().st_mtime}


def _ends(path: Path) -> bytes:
    with path.open("rb") as f:
        head = f.read(spools.HEAD)
        f.seek(-spools.TAIL, os.SEEK_END)
        return head + b"\n" + f.read()


def verdict(needs_g: float, left_g: float | None) -> str:
    if left_g is None:
        return "unknown"
    if left_g < needs_g:
        return "short"
    if left_g - needs_g < max(needs_g * TIGHT, 15):
        return "tight"
    return "ok"

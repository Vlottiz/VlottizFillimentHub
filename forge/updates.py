"""Updates from inside the app.

Every push to main publishes a GitHub Release (Orbit 1.0.N) with Orbit.exe attached. Orbit
asks GitHub for the latest release a few times a day. Updating downloads the new exe next to
the running one, renames the running exe out of the way (Windows allows renaming a running
exe, just not overwriting it), puts the new one in its place, starts it and quits. The old
exe is deleted the next time Orbit starts. Your data folder is never touched.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = "Vlottiz/VlottizFillimentHub"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = "Orbit.exe"
CHECK_EVERY = 6 * 3600


def parse(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", (v or "").split("+")[0])[:3]) or (0,)


def newer(latest: str | None, current: str) -> bool:
    return bool(latest) and parse(latest) > parse(current)


def _get(url: str, timeout: float = 20, accept: str = "application/vnd.github+json") -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "Orbit-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_release(get=_get) -> dict:
    """The newest published release: version, notes, and the exe's download link."""
    rel = json.loads(get(LATEST).decode("utf-8"))
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == ASSET), None)
    return {"version": str(rel.get("tag_name") or "").lstrip("v"), "name": rel.get("name") or rel.get("tag_name"),
            "notes": (rel.get("body") or "")[:4000], "published": rel.get("published_at"), "page": rel.get("html_url"),
            "url": asset.get("browser_download_url") if asset else None, "size": asset.get("size") if asset else None}


class Updater:
    def __init__(self, current: str, exe: Path | None = None, get=_get):
        self.current = current
        self.exe = exe if exe is not None else (Path(sys.executable) if getattr(sys, "frozen", False) else None)
        self.get = get
        self.state = {"checked_at": 0.0, "latest": None, "error": None}

    def check(self, force: bool = False) -> dict:
        if force or time.time() - self.state["checked_at"] > CHECK_EVERY:
            try:
                self.state.update(latest=latest_release(self.get), error=None)
            except urllib.error.HTTPError as e:
                self.state["error"] = ("No releases published yet: the first one appears after the next change is merged into main."
                                       if e.code == 404 else f"GitHub said {e.code} when checking for updates; it tries again later.")
            except Exception:  # noqa: BLE001 - offline
                self.state["error"] = "Couldn't check for updates (no internet?); it tries again later."
            self.state["checked_at"] = time.time()
        latest = self.state["latest"] or {}
        return {"current": self.current, "latest": latest.get("version"), "available": newer(latest.get("version"), self.current),
                "notes": latest.get("notes"), "page": latest.get("page"), "checked_at": self.state["checked_at"] or None,
                "error": self.state["error"], "can_install": bool(self.exe) and bool(latest.get("url")) and os.name == "nt"}

    def download(self) -> Path:
        """Fetch the new exe next to the running one, and check it's a real Windows program."""
        latest = self.state["latest"] or {}
        if not self.exe or not latest.get("url"):
            raise RuntimeError("No update to install from here (running from the source code? use git pull or the new zip)")
        data = self.get(latest["url"], timeout=300, accept="application/octet-stream")
        if data[:2] != b"MZ" or (latest.get("size") and len(data) != latest["size"]):
            raise RuntimeError("The download didn't look right; nothing was changed. Try again later.")
        new = self.exe.with_name(self.exe.stem + ".new.exe")
        new.write_bytes(data)
        return new

    def swap(self, new: Path) -> Path:
        """Put the new exe where the running one is. Returns the path to start."""
        old = self.exe.with_name(self.exe.stem + ".old.exe")
        old.unlink(missing_ok=True)
        self.exe.rename(old)  # allowed while it runs
        try:
            new.rename(self.exe)
        except OSError:
            old.rename(self.exe)  # put it back: nothing changed
            raise
        return self.exe

    def restart(self, exe: Path) -> None:
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([str(exe), "--after-update"], creationflags=flags, close_fds=True)

    @staticmethod
    def clean_up(exe: Path | None = None) -> None:
        """Delete the previous exe left behind by an update (it's free once the old Orbit has quit)."""
        exe = exe or (Path(sys.executable) if getattr(sys, "frozen", False) else None)
        if exe:
            for leftover in (exe.with_name(exe.stem + ".old.exe"), exe.with_name(exe.stem + ".new.exe")):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass

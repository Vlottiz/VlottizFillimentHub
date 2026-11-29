"""Orbit as a desktop app: its own window (no browser tabs or address bar) and a tray icon.

The window is Microsoft Edge's "app mode" (Edge comes with Windows 10 and 11), with its own
profile folder in Orbit's data folder, so it opens as a separate app window, remembers its
size, and never mixes with your normal browsing. Chrome works the same way; if neither is
found, Orbit opens in your default browser.

The tray icon (pystray) sits next to the clock: Open Orbit, Start with Windows, Open data
folder, Quit. Closing the window leaves Orbit running in the tray, so the Orca hook, phone,
friends and backups keep working; Quit stops everything.
"""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Orbit"


def browser_candidates() -> list[Path]:
    """Chromium browsers that support --app, most likely first."""
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
               r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        return [Path(r) / p for p in rel for r in roots if r]
    if sys.platform == "darwin":
        return [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    return [Path(p) for p in ("/usr/bin/microsoft-edge", "/usr/bin/google-chrome", "/usr/bin/chromium",
                              "/usr/bin/chromium-browser")]


def find_browser(candidates: list[Path] | None = None) -> Path | None:
    return next((p for p in (candidates if candidates is not None else browser_candidates()) if p.is_file()), None)


def window_command(browser: Path, url: str, profile: Path) -> list[str]:
    return [str(browser), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--window-size=1320,900"]


def open_window(url: str, data_dir: Path) -> str:
    """Open Orbit in its own window. Returns how ("app" or "browser")."""
    browser = find_browser()
    if browser:
        try:
            flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flash
            subprocess.Popen(window_command(browser, url, data_dir / "window"), creationflags=flags,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            return "app"
        except OSError:
            pass
    webbrowser.open(url)
    return "browser"


# ------------------------------------------------------------- start with Windows
def startup_command() -> str:
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{exe}" --background'
    return f'"{exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").is_file() else exe}" ' \
           f'"{Path(__file__).resolve().parent.parent / "run.py"}" --background'


def starts_with_windows() -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_start_with_windows(on: bool) -> bool:
    """Start Orbit (in the tray, no window) when you sign in to Windows. Returns the new state."""
    if os.name != "nt":
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    return starts_with_windows()


# ------------------------------------------------------------- tray icon
def icon_image(size: int = 64):
    """Orbit's planet-and-ring logo, drawn with Pillow (no image files needed)."""
    from PIL import Image, ImageDraw
    s = size * 4  # draw big, scale down for smooth edges
    c, r = s / 2, s * 0.28
    stops = [(0, (255, 228, 190)), (.55, (255, 158, 122)), (1, (186, 92, 205))]  # peach centre, rose, violet edge

    def colour(t):
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t <= t1:
                k = (t - t0) / (t1 - t0)
                return tuple(int(a + (b - a) * k) for a, b in zip(c0, c1)) + (255,)
        return stops[-1][1] + (255,)

    planet = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(planet)
    hx, hy = c - r * .3, c - r * .35  # light from the top left
    for i in range(int(r), 0, -1):
        t = i / r
        ox, oy = (hx - c) * (1 - t), (hy - c) * (1 - t)
        d.ellipse((c + ox - i, c + oy - i, c + ox + i, c + oy + i), fill=colour(t))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).ellipse((c - r, c - r, c + r, c + r), fill=255)
    planet.putalpha(mask)

    def ring(front: bool):
        layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        ImageDraw.Draw(layer).ellipse((s * .05, c - s * .15, s * .95, c + s * .15), outline=(236, 228, 255, 240), width=int(s * .05))
        if front:  # only the half that passes in front of the planet
            ImageDraw.Draw(layer).rectangle((0, 0, s, c), fill=(0, 0, 0, 0))
        return layer.rotate(22, resample=Image.BICUBIC, center=(c, c))

    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.alpha_composite(ring(False))
    img.alpha_composite(planet)
    img.alpha_composite(ring(True))
    return img.resize((size, size), Image.LANCZOS)


def run_tray(url: str, data_dir: Path, on_quit, on_ready=None) -> bool:
    """Show the tray icon and block until Quit. Returns False if there's no tray here (then the caller
    just keeps the server running in the foreground)."""
    try:
        import pystray
    except Exception:  # noqa: BLE001 - not installed, or no desktop (e.g. a server)
        return False

    def open_folder(*_):
        if os.name == "nt":
            os.startfile(str(data_dir))  # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(data_dir)])

    def toggle_startup(icon, _item):
        try:
            set_start_with_windows(not starts_with_windows())
        except OSError:
            pass
        icon.update_menu()

    def quit_all(icon, _item):
        icon.stop()
        on_quit()

    items = [pystray.MenuItem("Open Orbit", lambda *_: open_window(url, data_dir), default=True)]
    if os.name == "nt":
        items.append(pystray.MenuItem("Start with Windows", toggle_startup, checked=lambda _i: starts_with_windows()))
    items += [pystray.MenuItem("Open data folder", open_folder), pystray.Menu.SEPARATOR,
              pystray.MenuItem("Quit Orbit", quit_all)]
    try:
        icon = pystray.Icon("Orbit", icon_image(), "Orbit", pystray.Menu(*items))

        def setup(ic):
            ic.visible = True
            if on_ready:
                on_ready(ic)

        icon.run(setup=setup)
        return True
    except Exception:  # noqa: BLE001 - no tray available
        return False

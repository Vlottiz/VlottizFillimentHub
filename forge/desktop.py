"""Orbit as a desktop app: its own window (no browser tabs or address bar) and a tray icon.

The window is Microsoft Edge's "app mode" (Edge comes with Windows 10 and 11), with its own
profile folder in Orbit's data folder, so it opens as a separate app window, remembers its
size, and never mixes with your normal browsing. Chrome works the same way; if neither is
found, Orbit opens in your default browser.

The tray icon (pystray) sits next to the clock: Open Orbit, Start with Windows, Open data
folder, Quit. Closing the window leaves Orbit running in the tray, so the Orca hook, phone,
friends and backups keep working; Quit stops everything.

On Linux the window is Chrome, Chromium, Edge, Brave or Vivaldi in app mode (whichever is
installed, including Flatpak ones), else your default browser. Start at login is an autostart
file (~/.config/autostart/orbit.desktop), and the AppImage adds itself to your app menu. Some
desktops (GNOME without an extension) don't show tray icons, so Settings also has Quit.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Orbit"
LINUX_BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                  "microsoft-edge-stable", "brave-browser", "brave", "vivaldi", "vivaldi-stable"]
FLATPAK_BROWSERS = ["com.google.Chrome", "org.chromium.Chromium", "com.microsoft.Edge", "com.brave.Browser"]


def clean_env() -> dict:
    """The environment for programs Orbit starts (browser, xdg-open, zenity). The Linux build sets
    LD_LIBRARY_PATH to its own libraries, which can break system programs, so put back the original."""
    env = dict(os.environ)
    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
        for key in ("LD_LIBRARY_PATH", "LD_PRELOAD"):
            orig = env.pop(key + "_ORIG", None)  # PyInstaller saves the original here
            if orig is None:
                env.pop(key, None)
            else:
                env[key] = orig
    return env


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
    found = [shutil.which(n) for n in LINUX_BROWSERS]
    exports = [Path(d) / "exports/bin" / app for d in ("/var/lib/flatpak", Path.home() / ".local/share/flatpak")
               for app in FLATPAK_BROWSERS]  # Flatpak browsers have a launcher named after the app id
    return [Path(p) for p in found if p] + exports


def find_browser(candidates: list[Path] | None = None) -> Path | None:
    return next((p for p in (candidates if candidates is not None else browser_candidates()) if p.is_file()), None)


def window_command(browser: Path, url: str, profile: Path) -> list[str]:
    cmd = [str(browser), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
           "--no-default-browser-check", "--window-size=1320,900"]
    if "flatpak" in str(browser):  # sandboxed: it can only use its own profile folder
        cmd = [c for c in cmd if not c.startswith("--user-data-dir")]
    if sys.platform.startswith("linux"):
        cmd.append("--class=Orbit")  # groups it under Orbit's icon in the dock / taskbar
    return cmd


def open_window(url: str, data_dir: Path) -> str:
    """Open Orbit in its own window. Returns how ("app" or "browser")."""
    browser = find_browser()
    if browser:
        try:
            flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flash
            subprocess.Popen(window_command(browser, url, data_dir / "window"), creationflags=flags, env=clean_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
            return "app"
        except OSError:
            pass
    if sys.platform.startswith("linux") and shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", url], env=clean_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return "browser"
        except OSError:
            pass
    webbrowser.open(url)
    return "browser"


def notifier():
    """A desktop notification function for Linux (notify-send), or None."""
    tool = shutil.which("notify-send") if sys.platform.startswith("linux") else None
    if not tool:
        return None

    def notify(title: str, text: str) -> None:
        try:
            subprocess.Popen([tool, "--app-name=Orbit", "--icon=orbit", title, text[:250]], env=clean_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    return notify


# ------------------------------------------------------------- Linux app menu
def launch_target() -> list[str]:
    """How to start this Orbit again: the AppImage file, the built program, or python run.py."""
    if os.environ.get("APPIMAGE"):  # sys.executable is inside a temporary mount
        return [os.environ["APPIMAGE"]]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "run.py")]


def _exec_line(args: list[str]) -> str:
    return " ".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in args)


def desktop_entry(extra: str = "") -> str:
    return ("[Desktop Entry]\nType=Application\nName=Orbit\nGenericName=3D printing filament manager\n"
            "Comment=Filaments, profiles and spools for OrcaSlicer\n"
            f"Exec={_exec_line(launch_target())}{(' ' + extra) if extra else ''}\nIcon=orbit\nTerminal=false\n"
            "Categories=Utility;Graphics;3DGraphics;\nStartupWMClass=Orbit\n")


def install_menu_entry(home: Path | None = None) -> bool:
    """Add Orbit to the Linux app menu (and keep it pointing at the AppImage if you move it)."""
    if not sys.platform.startswith("linux") and home is None:
        return False
    home = home or Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") if home == Path.home() else home / ".local/share"
    entry = data / "applications" / "orbit.desktop"
    icon = data / "icons/hicolor/256x256/apps/orbit.png"
    text = desktop_entry()
    try:
        if not icon.is_file():
            icon.parent.mkdir(parents=True, exist_ok=True)
            icon_image(256).save(icon)
        if not entry.is_file() or entry.read_text() != text:
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_text(text)
            return True
    except OSError:
        pass
    return False


# ------------------------------------------------------------- start with Windows
def startup_command() -> str:
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{exe}" --background'
    return f'"{exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").is_file() else exe}" ' \
           f'"{Path(__file__).resolve().parent.parent / "run.py"}" --background'


def autostart_file(home: Path | None = None) -> Path:
    home = home or Path.home()
    base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") if home == Path.home() else home / ".config"
    return base / "autostart" / "orbit.desktop"


def can_start_at_login() -> bool:
    return os.name == "nt" or sys.platform.startswith("linux")


def starts_at_login() -> bool:
    if sys.platform.startswith("linux"):
        return autostart_file().is_file()
    return starts_with_windows()


def set_start_at_login(on: bool) -> bool:
    """Start Orbit (in the tray, no window) when you sign in. Returns the new state."""
    if sys.platform.startswith("linux"):
        f = autostart_file()
        if on:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(desktop_entry("--background") + "X-GNOME-Autostart-enabled=true\n")
        else:
            f.unlink(missing_ok=True)
        return starts_at_login()
    return set_start_with_windows(on)


def login_label() -> str:
    return "Start with Windows" if os.name == "nt" else "Start at login"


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
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(data_dir)], env=clean_env())

    def toggle_startup(icon, _item):
        try:
            set_start_at_login(not starts_at_login())
        except OSError:
            pass
        icon.update_menu()

    def quit_all(icon, _item):
        icon.stop()
        on_quit()

    items = [pystray.MenuItem("Open Orbit", lambda *_: open_window(url, data_dir), default=True)]
    if can_start_at_login():
        items.append(pystray.MenuItem(login_label(), toggle_startup, checked=lambda _i: starts_at_login()))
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

"""Start Orbit: the server, its own app window, and the tray icon."""

import argparse
import os
import socket
import sys
import threading
import time

import uvicorn

from forge import desktop, paths
from forge.app import DATA_DIR, create_app


def _quiet_output() -> None:
    """The packaged app has no console window: send messages to orbit.log in the data folder.
    (Without a console, Python has no stdout at all, which some libraries trip over.)"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = open(DATA_DIR / "orbit.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        log = open(os.devnull, "w")  # noqa: SIM115
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


def _message_box(text: str) -> None:
    """Show an error when there's no console to print it to."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "Orbit", 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    print(text)


def _no_quick_edit() -> None:
    """Windows: clicking inside this window ("QuickEdit") pauses the whole app until a key is pressed,
    which looks like a freeze. Turn that off for this window."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = ctypes.c_uint32()
        if k32.GetConsoleMode(handle, ctypes.byref(mode)):
            # drop ENABLE_QUICK_EDIT_MODE (0x40); ENABLE_EXTENDED_FLAGS (0x80) makes it stick
            k32.SetConsoleMode(handle, (mode.value & ~0x40) | 0x80)
    except Exception:  # noqa: BLE001 - never stop the app over this
        pass


def _crash_log():
    """Keep a record of crashes, including hard ones that close the window, in the data folder."""
    import faulthandler
    import time
    import traceback
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = open(DATA_DIR / "crash.log", "a", encoding="utf-8")  # noqa: SIM115 - open for the app's lifetime
    except OSError:
        return None
    faulthandler.enable(file=log, all_threads=True)

    def write(kind, exc_type, exc, tb):
        log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {kind}\n")
        log.write("".join(traceback.format_exception(exc_type, exc, tb)))
        log.flush()

    sys.excepthook = lambda t, e, tb: (write("error", t, e, tb), sys.__excepthook__(t, e, tb))
    threading.excepthook = lambda a: write(f"error in thread {a.thread.name if a.thread else '?'}",
                                           a.exc_type, a.exc_value, a.exc_traceback)
    return log


def _port_in_use(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def ask_print_anyway(job: str, short: list[dict]) -> bool:
    """Yes/No box over Orca (Windows). Anywhere else, or if it can't be shown: carry on."""
    lines = "\n".join(f"  T{s['slot']}: {s['spool']} has about {s['left_g']} g left; this print needs {s['needs_g']} g."
                      for s in short)
    text = (f"Not enough filament for {job}:\n\n{lines}\n\nPrint anyway?\n\n"
            "Yes: export/send it as normal.\nNo: stop, so you can swap in a fuller spool first.")
    if os.name != "nt":
        return True
    try:
        import ctypes
        # MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND; IDYES = 6
        return ctypes.windll.user32.MessageBoxW(None, text, "Orbit", 0x04 | 0x30 | 0x40000 | 0x10000) == 6
    except Exception:  # noqa: BLE001
        return True


def report(gcode: str, port: int) -> int:
    """Orca's post-processing hook: tell the running app what this print uses.

    Orca runs this after every slice you export or send, with the G-code file's path, and waits
    for it. It only reads the file, never changes it. If a spool won't last the print, it asks
    "Print anyway?": No returns an error, which stops Orca exporting or sending it, and gives the
    grams back to the spool.
    """
    import json
    import os
    import urllib.request
    from pathlib import Path

    from forge import spools

    try:
        raw = Path(gcode).read_bytes()
    except OSError as e:
        print(f"Orbit: couldn't read {gcode}: {e}")
        return 0
    usage = spools.parse_usage(spools.read_gcode_bytes(raw))
    # Orca gives the real output name here; the path it passes may be a temp file.
    job = Path(os.environ.get("SLIC3R_PP_OUTPUT_NAME") or gcode).stem
    body = json.dumps({"job": job, "usage": usage}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/usage/report", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            res = json.loads(r.read())
        print("Orbit:", res.get("message"))
        if res.get("short") and res.get("ask", True) and not ask_print_anyway(job, res["short"]):
            for uid in res.get("recorded") or []:  # it's not printing: nothing used
                put = urllib.request.Request(f"http://127.0.0.1:{port}/api/usage/{uid}", method="PUT",
                                             data=json.dumps({"status": "not_printed"}).encode(),
                                             headers={"Content-Type": "application/json"})
                try:
                    urllib.request.urlopen(put, timeout=5).close()
                except OSError:
                    pass
            print("Orbit: stopped, not enough filament. Swap the spool and export again.")
            return 1  # Orca stops exporting/sending when a post-processing script fails
    except OSError:
        # The app isn't open: keep the numbers so they're counted next time it starts.
        from forge.app import DATA_DIR
        pending = DATA_DIR / "pending_usage.jsonl"
        pending.parent.mkdir(parents=True, exist_ok=True)
        with pending.open("a", encoding="utf-8") as f:
            f.write(body.decode() + "\n")
        print("Orbit isn't running; this print will be counted when it starts.")
    return 0


def main() -> None:
    _quiet_output()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(line_buffering=True)
        except (OSError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Orbit")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", "--no-window", dest="no_window", action="store_true", help="don't open a window")
    ap.add_argument("--background", action="store_true", help="start in the tray only (used when starting with Windows)")
    ap.add_argument("--no-tray", action="store_true", help="no tray icon: run in the foreground (servers, tests)")
    ap.add_argument("--report", metavar="GCODE", help="(used by Orca) count the filament a G-code file uses")
    ap.add_argument("--after-update", action="store_true", help=argparse.SUPPRESS)
    args, _extra = ap.parse_known_args()
    if args.report:
        sys.exit(report(args.report, args.port))
    url = f"http://127.0.0.1:{args.port}"

    if args.after_update:  # the old Orbit is closing: wait for it to let go of the port
        for _ in range(60):
            if not _port_in_use(args.port):
                break
            time.sleep(0.5)
    from forge.updates import Updater
    Updater.clean_up()  # the previous exe, left behind by an update

    if _port_in_use(args.port):
        # Already running (double-clicked again, or started with Windows): just show the window.
        print(f"Orbit is already running at {url}")
        if not args.no_window:
            desktop.open_window(url, DATA_DIR)
        return

    # Older versions kept data inside the app folder; move it to the per-user folder once.
    moved = paths.migrate_old_data(paths.app_dir() / "data", DATA_DIR)
    if moved:
        print(f"Moved your data to {DATA_DIR} ({', '.join(moved)}).")
    print(f"Your data folder: {DATA_DIR}")
    _no_quick_edit()
    _crash_log()

    # Bound to 127.0.0.1 so only this computer can reach it (the phone has its own, separate listener).
    app = create_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning"))
    if args.no_tray:
        if not args.no_window and not args.background:
            threading.Timer(1.0, lambda: desktop.open_window(url, DATA_DIR)).start()
        print(f"Orbit running at {url}. Press Ctrl+C to quit.")
        server.run()
        return

    worker = threading.Thread(target=server.run, name="orbit-server", daemon=True)
    worker.start()
    for _ in range(100):  # wait for it to be ready before opening the window
        if server.started or not worker.is_alive():
            break
        time.sleep(0.1)
    if not worker.is_alive():
        raise RuntimeError(f"Orbit couldn't start its server on port {args.port}")
    if not args.no_window and not args.background:
        desktop.open_window(url, DATA_DIR)
    print(f"Orbit running at {url}")

    def stop():
        server.should_exit = True  # shuts down cleanly: the AI stops, data is saved
        if tray_icon:
            try:
                tray_icon[0].stop()
            except Exception:  # noqa: BLE001
                pass

    tray_icon: list = []
    app.state.quit = stop  # used to restart after an update

    def tray_ready(icon):  # Windows notifications from the tray: e.g. "not enough filament"
        tray_icon.append(icon)
        app.state.notify = lambda title, text: icon.notify(text[:250], title)

    if not desktop.run_tray(url, DATA_DIR, stop, on_ready=tray_ready):
        print("No tray available: Orbit keeps running here. Press Ctrl+C to quit.")
        try:
            while worker.is_alive():
                worker.join(0.5)
        except KeyboardInterrupt:
            stop()
    worker.join(15)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # there's no console window: say so in a message box
        _message_box(f"Orbit stopped with an error:\n\n{e}\n\nDetails are in {DATA_DIR / 'crash.log'}")
        raise

"""Count prints from the printer itself (Klipper printers with Moonraker, like the Snapmaker U1).

The Orca hook only runs when the print settings in use carry it. A project file (a downloaded
.3mf), Orca's calibration prints, or a print started from the printer's screen don't, so those
prints were never counted. Moonraker keeps a history of every job:

    GET /server/history/list          → job_id, filename, status, filament_used (mm), metadata
    GET /server/files/gcodes/<file>   → the G-code itself (Orbit reads only its start and end)

Orbit checks it every minute. A finished job is counted from its G-code (grams per toolhead and
the filament preset in each, exactly as Orca wrote them). A cancelled or failed job is counted
for the share it really used (filament_used / filament_total).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import orca_link, spools

TIMEOUT = 5
DEFAULT_PORT = 7125  # Moonraker's own port; the printer's web page (port 80) usually forwards to it too


class PrinterError(Exception):
    pass


def base_urls(host: str) -> list[str]:
    """'192.168.1.50', 'u1.local:7125' or 'http://192.168.1.50' → URLs to try, most likely first."""
    host = (host or "").strip().rstrip("/")
    if not host:
        return []
    if "://" not in host:
        host = "http://" + host
    u = urllib.parse.urlsplit(host)
    base = f"{u.scheme}://{u.netloc}"
    if u.port:
        return [base]
    return [base, f"{u.scheme}://{u.hostname}:{DEFAULT_PORT}"]


def _get(url: str, timeout: float = TIMEOUT, headers: dict | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": "Orbit", **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - a printer on your network


def _json(url: str, get=_get) -> dict:
    with get(url) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data.get("result", data) if isinstance(data, dict) else {}


def connect(host: str, get=_get) -> str:
    """The first address that answers as Moonraker. Raises PrinterError with a friendly reason."""
    last = "no address"
    for base in base_urls(host):
        try:
            info = _json(base + "/server/info", get)
            if "klippy_state" in info or "moonraker_version" in info or "components" in info:
                return base
            last = f"{base} answered, but not as Moonraker"
        except urllib.error.HTTPError as e:
            last = (f"{base} needs an API key (Moonraker said {e.code}): allow your network in moonraker.conf's "
                    "[authorization] trusted_clients") if e.code in (401, 403) else f"{base} said {e.code}"
        except (OSError, ValueError) as e:
            last = f"couldn't reach {base} ({getattr(e, 'reason', e)})"
    raise PrinterError(last)


def history(base: str, limit: int = 30, get=_get) -> list[dict]:
    """Recent jobs, newest first."""
    data = _json(f"{base}/server/history/list?limit={limit}&order=desc", get)
    return [j for j in data.get("jobs") or [] if isinstance(j, dict)]


def read_gcode_ends(base: str, filename: str, get=_get) -> bytes:
    """The first and last part of a G-code on the printer: where Orca writes the grams and presets."""
    url = f"{base}/server/files/gcodes/{urllib.parse.quote(filename)}"
    head_n, tail_n = spools.HEAD, spools.TAIL
    with get(url, timeout=20, headers={"Range": f"bytes=0-{head_n - 1}"}) as r:
        partial = r.status == 206
        head = r.read(head_n)
        if not partial:  # no Range support: read through, keeping the end
            tail = b""
            while chunk := r.read(1 << 20):
                tail = (tail + chunk)[-tail_n:]
            return head + b"\n" + tail
        size = _total_size(r.headers.get("Content-Range"))
    if size is not None and size <= head_n:
        return head
    with get(url, timeout=20, headers={"Range": f"bytes=-{tail_n}"}) as r:
        return head + b"\n" + r.read(tail_n + 1)


def _total_size(content_range: str | None) -> int | None:
    m = re.search(r"/(\d+)\s*$", content_range or "")
    return int(m.group(1)) if m else None


def job_usage(base: str, job: dict, get=_get) -> dict:
    """What the job used, from its G-code: {slots: [...], total_g, ...} as spools.parse_usage gives."""
    raw = read_gcode_ends(base, job["filename"], get)
    return spools.parse_usage(spools.read_gcode_bytes(raw))


def finished_share(job: dict) -> float:
    """How much of the planned filament a job really used (1.0 for a completed print)."""
    if job.get("status") == "completed":
        return 1.0
    used = float(job.get("filament_used") or 0)
    total = float((job.get("metadata") or {}).get("filament_total") or 0)
    return max(0.0, min(1.0, used / total)) if total > 0 else 0.0


def job_name(job: dict) -> str:
    name = Path(str(job.get("filename") or "Print")).name
    for ext in (".gcode.3mf", ".gcode", ".3mf"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name


def host_from_orca(orca_printer: str | None, root: Path | None = None) -> str | None:
    """The printer address saved in Orca (printer settings → Connection / the device tab)."""
    if not orca_printer:
        return None
    files = orca_link.machine_files(root)
    cfg = orca_link.resolve(orca_printer, files) if orca_printer in files else {}
    host = cfg.get("print_host") or cfg.get("print_host_webui")
    if isinstance(host, list):
        host = host[0] if host else None
    host = str(host or "").strip()
    if not host:
        return None
    port = str(cfg.get("printhost_port") or "").strip()
    if port and not urllib.parse.urlsplit(host if "://" in host else "http://" + host).port:
        host = f"{host.rstrip('/')}:{port}"
    return host


# ------------------------------------------------------------- camera, lights, home, level
LIGHT_TYPES = ("led", "neopixel", "dotstar", "pca9533", "pca9632", "output_pin")
LIGHT_WORDS = ("light", "lamp", "led", "caselight", "chamber", "illum")


def _post(url: str, body: dict, timeout: float = TIMEOUT):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"User-Agent": "Orbit", "Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - a printer on your network


def web_base(base: str) -> str:
    """Where the printer's web page (and camera) lives: Moonraker's address without its own port."""
    u = urllib.parse.urlsplit(base)
    return f"{u.scheme}://{u.hostname}" if u.port == DEFAULT_PORT else base


def webcams(base: str, get=_get) -> list[dict]:
    try:
        data = _json(f"{base}/server/webcams/list", get)
    except (OSError, ValueError):
        return []
    out = []
    for w in data.get("webcams") or []:
        if not isinstance(w, dict) or w.get("enabled") is False:
            continue
        stream, snap = str(w.get("stream_url") or ""), str(w.get("snapshot_url") or "")
        absolute = lambda u: (web_base(base) + u) if u.startswith("/") else u  # noqa: E731
        out.append({"name": w.get("name") or "Camera", "service": w.get("service") or "mjpegstreamer",
                    "stream": absolute(stream) if stream else None, "snapshot": absolute(snap) if snap else None,
                    "flip_h": bool(w.get("flip_horizontal")), "flip_v": bool(w.get("flip_vertical")),
                    "rotation": int(w.get("rotation") or 0)})
    return out


def objects(base: str, get=_get) -> list[str]:
    return [str(o) for o in _json(f"{base}/printer/objects/list", get).get("objects") or []]


def light_objects(objs: list[str]) -> list[dict]:
    out = []
    for o in objs:
        kind, _, name = o.partition(" ")
        if kind in LIGHT_TYPES and name and (kind != "output_pin" or any(w in name.lower() for w in LIGHT_WORDS)):
            out.append({"object": o, "kind": kind, "name": name})
    return out


def query(base: str, objs: list[str], get=_get) -> dict:
    if not objs:
        return {}
    qs = "&".join(urllib.parse.quote(o) for o in objs)
    return _json(f"{base}/printer/objects/query?{qs}", get).get("status") or {}


def light_on(kind: str, st: dict) -> bool | None:
    if kind == "output_pin":
        v = st.get("value")
        return None if v is None else float(v) > 0
    data = st.get("color_data")
    if not data:
        return None
    return any(float(c) > 0 for px in data for c in px)


def light_gcode(light: dict, on: bool, channels: int = 3) -> str:
    v = 1 if on else 0
    if light["kind"] == "output_pin":
        return f"SET_PIN PIN={light['name']} VALUE={v}"
    return f"SET_LED LED={light['name']} RED={v} GREEN={v} BLUE={v}" + (f" WHITE={v}" if channels >= 4 else "")


def level_steps(objs: list[str]) -> list[str]:
    """Home, square the gantry if the printer can, then probe a bed mesh: Klipper's standard commands."""
    names = {o.split(" ")[0] for o in objs}
    steps = ["G28"]
    if "quad_gantry_level" in names:
        steps += ["QUAD_GANTRY_LEVEL", "G28 Z"]
    elif "z_tilt" in names:
        steps += ["Z_TILT_ADJUST", "G28 Z"]
    if "bed_mesh" in names:
        steps += ["BED_MESH_CALIBRATE"]
    return steps if len(steps) > 1 else []


def run_gcode(base: str, script: str, post=_post, timeout: float = 900) -> None:
    """Send G-code; Moonraker answers when it's done (levelling can take minutes)."""
    with post(f"{base}/printer/gcode/script", {"script": script}, timeout=timeout) as r:
        r.read()


# Cameras Moonraker doesn't list. The Snapmaker U1's stock camera saves a still picture while its camera
# is active (the Snapmaker app and Orca's Device tab start it); community camera add-ons serve snapshots here.
STILL_PATHS = ("/server/files/camera/monitor.jpg", "/webcam/?action=snapshot", "/webcam/snapshot.jpg")


def read_still(url: str, get=_get) -> tuple[bytes, float | None]:
    """A camera picture and how old it is (seconds, from Last-Modified; None if the printer doesn't say)."""
    from email.utils import parsedate_to_datetime
    import time as _time
    with get(url, timeout=6) as r:
        data = r.read(8_000_000)
        modified = (r.headers or {}).get("Last-Modified") if hasattr(r, "headers") else None
    if data[:3] != b"\xff\xd8\xff":
        raise ValueError("not a JPEG")
    age = None
    if modified:
        try:
            age = max(0.0, _time.time() - parsedate_to_datetime(modified).timestamp())
        except (TypeError, ValueError):
            age = None
    return data, age


def find_still(base: str, get=_get) -> str | None:
    """The first of STILL_PATHS (on Moonraker, then on the printer's web page) that gives a picture."""
    for root in dict.fromkeys([base, web_base(base)]):
        for path in STILL_PATHS:
            try:
                read_still(root + path, get)
                return root + path
            except (OSError, ValueError):
                continue
    return None


# ------------------------------------------------------------- waking the U1's stock camera
# The stock camera only renews monitor.jpg for about a minute after a "camera.start_monitor" call,
# and Moonraker takes that call over its WebSocket only. A tiny WebSocket client, so Orbit needs nothing extra.
def ws_call(base: str, method: str, params: dict | None = None, timeout: float = 6) -> dict:
    """One JSON-RPC call over Moonraker's WebSocket; returns the reply (raises on error or no answer)."""
    import base64
    import os as _os
    import socket
    import struct
    u = urllib.parse.urlsplit(base)
    if u.scheme != "http":
        raise PrinterError("only plain http printers are supported for this")
    host, port = u.hostname, u.port or 80
    key = base64.b64encode(_os.urandom(16)).decode()
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall((f"GET /websocket HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: Orbit\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(4096)
            if not chunk:
                raise PrinterError("the printer closed the connection")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise PrinterError("the printer didn't accept a WebSocket connection")
        buf = head.split(b"\r\n\r\n", 1)[1]
        payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}, "id": 4242}).encode()
        mask = _os.urandom(4)
        n = len(payload)
        hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
        s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

        def take(k: int) -> bytes:
            nonlocal buf
            while len(buf) < k:
                chunk = s.recv(65536)
                if not chunk:
                    raise PrinterError("the printer closed the connection")
                buf += chunk
            out, buf = buf[:k], buf[k:]
            return out

        for _ in range(200):  # skip status messages until our reply arrives
            b0, b1 = take(2)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", take(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", take(8))[0]
            data = take(length)
            if b0 & 0x0F == 0x8:
                raise PrinterError("the printer closed the connection")
            if b0 & 0x0F != 0x1:
                continue
            try:
                msg = json.loads(data)
            except ValueError:
                continue
            if msg.get("id") == 4242:
                if msg.get("error"):
                    raise PrinterError(str((msg["error"] or {}).get("message") or msg["error"]))
                return msg.get("result") or {}
    raise PrinterError("no answer from the printer")


def wake_camera(base: str, call=ws_call) -> None:
    """Ask the Snapmaker U1's stock camera to keep renewing its picture (about a minute)."""
    call(base, "camera.start_monitor", {"domain": "lan", "interval": 0})

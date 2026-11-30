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

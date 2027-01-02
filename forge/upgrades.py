"""Add-ons fitted to a printer that have their own small web server: Orbit shows and controls the ones you have.

status_bar   the BIQU PopStatus light bar with Pulsar (or popstatus-custom) firmware. The firmware it ships with
             has no way in for other apps, so that one can't be controlled.
driver_fan   the ESP32 stepper driver fan (Korvix's esp32-tmc2240-fan-controller, or the fan-curve version of it).

Both answer GET /api/status and GET / POST /api/config with JSON.
"""
from __future__ import annotations

import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor

TIMEOUT = 4
KINDS = {
    "status_bar": {"label": "PopStatus light bar", "maker": "BIQU", "names": ["pulsar.local", "popstatus.local"],
                   "about": "Shows what the printer is doing in light. Needs Pulsar firmware on the bar.",
                   "url": "https://github.com/Vlottiz/U1-StatusBar"},
    "driver_fan": {"label": "Stepper driver fan", "maker": "ESP32", "names": ["fanctl-tmc.local"],
                   "about": "A small ESP32 that cools the stepper drivers by their temperature.",
                   "url": "https://github.com/Korvix/esp32-tmc2240-fan-controller"},
}
DRV_POINTS, CHM_POINTS = 4, 3


class UpgradeError(Exception):
    """Something to tell the user."""


class NoAnswer(UpgradeError):
    """The add-on didn't answer, or something else did."""


def clean_host(host: str | None) -> str:
    """'http://192.168.1.60/' → '192.168.1.60'. Only a name or address (and port): no paths."""
    host = re.sub(r"^https?://", "", (host or "").strip(), flags=re.I).split("/")[0]
    if host and not re.fullmatch(r"[A-Za-z0-9._-]+(:\d{1,5})?", host):
        raise UpgradeError("That doesn't look like a network address. Use something like 192.168.1.60")
    return host


def _http(method: str, url: str, body: dict | None = None, timeout: float = TIMEOUT) -> str:
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"User-Agent": "Orbit", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - a device on your network
        return r.read(200_000).decode("utf-8", "replace")


def _call(http, method: str, host: str, path: str, body: dict | None = None, timeout: float = TIMEOUT) -> str:
    try:
        return http(method, f"http://{host}{path}", body, timeout)
    except urllib.error.HTTPError as e:
        raise NoAnswer(f"{host} said {e.code}") from e
    except (OSError, ValueError) as e:
        raise NoAnswer(f"Can't reach {host}. Is it switched on and on your Wi-Fi?") from e


def _get(http, host: str, path: str, timeout: float = TIMEOUT) -> dict:
    try:
        data = json.loads(_call(http, "GET", host, path, None, timeout))
    except ValueError:
        data = None
    return data if isinstance(data, dict) else {}


def kind_of(status: dict) -> str | None:
    if "pwm" in status and "rpm" in status and "tempX" in status:
        return "driver_fan"
    if "fw" in status and "link" in status and "state" in status:
        return "status_bar"
    return None


def read(kind: str, host: str, http=_http) -> dict:
    """What the add-on is doing and how it's set, in the few fields Orbit shows."""
    st = _get(http, host, "/api/status")
    if kind_of(st) != kind:
        raise NoAnswer(f"{host} answered, but it isn't a {KINDS[kind]['label'].lower()} Orbit can control"
                       + (" (the bar needs Pulsar firmware)" if kind == "status_bar" else ""))
    cfg = _get(http, host, "/api/config")
    return (_read_bar if kind == "status_bar" else _read_fan)(st, cfg, host, http)


def _read_bar(st: dict, cfg: dict, host: str, http) -> dict:
    effects = []
    for i, e in enumerate(_get(http, host, "/api/meta").get("effects") or []):
        if isinstance(e, str):  # popstatus-custom: names only
            effects.append({"id": i, "name": e, "group": None, "c1": None, "c2": None, "colours": 2, "flashy": False})
        elif isinstance(e, list) and len(e) >= 7 and e[6]:  # Pulsar: [name, group, colour, colour, colours used, flashes, in menus]
            effects.append({"id": i, "name": e[0], "group": e[1], "c1": e[2], "c2": e[3], "colours": e[4], "flashy": bool(e[5])})
    look, night = cfg.get("manualLook") or {}, cfg.get("night")
    return {"state": st.get("state"), "link": bool(st.get("link")), "version": st.get("fw"),
            "on": bool(cfg.get("on")), "master": cfg.get("master"), "manual": bool(cfg.get("manual")),
            "triple": bool(cfg.get("triple")), "night": bool(night.get("on")) if isinstance(night, dict) else None,
            "look": {k: look.get(k) for k in ("effect", "c1", "c2", "speed")}, "effects": effects}


def _read_fan(st: dict, cfg: dict, _host: str, _http_fn) -> dict:
    temps = [st[k] for k in ("tempX", "tempY") if isinstance(st.get(k), (int, float))]
    out = {"driver_temp": max(temps) if temps else None, "chamber_temp": st.get("tempChamber"), "fan": st.get("pwm"),
           "rpm": st.get("rpm"), "stalled": bool(st.get("stalled")), "failsafe": bool(st.get("failsafe")),
           "printer_ok": bool(st.get("moonOk")), "testing": bool(st.get("manual")), "cooling": st.get("mode") == 4,
           "cooldown_left": st.get("cooldownRemain") or 0, "version": st.get("version"),
           "target": cfg.get("targetTemp"), "curves": None}
    if "drvT0" in cfg:  # the fan-curve version
        out["curves"] = {"mode": cfg.get("controlMode"), "cooldown": bool(cfg.get("cooldownEnable")),
                         "cooldown_min": cfg.get("cooldownMin"), "driver_off": cfg.get("drvOff"), "chamber_off": cfg.get("chmOff"),
                         "driver": [[cfg.get(f"drvT{i}"), cfg.get(f"drvP{i}")] for i in range(DRV_POINTS)],
                         "chamber": [[cfg.get(f"chmT{i}"), cfg.get(f"chmP{i}")] for i in range(CHM_POINTS)]}
    return out


# ------------------------------------------------------------- changing things
def _num(v, lo: float, hi: float, what: str, whole: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise UpgradeError(f"{what} has to be between {lo:g} and {hi:g}")
    return int(v) if whole else float(v)


def _points(rows, n: int, prefix: str, what: str) -> dict:
    if not isinstance(rows, list) or len(rows) != n or any(not isinstance(r, list) or len(r) != 2 for r in rows):
        raise UpgradeError(f"The {what} curve needs {n} points")
    out, last = {}, None
    for i, (t, p) in enumerate(rows):
        t, p = _num(t, 10, 130, "Temperature"), _num(p, 0, 100, "Fan speed")
        if last and (t < last[0] + 1 or p < last[1]):
            raise UpgradeError(f"The {what} curve has to go up: each point hotter than the one before, and not slower")
        last = (t, p)
        out[f"{prefix}T{i}"], out[f"{prefix}P{i}"] = t, p
    return out


def bar_changes(ch: dict) -> dict:
    out: dict = {}
    for k in ("on", "manual"):
        if k in ch:
            out[k] = bool(ch[k])
    if "master" in ch:
        out["master"] = _num(ch["master"], 1, 100, "Brightness", whole=True)
    if "night" in ch:
        out["night"] = {"on": bool(ch["night"])}
    if ch.get("look"):
        look: dict = {}
        for k, v in ch["look"].items():
            if k == "effect":
                look[k] = _num(v, 0, 255, "Effect", whole=True)
            elif k == "speed":
                look[k] = _num(v, 1, 100, "Speed", whole=True)
            elif k in ("c1", "c2"):
                v = str(v).lstrip("#")
                if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
                    raise UpgradeError("A colour is six characters, like FF8800")
                look[k] = v.upper()
        out["manualLook"] = look
        out["triple"] = False  # three-in-one would cover the look you just picked
    return out


def fan_changes(ch: dict) -> dict:
    out: dict = {}
    if "target" in ch:
        out["targetTemp"] = _num(ch["target"], 20, 110, "Target temperature")
    if "mode" in ch:
        out["controlMode"] = _num(ch["mode"], 0, 1, "Control method", whole=True)
    if "cooldown" in ch:
        out["cooldownEnable"] = bool(ch["cooldown"])
    if "cooldown_min" in ch:
        out["cooldownMin"] = _num(ch["cooldown_min"], 1, 240, "Cooldown time", whole=True)
    if "driver" in ch:
        out |= _points(ch["driver"], DRV_POINTS, "drv", "driver")
    if "chamber" in ch:
        out |= _points(ch["chamber"], CHM_POINTS, "chm", "chamber")
    for key, name, first in (("driver_off", "drvOff", "drvT0"), ("chamber_off", "chmOff", "chmT0")):
        if key in ch:
            out[name] = _num(ch[key], 0, 129, "The off temperature")
            if first in out and out[name] > out[first] - 1:
                raise UpgradeError("The off temperature has to be below the curve's first point")
    return out


def change(kind: str, host: str, ch: dict, http=_http) -> dict:
    """Apply the changes asked for, then read back what the add-on really did."""
    if kind == "driver_fan" and "test" in ch:  # force a speed for 10 seconds; 0 stops a test
        pct = _num(ch["test"], 0, 100, "Fan speed")
        if pct:
            _call(http, "POST", host, "/api/test", {"pct": pct, "ms": 10000})
        else:
            _call(http, "POST", host, "/api/test/stop", {})
        return read(kind, host, http)
    body = (bar_changes if kind == "status_bar" else fan_changes)(ch)
    if not body:
        raise UpgradeError("Nothing to change")
    _call(http, "POST", host, "/api/config", body)
    return read(kind, host, http)


# ------------------------------------------------------------- the driver fan's graph
def _mean(rows: list, k: int) -> float | None:
    vals = [r[k] for r in rows if isinstance(r[k], (int, float))]
    return round(sum(vals) / len(vals), 1) if vals else None


class FanHistory:
    """Each driver fan's readings: [time, driver °C, chamber °C, fan %, rpm]. The last hours are kept in memory,
    every one of them; whole minutes are averaged for the database, so the graph is still there after a restart.

    Read in the background, so the graph is already there when you open the Printers page."""
    EVERY = 5          # seconds between readings
    HOURS = 6          # in memory
    DAYS = 7           # in the database
    PAUSE = 30         # seconds to leave a fan alone that didn't answer
    BUCKETS = 240      # the most points a graph gets

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], deque] = {}
        self.pause: dict[tuple[str, str], float] = {}
        self.minute: dict[str, tuple[int, list]] = {}   # printer id → the minute being filled, and its readings
        self.done: list[tuple] = []                     # whole minutes waiting to be saved
        self.lock = threading.Lock()

    def sample(self, fans: dict[str, str], http=_http, now: float | None = None) -> dict[tuple[str, str], dict | None]:
        """Take one reading of every fan ({printer id: address}), and forget fans you no longer have.

        Returns what each fan said, or None if it didn't answer (fans being left alone for now aren't in it)."""
        now = time.time() if now is None else now
        keys, said = set(fans.items()), {}
        self._close_minutes(int(now // 60))
        with self.lock:
            self.rows = {k: v for k, v in self.rows.items() if k in keys}
        for key in keys:
            if self.pause.get(key, 0) > now:
                continue
            try:
                st = _get(http, key[1], "/api/status")
                if kind_of(st) != "driver_fan":
                    raise NoAnswer(key[1])
            except UpgradeError:
                self.pause[key] = now + self.PAUSE
                said[key] = None
                continue
            f = said[key] = _read_fan(st, {}, key[1], http)
            row = (now, f["driver_temp"], f["chamber_temp"], f["fan"], f["rpm"])
            with self.lock:
                self.rows.setdefault(key, deque(maxlen=self.HOURS * 3600 // self.EVERY)).append(row)
                self.minute.setdefault(key[0], (int(now // 60), []))[1].append(row)
        return said

    def _close_minutes(self, current: int | None) -> None:
        with self.lock:
            for pid, (m, rows) in list(self.minute.items()):
                if m != current:
                    self.done.append((int(pid), m * 60, *(_mean(rows, k) for k in range(1, 5))))
                    del self.minute[pid]

    def to_save(self, everything: bool = False) -> list[tuple]:
        """The minutes that are finished since last time (everything: the one being filled too, when Orbit closes)."""
        if everything:
            self._close_minutes(None)
        with self.lock:
            out, self.done = self.done, []
        return out

    def points(self, pid: str, host: str, minutes: int, now: float | None = None, saved=None) -> dict:
        """Evenly spaced averages over the last minutes. Nothing was read: None, so the line has a gap.

        `saved(start, end)` gives the minutes in the database, for the time before the ones in memory."""
        now = time.time() if now is None else now
        minutes = max(1, min(minutes, self.DAYS * 1440))
        n = min(self.BUCKETS, minutes * 60 // (2 * self.EVERY))
        step, start = minutes * 60 / n, now - minutes * 60
        with self.lock:
            rows = [r for r in self.rows.get((pid, host), ()) if r[0] >= start]
        split = rows[0][0] if rows else now
        rows = (saved(start, split) if saved else []) + rows
        groups: list[list] = [[] for _ in range(n)]
        for r in rows:
            i = int((r[0] - start) / step)
            if 0 <= i <= n:
                groups[min(i, n - 1)].append(r)
        points = [[round(start + (i + .5) * step, 1), *(_mean(g, k) for k in range(1, 5))] for i, g in enumerate(groups)]
        filled = [i for i, g in enumerate(groups) if g]
        for a, b in zip(filled, filled[1:]):  # saved minutes are a minute apart: that's a line, not a gap
            if b - a > 1 and groups[a][-1][0] < split and groups[b][0][0] - groups[a][-1][0] <= 90:
                for i in range(a + 1, b):
                    w = (i - a) / (b - a)
                    points[i][1:] = [None if p is None or q is None else round(p + (q - p) * w, 1)
                                     for p, q in zip(points[a][1:], points[b][1:])]
        return {"start": start, "end": now, "minutes": minutes, "points": points}


# ------------------------------------------------------------- when the driver fan needs you
class FanWatch:
    """Spots a driver fan that needs attention, and says so once, not every few seconds.

    stalled: it should be turning and isn't. hot: the drivers stay hot. gone: no answer while a print is running."""
    HOT, COOL = 90, 80                                 # °C: too hot from HOT, over again below COOL
    AFTER = {"stalled": 10, "hot": 30, "gone": 60}     # seconds it has to last, so a blip isn't an alert
    AGAIN = 300                                        # seconds it has to be fine before the same problem is news again

    def __init__(self) -> None:
        self.state: dict[tuple, dict] = {}

    def check(self, said: dict[tuple[str, str], dict | None], fans: dict[str, str], printing, now: float | None = None) -> list[tuple[str, str, dict | None]]:
        """New problems as (printer id, problem, reading). `printing(pid)` is only asked about a fan that's gone quiet."""
        now = time.time() if now is None else now
        keys = set(fans.items())
        self.state = {k: v for k, v in self.state.items() if k[0] in keys}
        out = []
        for key, f in said.items():
            temp = f and f["driver_temp"]
            hot = self.state.get((key, "hot"))
            limit = self.COOL if hot and hot["told"] else self.HOT
            now_bad = {"gone": f is None} if f is None else {
                "gone": False, "stalled": f["stalled"], "hot": temp is not None and temp >= limit}
            for what, bad in now_bad.items():
                st = self.state.get((key, what))
                if not bad:
                    if st and (not st["told"] or now - st["last"] >= self.AGAIN):
                        del self.state[(key, what)]
                    elif st:
                        st["since"] = None
                    continue
                st = self.state.setdefault((key, what), {"since": now, "last": now, "told": False})
                st["last"] = now
                if st["since"] is None:
                    st["since"] = now
                if not st["told"] and now - st["since"] >= self.AFTER[what] and (what != "gone" or printing(key[0])):
                    st["told"] = True
                    out.append((key[0], what, f))
        return out


# ------------------------------------------------------------- finding it
def _is(kind: str, host: str, http, timeout: float) -> bool:
    try:
        return kind_of(_get(http, host, "/api/status", timeout)) == kind
    except UpgradeError:
        return False


def _subnets(near: list[str | None]) -> list[str]:
    """The home networks (first three numbers) of these addresses. Never anything outside a private network."""
    out: list[str] = []
    for h in near:
        try:
            ip = ipaddress.IPv4Address(re.sub(r"^https?://", "", h or "").split("/")[0].split(":")[0])
        except ValueError:
            continue
        net = str(ip).rsplit(".", 1)[0]
        if ip.is_private and not ip.is_loopback and net not in out:
            out.append(net)
    return out[:2]


def find(kind: str, near: list[str | None], http=_http) -> list[str]:
    """Look for the add-on: by the name it gives itself, then every address next to the printer's."""
    for name in KINDS[kind]["names"]:
        if _is(kind, name, http, 3):
            return [name]
    for net in _subnets(near):
        hosts = [f"{net}.{i}" for i in range(1, 255)]
        with ThreadPoolExecutor(64) as pool:
            found = [h for h, ok in zip(hosts, pool.map(lambda h: _is(kind, h, http, 1.5), hosts)) if ok]
        if found:
            return found
    return []

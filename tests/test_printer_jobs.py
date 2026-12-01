"""Counting prints from the printer's own history (Moonraker), not only from the Orca hook."""
import io
import json
import time
import urllib.error

from forge import moonraker
from tests.test_spools import GCODE, _profile, client  # noqa: F401 - pytest fixture


class Resp(io.BytesIO):
    def __init__(self, data: bytes, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}


class FakePrinter:
    """A Moonraker: /server/info, /server/history/list and the G-code files (with Range support)."""

    def __init__(self, ranges=True):
        self.jobs, self.files, self.ranges, self.calls = [], {}, ranges, []

    def add(self, jid, name, status="completed", used=None, total=5166.7, ended=None, gcode=GCODE):
        self.files[name] = gcode.encode()
        self.jobs.insert(0, {"job_id": jid, "filename": name, "status": status, "start_time": (ended or time.time()) - 600,
                             "end_time": ended or time.time(), "filament_used": total if used is None else used,
                             "metadata": {"filament_total": total}})

    def __call__(self, url, timeout=5, headers=None):
        self.calls.append(url)
        if ":7125" in url or "/server/info" in url and "bad" in url:
            raise urllib.error.URLError("refused")
        if url.endswith("/server/info"):
            return Resp(json.dumps({"result": {"klippy_state": "ready"}}).encode())
        if "/server/history/list" in url:
            return Resp(json.dumps({"result": {"count": len(self.jobs), "jobs": self.jobs}}).encode())
        name = urllib.parse.unquote(url.split("/server/files/gcodes/")[1])
        if name not in self.files:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        data = self.files[name]
        rng = (headers or {}).get("Range")
        if not self.ranges or not rng:
            return Resp(data)
        a, b = rng.split("=")[1].split("-")
        part = data[-int(b):] if a == "" else data[int(a): int(b) + 1]
        return Resp(part, 206, {"Content-Range": f"bytes 0-0/{len(data)}"})


import urllib.parse  # noqa: E402


def _setup(client, printer):
    prof = _profile(client)
    sp = client.post("/api/spools", json={"profile_id": prof["id"], "remaining_g": 500}).json()[0]
    client.put("/api/printers/1/toolheads/1", json={"profile_id": prof["id"], "spool_id": sp["id"]})
    client.app.state.printer_get = printer
    return sp


def _left(client, sid):
    return next(s for s in client.get("/api/spools").json() if s["id"] == sid)["remaining_g"]


def test_prints_are_counted_from_the_printer_without_the_orca_hook(client):
    printer = FakePrinter()
    printer.add("0001", "benchy_before.gcode", ended=time.time() - 3600)  # before Orbit watched: only listed
    sp = _setup(client, printer)
    st = client.put("/api/printers/1/host", json={"host": "192.168.1.50"}).json()
    assert st["ok"] and st["base"] == "http://192.168.1.50" and st["counted_now"] == []
    assert st["jobs"][0]["name"] == "benchy_before" and not st["jobs"][0]["counted"]
    assert _left(client, sp["id"]) == 500

    printer.add("0002", "temp tower.gcode")  # a calibration print: never went through the hook
    st = client.get("/api/printers/1/jobs").json()
    assert [r["how"] for r in st["counted_now"]] == ["printer"]
    assert _left(client, sp["id"]) == 487.66  # 12.34 g from T1
    use = client.get("/api/usage").json()
    assert use[0]["job"] == "temp tower" and use[0]["data"]["printer_job"] == "0002"
    assert client.get("/api/printers/1/jobs").json()["counted_now"] == []  # never twice
    assert not client.get("/api/alerts").json()  # already printed: no "swap the spool" warning

    # the older one, when you choose to
    r = client.post("/api/printers/1/jobs/0001/count").json()
    assert r["how"] == "printer" and _left(client, sp["id"]) == 475.32
    assert client.post("/api/printers/1/jobs/0001/count").status_code == 409


def test_hook_count_is_linked_not_doubled_and_cancel_counts_the_used_share(client):
    printer = FakePrinter(ranges=False)  # a printer without Range support: read through
    sp = _setup(client, printer)
    client.put("/api/printers/1/host", json={"host": "http://u1.local"})
    # Orca's hook counted it when it was sent...
    client.post("/api/usage/report", json={"job": "bracket", "usage": __import__("forge.spools", fromlist=["x"]).parse_usage(GCODE)})
    assert _left(client, sp["id"]) == 487.66
    # ...then you cancelled it half way
    printer.add("0003", "bracket.gcode", status="cancelled", used=2583.35)
    st = client.get("/api/printers/1/jobs").json()
    assert st["counted_now"][0]["how"] == "hook" and st["counted_now"][0]["share"] == 0.5
    assert _left(client, sp["id"]) == 493.83  # half of 12.34 g given back
    assert len([u for u in client.get("/api/usage").json() if u["kind"] == "print"]) == 2  # T1 and T3, not doubled


def test_printer_address_from_orca_and_friendly_errors(tmp_path):
    from tests.test_spools import _orca
    _orca(tmp_path)
    user = tmp_path / "user" / "default" / "machine" / "u1-mine.json"
    user.write_text(json.dumps({"name": "My U1", "inherits": "Snapmaker U1 (0.4 nozzle)",
                                "print_host": "192.168.1.77", "printhost_port": "7125"}))
    assert moonraker.host_from_orca("My U1", tmp_path) == "192.168.1.77:7125"
    assert moonraker.host_from_orca("Snapmaker U1 (0.4 nozzle)", tmp_path) is None
    assert moonraker.base_urls("192.168.1.5") == ["http://192.168.1.5", "http://192.168.1.5:7125"]
    assert moonraker.base_urls("https://u1.local:7125/") == ["https://u1.local:7125"]

    def refuse(url, timeout=5, headers=None):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
    try:
        moonraker.connect("10.0.0.9", get=refuse)
    except moonraker.PrinterError as e:
        assert "trusted_clients" in str(e)
    else:
        raise AssertionError("should fail")
    assert moonraker.finished_share({"status": "error", "filament_used": 50, "metadata": {"filament_total": 200}}) == 0.25
    assert moonraker.job_name({"filename": "sub/Benchy_PLA.gcode.3mf"}) == "Benchy_PLA"


def test_a_print_counts_when_it_starts_and_a_cancel_gives_the_rest_back(client):
    printer = FakePrinter()
    sp = _setup(client, printer)
    client.put("/api/printers/1/host", json={"host": "192.168.1.50"})
    printer.add("0010", "rose plate.gcode", status="in_progress", used=100)
    st = client.get("/api/printers/1/jobs").json()
    assert st["counted_now"][0]["how"] == "printer" and _left(client, sp["id"]) == 487.66  # all of it, right away
    assert client.get("/api/printers/1/jobs").json()["counted_now"] == []  # not twice while it prints
    printer.jobs[0].update(status="cancelled", filament_used=5166.7 / 4, end_time=time.time())  # stopped a quarter way
    st = client.get("/api/printers/1/jobs").json()
    assert st["counted_now"] == [{"job_id": "0010", "how": "finished", "share": 0.25}]
    assert _left(client, sp["id"]) == 496.92  # 12.34 g taken, 9.26 g given back


def test_a_print_already_on_the_bed_counts_when_orbit_first_looks(client):
    printer = FakePrinter()
    sp = _setup(client, printer)
    printer.add("0020", "already printing.gcode", status="in_progress", used=10, ended=time.time() - 7200)
    printer.jobs[0]["end_time"] = None
    st = client.put("/api/printers/1/host", json={"host": "192.168.1.50"}).json()
    assert len(st["counted_now"]) == 1 and _left(client, sp["id"]) == 487.66
    printer.jobs[0].update(status="completed", end_time=time.time())
    client.get("/api/printers/1/jobs")
    assert _left(client, sp["id"]) == 487.66  # finished: nothing more to change

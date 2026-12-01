"""Printers page: camera, lights, home, level bed; the built-in printer list; recent prints in pages."""
import json
import time
import urllib.parse

from forge import moonraker, printer_setup
from tests.test_printer_jobs import FakePrinter, Resp
from tests.test_spools import GCODE, _profile, client  # noqa: F401 - pytest fixture


class LivePrinter(FakePrinter):
    def __init__(self, state="standby", objs=None):
        super().__init__()
        self.state, self.sent = state, []
        self.objs = objs or ["print_stats", "toolhead", "bed_mesh", "z_tilt", "led chamber_light", "output_pin beeper"]
        self.light = [[0.0, 0.0, 0.0, 0.0]]

    def __call__(self, url, timeout=5, headers=None):
        if "/printer/objects/list" in url:
            return Resp(json.dumps({"result": {"objects": self.objs}}).encode())
        if "/printer/objects/query" in url:
            return Resp(json.dumps({"result": {"status": {
                "print_stats": {"state": self.state, "filename": "rose.gcode"}, "display_status": {"progress": 0.42},
                "toolhead": {"homed_axes": ""}, "led chamber_light": {"color_data": self.light}}}}).encode())
        if "/server/webcams/list" in url:
            return Resp(json.dumps({"result": {"webcams": [
                {"name": "U1 camera", "service": "mjpegstreamer", "stream_url": "/webcam/?action=stream",
                 "snapshot_url": "/webcam/?action=snapshot", "flip_horizontal": True}]}}).encode())
        return super().__call__(url, timeout, headers)

    def post(self, url, body, timeout=5):
        self.sent.append(body["script"])
        if body["script"].startswith("SET_LED"):
            self.light = [[1.0, 1.0, 1.0, 1.0]] if "RED=1" in body["script"] else [[0.0, 0.0, 0.0, 0.0]]
        return Resp(b'{"result": "ok"}')


def _connect(client, printer):
    client.app.state.printer_get = printer
    client.app.state.printer_post = printer.post
    client.put("/api/printers/1/host", json={"host": "192.168.1.50"})


def _wait(client):
    for _ in range(50):
        a = client.get("/api/printers/1/live").json()["action"]
        if a and a["state"] != "running":
            return a
        time.sleep(0.02)
    raise AssertionError("still running")


def test_camera_lights_home_and_level(client):
    printer = LivePrinter()
    _connect(client, printer)
    live = client.get("/api/printers/1/live").json()
    assert live["webcams"][0]["stream"] == "http://192.168.1.50/webcam/?action=stream" and live["webcams"][0]["flip_h"]
    assert live["lights"] == [{"object": "led chamber_light", "kind": "led", "name": "chamber_light", "on": False, "channels": 4}]
    assert live["level_steps"] == ["G28", "Z_TILT_ADJUST", "G28 Z", "BED_MESH_CALIBRATE"] and live["state"] == "standby"

    r = client.post("/api/printers/1/control", json={"action": "light"}).json()
    assert r["on"] is True and printer.sent[-1] == "SET_LED LED=chamber_light RED=1 GREEN=1 BLUE=1 WHITE=1"
    assert client.get("/api/printers/1/live").json()["lights"][0]["on"] is True
    client.post("/api/printers/1/control", json={"action": "light"})
    assert printer.sent[-1].endswith("WHITE=0")

    client.post("/api/printers/1/control", json={"action": "home"})
    assert _wait(client)["state"] == "done" and printer.sent[-1] == "G28"
    client.post("/api/printers/1/control", json={"action": "level"})
    assert _wait(client)["state"] == "done" and printer.sent[-4:] == ["G28", "Z_TILT_ADJUST", "G28 Z", "BED_MESH_CALIBRATE"]

    printer.state = "printing"  # never move it mid-print; the light is fine
    assert client.post("/api/printers/1/control", json={"action": "home"}).status_code == 409
    assert client.post("/api/printers/1/control", json={"action": "light"}).status_code == 200


def test_no_levelling_no_lights_and_no_address(client):
    printer = LivePrinter(objs=["print_stats", "toolhead", "output_pin beeper"])
    assert client.get("/api/printers/1/live").status_code == 400  # no address yet
    _connect(client, printer)
    live = client.get("/api/printers/1/live").json()
    assert live["lights"] == [] and live["level_steps"] == []
    assert client.post("/api/printers/1/control", json={"action": "level"}).status_code == 400
    assert client.post("/api/printers/1/control", json={"action": "light"}).status_code == 404
    assert moonraker.light_gcode({"kind": "output_pin", "name": "caselight"}, True) == "SET_PIN PIN=caselight VALUE=1"
    assert moonraker.web_base("http://10.0.0.5:7125") == "http://10.0.0.5" and moonraker.web_base("http://u1.local") == "http://u1.local"


def test_built_in_printer_list(client):
    names = [r["name"] for r in client.get("/api/printer-catalog?q=bambu").json()["results"]]
    assert "Bambu Lab X1 Carbon" in names and "Bambu Lab A1 mini" in names
    d = client.get("/api/printer-catalog/details", params={"name": "Sovol SV08"}).json()
    assert d["builtin"] and d["fields"]["bed_x"] == 350 and d["fields"]["max_accel"] == 40000
    # Orca's own preset wins when it has the printer
    assert [r["name"] for r in printer_setup.search("snapmaker u1")][0] == "Snapmaker U1 (0.4 nozzle)"
    assert not any(r.get("builtin") and r["name"] == "Snapmaker U1" for r in printer_setup.search("snapmaker u1"))


def test_recent_prints_in_pages(client):
    from forge import spools
    for i in range(23):
        client.post("/api/usage/report", json={"job": f"print {i}", "usage": spools.parse_usage(GCODE)})
    r = client.get("/api/usage/page?size=10&page=1").json()
    assert r["total"] == 46 and r["pages"] == 5 and len(r["items"]) == 10  # two toolheads per print
    last = client.get("/api/usage/page?size=25&page=9").json()
    assert last["page"] == 2 and len(last["items"]) == 21
    assert client.get("/api/usage/page?size=7").status_code == 400


JPEG = b"\xff\xd8\xff\xe0" + b"x" * 200


class StockU1(LivePrinter):
    """No webcams listed in Moonraker, but the stock camera's picture is a file Moonraker serves."""

    def __init__(self, age_s=5):
        super().__init__()
        self.age_s = age_s

    def __call__(self, url, timeout=5, headers=None):
        if "/server/webcams/list" in url:
            return Resp(json.dumps({"result": {"webcams": []}}).encode())
        if url.endswith("/server/files/camera/monitor.jpg"):
            from email.utils import formatdate
            return Resp(JPEG, 200, {"Last-Modified": formatdate(time.time() - self.age_s, usegmt=True)})
        if "/webcam/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return super().__call__(url, timeout, headers)


import urllib.error  # noqa: E402


def test_stock_u1_camera_picture(client):
    printer = StockU1()
    _connect(client, printer)
    live = client.get("/api/printers/1/live").json()
    assert live["webcams"] == [] and live["still"] is True
    r = client.get("/api/printers/1/camera.jpg")
    assert r.status_code == 200 and r.content == JPEG and int(r.headers["x-picture-age"]) <= 7
    printer.age_s = 900  # camera asleep: the picture is old, and the page says so
    assert int(client.get("/api/printers/1/camera.jpg").headers["x-picture-age"]) >= 890


def test_no_camera_at_all(client):
    printer = LivePrinter()
    printer_cams = printer.__call__

    def no_cams(url, timeout=5, headers=None):
        if "/server/webcams/list" in url:
            return Resp(json.dumps({"result": {"webcams": []}}).encode())
        if "monitor.jpg" in url or "/webcam/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return printer_cams(url, timeout, headers)
    client.app.state.printer_get = no_cams
    client.app.state.printer_post = printer.post
    client.put("/api/printers/1/host", json={"host": "192.168.1.50"})
    assert client.get("/api/printers/1/live").json()["still"] is False
    assert client.get("/api/printers/1/camera.jpg").status_code == 404


def test_camera_is_woken_while_watched(client, monkeypatch):
    from forge import app as app_mod
    printer = StockU1(age_s=3 * 3600)
    _connect(client, printer)
    woke = []
    client.app.state.camera_wake = lambda base: woke.append(base)
    clock = [time.time()]
    monkeypatch.setattr(app_mod.time, "time", lambda: clock[0])
    r = client.get("/api/printers/1/camera.jpg")
    assert r.headers["x-camera-wake"] == "waking"
    for _ in range(50):
        if woke:
            break
        time.sleep(0.01)
    assert woke == ["http://192.168.1.50"]
    clock[0] += 20
    client.get("/api/printers/1/camera.jpg")
    time.sleep(0.05)
    assert len(woke) == 1  # not again within 50 s
    clock[0] += 40
    client.get("/api/printers/1/camera.jpg")
    for _ in range(50):
        if len(woke) == 2:
            break
        time.sleep(0.01)
    assert len(woke) == 2  # every 50 s while you watch

    def refuse(base):
        raise moonraker.PrinterError("Method not found")
    client.app.state.camera_wake = refuse
    clock[0] += 60
    client.get("/api/printers/1/camera.jpg")
    time.sleep(0.1)
    clock[0] += 15
    assert client.get("/api/printers/1/camera.jpg").headers["x-camera-wake"].startswith("failed: Method not found")


def test_websocket_call_against_a_tiny_moonraker():
    """The built-in WebSocket client: handshake, a masked request, skip a status message, read the reply."""
    import base64
    import hashlib
    import socket
    import struct
    import threading
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    got = {}

    def serve():
        c, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += c.recv(4096)
        key = [l.split(b": ")[1] for l in req.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0]
        acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        hdr = c.recv(2)
        n = hdr[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", c.recv(2))[0]
        mask = c.recv(4)
        data = b""
        while len(data) < n:
            data += c.recv(n - len(data))
        msg = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        got.update(msg)

        def frame(obj):
            body = json.dumps(obj).encode()
            return (bytes([0x81, len(body)]) if len(body) < 126 else bytes([0x81, 126]) + struct.pack(">H", len(body))) + body

        c.sendall(frame({"jsonrpc": "2.0", "method": "notify_status_update", "params": [{"x": "y" * 200}]}))  # long one first
        c.sendall(frame({"jsonrpc": "2.0", "result": "ok", "id": msg["id"]}))
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    moonraker.wake_camera(f"http://127.0.0.1:{port}")
    srv.close()
    assert got["method"] == "camera.start_monitor" and got["params"] == {"domain": "lan", "interval": 0}

"""Printer upgrades with their own web server: the PopStatus light bar and the stepper driver fan."""
import copy
import json

import pytest

from forge import upgrades
from tests.test_spools import client  # noqa: F401 - pytest fixture

BAR = {"/api/status": {"state": "printing", "link": True, "fw": "1.4.2"},
       "/api/config": {"on": True, "master": 60, "manual": False, "triple": True, "night": {"on": False}, "ssid": "HomeWifi",
                       "manualLook": {"effect": 1, "c1": "FFC020", "c2": "FFFFFF", "speed": 50, "bright": 100}},
       "/api/meta": {"effects": [["Off", "Basic", "000000", "000000", 0, 0, 1], ["Solid", "Basic", "FF0000", "000000", 1, 0, 1],
                                 ["Hidden", "Basic", "FF0000", "000000", 1, 0, 0]]}}
FAN = {"/api/status": {"tempX": 61.0, "tempY": 64.5, "tempChamber": 48.0, "pwm": 52.0, "rpm": 1600, "mode": 1, "moonOk": True,
                       "stalled": False, "failsafe": False, "manual": False, "cooldownRemain": 0, "version": "1.1.0-curve"},
       "/api/config": {"targetTemp": 60, "controlMode": 0, "cooldownEnable": True, "cooldownMin": 15, "drvOff": 45, "chmOff": 40,
                       **{f"drvT{i}": v for i, v in enumerate((50, 60, 70, 80))}, **{f"drvP{i}": v for i, v in enumerate((30, 45, 70, 100))},
                       **{f"chmT{i}": v for i, v in enumerate((45, 55, 65))}, **{f"chmP{i}": v for i, v in enumerate((25, 35, 50))}}}


class Net:
    """Devices on a pretend home network; posts to /api/config change the device like the real ones do."""

    def __init__(self, **hosts):
        self.hosts, self.posts, self.asked = copy.deepcopy({k.replace("_", "."): v for k, v in hosts.items()}), [], set()

    def __call__(self, method, url, body=None, timeout=4):
        host, _, path = url.removeprefix("http://").partition("/")
        self.asked.add(host)
        dev = self.hosts.get(host)
        if dev is None:
            raise OSError("no route")
        if method == "POST":
            self.posts.append(("/" + path, body))
            for k, v in body.items() if path == "api/config" else ():
                cfg = dev["/api/config"]
                cfg[k] = {**cfg[k], **v} if isinstance(v, dict) else v
            return "ok"
        return json.dumps(dev["/" + path])


def _fit(client, net, kind, host):
    client.app.state.upgrade_http = net
    assert client.put(f"/api/printers/1/upgrades/{kind}", json={"installed": True, "host": host}).status_code == 200
    return f"/api/printers/1/upgrades/{kind}"


def test_only_what_you_have(client):
    assert client.get("/api/upgrades").json()["printers"] == {}
    client.app.state.upgrade_http = Net()
    assert client.get("/api/printers/1/upgrades/status_bar").status_code == 409
    url = _fit(client, Net(), "status_bar", "http://192.168.1.60/")
    assert client.get("/api/upgrades").json()["printers"] == {"1": {"status_bar": {"host": "192.168.1.60"}}}
    # editing the printer keeps it
    pr = client.get("/api/printers").json()[0]
    client.put("/api/printers/1", json={"name": pr["name"], "data": {}})
    assert client.get("/api/upgrades").json()["printers"]["1"]
    client.put(url, json={"installed": False})
    assert client.get("/api/upgrades").json()["printers"]["1"] == {}


def test_deleting_a_printer_forgets_its_upgrades(client):
    pid = client.post("/api/printers", json={"name": "Spare", "data": {}}).json()["id"]
    client.put(f"/api/printers/{pid}/upgrades/driver_fan", json={"installed": True, "host": "192.168.1.61"})
    client.delete(f"/api/printers/{pid}")
    assert str(pid) not in client.get("/api/upgrades").json()["printers"]


def test_light_bar(client):
    net = Net(bar_local=BAR)
    url = _fit(client, net, "status_bar", "bar.local")
    live = client.get(url).json()
    assert live["state"] == "printing" and live["master"] == 60 and live["night"] is False and live["host"] == "bar.local"
    assert [e["name"] for e in live["effects"]] == ["Off", "Solid"]
    assert "HomeWifi" not in json.dumps(live)
    assert client.post(url, json={"on": False, "master": 20, "night": True}).json()["on"] is False
    assert net.posts[-1] == ("/api/config", {"on": False, "master": 20, "night": {"on": True}})
    live = client.post(url, json={"manual": True, "look": {"effect": 1, "c1": "#00ff88"}}).json()
    assert live["look"] == {"effect": 1, "c1": "00FF88", "c2": "FFFFFF", "speed": 50} and live["manual"] and not live["triple"]


def test_light_bar_with_popstatus_custom(client):
    old = copy.deepcopy(BAR)
    del old["/api/config"]["night"]
    old["/api/meta"] = {"effects": ["Off", "Solid"]}
    url = _fit(client, Net(bar_local=old), "status_bar", "bar.local")
    live = client.get(url).json()
    assert live["night"] is None and live["effects"][1]["name"] == "Solid"


def test_driver_fan(client):
    net = Net(fan_local=FAN)
    url = _fit(client, net, "driver_fan", "fan.local")
    live = client.get(url).json()
    assert live["driver_temp"] == 64.5 and live["chamber_temp"] == 48 and live["curves"]["driver"][1] == [60, 45]
    client.post(url, json={"test": 50})
    assert net.posts[-1] == ("/api/test", {"pct": 50, "ms": 10000})
    client.post(url, json={"test": 0})
    assert net.posts[-1][0] == "/api/test/stop"
    live = client.post(url, json={"driver": [[45, 30], [55, 50], [65, 80], [75, 100]], "driver_off": 40, "cooldown": False}).json()
    assert live["curves"]["driver"][0] == [45, 30] and live["curves"]["cooldown"] is False and live["curves"]["driver_off"] == 40


def test_original_fan_firmware_has_no_curves(client):
    old = {"/api/status": {**FAN["/api/status"], "tempX": None, "tempY": None}, "/api/config": {"targetTemp": 60}}
    del old["/api/status"]["tempChamber"]
    url = _fit(client, Net(fan_local=old), "driver_fan", "fan.local")
    live = client.get(url).json()
    assert live["curves"] is None and live["driver_temp"] is None and live["chamber_temp"] is None and live["target"] == 60


@pytest.mark.parametrize("kind,change", [
    ("driver_fan", {"driver": [[50, 30], [50, 45], [70, 70], [80, 100]]}), ("driver_fan", {"driver": [[50, 30]]}),
    ("driver_fan", {"chamber": [[45, 50], [55, 20], [65, 60]]}), ("driver_fan", {"test": 150}), ("driver_fan", {"ssid": "x"}),
    ("driver_fan", {"driver": [[50, 30], [60, 45], [70, 70], [80, 100]], "driver_off": 55}), ("driver_fan", {"target": float("1e9")}),
    ("status_bar", {"master": 0}), ("status_bar", {"look": {"c1": "red"}}), ("status_bar", {"pass": "x", "host": "y"})])
def test_bad_changes_never_reach_the_device(client, kind, change):
    net = Net(x_local=FAN if kind == "driver_fan" else BAR)
    url = _fit(client, net, kind, "x.local")
    assert client.post(url, json=change).status_code == 400 and net.posts == []


def test_wrong_device_and_switched_off(client):
    url = _fit(client, Net(x_local=FAN), "status_bar", "x.local")
    r = client.get(url)
    assert r.status_code == 502 and "Pulsar" in r.json()["error"]
    client.app.state.upgrade_http = Net()
    assert "Can't reach" in client.get(url).json()["error"]
    assert client.put(url, json={"installed": True, "host": "a b?c"}).status_code == 400
    assert client.put("/api/printers/1/upgrades/toaster", json={"installed": True}).status_code == 404


def test_find(client):
    client.put("/api/printers/1/host", json={"host": "192.168.50.141"})
    url = _fit(client, Net(**{"192_168_50_77": FAN, "192_168_50_78": BAR}), "driver_fan", "")
    assert client.post(url + "/find").json() == {"found": ["192.168.50.77"]}
    assert client.get(url).json()["host"] == "192.168.50.77"
    net = Net(**{"pulsar_local": BAR})
    assert upgrades.find("status_bar", ["192.168.50.141"], net) == ["pulsar.local"] and len(net.asked) == 1
    net = Net()
    assert upgrades.find("status_bar", ["8.8.8.8", "127.0.0.1", None], net) == []
    assert net.asked == {"pulsar.local", "popstatus.local"}  # never scans outside a home network


def test_fan_graph(client):
    """Readings are averaged into even steps; time without readings is a gap, not a made-up line."""
    net = Net(fan_local=FAN)
    url = _fit(client, net, "driver_fan", "fan.local")
    h = client.app.state.fan_history
    for i in range(24):  # two minutes, one reading every 5 s, ending at t=1000
        net.hosts["fan.local"]["/api/status"]["pwm"] = 40 if i < 12 else 60
        h.sample({"1": "fan.local"}, http=net, now=882.5 + i * 5)
    g = h.points("1", "fan.local", 10, now=1000)
    assert len(g["points"]) == 60 and g["points"][0][1:] == [None] * 4
    assert g["points"][-1][1:] == [64.5, 48.0, 60.0, 1600.0] and g["points"][-12][3] == 40
    assert len(h.points("1", "fan.local", 9999, now=1000)["points"]) == h.BUCKETS
    # the endpoint, a fan that stops answering (left alone for a while), and one that was removed
    client.app.state.sample_fans()
    assert client.get(url + "/history?minutes=10").json()["points"][-1][1] == 64.5
    gone = Net()
    h.sample({"1": "fan.local"}, http=gone, now=2000)
    h.sample({"1": "fan.local"}, http=net, now=2010)
    assert h.rows[("1", "fan.local")][-1][0] not in (2000, 2010)
    h.sample({"1": "fan.local"}, http=net, now=2031)
    assert h.rows[("1", "fan.local")][-1][0] == 2031
    client.put(url, json={"installed": False})
    client.app.state.sample_fans()
    assert h.rows == {} and client.get(url + "/history").status_code == 409

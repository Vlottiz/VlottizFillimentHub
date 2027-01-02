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


def test_fan_warnings(client):
    """Each problem is said once, after it has lasted; a fan that's off while nothing prints is no problem."""
    net = Net(fan_local=FAN)
    _fit(client, net, "driver_fan", "fan.local")
    fan, w, fans = net.hosts["fan.local"]["/api/status"], upgrades.FanWatch(), {"1": "fan.local"}
    h, printing = upgrades.FanHistory(), [False]

    def run(t0, secs, **st):
        fan.update(st)
        return [x[1] for t in range(t0, t0 + secs, 5) for x in w.check(h.sample(fans, http=net, now=t), fans, lambda _p: printing[0], now=t)]
    assert run(0, 60) == []
    assert run(60, 10, stalled=True) == [] and run(70, 60) == ["stalled"]
    assert run(130, 20, stalled=False) == [] and run(150, 30, stalled=True) == []        # the same problem, back again
    assert run(180, 310, stalled=False) == [] and run(490, 30, stalled=True) == ["stalled"]
    assert run(520, 60, stalled=False, tempX=95.0) == ["hot"]
    assert run(580, 400, tempX=85.0) == [] and run(980, 60, tempX=95.0) == []            # still hot, not news
    assert run(1040, 400, tempX=60.0) == [] and run(1440, 60, tempX=95.0) == ["hot"]
    run(1500, 400, tempX=60.0)
    gone = net.hosts.pop("fan.local")
    assert run(1900, 300) == []
    printing[0] = True
    assert run(2200, 120) == ["gone"]
    net.hosts["fan.local"] = gone
    assert w.check({}, {}, None) == [] and w.state == {}                                 # no longer yours: forgotten


def test_fan_warning_reaches_you(client):
    from tests.test_printer_live import LivePrinter
    net, told = Net(fan_local=FAN), []
    _fit(client, net, "driver_fan", "fan.local")
    st = client.app.state
    st.notify, st.fan_watch.AFTER = (lambda title, text: told.append((title, text))), {"stalled": 0, "hot": 0, "gone": 0}
    net.hosts["fan.local"]["/api/status"].update(stalled=True, tempX=97.0)
    st.sample_fans()
    st.sample_fans()
    got = {a["data"]["problem"]: a["message"] for a in client.get("/api/alerts").json()}
    assert set(got) == {"stalled", "hot"} and len(told) == 2 and told[0][0] == "Stepper driver fan"
    assert "97 °C" in got["stalled"] and "are hot: 97 °C. Check" in got["hot"]
    net.hosts.clear()
    st.fan_history.pause.clear()
    st.sample_fans()  # not linked to the printer: can't tell if it's printing, so no alarm
    assert len(told) == 2
    st.printer_get = LivePrinter("printing")
    client.put("/api/printers/1/host", json={"host": "192.168.1.50"})
    st.fan_history.pause.clear()
    st.sample_fans()
    assert len(told) == 3 and "stopped answering during a print" in told[2][1]


def test_fan_graph_survives_a_restart(client):
    import time
    net = Net(fan_local=FAN)
    url, st = _fit(client, net, "driver_fan", "fan.local"), client.app.state
    db, h = st.db, st.fan_history
    t0 = (time.time() // 60 - 20) * 60
    for i in range(120):  # ten minutes, ending ten minutes ago
        net.hosts["fan.local"]["/api/status"]["pwm"] = 40 if i < 60 else 60
        h.sample({"1": "fan.local"}, http=net, now=t0 + i * 5)
    st.save_fans(True)
    rows = db.all("SELECT * FROM fan_log ORDER BY at")
    assert [r["fan"] for r in rows] == [40] * 5 + [60] * 5 and rows[0]["at"] == t0 and rows[0]["rpm"] == 1600
    st.save_fans(True)
    assert len(db.all("SELECT * FROM fan_log")) == 10
    h.rows.clear()  # Orbit restarts
    vals = [p[3] for p in client.get(url + "/history?minutes=60").json()["points"]]
    got = [i for i, v in enumerate(vals) if v is not None]
    assert got == list(range(got[0], got[-1] + 1)) and len(got) > 30        # one line, no holes between the minutes
    assert vals[got[0]] == 40 and vals[got[-1]] == 60 and vals[-1] is None  # and a gap since
    h.sample({"1": "fan.local"}, http=net, now=time.time())
    vals = [p[3] for p in client.get(url + "/history?minutes=60").json()["points"]]
    assert vals[-1] == 60 and vals[-10] is None and vals[got[0]] == 40      # running again: saved and new together
    week = client.get(url + "/history?minutes=10080").json()
    assert week["minutes"] == 10080 and len(week["points"]) == h.BUCKETS
    db.log_fans([(1, int(time.time() - 8 * 86400), 1, 1, 1, 1), (999, int(time.time()), 1, 1, 1, 1)], h.DAYS)
    assert len(db.all("SELECT * FROM fan_log")) == 10                       # too old, and a printer that's gone
    client.delete("/api/printers/1")
    assert db.all("SELECT * FROM fan_log") == []

import os
import time

import pytest
from fastapi.testclient import TestClient

from forge import fit
from tests.test_spools import GCODE


def _slice(root, text=GCODE, age=0):
    d = root / "orcaslicer_model" / "Sun_Nov_29" / "17_02_11#4242#1" / "Metadata"
    d.mkdir(parents=True, exist_ok=True)
    f = d / ".4242.0.gcode"
    f.write_text(text)
    if age:
        os.utime(f, (time.time() - age, time.time() - age))
    return f


def test_finds_the_newest_slice(tmp_path):
    root = tmp_path / "tmp"
    assert fit.latest_slice([root]) is None
    old = _slice(root, age=13 * 3600)
    assert fit.latest_slice([root / "orcaslicer_model"]) is None  # older than 12 hours
    os.utime(old, None)
    assert fit.latest_slice([root / "orcaslicer_model"]) == old
    u = fit.read_slice(old)
    assert [s["grams"] for s in u["slots"]] == [12.34, 3.21] and u["printer"] == "Snapmaker U1 (0.4 nozzle)"
    assert fit.verdict(10, 5) == "short" and fit.verdict(100, 105) == "tight" and fit.verdict(10, 500) == "ok"
    assert fit.verdict(10, None) == "unknown"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_TEMP_DIR", str(tmp_path / "tmp"))
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.tmp = tmp_path / "tmp"
    return c


def test_will_it_fit(client):
    assert client.get("/api/fit").json()["found"] is False
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA", "material": "PLA", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    sp = client.post("/api/spools", json={"profile_id": p["id"], "remaining_g": 10}).json()[0]
    client.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "spool_id": sp["id"]})
    _slice(client.tmp)
    r = client.get("/api/fit").json()
    t1 = next(s for s in r["slots"] if s["slot"] == 1)
    assert r["found"] and r["verdict"] == "short" and t1["verdict"] == "short"
    assert t1["needs_g"] == 12.3 and t1["left_g"] == 10 and t1["after_g"] == -2.3 and t1["spool"].endswith("#1")
    assert next(s for s in r["slots"] if s["slot"] == 3)["verdict"] == "unknown"  # Generic PETG: no spool tracked
    alerts = [a for a in client.get("/api/alerts").json() if a["kind"] == "fit"]
    assert len(alerts) == 1 and "T1 needs 12 g" in alerts[0]["message"]
    client.get("/api/fit")
    assert len([a for a in client.get("/api/alerts").json() if a["kind"] == "fit"]) == 1  # once per slice
    client.put(f"/api/spools/{sp['id']}", json={"remaining_g": 800})
    time.sleep(0.01)
    _slice(client.tmp)  # sliced again
    r = client.get("/api/fit").json()
    assert next(s for s in r["slots"] if s["slot"] == 1)["verdict"] == "ok"

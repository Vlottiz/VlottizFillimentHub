import pytest
from fastapi.testclient import TestClient

from forge import spools
from tests.test_spools import GCODE


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    return TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))


def test_usage_stats_by_week_filament_and_printer(client):
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA", "material": "PLA", "price": 20,
                                            "currency": "USD", "weight_g": 1000, "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    sp = client.post("/api/spools", json={"profile_id": p["id"]}).json()[0]
    client.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "spool_id": sp["id"]})
    client.post("/api/usage/report", json={"job": "bracket", "usage": spools.parse_usage(GCODE)})
    client.post("/api/usage/report", json={"job": "hook", "usage": spools.parse_usage(GCODE.replace("12.34", "20"))})
    old = client.get("/api/usage").json()[-1]
    s = client.get("/api/usage/stats", params={"weeks": 12}).json()
    assert len(s["weeks"]) == 12 and s["weeks"][-1]["grams"] == pytest.approx(12.34 + 3.21 + 20 + 3.21, abs=0.1)
    assert s["prints"] == 2 and s["total_g"] == pytest.approx(38.8, abs=0.1)
    top = s["by_filament"][0]
    assert top["name"].startswith("Giantarm PLA") and top["grams"] == pytest.approx(32.3, abs=0.1) and top["cost"] == pytest.approx(0.65, abs=0.01)
    assert s["currency"] == "USD" and s["by_printer"][0]["name"].startswith("Snapmaker U1")
    # "didn't print" isn't counted
    client.put(f"/api/usage/{old['id']}", json={"status": "not_printed"})
    s2 = client.get("/api/usage/stats", params={"weeks": 4}).json()
    assert len(s2["weeks"]) == 4 and s2["total_g"] < s["total_g"]

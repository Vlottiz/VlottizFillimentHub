import json

import pytest
from fastapi.testclient import TestClient

from tests.test_spools import _orca, write_conf


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "orca"
    _orca(root)
    (root / "user" / "default" / "filament" / "Panchroma PLA.json").write_text(json.dumps({
        "name": "Panchroma PLA", "inherits": "", "from": "User", "type": "filament", "filament_type": ["PLA"],
        "filament_vendor": ["Polymaker"], "nozzle_temperature": ["215"], "pressure_advance": ["0.03"],
        "default_filament_colour": ["#33CCAA"], "filament_density": ["1.24"]}))
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(root))
    monkeypatch.setenv("ORCA_RESOURCES_DIR", str(tmp_path / "no-resources"))
    from forge import app as app_mod, lookup
    lookup._index_cache.clear()
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.root = root
    c.put("/api/settings/username", json={"username": "Vlottiz"})
    return c


def _questions(c):
    return [a for a in c.get("/api/alerts").json() if a["kind"] == "new_filament"]


def test_new_filament_in_orca_is_noticed_and_made(client):
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Panchroma PLA", "Generic PLA"], "#33CCAA,#FFFFFF")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    qs = _questions(client)
    by_slot = {q["data"]["slot"]: q for q in qs}
    assert "Would you like to make Panchroma PLA" in by_slot[1]["message"] and by_slot[1]["data"]["generic"] is False
    assert by_slot[2]["data"]["generic"] is True

    # the form is filled in from Orca's preset
    info = client.get("/api/orca/preset", params={"name": "Panchroma PLA"}).json()
    assert info["found"] and info["filament"]["brand"] == "Polymaker" and info["filament"]["material"] == "PLA"
    assert info["filament"]["colour_hex"] == "#33CCAA"

    # Yes, with 1000 g on the spool: filament + profile (with Orca's settings) + spool, loaded in T1
    r = client.post("/api/orca/adopt", json={"orca_name": "Panchroma PLA", "printer_id": 1, "slot": 1,
                                            "filament": {**info["filament"], "name": "Panchroma PLA"},
                                            "spool_g": 1000, "alert_id": by_slot[1]["id"]}).json()
    prof = client.get(f"/api/profiles/{r['profile_id']}").json()
    assert prof["name"] == "Panchroma PLA" and prof["settings"]["pressure_advance"] == 0.03
    assert prof["filament"]["brand"] == "Polymaker"
    assert r["spool"]["remaining_g"] == 1000 and r["spool"]["label"].endswith("#1")
    t1 = client.get("/api/printers").json()[0]["data"]["loaded"]["1"]
    assert t1["profile_id"] == r["profile_id"] and t1["spool_id"] == r["spool"]["id"]
    assert len(client.get("/api/filaments").json()) == 1 and client.get("/api/spools").json()[0]["id"] == r["spool"]["id"]
    assert all(q["data"]["slot"] != 1 for q in _questions(client))

    # next time Orca has it in a slot, it's recognised: no question
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Generic PETG", "Panchroma PLA"], "#000000,#33CCAA")
    client.get("/api/orca/live")
    assert not any("Panchroma" in q["message"] for q in _questions(client))
    assert client.get("/api/printers").json()[0]["data"]["loaded"]["2"]["profile_id"] == r["profile_id"]


def test_no_remembers_except_generic(client):
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Panchroma PLA", "Generic PLA"], "#33CCAA,#FFFFFF")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    for q in _questions(client):
        client.post("/api/orca/ignore", json={"orca_name": q["data"]["orca_name"], "alert_id": q["id"]})
    assert _questions(client) == []
    # swap them around in Orca: Panchroma was a "no", so only the generic one asks again
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Generic PLA", "Panchroma PLA"], "#FFFFFF,#33CCAA")
    client.get("/api/orca/live")
    qs = _questions(client)
    assert [q["data"]["orca_name"] for q in qs] == ["Generic PLA"]

    # a generic preset: no profile copied from it; you name the filament and pick the material
    r = client.post("/api/orca/adopt", json={"orca_name": "Generic PLA", "printer_id": 1, "slot": 1,
                                            "filament": {"brand": "Sunlu", "name": "PLA Matte", "material": "PLA"},
                                            "alert_id": qs[0]["id"]}).json()
    prof = client.get(f"/api/profiles/{r['profile_id']}").json()
    assert prof["name"].startswith("Sunlu PLA Matte") and r["spool"] is None
    assert client.post("/api/orca/adopt", json={"orca_name": "Generic PLA", "filament": {"name": ""}}).status_code == 400

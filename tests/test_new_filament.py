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


def test_known_filaments_dont_ask_even_from_a_project_or_old_username(client):
    f = client.post("/api/filaments", json={"brand": "Polymaker", "name": "PLA Panchroma Matte Charcoal Black",
                                            "material": "PLA", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    plain = p["name"]  # "Polymaker PLA Panchroma Matte Charcoal Black @Snapmaker U1"
    names = [f"Vlottiz {plain}(Giantarm PLA Silk Silver @Snapmaker U1 QR swatch (3).3mf)",  # opened from a project
             f"VlottizFF {plain}",  # made before the username changed
             f"_local/vlottiz/Vlottiz {plain}"]  # loaded by the plugin
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", names, "#000000,#000000,#000000")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    assert _questions(client) == []
    loaded = client.get("/api/printers").json()[0]["data"]["loaded"]
    assert [loaded[str(i)]["profile_id"] for i in (1, 2, 3)] == [p["id"]] * 3


def test_restarting_orca_doesnt_ask_again(client):
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Mystery PLA", "Generic PLA"], "#111111,#FFFFFF")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    assert len(_questions(client)) == 2
    for q in _questions(client):  # dismissed without answering
        client.post(f"/api/alerts/{q['id']}/seen")
    # Orca closes and reopens: it rewrites its settings, then the same filaments come back
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Mystery PLA(project.3mf)", "Generic PLA"], "#111111,#FFFFFF")
    client.get("/api/orca/live")
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Mystery PLA", "Generic PLA"], "#111111,#FFFFFF")
    client.get("/api/orca/live")
    assert _questions(client) == []
    # but loading something else in that slot does ask
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Other PETG", "Generic PLA"], "#111111,#FFFFFF")
    client.get("/api/orca/live")
    assert [q["data"]["orca_name"] for q in _questions(client)] == ["Other PETG"]


def test_choosing_a_toolhead_sets_orcas_slot_while_orca_is_closed(client, monkeypatch):
    client.put("/api/orca/place", json={"in_bundle": False, "move": False})  # User presets, the way it was
    import hashlib
    from forge import orca as orca_mod, orca_link
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Generic PLA", "Generic PETG"], "#FFFFFF,#000000")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA",
                                            "colour_hex": "#C0C0C0", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()

    r = client.put("/api/printers/1/toolheads/2", json={"profile_id": p["id"], "push_to_orca": True}).json()
    assert r["orca"]["how"] == "file" and "when you open Orca" in r["orca"]["message"]
    text = (client.root / "OrcaSlicer.conf").read_text(encoding="utf-8")
    body, check = text.rsplit("\n# MD5 checksum ", 1)
    assert check.strip() == hashlib.md5(body.encode()).hexdigest().upper()  # Orca's own checksum
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))["Snapmaker U1 (0.4 nozzle)"]
    assert slots["filaments"] == ["Generic PLA", "Vlottiz Giantarm PLA Silk Silver @Snapmaker U1"]
    assert (client.root / "user/default/filament/Vlottiz Giantarm PLA Silk Silver @Snapmaker U1.json").is_file()
    assert (client.root / "OrcaSlicer.conf.ff-backup").is_file()
    # the app reads it straight back as that profile: no "new filament" question about it
    client.get("/api/orca/live")
    assert client.get("/api/printers").json()[0]["data"]["loaded"]["2"]["profile_id"] == p["id"]
    assert not any("Giantarm" in q["message"] for q in _questions(client))
    assert [q["data"]["slot"] for q in _questions(client)] == [1]  # T2's "Generic PETG?" question was answered


def test_orca_open_without_the_plugin_says_what_to_do(client, monkeypatch):
    from forge import orca as orca_mod
    monkeypatch.setattr(orca_mod, "orca_running", lambda: True)
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", ["Generic PLA"], "#FFFFFF")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    f = client.post("/api/filaments", json={"brand": "eSUN", "name": "PETG", "material": "PETG", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    before = (client.root / "OrcaSlicer.conf").read_text()
    r = client.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "push_to_orca": True}).json()
    assert r["orca"]["how"] == "waiting" and "starts with Orca" in r["orca"]["message"]
    assert (client.root / "OrcaSlicer.conf").read_text() == before  # an open Orca would overwrite it anyway


def test_picking_the_hf_preset_in_orca_is_the_same_filament_and_spool(client):
    f = client.post("/api/filaments", json={"brand": "Elegoo", "name": "PLA Matte Navy", "material": "PLA", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    spool = client.post("/api/spools", json={"profile_id": p["id"]}).json()[0]
    plain = p["name"]  # "Elegoo PLA Matte Navy @Snapmaker U1"
    write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", [f"Vlottiz {plain}", "Generic PLA"], "#223355,#FFFFFF")
    client.post("/api/printers/link-orca", json={"orca_printer": "Snapmaker U1 (0.4 nozzle)", "printer_id": 1})
    t1 = client.get("/api/printers").json()[0]["data"]["loaded"]["1"]
    assert t1["profile_id"] == p["id"] and t1["spool_id"] == spool["id"]
    # now its HF preset in the same slot (new name, then the older "(HF)" style, then inside Orbit's bundle)
    head, _, printer = plain.rpartition(" @")
    for name in (f"HF Vlottiz {plain}", f"Vlottiz {head} (HF) @{printer}", f"_local/vlottiz/HF {plain}"):
        write_conf(client.root, "Snapmaker U1 (0.4 nozzle)", [name, "Generic PLA"], "#223355,#FFFFFF")
        client.get("/api/orca/live")
        assert not any("Navy" in q["message"] for q in _questions(client)), name
        pr = client.get("/api/printers").json()[0]
        assert pr["data"]["loaded"]["1"]["profile_id"] == p["id"] and pr["data"]["loaded"]["1"]["spool_id"] == spool["id"], name
        assert pr["data"]["nozzles"] == {"1": "high_flow"}

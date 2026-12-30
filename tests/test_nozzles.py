"""High flow hotends: a nozzle type per toolhead, High flow values per profile, HF presets."""
import json

import pytest

from forge import nozzles
from tests.test_forge import client  # noqa: F401 - pytest fixture


def _profile(client, name="Matte Black", material="PLA", mvs=20):
    f = client.post("/api/filaments", json={"brand": "Panchroma", "name": name, "material": material, "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    client.put(f"/api/profiles/{p['id']}", json={"settings": {**p["settings"], "filament_max_volumetric_speed": mvs}})
    return client.get(f"/api/profiles/{p['id']}").json()


def test_not_recommended_filaments():
    assert nozzles.not_recommended({"name": "Fiberon PET-GF15", "material": "PETG"})
    assert nozzles.not_recommended({"name": "Elegoo Rosewood", "material": "PLA"})
    assert nozzles.not_recommended({"name": "Walnut Wood PLA", "material": "PLA"})
    assert nozzles.not_recommended({"name": "Basic", "material": "TPU"})
    assert nozzles.not_recommended({"name": "PLA-CF", "material": "PLA"})
    for fine in ("Matte Black", "Giantarm Silk Gold", "CR-White (255/255/255)", "PETG HF"):
        assert nozzles.not_recommended({"name": fine, "material": "PLA"}) is None, fine


def test_estimate_uses_the_lab_gain_and_rating():
    assert nozzles.estimate({"filament_max_volumetric_speed": 20}, "PLA") == {"filament_max_volumetric_speed": 33.2}
    assert nozzles.estimate({"filament_max_volumetric_speed": 15}, "PETG")["filament_max_volumetric_speed"] == pytest.approx(21.4, abs=0.1)
    assert nozzles.estimate({"filament_max_volumetric_speed": 40}, "ABS")["filament_max_volumetric_speed"] == 55.0  # capped
    assert nozzles.normalise("High flow") == "high_flow" and nozzles.normalise(None) == "standard"


def test_toolhead_nozzle_type_and_warning(client):
    wood = _profile(client, "Rosewood")
    r = client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    assert r.status_code == 200 and r.json()["data"]["nozzles"] == {"2": "high_flow"}
    loaded = client.put("/api/printers/1/toolheads/2", json={"profile_id": wood["id"]}).json()
    assert "high-flow" in loaded["nozzle_warning"] and "wood" in loaded["nozzle_warning"]
    # the standard toolhead is fine
    assert client.put("/api/printers/1/toolheads/1", json={"profile_id": wood["id"]}).json()["nozzle_warning"] is None
    # back to standard
    assert client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "standard"}).json()["data"]["nozzles"] == {}
    assert client.put("/api/printers/1/toolheads/9/nozzle", json={"type": "high_flow"}).status_code == 400


def test_profile_shows_high_flow_values_and_edits(client):
    p = _profile(client)
    hf = p["high_flow"]
    row = {r["key"]: r for r in hf["rows"]}["filament_max_volumetric_speed"]
    assert row["standard"] == 20 and row["high_flow"] == 33.2 and row["source"] == "estimate"
    assert hf["orca_name"] == "HF VlottizFF Panchroma Matte Black @Snapmaker U1" and hf["warning"] is None
    got = client.put(f"/api/profiles/{p['id']}/high-flow", json={"values": {"pressure_advance": 0.045}}).json()
    row = {r["key"]: r for r in got["high_flow"]["rows"]}["pressure_advance"]
    assert row["high_flow"] == 0.045 and row["source"] == "set"
    # the standard values didn't change
    assert got["settings"].get("pressure_advance") != 0.045
    # empty goes back
    got = client.put(f"/api/profiles/{p['id']}/high-flow", json={"values": {"pressure_advance": None}}).json()
    assert {r["key"]: r for r in got["high_flow"]["rows"]}["pressure_advance"]["source"] == "same"
    assert client.put(f"/api/profiles/{p['id']}/high-flow", json={"values": {"bed_temperature": 60}}).status_code == 400


def test_calibrating_on_high_flow_keeps_standard_values(client):
    p = _profile(client)
    std_pa = p["settings"].get("pressure_advance")
    client.post(f"/api/profiles/{p['id']}/calibrations",
                data={"test": "pressure_advance", "inputs": json.dumps({"pa": 0.052}), "nozzle": "high_flow"})
    got = client.get(f"/api/profiles/{p['id']}").json()
    assert got["settings"].get("pressure_advance") == std_pa
    row = {r["key"]: r for r in got["high_flow"]["rows"]}["pressure_advance"]
    assert row["high_flow"] == pytest.approx(0.052) and row["source"] == "calibrated"
    assert got["calibrations"][0]["inputs"]["nozzle"] == "high_flow"
    # undo puts it back
    r = client.delete(f"/api/calibrations/{got['calibrations'][0]['id']}?undo=true").json()
    assert "pressure_advance" in r["reverted"]
    got = client.get(f"/api/profiles/{p['id']}").json()
    assert {r["key"]: r for r in got["high_flow"]["rows"]}["pressure_advance"]["source"] == "same"


def test_linked_profiles_share_high_flow_calibration(client):
    a, b = _profile(client, "Matte Red"), _profile(client, "Matte Blue")
    client.put(f"/api/profiles/{a['id']}/links", json={"members": [b["id"]]})
    client.post(f"/api/profiles/{a['id']}/calibrations",
                data={"test": "pressure_advance", "inputs": json.dumps({"pa": 0.05}), "nozzle": "high_flow"})
    got = client.get(f"/api/profiles/{b['id']}").json()
    assert {r["key"]: r for r in got["high_flow"]["rows"]}["pressure_advance"]["high_flow"] == pytest.approx(0.05)


def test_high_flow_toolhead_loads_the_hf_preset(client, monkeypatch, tmp_path):
    p = _profile(client)
    client.put("/api/printers/1/toolheads/3/nozzle", json={"type": "high_flow"})
    from forge import orca
    user = tmp_path / "user" / "default" / "filament"
    user.mkdir(parents=True)
    monkeypatch.setattr(orca, "active_user_dir", lambda: user)
    monkeypatch.setattr(orca, "account_dirs", lambda root=None: [user.parent])
    r = client.put("/api/printers/1/toolheads/3", json={"profile_id": p["id"], "push_to_orca": True}).json()
    cmd = r.get("orca_command") or {}
    assert cmd.get("label", "").startswith("HF ")
    bundle = list((tmp_path / "user" / "default").rglob("HF *.json"))
    assert bundle, "the HF preset goes into the local bundle"
    preset = json.loads(bundle[0].read_text())
    mvs = preset["filament_max_volumetric_speed"]
    assert float(mvs[0] if isinstance(mvs, list) else mvs) == pytest.approx(33.2)


def test_install_adds_the_hf_preset_when_you_have_hf_toolheads(client, tmp_path):
    client.put("/api/orca/place", json={"in_bundle": False, "move": False})  # User presets, the way it was
    p = _profile(client)
    target = client.get("/api/meta").json()["orca_filament_dirs"][0]
    from pathlib import Path
    r = client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": target}).json()
    assert "HF " not in r["message"] and not list(Path(target).glob("HF *.json"))
    # an HF preset from an older Orbit, named the old way: replaced by the new one
    (Path(target) / "VlottizFF Panchroma Matte Black (HF) @Snapmaker U1.json").write_text(
        json.dumps({"name": "VlottizFF Panchroma Matte Black (HF) @Snapmaker U1"}))
    client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    r = client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": target}).json()
    hf = list(Path(target).glob("HF *.json"))
    assert len(hf) == 1 and hf[0].name == "HF VlottizFF Panchroma Matte Black @Snapmaker U1.json"
    assert not list(Path(target).glob("*(HF)*.json")), "the old-style name is gone"
    assert "HF VlottizFF" in r["message"]
    # the standard copy is still the only "copy" of the profile
    st = client.get(f"/api/profiles/{p['id']}/orca-status").json()
    assert len(st["copies"]) == 1 and st["up_to_date"]
    # removing it from Orca takes the HF one too
    gone = client.post(f"/api/profiles/{p['id']}/uninstall").json()
    assert len(gone["removed"]) == 2 and not list(Path(target).glob("*.json"))

"""Orbit's own bundle in Orca: Bundle presets › <you> Orbit, presets named exactly as in Orbit."""
import json

from forge import orca as orca_mod, orca_link
from tests.test_new_filament import _questions, client  # noqa: F401 - pytest fixture
from tests.test_spools import write_conf

U1 = "Snapmaker U1 (0.4 nozzle)"


def _profile(client, brand="Elegoo", name="PLA Matte Navy"):
    f = client.post("/api/filaments", json={"brand": brand, "name": name, "material": "PLA", "spec": {}}).json()
    return client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()


def _bundle(client):
    place = client.get("/api/orca/place").json()
    bdir = next((client.root / "user" / "default" / "_local").iterdir())
    return place, bdir


def _target(client):
    return client.get("/api/meta").json()["orca_filament_dirs"][0]


def test_new_users_get_their_own_bundle_with_1_to_1_names(client):
    p = _profile(client)  # new profiles go into Orca straight away (Settings: "Add new profiles to Orca")
    assert "Bundle presets › Vlottiz Orbit" in p["orca_added"]
    place, bdir = _bundle(client)
    assert place["in_bundle"] and place["auto_add"] and place["bundle"] == "Vlottiz Orbit"
    assert [f.name for f in (bdir / "filament").glob("*.json")] == ["Elegoo PLA Matte Navy @Snapmaker U1.json"]
    meta = json.loads((bdir / "bundle_metadata.json").read_text())
    assert meta["name"] == "Vlottiz Orbit" and meta["filament_presets"] == ["Elegoo PLA Matte Navy @Snapmaker U1.json"]
    assert not list((client.root / "user" / "default" / "filament").glob("*Navy*")), "nothing in User presets"
    st = client.get(f"/api/profiles/{p['id']}/orca-status").json()
    assert st["installed"] and st["up_to_date"] and st["in_bundle"]
    again = client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client)}).json()
    assert again["status"] == "up_to_date"
    # removing it takes it out of the bundle and its list
    client.post(f"/api/profiles/{p['id']}/uninstall")
    assert not list((bdir / "filament").glob("*.json"))
    assert json.loads((bdir / "bundle_metadata.json").read_text())["filament_presets"] == []


def test_move_user_presets_into_the_bundle_and_their_slots(client, monkeypatch):
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    client.put("/api/orca/place", json={"in_bundle": False, "move": False})
    a, b = _profile(client), _profile(client, "Polymaker", "PLA Panchroma Black")
    for p in (a, b):
        client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client)})
    user = client.root / "user" / "default" / "filament"
    assert len(list(user.glob("Vlottiz *.json"))) == 2
    write_conf(client.root, U1, [f"Vlottiz {a['name']}", "Generic PLA", f"Vlottiz {b['name']}"], "#223355,#FFFFFF,#000000")
    assert client.get("/api/orca/place").json()["elsewhere"] == 0  # nothing in Orbit's bundle yet

    r = client.put("/api/orca/place", json={"in_bundle": True, "move": True}).json()
    assert sorted(r["moved"]) == sorted([a["name"], b["name"]]) and r["elsewhere"] == 0
    assert not list(user.glob("Vlottiz *.json")), "old user presets removed (backed up in snapshots)"
    place, bdir = _bundle(client)
    assert sorted(f.name for f in (bdir / "filament").glob("*.json")) == sorted([a["name"] + ".json", b["name"] + ".json"])
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))[U1]["filaments"]
    bid = bdir.name
    assert slots == [f"_local/{bid}/{a['name']}", "Generic PLA", f"_local/{bid}/{b['name']}"] and r["slots_updated"] >= 2
    assert (client.root / "OrcaSlicer.conf.ff-backup").is_file()
    assert len(client.get("/api/orca/scan").json()["snapshots"]) >= 2
    # Orbit reads the moved slots back as the same filaments: no questions
    client.post("/api/printers/link-orca", json={"orca_printer": U1, "printer_id": 1})
    loaded = client.get("/api/printers").json()[0]["data"]["loaded"]
    assert loaded["1"]["profile_id"] == a["id"] and loaded["3"]["profile_id"] == b["id"]
    assert not any("Navy" in q["message"] or "Panchroma" in q["message"] for q in _questions(client))


def test_renaming_your_username_renames_the_sub_menu_only(client):
    p = _profile(client)
    client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client)})
    _, bdir = _bundle(client)
    r = client.put("/api/settings/username", json={"username": "Nick"}).json()
    assert r["bundle"] == "Nick Orbit" and r["bundle_renamed"]
    _, after = _bundle(client)
    assert after == bdir, "same folder: Orca's presets and slots keep their names"
    assert json.loads((bdir / "bundle_metadata.json").read_text())["name"] == "Nick Orbit"
    assert [f.name for f in (bdir / "filament").glob("*.json")] == [p["name"] + ".json"]
    assert client.get(f"/api/profiles/{p['id']}/orca-status").json()["up_to_date"]


def test_bundle_mode_slots_and_hf_presets(client, monkeypatch):
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    write_conf(client.root, U1, ["Generic PLA", "Generic PETG"], "#FFFFFF,#000000")
    client.post("/api/printers/link-orca", json={"orca_printer": U1, "printer_id": 1})
    p = _profile(client)
    client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    r = client.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "push_to_orca": True}).json()
    assert r["orca"]["how"] == "file"
    r = client.put("/api/printers/1/toolheads/2", json={"profile_id": p["id"], "push_to_orca": True}).json()
    assert r["orca"]["how"] == "file"
    _, bdir = _bundle(client)
    names = sorted(f.name for f in (bdir / "filament").glob("*.json"))
    assert names == sorted([p["name"] + ".json", "HF " + p["name"] + ".json"])
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))[U1]["filaments"]
    assert slots == [f"_local/{bdir.name}/{p['name']}", f"_local/{bdir.name}/HF {p['name']}"]
    client.get("/api/orca/live")
    pr = client.get("/api/printers").json()[0]
    assert pr["data"]["loaded"]["1"]["profile_id"] == p["id"] and pr["data"]["loaded"]["2"]["profile_id"] == p["id"]
    assert not any("Navy" in q["message"] for q in _questions(client))


def test_bundle_follows_your_username_until_it_has_presets(client):
    """A username picked after first start (or an existing _local/<you> bundle) is the folder used."""
    local = client.root / "user" / "default" / "_local"
    (local / "vlottiz" / "filament").mkdir(parents=True)  # e.g. made earlier by loading a toolhead
    (local / "vlottiz" / "bundle_metadata.json").write_text(json.dumps({"id": "vlottiz", "name": "Vlottiz",
                                                                      "description": "Vlottiz filament presets from Orbit"}))
    client.put("/api/settings/username", json={"username": "Nick"})  # nothing in a bundle yet: follows the name
    client.put("/api/settings/username", json={"username": "Vlottiz"})
    _profile(client)
    assert sorted(d.name for d in local.iterdir()) == ["vlottiz"]
    assert list((local / "vlottiz" / "filament").glob("*.json"))


def test_switching_off_auto_add_and_back_to_user_presets(client, monkeypatch):
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    r = client.put("/api/orca/place", json={"auto_add": False}).json()
    assert r["auto_add"] is False and r["in_bundle"] is True
    p = _profile(client)
    assert "orca_added" not in p and not (client.root / "user" / "default" / "_local").exists()
    client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client)})
    # back to User presets: moved out of the bundle, with your name in front
    r = client.put("/api/orca/place", json={"in_bundle": False}).json()
    assert r["moved"] == [p["name"]]
    user = client.root / "user" / "default" / "filament"
    assert (user / f"Vlottiz {p['name']}.json").is_file()
    assert list((client.root / "user" / "default" / "_local").iterdir()) == [], "the empty Orbit bundle is tidied away"


def test_tidy_leaves_other_bundles_alone(client):
    local = client.root / "user" / "default" / "_local"
    for bid, desc, has in (("filament-forge", "x filament presets from Filament Forge", False),
                           ("orcagen", "OrcaGen", False), ("old", "y filament presets from Orbit", True)):
        (local / bid / "filament").mkdir(parents=True)
        (local / bid / "bundle_metadata.json").write_text(json.dumps({"id": bid, "description": desc}))
        if has:
            (local / bid / "filament" / "a.json").write_text("{}")
    assert orca_mod.remove_empty_orbit_bundles(keep="vlottiz", root=client.root) == ["default/_local/filament-forge"]
    assert sorted(d.name for d in local.iterdir()) == ["old", "orcagen"]


def test_add_to_orca_normal_hf_or_both_and_remove(client):
    client.put("/api/orca/place", json={"auto_add": False})
    client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    p = _profile(client)
    st = client.get(f"/api/profiles/{p['id']}/orca-status").json()
    assert st["kinds"] == [] and st["any_high_flow"] and st["has_standard_toolheads"]
    fdir = lambda: sorted(f.name for f in (client.root / "user/default/_local/vlottiz/filament").glob("*.json"))
    add = lambda which: client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client), "which": which}).json()

    r = add("high_flow")
    assert fdir() == ["HF " + p["name"] + ".json"] and r["message"].startswith("Added HF ")
    st = client.get(f"/api/profiles/{p['id']}/orca-status").json()
    assert st["kinds"] == ["high_flow"] and st["all_up_to_date"] and not st["installed"]

    add("both")
    assert fdir() == sorted([p["name"] + ".json", "HF " + p["name"] + ".json"])
    st = client.get(f"/api/profiles/{p['id']}/orca-status").json()
    assert st["kinds"] == ["standard", "high_flow"] and st["all_up_to_date"]

    r = add("standard")
    assert fdir() == [p["name"] + ".json"] and "Removed its High flow preset" in r["message"]
    assert client.get(f"/api/profiles/{p['id']}/orca-status").json()["kinds"] == ["standard"]

    # "✓ In Orca" clicked: out of Orca again
    client.post(f"/api/profiles/{p['id']}/uninstall")
    assert fdir() == [] and client.get(f"/api/profiles/{p['id']}/orca-status").json()["kinds"] == []
    assert client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": _target(client), "which": "x"}).status_code == 400


def test_split_by_material_moves_presets_and_slots(client, monkeypatch):
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    pla = _profile(client)  # added automatically: normal + HF
    f = client.post("/api/filaments", json={"brand": "eSUN", "name": "PETG Black", "material": "PETG", "spec": {}}).json()
    petg = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    local = client.root / "user" / "default" / "_local"
    write_conf(client.root, U1, [f"_local/vlottiz/{pla['name']}", f"_local/vlottiz/HF {pla['name']}", f"_local/vlottiz/{petg['name']}"],
               "#223355,#223355,#000000")

    r = client.put("/api/orca/place", json={"by_material": True}).json()
    assert r["by_material"] and sorted(r["moved"]) == sorted([pla["name"], petg["name"]]) and r["elsewhere"] == 0
    names = lambda bid: sorted(x.name for x in (local / bid / "filament").glob("*.json"))
    assert sorted(d.name for d in local.iterdir()) == ["vlottiz-petg", "vlottiz-pla"], "the empty one-for-all bundle is tidied"
    assert names("vlottiz-pla") == sorted([pla["name"] + ".json", "HF " + pla["name"] + ".json"])
    assert names("vlottiz-petg") == sorted([petg["name"] + ".json", "HF " + petg["name"] + ".json"])
    assert json.loads((local / "vlottiz-pla" / "bundle_metadata.json").read_text())["name"] == "Vlottiz Orbit · PLA"
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))[U1]["filaments"]
    assert slots == [f"_local/vlottiz-pla/{pla['name']}", f"_local/vlottiz-pla/HF {pla['name']}", f"_local/vlottiz-petg/{petg['name']}"]
    st = client.get(f"/api/profiles/{pla['id']}/orca-status").json()
    assert st["all_up_to_date"] and st["kinds"] == ["standard", "high_flow"]
    # a new profile goes into its material's sub-menu
    f2 = client.post("/api/filaments", json={"brand": "Sunlu", "name": "TPU Clear", "material": "TPU", "spec": {}}).json()
    tpu = client.post("/api/profiles", json={"filament_id": f2["id"], "printer_id": 1}).json()
    assert "Bundle presets › Vlottiz Orbit · TPU" in tpu["orca_added"]

    # renaming your username renames every sub-menu, folders stay
    client.put("/api/settings/username", json={"username": "Nick"})
    assert json.loads((local / "vlottiz-petg" / "bundle_metadata.json").read_text())["name"] == "Nick Orbit · PETG"
    assert client.get(f"/api/profiles/{petg['id']}/orca-status").json()["all_up_to_date"]

    # switched off: all back in one sub-menu
    r = client.put("/api/orca/place", json={"by_material": False}).json()
    assert r["elsewhere"] == 0 and sorted(d.name for d in local.iterdir()) == ["vlottiz"]
    assert len(names("vlottiz")) == 6  # PLA, PETG and TPU, each normal + HF
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))[U1]["filaments"]
    assert slots == [f"_local/vlottiz/{pla['name']}", f"_local/vlottiz/HF {pla['name']}", f"_local/vlottiz/{petg['name']}"]


def test_changing_a_profile_updates_its_normal_and_hf_presets_in_orca(client):
    client.put("/api/printers/1/toolheads/2/nozzle", json={"type": "high_flow"})
    p = _profile(client)  # added automatically: normal + HF
    fdir = client.root / "user/default/_local/vlottiz/filament"
    read = lambda n: json.loads((fdir / (n + ".json")).read_text())
    hf_name = "HF " + p["name"]
    # the HF preset has its own flow ratio (a flow test printed on the high-flow toolhead)
    client.put(f"/api/profiles/{p['id']}/high-flow", json={"values": {"filament_flow_ratio": 0.95}})
    assert read(hf_name)["filament_flow_ratio"] == ["0.95"]
    # a setting that doesn't depend on the hotend: changed once, both presets in Orca follow
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"slow_down_layer_time": 9}})
    assert read(p["name"])["slow_down_layer_time"] == ["9"] and read(hf_name)["slow_down_layer_time"] == ["9"]
    # a hotend-specific one changed on the normal profile: the HF preset keeps its own
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"filament_flow_ratio": 0.98}})
    assert read(p["name"])["filament_flow_ratio"] == ["0.98"] and read(hf_name)["filament_flow_ratio"] == ["0.95"]
    assert client.get(f"/api/profiles/{p['id']}/orca-status").json()["all_up_to_date"]
    # switched off: Orca isn't touched
    client.put("/api/orca/place", json={"auto_add": False})
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"slow_down_layer_time": 6}})
    assert read(p["name"])["slow_down_layer_time"] == ["9"]


def test_changing_material_moves_preset_and_its_slots(client, monkeypatch):
    monkeypatch.setattr(orca_mod, "orca_running", lambda: False)
    client.put("/api/orca/place", json={"by_material": True})
    p = _profile(client)
    local = client.root / "user" / "default" / "_local"
    assert (local / "vlottiz-pla" / "filament" / f"{p['name']}.json").exists()
    write_conf(client.root, U1, [f"_local/vlottiz-pla/{p['name']}"], "#223355")
    client.put(f"/api/filaments/{p['filament_id']}", json={"brand": "Elegoo", "name": "PLA Matte Navy", "material": "PETG", "spec": {}})
    assert client.get(f"/api/profiles/{p['id']}").json()["material"] == "PETG"
    assert (local / "vlottiz-petg" / "filament" / f"{p['name']}.json").exists()
    assert not (local / "vlottiz-pla").exists(), "the empty PLA sub-menu is tidied"
    slots = orca_link.printer_slots(orca_link.read_conf(client.root))[U1]["filaments"]
    assert slots == [f"_local/vlottiz-petg/{p['name']}"]
    inst = {r["id"]: r for r in client.get("/api/orca/installed").json()}[p["id"]]
    assert inst["in_orca"] and not inst["hf_in_orca"]


def test_every_bed_plate_reaches_orca(client, monkeypatch):
    """All six plates Orca shows (SuperTack, Cool, Textured Cool, Engineering, Smooth PEI, Textured PEI) are filled in."""
    p = _profile(client)
    s = client.get(f"/api/profiles/{p['id']}").json()["settings"]
    assert (s["cool_plate_temp"], s["textured_cool_plate_temp"], s["supertack_plate_temp"]) == (35, 40, 35)
    assert s["eng_plate_temp"] == s["hot_plate_temp"] and s["eng_plate_temp_initial_layer"] == s["hot_plate_temp_initial_layer"]
    preset = json.loads(next((client.root / "user" / "default" / "_local").rglob(f"{p['name']}.json")).read_text())
    for k in ("supertack_plate_temp", "cool_plate_temp", "textured_cool_plate_temp", "eng_plate_temp",
              "hot_plate_temp", "textured_plate_temp"):
        assert preset[k] and preset[k + "_initial_layer"], k
    # your own value for a plate is kept, and goes to Orca
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"eng_plate_temp": 55, "chamber_temperature": 40}})
    preset = json.loads(next((client.root / "user" / "default" / "_local").rglob(f"{p['name']}.json")).read_text())
    assert preset["eng_plate_temp"] == ["55"] and preset["chamber_temperature"] == ["40"]


def test_petg_and_abs_plates_and_old_profiles_get_filled(client):
    from forge import materials
    petg = {"filament_type": "PETG", "hot_plate_temp": 75, "hot_plate_temp_initial_layer": 80}
    d = materials.plate_defaults(petg)
    assert d["supertack_plate_temp"] == 70 and d["cool_plate_temp"] == 0 and d["eng_plate_temp_initial_layer"] == 80
    abs_ = materials.plate_defaults({"filament_type": "ABS", "hot_plate_temp": 100})
    assert abs_["supertack_plate_temp"] == 0 and abs_["eng_plate_temp"] == 100
    mine = {"filament_type": "PLA", "hot_plate_temp": 60, "cool_plate_temp": 30}
    assert "cool_plate_temp" not in materials.fill_plates(mine) and mine["cool_plate_temp"] == 30


def test_profiles_from_before_get_the_other_plates_once(client):
    from forge import materials
    p = _profile(client)
    pid = p["id"]
    got = client.get(f"/api/profiles/{pid}").json()["settings"]
    client.put(f"/api/profiles/{pid}", json={"settings": {k: None for k in materials.plate_defaults(got)}})  # an old profile
    s = client.get(f"/api/profiles/{pid}").json()["settings"]
    assert "eng_plate_temp" not in s and "cool_plate_temp" not in s
    assert client.app.state.fill_missing_plates() == [pid]
    s = client.get(f"/api/profiles/{pid}").json()["settings"]
    assert s["eng_plate_temp"] == s["hot_plate_temp"] and s["cool_plate_temp"] == 35
    preset = json.loads(next((client.root / "user" / "default" / "_local").rglob(f"{p['name']}.json")).read_text())
    assert preset["eng_plate_temp"] == [str(s["hot_plate_temp"])], "Orca gets them too"
    assert client.app.state.fill_missing_plates() == []  # only once

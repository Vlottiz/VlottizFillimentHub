import ast
import json

import pytest
from fastapi.testclient import TestClient

from forge import orca


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "orca"
    (root / "user" / "default" / "filament").mkdir(parents=True)
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(root))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.root = root
    return c


def test_local_bundle_layout_matches_orca(tmp_path):
    acct = tmp_path / "user" / "default"
    bid, names = orca.write_local_bundle([{"name": "Giantarm PLA @Snapmaker U1", "type": "filament"}], "VlottizFF", acct)
    assert bid == "vlottizff" and names == ["_local/vlottizff/Giantarm PLA @Snapmaker U1"]
    meta = json.loads((acct / "_local" / "vlottizff" / "bundle_metadata.json").read_text())
    assert meta["id"] == "vlottizff" and meta["name"] == "VlottizFF"
    assert meta["filament_presets"] == ["Giantarm PLA @Snapmaker U1.json"]
    assert (acct / "_local" / "vlottizff" / "filament" / "Giantarm PLA @Snapmaker U1.json").is_file()
    # a second filament is added, the first kept; writing the same one again doesn't duplicate it
    orca.write_local_bundle([{"name": "Other PETG"}], "VlottizFF", acct)
    orca.write_local_bundle([{"name": "Other PETG"}], "VlottizFF", acct)
    meta = json.loads((acct / "_local" / "vlottizff" / "bundle_metadata.json").read_text())
    assert meta["filament_presets"] == ["Giantarm PLA @Snapmaker U1.json", "Other PETG.json"]


def test_plugin_round_trip(client):
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk", "material": "PLA", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    assert client.get("/api/orca/plugin").json()["connected"] is False
    r = client.put("/api/printers/1/toolheads/2", json={"profile_id": p["id"], "push_to_orca": True}).json()
    cmd = r["orca_command"]
    assert cmd["slot"] == 2 and cmd["state"] == "queued" and cmd["plugin_connected"] is False
    # the preset was written into the VlottizFF local bundle, where the plugin can reload it
    bundle = client.root / "user" / "default" / "_local" / "vlottizff"
    assert (bundle / "filament").is_dir() and (bundle / "bundle_metadata.json").is_file()

    # the plugin checks in and picks up the job
    got = client.post("/api/orca/plugin/poll", json={"version": "0.1.0", "done": []}).json()["commands"]
    assert len(got) == 1 and got[0]["slot"] == 2 and got[0]["bundle_id"] == "vlottizff"
    names = got[0]["names"]
    assert names[0].startswith("VlottizFF ") and any(n.startswith("_local/vlottizff/") for n in names)
    assert client.post("/api/orca/plugin/poll", json={"done": []}).json()["commands"] == []  # not sent twice
    st = client.get("/api/orca/plugin").json()
    assert st["connected"] and st["version"] == "0.1.0" and st["commands"][-1]["state"] == "sent"
    assert st["outdated"] is True and st["latest"] == "0.4.0"  # an old plugin: Orbit says to reinstall
    client.post("/api/orca/plugin/poll", json={"version": "0.4.0", "how": "auto", "done": []})
    st = client.get("/api/orca/plugin").json()
    assert st["outdated"] is False and st["how"] == "auto"
    # it reports back
    client.post("/api/orca/plugin/poll", json={"done": [{"id": cmd["id"], "ok": True, "name": names[-1]}]})
    assert client.get("/api/orca/plugin").json()["commands"][-1]["state"] == "done"
    client.put("/api/printers/1/toolheads/3", json={"profile_id": p["id"], "push_to_orca": True})
    c3 = client.post("/api/orca/plugin/poll", json={"done": []}).json()["commands"][0]
    client.post("/api/orca/plugin/poll", json={"done": [{"id": c3["id"], "ok": False, "error": "user cancelled"}]})
    last = client.get("/api/orca/plugin").json()["commands"][-1]
    assert last["state"] == "failed" and last["error"] == "user cancelled"
    # the plugin file is served for installing into Orca
    r = client.get("/api/orca/plugin/file")
    assert r.status_code == 200 and "[tool.orcaslicer.plugin]" in r.text


def test_plugin_file_is_valid_python_with_orca_header():
    from forge import app as app_mod
    src = (app_mod.ROOT / "orca_plugin" / "orbit_link.py").read_text()
    tree = ast.parse(src)
    classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    assert {"OrbitLink", "OrbitLinkPlugin"} <= classes
    assert src.startswith("# /// script") and 'name = "Orbit Link"' in src
    # asks for its network permission while Orca loads it (on Orca's main thread, so Orca can prompt),
    # before registering, as Orca 2.5.2's request_permissions requires
    reg = src.index("def register_capabilities")
    assert src.index("orca.request_permissions(network=[APP], threading=True)", reg) < src.index("orca.register_capability(", reg)
    assert 'APP = "http://127.0.0.1:8765"' in src
    # starts by itself when Orca loads it; Run still works by hand
    cap = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "OrbitLink")
    assert {"on_load", "on_unload", "execute"} <= {f.name for f in cap.body if isinstance(f, ast.FunctionDef)}


def _plugin_module(monkeypatch, presets, bundle_presets=(), ids=("vlottizff",)):
    """Load the real plugin file against a fake 'orca' module."""
    import importlib.util
    import sys
    import types
    state = {"names": set(presets), "reloads": 0, "slot": None}

    class Filaments:
        def preset_names(self):
            return sorted(state["names"])

    class Tx:
        def commit(self):
            pass

    def reload_local(bid):
        state["reloads"] += 1
        state["names"] |= set(bundle_presets)

    fake = types.ModuleType("orca")
    fake.host = types.SimpleNamespace(
        preset_bundle=lambda: types.SimpleNamespace(filaments=Filaments()),
        preset=types.SimpleNamespace(
            bundles=types.SimpleNamespace(reload_local=reload_local, list_ids=lambda: list(ids)),
            filament=types.SimpleNamespace(begin_update=lambda slot_number, preset_name: (
                state.update(slot=(slot_number, preset_name)) or Tx()))))
    fake.base = object
    fake.script = types.SimpleNamespace(ScriptPluginCapabilityBase=object)
    fake.plugin = lambda cls: cls
    fake.ExecutionResult = types.SimpleNamespace(success=lambda msg: msg)
    monkeypatch.setitem(sys.modules, "orca", fake)
    spec = importlib.util.spec_from_file_location("orbit_link_test", orca.Path(__file__).resolve().parent.parent / "forge/orca_plugin/orbit_link.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    return mod, state


def test_plugin_finds_the_preset_and_explains_when_it_cant(monkeypatch):
    cmd = {"slot": 1, "bundle_id": "vlottizff", "label": "ELEGOO PLA Wood Walnut",
           "names": ["Vlottiz ELEGOO PLA Wood Walnut @Snapmaker U1", "_local/vlottizff/ELEGOO PLA Wood Walnut @Snapmaker U1"]}
    mod, st = _plugin_module(monkeypatch, ["Generic PLA"], ["_local/vlottizff/ELEGOO PLA Wood Walnut @Snapmaker U1"])
    assert mod.load(cmd) == "_local/vlottizff/ELEGOO PLA Wood Walnut @Snapmaker U1" and st["slot"][0] == 1
    # same preset, different case / folder: still found
    mod, st = _plugin_module(monkeypatch, ["_local/other/elegoo pla wood walnut @snapmaker u1"])
    assert mod.load(cmd) == "_local/other/elegoo pla wood walnut @snapmaker u1" and st["reloads"] == 0
    # really missing: it reloads twice, then says what Orca has
    mod, st = _plugin_module(monkeypatch, ["Generic PLA", "Vlottiz Elegoo Walnut old"], [], ids=("orbit",))
    with pytest.raises(RuntimeError) as e:
        mod.load(cmd)
    assert st["reloads"] == 2 and "Bundles Orca sees: orbit" in str(e.value) and "Vlottiz Elegoo Walnut old" in str(e.value)


def test_bundle_goes_into_every_orca_account_folder(tmp_path, monkeypatch):
    root = tmp_path / "orca"
    for acct in ("default", "1234567"):
        (root / "user" / acct / "filament").mkdir(parents=True)
    (root / "OrcaSlicer.conf").write_text(json.dumps({"app": {"preset_folder": "default"}}))
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(root))
    assert [d.name for d in orca.account_dirs(root)] == ["1234567", "default"]
    from forge.app import create_app
    c = TestClient(create_app(tmp_path / "t.db", manage_ai=False))
    f = c.post("/api/filaments", json={"brand": "Elegoo", "name": "Walnut", "material": "PLA", "spec": {}}).json()
    p = c.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    c.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "push_to_orca": True})
    for acct in ("default", "1234567"):
        assert list((root / "user" / acct / "_local").glob("*/filament/*Walnut*.json")), acct


def test_names_with_slashes_load_and_match(client, monkeypatch):
    """'CR-White (255/255/255)': a file name can't hold '/', so Orca knows it as '(255_255_255)'."""
    f = client.post("/api/filaments", json={"brand": "Creality", "name": "PETG Basic CR-White (255/255/255)",
                                            "material": "PETG", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    r = client.put("/api/printers/1/toolheads/1", json={"profile_id": p["id"], "push_to_orca": True}).json()
    got = client.post("/api/orca/plugin/poll", json={"version": "0.3.2", "done": []}).json()["commands"][0]
    assert all("/255" not in n.rsplit("/", 1)[-1] and "255_255_255" in n for n in got["names"]), got["names"]
    files = list((client.root / "user" / "default" / "_local").glob("*/filament/*255_255_255*.json"))
    assert files and json.loads(files[0].read_text())["name"].endswith("(255_255_255) @Snapmaker U1")
    # the plugin finds it under Orca's name, even if it was asked for the old one with slashes
    mod, st = _plugin_module(monkeypatch, [], [f"_local/{got['bundle_id']}/Creality PETG Basic CR-White (255_255_255) @Snapmaker U1"])
    old = {**got, "names": ["Vlottiz Creality PETG Basic CR-White (255/255/255) @Snapmaker U1",  # what Orbit 1.0.60 sent
                            f"_local/{got['bundle_id']}/Creality PETG Basic CR-White (255/255/255) @Snapmaker U1"]}
    assert mod.load(old).endswith("(255_255_255) @Snapmaker U1")
    # and when Orca reports that name in a slot, Orbit knows which profile it is
    client.post("/api/orca/plugin/poll", json={"version": "0.3.2", "done": [{"id": got["id"], "ok": True,
                                                                           "name": mod.load(old)}]})
    assert client.get(f"/api/profiles/{p['id']}").json()["loaded_in"][0]["toolhead"] == 1


def test_changes_show_in_orca_without_a_restart(client, monkeypatch):
    """With the plugin (0.4.0+) running, Orbit asks it to reload the bundles it changed."""
    poll = lambda version, done=(): client.post("/api/orca/plugin/poll", json={"version": version, "done": list(done)}).json()
    poll("0.3.2")  # an older plugin can't reload: it gets no reload jobs
    f = client.post("/api/filaments", json={"brand": "Elegoo", "name": "PLA Matte Navy", "material": "PLA", "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()  # added to Orca automatically
    assert "Orca shows it in a moment" not in p["orca_added"]
    assert [c for c in poll("0.3.2")["commands"] if c.get("reload")] == []

    poll("0.4.0")
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"slow_down_layer_time": 9}})  # kept up to date in Orca
    jobs = [c for c in poll("0.4.0")["commands"] if c.get("reload")]
    assert len(jobs) == 1 and jobs[0]["reload"] == ["vlottizff"]
    f2 = client.post("/api/filaments", json={"brand": "eSUN", "name": "PETG", "material": "PETG", "spec": {}}).json()
    p2 = client.post("/api/profiles", json={"filament_id": f2["id"], "printer_id": 1}).json()
    assert "Orca shows it in a moment" in p2["orca_added"]

    # the plugin side: a reload job reloads each bundle and reports back
    mod, state = _plugin_module(monkeypatch, [])
    monkeypatch.setattr(mod, "call", lambda path, body: {"commands": [{"id": "r1", "reload": ["vlottiz-pla", "vlottiz-petg"]}]})
    done, _ = mod.poll_once([], "auto")
    assert state["reloads"] == 2 and done == [{"id": "r1", "ok": True, "name": "reloaded"}]

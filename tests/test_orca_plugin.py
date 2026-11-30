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
    assert st["outdated"] is True and st["latest"] == "0.3.0"  # an old plugin: Orbit says to reinstall
    client.post("/api/orca/plugin/poll", json={"version": "0.3.0", "how": "auto", "done": []})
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

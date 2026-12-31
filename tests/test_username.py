import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "orca"
    (root / "user" / "default" / "filament").mkdir(parents=True)
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(root))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.orca = root / "user" / "default" / "filament"
    return c


def _profile(c):
    f = c.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA", "spec": {}}).json()
    return c.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()


def test_new_install_asks_for_a_username(client):
    u = client.get("/api/settings/username").json()
    assert u == {"username": "", "confirmed": False, "suggestion": "", "in_orca": 0, "in_bundle": True}
    assert client.put("/api/settings/username", json={"username": "  "}).status_code == 400
    assert client.put("/api/settings/username", json={"username": "a/b"}).status_code == 400
    r = client.put("/api/settings/username", json={"username": "Vlottiz"}).json()
    assert r["confirmed"] and r["username"] == "Vlottiz" and r["group"]["name"] == "Vlottiz"
    # it's the Orca group name: presets are "Vlottiz Giantarm PLA ..." with Vlottiz as the vendor
    p = _profile(client)
    pre = client.get(f"/api/profiles/{p['id']}/preview").json()
    assert pre["name"].startswith("Vlottiz Giantarm") and pre["filament_vendor"] == ["Vlottiz"]
    # and what friends see
    assert client.get("/api/share/settings").json()["my_name"] == "Vlottiz"


def test_existing_user_keeps_their_name_and_can_rename_orca_presets(client):
    client.put("/api/orca/place", json={"in_bundle": False, "move": False})  # User presets, the way it was
    p = _profile(client)  # made before any username: the old default group
    u = client.get("/api/settings/username").json()
    assert u["username"] == "VlottizFF" and u["confirmed"] is False and u["suggestion"] == "VlottizFF"
    client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": str(client.orca)})
    assert [f.name for f in client.orca.glob("*.json")] == ["VlottizFF Giantarm PLA Silk Silver @Snapmaker U1.json"]
    assert client.get("/api/settings/username").json()["in_orca"] == 1

    # keeping the same name changes nothing in Orca
    client.put("/api/settings/username", json={"username": "VlottizFF"})
    assert len(list(client.orca.glob("*.json"))) == 1

    # a new name: the preset in Orca is renamed, not duplicated
    r = client.put("/api/settings/username", json={"username": "Vlottiz"}).json()
    assert r["moved"] == ["Giantarm PLA Silk Silver @Snapmaker U1"]
    files = sorted(f.name for f in client.orca.glob("*.json"))
    assert files == ["Vlottiz Giantarm PLA Silk Silver @Snapmaker U1.json"]
    data = json.loads((client.orca / files[0]).read_text())
    assert data["filament_vendor"] == ["Vlottiz"]
    # or leave Orca alone if you'd rather
    r = client.put("/api/settings/username", json={"username": "Nick", "move_orca": False}).json()
    assert r["moved"] == [] and len(list(client.orca.glob("*.json"))) == 1


def test_friends_filament_keeps_their_name_in_orca(client):
    client.put("/api/settings/username", json={"username": "Sam"})
    p = _profile(client)
    client.app.state.db.update("profiles", p["id"], {"name": "Vlottiz's Giantarm PLA Silk Silver @Snapmaker U1",
                                                     "shared_from": "Vlottiz"})
    pre = client.get(f"/api/profiles/{p['id']}/preview").json()
    assert pre["name"] == "Vlottiz's Giantarm PLA Silk Silver @Snapmaker U1"  # not "Sam Vlottiz's ..."
    assert pre["filament_vendor"] == ["Vlottiz"]


def test_installed_list_for_the_toolhead_picker(client):
    client.put("/api/settings/username", json={"username": "Vlottiz"})
    client.put("/api/orca/place", json={"auto_add": False})
    p = _profile(client)
    f2 = client.post("/api/filaments", json={"brand": "eSUN", "name": "PETG", "material": "PETG", "spec": {}}).json()
    other = client.post("/api/profiles", json={"filament_id": f2["id"], "printer_id": 1}).json()
    client.post(f"/api/profiles/{p['id']}/install", json={"target_dir": str(client.orca)})
    got = {x["id"]: x["in_orca"] for x in client.get("/api/orca/installed").json()}
    assert got[p["id"]] is True and got[other["id"]] is False
    pr = client.put("/api/printers/1/toolheads/3", json={"profile_id": p["id"]}).json()
    assert pr["data"]["loaded"]["3"]["profile_id"] == p["id"] and pr["data"]["loaded"]["3"]["source"] == "app"

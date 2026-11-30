import json

import pytest
from fastapi.testclient import TestClient

from forge import orca


def _process(d, name, post=None, **extra):
    data = {"name": name, "from": "User", "inherits": "0.20mm Standard @Snapmaker U1", **extra}
    if post is not None:
        data["post_process"] = post
    (d / f"{name}.json").write_text(json.dumps(data))


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "orca"
    proc = root / "user" / "default" / "process"
    proc.mkdir(parents=True)
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(root))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.proc = proc
    return c


def test_hook_added_to_new_and_old_process_presets(client):
    cmd = client.get("/api/usage/hook").json()["command"]
    _process(client.proc, "Fine 0.12", post=None)
    _process(client.proc, "Strong", post=["C:\\tools\\cool.py;arg", '"C:\\Users\\me\\Downloads\\FilamentForge.exe" --report'])
    _process(client.proc, "Already", post=[cmd])
    h = client.get("/api/usage/hook").json()
    assert {x["name"]: x["has_hook"] for x in h["presets"]} == {"Already": True, "Fine 0.12": False, "Strong": False}
    assert h["auto"] is True

    added = client.put("/api/settings/hook", json={"auto": True}).json()["recently_added"]
    assert sorted(added) == ["Fine 0.12", "Strong"]
    strong = json.loads((client.proc / "Strong.json").read_text())
    # your own script stays; the old line (the exe was in Downloads) is replaced, not doubled
    assert strong["post_process"] == ["C:\\tools\\cool.py;arg", cmd]
    assert strong["inherits"] == "0.20mm Standard @Snapmaker U1"
    assert json.loads((client.proc / "Already.json").read_text())["post_process"] == [cmd]
    assert all(x["has_hook"] for x in client.get("/api/usage/hook").json()["presets"])

    # a process preset you make later gets it on the next check
    _process(client.proc, "New one")
    assert orca.ensure_hook(cmd) == ["New one"]
    assert orca.ensure_hook(cmd) == []  # nothing to do the second time


def test_hook_can_be_turned_off(client):
    _process(client.proc, "Mine")
    r = client.put("/api/settings/hook", json={"auto": False}).json()
    assert r["auto"] is False and r["presets"][0]["has_hook"] is False
    client.get("/api/orca/live")
    assert "post_process" not in json.loads((client.proc / "Mine.json").read_text())


def test_is_hook_line():
    assert orca.is_hook_line('"C:\\FilamentForge\\FilamentForge.exe" --report')
    assert orca.is_hook_line('"C:\\Orbit\\Orbit.exe" --report')
    assert orca.is_hook_line('"/usr/bin/python3" "/home/me/ff/run.py" --report')
    assert not orca.is_hook_line("C:\\tools\\other.exe --report")


def test_old_data_folder_is_adopted(tmp_path):
    from forge import paths
    old, new = tmp_path / "FilamentForge", tmp_path / "Orbit"
    (old / "photos").mkdir(parents=True)
    (old / "forge.db").write_text("x")
    assert paths.adopt_old_folder(old, new) == new
    assert (new / "forge.db").read_text() == "x" and not old.exists()
    # both exist (e.g. a fresh Orbit folder): the new one wins, the old one is left alone
    old.mkdir()
    assert paths.adopt_old_folder(old, new) == new and old.exists()
    # nothing at all: the new one
    assert paths.adopt_old_folder(tmp_path / "nope", tmp_path / "Orbit2") == tmp_path / "Orbit2"

import pytest
from fastapi.testclient import TestClient

from forge import backgrounds, updates


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "orca" / "user" / "default" / "process").mkdir(parents=True)
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    def offline(*a, **k):
        raise OSError("offline")
    c.app.state.updater = updates.Updater("1.0.0", exe=None, get=offline)
    c.app.state.backgrounds = backgrounds.Library(tmp_path / "bg", get=offline)
    return c


def test_fresh_install_says_what_to_set_up(client):
    h = client.get("/api/health").json()
    by = {c["key"]: c for c in h["checks"]}
    assert by["username"]["status"] == "warn" and by["username"]["fix"] == "username"
    assert by["orca"]["status"] == "ok"
    assert by["printer"]["status"] == "warn" and by["printer"]["fix"] == "link"   # the example U1, not linked
    assert by["backups"]["fix"] == "backup_now" and by["plugin"]["status"] == "info"
    assert by["updates"]["status"] == "info" and "Couldn't check" in by["updates"]["detail"]
    assert h["problems"] >= 2 and h["worst"] == "warn"
    assert [c["status"] for c in h["checks"]] == sorted((c["status"] for c in h["checks"]), key=["bad", "warn", "info", "ok"].index)

    # fixing things turns them green
    client.put("/api/settings/username", json={"username": "Vlottiz"})
    client.post("/api/backups/now")
    by = {c["key"]: c for c in client.get("/api/health").json()["checks"]}
    assert by["username"]["status"] == "ok" and by["backups"]["status"] == "ok"

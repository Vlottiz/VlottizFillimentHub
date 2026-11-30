from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.dir = tmp_path / "backups"
    return c


def test_rolling_backups_keep_a_week_of_dailies_and_two_weeks_of_weeklies(client):
    start = date(2026, 11, 1)
    for i in range(20):  # 20 days of the app running
        client.app.state.auto_backup((start + timedelta(days=i)).isoformat())
        client.app.state.auto_backup((start + timedelta(days=i)).isoformat())  # checked again the same day: nothing new
    names = sorted(p.name for p in client.dir.glob("*.zip"))
    assert [n for n in names if n.startswith("daily-")] == [f"daily-2026-11-{d:02d}.zip" for d in range(14, 21)]
    assert [n for n in names if n.startswith("weekly-")] == ["weekly-2026-11-08.zip", "weekly-2026-11-15.zip"]
    listed = client.get("/api/backups").json()
    assert listed["keep"] == {"daily": 7, "weekly": 14} and listed["backups"][0]["name"] == "weekly-2026-11-15.zip"


def test_restore_an_automatic_backup(client):
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk", "material": "PLA", "spec": {}}).json()
    made = client.post("/api/backups/now").json()["made"]
    assert made and made[0].startswith("daily-")
    client.delete(f"/api/filaments/{f['id']}")
    assert client.get("/api/filaments").json() == []
    r = client.post(f"/api/backups/{made[0]}/restore").json()
    assert r["ok"] and [x["name"] for x in client.get("/api/filaments").json()] == ["PLA Silk"]
    assert client.post("/api/backups/../../etc/restore").status_code in (404, 405)  # never reaches a file
    assert client.post("/api/backups/nope.zip/restore").status_code == 404

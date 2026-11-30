import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from forge import backgrounds

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def _item(nid, title, day, desc="A Hubble Space Telescope image of a spiral galaxy.", keywords=("Hubble", "Galaxies"), media="image"):
    return {"href": f"https://images-assets.nasa.gov/image/{nid}/collection.json",
            "data": [{"nasa_id": nid, "title": title, "date_created": f"{day}T00:00:00Z", "media_type": media,
                      "description": desc, "keywords": list(keywords), "secondary_creator": "NASA, ESA, and the Hubble team"}],
            "links": [{"href": f"https://images-assets.nasa.gov/image/{nid}/{nid}~thumb.jpg", "rel": "preview", "render": "image"}]}


SEARCH = {"collection": {"items": [
    _item("hubble-ngc1300", "Hubble Views Barred Spiral NGC 1300", "2025-03-02"),
    _item("hubble-crab", "Hubble's Crab Nebula", "2025-06-10", desc="Hubble image of a supernova remnant nebula."),
    _item("hubble-team", "Hubble Team Celebrates Anniversary", "2025-07-01", desc="The Hubble team at Goddard, galaxy cake."),
    _item("hubble-video", "Hubble galaxy flythrough", "2025-08-01", media="video"),
    _item("jwst-thing", "Webb sees a galaxy", "2025-09-01", desc="James Webb image of a galaxy.", keywords=("JWST",)),
    _item("../etc/passwd", "Hubble galaxy", "2025-01-01"),
]}}


class FakeNasa:
    def __init__(self):
        self.calls, self.down = [], False

    def __call__(self, url, timeout=20):
        self.calls.append(url)
        if self.down:
            raise OSError("offline")
        if url.startswith(backgrounds.SEARCH):
            return json.dumps(SEARCH).encode()
        if "~large.jpg" in url and "ngc1300" in url:
            return b"<html>not found</html>"  # no large size: falls back to medium
        return JPEG


def test_parse_keeps_hubble_galaxy_and_nebula_pictures_newest_first():
    got = backgrounds.parse_search(SEARCH)
    assert [x["id"] for x in got] == ["hubble-crab", "hubble-ngc1300"]  # no team photo, video, Webb, or bad id
    crab = got[0]
    assert crab["credit"] == "NASA, ESA, and the Hubble team" and crab["thumb"].endswith("~thumb.jpg")
    assert crab["page"] == "https://images.nasa.gov/details/hubble-crab" and crab["date"] == "2025-06-10"


def test_library_refreshes_daily_saves_images_and_survives_offline(tmp_path):
    nasa = FakeNasa()
    lib = backgrounds.Library(tmp_path / "bg", get=nasa)
    idx = lib.refresh()
    assert [x["id"] for x in idx["items"]] == ["hubble-crab", "hubble-ngc1300"] and idx["error"] is None
    n = len(nasa.calls)
    lib.refresh()
    assert len(nasa.calls) == n  # once a day

    path = lib.image("hubble-ngc1300")
    assert path.read_bytes() == JPEG and any("~medium.jpg" in c for c in nasa.calls)
    assert lib.image("not-on-the-list") is None and lib.image("../etc/passwd") is None

    nasa.down = True
    idx = lib.refresh(force=True)
    assert [x["id"] for x in idx["items"]] == ["hubble-crab", "hubble-ngc1300"]  # kept the list
    assert "Couldn't reach NASA" in idx["error"]
    assert lib.image("hubble-ngc1300") == path  # saved: works offline
    assert lib.image("hubble-crab") is None      # never downloaded, and offline
    assert lib.pick_for_today(idx["items"], date(2026, 1, 1)) != lib.pick_for_today(idx["items"], date(2026, 1, 2))


@pytest.fixture
def client(tmp_path, monkeypatch):
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.app.state.backgrounds = backgrounds.Library(tmp_path / "bg", get=FakeNasa())
    return c


def test_background_choices(client):
    r = client.get("/api/backgrounds").json()
    assert r["mode"] == "daily" and r["items"] == [] and r["current"] is None  # nothing fetched yet: stars
    r = client.post("/api/backgrounds/refresh").json()
    assert len(r["items"]) == 2 and r["current"]["id"] in {"hubble-crab", "hubble-ngc1300"}

    r = client.put("/api/settings/background", json={"mode": "pick", "id": "hubble-crab"}).json()
    assert r["current"]["id"] == "hubble-crab" and r["mode"] == "pick"
    img = client.get("/api/backgrounds/image/hubble-crab")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content == JPEG
    assert client.get("/api/backgrounds").json()["items"][0]["saved"] is True
    assert client.get("/api/backgrounds/image/nope").status_code == 404

    r = client.put("/api/settings/background", json={"mode": "stars"}).json()
    assert r["current"] is None
    assert client.put("/api/settings/background", json={"mode": "pick"}).status_code == 400
    assert client.put("/api/settings/background", json={"mode": "rainbow"}).status_code == 400

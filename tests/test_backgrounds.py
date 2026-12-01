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
    # NASA's library also has telescope hardware and talks whose captions mention Hubble and galaxies
    _item("roman-stack", "Roman Space Telescope - Full Stack", "2026-08-07", desc="Successor to Hubble, will survey galaxies."),
    _item("roman-talk", "Dr. Julie McEnery, Senior Project Scientist for NASA's Nancy Grace Roman", "2026-07-21",
          desc="A talk about Hubble and galaxies."),
    _item("roman-ship", "Roman Space Telescope Transport to PHSF", "2026-06-21", desc="Hubble's successor; galaxy surveys."),
    _item("spherex", "SPHEREx: Part of a Lineage of NASA Space Telescopes", "2026-05-01", desc="Like Hubble, it studies galaxies."),
    _item("wise-eagle", "The Eagle Nebula Observed by WISE", "2026-04-01", desc="An infrared view of a nebula.", keywords=("WISE",)),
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


def test_parse_keeps_only_space_objects_from_hubble_and_webb_newest_first():
    got = backgrounds.parse_search(SEARCH)
    # no telescope hardware, talks, team photos, videos, other telescopes or bad ids
    assert [x["id"] for x in got] == ["jwst-thing", "hubble-crab", "hubble-ngc1300"]
    crab = got[1]
    assert crab["credit"] == "NASA, ESA, and the Hubble team" and crab["thumb"].endswith("~thumb.jpg")
    assert crab["page"] == "https://images.nasa.gov/details/hubble-crab" and crab["date"] == "2025-06-10"


def test_library_refreshes_daily_saves_images_and_survives_offline(tmp_path):
    nasa = FakeNasa()
    lib = backgrounds.Library(tmp_path / "bg", get=nasa)
    idx = lib.refresh()
    assert [x["id"] for x in idx["items"]] == ["jwst-thing", "hubble-crab", "hubble-ngc1300"] and idx["error"] is None
    assert len(nasa.calls) == len(backgrounds.QUERIES) + len(backgrounds.LAUNCH_QUERIES)  # deep space, then launches
    n = len(nasa.calls)
    lib.refresh()
    assert len(nasa.calls) == n  # once a day

    path = lib.image("hubble-ngc1300")
    assert path.read_bytes() == JPEG and any("~medium.jpg" in c for c in nasa.calls)
    assert lib.image("not-on-the-list") is None and lib.image("../etc/passwd") is None

    nasa.down = True
    idx = lib.refresh(force=True)
    assert [x["id"] for x in idx["items"]] == ["jwst-thing", "hubble-crab", "hubble-ngc1300"]  # kept the list
    assert "Couldn't reach NASA" in idx["error"]
    assert lib.image("hubble-ngc1300") == path  # saved: works offline
    assert lib.image("hubble-crab") is None      # never downloaded, and offline
    days = [lib.pick_for_today(idx["items"], date(2026, 1, d))["id"] for d in range(1, 15)]
    assert len(set(days)) > 1 and lib.pick_for_today(idx["items"], date(2026, 1, 1))["id"] == days[0]  # same all day


def test_old_saved_list_drops_telescope_photos_and_is_fetched_again(tmp_path):
    nasa = FakeNasa()
    lib = backgrounds.Library(tmp_path / "bg", get=nasa)
    (tmp_path / "bg").mkdir()
    import time
    lib.index_file.write_text(json.dumps({"fetched_at": time.time(), "error": None, "items": [
        {"id": "roman-stack", "title": "Roman Space Telescope - Full Stack"},
        {"id": "hubble-crab", "title": "Hubble's Crab Nebula"}]}))
    assert [x["id"] for x in lib.index()["items"]] == ["hubble-crab"]  # gone straight away
    assert len(lib.refresh()["items"]) == 3 and nasa.calls  # saved by an older Orbit: fetched again today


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
    assert r["mode"] == "random" and r["items"] == [] and r["current"] is None  # nothing fetched yet: stars
    r = client.post("/api/backgrounds/refresh").json()
    assert len(r["items"]) == 3 and r["current"]["id"] in {"jwst-thing", "hubble-crab", "hubble-ngc1300"}

    r = client.put("/api/settings/background", json={"mode": "pick", "id": "hubble-crab"}).json()
    assert r["current"]["id"] == "hubble-crab" and r["mode"] == "pick"
    img = client.get("/api/backgrounds/image/hubble-crab")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content == JPEG
    assert next(x for x in client.get("/api/backgrounds").json()["items"] if x["id"] == "hubble-crab")["saved"] is True
    assert client.get("/api/backgrounds/image/nope").status_code == 404

    r = client.put("/api/settings/background", json={"mode": "stars"}).json()
    assert r["current"] is None
    assert client.put("/api/settings/background", json={"mode": "pick"}).status_code == 400
    assert client.put("/api/settings/background", json={"mode": "rainbow"}).status_code == 400


def test_random_every_launch_and_shuffle(client):
    client.post("/api/backgrounds/refresh")
    r = client.put("/api/settings/background", json={"mode": "random"}).json()
    first = r["current"]["id"]
    assert r["mode"] == "random" and all(client.get("/api/backgrounds").json()["current"]["id"] == first for _ in range(5))
    r = client.post("/api/backgrounds/shuffle").json()
    assert r["current"]["id"] != first and r["mode"] == "random"  # always a different one
    client.app.state.bg_launch_pick = None  # what a restart does
    assert client.get("/api/backgrounds").json()["current"]["id"] in {"jwst-thing", "hubble-crab", "hubble-ngc1300"}


def test_timed_random_uses_real_time_and_favourites(client, monkeypatch):
    from forge import app as app_mod
    client.post("/api/backgrounds/refresh")
    clock = [1_000_000.0]
    monkeypatch.setattr(app_mod.time, "time", lambda: clock[0])
    r = client.put("/api/settings/background", json={"mode": "random", "every": 600}).json()
    first = r["current"]["id"]
    assert r["every"] == 600 and r["next_change_at"] == clock[0] + 600
    clock[0] += 599
    assert client.get("/api/backgrounds").json()["current"]["id"] == first  # not yet
    clock[0] += 2
    assert client.get("/api/backgrounds").json()["current"]["id"] != first  # 10 minutes of real time later
    # the clock keeps running while Orbit is closed: a restart doesn't reset it
    pick = client.get("/api/backgrounds").json()["current"]["id"]
    client.app.state.bg_launch_pick = None
    assert client.get("/api/backgrounds").json()["current"]["id"] == pick
    assert client.put("/api/settings/background", json={"mode": "random", "every": 42}).status_code == 400

    # favourites: only those, on the same timer
    r = client.put("/api/settings/background", json={"mode": "favourites", "every": 300}).json()
    assert r["note"] and r["current"]  # none yet: all of them, with a hint
    client.post("/api/backgrounds/favourites/hubble-crab")
    r = client.post("/api/backgrounds/favourites/jwst-thing").json()
    assert set(r["favourites"]) == {"hubble-crab", "jwst-thing"} and r["note"] is None
    assert [x["id"] for x in r["items"] if x["favourite"]] == ["jwst-thing", "hubble-crab"]
    seen = set()
    for _ in range(12):
        clock[0] += 301
        seen.add(client.get("/api/backgrounds").json()["current"]["id"])
    assert seen == {"hubble-crab", "jwst-thing"}
    r = client.post("/api/backgrounds/favourites/jwst-thing").json()  # tap again: off
    assert r["favourites"] == ["hubble-crab"] and r["current"]["id"] == "hubble-crab"


def test_old_daily_setting_becomes_random_every_24_hours(client):
    client.app.state.db.set_setting("background", {"mode": "daily", "id": None})
    r = client.get("/api/backgrounds").json()
    assert r["mode"] == "random" and r["every"] == 86400


LAUNCHES = {"collection": {"items": [
    _item("crew9", "NASA's SpaceX Crew-9 Launch", "2024-09-28", desc="A SpaceX Falcon 9 rocket lifts off.", keywords=("SpaceX",)),
    _item("fh-rollout", "SpaceX Falcon Heavy Rollout for Europa Clipper", "2024-10-10", desc="At Launch Complex 39A.", keywords=("Falcon",)),
    _item("presser", "Crew-9 Prelaunch News Conference", "2024-09-27", desc="SpaceX and NASA officials.", keywords=("SpaceX",)),
    _item("walkout", "Crew-8 Walkout", "2024-03-03", desc="Astronauts walk to the SpaceX Dragon.", keywords=("SpaceX",)),
]}}


def test_spacex_launches_are_their_own_kind(tmp_path):
    got = backgrounds.parse_search(LAUNCHES, "launch")
    assert [x["id"] for x in got] == ["fh-rollout", "crew9"] and {x["kind"] for x in got} == {"launch"}  # no press or walkout photos
    assert backgrounds.parse_search(LAUNCHES, "space") == []  # not deep space

    class Nasa(FakeNasa):
        def __call__(self, url, timeout=20):
            if url.startswith(backgrounds.SEARCH) and "spacex" in url.lower().replace("%20", " "):
                return json.dumps(LAUNCHES).encode()
            return super().__call__(url, timeout)
    idx = backgrounds.Library(tmp_path / "bg", get=Nasa()).refresh()
    kinds = {x["id"]: x["kind"] for x in idx["items"]}
    assert kinds["crew9"] == "launch" and kinds["hubble-crab"] == "space"


def test_choose_which_kinds_random_uses(client):
    client.app.state.backgrounds.get = type("N", (FakeNasa,), {"__call__": lambda self, url, timeout=20: (
        json.dumps(LAUNCHES).encode() if url.startswith(backgrounds.SEARCH) and "spacex" in url.lower()
        else FakeNasa.__call__(self, url, timeout))})()
    r = client.post("/api/backgrounds/refresh").json()
    assert r["kinds"] == ["space", "launch"] and {x["kind"] for x in r["items"]} == {"space", "launch"}
    r = client.put("/api/settings/background-kinds", json={"kinds": ["launch"]}).json()
    assert r["kinds"] == ["launch"]
    for _ in range(6):
        assert client.post("/api/backgrounds/shuffle").json()["current"]["kind"] == "launch"
    assert client.put("/api/settings/background-kinds", json={"kinds": []}).status_code == 400

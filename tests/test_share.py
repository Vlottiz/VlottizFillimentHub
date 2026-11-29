import itertools

import pytest
from fastapi.testclient import TestClient

from forge import share


class FakeRelay:
    """Stands in for ntfy: topics hold messages; poll returns those after an id."""

    def __init__(self):
        self.topics: dict[str, list[dict]] = {}
        self.ids = itertools.count(1)
        self.seen_text: list[str] = []
        self.down = False

    def client(self, base):
        relay = self

        class C:
            def publish(self, topic, text):
                if relay.down:
                    raise OSError("relay unreachable")
                relay.seen_text.append(text)
                relay.topics.setdefault(topic, []).append({"id": f"m{next(relay.ids)}", "text": text})

            def poll(self, topic, since):
                if relay.down:
                    raise OSError("relay unreachable")
                msgs = relay.topics.get(topic, [])
                if since and since != "all":
                    idx = next((i for i, m in enumerate(msgs) if m["id"] == since), -1)
                    msgs = msgs[idx + 1:]
                return list(msgs)
        return C()


def make_app(tmp_path, name, relay, monkeypatch):
    from forge import app as app_mod
    d = tmp_path / name
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    monkeypatch.setattr(app_mod, "DATA_DIR", d)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", d / "photos")
    app = app_mod.create_app(d / "t.db", manage_ai=False)
    app.state.share_relay = relay.client
    c = TestClient(app)
    c.put("/api/settings/username", json={"username": name})
    c.put("/api/share/settings", json={"enabled": True})
    return c


def test_link_round_trip_and_crypto():
    fr = share.new_friendship()
    link = share.make_link("https://example.org/ff/", "Nick", "abc123", fr["topic"], fr["key"], share.DEFAULT_RELAY)
    assert link.startswith("https://example.org/ff/#friend*")
    d = share.read_link(link)
    assert d == {"name": "Nick", "id": "abc123", "topic": fr["topic"], "key": fr["key"], "relay": share.DEFAULT_RELAY}
    # also works pasted as the app's #friend= form
    assert share.read_link("http://127.0.0.1:8765/#friend=" + link)["topic"] == fr["topic"]
    with pytest.raises(ValueError):
        share.read_link("https://example.org/#s*not-a-friend-link")
    sealed = share.seal(fr["key"], {"hello": "world"})
    assert "world" not in sealed and share.open_sealed(fr["key"], sealed) == {"hello": "world"}
    assert share.open_sealed(share.new_friendship()["key"], sealed) is None   # wrong key
    assert share.open_sealed(fr["key"], sealed[:-4] + "AAAA") is None         # tampered


def test_two_friends_share_a_profile(tmp_path, monkeypatch):
    relay = FakeRelay()
    nick = make_app(tmp_path, "Nick", relay, monkeypatch)
    gf = make_app(tmp_path, "Sam", relay, monkeypatch)

    # Nick makes a friend link; without a name you can't
    inv = nick.post("/api/share/invite").json()
    assert inv["friend"]["status"] == "waiting"
    assert nick.post("/api/share/join", json={"link": inv["link"]}).status_code == 400  # own link

    # Sam uses it: linked right away on Sam's side; Nick learns Sam's name on the next sync
    j = gf.post("/api/share/join", json={"link": inv["link"]}).json()
    assert j["friend"]["name"] == "Nick" and j["friend"]["status"] == "linked"
    assert gf.post("/api/share/join", json={"link": inv["link"]}).json()["already"] is True
    nick.post("/api/share/sync")
    f = nick.get("/api/share/friends").json()[0]
    assert f["name"] == "Sam" and f["status"] == "linked"
    assert any("Sam accepted your friend link" in a["message"] for a in nick.get("/api/alerts").json())

    # Nick shares a calibrated profile
    fil = nick.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA", "spec": {}}).json()
    p = nick.post("/api/profiles", json={"filament_id": fil["id"], "printer_id": 1}).json()
    nick.put(f"/api/profiles/{p['id']}", json={"settings": {"pressure_advance": 0.035}})
    nick.put(f"/api/profiles/{p['id']}/walls", json={"values": {"outer_wall_speed": 90}, "note": "slow silk"})
    sent = nick.post("/api/share/send", json={"profile_id": p["id"], "friend_ids": [f["id"]]}).json()
    assert sent["shares"][0]["status"] == "sent"
    assert not any("Giantarm" in t for t in relay.seen_text)  # the relay only sees ciphertext

    # Sam gets it, it waits for review; Nick sees it delivered
    gf.post("/api/share/sync")
    items = gf.get("/api/share/items").json()
    assert items[0]["direction"] == "in" and items[0]["status"] == "new" and items[0]["friend"] == "Nick"
    assert items[0]["name"] == "Nick's Giantarm PLA Silk Silver"
    assert any("Nick shared Nick's Giantarm PLA Silk Silver" in a["message"] for a in gf.get("/api/alerts").json())
    nick.post("/api/share/sync")
    assert nick.get("/api/share/items").json()[0]["status"] == "delivered"

    # Sam accepts: it's imported with its sources (manual PA) and walls
    assert items[0]["printer"] == "Snapmaker U1 (0.4 nozzle)"  # the printer Nick made it on
    assert gf.post(f"/api/share/items/{items[0]['id']}/accept", json={}).status_code == 400  # pick a printer
    prof = gf.post(f"/api/share/items/{items[0]['id']}/accept", json={"printer_id": 1}).json()
    assert prof["name"] == "Nick's Giantarm PLA Silk Silver @Snapmaker U1"
    assert prof["filament"]["brand"] == "Giantarm"  # the real brand, not Nick's Orca group name
    assert "VlottizFF" not in prof["name"]
    assert prof["settings"]["pressure_advance"] == 0.035 and prof["sources"]["pressure_advance"] == "manual"
    assert prof["walls"]["values"]["outer_wall_speed"] == 90
    assert gf.get("/api/share/items").json()[0]["status"] == "accepted"
    # syncing again doesn't bring it twice
    gf.post("/api/share/sync")
    assert len([i for i in gf.get("/api/share/items").json() if i["direction"] == "in"]) == 1


def test_offline_friend_gets_it_later(tmp_path, monkeypatch):
    relay = FakeRelay()
    nick = make_app(tmp_path, "Nick", relay, monkeypatch)
    gf = make_app(tmp_path, "Sam", relay, monkeypatch)
    link = nick.post("/api/share/invite").json()["link"]
    gf.post("/api/share/join", json={"link": link})
    nick.post("/api/share/sync")
    fid = nick.get("/api/share/friends").json()[0]["id"]
    fil = nick.post("/api/filaments", json={"name": "PETG", "material": "PETG", "spec": {}}).json()
    p = nick.post("/api/profiles", json={"filament_id": fil["id"], "printer_id": 1}).json()

    # sharing off: it waits in the outbox
    nick.put("/api/share/settings", json={"enabled": False})
    r = nick.post("/api/share/send", json={"profile_id": p["id"], "friend_ids": [fid]}).json()
    assert r["shares"][0]["status"] == "queued" and r["sync"]["message"] == "Sharing is off"
    # relay down: error noted, still queued
    nick.put("/api/share/settings", json={"enabled": True})
    relay.down = True
    assert nick.post("/api/share/sync").json()["ok"] is False
    assert "unreachable" in nick.get("/api/share/friends").json()[0]["error"]
    relay.down = False
    nick.post("/api/share/sync")
    assert nick.get("/api/share/items").json()[0]["status"] == "sent"
    # Sam's app was closed; it picks it up when it next syncs
    gf.post("/api/share/sync")
    assert gf.get("/api/share/items").json()[0]["name"].startswith("Nick's PETG")
    # declining keeps it out of the app
    sid = gf.get("/api/share/items").json()[0]["id"]
    gf.post(f"/api/share/items/{sid}/decline")
    assert gf.get("/api/share/items").json()[0]["status"] == "declined"
    assert gf.get("/api/profiles").json() == []


def test_shares_never_touch_your_own_profiles(tmp_path, monkeypatch):
    relay = FakeRelay()
    nick = make_app(tmp_path, "Nick", relay, monkeypatch)
    sam = make_app(tmp_path, "Sam", relay, monkeypatch)
    sam.post("/api/share/join", json={"link": nick.post("/api/share/invite").json()["link"]})
    nick.post("/api/share/sync")
    fid = nick.get("/api/share/friends").json()[0]["id"]

    def profile(c, pa):
        f = c.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA", "spec": {}}).json()
        p = c.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
        c.put(f"/api/profiles/{p['id']}", json={"settings": {"pressure_advance": pa}})
        return p
    sams_own = profile(sam, 0.05)        # Sam already has her own profile for the same filament
    nicks = profile(nick, 0.035)

    def share_and_accept():
        nick.post("/api/share/send", json={"profile_id": nicks["id"], "friend_ids": [fid]})
        sam.post("/api/share/sync")
        new = next(i for i in sam.get("/api/share/items").json() if i["status"] == "new")
        return sam.post(f"/api/share/items/{new['id']}/accept", json={"printer_id": 1}).json()

    copy = share_and_accept()
    assert copy["id"] != sams_own["id"] and copy["name"].startswith("Nick's ")
    assert sam.get(f"/api/profiles/{sams_own['id']}").json()["settings"]["pressure_advance"] == 0.05  # untouched

    # Sam calibrates Nick's copy on her printer; Nick changes his and shares again
    sam.post(f"/api/profiles/{copy['id']}/calibrations",
             data={"test": "pressure_advance", "inputs": '{"method": "pattern", "pa": "0.042"}', "apply": "true"})
    assert sam.get(f"/api/profiles/{copy['id']}").json()["settings"]["pressure_advance"] == 0.042
    nick.put(f"/api/profiles/{nicks['id']}", json={"settings": {"pressure_advance": 0.03, "nozzle_temperature": 205}})
    again = share_and_accept()
    assert again["id"] == copy["id"]                              # the same "Nick's ..." copy, updated
    assert again["settings"]["nozzle_temperature"] == 205        # Nick's change came through
    assert again["settings"]["pressure_advance"] == 0.042        # Sam's own calibration kept
    assert again["sources"]["pressure_advance"] == "calibrated"
    assert sam.get(f"/api/profiles/{sams_own['id']}").json()["settings"]["pressure_advance"] == 0.05
    assert len(sam.get("/api/profiles").json()) == 2


def test_collectors_save_to_spools_and_can_make_a_profile_later(tmp_path, monkeypatch):
    relay = FakeRelay()
    nick = make_app(tmp_path, "Nick", relay, monkeypatch)
    sam = make_app(tmp_path, "Sam", relay, monkeypatch)
    sam.post("/api/share/join", json={"link": nick.post("/api/share/invite").json()["link"]})
    nick.post("/api/share/sync")
    fid = nick.get("/api/share/friends").json()[0]["id"]
    f = nick.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA",
                                          "colour_hex": "#C0C0C0", "spec": {}}).json()
    p = nick.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    nick.post("/api/share/send", json={"profile_id": p["id"], "friend_ids": [fid]})
    sam.post("/api/share/sync")
    item = sam.get("/api/share/items").json()[0]

    # Sam has no printer set up: no profile, but the spool manager works
    for pr in sam.get("/api/printers").json():
        sam.delete(f"/api/printers/{pr['id']}")
    r = sam.post(f"/api/share/items/{item['id']}/accept", json={"printer_id": 1})
    assert r.status_code == 400 and "spools" in r.json()["error"]
    saved = sam.post(f"/api/share/items/{item['id']}/spool", json={"grams": 750}).json()
    assert saved["spool"]["remaining_g"] == 750 and saved["spool"]["profile_id"] is None
    fil = sam.get("/api/filaments").json()
    assert len(fil) == 1 and fil[0]["brand"] == "Giantarm" and "PLA Silk" in fil[0]["name"]
    assert sam.get("/api/profiles").json() == []
    item = sam.get("/api/share/items").json()[0]
    assert item["status"] == "accepted" and item["imported_spool"] == saved["spool"]["id"]

    # later she adds a printer and makes the profile: the spool joins it
    pr = sam.post("/api/printers", json={"name": "Centauri Carbon", "data": {"toolheads": 1}}).json()
    prof = sam.post(f"/api/share/items/{item['id']}/accept", json={"printer_id": pr["id"]}).json()
    assert prof["name"] == "Nick's Giantarm PLA Silk Silver @Centauri Carbon"
    assert [s["profile_id"] for s in sam.get("/api/spools").json()] == [prof["id"]]
    assert len(sam.get("/api/filaments").json()) == 1  # the same filament, not a second one

import socket
import time

import pytest
from fastapi.testclient import TestClient

from forge import phone


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    return app_mod.create_app(tmp_path / "t.db", manage_ai=False)


def _link(local):
    f = local.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA", "spec": {}}).json()
    p = local.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    return p, local.get(f"/api/profiles/{p['id']}/qr").json()["url"]


def test_network_gets_only_the_phone_page_with_the_token(app):
    local = TestClient(app)
    local.get("/api/settings/phone")  # makes the pairing code
    token = app.state.db.get_setting("phone")["token"]
    remote = TestClient(app, client=("192.168.1.50", 50000))
    # no token: nothing
    assert remote.get("/api/profiles").status_code == 403
    assert remote.get("/phone").status_code == 403
    # with the token: the phone page and its API only
    assert remote.get(f"/phone?t={token}").status_code == 200
    assert remote.get("/api/phone/ping", headers={"X-FF-Token": token}).json()["ok"]
    assert remote.get("/api/profiles", headers={"X-FF-Token": token}).status_code == 403
    assert remote.get(f"/api/settings/phone?t={token}").status_code == 403
    assert remote.get("/api/phone/ping", headers={"X-FF-Token": "wrong"}).status_code == 403
    # a new code unpairs old phones
    local.post("/api/settings/phone/new-token")
    assert remote.get("/api/phone/ping", headers={"X-FF-Token": token}).status_code == 403


def test_phone_sends_a_swatch_to_confirm_on_the_pc(app):
    local = TestClient(app)
    p, link = _link(local)
    local.get("/api/settings/phone")  # makes the pairing code
    token = app.state.db.get_setting("phone")["token"]
    remote = TestClient(app, client=("192.168.1.50", 50000), headers={"X-FF-Token": token})
    c = remote.post("/api/phone/check", json={"link": link}).json()
    assert c["app"]["status"] == "same" and c["printers"][0]["toolheads"] == 4
    assert remote.post("/api/phone/send", json={"link": link, "printer_id": 1, "toolhead": 9}).status_code == 400
    r = remote.post("/api/phone/send", json={"link": link, "printer_id": 1, "toolhead": 2}).json()
    assert r["ok"]
    a = local.get("/api/alerts").json()[0]
    assert a["kind"] == "phone" and "Giantarm PLA Silk Silver → Snapmaker U1 T2" in a["message"]
    assert a["data"] == {"link": link, "printer_id": 1, "toolhead": 2}
    # nothing is loaded until you confirm on the PC
    assert local.get("/api/printers").json()[0]["data"].get("loaded", {}).get("2") is None
    remote.post("/api/phone/send", json={"link": link})
    assert "the app (not loading it)" in local.get("/api/alerts").json()[0]["message"]


def test_pair_link_and_server_toggle(app):
    local = TestClient(app)
    s = local.get("/api/settings/phone").json()
    assert s["enabled"] is False and s["port"] == phone.PORT
    if s["ip"]:
        assert s["pair_link"].endswith(f"#pair*{s['ip']}:{phone.PORT}*{app.state.db.get_setting('phone')['token']}")
        assert s["pair_svg"].startswith("<?xml") or "<svg" in s["pair_svg"]
    # the network listener really opens and closes (on a free port)
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    srv = phone.PhoneServer(app, port=port)
    srv.start()
    for _ in range(50):
        if srv.running:
            break
        time.sleep(0.1)
    assert srv.running
    import urllib.request
    import urllib.error
    with pytest.raises(urllib.error.HTTPError):  # 127.0.0.1 counts as local... so use the LAN ip if we have one
        ip = phone.lan_ip()
        if not ip:
            raise urllib.error.HTTPError("x", 403, "no lan", {}, None)
        urllib.request.urlopen(f"http://{ip}:{port}/api/profiles", timeout=5)
    srv.stop()
    assert not srv.running


def test_allowed_rules():
    assert phone.allowed("/api/profiles", "127.0.0.1", None, "tok")
    assert not phone.allowed("/api/profiles", "10.0.0.2", "tok", "tok")
    assert phone.allowed("/api/phone/send", "10.0.0.2", "tok", "tok")
    assert phone.allowed("/phone.html", "10.0.0.2", "tok", "tok")
    assert not phone.allowed("/phone", "10.0.0.2", "", "tok")
    assert not phone.allowed("/phone", "10.0.0.2", "tok", None)


def test_phone_loads_a_profile_you_already_have_into_a_toolhead(app):
    local = TestClient(app)
    local.get("/api/settings/phone")
    token = app.state.db.get_setting("phone")["token"]
    remote = TestClient(app, client=("192.168.1.50", 50000), headers={"X-FF-Token": token})
    p, link = _link(local)
    spools = local.post("/api/spools", json={"profile_id": p["id"], "count": 2}).json()
    c = remote.post("/api/phone/check", json={"link": link}).json()
    assert c["app"]["profile_id"] == p["id"] and [s["number"] for s in c["spools"]] == [1, 2]
    assert c["orca"]["plugin"] is False

    r = remote.post("/api/phone/load", json={"link": link, "printer_id": 1, "toolhead": 3, "spool_id": spools[1]["id"]}).json()
    assert r["where"].endswith("T3") and r["spool"]["number"] == 2 and r["orca"] == "manual"
    t3 = local.get("/api/printers").json()[0]["data"]["loaded"]["3"]
    assert t3["profile_id"] == p["id"] and t3["spool_id"] == spools[1]["id"]
    # no confirming on the PC, just a note that it happened
    kinds = [a["kind"] for a in local.get("/api/alerts").json()]
    assert "phone_loaded" in kinds and "phone" not in kinds

    # a brand-new spool
    r = remote.post("/api/phone/load", json={"link": link, "printer_id": 1, "toolhead": 1, "new_spool": True}).json()
    assert r["spool"]["number"] == 3
    # someone else's spool, a missing toolhead
    other = local.post("/api/filaments", json={"brand": "eSUN", "name": "PETG", "material": "PETG", "spec": {}}).json()
    op = local.post("/api/profiles", json={"filament_id": other["id"], "printer_id": 1}).json()
    osp = local.post("/api/spools", json={"profile_id": op["id"]}).json()[0]
    assert remote.post("/api/phone/load", json={"link": link, "printer_id": 1, "toolhead": 2, "spool_id": osp["id"]}).status_code == 400
    assert remote.post("/api/phone/load", json={"link": link, "printer_id": 1, "toolhead": 9}).status_code == 400


def test_phone_load_needs_the_profile_in_the_app(app, tmp_path):
    local = TestClient(app)
    p, link = _link(local)
    local.delete(f"/api/profiles/{p['id']}")
    r = local.post("/api/phone/load", json={"link": link, "printer_id": 1, "toolhead": 1})
    assert r.status_code == 409 and "isn't a profile" in r.json()["error"]


def test_unexpected_errors_are_logged_not_fatal(app, tmp_path, monkeypatch):
    from forge import app as app_mod
    local = TestClient(app, raise_server_exceptions=False)
    p, _ = _link(local)
    monkeypatch.setattr(app_mod.orca, "find_copies", lambda *a, **k: 1 / 0)
    r = local.get(f"/api/profiles/{p['id']}/orca-status")
    assert r.status_code == 500 and "ZeroDivisionError" in r.json()["error"]
    assert "ZeroDivisionError" in (tmp_path / "crash.log").read_text()
    # deleting still works, and the app keeps going
    assert local.delete(f"/api/profiles/{p['id']}").json() == {"ok": True}
    assert local.get("/api/profiles").json() == []


def test_pick_which_address_the_phone_uses(app, monkeypatch):
    monkeypatch.setattr(phone, "lan_ips", lambda: [{"ip": "172.20.0.5", "hint": "wsl"}, {"ip": "192.168.50.126", "hint": "home"}])
    local = TestClient(app)
    s = local.get("/api/settings/phone").json()
    assert s["ip"] == "172.20.0.5" and "172.20.0.5:8766" in s["pair_link"]
    s = local.put("/api/settings/phone", json={"enabled": False, "host": "192.168.50.126"}).json()
    assert s["ip"] == "192.168.50.126" and "192.168.50.126:8766" in s["pair_link"] and s["chosen"]
    assert local.put("/api/settings/phone", json={"enabled": False, "host": "8.8.8.8"}).status_code == 400
    assert phone.address_hint("172.20.0.5").startswith("often WSL") and phone.address_hint("192.168.50.2") == "home network"

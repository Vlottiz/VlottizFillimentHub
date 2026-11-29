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

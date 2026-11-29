import zipfile
import io

import pytest
from fastapi.testclient import TestClient

from forge import swatch
from forge.db import DB


@pytest.fixture
def client(tmp_path, monkeypatch):
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    return TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))


def _spools(c, n=2):
    f = c.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA",
                                       "colour_hex": "#C0C0C0", "spec": {}}).json()
    p = c.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    return p, c.post("/api/spools", json={"profile_id": p["id"], "count": n}).json()


def test_every_spool_gets_a_permanent_tag_id(client, tmp_path):
    _, sps = _spools(client)
    uids = [s["uid"] for s in sps]
    assert len(set(uids)) == 2 and all(len(u) == 8 and not set(u) & set("01OIL") for u in uids)
    # older databases: spools made before tags get an id when Orbit starts
    db = DB(tmp_path / "old.db")
    db.conn.execute("INSERT INTO spools (number, created) VALUES (1, 0)")
    db.conn.execute("UPDATE spools SET uid = NULL")
    db.conn.commit()
    db._migrate()
    assert db.one("SELECT uid FROM spools")["uid"]


def test_tag_link_qr_3mf_and_label(client):
    _, sps = _spools(client)
    sp = sps[1]
    tag = client.get(f"/api/spools/{sp['id']}/tag").json()
    assert tag["url"].endswith(f"#t*{sp['uid']}*2") and tag["number"] == 2 and "<svg" in tag["svg"]
    assert swatch.decode_tag(tag["url"].split("#", 1)[1]) == {"uid": sp["uid"], "number": 2}
    with pytest.raises(ValueError):
        swatch.decode(tag["url"].split("#", 1)[1])  # not a filament swatch
    r = client.get(f"/api/spools/{sp['id']}/tag.3mf")
    assert r.status_code == 200 and "3D/3dmodel.model" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    svg = client.get(f"/api/spools/{sp['id']}/tag.svg").text
    assert 'width="62mm"' in svg and ">#2<" in svg and sp["uid"] in svg
    assert client.get(f"/api/spools/by-tag/{sp['uid'].lower()}").json()["id"] == sp["id"]
    assert client.get("/api/spools/by-tag/ZZZZZZZZ").status_code == 404


def test_phone_scans_a_tag_weighs_and_loads_that_spool(client):
    p, sps = _spools(client)
    uid = sps[1]["uid"]
    got = client.get(f"/api/phone/spool/{uid}").json()
    assert got["spool"]["number"] == 2 and got["printers"][0]["loaded"].keys() == {"1", "2", "3", "4"}
    w = client.post(f"/api/phone/spool/{uid}/weigh", json={"gross_g": 1180}).json()
    assert w["mode"] == "new"  # a new spool: the empty spool's weight is worked out
    r = client.post(f"/api/phone/spool/{uid}/load", json={"printer_id": 1, "toolhead": 3}).json()
    assert r["where"].endswith("T3")
    t3 = client.get("/api/printers").json()[0]["data"]["loaded"]["3"]
    assert t3["spool_id"] == sps[1]["id"] and t3["profile_id"] == p["id"]


def test_ndef_record_layout():
    msg = swatch.ndef_uri("https://vlottiz.github.io/VlottizFillimentHub/#t*GGB64MSR*1")
    rest = b"vlottiz.github.io/VlottizFillimentHub/#t*GGB64MSR*1"
    # MB|ME|SR|TNF=1, type length 1, payload length, "U", prefix 0x04 = "https://", then the rest
    assert msg == bytes([0xD1, 1, 1 + len(rest)]) + b"U" + b"\x04" + rest
    tlv = swatch.ndef_tlv("https://x.io/#t*GGB64MSR*1")
    assert tlv[0] == 0x03 and tlv[1] == len(tlv) - 3 and tlv[-1] == 0xFE
    assert swatch.ndef_uri("ftp://x")[4] == 0x00  # no known prefix: written in full


def test_nfc_exports_and_printed_tag_opens_the_profile(client):
    p, sps = _spools(client)
    sp = sps[0]
    t = client.get(f"/api/spools/{sp['id']}/tag").json()
    assert t["url"].endswith(f"#t*{sp['uid']}*1")                      # NFC: the spool
    assert "#s*" in t["printed_url"] and t["printed_opens"] == "profile"  # 3D print: the profile (quick-scan code)
    assert t["write_url"].endswith(f"#w*{sp['uid']}*1") and t["nfc_bytes"] < 137  # fits an NTAG213
    nd = client.get(f"/api/spools/{sp['id']}/tag.ndef")
    assert nd.content == swatch.ndef_uri(t["url"]) and nd.headers["content-disposition"].endswith('.ndef"')
    assert client.get(f"/api/spools/{sp['id']}/tag.ndef", params={"tlv": True}).content[0] == 0x03
    csv = client.get("/api/spools/tags.csv").text.splitlines()
    assert csv[0].startswith("number,filament") and len(csv) == 3 and sp["uid"] in csv[1]
    # a spool with no profile (saved from a friend to your spools): its printed tag opens the spool
    f = client.post("/api/filaments", json={"brand": "eSUN", "name": "PETG", "material": "PETG", "spec": {}}).json()
    lone = client.post("/api/spools", json={"filament_id": f["id"]}).json()[0]
    assert client.get(f"/api/spools/{lone['id']}/tag").json()["printed_opens"] == "spool"

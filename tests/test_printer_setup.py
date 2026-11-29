import json

import pytest
from fastapi.testclient import TestClient

from forge import lookup, printer_setup


def _machine(root, vendor, name, data):
    d = root / vendor / "machine"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name.replace(' ', '_')}.json").write_text(json.dumps({"name": name, **data}))


@pytest.fixture
def orca_res(tmp_path, monkeypatch):
    res = tmp_path / "res"
    _machine(res, "Elegoo", "fdm_elegoo_common", {"instantiation": "false", "printer_structure": "corexy",
                                                   "machine_max_acceleration_extruding": ["20000"]})
    _machine(res, "Elegoo", "Elegoo Centauri Carbon 0.4 nozzle", {
        "inherits": "fdm_elegoo_common", "printer_model": "Elegoo Centauri Carbon", "nozzle_diameter": ["0.4"],
        "printable_area": ["0x0", "256x0", "256x256", "0x256"], "printable_height": "256",
        "machine_max_speed_x": ["500"], "machine_max_speed_y": ["500"]})
    _machine(res, "Elegoo", "Elegoo Centauri Carbon 0.6 nozzle", {"inherits": "fdm_elegoo_common", "nozzle_diameter": ["0.6"]})
    _machine(res, "Bambu", "Bambu Lab X1 Carbon 0.4 nozzle", {"nozzle_diameter": ["0.4"]})
    monkeypatch.setenv("ORCA_RESOURCES_DIR", str(res))
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    printer_setup._cache.clear()
    return res


def test_find_a_printer_in_orcas_list(orca_res):
    names = [r["name"] for r in printer_setup.search("centauri")]
    assert names == ["Elegoo Centauri Carbon 0.4 nozzle", "Elegoo Centauri Carbon 0.6 nozzle"]  # 0.4 first, no templates
    assert [r["name"] for r in printer_setup.search("carbon x1")] == ["Bambu Lab X1 Carbon 0.4 nozzle"]
    assert printer_setup.search("") == []
    f = printer_setup.details("Elegoo Centauri Carbon 0.4 nozzle")
    assert f["bed_x"] == 256 and f["bed_z"] == 256 and f["max_velocity"] == 500 and f["toolheads"] == 1
    assert f["max_accel"] == 20000 and f["kinematics"] == "corexy"  # from what it inherits


PAGE_A = "Elegoo Centauri Carbon. Build volume 256 x 256 x 256 mm. Max speed 500 mm/s, acceleration 20000 mm/s². Hotend up to 320 °C, bed 110 °C. CoreXY."
PAGE_B = "Centauri Carbon review: 256x256x256 build volume, 500mm/s top speed, heated bed to 110C."


def test_ai_lookup_keeps_only_numbers_on_the_page():
    pages = {"https://a.example/specs": PAGE_A, "https://b.example/review": PAGE_B}
    answers = {
        PAGE_A: {"bed_x": 256, "bed_y": 256, "bed_z": 256, "max_velocity": 500, "max_accel": 20000,
                 "nozzle_max_temp": 320, "bed_max_temp": 110, "kinematics": "CoreXY", "toolheads": None},
        PAGE_B: {"bed_x": 256, "bed_y": 256, "bed_z": 256, "max_velocity": 500, "bed_max_temp": 110,
                 "nozzle_max_temp": 350},  # 350 isn't on page B: the AI made it up, so it's dropped
    }

    def chat(messages, schema=None):
        text = messages[1]["content"]
        return json.dumps(next(v for k, v in answers.items() if k in text))

    search = lambda q, n: [{"url": u, "title": u} for u in pages]  # noqa: E731
    fetch = lambda url: ("html", pages[url])  # noqa: E731
    r = printer_setup.ai_lookup(chat, "Elegoo Centauri Carbon", search, fetch)
    s = r["specs"]
    assert s["bed_x"]["value"] == 256 and s["bed_x"]["agree"] == 2 and s["max_accel"]["of"] == 1
    assert s["nozzle_max_temp"] == {"value": 320, "label": "Hotend max temperature (°C)", "agree": 1, "of": 1, "sources": [0]}
    assert s["kinematics"]["value"] == "corexy" and "toolheads" not in s
    assert [p["url"] for p in r["pages"]] == list(pages)


@pytest.fixture
def client(tmp_path, monkeypatch, orca_res):
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    return TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))


def test_setup_endpoints(client):
    st = client.get("/api/settings/printer-setup").json()
    assert st["done"] is False and st["example_id"] == 1  # the example Snapmaker U1 can be removed
    r = client.get("/api/printer-catalog", params={"q": "centauri 0.4"}).json()
    assert r["results"][0]["name"] == "Elegoo Centauri Carbon 0.4 nozzle" and r["orca_found"]
    d = client.get("/api/printer-catalog/details", params={"name": r["results"][0]["name"]}).json()
    assert d["name"] == "Elegoo Centauri Carbon" and d["fields"]["bed_x"] == 256
    assert d["fields"]["orca_printer"] == "Elegoo Centauri Carbon 0.4 nozzle"  # the exact Orca name is kept for exports
    assert client.post("/api/printers/ai-lookup", json={"model": "Elegoo Centauri Carbon"}).status_code == 409  # AI off
    assert client.put("/api/settings/printer-setup", json={"done": True}).json()["done"] is True

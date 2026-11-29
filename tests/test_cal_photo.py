import json

import pytest

from forge import cal_photo


def fake(answer):
    calls = []

    def chat(messages, schema):
        calls.append(messages)
        return json.dumps(answer)
    chat.calls = calls
    return chat


def test_reads_the_best_label():
    chat = fake({"labels_seen": [230, 225, 220, 215, 210], "best": 215, "reason": "Cleanest overhang", "certainty": "medium"})
    r = cal_photo.read(chat, "temperature", [b"jpg"])
    assert r == {"input": "best_temp", "value": 215, "reason": "Cleanest overhang", "certainty": "medium",
                 "labels_seen": [230, 225, 220, 215, 210], "problem": None}
    msg = chat.calls[0][1]
    assert msg["images"] and "Temperature tower" in msg["content"] and "overhang" in msg["content"]


@pytest.mark.parametrize("test,answer,why", [
    ("temperature", {"labels_seen": [230, 225], "best": 217, "reason": "", "certainty": "high"}, "isn't a label"),
    ("flow_pass1", {"labels_seen": [-5, 0, 5], "best": -10, "reason": "", "certainty": "high"}, "isn't one of the labels"),
    ("flow_pass2", {"labels_seen": [], "best": None, "reason": "blurry", "certainty": "low"}, "couldn't pick"),
    ("flow_yolo", {"labels_seen": [0.1], "best": 0.1, "reason": "", "certainty": "high"}, "isn't a label"),
])
def test_guesses_that_arent_on_the_print_are_dropped(test, answer, why):
    r = cal_photo.read(fake(answer), test, [b"jpg"])
    assert r["value"] is None and why in r["problem"] and r["certainty"] == "low"


def test_pa_pattern_and_limits():
    r = cal_photo.read(fake({"labels_seen": [0.02, 0.04], "best": 0.032, "reason": "sharpest tip", "certainty": "low"}),
                       "pressure_advance", [b"x"])
    assert r["value"] == 0.032 and r["input"] == "pa"  # between two labels is fine for the PA pattern
    with pytest.raises(ValueError):
        cal_photo.read(fake({}), "retraction", [b"x"])   # height-based: calipers, not photos
    with pytest.raises(ValueError):
        cal_photo.read(fake({}), "temperature", [])


def test_endpoint_needs_ai_and_a_readable_test(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from forge import app as app_mod
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    f = c.post("/api/filaments", json={"name": "T", "material": "PLA", "spec": {}}).json()
    p = c.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    files = [("photos", ("a.jpg", b"\xff\xd8\xff", "image/jpeg"))]
    assert c.post(f"/api/profiles/{p['id']}/calibrations/read-photo", data={"test": "max_flow"}, files=files).status_code == 400
    assert c.post(f"/api/profiles/{p['id']}/calibrations/read-photo", data={"test": "temperature"}, files=files).status_code == 409
    assert "temperature" in c.get("/api/meta").json()["photo_tests"]

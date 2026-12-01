"""Linked profiles: filaments that print alike share calibration results."""
import json

import pytest

from tests.test_forge import client  # noqa: F401 - pytest fixture


def _wood(client, name, pr_id=1):
    f = client.post("/api/filaments", json={"brand": "Elegoo", "name": name, "material": "PLA", "spec": {}}).json()
    return client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": pr_id}).json()


def test_calibrating_one_wood_updates_the_linked_woods(client):
    rose, oak, walnut, other = (_wood(client, n) for n in ("Rosewood", "Oak", "Walnut", "Silk Gold"))
    r = client.put(f"/api/profiles/{rose['id']}/links", json={"members": [oak["id"], walnut["id"]]}).json()
    assert {x["id"] for x in r["linked"]} == {oak["id"], walnut["id"]}
    assert {x["id"] for x in client.get(f"/api/profiles/{oak['id']}").json()["linked"]} == {rose["id"], walnut["id"]}

    # calibrate the walnut: rosewood and oak get the same flow; the unlinked silk doesn't
    client.post(f"/api/profiles/{walnut['id']}/calibrations", data={"test": "flow_pass1", "inputs": json.dumps({"modifier": -5})})
    for p in (rose, oak, walnut):
        got = client.get(f"/api/profiles/{p['id']}").json()
        assert got["settings"]["filament_flow_ratio"] == pytest.approx(0.931) and got["sources"]["filament_flow_ratio"] == "calibrated"
    oak_now = client.get(f"/api/profiles/{oak['id']}").json()
    assert "linked" in oak_now["versions"][0]["reason"] and oak_now["calibrations"][0]["notes"].startswith("From the linked profile")
    assert client.get(f"/api/profiles/{other['id']}").json()["sources"].get("filament_flow_ratio") != "calibrated"

    # pressure advance next, from the oak: everyone gets it
    client.post(f"/api/profiles/{oak['id']}/calibrations", data={"test": "pressure_advance", "inputs": json.dumps({"pa": 0.031})})
    assert client.get(f"/api/profiles/{rose['id']}").json()["settings"]["pressure_advance"] == pytest.approx(0.031)

    # unlink the walnut: it no longer follows; the other two still do
    client.put(f"/api/profiles/{walnut['id']}/links", json={"members": []})
    assert client.get(f"/api/profiles/{walnut['id']}").json()["linked"] == []
    assert [x["id"] for x in client.get(f"/api/profiles/{rose['id']}").json()["linked"]] == [oak["id"]]


def test_link_and_copy_existing_calibrations_now(client):
    rose, oak = _wood(client, "Rosewood"), _wood(client, "Oak")
    client.post(f"/api/profiles/{rose['id']}/calibrations", data={"test": "flow_pass1", "inputs": json.dumps({"modifier": -5})})
    r = client.put(f"/api/profiles/{rose['id']}/links", json={"members": [oak["id"]], "copy_now": True}).json()
    assert "filament_flow_ratio" in r["copied"][str(oak["id"])]
    assert client.get(f"/api/profiles/{oak['id']}").json()["settings"]["filament_flow_ratio"] == pytest.approx(0.931)
    # deleting a profile drops it from the group
    client.delete(f"/api/profiles/{oak['id']}")
    assert client.get(f"/api/profiles/{rose['id']}").json()["linked"] == []
    assert client.put(f"/api/profiles/{rose['id']}/links", json={"members": [9999]}).status_code == 404

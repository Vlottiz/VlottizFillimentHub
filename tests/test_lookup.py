import json

import pytest
from fastapi.testclient import TestClient

from forge import lookup


def _vendor(root, vendor, presets):
    d = root / vendor / "filament"
    d.mkdir(parents=True, exist_ok=True)
    for name, data in presets.items():
        (d / f"{name.replace('@', 'at').replace(' ', '_')}.json").write_text(json.dumps({"name": name, **data}))


@pytest.fixture
def profiles_dir(tmp_path, monkeypatch):
    res = tmp_path / "res"
    _vendor(res, "OrcaFilamentLibrary", {
        "fdm_filament_pla": {"instantiation": "false", "filament_type": ["PLA"], "nozzle_temperature": ["220"],
                             "filament_flow_ratio": ["0.98"], "pressure_advance": ["0.02"]},
        "Generic PLA @System": {"inherits": "fdm_filament_pla", "filament_type": ["PLA"]},
        "Giantarm PLA Silk @base": {"inherits": "fdm_filament_pla", "filament_vendor": ["Giantarm"],
                                    "nozzle_temperature": ["215"], "filament_max_volumetric_speed": ["12"]},
        "eSUN PLA+ @base": {"inherits": "fdm_filament_pla", "filament_vendor": ["eSUN"], "nozzle_temperature": ["210"]},
    })
    _vendor(res, "Snapmaker", {
        "Giantarm PLA Silk @Snapmaker U1": {"inherits": "Giantarm PLA Silk @base", "filament_type": ["PLA"],
                                             "compatible_printers": ["Snapmaker U1 (0.4 nozzle)"],
                                             "nozzle_temperature": ["210"], "pressure_advance": ["0.035"]},
        "Giantarm PETG @Snapmaker U1": {"filament_type": ["PETG"], "filament_vendor": ["Giantarm"],
                                         "nozzle_temperature": ["240"]},
    })
    monkeypatch.setenv("ORCA_RESOURCES_DIR", str(res))
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    lookup._index_cache.clear()
    return res


def test_matches_orca_profiles_by_brand_material_and_printer(profiles_dir):
    found = lookup.match_profiles("Giantarm", "PLA Silk Silver", "PLA Silk", "Snapmaker U1 (0.4 nozzle)")
    names = [f["title"] for f in found]
    # the @base copy is the same profile, so it counts once; a non-silk generic doesn't fit silk
    assert names == ["Orca profile: Giantarm PLA Silk @Snapmaker U1"]
    top = found[0]
    assert top["fits"] == "your printer" and top["match"] == "product"
    assert top["values"]["pressure_advance"] == 0.035
    assert top["values"]["filament_max_volumetric_speed"] == 12           # set by the brand's @base
    assert "nozzle_temperature" in top["values"]
    # PLA: the generic shows up (once), the brand's silk and PETG profiles don't
    plain = lookup.match_profiles("eSUN", "PLA+", "PLA", None)
    assert [f["title"] for f in plain] == ["Orca profile: eSUN PLA+ @base", "Orca profile: Generic PLA @System"]
    assert plain[0]["weight"] > plain[1]["weight"]
    assert "pressure_advance" not in plain[0]["values"]  # only Orca's template default: not eSUN's choice


def test_combine_weights_agreement_and_caps():
    srcs = [
        {"values": {"nozzle_temperature": 210, "pressure_advance": 0.035}, "weight": 1.0},
        {"values": {"nozzle_temperature": 212}, "weight": 0.8},
        {"values": {"nozzle_temperature": 230}, "weight": 0.4},  # the odd one out
        {"values": {"nozzle_temperature": 208}, "weight": 0.6},
    ]
    c = lookup.combine(srcs)
    t = c["nozzle_temperature"]
    assert t["value"] == 210 and t["agree"] == 3 and t["of"] == 4
    assert 60 <= t["confidence"] <= lookup.MAX_CONFIDENCE
    # one source alone is much less sure
    assert c["pressure_advance"]["confidence"] < t["confidence"]
    assert lookup.combine([{"values": {"nozzle_temperature": 200}, "weight": 9}])["nozzle_temperature"]["confidence"] \
        <= lookup.MAX_CONFIDENCE


def test_search_and_page_reading():
    html = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fgiantarm.com%2Fpla-silk'
            '&amp;rut=x">Giantarm <b>Silk</b> PLA</a>'
            '<a class="result__a" href="https://www.reddit.com/r/snapmaker/abc">My U1 silk settings</a>')
    res = lookup.parse_ddg(html)
    assert res == [{"url": "https://giantarm.com/pla-silk", "title": "Giantarm Silk PLA"},
                   {"url": "https://www.reddit.com/r/snapmaker/abc", "title": "My U1 silk settings"}]
    assert lookup.site_kind(res[0]["url"], "Giantarm") == "maker"
    assert lookup.site_kind(res[1]["url"], "Giantarm") == "forum"
    assert lookup.site_kind("https://www.printables.com/model/1", "Giantarm") == "community"

    page = "On my Snapmaker U1 I print Giantarm silk at 205C, flow 96%, PA 0.04, retraction 0.8 mm."
    answer = {"nozzle_temperature": 205, "filament_flow_ratio": 96, "pressure_advance": 0.04,
              "filament_retraction_length": 0.8, "fan_max_speed": 80,  # 80 isn't on the page: dropped
              "printer": "Snapmaker U1"}
    for k in lookup.SETTINGS:
        answer.setdefault(k, None)
    got = lookup.read_page(lambda msgs, schema: json.dumps(answer), res[1]["url"], res[1]["title"], "Giantarm",
                           "Snapmaker U1 (0.4 nozzle)", lambda url: ("html", page))
    assert got["values"] == {"nozzle_temperature": 205, "filament_flow_ratio": 0.96, "pressure_advance": 0.04,
                             "filament_retraction_length": 0.8}
    assert got["fits"] == "your printer" and got["weight"] == pytest.approx(0.5 * lookup.PRINTER_MATCH)


@pytest.fixture
def client(profiles_dir, tmp_path, monkeypatch):
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    return TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))


def test_lookup_endpoint_and_apply(client):
    f = client.post("/api/filaments", json={"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA Silk",
                                            "spec": {}}).json()
    p = client.post("/api/profiles", json={"filament_id": f["id"], "printer_id": 1}).json()
    r = client.post(f"/api/profiles/{p['id']}/lookup", json={"web": True}).json()
    assert r["filament"] == {"brand": "Giantarm", "name": "PLA Silk Silver", "material": "PLA Silk",
                             "printer": "Snapmaker U1 (0.4 nozzle)"}
    assert any("needs the AI" in n for n in r["notes"])  # AI off in tests: Orca's profiles only
    pa = r["settings"]["pressure_advance"]
    assert pa["value"] == 0.035 and pa["current"] is not None and 10 <= pa["confidence"] <= 90
    assert r["sources"][0]["title"] == "Orca profile: Giantarm PLA Silk @Snapmaker U1"

    done = client.post(f"/api/profiles/{p['id']}/lookup/apply",
                       json={"values": {"pressure_advance": 0.035, "nozzle_temperature": 210},
                             "confidence": {"pressure_advance": 55, "nozzle_temperature": 99}}).json()
    assert done["changed"] == ["pressure_advance", "nozzle_temperature"]
    assert done["sources"]["pressure_advance"] == "community:55"
    assert done["sources"]["nozzle_temperature"] == "community:90"  # capped
    assert done["confidence"]["settings"]["pressure_advance"]["confidence"] == 55
    assert done["settings"]["nozzle_temperature"] == 210
    # QR/notes tag codes the source as "o"
    from forge import orca
    assert "o" in orca.sources_code(done["settings"], done["sources"])
    # your own calibration is never overwritten; out of range is refused
    client.put(f"/api/profiles/{p['id']}", json={"settings": {"pressure_advance": 0.03}})
    prof = client.get(f"/api/profiles/{p['id']}").json()
    assert prof["sources"]["pressure_advance"] == "manual"
    assert client.post(f"/api/profiles/{p['id']}/lookup/apply",
                       json={"values": {"pressure_advance": 5}}).status_code == 400
    # a calibrated value is kept unless you choose to replace it
    client.post(f"/api/profiles/{p['id']}/calibrations",
                data={"test": "pressure_advance", "inputs": '{"method": "pattern", "pa": "0.042"}', "apply": "true"})
    kept = client.post(f"/api/profiles/{p['id']}/lookup/apply", json={"values": {"pressure_advance": 0.035}}).json()
    assert kept["changed"] == [] and kept["settings"]["pressure_advance"] == 0.042
    replaced = client.post(f"/api/profiles/{p['id']}/lookup/apply",
                           json={"values": {"pressure_advance": 0.035}, "replace_mine": ["pressure_advance"]}).json()
    assert replaced["changed"] == ["pressure_advance"] and replaced["settings"]["pressure_advance"] == 0.035
    # rebuild keeps looked-up values
    client.post(f"/api/profiles/{p['id']}/rebuild")
    assert client.get(f"/api/profiles/{p['id']}").json()["sources"]["nozzle_temperature"] == "community:90"
    # search engine setting
    assert client.get("/api/settings/lookup").json() == {"brave_key_set": False, "engine": "DuckDuckGo"}
    assert client.put("/api/settings/lookup", json={"brave_key": "abc"}).json()["engine"] == "Brave"

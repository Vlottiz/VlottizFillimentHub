import json

import pytest
from fastapi.testclient import TestClient

from forge import updates

EXE = b"MZ" + b"\0" * 200


def fake_github(version="1.0.42", size=None, data=EXE):
    def get(url, timeout=20, accept=None):
        if url == updates.LATEST:
            return json.dumps({"tag_name": f"v{version}", "name": f"Orbit {version}", "body": "- NASA backgrounds",
                               "html_url": "https://github.com/x/releases/v", "published_at": "2026-12-01T00:00:00Z",
                               "assets": [{"name": n, "browser_download_url": f"https://dl/{n}",
                                           "size": size if size is not None else len(data)}
                                          for n in ("Orbit.exe", "Orbit-x86_64.AppImage")]}).encode()
        return data
    return get


def test_versions():
    assert updates.newer("1.0.42", "1.0.9") and updates.newer("v1.1", "1.0.99") and not updates.newer("1.0.9", "1.0.9")
    assert not updates.newer(None, "1.0.0")


def test_check_download_swap_and_clean_up(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.os, "name", "nt")
    exe = tmp_path / "Orbit.exe"
    exe.write_bytes(b"MZ old")
    u = updates.Updater("1.0.9", exe=exe, get=fake_github(), linux=False)
    info = u.check()
    assert info["available"] and info["latest"] == "1.0.42" and info["can_install"] and "NASA" in info["notes"]
    new = u.download()
    assert new.name == "Orbit.new.exe" and new.read_bytes() == EXE
    assert u.swap(new) == exe and exe.read_bytes() == EXE
    assert (tmp_path / "Orbit.old.exe").read_bytes() == b"MZ old"   # moved aside while it runs
    updates.Updater.clean_up(exe)
    assert not (tmp_path / "Orbit.old.exe").exists() and exe.exists()


def test_bad_download_changes_nothing(tmp_path):
    exe = tmp_path / "Orbit.exe"
    exe.write_bytes(b"MZ old")
    u = updates.Updater("1.0.9", exe=exe, get=fake_github(data=b"<html>rate limited</html>"), linux=False)
    u.check()
    with pytest.raises(RuntimeError):
        u.download()
    assert exe.read_bytes() == b"MZ old" and not (tmp_path / "Orbit.new.exe").exists()


def test_offline_and_source_runs(tmp_path, monkeypatch):
    def offline(*a, **k):
        raise OSError("no internet")
    u = updates.Updater("1.0.0", exe=None, get=offline)
    info = u.check()
    assert info["available"] is False and "Couldn't check" in info["error"] and info["can_install"] is False
    import urllib.error
    def no_releases(*a, **k):
        raise urllib.error.HTTPError(updates.LATEST, 404, "Not Found", {}, None)
    assert "No releases published yet" in updates.Updater("1.0.0", get=no_releases).check()["error"]
    from forge import app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "PHOTO_DIR", tmp_path / "photos")
    c = TestClient(app_mod.create_app(tmp_path / "t.db", manage_ai=False))
    c.app.state.updater = updates.Updater("1.0.0", exe=None, get=fake_github())
    r = c.get("/api/updates").json()
    from forge.version import BUILD
    assert r["available"] and r["can_install"] is False and r["build"] == BUILD  # "source", or what the build stamped
    assert c.post("/api/updates/install").status_code == 409  # running from source: download it instead
    assert c.get("/api/meta").json()["version"]


@pytest.mark.skipif(updates.os.name == "nt", reason="needs Linux file permissions")
def test_linux_appimage_update(tmp_path, monkeypatch):
    app = tmp_path / "Orbit-x86_64.AppImage"
    app.write_bytes(b"\x7fELF old")
    elf = b"\x7fELF" + b"\0" * 300
    u = updates.Updater("1.0.9", exe=app, get=fake_github(data=elf), linux=True)
    info = u.check()
    assert info["can_install"] and u.state["latest"]["url"].endswith(".AppImage")
    new = u.download()
    assert new.name == "Orbit-x86_64.AppImage.new" and new.stat().st_mode & 0o111
    assert u.swap(new) == app and app.read_bytes() == elf and not new.exists()
    # an exe (or a web page) is refused on Linux
    u2 = updates.Updater("1.0.9", exe=app, get=fake_github(data=EXE), linux=True)
    u2.check()
    with pytest.raises(RuntimeError):
        u2.download()


def test_linux_source_checkout_cannot_self_update(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    u = updates.Updater("1.0.0", get=fake_github(), linux=True)
    assert u.check()["can_install"] is False


def test_restart_starts_a_separate_orbit(monkeypatch):
    """The new exe must unpack its own files, not reuse the old Orbit's temporary folder."""
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", r"C:\\Temp\\_MEI1234")
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", r"C:\\Orbit\\Orbit.exe")
    monkeypatch.setenv("_MEIPASS2", r"C:\\Temp\\_MEI1234")
    env = updates.fresh_env()
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert not any(k.startswith(("_PYI_", "_MEI")) for k in env) and "PATH" in env
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    updates.Updater("1.0.0", exe=None, linux=False).restart(updates.Path("Orbit.exe"))
    assert started[0][0][-1] == "--after-update" and started[0][1]["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"

from pathlib import Path

from forge import desktop


def test_window_uses_an_app_mode_browser_with_its_own_profile(tmp_path):
    fake = tmp_path / "msedge.exe"
    assert desktop.find_browser([tmp_path / "nope.exe", fake]) is None
    fake.write_text("")
    assert desktop.find_browser([tmp_path / "nope.exe", fake]) == fake
    cmd = desktop.window_command(fake, "http://127.0.0.1:8765", tmp_path / "window")
    assert cmd[0] == str(fake) and "--app=http://127.0.0.1:8765" in cmd
    assert f"--user-data-dir={tmp_path / 'window'}" in cmd  # separate from your normal browsing


def test_tray_icon_is_drawn():
    img = desktop.icon_image(64)
    assert img.size == (64, 64) and img.mode == "RGBA"
    assert img.getpixel((32, 32))[3] == 255 and img.getpixel((0, 0))[3] == 0  # planet in the middle, clear corners


def test_startup_command_starts_in_the_tray():
    assert desktop.startup_command().endswith("--background")
    assert not desktop.starts_with_windows() or desktop.os.name == "nt"


def test_linux_start_at_login_and_menu_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("APPIMAGE", "/home/me/Apps/Orbit x86_64.AppImage")
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    assert not desktop.starts_at_login()
    assert desktop.set_start_at_login(True)
    text = (tmp_path / ".config/autostart/orbit.desktop").read_text()
    assert 'Exec="/home/me/Apps/Orbit x86_64.AppImage" --background' in text
    assert not desktop.set_start_at_login(False)
    assert desktop.install_menu_entry()
    assert (tmp_path / ".local/share/icons/hicolor/256x256/apps/orbit.png").is_file()
    assert not desktop.install_menu_entry()  # already there: nothing to change


def test_clean_env_restores_system_libraries(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI/lib")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    assert desktop.clean_env()["LD_LIBRARY_PATH"] == "/usr/local/lib"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    assert "LD_LIBRARY_PATH" not in desktop.clean_env()


def test_flatpak_browser_window_has_no_profile_flag():
    cmd = desktop.window_command(desktop.Path("/var/lib/flatpak/exports/bin/org.chromium.Chromium"), "http://x", desktop.Path("/p"))
    assert not any(c.startswith("--user-data-dir") for c in cmd)


def test_quit_and_login_settings(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from forge.app import create_app
    monkeypatch.setenv("ORCA_CONFIG_DIR", str(tmp_path / "orca"))
    client = TestClient(create_app(db_path=tmp_path / "t.db"))
    d = client.get("/api/settings/desktop").json()
    assert d["can_quit"] is False and "login_label" in d
    assert client.post("/api/quit").status_code == 409
    stopped = []
    client.app.state.quit = lambda: stopped.append(1)
    assert client.post("/api/quit").json()["ok"]
    import time
    time.sleep(0.7)
    assert stopped == [1]

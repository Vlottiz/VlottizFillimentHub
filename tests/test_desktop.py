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

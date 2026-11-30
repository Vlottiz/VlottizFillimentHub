import os
import sys
import time

import pytest

from forge import fit, orca


def test_finds_flatpak_or_native_orca_whichever_was_used_last(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    native = tmp_path / ".config" / "OrcaSlicer"
    flat = tmp_path / ".var" / "app" / "io.github.softfever.OrcaSlicer" / "config" / "OrcaSlicer"
    assert orca.linux_install(tmp_path)["kind"] == "native"  # nothing yet: the usual place
    flat.mkdir(parents=True)
    (flat / "OrcaSlicer.conf").write_text("{}")
    got = orca.linux_install(tmp_path)
    assert got["kind"] == "flatpak" and got["app_id"] == "io.github.softfever.OrcaSlicer" and got["config"] == flat
    native.mkdir(parents=True)
    (native / "OrcaSlicer.conf").write_text("{}")
    os.utime(flat / "OrcaSlicer.conf", (time.time() - 3600, time.time() - 3600))
    assert orca.linux_install(tmp_path)["config"] == native  # the AppImage was used more recently


@pytest.mark.skipif(sys.platform == "win32", reason="Flatpak is Linux only")
def test_flatpak_slices_are_found(tmp_path, monkeypatch):
    run = tmp_path / "run"
    d = run / "app" / "io.github.softfever.OrcaSlicer" / "orcaslicer_model" / "Mon_Nov_30" / "10_00_00#7#1" / "Metadata"
    d.mkdir(parents=True)
    (d / ".7.0.gcode").write_text("; filament used [g] = 5\n")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    monkeypatch.delenv("ORCA_TEMP_DIR", raising=False)
    assert fit.latest_slice() == d / ".7.0.gcode"


import subprocess

from forge import ask

GCODE = b"; filament used [g] = 30.00\n"


def test_sandbox_hook_is_recognised_and_runs_in_sh(tmp_path):
    cmd = orca.sandbox_hook(8765)
    assert orca.is_hook_line(cmd) and "'" not in cmd[7:-14]  # one quoted sh -c script
    # run it the way Orca does, against a port nothing listens on: lets the print through
    g = tmp_path / "it's.gcode"
    g.write_bytes(GCODE)
    quoted = "'" + str(g).replace("'", "'\\''") + "'"
    r = subprocess.run(["sh", "-c", cmd.replace("8765", "9") + " " + quoted], capture_output=True)
    assert r.returncode == 0


def test_linux_dialog_commands():
    assert ask.linux_command("hi", which=lambda n: n == "kdialog")[0] == "kdialog"
    assert ask.linux_command("hi", which=lambda n: True)[0] == "zenity"
    assert ask.linux_command("hi", which=lambda n: None) is None

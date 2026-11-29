# /// script
# requires-python = ">=3.12"
#
# [tool.orcaslicer.plugin]
# name = "Filament Forge Link"
# description = "Loads filaments into Orca's filament slots when you pick a toolhead in Filament Forge, without restarting Orca."
# author = "VlottizFF"
# version = "0.2.0"
# ///
"""Filament Forge Link (OrcaSlicer 2.5.2 or newer).

Orca doesn't start plugins by itself: start this one once each time you open Orca
(Plugins dialog -> Filament Forge Link -> Run, or from Speed Dial). It keeps running in the
background and every two seconds asks Filament Forge (on this computer, port 8765) whether
there's a filament to load. Filaments you picked in Filament Forge while it wasn't running
are loaded as soon as it starts. For each one it:

  1. reloads Filament Forge's local preset bundle if the filament is new to Orca
     (orca.host.preset.bundles.reload_local), so no restart is needed,
  2. selects it for the slot (orca.host.preset.filament.begin_update(slot, name)),
  3. tells Filament Forge it worked (or why not).

When Orca loads the plugin it asks once whether it may connect to http://127.0.0.1 (this
computer only): allow it.
If a filament preset has unsaved edits, Orca asks you what to do with them first; that's
normal and the plugin waits for your answer.
"""
import asyncio
import json
import urllib.request

import orca

APP = "http://127.0.0.1:8765"
VERSION = "0.2.0"
POLL_SECONDS = 2


def call(path, body):
    req = urllib.request.Request(APP + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def filament_names():
    try:
        return set(orca.host.preset_bundle().filaments.preset_names())
    except Exception:  # noqa: BLE001
        return set()


def load(cmd):
    """Put one filament into one slot. Returns the preset name used."""
    names = filament_names()
    pick = next((n for n in cmd["names"] if n in names), None)
    if pick is None and cmd.get("bundle_id"):
        orca.host.preset.bundles.reload_local(cmd["bundle_id"])
        names = filament_names()
        pick = next((n for n in cmd["names"] if n in names), None)
    if pick is None:
        raise RuntimeError("Orca doesn't have this filament preset (is it made for the printer selected in Orca?)")
    tx = orca.host.preset.filament.begin_update(slot_number=int(cmd["slot"]), preset_name=pick)
    try:
        tx.commit()  # nothing to change; selecting it for the slot is the whole job
    except Exception:  # noqa: BLE001 - an empty commit is fine to skip
        pass
    return pick


class FilamentForgeLink(orca.script.ScriptPluginCapabilityBase):
    def get_name(self):
        return "Filament Forge Link"

    async def execute(self):
        done = []
        while True:
            try:
                reply = call("/api/orca/plugin/poll", {"version": VERSION, "done": done})
                done = []
                for cmd in reply.get("commands", []):
                    try:
                        name = load(cmd)
                        done.append({"id": cmd["id"], "ok": True, "name": name})
                    except Exception as e:  # noqa: BLE001
                        done.append({"id": cmd["id"], "ok": False, "error": str(e)})
                if reply.get("stop"):
                    return orca.ExecutionResult.success("Filament Forge Link stopped.")
            except Exception:  # noqa: BLE001 - app closed, or the network permission isn't granted yet
                pass
            await asyncio.sleep(POLL_SECONDS)


@orca.plugin
class FilamentForgeLinkPlugin(orca.base):
    def register_capabilities(self):
        # Asked once, when Orca loads the plugin. Without it, Orca blocks the first connection from
        # the running script and only asks afterwards.
        orca.request_permissions(network=[APP])
        orca.register_capability(FilamentForgeLink)

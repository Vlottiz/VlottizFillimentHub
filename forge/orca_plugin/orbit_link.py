# /// script
# requires-python = ">=3.12"
#
# [tool.orcaslicer.plugin]
# name = "Orbit Link"
# description = "Loads filaments into Orca's filament slots when you pick a toolhead in Orbit, without restarting Orca."
# author = "VlottizFF"
# version = "0.3.2"
# ///
"""Orbit Link (OrcaSlicer 2.5.2 or newer).

Starts by itself when Orca opens (from the plugin's on_load), and keeps running in the
background: every two seconds it asks Orbit (on this computer, port 8765) whether there's
a filament to load. Filaments you picked in Orbit while Orca was closed are loaded as soon
as it starts. For each one it:

  1. reloads Orbit's local preset bundle if the filament is new to Orca
     (orca.host.preset.bundles.reload_local), so no restart is needed,
  2. selects it for the slot (orca.host.preset.filament.begin_update(slot, name)),
  3. tells Orbit it worked (or why not).

When Orca loads the plugin it asks once whether it may connect to http://127.0.0.1 (this
computer only) and run in the background: allow both.
If it ever stops (or that permission was refused), Plugins -> Orbit Link -> Run starts it by hand.
If a filament preset has unsaved edits, Orca asks you what to do with them first; that's
normal and the plugin waits for your answer.
"""
import json
import re
import threading
import time
import urllib.request

import orca

APP = "http://127.0.0.1:8765"
VERSION = "0.4.0"
POLL_SECONDS = 2

_stop = threading.Event()
_running = threading.Lock()  # held while a loop is running, so there's never two


def call(path, body):
    req = urllib.request.Request(APP + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def filament_names():
    """Every filament preset Orca has (an error here is reported, not hidden)."""
    return set(orca.host.preset_bundle().filaments.preset_names())


def same(name):
    """A name the way Orca stores it: the part after _local/<bundle>/, with / : * ? etc. as _
    (Orca names presets after their files), in any letter case."""
    bare = re.sub(r"^_(local|subscribed)/[^/]+/", "", name)
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", bare).strip(" .").lower()


def find(wanted, names):
    """The first wanted name Orca has; else the same preset under another folder, file-safe name or case."""
    pick = next((n for n in wanted if n in names), None)
    if pick:
        return pick
    keys = {same(w) for w in wanted}
    return next((n for n in sorted(names) if same(n) in keys), None)


def why_missing(cmd, names):
    """What Orca has instead, so Orbit can say exactly what went wrong."""
    try:
        ids = list(orca.host.preset.bundles.list_ids())
    except Exception as e:  # noqa: BLE001
        ids = [f"(couldn't list: {e})"]
    label = str(cmd.get("label") or "").lower()
    similar = sorted(n for n in names if label and label.split(" ")[-1] in n.lower())[:6]
    in_bundle = sorted(n for n in names if cmd.get("bundle_id") and n.startswith(f"_local/{cmd['bundle_id']}/"))[:6]
    return (f"Orca doesn't have this filament preset after reloading Orbit's bundle '{cmd.get('bundle_id')}'. "
            f"Bundles Orca sees: {', '.join(ids) or 'none'}. In that bundle: {', '.join(in_bundle) or 'nothing'}. "
            f"Similar names: {', '.join(similar) or 'none'}. Looked for: {', '.join(cmd['names'][:3])}")


def load(cmd):
    """Put one filament into one slot. Returns the preset name used."""
    names = filament_names()
    pick = find(cmd["names"], names)
    if pick is None and cmd.get("bundle_id"):
        for attempt in range(2):  # the file may still be landing on disk: one more try a moment later
            orca.host.preset.bundles.reload_local(cmd["bundle_id"])
            names = filament_names()
            pick = find(cmd["names"], names)
            if pick or attempt:
                break
            time.sleep(1.0)
    if pick is None:
        raise RuntimeError(why_missing(cmd, names))
    tx = orca.host.preset.filament.begin_update(slot_number=int(cmd["slot"]), preset_name=pick)
    try:
        tx.commit()  # nothing to change; selecting it for the slot is the whole job
    except Exception:  # noqa: BLE001 - an empty commit is fine to skip
        pass
    return pick


def poll_once(done, how):
    """One round: report what was done, get new jobs, do them. Returns the next 'done' list
    and whether Orbit asked the plugin to stop."""
    reply = call("/api/orca/plugin/poll", {"version": VERSION, "done": done, "how": how})
    done = []
    for cmd in reply.get("commands", []):
        if cmd.get("reload"):  # Orbit changed its bundles: show the changes now, no restart
            for bid in cmd["reload"]:
                try:
                    orca.host.preset.bundles.reload_local(bid)
                except Exception:  # noqa: BLE001 - a bundle that was just removed: nothing to reload
                    pass
            done.append({"id": cmd["id"], "ok": True, "name": "reloaded"})
            continue
        try:
            done.append({"id": cmd["id"], "ok": True, "name": load(cmd)})
        except Exception as e:  # noqa: BLE001
            done.append({"id": cmd["id"], "ok": False, "error": str(e)})
    return done, bool(reply.get("stop"))


def run_loop(how):
    """Poll Orbit until Orca closes (or Orbit says stop). Never two loops at once."""
    if not _running.acquire(blocking=False):
        return False
    try:
        done = []
        while not _stop.is_set():
            try:
                done, stop = poll_once(done, how)
                if stop:
                    break
            except Exception:  # noqa: BLE001 - Orbit closed, or the network permission isn't granted yet
                pass
            _stop.wait(POLL_SECONDS)
        return True
    finally:
        _running.release()


class OrbitLink(orca.script.ScriptPluginCapabilityBase):
    def get_name(self):
        return "Orbit Link"

    def on_load(self):
        # Start in the background as soon as Orca loads the plugin: no Run click needed.
        _stop.clear()
        try:
            threading.Thread(target=run_loop, args=("auto",), name="orbit-link", daemon=True).start()
        except Exception:  # noqa: BLE001 - background threads not allowed: Run still works
            pass

    def on_unload(self):
        _stop.set()

    def execute(self):
        # By hand (Plugins -> Run): only needed if the background loop isn't running.
        if _running.locked():
            return orca.ExecutionResult.success("Orbit Link is already running in the background.")
        _stop.clear()
        try:
            threading.Thread(target=run_loop, args=("run",), name="orbit-link", daemon=True).start()
        except Exception:  # noqa: BLE001 - no background threads allowed: run here, until Orca closes
            run_loop("run")
        return orca.ExecutionResult.success("Orbit Link started.")


@orca.plugin
class OrbitLinkPlugin(orca.base):
    def register_capabilities(self):
        # Asked once, when Orca loads the plugin: connect to Orbit on this computer, and keep a
        # background thread so it starts without clicking Run.
        orca.request_permissions(network=[APP], threading=True)
        orca.register_capability(OrbitLink)

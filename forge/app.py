"""Orbit web app (runs locally; open http://127.0.0.1:8765)."""


import asyncio
import contextvars
import io
import re
import sqlite3
import json
import os
import secrets
import sys
import threading
import time
import urllib.error as urllib_error
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ask, backgrounds, cal_photo, calibration, fit, klipper, lookup, materials, moonraker, nozzles, orca, orca_link, paths, phone, printer_setup, share, spools, swatch, troubleshoot, tuning, updates, upgrades
from . import walls as wallmod
from .ai import extract as ai_extract
from .ai.images import shrink as shrink_image
from .ai.runtime import CONTEXT_CHOICES, KEEP_CHOICES, OllamaManager
from .db import DB, SCHEMA as SCHEMA_SQL, new_spool_uid
from .fields import FIELDS
from .version import BUILD, VERSION

ROOT = Path(__file__).resolve().parent
DATA_DIR = paths.default_data_dir()
PHOTO_DIR = DATA_DIR / "photos"
MAX_UPLOAD = 20_000_000
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}

# Starting point for the Snapmaker U1, taken from OrcaSlicer's own U1 machine
# profile. Import your printer.cfg to fill in temperature limits.
SNAPMAKER_U1 = {
    "name": "Snapmaker U1 (0.4 nozzle)",
    "data": {
        "orca_printer": "Snapmaker U1 (0.4 nozzle)",
        "kinematics": "corexy",
        "max_velocity": 500,
        "max_accel": 20000,
        "bed_x": 270, "bed_y": 270, "bed_z": 270,
        "nozzle_diameter": 0.4,
        "toolheads": 4,
        "nozzle_max_temp": None,
        "bed_max_temp": None,
        "hotend_max_flow": None,
        "notes": "Speeds/size from OrcaSlicer's U1 profile. Import printer.cfg for temperature limits; "
                 "set hotend max flow after a max-flow calibration.",
    },
}


def create_app(db_path: str | Path | None = None, manage_ai: bool = True) -> FastAPI:
    db = DB(db_path or DATA_DIR / "forge.db")
    ai = OllamaManager(DATA_DIR, db.get_setting("ai", {}))
    _g = db.get_setting("orca_group")
    if (_g and "in_bundle" not in _g) or (not _g and db.one("SELECT id FROM profiles LIMIT 1")):
        # from before Orbit's own bundle: keep using User presets until you move them (Settings)
        db.set_setting("orca_group", {**(_g or {}), "in_bundle": False})
    _g = db.get_setting("orca_group")
    if _g and "auto_add" not in _g:  # from before "add new profiles automatically": off until you switch it on
        db.set_setting("orca_group", {**_g, "auto_add": False})

    @asynccontextmanager
    async def lifespan(_app):
        # The AI engine only runs while this app runs.
        try:
            db.prune_snapshots()  # old Orca snapshots: the newest 10 of each preset, and the last 30 days
        except Exception:  # noqa: BLE001
            pass
        threading.Thread(target=lambda: fill_missing_plates(), daemon=True).start()
        if manage_ai:
            ai.cleanup_stale()
            if ai.settings["enabled"]:
                ai.start_async()
            if (db.get_setting("phone") or {}).get("enabled"):
                phone_srv.start()
            share_worker.start()
            threading.Thread(target=_fan_loop, name="fan-history", daemon=True).start()
            try:
                keep_hook(force=True)
            except Exception:  # noqa: BLE001 - never stop the app starting over this
                pass
        count_pending_usage()
        try:
            yield
        finally:
            if manage_ai:
                ai.stop()
                phone_srv.stop()
                share_stop.set()
                try:
                    app.state.save_fans(True)
                except Exception:  # noqa: BLE001 - closing matters more than the last minute of a graph
                    pass

    app = FastAPI(title="Orbit", lifespan=lifespan)
    app.state.db = db
    app.state.ai = ai
    phone_srv = phone.PhoneServer(app)
    app.state.phone = phone_srv

    @app.middleware("http")
    async def phone_gate(request, call_next):
        """From the network (phone access), only the phone page and its API, and only with the token."""
        host = request.client.host if request.client else None
        if not phone.is_local(host):
            token = (db.get_setting("phone") or {}).get("token")
            given = request.query_params.get("t") or request.headers.get("x-ff-token")
            if not phone.allowed(request.url.path, host, given, token):
                return JSONResponse({"error": "Not allowed from the network"}, status_code=403)
        resp = await call_next(request)
        if not request.url.path.startswith("/api/") and "cache-control" not in resp.headers:
            # the page, script and styles: always check for a newer copy, so an update shows straight away
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # Profiles changed during a request: their presets in Orca (normal and HF) are rewritten after it,
    # so both stay current. Settings that don't depend on the hotend are shared: the HF preset is
    # the profile with only its High flow values (flow, PA, temperatures, retraction, flow ratio) on top.
    _touched: contextvars.ContextVar = contextvars.ContextVar("orbit_touched_profiles", default=None)
    _PRESET_COLS = {"settings", "high_flow", "walls", "notes", "name", "material", "printer_id", "filament_id", "inherits"}
    _db_update = db.update

    def _tracked_update(table, row_id, values):
        _db_update(table, row_id, values)
        seen = _touched.get()
        if table == "profiles" and seen is not None and _PRESET_COLS & set(values or {}):
            seen.add(int(row_id))

    db.update = _tracked_update

    @app.middleware("http")
    async def keep_orca_current(request, call_next):
        if request.method == "GET" or not request.url.path.startswith("/api/"):
            return await call_next(request)
        seen: set = set()
        live = plugin_live()
        before = bundle_stamps() if live else {}
        token = _touched.set(seen)
        try:
            resp = await call_next(request)
        finally:
            _touched.reset(token)
        if seen and orca_group().get("auto_add"):
            from starlette.concurrency import run_in_threadpool
            for pid in sorted(seen):
                try:
                    await run_in_threadpool(sync_orca, pid)
                except Exception:  # never let this break the request that changed the profile
                    pass
        if live:
            after = bundle_stamps()
            changed = {b for b in set(before) | set(after) if before.get(b) != after.get(b)}
            if changed:
                orca_reload(changed)
        return resp

    def bundle_stamps() -> dict:
        """When each of Orbit's bundles (in the Orca account in use) last changed."""
        active = orca.active_user_dir()
        out = {}
        try:
            for d in orca.bundle_family(bundle_info()[0]):
                if active and d.parent.parent != active.parent:
                    continue
                try:
                    out[d.name] = (d / "bundle_metadata.json").stat().st_mtime_ns
                except OSError:
                    out[d.name] = None
        except OSError:
            pass
        return out

    if not db.one("SELECT id FROM printers LIMIT 1"):
        db.insert("printers", {"name": SNAPMAKER_U1["name"], "data": SNAPMAKER_U1["data"]})

    # ---------------------------------------------------------------- helpers
    def printer_dict(printer_id):
        if not printer_id:
            return None
        p = db.one("SELECT * FROM printers WHERE id = ?", (printer_id,))
        if not p:
            return None
        return {"id": p["id"], "name": p["name"], **p["data"]}

    def get_profile(pid: int) -> dict:
        p = db.one("SELECT * FROM profiles WHERE id = ?", (pid,))
        if not p:
            raise HTTPException(404, "Profile not found")
        return p

    def get_filament(fid: int) -> dict:
        f = db.one("SELECT * FROM filaments WHERE id = ?", (fid,))
        if not f:
            raise HTTPException(404, "Filament not found")
        return f

    def compat_for(profile: dict) -> list[str] | None:
        # Always name the exact Orca printer preset. Without this, Orca guesses
        # the printer from the text after "@" in the preset name ("Snapmaker U1"),
        # which doesn't match "Snapmaker U1 (0.4 nozzle)", and hides the preset.
        pr = printer_dict(profile.get("printer_id"))
        name = (pr or {}).get("orca_printer")
        return [name] if name else None

    def orca_group() -> dict:
        return {**orca.DEFAULT_GROUP, **(db.get_setting("orca_group") or {})}

    def in_bundle_mode() -> bool:
        """Your presets live in Orbit's own bundle (Orca: Bundle presets › <you> Orbit), named 1:1 like here."""
        return bool(orca_group().get("in_bundle"))

    def bundle_info() -> tuple[str, str]:
        """(folder id, name Orca shows) of Orbit's bundle. The id never changes, so renaming
        your username only renames the sub-menu: projects and slots keep finding the presets."""
        g = orca_group()
        bid = g.get("bundle_id")
        # an id is only kept once its bundle has presets in Orca; until then it follows your username,
        # so an existing "_local/<you>" bundle (e.g. from loading toolheads) is the one used
        if not bid or not orca.bundle_has_presets(bid):
            new = orca.bundle_id(g.get("name") or "Orbit")
            if new != bid:
                bid = new
                db.set_setting("orca_group", {**(db.get_setting("orca_group") or {}), "bundle_id": bid})
        name = (g.get("name") or "").strip()
        return bid, (f"{name} Orbit" if name else "Orbit")

    def auto_add(pid: int) -> str:
        """Settings "Add new profiles to Orca": put a new profile into Orca straight away.
        Returns a short note for the app, "" if nothing was done."""
        if not orca_group().get("auto_add"):
            return ""
        dirs = orca.install_dirs()
        if not dirs:
            return ""
        try:
            r = install_profile(pid, InstallIn(target_dir=str(dirs[0])))
        except (HTTPException, OSError, ValueError):
            return ""
        return r.get("message", "")

    def bundle_for(p: dict) -> tuple[str, str]:
        """(folder id, name Orca shows) of the bundle this profile goes in: Orbit's bundle, or with
        "Split by material" on, its material's own one ("Vlottiz Orbit · PLA")."""
        bid, bname = bundle_info()
        if not orca_group().get("by_material"):
            return bid, bname
        material = (p.get("material") or "").strip() or "Other"
        return f"{bid}-{orca.bundle_id(material)}", f"{bname} · {material}"

    def is_orbit_bundle(bid: str) -> bool:
        base = bundle_info()[0]
        return bid == base or bid.startswith(base + "-")

    def slot_name(p: dict, nozzle: str = nozzles.STANDARD) -> str:
        """The name Orca uses for this profile's preset in a filament slot."""
        if in_bundle_mode():
            return f"_local/{bundle_for(p)[0]}/{preset_for(p, in_bundle=True, nozzle=nozzle)['name']}"
        return preset_for(p, nozzle=nozzle)["name"]

    def hf_rated(profile: dict) -> float:
        """The most a high-flow hotend on this profile's printer can melt (mm³/s)."""
        pr = printer_dict(profile.get("printer_id")) or {}
        try:
            return float(pr.get("hf_max_flow") or nozzles.RATED_MAX)
        except (TypeError, ValueError):
            return nozzles.RATED_MAX

    def preset_for(profile: dict, in_bundle: bool = False, nozzle: str = nozzles.STANDARD) -> dict:
        """The Orca preset for a profile, named and grouped under your group (VlottizFF).

        Inside a bundle the bundle itself carries the group name, so the
        preset name isn't prefixed again. For a high-flow toolhead it's a second
        preset, "<name> (HF)", with the profile's High flow values.
        """
        group = orca_group()
        hf = nozzles.normalise(nozzle) == nozzles.HIGH_FLOW
        settings = nozzles.effective(profile, hf_rated(profile)) if hf else dict(profile["settings"])
        if profile.get("shared_from"):  # a friend's filament: their name, not yours
            if group.get("as_vendor"):
                settings["filament_vendor"] = profile["shared_from"]
            name = profile["name"]
        else:
            if group.get("as_vendor") and group.get("name", "").strip():
                settings["filament_vendor"] = group["name"].strip()
            name = profile["name"] if in_bundle else orca.group_name(profile["name"], group)
        if hf:  # "HF Matte Black @Snapmaker U1": at the front, so it shows in Orca's narrow slot box
            name = nozzles.PREFIX + name
        # Orca names a preset after its file, and a file name can't hold / : * ? and the like, so
        # "CR-White (255/255/255)" is "CR-White (255_255_255)" in Orca: use that name everywhere
        name = orca.safe_filename(name)
        return orca.to_preset(
            name, settings, material=profile.get("material"),
            inherits=profile.get("inherits"), compatible_printers=compat_for(profile),
            notes=orca.notes_for(profile["settings"], profile.get("sources") or {},
                                 walls_line=wallmod.notes_line(profile.get("walls"))),
        )

    # ------------------------------------------------------------------- meta
    @app.get("/api/meta")
    def meta():
        root = orca.config_dir()
        return {
            "version": VERSION,
            "materials": [{"name": m, "info": materials.material_info(m),
                           "orca_parent": orca.ORCA_PARENT.get(m, "")}
                          for m in materials.material_names()],
            "fields": [{"key": k, "label": l, "unit": u, "group": g, "step": s}
                       for k, l, u, g, s in FIELDS],
            "tests": calibration.tests_for_ui(),
            "orca_config_dir": str(root) if root else None,
            "data_dir": str(DATA_DIR),
            "wall_fields": [{"key": k, "label": l, "unit": u, "min": lim[0], "max": lim[1], "where": w}
                            for k, l, u, lim, w in wallmod.FIELDS],
            "orca_config_exists": bool(root and root.is_dir()),
            "orca_filament_dirs": [str(d) for d in orca.install_dirs()],
            "orca_active_dir": str(orca.active_user_dir() or ""),
            "source_confidence": tuning.SOURCE_CONFIDENCE,
            "photo_tests": list(cal_photo.READABLE),
        }

    # --------------------------------------------------------------- printers
    class PrinterIn(BaseModel):
        name: str
        data: dict = {}

    @app.get("/api/printers")
    def list_printers():
        return db.all("SELECT * FROM printers ORDER BY id")

    @app.post("/api/printers")
    def add_printer(body: PrinterIn):
        pid = db.insert("printers", {"name": body.name, "data": body.data})
        return db.one("SELECT * FROM printers WHERE id = ?", (pid,))

    @app.put("/api/printers/{pid}")
    def edit_printer(pid: int, body: PrinterIn):
        if not db.one("SELECT id FROM printers WHERE id = ?", (pid,)):
            raise HTTPException(404, "Printer not found")
        db.update("printers", pid, {"name": body.name, "data": body.data})
        return db.one("SELECT * FROM printers WHERE id = ?", (pid,))

    @app.delete("/api/printers/{pid}")
    def delete_printer(pid: int):
        db.delete("printers", pid)
        fitted = db.get_setting("upgrades", {})
        if fitted.pop(str(pid), None) is not None:  # a new printer can get this number
            db.set_setting("upgrades", fitted)
        return {"ok": True}

    @app.post("/api/klipper/parse")
    async def parse_klipper(files: list[UploadFile] = File(...)):
        texts = []
        for f in files:
            raw = await f.read()
            if len(raw) > 2_000_000:
                raise HTTPException(400, f"{f.filename} is too large to be a Klipper config")
            texts.append(raw.decode("utf-8", errors="replace"))
        summary = klipper.summarize(texts)
        return {"summary": summary, "fields": klipper.to_printer_fields(summary)}

    # ------------------------------------------------ printer setup (first start)
    @app.get("/api/printer-catalog")
    def printer_catalog(q: str = ""):
        """Search OrcaSlicer's own printer presets (offline): 'centauri', 'bambu x1c', 'snapmaker u1'."""
        found = printer_setup.search(q)
        return {"results": found, "orca_found": bool(lookup.resource_dirs())}

    @app.get("/api/printer-catalog/details")
    def printer_catalog_details(name: str):
        fields = printer_setup.details(name)
        if not fields:
            raise HTTPException(404, "That printer isn't in Orca's list")
        builtin = name not in printer_setup.catalog()
        return {"name": printer_setup.guess_model_name(name), "fields": fields, "builtin": builtin}

    class PrinterLookupIn(BaseModel):
        model: str

    @app.post("/api/printers/ai-lookup")
    def printer_ai_lookup(body: PrinterLookupIn):
        """Look the printer's specs up on the web; the AI reads the pages (only numbers written there count)."""
        model = body.model.strip()
        if len(model) < 3:
            raise HTTPException(400, "Type the printer's make and model")
        if not ai.ready():
            raise HTTPException(409, "The web search needs the AI helper (Settings → AI helper). You can also type the specs in.")
        key = (db.get_setting("lookup") or {}).get("brave_key")
        return printer_setup.ai_lookup(ai.chat, model, lambda q, n: lookup.search(q, key, limit=n), ai_extract.fetch_url)

    @app.get("/api/settings/printer-setup")
    def get_printer_setup():
        prs = db.all("SELECT id, name, data FROM printers ORDER BY id")
        example = next((pr for pr in prs if pr["name"] == SNAPMAKER_U1["name"] and not pr["data"].get("cfg_imported")
                        and not pr["data"].get("orca_link")), None)
        used = bool(example) and bool(db.one("SELECT id FROM profiles WHERE printer_id = ? LIMIT 1", (example["id"],)))
        return {"done": bool(db.get_setting("printer_setup_done")), "printers": len(prs),
                "example_id": example["id"] if example and not used else None}

    class PrinterSetupIn(BaseModel):
        done: bool

    @app.put("/api/settings/printer-setup")
    def set_printer_setup(body: PrinterSetupIn):
        db.set_setting("printer_setup_done", body.done)
        return get_printer_setup()

    # -------------------------------------------------------------- filaments
    class FilamentIn(BaseModel):
        brand: str | None = None
        name: str
        material: str
        colour_name: str | None = None
        colour_hex: str | None = None
        diameter: float | None = 1.75
        weight_g: float | None = None
        price: float | None = None
        currency: str | None = None
        purchased_on: str | None = None
        store: str | None = None
        url: str | None = None
        spools: int | None = 1
        spools_left: int | None = None
        notes: str | None = None
        spec: dict = {}

    @app.get("/api/filaments")
    def list_filaments():
        rows = db.all("SELECT * FROM filaments ORDER BY created DESC")
        counts = {r["filament_id"]: r["n"] for r in db.all(
            "SELECT filament_id, COUNT(*) AS n FROM profiles GROUP BY filament_id")}
        for r in rows:
            r["profile_count"] = counts.get(r["id"], 0)
        return rows

    @app.post("/api/filaments")
    def add_filament(body: FilamentIn):
        if body.material not in materials.MATERIALS:
            raise HTTPException(400, f"Unknown material {body.material}")
        fid = db.insert("filaments", body.model_dump())
        return get_filament(fid)

    @app.put("/api/filaments/{fid}")
    def edit_filament(fid: int, body: FilamentIn):
        before = get_filament(fid)
        db.update("filaments", fid, body.model_dump())
        if body.material and body.material != before["material"]:  # its profiles follow (and move sub-menu in Orca)
            for r in db.all("SELECT id FROM profiles WHERE filament_id=?", (fid,)):
                db.update("profiles", r["id"], {"material": body.material})
        return get_filament(fid)

    @app.delete("/api/filaments/{fid}")
    def delete_filament(fid: int):
        db.delete("filaments", fid)
        return {"ok": True}

    # --------------------------------------------------------------- profiles
    class ProfileCreate(BaseModel):
        filament_id: int
        printer_id: int | None = None
        name: str | None = None

    class ProfileEdit(BaseModel):
        name: str | None = None
        inherits: str | None = None
        printer_id: int | None = None
        settings: dict | None = None  # only changed keys; null value removes

    def _cost_per_kg(f: dict):
        if f.get("price") and f.get("weight_g"):
            return round(f["price"] / f["weight_g"] * 1000, 2)
        return None

    def _default_name(f: dict, printer: dict | None) -> str:
        parts = [f.get("brand"), f.get("name")]
        if f.get("colour_name") and f["colour_name"].lower() not in (f.get("name") or "").lower():
            parts.append(f["colour_name"])
        name = " ".join(p for p in parts if p)
        if printer:
            short = printer["name"].split("(")[0].strip()
            name += f" @{short}"
        return name

    def _spec_with_diameter(f: dict) -> dict:
        spec = dict(f.get("spec") or {})
        if f.get("diameter") and not spec.get("diameter"):
            spec["diameter"] = f["diameter"]
        return spec

    @app.get("/api/profiles")
    def list_profiles():
        rows = db.all("""
            SELECT p.*, f.brand, f.name AS filament_name, f.colour_hex, pr.name AS printer_name
            FROM profiles p
            LEFT JOIN filaments f ON f.id = p.filament_id
            LEFT JOIN printers pr ON pr.id = p.printer_id
            ORDER BY p.updated DESC""")
        for r in rows:
            r["confidence"] = tuning.confidence(r["settings"], r["sources"])["overall"]
            r.pop("settings"), r.pop("sources")
        return rows

    @app.post("/api/profiles")
    def create_profile(body: ProfileCreate):
        f = get_filament(body.filament_id)
        printer = printer_dict(body.printer_id)
        built = tuning.build(
            f["material"], spec=_spec_with_diameter(f), printer=printer,
            vendor=f.get("brand"), colour=f.get("colour_hex"), cost_per_kg=_cost_per_kg(f),
        )
        now = time.time()
        pid = db.insert("profiles", {
            "filament_id": f["id"], "printer_id": body.printer_id,
            "name": body.name or _default_name(f, printer),
            "material": f["material"], "inherits": orca.ORCA_PARENT.get(f["material"], ""),
            "settings": built["settings"], "sources": built["sources"], "notes": built["notes"],
            "created": now, "updated": now,
        })
        db.save_profile_version(pid, "Created")
        note = auto_add(pid)
        out = profile_detail(pid)
        if note:
            out["orca_added"] = note
        return out

    # ------------------------------------------------- linked profiles (filaments that print alike)
    def link_groups() -> list[list[int]]:
        """Groups of profiles that share calibration results; deleted profiles drop out."""
        alive = {r["id"] for r in db.all("SELECT id FROM profiles")}
        groups = [[i for i in g if i in alive] for g in (db.get_setting("profile_links") or [])]
        return [g for g in groups if len(g) > 1]

    def linked_to(pid: int) -> list[int]:
        return next(([i for i in g if i != pid] for g in link_groups() if pid in g), [])

    def copy_calibrated(src: dict, dst_id: int, keys: list[str], reason: str, nozzle: str = "standard") -> list[str]:
        """Give another profile these calibrated values (it keeps everything else of its own)."""
        if nozzle == nozzles.HIGH_FLOW:
            got = (src.get("high_flow") or {}).get("settings") or {}
            dst_hf = (get_profile(dst_id).get("high_flow") or {}).get("settings") or {}
            vals = {k: got[k] for k in keys if k in got}
            changed = [k for k, v in vals.items() if dst_hf.get(k) != v]
            if changed:
                set_high_flow(dst_id, vals, "calibrated")
            return changed
        dst = get_profile(dst_id)
        settings, sources = dict(dst["settings"]), dict(dst["sources"])
        changed = [k for k in keys if k in src["settings"] and settings.get(k) != src["settings"][k]]
        for k in keys:
            if k in src["settings"]:
                settings[k] = src["settings"][k]
                sources[k] = "calibrated"
        if changed:
            db.set_profile_settings(dst_id, settings, sources, reason)
        return changed

    @app.get("/api/profiles/{pid}")
    def profile_detail(pid: int):
        p = get_profile(pid)
        printer = printer_dict(p.get("printer_id"))
        p["printer"] = printer
        p["filament"] = db.one("SELECT * FROM filaments WHERE id = ?", (p["filament_id"],)) if p.get("filament_id") else None
        p["confidence"] = tuning.confidence(p["settings"], p["sources"])
        p["speed"] = tuning.speed_hint(p["settings"], printer)
        p["versions"] = db.all(
            "SELECT id, reason, created FROM profile_versions WHERE profile_id = ? ORDER BY id DESC", (pid,))
        p["loaded_in"] = [{"printer_id": pr["id"], "printer": pr["name"], "toolhead": int(n)}
                          for pr in db.all("SELECT * FROM printers ORDER BY id")
                          for n, v in (pr["data"].get("loaded") or {}).items() if v and v.get("profile_id") == pid]
        p["spools"] = [spool_view(sp) for sp in db.all(
            "SELECT * FROM spools WHERE profile_id = ? ORDER BY number", (pid,))]
        p["walls"] = wallmod.normalise(p.get("walls"))
        p["wall_check"] = wallmod.flow_check(p["walls"], p["settings"], printer)
        p["troubleshoots"] = [_session_view(t) for t in db.all(
            "SELECT * FROM troubleshoots WHERE profile_id = ? OR trial_profile_id = ? ORDER BY id DESC", (pid, pid))]
        if p.get("trial_of"):
            orig = db.one("SELECT id, name FROM profiles WHERE id = ?", (p["trial_of"],))
            sess = db.one("SELECT * FROM troubleshoots WHERE trial_profile_id = ? ORDER BY id DESC LIMIT 1", (pid,))
            p["trial"] = {"original": orig, "session": _session_view(sess) if sess else None}
        p["calibrations"] = db.all(
            "SELECT * FROM calibrations WHERE profile_id = ? ORDER BY id DESC", (pid,))
        p["orca_name"] = preset_for(p)["name"]
        p["high_flow"] = nozzles.view(p, hf_rated(p))
        p["high_flow"]["orca_name"] = preset_for(p, nozzle=nozzles.HIGH_FLOW)["name"]
        p["high_flow"]["toolheads"] = [{"printer_id": pr["id"], "printer": pr["name"], "toolhead": int(n)}
                                       for pr in db.all("SELECT * FROM printers ORDER BY id")
                                       for n, t in (pr["data"].get("nozzles") or {}).items()
                                       if nozzles.normalise(t) == nozzles.HIGH_FLOW]
        for li in p["loaded_in"]:
            li["nozzle"] = nozzle_of(db.one("SELECT * FROM printers WHERE id = ?", (li["printer_id"],)), li["toolhead"])
        p["linked"] = [{"id": r["id"], "name": r["name"]} for i in linked_to(pid)
                       for r in [db.one("SELECT id, name FROM profiles WHERE id = ?", (i,))] if r]
        p["exports"] = db.all(
            "SELECT id, preset_name, target, created FROM exports WHERE profile_id = ? ORDER BY id DESC", (pid,))
        return p

    def set_high_flow(pid: int, changes: dict, source: str) -> dict:
        """Save High flow values; a value of None goes back to the estimate (or the standard value)."""
        p = get_profile(pid)
        hf = dict(p.get("high_flow") or {})
        settings, sources = dict(hf.get("settings") or {}), dict(hf.get("sources") or {})
        before = {k: settings.get(k) for k in changes}
        for k, v in changes.items():
            if v is None:
                settings.pop(k, None)
                sources.pop(k, None)
            else:
                settings[k] = v
                sources[k] = source
        db.update("profiles", pid, {"high_flow": {"settings": settings, "sources": sources}, "updated": time.time()})
        return before

    class HighFlowIn(BaseModel):
        values: dict[str, float | None]

    @app.put("/api/profiles/{pid}/high-flow")
    def edit_high_flow(pid: int, body: HighFlowIn):
        """Type in this profile's values for a high-flow hotend (empty = back to the estimate)."""
        bad = set(body.values) - nozzles.KEY_NAMES
        if bad:
            raise HTTPException(400, f"Not a high-flow setting: {', '.join(sorted(bad))}")
        set_high_flow(pid, body.values, "set")
        return profile_detail(pid)

    class LinksIn(BaseModel):
        members: list[int]        # the other profiles to link with this one ([] unlinks it)
        copy_now: bool = False    # also give them this profile's calibrated values now

    @app.put("/api/profiles/{pid}/links")
    def set_links(pid: int, body: LinksIn):
        """Link profiles that print alike: a calibration on any of them is copied to the rest."""
        p = get_profile(pid)
        members = [m for m in dict.fromkeys(body.members) if m != pid]
        for m in members:
            get_profile(m)  # 404 if missing
        wanted = {pid, *members}
        # the new group takes its members out of any other group; this profile leaves its old one
        groups = [[i for i in g if i not in wanted] for g in link_groups()]
        groups = [g for g in groups if len(g) > 1]
        if members:
            groups.append([pid, *members])
        db.set_setting("profile_links", groups)
        copied = {}
        if body.copy_now and members:
            keys = [k for k, v in p["sources"].items() if v in ("calibrated", "tested")]
            for m in members:
                copied[m] = copy_calibrated(p, m, keys, f"Calibrated values from linked {p['name']}")
        return {**profile_detail(pid), "copied": copied}

    @app.put("/api/profiles/{pid}")
    def edit_profile(pid: int, body: ProfileEdit):
        p = get_profile(pid)
        meta_changes = {}
        if body.name is not None and body.name.strip():
            meta_changes["name"] = body.name.strip()
        if body.inherits is not None:
            meta_changes["inherits"] = body.inherits.strip()
        if body.printer_id is not None:
            meta_changes["printer_id"] = body.printer_id or None
        if meta_changes:
            meta_changes["updated"] = time.time()
            db.update("profiles", pid, meta_changes)
        if body.settings:
            settings, sources = dict(p["settings"]), dict(p["sources"])
            changed = []
            for k, v in body.settings.items():
                if v is None or v == "":
                    if k in settings:
                        settings.pop(k)
                        sources.pop(k, None)
                        changed.append(k)
                elif settings.get(k) != v:
                    settings[k] = v
                    sources[k] = "manual"
                    changed.append(k)
            if changed:
                db.set_profile_settings(pid, settings, sources, "Edited: " + ", ".join(changed))
        return profile_detail(pid)

    class WallsIn(BaseModel):
        values: dict = {}
        note: str | None = None

    @app.put("/api/profiles/{pid}/walls")
    def set_walls(pid: int, body: WallsIn):
        """Wall speeds etc. for this filament (applied in Orca's print settings)."""
        p = get_profile(pid)
        try:
            w, changed = wallmod.apply(p.get("walls"), body.values, "manual")
        except ValueError as e:
            raise HTTPException(400, str(e))
        if body.note is not None:
            w["note"] = body.note.strip()[:500]
        db.update("profiles", pid, {"walls": w, "updated": time.time()})
        if changed:
            db.save_profile_version(pid, "Walls: " + ", ".join(changed))
        return profile_detail(pid)

    class ConfirmIn(BaseModel):
        keys: list[str]

    @app.post("/api/profiles/{pid}/confirm")
    def confirm_settings(pid: int, body: ConfirmIn):
        """Mark settings as proven in a real print (counts as 100% confident)."""
        p = get_profile(pid)
        settings, sources = p["settings"], dict(p["sources"])
        done = []
        for k in body.keys:
            for key in tuning.CONFIRM_GROUPS.get(k, [k]):
                if key in settings and sources.get(key) not in ("calibrated", "tested"):
                    sources[key] = "tested"
                    done.append(key)
        if done:
            db.set_profile_settings(pid, settings, sources, "Confirmed in a print: " + ", ".join(done))
        return profile_detail(pid)

    # ------------------------------------------------------ issue detector
    def _save_photos(pid: int, uploads) -> tuple[list[str], list[bytes]]:
        names, blobs = [], []
        for ph in uploads or []:
            if not ph.filename:
                continue
            ext = Path(ph.filename).suffix.lower()
            if ext not in PHOTO_EXT:
                raise HTTPException(400, f"{ph.filename}: only image files can be attached")
            data = ph.file.read(15_000_001)
            if len(data) > 15_000_000:
                raise HTTPException(400, f"{ph.filename} is over 15 MB")
            PHOTO_DIR.mkdir(parents=True, exist_ok=True)
            name = f"{pid}-issue-{int(time.time())}-{secrets.token_hex(4)}{ext}"
            (PHOTO_DIR / name).write_bytes(data)
            names.append(name)
            blobs.append(data)
        return names, [shrink_image(b) for b in blobs[:4]]

    def _session_view(sess: dict) -> dict:
        diag = sess["diagnosis"] or {}
        for it in diag.get("issues", []):
            info = troubleshoot.ISSUES.get(it["id"], {})
            it["title"], it["tips"], it["looks_like"] = info.get("title"), info.get("tips", []), info.get("looks_like")
        return sess

    def _troubleshoot_context(pid: int) -> dict:
        """Things the suggestions can use, e.g. the speed your VFA test found smoothest."""
        prof = db.one("SELECT walls FROM profiles WHERE id = ?", (pid,))
        ctx = {"walls": wallmod.normalise((prof or {}).get("walls"))["values"]}
        for c in db.all("SELECT * FROM calibrations WHERE profile_id = ? AND test = 'vfa' ORDER BY id DESC", (pid,)):
            try:
                ctx["vfa_speed"] = calibration.compute("vfa", c["inputs"], {})["extra"]["_speed"]
                break
            except (ValueError, KeyError):
                continue
        return ctx

    class ReplanIn(BaseModel):
        issues: list[str]

    @app.post("/api/troubleshoots/{sid}/replan")
    def replan(sid: int, body: ReplanIn):
        """You untick wrong guesses (or add the right problem); the suggestions are worked out again."""
        sess = db.one("SELECT * FROM troubleshoots WHERE id = ?", (sid,))
        if not sess:
            raise HTTPException(404, "Not found")
        if sess.get("trial_profile_id") and db.one("SELECT id FROM profiles WHERE id = ?", (sess["trial_profile_id"],)):
            raise HTTPException(400, "A trial was already made from this report; delete it first or start a new report")
        p = get_profile(sess["profile_id"])
        ids = [i for i in dict.fromkeys(body.issues) if i in troubleshoot.ISSUES]
        diag = sess["diagnosis"] or {}
        old = {i["id"]: i for i in diag.get("issues", [])}
        diag["issues"] = [old.get(i) or {"id": i, "confidence": None, "evidence": "You picked this."} for i in ids]
        for i in diag["issues"]:
            for k in ("title", "tips", "looks_like"):
                i.pop(k, None)
        diag["process"] = troubleshoot.process_suggestions(ids, _troubleshoot_context(p["id"]))
        changes = troubleshoot.plan_changes(ids, p["settings"], printer_dict(p.get("printer_id")))
        db.update("troubleshoots", sid, {"diagnosis": diag, "changes": changes, "updated": time.time()})
        return _session_view(db.one("SELECT * FROM troubleshoots WHERE id = ?", (sid,)))

    @app.get("/api/issues")
    def issue_list():
        return troubleshoot.catalogue()

    @app.post("/api/profiles/{pid}/diagnose")
    def diagnose(pid: int, description: str = Form(""), issues: str = Form(""),
                 use_ai: bool = Form(True), photos: list[UploadFile] | None = File(None)):
        """Find what's wrong (AI from a photo, or your own pick) and plan setting changes."""
        p = get_profile(pid)
        manual = [i for i in (x.strip() for x in issues.split(",")) if i in troubleshoot.ISSUES]
        if not manual and not use_ai:
            raise HTTPException(400, "Pick at least one problem")
        names, blobs = _save_photos(pid, photos)
        if manual:
            diag = {"issues": [{"id": i, "confidence": None, "evidence": "You picked this."} for i in manual],
                    "summary": "", "by": "you"}
        else:
            if not blobs and not description.strip():
                raise HTTPException(400, "Add a photo or describe the problem")
            if not ai.ready():
                raise HTTPException(409, "The AI isn't running. Start it in the AI tab, or pick the problem yourself.")
            try:
                diag = troubleshoot.diagnose_with_ai(ai.chat, description, blobs, p.get("material"), p["settings"])
            except Exception as e:
                raise HTTPException(502, f"AI step failed: {e}")
            diag["by"] = "ai"
        if diag["by"] == "ai":
            diag["issues"] = troubleshoot.combine(diag["issues"], description)
        ids = [i["id"] for i in diag["issues"]]
        changes = troubleshoot.plan_changes(ids, p["settings"], printer_dict(p.get("printer_id")))
        diag["process"] = troubleshoot.process_suggestions(ids, _troubleshoot_context(pid))
        sid = db.insert("troubleshoots", {"profile_id": pid, "description": description.strip()[:1000],
                                          "photos": names, "diagnosis": diag, "changes": changes,
                                          "status": "diagnosed", "updated": time.time()})
        return _session_view(db.one("SELECT * FROM troubleshoots WHERE id = ?", (sid,)))

    @app.post("/api/troubleshoots/{sid}/trial")
    def make_trial(sid: int):
        """Copy the profile with the suggested changes, to print and compare."""
        sess = db.one("SELECT * FROM troubleshoots WHERE id = ?", (sid,))
        if not sess:
            raise HTTPException(404, "Not found")
        if not sess["changes"] and not any(x.get("key") for x in (sess["diagnosis"].get("process") or [])):
            raise HTTPException(400, "There are no setting changes to try for this problem")
        if sess.get("trial_profile_id") and db.one("SELECT id FROM profiles WHERE id = ?", (sess["trial_profile_id"],)):
            return profile_detail(sess["trial_profile_id"])
        p = get_profile(sess["profile_id"])
        settings, sources = dict(p["settings"]), dict(p["sources"])
        for c in sess["changes"]:
            settings[c["key"]] = c["new"]
            sources[c["key"]] = "manual"
        wall_changes = {x["key"]: x["number"] for x in (sess["diagnosis"].get("process") or []) if x.get("key")}
        trial_walls, _ = wallmod.apply(p.get("walls"), wall_changes, "fix") if wall_changes else (p.get("walls"), [])
        first = (sess["diagnosis"].get("issues") or [{}])[0].get("id", "fix")
        label = troubleshoot.ISSUES.get(first, {}).get("title", "fix").split(" /")[0].lower()
        now = time.time()
        tid = db.insert("profiles", {
            "filament_id": p["filament_id"], "printer_id": p["printer_id"], "trial_of": p["id"],
            "name": f"{p['name']} (trial: {label})", "material": p["material"], "inherits": p["inherits"],
            "settings": settings, "sources": sources, "walls": wallmod.normalise(trial_walls),
            "notes": [f"Trial copy of '{p['name']}' to fix: {label}. Print with it, then say if it's better."],
            "created": now, "updated": now,
        })
        db.save_profile_version(tid, "Trial created: " + ", ".join(
            [f"{c['key']} {c['old']} -> {c['new']}" for c in sess["changes"]] +
            [f"{k} -> {v}" for k, v in wall_changes.items()]))
        db.update("troubleshoots", sid, {"trial_profile_id": tid, "status": "trial", "updated": now})
        return profile_detail(tid)

    class TrialResult(BaseModel):
        result: str  # better | not_better | keep

    @app.post("/api/profiles/{tid}/trial/result")
    def trial_result(tid: int, body: TrialResult):
        """better: copy the changes into the original (proven in a print) and remove the trial.
        not_better: remove the trial. keep: turn the trial into a normal profile."""
        t = get_profile(tid)
        if not t.get("trial_of"):
            raise HTTPException(400, "That isn't a trial profile")
        sess = db.one("SELECT * FROM troubleshoots WHERE trial_profile_id = ? ORDER BY id DESC LIMIT 1", (tid,))
        orig = db.one("SELECT * FROM profiles WHERE id = ?", (t["trial_of"],))
        now = time.time()
        if body.result == "better":
            if not orig:
                raise HTTPException(400, "The original profile was deleted; choose 'keep' instead")
            settings, sources = dict(orig["settings"]), dict(orig["sources"])
            keys = [c["key"] for c in (sess or {}).get("changes", [])] or \
                   [k for k, v in t["settings"].items() if orig["settings"].get(k) != v]
            for k in keys:
                if k in t["settings"]:
                    settings[k] = t["settings"][k]
                    sources[k] = "tested"
            wall_keys = [x["key"] for x in ((sess or {}).get("diagnosis") or {}).get("process", []) if x.get("key")]
            tw = wallmod.normalise(t.get("walls"))["values"]
            if wall_keys:
                ow, _ = wallmod.apply(orig.get("walls"), {k: tw[k] for k in wall_keys if k in tw}, "tested")
                db.update("profiles", orig["id"], {"walls": ow})
            db.set_profile_settings(orig["id"], settings, sources, "Fix confirmed in a print: " + ", ".join(keys + wall_keys))
            db.delete("profiles", tid)
            if sess:
                db.update("troubleshoots", sess["id"], {"status": "fixed", "updated": now})
            return profile_detail(orig["id"])
        if body.result == "not_better":
            db.delete("profiles", tid)
            if sess:
                db.update("troubleshoots", sess["id"], {"status": "not_better", "updated": now})
            return profile_detail(orig["id"]) if orig else {"ok": True}
        if body.result == "keep":
            db.update("profiles", tid, {"trial_of": None, "name": t["name"].replace(" (trial: ", " (").strip(),
                                        "updated": now})
            if sess:
                db.update("troubleshoots", sess["id"], {"status": "kept", "updated": now})
            return profile_detail(tid)
        raise HTTPException(400, "result must be better, not_better or keep")

    @app.post("/api/profiles/{pid}/rebuild")
    def rebuild_profile(pid: int):
        """Recompute from material/spec/printer, keeping manual, calibrated and looked-up values."""
        p = get_profile(pid)
        f = db.one("SELECT * FROM filaments WHERE id = ?", (p["filament_id"],)) if p.get("filament_id") else None
        material = (f or {}).get("material") or p.get("material")
        if material not in materials.MATERIALS:
            raise HTTPException(400, "This profile has no known material to rebuild from")
        built = tuning.build(
            material, spec=_spec_with_diameter(f or {}), printer=printer_dict(p.get("printer_id")),
            vendor=(f or {}).get("brand"), colour=(f or {}).get("colour_hex"),
            cost_per_kg=_cost_per_kg(f or {}),
        )
        settings, sources = built["settings"], built["sources"]
        for k, src in p["sources"].items():
            if (src in ("manual", "calibrated", "tested", "imported") or str(src).startswith("community")) and k in p["settings"]:
                settings[k] = p["settings"][k]
                sources[k] = src
        db.update("profiles", pid, {"notes": built["notes"]})
        db.set_profile_settings(pid, settings, sources, "Rebuilt from printer/spec")
        return profile_detail(pid)

    @app.post("/api/profiles/{pid}/restore/{vid}")
    def restore_version(pid: int, vid: int):
        v = db.one("SELECT * FROM profile_versions WHERE id = ? AND profile_id = ?", (vid, pid))
        if not v:
            raise HTTPException(404, "Version not found")
        db.set_profile_settings(pid, v["settings"], v["sources"], f"Restored version #{vid}")
        return profile_detail(pid)

    @app.post("/api/profiles/{pid}/duplicate")
    def duplicate_profile(pid: int):
        p = get_profile(pid)
        now = time.time()
        new_id = db.insert("profiles", {
            "filament_id": p["filament_id"], "printer_id": p["printer_id"],
            "name": p["name"] + " (copy)", "material": p["material"], "inherits": p["inherits"],
            "settings": p["settings"], "sources": p["sources"], "notes": p["notes"],
            "walls": wallmod.normalise(p.get("walls")),
            "created": now, "updated": now,
        })
        db.save_profile_version(new_id, f"Copied from profile #{pid}")
        note = auto_add(new_id)
        out = profile_detail(new_id)
        if note:
            out["orca_added"] = note
        return out

    @app.delete("/api/profiles/{pid}")
    def delete_profile(pid: int):
        db.delete("profiles", pid)
        for pr in db.all("SELECT * FROM printers"):  # it can't be loaded anywhere any more
            loaded = pr["data"].get("loaded") or {}
            keep = {n: v for n, v in loaded.items() if not (v and v.get("profile_id") == pid)}
            if keep != loaded:
                pr["data"]["loaded"] = keep
                db.update("printers", pr["id"], {"data": pr["data"]})
        return {"ok": True}

    # ----------------------------------------------------------------- export
    @app.get("/api/profiles/{pid}/preview")
    def preview_export(pid: int):
        return preset_for(get_profile(pid))

    @app.get("/api/profiles/{pid}/export")
    def export_profile(pid: int):
        p = get_profile(pid)
        preset = preset_for(p)
        content = json.dumps(preset, indent=4)
        db.insert("exports", {"profile_id": pid, "preset_name": p["name"],
                              "content": content, "target": "download"})
        fname = orca.safe_filename(p["name"]) + ".json"
        return Response(content, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    class InstallIn(BaseModel):
        target_dir: str
        # which presets: "standard", "high_flow" or "both". Exactly those end up in Orca (the other one is
        # removed). Left out: the normal one, plus the High flow one if you have high-flow toolheads.
        which: str | None = None

    def _orca_copies(p: dict) -> list[dict]:
        return orca.find_copies(orca.name_variants(p["name"], orca_group()))

    def _hf_copies(p: dict, old_only: bool = False) -> list[dict]:
        """This profile's High flow presets for high-flow toolheads, wherever they are in Orca.
        old_only: just the ones named the old way ("<name> (HF) @printer")."""
        names = set()
        for in_bundle in (False, True):
            new = preset_for(p, in_bundle=in_bundle, nozzle=nozzles.HIGH_FLOW)["name"]
            plain = new[len(nozzles.PREFIX):]
            head, at, printer = plain.rpartition(" @")
            names.add((f"{head}{nozzles.SUFFIX}{at}{printer}" if at else plain + nozzles.SUFFIX).lower())
            if not old_only:
                names.add(new.lower())
        return orca.find_copies(names)

    def drop_old_hf(p: dict) -> None:
        """Remove High flow presets an older Orbit named "<name> (HF) @printer" (backed up first)."""
        for c in _hf_copies(p, old_only=True):
            _snapshot_file(c["path"], c["name"])
            orca.remove_copy(Path(c["path"]))

    def any_high_flow() -> bool:
        return any(nozzles.normalise(t) == nozzles.HIGH_FLOW
                   for pr in db.all("SELECT * FROM printers") for t in (pr["data"].get("nozzles") or {}).values())

    def _snapshot_file(path: str, name: str) -> None:
        """Keep a copy in Orca snapshots before the app changes or removes an Orca file."""
        try:
            content = Path(path).read_text(encoding="utf-8")
        except OSError:
            return
        last = db.one("SELECT content FROM orca_snapshots WHERE path = ? ORDER BY id DESC LIMIT 1", (path,))
        if not last or last["content"] != content:
            db.insert("orca_snapshots", {"path": path, "name": name, "content": content})
            db.prune_snapshots()

    @app.get("/api/profiles/{pid}/orca-status")
    def orca_status(pid: int):
        """Is this profile in Orca, and is that copy the same as the profile now?"""
        p = get_profile(pid)
        bundle = in_bundle_mode()
        want = preset_for(p, in_bundle=bundle)
        bid = bundle_for(p)[0] if bundle else None
        home = lambda c: (c["kind"] == "bundle" and Path(c["path"]).parent.parent.name == bid) if bundle else c["kind"] == "user"
        copies = [{"path": c["path"], "name": c["name"], "kind": c["kind"], "account": c["account"],
                   "up_to_date": c["content"] == want and home(c)} for c in _orca_copies(p)]
        # only the Orca account in use counts: copies in your other Orca accounts don't show up in Orca
        active = orca.active_user_dir()
        counted = [c for c in copies if not active or c["account"] == active.parent.name]
        want_hf = preset_for(p, in_bundle=bundle, nozzle=nozzles.HIGH_FLOW)
        hf = [c for c in _hf_copies(p) if not active or c["account"] == active.parent.name]
        hf_ok = len(hf) == 1 and hf[0]["content"] == want_hf and home(hf[0])
        up = any(c["up_to_date"] for c in counted) and len(counted) == 1
        kinds = ([nozzles.STANDARD] if counted else []) + ([nozzles.HIGH_FLOW] if hf else [])
        return {"copies": counted, "installed": bool(counted), "up_to_date": up,
                "hf_copies": len(hf), "hf_up_to_date": hf_ok, "kinds": kinds,
                # everything of this profile that's in Orca is current (whichever presets those are)
                "all_up_to_date": bool(kinds) and (up or not counted) and (hf_ok or not hf),
                "any_high_flow": any_high_flow(), "has_standard_toolheads": has_standard_toolheads(),
                "orca_running": orca.orca_running(), "in_bundle": bundle}

    def has_standard_toolheads() -> bool:
        """Is any toolhead a standard hotend? (Toolheads are standard unless set to High flow.)"""
        for pr in db.all("SELECT * FROM printers"):
            noz = pr["data"].get("nozzles") or {}
            if any(nozzles.normalise(noz.get(str(i))) != nozzles.HIGH_FLOW
                   for i in range(1, int(pr["data"].get("toolheads") or 1) + 1)):
                return True
        return False

    @app.post("/api/profiles/{pid}/install")
    def install_profile(pid: int, body: InstallIn):
        """Install (or update) this profile in Orca, keeping exactly one copy there.

        Older copies of the same profile (e.g. under its name before the group
        prefix, or from an imported bundle) are backed up to the Orca snapshots
        and removed, so it never shows up twice.
        """
        allowed = {str(d) for d in orca.install_dirs()}
        if body.target_dir not in allowed:
            raise HTTPException(400, "That folder isn't an OrcaSlicer user filament folder.")
        p = get_profile(pid)
        bundle = in_bundle_mode()
        account_dir = Path(body.target_dir).parent
        if bundle:  # Orbit's own bundle: Orca shows it as a sub-menu, names exactly as here
            bid, bname = bundle_for(p)
            dest = account_dir / "_local" / bid / "filament"
            write = lambda pr: orca.write_local_bundle([pr], bname, account_dir, bid=bid) and dest / (orca.safe_filename(pr["name"]) + ".json")
        else:
            dest = Path(body.target_dir)
            write = lambda pr: orca.install(pr, dest)
        preset = preset_for(p, in_bundle=bundle)
        target = dest / (orca.safe_filename(preset["name"]) + ".json")
        account = account_dir.name
        copies = [c for c in _orca_copies(p) if c["account"] == account]  # other Orca accounts are left alone
        which = (body.which or "").strip().lower() or None
        if which not in (None, "standard", "high_flow", "both"):
            raise HTTPException(400, "Pick standard, high_flow or both.")
        want_std = which in (None, "standard", "both")
        want_hf = which in ("high_flow", "both") or (which is None and any_high_flow())
        hf_note = ""
        if which == "standard":  # just the normal one: its High flow preset comes out (backed up)
            for c in _hf_copies(p):
                if c["account"] == account:
                    _snapshot_file(c["path"], c["name"])
                    orca.remove_copy(Path(c["path"]))
                    hf_note = " Removed its High flow preset."
        if want_hf:  # its HF preset goes in too, ready to pick for a high-flow toolhead
            hf_preset = preset_for(p, in_bundle=bundle, nozzle=nozzles.HIGH_FLOW)
            hf_file = dest / (orca.safe_filename(hf_preset["name"]) + ".json")
            try:
                same = json.loads(hf_file.read_text(encoding="utf-8")) == hf_preset
            except (OSError, ValueError):
                same = False
            if not same:
                drop_old_hf(p)
                for c in _hf_copies(p):  # the HF preset lives in one place too
                    if c["account"] == account and Path(c["path"]) != hf_file:
                        _snapshot_file(c["path"], c["name"])
                        orca.remove_copy(Path(c["path"]))
                write(hf_preset)
                hf_note = f" Also added {hf_preset['name']} for your high-flow toolheads."
        if not want_std:  # just the High flow one: the normal one comes out (backed up)
            for c in copies:
                _snapshot_file(c["path"], c["name"])
                orca.remove_copy(Path(c["path"]))
            hf_name = preset_for(p, in_bundle=bundle, nozzle=nozzles.HIGH_FLOW)["name"]
            msg = (f"Added {hf_name}." if hf_note else f"{hf_name} is already in Orca and up to date.") + \
                (f" Removed the normal preset." if copies else "") + \
                (f" It's under Bundle presets › {bundle_for(p)[1]}." if bundle else "") + \
                orca_seen_note(bundle)
            return {"path": str(dest / (orca.safe_filename(hf_name) + ".json")), "status": "installed" if hf_note else "up_to_date",
                    "removed": [{"name": c["name"], "kind": c["kind"], "path": c["path"]} for c in copies], "message": msg}
        if len(copies) == 1 and Path(copies[0]["path"]) == target and copies[0]["content"] == preset:
            return {"path": str(target), "status": "updated" if hf_note else "up_to_date", "removed": [],
                    "message": hf_note.strip() if hf_note else "Already in Orca and up to date. Nothing to do."}
        removed = []
        for c in copies:
            _snapshot_file(c["path"], c["name"])
            if Path(c["path"]) != target:
                orca.remove_copy(Path(c["path"]))
                removed.append({"name": c["name"], "kind": c["kind"], "path": c["path"]})
        updated = target.exists()
        path = write(preset)
        db.insert("exports", {"profile_id": pid, "preset_name": p["name"],
                              "content": json.dumps(preset, indent=4), "target": str(path)})
        msg = ("Updated in Orca." if updated else "Installed.") + \
            (f" It's under Bundle presets › {bundle_for(p)[1]}." if bundle else "") + hf_note + \
            (f" Removed {len(removed)} older cop{'y' if len(removed) == 1 else 'ies'}." if removed else "") + \
            orca_seen_note(bundle)
        return {"path": str(path), "status": "updated" if updated else "installed", "removed": removed, "message": msg}

    def fill_missing_plates() -> list[int]:
        """Profiles made before Orbit knew every bed plate get starting values for the rest (once),
        and their presets in Orca are rewritten when "keep them up to date" is on."""
        done = []
        for p in db.all("SELECT id, settings, sources FROM profiles"):
            settings, sources = dict(p["settings"]), dict(p["sources"])
            added = materials.fill_plates(settings)
            if not added:
                continue
            sources.update({k: "baseline" for k in added})
            db.update("profiles", p["id"], {"settings": settings, "sources": sources})
            done.append(p["id"])
        if done and orca_group().get("auto_add"):
            for pid in done:
                try:
                    sync_orca(pid)
                except Exception:  # noqa: BLE001 - Orca's folder may be busy; "Update in Orca" still works
                    pass
        return done

    app.state.fill_missing_plates = lambda: fill_missing_plates()

    def orca_seen_note(bundle: bool) -> str:
        """When you'll see a change in Orca."""
        if bundle and plugin_live():
            return " Orca shows it in a moment."
        return " Restart OrcaSlicer to see it." if orca.orca_running() else " It shows up next time you open Orca."

    def sync_orca(pid: int) -> bool:
        """Rewrite this profile's presets that are in Orca (normal, HF or both) if they're out of date."""
        p = db.one("SELECT id, trial_of FROM profiles WHERE id = ?", (pid,))
        dirs = orca.install_dirs()
        if not p or p["trial_of"] or not dirs:
            return False
        st = orca_status(pid)
        kinds = st["kinds"]
        if not kinds or st["all_up_to_date"]:
            return False
        which = "both" if len(kinds) == 2 else kinds[0]
        moving = _misplaced(get_profile(pid))  # e.g. its material changed: another sub-menu
        install_profile(pid, InstallIn(target_dir=str(dirs[0]), which=which))
        if moving:
            try:
                orca.remove_empty_orbit_bundles(keep="")  # e.g. no PLA left: no empty PLA sub-menu
            except OSError:
                pass
        if moving and not orca.orca_running():  # filament slots that used it follow it
            fresh = get_profile(pid)
            renames = {(f"_local/{c['bid']}/{c['name']}" if c["bid"] else c["name"]): slot_name(fresh, c["nozzle"])
                       for c in moving}
            try:
                orca_link.rename_in_slots(renames)
            except (OSError, ValueError):
                pass
        return True

    @app.post("/api/profiles/{pid}/uninstall")
    def uninstall_profile(pid: int):
        """Remove this profile from Orca (every copy). Each file is backed up to the Orca snapshots first."""
        p = get_profile(pid)
        removed = []
        for c in _orca_copies(p) + _hf_copies(p):
            _snapshot_file(c["path"], c["name"])
            orca.remove_copy(Path(c["path"]))
            removed.append({"name": c["name"], "kind": c["kind"], "path": c["path"]})
        if not removed:
            return {"removed": [], "message": "It isn't in Orca."}
        db.insert("exports", {"profile_id": pid, "preset_name": p["name"], "content": "",
                              "target": "removed from Orca"})
        return {"removed": removed, "message": f"Removed from Orca ({len(removed)} file{'s' if len(removed) > 1 else ''}; "
                "backed up in Orca snapshots)." + (" Restart OrcaSlicer." if orca.orca_running() else "")}

    @app.get("/api/export-bundle")
    def export_bundle():
        """All profiles as one Orca bundle, shown under your group name in Orca."""
        profiles = db.all("SELECT * FROM profiles ORDER BY name")
        if not profiles:
            raise HTTPException(400, "There are no profiles to export yet")
        name = orca_group().get("name", "").strip() or "Orbit"
        data = orca.make_bundle([preset_for(p, in_bundle=True) for p in profiles], name)
        for p in profiles:
            db.insert("exports", {"profile_id": p["id"], "preset_name": p["name"],
                                  "content": json.dumps(preset_for(p, in_bundle=True)), "target": f"bundle {name}"})
        fname = orca.safe_filename(name) + orca.BUNDLE_EXT
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    # -------------------------------------------------------------- QR swatch
    def qr_settings() -> dict:
        return {"base_url": swatch.DEFAULT_BASE_URL, **(db.get_setting("qr") or {})}

    QR_CODES = ("short", "full")

    def qr_link(p: dict, code: str = "short") -> str:
        if code == "short":
            return swatch.link(qr_settings()["base_url"], swatch.encode_short(
                p["name"], p.get("material") or p["settings"].get("filament_type"),
                p["settings"].get("default_filament_colour")))
        preset = preset_for(p, in_bundle=True)
        values = {k: preset[k][0] for k in orca.QR_FIELDS_V1 if k in preset}
        group = orca_group()
        payload = swatch.encode(
            p["name"], group["name"].strip() if group.get("prefix_names") else "",
            preset.get("inherits", ""), (preset.get("compatible_printers") or [""])[0],
            values, p.get("sources") or {})
        return swatch.link(qr_settings()["base_url"], payload)

    class QRSettingsIn(BaseModel):
        base_url: str

    @app.get("/api/settings/qr")
    def get_qr_settings():
        return qr_settings()

    @app.put("/api/settings/qr")
    def set_qr_settings(body: QRSettingsIn):
        url = body.base_url.strip()
        if not re.fullmatch(r"https?://[^\s#]+", url):
            raise HTTPException(400, "Enter a full web address starting with https://")
        db.set_setting("qr", {"base_url": url})
        return qr_settings()

    @app.get("/api/profiles/{pid}/qr")
    def profile_qr(pid: int, size: float = 60, code: str = "full"):
        if code not in QR_CODES:
            raise HTTPException(400, "code must be short or full")
        url = qr_link(get_profile(pid), code)
        try:
            matrix = swatch.qr_matrix(url)
        except ValueError:
            raise HTTPException(400, "Too much data for a QR code")
        n = len(matrix)
        used = swatch.plate_size(n, size)
        return {"url": url, "chars": len(url), "modules": n, "svg": swatch.qr_svg(url),
                "label": swatch.label_text(get_profile(pid)["name"]),
                "size_mm": used, "min_size_mm": swatch.plate_size(n, 0), "min_module_mm": swatch.MIN_MODULE_MM,
                "module_mm": round(used / (n + 2 * swatch.QUIET), 2)}

    @app.get("/api/profiles/{pid}/swatch.3mf")
    def profile_swatch(pid: int, style: str = "two_colour", size: float = 60, thickness: float = 5,
                       label: str | None = None, code: str = "full"):
        if code not in QR_CODES:
            raise HTTPException(400, "code must be short or full")
        if style not in ("two_colour", "hollow"):
            raise HTTPException(400, "style must be two_colour or hollow")
        if not (30 <= size <= 250 and 2 <= thickness <= 15):
            raise HTTPException(400, "Size must be 30-250 mm and thickness 2-15 mm")
        p = get_profile(pid)
        text = swatch.label_text(p["name"]) if label is None else label[:80]
        parts, _cell = swatch.build_parts(swatch.qr_matrix(qr_link(p, code)), size, thickness, style, text)
        data = swatch.to_3mf(parts, f"{p['name']} QR swatch")
        fname = orca.safe_filename(f"{p['name']} QR swatch") + ".3mf"
        return Response(data, media_type="model/3mf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    @app.get("/api/export-all")
    def export_all():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            used: set[str] = set()
            for p in db.all("SELECT * FROM profiles ORDER BY id"):
                base = orca.safe_filename(p["name"])
                fname, n = base + ".json", 2
                while fname.lower() in used:
                    fname, n = f"{base} ({n}).json", n + 1
                used.add(fname.lower())
                z.writestr(fname, json.dumps(preset_for(p), indent=4))
        stamp = time.strftime("%Y%m%d")
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="filament-presets-{stamp}.zip"'})

    # ------------------------------------------------------------ calibration
    class CalPreview(BaseModel):
        test: str
        inputs: dict = {}
        nozzle: str = "standard"

    @app.post("/api/profiles/{pid}/calibrations/read-photo")
    def read_cal_photo(pid: int, test: str = Form(...), photos: list[UploadFile] = File(...)):
        """Have the AI pick the best block/pattern on a photo of the test print (a suggestion to check)."""
        get_profile(pid)
        if test not in cal_photo.READABLE:
            raise HTTPException(400, "This test is measured with calipers; a photo can't give the height")
        if not ai.ready():
            raise HTTPException(409, "The AI isn't ready yet. Set it up in the AI tab first.")
        blobs = []
        for ph in photos[:3]:
            if Path(ph.filename or "").suffix.lower() not in PHOTO_EXT:
                raise HTTPException(400, f"{ph.filename}: only photos can be read")
            data = ph.file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(400, f"{ph.filename} is over 20 MB")
            blobs.append(shrink_image(data))
        try:
            return cal_photo.read(ai.chat, test, blobs)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"AI step failed: {e}")

    @app.post("/api/profiles/{pid}/calibrations/preview")
    def calibration_preview(pid: int, body: CalPreview):
        p = get_profile(pid)
        try:
            current = nozzles.effective(p, hf_rated(p)) if nozzles.normalise(body.nozzle) == nozzles.HIGH_FLOW \
                else p["settings"]
            return calibration.compute(body.test, body.inputs, current)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/profiles/{pid}/calibrations")
    async def calibration_save(
        pid: int,
        test: str = Form(...),
        inputs: str = Form("{}"),
        notes: str = Form(""),
        apply: bool = Form(True),
        nozzle: str = Form("standard"),
        photos: list[UploadFile] | None = File(None),
    ):
        p = get_profile(pid)
        hf = nozzles.normalise(nozzle) == nozzles.HIGH_FLOW
        try:
            inp = json.loads(inputs or "{}")
            res = calibration.compute(test, inp, nozzles.effective(p, hf_rated(p)) if hf else p["settings"])
        except (ValueError, json.JSONDecodeError) as e:
            raise HTTPException(400, str(e))

        saved_photos = []
        for ph in photos or []:
            if not ph.filename:
                continue
            ext = Path(ph.filename).suffix.lower()
            if ext not in PHOTO_EXT:
                raise HTTPException(400, f"{ph.filename}: only image files can be attached")
            data = await ph.read()
            if len(data) > 15_000_000:
                raise HTTPException(400, f"{ph.filename} is over 15 MB")
            PHOTO_DIR.mkdir(parents=True, exist_ok=True)
            name = f"{pid}-{int(time.time())}-{secrets.token_hex(4)}{ext}"
            (PHOTO_DIR / name).write_bytes(data)
            saved_photos.append(name)

        do_apply = apply and res["setting"] and res["new"] is not None
        if hf:
            inp = {**inp, "nozzle": nozzles.HIGH_FLOW}
        if do_apply and hf:
            # a test printed on a high-flow toolhead: its result is this profile's High flow value
            vals = {res["setting"]: res["new"], **{k: v for k, v in res["extra"].items() if not k.startswith("_")}}
            inp["_hf_before"] = set_high_flow(pid, vals, "calibrated")
            inp["_hf_after"] = vals
            fresh = get_profile(pid)
            for other in linked_to(pid):
                changed = copy_calibrated(fresh, other, list(vals),
                                          f"High flow calibration from linked {p['name']}", nozzles.HIGH_FLOW)
                if changed:
                    db.insert("calibrations", {
                        "profile_id": other, "test": test, "inputs": {"nozzle": nozzles.HIGH_FLOW},
                        "setting": res["setting"], "old_value": None, "new_value": str(res["new"]),
                        "applied": 1, "notes": f"From the linked profile {p['name']}", "photos": []})
            if test == "max_flow" and p.get("printer_id"):
                pr = db.one("SELECT * FROM printers WHERE id = ?", (p["printer_id"],))
                measured = res["extra"].get("_measured")
                cur = pr["data"].get("hf_max_flow")
                if measured and (not cur or measured > cur):
                    pr["data"]["hf_max_flow"] = measured
                    db.update("printers", pr["id"], {"data": pr["data"]})
        elif do_apply:
            settings, sources = dict(p["settings"]), dict(p["sources"])
            settings[res["setting"]] = res["new"]
            sources[res["setting"]] = "calibrated"
            for k, v in res["extra"].items():
                if not k.startswith("_"):
                    settings[k] = v
                    sources[k] = "calibrated"
            db.set_profile_settings(pid, settings, sources,
                                    f"Calibration: {calibration.TESTS[test]['title']}")
            # linked profiles (e.g. four woods that print alike) get the same calibrated values
            keys = [res["setting"]] + [k for k in res["extra"] if not k.startswith("_")]
            fresh = get_profile(pid)
            for other in linked_to(pid):
                changed = copy_calibrated(fresh, other, keys,
                                          f"Calibration from linked {p['name']}: {calibration.TESTS[test]['title']}")
                if changed:
                    db.insert("calibrations", {
                        "profile_id": other, "test": test, "inputs": inp, "setting": res["setting"],
                        "old_value": None, "new_value": None if res["new"] is None else str(res["new"]),
                        "applied": 1, "notes": f"From the linked profile {p['name']}", "photos": []})
            if test == "max_flow" and p.get("printer_id"):
                pr = db.one("SELECT * FROM printers WHERE id = ?", (p["printer_id"],))
                measured = res["extra"].get("_measured")
                cur = pr["data"].get("hotend_max_flow")
                if measured and (not cur or measured > cur):
                    pr["data"]["hotend_max_flow"] = measured
                    db.update("printers", pr["id"], {"data": pr["data"]})

        # VFA: the smoothest speed becomes this filament's outer wall speed (unless "not sure").
        if test == "vfa" and apply and res["extra"].get("_speed") and not hf:
            w, changed = wallmod.apply(p.get("walls"), {"outer_wall_speed": res["extra"]["_speed"]}, "vfa")
            if changed:
                db.update("profiles", pid, {"walls": w})
                db.save_profile_version(pid, f"Walls: outer wall speed {w['values']['outer_wall_speed']} mm/s from VFA test")

        db.insert("calibrations", {
            "profile_id": pid, "test": test, "inputs": inp,
            "setting": res["setting"],
            "old_value": None if res["old"] is None else str(res["old"]),
            "new_value": None if res["new"] is None else str(res["new"]),
            "applied": 1 if do_apply else 0, "notes": notes, "photos": saved_photos,
        })
        return profile_detail(pid)

    @app.delete("/api/calibrations/{cid}")
    def delete_calibration(cid: int, undo: bool = False):
        """Remove a calibration log entry, optionally undoing what it changed.

        Undo restores only the settings that calibration changed, and only
        where you haven't changed them again since.
        """
        c = db.one("SELECT * FROM calibrations WHERE id = ?", (cid,))
        if not c:
            raise HTTPException(404, "Calibration entry not found")
        reverted, kept = [], []
        hf_after = (c["inputs"] or {}).get("_hf_after") if isinstance(c["inputs"], dict) else None
        if undo and c["applied"] and hf_after is not None:
            p = get_profile(c["profile_id"])
            now = (p.get("high_flow") or {}).get("settings") or {}
            before = c["inputs"].get("_hf_before") or {}
            back = {}
            for k, v in hf_after.items():
                if now.get(k) != v:
                    kept.append(k)
                else:
                    back[k] = before.get(k)
                    reverted.append(k)
            if back:  # a value that was an estimate before (None) goes back to being an estimate
                set_high_flow(p["id"], back, "calibrated")
        elif undo and c["applied"]:
            pid = c["profile_id"]
            # The version saved by this calibration, and the one just before it.
            after = db.one("""SELECT * FROM profile_versions WHERE profile_id = ? AND reason LIKE 'Calibration:%'
                              AND created <= ? ORDER BY id DESC LIMIT 1""", (pid, c["created"]))
            before = after and db.one("SELECT * FROM profile_versions WHERE profile_id = ? AND id < ? "
                                      "ORDER BY id DESC LIMIT 1", (pid, after["id"]))
            if after and before:
                p = get_profile(pid)
                settings, sources = dict(p["settings"]), dict(p["sources"])
                changed = {k for k in set(after["settings"]) | set(before["settings"])
                           if after["settings"].get(k) != before["settings"].get(k)}
                for k in sorted(changed):
                    if settings.get(k) != after["settings"].get(k):
                        kept.append(k)  # edited again since; leave it alone
                        continue
                    if k in before["settings"]:
                        settings[k] = before["settings"][k]
                        sources[k] = before["sources"].get(k, "baseline")
                    else:
                        settings.pop(k, None)
                        sources.pop(k, None)
                    reverted.append(k)
                if reverted:
                    title = calibration.TESTS.get(c["test"], {}).get("title", c["test"])
                    db.set_profile_settings(pid, settings, sources, f"Undid calibration: {title}")
        for ph in c["photos"] or []:
            path = (PHOTO_DIR / ph).resolve()
            if path.parent == PHOTO_DIR.resolve():
                path.unlink(missing_ok=True)
        db.delete("calibrations", cid)
        return {"ok": True, "reverted": reverted, "kept": kept}

    @app.get("/photos/{name}")
    def photo(name: str):
        path = (PHOTO_DIR / name).resolve()
        if path.parent != PHOTO_DIR.resolve() or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path)

    # ------------------------------------------------- Orca backup / import
    @app.get("/api/orca/scan")
    def orca_scan():
        return {"presets": orca.scan(),
                "snapshots": db.all("SELECT id, path, name, created FROM orca_snapshots ORDER BY id DESC LIMIT 500")}

    @app.post("/api/orca/snapshot")
    def orca_snapshot():
        n = 0
        for item in orca.scan():
            try:
                content = Path(item["path"]).read_text(encoding="utf-8")
            except OSError:
                continue
            last = db.one("SELECT content FROM orca_snapshots WHERE path = ? ORDER BY id DESC LIMIT 1",
                          (item["path"],))
            if last and last["content"] == content:
                continue
            db.insert("orca_snapshots", {"path": item["path"], "name": item["name"], "content": content})
            n += 1
        db.prune_snapshots()
        return {"saved": n}

    @app.get("/api/orca/snapshots/{sid}")
    def orca_snapshot_file(sid: int):
        s = db.one("SELECT * FROM orca_snapshots WHERE id = ?", (sid,))
        if not s:
            raise HTTPException(404)
        fname = orca.safe_filename(s["name"] or "preset") + ".json"
        return Response(s["content"], media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    def _filament_for_preset(data: dict):
        """The filament log entry for an Orca filament preset: an existing one with the same brand,
        name and colour, or a new one. Returns (filament id, is new, parsed preset, info, material)."""
        if not isinstance(data, dict) or data.get("type", "filament") != "filament":
            raise HTTPException(400, "That file isn't an OrcaSlicer filament preset")
        group = orca_group()
        parsed = orca.from_preset(data)
        if not parsed["settings"]:
            raise HTTPException(400, "That preset has no settings in it")
        info = orca.filament_from_preset(parsed["name"], parsed["settings"], group)
        # material: the name is often more specific than filament_type ("PLA Silk")
        ftype = parsed["material"]
        mat = ai_extract.guess_material(f"{info['name']} {ftype or ''}") or ftype
        if mat not in materials.MATERIALS:
            mat = next((m for m in materials.MATERIALS if mat and m.upper() == str(mat).upper()), mat)
        f = db.one("SELECT * FROM filaments WHERE lower(coalesce(brand,'')) = ? AND lower(name) = ? "
                   "AND lower(coalesce(colour_name,'')) = ?",
                   ((info["brand"] or "").lower(), info["name"].lower(), (info["colour_name"] or "").lower()))
        if f:
            return f["id"], False, parsed, info, mat
        fid = db.insert("filaments", {
            "brand": info["brand"], "name": info["name"], "material": mat if mat in materials.MATERIALS else "PLA",
            "colour_name": info["colour_name"], "colour_hex": info["colour_hex"],
            "diameter": info["diameter"], "price": info["price"], "weight_g": info["weight_g"],
            "spec": info["spec"], "notes": "Imported from an OrcaSlicer preset.",
        })
        return fid, True, parsed, info, mat

    def _import_preset(data: dict, printer_id: int | None, name_override: str | None = None) -> dict:
        """Import an Orca filament preset as a filament (log entry) + profile.

        Re-importing a preset whose profile already exists updates that profile
        (with a new history version) instead of making a duplicate.
        """
        fid, new_filament, parsed, info, mat = _filament_for_preset(data)
        group = orca_group()
        profile_name = name_override or orca.strip_group(parsed["name"], group)

        # printer: "@Snapmaker U1" in the name, or the preset's compatible printers
        if printer_id is None:
            hints = [info["printer_hint"], *(data.get("compatible_printers") or [])]
            for pr in db.all("SELECT * FROM printers ORDER BY id"):
                names = [pr["name"].lower(), str(pr["data"].get("orca_printer") or "").lower()]
                if any(h and any(n.startswith(h.lower()) or h.lower().startswith(n.split(" (")[0])
                                 for n in names if n) for h in hints):
                    printer_id = pr["id"]
                    break

        settings = parsed["settings"]
        if group.get("as_vendor") and settings.get("filament_vendor") == group.get("name") and info["brand"]:
            settings["filament_vendor"] = info["brand"]  # keep the real brand inside the app
        now = time.time()
        existing = db.one("SELECT * FROM profiles WHERE lower(name) = ? ORDER BY id LIMIT 1", (profile_name.lower(),))
        if existing:
            pid = existing["id"]
            sources = dict(existing["sources"])
            tagged = parsed["sources"]
            changed = [k for k, v in settings.items() if existing["settings"].get(k) != v]
            for k in changed:
                sources[k] = tagged.get(k, "imported")
            for k, src in tagged.items():  # a newer calibration recorded in the file
                if src in ("calibrated", "tested") and sources.get(k) not in ("calibrated", "tested") \
                        and existing["settings"].get(k) == settings.get(k):
                    sources[k] = src
                    changed.append(k)
            merged = {**existing["settings"], **settings}
            imported_walls = wallmod.read_tag(parsed.get("notes", ""))
            if imported_walls["values"] and not wallmod.normalise(existing.get("walls"))["values"]:
                db.update("profiles", pid, {"walls": imported_walls})
            db.update("profiles", pid, {"filament_id": existing["filament_id"] or fid,
                                        "printer_id": existing["printer_id"] or printer_id, "updated": now})
            db.set_profile_settings(pid, merged, sources,
                                    "Re-imported from Orca" + (f": {', '.join(changed)}" if changed else " (no changes)"))
        else:
            changed = list(settings)
            pid = db.insert("profiles", {
                "filament_id": fid, "printer_id": printer_id,
                "name": profile_name, "material": mat, "inherits": parsed["inherits"],
                "settings": settings, "sources": {k: parsed["sources"].get(k, "imported") for k in settings},
                "walls": wallmod.read_tag(parsed.get("notes", "")),
                "notes": [f"Imported from OrcaSlicer. Anything not in the file comes from its parent preset "
                          f"('{parsed['inherits'] or 'none'}') in Orca."],
                "created": now, "updated": now,
            })
            db.save_profile_version(pid, "Imported from Orca")
        return {"profile_id": pid, "filament_id": fid, "new_filament": new_filament,
                "new_profile": not existing, "changed": changed if existing else [], "name": profile_name}

    class ImportPath(BaseModel):
        path: str
        printer_id: int | None = None

    @app.post("/api/orca/import-path")
    def orca_import_path(body: ImportPath):
        allowed = {p["path"] for p in orca.scan()}
        if body.path not in allowed:
            raise HTTPException(400, "Not a preset in Orca's user folder")
        data = json.loads(Path(body.path).read_text(encoding="utf-8"))
        r = _import_preset(data, body.printer_id)
        return {**profile_detail(r["profile_id"]), "import": r}

    @app.post("/api/orca/import-file")
    async def orca_import_file(files: list[UploadFile] = File(...), printer_id: int | None = Form(None)):
        """Import one or more Orca filament preset .json files (or a zip of them)."""
        results = []
        for file in files:
            raw = await file.read(MAX_UPLOAD + 1)
            if len(raw) > MAX_UPLOAD:
                results.append({"file": file.filename, "error": "File is too large"})
                continue
            items = []
            if raw[:2] == b"PK":
                try:
                    z = zipfile.ZipFile(io.BytesIO(raw))
                    items = [(n, z.read(n)) for n in z.namelist() if n.lower().endswith(".json")][:200]
                except zipfile.BadZipFile:
                    results.append({"file": file.filename, "error": "Damaged zip file"})
                    continue
            else:
                items = [(file.filename, raw)]
            for name, blob in items:
                try:
                    data = json.loads(blob.decode("utf-8-sig"))
                    results.append({"file": name, **_import_preset(data, printer_id)})
                except (ValueError, UnicodeDecodeError):
                    results.append({"file": name, "error": "Not a valid .json file"})
                except HTTPException as e:
                    results.append({"file": name, "error": e.detail})
        if not results:
            raise HTTPException(400, "No .json presets found")
        return {"results": results}

    class SwatchLinkIn(BaseModel):
        link: str

    @app.post("/api/import-swatch-link")
    def import_swatch_link(body: SwatchLinkIn):
        """Import a profile from a QR swatch link (what a phone shows when it scans one)."""
        text = body.link.strip()
        frag = text.split("#", 1)[1] if "#" in text else text
        try:
            d = swatch.decode(frag)
        except ValueError as e:
            raise HTTPException(400, f"{e}. Copy the whole link your phone shows after scanning.")
        if d.get("short"):
            p = _find_profile_for(d)
            if p:
                return {**profile_detail(p["id"]), "import": {"profile_id": p["id"], "existing": True}}
            raise HTTPException(400, "This quick-scan swatch only carries the filament's name, so it can't add the settings. Scan it on the computer whose app made it, or ask for a full-settings swatch or the .json.")
        preset = orca.to_preset(
            f"{d['group']} {d['name']}" if d["group"] else d["name"], d["settings"], inherits=d["inherits"],
            compatible_printers=[d["printer"]] if d["printer"] else None,
            notes=orca.notes_for(d["settings"], d["sources"]))
        r = _import_preset(preset, None)
        return {**profile_detail(r["profile_id"]), "import": r}

    # ------------------------------------------------------ swatch check
    def _decode_link(link: str) -> dict:
        text = (link or "").strip()
        frag = text.split("#", 1)[1] if "#" in text else text
        try:
            return swatch.decode(frag)
        except ValueError as e:
            raise HTTPException(400, f"{e}. Scan the swatch again, or copy the whole link.")

    def _find_profile_for(d: dict) -> dict | None:
        names = orca.name_variants(d["name"], orca_group())
        for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL ORDER BY id"):
            if p["name"].lower() in names or orca.strip_group(p["name"], orca_group()).lower() in names:
                return p
        return None

    def _swatch_diffs(app_settings: dict, sw_settings: dict) -> list[dict]:
        labels = {k: l for k, l, *_ in FIELDS}
        out = []
        for k in orca.QR_FIELDS_V1:
            a = app_settings.get(k)
            b = sw_settings.get(k)
            if a is None and b is None:
                continue
            if k == "filament_vendor" and b and str(b).lower() == orca_group().get("name", "").strip().lower():
                continue  # exports use your group name as the vendor; the app keeps the real brand
            if (orca._fmt(a) if a is not None else None) != (orca._fmt(b) if b is not None else None):
                out.append({"key": k, "label": labels.get(k, k), "app": a, "swatch": b})
        return out

    class SwatchCheckIn(BaseModel):
        link: str

    @app.post("/api/swatch/check")
    def swatch_check(body: SwatchCheckIn):
        """After scanning a swatch: is it in the app (same values?), is it in Orca, and where can it be loaded?"""
        d = _decode_link(body.link)
        p = _find_profile_for(d)
        result = {"swatch": {"name": d["name"], "printer": d["printer"], "group": d["group"],
                             "colour": d["settings"].get("default_filament_colour"),
                             "material": d["settings"].get("filament_type"),
                             "nozzle": d["settings"].get("nozzle_temperature"),
                             "calibrated": [k for k, v in d["sources"].items() if v in ("calibrated", "tested")]}}
        result["swatch"]["short"] = bool(d.get("short"))
        if not p:
            result["app"] = {"status": "missing", "can_add": not d.get("short")}
            copies = orca.find_copies(orca.name_variants(d["name"], orca_group()))
            result["orca"] = {"installed": bool(copies), "up_to_date": False, "copies": len(copies)}
        else:
            diffs = [] if d.get("short") else _swatch_diffs(p["settings"], d["settings"])
            result["app"] = {"status": "different" if diffs else "same", "profile_id": p["id"],
                             "name": p["name"], "diffs": diffs}
            st = orca_status(p["id"])
            result["orca"] = {"installed": st["installed"], "up_to_date": st["up_to_date"],
                              "copies": len(st["copies"]), "orca_running": st["orca_running"]}
            result["spools"] = [{"id": sp["id"], "label": sp["label"], "number": sp["number"], "remaining_g": sp["remaining_g"]}
                                for sp in list_spools(profile_id=p["id"])]
        result["orca"]["plugin"] = plugin_connected()
        # printers that could load it, and what's in their toolheads now
        printers = []
        for pr in db.all("SELECT * FROM printers ORDER BY id"):
            n = int(pr["data"].get("toolheads") or 1)
            loaded = pr["data"].get("loaded") or {}
            printers.append({"id": pr["id"], "name": pr["name"], "toolheads": n,
                             "matches": bool(d["printer"]) and pr["data"].get("orca_printer") == d["printer"],
                             "loaded": {str(i): loaded.get(str(i)) for i in range(1, n + 1)}})
        printers.sort(key=lambda x: not x["matches"])
        result["printers"] = printers
        return result

    class SwatchApplyIn(BaseModel):
        link: str
        action: str  # add | update

    @app.post("/api/swatch/apply")
    def swatch_apply(body: SwatchApplyIn):
        """Add the swatch's profile to the app, or update the app's copy with the swatch's values."""
        if body.action not in ("add", "update"):
            raise HTTPException(400, "action must be add or update")
        d = _decode_link(body.link)
        if d.get("short"):
            raise HTTPException(400, "This quick-scan swatch only carries the filament's name, so it can't add the settings. Scan it on the computer whose app made it, or ask for a full-settings swatch or the .json.")
        existing = _find_profile_for(d)
        if body.action == "add" and existing:
            raise HTTPException(400, "It's already in the app")
        if body.action == "update" and not existing:
            raise HTTPException(400, "It isn't in the app yet")
        return import_swatch_link(SwatchLinkIn(link=body.link))

    class ToolheadIn(BaseModel):
        profile_id: int | None = None
        spool_id: int | None = None
        push_to_orca: bool = False  # also select it in that Orca filament slot (needs the plugin)

    def nozzle_of(pr: dict | None, n: int) -> str:
        """Standard or high_flow: the hotend in this printer's toolhead n."""
        return nozzles.normalise(((pr or {}).get("data") or {}).get("nozzles", {}).get(str(n)))

    def nozzle_warning(pr: dict, n: int, profile_id: int | None) -> str | None:
        if profile_id is None or nozzle_of(pr, n) != nozzles.HIGH_FLOW:
            return None
        p = db.one("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        if not p:
            return None
        p["filament"] = db.one("SELECT * FROM filaments WHERE id = ?", (p["filament_id"],)) if p.get("filament_id") else None
        why = nozzles.not_recommended(p)
        return f"Toolhead {n} has a high-flow hotend. {why}" if why else None

    class NozzleIn(BaseModel):
        type: str

    @app.put("/api/printers/{prid}/toolheads/{n}/nozzle")
    def set_nozzle(prid: int, n: int, body: NozzleIn):
        """Say which hotend a toolhead has: Standard or High flow."""
        pr = db.one("SELECT * FROM printers WHERE id = ?", (prid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        count = int(pr["data"].get("toolheads") or 1)
        if not 1 <= n <= count:
            raise HTTPException(400, f"This printer has toolheads 1 to {count}")
        kind = nozzles.normalise(body.type)
        types = dict(pr["data"].get("nozzles") or {})
        if kind == nozzles.STANDARD:
            types.pop(str(n), None)
        else:
            types[str(n)] = kind
        pr["data"]["nozzles"] = types
        db.update("printers", prid, {"data": pr["data"]})
        out = db.one("SELECT * FROM printers WHERE id = ?", (prid,))
        loaded = (out["data"].get("loaded") or {}).get(str(n)) or {}
        out["nozzle_warning"] = nozzle_warning(out, n, loaded.get("profile_id"))
        return out

    @app.put("/api/printers/{prid}/toolheads/{n}")
    def set_toolhead(prid: int, n: int, body: ToolheadIn):
        """Record which filament is loaded in a toolhead (or clear it)."""
        pr = db.one("SELECT * FROM printers WHERE id = ?", (prid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        count = int(pr["data"].get("toolheads") or 1)
        if not 1 <= n <= count:
            raise HTTPException(400, f"This printer has toolheads 1 to {count}")
        loaded = dict(pr["data"].get("loaded") or {})
        if body.profile_id is None:
            loaded.pop(str(n), None)
        else:
            p = get_profile(body.profile_id)
            spool_id = body.spool_id
            if spool_id is None:
                active = db.all("SELECT id FROM spools WHERE profile_id = ? AND status = 'active' ORDER BY number", (p["id"],))
                spool_id = active[0]["id"] if len(active) == 1 else None
            loaded[str(n)] = {"profile_id": p["id"], "name": p["name"], "spool_id": spool_id, "source": "app",
                              "colour": p["settings"].get("default_filament_colour"), "at": time.time()}
        pr["data"]["loaded"] = loaded
        db.update("printers", prid, {"data": pr["data"]})
        for a in db.all("SELECT * FROM alerts WHERE kind = 'new_filament' AND seen = 0"):
            if a["data"].get("printer_id") == prid and a["data"].get("slot") == n:
                db.update("alerts", a["id"], {"seen": 1})  # you've said what's in it: the question is answered
        out = db.one("SELECT * FROM printers WHERE id = ?", (prid,))
        out["nozzle_warning"] = nozzle_warning(out, n, body.profile_id)
        if body.push_to_orca and body.profile_id is not None:
            out["orca"] = put_in_orca_slot(out, n, get_profile(body.profile_id))
            if out["orca"].get("command"):
                out["orca_command"] = out["orca"]["command"]
        return out

    def put_in_orca_slot(pr: dict, n: int, p: dict) -> dict:
        """Make Orca's filament slot n match: live with the plugin, or in Orca's settings while it's closed."""
        machine = pr["data"].get("orca_printer") if pr["data"].get("orca_link") else None
        nozzle = nozzle_of(pr, n)
        file_error = None
        if not plugin_connected() and machine and not orca.orca_running():
            try:
                target = orca.active_user_dir()
                if nozzle == nozzles.HIGH_FLOW:
                    preset = preset_for(p, in_bundle=in_bundle_mode(), nozzle=nozzle)
                    if target:
                        drop_old_hf(p)
                        if in_bundle_mode():
                            bid, bname = bundle_for(p)
                            orca.write_local_bundle([preset], bname, target.parent, bid=bid)
                        else:
                            orca.install(preset, target)
                else:
                    if target and not orca_status(p["id"])["up_to_date"]:
                        install_profile(p["id"], InstallIn(target_dir=str(target)))
                    preset = preset_for(p, in_bundle=in_bundle_mode())
                orca_link.set_slot(machine, n, slot_name(p, nozzle), p["settings"].get("default_filament_colour"))
                return {"how": "file", "message": f"Set in Orca: filament {n} on {machine.split(' (')[0]} will be "
                                                  f"{preset['name']} when you open Orca."}
            except (OSError, ValueError, HTTPException) as e:
                file_error = f"Couldn't change Orca's settings: {getattr(e, 'detail', e)}. "
        try:
            cmd = queue_orca_load(p, n, nozzle)  # the plugin picks it up (now, or when it next starts)
        except HTTPException as e:
            return {"how": "none", "message": str(e.detail)}
        if plugin_connected():
            return {"how": "plugin", "command": cmd, "message": f"Putting it in Orca's filament slot {n}…"}
        return {"how": "waiting", "command": cmd,
                "message": (file_error or "") + f"Pick it for filament {n} on Orca's Prepare tab." if file_error else
                f"Waiting for Orca: Orbit Link isn't connected. Orbit Link 0.3 starts with Orca by itself; with "
                f"an older one (or if it was stopped), open Orca's Plugins, expand Orbit Link and click ▶ "
                f"(Settings → Phone & plugin has the new version). It loads this into filament {n} as soon as it connects."
                if orca.orca_running() else
                f"This printer isn't linked to an Orca printer (Printers → Link to Orca), so the app can't tell "
                f"which Orca printer to change. Pick it for filament {n} on Orca's Prepare tab."}

    # --------------------------------------------- Orca plugin (live loading)
    plugin = {"last_seen": 0.0, "version": None, "commands": []}
    PLUGIN_FILE = ROOT / "orca_plugin" / "orbit_link.py"

    def plugin_connected() -> bool:
        return time.time() - plugin["last_seen"] < 8

    def plugin_live() -> bool:
        """The plugin is running in Orca and can reload Orbit's bundles (0.4.0 and newer)."""
        return plugin_connected() and not older(plugin["version"], "0.4.0")

    def orca_reload(bids) -> None:
        """Ask the plugin to reload these bundles, so Orca shows Orbit's changes without a restart.
        A bundle with a toolhead load already waiting is skipped: loading reloads it anyway."""
        waiting = {c.get("bundle_id") for c in plugin["commands"] if c["state"] == "queued" and c.get("bundle_id")}
        bids = set(bids) - waiting
        if not bids:
            return
        cmd = {"id": secrets.token_hex(4), "slot": None, "names": [], "bundle_id": None, "reload": sorted(bids),
               "label": "Refresh Orbit's presets", "state": "queued", "error": None, "at": time.time()}
        plugin["commands"] = [c for c in plugin["commands"] if time.time() - c["at"] < 600][-20:] + [cmd]

    def queue_orca_load(p: dict, slot: int, nozzle: str = nozzles.STANDARD) -> dict:
        """Ask the Orca plugin to put this filament in a slot. The preset goes into the
        VlottizFF local bundle first, so Orca can load it without a restart."""
        target = orca.active_user_dir()
        if not target:
            raise HTTPException(409, "Orca's settings folder wasn't found on this computer")
        bid, bundle_name = bundle_for(p)
        preset = preset_for(p, in_bundle=True, nozzle=nozzle)
        if nozzle == nozzles.HIGH_FLOW:
            try:
                drop_old_hf(p)
            except OSError:
                pass
        bid, local_names = orca.write_local_bundle([preset], bundle_name, target.parent, bid=bid)
        # also into Orca's other account folders (signed in / not): whichever Orca is using right now has it
        for other in orca.account_dirs():
            if other != target.parent:
                try:
                    orca.write_local_bundle([preset], bundle_name, other, bid=bid)
                except OSError:
                    pass
        cmd = {"id": secrets.token_hex(4), "slot": int(slot), "profile_id": p["id"], "bundle_id": bid,
               "names": [preset_for(p, nozzle=nozzle)["name"], preset["name"], *local_names],
               "label": (nozzles.PREFIX if nozzle == nozzles.HIGH_FLOW else "") + p["name"].split(" @")[0], "state": "queued", "error": None, "at": time.time()}
        plugin["commands"] = [c for c in plugin["commands"] if time.time() - c["at"] < 600][-20:] + [cmd]
        return {k: cmd[k] for k in ("id", "slot", "state", "label")} | {"plugin_connected": plugin_connected()}

    class PluginPollIn(BaseModel):
        version: str | None = None
        done: list[dict] = []
        how: str | None = None  # "auto": started with Orca; "run": started by hand

    def plugin_latest() -> str:
        m = re.search(r'^VERSION = "([^"]+)"', PLUGIN_FILE.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else "0"

    def older(a: str | None, b: str) -> bool:
        parse = lambda v: tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3])
        return parse(a) < parse(b)

    @app.post("/api/orca/plugin/poll")
    def plugin_poll(body: PluginPollIn):
        """The plugin running inside Orca checks in: report results, collect work."""
        plugin["last_seen"] = time.time()
        plugin["version"] = body.version or plugin["version"]
        plugin["how"] = body.how or plugin.get("how")
        byid = {c["id"]: c for c in plugin["commands"]}
        for d in body.done:
            c = byid.get(d.get("id"))
            if c:
                c["state"] = "done" if d.get("ok") else "failed"
                c["error"] = None if d.get("ok") else str(d.get("error") or "failed")[:300]
                c["orca_name"] = d.get("name")
        todo = [c for c in plugin["commands"] if c["state"] == "queued"]
        for c in todo:
            c["state"] = "sent"
        return {"commands": [{k: c.get(k) for k in ("id", "slot", "names", "bundle_id", "label", "reload")} for c in todo]}

    @app.get("/api/orca/plugin")
    def plugin_status():
        latest = plugin_latest()
        return {"connected": plugin_connected(), "version": plugin["version"], "latest": latest,
                "outdated": bool(plugin["version"]) and older(plugin["version"], latest), "how": plugin.get("how"),
                "last_seen": plugin["last_seen"] or None,
                "commands": [{k: c.get(k) for k in ("id", "slot", "label", "state", "error", "orca_name", "at")}
                             for c in plugin["commands"][-10:]]}

    @app.get("/api/orca/plugin/file")
    def plugin_file():
        return FileResponse(PLUGIN_FILE, media_type="text/x-python", filename=PLUGIN_FILE.name)

    # ------------------------------------------------ printers linked to Orca
    def clean_orca_name(name: str | None) -> str:
        """The preset's own name, as Orca shows it in a slot:
        '_local/vlottizff/Giantarm PLA'               -> 'Giantarm PLA'
        'Giantarm PLA @U1(my project (3).3mf)'        -> 'Giantarm PLA @U1'  (loaded from a project file)"""
        n = re.sub(r"^_(local|subscribed)/[^/]+/", "", name or "")
        n = re.sub(r"\s*\((?:[^()]|\([^()]*\))*\.3mf\)\s*$", "", n, flags=re.I)
        return n.strip()

    def hf_plain(name: str) -> str | None:
        """'HF Matte Black @U1' or (older) 'Matte Black (HF) @U1' -> 'Matte Black @U1'; None if it isn't an HF preset."""
        if name.startswith(nozzles.PREFIX):
            return name[len(nozzles.PREFIX):]
        if nozzles.SUFFIX in name:
            return name.replace(nozzles.SUFFIX, "", 1)
        return None

    def preset_is_hf(name: str | None) -> bool:
        """Is this Orca preset one of Orbit's High flow presets (for a profile you have)?"""
        n = clean_orca_name(name or "")
        plain = hf_plain(n)
        return bool(plain) and _profile_for_name(n) is None and _profile_for_name(plain) is not None

    def profile_for_preset(name: str | None) -> dict | None:
        """Your profile for a preset name Orca shows. Its High flow preset ('HF …') is the same profile."""
        if not name:
            return None
        n = clean_orca_name(name)
        p = _profile_for_name(n)
        if p:
            return p
        plain = hf_plain(n)
        return _profile_for_name(plain) if plain else None

    def _profile_for_name(n: str) -> dict | None:
        p = _find_profile_for({"name": n})
        if p:
            return p
        # Orca's name has _ where the profile's name has / : * ? (they can't be in a file name)
        safe = orca.safe_filename(n).lower()
        for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL ORDER BY id"):
            if safe in {orca.safe_filename(v).lower() for v in orca.name_variants(p["name"], orca_group())}:
                return p
        # made under an older username: 'VlottizFF Giantarm PLA @U1' is still your 'Giantarm PLA @U1'
        low = n.lower()
        for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL AND shared_from IS NULL ORDER BY id"):
            plain = orca.strip_group(p["name"], orca_group()).lower()
            if len(plain) > 8 and low.endswith(" " + plain) and " " not in low[: -len(plain) - 1].strip():
                return p
        return None

    machine_cache: dict = {"files": None, "at": 0.0}

    def orca_machine_files(refresh: bool = False):
        if refresh or machine_cache["files"] is None or time.time() - machine_cache["at"] > 60:
            machine_cache["files"] = orca_link.machine_files()
            machine_cache["at"] = time.time()
        return machine_cache["files"]

    @app.get("/api/orca/printers")
    def orca_printers():
        """Printers set up in Orca, to link one to the app."""
        found = orca_link.printers()
        orca_machine_files(refresh=True)
        linked = {pr["data"].get("orca_printer"): pr["id"] for pr in db.all("SELECT * FROM printers")
                  if pr["data"].get("orca_link")}
        return {"found": bool(orca.config_dir() and orca.config_dir().is_dir()),
                "printers": [{**x, "linked_to": linked.get(x["name"])} for x in found]}

    class LinkIn(BaseModel):
        orca_printer: str
        printer_id: int | None = None  # update this one, or add a new printer

    @app.post("/api/printers/link-orca")
    def link_orca(body: LinkIn):
        files = orca_machine_files(refresh=True)
        if body.orca_printer not in files:
            raise HTTPException(404, "That printer isn't in Orca")
        fields = orca_link.printer_fields(orca_link.resolve(body.orca_printer, files))
        if body.printer_id:
            pr = db.one("SELECT * FROM printers WHERE id = ?", (body.printer_id,))
            if not pr:
                raise HTTPException(404, "Printer not found")
            data = {**pr["data"], **fields, "orca_link": True}
            db.update("printers", pr["id"], {"data": data})
            prid = pr["id"]
        else:
            name = body.orca_printer.split(" (")[0]
            prid = db.insert("printers", {"name": body.orca_printer if any(
                x["name"] == name for x in db.all("SELECT name FROM printers")) else name,
                "data": {**fields, "orca_link": True}})
        data = db.one("SELECT data FROM printers WHERE id = ?", (prid,))["data"]
        data.pop("orca_sig", None)  # take Orca's slots on the next sync
        db.update("printers", prid, {"data": data})
        orca_sync(force=True)
        return db.one("SELECT * FROM printers WHERE id = ?", (prid,))

    @app.post("/api/printers/{prid}/unlink-orca")
    def unlink_orca(prid: int):
        pr = db.one("SELECT * FROM printers WHERE id = ?", (prid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        for k in ("orca_link", "orca_sig", "orca_fields_at"):
            pr["data"].pop(k, None)
        db.update("printers", prid, {"data": pr["data"]})
        return pr

    sync_state = {"mtime": None, "fields_at": 0.0, "result": None}

    def orca_sync(force: bool = False) -> dict:
        """Bring linked printers up to date with Orca: settings and what's in each slot.

        Orca saves its slots to OrcaSlicer.conf within a second or so of a change, so this
        is cheap to call every few seconds: it only reads the file when it has changed.
        """
        keep_hook()
        mtime = orca_link.conf_mtime()
        refresh_fields = force or time.time() - sync_state["fields_at"] > 60
        if not force and mtime == sync_state["mtime"] and not refresh_fields and sync_state["result"]:
            return sync_state["result"]
        conf = orca_link.read_conf()
        sel = orca_link.selection(conf)
        slots_by = orca_link.printer_slots(conf)
        changed = []
        files = orca_machine_files(refresh=refresh_fields) if refresh_fields else None
        for pr in db.all("SELECT * FROM printers ORDER BY id"):
            d = pr["data"]
            if not d.get("orca_link") or not d.get("orca_printer"):
                continue
            before = json.dumps(d, sort_keys=True)
            if files is not None and d["orca_printer"] in files:
                d.update(orca_link.printer_fields(orca_link.resolve(d["orca_printer"], files)))
            slots = slots_by.get(d["orca_printer"])
            if d["orca_printer"] == sel["printer"]:
                slots = {"filaments": sel["filaments"], "colours": sel["colours"]}
            if slots and slots["filaments"]:
                sig = json.dumps(slots, sort_keys=True)
                if sig != d.get("orca_sig"):  # Orca changed: Orca wins. Otherwise keep what you set in the app.
                    old = d.get("loaded") or {}
                    loaded = {}
                    for i, name in enumerate(slots["filaments"][: int(d.get("toolheads") or len(slots["filaments"]))]):
                        prof = profile_for_preset(name)
                        if not prof:
                            new_filament_alert(pr, i + 1, name,
                                               slots["colours"][i] if i < len(slots["colours"]) else None)
                        elif preset_is_hf(name):  # you picked its HF preset in Orca: this toolhead has a high-flow hotend
                            d.setdefault("nozzles", {})[str(i + 1)] = nozzles.HIGH_FLOW
                        prev = old.get(str(i + 1)) or {}
                        colour = slots["colours"][i] if i < len(slots["colours"]) else None
                        loaded[str(i + 1)] = {
                            "profile_id": prof["id"] if prof else None, "name": prof["name"] if prof else name,
                            "orca_name": name, "source": "orca", "at": time.time(),
                            "colour": colour or (prof or {}).get("settings", {}).get("default_filament_colour"),
                            "spool_id": prev.get("spool_id") if prof and prev.get("profile_id") == prof["id"] else None}
                        if prof and loaded[str(i + 1)]["spool_id"] is None:
                            active = db.all("SELECT id FROM spools WHERE profile_id = ? AND status = 'active'", (prof["id"],))
                            if len(active) == 1:
                                loaded[str(i + 1)]["spool_id"] = active[0]["id"]
                    d["loaded"] = loaded
                    d["orca_sig"] = sig
            if json.dumps(d, sort_keys=True) != before:
                db.update("printers", pr["id"], {"data": d})
                changed.append(pr["id"])
        if refresh_fields:
            sync_state["fields_at"] = time.time()
        sync_state["mtime"] = mtime
        sync_state["result"] = {"orca_printer": sel["printer"], "slots": [
            {"slot": i + 1, "name": n, "colour": sel["colours"][i] if i < len(sel["colours"]) else None}
            for i, n in enumerate(sel["filaments"])], "changed": changed, "at": time.time()}
        return sync_state["result"]

    # --------------------------------------- new filament loaded in Orca
    def display_name(orca_name: str) -> str:
        return clean_orca_name(orca_name)

    def is_generic(orca_name: str) -> bool:
        n = display_name(orca_name).lower()
        return n.startswith(("generic", "default")) or " generic " in f" {n} " or n.endswith("@system") and \
            n.split("@")[0].strip() in {m.lower() for m in materials.MATERIALS}

    def new_filament_alert(pr: dict, slot: int, orca_name: str, colour: str | None) -> None:
        """Ask once per filament (or every time for generic presets, which could be anything).

        Only when that slot really changed to it: restarting Orca, or reopening a project, doesn't ask again."""
        generic = is_generic(orca_name)
        asked = db.get_setting("orca_asked") or {}
        key, nice_l = f"{pr['id']}:{slot}", display_name(orca_name).lower()
        if asked.get(key) == nice_l:
            return
        asked[key] = nice_l
        db.set_setting("orca_asked", asked)
        if not generic and display_name(orca_name).lower() in {x.lower() for x in (db.get_setting("orca_ignored") or [])}:
            return
        for a in db.all("SELECT * FROM alerts WHERE kind = 'new_filament' AND seen = 0"):
            if a["data"].get("printer_id") == pr["id"] and a["data"].get("slot") == slot:
                db.update("alerts", a["id"], {"seen": 1})  # an older question for this slot is out of date
        nice = display_name(orca_name)
        alert("new_filament", f"New filament detected on {pr['name'].split(' (')[0]} T{slot}: {nice}. "
                              f"Would you like to make {nice} in Orbit?",
              {"printer_id": pr["id"], "slot": slot, "orca_name": orca_name, "colour": colour, "generic": generic})

    def find_orca_preset(orca_name: str) -> dict | None:
        """An Orca filament preset by name, with what it inherits filled in."""
        name = display_name(orca_name)
        copies = orca.find_copies({orca_name.lower(), name.lower()})
        if copies:
            data = dict(copies[0]["content"])
            parent = data.get("inherits")
            if parent:
                index = lookup.filament_index()
                base = lookup.resolve(parent, index) if parent in index else {}
                data = {**{k: v for k, v in base.items() if k not in ("name", "inherits", "instantiation")}, **data}
            return data
        index = lookup.filament_index()
        if name in index:
            data = lookup.resolve(name, index)
            data["name"] = name
            data.pop("instantiation", None)
            return data
        return None

    @app.get("/api/orca/preset")
    def orca_preset_info(name: str):
        """What we can tell about a filament from its Orca preset, to fill in the new-filament form."""
        data = find_orca_preset(name)
        nice = display_name(name)
        if not data:
            return {"found": False, "name": nice, "generic": is_generic(name), "filament": {"name": nice}}
        parsed = orca.from_preset({**data, "type": "filament"})
        info = orca.filament_from_preset(parsed["name"] or nice, parsed["settings"], orca_group())
        mat = ai_extract.guess_material(f"{info['name']} {parsed['material'] or ''}") or parsed["material"]
        return {"found": True, "name": nice, "generic": is_generic(name),
                "filament": {"brand": info.get("brand"), "name": info.get("name"), "colour_name": info.get("colour_name"),
                             "colour_hex": parsed["settings"].get("default_filament_colour"),
                             "material": mat if mat in materials.MATERIALS else None,
                             "diameter": parsed["settings"].get("filament_diameter"), "spec": info.get("spec") or {}},
                "settings_count": len(parsed["settings"])}

    class AdoptIn(BaseModel):
        orca_name: str
        printer_id: int | None = None
        slot: int | None = None
        filament: dict
        make_profile: bool = True
        spool_g: float | None = None   # optional: filament on the spool now; adds a spool
        alert_id: int | None = None

    @app.post("/api/orca/adopt")
    def adopt_orca_filament(body: AdoptIn):
        """Make a filament (and profile, and spool) from a filament you loaded in Orca, and put it in that toolhead."""
        f_in = dict(body.filament)
        if not (f_in.get("name") or "").strip():
            raise HTTPException(400, "Give the filament a name")
        preset = find_orca_preset(body.orca_name) if body.make_profile else None
        profile_id = None
        if preset and not is_generic(body.orca_name):
            # Orca's settings come along, and the profile name matches the slot so it's recognised next time
            res = _import_preset({**preset, "type": "filament"}, body.printer_id,
                                 name_override=display_name(body.orca_name))
            profile_id, fid = res["profile_id"], res["filament_id"]
            vals = {k: f_in[k] for k in ("brand", "name", "colour_name", "colour_hex", "material", "diameter",
                                         "price", "currency", "url", "notes") if f_in.get(k) not in (None, "")}
            if vals:
                db.update("filaments", fid, vals)
        else:
            if f_in.get("material") not in materials.MATERIALS:
                raise HTTPException(400, "Pick the material")
            fid = add_filament(FilamentIn(**{k: v for k, v in f_in.items() if k in FilamentIn.model_fields}))["id"]
            if body.make_profile:
                profile_id = create_profile(ProfileCreate(
                    filament_id=fid, printer_id=body.printer_id,
                    name=None if is_generic(body.orca_name) else display_name(body.orca_name)))["id"]
        spool = None
        if body.spool_g and body.spool_g > 0:
            # a new spool is usually 1 kg; if you weighed less, it's an opened one
            spool = add_spools(SpoolIn(profile_id=profile_id, filament_id=fid, net_g=max(1000.0, body.spool_g),
                                       remaining_g=body.spool_g))[0]
        if profile_id and body.printer_id and body.slot:
            set_toolhead(body.printer_id, body.slot, ToolheadIn(profile_id=profile_id, spool_id=spool["id"] if spool else None))
            pr = db.one("SELECT * FROM printers WHERE id = ?", (body.printer_id,))
            cur = (pr["data"].get("loaded") or {}).get(str(body.slot)) or {}
            cur["orca_name"] = body.orca_name  # so the next sync sees it as the same filament
            pr["data"]["loaded"][str(body.slot)] = cur
            db.update("printers", pr["id"], {"data": pr["data"]})
        if body.alert_id:
            db.update("alerts", body.alert_id, {"seen": 1})
        return {"filament_id": fid, "profile_id": profile_id, "spool": spool}

    class IgnoreIn(BaseModel):
        orca_name: str
        alert_id: int | None = None

    @app.post("/api/orca/ignore")
    def ignore_orca_filament(body: IgnoreIn):
        """'No' to the new-filament question: don't ask about this one again (generic presets still ask)."""
        if not is_generic(body.orca_name):
            ign = db.get_setting("orca_ignored") or []
            name = display_name(body.orca_name)
            if name.lower() not in {x.lower() for x in ign}:
                db.set_setting("orca_ignored", ign + [name])
        if body.alert_id:
            db.update("alerts", body.alert_id, {"seen": 1})
        return {"ok": True}

    @app.get("/api/orca/live")
    def orca_live():
        r = orca_sync()
        n = db.one("SELECT COUNT(*) AS n FROM alerts WHERE seen = 0")["n"]
        return {**r, "changed": r["changed"] if time.time() - r["at"] < 5 else [], "alerts": n}

    # ---------------------------------------------------------------- spools
    def spool_view(sp: dict) -> dict:
        prof = db.one("SELECT id, name, material, settings FROM profiles WHERE id = ?", (sp["profile_id"],)) \
            if sp.get("profile_id") else None
        fil = db.one("SELECT id, brand, name, colour_name, colour_hex, price, currency, weight_g, url, material "
                     "FROM filaments WHERE id = ?", (sp["filament_id"],)) if sp.get("filament_id") else None
        where = [{"printer_id": pr["id"], "printer": pr["name"], "toolhead": int(n)}
                 for pr in db.all("SELECT * FROM printers ORDER BY id")
                 for n, v in (pr["data"].get("loaded") or {}).items() if v and v.get("spool_id") == sp["id"]]
        used = db.one("SELECT COALESCE(SUM(counted_g), 0) AS g, COUNT(*) AS n FROM usage WHERE spool_id = ? AND kind = 'print'",
                      (sp["id"],))
        name = prof["name"].split(" @")[0] if prof else (f"{fil['brand'] or ''} {fil['name']}".strip() if fil else "Spool")
        material = (prof["material"] if prof else None) or (fil or {}).get("material")
        last_dry = db.one("SELECT * FROM dry_log WHERE spool_id = ? ORDER BY id DESC LIMIT 1", (sp["id"],))
        ppg = spools.price_per_g(sp, fil)
        return {**sp, **spools.spool_status(sp), "name": name, "label": f"{name} #{sp['number']}",
                "material": material,
                "price_per_g": round(ppg, 5) if ppg is not None else None,
                "currency": (fil or {}).get("currency") or "",
                "store_url": (fil or {}).get("url"),
                "printed_cost": round(used["g"] * ppg, 2) if ppg is not None else None,
                "last_dried": last_dry,
                "dry": {**spools.dry_status(material, sp.get("opened"), (last_dry or {}).get("created"), time.time()),
                        "how": materials.material_info(material or "").get("dry")},
                "colour": (prof["settings"].get("default_filament_colour") if prof else None) or (fil or {}).get("colour_hex"),
                "loaded_in": where, "printed_g": round(used["g"], 1), "prints": used["n"]}

    def get_spool(sid: int) -> dict:
        sp = db.one("SELECT * FROM spools WHERE id = ?", (sid,))
        if not sp:
            raise HTTPException(404, "Spool not found")
        return sp

    @app.get("/api/spools")
    def list_spools(profile_id: int | None = None, include_done: bool = False):
        sql, args = "SELECT * FROM spools", []
        cond = []
        if profile_id:
            cond.append("profile_id = ?"); args.append(profile_id)
        if not include_done:
            cond.append("status = 'active'")
        if cond:
            sql += " WHERE " + " AND ".join(cond)
        return [spool_view(sp) for sp in db.all(sql + " ORDER BY profile_id, number", args)]

    class SpoolIn(BaseModel):
        profile_id: int | None = None
        filament_id: int | None = None
        net_g: float | None = 1000
        tare_g: float | None = None
        remaining_g: float | None = None
        price: float | None = None
        count: int = 1
        notes: str | None = None

    @app.post("/api/spools")
    def add_spools(body: SpoolIn):
        if not body.profile_id and not body.filament_id:
            raise HTTPException(400, "Pick the filament this spool is")
        if body.profile_id:
            prof = get_profile(body.profile_id)
            fid = body.filament_id or prof.get("filament_id")
        else:
            fid = body.filament_id
        key, val = ("profile_id", body.profile_id) if body.profile_id else ("filament_id", fid)
        top = db.one(f"SELECT COALESCE(MAX(number), 0) AS n FROM spools WHERE {key} = ?", (val,))["n"]
        made = []
        for i in range(max(1, min(body.count, 50))):
            made.append(db.insert("spools", {
                "profile_id": body.profile_id, "filament_id": fid, "number": top + i + 1, "uid": new_spool_uid(),
                "net_g": body.net_g, "tare_g": body.tare_g,
                "remaining_g": body.remaining_g if body.remaining_g is not None else body.net_g,
                "price": body.price, "notes": body.notes,
                # a spool that's already partly used has been opened
                "opened": time.time() if body.remaining_g is not None and body.net_g and body.remaining_g < body.net_g else None}))
        return [spool_view(get_spool(i)) for i in made]

    # ------------------------------------------------------------ spool tags
    def spool_by_uid(uid: str) -> dict:
        sp = db.one("SELECT * FROM spools WHERE uid = ?", (str(uid).upper(),))
        if not sp:
            raise HTTPException(404, "No spool with that tag in this Orbit")
        return sp

    def tag_link(sp: dict) -> str:
        return swatch.link(qr_settings()["base_url"], swatch.encode_tag(sp["uid"], sp["number"]))

    @app.get("/api/spools/by-tag/{uid}")
    def spool_from_tag(uid: str):
        return spool_view(spool_by_uid(uid))

    @app.get("/api/spools/{sid}/tag")
    def spool_tag(sid: int):
        """What's on the spool's tag: its link (QR now; the same text can go on an RFID/NFC tag later)."""
        sp = spool_view(get_spool(sid))
        url = tag_link(sp)
        printed = printed_tag_link(sp)
        n = len(swatch.qr_matrix(printed))
        write = swatch.link(qr_settings()["base_url"], f"w*{sp['uid']}*{sp['number']}")
        return {"uid": sp["uid"], "number": sp["number"], "label": sp["label"], "url": url, "svg": swatch.qr_svg(url),
                "printed_url": printed, "printed_svg": swatch.qr_svg(printed), "printed_opens": "profile" if printed != url else "spool",
                "size_mm": swatch.plate_size(n, 0), "nfc_bytes": len(swatch.ndef_tlv(url)),
                "write_url": write, "write_svg": swatch.qr_svg(write)}

    @app.get("/api/spools/{sid}/tag.ndef")
    def spool_tag_ndef(sid: int, tlv: bool = False):
        """The NFC tag's contents as a file, for encoder software: an NDEF message (or ?tlv=1: as laid out in tag memory)."""
        sp = spool_view(get_spool(sid))
        url = tag_link(sp)
        data = swatch.ndef_tlv(url) if tlv else swatch.ndef_uri(url)
        fname = orca.safe_filename(f"{sp['label']} NFC") + (".bin" if tlv else ".ndef")
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    @app.get("/api/spools/tags.csv")
    def spool_tags_csv(include_done: bool = False):
        """Every spool's NFC link in one list, for encoders that write a batch of tags."""
        import csv
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["number", "filament", "material", "tag_id", "url", "label"])
        for sp in list_spools(include_done=include_done):
            w.writerow([sp["number"], sp["name"], sp.get("material") or "", sp["uid"], tag_link(sp), sp["label"]])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="Orbit spool tags.csv"'})

    def printed_tag_link(sp: dict) -> str:
        """A 3D-printed tag opens the filament's profile (its quick-scan swatch code); the spool itself
        is the NFC tag's job. A spool with no profile yet gets the spool link instead."""
        if sp.get("profile_id"):
            try:
                return qr_link(get_profile(sp["profile_id"]), "short")
            except HTTPException:
                pass
        return tag_link(sp)

    @app.get("/api/spools/{sid}/tag.3mf")
    def spool_tag_3mf(sid: int, thickness: float = 3, style: str = "two_colour"):
        """A small printable tag: a QR code that opens the profile, with the spool's number and filament under it."""
        if style not in ("two_colour", "hollow") or not 2 <= thickness <= 10:
            raise HTTPException(400, "style is two_colour or hollow, thickness 2-10 mm")
        sp = spool_view(get_spool(sid))
        name = sp["name"] if len(sp["name"]) <= 26 else sp["name"][:25].rstrip() + "…"
        parts, _ = swatch.build_parts(swatch.qr_matrix(printed_tag_link(sp)), 0, thickness, style, f"#{sp['number']}  {name}")
        fname = orca.safe_filename(f"{sp['label']} tag") + ".3mf"
        return Response(swatch.to_3mf(parts, f"{sp['label']} spool tag"), media_type="model/3mf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    @app.get("/api/spools/{sid}/tag.svg")
    def spool_tag_svg(sid: int):
        """A paper label (about 62 x 29 mm, a common label-printer size): QR code, big number, filament."""
        sp = spool_view(get_spool(sid))
        qr = swatch.qr_matrix(tag_link(sp))
        n = len(qr) + 2 * swatch.QUIET
        cell = 25.0 / n
        squares = "".join(f'<rect x="{2 + (c + swatch.QUIET) * cell:.3f}" y="{2 + (r + swatch.QUIET) * cell:.3f}" '
                          f'width="{cell + .01:.3f}" height="{cell + .01:.3f}"/>'
                          for r, row in enumerate(qr) for c, v in enumerate(row) if v)
        esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
        name = sp["name"] if len(sp["name"]) <= 30 else sp["name"][:29] + "…"
        colour = sp.get("colour") or "#cccccc"
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="62mm" height="29mm" viewBox="0 0 62 29">
<rect width="62" height="29" rx="2" fill="#fff"/><g fill="#000">{squares}</g>
<text x="30" y="13" font-family="Helvetica, Arial, sans-serif" font-size="11" font-weight="700">#{sp['number']}</text>
<circle cx="57" cy="9.5" r="2.6" fill="{esc(colour)}" stroke="#999" stroke-width=".25"/>
<text x="30" y="19.5" font-family="Helvetica, Arial, sans-serif" font-size="3.1">{esc(name)}</text>
<text x="30" y="24.5" font-family="Helvetica, Arial, sans-serif" font-size="2.4" fill="#666">{esc(sp.get('material') or '')} · Orbit · {esc(sp['uid'])}</text>
</svg>"""
        return Response(svg, media_type="image/svg+xml",
                        headers={"Content-Disposition": f'inline; filename="{orca.safe_filename(sp["label"])} label.svg"'})

    class PhoneWeighIn(BaseModel):
        gross_g: float

    @app.get("/api/phone/spool/{uid}")
    def phone_spool(uid: str):
        """Scanned a spool tag: the spool, and the printers it could go in."""
        sp = spool_view(spool_by_uid(uid))
        printers_ = []
        for pr in db.all("SELECT * FROM printers ORDER BY id"):
            n = int(pr["data"].get("toolheads") or 1)
            loaded = pr["data"].get("loaded") or {}
            printers_.append({"id": pr["id"], "name": pr["name"], "loaded": {str(i): loaded.get(str(i)) for i in range(1, n + 1)}})
        return {"spool": sp, "printers": printers_, "plugin": plugin_connected()}

    @app.post("/api/phone/spool/{uid}/weigh")
    def phone_weigh(uid: str, body: PhoneWeighIn):
        return weigh_spool(spool_by_uid(uid)["id"], WeighIn(gross_g=body.gross_g))

    class PhoneSpoolLoadIn(BaseModel):
        printer_id: int
        toolhead: int

    @app.post("/api/phone/spool/{uid}/load")
    def phone_spool_load(uid: str, body: PhoneSpoolLoadIn):
        """Put this exact spool in a toolhead (and its filament in Orca's slot)."""
        sp = spool_by_uid(uid)
        pid = sp.get("profile_id")
        if not pid:
            raise HTTPException(409, "This spool's filament has no profile yet, so it can't be loaded in a toolhead. "
                                     "Make a profile for it in Orbit first.")
        pr = set_toolhead(body.printer_id, body.toolhead, ToolheadIn(profile_id=pid, spool_id=sp["id"], push_to_orca=True))
        v = spool_view(get_spool(sp["id"]))
        where = f"{pr['name'].split(' (')[0]} T{body.toolhead}"
        alert("phone_loaded", f"From your phone: {v['label']} is now in {where}.", {"printer_id": pr["id"], "toolhead": body.toolhead})
        return {"ok": True, "where": where, "spool": v, "orca_message": (pr.get("orca") or {}).get("message")}

    class SpoolEdit(BaseModel):
        number: int | None = None
        net_g: float | None = None
        tare_g: float | None = None
        remaining_g: float | None = None
        status: str | None = None
        notes: str | None = None
        price: float | None = None
        opened: float | None = None

    @app.put("/api/spools/{sid}")
    def edit_spool(sid: int, body: SpoolEdit):
        sp = get_spool(sid)
        vals = body.model_dump(exclude_unset=True)
        if "status" in vals and vals["status"] not in ("active", "empty", "archived"):
            raise HTTPException(400, "Status is active, empty or archived")
        if "remaining_g" in vals and vals["remaining_g"] is not None and sp["remaining_g"] is not None:
            delta = sp["remaining_g"] - vals["remaining_g"]
            if abs(delta) > 0.05:
                db.insert("usage", {"spool_id": sid, "profile_id": sp["profile_id"], "kind": "adjust",
                                    "job": "Set by hand", "grams": delta, "counted_g": delta})
        db.update("spools", sid, vals)
        return spool_view(get_spool(sid))

    class WeighIn(BaseModel):
        gross_g: float
        tare_g: float | None = None

    @app.post("/api/spools/{sid}/weigh")
    def weigh_spool(sid: int, body: WeighIn):
        """You put the spool (filament and all) on a scale.

        - Empty spool weight known: what's left = reading minus the empty spool.
        - A new, unused spool: the empty spool weight is worked out (reading minus the full amount).
        - Otherwise: the reading is compared with the last one. What the scale says you used is
          checked against what Orca counted in between, and the count is corrected.
        - First reading of a used spool: kept as the starting point for next time.
        """
        sp = get_spool(sid)
        tare = body.tare_g if body.tare_g is not None else sp.get("tare_g")
        gross = round(body.gross_g, 1)
        if gross <= 0:
            raise HTTPException(400, "Enter what the scale reads, in grams")
        before = sp["remaining_g"]
        prev = db.one("SELECT * FROM usage WHERE spool_id = ? AND kind = 'weigh' AND "
                      "json_extract(data, '$.gross_g') IS NOT NULL ORDER BY id DESC LIMIT 1", (sid,))
        printed = db.one("SELECT COUNT(*) AS n FROM usage WHERE spool_id = ? AND kind = 'print' AND counted_g > 0",
                         (sid,))["n"]
        out: dict = {"gross_g": gross}
        if tare is not None:
            left = spools.from_weighing(gross, tare)
            out.update(mode="tare", message=f"{left:g} g left (scale minus the {tare:g} g empty spool)")
        elif not printed and not prev and sp.get("net_g") and before is not None and abs(before - sp["net_g"]) < 0.5:
            tare = round(gross - sp["net_g"], 1)
            if tare < 0:
                raise HTTPException(400, f"That's less than the {sp['net_g']:g} g of filament a full spool has. "
                                         "Check the scale, or set how much is on the spool with Edit.")
            left = before
            out.update(mode="new", message=f"New spool: the empty spool weighs about {tare:g} g. Saved for next time.")
        elif prev:
            scale_used = round(prev["data"]["gross_g"] - gross, 1)
            counted = db.one("SELECT COALESCE(SUM(counted_g), 0) AS g FROM usage WHERE spool_id = ? AND "
                             "kind = 'print' AND id > ?", (sid, prev["id"]))["g"]
            start_left = prev["data"].get("left_after")
            left = round(max(0.0, (start_left if start_left is not None else (before or 0) + counted) - scale_used), 1)
            out.update(mode="compare", scale_used_g=scale_used, counted_g=round(counted, 1),
                       off_g=round(scale_used - counted, 1),
                       message=f"Since the last weigh: the scale says {scale_used:g} g used, Orca counted {counted:.1f} g")
        else:
            left = before
            out.update(mode="baseline", message="Saved as a starting point. Weigh it again after printing: "
                                                "the app compares the scale with what Orca counted.")
        if left is None:
            left = before
        delta = round((before or 0) - (left or 0), 2) if before is not None and left is not None else 0.0
        db.insert("usage", {"spool_id": sid, "profile_id": sp["profile_id"], "kind": "weigh",
                            "job": f"Weighed {gross:g} g", "grams": delta, "counted_g": delta,
                            "data": {"gross_g": gross, "tare_g": tare, "expected_g": before, "left_after": left,
                                     "mode": out["mode"]}})
        db.update("spools", sid, {"remaining_g": left, "tare_g": tare,
                                  "status": "empty" if left is not None and left < 1 else sp["status"]})
        return {**spool_view(get_spool(sid)), **out, "difference_g": round(delta, 1)}

    @app.delete("/api/spools/{sid}")
    def delete_spool(sid: int):
        get_spool(sid)
        db.delete("spools", sid)
        for pr in db.all("SELECT * FROM printers"):
            loaded = pr["data"].get("loaded") or {}
            if any(v and v.get("spool_id") == sid for v in loaded.values()):
                for v in loaded.values():
                    if v and v.get("spool_id") == sid:
                        v["spool_id"] = None
                db.update("printers", pr["id"], {"data": pr["data"]})
        return {"ok": True}

    class DryIn(BaseModel):
        temp_c: float | None = None
        hours: float | None = None
        notes: str | None = None

    @app.post("/api/spools/{sid}/dry")
    def dry_spool(sid: int, body: DryIn):
        """You dried this spool: the re-dry countdown starts again."""
        get_spool(sid)
        db.insert("dry_log", {"spool_id": sid, "temp_c": body.temp_c, "hours": body.hours, "notes": body.notes})
        return spool_view(get_spool(sid))

    @app.get("/api/spools/{sid}/dry")
    def dry_history(sid: int):
        get_spool(sid)
        return db.all("SELECT * FROM dry_log WHERE spool_id = ? ORDER BY id DESC", (sid,))

    @app.get("/api/restock")
    def restock(threshold_g: float = 150):
        """Filaments running low: what's left across their open spools is under the threshold
        (or under 20% of a spool), and there's no full spool waiting."""
        groups: dict = {}
        for sp in db.all("SELECT * FROM spools WHERE status = 'active'"):
            key = ("p", sp["profile_id"]) if sp["profile_id"] else ("f", sp["filament_id"])
            groups.setdefault(key, []).append(sp)
        out = []
        for key, sps in groups.items():
            views = [spool_view(x) for x in sps]
            left = sum(x["remaining_g"] or 0 for x in sps)
            full = [x for x in sps if x["net_g"] and x["remaining_g"] is not None and x["remaining_g"] >= x["net_g"] - 0.5
                    and not x.get("opened")]
            net = max((x["net_g"] or 0) for x in sps) or 1000
            if full or (left >= threshold_g and left >= 0.2 * net):
                continue
            v = views[0]
            out.append({"name": v["name"], "material": v["material"], "colour": v["colour"], "left_g": round(left, 1),
                        "spools": [x["label"] for x in views], "store_url": v["store_url"],
                        "price_per_g": v["price_per_g"], "currency": v["currency"],
                        "profile_id": sps[0]["profile_id"], "filament_id": sps[0]["filament_id"]})
        out.sort(key=lambda x: x["left_g"])
        return out

    # ---------------------------------------------------------------- alerts
    app.state.notify = None  # set by the desktop app: shows a Windows notification from the tray icon
    app.state.ask_print_anyway = ask.print_anyway  # "Print anyway?" for the Flatpak hook (tests replace it)
    NOTIFY_KINDS = {"fit": "Won't fit", "low": "Not enough filament", "new_filament": "New filament in Orca", "share": "From a friend",
                    "fan": "Stepper driver fan"}

    def alert(kind: str, message: str, data: dict | None = None) -> None:
        db.insert("alerts", {"kind": kind, "message": message, "data": data or {}})
        if app.state.notify and kind in NOTIFY_KINDS:
            try:
                app.state.notify(NOTIFY_KINDS[kind], message)
            except Exception:  # noqa: BLE001 - a notification never breaks anything
                pass

    @app.get("/api/alerts")
    def list_alerts(include_seen: bool = False):
        sql = "SELECT * FROM alerts" + ("" if include_seen else " WHERE seen = 0") + " ORDER BY id DESC LIMIT 50"
        return db.all(sql)

    @app.post("/api/alerts/{aid}/seen")
    def alert_seen(aid: int):
        db.update("alerts", aid, {"seen": 1})
        return {"ok": True}

    # ------------------------------------------------------- usage from Orca
    def take(spool_id: int | None, grams: float) -> float:
        """Take grams off a spool (negative: give back). A spool never goes below 0 g, so this
        returns what was really taken, which is what an undo gives back."""
        if spool_id and grams:
            sp = db.one("SELECT * FROM spools WHERE id = ?", (spool_id,))
            if sp and sp["remaining_g"] is not None:
                left = max(0.0, round(sp["remaining_g"] - grams, 2))
                vals = {"remaining_g": left}
                if grams > 0 and not sp.get("opened"):
                    vals["opened"] = time.time()
                db.update("spools", spool_id, vals)
                return round(sp["remaining_g"] - left, 2)
        return 0.0

    def pick_spool(profile_id: int | None, loaded: dict | None) -> int | None:
        if loaded and loaded.get("spool_id") and db.one("SELECT id FROM spools WHERE id = ?", (loaded["spool_id"],)):
            return loaded["spool_id"]
        if not profile_id:
            return None
        active = db.all("SELECT id FROM spools WHERE profile_id = ? AND status = 'active' ORDER BY number", (profile_id,))
        if len(active) == 1:
            return active[0]["id"]
        if active:  # several open: the one used last
            last = db.one(f"SELECT spool_id FROM usage WHERE kind = 'print' AND spool_id IN "
                          f"({','.join(str(a['id']) for a in active)}) ORDER BY id DESC LIMIT 1")
            return last["spool_id"] if last else active[0]["id"]
        return None

    class ReportIn(BaseModel):
        job: str | None = None
        usage: dict
        printer_id: int | None = None  # set when the printer itself reported it
        finished: bool = False         # already printed: no "swap the spool before printing" warning

    @app.post("/api/usage/report")
    def usage_report(body: ReportIn):
        """Orca sliced and exported (or sent) a print: take what it uses off the loaded spools."""
        u = body.usage
        slots = u.get("slots") or []
        if not slots:
            return {"recorded": [], "message": "No filament use found in that G-code"}
        job = (body.job or "Print").strip()[:200]
        recent = db.one("SELECT data FROM usage WHERE kind = 'print' AND job = ? AND created > ? ORDER BY id DESC LIMIT 1",
                        (job, time.time() - 90))
        sig = json.dumps([(s.get("slot"), s.get("grams")) for s in slots])
        if recent and recent["data"].get("sig") == sig:
            return {"recorded": [], "message": "Already counted"}
        printers_ = db.all("SELECT * FROM printers ORDER BY id")
        pr = next((x for x in printers_ if body.printer_id and x["id"] == body.printer_id), None) \
            or next((x for x in printers_ if u.get("printer") and x["data"].get("orca_printer") == u["printer"]), None) \
            or next((x for x in printers_ if x["data"].get("orca_link")), None) or (printers_[0] if printers_ else None)
        loaded_map = (pr or {}).get("data", {}).get("loaded") or {}
        out, short = [], []
        for s in slots:
            n = int(s.get("slot") or 1)
            loaded = loaded_map.get(str(n))
            prof = profile_for_preset(s.get("preset"))
            pid = prof["id"] if prof else (loaded or {}).get("profile_id")
            if loaded and prof and loaded.get("profile_id") not in (None, prof["id"]):
                loaded = None  # the G-code says another filament is in that slot
            grams = float(s.get("grams") or 0)
            sid = pick_spool(pid, loaded)
            sp = db.one("SELECT * FROM spools WHERE id = ?", (sid,)) if sid else None
            if sp and sp["remaining_g"] is not None and sp["remaining_g"] < grams and not body.finished:
                label = spool_view(sp)["label"]
                short.append({"slot": n, "spool": label, "left_g": round(sp["remaining_g"]), "needs_g": round(grams)})
                alert("low", f"T{n}: {label} has {sp['remaining_g']:.0f} g left, but {job} needs {grams:.0f} g. "
                             "Swap in a fuller spool before printing.",
                      {"spool_id": sid, "slot": n, "needs_g": grams, "left_g": sp["remaining_g"], "job": job})
            taken = take(sid, grams)
            uid = db.insert("usage", {"spool_id": sid, "profile_id": pid, "printer_id": (pr or {}).get("id"),
                                      "slot": n, "kind": "print", "job": job, "grams": grams, "counted_g": grams,
                                      "data": {"preset": s.get("preset"), "sig": sig, "colour": s.get("colour"),
                                               "taken_g": taken}})
            out.append(uid)
        return {"recorded": out, "short": short, "ask": db.get_setting("ask_when_short") is not False,
                "message": f"Counted {u.get('total_g', 0):g} g for {job}"}

    @app.post("/api/usage/raw")
    async def usage_raw(request: Request):
        """The Flatpak Orca hook posts the G-code here (see orca.sandbox_hook). If a spool is short
        it asks "Print anyway?" from here, outside the sandbox; Stop answers 409 so Orca stops."""
        raw = await request.body()
        job = Path(request.headers.get("x-orbit-job") or "Print").stem
        res = usage_report(ReportIn(job=job, usage=spools.parse_usage(spools.read_gcode_bytes(raw))))
        if res.get("short") and res.get("ask"):
            ok = await asyncio.to_thread(app.state.ask_print_anyway, job, res["short"])
            if not ok:
                for uid in res["recorded"]:
                    edit_usage(uid, UsageEdit(status="not_printed"))
                return JSONResponse({**res, "stopped": True}, status_code=409)
        return res

    @app.post("/api/usage/gcode")
    def usage_gcode(file: UploadFile = File(...)):
        """Count a G-code file you pick by hand (same as the Orca hook does)."""
        raw = file.file.read()
        return usage_report(ReportIn(job=file.filename, usage=spools.parse_usage(spools.read_gcode_bytes(raw))))

    def usage_view(r: dict) -> dict:
        sp = db.one("SELECT * FROM spools WHERE id = ?", (r["spool_id"],)) if r.get("spool_id") else None
        prof = db.one("SELECT name FROM profiles WHERE id = ?", (r["profile_id"],)) if r.get("profile_id") else None
        v = spool_view(sp) if sp else None
        ppg = (v or {}).get("price_per_g")
        return {**r, "spool": v["label"] if v else None,
                "cost": round(r["counted_g"] * ppg, 2) if ppg is not None else None,
                "currency": (v or {}).get("currency") or "",
                "filament": prof["name"].split(" @")[0] if prof else (r["data"] or {}).get("preset")}

    @app.get("/api/usage/stats")
    def usage_stats(weeks: int = 12):
        """Filament used over time: per week, per filament, per printer, with cost where there's a price."""
        from datetime import date, datetime, timedelta
        weeks = max(1, min(int(weeks), 104))
        today = date.today()
        start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)  # Mondays
        since = datetime.combine(start, datetime.min.time()).timestamp()
        rows = [usage_view(r) for r in db.all(
            "SELECT * FROM usage WHERE kind = 'print' AND counted_g > 0 AND created >= ? ORDER BY created", (since,))]
        week = {(start + timedelta(weeks=i)).isoformat(): {"grams": 0.0, "cost": 0.0, "prints": 0} for i in range(weeks)}
        by_fil: dict[str, dict] = {}
        by_pr: dict[str, dict] = {}
        jobs = set()
        currencies: dict[str, int] = {}
        printers_ = {pr["id"]: pr["name"] for pr in db.all("SELECT id, name FROM printers")}
        for r in rows:
            d = date.fromtimestamp(r["created"])
            wk = (d - timedelta(days=d.weekday())).isoformat()
            g, c = r["counted_g"], r["cost"] or 0.0
            if wk in week:
                week[wk]["grams"] += g
                week[wk]["cost"] += c
            name = r["filament"] or "Unknown filament"
            f = by_fil.setdefault(name, {"name": name, "grams": 0.0, "cost": 0.0, "prints": 0, "colour": (r["data"] or {}).get("colour")})
            f["grams"] += g
            f["cost"] += c
            f["prints"] += 1
            pname = printers_.get(r["printer_id"], "Unknown printer")
            pp = by_pr.setdefault(pname, {"name": pname, "grams": 0.0, "cost": 0.0, "prints": 0})
            pp["grams"] += g
            pp["cost"] += c
            pp["prints"] += 1
            key = (r["job"], int(r["created"] // 60))
            if key not in jobs and wk in week:
                week[wk]["prints"] += 1
            jobs.add(key)
            if r["currency"]:
                currencies[r["currency"]] = currencies.get(r["currency"], 0) + 1
        tidy = lambda x: {**x, "grams": round(x["grams"], 1), "cost": round(x["cost"], 2)}  # noqa: E731
        total_g = sum(r["counted_g"] for r in rows)
        priced = [r for r in rows if r["cost"] is not None]
        return {"weeks": [{"week": k, **tidy(v)} for k, v in week.items()],
                "by_filament": sorted((tidy(v) for v in by_fil.values()), key=lambda x: -x["grams"]),
                "by_printer": sorted((tidy(v) for v in by_pr.values()), key=lambda x: -x["grams"]),
                "total_g": round(total_g, 1), "prints": len(jobs),
                "cost": round(sum(r["cost"] for r in priced), 2), "priced_share": round(len(priced) / len(rows), 2) if rows else 0,
                "currency": max(currencies, key=currencies.get) if currencies else "", "since": start.isoformat()}

    @app.get("/api/usage")
    def list_usage(spool_id: int | None = None, limit: int = 50):
        if spool_id:
            rows = db.all("SELECT * FROM usage WHERE spool_id = ? ORDER BY id DESC LIMIT ?", (spool_id, limit))
        else:
            rows = db.all("SELECT * FROM usage WHERE kind = 'print' ORDER BY id DESC LIMIT ?", (limit,))
        return [usage_view(r) for r in rows]

    @app.get("/api/usage/page")
    def usage_page(size: int = 10, page: int = 1):
        """Recent prints a page at a time (10, 25, 50 or 100 a page), newest first."""
        if size not in (10, 25, 50, 100):
            raise HTTPException(400, "size must be 10, 25, 50 or 100")
        total = db.one("SELECT COUNT(*) AS n FROM usage WHERE kind = 'print'")["n"]
        pages = max(1, -(-total // size))
        page = min(max(1, page), pages)
        rows = db.all("SELECT * FROM usage WHERE kind = 'print' ORDER BY id DESC LIMIT ? OFFSET ?", (size, (page - 1) * size))
        return {"items": [usage_view(r) for r in rows], "total": total, "page": page, "pages": pages, "size": size}

    class UsageEdit(BaseModel):
        status: str | None = None     # counted, not_printed, failed
        percent: float | None = None  # how far a failed print got
        spool_id: int | None = None

    @app.put("/api/usage/{uid}")
    def edit_usage(uid: int, body: UsageEdit):
        """Fix a print's count: it didn't print, failed part way, or used another spool."""
        r = db.one("SELECT * FROM usage WHERE id = ?", (uid,))
        if not r or r["kind"] != "print":
            raise HTTPException(404, "Print not found")
        vals = body.model_dump(exclude_unset=True)
        status = vals.get("status", r["status"])
        if status not in ("counted", "not_printed", "failed"):
            raise HTTPException(400, "Status is counted, not_printed or failed")
        pct = vals.get("percent", (r["data"] or {}).get("percent", 100))
        counted = {"counted": r["grams"], "not_printed": 0.0,
                   "failed": round(r["grams"] * max(0.0, min(100.0, pct or 0)) / 100, 2)}[status]
        new_spool = vals["spool_id"] if "spool_id" in vals else r["spool_id"]
        if new_spool and new_spool != r["spool_id"]:
            get_spool(new_spool)
        # give back what was really taken from the old spool, then take from the right one
        take(r["spool_id"], -(r["data"] or {}).get("taken_g", r["counted_g"]))
        taken = take(new_spool, counted)
        data = {**(r["data"] or {}), "percent": pct, "taken_g": taken}
        db.update("usage", uid, {"status": status, "counted_g": counted, "spool_id": new_spool, "data": data})
        return usage_view(db.one("SELECT * FROM usage WHERE id = ?", (uid,)))

    # ------------------------------------------------- usage from the printer (Moonraker)
    app.state.printer_jobs = {}  # printer id → last check: ok / error, address, recent jobs
    app.state.printer_get = None  # tests replace how Orbit talks to the printer

    def printer_host(pr: dict) -> tuple[str | None, str | None]:
        """The printer's network address: the one you typed, else the one saved in Orca."""
        d = pr["data"] or {}
        if d.get("host"):
            return d["host"], "you"
        if d.get("orca_printer"):
            try:
                h = moonraker.host_from_orca(d["orca_printer"])
            except OSError:
                h = None
            if h:
                return h, "orca"
        return None, None

    def _mk(kw_get):
        return {"get": kw_get} if kw_get else {}

    def match_hook_rows(pr: dict, job: dict, total: float) -> list[dict]:
        """Rows the Orca hook already counted for this print: same grams, reported shortly before it started."""
        start = float(job.get("start_time") or time.time())
        end = float(job.get("end_time") or time.time())
        rows = db.all("SELECT * FROM usage WHERE kind = 'print' AND created BETWEEN ? AND ? ORDER BY id",
                      (start - 12 * 3600, end + 60))
        groups: dict = {}
        for r in rows:
            d = r["data"] or {}
            if d.get("printer_job") or (r["printer_id"] not in (None, pr["id"])):
                continue
            groups.setdefault((d.get("sig"), r["job"]), []).append(r)
        best = None
        for g in groups.values():
            grams = sum(x["grams"] for x in g)
            if abs(grams - total) <= max(0.5, total * 0.01) and (best is None or g[-1]["id"] > best[-1]["id"]):
                best = g
        return best or []

    def count_printer_job(pr: dict, base: str, job: dict, get=None) -> dict:
        """Count one job from the printer's history (or link it to what the Orca hook already counted)."""
        jid = str(job.get("job_id"))
        usage = moonraker.job_usage(base, job, **_mk(get))
        share = 1.0 if job.get("status") == "in_progress" else moonraker.finished_share(job)  # printing: all of it, fixed at the end
        total = float(usage.get("total_g") or sum(float(s.get("grams") or 0) for s in usage.get("slots") or []))
        rows = match_hook_rows(pr, job, total)
        how = "hook"
        if not rows:
            if not usage.get("slots"):
                return {"job_id": jid, "how": "nothing", "message": "No filament use found in its G-code"}
            res = usage_report(ReportIn(job=moonraker.job_name(job), usage=usage, printer_id=pr["id"], finished=True))
            rows = [db.one("SELECT * FROM usage WHERE id = ?", (uid,)) for uid in res["recorded"]]
            how = "printer"
        for r in rows:
            db.update("usage", r["id"], {"data": {**(r["data"] or {}), "printer_job": jid, "printer_status": job.get("status")}})
            if share < 1:  # cancelled or failed part way: count only what it used
                edit_usage(r["id"], UsageEdit(status="failed" if share > 0 else "not_printed", percent=round(share * 100, 1)))
        return {"job_id": jid, "how": how, "rows": [r["id"] for r in rows], "share": share}

    def job_view(job: dict, counted: set) -> dict:
        jid = str(job.get("job_id"))
        return {"job_id": jid, "name": moonraker.job_name(job), "status": job.get("status"),
                "start": job.get("start_time"), "end": job.get("end_time"),
                "used_mm": job.get("filament_used"), "share": round(moonraker.finished_share(job) * 100),
                "counted": jid in counted}

    def sync_printer_jobs(pr: dict, get=None) -> dict:
        """Count every job that finished since Orbit started watching this printer."""
        get = get or app.state.printer_get
        host, source = printer_host(pr)
        st = {"printer_id": pr["id"], "host": host, "source": source, "ok": False, "error": None,
              "checked_at": time.time(), "jobs": [], "counted_now": []}
        app.state.printer_jobs[pr["id"]] = st
        if not host:
            st["error"] = "No network address for this printer yet."
            return st
        try:
            base = moonraker.connect(host, **_mk(get))
            jobs = moonraker.history(base, **_mk(get))
        except moonraker.PrinterError as e:
            st["error"] = str(e)
            return st
        except (OSError, ValueError) as e:
            st["error"] = f"Couldn't read the printer's history ({e})"
            return st
        state = db.get_setting("printer_jobs") or {}
        mine = state.get(str(pr["id"])) or {}
        since = mine.get("since") or time.time()  # jobs before Orbit watched: listed, counted only if you ask
        counted = set(mine.get("counted") or [])
        printing = dict(mine.get("printing") or {})  # job id → usage rows, counted when the print started
        for job in reversed(jobs):  # oldest first
            jid = str(job.get("job_id"))
            status = job.get("status")
            if jid in printing and status != "in_progress":  # it's over: a cancel or failure gives back what it didn't use
                share = moonraker.finished_share(job)
                for uid in printing.pop(jid):
                    r = db.one("SELECT * FROM usage WHERE id = ?", (uid,))
                    if not r:
                        continue
                    db.update("usage", uid, {"data": {**(r["data"] or {}), "printer_status": status}})
                    if share < 1 and r["status"] == "counted":
                        edit_usage(uid, UsageEdit(status="failed" if share > 0 else "not_printed", percent=round(share * 100, 1)))
                st["counted_now"].append({"job_id": jid, "how": "finished", "share": share})
                continue
            ended = float(job.get("end_time") or 0)
            if status == "in_progress":
                # counted as soon as it starts, so the spools are right while it prints (one that was already
                # printing when Orbit first looked counts too: it's the print on the bed now)
                if jid in counted:
                    continue
            elif jid in counted or not ended or ended < since:
                continue
            try:
                r = count_printer_job(pr, base, job, get)
            except urllib_error.HTTPError as e:
                if e.code != 404:
                    continue  # try again next time
                r = {"job_id": jid, "how": "gone"}  # the file was deleted from the printer
            except (OSError, ValueError):
                continue
            counted.add(jid)
            if status == "in_progress" and r.get("rows"):
                printing[jid] = r["rows"]
            st["counted_now"].append(r)
        state[str(pr["id"])] = {"since": since, "counted": sorted(counted, key=lambda x: (len(x), x))[-400:], "printing": printing}
        db.set_setting("printer_jobs", state)
        st.update(ok=True, base=base, since=since, jobs=[job_view(j, counted) for j in jobs[:15]])
        return st

    printer_sync_at: dict = {}

    def keep_printer_jobs(force: bool = False) -> None:
        """Every minute: count prints that finished on each printer Orbit can reach."""
        for pr in db.all("SELECT * FROM printers ORDER BY id"):
            if not force and time.time() - printer_sync_at.get(pr["id"], 0) < 60:
                continue
            printer_sync_at[pr["id"]] = time.time()
            if printer_host(pr)[0]:
                sync_printer_jobs(pr)

    @app.get("/api/printers/{pid}/jobs")
    def printer_jobs(pid: int):
        pr = db.one("SELECT * FROM printers WHERE id = ?", (pid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        return sync_printer_jobs(pr)

    class HostIn(BaseModel):
        host: str | None = None

    @app.put("/api/printers/{pid}/host")
    def set_printer_host(pid: int, body: HostIn):
        """The printer's address on your network, e.g. 192.168.1.50 (empty: use the one saved in Orca)."""
        pr = db.one("SELECT * FROM printers WHERE id = ?", (pid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        host = (body.host or "").strip()
        db.update("printers", pid, {"data": {**pr["data"], "host": host or None}})
        return sync_printer_jobs(db.one("SELECT * FROM printers WHERE id = ?", (pid,)))

    # ------------------------------------------------- live: camera, lights, home, level
    app.state.printer_post = None     # tests replace how Orbit sends commands to the printer
    app.state.printer_actions = {}    # printer id → the home / level running now (or just finished)

    def printer_base(pid: int) -> tuple[dict, str]:
        pr = db.one("SELECT * FROM printers WHERE id = ?", (pid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        host, _ = printer_host(pr)
        if not host:
            raise HTTPException(400, "Set the printer's network address first (Printers → Set up)")
        try:
            return pr, moonraker.connect(host, **_mk(app.state.printer_get))
        except moonraker.PrinterError as e:
            raise HTTPException(502, f"Can't reach the printer: {e}") from e

    def live_state(base: str) -> dict:
        get = app.state.printer_get
        objs = moonraker.objects(base, **_mk(get))
        lights = moonraker.light_objects(objs)
        st = moonraker.query(base, ["print_stats", "display_status", "toolhead"] + [l["object"] for l in lights], **_mk(get))
        ps, disp = st.get("print_stats") or {}, st.get("display_status") or {}
        return {"objects": objs, "lights": [{**l, "on": moonraker.light_on(l["kind"], st.get(l["object"]) or {}),
                                            "channels": len(((st.get(l["object"]) or {}).get("color_data") or [[0, 0, 0]])[0])}
                                           for l in lights],
                "state": ps.get("state") or "standby", "file": ps.get("filename") or None,
                "progress": round(float(disp.get("progress") or 0) * 100, 1),
                "homed": (st.get("toolhead") or {}).get("homed_axes") or "", "level_steps": moonraker.level_steps(objs)}

    @app.get("/api/printers/{pid}/live")
    def printer_live(pid: int):
        """Camera, lights, and what the printer is doing, for the Printers page."""
        _pr, base = printer_base(pid)
        try:
            live = live_state(base)
        except (OSError, ValueError) as e:
            raise HTTPException(502, f"The printer didn't answer: {e}") from e
        live.pop("objects")
        cams = moonraker.webcams(base, **_mk(app.state.printer_get))
        still = None
        if not cams:  # not listed in Moonraker (the U1's stock camera): look for a camera picture instead
            still = camera_still_url(pid, base)
        return {**live, "base": base, "webcams": cams, "still": bool(still),
                "action": app.state.printer_actions.get(pid)}

    still_cache: dict = {}

    def camera_still_url(pid: int, base: str) -> str | None:
        hit = still_cache.get(pid)
        if hit and hit["base"] == base and time.time() - hit["at"] < 300:
            return hit["url"]
        url = moonraker.find_still(base, **_mk(app.state.printer_get))
        still_cache[pid] = {"base": base, "url": url, "at": time.time()}
        return url

    app.state.camera_wake = None  # tests replace how Orbit wakes the camera
    cam_wake: dict = {}           # printer id → {"at": last wake sent, "ok": bool, "error": str | None}

    def keep_camera_awake(pid: int, base: str) -> dict:
        """While someone's looking, ask the stock camera to keep renewing its picture: now, then every 50 s
        (it renews for about a minute after each ask). Nobody looking: no asks, and it goes back to sleep."""
        st = cam_wake.setdefault(pid, {"at": 0.0, "ok": None, "error": None, "busy": False})
        if st["busy"] or time.time() - st["at"] < 50:
            return st
        st.update(at=time.time(), busy=True)

        def work():
            try:
                (app.state.camera_wake or moonraker.wake_camera)(base)
                st.update(ok=True, error=None)
            except Exception as e:  # noqa: BLE001 - not a U1, or an older firmware: say so, try again later
                st.update(ok=False, error=str(e))
            finally:
                st["busy"] = False

        import threading
        threading.Thread(target=work, name="camera-wake", daemon=True).start()
        return st

    @app.get("/api/printers/{pid}/camera.jpg")
    def camera_still(pid: int):
        """The printer's latest camera picture, for printers whose camera Moonraker doesn't list."""
        _pr, base = printer_base(pid)
        url = camera_still_url(pid, base)
        if not url:
            raise HTTPException(404, "No camera picture on this printer")
        wake = keep_camera_awake(pid, base) if url.endswith("/camera/monitor.jpg") else None
        try:
            data, age = moonraker.read_still(url, **_mk(app.state.printer_get))
        except (OSError, ValueError) as e:
            still_cache.pop(pid, None)
            raise HTTPException(502, f"The camera picture didn't load: {e}") from e
        headers = {"Cache-Control": "no-store"}
        if age is not None:
            headers["X-Picture-Age"] = str(int(age))
        if wake:
            headers["X-Camera-Wake"] = "waking" if wake["busy"] or time.time() - wake["at"] < 12 and wake["ok"] is not False \
                else "ok" if wake["ok"] else f"failed: {wake['error'] or ''}"[:200].encode("ascii", "replace").decode()
        return Response(data, media_type="image/jpeg", headers=headers)

    class ControlIn(BaseModel):
        action: str               # light | home | level
        light: str | None = None  # which light (its Klipper object), for action light
        on: bool | None = None

    @app.post("/api/printers/{pid}/control")
    def printer_control(pid: int, body: ControlIn):
        """Turn a light on or off, home the printer, or level the bed (not while it prints)."""
        _pr, base = printer_base(pid)
        post = app.state.printer_post or moonraker._post
        try:
            live = live_state(base)
        except (OSError, ValueError) as e:
            raise HTTPException(502, f"The printer didn't answer: {e}") from e
        if body.action == "light":
            light = next((l for l in live["lights"] if l["object"] == body.light), None) or (live["lights"][0] if live["lights"] else None)
            if not light:
                raise HTTPException(404, "No lights found in this printer's Klipper setup")
            on = (not light["on"]) if body.on is None else body.on
            try:
                moonraker.run_gcode(base, moonraker.light_gcode(light, on, light["channels"]), post, timeout=20)
            except (OSError, ValueError) as e:
                raise HTTPException(502, f"The printer didn't take it: {e}") from e
            return {"ok": True, "light": light["object"], "on": on}
        if body.action not in ("home", "level"):
            raise HTTPException(400, "action is light, home or level")
        if live["state"] in ("printing", "paused"):
            raise HTTPException(409, "It's printing: home and bed levelling wait until the print is done")
        running = app.state.printer_actions.get(pid)
        if running and running["state"] == "running":
            raise HTTPException(409, f"Still busy: {running['label']}")
        if body.action == "home":
            steps, label = ["G28"], "Homing"
        else:
            steps, label = live["level_steps"], "Levelling the bed"
            if not steps:
                raise HTTPException(400, "This printer's Klipper setup has no bed levelling (no bed_mesh, z_tilt or "
                                    "quad_gantry_level). Use the printer's own screen.")
        job = {"action": body.action, "label": label, "steps": steps, "state": "running", "started": time.time(), "message": None}
        app.state.printer_actions[pid] = job

        def work():
            try:
                for step in steps:
                    job["message"] = step
                    moonraker.run_gcode(base, step, post)
                job.update(state="done", message="Done", ended=time.time())
            except Exception as e:  # noqa: BLE001
                job.update(state="error", message=f"Stopped at {job['message']}: {e}", ended=time.time())

        import threading
        threading.Thread(target=work, name=f"printer-{body.action}", daemon=True).start()
        return {"ok": True, "action": job}

    # ------------------------------------------------- upgrades: the light bar, the stepper driver fan
    # Kept in settings, not in the printer's data: editing or re-linking a printer can't drop them.
    app.state.upgrade_http = None  # tests replace how Orbit talks to the add-ons

    def upgrade_of(pid: int, kind: str) -> dict:
        if kind not in upgrades.KINDS:
            raise HTTPException(404, "Orbit doesn't know that upgrade")
        if not db.one("SELECT id FROM printers WHERE id = ?", (pid,)):
            raise HTTPException(404, "Printer not found")
        return db.get_setting("upgrades", {}).get(str(pid), {}).get(kind) or {}

    def upgrade_call(fn, *args):
        try:
            return fn(*args, **({"http": app.state.upgrade_http} if app.state.upgrade_http else {}))
        except upgrades.UpgradeError as e:
            raise HTTPException(502 if isinstance(e, upgrades.NoAnswer) else 400, str(e)) from e

    def save_upgrade(pid: int, kind: str, value: dict | None) -> None:
        fitted = db.get_setting("upgrades", {})
        mine = fitted.setdefault(str(pid), {})
        if value is None:
            mine.pop(kind, None)
        else:
            mine[kind] = value
        db.set_setting("upgrades", fitted)

    @app.get("/api/upgrades")
    def list_upgrades():
        """The upgrades Orbit knows, and which ones each printer has."""
        return {"kinds": upgrades.KINDS, "printers": db.get_setting("upgrades", {})}

    class UpgradeIn(BaseModel):
        installed: bool
        host: str | None = None

    @app.put("/api/printers/{pid}/upgrades/{kind}")
    def set_upgrade(pid: int, kind: str, body: UpgradeIn):
        """Say a printer has an upgrade (and where it is), or that it doesn't: its controls are then hidden."""
        before = upgrade_of(pid, kind)
        try:
            host = upgrades.clean_host(body.host) if body.host is not None else before.get("host")
        except upgrades.UpgradeError as e:
            raise HTTPException(400, str(e)) from e
        save_upgrade(pid, kind, {"host": host or None} if body.installed else None)
        return {"installed": body.installed, "host": host or None}

    @app.post("/api/printers/{pid}/upgrades/{kind}/find")
    def find_upgrade(pid: int, kind: str):
        """Look for the upgrade on your network. One match is saved; more than one is yours to pick from."""
        upgrade_of(pid, kind)
        host, _ = printer_host(db.one("SELECT * FROM printers WHERE id = ?", (pid,)))
        found = upgrade_call(upgrades.find, kind, [host, phone.lan_ip()])
        if len(found) == 1:
            save_upgrade(pid, kind, {"host": found[0]})
        return {"found": found}

    def upgrade_host(pid: int, kind: str) -> str:
        host = upgrade_of(pid, kind).get("host")
        if not host:
            raise HTTPException(409, "Orbit doesn't know its address yet: find it, or type it in Settings → Upgrades")
        return host

    @app.get("/api/printers/{pid}/upgrades/{kind}")
    def read_upgrade(pid: int, kind: str):
        host = upgrade_host(pid, kind)
        return {**upgrade_call(upgrades.read, kind, host), "host": host}

    fan_history = upgrades.FanHistory()
    app.state.fan_history = fan_history

    def sample_fans() -> None:
        fans = {pid: u["driver_fan"]["host"] for pid, u in db.get_setting("upgrades", {}).items()
                if (u.get("driver_fan") or {}).get("host")}
        said = fan_history.sample(fans, **({"http": app.state.upgrade_http} if app.state.upgrade_http else {}))
        save_fans()
        for pid, what, f in fan_watch.check(said, fans, mid_print):
            fan_alert(pid, what, f)

    def save_fans(everything: bool = False) -> None:
        rows = fan_history.to_save(everything)
        if rows:
            db.log_fans(rows, fan_history.DAYS)

    app.state.save_fans = save_fans

    app.state.sample_fans = sample_fans
    fan_watch = upgrades.FanWatch()
    app.state.fan_watch = fan_watch

    def mid_print(pid: str) -> bool:
        """Is this printer printing (or paused)? Not linked, or switched off: no."""
        try:
            _pr, base = printer_base(int(pid))
            st = moonraker.query(base, ["print_stats"], **_mk(app.state.printer_get))
        except (HTTPException, OSError, ValueError):
            return False
        return (st.get("print_stats") or {}).get("state") in ("printing", "paused")

    def fan_alert(pid: str, what: str, f: dict | None) -> None:
        pr = db.one("SELECT name FROM printers WHERE id = ?", (int(pid),))
        name = pr["name"].split(" (")[0] if pr else "your printer"
        temp = f" The drivers are at {f['driver_temp']:.0f} °C." if f and f["driver_temp"] is not None else ""
        message = {
            "stalled": f"The stepper driver fan on {name} isn't turning.{temp} Check for a loose plug or something in the blades.",
            "hot": f"The stepper drivers on {name} are hot:{temp.removeprefix(' The drivers are at').removesuffix('.')}. Check the fan is running and its air isn't blocked.",
            "gone": f"The stepper driver fan on {name} stopped answering during a print. Check it has power and is turning.",
        }[what]
        for a in db.all("SELECT * FROM alerts WHERE kind = 'fan' AND seen = 0"):
            if (a["data"] or {}).get("printer_id") == int(pid) and a["data"].get("problem") == what:
                return  # you haven't dismissed the last one yet
        alert("fan", message, {"printer_id": int(pid), "problem": what})

    def _fan_loop():
        while not share_stop.wait(fan_history.EVERY):
            try:
                sample_fans()
            except Exception:  # noqa: BLE001 - a graph must never stop the app
                pass

    @app.get("/api/printers/{pid}/upgrades/driver_fan/history")
    def fan_graph(pid: int, minutes: int = 10):
        return fan_history.points(str(pid), upgrade_host(pid, "driver_fan"), minutes,
                                  saved=lambda start, end: db.fan_rows(pid, start, end))

    @app.post("/api/printers/{pid}/upgrades/{kind}")
    def change_upgrade(pid: int, kind: str, body: dict):
        host = upgrade_host(pid, kind)
        return {**upgrade_call(upgrades.change, kind, host, body), "host": host}

    @app.post("/api/printers/{pid}/jobs/{jid}/count")
    def count_old_job(pid: int, jid: str):
        """Count a print from before Orbit was watching the printer (you choose which)."""
        pr = db.one("SELECT * FROM printers WHERE id = ?", (pid,))
        if not pr:
            raise HTTPException(404, "Printer not found")
        host, _ = printer_host(pr)
        if not host:
            raise HTTPException(400, "Set the printer's network address first")
        get = app.state.printer_get
        try:
            base = moonraker.connect(host, **_mk(get))
            job = next((j for j in moonraker.history(base, limit=100, **_mk(get)) if str(j.get("job_id")) == jid), None)
        except (moonraker.PrinterError, OSError, ValueError) as e:
            raise HTTPException(502, f"Couldn't reach the printer: {e}") from e
        if not job:
            raise HTTPException(404, "That print isn't in the printer's history any more")
        state = db.get_setting("printer_jobs") or {}
        mine = state.get(str(pid)) or {}
        if jid in (mine.get("counted") or []):
            raise HTTPException(409, "Already counted")
        try:
            r = count_printer_job(pr, base, job, get)
        except urllib_error.HTTPError as e:
            raise HTTPException(404 if e.code == 404 else 502, "Its G-code isn't on the printer any more, so Orbit can't tell "
                                "what it used" if e.code == 404 else f"The printer said {e.code}") from e
        mine["counted"] = (mine.get("counted") or []) + [jid]
        mine.setdefault("since", time.time())
        state[str(pid)] = mine
        db.set_setting("printer_jobs", state)
        return r

    def count_pending_usage() -> None:
        """Prints Orca reported while the app was closed."""
        pending = DATA_DIR / "pending_usage.jsonl"
        if db_path is not None or not pending.exists():  # tests use their own database
            return
        try:
            lines = pending.read_text(encoding="utf-8").splitlines()
            pending.unlink()
        except OSError:
            return
        for line in lines:
            try:
                usage_report(ReportIn(**json.loads(line)))
            except (ValueError, TypeError, HTTPException):
                continue

    def hook_command() -> str:
        if orca.install_kind() == "flatpak":
            return orca.sandbox_hook(phone.PORT)
        if os.environ.get("APPIMAGE"):  # the AppImage file itself; sys.executable is a temporary mount
            return f'"{os.environ["APPIMAGE"]}" --report'
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --report'
        return f'"{sys.executable}" "{Path(__file__).resolve().parent.parent / "run.py"}" --report'

    hook_state = {"at": 0.0, "added": []}

    def keep_hook(force: bool = False) -> list[str]:
        """Keep the usage hook in every process preset of yours, so new ones get it too (every 30 s)."""
        if not force and (time.time() - hook_state["at"] < 30 or db.get_setting("hook_auto") is False):
            return []
        hook_state["at"] = time.time()
        try:
            added = orca.ensure_hook(hook_command())
        except OSError:
            return []
        if added:
            hook_state["added"] = (added + hook_state["added"])[:20]
        return added

    def current_process() -> str | None:
        conf = orca_link.read_conf()
        printer = (conf.get("presets") or {}).get("machine")
        for e in conf.get("orca_presets") or []:
            if isinstance(e, dict) and e.get("machine") == printer and e.get("process"):
                return str(e["process"])
        return (conf.get("presets") or {}).get("process")

    # ------------------------------------------------ will it fit?
    fit_state = {"key": None, "result": None, "at": 0.0}

    def fit_check(path: Path | None = None) -> dict:
        """The plate just sliced in Orca against the spools in each toolhead."""
        path = path or fit.latest_slice()
        if not path:
            return {"found": False, "message": "Slice a plate in Orca and it shows up here (nothing sliced in the last 12 hours)."}
        try:
            key = (str(path), path.stat().st_mtime)
        except OSError:
            return {"found": False, "message": "The sliced plate went away (Orca cleans up when it closes)."}
        if fit_state["key"] == key and time.time() - fit_state["at"] < 5:
            return fit_state["result"]
        u = fit.read_slice(path)
        printers_ = db.all("SELECT * FROM printers ORDER BY id")
        pr = next((x for x in printers_ if u.get("printer") and x["data"].get("orca_printer") == u["printer"]), None) \
            or next((x for x in printers_ if x["data"].get("orca_link")), None) or (printers_[0] if printers_ else None)
        loaded = (pr or {}).get("data", {}).get("loaded") or {}
        rows = []
        for sl in u["slots"]:
            n = sl["slot"]
            here = loaded.get(str(n)) or {}
            prof = profile_for_preset(sl.get("preset"))
            sid = here.get("spool_id") if not prof or here.get("profile_id") in (None, prof["id"]) else None
            if sid is None and prof:
                sid = pick_spool(prof["id"], None)
            sp = db.one("SELECT * FROM spools WHERE id = ?", (sid,)) if sid else None
            left = sp["remaining_g"] if sp else None
            rows.append({"slot": n, "needs_g": round(sl["grams"], 1), "preset": clean_orca_name(sl.get("preset")),
                         "colour": sl.get("colour"), "spool": spool_view(sp)["label"] if sp else None,
                         "left_g": round(left, 1) if left is not None else None,
                         "after_g": round(left - sl["grams"], 1) if left is not None else None,
                         "verdict": fit.verdict(sl["grams"], left),
                         "mismatch": bool(prof and here.get("profile_id") and here.get("profile_id") != prof["id"]),
                         "loaded": (here.get("name") or "").split(" @")[0] or None})
        order = ["short", "unknown", "tight", "ok"]
        worst = min((r["verdict"] for r in rows), key=order.index, default="ok")
        result = {"found": True, "printer": pr["name"] if pr else None, "sliced_at": u["sliced_at"], "print_time": u.get("print_time"),
                  "total_g": u["total_g"], "slots": rows, "verdict": worst}
        if worst == "short" and db.get_setting("fit_told") != f"{key[0]}|{key[1]}":
            db.set_setting("fit_told", f"{key[0]}|{key[1]}")
            short = [r for r in rows if r["verdict"] == "short"]
            alert("fit", "Just sliced: " + "; ".join(
                f"T{r['slot']} needs {r['needs_g']:.0f} g but {r['spool']} has {r['left_g']:.0f} g" for r in short)
                + ". Swap in a fuller spool before printing.", {"slots": [r["slot"] for r in short]})
        fit_state.update(key=key, result=result, at=time.time())
        return result

    @app.get("/api/fit")
    def will_it_fit():
        return fit_check()

    # ------------------------------------------------ health check
    @app.get("/api/health")
    def health():
        """Everything Orbit needs set up, with what to do about each. ok / warn / bad / info."""
        out = []

        def add(key, title, status, detail, fix=None, fix_label=None):
            out.append({"key": key, "title": title, "status": status, "detail": detail, "fix": fix, "fix_label": fix_label})

        u = get_username()
        add("username", "Your username", "ok" if u["confirmed"] else "warn",
            f"You're {u['username']}: your filaments appear in Orca under that name." if u["confirmed"]
            else "Not chosen yet: it's the name your filaments get in Orca and what friends see.", None if u["confirmed"] else "username", "Choose")

        root = orca.config_dir()
        add("orca", "OrcaSlicer", "ok" if root and root.is_dir() else "bad",
            f"Found Orca's settings at {root}." if root and root.is_dir()
            else "Orca's settings folder wasn't found. Install OrcaSlicer and open it once, then check again.")

        prs = db.all("SELECT * FROM printers ORDER BY id")
        linked = [pr for pr in prs if pr["data"].get("orca_link")]
        if not prs:
            add("printer", "Your printer", "bad", "No printer set up yet.", "setup", "Set up a printer")
        elif not linked:
            add("printer", "Your printer", "warn", f"{len(prs)} printer{'s' if len(prs) > 1 else ''}, but none linked to Orca, "
                "so Orca's filament slots don't show up here.", "link", "Link from Orca")
        else:
            add("printer", "Your printer", "ok", f"{', '.join(pr['name'] for pr in linked)} linked to Orca.")

        hook = usage_hook()
        have = sum(1 for x in hook["presets"] if x["has_hook"])
        if not hook["auto"] and not have:
            add("hook", "Counting prints from Orca", "bad", "Orca isn't set up to tell Orbit what each print uses.", "hook_on", "Turn it on")
        elif hook["current_is_system"]:
            add("hook", "Counting prints from Orca", "warn", f"Orca is using its own process preset ({hook['current_process']}), which "
                "can't hold the hook. Save it as your own preset in Orca (the save icon next to the process).", "spools", "Details")
        elif hook["presets"] and have < len(hook["presets"]):
            add("hook", "Counting prints from Orca", "warn" if not hook["auto"] else "ok",
                f"{have} of {len(hook['presets'])} process presets have the hook." + (" The rest get it within 30 s." if hook["auto"] else ""),
                None if hook["auto"] else "hook_on", "Add it to all")
        else:
            add("hook", "Counting prints from Orca", "ok" if have else "warn",
                f"All {have} of your process presets have the hook." if have else "You don't have process presets of your own yet: save one in Orca.")

        for pr in prs:
            pj = app.state.printer_jobs.get(pr["id"]) or {}
            host = pj.get("host") or printer_host(pr)[0]
            if pj.get("ok"):
                add(f"printer_jobs_{pr['id']}", f"Counting prints from {pr['name']}", "ok",
                    f"Reading {pr['name']}'s print history at {host}: every print is counted, however it was sent.")
            elif host and pj:
                add(f"printer_jobs_{pr['id']}", f"Counting prints from {pr['name']}", "warn",
                    f"Can't reach it at {host}: {pj.get('error')}. Prints are only counted through Orca's hook until it's back.",
                    "printers", "Check")
            elif not host:
                add(f"printer_jobs_{pr['id']}", f"Counting prints from {pr['name']}", "warn" if pr["data"].get("orca_link") else "info",
                    "No network address yet, so only prints that go through Orca's hook are counted (project files and "
                    "calibration prints don't). Add the printer's IP so every print is counted.", "printers", "Set up")

        st = plugin_status()
        if st["connected"] and not st["outdated"]:
            add("plugin", "Orbit Link (Orca plugin)", "ok", f"Connected (version {st['version']}): toolheads you pick go straight into Orca.")
        elif st["outdated"]:
            add("plugin", "Orbit Link (Orca plugin)", "warn", f"An older version ({st['version']}) is installed: update it so it starts with Orca.", "plugin", "Update")
        else:
            add("plugin", "Orbit Link (Orca plugin)", "info", "Not connected. Without it, Orca's slot is set when Orca is closed, or you pick it in Orca. "
                "Is Orca open? Installed, it starts with Orca.", "plugin", "Set up")

        ph = get_phone_settings()
        add("phone", "Phone", "ok" if ph["enabled"] and ph["running"] else ("bad" if ph["enabled"] else "info"),
            f"On at {ph['ip']}:{ph['port']}." if ph["enabled"] and ph["running"] else
            (f"Couldn't start: {ph['error']}" if ph["enabled"] else "Off. Turn it on to scan swatches and spool tags with your phone."),
            None if ph["enabled"] and ph["running"] else "phone", "Set up")

        bk = auto_backups()
        from datetime import date
        last = bk[0]["date"] if bk else None
        days = (date.today() - date.fromisoformat(max(b["date"] for b in bk))).days if bk else None
        add("backups", "Backups", "ok" if days is not None and days <= 1 else "warn",
            f"{len(bk)} automatic backups; the newest is from {last}." if bk else "No automatic backup yet.",
            None if days is not None and days <= 1 else "backup_now", "Back up now")

        up = app.state.updater.check()
        add("updates", "Updates", "warn" if up["available"] else ("info" if up["error"] else "ok"),
            f"Orbit {up['latest']} is available (you have {up['current']})." if up["available"] else
            (up["error"] or f"Orbit {up['current']} is the latest."), "update" if up["available"] else None, "Update")

        bg = get_backgrounds()
        add("nasa", "NASA backgrounds", "ok" if bg["items"] or bg["mode"] == "stars" else "info",
            "Plain stars (your choice)." if bg["mode"] == "stars" else
            (f"{len(bg['items'])} Hubble pictures." if bg["items"] else (bg["error"] or "Not fetched yet.")),
            None if bg["items"] or bg["mode"] == "stars" else "bg_refresh", "Get pictures")

        add("ai", "AI helper", "ok" if ai.ready() else "info",
            "Ready." if ai.ready() else "Off. It's optional: it reads store pages, photos and spec pages for you.",
            None if ai.ready() else "ai", "Set up")

        empty = [f"{pr['name'].split(' (')[0]} T{n}" for pr in linked for n, v in (pr["data"].get("loaded") or {}).items()
                 if v and v.get("profile_id") and not v.get("spool_id")]
        if empty:
            add("spools", "Spools in toolheads", "info", f"No spool picked for {', '.join(empty)}, so prints there aren't taken off a spool.",
                "printers", "Pick spools")

        order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
        out.sort(key=lambda x: order[x["status"]])
        worst = out[0]["status"] if out else "ok"
        return {"checks": out, "worst": worst, "problems": sum(1 for x in out if x["status"] in ("bad", "warn")), "version": VERSION}

    # ------------------------------------------------ updates
    app.state.updater = updates.Updater(VERSION)
    app.state.quit = None  # set by the desktop app: quits Orbit cleanly (used to restart after an update)

    @app.get("/api/settings/desktop")
    def desktop_settings():
        from . import desktop
        return {"can_quit": app.state.quit is not None, "can_login": desktop.can_start_at_login(),
                "login": desktop.starts_at_login(), "login_label": desktop.login_label(),
                "orca": orca.install_kind()}

    class DesktopIn(BaseModel):
        login: bool

    @app.put("/api/settings/desktop")
    def set_desktop(body: DesktopIn):
        from . import desktop
        if not desktop.can_start_at_login():
            raise HTTPException(400, "Not available on this computer")
        try:
            desktop.set_start_at_login(body.login)
        except OSError as e:
            raise HTTPException(500, f"Couldn't change it: {e}") from e
        return desktop_settings()

    @app.post("/api/quit")
    def quit_app():
        """Quit Orbit (Settings → App). Only from this computer: the network gate blocks it for phones."""
        if app.state.quit is None:
            raise HTTPException(409, "Orbit is running in a terminal here: press Ctrl+C there to quit")
        import threading
        threading.Timer(0.5, app.state.quit).start()  # answer first, then stop
        return {"ok": True}

    @app.get("/api/updates")
    def check_updates(force: bool = False):
        return {**app.state.updater.check(force), "build": BUILD}

    @app.post("/api/updates/install")
    def install_update():
        """Download the new Orbit.exe, put it in place, start it, and quit this one."""
        upd = app.state.updater
        info = upd.check()
        if not info["available"]:
            raise HTTPException(400, "Orbit is up to date")
        if not info["can_install"] or not app.state.quit:
            raise HTTPException(409, "Orbit can only update itself when it's running as Orbit.exe. "
                                     f"Download the new version from {info['page'] or 'GitHub Releases'}.")
        try:
            new = upd.download()
            exe = upd.swap(new)
        except (OSError, RuntimeError) as e:
            raise HTTPException(500, f"Couldn't update: {e}. Nothing was changed.")
        upd.restart(exe)
        threading_timer = __import__("threading").Timer(1.0, app.state.quit)
        threading_timer.daemon = True
        threading_timer.start()
        return {"ok": True, "version": info["latest"], "message": f"Updating to Orbit {info['latest']}: it reopens in a few seconds."}

    def keep_updates():
        """Check a few times a day; say so once per new version."""
        info = app.state.updater.check()
        if info["available"] and db.get_setting("update_told") != info["latest"]:
            db.set_setting("update_told", info["latest"])
            alert("update", f"Orbit {info['latest']} is available (you have {VERSION}).", {"version": info["latest"]})

    # ------------------------------------------------ NASA backgrounds
    app.state.backgrounds = backgrounds.Library(DATA_DIR / "backgrounds")  # tests swap in a fake NASA

    BG_EVERY = (0, 300, 600, 1800, 3600, 18000, 86400)  # 0 = each time Orbit starts; else seconds of real time

    def background_choice() -> dict:
        c = {"mode": "random", "id": None, "every": 0, **(db.get_setting("background") or {})}
        if c["mode"] == "daily":  # older Orbit: "new picture every day" is now random, every 24 hours
            c.update(mode="random", every=86400)
        if c.get("every") not in BG_EVERY:
            c["every"] = 0
        return c

    def bg_favourites() -> list[str]:
        return list(db.get_setting("bg_favourites") or [])

    def bg_kinds() -> list[str]:
        return [k for k in (db.get_setting("bg_kinds") or list(backgrounds.KINDS)) if k in backgrounds.KINDS] or ["space"]

    def bg_pool(mode: str, items: list[dict]) -> list[dict]:
        if mode == "favourites":
            favs = set(bg_favourites())
            return [x for x in items if x["id"] in favs]
        kinds = set(bg_kinds())
        return [x for x in items if x.get("kind", "space") in kinds] or items

    def bg_rotation(every: int) -> dict:
        """The random picture now and when it was picked. Per launch: kept in memory; timed: saved,
        so the clock keeps running while Orbit is closed (real time, not time spent in the app)."""
        if every == 0:
            return {"id": app.state.bg_launch_pick, "at": app.state.bg_launch_at}
        return db.get_setting("bg_rotation") or {"id": None, "at": 0}

    def set_bg_rotation(every: int, nid: str | None) -> None:
        now = time.time()
        app.state.bg_launch_pick, app.state.bg_launch_at = nid, now
        db.set_setting("bg_rotation", {"id": nid, "at": now})

    @app.get("/api/backgrounds")
    def get_backgrounds():
        """Hubble and Webb pictures from NASA, your favourites, and which one is the background now."""
        lib, choice = app.state.backgrounds, background_choice()
        idx = lib.index()
        items = idx.get("items") or []
        mode, every = choice["mode"], choice["every"]
        current, next_at, note = None, None, None
        if mode == "pick":
            current = next((x for x in items if x["id"] == choice["id"]), None) or lib.pick_for_today(items)
        elif mode in ("random", "favourites"):
            pool = bg_pool(mode, items)
            if mode == "favourites" and not pool:
                pool, note = items, "No favourites yet: tap the heart on pictures you like. Showing all of them until then."
            rot = bg_rotation(every)
            current = next((x for x in pool if x["id"] == rot.get("id")), None)
            if not current or (every and time.time() - float(rot.get("at") or 0) >= every):
                current = lib.pick_random(pool, current["id"] if current else None)
                set_bg_rotation(every, current["id"] if current else None)
                rot = bg_rotation(every)
            next_at = float(rot.get("at") or 0) + every if every and current else None
        saved = {x["id"] for x in items if lib.saved(x["id"]).is_file()}
        favs = set(bg_favourites())
        return {**choice, "current": current, "next_change_at": next_at, "note": note, "every_choices": list(BG_EVERY),
                "kinds": bg_kinds(),
                "favourites": [x for x in bg_favourites() if x in {i["id"] for i in items}],
                "fetched_at": idx.get("fetched_at"), "error": idx.get("error"),
                "items": [{**x, "saved": x["id"] in saved, "favourite": x["id"] in favs} for x in items]}

    app.state.bg_launch_pick = None
    app.state.bg_launch_at = 0.0

    class BackgroundIn(BaseModel):
        mode: str  # random | favourites | pick | stars
        id: str | None = None
        every: int | None = None

    @app.post("/api/backgrounds/shuffle")
    def shuffle_background():
        """Another random picture now (from your favourites when that's the mode)."""
        choice = background_choice()
        if choice["mode"] not in ("random", "favourites"):
            choice = {**choice, "mode": "random"}
            db.set_setting("background", {k: choice[k] for k in ("mode", "id", "every")})
        items = app.state.backgrounds.index().get("items") or []
        pool = bg_pool(choice["mode"], items) or items
        cur = bg_rotation(choice["every"]).get("id")
        nxt = app.state.backgrounds.pick_random(pool, cur)
        set_bg_rotation(choice["every"], nxt["id"] if nxt else None)
        return get_backgrounds()

    class KindsIn(BaseModel):
        kinds: list[str]

    @app.put("/api/settings/background-kinds")
    def set_bg_kinds(body: KindsIn):
        """Which pictures Random picks from: deep space (Hubble, Webb), rocket launches (SpaceX), or both."""
        kinds = [k for k in body.kinds if k in backgrounds.KINDS]
        if not kinds:
            raise HTTPException(400, "Keep at least one kind of picture")
        db.set_setting("bg_kinds", kinds)
        return get_backgrounds()

    @app.post("/api/backgrounds/favourites/{nid}")
    def toggle_favourite(nid: str):
        """Add a picture to your favourites, or take it off."""
        if not backgrounds.ID_RE.match(nid):
            raise HTTPException(400, "Not a NASA picture id")
        favs = bg_favourites()
        favs = [x for x in favs if x != nid] if nid in favs else favs + [nid]
        db.set_setting("bg_favourites", favs)
        return get_backgrounds()

    @app.put("/api/settings/background")
    def set_background(body: BackgroundIn):
        if body.mode not in ("random", "favourites", "pick", "stars"):
            raise HTTPException(400, "mode must be random, favourites, pick or stars")
        if body.mode == "pick" and not body.id:
            raise HTTPException(400, "Pick an image")
        every = background_choice()["every"] if body.every is None else body.every
        if every not in BG_EVERY:
            raise HTTPException(400, "every must be 0 (each launch), 300, 600, 1800, 3600, 18000 or 86400 seconds")
        old = background_choice()
        db.set_setting("background", {"mode": body.mode, "id": body.id if body.mode == "pick" else None, "every": every})
        if (old["mode"], old["every"]) != (body.mode, every) and body.mode in ("random", "favourites"):
            set_bg_rotation(every, None)  # a new mode or interval starts a fresh pick, timed from now
        return get_backgrounds()

    @app.post("/api/backgrounds/refresh")
    def refresh_backgrounds():
        app.state.backgrounds.refresh(force=True)
        return get_backgrounds()

    @app.get("/api/backgrounds/image/{nid}")
    def background_image(nid: str):
        path = app.state.backgrounds.image(nid)
        if not path:
            raise HTTPException(404, "That image isn't available (offline, or no longer on NASA's list)")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=604800"})

    def keep_backgrounds():
        """Ask NASA for new pictures about once a day (only if a NASA background is in use)."""
        if background_choice()["mode"] != "stars":
            app.state.backgrounds.refresh()

    @app.get("/api/usage/hook")
    def usage_hook():
        """The post-processing line, and which of your Orca process presets have it."""
        cmd = hook_command()
        presets = orca.hook_status(cmd)
        cur = current_process()
        mine = {x["name"] for x in presets}
        return {"command": cmd, "auto": db.get_setting("hook_auto") is not False, "presets": presets,
                "ask_when_short": db.get_setting("ask_when_short") is not False,
                "recently_added": hook_state["added"], "current_process": cur,
                "current_is_system": bool(cur) and cur not in mine}

    class HookIn(BaseModel):
        auto: bool | None = None
        ask_when_short: bool | None = None  # the Orca hook asks "Print anyway?" when a spool won't last

    @app.put("/api/settings/hook")
    def set_usage_hook(body: HookIn):
        if body.ask_when_short is not None:
            db.set_setting("ask_when_short", body.ask_when_short)
        if body.auto is not None:
            db.set_setting("hook_auto", body.auto)
            if body.auto:
                keep_hook(force=True)
        return usage_hook()

    @app.post("/api/scan-swatch")
    def scan_swatch(file: UploadFile = File(...), import_now: bool = Form(True)):
        """Read the QR code on a swatch from a photo or webcam frame, and import it."""
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(400, "That image is over 20 MB")
        try:
            link = swatch.read_qr(data)
        except RuntimeError as e:
            raise HTTPException(500, str(e))
        if not link:
            raise HTTPException(422, "No Orbit QR code found. Hold the swatch flat, closer, in good light.")
        if not import_now:
            return {"link": link}
        return {**import_swatch_link(SwatchLinkIn(link=link)), "link": link}

    # ------------------------------------------------- your group in Orca
    class GroupIn(BaseModel):
        name: str
        as_vendor: bool = True
        prefix_names: bool = True

    @app.get("/api/settings/orca-group")
    def get_group():
        return orca_group()

    @app.put("/api/settings/orca-group")
    def set_group(body: GroupIn):
        name = body.name.strip()
        if len(name) > 40 or not re.fullmatch(r"[\w .+&-]*", name):
            raise HTTPException(400, "Use letters, numbers, spaces and . + & - (max 40)")
        db.set_setting("orca_group", {**(db.get_setting("orca_group") or {}), **body.model_dump(), "name": name})
        return orca_group()

    class PlaceIn(BaseModel):
        in_bundle: bool | None = None
        move: bool = True
        auto_add: bool | None = None
        by_material: bool | None = None

    def _misplaced(p: dict) -> list[dict]:
        """This profile's presets in Orca (normal and HF) that Orbit put somewhere other than where they
        go now: User presets vs Orbit's sub-menu, or the wrong per-material sub-menu. Copies in bundles
        Orbit didn't make are left to Install (which tidies them) and not counted here."""
        bundle = in_bundle_mode()
        home_bid = bundle_for(p)[0] if bundle else None
        out = []
        for nozzle, cs in ((nozzles.STANDARD, _orca_copies(p)), (nozzles.HIGH_FLOW, _hf_copies(p))):
            for c in cs:
                where = Path(c["path"]).parent.parent.name if c["kind"] == "bundle" else None
                if c["kind"] == "bundle" and not is_orbit_bundle(where):
                    continue
                if (c["kind"] == "user" and not bundle) or (where and bundle and where == home_bid):
                    continue
                out.append({**c, "nozzle": nozzle, "bid": where})
        return out

    @app.get("/api/orca/place")
    def get_place():
        """Where your presets go in Orca, and how many are still somewhere else."""
        active = orca.active_user_dir()
        elsewhere = sum(1 for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL")
                        if any(not active or c["account"] == active.parent.name for c in _misplaced(p)))
        g = orca_group()
        return {"in_bundle": in_bundle_mode(), "bundle": bundle_info()[1], "elsewhere": elsewhere,
                "orca_running": orca.orca_running(), "auto_add": bool(g.get("auto_add")),
                "by_material": bool(g.get("by_material"))}

    @app.put("/api/orca/place")
    def set_place(body: PlaceIn):
        """Choose where your presets go in Orca: Orbit's own sub-menu (Bundle presets › <you> Orbit,
        named exactly as in Orbit; with by_material one sub-menu per material) or User presets (named
        with your username in front). move: also move the ones already in Orca (each old file backed
        up), and their filament slots if Orca is closed."""
        change = {k: v for k, v in (("in_bundle", body.in_bundle), ("auto_add", body.auto_add),
                                    ("by_material", body.by_material)) if v is not None}
        db.set_setting("orca_group", {**(db.get_setting("orca_group") or {}), **change})
        if body.in_bundle is None and body.by_material is None:  # only the auto-add switch changed
            return {**get_place(), "moved": [], "slots_updated": 0}
        moved, renames = [], {}
        if body.move:
            for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL"):
                wrong = _misplaced(p)
                for account in sorted({c["account"] for c in wrong}):
                    fdir = next((d for d in orca.install_dirs() if d.parent.name == account), None)
                    if not fdir:
                        continue
                    mine = [c for c in wrong if c["account"] == account]
                    kinds = {c["nozzle"] for c in mine}
                    # keep the same presets: a profile that only had its HF preset in Orca still only has that
                    have_std = nozzles.STANDARD in kinds or any(c["account"] == account for c in _orca_copies(p))
                    have_hf = nozzles.HIGH_FLOW in kinds or any(c["account"] == account for c in _hf_copies(p))
                    which = "both" if have_std and have_hf else ("high_flow" if have_hf else "standard")
                    install_profile(p["id"], InstallIn(target_dir=str(fdir), which=which))
                    for c in mine:
                        old = f"_local/{c['bid']}/{c['name']}" if c["bid"] else c["name"]
                        renames[old] = slot_name(p, c["nozzle"])
                    moved.append(p["name"])
        slots = 0
        if renames and not orca.orca_running():
            try:
                slots = orca_link.rename_in_slots(renames)
            except (OSError, ValueError):
                slots = 0
        try:
            orca.remove_empty_orbit_bundles(keep="")
        except OSError:
            pass
        return {**get_place(), "moved": moved, "slots_updated": slots}

    NAME_RE = re.compile(r"[\w .+&-]{1,40}")

    def username_confirmed() -> bool:
        return bool((db.get_setting("orca_group") or {}).get("confirmed"))

    def orca_copies_count(group: dict) -> int:
        n = 0
        for p in db.all("SELECT name FROM profiles WHERE trial_of IS NULL AND shared_from IS NULL"):
            if orca.find_copies(orca.name_variants(p["name"], group)):
                n += 1
        return n

    @app.get("/api/orca/installed")
    def orca_installed():
        """Which of your profiles have a preset in Orca (for picking what's in a toolhead)."""
        have = set()  # every preset name in Orca (and its file name), looked up once
        for _kind, d in orca.preset_dirs():
            for f in d.glob("*.json"):
                have.add(f.stem.lower())
        out = []
        for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL ORDER BY name"):
            names = {preset_for(p)["name"].lower(), preset_for(p, in_bundle=True)["name"].lower()} | \
                orca.name_variants(p["name"], orca_group())
            hf_names = {preset_for(p, in_bundle=b, nozzle=nozzles.HIGH_FLOW)["name"].lower() for b in (False, True)}
            std = any(orca.safe_filename(n).lower() in have for n in names)
            hf = any(orca.safe_filename(n).lower() in have for n in hf_names)
            hfv = (p.get("high_flow") or {}).get("sources") or {}
            out.append({"id": p["id"], "name": p["name"], "printer_id": p["printer_id"], "material": p["material"],
                        "colour": p["settings"].get("default_filament_colour"),
                        "in_orca": std, "hf_in_orca": hf,
                        "hf_calibrated": any(v == "calibrated" for v in hfv.values())})
        return out

    @app.get("/api/settings/username")
    def get_username():
        """Your Orbit username. It's also your group name in Orca ("Vlottiz Giantarm PLA ...")
        and the name friends see."""
        g = orca_group()
        saved = db.get_setting("orca_group") or {}
        used_before = bool(saved) or bool(db.one("SELECT id FROM profiles LIMIT 1"))
        return {"username": g["name"] if (saved.get("confirmed") or used_before) else "",
                "confirmed": bool(saved.get("confirmed")), "suggestion": g["name"] if used_before else "",
                "in_orca": orca_copies_count(g) if used_before else 0, "in_bundle": bool(g.get("in_bundle"))}

    class UsernameIn(BaseModel):
        username: str
        move_orca: bool = True

    @app.put("/api/settings/username")
    def set_username(body: UsernameIn):
        name = body.username.strip()
        if not NAME_RE.fullmatch(name):
            raise HTTPException(400, "Use 1-40 letters, numbers, spaces and . + & -")
        old = orca_group()
        new = {**old, "name": name, "confirmed": True}
        moved = []
        if old.get("in_bundle"):
            bundle_info()  # fixes the bundle's folder id before the name changes
            new = {**(db.get_setting("orca_group") or {}), "name": name, "confirmed": True}
            db.set_setting("orca_group", new)
            bid, bname = bundle_info()
            renamed = []
            for d in orca.bundle_family(bid):
                try:
                    was = json.loads((d / "bundle_metadata.json").read_text(encoding="utf-8")).get("name") or ""
                except (OSError, ValueError):
                    continue
                material = was.split(" · ", 1)[1] if " · " in was else ""
                if orca.rename_local_bundle(d.name, f"{bname} · {material}" if material else bname, d.parent.parent):
                    renamed.append(d)
            # the presets carry your name as their vendor: rewrite the ones in the bundles (same file names)
            for d in renamed:
                fdir = d / "filament"
                for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL"):
                    fresh = [pr for pr in (preset_for(p, in_bundle=True),
                                           preset_for(p, in_bundle=True, nozzle=nozzles.HIGH_FLOW))
                             if (fdir / (orca.safe_filename(pr["name"]) + ".json")).is_file()]
                    if fresh:
                        meta = json.loads((d / "bundle_metadata.json").read_text(encoding="utf-8"))
                        orca.write_local_bundle(fresh, meta.get("name") or bname, d.parent.parent, bid=d.name)
            return {**get_username(), "moved": [], "bundle_renamed": bool(renamed), "bundle": bname, "group": orca_group()}
        if body.move_orca and old["name"] != name and orca.active_user_dir():
            # rename what's already in Orca: remove the old-name copies, install under the new name
            db.set_setting("orca_group", new)
            target = orca.active_user_dir()
            for p in db.all("SELECT * FROM profiles WHERE trial_of IS NULL AND shared_from IS NULL"):
                copies = orca.find_copies(orca.name_variants(p["name"], old))
                if not copies:
                    continue
                for c in copies:
                    _snapshot_file(c["path"], c["name"])  # a safety copy, as for any removal
                    orca.remove_copy(Path(c["path"]))
                orca.install(preset_for(p), target)
                moved.append(p["name"])
        db.set_setting("orca_group", new)
        return {**get_username(), "moved": moved, "group": orca_group()}

    def backup_bytes() -> bytes:
        """The whole database (all filaments, profiles, spools, history) and photos, as a zip."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            with db.lock:
                dump = "\n".join(db.conn.iterdump())
            z.writestr("forge.sql", dump)
            if PHOTO_DIR.is_dir():
                for ph in PHOTO_DIR.iterdir():
                    z.write(ph, f"photos/{ph.name}")
        return buf.getvalue()

    @app.get("/api/backup")
    def backup():
        """Download the whole database (all filaments, profiles, history)."""
        stamp = time.strftime("%Y%m%d-%H%M")
        return Response(backup_bytes(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="orbit-backup-{stamp}.zip"'})

    def restore_bytes(raw: bytes) -> dict:
        """Replace everything with a backup zip. The current data is kept as a safety copy first."""
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
            sql = z.read("forge.sql").decode("utf-8")
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError):
            raise HTTPException(400, "That isn't an Orbit backup zip")
        src = sqlite3.connect(":memory:")
        try:
            src.executescript(sql)
            if not src.execute("SELECT name FROM sqlite_master WHERE name='profiles'").fetchone():
                raise HTTPException(400, "Backup has no profiles table")
        except sqlite3.Error as e:
            raise HTTPException(400, f"Backup is damaged: {e}")
        safety = DATA_DIR / f"before-restore-{int(time.time())}.sql"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with db.lock:
            safety.write_text("\n".join(db.conn.iterdump()), encoding="utf-8")
            src.backup(db.conn)
            db.conn.executescript(SCHEMA_SQL)
            db._migrate()
        src.close()
        for name in z.namelist():
            if name.startswith("photos/") and Path(name).suffix.lower() in PHOTO_EXT:
                PHOTO_DIR.mkdir(parents=True, exist_ok=True)
                (PHOTO_DIR / Path(name).name).write_bytes(z.read(name))
        return {"ok": True, "safety_copy": str(safety)}

    @app.post("/api/backup/restore")
    async def restore(file: UploadFile = File(...)):
        """Replace everything with a backup zip made by /api/backup."""
        return restore_bytes(await file.read())

    # ---------------------------------------- automatic backups (rolling)
    # Every day: a daily backup, kept 7 days. Every 7 days: a weekly one, kept 14 days.
    # So there's always one from each of the last 7 days, and one from up to two weeks back.
    AUTO_DIR = lambda: DATA_DIR / "backups"  # noqa: E731 - DATA_DIR can change in tests
    KEEP = {"daily": 7, "weekly": 14}

    def auto_backups() -> list[dict]:
        out = []
        for f in sorted(AUTO_DIR().glob("*.zip"), reverse=True):
            m = re.match(r"^(daily|weekly)-(\d{4}-\d{2}-\d{2})\.zip$", f.name)
            if m:
                out.append({"name": f.name, "kind": m.group(1), "date": m.group(2), "size": f.stat().st_size})
        return out

    def auto_backup(today: str | None = None) -> list[str]:
        """Make today's backup if it isn't there yet, add a weekly one every 7 days, and drop old ones."""
        from datetime import date, timedelta
        day = date.fromisoformat(today) if today else date.today()
        folder = AUTO_DIR()
        folder.mkdir(parents=True, exist_ok=True)
        made = []
        daily = folder / f"daily-{day.isoformat()}.zip"
        if not daily.exists():
            tmp = daily.with_suffix(".part")
            tmp.write_bytes(backup_bytes())
            tmp.replace(daily)
            made.append(daily.name)
        weeklies = sorted(folder.glob("weekly-*.zip"))
        last_week = date.fromisoformat(weeklies[-1].stem[7:]) if weeklies else None
        if last_week is None or (day - last_week).days >= 7:
            w = folder / f"weekly-{day.isoformat()}.zip"
            w.write_bytes(daily.read_bytes())
            made.append(w.name)
        for b in auto_backups():
            if (day - date.fromisoformat(b["date"])).days >= KEEP[b["kind"]]:
                (folder / b["name"]).unlink(missing_ok=True)
        return made

    app.state.auto_backup = auto_backup  # tests run it day by day

    @app.get("/api/backups")
    def list_backups():
        return {"backups": auto_backups(), "folder": str(AUTO_DIR()), "keep": KEEP}

    @app.post("/api/backups/now")
    def backup_now():
        made = auto_backup()
        return {**list_backups(), "made": made}

    @app.post("/api/backups/{name}/restore")
    def restore_auto(name: str):
        if not any(b["name"] == name for b in auto_backups()):
            raise HTTPException(404, "No backup with that name")
        return restore_bytes((AUTO_DIR() / name).read_bytes())

    def keep_backups():
        """Background: one backup a day (checked every 30 s, so a PC left on overnight gets one too)."""
        from datetime import date
        if not (AUTO_DIR() / f"daily-{date.today().isoformat()}.zip").exists():
            auto_backup()

    # --------------------------------------------------------------------- AI
    class AISettings(BaseModel):
        enabled: bool | None = None
        mode: str | None = None
        gpu: str | None = None
        model: str | None = None
        external_url: str | None = None
        port: int | None = None
        context: int | None = None
        keep_loaded: str | None = None

    @app.get("/api/ai/status")
    def ai_status():
        s = ai.snapshot()
        s["disk_gb"] = ai.disk_usage_gb()
        s["loaded"] = ai.loaded() if s.get("running") else []
        return s

    @app.post("/api/ai/unload")
    def ai_unload():
        try:
            ok = ai.unload()
        except Exception as e:  # noqa: BLE001 - the engine's connection errors
            raise HTTPException(502, f"The AI engine didn't answer: {e}")
        return {"unloaded": ok}

    @app.put("/api/ai/settings")
    def ai_settings(body: AISettings):
        changes = body.model_dump(exclude_none=True)
        if "mode" in changes and changes["mode"] not in ("bundled", "docker", "external"):
            raise HTTPException(400, "mode must be bundled, docker or external")
        if "gpu" in changes and changes["gpu"] not in ("auto", "nvidia", "amd", "cpu"):
            raise HTTPException(400, "gpu must be auto, nvidia, amd or cpu")
        if "keep_loaded" in changes and changes["keep_loaded"] not in KEEP_CHOICES:
            raise HTTPException(400, f"keep_loaded must be one of {KEEP_CHOICES}")
        if "context" in changes and changes["context"] not in CONTEXT_CHOICES:
            raise HTTPException(400, f"context must be one of {CONTEXT_CHOICES}")
        if "model" in changes and not re.fullmatch(r"[\w./:-]{1,100}", changes["model"]):
            raise HTTPException(400, "That doesn't look like an Ollama model name")
        restart = any(k in changes and changes[k] != ai.settings.get(k)
                      for k in ("mode", "port", "external_url", "gpu"))
        if restart:
            ai.stop()
        ai.settings.update(changes)
        db.set_setting("ai", ai.settings)
        if ai.settings["enabled"] and manage_ai:
            ai.start_async()  # also pulls a newly chosen model
        elif not ai.settings["enabled"]:
            ai.stop()
        return ai_status()

    @app.post("/api/ai/start")
    def ai_start():
        ai.settings["enabled"] = True
        db.set_setting("ai", ai.settings)
        ai.start_async()
        return ai_status()

    @app.post("/api/ai/stop")
    def ai_stop():
        ai.stop()
        return ai_status()

    @app.post("/api/ai/uninstall")
    def ai_uninstall():
        ai.uninstall()
        ai.settings["enabled"] = False
        db.set_setting("ai", ai.settings)
        return ai_status()

    @app.get("/api/ai/system")
    def ai_system():
        """This computer against what the AI helper needs (minimum and recommended)."""
        from .ai import sysinfo
        info = sysinfo.system_info(DATA_DIR)
        return {"info": info, **sysinfo.verdict(info)}

    ASK_GUIDE = """You are the helper inside Orbit, a desktop app for 3D-printing filament with OrcaSlicer.
Answer the user's question briefly and plainly (a few sentences or a short list), for someone who isn't technical.
You know 3D printing well: filament types (PLA, PETG, ABS, ASA, TPU, nylon, silk, matte, wood/rosewood, CF), temperatures,
drying, storage, bed adhesion, stringing, warping, first layers, calibration (temperature tower, flow rate, pressure
advance, retraction, max volumetric speed), and OrcaSlicer settings.
If the question is about the user's own spools, printers or filaments, use ONLY the facts below; say so if they don't cover it.
Never invent numbers about their spools. If you're not sure, say what to check instead.

Where things are in Orbit:
- Filaments: every filament you own. Profiles: your Orca filament presets, made from a filament + printer; "Export to Orca" or
  the VlottizFF bundle puts them in Orca. Look up settings: finds manufacturer/community values for a profile.
- Calibrate: step-by-step tests (temperature tower, flow, pressure advance, retraction, max flowrate), type in your result.
- Spools: what's left on each spool, Weigh to correct it, Tag for QR/NFC spool tags, Usage for charts, "Will it fit?" after
  slicing. Prints are counted from the printer's own history (Printers page) and from Orca's post-processing hook.
- Printers: printer details, which filament/spool is in each toolhead (click a toolhead), link to Orca, printer address.
- Friends: share filaments and profiles. Settings: Health check (what needs fixing), backups, phone, AI helper, background.
"""

    def ask_facts() -> str:
        lines = []
        for pr in db.all("SELECT * FROM printers ORDER BY id"):
            d = pr["data"] or {}
            loaded = d.get("loaded") or {}
            heads = ", ".join(f"T{k}: {(v or {}).get('name', '?').split(' @')[0]}" for k, v in sorted(loaded.items()) if v) or "nothing loaded"
            lines.append(f"Printer {pr['name']} ({d.get('toolheads') or 1} toolheads, {d.get('nozzle_diameter') or '?'} mm nozzle): {heads}")
        for sp in db.all("SELECT * FROM spools WHERE status = 'active' ORDER BY id LIMIT 40"):
            v = spool_view(sp)
            left = f"{sp['remaining_g']:.0f} g left" if sp["remaining_g"] is not None else "amount unknown"
            lines.append(f"Spool {v['label']}: {left}")
        names = [r["name"] for r in db.all("SELECT name FROM profiles ORDER BY id DESC LIMIT 30")]
        if names:
            lines.append("Profiles: " + "; ".join(names))
        recent = db.all("SELECT job, grams, created FROM usage WHERE kind = 'print' ORDER BY id DESC LIMIT 5")
        if recent:
            lines.append("Recent prints: " + "; ".join(f"{r['job']} ({r['grams']:.1f} g)" for r in recent))
        return "\n".join(lines) or "No printers, spools or profiles yet."

    class AskIn(BaseModel):
        question: str
        history: list[dict] = []  # earlier turns: [{"role": "user"|"assistant", "content": "..."}]

    @app.post("/api/ai/ask")
    def ai_ask(body: AskIn):
        """Ask the AI helper a question: 3D printing, filament, OrcaSlicer, or your own spools and printers."""
        q = body.question.strip()
        if not q:
            raise HTTPException(400, "Type a question first")
        if not ai.ready():
            raise HTTPException(409, "The AI helper isn't running yet. Start it in Settings → AI helper first.")
        msgs = [{"role": "system", "content": ASK_GUIDE + "\nThe user's setup right now:\n" + ask_facts()}]
        for h in body.history[-6:]:
            if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
                msgs.append({"role": h["role"], "content": h["content"][:2000]})
        msgs.append({"role": "user", "content": q[:2000]})
        try:
            answer = ai.chat(msgs, timeout=240, temperature=0.3)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"The AI didn't answer: {e}") from e
        return {"answer": answer.strip()}

    @app.post("/api/ai/extract")
    def ai_extract_route(
        url: str | None = Form(None),
        text: str | None = Form(None),
        file: UploadFile | None = File(None),
    ):
        if not ai.ready():
            raise HTTPException(409, "The AI isn't ready yet. Set it up in the AI tab first.")
        data = name = None
        if file is not None and file.filename:
            data = file.file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(400, "That file is over 20 MB")
            name = file.filename
            if Path(name).suffix.lower() in PHOTO_EXT:
                data = shrink_image(data)
        try:
            return ai_extract.extract(ai.chat, url=(url or "").strip() or None, text=text,
                                      file_bytes=data, filename=name)
        except ai_extract.FetchError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            raise HTTPException(502, f"AI step failed: {e}")

    # ------------------------------------------------------ settings lookup
    class LookupSettingsIn(BaseModel):
        brave_key: str | None = None

    @app.get("/api/settings/lookup")
    def get_lookup_settings():
        s = db.get_setting("lookup") or {}
        return {"brave_key_set": bool(s.get("brave_key")), "engine": "Brave" if s.get("brave_key") else "DuckDuckGo"}

    @app.put("/api/settings/lookup")
    def set_lookup_settings(body: LookupSettingsIn):
        s = db.get_setting("lookup") or {}
        s["brave_key"] = (body.brave_key or "").strip() or None
        db.set_setting("lookup", s)
        return get_lookup_settings()

    class LookupIn(BaseModel):
        web: bool = True
        max_pages: int = 5

    @app.post("/api/profiles/{pid}/lookup")
    def profile_lookup(pid: int, body: LookupIn):
        """What others use for this filament: Orca's own profiles, and (optionally) the web."""
        p = get_profile(pid)
        fil = db.one("SELECT * FROM filaments WHERE id = ?", (p["filament_id"],)) if p.get("filament_id") else None
        brand = ((fil or {}).get("brand") or p["settings"].get("filament_vendor") or "").strip()
        if brand.lower() == orca_group().get("name", "").strip().lower():
            brand = ""
        name = ((fil or {}).get("name") or orca.strip_group(p["name"], orca_group()).split(" @")[0]).strip()
        if brand and name.lower().startswith(brand.lower()):
            name = name[len(brand):].strip()
        material = p.get("material") or p["settings"].get("filament_type") or ""
        printer = (printer_dict(p.get("printer_id")) or {}).get("orca_printer")
        notes, sources = [], []
        try:
            sources += lookup.match_profiles(brand, name, material, printer)
        except OSError as e:
            notes.append(f"Couldn't read Orca's profiles: {e}")
        if not lookup.resource_dirs():
            notes.append("Orca's profile folder wasn't found, so only the web was searched.")
        query = lookup.search_query(brand, name, material, printer)
        if body.web:
            if not ai.ready():
                notes.append("The web search needs the AI (AI tab) to read the pages; only Orca's profiles were used.")
            else:
                try:
                    results = lookup.search(query, (db.get_setting("lookup") or {}).get("brave_key"),
                                            limit=max(1, min(body.max_pages, 8)))
                except Exception as e:  # noqa: BLE001
                    results = []
                    notes.append(f"The web search didn't work ({e}). Only Orca's profiles were used.")
                if not results:
                    notes.append("The web search came back empty (search engines sometimes block apps). "
                                 "A free Brave Search key in the lookup settings makes it reliable.")
                for r in results:
                    page = lookup.read_page(ai.chat, r["url"], r["title"], brand, printer, ai_extract.fetch_url)
                    if page:
                        sources.append(page)
                if results and not any(s["kind"] != "orca" for s in sources):
                    notes.append("The pages found didn't list settings the AI could check against the page text.")
        combined = lookup.combine(sources)
        for key, c in combined.items():
            c["current"] = p["settings"].get(key)
            c["current_source"] = (p.get("sources") or {}).get(key)
        return {"filament": {"brand": brand, "name": name, "material": material, "printer": printer},
                "query": query, "sources": sources, "settings": combined, "notes": notes}

    class LookupApplyIn(BaseModel):
        values: dict[str, float]
        confidence: dict[str, int] = {}
        replace_mine: list[str] = []  # settings you calibrated yourself that you chose to replace anyway

    @app.post("/api/profiles/{pid}/lookup/apply")
    def apply_lookup(pid: int, body: LookupApplyIn):
        """Use looked-up values. They're marked 'Looked up' with their confidence."""
        p = get_profile(pid)
        settings, sources = dict(p["settings"]), dict(p.get("sources") or {})
        changed = []
        for key, val in body.values.items():
            if key not in lookup.SETTINGS:
                raise HTTPException(400, f"{key} can't be set from a lookup")
            _, lo, hi, *_r = lookup.SETTINGS[key]
            if not lo <= val <= hi:
                raise HTTPException(400, f"{key} = {val} is out of range")
            if sources.get(key) in ("calibrated", "tested") and key not in body.replace_mine:
                continue  # your own results are kept unless you said to replace them (history keeps the old one)
            settings[key] = int(val) if float(val).is_integer() and key != "filament_flow_ratio" else val
            conf = max(10, min(lookup.MAX_CONFIDENCE, int(body.confidence.get(key, 60))))
            sources[key] = f"community:{conf}"
            changed.append(key)
        if changed:
            db.update("profiles", pid, {"settings": settings, "sources": sources, "updated": time.time()})
            db.save_profile_version(pid, f"Looked up: {', '.join(changed)}")
        return {**profile_detail(pid), "changed": changed}

    # ------------------------------------------------------------- phone
    def phone_settings() -> dict:
        s = db.get_setting("phone") or {}
        if not s.get("token"):
            s["token"] = phone.new_token()
            db.set_setting("phone", s)
        return s

    @app.get("/api/settings/phone")
    def get_phone_settings():
        s = phone_settings()
        ips = phone.lan_ips()
        ip = s.get("host") if s.get("host") in {x["ip"] for x in ips} else (ips[0]["ip"] if ips else None)
        addr = f"{ip}:{phone.PORT}" if ip else None
        pair = swatch.link(qr_settings()["base_url"], f"pair*{addr}*{s['token']}") if addr else None
        return {"enabled": bool(s.get("enabled")), "running": phone_srv.running, "error": phone_srv.error,
                "ip": ip, "ips": ips, "chosen": bool(s.get("host")), "port": phone.PORT,
                "phone_url": f"http://{addr}/phone?t={s['token']}" if addr else None,
                "pair_link": pair, "pair_svg": swatch.qr_svg(pair) if pair else None}

    class PhoneIn(BaseModel):
        enabled: bool
        host: str | None = None  # which of this PC's addresses the phone should use

    @app.put("/api/settings/phone")
    def set_phone(body: PhoneIn):
        s = phone_settings()
        s["enabled"] = body.enabled
        if body.host is not None:
            if body.host and body.host not in {x["ip"] for x in phone.lan_ips()}:
                raise HTTPException(400, "That isn't one of this computer's addresses")
            s["host"] = body.host or None
        db.set_setting("phone", s)
        if body.enabled:
            phone_srv.start()
            for _ in range(30):  # give it a moment to open the port
                if phone_srv.running or phone_srv.error:
                    break
                time.sleep(0.1)
        else:
            phone_srv.stop()
        return get_phone_settings()

    @app.post("/api/settings/phone/new-token")
    def new_phone_token():
        """Unpair every phone: the old pairing QR stops working."""
        s = phone_settings()
        s["token"] = phone.new_token()
        db.set_setting("phone", s)
        return get_phone_settings()

    @app.get("/phone")
    def phone_page():
        return FileResponse(ROOT / "static" / "phone.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/phone/ping")
    def phone_ping():
        import socket as _socket
        return {"ok": True, "name": _socket.gethostname()}

    @app.post("/api/phone/check")
    def phone_check(body: SwatchCheckIn):
        return swatch_check(body)

    @app.post("/api/phone/scan")
    def phone_scan(file: UploadFile = File(...)):
        """The phone took a photo of a swatch: read it here."""
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(400, "That photo is over 20 MB")
        link = swatch.read_qr(data)
        if not link:
            raise HTTPException(422, "No Orbit QR code found. Hold the phone closer, straight on, in good light.")
        return {"link": link, **swatch_check(SwatchCheckIn(link=link))}

    class PhoneSendIn(BaseModel):
        link: str
        printer_id: int | None = None
        toolhead: int | None = None

    @app.post("/api/phone/send")
    def phone_send(body: PhoneSendIn):
        """The phone picked a toolhead: ask the PC to confirm (shows at the top of the app)."""
        d = _decode_link(body.link)
        pr = db.one("SELECT * FROM printers WHERE id = ?", (body.printer_id,)) if body.printer_id else None
        if body.toolhead is not None:
            if not pr:
                raise HTTPException(400, "Pick a printer")
            if not 1 <= body.toolhead <= int(pr["data"].get("toolheads") or 1):
                raise HTTPException(400, "That printer doesn't have that toolhead")
        where = f"{pr['name'].split(' (')[0]} T{body.toolhead}" if pr and body.toolhead else "the app (not loading it)"
        alert("phone", f"From your phone: {d['name'].split(' @')[0]} → {where}. Review and confirm.",
              {"link": body.link, "printer_id": pr["id"] if pr else None, "toolhead": body.toolhead})
        return {"ok": True, "message": "Sent. Confirm it on your PC."}

    class PhoneLoadIn(BaseModel):
        link: str
        printer_id: int
        toolhead: int
        spool_id: int | None = None
        new_spool: bool = False

    @app.post("/api/phone/load")
    def phone_load(body: PhoneLoadIn):
        """'Already a profile? Load it into a toolhead': no confirming on the PC, it's yours already."""
        d = _decode_link(body.link)
        p = _find_profile_for(d)
        if not p:
            raise HTTPException(409, "This filament isn't a profile in Orbit yet. Send it to your PC to add it first.")
        spool_id = body.spool_id
        if body.new_spool:
            spool_id = add_spools(SpoolIn(profile_id=p["id"]))[0]["id"]
        elif spool_id is not None and not db.one("SELECT id FROM spools WHERE id = ? AND profile_id = ?", (spool_id, p["id"])):
            raise HTTPException(400, "That spool isn't one of this filament's")
        pr = set_toolhead(body.printer_id, body.toolhead, ToolheadIn(profile_id=p["id"], spool_id=spool_id, push_to_orca=True))
        orca_res = pr.get("orca") or {}
        cur = pr["data"]["loaded"][str(body.toolhead)]
        sp = db.one("SELECT * FROM spools WHERE id = ?", (cur["spool_id"],)) if cur.get("spool_id") else None
        where = f"{pr['name'].split(' (')[0]} T{body.toolhead}"
        spool_txt = f" (spool #{sp['number']})" if sp else ""
        alert("phone_loaded", f"From your phone: {p['name'].split(' @')[0]}{spool_txt} is now in {where}.",
              {"printer_id": pr["id"], "toolhead": body.toolhead, "profile_id": p["id"]})
        return {"ok": True, "where": where, "name": p["name"].split(" @")[0], "spool": spool_view(sp) if sp else None,
                "orca": {"plugin": "loading", "file": "file"}.get(orca_res.get("how"), "manual"),
                "orca_message": orca_res.get("message")}

    # ------------------------------------------------------ sharing with friends
    import threading as _threading
    share_lock = _threading.Lock()
    share_stop = _threading.Event()
    app.state.share_relay = lambda base: share.Relay(base)  # tests swap in a fake relay

    def share_settings() -> dict:
        s = db.get_setting("share") or {}
        changed = False
        if not s.get("my_id"):
            s["my_id"], changed = secrets.token_hex(8), True
        s.setdefault("enabled", False)
        s["my_name"] = orca_group().get("name", "").strip() if username_confirmed() else ""
        s.setdefault("relay", share.DEFAULT_RELAY)
        if changed:
            db.set_setting("share", s)
        return s

    def friend_view(f: dict) -> dict:
        n = db.one("SELECT COUNT(*) AS n FROM shares WHERE friend_id = ? AND direction = 'in' AND status = 'new'", (f["id"],))
        return {k: f[k] for k in ("id", "name", "status", "relay", "created")} | {
            "last_seen": f["data"].get("last_seen"), "new": n["n"], "error": f["data"].get("error")}

    def share_view(r: dict) -> dict:
        f = db.one("SELECT name FROM friends WHERE id = ?", (r["friend_id"],))
        return {k: r[k] for k in ("id", "friend_id", "direction", "profile_id", "name", "status", "sent_at", "created")} | {
            "friend": f["name"] if f else "?", "material": (r["data"].get("preset") or {}).get("filament_type", [None])[0]
            if r["direction"] == "in" else None, "imported_profile": r["data"].get("imported_profile"),
            "imported_spool": r["data"].get("imported_spool"), "printer": r["data"].get("printer"),
            "colour": ((r["data"].get("preset") or {}).get("default_filament_colour") or [None])[0]}

    def publish(f: dict, msg: dict) -> None:
        share_settings_ = share_settings()
        app.state.share_relay(f["relay"]).publish(f["topic"], share.seal(f["key"], msg | {"from": share_settings_["my_id"]}))

    def sync_friend(f: dict) -> None:
        me = share_settings()
        relay = app.state.share_relay(f["relay"])
        data = dict(f["data"])
        now = time.time()
        # say hello once, so a friend who made the link learns who we are
        if not data.get("hello_sent") and data.get("joined"):
            publish(f, share.message("hello", me["my_id"], name=me["my_name"] or "A friend"))
            data["hello_sent"] = True
        # send (or re-send) shares not confirmed yet
        for r in db.all("SELECT * FROM shares WHERE friend_id = ? AND direction = 'out' AND status IN ('queued', 'sent')",
                        (f["id"],)):
            if now - r["created"] > share.GIVE_UP_SECONDS:
                db.update("shares", r["id"], {"status": "failed"})
            elif r["status"] == "queued" or now - (r["sent_at"] or 0) > share.RESEND_SECONDS:
                if f["status"] != "linked":
                    continue  # wait until they've joined, so they get it
                publish(f, {"type": "profile", "id": r["msg_id"], "at": r["created"], **r["data"]})
                db.update("shares", r["id"], {"status": "sent", "sent_at": now})
        # read what's new
        for m in relay.poll(f["topic"], data.get("since")):
            data["since"] = m["id"]
            msg = share.open_sealed(f["key"], m["text"])
            if not msg or msg.get("from") == me["my_id"]:
                continue
            if f.get("their_id") and msg.get("from") != f["their_id"]:
                continue  # someone else using this friend link: ignore
            data["last_seen"] = now
            kind = msg.get("type")
            if kind == "hello":
                db.update("friends", f["id"], {"name": (msg.get("name") or f["name"])[:40], "their_id": msg.get("from"),
                                               "status": "linked"})
                f = {**f, "status": "linked", "their_id": msg.get("from")}
                if f["data"].get("invited"):
                    alert("share", f"{(msg.get('name') or 'Your friend')[:40]} accepted your friend link.", {"friend_id": f["id"]})
            elif kind == "profile" and isinstance(msg.get("preset"), dict):
                if not db.one("SELECT id FROM shares WHERE msg_id = ? AND direction = 'in'", (msg["id"],)):
                    name = str(msg.get("name") or msg["preset"].get("name") or "Filament")[:120]
                    who = str(msg.get("from_name") or f["name"])[:40]
                    base = str(msg.get("base") or name.split(" @")[0])[:120]
                    sid = db.insert("shares", {"friend_id": f["id"], "direction": "in", "msg_id": msg["id"],
                                               "name": f"{who}'s {base}",
                                               "data": {"preset": msg["preset"], "walls": msg.get("walls") or {},
                                                        "from_name": who, "base": base,
                                                        "printer": str(msg["printer"])[:120] if msg.get("printer") else None},
                                               "status": "new"})
                    alert("share", f"{who} shared {who}'s {base} with you. Review it on the Friends page.",
                          {"share_id": sid})
                publish(f, share.message("ack", me["my_id"], ref=msg["id"]))
            elif kind == "ack":
                r = db.one("SELECT id FROM shares WHERE msg_id = ? AND direction = 'out' AND friend_id = ?",
                           (msg.get("ref"), f["id"]))
                if r:
                    db.update("shares", r["id"], {"status": "delivered"})
        data.pop("error", None)
        db.update("friends", f["id"], {"data": data})

    def sync_all() -> dict:
        if not share_settings()["enabled"]:
            return {"ok": False, "message": "Sharing is off"}
        errors = []
        with share_lock:
            for f in db.all("SELECT * FROM friends ORDER BY id"):
                try:
                    sync_friend(f)
                except Exception as e:  # noqa: BLE001 - offline, relay down: try again next round
                    d = dict(f["data"])
                    d["error"] = str(e)[:200]
                    db.update("friends", f["id"], {"data": d})
                    errors.append(f"{f['name']}: {e}")
        return {"ok": not errors, "errors": errors}

    def _share_loop():
        while not share_stop.wait(30):
            for job in (sync_all, keep_hook, keep_printer_jobs, keep_backgrounds, keep_backups, keep_updates, fit_check):  # also with no browser tab open
                try:
                    job()
                except Exception:  # noqa: BLE001
                    pass

    share_worker = _threading.Thread(target=_share_loop, name="share-sync", daemon=True)

    class ShareSettingsIn(BaseModel):
        enabled: bool | None = None
        my_name: str | None = None
        relay: str | None = None

    @app.get("/api/share/settings")
    def get_share_settings():
        s = share_settings()
        return {k: s[k] for k in ("enabled", "my_name", "relay")} | {"default_relay": share.DEFAULT_RELAY}

    @app.put("/api/share/settings")
    def set_share_settings(body: ShareSettingsIn):
        s = share_settings()
        if body.enabled is not None:
            s["enabled"] = body.enabled
        if body.relay is not None:
            r = body.relay.strip().rstrip("/") or share.DEFAULT_RELAY
            if not r.startswith(("https://", "http://")):
                raise HTTPException(400, "The relay address must start with https://")
            s["relay"] = r
        s.pop("my_name", None)  # it's your username (Settings), not stored here
        db.set_setting("share", s)
        return get_share_settings()

    @app.post("/api/share/invite")
    def share_invite():
        """Make a friend link to send to one friend."""
        s = share_settings()
        if not s["my_name"]:
            raise HTTPException(400, "Set your Orbit username first, so your friend knows who it's from")
        fr = share.new_friendship()
        fid = db.insert("friends", {"name": "Waiting for your friend…", "topic": fr["topic"], "key": fr["key"],
                                    "relay": s["relay"], "status": "waiting", "data": {"invited": True}})
        link = share.make_link(qr_settings()["base_url"], s["my_name"], s["my_id"], fr["topic"], fr["key"], s["relay"])
        return {"friend": friend_view(db.one("SELECT * FROM friends WHERE id = ?", (fid,))), "link": link}

    class LinkIn(BaseModel):
        link: str

    @app.post("/api/share/join")
    def share_join(body: LinkIn):
        """Use a friend link someone sent you."""
        try:
            d = share.read_link(body.link)
        except ValueError as e:
            raise HTTPException(400, str(e))
        s = share_settings()
        if d["id"] == s["my_id"]:
            raise HTTPException(400, "That's your own friend link: send it to your friend")
        old = db.one("SELECT * FROM friends WHERE topic = ?", (d["topic"],))
        if old:
            return {"friend": friend_view(old), "already": True}
        fid = db.insert("friends", {"name": d["name"], "their_id": d["id"], "topic": d["topic"], "key": d["key"],
                                    "relay": d["relay"], "status": "linked", "data": {"joined": True}})
        if s["enabled"]:
            sync_all()
        return {"friend": friend_view(db.one("SELECT * FROM friends WHERE id = ?", (fid,))), "already": False}

    @app.get("/api/share/friends")
    def list_friends():
        return [friend_view(f) for f in db.all("SELECT * FROM friends ORDER BY id")]

    @app.delete("/api/share/friends/{fid}")
    def remove_friend(fid: int):
        db.delete("friends", fid)
        return {"ok": True}

    class ShareSendIn(BaseModel):
        profile_id: int
        friend_ids: list[int]

    @app.post("/api/share/send")
    def share_send(body: ShareSendIn):
        p = get_profile(body.profile_id)
        fil = db.one("SELECT brand FROM filaments WHERE id = ?", (p["filament_id"],)) if p.get("filament_id") else None
        me = share_settings()
        if not me["my_name"]:
            raise HTTPException(400, "Set your Orbit username first (Friends page)")
        preset = preset_for(p, in_bundle=True)  # no group prefix: that's yours, not theirs
        brand = (fil or {}).get("brand") or p["settings"].get("filament_vendor")
        if brand and brand.lower() != orca_group().get("name", "").strip().lower():
            preset["filament_vendor"] = [brand]
        else:
            preset.pop("filament_vendor", None)
        sp_pr = db.one("SELECT name, data FROM printers WHERE id = ?", (p["printer_id"],)) if p.get("printer_id") else None
        payload = {"name": p["name"], "base": p["name"].split(" @")[0], "from_name": me["my_name"],
                   "preset": preset, "walls": wallmod.normalise(p.get("walls")),
                   "printer": (sp_pr["data"].get("orca_printer") or sp_pr["name"]) if sp_pr else None}
        if len(share.seal(share.new_friendship()["key"], payload)) > share.MAX_MESSAGE:
            raise HTTPException(400, "This profile is too big to send this way")
        made = []
        for fid in body.friend_ids:
            if not db.one("SELECT id FROM friends WHERE id = ?", (fid,)):
                raise HTTPException(404, "Friend not found")
            made.append(db.insert("shares", {"friend_id": fid, "direction": "out", "msg_id": secrets.token_hex(8),
                                             "profile_id": p["id"], "name": p["name"], "data": payload,
                                             "status": "queued"}))
        result = sync_all() if share_settings()["enabled"] else {"ok": False, "message": "Sharing is off"}
        return {"shares": [share_view(db.one("SELECT * FROM shares WHERE id = ?", (i,))) for i in made], "sync": result}

    @app.get("/api/share/items")
    def share_items():
        return [share_view(r) for r in db.all("SELECT * FROM shares ORDER BY id DESC LIMIT 100")]

    class AcceptIn(BaseModel):
        printer_id: int | None = None  # needed for a profile: settings belong to a printer

    class SpoolSaveIn(BaseModel):
        grams: float | None = 1000  # filament on the spool now

    @app.post("/api/share/items/{sid}/spool")
    def share_to_spools(sid: int, body: SpoolSaveIn | None = None):
        """Collecting: keep a friend's filament in your filament log and spools, no profile or printer needed."""
        r = db.one("SELECT * FROM shares WHERE id = ? AND direction = 'in'", (sid,))
        if not r:
            raise HTTPException(404, "Not found")
        fid, _, _, _, _ = _filament_for_preset(dict(r["data"]["preset"], name=r["data"].get("base") or r["name"]))
        g = (body.grams if body else None) or 1000
        sp = add_spools(SpoolIn(filament_id=fid, net_g=max(g, 1000), remaining_g=g,
                                notes=f"From {r['data'].get('from_name') or 'a friend'}"))[0]
        db.update("shares", sid, {"status": "accepted", "data": {**r["data"], "imported_spool": sp["id"],
                                                                 "imported_filament": fid}})
        return {"filament_id": fid, "spool": sp}

    @app.post("/api/share/items/{sid}/accept")
    def share_accept(sid: int, body: AcceptIn | None = None):
        """Add a friend's filament as its own profile, "<friend>'s <filament> @<your printer>".

        It never merges into one of your profiles. If that friend shares it again, their copy is
        updated, but values you calibrated or proved on it yourself are kept."""
        r = db.one("SELECT * FROM shares WHERE id = ? AND direction = 'in'", (sid,))
        if not r:
            raise HTTPException(404, "Not found")
        f = db.one("SELECT name FROM friends WHERE id = ?", (r["friend_id"],))
        who = r["data"].get("from_name") or (f or {}).get("name") or "A friend"
        base = r["data"].get("base") or (r["name"] or "Filament").split(" @")[0]
        if base.lower().startswith(f"{who.lower()}'s "):
            base = base[len(who) + 3:]
        if not db.one("SELECT id FROM printers LIMIT 1"):
            raise HTTPException(400, "A profile needs a printer. Add yours on Printers, or save this to your spools instead.")
        pr = db.one("SELECT * FROM printers WHERE id = ?", (body.printer_id,)) if body and body.printer_id else None
        if not pr:
            raise HTTPException(400, "Pick which of your printers you'll use it on")
        new_name = f"{who}'s {base} @{pr['name'].split('(')[0].strip()}"
        preset = dict(r["data"]["preset"])
        preset["name"] = base  # brand and filament come from the plain name and filament_vendor
        old = db.one("SELECT * FROM profiles WHERE lower(name) = ?", (new_name.lower(),))
        keep = {}
        if old:
            mine = {c["setting"] for c in db.all(
                "SELECT setting FROM calibrations WHERE profile_id = ? AND applied = 1 AND setting IS NOT NULL", (old["id"],))}
            mine |= {k for k, v in (old["sources"] or {}).items() if v == "tested"}
            keep = {k: (old["settings"][k], old["sources"].get(k)) for k in mine if k in old["settings"]}
        res = _import_preset(preset, pr["id"], name_override=new_name)
        if keep:
            prof = get_profile(res["profile_id"])
            settings, sources = dict(prof["settings"]), dict(prof["sources"])
            for k, (v, src) in keep.items():
                settings[k], sources[k] = v, src
            db.set_profile_settings(res["profile_id"], settings, sources, "Kept your own calibrations")
        walls = r["data"].get("walls") or {}
        if walls.get("values") and not (old and wallmod.normalise(old.get("walls"))["values"]):
            db.update("profiles", res["profile_id"], {"walls": wallmod.normalise(walls)})
        db.update("profiles", res["profile_id"], {"shared_from": who})
        db.update("shares", sid, {"status": "accepted", "data": {**r["data"], "imported_profile": res["profile_id"]}})
        if r["data"].get("imported_spool"):  # saved to spools before: that spool is this filament's
            db.update("spools", r["data"]["imported_spool"], {"profile_id": res["profile_id"]})
        return {**profile_detail(res["profile_id"]), "import": res}

    @app.post("/api/share/items/{sid}/decline")
    def share_decline(sid: int):
        r = db.one("SELECT * FROM shares WHERE id = ?", (sid,))
        if not r:
            raise HTTPException(404, "Not found")
        db.update("shares", sid, {"status": "declined" if r["direction"] == "in" else "cancelled"})
        return {"ok": True}

    @app.post("/api/share/sync")
    def share_sync_now():
        return sync_all()

    @app.exception_handler(HTTPException)
    async def http_err(_, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unexpected_err(request, exc: Exception):
        """A bug: say so in the app, and keep the details in crash.log (in the data folder) to send in."""
        import traceback
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with open(DATA_DIR / "crash.log", "a", encoding="utf-8") as log:
                log.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {request.method} {request.url.path}\n")
                log.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        except OSError:
            pass
        return JSONResponse({"error": f"Something went wrong ({type(exc).__name__}: {exc}). "
                                      f"The details are in crash.log in your data folder."}, status_code=500)

    app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
    return app

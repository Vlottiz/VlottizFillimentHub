"""Setting up a printer without knowing its specs.

1. Orca's own printer presets: OrcaSlicer ships tested presets for hundreds of printers
   (Bambu, Prusa, Creality, Elegoo, Snapmaker, Voron...). Searching them is instant, works
   offline, and is the most reliable source of bed size, speeds and toolheads.
2. Klipper printers: their printer.cfg has the real limits (handled by forge.klipper).
3. The AI web search: for anything still missing, it reads spec pages and only keeps
   numbers it can find written on the page, with the page each one came from.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from statistics import median

from . import lookup, orca, orca_link, printer_catalog

# key: (label, low, high)
SPECS = {
    "bed_x": ("Bed width X (mm)", 50, 1500),
    "bed_y": ("Bed depth Y (mm)", 50, 1500),
    "bed_z": ("Build height (mm)", 50, 1500),
    "max_velocity": ("Max speed (mm/s)", 50, 3000),
    "max_accel": ("Max acceleration (mm/s²)", 300, 100000),
    "nozzle_diameter": ("Nozzle (mm)", 0.1, 1.2),
    "toolheads": ("Toolheads / filament slots", 1, 16),
    "nozzle_max_temp": ("Hotend max temperature (°C)", 180, 500),
    "bed_max_temp": ("Bed max temperature (°C)", 40, 160),
    "hotend_max_flow": ("Hotend max flow (mm³/s)", 5, 120),
}
KINDS = ("corexy", "cartesian", "delta", "hbot")


# ------------------------------------------------------------- Orca's printers
def _catalog_files() -> dict[str, tuple[Path, bool]]:
    """Every printer preset: Orca's bundled vendor profiles, then its settings folder (yours win)."""
    files: dict[str, tuple[Path, bool]] = {}
    for d in lookup.resource_dirs():
        for vendor in sorted(p for p in d.iterdir() if (p / "machine").is_dir()):
            for f in sorted((vendor / "machine").glob("*.json")):
                try:
                    data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and data.get("name"):
                    files.setdefault(str(data["name"]), (f, False))
    files.update(orca_link.machine_files())
    return files


_cache: dict = {}


def catalog(refresh: bool = False) -> dict[str, tuple[Path, bool]]:
    if refresh or "files" not in _cache:
        _cache["files"] = _catalog_files()
    return _cache["files"]


def search(query: str, limit: int = 25) -> list[dict]:
    """Orca's printer presets matching all the words typed ('centauri', 'bambu x1c 0.4')."""
    words = [w for w in re.split(r"\s+", query.lower().strip()) if w]
    if not words:
        return []
    files = catalog()
    out = []
    for name, (path, is_user) in files.items():
        low = name.lower()
        if all(w in low for w in words):
            data = orca_link._load(path)
            if str(data.get("instantiation", "true")).lower() == "false":
                continue  # templates like "fdm_klipper_common"
            out.append({"name": name, "vendor": path.parent.parent.name if not is_user else "yours", "user": is_user})
    # "0.4 nozzle" first: it's what most people have
    out.sort(key=lambda x: (x["user"] is False and "0.4" not in x["name"], len(x["name"]), x["name"]))
    # Orbit's own list of popular printers, for any Orca doesn't have here (Orca's library not found, or not installed)
    have = [x["name"].lower() for x in out]
    out += [b for b in printer_catalog.search(words) if not any(h.startswith(b["name"].lower()) for h in have)]
    return out[:limit]


def details(name: str) -> dict:
    files = catalog()
    if name not in files:
        return printer_catalog.fields(name)
    return orca_link.printer_fields(orca_link.resolve(name, files))


# ------------------------------------------------------------- AI web search
PROMPT = """You read a web page about a 3D printer and pull out its specifications.
Only give values that are written on the page for THIS printer model. Leave anything else out (null).
Units: millimetres, mm/s, mm/s², °C, mm³/s. Build volume is width (X) x depth (Y) x height (Z).
"kinematics" is one of: corexy, cartesian, delta, hbot.
"toolheads" is how many filaments it can print at once (toolheads, or slots of a multi-material unit that comes with it)."""


def schema() -> dict:
    props = {k: {"type": ["number", "null"]} for k in SPECS}
    props["kinematics"] = {"type": ["string", "null"]}
    props["model"] = {"type": ["string", "null"]}
    return {"type": "object", "properties": props, "required": list(props)}


def read_spec_page(chat, url: str, title: str, model: str, fetch) -> dict | None:
    try:
        _kind, text = fetch(url)
    except Exception:  # noqa: BLE001 - a page that won't load is skipped
        return None
    if not text or len(text) < 80:
        return None
    content = chat([{"role": "system", "content": PROMPT},
                    {"role": "user", "content": f"PRINTER: {model}\nTEXT START\n{text[:24000]}\nTEXT END"}], schema())
    try:
        raw = json.loads(content)
    except ValueError:
        m = re.search(r"\{.*\}", content or "", re.S)
        if not m:
            return None
        raw = json.loads(m.group(0))
    values = {}
    for key, (_label, lo, hi) in SPECS.items():
        v = raw.get(key)
        if isinstance(v, (int, float)) and lo <= v <= hi and lookup._in_text(float(v), text, key):
            values[key] = int(v) if float(v).is_integer() else float(v)
    kin = str(raw.get("kinematics") or "").lower().replace("-", "").replace(" ", "")
    if kin in KINDS and kin in text.lower().replace("-", "").replace(" ", ""):
        values["kinematics"] = kin
    if not values:
        return None
    return {"title": title or url, "url": url, "values": values}


def combine(pages: list[dict]) -> dict:
    """Per spec: the value most pages agree on (the middle one if they differ), and which pages said it."""
    out = {}
    for key in [*SPECS, "kinematics"]:
        found = [(p["values"][key], i) for i, p in enumerate(pages) if key in p["values"]]
        if not found:
            continue
        if key == "kinematics":
            vals = [v for v, _ in found]
            value = max(set(vals), key=vals.count)
        else:
            value = median(v for v, _ in found)
            value = int(value) if float(value).is_integer() else round(value, 2)
        agree = [i for v, i in found if v == value]
        out[key] = {"value": value, "label": SPECS.get(key, ("Kinematics",))[0], "agree": len(agree), "of": len(found),
                    "sources": agree or [i for _, i in found]}
    return out


def ai_lookup(chat, model: str, search_fn, fetch, max_pages: int = 5) -> dict:
    query = f"{model} 3D printer specifications build volume max speed acceleration nozzle temperature"
    results = search_fn(query, max_pages)
    pages = [p for r in results if (p := read_spec_page(chat, r["url"], r.get("title", ""), model, fetch))]
    return {"query": query, "pages": [{"title": p["title"], "url": p["url"]} for p in pages],
            "specs": combine(pages), "searched": len(results)}


def guess_model_name(text: str) -> str:
    """'Elegoo Centauri Carbon 0.4 nozzle' or '... (0.4 nozzle)' -> 'Elegoo Centauri Carbon' (for naming and searching)."""
    t = (text or "").strip()
    out = re.sub(r"\s*\(.*?\)\s*$", "", t)
    out = re.sub(r"\s+\d(?:\.\d+)?\s*mm?\s*nozzle$|\s+\d(?:\.\d+)?\s*nozzle$", "", out, flags=re.I)
    return out.strip() or t


__all__ = ["SPECS", "search", "details", "ai_lookup", "combine", "read_spec_page", "guess_model_name", "orca"]

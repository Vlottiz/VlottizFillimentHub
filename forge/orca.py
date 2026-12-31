"""Read and write OrcaSlicer filament presets.

Orca stores per-filament values as arrays of strings (one entry per extruder
or extruder variant), e.g. "nozzle_temperature": ["220"]. Metadata keys
(type, name, inherits, from, instantiation) are plain strings.

A user preset normally `inherits` a system preset and only lists what it
changes. That is what breaks when an Orca update renames a system preset, so
this app always keeps its own full copy of every setting, and the exported
file also lists every setting it knows about rather than relying on the
parent for them.
"""

from __future__ import annotations

import io
import json
import os
import platform
import re
import time
import zipfile
from pathlib import Path

# Orca's own system presets to inherit from (they exist in OrcaFilamentLibrary).
ORCA_PARENT = {
    "PLA": "Generic PLA @System",
    "PLA+": "Generic PLA @System",
    "PLA Silk": "Generic PLA Silk @System",
    "PLA-CF": "Generic PLA-CF @System",
    "PETG": "Generic PETG @System",
    "PETG-CF": "Generic PETG-CF @System",
    "ABS": "Generic ABS @System",
    "ASA": "Generic ASA @System",
    "TPU": "Generic TPU @System",
    "PA": "Generic PA @System",
    "PA-CF": "Generic PA-CF @System",
    "PC": "Generic PC @System",
}

# Keys we never copy into the settings dict when importing.
_META_KEYS = {
    "type", "name", "inherits", "from", "setting_id", "filament_id",
    "instantiation", "version", "is_custom_defined", "renamed_from",
    "filament_settings_id", "compatible_printers", "compatible_printers_condition", "filament_notes",
    "compatible_prints", "compatible_prints_condition", "filament_extruder_variant",
}

# Orca skips user presets without a parseable "version", so always write one.
PRESET_VERSION = "2.0.0.0"

_SAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str) -> str:
    return _SAFE_NAME.sub("_", name).strip(" .") or "filament"


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        s = f"{v:.4f}".rstrip("0").rstrip(".")
        return s or "0"
    return str(v)


def to_preset(name: str, settings: dict, material: str | None = None,
              inherits: str | None = None, compatible_printers: list[str] | None = None,
              notes: str | None = None) -> dict:
    """Build an Orca user filament preset dict."""
    if inherits is None:
        inherits = ORCA_PARENT.get(material or "", "")
    preset: dict = {
        "type": "filament",
        "name": name,
        "inherits": inherits,
        "from": "User",
        "instantiation": "true",
        "version": PRESET_VERSION,
        "filament_settings_id": [name],
    }
    if compatible_printers:
        preset["compatible_printers"] = list(compatible_printers)
    if notes:
        preset["filament_notes"] = [notes]
    for key in sorted(settings):
        val = settings[key]
        if val is None or val == "":
            continue
        preset[key] = [_fmt(val)]
    return preset


def info_file(updated: int | None = None) -> str:
    """Companion .info file Orca writes next to each user preset."""
    return (
        "sync_info = \n"
        "user_id = \n"
        "setting_id = \n"
        "base_id = \n"
        f"updated_time = {int(updated or time.time())}\n"
    )


def _parse_scalar(s: str):
    if s in ("nil", ""):
        return None
    try:
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        if re.fullmatch(r"-?\d*\.\d+(e-?\d+)?|-?\d+e-?\d+", s):
            return float(s)
    except ValueError:
        pass
    return s


def from_preset(preset: dict) -> dict:
    """Flatten an Orca preset into {settings, name, inherits, material}."""
    settings = {}
    for key, val in preset.items():
        if key in _META_KEYS:
            continue
        if isinstance(val, list):
            if not val or not all(isinstance(x, str) for x in val):
                continue
            val = val[0]
        if not isinstance(val, str):
            continue
        if "gcode" in key:
            continue  # keep imports to tuning values
        parsed = _parse_scalar(val)
        if parsed is not None:
            settings[key] = parsed
    material = settings.get("filament_type")
    notes = preset.get("filament_notes")
    notes = notes[0] if isinstance(notes, list) and notes and isinstance(notes[0], str) else ""
    return {
        "name": preset.get("name", "Imported filament"),
        "inherits": preset.get("inherits", ""),
        "material": material if isinstance(material, str) else None,
        "settings": settings,
        "sources": read_sources_tag(notes, settings),
        "notes": notes,
    }


def linux_installs(home: Path | None = None) -> list[dict]:
    """Every OrcaSlicer settings folder on this Linux machine:
    - native / AppImage / distro package: ~/.config/OrcaSlicer (or $XDG_CONFIG_HOME)
    - Flatpak (Flathub): ~/.var/app/<app id>/config/OrcaSlicer"""
    home = home or Path.home()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    out = [{"kind": "native", "app_id": None, "config": xdg / "OrcaSlicer"}]
    flat = home / ".var" / "app"
    if flat.is_dir():
        for app in sorted(flat.iterdir()):
            if "orcaslicer" in app.name.lower():
                out.append({"kind": "flatpak", "app_id": app.name, "config": app / "config" / "OrcaSlicer"})
    return out


def _last_used(install: dict) -> float:
    conf = install["config"] / "OrcaSlicer.conf"
    try:
        return conf.stat().st_mtime
    except OSError:
        return -1.0


def linux_install(home: Path | None = None) -> dict:
    """The Orca install in use: the one whose settings were saved most recently."""
    found = linux_installs(home)
    return max(found, key=_last_used) if any(_last_used(i) >= 0 for i in found) else found[0]


def config_dir() -> Path | None:
    """OrcaSlicer's settings folder on this computer (may not exist yet)."""
    override = os.environ.get("ORCA_CONFIG_DIR")
    if override:
        return Path(override)
    system = platform.system()
    home = Path.home()
    if system == "Windows":
        base = os.environ.get("APPDATA")
        return Path(base) / "OrcaSlicer" if base else None
    if system == "Darwin":
        return home / "Library" / "Application Support" / "OrcaSlicer"
    return linux_install(home)["config"]


def install_kind() -> str:
    """How Orca is installed: windows, mac, native (Linux AppImage/package) or flatpak."""
    system = platform.system()
    if system == "Windows":
        return "windows"
    if system == "Darwin":
        return "mac"
    if os.environ.get("ORCA_CONFIG_DIR"):
        return os.environ.get("ORCA_INSTALL_KIND", "native")
    return linux_install()["kind"]


def user_filament_dirs(root: Path | None = None) -> list[Path]:
    """All user/<id>/filament folders. 'default' is used when not logged in."""
    root = root or config_dir()
    if not root:
        return []
    user = root / "user"
    if not user.is_dir():
        return []
    return sorted(p / "filament" for p in user.iterdir()
                  if p.is_dir() and (p / "filament").is_dir())


def active_user_dir(root: Path | None = None) -> Path | None:
    """The user/<folder>/filament folder Orca currently loads presets from.

    Orca reads presets from user/default when you're not logged in and from
    your account folder when you are; its config file records which
    ("preset_folder"). Falls back to user/default.
    """
    root = root or config_dir()
    if not root or not root.is_dir():
        return None
    folder = None
    conf = root / "OrcaSlicer.conf"
    try:
        text = conf.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'"preset_folder"\s*:\s*"([^"]*)"', text)
        if m and m.group(1).strip():
            folder = m.group(1).strip()
    except OSError:
        pass
    if not folder or not re.fullmatch(r"[\w.-]+", folder):
        folder = "default"
    return root / "user" / folder / "filament"


def account_dirs(root: Path | None = None) -> list[Path]:
    """Every Orca account folder (user/default, and one per account you've signed in with)."""
    root = root or config_dir()
    user = (root / "user") if root else None
    if not user or not user.is_dir():
        return []
    return sorted(d for d in user.iterdir() if d.is_dir() and re.fullmatch(r"[\w.-]+", d.name))


def install_dirs(root: Path | None = None) -> list[Path]:
    """Folders the app may install into: the active one first, then any others."""
    out = []
    active = active_user_dir(root)
    if active:
        out.append(active)
    out += [d for d in user_filament_dirs(root) if d != active]
    return out


def scan(root: Path | None = None) -> list[dict]:
    """List user filament presets found in Orca's folder."""
    found = []
    for d in user_filament_dirs(root):
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("type", "filament") != "filament":
                continue
            found.append({
                "path": str(f),
                "account": d.parent.name,
                "name": data.get("name", f.stem),
                "inherits": data.get("inherits", ""),
                "modified": int(f.stat().st_mtime),
            })
    return found


def install(preset: dict, target_dir: Path) -> Path:
    """Write preset + .info into an Orca user filament folder."""
    target_dir.mkdir(parents=True, exist_ok=True)
    base = safe_filename(preset["name"])
    path = target_dir / f"{base}.json"
    path.write_text(json.dumps(preset, indent=4), encoding="utf-8")
    (target_dir / f"{base}.info").write_text(info_file(), encoding="utf-8")
    return path


# ------------------------------------------------- your own group in Orca
DEFAULT_GROUP = {"name": "VlottizFF", "as_vendor": True, "prefix_names": True, "in_bundle": True, "auto_add": True}


def group_name(name: str, group: dict | None) -> str:
    """Preset name as exported, e.g. 'VlottizFF Giantarm PLA Silk @Snapmaker U1'."""
    g = (group or {}).get("name", "").strip()
    if not g or not (group or {}).get("prefix_names"):
        return name
    return name if name.lower().startswith(g.lower() + " ") else f"{g} {name}"


def strip_group(name: str, group: dict | None) -> str:
    g = (group or {}).get("name", "").strip()
    if g and name.lower().startswith(g.lower() + " "):
        return name[len(g) + 1:].strip()
    return name


def split_printer(name: str) -> tuple[str, str | None]:
    """'Giantarm PLA @Snapmaker U1' -> ('Giantarm PLA', 'Snapmaker U1')."""
    if " @" in name:
        base, printer = name.rsplit(" @", 1)
        return base.strip(), printer.strip() or None
    return name.strip(), None


COLOUR_WORDS = {
    "black", "white", "grey", "gray", "silver", "gold", "red", "blue", "green", "yellow", "orange", "purple",
    "pink", "brown", "beige", "ivory", "clear", "transparent", "natural", "navy", "teal", "cyan", "magenta",
    "copper", "bronze", "rainbow", "galaxy", "dark", "light", "sky", "olive", "mint", "violet", "rose",
    "matte", "translucent", "glow", "marble", "wood", "jade", "lavender", "turquoise", "charcoal", "cream",
}


def filament_from_preset(name: str, settings: dict, group: dict | None = None) -> dict:
    """Work out a filament log entry (brand, name, colour, specs) from a preset."""
    base, printer = split_printer(strip_group(name, group))
    vendor = settings.get("filament_vendor")
    gname = (group or {}).get("name", "")
    if not isinstance(vendor, str) or vendor.lower() in ("generic", gname.lower(), ""):
        vendor = None
    words = base.split()
    if not vendor and len(words) > 1:
        vendor = words[0]  # usually "Brand Material ..."
    if vendor and base.lower().startswith(vendor.lower() + " "):
        base = base[len(vendor) + 1:]
    colour_words = []
    words = base.split()
    while len(words) > 1 and words[-1].lower() in COLOUR_WORDS:
        colour_words.insert(0, words.pop())
    base = " ".join(words)
    spec = {}
    for src, dst in (("nozzle_temperature_range_low", "nozzle_min"), ("nozzle_temperature_range_high", "nozzle_max"),
                     ("filament_density", "density"), ("filament_max_volumetric_speed", "max_volumetric_speed")):
        if isinstance(settings.get(src), (int, float)):
            spec[dst] = settings[src]
    bed = settings.get("textured_plate_temp") or settings.get("hot_plate_temp")
    if isinstance(bed, (int, float)) and bed > 0:
        spec["bed_min"] = spec["bed_max"] = bed
    colour = settings.get("default_filament_colour")
    cost = settings.get("filament_cost")
    return {
        "brand": vendor,
        "name": base.strip() or name,
        "colour_name": " ".join(colour_words) or None,
        "colour_hex": colour if isinstance(colour, str) and colour.startswith("#") else None,
        "diameter": settings.get("filament_diameter") or 1.75,
        "price": cost if isinstance(cost, (int, float)) and cost > 0 else None,
        "weight_g": 1000 if isinstance(cost, (int, float)) and cost > 0 else None,
        "spec": spec,
        "printer_hint": printer,
    }


# ------------------------------------------------------- preset bundles
# Orca's "Bundle presets": a zip (.orca_filament) holding bundle_structure.json
# plus one preset .json per filament. File > Import > Import Configs installs it
# into user/<account>/_local/<id>/ and lists it under its own name (like OrcaGen).
# Format taken from OrcaSlicer's PresetBundle::import_presets / BundleMetadata.
BUNDLE_EXT = ".orca_filament"


def bundle_id(name: str) -> str:
    """Stable id, so importing a newer bundle replaces the old one."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "orbit"


def make_bundle(presets: list[dict], name: str, author: str = "", description: str = "") -> bytes:
    """Build an Orca filament bundle (zip bytes) from filament presets."""
    files: dict[str, dict] = {}
    for p in presets:
        base = safe_filename(p["name"])
        fname, n = base + ".json", 2
        while fname.lower() in {f.lower() for f in files}:
            fname, n = f"{base} ({n}).json", n + 1
        files[fname] = p
    now = int(time.time())
    manifest = {
        "id": bundle_id(name),
        "name": name,
        "version": time.strftime("%Y.%m.%d.%H%M", time.localtime(now)),
        "description": description or f"{name} filament presets from Orbit",
        "author": author,
        "updated_time": now,
        "print_presets": [],
        "filament_presets": list(files),
        "printer_presets": [],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bundle_structure.json", json.dumps(manifest, indent=4))
        for fname, p in files.items():
            z.writestr(fname, json.dumps(p, indent=4))
    return buf.getvalue()


def write_local_bundle(presets: list[dict], name: str, account_dir: Path, bid: str | None = None) -> tuple[str, list[str]]:
    """Write presets straight into Orca's local bundle folder (user/<account>/_local/<id>/).

    This is the layout Orca's Import Configs creates, and the one its plugin API can
    reload while Orca is running. Existing presets in the bundle are kept; ones with the
    same file name are replaced. Returns (bundle id, the names Orca will give them).
    bid: the bundle's folder; by default made from the name. Keep it fixed and the bundle
    can be renamed without Orca seeing new presets.
    """
    bid = bid or bundle_id(name)
    bdir = Path(account_dir) / "_local" / bid
    fdir = bdir / "filament"
    fdir.mkdir(parents=True, exist_ok=True)
    meta_path = bdir / "bundle_metadata.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    files = list(meta.get("filament_presets") or [])
    now = int(time.time())
    for p in presets:
        fname = safe_filename(p["name"]) + ".json"
        (fdir / fname).write_text(json.dumps(p, indent=4), encoding="utf-8")
        if fname not in files:
            files.append(fname)
    meta.update({"id": bid, "name": name, "version": time.strftime("%Y.%m.%d.%H%M", time.localtime(now)),
                 "description": meta.get("description") or f"{name} filament presets from Orbit",
                 "author": meta.get("author", ""), "imported_time": meta.get("imported_time", now),
                 "updated_time": now, "print_presets": meta.get("print_presets", []),
                 "filament_presets": files, "printer_presets": meta.get("printer_presets", [])})
    meta_path.write_text(json.dumps(meta, indent=4), encoding="utf-8")
    return bid, [f"_local/{bid}/{safe_filename(p['name'])}" for p in presets]  # Orca names them after the file


def bundle_family(bid: str, root: Path | None = None) -> list[Path]:
    """Orbit's bundle folders in every account: <bid> and, when split by material, <bid>-<material>."""
    out = []
    for a in account_dirs(root):
        base = a / "_local"
        if base.is_dir():
            out += sorted(d for d in base.iterdir() if d.is_dir() and (d.name == bid or d.name.startswith(bid + "-")))
    return out


def bundle_has_presets(bid: str, root: Path | None = None) -> bool:
    """Does any Orca account have presets in Orbit's bundle <bid> (or its per-material bundles)?"""
    return any(any((d / t).glob("*.json")) for d in bundle_family(bid, root) for t in ("filament", "process", "machine"))


_ORBIT_MADE = re.compile(r"presets from (Orbit|Filament Forge)\b")


def remove_empty_orbit_bundles(keep: str, root: Path | None = None) -> list[str]:
    """Delete empty local bundles that Orbit (or Filament Forge before it) made, except `keep`.
    Orca hides an empty bundle anyway; this only tidies the folder. Bundles you imported,
    or with any preset in them, are never touched."""
    import shutil
    removed = []
    for acct in account_dirs(root):
        base = acct / "_local"
        if not base.is_dir():
            continue
        for b in base.iterdir():
            if not b.is_dir() or b.name == keep:
                continue
            try:
                meta = json.loads((b / "bundle_metadata.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not _ORBIT_MADE.search(str(meta.get("description") or "")):
                continue
            if any(f.is_file() for f in b.rglob("*") if f.name != "bundle_metadata.json"):
                continue
            shutil.rmtree(b, ignore_errors=True)
            removed.append(f"{acct.name}/_local/{b.name}")
    return removed


def rename_local_bundle(bid: str, name: str, account_dir: Path) -> bool:
    """Change the name Orca shows for a local bundle (its sub-menu). Its presets keep their names."""
    meta_path = Path(account_dir) / "_local" / bid / "bundle_metadata.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    meta["name"] = name
    meta["description"] = f"{name} filament presets from Orbit"
    meta["updated_time"] = int(time.time())
    meta_path.write_text(json.dumps(meta, indent=4), encoding="utf-8")
    return True


# ---------------------------------------------- where values came from
# Stored inside the preset's Notes (filament_notes) so calibrated values stay
# calibrated after an export -> import round trip, and reused by the QR code.
# Field order is frozen: printed QR swatches depend on it. Only ever append.
QR_FIELDS_V1 = [
    "filament_type", "filament_vendor", "default_filament_colour", "filament_diameter", "filament_density",
    "filament_cost", "nozzle_temperature", "nozzle_temperature_initial_layer", "nozzle_temperature_range_low",
    "nozzle_temperature_range_high", "hot_plate_temp", "hot_plate_temp_initial_layer", "textured_plate_temp",
    "textured_plate_temp_initial_layer", "temperature_vitrification", "filament_flow_ratio",
    "filament_max_volumetric_speed", "enable_pressure_advance", "pressure_advance", "filament_retraction_length",
    "filament_retraction_speed", "fan_min_speed", "fan_max_speed", "overhang_fan_speed",
    "close_fan_the_first_x_layers", "fan_cooling_layer_time", "slow_down_layer_time",
]
SOURCE_CODES = {"calibrated": "c", "tested": "t", "manual": "m", "imported": "i",
                "printer": "p", "manufacturer": "f", "baseline": "b", "community": "o"}
_CODE_SOURCES = {v: k for k, v in SOURCE_CODES.items()}
_TAG = re.compile(r"\[ff1:([a-z-]+)\]")


def sources_code(settings: dict, sources: dict) -> str:
    return "".join(SOURCE_CODES.get(sources.get(k, "").split(":")[0], "-") if k in settings else "-"
                   for k in QR_FIELDS_V1)


def read_sources_tag(notes: str, settings: dict) -> dict:
    """Sources from a [ff1:...] tag; anything not covered counts as imported."""
    out = {k: "imported" for k in settings}
    m = _TAG.search(notes or "")
    if m:
        for key, code in zip(QR_FIELDS_V1, m.group(1)):
            if key in settings and code in _CODE_SOURCES:
                out[key] = _CODE_SOURCES[code]
    return out


def notes_for(settings: dict, sources: dict, calibrations: list[dict] | None = None,
              walls_line: str | None = None) -> str:
    """Readable notes for Orca's Notes tab, ending with the machine-readable tag."""
    lines = ["Made with Orbit."]
    if walls_line:
        lines.append(walls_line)
    cal = [k for k in QR_FIELDS_V1 if sources.get(k) == "calibrated" and k in settings]
    if cal:
        lines.append("Calibrated: " + ", ".join(f"{k} {_fmt(settings[k])}" for k in cal))
    tested = [k for k in QR_FIELDS_V1 if sources.get(k) == "tested" and k in settings]
    if tested:
        lines.append("Proven in a print: " + ", ".join(tested))
    lines.append(f"[ff1:{sources_code(settings, sources)}]")
    return "\n".join(lines)


# ------------------------------------------- finding & removing our presets
def preset_dirs(root: Path | None = None) -> list[tuple[str, Path]]:
    """Every folder Orca loads filament presets from: user presets and imported bundles."""
    root = root or config_dir()
    if not root:
        return []
    user = root / "user"
    if not user.is_dir():
        return []
    out = []
    for acct in sorted(p for p in user.iterdir() if p.is_dir()):
        if (acct / "filament").is_dir():
            out.append(("user", acct / "filament"))
        for kind, sub in (("bundle", "_local"), ("bundle", "_subscribed")):
            base = acct / sub
            if base.is_dir():
                for b in sorted(p for p in base.iterdir() if (p / "filament").is_dir()):
                    out.append((kind, b / "filament"))
    return out


def name_variants(profile_name: str, group: dict | None) -> set[str]:
    """Names this profile may have in Orca: with and without your group prefix."""
    plain = strip_group(profile_name, group)
    names = {plain, group_name(plain, group)}
    g = (group or {}).get("name", "").strip()
    if g:
        names.add(f"{g} {plain}")
    names |= {safe_filename(n) for n in names if n}  # as Orca has it: / : * ? become _
    return {n.lower() for n in names if n}


def find_copies(names: set[str], root: Path | None = None) -> list[dict]:
    """Preset files in Orca whose name is one of `names` (case-insensitive)."""
    found = []
    for kind, d in preset_dirs(root):
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            name = str(data.get("name") or f.stem)
            if name.lower() in names or f.stem.lower() in {safe_filename(n).lower() for n in names}:
                found.append({"path": str(f), "name": name, "kind": kind, "account": d.parents[2].name
                              if kind == "bundle" else d.parent.name, "content": data})
    return found


def remove_copy(path: Path) -> None:
    """Delete a preset (and its .info); for bundles also drop it from the bundle's list."""
    path = Path(path)
    path.unlink(missing_ok=True)
    path.with_suffix(".info").unlink(missing_ok=True)
    meta = path.parent.parent / "bundle_metadata.json"
    if path.parent.name == "filament" and meta.is_file():
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            if isinstance(m.get("filament_presets"), list):
                m["filament_presets"] = [x for x in m["filament_presets"] if x != path.name]
                meta.write_text(json.dumps(m, indent=4), encoding="utf-8")
        except (OSError, ValueError):
            pass


def orca_running() -> bool:
    """Best effort: is OrcaSlicer open right now? (It only reads presets when it starts.)"""
    import subprocess
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=5,
                                 creationflags=0x08000000).stdout
        else:
            out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "orca-slicer" in out.lower() or "orcaslicer" in out.lower()


# ------------------------------------------------- the usage hook in process presets
def sandbox_hook(port: int = 8765) -> str:
    """The usage hook for a Flatpak Orca. Its scripts run inside the Flatpak sandbox, which can't
    start Orbit, so the script sends the G-code's start and end (where Orca writes the grams) to
    Orbit over 127.0.0.1 with curl. If Orbit says "stop" (you answered Stop to "Print anyway?")
    it fails, so Orca doesn't export or send; if Orbit isn't running it lets the print through.
    Orca runs it as: $SHELL -c '<this> <gcode path>'."""
    script = ('f="$1"; n=$(basename "${SLIC3R_PP_OUTPUT_NAME:-$f}"); '
              f'if [ $(wc -c < "$f") -le {1_000_000} ]; then c="cat"; else c="ends"; fi; '
              'ends() { head -c 400000 "$1"; echo; tail -c 600000 "$1"; }; '
              '$c "$f" | curl -sf --max-time 900 -H "X-Orbit-Job: $n" --data-binary @- '
              f'http://127.0.0.1:{port}/api/usage/raw >/dev/null; '
              '[ $? -eq 22 ] && { echo "Orbit: stopped, not enough filament" >&2; exit 1; }; exit 0')
    return f"sh -c '{script}' orbit-usage"


def is_hook_line(line: str) -> bool:
    """An Orbit usage hook, wherever the app was when it was added."""
    low = str(line).lower()
    flat = low.replace(" ", "")
    if "/api/usage/raw" in low:  # the Flatpak (curl) version
        return True
    # Orbit.exe / Orbit AppImage now; FilamentForge.exe before the rename (replaced with the new line)
    return "--report" in low and ("filamentforge" in flat or "orbit" in flat or "run.py" in low)


def process_presets(root: Path | None = None) -> list[Path]:
    """Your own process (print settings) presets, in every Orca account folder."""
    root = root or config_dir()
    user = (root / "user") if root else None
    if not user or not user.is_dir():
        return []
    return sorted(f for acct in user.iterdir() if (acct / "process").is_dir() for f in (acct / "process").glob("*.json"))


def hook_status(cmd: str, root: Path | None = None) -> list[dict]:
    out = []
    for f in process_presets(root):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        lines = data.get("post_process") or []
        lines = [lines] if isinstance(lines, str) else [str(x) for x in lines]
        out.append({"name": str(data.get("name") or f.stem), "path": str(f),
                    "has_hook": cmd in lines, "old_hook": any(is_hook_line(x) and x != cmd for x in lines)})
    return out


def ensure_hook(cmd: str, root: Path | None = None) -> list[str]:
    """Add the usage hook to every process preset that's missing it, and update old ones
    (e.g. after the app moved). Other post-processing scripts are kept. Returns the names changed."""
    changed = []
    for f in process_presets(root):
        try:
            raw = f.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        lines = data.get("post_process") or []
        lines = [lines] if isinstance(lines, str) else [str(x) for x in lines]
        new = [x for x in lines if x.strip() and not is_hook_line(x)] + [cmd]
        if new == lines:
            continue
        data["post_process"] = new
        tmp = f.with_name(f.name + ".ff-tmp")
        tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
        changed.append(str(data.get("name") or f.stem))
    return changed

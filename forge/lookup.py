"""Look up settings other people use for a filament, with where they came from.

Two kinds of source:

- **Orca's own filament profiles** (offline). Orca ships hundreds of brand profiles
  (Polymaker, eSUN, Elegoo, Snapmaker, Sunlu, ...) in its install folder, and keeps the
  ones for your printers in its settings folder. These are matched by brand, product name
  and material, with a bonus when the profile is made for your printer.
- **The web** (optional). The app searches for "<brand> <filament> <printer> settings",
  opens the top results and the local AI reads the slicer settings off each page. Every
  value has to appear on the page, or it's dropped.

Each value gets a weight from where it came from (maker's own site > Orca's profile >
Printables/MakerWorld > Reddit/forums > other sites) and whether it's for your printer.
Values for the same setting are combined: the suggestion is the weighted median, and the
confidence grows with how much weight agrees with it and how many sources there are.
"""

from __future__ import annotations

import json
import math
import os
import platform
import re
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

from . import orca

# setting -> (label, min, max, how close two values must be to "agree", is absolute)
SETTINGS: dict[str, tuple[str, float, float, float, bool]] = {
    "nozzle_temperature": ("Nozzle temperature (°C)", 150, 350, 5, True),
    "nozzle_temperature_initial_layer": ("First layer nozzle (°C)", 150, 350, 5, True),
    "hot_plate_temp": ("Bed, smooth plate (°C)", 0, 130, 5, True),
    "textured_plate_temp": ("Bed, textured plate (°C)", 0, 130, 5, True),
    "filament_flow_ratio": ("Flow ratio", 0.8, 1.2, 0.02, True),
    "pressure_advance": ("Pressure advance", 0.0, 0.2, 0.01, True),
    "filament_max_volumetric_speed": ("Max flow (mm³/s)", 1, 60, 0.15, False),
    "filament_retraction_length": ("Retraction length (mm)", 0, 10, 0.2, True),
    "filament_retraction_speed": ("Retraction speed (mm/s)", 5, 150, 0.2, False),
    "fan_max_speed": ("Fan, max (%)", 0, 100, 15, True),
    "fan_min_speed": ("Fan, min (%)", 0, 100, 15, True),
    "filament_density": ("Density (g/cm³)", 0.8, 2.5, 0.03, True),
}

# Base trust for each kind of source.
WEIGHTS = {"maker": 1.0, "orca": 0.8, "community": 0.6, "forum": 0.5, "web": 0.4}
PRINTER_MATCH = 1.25     # made for your printer
PRINTER_OTHER = 0.85     # made for a different printer
MAX_CONFIDENCE = 90      # a lookup never beats your own calibration (100)
COMMUNITY_SITES = ("printables.com", "makerworld.com", "thingiverse.com", "github.com")
FORUM_SITES = ("reddit.com", "forum.", "community.", "discord", "facebook.com")


# ------------------------------------------------------------ Orca profiles
def windows_install_dirs() -> list[Path]:
    """Where Orca is installed on Windows, wherever you put it: its uninstall entry in the registry."""
    if platform.system() != "Windows":
        return []
    try:
        import winreg
    except ImportError:
        return []
    found = []
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in keys:
        try:
            with winreg.OpenKey(hive, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                            name = str(winreg.QueryValueEx(k, "DisplayName")[0])
                            if "orca" not in name.lower() or "slicer" not in name.lower():
                                continue
                            for value in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                try:
                                    raw = str(winreg.QueryValueEx(k, value)[0]).strip().strip('"').split('",')[0].split(",")[0]
                                except OSError:
                                    continue
                                p = Path(raw)
                                p = p if p.suffix.lower() != ".exe" else p.parent
                                if (p / "resources").is_dir():
                                    found.append(p)
                                    break
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def resource_dirs() -> list[Path]:
    """Folders holding Orca's bundled vendor profiles: the install folder and the settings folder."""
    out = []
    env = os.environ.get("ORCA_RESOURCES_DIR")
    if env:
        out.append(Path(env))
    system = platform.system()
    if system == "Windows":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA") and str(Path(os.environ["LOCALAPPDATA"]) / "Programs")):
            if base:
                out.append(Path(base) / "OrcaSlicer" / "resources" / "profiles")
        out += [d / "resources" / "profiles" for d in windows_install_dirs()]
    elif system == "Darwin":
        out.append(Path("/Applications/OrcaSlicer.app/Contents/Resources/profiles"))
    else:
        out += [Path("/usr/share/OrcaSlicer/resources/profiles"), Path("/opt/OrcaSlicer/resources/profiles")]
        # Flatpak (system-wide or per-user install), and a running Orca AppImage (mounted while it runs)
        for base in (Path("/var/lib/flatpak/app"), Path.home() / ".local/share/flatpak/app"):
            if base.is_dir():
                out += sorted(base.glob("*[Oo]rca[Ss]licer*/current/active/files/share/*/resources/profiles"))
        out += sorted(Path("/tmp").glob(".mount_*[Oo]rca*/resources/profiles"))
    root = orca.config_dir()
    if root:
        out.append(root / "system")
    return [d for d in out if d.is_dir()]


_index_cache: dict[str, dict] = {}


def filament_index(dirs: list[Path] | None = None) -> dict[str, tuple[Path, str]]:
    """{preset name: (file, vendor folder)} for every filament profile Orca ships."""
    dirs = resource_dirs() if dirs is None else dirs
    key = "|".join(str(d) for d in dirs)
    if key in _index_cache:
        return _index_cache[key]
    found: dict[str, tuple[Path, str]] = {}
    for d in dirs:
        for vendor in sorted(p for p in d.iterdir() if (p / "filament").is_dir()):
            for f in sorted((vendor / "filament").rglob("*.json")):
                try:
                    head = f.read_text(encoding="utf-8", errors="replace")[:4000]
                except OSError:
                    continue
                m = re.search(r'"name"\s*:\s*"((?:[^"\\]|\\.)*)"', head)
                name = json.loads(f'"{m.group(1)}"') if m else f.stem
                found.setdefault(name, (f, vendor.name))
    _index_cache[key] = found
    return found


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def resolve(name: str, index: dict, own: set | None = None) -> dict:
    """The profile with everything it inherits. `own` collects the keys set by real presets
    in the chain (names with "@"), not by Orca's shared templates like fdm_filament_pla."""
    chain, seen, cur = [], set(), name
    while cur and cur not in seen and cur in index and len(chain) < 12:
        seen.add(cur)
        data = _load(index[cur][0])
        chain.append((cur, data))
        cur = data.get("inherits")
    merged: dict = {}
    for cname, data in reversed(chain):
        merged.update(data)
        if own is not None and "@" in cname:
            own.update(data)
    return merged


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def _num(v) -> float | None:
    v = _first(v)
    try:
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+]+", (s or "").lower()) if len(w) > 1}


def norm_material(m: str | None) -> str:
    m = (m or "").upper().replace(" ", "").replace("_", "-")
    m = m.replace("SILK", "").replace("MATTE", "").replace("HS", "").replace("HIGHSPEED", "")
    return {"PLA+": "PLA", "PLAPLUS": "PLA", "NYLON": "PA"}.get(m, m)


MATERIAL_WORDS = {"pla", "pla+", "petg", "pet", "abs", "asa", "tpu", "pa", "pc", "pva", "hips", "nylon", "filament",
                  "1kg", "175mm", "75mm", "1.75mm", "spool", "3d", "printer", "plus"}


def product_words(brand: str, name: str) -> set[str]:
    """What makes this product different from the brand's others: 'PolyTerra', 'Silk', 'Rapid'..."""
    return _words(name) - _words(brand) - MATERIAL_WORDS


def match_profiles(brand: str, name: str, material: str, printer: str | None,
                   index: dict | None = None, limit: int = 3) -> list[dict]:
    """Orca profiles for this filament, best first, each with a weight.

    - Same brand and product (e.g. "PolyTerra"): full weight, more the closer the name.
    - Same brand, other product: a little weight (a brand's PLAs tend to print alike).
    - Orca's generic profile for the material: some weight, at most one.
    A profile Orca keeps in several copies (@base, @System, @<printer>) counts once.
    """
    index = filament_index() if index is None else index
    brand_l = (brand or "").strip().lower()
    want = product_words(brand, name)
    mat = norm_material(material)
    silk = "silk" in f"{material} {name}".lower()
    printer_l = (printer or "").lower()
    model = printer_l.split(" (")[0]
    scored = []
    for pname, (path, vendor) in index.items():
        low = pname.lower()
        if "@" not in low and not low.startswith(("generic", brand_l or "\0")):
            continue  # base templates like "fdm_filament_pla"
        is_brand = bool(brand_l) and (brand_l in low or brand_l == vendor.lower())
        if not is_brand and not low.startswith("generic"):
            continue
        own: set = set()
        cfg = resolve(pname, index, own)  # "@base" brand profiles are templates in Orca, but their values still count
        if norm_material(_first(cfg.get("filament_type"))) != mat:
            continue
        words = _words(pname.split("@")[0])
        if ("silk" in words) != silk:
            continue  # silk and normal PLA print differently
        if want:
            overlap = len(want & words) / len(want)
        else:  # e.g. "eSUN PLA+": no product word, so the name has to match exactly
            overlap = 1.0 if pname.split("@")[0].strip().lower() == f"{brand} {name}".strip().lower() else 0.0
        if is_brand and overlap > 0:
            w, match = WEIGHTS["orca"] * (0.6 + 0.4 * overlap), "product"
        elif is_brand:
            w, match = WEIGHTS["orca"] * 0.4, "brand"
        else:
            w, match = WEIGHTS["orca"] * 0.45, "generic"
        compat = [c.lower() for c in (cfg.get("compatible_printers") or [])]
        at = low.split("@", 1)[1].strip() if "@" in low else ""
        if printer_l and (printer_l in compat or (model and (model in at or model.split()[-1] in at.split()))):
            w *= PRINTER_MATCH
            fits = "your printer"
        elif at in ("", "base", "system") or not compat:
            fits = "any printer"
        else:
            w *= PRINTER_OTHER
            fits = f"another printer ({pname.split('@', 1)[1].strip()})"
        nozzle = re.search(r"(\d\.\d)\s*nozzle", printer_l)
        if nozzle and nozzle.group(1) in at:
            w += 0.001  # prefer the copy for your nozzle size among identical profiles
        values = {}
        for key, (_, lo, hi, *_rest) in SETTINGS.items():
            if is_brand and key not in own:
                continue  # Orca's generic default, not something this brand chose
            v = _num(cfg.get(key))
            if v is not None and lo <= v <= hi:
                values[key] = v
        if not values:
            continue
        scored.append({"kind": "orca", "title": f"Orca profile: {pname}", "url": None, "path": str(path),
                       "weight": round(w, 3), "fits": fits, "values": values, "match": match,
                       "brand_match": is_brand, "family": pname.split("@")[0].strip().lower()})
    rank = {"product": 0, "brand": 1, "generic": 2}
    scored.sort(key=lambda x: (rank[x["match"]], -x["weight"]))
    out, families, generic = [], set(), False
    best = scored[0]["match"] if scored else None
    for s in scored:
        if s["family"] in families:
            continue  # the same profile again (@base / @System / another printer)
        if s["match"] == "brand" and best == "product":
            continue  # we have the actual product; skip the brand's other products
        if s["match"] == "generic":
            if generic:
                continue
            generic = True
        families.add(s["family"])
        out.append(s)
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------- web
def search_query(brand: str, name: str, material: str, printer: str | None) -> str:
    model = (printer or "").split(" (")[0]
    return " ".join(x for x in (brand, name if material.lower() in name.lower() else f"{name} {material}",
                                model, "orca slicer settings") if x)


def parse_ddg(html: str, limit: int = 6) -> list[dict]:
    """Results from DuckDuckGo's plain HTML page."""
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        href, title = m.group(1), re.sub(r"<[^>]+>", "", m.group(2))
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        if href.startswith("//"):
            href = "https:" + href
        if not href.startswith("http") or "duckduckgo.com" in href:
            continue
        out.append({"url": href, "title": re.sub(r"\s+", " ", title).strip()})
        if len(out) >= limit:
            break
    return out


def search(query: str, brave_key: str | None = None, limit: int = 6, get=None) -> list[dict]:
    """Search the web: Brave's API when a key is set, else DuckDuckGo's HTML page."""
    import urllib.request
    get = get or (lambda url, headers: urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                                              timeout=15).read().decode("utf-8", "replace"))
    if brave_key:
        data = json.loads(get(f"https://api.search.brave.com/res/v1/web/search?q={quote_plus(query)}&count={limit}",
                              {"Accept": "application/json", "X-Subscription-Token": brave_key}))
        return [{"url": r["url"], "title": r.get("title", "")} for r in data.get("web", {}).get("results", [])][:limit]
    html = get(f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
               {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    return parse_ddg(html, limit)


def site_kind(url: str, brand: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    b = re.sub(r"[^a-z0-9]", "", (brand or "").lower())
    if b and b in host.replace("-", "").replace(".", ""):
        return "maker"
    if any(s in host for s in COMMUNITY_SITES):
        return "community"
    if any(s in host for s in FORUM_SITES):
        return "forum"
    return "web"


PROMPT = (
    "You read 3D-printing pages and pull out the slicer settings someone used or recommends for ONE filament.\n"
    "Rules:\n"
    "- Only use numbers written in the text. Never fill in typical values from general knowledge.\n"
    "- If a setting isn't stated, set it to null.\n"
    "- Temperatures in °C. Flow ratio as a decimal like 0.98 (95% means 0.95). Fan as a percent 0-100.\n"
    "- Pressure advance (also called linear advance or K) as a decimal like 0.04.\n"
    "- printer: the printer model the settings are for, if the text says; else null."
)


def page_schema() -> dict:
    props = {k: {"type": ["number", "null"]} for k in SETTINGS}
    props["printer"] = {"type": ["string", "null"]}
    return {"type": "object", "properties": props, "required": list(props)}


def _in_text(value: float, text: str, key: str) -> bool:
    """Is this number (or its percent form) actually written on the page?"""
    cands = {f"{value:g}", f"{value:.2f}".rstrip("0").rstrip("."), f"{value:.1f}".rstrip("0").rstrip(".")}
    if key == "filament_flow_ratio":
        cands.add(f"{value * 100:g}")
    nums = set(re.findall(r"\d+(?:[.,]\d+)?", text.replace(",", ".")))
    return bool(cands & nums) or any(c.startswith("0.") and c[1:] in nums for c in cands)


def read_page(chat, url: str, title: str, brand: str, printer: str | None, fetch) -> dict | None:
    """Fetch one result and have the AI pull the settings off it."""
    try:
        _kind, text = fetch(url)
    except Exception:  # noqa: BLE001 - a page that won't load is just skipped
        return None
    if not text or len(text) < 80:
        return None
    content = chat([{"role": "system", "content": PROMPT},
                    {"role": "user", "content": f"TEXT START\n{text}\nTEXT END"}], page_schema())
    try:
        raw = json.loads(content)
    except ValueError:
        m = re.search(r"\{.*\}", content or "", re.S)
        if not m:
            return None
        raw = json.loads(m.group(0))
    values = {}
    for key, (_, lo, hi, *_r) in SETTINGS.items():
        v = raw.get(key)
        if isinstance(v, (int, float)) and lo <= v <= hi and _in_text(float(v), text, key):
            values[key] = float(v)
        elif key == "filament_flow_ratio" and isinstance(v, (int, float)) and 80 <= v <= 120 and _in_text(v / 100, text, key):
            values[key] = v / 100
    if not values:
        return None
    kind = site_kind(url, brand)
    w = WEIGHTS[kind]
    page_printer = (raw.get("printer") or "").lower()
    model = (printer or "").lower().split(" (")[0]
    if model and (model in page_printer or model in text.lower()):
        w *= PRINTER_MATCH
        fits = "your printer"
    elif page_printer:
        w *= PRINTER_OTHER
        fits = f"another printer ({raw.get('printer')})"
    else:
        fits = "printer not stated"
    return {"kind": kind, "title": title or url, "url": url, "weight": round(w, 3), "fits": fits, "values": values}


# --------------------------------------------------------------- combine
def _agree(a: float, b: float, key: str) -> bool:
    _, _, _, tol, absolute = SETTINGS[key]
    return abs(a - b) <= tol if absolute else abs(a - b) <= tol * max(abs(a), abs(b), 1e-9)


def combine(sources: list[dict]) -> dict:
    """Per setting: the suggested value, a confidence (0-90) and which sources gave what."""
    out = {}
    for key in SETTINGS:
        cands = [(s["values"][key], s["weight"], i) for i, s in enumerate(sources) if key in s["values"]]
        if not cands:
            continue
        # weighted median
        cands.sort()
        total = sum(w for _, w, _ in cands)
        acc, pick = 0.0, cands[0][0]
        for v, w, _ in cands:
            acc += w
            if acc >= total / 2:
                pick = v
                break
        agree = [(v, w, i) for v, w, i in cands if _agree(v, pick, key)]
        support = sum(w for _, w, _ in agree)
        share = support / total
        # More agreeing weight -> surer; disagreement lowers it, but a weak dissenting source only a little.
        conf = (1 - math.exp(-1.2 * support)) * math.sqrt(share) * 100
        if len({i for *_x, i in agree}) >= 3:
            conf += 5
        conf = int(max(10, min(MAX_CONFIDENCE, round(conf))))
        out[key] = {"label": SETTINGS[key][0], "value": round(pick, 4), "confidence": conf,
                    "agree": len(agree), "of": len(cands),
                    "from": [{"source": i, "value": v, "weight": w} for v, w, i in cands]}
    return out

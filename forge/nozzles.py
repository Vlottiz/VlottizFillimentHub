"""Nozzle types: Standard and High flow hotends (e.g. the Phaetus Liber for the Snapmaker U1).

A high-flow hotend has a longer melt zone, so the same filament wants different values
on it: a higher max volumetric speed, usually more pressure advance, sometimes a hotter
nozzle. Each profile keeps its own High flow values next to its normal ones. Until you
calibrate on a high-flow toolhead those are estimates from the maker's lab numbers.
"""
from __future__ import annotations

import re

STANDARD, HIGH_FLOW = "standard", "high_flow"
TYPES = {STANDARD: "Standard", HIGH_FLOW: "High flow"}
PREFIX = "HF "  # the Orca preset for a high-flow toolhead: "HF <name>", so it shows in Orca's narrow slot box
SUFFIX = " (HF)"  # older Orbit put it at the end: "<name> (HF) @printer" (cleaned up when the new one goes in)

# The values that change with the hotend, shown on the profile page.
KEYS = [
    ("filament_max_volumetric_speed", "Max flow", "mm³/s"),
    ("pressure_advance", "Pressure advance", ""),
    ("nozzle_temperature", "Nozzle temperature", "°C"),
    ("nozzle_temperature_initial_layer", "First layer temperature", "°C"),
    ("filament_retraction_length", "Retraction length", "mm"),
    ("filament_flow_ratio", "Flow ratio", ""),
]
KEY_NAMES = {k for k, _, _ in KEYS}

# Flow gain over the stock U1 hotend in Snapmaker's lab test of the Liber (Sept 2026):
# PLA +66 %, ABS +87 %, PETG HF +43 %. Others: a careful guess.
GAIN = {"PLA": 1.66, "ABS": 1.87, "ASA": 1.8, "PETG": 1.43, "PCTG": 1.43, "PC": 1.5, "PA": 1.5}
DEFAULT_GAIN = 1.4
RATED_MAX = 55.0  # mm³/s, Phaetus's rating for the Liber

# Phaetus/Snapmaker: "CF/GF-reinforced filaments, Wood PLA, and TPU are not recommended
# due to potential clogging or feeding issues during high-flow printing."
NOT_FOR_HF = [
    (re.compile(r"\b(tpu|tpe|flex\w*)\b", re.I), "TPU and other flexible filaments"),
    (re.compile(r"wood|\bbamboo\b|\bcork\b", re.I), "wood-filled filaments"),
    (re.compile(r"(\b|[-_ ])(cf|gf)\d*\b|carbon|glass[- ]?fib|fibre|fiber", re.I),
     "carbon or glass fibre filaments"),
]


def normalise(kind: str | None) -> str:
    return HIGH_FLOW if str(kind or "").lower().replace(" ", "_").replace("-", "_") in (
        HIGH_FLOW, "hf", "highflow") else STANDARD


def gain_for(material: str | None) -> float:
    m = str(material or "").upper()
    for key, g in GAIN.items():
        if m.startswith(key):
            return g
    return DEFAULT_GAIN


def not_recommended(profile: dict) -> str | None:
    """Why this filament shouldn't go in a high-flow hotend, or None if it's fine."""
    filament = profile.get("filament") or {}
    text = " ".join(str(x or "") for x in (
        profile.get("name"), profile.get("material"), filament.get("name"), filament.get("material"),
        (profile.get("settings") or {}).get("filament_type")))
    for pattern, what in NOT_FOR_HF:
        if pattern.search(text):
            return (f"The hotend maker doesn't recommend {what} in a high-flow hotend: they can clog it "
                    f"or feed badly at high flow. Use a standard toolhead for this one.")
    return None


def _num(v):
    if isinstance(v, list):
        v = v[0] if v else None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def estimate(settings: dict, material: str | None, rated: float | None = None) -> dict:
    """Starting values for a high-flow hotend, worked out from the standard ones."""
    out = {}
    mvs = _num(settings.get("filament_max_volumetric_speed"))
    if mvs:
        out["filament_max_volumetric_speed"] = round(min(mvs * gain_for(material), rated or RATED_MAX), 1)
    return out


def values(profile: dict, rated: float | None = None) -> tuple[dict, dict]:
    """The High flow values of a profile: (settings, sources). Sources say 'calibrated',
    'set' (typed in) or 'estimate'. Anything not listed is the same as the standard value."""
    hf = profile.get("high_flow") or {}
    settings = dict(hf.get("settings") or {})
    sources = dict(hf.get("sources") or {})
    for k, v in estimate(profile.get("settings") or {}, profile.get("material"), rated).items():
        if k not in settings:
            settings[k] = v
            sources[k] = "estimate"
    return settings, sources


def effective(profile: dict, rated: float | None = None) -> dict:
    """All of a profile's settings as they'd be on a high-flow hotend."""
    hf, _ = values(profile, rated)
    return {**(profile.get("settings") or {}), **hf}


def view(profile: dict, rated: float | None = None) -> dict:
    """What the profile page shows: each value on Standard and on High flow."""
    hf, src = values(profile, rated)
    std = profile.get("settings") or {}
    rows = []
    for key, label, unit in KEYS:
        rows.append({"key": key, "label": label, "unit": unit, "standard": std.get(key),
                     "high_flow": hf.get(key, std.get(key)),
                     "source": src.get(key) or "same"})
    return {"rows": rows, "warning": not_recommended(profile),
            "calibrated": any(s == "calibrated" for s in src.values())}

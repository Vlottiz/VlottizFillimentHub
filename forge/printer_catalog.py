"""Popular printers built into Orbit, so setup works even when OrcaSlicer's printer library isn't found.

Orca's own presets are used first (they're more detailed). These fill the gap: build volume,
speed and acceleration limits as the makers publish them, all with a 0.4 mm nozzle. "Slots" is
how many filaments the printer can load at once (toolheads, or a filament changer that comes with it).
Check the numbers on the Details step: tuned printers (Voron and friends) differ a lot.
"""
from __future__ import annotations

# name: (vendor, bed X, bed Y, height, max speed mm/s, max accel mm/s², kinematics, slots)
PRINTERS: dict[str, tuple] = {
    # Bambu Lab
    "Bambu Lab X1 Carbon": ("Bambu Lab", 256, 256, 256, 500, 20000, "corexy", 1),
    "Bambu Lab X1E": ("Bambu Lab", 256, 256, 256, 500, 20000, "corexy", 1),
    "Bambu Lab P1S": ("Bambu Lab", 256, 256, 256, 500, 20000, "corexy", 1),
    "Bambu Lab P1P": ("Bambu Lab", 256, 256, 256, 500, 20000, "corexy", 1),
    "Bambu Lab A1": ("Bambu Lab", 256, 256, 256, 500, 10000, "cartesian", 1),
    "Bambu Lab A1 mini": ("Bambu Lab", 180, 180, 180, 500, 10000, "cartesian", 1),
    "Bambu Lab H2D": ("Bambu Lab", 325, 320, 325, 600, 20000, "corexy", 2),
    # Prusa
    "Prusa CORE One": ("Prusa", 250, 220, 270, 400, 12000, "corexy", 1),
    "Prusa MK4S": ("Prusa", 250, 210, 220, 300, 4000, "cartesian", 1),
    "Prusa MK4": ("Prusa", 250, 210, 220, 300, 4000, "cartesian", 1),
    "Prusa MK3S+": ("Prusa", 250, 210, 210, 200, 1250, "cartesian", 1),
    "Prusa MINI+": ("Prusa", 180, 180, 180, 200, 4000, "cartesian", 1),
    "Prusa XL (5 toolheads)": ("Prusa", 360, 360, 360, 400, 7000, "corexy", 5),
    "Prusa XL (1 toolhead)": ("Prusa", 360, 360, 360, 400, 7000, "corexy", 1),
    # Creality
    "Creality K2 Plus": ("Creality", 350, 350, 350, 600, 30000, "corexy", 1),
    "Creality K1 Max": ("Creality", 300, 300, 300, 600, 20000, "corexy", 1),
    "Creality K1C": ("Creality", 220, 220, 250, 600, 20000, "corexy", 1),
    "Creality K1": ("Creality", 220, 220, 250, 600, 20000, "corexy", 1),
    "Creality Hi": ("Creality", 260, 260, 300, 500, 20000, "cartesian", 1),
    "Creality Ender-3 V3": ("Creality", 220, 220, 250, 600, 20000, "corexy", 1),
    "Creality Ender-3 V3 KE": ("Creality", 220, 220, 240, 500, 8000, "cartesian", 1),
    "Creality Ender-3 V3 SE": ("Creality", 220, 220, 250, 250, 2500, "cartesian", 1),
    "Creality Ender-3 S1 Pro": ("Creality", 220, 220, 270, 150, 1000, "cartesian", 1),
    "Creality Ender-3 V2": ("Creality", 220, 220, 250, 180, 1000, "cartesian", 1),
    "Creality Ender-5 S1": ("Creality", 220, 220, 280, 250, 2000, "cartesian", 1),
    "Creality CR-10 SE": ("Creality", 220, 220, 265, 600, 20000, "cartesian", 1),
    # Elegoo
    "Elegoo Centauri Carbon": ("Elegoo", 256, 256, 256, 500, 20000, "corexy", 1),
    "Elegoo Neptune 4 Pro": ("Elegoo", 225, 225, 265, 500, 5000, "cartesian", 1),
    "Elegoo Neptune 4": ("Elegoo", 225, 225, 265, 500, 5000, "cartesian", 1),
    "Elegoo Neptune 4 Plus": ("Elegoo", 320, 320, 385, 500, 5000, "cartesian", 1),
    "Elegoo Neptune 4 Max": ("Elegoo", 420, 420, 480, 500, 5000, "cartesian", 1),
    # Anycubic
    "Anycubic Kobra S1": ("Anycubic", 250, 250, 250, 600, 20000, "corexy", 1),
    "Anycubic Kobra 3": ("Anycubic", 250, 250, 260, 600, 20000, "cartesian", 1),
    "Anycubic Kobra 3 Max": ("Anycubic", 420, 420, 500, 600, 20000, "cartesian", 1),
    "Anycubic Kobra 2 Neo": ("Anycubic", 220, 220, 250, 250, 2500, "cartesian", 1),
    # Qidi
    "Qidi Plus4": ("Qidi", 305, 305, 280, 600, 20000, "corexy", 1),
    "Qidi Q1 Pro": ("Qidi", 245, 245, 240, 600, 20000, "corexy", 1),
    "Qidi X-Max 3": ("Qidi", 325, 325, 315, 600, 20000, "corexy", 1),
    "Qidi X-Plus 3": ("Qidi", 280, 280, 270, 600, 20000, "corexy", 1),
    # Flashforge
    "Flashforge Adventurer 5M": ("Flashforge", 220, 220, 220, 600, 20000, "corexy", 1),
    "Flashforge Adventurer 5M Pro": ("Flashforge", 220, 220, 220, 600, 20000, "corexy", 1),
    "Flashforge AD5X": ("Flashforge", 220, 220, 220, 600, 20000, "corexy", 4),
    # Sovol
    "Sovol SV08": ("Sovol", 350, 350, 345, 700, 40000, "corexy", 1),
    "Sovol SV07": ("Sovol", 220, 220, 250, 500, 8000, "cartesian", 1),
    "Sovol SV06 Plus": ("Sovol", 300, 300, 340, 150, 1500, "cartesian", 1),
    "Sovol SV06": ("Sovol", 220, 220, 250, 150, 1500, "cartesian", 1),
    # Snapmaker
    "Snapmaker U1": ("Snapmaker", 270, 270, 270, 500, 20000, "corexy", 4),
    "Snapmaker J1s": ("Snapmaker", 300, 200, 200, 350, 10000, "cartesian", 2),
    "Snapmaker Artisan": ("Snapmaker", 400, 400, 400, 200, 5000, "cartesian", 2),
    # Voron and other Klipper kits (typical builds)
    "Voron 2.4 (350)": ("Voron", 350, 350, 340, 500, 10000, "corexy", 1),
    "Voron 2.4 (300)": ("Voron", 300, 300, 290, 500, 10000, "corexy", 1),
    "Voron Trident (300)": ("Voron", 300, 300, 250, 500, 10000, "corexy", 1),
    "Voron 0.2": ("Voron", 120, 120, 120, 500, 10000, "corexy", 1),
    "RatRig V-Core 4 (400)": ("RatRig", 400, 400, 400, 500, 10000, "corexy", 1),
    # Others
    "Artillery Sidewinder X4 Plus": ("Artillery", 300, 300, 400, 500, 10000, "cartesian", 1),
    "Artillery Sidewinder X4 Pro": ("Artillery", 240, 240, 260, 500, 10000, "cartesian", 1),
    "Ultimaker S5": ("Ultimaker", 330, 240, 300, 150, 3000, "cartesian", 2),
    "Ultimaker S3": ("Ultimaker", 230, 190, 200, 150, 3000, "cartesian", 2),
    "Raise3D Pro3": ("Raise3D", 300, 300, 300, 300, 5000, "cartesian", 2),
    "Two Trees SK1": ("Two Trees", 256, 256, 256, 700, 20000, "corexy", 1),
}


def fields(name: str) -> dict:
    v = PRINTERS.get(name)
    if not v:
        return {}
    _vendor, x, y, z, speed, accel, kin, slots = v
    return {"toolheads": slots, "nozzle_diameter": 0.4, "max_velocity": speed, "max_accel": accel, "kinematics": kin,
            "bed_x": x, "bed_y": y, "bed_z": z}


def search(words: list[str]) -> list[dict]:
    return [{"name": n, "vendor": v[0], "user": False, "builtin": True}
            for n, v in PRINTERS.items() if all(w in n.lower() for w in words)]

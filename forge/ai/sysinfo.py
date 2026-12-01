"""What this computer has, against what the AI helper needs.

The AI runs a ~6 GB model (qwen2.5vl:7b) on your own computer with Ollama. It works without a
graphics card, just slower. These checks are best effort: anything that can't be read shows
as unknown rather than failing.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from .runtime import _NO_WINDOW, detect_gpu

# (what, minimum, recommended)
SPECS = [
    ("os", "Windows 10/11 64-bit, Linux 64-bit, or macOS 12+", "Same"),
    ("ram", 8, 16),            # GB of memory
    ("disk", 10, 20),          # GB free where Orbit keeps its data
    ("cpu", 4, 8),             # cores (64-bit, with AVX2: any PC from 2015 on)
    ("vram", 0, 8),            # GB on the graphics card: none needed, 8 GB makes it fast
]


def _run(cmd: list[str], timeout: float = 10) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def ram_gb() -> float | None:
    try:
        if os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return round(st.ullTotalPhys / 2**30, 1)
        if sys.platform == "darwin":
            out = _run(["sysctl", "-n", "hw.memsize"])
            return round(int(out.strip()) / 2**30, 1) if out.strip().isdigit() else None
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (OSError, ValueError, AttributeError):
        return None


def vram_gb(gpu: str) -> float | None:
    """NVIDIA cards report their memory; others show as unknown."""
    if gpu != "nvidia" or not shutil.which("nvidia-smi"):
        return None
    out = _run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"])
    vals = [float(x) for x in out.split() if x.replace(".", "", 1).isdigit()]
    return round(max(vals) / 1024, 1) if vals else None


def gpu_name() -> str | None:
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]).strip()
        if out:
            return out.splitlines()[0]
    if os.name == "nt":
        out = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"], timeout=15)
        names = [l.strip() for l in out.splitlines() if l.strip() and "basic display" not in l.lower()]
        return ", ".join(names) or None
    return None


def system_info(data_dir: Path) -> dict:
    gpu = detect_gpu()
    try:
        free = round(shutil.disk_usage(data_dir if data_dir.exists() else data_dir.parent).free / 1e9, 1)
    except OSError:
        free = None
    machine = platform.machine().lower()
    return {"os": f"{platform.system()} {platform.release()}", "arch": machine,
            "x64": machine in ("amd64", "x86_64", "arm64", "aarch64"),
            "ram_gb": ram_gb(), "disk_free_gb": free, "cpus": os.cpu_count(),
            "gpu": gpu, "gpu_name": gpu_name(), "vram_gb": vram_gb(gpu)}


def verdict(info: dict) -> dict:
    """Each requirement: ok (meets recommended), fine (meets minimum), low (below minimum), unknown."""
    def grade(have, low, rec):
        if have is None:
            return "unknown"
        slack = 0.93  # a "16 GB" PC reports about 15.7 GB
        return "ok" if have >= rec * slack else "fine" if have >= low * slack else "low"
    vram = info.get("vram_gb")
    rows = {
        "os": "ok" if info.get("x64") else "low",
        "ram": grade(info.get("ram_gb"), 8, 16),
        "disk": grade(info.get("disk_free_gb"), 10, 20),
        "cpu": grade(info.get("cpus"), 4, 8),
        "vram": ("ok" if vram and vram >= 8 else "fine") if info.get("gpu") in ("nvidia", "amd") else "fine",
    }
    worst = "low" if "low" in rows.values() else "ok" if all(v == "ok" for v in rows.values()) else "fine"
    speed = ("fast: a few seconds an answer" if info.get("gpu") in ("nvidia", "amd") and (vram or 8) >= 6
             else "slower: 30-90 seconds an answer without a graphics card" if info.get("gpu") == "cpu"
             else "a few seconds to a minute an answer")
    return {"rows": rows, "overall": worst, "speed": speed,
            "suggest_light_model": rows["ram"] == "low" or (info.get("ram_gb") or 99) < 12}

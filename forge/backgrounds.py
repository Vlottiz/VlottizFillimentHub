"""Hubble galaxy backgrounds from NASA's public Image and Video Library.

https://images.nasa.gov has an open search API (no key). Orbit asks it for recent Hubble
galaxy images about once a day, keeps the list, and saves each image the first time it's
shown, so backgrounds keep working offline. NASA's images are free to use; Hubble images
are credited "NASA, ESA" plus the team, which the app shows in a small tag.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

SEARCH = "https://images-api.nasa.gov/search"
ASSETS = "https://images-assets.nasa.gov/image"
REFRESH_SECONDS = 24 * 3600
ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,120}$")
WANT = ("galaxy", "galaxies", "nebula", "cluster", "spiral", "deep field")
SKIP = ("team", "astronaut", "launch", "engineer", "spacewalk", "servicing", "mirror", "clean room", "telescope in", "illustration",
        "artist", "animation", "chart", "infographic", "logo", "portrait")


def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Orbit filament app (images.nasa.gov backgrounds)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_search(payload: dict) -> list[dict]:
    """NASA search results -> backgrounds: Hubble pictures of galaxies and nebulae, newest first."""
    out = []
    for it in (payload.get("collection") or {}).get("items") or []:
        d = (it.get("data") or [{}])[0]
        nid = str(d.get("nasa_id") or "")
        if not ID_RE.match(nid) or d.get("media_type") != "image":
            continue
        title = str(d.get("title") or "").strip()
        text = " ".join([title, str(d.get("description") or ""), " ".join(d.get("keywords") or [])]).lower()
        if "hubble" not in text or not any(w in text for w in WANT) or any(w in title.lower() for w in SKIP):
            continue
        thumb = next((l.get("href") for l in it.get("links") or [] if l.get("render") == "image" or l.get("rel") == "preview"), None)
        credit = str(d.get("secondary_creator") or d.get("photographer") or "NASA, ESA").strip()
        out.append({"id": nid, "title": title[:140] or "Hubble image", "date": str(d.get("date_created") or "")[:10],
                    "credit": credit[:160], "thumb": thumb, "page": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}"})
    seen, unique = set(), []
    for x in sorted(out, key=lambda x: x["date"], reverse=True):
        if x["id"] not in seen:
            seen.add(x["id"])
            unique.append(x)
    return unique


def fetch_latest(get=_get, years: int = 4) -> list[dict]:
    """The newest Hubble galaxy images (two searches, merged)."""
    items: list[dict] = []
    for q in ("hubble galaxy", "hubble nebula"):
        qs = urllib.parse.urlencode({"q": q, "media_type": "image", "year_start": date.today().year - years, "page_size": 60})
        items += parse_search(json.loads(get(f"{SEARCH}?{qs}").decode("utf-8")))
    seen, out = set(), []
    for x in sorted(items, key=lambda x: x["date"], reverse=True):
        if x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out[:48]


class Library:
    """The list of backgrounds and the saved images, in <data>/backgrounds."""

    def __init__(self, folder: Path, get=_get):
        self.dir = Path(folder)
        self.get = get

    @property
    def index_file(self) -> Path:
        return self.dir / "index.json"

    def index(self) -> dict:
        try:
            return json.loads(self.index_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"items": [], "fetched_at": 0, "error": None}

    def refresh(self, force: bool = False) -> dict:
        idx = self.index()
        if not force and time.time() - (idx.get("fetched_at") or 0) < REFRESH_SECONDS and idx.get("items"):
            return idx
        try:
            items = fetch_latest(self.get)
            if items:
                idx = {"items": items, "fetched_at": time.time(), "error": None}
            else:
                idx = {**idx, "fetched_at": time.time(), "error": "NASA returned no Hubble galaxy images"}
        except Exception as e:  # noqa: BLE001 - offline, NASA down: keep what we have
            idx = {**idx, "fetched_at": time.time(), "error": "Couldn't reach NASA right now (no internet?); it tries again later"}
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(json.dumps(idx, indent=1), encoding="utf-8")
        return idx

    def saved(self, nid: str) -> Path:
        return self.dir / f"{nid}.jpg"

    def image(self, nid: str) -> Path | None:
        """The image file, downloading it the first time (large size, falling back to medium)."""
        if not ID_RE.match(nid) or nid not in {x["id"] for x in self.index().get("items") or []}:
            return None
        path = self.saved(nid)
        if path.is_file():
            return path
        q = urllib.parse.quote(nid)
        for size in ("large", "medium", "orig"):
            try:
                data = self.get(f"{ASSETS}/{q}/{q}~{size}.jpg", timeout=60)
            except Exception:  # noqa: BLE001
                continue
            if data[:3] == b"\xff\xd8\xff":  # a real JPEG, not an error page
                self.dir.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(path)
                return path
        return None

    def pick_for_today(self, items: list[dict], today: date | None = None) -> dict | None:
        """A different one each day, cycling through the newest images."""
        if not items:
            return None
        day = (today or date.today()).toordinal()
        return items[day % min(len(items), 30)]

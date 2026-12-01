"""Deep-space backgrounds (Hubble and Webb) from NASA's public Image and Video Library.

https://images.nasa.gov has an open search API (no key). Orbit runs a handful of searches
(galaxies, nebulae, star clusters, supernovae, deep fields, from Hubble and from Webb) about
once a day, keeps the list, and saves each image the first time it's shown, so backgrounds
keep working offline. NASA's images are free to use; the credit is shown in a small tag.

NASA's library also holds photos of telescopes being built, shipped and talked about (their
captions mention Hubble and galaxies too), so a picture is kept only if its title names a
space object and nothing about hardware, people or events.
"""
from __future__ import annotations

import json
import random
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
INDEX_VERSION = 3  # bump when the filter changes: the saved list is fetched again
MAX_ITEMS = 240         # deep space
MAX_LAUNCHES = 120      # rocket launches
KINDS = ("space", "launch")
QUERIES = ("hubble galaxy", "hubble spiral galaxy", "hubble nebula", "hubble star cluster", "hubble supernova",
           "hubble deep field", "hubble interacting galaxies", "webb galaxy", "webb nebula", "webb star forming region",
           "webb deep field")
OBSERVATORIES = ("hubble", "webb", "jwst")
# the title must name something in space...
OBJECT = re.compile(r"galax|nebula|cluster|supernova|remnant|pillars|deep field|quasar|star.?forming|stellar|nursery|"
                    r"spiral|lensing|black hole|starburst|merg|interacting|magellanic|andromeda|whirlpool|sombrero|"
                    r"carina|orion|tarantula|horsehead|crab|\bring\b|bubble|\b(ngc|ic|m|arp|abell|messier|ugc|eso)\s?-?\d+")
# ...and nothing about hardware, people, events or diagrams
NOT_SPACE = ("roman space telescope", "nancy grace roman", "transport", "arrival", "arrive", "scientist", "senior project",
             "team", "launch", "rocket", "falcon", "spacex", "artemis", "sls", "crew", "facility", "assembly", "engineer",
             "technician", "lecture", "briefing", "ceremony", "conference", "award", "dr.", "illustration", "artist",
             "concept", "animation", "infographic", "chart", "logo", "portrait", "spectrum", "graphic", "servicing",
             "astronaut", "spacewalk", "mirror", "clean room", "hardware", "instrument", "unboxing", "poster",
             "anniversary", "celebrat", " visit", "tour", "event", "media day", "compass", "diagram", "comparison", "weather",
             # talks and panels about Hubble ("Beyond the Deep Field: Hubble's Legacy and the Future of ...")
             "beyond the", "legacy", "future of", "panel", "discussion", "speaker", "audience", "lecture", "town hall")


# SpaceX launches (NASA photographs the ones it flies on): the rocket in the title, SpaceX in the caption
LAUNCH_QUERIES = ("spacex launch", "falcon 9 launch", "falcon heavy launch", "spacex dragon launch", "spacex crew launch",
                  "starship launch", "spacex liftoff")
LAUNCH = re.compile(r"launch|liftoff|lift-off|lifts off|rocket|falcon|starship|dragon|booster|static fire|rollout|roll out|"
                    r"on the pad|pad 39a|slc-40|vertical")
LAUNCH_MAKERS = ("spacex", "falcon", "dragon", "starship")
NOT_LAUNCH = ("briefing", "conference", "press", "portrait", "interview", "suit up", "suit-up", "walkout", "walk out",
              "meeting", "training", "media", "news", "dr.", "team", "celebrat", "award", "signing", "ceremony", "visit",
              "tour", "illustration", "artist", "animation", "logo", "chart", "graphic", "diagram", "infographic",
              "headshot", "speaks", "remarks", "panel", "webcast", "patch", "insignia")


def is_launch_picture(title: str, text: str = "") -> bool:
    t = title.lower()
    return bool(LAUNCH.search(t)) and not any(w in t for w in NOT_LAUNCH) and \
        any(m in (t + " " + text.lower()) for m in LAUNCH_MAKERS)


def keep(item: dict) -> bool:
    title = str(item.get("title") or "")
    return is_launch_picture(title) if item.get("kind") == "launch" else is_space_picture(title)


def is_space_picture(title: str, text: str = "") -> bool:
    t = title.lower()
    return bool(OBJECT.search(t)) and not any(w in t for w in NOT_SPACE) and \
        (not text or any(o in (t + " " + text.lower()) for o in OBSERVATORIES))


def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Orbit filament app (images.nasa.gov backgrounds)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_search(payload: dict, kind: str = "space") -> list[dict]:
    """NASA search results -> backgrounds: Hubble and Webb pictures of galaxies, nebulae and more, newest first."""
    out = []
    for it in (payload.get("collection") or {}).get("items") or []:
        d = (it.get("data") or [{}])[0]
        nid = str(d.get("nasa_id") or "")
        if not ID_RE.match(nid) or d.get("media_type") != "image":
            continue
        title = str(d.get("title") or "").strip()
        text = " ".join([str(d.get("description") or ""), " ".join(d.get("keywords") or [])])
        if not (is_launch_picture(title, text or title) if kind == "launch" else is_space_picture(title, text or title)):
            continue
        thumb = next((l.get("href") for l in it.get("links") or [] if l.get("render") == "image" or l.get("rel") == "preview"), None)
        credit = str(d.get("secondary_creator") or d.get("photographer") or "NASA, ESA").strip()
        out.append({"id": nid, "kind": kind, "title": title[:140] or "NASA image", "date": str(d.get("date_created") or "")[:10],
                    "credit": credit[:160], "thumb": thumb, "page": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}"})
    seen, unique = set(), []
    for x in sorted(out, key=lambda x: x["date"], reverse=True):
        if x["id"] not in seen:
            seen.add(x["id"])
            unique.append(x)
    return unique


def fetch_latest(get=_get) -> list[dict]:
    """Hubble and Webb pictures, and SpaceX launches, from every search above (newest first)."""
    found: dict[str, list[dict]] = {"space": [], "launch": []}
    failures = 0
    searches = [(q, "space") for q in QUERIES] + [(q, "launch") for q in LAUNCH_QUERIES]
    for q, kind in searches:
        qs = urllib.parse.urlencode({"q": q, "media_type": "image", "page_size": 100})
        try:
            found[kind] += parse_search(json.loads(get(f"{SEARCH}?{qs}").decode("utf-8")), kind)
        except (OSError, ValueError):
            failures += 1
    if failures == len(searches):
        raise OSError("NASA's image search didn't answer")
    seen, out = set(), []
    for kind, cap in (("space", MAX_ITEMS), ("launch", MAX_LAUNCHES)):
        n = 0
        for x in sorted(found[kind], key=lambda x: x["date"], reverse=True):
            if x["id"] not in seen and n < cap:
                seen.add(x["id"])
                out.append(x)
                n += 1
    return sorted(out, key=lambda x: x["date"], reverse=True)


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
            idx = json.loads(self.index_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"items": [], "fetched_at": 0, "error": None}
        # a list saved by an older Orbit may hold telescope and event photos: drop them straight away
        idx["items"] = [x for x in idx.get("items") or [] if keep(x)]
        return idx

    def refresh(self, force: bool = False) -> dict:
        idx = self.index()
        fresh = time.time() - (idx.get("fetched_at") or 0) < REFRESH_SECONDS
        if not force and fresh and idx.get("items") and idx.get("version") == INDEX_VERSION:
            return idx
        try:
            items = fetch_latest(self.get)
            if items:
                idx = {"items": items, "fetched_at": time.time(), "error": None, "version": INDEX_VERSION}
            else:
                idx = {**idx, "fetched_at": time.time(), "error": "NASA returned no pictures"}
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
        """A different one each day, picked at random from the whole list (the same one all day)."""
        if not items:
            return None
        day = (today or date.today()).toordinal()
        return random.Random(day).choice(items)

    @staticmethod
    def pick_random(items: list[dict], not_id: str | None = None) -> dict | None:
        """Any one at random (a different one from not_id when there's a choice)."""
        pool = [x for x in items if x["id"] != not_id] or items
        return random.choice(pool) if pool else None

"""Share filament profiles with friends, app to app.

Each friendship is made from a **friend link** that one of you sends the other. The link
carries a random mailbox name and a secret key, both made for that friendship only.
Your apps then talk through a relay (ntfy.sh by default, or your own): everything is
encrypted with the friendship's key before it leaves your computer, so the relay only
ever sees scrambled bytes and a random mailbox name.

- Both apps online: a shared profile arrives within about half a minute.
- Friend offline: the relay keeps messages for a while (ntfy.sh: 12 hours), and your app
  sends again every few hours until your friend's app confirms it got it, for up to a week.
- Nothing is imported until your friend accepts it.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
import zlib

DEFAULT_RELAY = "https://ntfy.sh"
LINK_VERSION = 1
RESEND_SECONDS = 4 * 3600
GIVE_UP_SECONDS = 7 * 86400
MAX_MESSAGE = 3900  # ntfy turns bigger bodies into attachments


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ----------------------------------------------------------- friend links
def new_friendship() -> dict:
    return {"topic": "ff-" + secrets.token_urlsafe(18), "key": _b64e(os.urandom(32))}


def make_link(base_url: str, my_name: str, my_id: str, topic: str, key: str, relay: str) -> str:
    payload = {"v": LINK_VERSION, "n": my_name[:40], "i": my_id, "t": topic, "k": key}
    if relay.rstrip("/") != DEFAULT_RELAY:
        payload["r"] = relay.rstrip("/")
    blob = _b64e(zlib.compress(json.dumps(payload, separators=(",", ":")).encode()))
    base = base_url if base_url.endswith(("/", ".html")) else base_url + "/"
    return f"{base}#friend*{blob}"


def read_link(link: str) -> dict:
    frag = (link or "").strip()
    frag = frag.split("#", 1)[1] if "#" in frag else frag
    if frag.startswith("friend="):
        frag = urllib.parse.unquote(frag[len("friend="):]).split("#", 1)[-1]
    if not frag.startswith("friend*"):
        raise ValueError("That isn't a Filament Forge friend link")
    try:
        data = json.loads(zlib.decompress(_b64d(frag[len("friend*"):])))
    except Exception:  # noqa: BLE001
        raise ValueError("That friend link is damaged; ask for it again")
    if data.get("v") != LINK_VERSION or not all(data.get(k) for k in ("n", "i", "t", "k")):
        raise ValueError("That friend link is from a newer version or incomplete")
    if len(_b64d(data["k"])) != 32:
        raise ValueError("That friend link is damaged; ask for it again")
    return {"name": data["n"], "id": data["i"], "topic": data["t"], "key": data["k"],
            "relay": data.get("r") or DEFAULT_RELAY}


# ------------------------------------------------------------- encryption
def seal(key: str, message: dict) -> str:
    """Compress and encrypt a message (AES-GCM) for one friendship."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    data = zlib.compress(json.dumps(message, separators=(",", ":")).encode(), 9)
    return "ff1." + _b64e(nonce + AESGCM(_b64d(key)).encrypt(nonce, data, None))


def open_sealed(key: str, text: str) -> dict | None:
    """Decrypt a message; None if it isn't ours or was tampered with."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(text, str) or not text.startswith("ff1."):
        return None
    try:
        raw = _b64d(text[4:])
        data = AESGCM(_b64d(key)).decrypt(raw[:12], raw[12:], None)
        return json.loads(zlib.decompress(data))
    except (InvalidTag, ValueError, zlib.error):
        return None


# ------------------------------------------------------------------ relay
class Relay:
    """A tiny ntfy client: publish a text message to a topic, and poll for new ones."""

    def __init__(self, base: str = DEFAULT_RELAY, opener=None):
        self.base = base.rstrip("/")
        self.opener = opener or (lambda req: urllib.request.urlopen(req, timeout=15))

    def publish(self, topic: str, text: str) -> None:
        if len(text) > MAX_MESSAGE:
            raise ValueError("That profile is too big to send")
        req = urllib.request.Request(f"{self.base}/{urllib.parse.quote(topic)}", data=text.encode(), method="POST",
                                     headers={"Content-Type": "text/plain", "Cache": "yes", "Firebase": "no"})
        with self.opener(req) as r:
            r.read()

    def poll(self, topic: str, since: str | None) -> list[dict]:
        """Messages after `since` (a message id), or everything the relay still has."""
        q = urllib.parse.urlencode({"poll": "1", "since": since or "all"})
        req = urllib.request.Request(f"{self.base}/{urllib.parse.quote(topic)}/json?{q}")
        with self.opener(req) as r:
            body = r.read().decode("utf-8", "replace")
        out = []
        for line in body.splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("event") == "message":
                out.append({"id": m.get("id"), "time": m.get("time"), "text": m.get("message", "")})
        return out


def message(kind: str, sender: str, **body) -> dict:
    return {"type": kind, "from": sender, "id": secrets.token_hex(8), "at": time.time(), **body}

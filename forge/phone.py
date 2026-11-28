"""Let your phone talk to Filament Forge over your home Wi-Fi.

The app normally only listens on 127.0.0.1 (this computer). With phone access on, a
second listener opens on your network (port 8766) that serves just the phone page and
its few API calls, and only with the pairing token. Everything else stays local-only.

Pairing: the app shows a QR code. Scanning it opens the swatch scan page with
`#pair*<pc address>*<token>`, which remembers your PC in the phone's browser. From
then on a scanned swatch has a **Send to my PC** button.
"""

from __future__ import annotations

import secrets
import socket
import threading

PORT = 8766
PHONE_PATHS = ("/phone", "/api/phone/")


def lan_ip() -> str | None:
    """This computer's address on the local network (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except OSError:
        ip = None
    finally:
        s.close()
    return ip if ip and not ip.startswith("127.") else None


def new_token() -> str:
    return secrets.token_urlsafe(12)


def is_local(host: str | None) -> bool:
    return host in ("127.0.0.1", "::1", "localhost", "testclient")


def allowed(path: str, host: str | None, token_given: str | None, token: str | None) -> bool:
    """Requests from this computer can use everything; from the network only the phone
    page and its API, and only with the pairing token."""
    if is_local(host):
        return True
    if not token or not secrets.compare_digest(token_given or "", token):
        return False
    return path == "/phone" or path.startswith(PHONE_PATHS) or path.startswith("/phone.")


class PhoneServer:
    """A second uvicorn server on the network, for the same app, started and stopped on demand."""

    def __init__(self, app, port: int = PORT):
        self.app, self.port = app, port
        self.server = None
        self.thread = None
        self.error = None

    @property
    def running(self) -> bool:
        return bool(self.server and self.thread and self.thread.is_alive() and self.server.started)

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        import uvicorn
        cfg = uvicorn.Config(self.app, host="0.0.0.0", port=self.port, lifespan="off", log_level="warning")
        self.server = uvicorn.Server(cfg)
        self.error = None

        def run():
            try:
                self.server.run()
            except (OSError, SystemExit) as e:  # port in use, firewall, ...
                self.error = str(e) or "couldn't open the port"
        self.thread = threading.Thread(target=run, name="phone-server", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=5)
        self.server = self.thread = None

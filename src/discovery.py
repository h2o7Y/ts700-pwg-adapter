"""Enumerate local ipp-usb endpoints. No port scans, no LAN connections."""

import http.client
import json
import re
import shutil
import socket
import subprocess
import uuid
from pathlib import Path

SOCKETS = ("/run/ipp-usb/ctrl.sock", "/var/ipp-usb/ctrl")
STATE_DIR = Path("/var/ipp-usb/dev")
SYSTEM_PATH = "/usr/bin:/usr/sbin:/bin:/sbin"


def canonical(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value, re.I
    ):
        raise ValueError("UUID de impresora ausente o incorrecto.")
    parsed = uuid.UUID(value[9:])
    if not parsed.int:
        raise ValueError("La impresora ha comunicado un UUID nulo.")
    return parsed.urn


def valid_port(value):
    return type(value) is int and 60000 <= value <= 65535


class LocalControl(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=1.5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def api_ports():
    for path in SOCKETS:
        if not Path(path).is_socket():
            continue
        conn = LocalControl(path)
        try:
            conn.request("POST", "/get/devices", b"{}", {"Content-Type": "application/json"})
            res = conn.getresponse()
            if res.status != 200:
                continue
            doc = json.loads(res.read(262144))
            devices = doc.get("data") if isinstance(doc, dict) else None
            if not isinstance(devices, list):
                continue
            for dev in devices:
                if (
                    isinstance(dev, dict)
                    and dev.get("status", "OK") == "OK"
                    and valid_port(dev.get("port"))
                ):
                    yield dev["port"]
            return
        except (OSError, ValueError, http.client.HTTPException):
            continue
        finally:
            conn.close()


def output(exe, *args):
    path = shutil.which(exe, path=SYSTEM_PATH) or shutil.which(exe)
    if not path:
        return ""
    try:
        r = subprocess.run(
            [path, *args],
            check=False,
            text=True,
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def status_ports():
    for line in output("ipp-usb", "status").splitlines():
        # Current and legacy forms: Num Device Vndr:Prod Port "Model".
        found = re.search(r"^\s*\d+\.\s+.*?\b[\da-f]{4}:[\da-f]{4}\s+(\d{1,5})\s+", line, re.I)
        if found and valid_port(int(found[1])):
            yield int(found[1])


def state_ports():
    try:
        for path in STATE_DIR.glob("*.state"):
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                with path.open("rb") as f:
                    data = f.read(16384)
                found = re.search(rb"(?mi)^\s*http-port\s*=\s*(\d{1,5})\b", data)
                if found and valid_port(int(found[1])):
                    yield int(found[1])
            except OSError:
                continue
    except OSError:
        return


def avahi_ports():
    for line in output("avahi-browse", "-p", "-r", "-t", "_ipp._tcp").splitlines():
        parts = line.split(";", 9)
        if (
            len(parts) >= 9
            and parts[0] == "="
            and parts[1] == "lo"
            and parts[7] in ("127.0.0.1", "::1")
            and re.fullmatch(r"\d{1,5}", parts[8])
            and valid_port(int(parts[8]))
        ):
            yield int(parts[8])


def candidates(hint):
    # The cache is a hint, never a substitute for checking printer-uuid.
    seen = set()
    if valid_port(hint):
        seen.add(hint)
        yield hint
    for source in (api_ports, status_ports, avahi_ports, state_ports):
        for port in source():
            if valid_port(port) and port not in seen:
                seen.add(port)
                yield port

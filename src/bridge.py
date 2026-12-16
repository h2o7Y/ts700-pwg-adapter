"""Small IPP transport adapter for one local Canon TS700. MIT license."""

import contextlib
import http.client
import re
import struct
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from discovery import candidates, canonical

PWG = b"image/pwg-raster"
PATH = "/ipp/print"
OP = {2, 4, 5, 6, 8, 9, 10, 11, 59}  # Print, validate, create, send, cancel, query, close
LIMIT = 2 * 1024**3
META = 8 * 1024**2


def field(data):
    return struct.pack(">H", len(data)) + data


def attr(tag, name, value):
    return bytes([tag]) + field(name) + field(value)


def parse(data):
    if len(data) < 9 or data[0] not in (1, 2):
        raise ValueError("IPP header")
    # Bound Python object allocation independently of the size of the document.
    if data[8] != 1:
        raise ValueError("IPP operation attributes")
    pos = 8
    group = None
    last = None
    records = []
    while pos < len(data):
        if len(records) >= 32768:
            raise ValueError("IPP attribute count")
        tag = data[pos]
        pos += 1
        if tag < 16:
            if tag == 0:
                raise ValueError("IPP group")
            group = tag
            records.append((tag, None, None, None, group))
            last = None
            if tag == 3:
                return records, pos
            continue

        def read_field(index):
            if index + 2 > len(data):
                raise ValueError("IPP field length")
            n = int.from_bytes(data[index : index + 2], "big")
            end = index + 2 + n
            if end > len(data):
                raise ValueError("IPP field")
            return data[index + 2 : end], end

        name, pos = read_field(pos)
        value, pos = read_field(pos)
        if name:
            last = name
        records.append((tag, name, value, last, group))
    raise ValueError("IPP attributes too large or incomplete")


def values(records, key):
    return [v for tag, n, v, k, g in records if k == key and g == 4]


def uri(port):
    return f"ipp://127.0.0.1:{port}/ipp/print".encode()


def backend(port):
    return f"ipp://localhost:{port}/ipp/print".encode()


def exchange(port, body, timeout=15, connection=None, info=None):
    conn = connection or http.client.HTTPConnection("localhost", port, timeout=timeout)
    try:
        conn.request(
            "POST",
            PATH,
            body=body,
            headers={"Content-Type": "application/ipp", "Accept-Encoding": "identity"},
        )
        res = conn.getresponse()
        data = res.read(META + 1)
        if (
            res.status != 200
            or res.getheader("Content-Type", "").split(";")[0].strip().lower() != "application/ipp"
            or len(data) > META
            or len(data) < 9
        ):
            raise OSError("Respuesta IPP no válida, HTTP " + str(res.status))
        if info is not None:
            info["port"] = res.getheader("X-TS700-USB-Port")
            info["version"] = res.getheader("X-TS700-Adapter")
        return data
    finally:
        if connection is None:
            conn.close()


def identify(port, adapted=False, connection=None, info=None):
    target = uri(port) if adapted else backend(port)
    req = b"\x02\x00\x00\x0b\0\0\0\x01\x01" + attr(71, b"attributes-charset", b"utf-8")
    req += (
        attr(72, b"attributes-natural-language", b"en") + attr(69, b"printer-uri", target) + b"\x03"
    )
    data = exchange(port, req, timeout=30 if adapted else 12, connection=connection, info=info)
    if data[2:4] != b"\0\0" or data[4:8] != req[4:8]:
        raise ValueError("La Canon rechazó la consulta IPP.")
    fields, _ = parse(data)

    def get(k):
        return values(fields, k.encode())

    model = b" ".join(get("printer-make-and-model"))
    if not re.search(rb"\bCanon\b.*\bTS\s*(?:700|705a?)\b", model, re.I):
        raise ValueError("No se reconoce la Canon TS700.")
    ids = get("printer-uuid")
    if len(ids) != 1:
        raise ValueError("No se pudo confirmar la identidad de la Canon.")
    uid = canonical(ids[0].decode("ascii"))
    formats = get("document-format-supported")
    if PWG not in formats or (adapted and b"image/urf" in formats):
        raise ValueError("No se ha podido confirmar PWG.")
    checks = {
        "pwg-raster-document-resolution-supported": struct.pack(">iiB", 600, 600, 3),
        "pwg-raster-document-sheet-back": b"rotated",
        "sides-supported": b"two-sided-short-edge",
        "pwg-raster-document-type-supported": b"sgray_8",
        "media-supported": b"iso_a4_210x297mm",
    }
    for key, v in checks.items():
        if v not in get(key):
            raise ValueError("La Canon no confirma " + key)
    return uid


class Destination:
    """Resolve on demand and return the very connection on which the UUID was verified."""

    def __init__(self, port, uid, on_change=None):
        self.uid = canonical(uid)
        self.port = port
        self.lock = threading.Lock()
        self.on_change = on_change

    def connect(self):
        started = time.monotonic()
        old = self.port
        for port in candidates(old):
            if time.monotonic() - started > 22:
                break
            conn = http.client.HTTPConnection("localhost", port, timeout=7 if port == old else 4)
            try:
                if identify(port, connection=conn) != self.uid:
                    conn.close()
                    continue
                # Never reconnect blindly to a port which may now identify another device.
                if conn.sock is None:
                    raise OSError("La conexión local se cerró durante la identificación.")
                conn.auto_open = 0
                conn.sock.settimeout(180)
                with self.lock:
                    if port != self.port:
                        self.port = port
                        if self.on_change:
                            # The on-disk port is only a hint.
                            with contextlib.suppress(OSError):
                                self.on_change(port)
                return port, conn
            except (OSError, ValueError, http.client.HTTPException, struct.error):
                conn.close()
        raise OSError(
            "No se encontró la Canon con el UUID guardado. Comprueba el USB y que esté encendida. No se usará otra impresora."
        )

    def locate(self):
        port, conn = self.connect()
        conn.close()
        return port


def rewrite(data, port, reply):
    records, end = parse(data)
    if reply:
        supported = values(records, b"document-format-supported")
        if supported and PWG not in supported:
            raise ValueError("PWG unavailable")
    output = bytearray(data[:8])
    quality_set = any(key == b"print-quality" and group == 2 for _, _, _, key, group in records)
    for tag, name, value, key, group in records:
        if tag < 16:
            output.append(tag)
            continue
        if (
            not reply
            and group == 2
            and name == b"cupsPrintQuality"
            and value.lower() in (b"draft", b"normal", b"high")
        ):
            if not quality_set:
                choice = {b"draft": 3, b"normal": 4, b"high": 5}[value.lower()]
                output.extend(attr(35, b"print-quality", struct.pack(">I", choice)))
                quality_set = True
            continue
        if reply and group == 4:
            if key == b"urf-supported":
                continue
            if (
                key
                in (
                    b"document-format-supported",
                    b"document-format-preferred",
                    b"document-format-default",
                )
                and tag == 73
            ):
                if not name:
                    continue
                value = PWG
            if key == b"printer-uri-supported" and tag == 69:
                if not name:
                    continue
                value = uri(port)
            if key in (b"uri-security-supported", b"uri-authentication-supported") and tag == 68:
                if not name:
                    continue
                value = b"none"
        if tag == 69 and key in (b"printer-uri", b"job-printer-uri", b"job-uri"):
            base = uri(port) if reply else backend(port)
            if key == b"job-uri":
                path = urlsplit(value).path
                if not path.startswith(b"/"):
                    raise ValueError("job URI")
                value = base.split(b"/ipp/print")[0] + path
            else:
                value = base
        output.extend(attr(tag, name, value))
    return bytes(output), end


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(120)

    def chunks(self):
        if len(self.headers.get_all("Transfer-Encoding", [])) > 1:
            raise ValueError("duplicate transfer encoding")
        te = self.headers.get("Transfer-Encoding", "").lower()
        if te == "chunked" and "Content-Length" not in self.headers:
            total = 0
            while True:
                hdr = self.rfile.readline(128)
                if not hdr.endswith(b"\r\n"):
                    raise ValueError("chunk header")
                size = hdr[:-2].split(b";", 1)[0]
                if not re.fullmatch(rb"[0-9a-fA-F]{1,16}", size):
                    raise ValueError("chunk size")
                length = int(size, 16)
                if length == 0:
                    if self.rfile.readline(4096) != b"\r\n":
                        raise ValueError("trailer")
                    return
                total += length
                if length < 0 or total > LIMIT:
                    raise ValueError("chunk size")
                yield from self.exact(length)
                if self.rfile.read(2) != b"\r\n":
                    raise ValueError("chunk separator")
        elif not te and len(self.headers.get_all("Content-Length", [])) == 1:
            if not re.fullmatch(r"[0-9]{1,16}", self.headers["Content-Length"]):
                raise ValueError("invalid length")
            length = int(self.headers["Content-Length"])
            if not 0 < length <= LIMIT:
                raise ValueError("length")
            yield from self.exact(length)
        else:
            raise ValueError("transfer encoding")

    def exact(self, n):
        while n:
            block = self.rfile.read(min(n, 131072))
            if not block:
                raise ValueError("short body")
            n -= len(block)
            yield block

    def do_POST(self):
        server = self.server
        if (
            self.path != PATH
            or len(self.headers.get_all("Host", [])) != 1
            or len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/ipp"
            or self.headers.get("Host", "").lower()
            not in (f"127.0.0.1:{server.server_port}", f"localhost:{server.server_port}")
            or "Origin" in self.headers
            or "Content-Encoding" in self.headers
        ):
            self.send_error(403)
            return
        try:
            with tempfile.SpooledTemporaryFile(max_size=1048576) as src:
                for part in self.chunks():
                    src.write(part)
                src.seek(0)
                data = src.read(META)
                op = int.from_bytes(data[2:4], "big")
                if op not in OP or (server.read_only and op != 11):
                    self.send_error(403)
                    return
                records, end = parse(data)
                size = src.seek(0, 2) - end
                # Only Print-Job and Send-Document may carry document bytes.
                if op not in (2, 6) and size:
                    self.send_error(400)
                    return
                if op in (2, 6) and not data.startswith(b"RaS2PwgRaster", end):
                    self.send_error(415)
                    return
                if op in (2, 6) and any(
                    key == b"document-format" and val not in (PWG, b"application/octet-stream")
                    for _, _, val, key, group in records
                    if group == 1
                ):
                    self.send_error(415)
                    return
                del records
                # Resolve after spooling; a device may move during a large upload.
                port, conn = server.device.connect()
                try:
                    request, end = rewrite(data, port, False)
                    src.seek(end)
                    conn.putrequest("POST", PATH, skip_accept_encoding=True)
                    conn.putheader("Content-Type", "application/ipp")
                    conn.putheader("Content-Length", str(len(request) + size))
                    conn.endheaders()
                    conn.send(request)
                    if size:
                        conn.send(src)
                    res = conn.getresponse()
                    raw = res.read(META + 1)
                    if res.status != 200 or len(raw) > META or raw[4:8] != data[4:8]:
                        raise ValueError("Upstream IPP response")
                    reply, stop = rewrite(raw, server.server_port, True)
                    if stop != len(raw):
                        raise ValueError("Unexpected trailing data")
                finally:
                    conn.close()
            self.send_response(200)
            self.send_header("Content-Type", "application/ipp")
            self.send_header("X-TS700-USB-Port", str(port))
            self.send_header("X-TS700-Adapter", "2")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
        except (ValueError, OSError, http.client.HTTPException, struct.error):
            self.close_connection = True
            self.send_error(502)


class Bridge(ThreadingHTTPServer):
    def __init__(self, local, target, uid, read_only=True, on_change=None):
        self.device = Destination(target, uid, on_change)
        self.read_only = read_only
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(("127.0.0.1", local), Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        pass

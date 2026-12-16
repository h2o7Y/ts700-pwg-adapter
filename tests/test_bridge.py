"""Public regression suite. The only server used is an ephemeral loopback adapter."""

import http.client
import struct
import threading
import unittest
from unittest.mock import Mock

from bridge import PWG, Bridge, attr, backend, parse, rewrite, uri, values

UUID = "urn:uuid:11111111-2222-3333-4444-555555aaaaaa"
START = struct.pack(">HHI", 0x0200, 0, 123) + b"\x01"
END = b"\x03"


def request(op, document=b"", fmt=None):
    raw = struct.pack(">HHI", 0x0200, op, 123) + b"\x01"
    raw += attr(71, b"attributes-charset", b"utf-8")
    raw += attr(69, b"printer-uri", uri(18685))
    if fmt:
        raw += attr(73, b"document-format", fmt)
    return raw + END + document


class Attributes(unittest.TestCase):
    def test_only_pwg_advertised(self):
        raw = START + b"\x04" + attr(73, b"document-format-supported", b"image/urf")
        raw += attr(73, b"", PWG) + attr(68, b"urf-supported", b"DM3")
        raw += attr(73, b"document-format-default", b"image/jpeg")
        raw += attr(69, b"printer-uri-supported", backend(60002)) + END
        reply, end = rewrite(raw, 18685, True)
        self.assertEqual(end, len(raw))
        fields, _ = parse(reply)
        self.assertEqual(values(fields, b"document-format-supported"), [PWG])
        self.assertEqual(values(fields, b"document-format-default"), [PWG])
        self.assertEqual(values(fields, b"printer-uri-supported"), [uri(18685)])
        self.assertNotIn(b"urf", reply)

    def test_missing_pwg(self):
        raw = START + b"\x04" + attr(73, b"document-format-supported", b"image/urf") + END
        with self.assertRaises(ValueError):
            rewrite(raw, 18685, True)

    def test_quality_and_binding(self):
        for label, number in ((b"Draft", 3), (b"Normal", 4), (b"High", 5)):
            for edge in (b"one-sided", b"two-sided-short-edge", b"two-sided-long-edge"):
                with self.subTest(label=label, edge=edge):
                    raw = request(2)[:-1] + b"\x02" + attr(68, b"sides", edge)
                    raw += attr(68, b"cupsPrintQuality", label) + END
                    out, _ = rewrite(raw, 60002, False)
                    self.assertIn(attr(35, b"print-quality", struct.pack(">I", number)), out)
                    self.assertIn(attr(68, b"sides", edge), out)
                    self.assertIn(backend(60002), out)
                    self.assertNotIn(b"cupsPrintQuality", out)

    def test_explicit_ipp_quality_wins(self):
        raw = request(5)[:-1] + b"\x02" + attr(68, b"cupsPrintQuality", b"Draft")
        explicit = attr(35, b"print-quality", struct.pack(">I", 5))
        out, _ = rewrite(raw + explicit + END, 60001, False)
        self.assertIn(explicit, out)
        self.assertEqual(out.count(b"print-quality"), 1)
        self.assertNotIn(b"cupsPrintQuality", out)

    def test_invalid_or_incomplete_attributes(self):
        for raw in (b"", START, START[:-1] + END, START + b"\x41\x00", START + b"\x00" + END):
            with self.assertRaises(ValueError):
                parse(raw)


class Transport(unittest.TestCase):
    def setUp(self):
        self.server = Bridge(0, 60001, UUID, read_only=False)
        self.addCleanup(self.server.server_close)
        self.server.device.connect = Mock(side_effect=AssertionError("unexpected upstream call"))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def post(self, data, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        self.addCleanup(conn.close)
        conn.request(
            "POST", "/ipp/print", body=data, headers={"Content-Type": "application/ipp", **headers}
        )
        res = conn.getresponse()
        res.read()
        return res.status

    def test_read_only(self):
        self.server.read_only = True
        self.assertEqual(self.post(request(5)), 403)
        self.server.device.connect.assert_not_called()

    def test_block_unsupported_input(self):
        self.assertEqual(self.post(request(2, b"PDF", b"application/pdf")), 415)
        self.assertEqual(self.post(request(6, b"RaS2PwgRaster", b"image/urf")), 415)
        self.assertEqual(self.post(request(11, b"trailing")), 400)
        self.assertEqual(self.post(request(11), Origin="https://example.org"), 403)
        self.assertEqual(self.post(request(11), Host="example.org"), 403)
        self.assertEqual(self.post(request(16)), 403)
        self.server.device.connect.assert_not_called()

    def test_chunked_document_uses_verified_connection_once(self):
        payload = b"RaS2PwgRaster" + bytes(range(256)) * 5000
        data = request(6, payload, PWG)
        upstream = Mock()
        res = upstream.getresponse.return_value
        res.status = 200
        res.read.return_value = START + END
        body = bytearray()

        def capture(data):
            body.extend(data if isinstance(data, bytes) else data.read())

        upstream.send.side_effect = capture
        self.server.device.connect = Mock(return_value=(60005, upstream))
        self.assertEqual(self.post(iter((data[:9], data[9:]))), 200)
        self.server.device.connect.assert_called_once_with()
        _, end = parse(body)
        self.assertEqual(body[end:], payload)
        self.assertIn(backend(60005), body[:end])
        upstream.close.assert_called_once_with()

    def test_absent_device(self):
        self.server.device.connect = Mock(side_effect=OSError("printer disconnected"))
        self.assertEqual(self.post(request(11)), 502)
        self.server.device.connect.assert_called_once_with()

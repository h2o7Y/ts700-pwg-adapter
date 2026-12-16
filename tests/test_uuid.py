"""Offline regression tests. No real device, queue, systemd or network is accessed."""

import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import discovery
from bridge import Destination

UID = "urn:uuid:11111111-2222-3333-4444-555555aaaaaa"
OTHER = "urn:uuid:aaaaaaaa-2222-3333-4444-555555bbbbbb"


class ResolverTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.sources = []
        for method in ("api_ports", "status_ports", "avahi_ports", "state_ports"):
            self.sources.append(
                stack.enter_context(patch.object(discovery, method, return_value=[]))
            )
        self.connector = stack.enter_context(patch("bridge.http.client.HTTPConnection"))
        self.ids = stack.enter_context(patch("bridge.identify"))

    def test_move_same_model(self):
        self.sources[0].return_value = [60001, 60002]
        self.ids.side_effect = lambda p, **kw: UID if p == 60002 else OTHER
        remember = Mock()
        device = Destination(60001, UID.upper(), remember)
        port, conn = device.connect()
        self.assertEqual(port, 60002)
        self.assertIs(conn, self.ids.call_args.kwargs["connection"])
        self.assertEqual(conn.auto_open, 0)
        remember.assert_called_once_with(60002)
        self.assertEqual(device.locate(), 60002)
        self.assertEqual(self.ids.call_count, 3)

    def test_missing_and_reconnect(self):
        self.sources[1].return_value = [60002]
        self.ids.side_effect = [ConnectionRefusedError(), OTHER, OTHER, UID]
        device = Destination(60001, UID)
        with self.assertRaises(OSError):
            device.locate()
        self.assertEqual(device.port, 60001)
        self.assertEqual(device.locate(), 60002)

    def test_no_unknown_port_including_self(self):
        self.sources[0].return_value = [18685, 631, 60005, 60005, 99999]
        self.sources[1].return_value = [60001, 60005]
        self.assertEqual(list(discovery.candidates(60001)), [60001, 60005])

    def test_unavailable_connection_is_never_reopened(self):
        self.ids.return_value = UID
        self.connector.return_value.sock = None
        with self.assertRaises(OSError):
            Destination(60001, UID).connect()

    def test_cache_failure(self):
        self.ids.return_value = UID
        self.sources[0].return_value = [60002]
        self.ids.side_effect = [OTHER, UID]
        self.assertEqual(Destination(60001, UID, Mock(side_effect=OSError())).locate(), 60002)


class SourceTests(unittest.TestCase):
    def test_control_api(self):
        api = Mock()
        reply = api.getresponse.return_value
        reply.status = 200
        reply.read.return_value = json.dumps(
            {"data": [{"port": 60002, "status": "OK"}, {"port": 60004, "status": "offline"}]}
        ).encode()
        with (
            patch("discovery.LocalControl", return_value=api),
            patch("pathlib.Path.is_socket", return_value=True),
        ):
            self.assertEqual(list(discovery.api_ports()), [60002])

    def test_status(self):
        text = ' Num   Device   Vndr:Prod   Port  Model\n  1. Bus 001 Device 004  04a9:1850  60002  "Canon TS700"\n      status: OK\n'
        with patch("discovery.output", return_value=text):
            self.assertEqual(list(discovery.status_ports()), [60002])

    def test_loopback_only(self):
        text = "=;lo;IPv6;Printer;_ipp._tcp;local;printer.local;::1;60003;\n=;eth0;IPv4;Other;_ipp._tcp;local;other.local;192.168.9.9;60004;"
        with patch("discovery.output", return_value=text):
            self.assertEqual(list(discovery.avahi_ports()), [60003])

    def test_state(self):
        with tempfile.TemporaryDirectory() as td, patch("discovery.STATE_DIR", Path(td)):
            (Path(td) / "test.state").write_text("[device]\nhttp-port   = 60004\n")
            self.assertEqual(list(discovery.state_ports()), [60004])

    def test_invalid_identity(self):
        for value in (
            None,
            "",
            "urn:uuid:" + "-" * 36,
            "urn:uuid:00000000-0000-0000-0000-000000000000",
        ):
            with self.assertRaises(ValueError):
                discovery.canonical(value)


if __name__ == "__main__":
    unittest.main()

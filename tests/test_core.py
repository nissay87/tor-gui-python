"""Offline tests for the logic in tor_gui.py (no network, no Tor, no window).

Run:  python -m unittest discover -s tests -v
(needs tkinter importable, because tor_gui imports it at the top)
"""
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tor_gui as T  # noqa: E402

OBFS4 = "obfs4 192.0.2.1:443 0123456789ABCDEF0123456789ABCDEF01234567 cert=abc iat-mode=0"


def make_bundle(path, extra=b""):
    files = {
        "tor/tor": b"#!/bin/sh\n" + extra,
        "tor/pluggable_transports/lyrebird": b"x",
        "tor/pluggable_transports/conjure-client": b"x",
        "data/geoip": b"g",
        "data/geoip6": b"g6",
    }
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o755
            tf.addfile(ti, io.BytesIO(data))


class Parsing(unittest.TestCase):
    def test_country_codes(self):
        self.assertEqual(T.parse_country_codes("Germany (de)"), ["de"])
        self.assertEqual(T.parse_country_codes("de, nl;DE"), ["de", "nl"])
        self.assertEqual(T.parse_country_codes("Any (automatic)"), [])
        self.assertEqual(T.parse_country_codes(""), [])

    def test_bridge_lines(self):
        text = f'# comment\n\nBridge {OBFS4}\n"{OBFS4}",\n'
        self.assertEqual(T.parse_bridge_lines(text), [OBFS4, OBFS4])

    def test_extract_bridges_nested(self):
        data = {"settings": [{"bridges": {"type": "snowflake", "bridge_strings": ["snowflake 192.0.2.3:80 AAAA"]}},
                             {"bridges": {"bridge_strings": [OBFS4, OBFS4, "bogus 1.2.3.4:1"]}}]}
        out = T.extract_bridges(data)
        self.assertEqual(out["snowflake"], ["snowflake 192.0.2.3:80 AAAA"])
        self.assertEqual(out["obfs4"], [OBFS4])          # deduplicated, unknown type dropped
        self.assertNotIn("bogus", out)


class Torrc(unittest.TestCase):
    def cfg(self, **kw):
        c = T.load_cfg()
        c.update(kw)
        return c

    def test_direct_has_control_port_and_exit(self):
        c = self.cfg(mode="direct", exit_countries="de,nl", exit_strict=True, lean=True)
        txt, err = T.build_torrc(c, 9151)
        self.assertIsNone(err)
        for line in ("ControlPort 127.0.0.1:9151", "CookieAuthentication 1", "ExitNodes {de},{nl}",
                     "StrictNodes 1", "CircuitPadding 0"):
            self.assertIn(line, txt)
        self.assertNotIn("UseBridges", txt)

    def test_bridge_modes(self):
        c = self.cfg(mode="obfs4", lyrebird="/x/lyrebird")
        c["bridges"]["obfs4"] = OBFS4
        txt, err = T.build_torrc(c)
        self.assertIsNone(err)
        self.assertIn("ClientTransportPlugin obfs4 exec /x/lyrebird", txt)
        self.assertIn("UseBridges 1", txt)
        self.assertIn("Bridge " + OBFS4, txt)

    def test_errors_are_readable(self):
        _, err = T.build_torrc(self.cfg(mode="obfs4", lyrebird="/x/lyrebird"))
        self.assertIn("No obfs4 bridge lines", err)
        c = self.cfg(mode="obfs4")
        c["bridges"]["obfs4"] = OBFS4
        _, err = T.build_torrc(c)
        self.assertIn("lyrebird not found", err)

    def test_snowflake_falls_back_to_lyrebird(self):
        c = self.cfg(mode="snowflake", lyrebird="/x/lyrebird", snowflake="")
        c["bridges"]["snowflake"] = "snowflake 192.0.2.3:80 AAAA"
        txt, err = T.build_torrc(c)
        self.assertIsNone(err)
        self.assertIn("ClientTransportPlugin snowflake exec /x/lyrebird", txt)


class Archive(unittest.TestCase):
    def test_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.tar.gz"
            with tarfile.open(bad, "w:gz") as tf:
                ti = tarfile.TarInfo("../evil")
                ti.size = 1
                tf.addfile(ti, io.BytesIO(b"x"))
            with self.assertRaises(ValueError):
                T.safe_extract(bad, Path(d) / "out")
            self.assertFalse((Path(d) / "evil").exists())


class EmbeddedBundle(unittest.TestCase):
    """The 'full' build: Tor Expert Bundle embedded in the executable."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old = (T.APP_DIR, T.bundled_archive)
        T.APP_DIR = self.tmp / "appdir"
        self.arc = self.tmp / "tor-bundle.tar.gz"
        make_bundle(self.arc)
        T.bundled_archive = lambda: self.arc

    def tearDown(self):
        T.APP_DIR, T.bundled_archive = self._old

    def test_unpack_detect_and_idempotent(self):
        cfg = T.load_cfg()
        cfg["tor"] = ""
        self.assertTrue(T.use_bundled_tor(cfg))
        self.assertTrue(Path(cfg["tor"]).is_file())
        T.autodetect(cfg)
        self.assertTrue(cfg["lyrebird"].endswith("lyrebird"))
        self.assertTrue(cfg["conjure"].endswith("conjure-client"))
        self.assertEqual(T.installed_info(cfg), (True, "bundled"))
        self.assertIsNotNone(T.find_geoip(cfg["tor"])[0])
        before = Path(cfg["tor"]).stat().st_mtime_ns
        T.use_bundled_tor(cfg)
        self.assertEqual(Path(cfg["tor"]).stat().st_mtime_ns, before, "must not unpack twice")

    def test_changed_bundle_is_unpacked_again(self):
        cfg = T.load_cfg()
        cfg["tor"] = ""
        T.use_bundled_tor(cfg)
        make_bundle(self.arc, b"#v2")
        T.use_bundled_tor(cfg)
        self.assertIn(b"#v2", Path(cfg["tor"]).read_bytes())

    def test_users_own_tor_wins(self):
        own = self.tmp / "mytor"
        own.write_bytes(b"x")
        cfg = T.load_cfg()
        cfg["tor"] = str(own)
        T.use_bundled_tor(cfg)
        self.assertEqual(cfg["tor"], str(own))

    def test_lite_when_no_bundle(self):
        T.bundled_archive = lambda: None
        self.assertFalse(T.use_bundled_tor(T.load_cfg()))


if __name__ == "__main__":
    unittest.main()

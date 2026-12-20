#!/usr/bin/env python3
"""
Tor GUI client
==============
Runs a background tor process that exposes a SOCKS5 proxy (default
127.0.0.1:9050) which you can point your browsers/apps at.

Modes: Direct Tor, obfs4, Snowflake, WebTunnel, Conjure.

Through its own proxy the app can:
  * fetch fresh bridges from the Tor Project (Moat / Connection Assist),
  * download the missing tools (lyrebird, snowflake, conjure, geoip) from the
    Tor Expert Bundle and install them next to tor,
  * measure ping and download speed through Tor,
  * rank your obfs4/WebTunnel bridges by TCP latency.

Requirements: Python 3.8+ with tkinter and a `tor` binary (the app can fetch
everything else once Tor is connected).
"""
import concurrent.futures
import hashlib
import http.client
import json
import os
import platform
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urljoin, urlparse

APP_DIR = Path.home() / ".tor-gui"
CFG_FILE = APP_DIR / "config.json"
TORRC = APP_DIR / "torrc"
DATA_DIR = APP_DIR / "data"
IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""
APP_VERSION = "1.0.0"
FROZEN = bool(getattr(sys, "frozen", False))      # True inside a PyInstaller build


def app_dir():
    """Folder of the executable (frozen build) or of this script."""
    return Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent


def bundled_archive():
    """The Tor Expert Bundle embedded in a 'full' build (None in a lite build / source run)."""
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    f = base / "tor-bundle.tar.gz"
    return f if f.is_file() else None

MODES = [
    ("direct", "Direct Tor"),
    ("obfs4", "obfs4"),
    ("snowflake", "Snowflake"),
    ("webtunnel", "WebTunnel"),
    ("conjure", "Conjure (refraction)"),
]
BRIDGE_HELP = {
    "direct": "No bridges needed. Use this when Tor is not blocked for you. "
              "Once connected, bridges for the other modes are fetched for you.",
    "obfs4": "obfs4 bridge lines, one per line.",
    "snowflake": "Snowflake bridge lines, one per line.",
    "webtunnel": "WebTunnel bridge lines, one per line.",
    "conjure": "Conjure bridge lines, one per line (rarely available).",
}
KNOWN_TRANSPORTS = {m for m, _ in MODES if m != "direct"}
FETCH_TRANSPORTS = ["obfs4", "snowflake", "webtunnel"]
PREFERRED_ORDER = ["snowflake", "obfs4", "webtunnel", "conjure"]
MOAT_HOST = "bridges.torproject.org"

SPEED_URLS = [
    ("Cloudflare 10 MB", "https://speed.cloudflare.com/__down?bytes=10000000"),
    ("OVH 10 MB", "https://proof.ovh.net/files/10Mb.dat"),
    ("Hetzner 100 MB", "https://speed.hetzner.de/100MB.bin"),
]
PING_HOST = "check.torproject.org"

DEFAULTS = {
    "mode": "direct",
    "socks_host": "127.0.0.1",
    "socks_port": 9050,
    "tor": "",
    "lyrebird": "",
    "snowflake": "",
    "conjure": "",
    "conjure_register_url": "https://registration.refraction.network/api",
    "country": "ir",
    "auto_fetch": True,
    "auto_tools": True,
    "exit_countries": "",
    "exit_strict": False,
    "lean": False,
    "proxy_autoclear": True,
    "prev_proxy": None,
    "bridges": {m: "" for m in KNOWN_TRANSPORTS},
}


# ----------------------------------------------------------------- config
def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(CFG_FILE.read_text(encoding="utf-8"))
        for k, v in saved.items():
            if k == "bridges":
                cfg["bridges"].update(v)
            else:
                cfg[k] = v
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ---------------------------------------------------- binary auto-detection
def candidate_dirs():
    home = Path.home()
    dirs = [app_dir(), app_dir() / "tor", APP_DIR / "bin/bundled/tor"]
    if IS_WIN:
        for base in (home / "Desktop", home / "Downloads", Path("C:/Program Files"),
                     Path("C:/Program Files (x86)"), home / "AppData/Local"):
            dirs.append(base / "Tor Browser/Browser/TorBrowser/Tor")
        dirs += [Path("C:/tor"), home / "Downloads", home / "Desktop"]
    elif sys.platform == "darwin":
        dirs += [Path("/Applications/Tor Browser.app/Contents/MacOS/Tor"),
                 Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    else:
        dirs += [home / ".local/share/torbrowser/tbb/x86_64/tor-browser/Browser/TorBrowser/Tor",
                 home / "tor-browser/Browser/TorBrowser/Tor",
                 Path("/usr/bin"), Path("/usr/local/bin"), Path("/usr/sbin")]
    dirs.append(APP_DIR / "bin/tor")
    out = []
    for d in dirs:
        out += [d, d / "PluggableTransports", d / "pluggable_transports"]
    out += [home / "tor", home / "tor/tor", home / "tor/pluggable_transports"]
    return out


def near_dirs(tor_path):
    if not tor_path:
        return []
    d = Path(tor_path).parent
    out = []
    for base in (d, d.parent, d.parent.parent):
        out += [base, base / "pluggable_transports", base / "PluggableTransports"]
    return out


def shallow_search(names, depth=3):
    home = Path.home()
    for base in (home / "Downloads", home / "Desktop", home):
        if not base.is_dir():
            continue
        for lvl in range(1, depth + 1):
            pattern = "/".join(["*"] * lvl)
            for n in names:
                for suffix in (EXE, ""):
                    try:
                        for f in base.glob(f"{pattern}/{n}{suffix}"):
                            if f.is_file():
                                return str(f)
                    except OSError:
                        pass
    return ""


def find_binary(names, near=None):
    for d in (near or []):
        for n in names:
            for suffix in (EXE, ""):
                f = d / (n + suffix)
                if f.is_file():
                    return str(f)
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    for d in candidate_dirs():
        for n in names:
            for suffix in (EXE, ""):
                f = d / (n + suffix)
                if f.is_file():
                    return str(f)
    return shallow_search(names)


def autodetect(cfg, force=False):
    if force or not cfg["tor"] or not Path(cfg["tor"]).exists():
        cfg["tor"] = find_binary(["tor", "tor.real"]) or cfg["tor"]
    near = near_dirs(cfg["tor"])
    for key, names in (("lyrebird", ["lyrebird", "obfs4proxy"]),
                       ("snowflake", ["snowflake-client"]),
                       ("conjure", ["conjure-client"])):
        if force or not cfg[key] or not Path(cfg[key]).exists():
            cfg[key] = find_binary(names, near) or cfg[key]


def find_pt_config(cfg):
    for key in ("lyrebird", "tor", "snowflake", "conjure"):
        for d in near_dirs(cfg.get(key)):
            f = d / "pt_config.json"
            if f.is_file():
                return str(f)
    return ""


def find_geoip(tor_path):
    if not tor_path:
        return None, None
    d = Path(tor_path).parent
    for base in (d, d.parent):
        for sub in ("data", "Data", "."):
            g4, g6 = base / sub / "geoip", base / sub / "geoip6"
            if g4.is_file():
                return g4, (g6 if g6.is_file() else None)
    return None, None


# ------------------------------------------------------- torrc / bridges
def q(path):
    path = str(path).replace("\\", "/") if IS_WIN else str(path)
    return f'"{path}"' if " " in path else path


def parse_bridge_lines(text):
    lines = []
    for raw in text.splitlines():
        s = raw.strip().strip(",").strip('"').strip()
        if not s or s.startswith("#"):
            continue
        if s.lower().startswith("bridge "):
            s = s[7:].strip()
        lines.append(s)
    return lines


def import_bridges_from_file(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    found = {}
    try:
        data = json.loads(text)
        for name, lst in data.get("bridges", {}).items():
            t = name.split("-")[0]
            if t in KNOWN_TRANSPORTS and isinstance(lst, list):
                found.setdefault(t, []).extend(x.strip() for x in lst if x.strip())
        return found
    except Exception:
        pass
    for line in parse_bridge_lines(text):
        t = line.split()[0] if line.split() else ""
        if t in KNOWN_TRANSPORTS:
            found.setdefault(t, []).append(line)
    return found


def merge_bridges(cfg, found):
    added = {}
    for t, lines in found.items():
        have = parse_bridge_lines(cfg["bridges"].get(t, ""))
        n = 0
        for ln in lines:
            ln = ln.strip()
            if ln and ln not in have:
                have.append(ln)
                n += 1
        cfg["bridges"][t] = "\n".join(have)
        added[t] = n
    return added


def port_free(host, port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) != 0


def build_torrc(cfg, control_port=None):
    """Returns (torrc_text, error_or_None)."""
    mode = cfg["mode"]
    L = [
        f"SocksPort {cfg['socks_host']}:{cfg['socks_port']}",
        f"DataDirectory {q(DATA_DIR)}",
        "ClientOnly 1",
        "AvoidDiskWrites 1",
        "Log notice stdout",
    ]
    if control_port:     # local-only control port, protected by the cookie file
        L += [f"ControlPort 127.0.0.1:{control_port}", "CookieAuthentication 1"]
    g4, g6 = find_geoip(cfg.get("tor"))
    if g4:
        L.append(f"GeoIPFile {q(g4)}")
        if g6:
            L.append(f"GeoIPv6File {q(g6)}")
    codes = parse_country_codes(cfg.get("exit_countries", ""))
    if codes:
        L.append("ExitNodes " + ",".join("{%s}" % c for c in codes))
        L.append(f"StrictNodes {1 if cfg.get('exit_strict') else 0}")
    if cfg.get("lean"):
        L += ["CircuitPadding 0", "ConnectionPadding 0", "MaxClientCircuitsPending 128"]
    if mode == "direct":
        return "\n".join(L) + "\n", None

    bridges = parse_bridge_lines(cfg["bridges"].get(mode, ""))
    bridges = [b for b in bridges if b.split()[0] == mode]
    if not bridges:
        return "", (f"No {mode} bridge lines yet. Connect in Direct mode (bridges are fetched "
                    "automatically), paste some, or import them from a file.")

    lyre, snow, conj = cfg["lyrebird"], cfg["snowflake"], cfg["conjure"]
    if mode in ("obfs4", "webtunnel"):
        if not lyre:
            return "", ("lyrebird not found. Connect in Direct mode and press "
                        "'Download tools via Tor' (Tools tab).")
        if mode == "webtunnel" and "obfs4proxy" in Path(lyre).name.lower():
            return "", "WebTunnel needs lyrebird (obfs4proxy does not support it)."
        L.append(f"ClientTransportPlugin {mode} exec {q(lyre)}")
    elif mode == "snowflake":
        exe = snow or lyre
        if not exe:
            return "", "snowflake-client / lyrebird not found. Use 'Download tools via Tor'."
        L.append(f"ClientTransportPlugin snowflake exec {q(exe)}")
    elif mode == "conjure":
        if not conj:
            return "", "conjure-client not found. Use 'Download tools via Tor'."
        L.append(f"ClientTransportPlugin conjure exec {q(conj)} "
                 f"-registerURL {cfg['conjure_register_url']}")
    L.append("UseBridges 1")
    L += [f"Bridge {b}" for b in bridges]
    return "\n".join(L) + "\n", None


# ------------------------------------------------- networking through Tor
def _recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("proxy closed the connection")
        buf += chunk
    return buf


def socks5_open(proxy_host, proxy_port, host, port=443, timeout=60):
    """TCP connection to host:port through a SOCKS5 proxy (domain resolved by Tor)."""
    if proxy_host in ("0.0.0.0", "::"):
        proxy_host = "127.0.0.1"
    s = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        s.sendall(b"\x05\x01\x00")
        if _recv_exact(s, 2) != b"\x05\x00":
            raise ConnectionError("SOCKS5 handshake failed")
        hb = host.encode("idna")
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + int(port).to_bytes(2, "big"))
        _, rep, _, atyp = _recv_exact(s, 4)
        if rep != 0:
            raise ConnectionError(f"SOCKS5 connect failed (code {rep})")
        if atyp == 1:
            _recv_exact(s, 6)
        elif atyp == 4:
            _recv_exact(s, 18)
        elif atyp == 3:
            _recv_exact(s, _recv_exact(s, 1)[0] + 2)
        return s
    except Exception:
        s.close()
        raise


def open_tls(proxy_host, proxy_port, host, port=443, timeout=60):
    s = socks5_open(proxy_host, proxy_port, host, port, timeout)
    try:
        return ssl.create_default_context().wrap_socket(s, server_hostname=host)
    except Exception:
        s.close()
        raise


def https_request(proxy_host, proxy_port, url, method="GET", body=None, headers=None,
                  timeout=60, redirects=4):
    """-> (conn, resp). Caller reads resp and calls conn.close()."""
    h = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
    h.update(headers or {})
    for _ in range(redirects + 1):
        u = urlparse(url)
        if u.scheme != "https" or not u.hostname:
            raise ValueError(f"only https URLs are allowed: {url}")
        port = u.port or 443
        tls = open_tls(proxy_host, proxy_port, u.hostname, port, timeout)
        conn = http.client.HTTPSConnection(u.hostname, port, timeout=timeout)
        conn.sock = tls
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        conn.request(method, path, body=body, headers=h)
        resp = conn.getresponse()
        if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
            url = urljoin(url, resp.getheader("Location"))
            resp.read()
            conn.close()
            continue
        return conn, resp
    raise RuntimeError("too many redirects")


def http_get_bytes(proxy_host, proxy_port, url, limit=5_000_000, timeout=60):
    conn, resp = https_request(proxy_host, proxy_port, url, timeout=timeout)
    try:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} from {urlparse(url).hostname}")
        return resp.read(limit)
    finally:
        conn.close()


# ---------------------------------------------------- bridges via Moat
def extract_bridges(obj, out=None):
    if out is None:
        out = {}
    if isinstance(obj, dict):
        bs = obj.get("bridge_strings")
        if isinstance(bs, list):
            t = obj.get("type")
            for line in bs:
                if not isinstance(line, str):
                    continue
                line = line.strip()
                tt = t or (line.split()[0] if line.split() else "")
                if tt in KNOWN_TRANSPORTS and line:
                    out.setdefault(tt, [])
                    if line not in out[tt]:
                        out[tt].append(line)
        for v in obj.values():
            extract_bridges(v, out)
    elif isinstance(obj, list):
        for v in obj:
            extract_bridges(v, out)
    return out


def fetch_bridges(proxy_host, proxy_port, country, log):
    attempts = []
    if country:
        attempts.append(("/moat/circumvention/settings",
                         {"country": country.lower(), "transports": FETCH_TRANSPORTS}))
    attempts.append(("/moat/circumvention/defaults", {"transports": FETCH_TRANSPORTS}))
    for path, args in attempts:
        log(f"Requesting {path} ...")
        try:
            conn, resp = https_request(
                proxy_host, proxy_port, f"https://{MOAT_HOST}{path}", method="POST",
                body=json.dumps(args).encode(),
                headers={"Content-Type": "application/vnd.api+json",
                         "Accept": "application/json"}, timeout=90)
            try:
                status, data = resp.status, resp.read()
            finally:
                conn.close()
        except Exception as e:
            log(f"  failed: {e}")
            continue
        text = data.decode("utf-8", "replace")
        if status != 200:
            log(f"  HTTP {status}: {text[:200]}")
            continue
        try:
            found = extract_bridges(json.loads(text))
        except ValueError:
            log(f"  unexpected reply: {text[:200]}")
            continue
        if found:
            return found
        log(f"  no bridges in reply: {text[:200]}")
    return {}


# ------------------------------------------- downloading the Expert Bundle
def bundle_platform():
    m = platform.machine().lower()
    arch = ("aarch64" if m in ("arm64", "aarch64")
            else "x86_64" if m in ("amd64", "x86_64", "x64") else "i686")
    if IS_WIN:
        return "windows", ("i686" if arch == "i686" else "x86_64")
    if sys.platform == "darwin":
        return "macos", ("aarch64" if arch == "aarch64" else "x86_64")
    return "linux", arch


def latest_bundle_version(proxy_host, proxy_port, log):
    try:
        data = http_get_bytes(proxy_host, proxy_port,
                              "https://aus1.torproject.org/torbrowser/update_3/release/downloads.json",
                              limit=1_000_000, timeout=60)
        v = str(json.loads(data).get("version", ""))
        if re.fullmatch(r"\d+(\.\d+)+", v):
            return v
    except Exception as e:
        log(f"  version lookup (downloads.json) failed: {e}")
    data = http_get_bytes(proxy_host, proxy_port, "https://dist.torproject.org/torbrowser/",
                          limit=2_000_000, timeout=60).decode("utf-8", "replace")
    vers = set(re.findall(r'href="(\d+(?:\.\d+)+)/"', data))
    if not vers:
        raise RuntimeError("could not determine the latest Tor Browser/Expert Bundle version")
    return max(vers, key=lambda s: tuple(int(x) for x in s.split(".")))


def safe_extract(tar_path, dest):
    dest = Path(dest).resolve()
    with tarfile.open(tar_path, "r:gz") as tf:
        for m in tf.getmembers():
            if not (m.isfile() or m.isdir()):
                continue                      # skip links / devices
            target = (dest / m.name).resolve()
            if target != dest and dest not in target.parents:
                raise ValueError(f"unsafe path in archive: {m.name}")
            try:
                tf.extract(m, dest, filter="data")
            except TypeError:
                tf.extract(m, dest)


VERSION_MARKER = ".torgui_version"


def installed_info(cfg):
    """(present, version) - are the pluggable transports already on disk?"""
    lyr = cfg.get("lyrebird", "")
    if lyr and Path(lyr).is_file():
        m = Path(lyr).parent / VERSION_MARKER
        try:
            return True, m.read_text().strip() if m.is_file() else ""
        except OSError:
            return True, ""
    return False, ""


def install_bundle(staging, tor_path, ver=""):
    """Copy PTs + geoip from the extracted bundle. Returns the folder holding tor."""
    staging = Path(staging)
    if tor_path and Path(tor_path).is_file():
        tdir = Path(tor_path).parent
        pt = next((p for p in staging.rglob("pluggable_transports") if p.is_dir()), None)
        if not pt:
            raise RuntimeError("no pluggable_transports folder in the bundle")
        shutil.copytree(pt, tdir / "pluggable_transports", dirs_exist_ok=True)
        (tdir / "pluggable_transports" / VERSION_MARKER).write_text(ver)
        (tdir / "data").mkdir(exist_ok=True)
        for g in ("geoip", "geoip6"):
            f = next((p for p in staging.rglob(g) if p.is_file()), None)
            if f:
                shutil.copy2(f, tdir / "data" / g)
        return tdir
    root = APP_DIR / "bin"
    shutil.copytree(staging, root, dirs_exist_ok=True)
    tor = next((p for p in root.rglob("tor" + EXE) if p.is_file()), None)
    if not tor:
        raise RuntimeError("tor binary not found in the bundle")
    pt = next((p for p in root.rglob("pluggable_transports") if p.is_dir()), None)
    if pt:
        (pt / VERSION_MARKER).write_text(ver)
    return tor.parent


def extract_bundled(archive):
    """Unpack the embedded Expert Bundle once (re-done only when the bundle changes).
    Returns the path of the tor binary."""
    dest = APP_DIR / "bin" / "bundled"
    marker = dest / ".bundle_sha256"
    digest = hashlib.sha256(Path(archive).read_bytes()).hexdigest()

    def find_tor():
        return next((p for p in dest.rglob("tor" + EXE) if p.is_file()), None)

    try:
        if marker.read_text().strip() == digest and find_tor():
            return str(find_tor())
    except OSError:
        pass
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    safe_extract(archive, dest)
    tor = find_tor()
    if not tor:
        raise RuntimeError("tor binary not found in the embedded bundle")
    if not IS_WIN:
        for f in dest.rglob("*"):
            if f.is_file() and f.parent.name in ("tor", "pluggable_transports"):
                f.chmod(f.stat().st_mode | 0o111)
    pt = next((p for p in dest.rglob("pluggable_transports") if p.is_dir()), None)
    if pt:
        (pt / VERSION_MARKER).write_text("bundled")
    marker.write_text(digest)
    return str(tor)


def use_bundled_tor(cfg):
    """Full build: prefer the embedded Tor unless the user chose their own tor."""
    archive = bundled_archive()
    if not archive:
        return False
    tor = extract_bundled(archive)
    mine = cfg.get("tor") and Path(cfg["tor"]).is_file()
    inside = mine and (APP_DIR / "bin" / "bundled").resolve() in Path(cfg["tor"]).resolve().parents
    if not mine or inside:
        cfg["tor"] = tor
        for k in ("lyrebird", "snowflake", "conjure"):
            if cfg.get(k) and (APP_DIR / "bin" / "bundled").resolve() in Path(cfg[k]).resolve().parents \
                    and not Path(cfg[k]).exists():
                cfg[k] = ""
    return True


def download_tools(proxy_host, proxy_port, tor_path, log, progress):
    """Download + verify + install the Tor Expert Bundle through Tor.
    Returns the folder that holds tor."""
    ver = latest_bundle_version(proxy_host, proxy_port, log)
    osname, arch = bundle_platform()
    name = f"tor-expert-bundle-{osname}-{arch}-{ver}.tar.gz"
    base = f"https://dist.torproject.org/torbrowser/{ver}/"
    log(f"Latest bundle: {name}")

    sums = http_get_bytes(proxy_host, proxy_port, base + "sha256sums-signed-build.txt",
                          limit=500_000).decode("utf-8", "replace")
    expected = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            expected = parts[0].lower()
    if not expected:
        raise RuntimeError(f"no checksum for {name} in sha256sums-signed-build.txt")

    tmp = Path(tempfile.mkdtemp(prefix="torgui_dl_"))
    try:
        tgz = tmp / name
        h = hashlib.sha256()
        conn, resp = https_request(proxy_host, proxy_port, base + name, timeout=120)
        try:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status} downloading {name}")
            total = int(resp.getheader("Content-Length") or 0)
            got = 0
            with open(tgz, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    progress(got, total)
        finally:
            conn.close()
        if h.hexdigest() != expected:
            raise RuntimeError("SHA-256 mismatch - download discarded")
        log("Checksum OK (SHA-256 matches sha256sums-signed-build.txt).")
        staging = tmp / "x"
        staging.mkdir()
        safe_extract(tgz, staging)
        return install_bundle(staging, tor_path, ver)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------ ping / speed test
def ping_via_tor(proxy_host, proxy_port, count=5, host=PING_HOST):
    """Returns dict with per-try numbers (ms) and Tor-check info."""
    tries, info = [], {}
    for i in range(count):
        t0 = time.perf_counter()
        s = socks5_open(proxy_host, proxy_port, host, 443, timeout=45)
        t1 = time.perf_counter()
        try:
            tls = ssl.create_default_context().wrap_socket(s, server_hostname=host)
            t2 = time.perf_counter()
            conn = http.client.HTTPSConnection(host, 443, timeout=45)
            conn.sock = tls
            conn.request("GET", "/api/ip", headers={"User-Agent": "Mozilla/5.0"})
            resp = conn.getresponse()
            t3 = time.perf_counter()
            body = resp.read(10000)
            conn.close()
        except Exception:
            s.close()
            raise
        if i == 0:
            try:
                info = json.loads(body)
            except ValueError:
                pass
        tries.append({"stream": (t1 - t0) * 1000, "tls": (t2 - t1) * 1000,
                      "rtt": (t3 - t2) * 1000})
    return {"tries": tries, "info": info}


def speed_test(proxy_host, proxy_port, urls, duration, on_progress, log):
    last = "no URL"
    for label, url in urls:
        try:
            t0 = time.perf_counter()
            conn, resp = https_request(proxy_host, proxy_port, url, timeout=30)
            try:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                ttfb = time.perf_counter() - t0
                start = last_rep = time.perf_counter()
                total = 0
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    now = time.perf_counter()
                    if now - last_rep >= 0.4:
                        on_progress(total * 8 / (now - start) / 1e6, total)
                        last_rep = now
                    if now - start >= duration:
                        break
                elapsed = time.perf_counter() - start
            finally:
                conn.close()
            if total < 50_000:
                raise RuntimeError("download too small to measure")
            return {"label": label, "bytes": total, "seconds": elapsed,
                    "mbps": total * 8 / elapsed / 1e6, "ttfb_ms": ttfb * 1000}
        except Exception as e:
            last = f"{label}: {e}"
            log(f"  speed test source failed - {last}")
    raise RuntimeError(last)


# ------------------------------------------------ bridge latency ranking
def bridge_addr(line):
    parts = line.split()
    if len(parts) < 2 or parts[0] in ("snowflake", "conjure"):
        return None
    m = re.fullmatch(r"\[?([0-9a-fA-F:.]+)\]?:(\d+)", parts[1])
    if not m or m.group(1).startswith("192.0.2."):
        return None
    return m.group(1), int(m.group(2))


def tcp_latency(host, port, tries=3, timeout=4):
    best = None
    for _ in range(tries):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                ms = (time.perf_counter() - t0) * 1000
                best = ms if best is None else min(best, ms)
        except OSError:
            pass
    return best


def rank_bridges(lines):
    """-> (ordered_lines, report). Reachable bridges sorted fastest first;
    unreachable ones dropped (unless none is reachable)."""
    addrs = {ln: bridge_addr(ln) for ln in lines}
    testable = [ln for ln in lines if addrs[ln]]
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(tcp_latency, *addrs[ln]): ln for ln in testable}
        for f in concurrent.futures.as_completed(futs):
            results[futs[f]] = f.result()
    alive = sorted((ln for ln in testable if results[ln] is not None), key=lambda x: results[x])
    dead = [ln for ln in testable if results[ln] is None]
    untestable = [ln for ln in lines if not addrs[ln]]
    if not alive:
        return lines, {"alive": 0, "dead": len(dead), "kept_all": True, "ms": results}
    return alive + untestable, {"alive": len(alive), "dead": len(dead),
                                "kept_all": False, "ms": results}


# --------------------------------------- countries + tor control port
COUNTRIES = [
    ("ar", "Argentina"), ("am", "Armenia"), ("au", "Australia"), ("at", "Austria"),
    ("az", "Azerbaijan"), ("be", "Belgium"), ("br", "Brazil"), ("bg", "Bulgaria"),
    ("ca", "Canada"), ("cl", "Chile"), ("cn", "China"), ("co", "Colombia"),
    ("hr", "Croatia"), ("cz", "Czechia"), ("dk", "Denmark"), ("ee", "Estonia"),
    ("fi", "Finland"), ("fr", "France"), ("ge", "Georgia"), ("de", "Germany"),
    ("gr", "Greece"), ("hk", "Hong Kong"), ("hu", "Hungary"), ("is", "Iceland"),
    ("in", "India"), ("id", "Indonesia"), ("ir", "Iran"), ("ie", "Ireland"),
    ("il", "Israel"), ("it", "Italy"), ("jp", "Japan"), ("kz", "Kazakhstan"),
    ("kr", "South Korea"), ("lv", "Latvia"), ("lt", "Lithuania"), ("lu", "Luxembourg"),
    ("md", "Moldova"), ("nl", "Netherlands"), ("nz", "New Zealand"), ("no", "Norway"),
    ("pl", "Poland"), ("pt", "Portugal"), ("ro", "Romania"), ("ru", "Russia"),
    ("rs", "Serbia"), ("sg", "Singapore"), ("sk", "Slovakia"), ("si", "Slovenia"),
    ("za", "South Africa"), ("es", "Spain"), ("se", "Sweden"), ("ch", "Switzerland"),
    ("tw", "Taiwan"), ("th", "Thailand"), ("tr", "Turkey"), ("ua", "Ukraine"),
    ("ae", "United Arab Emirates"), ("gb", "United Kingdom"), ("us", "United States"),
]
COUNTRY_NAMES = dict(COUNTRIES)
ANY_LABEL = "Any (automatic)"
COUNTRY_VALUES = [ANY_LABEL] + [f"{n} ({c})" for c, n in COUNTRIES]


def country_label(code_or_codes):
    codes = parse_country_codes(code_or_codes)
    if not codes:
        return ANY_LABEL
    if len(codes) == 1 and codes[0] in COUNTRY_NAMES:
        return f"{COUNTRY_NAMES[codes[0]]} ({codes[0]})"
    return ",".join(codes)


def parse_country_codes(text):
    """'Germany (de)' / 'de,nl' / 'Any (automatic)' -> ['de'] / ['de','nl'] / []"""
    text = text or ""
    codes = re.findall(r"\(([A-Za-z]{2})\)", text)
    if not codes:
        codes = [c for c in re.split(r"[,\s;]+", text) if re.fullmatch(r"[A-Za-z]{2}", c)]
    out = []
    for c in codes:
        c = c.lower()
        if c not in out:
            out.append(c)
    return out


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TorControl:
    """Minimal Tor control-protocol client (cookie authentication)."""

    def __init__(self, port, cookie_file=None, timeout=10):
        cookie_file = Path(cookie_file or DATA_DIR / "control_auth_cookie")
        self.s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.f = self.s.makefile("rb")
        try:
            self.cmd("AUTHENTICATE " + cookie_file.read_bytes().hex())
        except Exception:
            self.close()
            raise

    def cmd(self, line):
        self.s.sendall((line + "\r\n").encode())
        lines, in_data = [], False
        while True:
            raw = self.f.readline()
            if not raw:
                raise ConnectionError("control connection closed")
            l = raw.decode("utf-8", "replace").rstrip("\r\n")
            lines.append(l)
            if in_data:
                in_data = l != "."
                continue
            if len(l) >= 4 and l[3] == "+":
                in_data = True
                continue
            if len(l) >= 4 and l[3] == " ":
                if not l.startswith("250"):
                    raise RuntimeError(l)
                return lines

    def close(self):
        for o in (self.f, self.s):
            try:
                o.close()
            except Exception:
                pass


def tor_control_do(port, fn):
    ctl = TorControl(port)
    try:
        return fn(ctl)
    finally:
        ctl.close()


def apply_exit_live(port, codes, strict):
    """Change the exit country of a running tor and ask for fresh circuits."""
    def run(ctl):
        if codes:
            ctl.cmd('SETCONF ExitNodes="%s" StrictNodes=%d'
                    % (",".join("{%s}" % c for c in codes), 1 if strict else 0))
        else:
            ctl.cmd("SETCONF ExitNodes StrictNodes=0")      # back to automatic
        ctl.cmd("SIGNAL NEWNYM")
    tor_control_do(port, run)


def new_identity(port):
    tor_control_do(port, lambda ctl: ctl.cmd("SIGNAL NEWNYM"))


def ip_country(port, ip):
    """Country tor's own GeoIP database assigns to an IP (needs the geoip file)."""
    def run(ctl):
        for l in ctl.cmd(f"GETINFO ip-to-country/{ip}"):
            m = re.search(r"ip-to-country/[^=]+=(\S+)", l)
            if m:
                return m.group(1).lower()
        return "??"
    return tor_control_do(port, run)


def ping_with_country(proxy_host, proxy_port, control_port):
    res = ping_via_tor(proxy_host, proxy_port)
    ip = (res.get("info") or {}).get("IP")
    if ip and control_port:
        try:
            res["country"] = ip_country(control_port, ip)
        except Exception:
            pass
    return res


# ------------------------------------------------ Windows system proxy
INET_KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
LOCAL_OVERRIDE = "<local>;localhost;127.*;10.*;172.16.*;192.168.*"


def proxy_server_value(host, port):
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"socks={host}:{port}"


def win_proxy_read():
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET_KEY) as k:
        def get(name, default):
            try:
                return winreg.QueryValueEx(k, name)[0]
            except FileNotFoundError:
                return default
        return {"enable": int(get("ProxyEnable", 0)),
                "server": get("ProxyServer", ""),
                "override": get("ProxyOverride", "")}


def _win_notify():
    """Tell WinINet (Edge, Chrome, many apps) that the proxy settings changed."""
    try:
        import ctypes
        wininet = ctypes.windll.wininet
        wininet.InternetSetOptionW(0, 39, 0, 0)    # INTERNET_OPTION_SETTINGS_CHANGED
        wininet.InternetSetOptionW(0, 37, 0, 0)    # INTERNET_OPTION_REFRESH
    except Exception:
        pass


def win_proxy_write(enable, server=None, override=None):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INET_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, int(bool(enable)))
        if server is not None:
            winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, server)
        if override is not None:
            winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, override)
    _win_notify()


def win_proxy_is_ours(host, port):
    cur = win_proxy_read()
    return cur["enable"] == 1 and cur["server"] == proxy_server_value(host, port)


def win_proxy_set(host, port):
    """Enable the system proxy. Returns the previous settings (to restore later),
    or None if our proxy was already active."""
    ours = proxy_server_value(host, port)
    cur = win_proxy_read()
    prev = None if (cur["enable"] == 1 and cur["server"] == ours) else cur
    win_proxy_write(1, ours, LOCAL_OVERRIDE)
    return prev


def win_proxy_clear(prev, host, port):
    """Restore the settings saved by win_proxy_set (or just switch the proxy off)."""
    ours = proxy_server_value(host, port)
    if prev and prev.get("server") != ours:
        win_proxy_write(prev.get("enable", 0), prev.get("server", ""),
                        prev.get("override", ""))
    else:
        win_proxy_write(0)


# ---------------------------------------------------------------------- GUI
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        try:
            self.bundled = use_bundled_tor(self.cfg)
        except Exception as e:                      # a broken bundle must not stop the app
            self.bundled = False
            print("embedded Tor bundle could not be unpacked:", e, file=sys.stderr)
        self.title("Tor GUI Client - " + ("Full build (Tor built in)" if self.bundled
                                          else "Lite build (separate tor)") + f" - v{APP_VERSION}")
        self.geometry("800x860")
        self.minsize(720, 700)
        autodetect(self.cfg)
        self.proc = None
        self.connected = False
        self.busy = set()
        self.auto_fetched = False
        self.auto_tools_done = False
        self.logq = queue.Queue()
        self.evq = queue.Queue()
        self.mode_var = tk.StringVar(value=self.cfg["mode"])
        self.host_var = tk.StringVar(value=self.cfg["socks_host"])
        self.port_var = tk.StringVar(value=str(self.cfg["socks_port"]))
        self.country_var = tk.StringVar(value=country_label(self.cfg["country"]) if self.cfg["country"] else "")
        self.control_port = None
        self.exit_status_var = tk.StringVar(value="")
        self.strict_var = tk.BooleanVar(value=self.cfg["exit_strict"])
        self.auto_var = tk.BooleanVar(value=self.cfg["auto_fetch"])
        self.auto_tools_var = tk.BooleanVar(value=self.cfg["auto_tools"])
        self.exit_var = tk.StringVar(value=country_label(self.cfg["exit_countries"]))
        self.lean_var = tk.BooleanVar(value=self.cfg["lean"])
        self.autoclear_var = tk.BooleanVar(value=self.cfg["proxy_autoclear"])
        self.reapply = False
        self.speed_url_var = tk.StringVar(value="Auto (tries several)")
        self.path_vars = {k: tk.StringVar(value=self.cfg[k])
                          for k in ("tor", "lyrebird", "snowflake", "conjure")}
        self.pt_note_var = tk.StringVar(value="")
        self.ping_var = tk.StringVar(value="Ping: -")
        self.speed_var = tk.StringVar(value="Speed: -")
        self.net_buttons = []        # buttons that need a live Tor connection
        self._build()
        self._update_pt_note()
        self._on_mode()
        self.protocol("WM_DELETE_WINDOW", self._quit)
        self.after(150, self._pump)
        self.after(300, self._startup_import)
        self.after(500, self._startup_proxy_check)

    # ---- thread helpers
    def post(self, fn, *args):
        self.evq.put((fn, args))

    def run_bg(self, key, work, done):
        """Run work() in a thread; done(result, error) runs in the UI thread."""
        if key in self.busy:
            return
        self.busy.add(key)
        self._refresh_net_buttons()

        def runner():
            try:
                res, err = work(), None
            except Exception as e:
                res, err = None, e
            self.post(self._finish_bg, key, done, res, err)

        threading.Thread(target=runner, daemon=True).start()

    def _finish_bg(self, key, done, res, err):
        self.busy.discard(key)
        self._refresh_net_buttons()
        done(res, err)

    def blog(self, msg):          # log from a worker thread
        self.logq.put(msg + "\n")

    def proxy(self):
        return self.cfg["socks_host"], self.cfg["socks_port"]

    # ---- layout
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        self.status = tk.StringVar(value="Stopped")
        ttk.Label(top, textvariable=self.status, font=("", 12, "bold")).pack(side="left")
        self.btn = ttk.Button(top, text="Start", command=self.toggle, width=12)
        self.btn.pack(side="right")
        self.bar = ttk.Progressbar(self, maximum=100)
        self.bar.pack(fill="x", **pad)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, **pad)
        t1, t2, t3 = ttk.Frame(nb), ttk.Frame(nb), ttk.Frame(nb)
        nb.add(t1, text="Connection")
        nb.add(t2, text="Speed test")
        nb.add(t3, text="Tools & tuning")
        self._tab_connection(t1)
        self._tab_speed(t2)
        self._tab_tools(t3)

        lf = ttk.LabelFrame(self, text="Log")
        lf.pack(fill="both", expand=True, **pad)
        self.log = tk.Text(lf, height=9, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, padx=4, pady=4)

    def _netbtn(self, parent, **kw):
        b = ttk.Button(parent, state="disabled", **kw)
        self.net_buttons.append((b, kw.get("text", "")))
        return b

    def _tab_connection(self, tab):
        pad = {"padx": 8, "pady": 4}
        mf = ttk.LabelFrame(tab, text="Connection mode")
        mf.pack(fill="x", **pad)
        for key, label in MODES:
            ttk.Radiobutton(mf, text=label, value=key, variable=self.mode_var,
                            command=self._on_mode).pack(side="left", padx=8, pady=4)

        bf = ttk.LabelFrame(tab, text="Bridges for selected mode")
        bf.pack(fill="both", expand=True, **pad)
        self.help = ttk.Label(bf, wraplength=720, justify="left")
        self.help.pack(fill="x", padx=6, pady=2)
        self.bridge_text = tk.Text(bf, height=8, wrap="none")
        self.bridge_text.pack(fill="both", expand=True, padx=6, pady=2)
        row = ttk.Frame(bf)
        row.pack(fill="x", padx=6, pady=2)
        self.fetch_btn = self._netbtn(row, text="Fetch bridges via Tor", command=self.fetch_now)
        self.fetch_btn.pack(side="left")
        ttk.Label(row, text="  my country:").pack(side="left")
        ttk.Combobox(row, textvariable=self.country_var, values=COUNTRY_VALUES[1:],
                     width=22).pack(side="left")
        ttk.Checkbutton(row, text="auto-fetch after connecting",
                        variable=self.auto_var).pack(side="left", padx=8)
        row2 = ttk.Frame(bf)
        row2.pack(fill="x", padx=6, pady=2)
        ttk.Button(row2, text="Rank by latency", command=self.rank_now).pack(side="left")
        ttk.Button(row2, text="Import from file...", command=self.import_file).pack(side="left", padx=6)
        ttk.Button(row2, text="Open bridges website",
                   command=lambda: webbrowser.open("https://bridges.torproject.org")).pack(side="left")

        xf = ttk.LabelFrame(tab, text="Exit country (where your traffic comes out of Tor)")
        xf.pack(fill="x", **pad)
        xr = ttk.Frame(xf)
        xr.pack(fill="x", padx=6, pady=4)
        ttk.Combobox(xr, textvariable=self.exit_var, values=COUNTRY_VALUES, width=26
                     ).pack(side="left")
        ttk.Checkbutton(xr, text="strict (never use other countries)",
                        variable=self.strict_var).pack(side="left", padx=8)
        self.exit_apply_btn = self._netbtn(xr, text="Apply now", command=self.apply_exit)
        self.exit_apply_btn.pack(side="left")
        self.newid_btn = self._netbtn(xr, text="New identity", command=self.new_identity_now)
        self.newid_btn.pack(side="left", padx=6)
        ttk.Label(xf, textvariable=self.exit_status_var, wraplength=720, justify="left"
                  ).pack(anchor="w", padx=8, pady=2)
        ttk.Label(xf, wraplength=720, justify="left", text=(
            "Pick 'Any' for the best anonymity. You can type several codes, e.g. de,nl. Without "
            "'strict', Tor may still use other countries if none is available; with 'strict' it "
            "can fail to connect. A fixed exit country makes you easier to recognise.")
                  ).pack(anchor="w", padx=8, pady=2)

        sf = ttk.LabelFrame(tab, text="Proxy (point your apps/browser here)")
        sf.pack(fill="x", **pad)
        ttk.Label(sf, text="SOCKS5 host").grid(row=0, column=0, padx=6, pady=4)
        ttk.Entry(sf, textvariable=self.host_var, width=16).grid(row=0, column=1)
        ttk.Label(sf, text="port").grid(row=0, column=2, padx=6)
        ttk.Entry(sf, textvariable=self.port_var, width=7).grid(row=0, column=3)
        ttk.Button(sf, text="Copy address", command=self.copy_addr).grid(row=0, column=4, padx=10)
        self.sys_btn = ttk.Button(sf, text="Set Windows proxy", command=self.toggle_proxy, width=22)
        self.sys_btn.grid(row=1, column=0, columnspan=2, padx=6, pady=4, sticky="w")
        ttk.Checkbutton(sf, text="clear it automatically when Tor stops / app closes",
                        variable=self.autoclear_var).grid(row=1, column=2, columnspan=3,
                                                          sticky="w", padx=6)
        note = ("Windows system proxy (used by Edge, Chrome and other apps that follow system "
                "settings). Firefox: choose 'Use system proxy settings'. Your previous proxy "
                "settings are restored when you clear it." if IS_WIN else
                "The system-proxy button works on Windows only. Point your apps at the SOCKS5 "
                "address above instead.")
        ttk.Label(sf, text=note, wraplength=720, justify="left"
                  ).grid(row=2, column=0, columnspan=5, sticky="w", padx=6, pady=2)

    def _tab_speed(self, tab):
        pad = {"padx": 8, "pady": 6}
        f = ttk.LabelFrame(tab, text="Measure through the Tor proxy")
        f.pack(fill="x", **pad)
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=6)
        self.ping_btn = self._netbtn(r, text="Ping test", command=self.ping_now)
        self.ping_btn.pack(side="left")
        self.speed_btn = self._netbtn(r, text="Speed test (10 s)", command=self.speed_now)
        self.speed_btn.pack(side="left", padx=8)
        ttk.Label(f, textvariable=self.ping_var, font=("", 11)).pack(anchor="w", padx=8, pady=4)
        ttk.Label(f, textvariable=self.speed_var, font=("", 11)).pack(anchor="w", padx=8, pady=4)
        self.ping_detail = ttk.Label(f, text="", justify="left")
        self.ping_detail.pack(anchor="w", padx=8, pady=2)

        sf = ttk.LabelFrame(tab, text="Speed test source")
        sf.pack(fill="x", **pad)
        ttk.Combobox(sf, textvariable=self.speed_url_var, width=70,
                     values=["Auto (tries several)"] + [u for _, u in SPEED_URLS]).pack(padx=6, pady=6, anchor="w")
        ttk.Label(sf, wraplength=720, justify="left", text=(
            "The test downloads for at most 10 seconds (about 10 MB) from a third-party file host "
            "through Tor. Ping measures a small HTTPS request to check.torproject.org: 'stream' = "
            "time for Tor to open a connection, 'round trip' = request to first reply byte. "
            "The first try often includes circuit building, so judge by the later ones.")
                  ).pack(padx=6, pady=4, anchor="w")

    def _tab_tools(self, tab):
        pad = {"padx": 8, "pady": 4}
        pf = ttk.LabelFrame(tab, text="Binaries (auto-detected; edit if needed)")
        pf.pack(fill="x", **pad)
        labels = {"tor": "tor", "lyrebird": "lyrebird / obfs4proxy",
                  "snowflake": "snowflake-client (optional)", "conjure": "conjure-client"}
        for i, k in enumerate(("tor", "lyrebird", "snowflake", "conjure")):
            ttk.Label(pf, text=labels[k]).grid(row=i, column=0, sticky="w", padx=6, pady=2)
            ttk.Entry(pf, textvariable=self.path_vars[k], width=60).grid(row=i, column=1, pady=2)
            ttk.Button(pf, text="...", width=3,
                       command=lambda k=k: self.browse(k)).grid(row=i, column=2, padx=4)
        row = ttk.Frame(pf)
        row.grid(row=4, column=1, sticky="w", pady=4)
        ttk.Button(row, text="Auto-detect", command=self.redetect).pack(side="left")
        self.dl_btn = self._netbtn(row, text="Download tools via Tor", command=self.download_now)
        self.dl_btn.pack(side="left", padx=8)
        ttk.Checkbutton(pf, text="Download missing tools automatically after connecting "
                                 "(official Tor Expert Bundle, SHA-256 checked)",
                        variable=self.auto_tools_var).grid(row=5, column=0, columnspan=3,
                                                           sticky="w", padx=6, pady=2)
        ttk.Label(pf, textvariable=self.pt_note_var, wraplength=700, justify="left"
                  ).grid(row=6, column=0, columnspan=3, sticky="w", padx=6, pady=2)

        tf = ttk.LabelFrame(tab, text="Speed tuning")
        tf.pack(fill="x", **pad)
        ttk.Checkbutton(tf, text="Lean mode: disable padding, allow more pending circuits",
                        variable=self.lean_var).pack(anchor="w", padx=6, pady=2)
        ttk.Label(tf, wraplength=720, justify="left", text=(
            "Exit countries near you usually lower latency (set it in the Connection tab). Lean "
            "mode gives a small gain and slightly weakens protection against traffic analysis. "
            "Lean mode applies the next time you press Start.")).pack(padx=6, pady=4, anchor="w")

    # ---- UI actions
    def _refresh_net_buttons(self):
        for b, _ in self.net_buttons:
            b.config(state="normal" if self.connected and not self.busy else "disabled")
        self._refresh_proxy_btn()

    # ---- Windows system proxy
    def _proxy_addr(self):
        return self.cfg["socks_host"], self.cfg["socks_port"]

    def _proxy_is_set(self):
        if not IS_WIN:
            return False
        try:
            return win_proxy_is_ours(*self._proxy_addr())
        except Exception:
            return False

    def _refresh_proxy_btn(self):
        if not hasattr(self, "sys_btn"):
            return
        if not IS_WIN:
            self.sys_btn.config(text="Set Windows proxy", state="disabled")
            return
        is_set = self._proxy_is_set()
        self.sys_btn.config(text="Clear Windows proxy" if is_set else "Set Windows proxy",
                            state="normal" if (is_set or self.connected) else "disabled")

    def toggle_proxy(self):
        if not IS_WIN:
            messagebox.showinfo("Windows only", "System proxy control is available on Windows only.")
            return
        host, port = self._proxy_addr()
        try:
            if self._proxy_is_set():
                self.clear_proxy()
            else:
                if not self.connected:
                    messagebox.showinfo("Not connected", "Connect to Tor first.")
                    return
                prev = win_proxy_set(host, port)
                if prev is not None:
                    self.cfg["prev_proxy"] = prev
                    save_cfg(self.cfg)
                self.write_log(f"Windows proxy set: socks={host}:{port}")
        except Exception as e:
            messagebox.showerror("Windows proxy", str(e))
        self._refresh_proxy_btn()

    def clear_proxy(self):
        host, port = self._proxy_addr()
        win_proxy_clear(self.cfg.get("prev_proxy"), host, port)
        self.cfg["prev_proxy"] = None
        save_cfg(self.cfg)
        self.write_log("Windows proxy cleared (previous settings restored).")
        self._refresh_proxy_btn()

    def _startup_proxy_check(self):
        """A proxy left over from a crashed session would cut off the internet."""
        self._refresh_proxy_btn()
        if self._proxy_is_set() and not self.proc and self.autoclear_var.get():
            try:
                self.clear_proxy()
                self.write_log("Cleared a stale Windows proxy left from the previous session.")
            except Exception as e:
                self.write_log(f"Could not clear stale Windows proxy: {e}")

    def _on_mode(self):
        self._store_bridges()
        self.cur_mode = self.mode_var.get()
        m = self.cur_mode
        self.help.config(text=BRIDGE_HELP[m])
        self.bridge_text.config(state="normal")
        self.bridge_text.delete("1.0", "end")
        if m == "direct":
            self.bridge_text.insert("1.0", "(not used in Direct mode)")
            self.bridge_text.config(state="disabled")
        else:
            self.bridge_text.insert("1.0", self.cfg["bridges"].get(m, ""))

    def _store_bridges(self):
        m = getattr(self, "cur_mode", None)
        if m and m != "direct":
            self.cfg["bridges"][m] = self.bridge_text.get("1.0", "end").strip()

    def browse(self, key):
        p = filedialog.askopenfilename(title=f"Select {key}")
        if p:
            self.path_vars[key].set(p)

    def _sync_paths(self):
        for k, v in self.path_vars.items():
            self.cfg[k] = v.get().strip()

    def _push_paths(self):
        for k, v in self.path_vars.items():
            v.set(self.cfg[k])
        self._update_pt_note()

    def _update_pt_note(self):
        present, ver = installed_info(self.cfg)
        lyr = self.cfg.get("lyrebird", "")
        if not present:
            msg = "Tools not installed yet - they download automatically once Tor is connected."
        else:
            msg = ("Tools installed" + (" (built into this app)" if ver == "bundled" else f" (bundle {ver})" if ver else "")
                   + " - will not be downloaded again.")
            if not self.cfg.get("snowflake") and "obfs4proxy" not in Path(lyr).name.lower():
                msg += (" snowflake-client is empty on purpose: recent bundles build Snowflake "
                        "into lyrebird, and Snowflake mode uses it automatically.")
        self.pt_note_var.set(msg)

    def redetect(self):
        self._sync_paths()
        autodetect(self.cfg, force=True)
        self._push_paths()
        missing = [k for k in ("tor", "lyrebird") if not self.cfg[k]]
        self.write_log("Auto-detect done." + (f" Not found: {', '.join(missing)}." if missing else ""))
        self._startup_import()

    def _startup_import(self):
        self._sync_paths()
        if any(parse_bridge_lines(v) for v in self.cfg["bridges"].values()):
            return
        p = find_pt_config(self.cfg)
        if not p:
            return
        try:
            added = merge_bridges(self.cfg, import_bridges_from_file(p))
        except Exception:
            return
        if any(added.values()):
            self._on_mode()
            self.write_log("Imported built-in bridges from " + p)

    def import_file(self):
        p = filedialog.askopenfilename(title="Select pt_config.json or a file with bridge lines")
        if not p:
            return
        try:
            found = import_bridges_from_file(p)
        except Exception as e:
            messagebox.showerror("Import failed", str(e))
            return
        if not found:
            messagebox.showinfo("Import", "No bridge lines found in that file.")
            return
        self._store_bridges()
        added = merge_bridges(self.cfg, found)
        self._on_mode()
        messagebox.showinfo("Imported", "Added: " + ", ".join(f"{t} ({n})" for t, n in sorted(added.items())))

    def copy_addr(self):
        self.clipboard_clear()
        self.clipboard_append(f"socks5://{self.host_var.get()}:{self.port_var.get()}")

    def write_log(self, line):
        self.log.config(state="normal")
        self.log.insert("end", line.rstrip() + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    # ---- bridges: fetch + rank
    def fetch_now(self, auto=False):
        if not self.connected or "fetch" in self.busy:
            return
        codes = parse_country_codes(self.country_var.get())
        self.cfg["country"] = codes[0] if codes else ""
        host, port = self.proxy()
        country = self.cfg["country"]
        self.write_log(f"--- fetching bridges through socks5://{host}:{port} ---")
        self.run_bg("fetch", lambda: fetch_bridges(host, port, country, self.blog),
                    lambda res, err: self._on_fetched(res, err, auto))

    def _on_fetched(self, found, err, auto):
        if err:
            self.write_log(f"Fetch error: {err}")
            return
        if not found:
            self.write_log("No bridges received. Try again, check the country code, "
                           "or get bridges from the website/Telegram.")
            if not auto:
                messagebox.showwarning("No bridges", "The service returned no bridges. See the log.")
            return
        self._store_bridges()
        added = merge_bridges(self.cfg, found)
        save_cfg(self.cfg)
        self._on_mode()
        summary = ", ".join(f"{t}: +{n}" for t, n in added.items())
        self.write_log(f"Bridges added -> {summary}")
        best = next((t for t in PREFERRED_ORDER if t in found), None)
        if best and self.mode_var.get() == "direct" and not auto:
            if messagebox.askyesno("Bridges added",
                                   f"Added bridges ({summary}).\n\nSwitch to {best} mode and "
                                   "reconnect through them now?"):
                self.stop(keep_proxy=True)
                self.mode_var.set(best)
                self._on_mode()
                self.after(800, self.start)
        elif not auto:
            messagebox.showinfo("Bridges added", summary)

    def rank_now(self):
        m = self.mode_var.get()
        if m == "direct":
            messagebox.showinfo("Rank by latency", "Pick obfs4 or WebTunnel first.")
            return
        self._store_bridges()
        lines = parse_bridge_lines(self.cfg["bridges"].get(m, ""))
        if not any(bridge_addr(ln) for ln in lines):
            messagebox.showinfo("Rank by latency",
                                "Snowflake and Conjure bridges go through a broker, so there is "
                                "no address to test. Only obfs4/WebTunnel bridges can be ranked.")
            return
        self.write_log(f"--- testing {len(lines)} {m} bridges (TCP connect) ---")
        self.run_bg("rank", lambda: rank_bridges(lines),
                    lambda res, err: self._on_ranked(m, res, err))

    def _on_ranked(self, mode, res, err):
        if err:
            self.write_log(f"Rank error: {err}")
            return
        ordered, rep = res
        if rep["kept_all"]:
            self.write_log("No bridge answered a direct TCP connection - kept the list unchanged "
                           "(your network may block them, or you are offline).")
            return
        self.cfg["bridges"][mode] = "\n".join(ordered)
        if self.mode_var.get() == mode:
            self._on_mode()
        top = ordered[0]
        a = bridge_addr(top)
        ms = rep["ms"].get(top)
        self.write_log(f"Ranked: {rep['alive']} reachable, {rep['dead']} unreachable removed. "
                       f"Fastest: {a[0]}:{a[1]} ({ms:.0f} ms). Restart to use the new order.")

    # ---- speed / ping
    def ping_now(self):
        host, port = self.proxy()
        self.ping_var.set("Ping: measuring...")
        self.ping_detail.config(text="")
        cport = self.control_port
        self.run_bg("ping", lambda: ping_with_country(host, port, cport),
                    self._on_ping)

    def _on_ping(self, res, err):
        if err:
            self.ping_var.set(f"Ping: failed ({err})")
            return
        t = res["tries"]
        rtts = [x["rtt"] for x in t]
        self.ping_var.set(f"Ping (round trip through Tor): min {min(rtts):.0f} ms / "
                          f"avg {sum(rtts) / len(rtts):.0f} ms / max {max(rtts):.0f} ms")
        lines = [f"try {i + 1}: stream {x['stream']:.0f} ms, TLS {x['tls']:.0f} ms, "
                 f"round trip {x['rtt']:.0f} ms" for i, x in enumerate(t)]
        info = res["info"]
        cc = res.get("country")
        if info:
            lines.append(f"Using Tor: {info.get('IsTor')}   exit IP: {info.get('IP')}"
                         + (f"   exit country: {cc.upper()}" if cc else ""))
            self.exit_status_var.set(f"Current exit: {info.get('IP')}"
                                     + (f" ({COUNTRY_NAMES.get(cc, cc.upper())})" if cc else ""))
        self.ping_detail.config(text="\n".join(lines))

    # ---- exit country (live, via Tor's control port)
    def _exit_selection(self):
        return parse_country_codes(self.exit_var.get()), bool(self.strict_var.get())

    def apply_exit(self):
        if not self.control_port:
            messagebox.showinfo("Exit country", "Start Tor first.")
            return
        codes, strict = self._exit_selection()
        port = self.control_port
        self.cfg["exit_countries"] = ",".join(codes)
        self.cfg["exit_strict"] = strict
        save_cfg(self.cfg)
        label = ", ".join(c.upper() for c in codes) or "any country"
        self.write_log(f"--- exit country -> {label}{' (strict)' if strict else ''} ---")
        self.exit_status_var.set("Applying...")
        self.run_bg("exit", lambda: apply_exit_live(port, codes, strict),
                    lambda res, err: self._on_exit_applied(err))

    def _on_exit_applied(self, err):
        if err:
            self.exit_status_var.set(f"Could not apply: {err}")
            self.write_log(f"Exit country error: {err}")
            return
        self.write_log("Exit country applied, new circuits requested. Checking the exit ...")
        self.after(2500, self.ping_now)        # shows the new exit IP + country

    def new_identity_now(self):
        if not self.control_port:
            messagebox.showinfo("New identity", "Start Tor first.")
            return
        port = self.control_port
        self.run_bg("newid", lambda: new_identity(port),
                    lambda res, err: self.write_log(
                        f"New identity failed: {err}" if err else
                        "New identity: fresh circuits will be used for new connections."))

    def speed_now(self):
        host, port = self.proxy()
        sel = self.speed_url_var.get().strip()
        urls = SPEED_URLS if sel.startswith("Auto") or not sel else [("custom", sel)]
        self.speed_var.set("Speed: connecting...")

        def progress(mbps, total):
            self.post(self.speed_var.set, f"Speed: {mbps:.2f} Mbit/s ... ({total / 1e6:.1f} MB)")

        self.run_bg("speed", lambda: speed_test(host, port, urls, 10, progress, self.blog),
                    self._on_speed)

    def _on_speed(self, res, err):
        if err:
            self.speed_var.set(f"Speed: failed ({err})")
            return
        self.speed_var.set(
            f"Speed: {res['mbps']:.2f} Mbit/s ({res['mbps'] / 8:.2f} MB/s) - "
            f"{res['bytes'] / 1e6:.1f} MB in {res['seconds']:.1f} s from {res['label']}, "
            f"first byte after {res['ttfb_ms']:.0f} ms")

    # ---- tool download
    def download_now(self, auto=False):
        if not self.connected or "dl" in self.busy:
            return
        self._sync_paths()
        autodetect(self.cfg)               # pick up tools that are already on disk
        self._push_paths()
        self._update_pt_note()
        present, ver = installed_info(self.cfg)
        if present:
            if auto:
                return                     # never re-download automatically
            where = Path(self.cfg["lyrebird"]).parent
            vtxt = (" (built into this app)" if ver == "bundled" else f" (bundle {ver})") if ver else ""
            if not messagebox.askyesno(
                    "Already installed",
                    f"The tools are already installed{vtxt}:\n{where}\n\n"
                    "Download them again anyway?", default="no"):
                self.write_log("Tools already installed - skipped download.")
                return
        host, port = self.proxy()
        tor = self.cfg["tor"]
        self.write_log("--- downloading Tor Expert Bundle through Tor ---")
        state = {"last": -1}

        def progress(got, total):
            pct = int(got * 100 / total) if total else 0
            if pct != state["last"] and pct % 10 == 0:
                state["last"] = pct
                self.blog(f"  downloaded {got / 1e6:.1f} MB" + (f" ({pct}%)" if total else ""))

        self.run_bg("dl", lambda: download_tools(host, port, tor, self.blog, progress),
                    lambda res, err: self._on_downloaded(res, err, auto))

    def _on_downloaded(self, folder, err, auto):
        if err:
            self.write_log(f"Download failed: {err}")
            if not auto:
                messagebox.showerror("Download failed", str(err))
            return
        self._sync_paths()
        if not self.cfg["tor"] or not Path(self.cfg["tor"]).exists():
            self.cfg["tor"] = str(Path(folder) / ("tor" + EXE))
        autodetect(self.cfg)
        self._push_paths()
        save_cfg(self.cfg)
        self.write_log(f"Tools installed in {folder}")
        self.write_log("lyrebird: " + (self.cfg["lyrebird"] or "NOT FOUND"))
        if self.cfg["lyrebird"] and not self.cfg["snowflake"]:
            self.write_log("Note: this bundle has no separate snowflake-client - Snowflake is "
                           "built into lyrebird, and Snowflake mode uses it automatically.")
        self._update_pt_note()
        self._startup_import()

    # ---- tor process
    def collect_cfg(self):
        self._store_bridges()
        self.cfg["mode"] = self.mode_var.get()
        self.cfg["socks_host"] = self.host_var.get().strip() or "127.0.0.1"
        try:
            self.cfg["socks_port"] = int(self.port_var.get())
        except ValueError:
            raise ValueError("Port must be a number.")
        self._sync_paths()
        mine = parse_country_codes(self.country_var.get())
        self.cfg["country"] = mine[0] if mine else ""
        self.cfg["auto_fetch"] = bool(self.auto_var.get())
        self.cfg["auto_tools"] = bool(self.auto_tools_var.get())
        self.cfg["exit_countries"] = ",".join(parse_country_codes(self.exit_var.get()))
        self.cfg["exit_strict"] = bool(self.strict_var.get())
        self.cfg["lean"] = bool(self.lean_var.get())
        self.cfg["proxy_autoclear"] = bool(self.autoclear_var.get())

    def toggle(self):
        if self.proc:
            self.stop()
        else:
            self.start()

    def start(self):
        if self.proc:
            return
        try:
            self.collect_cfg()
        except ValueError as e:
            messagebox.showerror("Error", str(e))
            return
        save_cfg(self.cfg)
        if not self.cfg["tor"] or not Path(self.cfg["tor"]).exists():
            messagebox.showerror("tor not found", "Set the path to the tor binary (Tools & tuning tab).")
            return
        if not port_free(self.cfg["socks_host"], self.cfg["socks_port"]):
            messagebox.showerror("Port in use",
                                 f"{self.cfg['socks_host']}:{self.cfg['socks_port']} is already in use "
                                 "(another tor running?). Stop it or change the port.")
            return
        self.control_port = free_port()
        text, err = build_torrc(self.cfg, self.control_port)
        if err:
            self.control_port = None
            messagebox.showerror("Configuration", err)
            return
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        TORRC.write_text(text, encoding="utf-8")

        env = os.environ.copy()
        tor_dir = str(Path(self.cfg["tor"]).parent)
        if not IS_WIN:
            env["LD_LIBRARY_PATH"] = tor_dir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        kw = {}
        if IS_WIN:
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            self.proc = subprocess.Popen(
                [self.cfg["tor"], "-f", str(TORRC)], stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, env=env, cwd=tor_dir, **kw)
        except Exception as e:
            self.proc = None
            messagebox.showerror("Could not start tor", str(e))
            return
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self.btn.config(text="Stop")
        self.status.set("Starting...")
        self.bar["value"] = 0
        self.connected = False
        self.write_log(f"--- started ({self.cfg['mode']}) ---")

    def _reader(self, proc):
        for line in proc.stdout:
            self.logq.put(line)
        proc.wait()
        self.logq.put(None)

    def stop(self, keep_proxy=False):
        if keep_proxy and self._proxy_is_set():
            self.reapply = True            # put the system proxy back after the restart
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._stopped()

    def _stopped(self):
        self.proc = None
        self.control_port = None
        self.connected = False
        self.btn.config(text="Start")
        self.status.set("Stopped")
        self.bar["value"] = 0
        if self.autoclear_var.get() and self._proxy_is_set():
            try:
                self.clear_proxy()
            except Exception as e:
                self.write_log(f"Could not clear Windows proxy: {e}")
        self._refresh_net_buttons()

    def _on_connected(self):
        self.connected = True
        self.status.set(f"Connected - socks5://{self.cfg['socks_host']}:{self.cfg['socks_port']}")
        self._refresh_net_buttons()
        if self.reapply:
            self.reapply = False
            try:
                prev = win_proxy_set(*self._proxy_addr())
                if prev is not None:
                    self.cfg["prev_proxy"] = prev
                    save_cfg(self.cfg)
                self.write_log("Windows proxy set again after reconnecting.")
                self._refresh_proxy_btn()
            except Exception as e:
                self.write_log(f"Could not re-apply Windows proxy: {e}")
        if self.auto_var.get() and self.cfg["mode"] == "direct" and not self.auto_fetched:
            self.auto_fetched = True
            self.fetch_now(auto=True)
        if (self.auto_tools_var.get() and not self.auto_tools_done
                and (not self.cfg["lyrebird"] or not Path(self.cfg["lyrebird"]).exists())):
            self.auto_tools_done = True
            self.download_now(auto=True)

    def _pump(self):
        try:
            while True:
                fn, args = self.evq.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        try:
            while True:
                line = self.logq.get_nowait()
                if line is None:
                    if self.proc:
                        self.write_log("--- tor exited ---")
                        self._stopped()
                    continue
                self.write_log(line)
                m = re.search(r"Bootstrapped (\d+)%", line)
                if m:
                    pct = int(m.group(1))
                    self.bar["value"] = pct
                    if pct >= 100:
                        if not self.connected:
                            self._on_connected()
                    else:
                        self.status.set(f"Connecting... {pct}%")
        except queue.Empty:
            pass
        self.after(150, self._pump)

    def _quit(self):
        self.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()

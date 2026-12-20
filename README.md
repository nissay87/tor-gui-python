<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
  <img alt="TorGUI Python - a friendly Tor client" src="docs/assets/banner-light.svg" width="100%">
</picture>

[![CI](https://github.com/nissay87/tor-gui-python/actions/workflows/ci.yml/badge.svg)](https://github.com/nissay87/tor-gui-python/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nissay87/tor-gui-python?color=7d4698)](https://github.com/nissay87/tor-gui-python/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-7d4698.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab)
![Dependencies](https://img.shields.io/badge/dependencies-none-7d4698)
![Platforms](https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-supported-7d4698)

**[Website](https://nissay87.github.io/tor-gui-python/) · [Download](https://github.com/nissay87/tor-gui-python/releases/latest) · [Run from source](#-run-from-source) · [Troubleshooting](#-common-errors) · [Source code guide](#-source-code-guide)**

*Prefer Rust? The same app also exists as a Rust + Tauri edition: [nissay87/tor-gui](https://github.com/nissay87/tor-gui).*

</div>

---

TorGUI Python starts **Tor** in the background and gives you a local **SOCKS5 proxy** (default `127.0.0.1:9050`).
Point your browser or apps at it and their traffic goes through Tor. If Tor is blocked where you are, use
**obfs4, Snowflake, WebTunnel or Conjure** bridges. After you connect once, the app fetches more bridges *through Tor* by itself.

The whole program is **one file, `tor_gui.py`**: Python 3.8+, standard library and tkinter only. No `pip install`.

```bash
python tor_gui.py
```

<div align="center">
<img alt="TorGUI Python main window" src="docs/assets/app-connection.png" width="560">
</div>

> **Status.** The logic has offline unit tests, and the window was run on Linux (real tkinter, real screenshots).
> The Windows proxy code, the frozen executables on Windows/macOS and the live Tor Project endpoints (bridge service,
> version lookup) have not been tested by the author yet. Please [open an issue](https://github.com/nissay87/tor-gui-python/issues) if something misbehaves.

## Contents

- [Features](#-features)
- [Download and versions (full / lite)](#-download-and-versions)
- [tor, lyrebird, conjure-client, snowflake-client: install and test](#-the-tools-tor-lyrebird-conjure-client-snowflake-client)
- [What is a bridge?](#-what-is-a-bridge)
- [Run from source](#-run-from-source) · [Build executables](#-build-the-executables)
- [Common errors](#-common-errors)
- [Source code guide](#-source-code-guide)
- [Releasing](#-releasing) · [Security notes](#-security-notes) · [License](#-license)

---

## ✨ Features

| | Feature | Details |
|---|---|---|
| 🧅 | **Tor with a local proxy** | Start/Stop, live bootstrap progress bar, SOCKS5 on `127.0.0.1:9050` (host/port editable), copy-address button. |
| 🛡 | **Five modes** | Direct Tor, obfs4, Snowflake, WebTunnel, Conjure. Each mode has its own bridge list. |
| 🌉 | **Automatic bridge fetching** | Once connected, the app asks the Tor Project's Moat bridge service *through Tor* (SOCKS5 with the host name sent to the proxy, so DNS also happens inside Tor) for bridges that suit your country. Also: paste lines, import `pt_config.json` or text, open bridges.torproject.org. |
| ⚡ | **Rank bridges** | TCP-connect latency test, fastest first, dead ones removed. |
| 📥 | **Self-installing tools** | Missing lyrebird / conjure-client / geoip are downloaded from the official Tor Expert Bundle, verified by SHA-256, installed once and never downloaded again. |
| 🌍 | **Exit country** | 59 countries, several allowed (`de,nl`), applied live over Tor's control port, *strict* option, **New identity** button. |
| ⏱ | **Ping & speed test** | Through Tor: min/avg/max round trip, exit IP and country, Mbit/s (≤ 10 s, several fallback hosts). |
| 🖥 | **System proxy button (Windows)** | One click sets/clears the Windows proxy. Previous settings are saved and restored, optional auto-clear, stale proxy cleaned up after a crash. |
| 🚀 | **Lean mode** | Disables padding and allows more pending circuits (small speed gain, slightly less protection). |
| 🧵 | **Responsive window** | All network work runs in background threads; results come back through a queue. |
| 🔒 | **Careful defaults** | Control port only on `127.0.0.1` with a cookie file, safe tar extraction, checksum-verified downloads. |
| 🐍 | **One file** | About 1,800 lines, standard library only. Easy to read and change. |

<details>
<summary>More screenshots</summary>

<img alt="Speed test tab" src="docs/assets/app-speed.png" width="520">

<img alt="Tools tab (full build, tools built in)" src="docs/assets/app-tools.png" width="520">

Real window, sample data. The look comes from tkinter and follows your operating system.
</details>

---

## 📦 Download and versions

Go to **[Releases](https://github.com/nissay87/tor-gui-python/releases/latest)**. Every platform comes in two versions:

| | **Full** | **Lite** |
|---|---|---|
| Tor inside the app | ✅ the official Tor Expert Bundle is embedded | ❌ separate `tor` program |
| Size | larger | smaller |
| Works offline on first run | ✅ | only if `tor` is already next to it |
| Tor updates | download a newer release | the app can download the current bundle itself |
| Best for | blocked networks, "just works" | people who already have Tor |

| System | Full | Lite |
|---|---|---|
| Windows 10/11 64-bit | `TorGUIPython-full-windows-x64.exe` | `TorGUIPython-lite-windows-x64.exe` |
| Linux 64-bit | `TorGUIPython-full-linux-x64.tar.gz` | `TorGUIPython-lite-linux-x64.tar.gz` |
| macOS Apple Silicon | `TorGUIPython-full-macos-arm64.zip` | `TorGUIPython-lite-macos-arm64.zip` |
| macOS Intel | `TorGUIPython-full-macos-x64.zip` | `TorGUIPython-lite-macos-x64.zip` |

Both versions are **the same `tor_gui.py`**, packed with PyInstaller. The full build also carries `tor-bundle.tar.gz`
(the Tor Expert Bundle) inside the executable; at startup the app unpacks it once into `~/.tor-gui/bin/bundled`
(again only if the bundle changes) and uses it, unless you chose your own `tor` in the Tools tab.
The window title tells you which one you run: *"Full build (Tor built in)"* or *"Lite build (separate tor)"*.
Release notes name the exact Tor version inside the full builds.

Verify a download with `SHA256SUMS.txt`: Windows `certutil -hashfile <file> SHA256`, Linux `sha256sum <file>`, macOS `shasum -a 256 <file>`.

**First-run notes**

- **Windows:** the exe is unsigned, so SmartScreen may warn: *More info → Run anyway*. Allow `tor.exe` in the firewall prompt (local connections only). Some antivirus programs flag PyInstaller executables by mistake.
- **macOS:** unsigned. Unzip, then `xattr -dr com.apple.quarantine TorGUIPython-full.app` and right-click → Open.
- **Linux:** `tar xzf TorGUIPython-full-linux-x64.tar.gz && ./TorGUIPython-full`.
- The Windows **system-proxy button** works on Windows only. On macOS/Linux set the SOCKS5 address inside your apps.

**Where the app keeps its files** (all systems): `.tor-gui` in your home folder, e.g. `C:\Users\you\.tor-gui` or `~/.tor-gui`:
`config.json`, `torrc`, `data/` (Tor's data directory) and `bin/` (downloaded or unpacked tools).

---

## 🧰 The tools: tor, lyrebird, conjure-client, snowflake-client

TorGUI is the window. The work is done by programs from the Tor Project's **Tor Expert Bundle**:

| Program | Purpose | Path inside the bundle |
|---|---|---|
| `tor` (`tor.exe`) | The Tor client. **Required.** | `tor/tor.exe` |
| `lyrebird` | Pluggable transport for **obfs4**, **WebTunnel** and **Snowflake**. | `tor/pluggable_transports/lyrebird.exe` |
| `conjure-client` | Pluggable transport for **Conjure**. | `tor/pluggable_transports/conjure-client.exe` |
| `snowflake-client` | Old standalone Snowflake client. **Optional.** Recent bundles build Snowflake into lyrebird, so the field is empty *on purpose* and Snowflake mode uses lyrebird. If you have a standalone client, put its path in the Tools tab; it then wins. | not shipped separately in current bundles |
| `geoip`, `geoip6` | Country database for exit-country selection. | `data/geoip`, `data/geoip6` |

### Three ways to get them

1. **Full build:** everything is inside the executable and unpacked on the first start. Nothing to do.
2. **Lite build or source run, automatic:** press **Start** (Direct mode, or any bridge mode you already have lines for). When Tor is connected, the app downloads the official bundle **through Tor**, verifies its SHA-256 against `sha256sums-signed-build.txt`, and installs the tools. You can also press **Tools → Download tools via Tor** at any time. If the tools are already installed it says so and does **not** download again (you can force it after a confirmation).
3. **By hand:** download *Tor Expert Bundle* for your system from <https://www.torproject.org/download/tor/>, unpack it, and put the `tor` folder next to the app (or next to `tor_gui.py`):

   ```
   TorGUIPython-lite-windows-x64.exe
   tor/
   ├── tor.exe
   └── pluggable_transports/
       ├── lyrebird.exe
       └── conjure-client.exe
   data/
   ├── geoip
   └── geoip6
   ```
   Then press **Tools → Auto-detect** (or pick each file with the **…** buttons).

   Auto-detect looks in this order: next to `tor` and its parent folders, `PATH`, the app's folder and its `tor/` folder, `~/.tor-gui/bin`, common Tor Browser locations, `~/tor`, and a few folder levels inside *Downloads*, *Desktop* and your home folder.

### Check that everything works (the app test)

1. **Tools tab:** *tor*, *lyrebird* and *conjure-client* are filled; the note says *Tools installed … will not be downloaded again*.
2. **Start:** the bar reaches 100% and the title shows `Connected - socks5://127.0.0.1:9050`. The log shows `Bootstrapped 100% (done)`.
3. **Speed test tab → Ping test:** the details show `Using Tor: true`, an exit IP and a country.
4. Optional: set your browser's SOCKS5 proxy to `127.0.0.1:9050` (tick *Proxy DNS when using SOCKS v5*) and open <https://check.torproject.org>.
5. Switch mode to **Snowflake**, fetch or paste bridge lines, **Start** again: it should bootstrap through the bridge.

---

## 🌉 What is a bridge?

A normal Tor connection starts at a public **guard relay**. Public relays are listed, so a censor can simply block every address on the list.

A **bridge** is a Tor entrance that is *not* in the public list. Many bridges also **disguise** the traffic so deep-packet inspection does not recognise it:

| Transport | Disguise | Needs |
|---|---|---|
| **obfs4** | looks like random bytes | `lyrebird` |
| **WebTunnel** | looks like an ordinary HTTPS website | `lyrebird` |
| **Snowflake** | looks like a WebRTC video call; volunteers' browsers are the entrances | `lyrebird` (or standalone snowflake-client) |
| **Conjure** | looks like traffic to ordinary hosts in ISP address space ("refraction networking") | `conjure-client` |

A bridge only helps you *reach* Tor. After that, Tor works the same way.

**Typical flow in a blocked country:** get one or two bridge lines from <https://bridges.torproject.org> (button *Open bridges website*), paste them into Snowflake / WebTunnel / obfs4, press **Start**. Once connected, the app fetches more bridges for you.

---

## 🛠 Run from source

You need **Python 3.8 or newer with tkinter**. That is all: the program uses only the standard library.

<details open>
<summary><b>Windows 10/11</b></summary>

1. Install Python from <https://www.python.org/downloads/windows/>. Tick **Add python.exe to PATH**; keep *tcl/tk and IDLE* ticked (default).
2. Open a terminal (Command Prompt or PowerShell) in the project folder and run:
   ```bat
   python tor_gui.py
   ```
   If `python` is not found, use `py tor_gui.py`.
</details>

<details>
<summary><b>macOS</b></summary>

Install Python from <https://www.python.org/downloads/macos/> (includes a working Tk), or `brew install python python-tk`. Then:
```bash
python3 tor_gui.py
```
</details>

<details>
<summary><b>Linux</b></summary>

```bash
sudo apt install -y python3 python3-tk git        # Fedora: python3-tkinter · Arch: tk
python3 tor_gui.py
```
</details>

Full sequence:

```bash
git clone https://github.com/nissay87/tor-gui-python.git
cd tor-gui-python
python tor_gui.py                              # python3 on macOS / Linux
python -m unittest discover -s tests -v        # optional: 12 offline tests
```

Running from source is a "lite" run: press **Start** in Direct mode and the app downloads Tor, or copy the Expert Bundle's `tor` folder next to `tor_gui.py` ([how](#-the-tools-tor-lyrebird-conjure-client-snowflake-client)).

### 🏗 Build the executables

```bash
pip install -r requirements-build.txt          # PyInstaller

# LITE (no Tor inside)
python packaging/build.py lite                 # -> dist/TorGUIPython-lite.exe (.tar.gz / .zip on Linux / macOS)

# FULL (Tor inside)
#   1. download the Tor Expert Bundle for YOUR system from https://dist.torproject.org/torbrowser/<version>/
#      (tor-expert-bundle-<windows|linux|macos>-<x86_64|aarch64>-<version>.tar.gz)
#      and check it against sha256sums-signed-build.txt in the same folder
#   2. save it as  bundle/tor-bundle.tar.gz
python packaging/build.py full                 # or: --bundle path/to/bundle.tar.gz  --label windows-x64
```

`packaging/build.py` wraps `python -m PyInstaller` (`--onefile --windowed`, or `--onedir --windowed` for a macOS `.app`) and, for the full build, adds the bundle with `--add-data`. PyInstaller builds for the system it runs on only: build on Windows for Windows, and so on.

---

## 🧯 Common errors

**Running from source**

| Message / symptom | Cause and fix |
|---|---|
| Windows: `'python' is not recognized` | Python is not on PATH. Re-run the installer with **Add python.exe to PATH**, or use `py tor_gui.py`. Open a **new** terminal. |
| `ModuleNotFoundError: No module named 'tkinter'` | Your Python has no Tk. Ubuntu/Debian `sudo apt install python3-tk` · Fedora `sudo dnf install python3-tkinter` · Arch `sudo pacman -S tk` · Homebrew `brew install python-tk` · Windows: python.org installer → *Modify* → tick *tcl/tk and IDLE*. |
| `_tkinter.TclError: no display name and no $DISPLAY` | No desktop (SSH/server). Run it in a desktop session or use `ssh -X`. |
| `SyntaxError` / `TypeError` at start | Python older than 3.8. Check `python --version`. |
| macOS: blank or tiny window, crash | The Python bundled with macOS has an old Tk. Use python.org Python, or Homebrew with `python-tk`. |
| `PermissionError` starting tor (Linux/macOS) | `chmod +x /path/to/tor /path/to/pluggable_transports/*` |
| `pyinstaller: command not found` | `pip install -r requirements-build.txt`, then `python packaging/build.py lite`. Use the Python that has tkinter. |
| `full build needs the Tor Expert Bundle at …` | Save the Expert Bundle as `bundle/tor-bundle.tar.gz` (or pass `--bundle`), or build `lite`. |
| Antivirus flags the built exe | Common false positive for PyInstaller. Compare with `SHA256SUMS.txt`, or run from source. |

**Using the app**

| Message / symptom | Cause and fix |
|---|---|
| Stuck at 0-10%, never connects | Tor is probably blocked. Use **Snowflake** / **WebTunnel** with bridge lines from bridges.torproject.org. Also check the **computer clock and time zone**: Tor refuses to work with a wrong clock. |
| `Address already in use` (port 9050) | Another Tor (a service, or a second TorGUI) uses it. Change the port in the app (e.g. 9052) and in your browser. Tor Browser uses 9150. |
| `lyrebird not found…` / `conjure-client not found…` | Tools not installed. Connect in Direct mode and let the app download them, press **Download tools via Tor**, or install by hand ([how](#-the-tools-tor-lyrebird-conjure-client-snowflake-client)). |
| `No obfs4 bridge lines yet…` | That mode's list is empty. Connect in Direct mode and press **Fetch bridges via Tor**, or paste / import lines. |
| Download of tools fails | If Tor is blocked, the app cannot download through it. Connect with a bridge first, or download the bundle in a browser, unpack it and press **Auto-detect**. `SHA-256 mismatch` = damaged or altered file; it is discarded - try again. |
| Ping / speed / exit buttons are greyed out | They only work while Tor is connected. |
| Firefox ignores the Windows proxy | Firefox → Settings → Network → *Use system proxy settings*, or set SOCKS `127.0.0.1:9050` and tick *Proxy DNS when using SOCKS v5*. |
| Windows proxy stayed on after a crash | Start the app again (it clears a proxy it set earlier) or press **Clear Windows proxy**. |
| Browser leaks DNS | The Windows system proxy cannot guarantee remote DNS. Safest: set SOCKS5 inside each app with *proxy DNS* enabled. |
| SmartScreen warning | The exe is unsigned. Compare its SHA-256 with `SHA256SUMS.txt`, then *More info → Run anyway*. |
| macOS "damaged" / "unidentified developer" | `xattr -dr com.apple.quarantine TorGUIPython-full.app`, then right-click → Open. |

Nothing here helps? Open an issue with the **Log** pane text, your OS and `python --version`.

---

## 🧭 Source code guide

### Repository layout

```
tor-gui-python/
├── tor_gui.py                 the whole application (about 1,800 lines)
├── tests/test_core.py         12 offline unit tests (unittest)
├── packaging/build.py         PyInstaller wrapper: lite / full builds
├── requirements-build.txt     pyinstaller (only needed to build executables)
├── bundle/                    put tor-bundle.tar.gz here for the full build (git-ignored)
├── docs/                      the website (GitHub Pages) and README images
├── .github/workflows/         ci.yml (tests), release.yml (builds + release)
├── LICENSE  THIRD_PARTY.md
```

### How `tor_gui.py` is organised

The file reads top to bottom: constants, helpers by topic, then the `App` class (the window).

| Section (approx. lines) | What is in it |
|---|---|
| **Constants** (1-110) | `APP_DIR` (`~/.tor-gui`), `MODES`, `BRIDGE_HELP`, `SPEED_URLS`, `DEFAULTS` (every config key), `APP_VERSION`, `app_dir()`, `bundled_archive()` |
| **Config** | `load_cfg()` merges `config.json` over `DEFAULTS` (so old files keep working), `save_cfg()` |
| **Binary detection** | `candidate_dirs()`, `near_dirs()`, `shallow_search()`, `find_binary()`, `autodetect()`, `find_pt_config()`, `find_geoip()` |
| **Bridges** | `parse_bridge_lines()`, `import_bridges_from_file()`, `merge_bridges()`, `extract_bridges()` (recursive search for `bridge_strings`), `bridge_addr()`, `tcp_latency()`, `rank_bridges()` |
| **torrc** | `build_torrc(cfg, control_port)` returns `(text, error)` for the chosen mode |
| **HTTP through Tor** | `socks5_open()` (SOCKS5 with the *host name* sent to the proxy), `open_tls()`, `https_request()`, `http_get_bytes()` |
| **Bridge service** | `fetch_bridges()` asks the Moat service for bridges for your country, falls back to default settings |
| **Tools / bundles** | `bundle_platform()`, `latest_bundle_version()`, `safe_extract()`, `installed_info()`, `install_bundle()`, `extract_bundled()` + `use_bundled_tor()` (full build), `download_tools()` |
| **Ping / speed** | `ping_via_tor()`, `speed_test()` |
| **Countries** | `COUNTRIES` (59), `country_label()`, `parse_country_codes()` |
| **Control port** | `TorControl` (cookie authentication, minimal protocol client), `apply_exit_live()`, `new_identity()`, `ip_country()`, `ping_with_country()` |
| **Windows proxy** | `win_proxy_read/write/set/clear/is_ours()` using `winreg` and WinINet notification |
| **`App(tk.Tk)`** | the window: `_build()` and three `_tab_*` methods, thread helper `run_bg()`, one handler per button, `start()` / `stop()`, `_reader()` / `_pump()` (tor output and UI events), `_on_connected()` |

### What happens when you press Start

1. `collect_cfg()` reads the form; `start()` saves it, picks a free control port (`free_port()`), calls `build_torrc()` and writes `~/.tor-gui/torrc`. A readable error (for example "lyrebird not found") is shown instead of starting a broken Tor.
2. `start()` launches `tor -f torrc` with `subprocess.Popen` (no console window on Windows). A reader thread (`_reader`) pushes each output line into a queue.
3. `_pump()` runs every 150 ms in the UI thread: it writes log lines, parses `Bootstrapped N%` into the progress bar and runs finished background jobs.
4. At 100% `_on_connected()` runs: re-apply the Windows proxy if it was set, **fetch bridges once** (Direct mode, through Tor) and **download missing tools once** (through Tor).
5. `stop()` terminates tor and clears the Windows proxy if "auto-clear" is on. Closing the window calls `_quit()` → `stop()`.

### Threading model

Tk is single-threaded. Anything slow runs in `run_bg(key, work, done)`: `work()` runs in a daemon thread; its result is posted to a queue (`post`) and `done(result, error)` is executed in the UI thread by `_pump`. A `busy` set stops double clicks, and `_refresh_net_buttons()` greys out buttons that need a live connection.

### The generated torrc

Always: `SocksPort`, `DataDirectory`, `ClientOnly 1`, `AvoidDiskWrites 1`, `Log notice stdout`; plus `ControlPort 127.0.0.1:<port>` with `CookieAuthentication 1`, `GeoIPFile`/`GeoIPv6File` (when found), `ExitNodes {de},{nl}` / `StrictNodes`, and the lean options. Modes:

| Mode | Lines added |
|---|---|
| direct | nothing |
| obfs4, webtunnel | `ClientTransportPlugin <mode> exec <lyrebird>` + `UseBridges 1` + `Bridge …` |
| snowflake | `ClientTransportPlugin snowflake exec <snowflake-client, or lyrebird if empty>` + bridges |
| conjure | `ClientTransportPlugin conjure exec <conjure-client> -registerURL <url>` + bridges |

### Config (`~/.tor-gui/config.json`)

`mode`, `socks_host`, `socks_port`, `tor`, `lyrebird`, `snowflake`, `conjure` (paths), `conjure_register_url`, `country` (for the bridge service), `auto_fetch`, `auto_tools`, `exit_countries`, `exit_strict`, `lean`, `proxy_autoclear`, `prev_proxy` (saved Windows proxy), `bridges` (transport → lines).

### Full vs lite

There is no separate code path: `bundled_archive()` looks for `tor-bundle.tar.gz` inside the PyInstaller bundle (`sys._MEIPASS`). If it exists the app is *full*: `extract_bundled()` unpacks it once (keyed by the archive's SHA-256, using the same safe extractor as downloads) and `use_bundled_tor()` points the config at it, unless you set your own working `tor`. If it does not exist the app is *lite* and relies on detection and downloading.

### Key design decisions

- **Standard library only.** The SOCKS5 client, TLS tunnelling, control-port client and Windows registry access are small and written out in the file, so there is nothing to install.
- **Host names go to the proxy.** `socks5_open()` sends the domain (address type 3), so DNS is resolved inside Tor, not on your computer.
- **Download safety.** SHA-256 compare against `sha256sums-signed-build.txt` (a hash check, *not* a GPG check; the release pipeline does the GPG check). `safe_extract()` rejects absolute paths and `..`, and skips anything that is not a plain file or directory.
- **No separate Snowflake file.** Modern bundles put Snowflake into lyrebird, so the torrc falls back to lyrebird when `snowflake` is empty.
- **Windows proxy.** Registry values `ProxyEnable`, `ProxyServer` (`socks=127.0.0.1:9050`), `ProxyOverride`; the previous values are saved in the config and restored.

### Add a new connection mode

1. Add it to `MODES`, `BRIDGE_HELP` (and `DEFAULTS["bridges"]` follows automatically from `KNOWN_TRANSPORTS`).
2. Add a branch in `build_torrc()` with its `ClientTransportPlugin` line.
3. If it needs a new program, add a path key in `DEFAULTS`, `autodetect()` and the Tools tab.
4. Add a test in `tests/test_core.py`.

### Tests

```bash
python -m unittest discover -s tests -v
```
They cover parsing (countries, bridge lines, nested bridge JSON), the torrc for each mode and its error messages, the unsafe-archive check, and the full-build logic with a fake bundle (unpack once, re-unpack when changed, a user's own tor wins, lite when no bundle). They need tkinter importable, nothing else; no network and no Tor.

---

## 🚢 Releasing

`.github/workflows/release.yml` (tag `v*`, or run it by hand):

1. **tor-bundles** - downloads the official Expert Bundles for Windows x64, Linux x64, macOS arm64 and macOS x64, verifies the **GPG signature** of `sha256sums-signed-build.txt`, then the **SHA-256** of each bundle. Fails on any mismatch.
2. **build** (Windows, Linux, macOS arm64, macOS Intel runners) - runs the tests (Linux), builds **lite**, then **full** with the verified bundle, using `packaging/build.py`.
3. **publish** - writes `SHA256SUMS.txt` and release notes naming the embedded Tor version, and attaches everything to the GitHub release.

To release: change `APP_VERSION` in `tor_gui.py`, commit, then `git tag v1.0.0` and `git push --tags` (the workflow refuses a tag that does not match `APP_VERSION`). Keep the embedded Tor current: an outdated Tor is a security risk. Check the signing-key fingerprint in the workflow against the Tor Project's signature-verification page.

The website is the `docs/` folder: *Settings → Pages → Deploy from a branch → `main` / `docs`*.

---

## 🔒 Security notes

- TorGUI is a **proxy launcher**, not a VPN: only programs that use the SOCKS5 proxy go through Tor. For strong anonymity use the Tor Browser.
- A fixed exit country makes you easier to recognise. Leave it on *Any* unless you need it.
- The control port listens on `127.0.0.1` only and needs the cookie file.
- Downloads are SHA-256 checked; archive extraction rejects path traversal.
- Report security problems privately through GitHub's *Security → Report a vulnerability*.

## 📄 License

[MIT](LICENSE) © 2026 nissay87.

Tor, lyrebird, conjure-client and the GeoIP data are separate projects with their own licences - see [THIRD_PARTY.md](THIRD_PARTY.md).
TorGUI is not affiliated with or endorsed by the Tor Project.

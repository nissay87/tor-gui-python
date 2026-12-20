# Third-party software

TorGUIPython itself is MIT-licensed (see `LICENSE`). It does **not** modify Tor.

The **full** builds embed, and the **lite** builds download on demand, the official
**Tor Expert Bundle** from the Tor Project. That bundle contains separately licensed programs:

| Program | Project | Licence |
|---|---|---|
| `tor` | The Tor Project | BSD-3-Clause |
| `lyrebird` (obfs4, WebTunnel, Snowflake client) | The Tor Project | BSD-3-Clause / GPL-3.0 components, see the bundle |
| `conjure-client` | Refraction Networking | Apache-2.0 |
| `geoip`, `geoip6` | The Tor Project / MaxMind-derived data | see the bundle |

Each program ships its own licence files inside the bundle (`tor/` and `data/` folders).
If you redistribute the full build, keep them with it. Check the exact terms in the bundle
you ship — they are the authority, not this table.

TorGUIPython uses only the Python standard library (tkinter included). Executables built with PyInstaller also contain the Python runtime (PSF licence) and the PyInstaller bootloader (GPL-2.0 with a special exception that allows distributing the built app under any licence).

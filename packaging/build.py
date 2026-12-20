#!/usr/bin/env python3
"""Build TorGUIPython executables with PyInstaller.

    python packaging/build.py lite
    python packaging/build.py full --bundle bundle/tor-bundle.tar.gz
    python packaging/build.py full --bundle ... --label windows-x64     # release-style file name

lite  = no Tor inside
full  = the official Tor Expert Bundle (tor-bundle.tar.gz) is embedded in the executable

Result: dist/TorGUIPython-<variant>[-<label>].<exe | tar.gz | zip>
Needs:  pip install -r requirements-build.txt   (and tkinter in your Python)
"""
import argparse
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variant", choices=["lite", "full"])
    ap.add_argument("--bundle", default=str(ROOT / "bundle" / "tor-bundle.tar.gz"),
                    help="Tor Expert Bundle .tar.gz for this system (full build only)")
    ap.add_argument("--label", default="", help="suffix for the file name, e.g. windows-x64")
    a = ap.parse_args()

    name = f"TorGUIPython-{a.variant}"
    raw = ROOT / "dist" / "raw"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
           "--name", name, "--distpath", str(raw), "--workpath", str(ROOT / "build" / "pyi"),
           "--specpath", str(ROOT / "build")]
    mac = sys.platform == "darwin"
    cmd.append("--onedir" if mac else "--onefile")      # macOS: a .app folder
    if a.variant == "full":
        bundle = Path(a.bundle)
        if not bundle.is_file():
            sys.exit(f"full build needs the Tor Expert Bundle at {bundle}\n"
                     "Download tor-expert-bundle-<os>-<arch>-<version>.tar.gz from "
                     "https://dist.torproject.org/torbrowser/<version>/, verify it against "
                     "sha256sums-signed-build.txt and save it there (or pass --bundle).")
        cmd += ["--add-data", f"{bundle}{os.pathsep}."]
    cmd.append(str(ROOT / "tor_gui.py"))
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)

    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    final = f"{name}-{a.label}" if a.label else name
    if os.name == "nt":
        dst = out / f"{final}.exe"
        shutil.copy2(raw / f"{name}.exe", dst)
    elif mac:
        dst = out / f"{final}.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(raw / f"{name}.app"), str(dst)], check=True)
    else:
        dst = out / f"{final}.tar.gz"
        exe = raw / name
        with tarfile.open(dst, "w:gz") as tf:          # tar keeps the executable bit
            tf.add(exe, arcname=name)
    print("built:", dst, f"({dst.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()

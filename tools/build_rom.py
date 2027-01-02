#!/usr/bin/env python3
"""
One-click reproducible Traditional Chinese ROM builder for
SEGA SATURN《三國志孔明傳》(Japan, T-7629G V1.000).

Automatically handles:
  1. Compiling tools/ecc_mode1.c (ECMA-130 Mode 1 ECC/EDC encoder & verifier)
  2. Fetching the open-source WenQuanYi Bitmap Song 15px font (GPL-2.0 + Font Exception)
     with SHA-256 verification if assets/fonts/WenQuanYi_Bitmap_Song_15px.ttf is missing
  3. Unpacking core game files from your legally dumped Japanese Redump BIN/CUE
  4. Extracting pointer/script metadata into data/extracted/ if not yet extracted
  5. Compiling the 2,836-glyph dual-bank font, applying SH-2 hooks & GRP/NL.BIN graphics,
     repacking all 16 binaries/scripts, rebuilding dist/Koumeiden_TC.cue + .bin,
     and verifying all 213,681 Mode 1 sectors (0 ECC mismatches).

Usage:
  python3 tools/build_rom.py --orig-dir "/path/to/Sangokushi Koumeiden (Japan)"
  KOUMEIDEN_ORIG_DIR="/path/to/disc" python3 tools/build_rom.py
  python3 tools/build_rom.py --skip-iso   # Build build/patched_core/ only
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import extract_all
from iso_tool import unpack_core_files
from repack_all import build_localized_rom

ECC_SRC = ROOT / "tools/ecc_mode1.c"
ECC_BIN = ROOT / "tools/ecc_mode1"
FONT_PATH = ROOT / "assets/fonts/WenQuanYi_Bitmap_Song_15px.ttf"
FONT_URL = (
    "https://github.com/AmusementClub/WenQuanYi-Bitmap-Song-TTF/releases/download/"
    "v1.0.0-RC1-Build1/WenQuanYi.Bitmap.Song.15px.ttf"
)
FONT_SHA256 = "f6cee919184896fbcb2dd9ca3f9ec51e697665c56215d13941d5837c4c12c42d"


def ensure_ecc_binary():
    if not ECC_BIN.exists() or ECC_SRC.stat().st_mtime > ECC_BIN.stat().st_mtime:
        cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
        if not cc:
            raise RuntimeError("No C compiler (clang/gcc/cc) found to compile tools/ecc_mode1.c")
        print(f"Compiling {ECC_SRC.name} -> {ECC_BIN.name} using {cc}...")
        subprocess.run([cc, "-O3", "-Wall", str(ECC_SRC), "-o", str(ECC_BIN)], check=True)


def ensure_font():
    if FONT_PATH.exists():
        return
    FONT_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading open-source WenQuanYi Bitmap Song 15px font...\n  {FONT_URL}")
    tmp = FONT_PATH.with_suffix(".tmp")
    urllib.request.urlretrieve(FONT_URL, tmp)
    got = hashlib.sha256(tmp.read_bytes()).hexdigest()
    if got != FONT_SHA256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Font SHA-256 mismatch! expected {FONT_SHA256}, got {got}")
    tmp.replace(FONT_PATH)
    print(f"Verified WenQuanYi 15px font (SHA-256: {got[:16]}...)")


def ensure_extracted(orig_dir: Path = None):
    orig_core = ROOT / "build/orig_core"
    if not (orig_core / "AP_MAIN.PRG").exists():
        print("Unpacking core game files from original Japanese disc...")
        unpack_core_files(orig_core, orig_dir=orig_dir)
    ext_dir = ROOT / "data/extracted"
    if not (ext_dir / "snr5.json").exists() or not (ext_dir / "ap_main_rodata.json").exists() or not (ext_dir / "hexz_battles.json").exists():
        print("Extracting pointer & script metadata into data/extracted/...")
        extract_all.main()


def main():
    ap = argparse.ArgumentParser(description="Build Sega Saturn《三國志孔明傳》Traditional Chinese BIN/CUE")
    ap.add_argument("--name", default=None, help="Output base name under dist/ (default: Koumeiden_TC or Koumeiden_TC_<profile>)")
    ap.add_argument("--profile", default="vanilla", help="Build profile: vanilla (pure TC) | bugfix (TC + ROM bug fixes) | enhanced (bugfix + New Game Mod Menu + 6 Step 2 modules)")
    ap.add_argument("--mod", action="append", default=[], help="Additional modular patch(es) to enable")
    ap.add_argument("--orig-dir", type=Path, default=None, help="Directory with original JP Track 1/2 BIN files")
    ap.add_argument("--skip-iso", action="store_true", help="Only build build/patched_core/, skip 502MB ISO rebuild")
    ap.add_argument("--no-ecc-verify", action="store_true", help="Skip final Mode 1 ECC sector verification")
    args = ap.parse_args()

    out_name = args.name or ("Koumeiden_TC" if (args.profile == "vanilla" and not args.mod) else f"Koumeiden_TC_{args.profile}")

    ensure_ecc_binary()
    ensure_font()
    ensure_extracted(orig_dir=args.orig_dir)
    cue = build_localized_rom(
        out_name,
        out_dir=ROOT / "dist",
        skip_iso=args.skip_iso,
        orig_dir=args.orig_dir,
        profile=args.profile,
        extra_mods=args.mod,
    )
    if cue and not args.no_ecc_verify:
        t1 = cue.parent / f"{out_name} (Track 1).bin"
        print(f"\nRunning ECMA-130 Mode 1 ECC verification on {t1.name}...")
        subprocess.run([str(ECC_BIN), "verify", str(t1)], check=True)
        print(f"\nSUCCESS: Ready-to-play Traditional Chinese Saturn disc ({args.profile}): {cue}")


if __name__ == "__main__":
    main()

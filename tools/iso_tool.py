#!/usr/bin/env python3
"""
Lossless Sega Saturn ISO9660 + BIN/CUE unpacker and streaming rebuilder for
《三国志孔明传》(T-7629G V1.000).

Design:
- Strictly READ-ONLY on the original disc directory.
- Preserves IP.BIN (LBA 0..15), PVD (16), VDST (17), Path Tables (18..19), and
  exact directory sector structure (20..26).
- Rebuilds all 139 data files in original LBA order, substituting any overridden
  files while streaming untouched CPK/audio/graphic files directly from the
  original Track 1.bin, recomputing every file's (LBA, size), CDDA1 LBA
  (data_end_lba + 300), and PVD Volume Space Size (cdda1_lba + 1500).
- Pipes 2048B sectors directly into tools/ecc_mode1 to emit ECMA-130 Mode 1
  2352B sectors + 150-sector postgap, copies Track 2.bin, and writes .cue.
"""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORIG_DIR = Path(os.environ.get("KOUMEIDEN_ORIG_DIR", ROOT / "orig_disc"))
ECC_BIN  = Path(__file__).resolve().parent / "ecc_mode1"


def find_orig_tracks(orig_dir: Path = None):
    """Locate original Redump Track 1 & Track 2 BIN files inside orig_dir."""
    d = Path(orig_dir) if orig_dir is not None else ORIG_DIR
    if not d.exists():
        raise FileNotFoundError(
            f"Original Japanese disc directory not found: {d}\n"
            "Pass --orig-dir <path> or set KOUMEIDEN_ORIG_DIR to your legally dumped\n"
            "Redump BIN/CUE folder containing Track 1.bin and Track 2.bin."
        )
    t1s = sorted(d.glob("*Track 1*.bin"))
    t2s = sorted(d.glob("*Track 2*.bin"))
    if not t1s or not t2s:
        raise FileNotFoundError(
            f"Could not find Track 1 / Track 2 .bin files inside: {d}\n"
            "Expected Redump BIN/CUE files matching '*Track 1*.bin' and '*Track 2*.bin'."
        )
    return t1s[0], t2s[0]


def read_sector(f, lba: int) -> bytes:
    f.seek(lba * 2352 + 16)
    return f.read(2048)


def parse_dir_records(sec: bytes):
    """Return list of (offset, rec_len, lba, size, flags, clean_name)."""
    out = []
    pos = 0
    while pos < 2048:
        rl = sec[pos]
        if rl == 0:
            break
        lba = struct.unpack("<I", sec[pos + 2 : pos + 6])[0]
        size = struct.unpack("<I", sec[pos + 10 : pos + 14])[0]
        flags = sec[pos + 25]
        nlen = sec[pos + 32]
        raw_name = sec[pos + 33 : pos + 33 + nlen]
        if raw_name in (b"\x00", b"\x01"):
            name = raw_name.decode("latin1")
        else:
            name = raw_name.decode("ascii").split(";")[0]
        out.append((pos, rl, lba, size, flags, name))
        pos += rl
    return out


def scan_disc(t1_path: Path):
    """Scan original Track 1.bin -> (sys_sectors[0..26], file_entries_by_lba, dir_map)."""
    with open(t1_path, "rb") as f:
        sys_secs = [bytearray(read_sector(f, lba)) for lba in range(27)]

    # Walk directory tree starting at root LBA 20
    dir_queue = [(20, "")]
    files = []  # (orig_lba, orig_size, path, dir_lba, rec_offset)
    cdda_entry = None
    while dir_queue:
        dlba, prefix = dir_queue.pop(0)
        for off, rl, flba, fsz, flags, name in parse_dir_records(bytes(sys_secs[dlba])):
            if name in ("\x00", "\x01"):
                continue
            full = f"{prefix}{name}"
            if flags & 2:
                dir_queue.append((flba, full + "/"))
            elif full == "CDDA1":
                cdda_entry = (flba, fsz, full, dlba, off)
            else:
                files.append((flba, fsz, full, dlba, off))

    files.sort(key=lambda x: x[0])
    return sys_secs, files, cdda_entry


def patch_dir_entry(sec: bytearray, rec_off: int, new_lba: int, new_size: int):
    struct.pack_into("<I", sec, rec_off + 2, new_lba)
    struct.pack_into(">I", sec, rec_off + 6, new_lba)
    struct.pack_into("<I", sec, rec_off + 10, new_size)
    struct.pack_into(">I", sec, rec_off + 14, new_size)


def rebuild_disc(
    overrides: dict,
    out_dir: Path,
    base_name: str,
    orig_t1: Path = None,
    orig_t2: Path = None,
    ip_title: str = None,
    orig_dir: Path = None,
):
    """
    Build a complete Sega Saturn BIN/CUE image.
      overrides: dict mapping disc-relative uppercase path (e.g. 'AP_MAIN.PRG', 'SNR/SNR0M.E2')
                 -> Path or bytes.
    Returns (cue_path, t1_path, t2_path, manifest_dict).
    """
    if orig_t1 is None or orig_t2 is None:
        dt1, dt2 = find_orig_tracks(orig_dir)
        orig_t1 = orig_t1 or dt1
        orig_t2 = orig_t2 or dt2
    norm_ov = {}
    for k, v in overrides.items():
        nk = k.replace("\\", "/").lstrip("/").upper()
        norm_ov[nk] = v.read_bytes() if isinstance(v, Path) else bytes(v)

    sys_secs, files, cdda = scan_disc(orig_t1)
    assert cdda is not None, "CDDA1 entry not found in root directory"
    known_paths = {x[2].upper() for x in files}
    unknown = set(norm_ov.keys()) - known_paths
    if unknown:
        raise ValueError(f"Unknown disc paths in overrides: {sorted(unknown)}")

    # Optional IP.BIN header title tweak (strictly ASCII 112B @ 0x60..0xD0; default untouched)
    if ip_title is not None:
        raw_t = ip_title.encode("ascii")[:112].ljust(112, b" ")
        sys_secs[0][0x60:0xD0] = raw_t

    # Compute exact new LBA layout starting from LBA 27 (first file in original disc)
    cur_lba = files[0][0]
    assert cur_lba == 27, f"Expected first data LBA 27, got {cur_lba}"
    layout = []
    for orig_lba, orig_sz, path, dlba, roff in files:
        key = path.upper()
        if key in norm_ov:
            data = norm_ov[key]
            new_sz = len(data)
            src = ("mem", data)
        else:
            new_sz = orig_sz
            src = ("disc", orig_lba, orig_sz)
        n_sec = (new_sz + 2047) // 2048
        patch_dir_entry(sys_secs[dlba], roff, cur_lba, new_sz)
        layout.append((path, cur_lba, new_sz, n_sec, src))
        cur_lba += n_sec

    data_end_lba = cur_lba
    postgap = 150
    t1_total_sectors = data_end_lba + postgap
    # Track 2 pregap is 150 sectors (00:02:00), Track 2 audio is 1500 sectors
    cdda_lba = t1_total_sectors + 150
    cdda_sz = cdda[1]
    cdda_sectors = (cdda_sz + 2047) // 2048
    patch_dir_entry(sys_secs[cdda[3]], cdda[4], cdda_lba, cdda_sz)

    # Update PVD Volume Space Size (LBA 16, offset 80 <I and 84 >I)
    vol_space = cdda_lba + cdda_sectors
    struct.pack_into("<I", sys_secs[16], 80, vol_space)
    struct.pack_into(">I", sys_secs[16], 84, vol_space)

    out_dir.mkdir(parents=True, exist_ok=True)
    t1_name = f"{base_name} (Track 1).bin"
    t2_name = f"{base_name} (Track 2).bin"
    out_t1 = out_dir / t1_name
    out_t2 = out_dir / t2_name
    out_cue = out_dir / f"{base_name}.cue"

    # Stream 2048B sectors directly into ecc_mode1
    proc = subprocess.Popen(
        [str(ECC_BIN), "encode", "-", str(out_t1), str(postgap)],
        stdin=subprocess.PIPE,
    )
    try:
        # 1. System sectors 0..26
        for s in sys_secs:
            proc.stdin.write(s)

        # 2. Data files in LBA order
        with open(orig_t1, "rb") as fin:
            for path, new_lba, new_sz, n_sec, src in layout:
                if src[0] == "mem":
                    data = src[1]
                    proc.stdin.write(data)
                    pad = n_sec * 2048 - len(data)
                    if pad:
                        proc.stdin.write(b"\x00" * pad)
                else:
                    _, olba, osz = src
                    # Stream in 256-sector (512KB) chunks for speed
                    rem = n_sec
                    clba = olba
                    while rem > 0:
                        batch = min(rem, 256)
                        fin.seek(clba * 2352)
                        raw_chunk = fin.read(batch * 2352)
                        # Extract 2048B user data from each 2352B sector
                        out_chunk = bytearray(batch * 2048)
                        mv_in = memoryview(raw_chunk)
                        mv_out = memoryview(out_chunk)
                        for i in range(batch):
                            mv_out[i * 2048 : (i + 1) * 2048] = mv_in[i * 2352 + 16 : i * 2352 + 2064]
                        proc.stdin.write(out_chunk)
                        clba += batch
                        rem -= batch
        proc.stdin.close()
    except Exception:
        proc.kill()
        proc.wait()
        raise

    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ecc_mode1 failed with exit code {rc}")

    # Copy Track 2.bin if missing or size differs
    if not out_t2.exists() or out_t2.stat().st_size != orig_t2.stat().st_size:
        shutil.copy2(orig_t2, out_t2)

    cue_text = (
        "CATALOG 0000000000000\r\n"
        f'FILE "{t1_name}" BINARY\r\n'
        "  TRACK 01 MODE1/2352\r\n"
        "    INDEX 01 00:00:00\r\n"
        f'FILE "{t2_name}" BINARY\r\n'
        "  TRACK 02 AUDIO\r\n"
        "    INDEX 00 00:00:00\r\n"
        "    INDEX 01 00:02:00\r\n"
    )
    out_cue.write_bytes(cue_text.encode("ascii"))

    manifest = {
        "data_end_lba": data_end_lba,
        "track1_sectors": t1_total_sectors,
        "cdda1_lba": cdda_lba,
        "vol_space": vol_space,
        "overridden": sorted(norm_ov.keys()),
    }
    return out_cue, out_t1, out_t2, manifest


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def unpack_core_files(out_dir: Path, orig_dir: Path = None):
    """Unpack non-CPK/non-BGM core files (PRG/SNR/GRP/HEX/TXT) from original Track 1.bin."""
    orig_t1, _ = find_orig_tracks(orig_dir)
    _, files, _ = scan_disc(orig_t1)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(orig_t1, "rb") as fin:
        cnt = 0
        for olba, osz, path, _, _ in files:
            if path.startswith(("MOVIE1/", "MOVIE2/", "SOUND/")):
                continue
            out = bytearray()
            n_sec = (osz + 2047) // 2048
            for i in range(n_sec):
                out.extend(read_sector(fin, olba + i))
            dst = out_dir / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(bytes(out[:osz]))
            cnt += 1
    print(f"Unpacked {cnt} core files from {orig_t1.name} to {out_dir}")
    return cnt


def main():
    ap = argparse.ArgumentParser(description="Saturn Koumeiden ISO9660 + BIN/CUE tool")
    ap.add_argument("--orig-dir", type=Path, default=None, help="Directory with original JP Track 1/2 BIN files")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify-roundtrip", help="Rebuild untouched disc and verify 100% SHA-256 identity")
    p_unp = sub.add_parser("unpack-core", help="Unpack non-CPK core files (PRG/SNR/GRP/HEX/TXT) to target dir")
    p_unp.add_argument("out_dir", type=Path)
    args = ap.parse_args()

    if args.cmd == "verify-roundtrip":
        orig_t1, orig_t2 = find_orig_tracks(args.orig_dir)
        tmp_dir = ROOT / "build/_roundtrip_test"
        cue, t1, t2, m = rebuild_disc({}, tmp_dir, "roundtrip_verify", orig_t1=orig_t1, orig_t2=orig_t2)
        h_orig = sha256_file(orig_t1)
        h_new = sha256_file(t1)
        print("Manifest:", m)
        print(f"Orig Track 1 SHA-256: {h_orig}")
        print(f"New  Track 1 SHA-256: {h_new}")
        shutil.rmtree(tmp_dir)
        if h_orig != h_new:
            raise SystemExit("ROUND-TRIP MISMATCH!")
        print("PASS: 100.00% bit-for-bit identical across all 502,601,232 bytes!")
    elif args.cmd == "unpack-core":
        unpack_core_files(args.out_dir, orig_dir=args.orig_dir)


if __name__ == "__main__":
    main()

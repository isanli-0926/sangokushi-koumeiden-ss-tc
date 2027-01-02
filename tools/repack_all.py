#!/usr/bin/env python3
"""
Phase 1 Complete Engineering Repacker & ROM Builder for
Sega Saturn《三国志孔明传》(T-7629G V1.000).

Reads data/extracted/*.json + optional translation overlays in data/translations/*.json,
compiles the dynamic HYPixelXingKai15pxU.ttf + Koei-fallback Traditional Chinese font
into Bank 0 (reclaimed 0x0026C970..0x0027E9E8) + Bank 1 (Work RAM-L tail 0x002EB400+),
patches AP_MAIN.PRG (with SH-2 dual-bank hook + automatic string overflow relocation),
repacks SNR/BAKDATA.E2, SNR/DMES.E2, SNR/IP.E2, and all 6 pairs SNR/SNR0~5D/M.E2 with
exact 16-bit LE offset relocation, enforces all hardware & buffer safety invariants,
and optionally rebuilds a complete runnable Mode 1 BIN/CUE image.

Also supports `--verify-identity` mode (zero translation, original CP932/gaiji encoding)
to prove 100.00% bit-for-bit lossless round-trip across SNR0~5D/M, IP.E2, DMES.E2, BAKDATA.E2!
"""

import argparse
import hashlib
import json
import re
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_builder import (
    COMP_COUNT,
    COMP_START,
    FIXED_CODES,
    KOEI_GAIJI_UNI,
    ORIG_PRG,
    FontCompiler,
)
from iso_tool import rebuild_disc
from mods import ModContext, apply_mods, collect_mod_strings, resolve_mods
from patch_graphics import build_patched_nl
from sh2_patcher import APMainPatcher, PRG_BASE

ROOT = Path(__file__).resolve().parent.parent
ORIG_CORE = ROOT / "build/orig_core"
EXT_DIR = ROOT / "data/extracted"
TR_DIR = ROOT / "data/translations"
DIST_DIR = ROOT / "dist"

# Reverse gaiji map (Unicode -> 0xF0xx Saturn gaiji code) for identity round-trip
UNI_TO_F0_GAIJI = {v: k for k, v in KOEI_GAIJI_UNI.items()}
PRINTF_RE = re.compile(r"%(?:[-+0# ]*\d*(?:\.\d+)?(?:l|h)?[duxXsSc%])")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_overlay(name: str) -> dict:
    p = TR_DIR / name
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def check_printf_tokens(jp: str, tc: str, label: str):
    a = PRINTF_RE.findall(jp)
    b = PRINTF_RE.findall(tc)
    if a != b:
        raise ValueError(f"[{label}] printf specifiers changed! orig={a} vs tc={b} | {tc!r}")


def encode_orig_sjis(text: str) -> bytes:
    """Identity encoder for --verify-identity (original CP932 + 0xF0xx gaiji)."""
    out = bytearray()
    for ch in text:
        oc = ord(ch)
        if oc < 0x80:
            out.append(oc)
        elif ch in UNI_TO_F0_GAIJI:
            c = UNI_TO_F0_GAIJI[ch]
            out.append((c >> 8) & 0xFF)
            out.append(c & 0xFF)
        else:
            out.extend(ch.encode("cp932"))
    return bytes(out)


def encode_orig_snr(text: str) -> bytes:
    """Identity encoder for SNR*M.E2 --verify-identity."""
    p_rev = {"、": 0x73, "。": 0x74, "？": 0x75, "！": 0x76}
    out = bytearray()
    for ch in text:
        oc = ord(ch)
        if oc < 0x20:
            out.append(oc)
        elif ch in p_rev:
            out.append(p_rev[ch])
        elif ch in UNI_TO_F0_GAIJI:
            c = UNI_TO_F0_GAIJI[ch]
            out.append((c >> 8) & 0xFF)
            out.append(c & 0xFF)
        else:
            b = ch.encode("cp932")
            if len(b) == 2:
                c = (b[0] << 8) | b[1]
                if 0x829F <= c <= 0x82F1:
                    out.append(c - 0x827F)
                else:
                    out.extend(b)
            else:
                out.extend(b)
    return bytes(out)


def repack_snr_pair(snr_data: dict, orig_d: bytes, tr_map: dict, encode_fn, verify_newlines=True):
    """Repack SNR{n}M.E2 and relocate all 16-bit LE offsets in SNR{n}D.E2."""
    d_buf = bytearray(orig_d)
    nb = len(snr_data["blocks"])
    header_size = nb * 2

    block_blobs = []
    block_starts = []
    cur_file_off = header_size
    max_blk_rec = 0

    for blk in snr_data["blocks"]:
        if cur_file_off > 0xFFFF:
            raise OverflowError(
                f"SNR{snr_data['snr']}M block {blk['block']} start 0x{cur_file_off:X} > 0xFFFF!"
            )
        block_starts.append(cur_file_off)
        m_blk = bytearray()

        for rec in blk["records"]:
            new_off = len(m_blk)
            if new_off > 0xFFFF:
                raise OverflowError(
                    f"SNR{snr_data['snr']}M blk {blk['block']} rec {rec['id']} offset 0x{new_off:X} > 0xFFFF!"
                )
            # Patch every opcode reference site in SNR{n}D.E2!
            for d_off in rec["d_patch_offs"]:
                struct.pack_into("<H", d_buf, d_off, new_off)

            op_val = int(rec["opcode"], 16)
            if op_val == 0x00:
                rec_start = len(m_blk)
                for line in rec["lines"]:
                    lid = f"{rec['id']}_l{line['line_idx']}"
                    txt = tr_map.get(lid, line["jp"])
                    if verify_newlines and "\r" in txt:
                        txt = txt.replace("\r\n", "\n").replace("\r", "\n")
                    enc = encode_fn(txt)
                    if len(enc) > 1020:
                        raise ValueError(f"{lid}: encoded line {len(enc)} B > 1020 B")
                    m_blk.extend(struct.pack("<H", line["speaker_id"]))
                    m_blk.extend(enc)
                    m_blk.append(0x00)
                m_blk.extend(b"\xFF\xFF")
                rec_sz = len(m_blk) - rec_start
                if rec_sz > max_blk_rec:
                    max_blk_rec = rec_sz
                if rec_sz > 1024:
                    raise ValueError(
                        f"SNR{snr_data['snr']}M {rec['id']}: Op 0x00 block compressed size {rec_sz} B > 1024 B read limit!"
                    )
            else:
                txt = tr_map.get(rec["id"], rec["jp"])
                if verify_newlines and op_val in (0x08, 0x25, 0x30):
                    # Normalize lone \n -> \r\n for narration/choice/objective if original used \r\n
                    if "\r\n" in rec["jp"] and "\n" in txt and "\r\n" not in txt:
                        txt = txt.replace("\n", "\r\n")
                enc = encode_fn(txt)
                # Decompressed length estimate (conservative upper bound: 2 * len(enc))
                if op_val == 0x30 and len(enc) * 2 > 384:
                    # Compute exact decompressed length
                    decomp_len = sum(1 if b < 0x20 else (2 if b < 0x77 else 1) for b in enc)
                    if decomp_len > 384:
                        raise ValueError(f"{rec['id']}: Op 0x30 decompressed len {decomp_len} > 384 B!")
                if len(enc) >= 1024:
                    raise ValueError(f"{rec['id']}: compressed len {len(enc)} >= 1024 B!")
                m_blk.extend(enc)
                m_blk.append(0x00)

        block_blobs.append(bytes(m_blk))
        cur_file_off += len(m_blk)

    m_out = bytearray(struct.pack(f"<{nb}H", *block_starts))
    for blob in block_blobs:
        m_out.extend(blob)
    return bytes(d_buf), bytes(m_out), {
        "blocks": nb,
        "last_blk_start": f"0x{block_starts[-1]:04X}",
        "total_bytes": len(m_out),
        "max_op00_bytes": max_blk_rec,
    }


def repack_ip_e2(ip_data: list, orig_ip: bytes, tr_map: dict, encode_fn):
    nb = len(ip_data)
    fo = struct.unpack("<H", orig_ip[:2])[0]
    orig_offs = list(struct.unpack(f"<{nb}H", orig_ip[:fo])) + [len(orig_ip)]

    new_blocks = []
    block_starts = []
    cur = nb * 2
    for bi, blk_meta in enumerate(ip_data):
        if cur > 0xFFFF:
            raise OverflowError(f"IP.E2 block {bi} start 0x{cur:X} > 0xFFFF")
        block_starts.append(cur)
        orig_blk = orig_ip[orig_offs[bi] : orig_offs[bi + 1]]
        tbase = blk_meta["tbase"]
        hdr = bytearray(orig_blk[:tbase])
        tbuf = bytearray()
        for ent in blk_meta["entries"]:
            new_so = len(tbuf)
            if new_so > 0xFFFF:
                raise OverflowError(f"IP.E2 blk{bi} {ent['id']} str_off > 0xFFFF")
            struct.pack_into("<H", hdr, ent["tbl2_off"] + 2, new_so)
            txt = tr_map.get(ent["id"], ent["jp"])
            tbuf.extend(encode_fn(txt))
            tbuf.append(0x00)
        blob = bytes(hdr) + bytes(tbuf)
        new_blocks.append(blob)
        cur += len(blob)

    out = bytearray(struct.pack(f"<{nb}H", *block_starts))
    for b in new_blocks:
        out.extend(b)
    return bytes(out)


def repack_dmes(dmes_data: list, tr_map: dict, encode_fn, fw_space_bytes: bytes):
    out = bytearray()
    for rec in dmes_data:
        key = str(rec["officer_id"])
        txt = tr_map.get(key, rec["jp"])
        enc = encode_fn(txt)
        # CRITICAL: AP_MAIN.PRG 0x0021CA40 skips entries with `add #2, r4` until *r4 == 0x0A!
        # Body MUST be strictly EVEN byte length and NEVER have 0x73 at an even offset!
        if len(enc) % 2 != 0:
            enc = enc + b" "  # pad 1 ASCII space to force even byte length
        for i in range(0, len(enc), 2):
            if enc[i] == 0x73:
                raise ValueError(f"DMES officer {key}: forbidden lead byte 0x73 at even offset {i} in {txt!r}")
        if len(enc) > 240:
            raise ValueError(f"DMES officer {key}: encoded len {len(enc)} > 240 B")
        out.append(rec["officer_id"])
        out.extend(enc)
        out.append(0x0A)
    out.extend(b"\xFF\x0A")
    return bytes(out)


def repack_bakdata(orig_bak: bytes, npcs_data: list, items_data: list, tr_npcs: dict, tr_items: dict, encode_fn):
    buf = bytearray(orig_bak)
    for ent in npcs_data:
        key = str(ent["id"])
        if key not in tr_npcs:
            continue
        txt = tr_npcs[key]
        enc = encode_fn(txt)
        if len(enc) > 8:
            raise ValueError(f"BAKDATA NPC {key} {txt!r}: {len(enc)} B > 8 B max")
        off = ent["id"] * 9
        buf[off : off + 8] = enc.ljust(8, b"\x00")
    for ent in items_data:
        key = str(ent["id"])
        if key not in tr_items:
            continue
        txt = tr_items[key]
        enc = encode_fn(txt)
        if len(enc) > 10:
            raise ValueError(f"BAKDATA Item {key} {txt!r}: {len(enc)} B > 10 B max")
        off = 0x0900 + ent["id"] * 16
        buf[off : off + 11] = enc.ljust(11, b"\x00")
    return bytes(buf)


def verify_identity_roundtrip():
    """Prove 100.00% bit-for-bit lossless round-trip of SNR0~5D/M, IP.E2, DMES.E2, BAKDATA.E2."""
    for n in range(6):
        orig_d = (ORIG_CORE / f"SNR/SNR{n}D.E2").read_bytes()
        orig_m = (ORIG_CORE / f"SNR/SNR{n}M.E2").read_bytes()
        snr_data = load_json(EXT_DIR / f"snr{n}.json")
        new_d, new_m, stats = repack_snr_pair(snr_data, orig_d, {}, encode_orig_snr, verify_newlines=False)
        assert new_d == orig_d, f"SNR{n}D.E2 round-trip mismatch!"
        assert new_m == orig_m, f"SNR{n}M.E2 round-trip mismatch!"
        print(f"  PASS SNR{n}D/M.E2 bit-for-bit identical ({stats})")

    orig_ip = (ORIG_CORE / "SNR/IP.E2").read_bytes()
    new_ip = repack_ip_e2(load_json(EXT_DIR / "ip_e2.json"), orig_ip, {}, encode_orig_sjis)
    assert new_ip == orig_ip, "IP.E2 round-trip mismatch!"
    print(f"  PASS IP.E2 bit-for-bit identical ({len(new_ip)} B)")

    orig_dmes = (ORIG_CORE / "SNR/DMES.E2").read_bytes()
    new_dmes = repack_dmes(load_json(EXT_DIR / "dmes.json"), {}, encode_orig_sjis, b"\x81\x40")
    assert new_dmes == orig_dmes, "DMES.E2 round-trip mismatch!"
    print(f"  PASS DMES.E2 bit-for-bit identical ({len(new_dmes)} B)")

    orig_bak = (ORIG_CORE / "SNR/BAKDATA.E2").read_bytes()
    new_bak = repack_bakdata(orig_bak, load_json(EXT_DIR / "bakdata_npcs.json"), load_json(EXT_DIR / "bakdata_items.json"), {}, {}, encode_orig_sjis)
    assert new_bak == orig_bak, "BAKDATA.E2 round-trip mismatch!"
    print(f"  PASS BAKDATA.E2 bit-for-bit identical ({len(new_bak)} B)")
    print("\nALL PHASE 1 REPACKER IDENTITY ROUND-TRIP TESTS PASSED 100.00%!")


def build_localized_rom(
    base_name: str,
    out_dir: Path = DIST_DIR,
    skip_iso: bool = False,
    orig_dir: Path = None,
    profile: str = "vanilla",
    extra_mods: list = None,
    mod_config: dict = None,
):
    """Full end-to-end localized ROM build reading data/extracted/ + data/translations/ + optional mods."""
    # Validate profile/mods upfront before spending time compiling fonts
    resolve_mods(profile=profile, extra_mods=extra_mods)
    ro_data = load_json(EXT_DIR / "ap_main_rodata.json")
    places_data = load_json(EXT_DIR / "ap_main_places.json")
    extra_data = load_json(EXT_DIR / "ap_main_extra.json")
    npcs_data = load_json(EXT_DIR / "bakdata_npcs.json")
    items_data = load_json(EXT_DIR / "bakdata_items.json")
    dmes_data = load_json(EXT_DIR / "dmes.json")
    ip_data = load_json(EXT_DIR / "ip_e2.json")
    hexz_data = load_json(EXT_DIR / "hexz_battles.json")
    snr_datas = [load_json(EXT_DIR / f"snr{n}.json") for n in range(6)]

    # Load all available translation overlays
    tr_ro = load_overlay("ap_main_rodata.json")
    tr_places = load_overlay("ap_main_places.json")
    tr_extra = load_overlay("ap_main_extra.json")
    tr_npcs = load_overlay("bakdata_npcs.json")
    tr_items = load_overlay("bakdata_items.json")
    tr_dmes = load_overlay("dmes.json")
    tr_ip = load_overlay("ip_e2.json")
    tr_hexz = load_overlay("hexz_battles.json")
    tr_snrs = [load_overlay(f"snr{n}.json") for n in range(6)]

    # Dedicated centered labels for shared strings that are left-aligned at one XREF and
    # centered inside a fixed-width box at another XREF:
    # - VA 0x0028B0D0: save-media menu row 1 ('カートリッジＲＡＭ', 18 cols)
    # - VA 0x0024609C: uninitialized backup popup line 3 ('（初期化されていません）', 24 cols @ X=8)
    CART_MENU_CENTERED = "　　　記憶卡　　　"
    UNINIT_POPUP_CENTERED = "     （尚未初始化）     "

    # 1. Gather ALL final characters & SNR*M frequencies so FontCompiler assigns top-83 to 1-byte compression!
    snr_freq = Counter()
    all_chars = set()

    def register_text(txt: str, is_snr: bool = False):
        for ch in txt:
            oc = ord(ch)
            if oc < 0x80:
                if is_snr and 0x20 <= oc <= 0x7E:
                    fw = "　" if ch == " " else chr(oc + 0xFEE0)
                    snr_freq[fw] += 1
                    all_chars.add(fw)
                continue
            if is_snr:
                snr_freq[ch] += 1
            all_chars.add(ch)

    for ent in ro_data["entries"]:
        if not ent["translatable"]:
            continue
        txt = tr_ro.get(ent["id"], ent["jp"])
        check_printf_tokens(ent["jp"], txt, ent["id"])
        register_text(txt)
    for ent in places_data:
        register_text(tr_places.get(str(ent["id"]), ent["jp"]))
    for ent in extra_data:
        register_text(tr_extra.get(ent["id"], ent["jp"]))
    for ent in npcs_data:
        register_text(tr_npcs.get(str(ent["id"]), ent["jp"]))
    for ent in items_data:
        register_text(tr_items.get(str(ent["id"]), ent["jp"]))
    for rec in dmes_data:
        register_text(tr_dmes.get(str(rec["officer_id"]), rec["jp"]))
    for blk in ip_data:
        for ent in blk["entries"]:
            register_text(tr_ip.get(ent["id"], ent["jp"]))
    for ent in hexz_data:
        register_text(tr_hexz.get(str(ent["id"]), ent["jp"]))
    register_text(CART_MENU_CENTERED)
    register_text(UNINIT_POPUP_CENTERED)
    for n, sd in enumerate(snr_datas):
        tm = tr_snrs[n]
        for blk in sd["blocks"]:
            for rec in blk["records"]:
                if "lines" in rec:
                    for line in rec["lines"]:
                        lid = f"{rec['id']}_l{line['line_idx']}"
                        register_text(tm.get(lid, line["jp"]), is_snr=True)
                else:
                    register_text(tm.get(rec["id"], rec["jp"]), is_snr=True)

    # Register any extra TC strings required by enabled Step 2 modular patches (empty for vanilla/bugfix!)
    for mod_txt in collect_mod_strings(profile=profile, extra_mods=extra_mods):
        register_text(mod_txt)

    # Ensure all non-SNR characters also appear in freq counter (with weight 1)
    total_freq = Counter(snr_freq)
    for ch in all_chars:
        if ch not in total_freq:
            total_freq[ch] = 1

    # 2. Compile Full-TC Dual-Bank Font (Bank 0 <= 2172 in reclaimed AP_MAIN + Bank 1 in Work RAM-L tail)
    fc = FontCompiler()
    bank0, bank1, charmap = fc.build_full_tc(total_freq)
    if fc.missing:
        raise ValueError(f"Missing font glyphs ({len(fc.missing)}): {''.join(fc.missing[:40])}")
    print(
        f"Compiled Full-TC Dual-Bank Font: {len(bank0)} (Bank 0) + {len(bank1)} (Bank 1) = "
        f"{len(bank0)+len(bank1)} glyphs | Koei fallbacks: {''.join(fc.fallbacks)}"
    )
    fc.save_charmap(ROOT / "build/full_tc_charmap.json")

    # 3. Patch AP_MAIN.PRG: install dual-bank font + SH-2 hook FIRST, then write strings (with tail overflow!)
    orig_prg = ORIG_PRG.read_bytes()
    patcher = APMainPatcher(orig_prg)
    font_info = patcher.install_fonts(bank0, bank1)
    patcher.install_op08_margin_hook()

    in_place_cnt = 0
    reloc_cnt = 0
    for ent in ro_data["entries"]:
        if not ent["translatable"]:
            continue
        txt = tr_ro.get(ent["id"], ent["jp"])
        # Always re-encode ALL translatable strings into our unified custom charmap!
        enc = fc.encode_prg_str(txt)

        if ent["role"] == "officer_name":
            if len(enc) > 6:
                raise ValueError(f"Officer name {ent['id']} {txt!r}: {len(enc)} B > 6 B hard limit!")
            padded = enc.ljust(7, b" ") + b"\x00"
            foff = int(ent["file_off"], 16)
            assert len(padded) - 1 <= ent["slot_max"], f"Officer name {ent['id']} slot_max {ent['slot_max']} < 7"
            patcher.write_at_va(PRG_BASE + foff, padded)
            in_place_cnt += 1
            continue

        foff = int(ent["file_off"], 16)
        if len(enc) <= ent["slot_max"]:
            patcher.write_at_va(PRG_BASE + foff, enc + b"\x00")
            in_place_cnt += 1
        else:
            # Relocate to Work RAM-L free tail and update ALL verified pointer sites!
            new_va = patcher.alloc_tail(enc + b"\x00", align=4)
            va_bytes = struct.pack(">I", new_va)
            for site in ent["ptr_sites"]:
                patcher.write_at_va(PRG_BASE + site["file_off"], va_bytes)
            reloc_cnt += 1

    # Places (128 x 11B inline @ 0x07AAE8)
    for ent in places_data:
        txt = tr_places.get(str(ent["id"]), ent["jp"])
        enc = fc.encode_prg_str(txt)
        if len(enc) > 8:
            raise ValueError(f"Place {ent['id']} {txt!r}: {len(enc)} B > 8 B max!")
        foff = int(ent["file_off"], 16)
        patcher.write_at_va(PRG_BASE + foff, enc.ljust(9, b"\x00"))

    # Extra standalone .data message @ 0x087270 + 8 missed .rodata strings
    for ent in extra_data:
        txt = tr_extra.get(ent["id"], ent["jp"])
        enc = fc.encode_prg_str(txt)
        if len(enc) > ent["max_bytes"]:
            raise ValueError(f"Extra {ent['id']}: {len(enc)} B > {ent['max_bytes']} B")
        foff = int(ent["file_off"], 16)
        patcher.write_at_va(PRG_BASE + foff, enc + b"\x00")

    # Center save-media menu row 1 (VA 0x0028B0D0) without adding padding to inline '記憶卡' strings
    cart_centered_va = patcher.alloc_tail(fc.encode_prg_str(CART_MENU_CENTERED) + b"\x00", align=4)
    patcher.write_at_va(0x0028B0D0, struct.pack(">I", cart_centered_va))
    # Center uninitialized popup line 3 (VA 0x0024609C) without indenting left-aligned ro_0645a8 at 0x00244AAC
    uninit_centered_va = patcher.alloc_tail(fc.encode_prg_str(UNINIT_POPUP_CENTERED) + b"\x00", align=4)
    patcher.write_at_va(0x0024609C, struct.pack(">I", uninit_centered_va))

    # 4. Repack DMES.E2 (and update hardcoded u16 size @ AP_MAIN 0x018AA6 if needed!)
    new_dmes = repack_dmes(dmes_data, tr_dmes, fc.encode_prg_str, fc.encode_prg_str("　"))
    if len(new_dmes) <= 2550:
        new_dmes = new_dmes + b"\x00" * (2550 - len(new_dmes))
    else:
        assert len(new_dmes) <= 0xFFFF
        patcher.write_at_va(PRG_BASE + 0x018AA6, struct.pack(">H", len(new_dmes)))
        print(f"  Updated AP_MAIN.PRG DMES.E2 size @ 0x018AA6 -> {len(new_dmes)} B")

    # 5. Repack BAKDATA.E2 (re-encode ALL 256 NPCs & 255 items into our custom font charmap!)
    orig_bak = (ORIG_CORE / "SNR/BAKDATA.E2").read_bytes()
    tr_npcs_all = {str(e["id"]): tr_npcs.get(str(e["id"]), e["jp"]) for e in npcs_data}
    tr_items_all = {str(e["id"]): tr_items.get(str(e["id"]), e["jp"]) for e in items_data}
    new_bak = repack_bakdata(orig_bak, npcs_data, items_data, tr_npcs_all, tr_items_all, fc.encode_prg_str)

    # 6. Repack SNR/IP.E2
    orig_ip = (ORIG_CORE / "SNR/IP.E2").read_bytes()
    new_ip = repack_ip_e2(ip_data, orig_ip, tr_ip, fc.encode_prg_str)

    # 6b. Patch HEX/HEXZ.BIN battle stage titles (50 CRLF-delimited lines @ 0x06239C..0x06263C, 672 B)
    orig_hexz = bytearray((ORIG_CORE / "HEX/HEXZ.BIN").read_bytes())
    hexz_s, hexz_e = 0x06239C, 0x06263C
    hexz_lines = [fc.encode_prg_str(tr_hexz.get(str(ent["id"]), ent["jp"])) for ent in hexz_data]
    hexz_blob = b"\r\n".join(hexz_lines) + b"\r\n"
    if len(hexz_blob) > (hexz_e - hexz_s):
        raise ValueError(f"HEXZ.BIN battle titles {len(hexz_blob)} B > {hexz_e - hexz_s} B budget!")
    orig_hexz[hexz_s:hexz_e] = hexz_blob.ljust(hexz_e - hexz_s, b"\x00")
    new_hexz = bytes(orig_hexz)

    # 7. Patch GRP/NL.BIN (Title Screen credit + Blue & Green CONFIG bitmaps) & repack all 6 SNR pairs!
    new_nl = build_patched_nl()
    overrides = {
        "GRP/NL.BIN": new_nl,
        "HEX/HEXZ.BIN": new_hexz,
        "SNR/BAKDATA.E2": new_bak,
        "SNR/DMES.E2": new_dmes,
        "SNR/IP.E2": new_ip,
    }
    snr_stats = {}
    for n in range(6):
        orig_d = (ORIG_CORE / f"SNR/SNR{n}D.E2").read_bytes()
        new_d, new_m, st = repack_snr_pair(snr_datas[n], orig_d, tr_snrs[n], fc.encode_snr_str)
        overrides[f"SNR/SNR{n}D.E2"] = new_d
        overrides[f"SNR/SNR{n}M.E2"] = new_m
        snr_stats[f"SNR{n}"] = st
        print(f"  Repacked SNR{n}D/M.E2: {st}")

    # 8. Apply optional modular patches (e.g. --profile bugfix or --profile enhanced)
    cfg = dict(mod_config or {})
    cfg.setdefault("orig_core_dir", str(ORIG_CORE))
    mod_ctx = ModContext(
        patcher=patcher,
        overrides=overrides,
        font_compiler=fc,
        config=cfg,
    )
    applied_mods = apply_mods(mod_ctx, profile=profile, extra_mods=extra_mods)
    overrides["AP_MAIN.PRG"] = patcher.get_bytes()

    tail_used = patcher.tail_cursor_va - 0x002EB400
    tail_free = 0x002FF800 - patcher.tail_cursor_va
    print(
        f"Patched AP_MAIN.PRG: {len(overrides['AP_MAIN.PRG']):,} B | "
        f".rodata in-place={in_place_cnt}, relocated={reloc_cnt} | "
        f"Work RAM-L tail used={tail_used:,} B, free={tail_free:,} B"
    )
    print(f"Repacked IP.E2: {len(new_ip):,} B | DMES.E2: {len(new_dmes):,} B | BAKDATA.E2: {len(new_bak):,} B")

    # Save patched core files to build/patched_core/ for easy inspection
    pcore = ROOT / "build/patched_core"
    for k, v in overrides.items():
        dst = pcore / k
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(v)

    if skip_iso:
        print("(--skip-iso set; skipped BIN/CUE generation)")
        return None

    cue, t1, t2, manifest = rebuild_disc(overrides, out_dir, base_name, orig_dir=orig_dir)
    print(f"\nBuilt Sega Saturn BIN/CUE: {cue}")
    print(f"Manifest: {manifest}")
    return cue


def main():
    ap = argparse.ArgumentParser(description="Repack Sega Saturn《三国志孔明传》Traditional Chinese ROM")
    ap.add_argument("--verify-identity", action="store_true", help="Verify 100% lossless round-trip without translations")
    ap.add_argument("--name", default=None, help="Output disc base name in dist/ (default auto-derived from profile)")
    ap.add_argument("--profile", default="vanilla", help="Build profile: vanilla | bugfix | enhanced")
    ap.add_argument("--mod", action="append", default=[], help="Additional modular patch name(s) to enable")
    ap.add_argument("--orig-dir", type=Path, default=None, help="Directory with original JP Track 1/2 BIN files")
    ap.add_argument("--skip-iso", action="store_true", help="Build patched core files only, skip 502MB ISO rebuild")
    args = ap.parse_args()

    if args.verify_identity:
        verify_identity_roundtrip()
    else:
        default_name = "Koumeiden_TC" if (args.profile == "vanilla" and not args.mod) else f"Koumeiden_TC_{args.profile}"
        build_localized_rom(
            args.name or default_name,
            skip_iso=args.skip_iso,
            orig_dir=args.orig_dir,
            profile=args.profile,
            extra_mods=args.mod,
        )


if __name__ == "__main__":
    main()

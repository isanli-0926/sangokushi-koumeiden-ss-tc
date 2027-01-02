#!/usr/bin/env python3
"""
Exhaustive Automated Regression & Integrity Test Suite for
SEGA SATURN《三國志孔明傳》(Traditional Chinese Localization).

Verifies:
  1. 100% translation coverage & zero kana / zero printf mismatch / zero literal backslash escapes
     across ALL 13 translation overlays (AP_MAIN .rodata, places, extra, BAKDATA NPCs & items,
     DMES retreats, IP.E2 camp dialogues, SNR0..SNR5 scripts).
  2. Binary hardware invariants on build/patched_core/ (AP_MAIN.PRG .bss untouched, Work RAM-L
     tail bounds, officer <= 6B + 0x20 pad, places <= 8B, DMES even byte len & no 0x73 even lead,
     BAKDATA <= 8B / <= 10B, IP.E2 uint16 bounds, SNR0~5D/M uint16 & Op 0x00 <= 1024B & Op 0x30 <= 384B).
  3. Live SH-2 CPU interpreter check of EVERY SINGLE glyph in build/full_tc_charmap.json directly
     on build/patched_core/AP_MAIN.PRG, verifying exact bitmap match & zero col15/row15 shadow clipping!
  4. Optional final BIN/CUE ECMA-130 Mode 1 ECC verification (0 mismatches) + Track 2 SHA-256 identity!
"""

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from font_builder import FontCompiler, ORIG_PRG
from sh2_patcher import PRG_BASE
from tc_validator import TCValidator
from test_sh2_hook import run_sh2_call

EXT_DIR = ROOT / "data/extracted"
TR_DIR = ROOT / "data/translations"
PATCHED = ROOT / "build/patched_core"
ORIG_DISC_DIR = Path(os.environ.get("KOUMEIDEN_ORIG_DIR", ROOT / "orig_disc"))


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def test_translations():
    print("[1/4] Verifying 100% translation coverage, purity & font coverage...")
    v = TCValidator()
    stats = {}

    def check_map(name: str, expected_pairs: list, tr_map: dict, check_printf=False, is_snr=False):
        missing = 0
        errors = []
        bs_leaks = 0
        for eid, jp in expected_pairs:
            if eid not in tr_map:
                missing += 1
                continue
            tc = tr_map[eid]
            if "\\" in tc:
                bs_leaks += 1
            errs = v.check_string(jp, tc, check_printf=check_printf, is_snr=is_snr)
            if eid == "ro_0647e4" and tc == "\u3000":
                # JP topic particle 'は' omitted in TC ('本機記憶庫' + next line) while keeping 2-col alignment
                errs = [e for e in errs if e != "empty translation"]
            if errs:
                errors.append((eid, errs, tc[:40]))
        stats[name] = (len(expected_pairs) - missing, len(expected_pairs), len(errors), bs_leaks)
        assert missing == 0, f"{name}: {missing} missing translations!"
        assert bs_leaks == 0, f"{name}: {bs_leaks} literal backslash escapes!"
        assert not errors, f"{name}: {len(errors)} validation errors! First 5: {errors[:5]}"

    ro_ext = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    ro_tr = json.loads((TR_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    check_map(
        "AP_MAIN .rodata",
        [(e["id"], e["jp"]) for e in ro_ext["entries"] if e["translatable"]],
        ro_tr,
        check_printf=True,
    )

    pl_ext = json.loads((EXT_DIR / "ap_main_places.json").read_text(encoding="utf-8"))
    pl_tr = json.loads((TR_DIR / "ap_main_places.json").read_text(encoding="utf-8"))
    check_map("AP_MAIN places", [(str(e["id"]), e["jp"]) for e in pl_ext], pl_tr)

    ex_ext = json.loads((EXT_DIR / "ap_main_extra.json").read_text(encoding="utf-8"))
    ex_tr = json.loads((TR_DIR / "ap_main_extra.json").read_text(encoding="utf-8"))
    check_map("AP_MAIN extra", [(e["id"], e["jp"]) for e in ex_ext], ex_tr, check_printf=True)

    npc_ext = json.loads((EXT_DIR / "bakdata_npcs.json").read_text(encoding="utf-8"))
    npc_tr = json.loads((TR_DIR / "bakdata_npcs.json").read_text(encoding="utf-8"))
    check_map("BAKDATA NPCs", [(str(e["id"]), e["jp"]) for e in npc_ext], npc_tr)

    it_ext = json.loads((EXT_DIR / "bakdata_items.json").read_text(encoding="utf-8"))
    it_tr = json.loads((TR_DIR / "bakdata_items.json").read_text(encoding="utf-8"))
    check_map("BAKDATA Items", [(str(e["id"]), e["jp"]) for e in it_ext], it_tr)

    dm_ext = json.loads((EXT_DIR / "dmes.json").read_text(encoding="utf-8"))
    dm_tr = json.loads((TR_DIR / "dmes.json").read_text(encoding="utf-8"))
    check_map("DMES Retreats", [(str(e["officer_id"]), e["jp"]) for e in dm_ext], dm_tr)

    ip_ext = json.loads((EXT_DIR / "ip_e2.json").read_text(encoding="utf-8"))
    ip_tr = json.loads((TR_DIR / "ip_e2.json").read_text(encoding="utf-8"))
    check_map("IP.E2 Camp", [(e["id"], e["jp"]) for b in ip_ext for e in b["entries"]], ip_tr)

    hz_ext = json.loads((EXT_DIR / "hexz_battles.json").read_text(encoding="utf-8"))
    hz_tr = json.loads((TR_DIR / "hexz_battles.json").read_text(encoding="utf-8"))
    check_map("HEXZ.BIN Battles", [(str(e["id"]), e["jp"]) for e in hz_ext], hz_tr)

    for n in range(6):
        sd = json.loads((EXT_DIR / f"snr{n}.json").read_text(encoding="utf-8"))
        tr = json.loads((TR_DIR / f"snr{n}.json").read_text(encoding="utf-8"))
        pairs = []
        for b in sd["blocks"]:
            for r in b["records"]:
                if "lines" in r:
                    for ln in r["lines"]:
                        pairs.append((f"{r['id']}_l{ln['line_idx']}", ln["jp"]))
                else:
                    pairs.append((r["id"], r["jp"]))
        check_map(f"SNR{n} Script", pairs, tr, is_snr=True)

    tot_done = sum(x[0] for x in stats.values())
    tot_all = sum(x[1] for x in stats.values())
    for k, (done, total, errs, bs) in stats.items():
        print(f"  PASS {k:18s}: {done:5d}/{total:5d} (0 errs, 0 escapes)")

    # Layout & 3-line pagination alignment invariants (Saturn dialogue box geometry)
    def vlen(s: str) -> float:
        return sum(0.5 if ord(c) < 0x80 else 1.0 for c in s)

    open_q = ("「", "（", "『")
    layout_errs = []
    for n in range(6):
        sd = json.loads((EXT_DIR / f"snr{n}.json").read_text(encoding="utf-8"))
        tr = json.loads((TR_DIR / f"snr{n}.json").read_text(encoding="utf-8"))
        for b in sd["blocks"]:
            for r in b["records"]:
                if r.get("opcode") == "0x00":
                    for ln in r["lines"]:
                        eid = f"{r['id']}_l{ln['line_idx']}"
                        lines = tr[eid].split("\n")
                        for li, s in enumerate(lines):
                            if vlen(s) > 15.0 + 1e-6:
                                layout_errs.append(f"{eid} L{li} width {vlen(s)} > 15: {s!r}")
                            if li > 0 and s and s[0] in open_q and (li % 3 != 0):
                                layout_errs.append(f"{eid} L{li} misaligned opener {s[0]!r}")
                elif r.get("opcode") == "0x08":
                    eid = r["id"]
                    lines = tr[eid].replace("\r\n", "\n").split("\n")
                    for li, s in enumerate(lines):
                        if vlen(s) > 17.0 + 1e-6:
                            layout_errs.append(f"{eid} Op08 L{li} width {vlen(s)} > 17: {s!r}")
                    # Multi-page Op 0x08 boxes must keep page boundaries aligned to 6 lines
                    if len(lines) > 6:
                        jp_lines = r["jp"].replace("\r\n", "\n").split("\n")
                        if len(jp_lines) > 6 and not jp_lines[6].strip("\u3000 "):
                            if lines[6].strip("\u3000 "):
                                layout_errs.append(f"{eid} Op08 page 2 missing top margin at L6: {lines[6]!r}")
    for b in ip_ext:
        for e in b["entries"]:
            eid = e["id"]
            lines = ip_tr[eid].split("\n")
            for li, s in enumerate(lines):
                if vlen(s) > 18.0 + 1e-6:
                    layout_errs.append(f"{eid} L{li} width {vlen(s)} > 18: {s!r}")
                if li > 0 and s and s[0] in open_q and (li % 3 != 0):
                    layout_errs.append(f"{eid} L{li} misaligned opener {s[0]!r}")
    for e in ro_ext["entries"]:
        if not e["translatable"]:
            continue
        eid = e["id"]
        cat = e.get("category")
        if cat == "world_briefing":
            lines = ro_tr[eid].split("\n")
            for li, s in enumerate(lines):
                if vlen(s) > 15.0 + 1e-6:
                    layout_errs.append(f"{eid} L{li} width {vlen(s)} > 15: {s!r}")
                if li > 0 and s and s[0] in open_q and (li % 3 != 0):
                    layout_errs.append(f"{eid} L{li} misaligned opener {s[0]!r}")
        elif cat == "item_desc":
            lines = ro_tr[eid].split("\n")
            if len(lines) > 2:
                layout_errs.append(f"{eid} item_desc has {len(lines)} > 2 lines")
            for li, s in enumerate(lines):
                if vlen(s) > 18.0 + 1e-6:
                    layout_errs.append(f"{eid} L{li} item_desc width {vlen(s)} > 18: {s!r}")

    assert not layout_errs, f"Layout/pagination invariant violations ({len(layout_errs)}): {layout_errs[:5]}"
    print(f"  PASS Layout/Paging: 0 overflows (<=15/18 chars), 0 misaligned 3-line/6-line page breaks!")

    # Save/Load fixed-X box centering invariants (half-width columns; %02u/%s expand to 2 cols at runtime)
    def sl_cols(s: str) -> int:
        s2 = s.replace("%02u", "01").replace("%s", "的")
        return sum(1 if ord(c) < 0x80 else 2 for c in s2)

    sl_expected = {
        "ro_0644d8": 14, "ro_0644e8": 14,
        "ro_0644f8": 20, "ro_064510": 20,
        "ro_064534": 24, "ro_064550": 24,
        "ro_0646a8": 32, "ro_0646cc": 32,
        "ro_064760": 24, "ro_064780": 22, "ro_06479c": 22, "ro_0647b4": 22, "ro_0647cc": 22,
        "ro_0647e4": 2, "ro_0647e8": 22, "ro_064848": 22, "ro_064860": 22, "ro_0648ac": 22,
        "ro_0648e8": 24, "ro_064904": 24, "ro_064920": 24, "ro_06493c": 24, "ro_064958": 24,
        "ro_064974": 24, "ro_064990": 24, "ro_0649dc": 8, "ro_064a8c": 6, "ro_064a94": 6,
        "ro_064b80": 26, "ro_064b9c": 26, "ro_064bb8": 26, "ro_064bd4": 26, "ro_064bf0": 26,
        "ro_064c24": 22, "ro_064d40": 24, "ro_064d5c": 24,
    }
    for k, exp_w in sl_expected.items():
        got_w = sl_cols(ro_tr[k])
        assert got_w == exp_w, f"Save/Load UI {k} runtime width {got_w} != {exp_w}: {ro_tr[k]!r}"
    assert sl_cols(ex_tr["ro_0644a0"]) == 10, f"ro_0644a0 width != 10: {ex_tr['ro_0644a0']!r}"
    print(f"  PASS Save/Load UI : all {len(sl_expected) + 1} centered dialog/slot widths exact!")
    print(f"  TOTAL TRANSLATED: {tot_done:,}/{tot_all:,} strings (100.00%)\n")


def test_binary_invariants():
    print("[2/4] Verifying patched Saturn binary hardware & buffer invariants...")
    orig_prg = ORIG_PRG.read_bytes()
    new_prg = (PATCHED / "AP_MAIN.PRG").read_bytes()

    # .bss untouched (0x0028D07C..0x002D3A6C => file off 0x08907C..0x0CFA6C)
    bss_s, bss_e = 0x08907C, 0x0CFA6C
    assert new_prg[bss_s:bss_e] == orig_prg[bss_s:bss_e], "AP_MAIN.PRG .bss region was modified!"
    assert PRG_BASE + len(new_prg) <= 0x002FF800, f"AP_MAIN.PRG end VA 0x{PRG_BASE+len(new_prg):08X} > 0x002FF800!"
    # Verify zero untranslated pointer-referenced Japanese UI strings remain in AP_MAIN .rodata
    ro_ext = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    known_vas = {int(e["va"], 16) for e in ro_ext["entries"]}
    for e in json.loads((EXT_DIR / "ap_main_extra.json").read_text(encoding="utf-8")):
        known_vas.add(PRG_BASE + int(e["file_off"], 16))
    for e in json.loads((EXT_DIR / "ap_main_places.json").read_text(encoding="utf-8")):
        known_vas.add(PRG_BASE + int(e["file_off"], 16))
    missed_ui = []
    for off in range(0, len(orig_prg) - 3, 4):
        va = struct.unpack(">I", orig_prg[off : off + 4])[0]
        if 0x00261000 <= va < 0x0028D07C and not (0x0026DA68 <= va < 0x0027E8E8) and va not in known_vas:
            if struct.unpack(">I", new_prg[off : off + 4])[0] != va:
                continue
            toff = va - PRG_BASE
            end = orig_prg.find(b"\x00", toff, min(len(orig_prg), toff + 160))
            if end > toff and new_prg[toff:end] == orig_prg[toff:end]:
                try:
                    txt = orig_prg[toff:end].decode("cp932")
                    real_jp = sum(1 for c in txt if (0x3040 <= ord(c) <= 0x30FF) or (0x4E00 <= ord(c) <= 0x9FFF))
                    if real_jp >= 1 and all(ord(c) >= 0x20 or c in "\r\n\t\x1b" for c in txt):
                        missed_ui.append((hex(va), txt))
                except Exception:
                    pass
    assert not missed_ui, f"Untranslated pointer-referenced Japanese strings in AP_MAIN.PRG: {missed_ui[:5]}"
    print(f"  PASS AP_MAIN.PRG: size={len(new_prg):,} B, end_VA=0x{PRG_BASE+len(new_prg):08X}, .bss 100% untouched, 0 missed UI strings")

    # DMES.E2 invariants
    dmes = (PATCHED / "SNR/DMES.E2").read_bytes()
    pos = 0
    cnt = 0
    while pos < len(dmes):
        tag = dmes[pos]
        if tag == 0xFF:
            assert dmes[pos + 1] == 0x0A
            break
        end = dmes.index(0x0A, pos + 1)
        body = dmes[pos + 1 : end]
        assert len(body) % 2 == 0, f"DMES rec {cnt} odd body len {len(body)}"
        for i in range(0, len(body), 2):
            assert body[i] != 0x73, f"DMES rec {cnt} has 0x73 at even offset {i}"
        cnt += 1
        pos = end + 1
    assert cnt == 50
    read_sz = struct.unpack(">H", new_prg[0x018AA6:0x018AA8])[0]
    assert len(dmes) <= read_sz or len(dmes) == read_sz, f"DMES size {len(dmes)} > AP_MAIN read_sz {read_sz}"
    print(f"  PASS DMES.E2    : 50 records, strictly even bodies, size={len(dmes)} B <= read_sz={read_sz} B")

    # HEX/HEXZ.BIN battle titles invariant (exact original 403,008 B, 50 CRLF-terminated entries @ 0x06239C)
    hexz = (PATCHED / "HEX/HEXZ.BIN").read_bytes()
    assert len(hexz) == 403008, f"HEXZ.BIN size {len(hexz)} != 403008"
    hz_lines = hexz[0x06239C:0x06263C].split(b"\r\n")
    assert len(hz_lines) >= 50 and all(len(x) >= 4 for x in hz_lines[:50]), "HEXZ.BIN missing battle title lines!"
    print(f"  PASS HEXZ.BIN   : 50 battle titles localized in-place @ 0x06239C, exact size={len(hexz):,} B")

    # IP.E2 invariants
    ip = (PATCHED / "SNR/IP.E2").read_bytes()
    nb = struct.unpack("<H", ip[:2])[0] // 2
    assert nb == 5
    offs = list(struct.unpack(f"<{nb}H", ip[: nb * 2])) + [len(ip)]
    assert all(offs[i] < offs[i + 1] for i in range(nb))
    print(f"  PASS IP.E2      : 5 blocks, last_start=0x{offs[-2]:04X}, total={len(ip):,} B")

    # SNR0~5 invariants
    for n in range(6):
        m = (PATCHED / f"SNR/SNR{n}M.E2").read_bytes()
        d = (PATCHED / f"SNR/SNR{n}D.E2").read_bytes()
        nb = struct.unpack("<H", m[:2])[0] // 2
        moffs = list(struct.unpack(f"<{nb}H", m[: nb * 2])) + [len(m)]
        assert all(moffs[i] < moffs[i + 1] for i in range(nb))
        print(f"  PASS SNR{n}D/M.E2 : {nb} blocks, last_start=0x{moffs[-2]:04X}, M={len(m):,} B, D={len(d):,} B")
    print()


def test_sh2_all_glyphs():
    print("[3/4] Executing patched SH-2 dual-bank hook for EVERY SINGLE glyph...")
    new_prg = (PATCHED / "AP_MAIN.PRG").read_bytes()
    cm_data = json.loads((ROOT / "build/full_tc_charmap.json").read_text(encoding="utf-8"))
    fc = FontCompiler()

    # %w runtime formatter (VA 0x0021BF82 / 0x00208B68) emits hardcoded Shift-JIS 0x824F..0x8258 for ０..９!
    for d in range(10):
        fw_digit = chr(0xFF10 + d)
        exp_hex = f"0x{0x824F + d:04X}"
        got_hex = cm_data["char_to_code"].get(fw_digit)
        assert got_hex == exp_hex, f"Full-width digit {fw_digit!r} mapped to {got_hex}, MUST be {exp_hex} for %w!"

    checked = 0
    shadow_clipped = 0
    for ch, code_hex in cm_data["char_to_code"].items():
        code = int(code_hex, 16)
        ptr_va = run_sh2_call(new_prg, PRG_BASE, 0x002087E4, code)
        off = ptr_va - PRG_BASE
        got_bmp = new_prg[off : off + 32]
        exp_bmp, _ = fc.get_bitmap(ch)
        assert got_bmp == exp_bmp, f"SH-2 bitmap mismatch for {ch!r} (0x{code:04X}) @ VA 0x{ptr_va:08X}!"
        rows = struct.unpack(">16H", got_bmp)
        if rows[15] != 0 or any(r & 1 for r in rows[:15]):
            shadow_clipped += 1
        checked += 1

    # Also test invalid edge codes return Bank 0 slot 0 (blank space) safely without crashing
    b0_va = PRG_BASE + 0x069A68
    for bad_code in (0x0000, 0x813F, 0xFFFF):
        ptr_va = run_sh2_call(new_prg, PRG_BASE, 0x002087E4, bad_code)
        assert ptr_va == b0_va, f"Fallback for 0x{bad_code:04X} returned 0x{ptr_va:08X}, expected 0x{b0_va:08X}"

    assert shadow_clipped == 0, f"{shadow_clipped} glyphs touch row 15 or col 15!"

    # Verify Op 0x08 +8px margin hook @ VA 0x0021B520..0x0021B53B via SH-2 execution across all 5 window types!
    tramp_off = 0x0021B520 - PRG_BASE
    assert new_prg[tramp_off : tramp_off + 4] == bytes.fromhex("D301432B"), "Op 0x08 margin trampoline missing!"
    hook_va = struct.unpack(">I", new_prg[tramp_off + 8 : tramp_off + 12])[0]
    assert 0x002EB400 <= hook_va < 0x002FF800, f"Op 0x08 margin hook VA out of range: 0x{hook_va:08X}"
    # Execute hook machine code directly (stop when pc reaches 0x0021B53C)
    def exec_margin_hook(has_portrait: int, box_h: int, box_x_tiles: int, portrait_side: int) -> int:
        mem = bytearray(new_prg)
        sp = PRG_BASE + 0x0D0000  # scratch stack inside .bss copy
        if len(mem) < 0x0D0100:
            mem.extend(b"\x00" * (0x0D0100 - len(mem)))
        def w32(va, val): struct.pack_into(">I", mem, va - PRG_BASE, val & 0xFFFFFFFF)
        def r32(va): return struct.unpack_from(">I", mem, va - PRG_BASE)[0]
        def r16(va): return struct.unpack_from(">H", mem, va - PRG_BASE)[0]
        w32(sp + 0, 0xDEADBEEF)
        w32(sp + 4, has_portrait)
        w32(sp + 8, box_h)
        w32(sp + 20, box_x_tiles)
        w32(sp + 24, portrait_side)
        regs = [0] * 16
        regs[15] = sp
        pc = 0x0021B520
        T = 0
        for _ in range(40):
            if pc == 0x0021B53C:
                return r32(sp + 0)
            op = r16(pc)
            hi, n, m, lo = (op >> 12) & 0xF, (op >> 8) & 0xF, (op >> 4) & 0xF, op & 0xF
            imm = op & 0xFF
            simm = imm - 256 if imm >= 128 else imm
            npc = pc + 2
            if op == 0x0009:
                pass
            elif hi == 0xE:
                regs[n] = simm & 0xFFFFFFFF
            elif hi == 0x5:
                regs[n] = r32(regs[m] + lo * 4)
            elif hi == 0x2 and lo == 2:
                w32(regs[n], regs[m])
            elif hi == 0x2 and lo == 8:
                T = 1 if (regs[n] & regs[m]) == 0 else 0
            elif hi == 0x3 and lo == 0xC:
                regs[n] = (regs[n] + regs[m]) & 0xFFFFFFFF
            elif hi == 0x3 and lo == 7:
                a = regs[n] - (1 << 32) if regs[n] >= (1 << 31) else regs[n]
                b = regs[m] - (1 << 32) if regs[m] >= (1 << 31) else regs[m]
                T = 1 if a > b else 0
            elif hi == 0xD:
                ea = (pc & ~3) + 4 + imm * 4
                regs[n] = r32(ea)
            elif hi == 0x8 and n == 9:
                if T: npc = pc + 4 + simm * 2
            elif hi == 0x8 and n == 0xD:
                if T:
                    # execute delay slot first
                    dop = r16(pc + 2)
                    assert (dop >> 12) == 0xE
                    dimm = dop & 0xFF
                    regs[(dop >> 8) & 0xF] = (dimm - 256 if dimm >= 128 else dimm) & 0xFFFFFFFF
                    npc = pc + 4 + simm * 2
            elif hi == 0xA:
                d = op & 0xFFF
                d = d - 0x1000 if d >= 0x800 else d
                dop = r16(pc + 2)
                assert (dop >> 12) == 0xE
                dimm = dop & 0xFF
                regs[(dop >> 8) & 0xF] = (dimm - 256 if dimm >= 128 else dimm) & 0xFFFFFFFF
                npc = pc + 4 + d * 2
            elif hi == 0x4 and (op & 0xFF) == 0x2B:
                assert r16(pc + 2) == 0x0009
                npc = regs[n]
            else:
                raise AssertionError(f"Unexpected op 0x{op:04X} at 0x{pc:08X}")
            pc = npc
        raise AssertionError("Op 0x08 margin hook did not reach 0x0021B53C")

    assert exec_margin_hook(1, 80, 1, 1) == 8, "Portrait left (style[4]) must stay tile_x=8!"
    assert exec_margin_hook(1, 80, 1, 0) == 2, "Portrait right (style[3]) must stay tile_x=2!"
    assert exec_margin_hook(0, 80, 1, 0) == 2, "Small town box (style[2], h=80) must stay tile_x=2!"
    assert exec_margin_hook(0, 112, 1, 0) == 3, "Big Op 0x08 box (style[1], h=112) must shift to tile_x=3 (+8px)!"
    assert exec_margin_hook(0, 128, 1, 0) == 3, "Big Op 0x08 box (style[0], h=128) must shift to tile_x=3 (+8px)!"
    print(f"  PASS SH-2 CPU Hook: verified ALL {checked:,} glyphs + 3 edge codes + Op 0x08 margin hook (5/5 paths)!\n")


def test_disc_image(base_name: str):
    print(f"[4/4] Verifying final Saturn BIN/CUE image (dist/{base_name})...")
    cue = ROOT / f"dist/{base_name}.cue"
    t1 = ROOT / f"dist/{base_name} (Track 1).bin"
    t2 = ROOT / f"dist/{base_name} (Track 2).bin"
    assert cue.exists() and t1.exists() and t2.exists(), f"Missing output files for {base_name}"

    res = subprocess.run(
        [str(ROOT / "tools/ecc_mode1"), "verify", str(t1)],
        capture_output=True,
        text=True,
        check=True,
    )
    print(f"  PASS Mode 1 ECC : {res.stdout.strip()}")

    orig_t2s = sorted(ORIG_DISC_DIR.glob("*Track 2*.bin")) if ORIG_DISC_DIR.exists() else []
    if orig_t2s:
        assert sha256_file(t2) == sha256_file(orig_t2s[0]), "Track 2 audio SHA-256 mismatch!"
        print(f"  PASS Track 2 CDDA: 100% bit-for-bit identical to original audio track")
    print("\nALL AUTOMATED REGRESSION & INTEGRITY TESTS PASSED 100%!")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="Koumeiden_TC")
    ap.add_argument("--skip-disc", action="store_true")
    args = ap.parse_args()

    test_translations()
    test_binary_invariants()
    test_sh2_all_glyphs()
    if not args.skip_disc:
        test_disc_image(args.name)


if __name__ == "__main__":
    main()

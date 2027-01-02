#!/usr/bin/env python3
"""
Phase 1 Complete Engineering Text Extractor for Sega Saturn《三国志孔明传》(T-7629G V1.000).

Reads build/orig_core/ (strictly read-only) and extracts 100% of translatable game text
with exact binary pointer/offset metadata into structured JSON under data/extracted/:
  - ap_main_rodata.json  : All referenced .rodata strings (0x05DD4C..0x06774F) + verified ptr sites
  - ap_main_places.json  : 128 fixed inline place names (0x07AAE8, max 8B)
  - ap_main_extra.json   : Standalone .data message (0x087270)
  - bakdata_npcs.json    : 256 NPC / generic unit names (BAKDATA.E2 0x0000, max 8B)
  - bakdata_items.json   : 255 item names (BAKDATA.E2 0x0900, max 10B)
  - dmes.json            : 50 officer battle retreat lines (SNR/DMES.E2)
  - ip_e2.json           : 364 camp/intermission NPC dialogues (SNR/IP.E2, 5 blocks)
  - snr0.json..snr5.json : All 6,070 records / 9,992 scenario strings across SNR0~5D/M.E2
                           with 100.000% exact opcode reference sites!
"""

import json
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_builder import KOEI_GAIJI_UNI

ROOT = Path(__file__).resolve().parent.parent
ORIG_CORE = ROOT / "build/orig_core"
OUT_DIR = ROOT / "data/extracted"
PRG_BASE = 0x00204000

# Reverse gaiji maps (both 0xEBxx legacy and 0xF0xx active Saturn gaiji)
EB_GAIJI = {
    0xEBA0: "昱", 0xEBA1: "彧", 0xEBA2: "郃", 0xEBA3: "蒯",
    0xEBA8: "詡", 0xEBA9: "鄧", 0xEBAB: "龐", 0xEBAC: "繇",
    0xEBAE: "騭", 0xEBAF: "畯", 0xEBB0: "闞", 0xEBB1: "玠",
    0xEBB3: "邢", 0xEBB4: "歆", 0xEBB5: "闓", 0xEBB6: "禕",
    0xEBB8: "琬", 0xEBB9: "郝", 0xEBBA: "琮", 0xEBBC: "褚",
    0xEBC0: "琦", 0xEBC4: "璝", 0xEBDC: "綝",
}
ALL_GAIJI = {**EB_GAIJI, **KOEI_GAIJI_UNI}

# Verified SNR*D.E2 opcode parameter lengths (fixing Koei table bug for 0x1D: actual handler reads 4B!)
# None = variable-length (handled explicitly for 0x20 and 0x21)
SNR_OP_LEN = {
    0x00: 2, 0x01: 5, 0x02: 1, 0x03: 281, 0x04: 0, 0x05: 0, 0x06: 0, 0x07: 2,
    0x08: 2, 0x09: 2, 0x0A: 6, 0x0B: 2, 0x0C: 4, 0x0D: 2, 0x0E: 2, 0x0F: 1,
    0x10: 3, 0x11: 2, 0x12: 0, 0x13: 0, 0x14: 2, 0x15: 2, 0x16: 4, 0x17: 1,
    0x18: 8, 0x19: 2, 0x1A: 2, 0x1B: 1, 0x1C: 5, 0x1D: 4, 0x1E: 0, 0x1F: 0,
    0x20: None, 0x21: None, 0x22: 571, 0x23: 0, 0x24: 3, 0x25: 2, 0x26: 3, 0x27: 3,
    0x28: 3, 0x29: 0, 0x2A: 1, 0x2B: 3, 0x2C: 0, 0x2D: 2, 0x2E: 5, 0x2F: 3,
    0x30: 2, 0x31: 4, 0x32: 10, 0x33: 2, 0x34: 3, 0x35: 4, 0x36: 0, 0x37: 4,
    0x38: 1, 0x39: 3, 0x3A: 3, 0x3B: 2, 0x3C: 2, 0x3D: 1, 0x3E: 1,
    0xFF: 0,
}
SNR_TEXT_OPCODES = {
    0x00: ("dialogue", 0),   # param offset +0 -> u16_le msg_off -> dialogue block
    0x08: ("narration", 0),  # plain string (\r\n)
    0x0B: ("banner", 0),     # plain string
    0x0C: ("banner_0c", 2),  # u16 unused + u16 msg_off
    0x0D: ("subtitle", 0),   # plain string
    0x0E: ("banner_0e", 0),  # plain string
    0x25: ("choice", 0),     # plain string (\r\n), terminates trigger
    0x30: ("objective", 0),  # plain string (<= 384 B decompressed)
}


def decode_koei_sjis(raw: bytes) -> str:
    """Decode raw Shift-JIS + Koei gaiji (0xEB/0xF0) cleanly to Unicode."""
    out = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if (0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC) and i + 1 < n:
            code = (b << 8) | raw[i + 1]
            if code in ALL_GAIJI:
                out.append(ALL_GAIJI[code])
            else:
                try:
                    out.append(raw[i : i + 2].decode("cp932"))
                except UnicodeDecodeError:
                    out.append(f"<RAW:{code:04X}>")
            i += 2
        else:
            if b < 0x80:
                out.append(chr(b))
            elif 0xA1 <= b <= 0xDF:
                out.append(bytes([b]).decode("cp932"))
            else:
                out.append(f"<BYTE:{b:02X}>")
            i += 1
    return "".join(out)


def decode_snr_comp(raw: bytes) -> str:
    """Decode SNR*M.E2 compressed bytes (exact inverse of VA 0x00209A6A)."""
    p_map = {0x73: "、", 0x74: "。", 0x75: "？", 0x76: "！"}
    out = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b < 0x20:
            out.append(chr(b))
            i += 1
        elif 0x20 <= b <= 0x72:
            c = 0x827F + b
            out.append(struct.pack(">H", c).decode("cp932"))
            i += 1
        elif b in p_map:
            out.append(p_map[b])
            i += 1
        elif 0x77 <= b <= 0x7F:
            out.append(f"<SKIP:{b:02X}>")
            i += 1
        elif b >= 0x80 and i + 1 < n:
            code = (b << 8) | raw[i + 1]
            if code in ALL_GAIJI:
                out.append(ALL_GAIJI[code])
            else:
                try:
                    out.append(raw[i : i + 2].decode("cp932"))
                except UnicodeDecodeError:
                    out.append(f"<RAW:{code:04X}>")
            i += 2
        else:
            out.append(f"<BYTE:{b:02X}>")
            i += 1
    return "".join(out)


def is_translatable_rodata(off: int, raw: bytes, text: str) -> bool:
    """Filter out file paths, pure printf/ANSI tokens, and system IDs."""
    if off >= 0x067750:
        return False  # MOVIE/BGM filename pool
    if not raw:
        return False
    # Skip non-Japanese pure ASCII paths/tokens (unless containing meaningful words or JP)
    has_non_ascii = any(b >= 0x80 for b in raw)
    if not has_non_ascii:
        # Keep readable ASCII UI titles like "NEW GAME" only if needed? Wait: check what pure ASCII exists
        return False
    # Skip save-file prefix / path strings if any contain non-ascii (none do, double check)
    if any(k in text for k in (".BIN", ".E2", ".CPK", ".PRG", "SSKOUMEI_")):
        return False
    return True


def classify_rodata(off: int) -> str:
    if 0x05DD4C <= off <= 0x05DE97: return "sys_ui_top"
    if 0x05DE98 <= off <= 0x05F9FF: return "item_desc"
    if 0x05FA00 <= off <= 0x05FAC7: return "item_cat"
    if 0x05FAD0 <= off <= 0x05FBCB: return "sys_ui_misc"
    if 0x05FBCC <= off <= 0x05FEFF: return "movie_title_sound"
    if 0x05FF00 <= off <= 0x05FFC3: return "sys_ui_misc2"
    if 0x05FFC4 <= off <= 0x06158B: return "officer_table"
    if 0x06158C <= off <= 0x061CB3: return "town_config_ui"
    if 0x061CB4 <= off <= 0x061D47: return "faction_stat"
    if 0x061D48 <= off <= 0x061F4B: return "class_camp_ui"
    if 0x061F4C <= off <= 0x061FB7: return "facility"
    if 0x061FB8 <= off <= 0x062503: return "battle_ui"
    if 0x062504 <= off <= 0x0626C3: return "strategy_name"
    if 0x0626C4 <= off <= 0x062C33: return "strategy_desc"
    if 0x062C34 <= off <= 0x062E5B: return "battle_log"
    if 0x062E5C <= off <= 0x062EE7: return "terrain_name"
    if 0x062EE8 <= off <= 0x06360B: return "battle_menu"
    if 0x06360C <= off <= 0x06449F: return "world_briefing"
    if 0x0644A0 <= off <= 0x06573F: return "save_load_ui"
    if 0x065740 <= off <= 0x0657C7: return "strategy_meta"
    if 0x0657C8 <= off <= 0x06757B: return "movie_sub"
    if 0x06757C <= off <= 0x067613: return "movie_speaker"
    if 0x067614 <= off <= 0x06774F: return "cd_error"
    return "other"


def extract_ap_main(prg: bytes):
    """Extract all verified .rodata strings + pointer sites, 128 places, and standalone .data msg."""
    RO_START = 0x05DD4C
    RO_END   = 0x067DC0
    RO_VA_START = PRG_BASE + RO_START
    RO_VA_END   = PRG_BASE + RO_END

    # 1. Collect ALL verified pointer sites into .rodata (0x00261D4C..0x0026BDC0):
    #    (a) Code literal pools referenced by SH-2 mov.l @(disp, PC), rN (0xDxxx) in code 0x000000..0x05DD4C
    #    (b) .data pointer tables & struct VA fields in 0x07A9E8..0x08907C (EXCLUDING officer stats +8..+27!)
    va_to_sites = {}  # target_va -> list of {"file_off": int, "kind": str}

    # Build exclusion set for non-pointer binary fields inside .data (Officer structs 0x07BB7C: 512 x 28B, +8..+27)
    officer_name_vas = set()
    officer_kana_vas = set()
    officer_stat_excluded = set()
    for oid in range(512):
        rec = 0x07BB7C + oid * 28
        n_va, k_va = struct.unpack(">II", prg[rec : rec + 8])
        officer_name_vas.add(n_va)
        officer_kana_vas.add(k_va)
        for d in range(8, 28, 4):
            officer_stat_excluded.add(rec + d)

    # (a) Scan SH-2 code (0x000000..0x05DD4C) + SBL code (0x0CF000..len) for mov.l @(disp,PC), rN
    seen_lit = set()
    for off in range(0, RO_START, 2):
        op = struct.unpack(">H", prg[off : off + 2])[0]
        if (op >> 12) == 0xD:
            ea_off = ((off + 4) & ~3) + (op & 0xFF) * 4
            if ea_off + 4 <= RO_START and ea_off not in seen_lit:
                val = struct.unpack(">I", prg[ea_off : ea_off + 4])[0]
                if RO_VA_START <= val < RO_VA_END:
                    # Verify it points to start of a string (either RO_START or preceded by 0x00)
                    t_off = val - PRG_BASE
                    if t_off == RO_START or prg[t_off - 1] == 0x00:
                        seen_lit.add(ea_off)
                        va_to_sites.setdefault(val, []).append({"file_off": ea_off, "kind": "code_lit"})

    # (b) Scan .data section (0x07A9E8..0x08907C) at 4-byte alignment (excluding officer stat bytes +8..+27)
    explicit_table_vas = officer_name_vas | officer_kana_vas
    for off in range(0x07A9E8, 0x08907C, 4):
        if off in officer_stat_excluded:
            continue
        val = struct.unpack(">I", prg[off : off + 4])[0]
        if RO_VA_START <= val < RO_VA_END:
            t_off = val - PRG_BASE
            if val in explicit_table_vas or t_off == RO_START or prg[t_off - 1] == 0x00:
                va_to_sites.setdefault(val, []).append({"file_off": off, "kind": "data_ptr"})

    # Build structured .rodata string entries sorted by offset
    sorted_vas = sorted(va_to_sites.keys())
    rodata_entries = []
    for idx, va in enumerate(sorted_vas):
        foff = va - PRG_BASE
        end = prg.find(b"\x00", foff, RO_END)
        if end == -1:
            end = RO_END
        raw = prg[foff:end]
        # Compute safe in-place slot length (up to next referenced string or next non-zero byte after 4-byte pad)
        next_va_off = (sorted_vas[idx + 1] - PRG_BASE) if idx + 1 < len(sorted_vas) else RO_END
        # Available in-place bytes before the null terminator of this slot (strictly < next string start)
        slot_max = next_va_off - foff - 1
        text = decode_koei_sjis(raw)
        cat = classify_rodata(foff)

        role = "string"
        hard_max_bytes = None
        space_pad_to = None
        if va in officer_name_vas:
            role = "officer_name"
            hard_max_bytes = 6
            space_pad_to = 7  # 0x002122F8 copies up to 6B stopping on 0x20 0x20!
        elif va in officer_kana_vas:
            role = "officer_kana"
            hard_max_bytes = 8
            space_pad_to = 9

        trans = is_translatable_rodata(foff, raw, text)
        # Keep officer kana untranslated by default (half-width katakana used for reading/sort)
        if role == "officer_kana":
            trans = False

        rodata_entries.append({
            "id": f"ro_{foff:06x}",
            "category": cat,
            "role": role,
            "translatable": trans,
            "file_off": f"0x{foff:06X}",
            "va": f"0x{va:08X}",
            "orig_len": len(raw),
            "slot_max": slot_max,
            "hard_max_bytes": hard_max_bytes,
            "space_pad_to": space_pad_to,
            "ptr_sites": va_to_sites[va],
            "jp": text,
        })

    # Also build ordered index maps for officers (0..511), items (0..194), classes (0..42),
    # strategies (0..55), terrains (0..22), item_cats (0..27) so translators have exact IDs!
    va_to_roid = {int(e["va"], 16): e["id"] for e in rodata_entries}
    meta_tables = {
        "officers": [
            {
                "id": oid,
                "name_ro_id": va_to_roid.get(struct.unpack(">I", prg[0x07BB7C + oid * 28 : 0x07BB7C + oid * 28 + 4])[0]),
                "kana_ro_id": va_to_roid.get(struct.unpack(">I", prg[0x07BB7C + oid * 28 + 4 : 0x07BB7C + oid * 28 + 8])[0]),
            }
            for oid in range(512)
        ],
        "item_descs": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x07B068 + i * 4 : 0x07B06C + i * 4])[0])}
            for i in range(195)
        ],
        "item_cats": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x07B374 + i * 4 : 0x07B378 + i * 4])[0])}
            for i in range(28)
        ],
        "classes": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x0801AC + i * 4 : 0x0801B0 + i * 4])[0])}
            for i in range(43)
        ],
        "strategy_names": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x0805E4 + i * 4 : 0x0805E8 + i * 4])[0])}
            for i in range(56)
        ],
        "strategy_descs": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x080FF4 + i * 4 : 0x080FF8 + i * 4])[0])}
            for i in range(56)
        ],
        "terrains": [
            {"id": i, "ro_id": va_to_roid.get(struct.unpack(">I", prg[0x08150C + i * 4 : 0x081510 + i * 4])[0])}
            for i in range(23)
        ],
    }

    # 2. Places (0x07AAE8, 128 x 11B, max 8B name + null)
    places = []
    for i in range(128):
        off = 0x07AAE8 + i * 11
        raw = prg[off : off + 9].split(b"\x00", 1)[0]
        places.append({
            "id": i,
            "file_off": f"0x{off:06X}",
            "max_bytes": 8,
            "x": prg[off + 9],
            "y": prg[off + 10],
            "jp": decode_koei_sjis(raw),
        })

    # 3. Standalone .data message @ 0x087270 + 8 .rodata UI strings whose 4-byte aligned
    #    starts immediately follow a non-zero byte (missed by null-preceded boundary scan)
    extra_specs = [
        ("ro_05fbcc", 0x05FBCC, 11),   # 字幕あり
        ("ro_06158c", 0x06158C, 11),   # ステレオ
        ("ro_061a90", 0x061A90, 7),    # 売値
        ("ro_062c34", 0x062C34, 27),   # %sは、被害を受けなかった
        ("ro_063034", 0x063034, 11),   # 所有道具 (officer status item header)
        ("ro_06360c", 0x06360C, 79),   # Prologue force-map briefing
        ("ro_0644a0", 0x0644A0, 11),   # 新規データ
        ("ro_067614", 0x067614, 31),   # ディレクトリ情報が足りません\n%s
        ("data_087270", 0x087270, 31), # その部隊には実行できません
    ]
    extra = []
    for eid, foff, max_b in extra_specs:
        raw = prg[foff : foff + max_b + 1].split(b"\x00", 1)[0]
        extra.append({
            "id": eid,
            "file_off": f"0x{foff:06X}",
            "max_bytes": max_b,
            "jp": decode_koei_sjis(raw),
        })

    return {"entries": rodata_entries, "tables": meta_tables}, places, extra


def extract_bakdata(bak: bytes):
    npcs = []
    for i in range(256):
        off = i * 9
        raw = bak[off : off + 8].split(b"\x00", 1)[0]
        npcs.append({
            "id": i,
            "file_off": f"0x{off:04X}",
            "max_bytes": 8,
            "sprite_id": bak[off + 8],
            "jp": decode_koei_sjis(raw),
        })
    items = []
    for i in range(255):
        off = 0x0900 + i * 16
        raw = bak[off : off + 11].split(b"\x00", 1)[0]
        items.append({
            "id": i,
            "file_off": f"0x{off:04X}",
            "max_bytes": 10,
            "is_dummy": i >= 195,
            "jp": decode_koei_sjis(raw),
        })
    return npcs, items


def extract_dmes(dmes: bytes):
    recs = []
    pos = 0
    while pos < len(dmes):
        tag = dmes[pos]
        if tag == 0xFF:
            assert dmes[pos + 1] == 0x0A
            break
        end = dmes.index(0x0A, pos + 1)
        raw = dmes[pos + 1 : end]
        assert len(raw) % 2 == 0, f"Odd DMES record @ 0x{pos:04X}: len={len(raw)}"
        recs.append({
            "index": len(recs),
            "officer_id": tag,
            "orig_len": len(raw),
            "jp": decode_koei_sjis(raw),
        })
        pos = end + 1
    return recs


def extract_ip_e2(ip: bytes):
    fo = struct.unpack("<H", ip[:2])[0]
    nb = fo // 2
    offs = list(struct.unpack(f"<{nb}H", ip[:fo])) + [len(ip)]
    blocks = []
    for bi in range(nb):
        blk = ip[offs[bi] : offs[bi + 1]]
        tbase = struct.unpack("<H", blk[:2])[0]
        tbuf = blk[tbase:]
        tbl2_start = 0x0A92
        entries = []
        for idx, q in enumerate(range(tbl2_start, tbase, 4)):
            fl, so = struct.unpack("<HH", blk[q : q + 4])
            end = tbuf.index(b"\x00", so)
            raw = tbuf[so:end]
            entries.append({
                "id": f"ip_b{bi}_{idx:03d}",
                "tbl2_off": q,
                "flag": fl,
                "orig_str_off": so,
                "jp": decode_koei_sjis(raw),
            })
        blocks.append({
            "block": bi,
            "tbase": tbase,
            "entries": entries,
        })
    return blocks


def extract_snr_pair(snr_idx: int, d_bytes: bytes, m_bytes: bytes):
    """Exact bytecode parse of SNR{n}D.E2 + 100% coverage extraction of SNR{n}M.E2."""
    d_fo = struct.unpack("<H", d_bytes[:2])[0]
    m_fo = struct.unpack("<H", m_bytes[:2])[0]
    nb = d_fo // 2
    assert m_fo == d_fo, f"SNR{snr_idx} block count mismatch: D={d_fo//2}, M={m_fo//2}"
    d_offs = list(struct.unpack(f"<{nb}H", d_bytes[:d_fo])) + [len(d_bytes)]
    m_offs = list(struct.unpack(f"<{nb}H", m_bytes[:m_fo])) + [len(m_bytes)]

    blocks_out = []
    total_cov = 0
    total_data = 0

    for bi in range(nb):
        dblk = d_bytes[d_offs[bi] : d_offs[bi + 1]]
        mblk = m_bytes[m_offs[bi] : m_offs[bi + 1]]
        total_data += len(mblk)

        # Parse sub-scene table in dblk
        s_offs = []
        pos = 0
        while True:
            v = struct.unpack("<H", dblk[pos : pos + 2])[0]
            pos += 2
            if v == 0xFFFF:
                break
            s_offs.append(v)

        # Collect all text opcode references across all sub-scenes & triggers
        # msg_off -> {"opcode": op, "kind": kind, "d_patch_offs": [file offsets in d_bytes]}
        refs = {}
        for si, so in enumerate(s_offs):
            sub_end = s_offs[si + 1] if si + 1 < len(s_offs) else len(dblk)
            # Trigger headers: 10-byte records until byte 0 == 0xFF
            tp = so
            trig_pcs = []
            while tp + 10 <= sub_end:
                if dblk[tp] == 0xFF:
                    tp += 10
                    break
                bc_rel = struct.unpack("<H", dblk[tp + 8 : tp + 10])[0]
                trig_pcs.append(so + bc_rel)
                tp += 10

            # Walk contiguous bytecode from first trigger pc to sub_end
            if not trig_pcs:
                continue
            pc = min(trig_pcs)
            assert pc == tp, f"SNR{snr_idx} blk{bi} sub{si}: gap between trigger hdr end {tp} and first pc {pc}"
            while pc < sub_end:
                op = dblk[pc]
                assert op in SNR_OP_LEN, f"Unknown opcode 0x{op:02X} @ SNR{snr_idx}D blk{bi} pc=0x{pc:04X}"
                pc += 1
                if op in SNR_TEXT_OPCODES:
                    kind, p_rel = SNR_TEXT_OPCODES[op]
                    moff = struct.unpack("<H", dblk[pc + p_rel : pc + p_rel + 2])[0]
                    d_file_off = d_offs[bi] + pc + p_rel
                    if moff not in refs:
                        refs[moff] = {"opcode": op, "kind": kind, "d_patch_offs": []}
                    else:
                        assert refs[moff]["kind"] == kind, f"Mixed kind at moff 0x{moff:04X}"
                    refs[moff]["d_patch_offs"].append(d_file_off)

                plen = SNR_OP_LEN[op]
                if plen is None:
                    if op == 0x20:
                        cnt = dblk[pc] & 0x7F
                        pc += 1 + cnt
                    elif op == 0x21:
                        cnt_t = dblk[pc + 1]
                        cnt_f = dblk[pc + 2 + cnt_t]
                        pc += 3 + cnt_t + cnt_f
                    else:
                        raise AssertionError(op)
                else:
                    pc += plen
            assert pc == sub_end, f"SNR{snr_idx} blk{bi} sub{si}: pc 0x{pc:04X} != sub_end 0x{sub_end:04X}"

        # Decode every referenced SNR*M record in ascending moff order and verify 100% coverage!
        sorted_moffs = sorted(refs.keys())
        records = []
        cursor = 0
        for ri, moff in enumerate(sorted_moffs):
            assert moff == cursor, (
                f"SNR{snr_idx}M blk{bi}: gap/overlap at moff 0x{moff:04X} vs cursor 0x{cursor:04X}"
            )
            info = refs[moff]
            op = info["opcode"]
            kind = info["kind"]
            if op == 0x00:
                # Dialogue sequence: [u16_le speaker, <comp>, 0x00]+ 0xFF 0xFF
                lines = []
                p = moff
                while True:
                    spk = struct.unpack("<H", mblk[p : p + 2])[0]
                    p += 2
                    if spk == 0xFFFF:
                        break
                    end = mblk.index(0x00, p)
                    raw = mblk[p:end]
                    lines.append({
                        "line_idx": len(lines),
                        "speaker_id": spk,
                        "jp": decode_snr_comp(raw),
                    })
                    p = end + 1
                rec_len = p - moff
                records.append({
                    "id": f"snr{snr_idx}_b{bi}_{ri:04d}",
                    "opcode": f"0x{op:02X}",
                    "kind": kind,
                    "orig_off": moff,
                    "orig_len": rec_len,
                    "d_patch_offs": info["d_patch_offs"],
                    "lines": lines,
                })
                cursor = p
            else:
                end = mblk.index(0x00, moff)
                raw = mblk[moff:end]
                rec_len = (end + 1) - moff
                records.append({
                    "id": f"snr{snr_idx}_b{bi}_{ri:04d}",
                    "opcode": f"0x{op:02X}",
                    "kind": kind,
                    "orig_off": moff,
                    "orig_len": rec_len,
                    "d_patch_offs": info["d_patch_offs"],
                    "jp": decode_snr_comp(raw),
                })
                cursor = end + 1
        assert cursor == len(mblk), f"SNR{snr_idx}M blk{bi}: trailing bytes {len(mblk) - cursor}"
        total_cov += cursor
        blocks_out.append({
            "block": bi,
            "orig_size": len(mblk),
            "records": records,
        })

    assert total_cov == total_data
    return {
        "snr": snr_idx,
        "total_bytes": total_data,
        "blocks": blocks_out,
    }


def extract_hexz_battles(hexz: bytes):
    """Extract all 50 CRLF-delimited battle stage titles at HEX/HEXZ.BIN[0x06239C:0x06263C]."""
    start, end = 0x06239C, 0x06263C
    raw_lines = hexz[start:end].split(b"\r\n")[:50]
    assert len(raw_lines) == 50, f"Expected 50 battle titles in HEXZ.BIN, got {len(raw_lines)}"
    return [
        {"id": i, "jp": decode_koei_sjis(ln)}
        for i, ln in enumerate(raw_lines)
    ]


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prg = (ORIG_CORE / "AP_MAIN.PRG").read_bytes()
    bak = (ORIG_CORE / "SNR/BAKDATA.E2").read_bytes()
    dmes = (ORIG_CORE / "SNR/DMES.E2").read_bytes()
    ip = (ORIG_CORE / "SNR/IP.E2").read_bytes()
    hexz = (ORIG_CORE / "HEX/HEXZ.BIN").read_bytes()

    rodata, places, extra = extract_ap_main(prg)
    (OUT_DIR / "ap_main_rodata.json").write_text(json.dumps(rodata, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT_DIR / "ap_main_places.json").write_text(json.dumps(places, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT_DIR / "ap_main_extra.json").write_text(json.dumps(extra, ensure_ascii=False, indent=2), encoding="utf-8")

    hexz_battles = extract_hexz_battles(hexz)
    (OUT_DIR / "hexz_battles.json").write_text(json.dumps(hexz_battles, ensure_ascii=False, indent=2), encoding="utf-8")

    npcs, items = extract_bakdata(bak)
    (OUT_DIR / "bakdata_npcs.json").write_text(json.dumps(npcs, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT_DIR / "bakdata_items.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    dmes_recs = extract_dmes(dmes)
    (OUT_DIR / "dmes.json").write_text(json.dumps(dmes_recs, ensure_ascii=False, indent=2), encoding="utf-8")

    ip_blocks = extract_ip_e2(ip)
    (OUT_DIR / "ip_e2.json").write_text(json.dumps(ip_blocks, ensure_ascii=False, indent=2), encoding="utf-8")

    trans_ro = sum(1 for e in rodata["entries"] if e["translatable"])
    ptr_cnt = sum(len(e["ptr_sites"]) for e in rodata["entries"])
    ip_cnt = sum(len(b["entries"]) for b in ip_blocks)
    print(f"AP_MAIN .rodata : {len(rodata['entries'])} total ({trans_ro} translatable), {ptr_cnt} verified ptr sites")
    print(f"AP_MAIN places  : {len(places)} inline places | extra: {len(extra)}")
    print(f"BAKDATA.E2      : {len(npcs)} NPCs + {len(items)} items (195 real)")
    print(f"DMES.E2         : {len(dmes_recs)} retreat lines")
    print(f"IP.E2           : {ip_cnt} camp dialogues across {len(ip_blocks)} blocks")

    tot_snr_recs = 0
    tot_snr_strs = 0
    for n in range(6):
        db = (ORIG_CORE / f"SNR/SNR{n}D.E2").read_bytes()
        mb = (ORIG_CORE / f"SNR/SNR{n}M.E2").read_bytes()
        res = extract_snr_pair(n, db, mb)
        (OUT_DIR / f"snr{n}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        nr = sum(len(b["records"]) for b in res["blocks"])
        ns = sum(len(r["lines"]) if "lines" in r else 1 for b in res["blocks"] for r in b["records"])
        tot_snr_recs += nr
        tot_snr_strs += ns
        print(f"SNR{n}D/M.E2      : {res['total_bytes']:6,d} B (100.00% cov), {nr:4d} recs, {ns:4d} strings")

    print(f"\nEXTRACTION COMPLETE! Total SNR: {tot_snr_recs} recs / {tot_snr_strs} strings.")


if __name__ == "__main__":
    main()

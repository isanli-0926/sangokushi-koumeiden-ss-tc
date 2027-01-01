#!/usr/bin/env python3
"""
Step 2 Module 2 (`horse_archer_t3`, bit 1 = 0x02):
Adds Tier-3 Horse Archer class `#43 連弩騎兵` with approved Option B1
(`白馬銀鎧・近衛連弩`) battlefield map sprites (`HEX/HEXU.BIN`) and close-up
combat animations with triple-volley repeating-crossbow bolts (`HEX/HEXC.BIN`).

Design summary:
  - Promotion: `#16 弩騎兵` at Lv.30+ can promote to `#43 連弩騎兵` when
    `(*(uint8*)MOD_FLAGS_VA & 0x02) != 0` (Lv.15 `#15 弓騎兵 -> #16 弩騎兵`
    remains completely unchanged!).
  - Stats & Equipment:
      * Class group = 5 (Horse Archer stat growth, armor 鎧, mounts 名馬, UI icon)
      * Weapon handler = 9 (`0x0021127C`: 弓 cat 7 + 弩 cat 8 + 連弩 cat 9 `#60..#65`!)
      * Base MOV = 7 (up from 6), Base SPD = 7 (up from 6), Move Type = 1 (cavalry),
        Attack Range = 3 (longbow/crossbow), Combat Kind = 2 (ranged).
      * Strategy learn table `0x00284734` cleanly expanded from 56x40 -> 56x64
        across all 6 callers so `classId == 43` never reads out of bounds!
  - Approved Option B1 Custom Sprites:
      * `HEX/HEXU.BIN`: Appends 3,744 B (13 frames of 24x24 4bpp white warhorse +
        silver lamellar barding + gold trim + plumed helmet + repeating crossbow);
        uploaded at `HEXU_LOADER` tail into free VDP1 slots `152 & 153` (`GET_HEXU_ID(43)=55`).
      * `HEX/HEXC.BIN`: Appends 17,440 B (`HEXC[49]`: 8 custom B1 rider/horse frames +
        `HEXC[5]` 連弩兵 Part 4/5 triple-volley bolt launch & arrow barrage!);
        non-hero `GET_BATTLE_ANIM_SPRITE_ID` remaps `43 -> 49` (never colliding with
        Cao Cao's hero anim ID `43`), `HEXC_LOADER` uploads Part 4/5 for `49`, and
        `0x00285CC4` offset table & `0x00285218` anim-kind table extend cleanly to 50 entries.
"""

import struct
from pathlib import Path
from typing import Any, Dict, List

from mods.sh2_asm import (
    MOD_BIT_HARCHER3,
    MOD_FLAGS_VA,
    OFFICER_RAM,
    PRG_BASE,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
    read_at_va,
)

CLASS_ID_T3 = 43
HEXC_ANIM_ID_T3 = 49
HEXU_UNIT_ID_T3 = 55  # 55 * 2 + 42 = VDP1 slots 152 & 153 (verified free!)
CLASS_NAME_TC = "連弩騎兵"

# Exact verified reference sites in original AP_MAIN.PRG
CLASS_NAME_TBL_VA = 0x002841AC
CLASS_NAME_REFS = [
    0x0020DB4C, 0x0021EC74, 0x0021F30C, 0x002308DC, 0x0023A7F4,
    0x0023C168, 0x0024881C, 0x00249CCC, 0x0024BC10, 0x0024C53C,
    0x0024C6C8, 0x00254334, 0x00255EAC, 0x00255F6C, 0x0025620C,
]
BASE_MOV_TBL_VA   = 0x0027FB2C
BASE_MOV_REFS     = [0x00211E38, 0x00211F40]
BASE_SPD_TBL_VA   = 0x0027FB54
BASE_SPD_REFS     = [0x00211F48]
MOVE_TYPE_TBL_VA  = 0x0028440C
ATK_RANGE_TBL_VA  = 0x00284574
ATK_RANGE_REFS    = [0x0021D2F4]
ANIM_KIND_TBL_VA  = 0x00285218
ANIM_KIND_REFS    = [0x0022D7B8]
COMBAT_KIND_VA    = 0x00285247
HEXC_OFFS_TBL_VA  = 0x00285CC4
HEXC_OFFS_REFS    = [0x002400C8]
STRAT_TBL_VA      = 0x00284734
STRAT_TBL_REFS    = [
    0x002122D8, 0x00220760, 0x00220E10, 0x00234FBC, 0x00239D30, 0x0023AA64,
]


def get_required_strings() -> List[str]:
    return [CLASS_NAME_TC]


# =========================================================================
# Approved Option B1 (`白馬銀鎧・近衛連弩`) 4bpp Sprite Generator
# =========================================================================

def _decode_4bpp(buf: bytes, off: int, w: int, h: int) -> List[List[int]]:
    stride = w // 2
    out = []
    for y in range(h):
        row = []
        base = off + y * stride
        for x in range(stride):
            b = buf[base + x]
            row.append((b >> 4) & 0xF)
            row.append(b & 0xF)
        out.append(row)
    return out


def _encode_4bpp(grid: List[List[int]]) -> bytes:
    out = bytearray()
    for row in grid:
        for x in range(0, len(row), 2):
            out.append(((row[x] & 0xF) << 4) | (row[x + 1] & 0xF))
    return bytes(out)


def _set_px(g: List[List[int]], x: int, y: int, v: int):
    if 0 <= y < len(g) and 0 <= x < len(g[0]):
        g[y][x] = v


def _draw_pattern(g: List[List[int]], ox: int, oy: int, lines: List[str], cmap: Dict[str, int]):
    for dy, line in enumerate(lines):
        for dx, ch in enumerate(line):
            if ch in cmap:
                _set_px(g, ox + dx, oy + dy, cmap[ch])


def _transform_hexu_b1(g_src: List[List[int]], frame_idx: int) -> List[List[int]]:
    """Transform HEXU[16] 24x24 battlefield map sprite frame into approved B1 連弩騎兵."""
    g = [row[:] for row in g_src]
    is_side = frame_idx in (2, 3, 8, 9)

    for y in range(24):
        for x in range(24):
            v = g[y][x]
            if v == 0:
                continue
            in_horse = (y >= 13) or (is_side and y >= 11 and x <= 9 and v in (11, 12, 13, 14))
            if in_horse:
                if v in (10, 11, 12, 13, 14):
                    # Pure white armored warhorse + crisp gold barding stripe at y=16
                    if y == 16 and v in (10, 11, 12):
                        g[y][x] = 10
                    else:
                        g[y][x] = {10: 1, 11: 1, 12: 2, 13: 3, 14: 14}[v]
            elif y <= 4 and v == 4:
                g[y][x] = 10

    # Add crisp tall crest finial directly touching helmet top
    top_pts = [(x, y) for y in range(1, 4) for x in range(24) if g[y][x] in (4, 5, 6, 10, 1)]
    if top_pts:
        ty = min(p[1] for p in top_pts)
        tx = sum(p[0] for p in top_pts if p[1] == ty) // sum(1 for p in top_pts if p[1] == ty)
        if ty >= 1:
            _set_px(g, tx, ty - 1, 10)
            _set_px(g, tx + 1, ty - 1, 4)
            if ty >= 2:
                _set_px(g, tx, ty - 2, 15)

    # Beef up repeating crossbow magazine glint on the left
    bow_pts = [(x, y) for y in range(6, 12) for x in range(1, 12) if g[y][x] in (1, 2)]
    if bow_pts:
        bx = min(p[0] for p in bow_pts)
        by = sum(p[1] for p in bow_pts) // len(bow_pts)
        if by >= 2:
            _set_px(g, bx + 2, by - 1, 10)
            _set_px(g, bx + 3, by - 1, 11)
            _set_px(g, bx + 2, by - 2, 15)
            _set_px(g, bx + 3, by - 2, 15)

    return g


def _transform_hexc_b1(g_src: List[List[int]], frame_name: str) -> List[List[int]]:
    """Transform HEXC[16] 48x48 / 64x64 close-up combat frame into approved B1 連弩騎兵."""
    g = [row[:] for row in g_src]
    h, w = len(g), len(g[0])

    if w == 48:
        if frame_name == "P1_1_rearing":
            def is_horse(x, y): return y >= 18
            rider_y_max, head_y_max = 18, 11
            face_box = (24, 34, 8, 15)
        elif frame_name == "P1_2_hurt":
            def is_horse(x, y): return y >= 24
            rider_y_max, head_y_max = 24, 13
            face_box = (22, 33, 9, 16)
        else:  # P1_0_idle
            def is_horse(x, y): return y >= 24
            rider_y_max, head_y_max = 24, 10
            face_box = (24, 32, 9, 15)
    else:  # 64x64 (P2_0, P2_1, P2_2, P3_0, P3_1)
        def is_horse(x, y):
            return (y >= 32) or (y >= 28 and x <= 37)
        rider_y_max, head_y_max = 32, 18
        face_box = (36, 48, 16, 23)

    # 1. White armored warhorse + silver lamellar barding + gold trim + faction skirt hem
    for y in range(h):
        for x in range(w):
            if not is_horse(x, y):
                continue
            v = g[y][x]
            if v == 0:
                continue
            is_legs = (y >= (36 if w == 48 else 44))
            is_barding = (
                (w == 48 and 26 <= y <= 35 and 16 <= x <= 44) or
                (w == 64 and 34 <= y <= 43 and 27 <= x <= 57)
            )
            if v in (10, 11, 12, 13, 14):
                if is_barding and not is_legs:
                    b_top = (w == 48 and y == 26) or (w == 64 and y == 34)
                    b_bot = (w == 48 and y == 34) or (w == 64 and y == 42)
                    b_hem = (w == 48 and y == 35) or (w == 64 and y == 43)
                    if b_top or b_bot:
                        g[y][x] = {10: 10, 11: 10, 12: 11, 13: 12, 14: 13}[v]
                    elif b_hem:
                        g[y][x] = {10: 4, 11: 4, 12: 5, 13: 6, 14: 6}[v]
                    else:
                        g[y][x] = {10: 1, 11: 1, 12: 2, 13: 2, 14: 3}[v]
                else:
                    g[y][x] = {10: 1, 11: 1, 12: 2, 13: 3, 14: 14}[v]

    # 2. Rider silver-trimmed armor & gold helmet highlight (strictly preserving face!)
    fx0, fx1, fy0, fy1 = face_box
    for y in range(0, rider_y_max):
        for x in range(w):
            if is_horse(x, y):
                continue
            if fx0 <= x <= fx1 and fy0 <= y <= fy1:
                continue
            v = g[y][x]
            if v == 0:
                continue
            if y >= head_y_max and v == 4:
                g[y][x] = 1
            elif y < head_y_max and v == 4:
                g[y][x] = 10

    # 3. Structural pixel-art upgrades (anchored plume, repeating magazine box, triple bolts, chanfron)
    cm = {"F": 15, "E": 14, "A": 10, "B": 11, "C": 12, "D": 13, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
    plume_cm = dict(cm, P=4, Q=5, R=6, G=10, H=1)
    box_cm   = dict(cm, M=10, N=11, O=12, S=1, T=2)

    if frame_name == "P1_0_idle":
        _draw_pattern(g, 26, 0, [
            "..FGPQF...",
            ".FGPPQQFF.",
            ".FAQQQQRRF",
            "..FGGQ..RF",
            ".........F",
        ], plume_cm)
        _draw_pattern(g, 10, 14, [
            ".FFFFFFFF.",
            "FMMNNNNNOF",
            "FMNSSSSNOF",
            "FMOCCCCOOF",
            ".FFFFFFFF.",
        ], box_cm)
        _draw_pattern(g, 0, 18, [
            "..12F.",
            ".12F..",
            "12F...",
            ".12F..",
            "12F...",
        ], cm)
        _draw_pattern(g, 5, 25, [
            ".F1F",
            "F12F",
            ".F2F",
        ], cm)

    elif frame_name == "P2_1_aim":
        _draw_pattern(g, 41, 7, [
            "..FFGPQF....",
            ".FGGPPQQFF..",
            ".FAQQQQQRRF.",
            "..FAGQQ..RRF",
            "..........RF",
            "...........F",
        ], plume_cm)
        _draw_pattern(g, 21, 15, [
            ".FFFFFFFFFF.",
            "FMMNNNNNNNOF",
            "FMNSSSSNNNOF",
            "FMMNNNNNNNOF",
            "FOOOOOOOOOOF",
        ], box_cm)
        _draw_pattern(g, 7, 18, [
            ".1122FF.",
            "F1233F..",
            "11223FF.",
            "F1233F..",
            ".1122FF.",
        ], cm)
        _draw_pattern(g, 21, 30, [
            ".F1F",
            "F12F",
            ".F2F",
        ], cm)

    elif frame_name == "P2_2_fire":
        _draw_pattern(g, 42, 7, [
            "..FFGPQF....",
            ".FGGPPQQFF..",
            ".FAQQQQQRRF.",
            "..FAGQQ..RRF",
            "..........RF",
            "...........F",
        ], plume_cm)
        _draw_pattern(g, 22, 15, [
            ".FFFFFFFFFF.",
            "FMMNNNNNNNOF",
            "FMNSSSSNNNOF",
            "FMMNNNNNNNOF",
            "FOOOOOOOOOOF",
        ], box_cm)
        _draw_pattern(g, 9, 18, [
            ".1A1F.",
            "A11AF.",
            ".1A1F.",
            "A11AF.",
            ".1A1F.",
        ], cm)
        _draw_pattern(g, 21, 30, [
            ".F1F",
            "F12F",
            ".F2F",
        ], cm)

    elif frame_name == "P2_0_ready":
        _draw_pattern(g, 40, 8, [
            "..FFGPQF...",
            ".FGGPPQQFF.",
            ".FAQQQQQRRF",
            "..FAGQ..RRF",
        ], plume_cm)
        _draw_pattern(g, 19, 14, [
            ".FFFFFFFF.",
            "FMMNNNNNOF",
            "FMNSSSNNNF",
            "FOOOOOOOOF",
        ], box_cm)

    elif frame_name in ("P3_0_dodge", "P3_1_block"):
        _draw_pattern(g, 41, 8, [
            "..FFGPQF...",
            ".FGGPPQQFF.",
            ".FAQQQQQRRF",
        ], plume_cm)

    return g


def _build_b1_hexu(orig_hexu: bytes) -> bytes:
    assert len(orig_hexu) == 189504, f"Unexpected HEX/HEXU.BIN size {len(orig_hexu)}"
    src_base = 16 * 3744  # HEXU[16] 弩騎兵 (13 x 288B = 3744B)
    entry = bytearray()
    for f in range(13):
        grid = _decode_4bpp(orig_hexu, src_base + f * 288, 24, 24)
        t_grid = _transform_hexu_b1(grid, f)
        entry.extend(_encode_4bpp(t_grid))
    assert len(entry) == 3744
    return orig_hexu + bytes(entry)


def _build_b1_hexc(orig_hexc: bytes, hexc_offs: tuple) -> bytes:
    assert len(orig_hexc) == 903584, f"Unexpected HEX/HEXC.BIN size {len(orig_hexc)}"
    assert hexc_offs[49] == 903584, f"Unexpected hexc_offs[49]={hexc_offs[49]}"
    base16 = hexc_offs[16]
    base5  = hexc_offs[5]
    assert hexc_offs[17] - base16 == 17440, f"Unexpected HEXC[16] size {hexc_offs[17] - base16}"

    entry = bytearray()
    # +0x0000: 32B palette (copied from HEXC[16])
    entry.extend(orig_hexc[base16 : base16 + 0x20])

    # +0x0020: Part 1 (3 x 48x48 = 3456B)
    for i, fname in enumerate(("P1_0_idle", "P1_1_rearing", "P1_2_hurt")):
        g = _decode_4bpp(orig_hexc, base16 + 0x20 + i * 1152, 48, 48)
        entry.extend(_encode_4bpp(_transform_hexc_b1(g, fname)))

    # +0x0DA0: Part 2 (3 x 64x64 = 6144B)
    for i, fname in enumerate(("P2_0_ready", "P2_1_aim", "P2_2_fire")):
        g = _decode_4bpp(orig_hexc, base16 + 0xDA0 + i * 2048, 64, 64)
        entry.extend(_encode_4bpp(_transform_hexc_b1(g, fname)))

    # +0x25A0: Part 3 (2 x 64x64 = 4096B)
    for i, fname in enumerate(("P3_0_dodge", "P3_1_block")):
        g = _decode_4bpp(orig_hexc, base16 + 0x25A0 + i * 2048, 64, 64)
        entry.extend(_encode_4bpp(_transform_hexc_b1(g, fname)))

    # +0x35A0: Part 4 (48x48 triple-volley launch, 1152B) copied from HEXC[5] 連弩兵!
    entry.extend(orig_hexc[base5 + 0x35A0 : base5 + 0x35A0 + 1152])
    # +0x3A20: Part 5 (5 x 32x32 triple-volley flying arrows, 2560B) copied from HEXC[5] 連弩兵!
    entry.extend(orig_hexc[base5 + 0x3A20 : base5 + 0x3A20 + 2560])

    assert len(entry) == 17440
    return orig_hexc + bytes(entry)


# =========================================================================
# Table Relocations & Strategy Table Stride Expansion (56x40 -> 56x64)
# =========================================================================

def _repoint_refs(patcher, old_va: int, new_va: int, refs: List[int], label: str):
    old_b = struct.pack(">I", old_va)
    new_b = struct.pack(">I", new_va)
    for rva in refs:
        expect_and_write(patcher, rva, old_b, new_b, f"{label}@0x{rva:08X}")


def _expand_strategy_table_64(patcher) -> int:
    """
    Relocate 56x40 strategy learn table (0x00284734) -> 56x64 (3,584 B) in tail
    (with columns 40..63 = 0) and convert all 6 callers' stride from 40 -> 64 in-place!
    """
    orig_tbl = read_at_va(patcher, STRAT_TBL_VA, 56 * 40)
    new_tbl = bytearray(56 * 64)
    for s in range(56):
        new_tbl[s * 64 : s * 64 + 40] = orig_tbl[s * 40 : s * 40 + 40]
    new_tbl_va = patcher.alloc_tail(bytes(new_tbl), align=4)

    # Update all 6 literal pool pointers
    _repoint_refs(patcher, STRAT_TBL_VA, new_tbl_va, STRAT_TBL_REFS, "harcher3 strat_tbl")

    # Caller 1 (0x0021224C..0x00212255):
    #   4008 (shll2 r0), 303C (add r3, r0), D321 (mov.l), 4008 (shll2 r0), 4000 (shll r0)
    # -> 4008 (shll2 r0), 0009 (nop),       D321 (mov.l), 4008 (shll2 r0), 4008 (shll2 r0)  [= *64!]
    expect_and_write(
        patcher, 0x0021224C,
        struct.pack(">5H", 0x4008, 0x303C, 0xD321, 0x4008, 0x4000),
        struct.pack(">5H", 0x4008, 0x0009, 0xD321, 0x4008, 0x4008),
        "harcher3 strat_stride_1",
    )

    # Caller 2 (0x002206EC): 7B28 (add #40, r11) -> 7B40 (add #64, r11)
    expect_and_write(
        patcher, 0x002206EC,
        struct.pack(">H", 0x7B28),
        struct.pack(">H", 0x7B40),
        "harcher3 strat_stride_2",
    )

    # Caller 3 (0x00220D82..0x00220D8B):
    #   4308 (shll2 r3), 332C (add r2, r3), 4308 (shll2 r3), 52FA (mov.l @(40,r15),r2), 4300 (shll r3)
    # -> 4308 (shll2 r3), 0009 (nop),       4308 (shll2 r3), 52FA (unchanged),          4308 (shll2 r3)
    expect_and_write(
        patcher, 0x00220D82,
        struct.pack(">5H", 0x4308, 0x332C, 0x4308, 0x52FA, 0x4300),
        struct.pack(">5H", 0x4308, 0x0009, 0x4308, 0x52FA, 0x4308),
        "harcher3 strat_stride_3",
    )

    # Caller 4 (3x unrolled loop at 0x00234EC4, 0x00234F1A, 0x00234F70):
    #   4008 (shll2 r0), 303C (add r3, r0), 4008 (shll2 r0), 4000 (shll r0)
    # -> 4008, 0009, 4008, 4008  [= *64!]
    for idx, va in enumerate((0x00234EC4, 0x00234F1A, 0x00234F70), 1):
        expect_and_write(
            patcher, va,
            struct.pack(">4H", 0x4008, 0x303C, 0x4008, 0x4000),
            struct.pack(">4H", 0x4008, 0x0009, 0x4008, 0x4008),
            f"harcher3 strat_stride_4_{idx}",
        )

    # Caller 5 (0x00239C3C..0x00239C45):
    #   4008 (shll2 r0), 303C (add r3, r0), D33B (mov.l), 4008 (shll2 r0), 4000 (shll r0)
    # -> 4008, 0009, D33B, 4008, 4008
    expect_and_write(
        patcher, 0x00239C3C,
        struct.pack(">5H", 0x4008, 0x303C, 0xD33B, 0x4008, 0x4000),
        struct.pack(">5H", 0x4008, 0x0009, 0xD33B, 0x4008, 0x4008),
        "harcher3 strat_stride_5",
    )

    # Caller 6 (0x0023AA1E add #40, r2 -> add #64, r2; 0x0023AA4C 0x08C0 -> 0x0E00 = 56*64)
    expect_and_write(
        patcher, 0x0023AA1E,
        struct.pack(">H", 0x7228),
        struct.pack(">H", 0x7240),
        "harcher3 strat_stride_6_step",
    )
    expect_and_write(
        patcher, 0x0023AA4C,
        struct.pack(">H", 0x08C0),
        struct.pack(">H", 0x0E00),
        "harcher3 strat_stride_6_end",
    )
    return new_tbl_va


def apply_horse_archer_t3(ctx) -> Dict[str, Any]:
    patcher = ctx.patcher
    fc = ctx.font_compiler
    assert fc is not None, "horse_archer_t3 requires font_compiler"

    orig_core = Path(ctx.config.get("orig_core_dir", Path(__file__).resolve().parent.parent.parent / "build/orig_core"))
    orig_hexu = ctx.overrides.get("HEX/HEXU.BIN") or (orig_core / "HEX/HEXU.BIN").read_bytes()
    orig_hexc = ctx.overrides.get("HEX/HEXC.BIN") or (orig_core / "HEX/HEXC.BIN").read_bytes()

    # 1. Generate & register Option B1 HEXU.BIN & HEXC.BIN
    orig_hexc_offs = struct.unpack(">50I", read_at_va(patcher, HEXC_OFFS_TBL_VA, 200))
    new_hexu = _build_b1_hexu(orig_hexu)
    new_hexc = _build_b1_hexc(orig_hexc, orig_hexc_offs)
    ctx.overrides["HEX/HEXU.BIN"] = new_hexu
    ctx.overrides["HEX/HEXC.BIN"] = new_hexc

    # 2. Relocate & extend all class/anim tables
    # 2a. Class Names (43 -> 44 pointers)
    name_va = patcher.alloc_tail(fc.encode_prg_str(CLASS_NAME_TC) + b"\x00", align=4)
    orig_names = read_at_va(patcher, CLASS_NAME_TBL_VA, 43 * 4)
    new_names_va = patcher.alloc_tail(orig_names + struct.pack(">I", name_va), align=4)
    _repoint_refs(patcher, CLASS_NAME_TBL_VA, new_names_va, CLASS_NAME_REFS, "harcher3 class_names")

    # 2b. Base MOV (40 -> 44 bytes, [43] = 7)
    orig_mov = read_at_va(patcher, BASE_MOV_TBL_VA, 40)
    new_mov_va = patcher.alloc_tail(orig_mov + bytes([0, 0, 0, 7]), align=4)
    _repoint_refs(patcher, BASE_MOV_TBL_VA, new_mov_va, BASE_MOV_REFS, "harcher3 base_mov")

    # 2c. Base SPD (40 -> 44 bytes, [43] = 7)
    orig_spd = read_at_va(patcher, BASE_SPD_TBL_VA, 40)
    new_spd_va = patcher.alloc_tail(orig_spd + bytes([0, 0, 0, 7]), align=4)
    _repoint_refs(patcher, BASE_SPD_TBL_VA, new_spd_va, BASE_SPD_REFS, "harcher3 base_spd")

    # 2d. Move Type (in-place [43] = 1 cavalry)
    expect_and_write(
        patcher, MOVE_TYPE_TBL_VA + CLASS_ID_T3,
        bytes([0x00]), bytes([0x01]),
        "harcher3 move_type_43",
    )

    # 2e. Attack Range (40 -> 44 bytes, [43] = 3)
    orig_rng = read_at_va(patcher, ATK_RANGE_TBL_VA, 40)
    new_rng_va = patcher.alloc_tail(orig_rng + bytes([0, 0, 0, 3]), align=4)
    _repoint_refs(patcher, ATK_RANGE_TBL_VA, new_rng_va, ATK_RANGE_REFS, "harcher3 atk_range")

    # 2f. Combat Kind (in-place [43] = 2 ranged, matching [15]=[16]=2)
    expect_and_write(
        patcher, COMBAT_KIND_VA + CLASS_ID_T3,
        bytes([0x00]), bytes([0x02]),
        "harcher3 combat_kind_43",
    )

    # 2g. Anim Kind (47 -> 50 bytes, [49] = 2 ranged)
    orig_ak = read_at_va(patcher, ANIM_KIND_TBL_VA, 47)
    new_ak_va = patcher.alloc_tail(orig_ak + bytes([0, 0, 2]), align=4)
    _repoint_refs(patcher, ANIM_KIND_TBL_VA, new_ak_va, ANIM_KIND_REFS, "harcher3 anim_kind")

    # 2h. HEXC Offset Table (50 -> 51 uint32s; [49] = 903584, [50] = 921024)
    new_hexc_offs_va = patcher.alloc_tail(
        struct.pack(">51I", *orig_hexc_offs, len(new_hexc)), align=4
    )
    _repoint_refs(patcher, HEXC_OFFS_TBL_VA, new_hexc_offs_va, HEXC_OFFS_REFS, "harcher3 hexc_offs")

    # 2i. Strategy Learn Table (56x40 -> 56x64)
    new_strat_va = _expand_strategy_table_64(patcher)

    # =========================================================================
    # 3. Install 8 Verified SH-2 Hooks
    # =========================================================================

    # Hook 1: class_group (0x00210A70, 12B, mod4==0): classId == 43 -> return 5!
    orig_cg = struct.pack(">6H", 0x4F22, 0x654C, 0x6053, 0x8811, 0x8B02, 0x4F26)

    def build_cg(a: SH2Asm):
        a.extu_b(4, 5)
        a.mov(5, 0)
        a.cmp_eq_imm(CLASS_ID_T3)
        a.bf("not_t3")
        a.rts()
        a.mov_imm(5, 0)             # Horse Archer group = 5
        a.label("not_t3")
        a.stsl_pr()
        a.cmp_eq_imm(17)
        a.bf("resume_cg")
        a.ldsl_pr()
        a.rts()
        a.mov_imm(7, 0)
        a.label("resume_cg")
        a.mov_l_pc(0x00210A80, 1)
        a.jmp(1)
        a.nop()

    hk_cg_va = emit_tail_code(patcher, build_cg)
    expect_and_write(
        patcher, 0x00210A70, orig_cg,
        make_jump_trampoline(0x00210A70, hk_cg_va, reg=0),
        "harcher3 hook_class_group",
    )

    # Hook 2: weapon_group_5 (0x00210FD4, 12B, mod4==0): 15->7, 43->9, else->8!
    orig_wg = struct.pack(">6H", 0x60E3, 0x880F, 0x8B04, 0xE007, 0x7F04, 0x4F26)

    def build_wg(a: SH2Asm):
        a.mov(14, 0)
        a.cmp_eq_imm(15)
        a.bt("ret_7")
        a.cmp_eq_imm(CLASS_ID_T3)
        a.bt("ret_9")
        a.mov_imm(8, 0)
        a.bra("epilogue")
        a.nop()
        a.label("ret_7")
        a.bra("epilogue")
        a.mov_imm(7, 0)
        a.label("ret_9")
        a.mov_imm(9, 0)             # 弓 + 弩 + 連弩 (#60..#65)!
        a.label("epilogue")
        a.add_imm(4, 15)
        a.ldsl_pr()
        a.rts()
        a.pop(14)

    hk_wg_va = emit_tail_code(patcher, build_wg)
    expect_and_write(
        patcher, 0x00210FD4, orig_wg,
        make_jump_trampoline(0x00210FD4, hk_wg_va, reg=0),
        "harcher3 hook_weapon_group_5",
    )

    # Hook 3: promo_check (0x00210B0C, 12B, mod4==0):
    #   if classId == 16 && (MOD_FLAGS_VA & 0x02) -> check Lv >= 30 @ 0x00210B82!
    orig_pc = struct.pack(">6H", 0x665C, 0x604C, 0xE128, 0x3012, 0x893C, 0x4000)

    def build_pc(a: SH2Asm):
        a.extu_b(5, 6)              # r6 = level
        a.extu_b(4, 0)              # r0 = classId
        a.cmp_eq_imm(16)
        a.bf("orig_check")
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_HARCHER3)
        a.bt("orig_16")
        # Mod enabled & classId == 16 -> Lv.30 promotion check @ 0x00210B82!
        a.mov_l_pc(0x00210B82, 1)
        a.jmp(1)
        a.nop()
        a.label("orig_16")
        a.mov_imm(16, 0)
        a.label("orig_check")
        a.mov_imm(40, 1)
        a.cmp_hs(1, 0)
        a.bt("max_tier")
        a.shll(0)
        a.mov_l_pc(0x00210B18, 1)
        a.jmp(1)
        a.nop()
        a.label("max_tier")
        a.rts()
        a.mov_imm(2, 0)

    hk_pc_va = emit_tail_code(patcher, build_pc)
    expect_and_write(
        patcher, 0x00210B0C, orig_pc,
        make_jump_trampoline(0x00210B0C, hk_pc_va, reg=0),
        "harcher3 hook_promo_check",
    )

    # Hook 4: promote_officer (0x0021263E, 10B, mod4==2):
    #   Inspect OLD classId BEFORE incrementing <=15 so 15->16 NEVER double-jumps to 43!
    orig_po = struct.pack(">5H", 0xE026, 0x00EC, 0xE20F, 0x633C, 0x3327)
    # Wait: check exact words at 0x0021263E..0x00212647:
    #   0021263e: e026  mov #38, r0
    #   00212640: 03ec  mov.b @(r0, r14), r3
    #   00212642: e20f  mov #15, r2
    #   00212644: 633c  extu.b r3, r3
    #   00212646: 3327  cmp/gt r2, r3
    orig_po = struct.pack(">5H", 0xE026, 0x03EC, 0xE20F, 0x633C, 0x3327)

    def build_po(a: SH2Asm):
        a.mov_imm(38, 0)
        a.mov_b_ld_r0(14, 3)        # r3 = OLD classId
        a.extu_b(3, 3)
        a.mov(3, 0)
        a.cmp_eq_imm(16)
        a.bf("not_16")
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_HARCHER3)
        a.bt("resume_gt15")
        # Promote 16 (弩騎兵) -> 43 (連弩騎兵) and jump to unequip check @ 0x00212690!
        a.mov_imm(38, 0)
        a.mov_imm(CLASS_ID_T3, 1)
        a.mov_b_st_r0(1, 14)
        a.mov_l_pc(0x00212690, 2)
        a.jmp(2)
        a.nop()
        a.label("not_16")
        a.mov_imm(15, 2)
        a.cmp_gt(2, 3)              # T = (r3 > 15)
        a.bt("resume_gt15")
        # Normal <= 15: increment by 1 and jump straight to 0x00212690!
        a.add_imm(1, 3)
        a.mov_imm(38, 0)
        a.mov_b_st_r0(3, 14)
        a.mov_l_pc(0x00212690, 2)
        a.jmp(2)
        a.nop()
        a.label("resume_gt15")
        a.mov_l_pc(0x00212652, 2)
        a.jmp(2)
        a.nop()

    hk_po_va = emit_tail_code(patcher, build_po)
    expect_and_write(
        patcher, 0x0021263E, orig_po,
        make_jump_trampoline(0x0021263E, hk_po_va, reg=0),
        "harcher3 hook_promote_officer",
    )

    # Hook 5: GET_BATTLE_ANIM_SPRITE_ID non-hero path (0x0021C98E, 10B, mod4==2):
    #   Remaps normal classId == 43 -> 49 without colliding with Cao Cao's hero sprite 43!
    orig_ba = struct.pack(">5H", 0xE338, 0xD20B, 0x2F42, 0x6442, 0x243F)

    def build_ba(a: SH2Asm):
        # Replay 0x0021C98E..0x0021C9A4: call 0x002127C6(OFFICER_RAM + (@r4)*56)
        a.mov_imm(56, 3)
        a.mov_l_pc(OFFICER_RAM, 2)
        a.mov_l_st(4, 15)
        a.mov_l_ld(4, 4)
        a.muls_w(3, 4)
        a.mov_l_pc(0x002127C6, 3)
        a.sts_macl(4)
        a.exts_w(4, 4)
        a.jsr(3)
        a.add(2, 4)
        a.extu_b(0, 0)
        a.cmp_eq_imm(CLASS_ID_T3)
        a.bf("keep_id")
        a.mov_imm(HEXC_ANIM_ID_T3, 0)
        a.label("keep_id")
        a.mov(0, 5)
        a.mov_l_pc(0x0021C9A6, 3)
        a.jmp(3)
        a.mov(0, 4)                 # delay slot: r4 = anim_id

    hk_ba_va = emit_tail_code(patcher, build_ba)
    expect_and_write(
        patcher, 0x0021C98E, orig_ba,
        make_jump_trampoline(0x0021C98E, hk_ba_va, reg=0),
        "harcher3 hook_battle_anim_id",
    )

    # Hook 6: HEXC_LOADER Part 4/5 check (0x0022C52E, 12B, mod4==2 -> 10B + nop):
    #   Branch r0 == 15, 16, OR 49 -> 0x0022C560 (uploads triple-volley arrows)!
    orig_hc = struct.pack(">6H", 0x880F, 0x8916, 0x8810, 0x8914, 0xA026, 0x0009)

    def build_hc(a: SH2Asm):
        a.cmp_eq_imm(15)
        a.bt("do_ranged")
        a.cmp_eq_imm(16)
        a.bt("do_ranged")
        a.cmp_eq_imm(HEXC_ANIM_ID_T3)
        a.bt("do_ranged")
        a.mov_l_pc(0x0022C586, 1)
        a.jmp(1)
        a.nop()
        a.label("do_ranged")
        a.mov_l_pc(0x0022C560, 1)
        a.jmp(1)
        a.nop()

    hk_hc_va = emit_tail_code(patcher, build_hc)
    expect_and_write(
        patcher, 0x0022C52E, orig_hc,
        make_jump_trampoline(0x0022C52E, hk_hc_va, reg=1) + struct.pack(">H", 0x0009),
        "harcher3 hook_hexc_loader",
    )

    # Hook 7: GET_HEXU_ID (0x002321A8, 12B, mod4==0):
    #   classId == 43 -> return 55 (maps to VDP1 slots 152 & 153)!
    orig_hu = struct.pack(">6H", 0x6043, 0xE128, 0x3012, 0x8934, 0x4000, 0x6103)

    def build_hu(a: SH2Asm):
        a.mov(4, 0)
        a.cmp_eq_imm(CLASS_ID_T3)
        a.bf("not_43")
        a.rts()
        a.mov_imm(HEXU_UNIT_ID_T3, 0)
        a.label("not_43")
        a.mov_imm(40, 1)
        a.cmp_hs(1, 0)
        a.bt("fallback_ret")
        a.shll(0)
        a.mov_l_pc(0x002321B4, 2)
        a.jmp(2)
        a.mov(0, 1)
        a.label("fallback_ret")
        a.mov_l_pc(0x0023221A, 2)
        a.jmp(2)
        a.nop()

    hk_hu_va = emit_tail_code(patcher, build_hu)
    expect_and_write(
        patcher, 0x002321A8, orig_hu,
        make_jump_trampoline(0x002321A8, hk_hu_va, reg=0),
        "harcher3 hook_get_hexu_id",
    )

    # Hook 8: HEXU_LOADER tail (0x0023B618, 14B, mod4==0 -> 12B + nop):
    #   Upload appended 3,744B HEXU[49] at @r14 into free VDP1 slots 152 & 153!
    orig_hl = struct.pack(">7H", 0xD72F, 0xE640, 0x9452, 0x2F72, 0xD32E, 0x430B, 0xE570)

    def build_hl(a: SH2Asm):
        # At entry: r14 = 0x060B0000 + 189504, r13 = 0x0025A402, r11 = 152!
        # Slot 152: 24 x 144 (1,728 bytes)
        a.push(14)                  # sp+4 = data ptr
        a.mov_w_pc(144, 2)
        a.push(2)                   # sp+0 = height 144
        a.mov_w_pc(152, 4)          # r4 = VDP1 slot 152
        a.mov_imm(0, 5)
        a.mov_imm(0, 6)
        a.jsr(13)
        a.mov_imm(24, 7)            # delay slot: width 24
        # Advance r14 by 1728 (0x06C0) -> Slot 153: 24 x 168 (2,016 bytes)
        a.mov_w_pc(0x06C0, 3)
        a.add(3, 14)
        a.push(14)                  # sp+4 = data ptr + 1728
        a.mov_w_pc(168, 2)
        a.push(2)                   # sp+0 = height 168
        a.mov_w_pc(153, 4)          # r4 = VDP1 slot 153
        a.mov_imm(0, 5)
        a.mov_imm(0, 6)
        a.jsr(13)
        a.mov_imm(24, 7)
        a.add_imm(16, 15)           # restore exact r15!
        # Replay original 0x0023B618..0x0023B624
        a.mov_l_pc(0x0028579B, 7)
        a.mov_imm(64, 6)
        a.mov_w_pc(256, 4)
        a.mov_l_st(7, 15)
        a.mov_l_pc(0x002592C4, 3)
        a.jsr(3)
        a.mov_imm(112, 5)
        a.mov_l_pc(0x0023B626, 1)
        a.jmp(1)
        a.nop()

    hk_hl_va = emit_tail_code(patcher, build_hl)
    expect_and_write(
        patcher, 0x0023B618, orig_hl,
        make_jump_trampoline(0x0023B618, hk_hl_va, reg=0) + struct.pack(">H", 0x0009),
        "harcher3 hook_hexu_loader_tail",
    )

    info = {
        "class_id": CLASS_ID_T3,
        "class_name": CLASS_NAME_TC,
        "sprite_variant": "B1 (白馬銀鎧・近衛連弩)",
        "hexu_size": len(new_hexu),
        "hexc_size": len(new_hexc),
        "tables": {
            "class_names": hex(new_names_va),
            "base_mov": hex(new_mov_va),
            "base_spd": hex(new_spd_va),
            "atk_range": hex(new_rng_va),
            "anim_kind": hex(new_ak_va),
            "hexc_offs": hex(new_hexc_offs_va),
            "strat_tbl_64": hex(new_strat_va),
        },
        "hooks": {
            "class_group": hex(hk_cg_va),
            "weapon_group_5": hex(hk_wg_va),
            "promo_check": hex(hk_pc_va),
            "promote_officer": hex(hk_po_va),
            "battle_anim_id": hex(hk_ba_va),
            "hexc_loader": hex(hk_hc_va),
            "get_hexu_id": hex(hk_hu_va),
            "hexu_loader_tail": hex(hk_hl_va),
        },
    }
    print(f"  [horse_archer_t3] PASS #43 {CLASS_NAME_TC} + B1 HEXU({len(new_hexu):,}B)/HEXC({len(new_hexc):,}B) + 8 hooks + 56x64 strat table")
    return info

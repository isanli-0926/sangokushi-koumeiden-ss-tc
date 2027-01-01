#!/usr/bin/env python3
"""
Step 1 Verified Original ROM Bug Fixes for SEGA SATURN《三國志孔明傳》(T-7629G V1.000).

All patches strictly verify original Saturn SH-2 / data bytes before writing and
preserve all classic benign exploits (double Qinglong blade, dual band EXP farm,
retreat-keep-EXP).

Included fixes:
  - BUG-01: Dodge/hit-rate unsigned underflow in physical combat (VA 0x0021D4D4..0x0021D4F1)
  - BUG-02: Inverted parry damage-reduction branch + byte wrap (VA 0x0021D5C2 & 0x0021D5EE)
  - BUG-03: Dead null-unit sentinel extu.b vs 0x0000FFFF (VA 0x0021D488, 0x00221BCC, 0x0023F33C)
  - BUG-04: Equipment slot loop mismatch (13 -> 3 on INT/ATK/DEF/MOV; keeps 13 for HP-regen books)
  - BUG-05: Supply unit promotion (食糧隊 27 -> 物資隊 28) strategy inheritance (VA 0x00284734)
  - BUG-06: Restore 2 unobtainable formal strategy scrolls (#139 大山嵐の書, #145 大洪水の書)
            into late-game item shops (#22 五丈原 & #24 函谷関)
            (Note: #90 方士服 deferred to Step 2; #57 楚琴弩 is legitimately gifted by Huang Zhong in SNR3D@0x1DE7 on IF route)
"""

import struct
from typing import Any, Dict

PRG_BASE = 0x00204000


def _read_at_va(patcher, va: int, length: int) -> bytes:
    off = va - PRG_BASE
    return bytes(patcher.buf[off : off + length])


def _expect_and_write(patcher, va: int, expected: bytes, replacement: bytes, label: str):
    assert len(expected) == len(replacement), f"[{label}] length mismatch"
    actual = _read_at_va(patcher, va, len(expected))
    if actual != expected:
        raise AssertionError(
            f"[{label}] Original byte mismatch at VA 0x{va:08X}!\n"
            f"  expected: {expected.hex()}\n"
            f"  actual:   {actual.hex()}"
        )
    patcher.write_at_va(va, replacement)


def fix_bug01_dodge_underflow(patcher) -> Dict[str, Any]:
    """
    Fix signed speed-diff & hit-rate floor [5, 100] at VA 0x0021D4D4..0x0021D4F1.

    Original bug:
      - `extu.b` zero-extended signed (def_spd - atk_spd)
      - `sub r0, r11` allowed hit_rate = 100 - dodge to go negative (0xFFFFFFxx),
        turning unsigned `cmp/hs r2, r0` at 0x0021D52E into 100% GUARANTEED HIT!

    In-place replacement (exact 30 bytes = 15 SH-2 instructions):
      0021D4D4: 640C  extu.b r0, r4          ; r4 = defender_level (0..99)
      0021D4D6: 4409  shlr2 r4               ; r4 = def_lv >> 2
      0021D4D8: 4401  shlr r4                ; r4 = def_lv >> 3 (0..12)
      0021D4DA: 84F4  mov.b @(4, r15), r0    ; r0 = sign-extended int8(def_spd - atk_spd)
      0021D4DC: 4015  cmp/pl r0              ; T = (diff > 0) signed
      0021D4DE: 8B07  bf 0x0021D4F0          ; diff <= 0 -> keep r11 = 100 (100% hit)
      0021D4E0: 204E  mulu.w r4, r0          ; macl = diff * (def_lv / 8)
      0021D4E2: 001A  sts macl, r0           ; r0 = dodge
      0021D4E4: 3B08  sub r0, r11            ; r11 = 100 - dodge (signed)
      0021D4E6: E005  mov #5, r0             ; floor = 5% minimum hit rate
      0021D4E8: 3B03  cmp/ge r0, r11         ; T = (hit_rate >= 5) signed
      0021D4EA: 8901  bt 0x0021D4F0          ; >= 5 -> store
      0021D4EC: 6B03  mov r0, r11            ; clamp to 5
      0021D4EE: 0009  nop
      0021D4F0: 1FB1  mov.l r11, @(4, r15)   ; store clamped hit_rate in [5, 100]
    """
    va = 0x0021D4D4
    orig = struct.pack(
        ">15H",
        0x600C, 0x4011, 0x8900, 0x7007, 0x4021, 0x4021, 0x4021, 0x6403,
        0x84F4, 0x644C, 0x600C, 0x204E, 0x001A, 0x3B08, 0x1FB1,
    )
    fixed = struct.pack(
        ">15H",
        0x640C, 0x4409, 0x4401, 0x84F4, 0x4015, 0x8B07, 0x204E, 0x001A,
        0x3B08, 0xE005, 0x3B03, 0x8901, 0x6B03, 0x0009, 0x1FB1,
    )
    _expect_and_write(patcher, va, orig, fixed, "BUG-01 dodge_underflow")
    return {"va": hex(va), "hit_rate_floor": 5}


def fix_bug02_parry_inverted(patcher) -> Dict[str, Any]:
    """
    Fix inverted parry branch & uint8 wrap in physical combat @ 0x0021D5C0..0x0021D5F4.

    Original bug:
      - `0x0021D5C0: cmp/hi r13, r14` (T = def > atk) followed by `bf/s 0x0021D5E0`!
        So def > atk branched to r4 = 0 (0% reduction), while def <= atk computed
        negative (def - atk) and `extu.b` zero-extended it to 1..255!
      - `0x0021D5EE: extu.b r4, r0` also wrapped (def - atk) >= 256 modulo 256.

    Fix:
      - `0x0021D5C2`: `8F0D` (bf/s) -> `8D0D` (bt/s)
      - `0x0021D5EE`: `604C` (extu.b r4, r0) -> `6043` (mov r4, r0)
    """
    _expect_and_write(
        patcher,
        0x0021D5C0,
        struct.pack(">5H", 0x3ED6, 0x8F0D, 0x61B3, 0xA00D, 0xE400),
        struct.pack(">5H", 0x3ED6, 0x8D0D, 0x61B3, 0xA00D, 0xE400),
        "BUG-02 parry_branch",
    )
    _expect_and_write(
        patcher,
        0x0021D5EE,
        struct.pack(">H", 0x604C),
        struct.pack(">H", 0x6043),
        "BUG-02 parry_nowrap",
    )
    return {"branch_va": "0x0021D5C2", "mov_va": "0x0021D5EE"}


def fix_bug03_null_unit_sentinel(patcher) -> Dict[str, Any]:
    """
    Fix all 3 dead null-unit checks comparing extu.b(0x0021C810()) against 0x0000FFFF.
    Verified sole literal-pool users:
      - 0x0021D374 -> pool 0x0021D488 (physical combat)
      - 0x00221B78 -> pool 0x00221BCC (strategy damage modifier)
      - 0x0023F250 -> pool 0x0023F33C (battle unit status/HP event modifier, 5 callers)
    """
    sites = [0x0021D488, 0x00221BCC, 0x0023F33C]
    for va in sites:
        _expect_and_write(
            patcher,
            va,
            struct.pack(">I", 0x0000FFFF),
            struct.pack(">I", 0x000000FF),
            f"BUG-03 null_unit_0x{va:08X}",
        )
    return {"pool_vas": [hex(v) for v in sites]}


def fix_bug04_equip_slot_loop(patcher) -> Dict[str, Any]:
    """
    Align battle INT/ATK/DEF/MOV equipment loops with get_unit_spd and all 5 UI stat
    previews (slots 0..2 = equipped Weapon/Armor/Mount only).
    Leaves HP-regen strategy book scanner @ 0x0021D7C2 untouched at 13 slots!
    """
    sites = {
        "get_unit_int": 0x00211852,
        "get_unit_atk": 0x00211CD6,
        "get_unit_def": 0x00211DC2,
        "get_unit_mov": 0x00211EEA,
    }
    for name, va in sites.items():
        _expect_and_write(
            patcher,
            va,
            struct.pack(">H", 0xE20D),  # mov #13, r2
            struct.pack(">H", 0xE203),  # mov #3, r2
            f"BUG-04 {name}",
        )
    # Sanity check: HP-regen book scanner stays at 13 slots!
    assert _read_at_va(patcher, 0x0021D7C2, 2) == struct.pack(">H", 0xE30D), (
        "BUG-04 sanity check: HP-regen book loop @ 0x0021D7C2 mismatch"
    )
    return {"patched_vas": {k: hex(v) for k, v in sites.items()}}


def fix_bug05_supply_class_strategies(patcher) -> Dict[str, Any]:
    """
    Make 物資隊 (class 28) inherit all 10 healing/support strategies from 食糧隊 (class 27)
    in the 56x40 strategy-learn table @ VA 0x00284734, keeping all 11 物資隊 strategies too.
    """
    tbl_va = 0x00284734
    inherited = []
    for strat_id in range(56):
        va27 = tbl_va + strat_id * 40 + 27
        va28 = tbl_va + strat_id * 40 + 28
        lv27 = _read_at_va(patcher, va27, 1)[0]
        lv28 = _read_at_va(patcher, va28, 1)[0]
        if lv27 > 0:
            new_lv28 = min(lv27, lv28) if lv28 > 0 else lv27
            if new_lv28 != lv28:
                patcher.write_at_va(va28, bytes([new_lv28]))
                inherited.append({"strategy_id": strat_id, "old_lv": lv28, "new_lv": new_lv28})
    assert len(inherited) == 10, f"Expected 10 strategy updates for class 28, got {len(inherited)}"
    return {"class_28_updates": len(inherited), "details": inherited}


def fix_bug06_missing_strategy_scrolls(patcher) -> Dict[str, Any]:
    """
    Restore the 2 unobtainable formal strategy scrolls (#139 大山嵐の書 & #145 大洪水の書,
    both priced 7,000 gold) into late-game item shops with free shelves:
      - Town #22 五丈原 item shop @ VA 0x002838D8 (12 -> 14 / 15 slots)
      - Town #24 函谷関 item shop @ VA 0x002838F6 ( 7 ->  9 / 15 slots)
    (#90 方士服 deferred to Step 2; #57 楚琴弩 verified obtainable via Huang Zhong retirement gift in SNR3D@0x1DE7.)
    """
    shops = [
        (
            "五丈原(item)",
            0x002838D8,
            bytes([132, 138, 144, 147, 162, 164, 166, 169, 171, 173, 174, 175, 255, 255, 255]),
            bytes([132, 138, 139, 144, 145, 147, 162, 164, 166, 169, 171, 173, 174, 175, 255]),
        ),
        (
            "函谷関(item)",
            0x002838F6,
            bytes([161, 162, 164, 166, 169, 171, 175, 255, 255, 255, 255, 255, 255, 255, 255]),
            bytes([139, 145, 161, 162, 164, 166, 169, 171, 175, 255, 255, 255, 255, 255, 255]),
        ),
    ]
    for label, va, orig, fixed in shops:
        _expect_and_write(patcher, va, orig, fixed, f"BUG-06 {label}")
    return {"shops_updated": [s[0] for s in shops], "items_restored": [139, 145]}


def apply_bugfixes(ctx) -> Dict[str, Any]:
    cfg = ctx.config.get("bugfix", {})
    p = ctx.patcher
    results = {}
    steps = [
        ("bug01_dodge_underflow", fix_bug01_dodge_underflow),
        ("bug02_parry_inverted", fix_bug02_parry_inverted),
        ("bug03_null_unit_sentinel", fix_bug03_null_unit_sentinel),
        ("bug04_equip_slot_loop", fix_bug04_equip_slot_loop),
        ("bug05_supply_class_strategies", fix_bug05_supply_class_strategies),
        ("bug06_missing_strategy_scrolls", fix_bug06_missing_strategy_scrolls),
    ]
    for key, fn in steps:
        if cfg.get(key, True):
            results[key] = fn(p)
            print(f"  [bugfix] PASS {key}: {results[key]}")
    return results

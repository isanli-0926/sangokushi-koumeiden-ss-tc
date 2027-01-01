#!/usr/bin/env python3
"""
SH-2 Machine-Code & Data Verification Suite for Step 1 Bug Fixes (BUG-01..BUG-06).

Executes the ACTUAL SH-2 instructions from both original and bugfix AP_MAIN.PRG
to prove BEFORE (bug reproduces) vs AFTER (bug fixed) across boundary cases,
and verifies all classic benign exploits remain 100% intact.
"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRG_BASE = 0x00204000
ORIG_PRG = ROOT / "build/orig_core/AP_MAIN.PRG"
PATCHED_PRG = ROOT / "build/patched_core/AP_MAIN.PRG"


def sx8(v: int) -> int:
    v &= 0xFF
    return v - 256 if v >= 128 else v


def sx32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def run_sh2_slice(
    prg: bytes,
    start_va: int,
    stop_va: int,
    regs: list,
    stack_mem: dict,
    udiv_va: int = 0x0025DE60,
    max_steps: int = 64,
):
    """Exact mini SH-2 big-endian interpreter for verifying combat math patches (incl. delay slots)."""
    r = [x & 0xFFFFFFFF for x in regs]
    t = 0
    macl = 0
    pc = start_va

    def read_u16(va):
        off = va - PRG_BASE
        return struct.unpack(">H", prg[off : off + 2])[0]

    def read_u32(va):
        off = va - PRG_BASE
        return struct.unpack(">I", prg[off : off + 4])[0]

    def exec_one(w, cur_pc):
        nonlocal t, macl
        hi = (w >> 12) & 0xF
        n = (w >> 8) & 0xF
        m = (w >> 4) & 0xF
        lo = w & 0xF
        imm8 = w & 0xFF
        imm12 = w & 0xFFF

        if w == 0x0009:  # nop
            return None
        if w == 0x001A:  # sts macl, r0
            r[0] = macl & 0xFFFFFFFF
            return None
        if hi == 0x1:  # mov.l rm, @(disp*4, rn)
            addr = (r[n] + lo * 4) & 0xFFFFFFFF
            stack_mem[addr] = r[m] & 0xFFFFFFFF
            return None
        if hi == 0x2 and lo == 0xE:  # mulu.w rm, rn
            macl = ((r[n] & 0xFFFF) * (r[m] & 0xFFFF)) & 0xFFFFFFFF
            return None
        if hi == 0x3:
            if lo == 0x3:  # cmp/ge rm, rn  (T = rn >= rm signed)
                t = 1 if sx32(r[n]) >= sx32(r[m]) else 0
                return None
            if lo == 0x6:  # cmp/hi rm, rn  (T = rn > rm unsigned)
                t = 1 if (r[n] & 0xFFFFFFFF) > (r[m] & 0xFFFFFFFF) else 0
                return None
            if lo == 0x8:  # sub rm, rn
                r[n] = (r[n] - r[m]) & 0xFFFFFFFF
                return None
            if lo == 0xC:  # add rm, rn
                r[n] = (r[n] + r[m]) & 0xFFFFFFFF
                return None
        if hi == 0x4:
            sub = w & 0xFF
            if sub == 0x01:  # shlr rn
                t = r[n] & 1
                r[n] = (r[n] & 0xFFFFFFFF) >> 1
                return None
            if sub == 0x09:  # shlr2 rn
                r[n] = (r[n] & 0xFFFFFFFF) >> 2
                return None
            if sub == 0x11:  # cmp/pz rn
                t = 1 if sx32(r[n]) >= 0 else 0
                return None
            if sub == 0x15:  # cmp/pl rn
                t = 1 if sx32(r[n]) > 0 else 0
                return None
            if sub == 0x18:  # shll8 rn
                r[n] = (r[n] << 8) & 0xFFFFFFFF
                return None
            if sub == 0x21:  # shar rn
                t = r[n] & 1
                r[n] = (sx32(r[n]) >> 1) & 0xFFFFFFFF
                return None
            if sub == 0x0B:  # jsr @rn (delayed!)
                target = r[n]
                assert target == udiv_va, f"Unexpected jsr target 0x{target:08X}"
                return ("jsr_udiv", cur_pc + 4)
        if hi == 0x6:
            if lo == 0x3:  # mov rm, rn
                r[n] = r[m] & 0xFFFFFFFF
                return None
            if lo == 0xC:  # extu.b rm, rn
                r[n] = r[m] & 0xFF
                return None
        if hi == 0x7:  # add #imm8, rn
            r[n] = (r[n] + sx8(imm8)) & 0xFFFFFFFF
            return None
        if hi == 0x8:
            if n == 0x4:  # mov.b @(disp, rm), r0 (sign-extended!)
                addr = (r[m] + lo) & 0xFFFFFFFF
                b = stack_mem[addr] & 0xFF
                r[0] = sx8(b) & 0xFFFFFFFF
                return None
            if n == 0x9:  # bt
                return ("jump", cur_pc + 4 + sx8(imm8) * 2) if t == 1 else None
            if n == 0xB:  # bf
                return ("jump", cur_pc + 4 + sx8(imm8) * 2) if t == 0 else None
            if n == 0xD:  # bt/s
                return ("djump", cur_pc + 4 + sx8(imm8) * 2) if t == 1 else None
            if n == 0xF:  # bf/s
                return ("djump", cur_pc + 4 + sx8(imm8) * 2) if t == 0 else None
        if hi == 0x9:  # mov.w @(disp, pc), rn (sign-extended!)
            ea = cur_pc + 4 + imm8 * 2
            v = read_u16(ea)
            r[n] = (v - 0x10000 if v >= 0x8000 else v) & 0xFFFFFFFF
            return None
        if hi == 0xA:  # bra (delayed!)
            d = imm12 - 4096 if imm12 >= 2048 else imm12
            return ("djump", cur_pc + 4 + d * 2)
        if hi == 0xD:  # mov.l @(disp, pc), rn
            ea = ((cur_pc + 4) & ~3) + imm8 * 4
            r[n] = read_u32(ea)
            return None
        if hi == 0xE:  # mov #imm8, rn
            r[n] = sx8(imm8) & 0xFFFFFFFF
            return None
        raise NotImplementedError(f"Unhandled SH-2 insn 0x{w:04X} at VA 0x{cur_pc:08X}")

    for _ in range(max_steps):
        if pc == stop_va:
            return r, stack_mem
        w = read_u16(pc)
        act = exec_one(w, pc)
        if act is None:
            pc += 2
        elif act[0] == "jump":
            pc = act[1]
        elif act[0] == "djump":
            ds = read_u16(pc + 2)
            assert exec_one(ds, pc + 2) is None
            pc = act[1]
        elif act[0] == "jsr_udiv":
            ds = read_u16(pc + 2)
            assert exec_one(ds, pc + 2) is None
            # Saturn SH-2 __udivsi3 @ 0x0025DE60: r0 = r1 / r0 (unsigned)
            assert r[0] != 0, "Division by zero!"
            r[0] = (r[1] & 0xFFFFFFFF) // (r[0] & 0xFFFFFFFF)
            pc = act[1]
    raise RuntimeError(f"Exceeded max_steps without reaching 0x{stop_va:08X} (pc=0x{pc:08X})")


def eval_hit_rate(prg: bytes, def_spd: int, atk_spd: int, def_lv: int) -> int:
    sp = 0x060F0000
    diff_u8 = (def_spd - atk_spd) & 0xFF
    regs = [0] * 16
    regs[0] = def_lv & 0xFF
    regs[11] = 100
    regs[15] = sp
    stack = {sp + 4: diff_u8}
    _, stack = run_sh2_slice(prg, 0x0021D4D4, 0x0021D4F2, regs, stack)
    return stack[sp + 4]


def count_hits_unsigned(hit_rate_u32: int) -> int:
    # Exact logic at 0x0021D52E: cmp/hs r2(hit_rate), r0(rand 0..99); bf hit
    return sum(1 for roll in range(100) if roll < (hit_rate_u32 & 0xFFFFFFFF))


def eval_parry_dmg(prg: bytes, atk: int, defense: int, dmg: int) -> int:
    regs = [0] * 16
    regs[11] = dmg
    regs[13] = atk
    regs[14] = defense
    r, _ = run_sh2_slice(prg, 0x0021D5C0, 0x0021D5F6, regs, {})
    return r[11]


def test_bug01(orig: bytes, patched: bytes):
    # 1. Prove original ROM reproduces the catastrophic underflow bug!
    orig_extreme = eval_hit_rate(orig, def_spd=18, atk_spd=2, def_lv=88)
    assert orig_extreme > 0xFFFF0000 and count_hits_unsigned(orig_extreme) == 100, (
        f"Expected original ROM underflow bug, got 0x{orig_extreme:08X}"
    )

    # 2. Prove patched ROM fixes ALL cases cleanly!
    cases = [
        # (def_spd, atk_spd, def_lv, expected_hit_rate)
        (5, 8, 40, 100),   # attacker faster -> 100% hit
        (6, 6, 80, 100),   # equal speed -> 100% hit
        (10, 2, 40, 60),   # normal dodge: 100 - 8*5 = 60%
        (10, 2, 88, 12),   # high dodge: 100 - 8*11 = 12%
        (12, 2, 80, 5),    # 100 - 10*10 = 0 -> clamped to 5% floor
        (18, 2, 88, 5),    # extreme dodge (was 100% hit bug!) -> clamped to 5% hit (95% dodge!)
        (30, 1, 99, 5),    # ultra extreme -> still 5%, zero underflow
    ]
    for ds, aspd, lv, exp in cases:
        got = eval_hit_rate(patched, ds, aspd, lv)
        assert got == exp and count_hits_unsigned(got) == exp, (
            f"BUG-01 failed for def_spd={ds}, atk_spd={aspd}, lv={lv}: got {got} (0x{got:08X}), expected {exp}"
        )
    print(f"[PASS] BUG-01 SH-2 execution: orig extreme=0x{orig_extreme:08X} (100% hit!) -> fixed={eval_hit_rate(patched,18,2,88)}% hit (95% dodge)")


def test_bug02(orig: bytes, patched: bytes):
    # 1. Prove original ROM has the inverted branch bug!
    assert eval_parry_dmg(orig, atk=100, defense=150, dmg=25) == 25, "Orig should have 0% reduction when def>atk"
    assert eval_parry_dmg(orig, atk=100, defense=99, dmg=50) == 25, "Orig should have bogus 50% cut when atk=def+1"

    # 2. Prove patched ROM computes proper parry reduction!
    assert eval_parry_dmg(patched, atk=100, defense=150, dmg=25) == (25 * 255) // 305  # 20
    assert eval_parry_dmg(patched, atk=100, defense=99, dmg=50) == 50                  # no bogus cut
    assert eval_parry_dmg(patched, atk=100, defense=100, dmg=50) == 50                 # equal -> no cut
    assert eval_parry_dmg(patched, atk=100, defense=400, dmg=100) == (100 * 255) // 555  # 45 (no mod-256 wrap!)
    print("[PASS] BUG-02 SH-2 execution: def>atk properly reduces dmg (25->20, 100->45), def<=atk unchanged (50->50)")


def test_bug03(orig: bytes, patched: bytes):
    for va in (0x0021D488, 0x00221BCC, 0x0023F33C):
        off = va - PRG_BASE
        assert struct.unpack(">I", orig[off : off + 4])[0] == 0x0000FFFF
        assert struct.unpack(">I", patched[off : off + 4])[0] == 0x000000FF
    print("[PASS] BUG-03 null-unit sentinels: 0x0021D488, 0x00221BCC & 0x0023F33C patched 0x0000FFFF -> 0x000000FF")


def test_bug04(orig: bytes, patched: bytes):
    for va in (0x00211852, 0x00211CD6, 0x00211DC2, 0x00211EEA):
        off = va - PRG_BASE
        assert struct.unpack(">H", orig[off : off + 2])[0] == 0xE20D
        assert struct.unpack(">H", patched[off : off + 2])[0] == 0xE203
    # Verify get_unit_spd is 3 and HP-regen strategy book scanner is STILL 13!
    assert struct.unpack(">H", patched[0x00211FF8 - PRG_BASE : 0x00211FFA - PRG_BASE])[0] == 0xE203
    assert struct.unpack(">H", patched[0x0021D7C2 - PRG_BASE : 0x0021D7C4 - PRG_BASE])[0] == 0xE30D
    print("[PASS] BUG-04 equip loops: INT/ATK/DEF/MOV/SPD unified to 3 slots; HP-regen books kept at 13 slots")


def test_bug05(orig: bytes, patched: bytes):
    tbl_off = 0x080734
    c27 = {s: patched[tbl_off + s * 40 + 27] for s in range(56) if patched[tbl_off + s * 40 + 27] > 0}
    c28 = {s: patched[tbl_off + s * 40 + 28] for s in range(56) if patched[tbl_off + s * 40 + 28] > 0}
    c28_orig = {s: orig[tbl_off + s * 40 + 28] for s in range(56) if orig[tbl_off + s * 40 + 28] > 0}
    # Every 食糧隊(27) strategy must be present in 物資隊(28) at <= its 食糧隊 learn level
    for s, lv in c27.items():
        assert s in c28 and c28[s] <= lv, f"Strategy {s} missing or regressed in class 28"
    # Every original 物資隊(28) strategy must still be present
    for s in c28_orig:
        assert s in c28, f"Original class 28 strategy {s} lost!"
    assert len(c28) == 19, f"Expected 19 strategies on 物資隊(28), got {len(c28)}"
    # Ensure no other class column changed
    for s in range(56):
        for c in range(40):
            if c != 28:
                assert patched[tbl_off + s * 40 + c] == orig[tbl_off + s * 40 + c]
    print(f"[PASS] BUG-05 物資隊(28) strategies: 11 -> {len(c28)} (all 10 食糧隊 heals inherited cleanly)")


def test_bug06(orig: bytes, patched: bytes):
    wzy = list(patched[0x07F8D8 : 0x07F8D8 + 15])
    hgg = list(patched[0x07F8F6 : 0x07F8F6 + 15])
    assert 139 in wzy and 145 in wzy and wzy[-1] == 255
    assert 139 in hgg and 145 in hgg and hgg[-1] == 255
    # Verify #57 楚琴弩 & #90 方士服 remain deferred to Step 2
    assert 57 not in wzy and 90 not in wzy and 57 not in hgg and 90 not in hgg
    print(f"[PASS] BUG-06 missing scrolls restored: 五丈原({len([x for x in wzy if x!=255])}/15), 函谷関({len([x for x in hgg if x!=255])}/15)")


def test_benign_exploits_preserved(orig: bytes, patched: bytes):
    # 1. Qinglong owner-lock routine @ 0x00211BD4..0x00211C14 untouched
    assert patched[0x00211BD4 - PRG_BASE : 0x00211C14 - PRG_BASE] == orig[0x00211BD4 - PRG_BASE : 0x00211C14 - PRG_BASE]
    # 2. Band (軍楽隊 class 29) MP-regen aura @ 0x0021D854..0x0021D908 untouched
    assert patched[0x0021D854 - PRG_BASE : 0x0021D908 - PRG_BASE] == orig[0x0021D854 - PRG_BASE : 0x0021D908 - PRG_BASE]
    # 3. Level-up EXP loop (EXP -= 100 & >= 100 re-loop) @ 0x002122AA..0x002122D4 untouched
    assert patched[0x002122AA - PRG_BASE : 0x002122D4 - PRG_BASE] == orig[0x002122AA - PRG_BASE : 0x002122D4 - PRG_BASE]
    # 4. Kongming vanilla lifespan constants (180/100/80) @ 0x0020F15E..0x0020F18A untouched
    assert patched[0x0020F15E - PRG_BASE : 0x0020F18A - PRG_BASE] == orig[0x0020F15E - PRG_BASE : 0x0020F18A - PRG_BASE]
    print("[PASS] Benign exploits preserved 100% (Qinglong, dual band MP aura, retreat-keep-EXP)")


def main():
    orig = ORIG_PRG.read_bytes()
    patched = PATCHED_PRG.read_bytes()
    test_bug01(orig, patched)
    test_bug02(orig, patched)
    test_bug03(orig, patched)
    test_bug04(orig, patched)
    test_bug05(orig, patched)
    test_bug06(orig, patched)
    test_benign_exploits_preserved(orig, patched)
    print("\nALL STEP 1 BUGFIX SH-2 & DATA VERIFICATION TESTS PASSED 100%!")


if __name__ == "__main__":
    main()

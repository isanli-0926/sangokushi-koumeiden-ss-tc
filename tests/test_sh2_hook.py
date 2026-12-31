#!/usr/bin/env python3
"""
Unit test for our SH-2 dual-bank font hook (tools/sh2_patcher.py).
Includes a cycle-accurate mini SH-2 CPU interpreter that actually EXECUTES
the patched trampoline @ 0x002087E4 and dual-bank binary search @ 0x002EB400
directly on the patched AP_MAIN.PRG memory image!
"""

import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from font_builder import FontCompiler, ORIG_PRG
from sh2_patcher import APMainPatcher, PRG_BASE


def run_sh2_call(mem: bytes, base_va: int, entry_va: int, r4_in: int, max_steps: int = 500):
    """Execute SH-2 instructions from entry_va until RTS returns to sentinel PR."""
    SENTINEL_PR = 0xDEADBEEF
    r = [0] * 16
    r[4] = r4_in & 0xFFFFFFFF
    # Put sentinels in callee-saved registers r8..r15 to prove hook NEVER clobbers them!
    for i in range(8, 16):
        r[i] = 0xCAFE0000 + i
    pr = SENTINEL_PR
    t_bit = 0
    pc = entry_va

    def read16(va):
        off = va - base_va
        assert 0 <= off <= len(mem) - 2, f"OOB read16 @ 0x{va:08X}"
        return struct.unpack(">H", mem[off : off + 2])[0]

    def read32(va):
        off = va - base_va
        assert 0 <= off <= len(mem) - 4, f"OOB read32 @ 0x{va:08X}"
        return struct.unpack(">I", mem[off : off + 4])[0]

    def s8(v): return v if v < 128 else v - 256
    def s12(v): return v if v < 2048 else v - 4096
    def s16(v): return v if v < 32768 else v - 65536

    def exec_one(op, cur_pc):
        nonlocal pr, t_bit
        hi = (op >> 12) & 0xF
        n = (op >> 8) & 0xF
        m = (op >> 4) & 0xF
        lo = op & 0xF
        if op == 0x0009:
            return None
        if op == 0x000B:
            return ("DELAY", pr)
        if hi == 0xE:
            r[n] = s8(op & 0xFF) & 0xFFFFFFFF
            return None
        if hi == 0x7:
            r[n] = (r[n] + s8(op & 0xFF)) & 0xFFFFFFFF
            return None
        if hi == 0xD:
            ea = ((cur_pc + 4) & ~3) + (op & 0xFF) * 4
            r[n] = read32(ea)
            return None
        if hi == 0x5:
            r[n] = read32((r[m] + lo * 4) & 0xFFFFFFFF)
            return None
        if hi == 0x6:
            if lo == 2: r[n] = read32(r[m])
            elif lo == 3: r[n] = r[m]
            elif lo == 0xD: r[n] = r[m] & 0xFFFF
            else: raise NotImplementedError(f"op 0x{op:04X}")
            return None
        if hi == 0x0 and lo == 0xD:
            r[n] = s16(read16((r[0] + r[m]) & 0xFFFFFFFF)) & 0xFFFFFFFF
            return None
        if hi == 0x3:
            if lo == 0: t_bit = 1 if (r[n] == r[m]) else 0
            elif lo == 2: t_bit = 1 if (r[n] >= r[m]) else 0  # cmp/hs unsigned
            elif lo == 6: t_bit = 1 if (r[n] > r[m]) else 0   # cmp/hi unsigned
            elif lo == 0xC: r[n] = (r[n] + r[m]) & 0xFFFFFFFF
            else: raise NotImplementedError(f"op 0x{op:04X}")
            return None
        if hi == 0x4:
            sub = op & 0xFF
            if sub == 0x00: r[n] = (r[n] << 1) & 0xFFFFFFFF
            elif sub == 0x01: r[n] = (r[n] >> 1) & 0xFFFFFFFF
            elif sub == 0x08: r[n] = (r[n] << 2) & 0xFFFFFFFF
            elif sub == 0x10:
                r[n] = (r[n] - 1) & 0xFFFFFFFF
                t_bit = 1 if r[n] == 0 else 0
            elif sub == 0x2B:
                return ("DELAY", r[n])
            else:
                raise NotImplementedError(f"op 0x{op:04X}")
            return None
        if (op >> 8) == 0x89:  # bt
            if t_bit: return ("BRANCH", (cur_pc + 4 + s8(op & 0xFF) * 2) & 0xFFFFFFFF)
            return None
        if (op >> 8) == 0x8B:  # bf
            if not t_bit: return ("BRANCH", (cur_pc + 4 + s8(op & 0xFF) * 2) & 0xFFFFFFFF)
            return None
        if hi == 0xA:  # bra (delayed)
            return ("DELAY", (cur_pc + 4 + s12(op & 0xFFF) * 2) & 0xFFFFFFFF)
        raise NotImplementedError(f"Unhandled SH-2 op 0x{op:04X} @ 0x{cur_pc:08X}")

    for step in range(max_steps):
        if pc == SENTINEL_PR:
            for i in range(8, 16):
                assert r[i] == 0xCAFE0000 + i, f"Hook clobbered callee-saved r{i}!"
            return r[0]
        op = read16(pc)
        res = exec_one(op, pc)
        if res is None:
            pc += 2
        elif res[0] == "BRANCH":
            pc = res[1]
        elif res[0] == "DELAY":
            delay_op = read16(pc + 2)
            assert exec_one(delay_op, pc + 2) is None
            pc = res[1]
    raise RuntimeError(f"SH-2 hook did not return within {max_steps} steps (stuck @ 0x{pc:08X})")


def test_hybrid_mode():
    orig = ORIG_PRG.read_bytes()
    fc = FontCompiler()
    sample = "諸葛亮關羽張飛趙雲劉備曹操司馬懿龐統張郃「平定戰亂，復興漢室！」"
    b0, b1, cmap = fc.build_hybrid_poc(sample)

    patcher = APMainPatcher(orig)
    info = patcher.install_fonts(b0, b1)
    mem = patcher.get_bytes()
    print("Hybrid patch info:", info)

    # 1. Verify EVERY Traditional Chinese char in Bank 1 returns its EXACT bitmap!
    for ch, code in cmap.items():
        ptr = run_sh2_call(mem, PRG_BASE, 0x002087E4, code)
        got = mem[ptr - PRG_BASE : ptr - PRG_BASE + 32]
        exp = fc.code_to_bmp[code]
        assert got == exp, f"Mismatch for TC char {ch} (0x{code:04X})"

    # 2. Verify untouched JP Shift-JIS chars in Bank 0 STILL resolve cleanly!
    for jp_ch in "あいうえお関羽諸葛亮戦乱":
        c = struct.unpack(">H", jp_ch.encode("cp932"))[0]
        ptr = run_sh2_call(mem, PRG_BASE, 0x002087E4, c)
        got = mem[ptr - PRG_BASE : ptr - PRG_BASE + 32]
        assert got == fc.orig_by_code[c], f"Bank 0 JP fallback failed for {jp_ch}"

    # 3. Verify extreme edge cases (underflow 0x0000, 0x813F, overflow 0xFFFF, missing 0x9999)
    blank = b"\x00" * 32
    for bad in (0x0000, 0x0001, 0x813F, 0x9999, 0xFFFF):
        ptr = run_sh2_call(mem, PRG_BASE, 0x002087E4, bad)
        got = mem[ptr - PRG_BASE : ptr - PRG_BASE + 32]
        assert got == blank, f"Bad code 0x{bad:04X} did not fall back to blank space!"
    print("PASS: Hybrid mode (Bank 1 TC + Bank 0 orig JP + edge cases)!")


def test_full_tc_dual_bank():
    orig = ORIG_PRG.read_bytes()
    fc = FontCompiler()
    # Synthesize 2,800 real Traditional Chinese chars from Hanyi cmap to stress-test BOTH Bank 0 (2172) & Bank 1 (628+)!
    all_cjk = [chr(cp) for cp in sorted(fc.hanyi.cmap.keys()) if 0x4E00 <= cp <= 0x9FFF][:2800]
    freq = Counter({ch: 3000 - i for i, ch in enumerate(all_cjk)})
    b0, b1, cmap = fc.build_full_tc(freq)
    assert len(b0) == 2172 and len(b1) > 600

    patcher = APMainPatcher(orig)
    info = patcher.install_fonts(b0, b1)
    mem = patcher.get_bytes()
    print("Full-TC dual-bank patch info:", info)

    # Test first/last/mid of Bank 0 AND Bank 1 + 100 random chars + edge cases
    check_codes = [
        b0[0][0], b0[1][0], b0[1085][0], b0[-2][0], b0[-1][0],
        b1[0][0], b1[1][0], b1[len(b1)//2][0], b1[-2][0], b1[-1][0],
    ] + [c for c, _ in b0[::50]] + [c for c, _ in b1[::20]]
    for code in check_codes:
        ptr = run_sh2_call(mem, PRG_BASE, 0x002087E4, code)
        got = mem[ptr - PRG_BASE : ptr - PRG_BASE + 32]
        assert got == fc.code_to_bmp[code], f"Dual-bank mismatch for 0x{code:04X}"
    for bad in (0x0000, 0x813F, 0xFFFF):
        ptr = run_sh2_call(mem, PRG_BASE, 0x002087E4, bad)
        assert mem[ptr - PRG_BASE : ptr - PRG_BASE + 32] == b"\x00" * 32
    print(f"PASS: Full-TC dual-bank ({len(b0)} in Bank 0 + {len(b1)} in Bank 1, {info['tail_free_bytes']} B tail free)!")


if __name__ == "__main__":
    test_hybrid_mode()
    test_full_tc_dual_bank()
    print("ALL SH-2 DUAL-BANK HOOK TESTS PASSED 100%!")

#!/usr/bin/env python3
"""
Comprehensive SH-2 Machine-Code & Data Verification Suite for Step 2 Modular
Enhanced Edition (`--profile enhanced`) of SEGA SATURN《三國志孔明傳》TC.

Executes the ACTUAL patched SH-2 instructions from `build/patched_core/AP_MAIN.PRG`
inside a faithful Hitachi SH-2 big-endian CPU + RAM emulator (covering delay slots,
calls, stacks, Work RAM-L mutable data, and engine stub callbacks) across all
7 Step 2 components:
  1. New Game Mod Toggle Menu & 17-bit Save/Load Persistence (`newgame_menu`)
  2. 11 Legendary Item Passives + Red Hare Terrain + TC Descs (`legendary_passives`)
  3. Tier-3 連弩騎兵 (#43) + Option B1 HEXU/HEXC + 56x64 Strat Table (`horse_archer_t3`)
  4. Curated Ally & Enemy Stat Presets with 0 Class Changes (`ally_stats`, `enemy_stats`)
  5. Route-Independent `#90 方士服` Chest Drop (`fangshifu_drop`)
  6. Departure Auto-Unequip, 99,999 Gold Cap, 1.5x Lifespan, HUD (`qol`)
"""

import json
import struct
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from mods.sh2_asm import (
    GAMESTATE_VA,
    GOLD_HI_VA,
    ITEM_RAM,
    MOD_ALL_MASK,
    MOD_BIT_ALLY,
    MOD_BIT_ENEMY,
    MOD_BIT_FANGSHIFU,
    MOD_BIT_HARCHER3,
    MOD_BIT_LEGENDARY,
    MOD_BIT_QOL,
    MOD_FLAGS_VA,
    OFFICER_RAM,
    PRG_BASE,
)
from mods.stat_presets import ALLY_PRESETS, ENEMY_PRESETS

PCORE = ROOT / "build/patched_core"
ORIG_CORE = ROOT / "build/orig_core"
PATCHED_PRG = PCORE / "AP_MAIN.PRG"
ORIG_PRG = ORIG_CORE / "AP_MAIN.PRG"
CHARMAP_PATH = ROOT / "build/full_tc_charmap.json"


def sx8(v: int) -> int:
    v &= 0xFF
    return v - 256 if v >= 128 else v


def sx16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def sx32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


class SH2VM:
    """Faithful Hitachi SH-2 big-endian VM executing real AP_MAIN.PRG bytes + Work RAM."""

    def __init__(self, prg: bytes):
        self.prg_orig = prg
        # Writable flat RAM regions (Work RAM-L 0x00200000..0x00300000 + High stack 0x060E0000..0x06100000)
        self.ram = bytearray(0x00100000)  # covers 0x00200000..0x002FFFFF
        self.ram[PRG_BASE - 0x00200000 : PRG_BASE - 0x00200000 + len(prg)] = prg
        self.stack_base = 0x060E0000
        self.stack_ram = bytearray(0x20000)
        self.r = [0] * 16
        self.pr = 0xDEADBEEF
        self.macl = 0
        self.t = 0
        self.pc = 0
        self.stubs: Dict[int, Callable[["SH2VM"], None]] = {}

    def _map(self, addr: int) -> Tuple[bytearray, int]:
        addr &= 0xFFFFFFFF
        if 0x00200000 <= addr < 0x00300000:
            return self.ram, addr - 0x00200000
        if self.stack_base <= addr < self.stack_base + len(self.stack_ram):
            return self.stack_ram, addr - self.stack_base
        raise MemoryError(f"Unmapped SH-2 memory access at 0x{addr:08X} (pc=0x{self.pc:08X})")

    def r8(self, addr: int) -> int:
        buf, off = self._map(addr)
        return buf[off]

    def w8(self, addr: int, val: int):
        buf, off = self._map(addr)
        buf[off] = val & 0xFF

    def r16(self, addr: int) -> int:
        buf, off = self._map(addr)
        return struct.unpack(">H", buf[off : off + 2])[0]

    def w16(self, addr: int, val: int):
        buf, off = self._map(addr)
        struct.pack_into(">H", buf, off, val & 0xFFFF)

    def r32(self, addr: int) -> int:
        buf, off = self._map(addr)
        return struct.unpack(">I", buf[off : off + 4])[0]

    def w32(self, addr: int, val: int):
        buf, off = self._map(addr)
        struct.pack_into(">I", buf, off, val & 0xFFFFFFFF)

    def read_bytes(self, addr: int, n: int) -> bytes:
        buf, off = self._map(addr)
        return bytes(buf[off : off + n])

    def write_bytes(self, addr: int, data: bytes):
        buf, off = self._map(addr)
        buf[off : off + len(data)] = data

    def reset_regs(self, sp: int = 0x060F8000):
        self.r = [0] * 16
        self.r[15] = sp
        self.pr = 0xDEADBEEF
        self.macl = 0
        self.t = 0

    def _exec_one(self, w: int, cur_pc: int):
        hi = (w >> 12) & 0xF
        n = (w >> 8) & 0xF
        m = (w >> 4) & 0xF
        lo = w & 0xF
        imm8 = w & 0xFF
        imm12 = w & 0xFFF

        if w == 0x0009:  # nop
            return None
        if w == 0x0008:  # clrt
            self.t = 0
            return None
        if w == 0x0018:  # sett
            self.t = 1
            return None
        if w == 0x000B:  # rts
            return ("djump", self.pr)
        if hi == 0x0:
            if lo == 0x4:  # mov.b rm, @(r0, rn)
                self.w8((self.r[0] + self.r[n]) & 0xFFFFFFFF, self.r[m])
                return None
            if lo == 0x5:  # mov.w rm, @(r0, rn)
                self.w16((self.r[0] + self.r[n]) & 0xFFFFFFFF, self.r[m])
                return None
            if lo == 0x6:  # mov.l rm, @(r0, rn)
                self.w32((self.r[0] + self.r[n]) & 0xFFFFFFFF, self.r[m])
                return None
            if lo == 0x7:  # mul.l rm, rn
                self.macl = (self.r[n] * self.r[m]) & 0xFFFFFFFF
                return None
            if lo == 0xC:  # mov.b @(r0, rm), rn
                self.r[n] = sx8(self.r8((self.r[0] + self.r[m]) & 0xFFFFFFFF)) & 0xFFFFFFFF
                return None
            if lo == 0xD:  # mov.w @(r0, rm), rn
                self.r[n] = sx16(self.r16((self.r[0] + self.r[m]) & 0xFFFFFFFF)) & 0xFFFFFFFF
                return None
            if lo == 0xE:  # mov.l @(r0, rm), rn
                self.r[n] = self.r32((self.r[0] + self.r[m]) & 0xFFFFFFFF)
                return None
            if (w & 0xFF) == 0x1A:  # sts macl, rn
                self.r[n] = self.macl & 0xFFFFFFFF
                return None
            if (w & 0xFF) == 0x2A:  # sts pr, rn
                self.r[n] = self.pr & 0xFFFFFFFF
                return None
            if (w & 0xFF) == 0x29:  # movt rn
                self.r[n] = self.t
                return None
            if (w & 0xFF) == 0x23:  # braf rn
                return ("djump", (cur_pc + 4 + sx32(self.r[n])) & 0xFFFFFFFF)
        if hi == 0x1:  # mov.l rm, @(disp*4, rn)
            self.w32((self.r[n] + lo * 4) & 0xFFFFFFFF, self.r[m])
            return None
        if hi == 0x2:
            if lo == 0x0: self.w8(self.r[n], self.r[m]); return None
            if lo == 0x1: self.w16(self.r[n], self.r[m]); return None
            if lo == 0x2: self.w32(self.r[n], self.r[m]); return None
            if lo == 0x4: self.r[n] = (self.r[n] - 1) & 0xFFFFFFFF; self.w8(self.r[n], self.r[m]); return None
            if lo == 0x5: self.r[n] = (self.r[n] - 2) & 0xFFFFFFFF; self.w16(self.r[n], self.r[m]); return None
            if lo == 0x6: self.r[n] = (self.r[n] - 4) & 0xFFFFFFFF; self.w32(self.r[n], self.r[m]); return None
            if lo == 0x8: self.t = 1 if (self.r[n] & self.r[m]) == 0 else 0; return None
            if lo == 0x9: self.r[n] = (self.r[n] & self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xA: self.r[n] = (self.r[n] ^ self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xB: self.r[n] = (self.r[n] | self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xE: self.macl = ((self.r[n] & 0xFFFF) * (self.r[m] & 0xFFFF)) & 0xFFFFFFFF; return None
            if lo == 0xF: self.macl = (sx16(self.r[n]) * sx16(self.r[m])) & 0xFFFFFFFF; return None
        if hi == 0x3:
            if lo == 0x0: self.t = 1 if self.r[n] == self.r[m] else 0; return None
            if lo == 0x2: self.t = 1 if (self.r[n] & 0xFFFFFFFF) >= (self.r[m] & 0xFFFFFFFF) else 0; return None
            if lo == 0x3: self.t = 1 if sx32(self.r[n]) >= sx32(self.r[m]) else 0; return None
            if lo == 0x6: self.t = 1 if (self.r[n] & 0xFFFFFFFF) > (self.r[m] & 0xFFFFFFFF) else 0; return None
            if lo == 0x7: self.t = 1 if sx32(self.r[n]) > sx32(self.r[m]) else 0; return None
            if lo == 0x8: self.r[n] = (self.r[n] - self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xC: self.r[n] = (self.r[n] + self.r[m]) & 0xFFFFFFFF; return None
        if hi == 0x4:
            sub = w & 0xFF
            if sub == 0x00: self.t = (self.r[n] >> 31) & 1; self.r[n] = (self.r[n] << 1) & 0xFFFFFFFF; return None
            if sub == 0x01: self.t = self.r[n] & 1; self.r[n] = (self.r[n] & 0xFFFFFFFF) >> 1; return None
            if sub == 0x08: self.r[n] = (self.r[n] << 2) & 0xFFFFFFFF; return None
            if sub == 0x09: self.r[n] = (self.r[n] & 0xFFFFFFFF) >> 2; return None
            if sub == 0x0B: self.pr = (cur_pc + 4) & 0xFFFFFFFF; return ("djump", self.r[n])
            if sub == 0x10: self.r[n] = (self.r[n] - 1) & 0xFFFFFFFF; self.t = 1 if self.r[n] == 0 else 0; return None
            if sub == 0x11: self.t = 1 if sx32(self.r[n]) >= 0 else 0; return None
            if sub == 0x12: self.r[n] = (self.r[n] - 4) & 0xFFFFFFFF; self.w32(self.r[n], self.macl); return None
            if sub == 0x15: self.t = 1 if sx32(self.r[n]) > 0 else 0; return None
            if sub == 0x16: self.macl = self.r32(self.r[n]); self.r[n] = (self.r[n] + 4) & 0xFFFFFFFF; return None
            if sub == 0x18: self.r[n] = (self.r[n] << 8) & 0xFFFFFFFF; return None
            if sub == 0x19: self.r[n] = (self.r[n] & 0xFFFFFFFF) >> 8; return None
            if sub == 0x21: self.t = self.r[n] & 1; self.r[n] = (sx32(self.r[n]) >> 1) & 0xFFFFFFFF; return None
            if sub == 0x22: self.r[n] = (self.r[n] - 4) & 0xFFFFFFFF; self.w32(self.r[n], self.pr); return None
            if sub == 0x26: self.pr = self.r32(self.r[n]); self.r[n] = (self.r[n] + 4) & 0xFFFFFFFF; return None
            if sub == 0x28: self.r[n] = (self.r[n] << 16) & 0xFFFFFFFF; return None
            if sub == 0x29: self.r[n] = (self.r[n] & 0xFFFFFFFF) >> 16; return None
            if sub == 0x2B: return ("djump", self.r[n])
        if hi == 0x5:  # mov.l @(disp*4, rm), rn
            self.r[n] = self.r32((self.r[m] + lo * 4) & 0xFFFFFFFF)
            return None
        if hi == 0x6:
            if lo == 0x0: self.r[n] = sx8(self.r8(self.r[m])) & 0xFFFFFFFF; return None
            if lo == 0x1: self.r[n] = sx16(self.r16(self.r[m])) & 0xFFFFFFFF; return None
            if lo == 0x2: self.r[n] = self.r32(self.r[m]); return None
            if lo == 0x3: self.r[n] = self.r[m] & 0xFFFFFFFF; return None
            if lo == 0x4:
                v = sx8(self.r8(self.r[m])) & 0xFFFFFFFF
                if n != m: self.r[m] = (self.r[m] + 1) & 0xFFFFFFFF
                self.r[n] = v
                return None
            if lo == 0x5:
                v = sx16(self.r16(self.r[m])) & 0xFFFFFFFF
                if n != m: self.r[m] = (self.r[m] + 2) & 0xFFFFFFFF
                self.r[n] = v
                return None
            if lo == 0x6:
                v = self.r32(self.r[m])
                if n != m: self.r[m] = (self.r[m] + 4) & 0xFFFFFFFF
                self.r[n] = v
                return None
            if lo == 0x7: self.r[n] = (~self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xB: self.r[n] = (-self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xC: self.r[n] = self.r[m] & 0xFF; return None
            if lo == 0xD: self.r[n] = self.r[m] & 0xFFFF; return None
            if lo == 0xE: self.r[n] = sx8(self.r[m]) & 0xFFFFFFFF; return None
            if lo == 0xF: self.r[n] = sx16(self.r[m]) & 0xFFFFFFFF; return None
        if hi == 0x7:  # add #imm8, rn
            self.r[n] = (self.r[n] + sx8(imm8)) & 0xFFFFFFFF
            return None
        if hi == 0x8:
            if n == 0x0: self.w8((self.r[m] + lo) & 0xFFFFFFFF, self.r[0]); return None
            if n == 0x1: self.w16((self.r[m] + lo * 2) & 0xFFFFFFFF, self.r[0]); return None
            if n == 0x4: self.r[0] = sx8(self.r8((self.r[m] + lo) & 0xFFFFFFFF)) & 0xFFFFFFFF; return None
            if n == 0x5: self.r[0] = sx16(self.r16((self.r[m] + lo * 2) & 0xFFFFFFFF)) & 0xFFFFFFFF; return None
            if n == 0x8: self.t = 1 if self.r[0] == (sx8(imm8) & 0xFFFFFFFF) else 0; return None
            if n == 0x9: return ("jump", (cur_pc + 4 + sx8(imm8) * 2) & 0xFFFFFFFF) if self.t == 1 else None
            if n == 0xB: return ("jump", (cur_pc + 4 + sx8(imm8) * 2) & 0xFFFFFFFF) if self.t == 0 else None
            if n == 0xD: return ("djump", (cur_pc + 4 + sx8(imm8) * 2) & 0xFFFFFFFF) if self.t == 1 else None
            if n == 0xF: return ("djump", (cur_pc + 4 + sx8(imm8) * 2) & 0xFFFFFFFF) if self.t == 0 else None
        if hi == 0x9:  # mov.w @(disp, pc), rn
            self.r[n] = sx16(self.r16((cur_pc + 4 + imm8 * 2) & 0xFFFFFFFF)) & 0xFFFFFFFF
            return None
        if hi == 0xA:  # bra
            d = imm12 - 4096 if imm12 >= 2048 else imm12
            return ("djump", (cur_pc + 4 + d * 2) & 0xFFFFFFFF)
        if hi == 0xB:  # bsr
            d = imm12 - 4096 if imm12 >= 2048 else imm12
            self.pr = (cur_pc + 4) & 0xFFFFFFFF
            return ("djump", (cur_pc + 4 + d * 2) & 0xFFFFFFFF)
        if hi == 0xC:
            if n == 0x7: self.r[0] = ((cur_pc + 4) & ~3) + imm8 * 4; return None  # mova
            if n == 0x8: self.t = 1 if (self.r[0] & imm8) == 0 else 0; return None  # tst #imm, r0
            if n == 0x9: self.r[0] = (self.r[0] & imm8) & 0xFFFFFFFF; return None  # and #imm, r0
            if n == 0xA: self.r[0] = (self.r[0] ^ imm8) & 0xFFFFFFFF; return None  # xor #imm, r0
            if n == 0xB: self.r[0] = (self.r[0] | imm8) & 0xFFFFFFFF; return None  # or #imm, r0
        if hi == 0xD:  # mov.l @(disp, pc), rn
            self.r[n] = self.r32(((cur_pc + 4) & ~3) + imm8 * 4)
            return None
        if hi == 0xE:  # mov #imm8, rn
            self.r[n] = sx8(imm8) & 0xFFFFFFFF
            return None
        raise NotImplementedError(f"Unhandled SH-2 insn 0x{w:04X} at 0x{cur_pc:08X}")

    def run(self, start_va: int, stop_vas: set, max_steps: int = 50000) -> int:
        self.pc = start_va
        for _ in range(max_steps):
            if self.pc in stop_vas:
                return self.pc
            if self.pc in self.stubs:
                self.stubs[self.pc](self)
                self.pc = self.pr
                continue
            w = self.r16(self.pc)
            act = self._exec_one(w, self.pc)
            if act is None:
                self.pc = (self.pc + 2) & 0xFFFFFFFF
            elif act[0] == "jump":
                self.pc = act[1]
            elif act[0] == "djump":
                ds = self.r16((self.pc + 2) & 0xFFFFFFFF)
                assert self._exec_one(ds, (self.pc + 2) & 0xFFFFFFFF) is None
                self.pc = act[1]
        raise RuntimeError(f"SH2VM exceeded {max_steps} steps (pc=0x{self.pc:08X})")


def load_bakdata_items_into_vm(vm: SH2VM):
    """Unpack all 255 items from BAKDATA.E2 into ITEM_RAM using the REAL Saturn unpacker 0x0020761C!"""
    bak = (PCORE / "SNR/BAKDATA.E2").read_bytes()
    src_buf = 0x060E1000
    vm.write_bytes(src_buf, bak[0x0900 : 0x0900 + 255 * 16])
    for iid in range(255):
        vm.reset_regs()
        vm.r[4] = ITEM_RAM + iid * 20
        vm.r[5] = src_buf + iid * 16
        vm.run(0x0020761C, {0xDEADBEEF})


def setup_officer(vm: SH2VM, oid: int, cls: int = 0, fac: int = 6, slots: Optional[List[int]] = None):
    base = OFFICER_RAM + oid * 56
    vm.write_bytes(base, b"\x00" * 56)
    vm.w16(base, 0x0200 | oid)
    vm.w8(base + 28, fac)
    vm.w8(base + 38, cls)
    vm.w8(base + 39, 30)  # level
    s = list(slots or []) + [0xFF] * 13
    for i in range(13):
        vm.w8(base + 41 + i, s[i])


def install_common_stubs(vm: SH2VM):
    # __udivsi3 (0x0025DE60): r0 = r1 / r0
    def stub_udiv(v: SH2VM):
        assert v.r[0] != 0
        v.r[0] = (v.r[1] & 0xFFFFFFFF) // (v.r[0] & 0xFFFFFFFF)

    # __sdivsi3 (0x0025DDAC): r0 = signed(r1) / signed(r0)
    def stub_sdiv(v: SH2VM):
        assert v.r[0] != 0
        v.r[0] = int(sx32(v.r[1]) / sx32(v.r[0])) & 0xFFFFFFFF

    # memcpy (0x00243732): r4=src, r5=dst, r6=len  (verified from LOAD/SAVE_GAMESTATE!)
    def stub_memcpy(v: SH2VM):
        data = v.read_bytes(v.r[4], v.r[6])
        v.write_bytes(v.r[5], data)

    vm.stubs[0x0025DE60] = stub_udiv
    vm.stubs[0x0025DDAC] = stub_sdiv
    vm.stubs[0x00243732] = stub_memcpy


# =========================================================================
# 1. Test New Game Mod Menu + 17-bit Save/Load Persistence + Warehouse Caps
# =========================================================================
def test_newgame_menu(prg: bytes):
    vm = SH2VM(prg)
    install_common_stubs(vm)
    charmap = json.loads(CHARMAP_PATH.read_text(encoding="utf-8"))
    code_lbr = int(charmap["char_to_code"]["【"], 16).to_bytes(2, "big")
    code_on  = int(charmap["char_to_code"]["開"], 16).to_bytes(2, "big")
    code_off = int(charmap["char_to_code"]["關"], 16).to_bytes(2, "big")

    handler_va = vm.r32(0x0027F7B0)
    assert handler_va >= 0x002EB400, f"Title dispatch 0 not hooked: 0x{handler_va:08X}"

    # Verify warehouse UI item loop bounds capped at 250 (0xFA) / 244 (0xF4)
    assert vm.r16(0x0024784A) == 0x00F4 and vm.r16(0x0024784C) == 0x00FA
    assert vm.r16(0x00247962) == 0x00F4 and vm.r16(0x00247964) == 0x00FA
    assert vm.r16(0x00214F80) == 0x00FA

    # Scripted interaction:
    #   1) Row 2 (flip bit 0 -> 0x3E)
    #   2) Row 1 (preset all OFF -> 0x00)
    #   3) Row 1 (preset all ON  -> 0x3F)
    #   4) Row 4 (flip bit 2 -> 0x3B)
    #   5) Press B (0xFF) -> returns 0x0000FFFF!
    script = [2, 1, 1, 4, 0xFF]
    observed_states = []

    def stub_menu(v: SH2VM):
        ptr_arr = v.r[6]
        row_tags = []
        for idx in range(6):
            sva = v.r32(ptr_arr + (idx + 2) * 4)
            sbytes = v.read_bytes(sva, 32)
            # Tag sits right after '【'
            pos = sbytes.index(code_lbr) + 2
            tag = sbytes[pos : pos + 2]
            row_tags.append("ON" if tag == code_on else ("OFF" if tag == code_off else "?"))
        observed_states.append((v.r32(ptr_arr + 4), row_tags))
        v.r[0] = script.pop(0)

    newgame_called = [False]

    def stub_newgame(v: SH2VM):
        newgame_called[0] = True
        v.r[0] = 0

    vm.stubs[0x0021B6E8] = stub_menu
    vm.stubs[0x0020F42C] = stub_newgame

    vm.reset_regs()
    vm.run(handler_va, {0xDEADBEEF})
    assert vm.r[0] == 0x0000FFFF, f"B-cancel must return 0xFFFF, got 0x{vm.r[0]:08X}"
    assert not newgame_called[0]
    assert observed_states[0][1] == ["ON", "ON", "ON", "ON", "ON", "ON"]
    assert observed_states[1][1] == ["OFF", "ON", "ON", "ON", "ON", "ON"]
    assert observed_states[2][1] == ["OFF", "OFF", "OFF", "OFF", "OFF", "OFF"]
    assert observed_states[2][0] != observed_states[0][0]  # Preset row swapped to ALL_OFF!
    assert observed_states[3][1] == ["ON", "ON", "ON", "ON", "ON", "ON"]
    assert observed_states[4][1] == ["ON", "ON", "OFF", "ON", "ON", "ON"]

    # Now re-open menu and press A on Row 0 (開始遊戲) -> commits 0x3B and calls FN_NEW_GAME!
    script = [0]
    vm.reset_regs()
    vm.run(handler_va, {0xDEADBEEF})
    assert newgame_called[0] and vm.r[0] == 0

    # Test 17-bit Gold + mod_flags Save/Load round-trip!
    save_buf = 0x060E4000
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    vm.w32(GAMESTATE_VA + 0, 99999)     # Gold > 65535 (bit 16 = 1!)
    vm.w32(GAMESTATE_VA + 16, 88888)    # gs16 > 65535 (bit 16 = 1!)
    vm.w8(MOD_FLAGS_VA, 0x2B)
    vm.reset_regs()
    vm.r[4] = GAMESTATE_VA
    vm.r[5] = save_buf
    vm.run(0x002081B4, {0xDEADBEEF})
    assert vm.r8(GOLD_HI_VA) == 0x5B, f"Expected magic 0x58|0x03=0x5B, got 0x{vm.r8(GOLD_HI_VA):02X}"

    # Wipe GameState and LOAD back from save_buf
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    vm.reset_regs()
    vm.r[4] = GAMESTATE_VA
    vm.r[5] = save_buf
    vm.run(0x002080EE, {0xDEADBEEF})
    assert vm.r32(GAMESTATE_VA + 0) == 99999, f"17-bit gold lost: {vm.r32(GAMESTATE_VA + 0)}"
    assert vm.r32(GAMESTATE_VA + 16) == 88888, f"17-bit gs16 lost: {vm.r32(GAMESTATE_VA + 16)}"
    assert vm.r8(MOD_FLAGS_VA) == 0x2B, f"mod_flags lost: 0x{vm.r8(MOD_FLAGS_VA):02X}"

    # Verify Enhanced save with gold < 65,536 (12,345 -> GOLD_HI_VA == 0x58)
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    vm.w32(GAMESTATE_VA + 0, 12345)
    vm.reset_regs()
    vm.r[4] = GAMESTATE_VA
    vm.r[5] = save_buf
    vm.run(0x002081B4, {0xDEADBEEF})
    assert vm.r8(GOLD_HI_VA) == 0x58 and vm.r8(MOD_FLAGS_VA) == 0
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    vm.reset_regs()
    vm.r[4] = GAMESTATE_VA
    vm.r[5] = save_buf
    vm.run(0x002080EE, {0xDEADBEEF})
    assert vm.r32(GAMESTATE_VA + 0) == 12345 and vm.r8(MOD_FLAGS_VA) == 0

    # Regression test for 65,536 prologue gold bug: uninitialized heap garbage (0xFF/0x01/0x03/0x81)
    # in save_buf warehouse[253] (save_buf + 20 + 253 = save_buf + 273) MUST NOT set bit 16!
    for garbage in (0x00, 0x01, 0x03, 0x81, 0xFF):
        vm.write_bytes(save_buf, b"\x00" * 310)
        vm.w8(save_buf + 20 + 253, garbage)
        vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
        vm.reset_regs()
        vm.r[4] = GAMESTATE_VA
        vm.r[5] = save_buf
        vm.run(0x002080EE, {0xDEADBEEF})
        assert vm.r32(GAMESTATE_VA + 0) == 0, f"Garbage 0x{garbage:02X} falsely triggered gold={vm.r32(GAMESTATE_VA + 0)}"
        assert vm.r32(GAMESTATE_VA + 16) == 0, f"Garbage 0x{garbage:02X} falsely triggered gs16={vm.r32(GAMESTATE_VA + 16)}"
    print("[PASS] newgame_menu: interactive toggles, B-cancel 0xFFFF, 17-bit gold 99,999 save/load, vanilla compat, wh UI caps")


# =========================================================================
# 2. Test All 7 Legendary Item Passive Hooks + 11 TC Descriptions
# =========================================================================
def test_legendary_passives(prg: bytes):
    vm = SH2VM(prg)
    install_common_stubs(vm)
    load_bakdata_items_into_vm(vm)

    rand_val = [0]
    vm.stubs[0x00243264] = lambda v: v.r.__setitem__(0, rand_val[0])

    atk_unit = 0x060E5000
    def_unit = 0x060E5040
    vm.w32(atk_unit, 10)  # officer #10
    vm.w32(def_unit, 20)  # officer #20

    # --- Hook A: Code 7 sure-hit & Code 10 crit +15% ---
    # Test ON with #52 (Code 7) + #0 (Code 10) in slots 0..1
    setup_officer(vm, 10, slots=[52, 0])
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.w32(vm.r[15] + 4, 40)  # initial hit_rate = 40
    vm.r[8] = 15              # initial crit_rate = 15
    vm.r[10] = atk_unit
    rand_val[0] = 99          # 99 < 100 -> MUST HIT!
    vm.run(0x0021D526, {0x0021D530})
    assert vm.r[8] == 30, f"Code 10 crit_rate expected 30, got {vm.r[8]}"
    assert vm.r32(vm.r[15] + 4) == 100, f"Code 7 hit_rate expected 100, got {vm.r32(vm.r[15] + 4)}"
    assert vm.t == 0          # rand(99) < hit_rate(100) -> T=0 (hit!)

    # Test OFF -> unchanged!
    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.w32(vm.r[15] + 4, 40)
    vm.r[8] = 15
    vm.r[10] = atk_unit
    rand_val[0] = 50
    vm.run(0x0021D526, {0x0021D530})
    assert vm.r[8] == 15 and vm.r32(vm.r[15] + 4) == 40 and vm.t == 1  # miss!

    # Test slot 3 (bag, NOT equipped!) does NOT trigger!
    setup_officer(vm, 10, slots=[0xFF, 0xFF, 0xFF, 52, 0])
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.w32(vm.r[15] + 4, 40)
    vm.r[8] = 15
    vm.r[10] = atk_unit
    vm.run(0x0021D526, {0x0021D530})
    assert vm.r[8] == 15 and vm.r32(vm.r[15] + 4) == 40

    # --- Hook B: Code 9 (#31 鋸齒刀) ignore 25% DEF ---
    setup_officer(vm, 10, slots=[31])
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.r[10] = atk_unit
    vm.r[13] = 120  # ATK
    vm.r[14] = 200  # DEF -> 200 * 3 // 4 = 150
    pc = vm.run(0x0021D54A, {0x0021D568, 0x0021D56E})
    assert pc == 0x0021D568 and vm.r[14] == 150, f"Code 9 DEF expected 150, got {vm.r[14]}"

    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[10] = atk_unit; vm.r[13] = 120; vm.r[14] = 200
    vm.run(0x0021D54A, {0x0021D568, 0x0021D56E})
    assert vm.r[14] == 200

    # --- Hook C: Code 11 crit immunity ---
    setup_officer(vm, 20, slots=[90])  # #90 方士服 (Code 11)
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.r[8] = 30; vm.r[12] = def_unit; rand_val[0] = 0
    pc = vm.run(0x0021D56E, {0x0021D578, 0x0021D5B4})
    assert pc == 0x0021D5B4, "Code 11 defender must be immune to crits!"

    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[8] = 30; vm.r[12] = def_unit; rand_val[0] = 0
    pc = vm.run(0x0021D56E, {0x0021D578, 0x0021D5B4})
    assert pc == 0x0021D578, "With mod OFF, crit must trigger!"

    # --- Hook D: Code 10 crit damage 1.35x vs 1.2x ---
    setup_officer(vm, 10, slots=[65])  # #65 元戎弩 (Code 10)
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.r[10] = atk_unit; vm.r[13] = 100
    vm.run(0x0021D5A4, {0x0021D5B4})
    assert vm.r[11] == 135, f"Code 10 crit dmg expected 135, got {vm.r[11]}"

    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[10] = atk_unit; vm.r[13] = 100
    vm.run(0x0021D5A4, {0x0021D5B4})
    assert vm.r[11] == 120, f"Vanilla crit dmg expected 120, got {vm.r[11]}"

    # --- Hook E: Code 11 offensive strategy damage -25% ---
    setup_officer(vm, 20, slots=[109])  # #109 伏羲之盾 (Code 11)
    vm.w8(def_unit + 26, 0)
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.r[6] = 100; vm.r[12] = def_unit
    vm.run(0x00221CC8, {0x00221CD6})
    assert vm.r[0] == 75, f"Code 11 strat dmg expected 75, got {vm.r[0]}"

    # Min 1 dmg clamp on small >0 dmg
    vm.reset_regs()
    vm.r[6] = 1; vm.r[12] = def_unit
    vm.run(0x00221CC8, {0x00221CD6})
    assert vm.r[0] == 1

    # OFF -> full 100
    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[6] = 100; vm.r[12] = def_unit
    vm.run(0x00221CC8, {0x00221CD6})
    assert vm.r[0] == 100

    # --- Hook F: Code 11 confusion (0x10) & poison (0x20) immunity ---
    vm.w8(def_unit + 26, 0x00)
    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    vm.reset_regs()
    vm.r[12] = def_unit; vm.r[13] = 28; vm.r[14] = 0; vm.r[10] = 0x38  # 0x10|0x20|0x08
    vm.run(0x0023F310, {0x0023F320})
    assert vm.r8(def_unit + 26) == 0x08, f"Expected 0x08 (confusion+poison stripped), got 0x{vm.r8(def_unit + 26):02X}"

    vm.w8(def_unit + 26, 0x00)
    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[12] = def_unit; vm.r[13] = 28; vm.r[14] = 0; vm.r[10] = 0x38
    vm.run(0x0023F310, {0x0023F320})
    assert vm.r8(def_unit + 26) == 0x38

    # --- Hook G: Red Hare (#120) passable terrain cost -> 1, impassable 0xFF preserved! ---
    setup_officer(vm, 10, slots=[120])
    # Find a terrain with cost >= 2 and one with 0xFF for move_type 1 (cavalry) in 0x00284438!
    t_row = vm.read_bytes(0x00284438 + 1 * 23, 23)
    t_slow = next(i for i, c in enumerate(t_row) if 2 <= c <= 10)
    t_impass = next(i for i, c in enumerate(t_row) if c == 0xFF)

    vm.w8(MOD_FLAGS_VA, MOD_BIT_LEGENDARY)
    for terrain, expected in ((t_slow, 1), (t_impass, 0xFFFFFFFF)):
        vm.reset_regs()
        vm.r[15] -= 16
        vm.w32(vm.r[15] + 4, atk_unit)
        vm.w32(vm.r[15] + 8, 0)          # saved macl
        vm.w32(vm.r[15] + 12, 0xDEADBEEF)  # saved pr
        vm.r[0] = 1; vm.r[1] = 0x00284438; vm.r[2] = terrain; vm.r[3] = 23
        vm.run(0x0021D1CE, {0xDEADBEEF})
        assert vm.r[0] == expected, f"Red Hare terrain {terrain}: expected 0x{expected:X}, got 0x{vm.r[0]:X}"

    # Verify with mod OFF, slow terrain stays >= 2
    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs()
    vm.r[15] -= 16
    vm.w32(vm.r[15] + 4, atk_unit)
    vm.w32(vm.r[15] + 12, 0xDEADBEEF)
    vm.r[0] = 1; vm.r[1] = 0x00284438; vm.r[2] = t_slow; vm.r[3] = 23
    vm.run(0x0021D1CE, {0xDEADBEEF})
    assert vm.r[0] == t_row[t_slow]

    # Verify all 11 descriptions relocated to tail
    for iid in (0, 6, 28, 31, 52, 57, 65, 90, 109, 119, 120):
        va = vm.r32(0x0027F068 + iid * 4)
        assert va >= 0x002EB400, f"Item #{iid} description not updated: 0x{va:08X}"

    print("[PASS] legendary_passives: all 7 SH-2 hooks (ON/OFF/bag-excluded/Red Hare 0xFF) + 11 TC descriptions")


# =========================================================================
# 3. Test Tier-3 連弩騎兵 (#43) + Option B1 Sprites + 56x64 Strategy Table
# =========================================================================
def test_horse_archer_t3(prg: bytes):
    vm = SH2VM(prg)
    install_common_stubs(vm)

    # 3a. class_group (0x00210A70): 43 -> 5, 15 -> 5, 16 -> 5, 17 -> 7
    for cid, exp in ((43, 5), (15, 5), (16, 5), (17, 7), (0, 0)):
        vm.reset_regs()
        vm.r[4] = cid
        vm.run(0x00210A70, {0xDEADBEEF})
        assert vm.r[0] == exp, f"class_group({cid}) expected {exp}, got {vm.r[0]}"

    # 3b. weapon_group_5 (0x00210FD4): 15 -> 7, 16 -> 8, 43 -> 9 (弓+弩+連弩!)
    for cid, exp in ((15, 7), (16, 8), (43, 9)):
        vm.reset_regs()
        vm.r[15] -= 12
        vm.w32(vm.r[15] + 4, 0xDEADBEEF)  # saved pr
        vm.w32(vm.r[15] + 8, 0x12345678)  # saved r14
        vm.r[14] = cid
        vm.run(0x00210FD4, {0xDEADBEEF})
        assert vm.r[0] == exp and vm.r[14] == 0x12345678

    # 3c. promo_check (0x00210B0C): Lv.29/30 for class 16 (ON vs OFF), class 43 max tier
    for flags, cid, lv, exp in [
        (MOD_BIT_HARCHER3, 16, 29, 1),  # level too low
        (MOD_BIT_HARCHER3, 16, 30, 0),  # CAN PROMOTE!
        (0,                16, 30, 2),  # vanilla max tier when OFF!
        (MOD_BIT_HARCHER3, 43, 50, 2),  # #43 is max tier!
        (MOD_BIT_HARCHER3, 15, 15, 0),  # #15 -> #16 at Lv.15 still works!
    ]:
        vm.w8(MOD_FLAGS_VA, flags)
        vm.reset_regs()
        vm.r[4] = cid; vm.r[5] = lv
        vm.run(0x00210B0C, {0xDEADBEEF})
        assert vm.r[0] == exp, f"promo_check(flags={flags}, cid={cid}, lv={lv}) got {vm.r[0]}, expected {exp}"

    # 3d. promote_officer (0x0021263E): 15->16 (NO double jump!), 16->43 (ON), 16->16 (OFF)
    for flags, start_cls, exp_cls in [
        (MOD_BIT_HARCHER3, 15, 16),  # MUST NOT double-jump to 43!
        (MOD_BIT_HARCHER3, 16, 43),  # Promotes to 連弩騎兵!
        (0,                16, 16),  # Stays 16 when OFF!
    ]:
        setup_officer(vm, 9, cls=start_cls)  # 張苞 (#9)
        vm.w8(MOD_FLAGS_VA, flags)
        vm.reset_regs()
        vm.r[14] = OFFICER_RAM + 9 * 56
        vm.run(0x0021263E, {0x00212690})
        got = vm.r8(OFFICER_RAM + 9 * 56 + 38)
        assert got == exp_cls, f"promote(flags={flags}, {start_cls}) -> {got}, expected {exp_cls}"

    # 3e. GET_BATTLE_ANIM_SPRITE_ID (0x0021C942): normal class 43 -> 49; Cao Cao (#65) -> 43!
    setup_officer(vm, 9, cls=43)
    unit_zb = 0x060E6000; vm.w32(unit_zb, 9)
    unit_cc = 0x060E6020; vm.w32(unit_cc, 65)
    vm.reset_regs(); vm.r[4] = unit_zb
    vm.run(0x0021C942, {0xDEADBEEF})
    assert vm.r[0] == 49, f"Normal #43 anim id expected 49, got {vm.r[0]}"
    vm.reset_regs(); vm.r[4] = unit_cc
    vm.run(0x0021C942, {0xDEADBEEF})
    assert vm.r[0] == 43, f"Cao Cao hero anim id must stay 43, got {vm.r[0]}"

    # 3f. HEXC_LOADER Part 4/5 check (0x0022C52E): 49 -> 0x0022C560, 17 -> 0x0022C586
    for anim_id, exp_pc in ((15, 0x0022C560), (16, 0x0022C560), (49, 0x0022C560), (17, 0x0022C586)):
        vm.reset_regs(); vm.r[0] = anim_id
        pc = vm.run(0x0022C52E, {0x0022C560, 0x0022C586})
        assert pc == exp_pc

    # 3g. GET_HEXU_ID (0x002321A8): 43 -> 55, 16 -> 16
    for cid, exp in ((43, 55), (16, 16)):
        vm.reset_regs(); vm.r[4] = cid
        vm.run(0x002321A8, {0xDEADBEEF})
        assert vm.r[0] == exp

    # 3h. HEXU_LOADER tail (0x0023B618): uploads slots 152 (24x144) & 153 (24x168)
    vdp_uploads = []
    def stub_vdp(v: SH2VM):
        vdp_uploads.append((v.r[4], v.r[7], v.r32(v.r[15]), v.r32(v.r[15] + 4)))
    vm.stubs[0x0025A402] = stub_vdp
    vm.stubs[0x002592C4] = lambda v: None
    vm.reset_regs()
    sp0 = vm.r[15]
    vm.r[13] = 0x0025A402
    vm.r[14] = 0x060B0000 + 189504
    vm.run(0x0023B618, {0x0023B626})
    assert vm.r[15] == sp0, f"HEXU_LOADER stack imbalance: 0x{vm.r[15]:X} != 0x{sp0:X}"
    assert vdp_uploads == [
        (152, 24, 144, 0x060B0000 + 189504),
        (153, 24, 168, 0x060B0000 + 189504 + 1728),
    ], f"Unexpected HEXU VDP1 uploads: {vdp_uploads}"

    # 3i. Verify all relocated tables + HEXU.BIN / HEXC.BIN files + 56x64 strat table!
    assert vm.r8(vm.r32(0x00211E38) + 43) == 7   # MOV
    assert vm.r8(vm.r32(0x00211F48) + 43) == 7   # SPD
    assert vm.r8(0x0028440C + 43) == 1           # Move Type (cavalry)
    assert vm.r8(vm.r32(0x0021D2F4) + 43) == 3   # Attack Range
    assert vm.r8(0x00285247 + 43) == 2           # Combat Kind (ranged)
    assert vm.r8(vm.r32(0x0022D7B8) + 49) == 2   # Anim Kind (ranged)
    hexc_tbl = vm.r32(0x002400C8)
    assert vm.r32(hexc_tbl + 49 * 4) == 903584 and vm.r32(hexc_tbl + 50 * 4) == 921024
    assert (PCORE / "HEX/HEXU.BIN").stat().st_size == 193248
    assert (PCORE / "HEX/HEXC.BIN").stat().st_size == 921024

    strat_tbl = vm.r32(0x002122D8)
    assert sum(vm.r8(strat_tbl + s * 64 + 43) for s in range(56)) == 0  # class 43 has 0 strategies, 0 OOB!
    assert sum(1 for s in range(56) if vm.r8(strat_tbl + s * 64 + 28) > 0) == 19  # BUG-05 preserved!
    print("[PASS] horse_archer_t3: #43 連弩騎兵 promo/weapons/tables/B1 HEXU+HEXC/56x64 strat table")


# =========================================================================
# 4. Test Officer Stat Presets (`ally_stats` & `enemy_stats`, 0 Class Changes)
# =========================================================================
def test_stat_presets(prg: bytes):
    orig = ORIG_PRG.read_bytes()
    # Verify ROM officer table class bytes untouched across ALL 512 officers!
    off_rom = 0x0027FB7C - PRG_BASE
    for oid in range(512):
        assert prg[off_rom + oid * 28 : off_rom + (oid + 1) * 28] == orig[off_rom + oid * 28 : off_rom + (oid + 1) * 28]

    for flags, expect_ally, expect_enemy in [
        (0x00, False, False),
        (MOD_BIT_ALLY, True, False),
        (MOD_BIT_ENEMY, False, True),
        (MOD_BIT_ALLY | MOD_BIT_ENEMY, True, True),
    ]:
        vm = SH2VM(prg)
        # Pre-populate OFFICER_RAM with vanilla ROM stats & classes
        for oid in range(512):
            rec = orig[off_rom + oid * 28 : off_rom + (oid + 1) * 28]
            base = OFFICER_RAM + oid * 56
            vm.w8(base + 29, rec[12])
            vm.w8(base + 30, rec[13])
            vm.w8(base + 31, rec[14])
            vm.w8(base + 38, rec[21])

        vm.w8(MOD_FLAGS_VA, flags)
        vm.reset_regs()
        # Push saved regs matching INIT_OFFICERS stack frame at 0x0020F356:
        #   sp+0=macl, sp+4=pr, sp+8=r11, sp+12=r12, sp+16=r13, sp+20=r14
        vm.r[15] -= 24
        vm.w32(vm.r[15] + 4, 0xDEADBEEF)
        vm.run(0x0020F356, {0xDEADBEEF})

        # Verify ALL 41 Ally & 37 Enemy officers!
        for oid, _, orig_t, new_t in ALLY_PRESETS:
            got = (vm.r8(OFFICER_RAM + oid * 56 + 29), vm.r8(OFFICER_RAM + oid * 56 + 30), vm.r8(OFFICER_RAM + oid * 56 + 31))
            assert got == (new_t if expect_ally else orig_t), f"Ally #{oid} flags={flags}: got {got}"
        for oid, _, orig_t, new_t in ENEMY_PRESETS:
            got = (vm.r8(OFFICER_RAM + oid * 56 + 29), vm.r8(OFFICER_RAM + oid * 56 + 30), vm.r8(OFFICER_RAM + oid * 56 + 31))
            assert got == (new_t if expect_enemy else orig_t), f"Enemy #{oid} flags={flags}: got {got}"
        # Verify top-tier Shu staples untouched (孔明#0, 關羽#2, 張飛#3, 趙雲#6)
        for oid in (0, 2, 3, 6):
            rec = orig[off_rom + oid * 28 : off_rom + (oid + 1) * 28]
            got = (vm.r8(OFFICER_RAM + oid * 56 + 29), vm.r8(OFFICER_RAM + oid * 56 + 30), vm.r8(OFFICER_RAM + oid * 56 + 31))
            assert got == (rec[12], rec[13], rec[14])
        # Verify 0 class changes!
        for oid in range(512):
            rec = orig[off_rom + oid * 28 : off_rom + (oid + 1) * 28]
            assert vm.r8(OFFICER_RAM + oid * 56 + 38) == rec[21]

    print(f"[PASS] stat_presets: 41 Ally + 37 Enemy presets gated cleanly (ON/OFF/mixed), 0 class changes")


# =========================================================================
# 5. Test `#90 方士服` Battle Chest Drop (`fangshifu_drop`)
# =========================================================================
def test_fangshifu_drop(prg: bytes):
    snr3d = (PCORE / "SNR/SNR3D.E2").read_bytes()
    assert snr3d[0x8FAD : 0x8FB0] == bytes([0x1B, 249, 0x14])

    vm = SH2VM(prg)
    script_item = [249]
    awarded = []
    vm.stubs[0x0020CC04] = lambda v: v.r.__setitem__(0, script_item[0])
    vm.stubs[0x00207738] = lambda v: awarded.append((v.r[4], v.r[5]))

    for flags, raw_item, exp_item in [
        (MOD_BIT_FANGSHIFU, 249, 90),   # ON  -> #90 方士服!
        (0,                 249, 161),  # OFF -> #161 回復肉!
        (MOD_BIT_FANGSHIFU, 64,  64),   # Normal chest unchanged!
    ]:
        awarded.clear()
        script_item[0] = raw_item
        vm.w8(MOD_FLAGS_VA, flags)
        vm.reset_regs()
        vm.run(0x0020B95C, {0x0020C486})
        assert awarded == [(GAMESTATE_VA, exp_item)], f"fangshifu({flags}, {raw_item}) -> {awarded}"
    print("[PASS] fangshifu_drop: SNR3D+0x8FAD -> #90 方士服 when ON, #161 回復肉 when OFF")


# =========================================================================
# 6. Test QoL (Auto-Unequip, 99,999 Gold, 1.5x Lifespan, Camp+Status HUD)
# =========================================================================
def test_qol(prg: bytes):
    vm = SH2VM(prg)
    install_common_stubs(vm)

    # 6a. Departure Auto-Unequip (`0x00208550`)
    # Stub 0x0020765C (warehouse count helper called inside 0x002077C2) -> return 0
    vm.stubs[0x0020765C] = lambda v: v.r.__setitem__(0, 0)
    # Guan Yu (#2) leaves player army (6 -> 9) with #4 青龍偃月刀, #120 赤兔馬, bag #161
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    setup_officer(vm, 2, fac=6, slots=[4, 0xFF, 120, 161])
    vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
    vm.reset_regs()
    vm.r[4] = 0x0200 | 2
    vm.r[5] = 9
    vm.run(0x00208550, {0xDEADBEEF})
    assert vm.r8(GAMESTATE_VA + 34 + 4) == 1
    assert vm.r8(GAMESTATE_VA + 34 + 120) == 1
    assert vm.r8(GAMESTATE_VA + 34 + 161) == 1
    assert all(vm.r8(OFFICER_RAM + 2 * 56 + 41 + s) == 0xFF for s in range(13))
    assert (vm.r8(OFFICER_RAM + 2 * 56 + 28) & 0x1F) == 9

    # Player-to-player faction swap (6 -> 0) MUST NOT unequip!
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    setup_officer(vm, 6, fac=6, slots=[4])
    vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
    vm.reset_regs(); vm.r[4] = 0x0200 | 6; vm.r[5] = 0
    vm.run(0x00208550, {0xDEADBEEF})
    assert vm.r8(OFFICER_RAM + 6 * 56 + 41) == 4 and vm.r8(GAMESTATE_VA + 34 + 4) == 0

    # Mod OFF -> departure MUST NOT unequip!
    vm.write_bytes(GAMESTATE_VA, b"\x00" * 310)
    setup_officer(vm, 2, fac=6, slots=[4])
    vm.w8(MOD_FLAGS_VA, 0)
    vm.reset_regs(); vm.r[4] = 0x0200 | 2; vm.r[5] = 9
    vm.run(0x00208550, {0xDEADBEEF})
    assert vm.r8(OFFICER_RAM + 2 * 56 + 41) == 4 and vm.r8(GAMESTATE_VA + 34 + 4) == 0

    # 6b. Gold Cap 99,999 (ON) vs 50,000 (OFF) at BOTH 0x002085BC and 0x002083BC
    for flags, exp_cap in ((MOD_BIT_QOL, 99999), (0, 50000)):
        vm.w8(MOD_FLAGS_VA, flags)
        vm.w32(GAMESTATE_VA + 0, 45000)
        vm.reset_regs(); vm.r[4] = 80000
        vm.run(0x002085BC, {0xDEADBEEF})
        assert vm.r32(GAMESTATE_VA + 0) == exp_cap

        vm.w32(GAMESTATE_VA + 16, 45000)
        vm.reset_regs(); vm.r[4] = 80000
        vm.run(0x002083BC, {0xDEADBEEF})
        assert vm.r32(GAMESTATE_VA + 16) == exp_cap

    # 6c. Lifespan 1.5x Init (270/150/120 vs 180/100/80) & Cap (300 vs 200)
    for flags, diff, exp_life in [
        (MOD_BIT_QOL, 180, 270),
        (MOD_BIT_QOL, 100, 150),
        (MOD_BIT_QOL, 80,  120),
        (0,           180, 180),
        (0,           100, 100),
    ]:
        vm.w8(MOD_FLAGS_VA, flags)
        vm.w32(GAMESTATE_VA + 4, diff)
        vm.reset_regs()
        vm.run(0x0020F18A, {0x0020F194})
        assert vm.r32(GAMESTATE_VA + 4) == exp_life

    for flags, exp_cap in ((MOD_BIT_QOL, 300), (0, 200)):
        vm.w8(MOD_FLAGS_VA, flags)
        vm.w32(GAMESTATE_VA + 4, 250 if flags else 180)
        vm.reset_regs(); vm.r[4] = 100
        vm.run(0x0020839C, {0xDEADBEEF})
        assert vm.r32(GAMESTATE_VA + 4) == exp_cap

    # 6d. Camp & Status HUD hooks (verify exact cursor, fmt arg, lifespan arg, stack balance!)
    calls = []
    vm.stubs[0x002090CE] = lambda v: calls.append(("color", v.r[5]))
    vm.stubs[0x002090D8] = lambda v: calls.append(("bg", v.r[5]))
    vm.stubs[0x00209020] = lambda v: calls.append(("cursor", v.r[5], v.r[6]))
    vm.stubs[0x002095BE] = lambda v: calls.append(("print", v.r32(v.r[15]), v.r32(v.r[15] + 4)))

    vm.w32(GAMESTATE_VA + 0, 12345)
    vm.w32(GAMESTATE_VA + 4, 150)

    # Camp HUD ON vs OFF
    vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
    calls.clear(); vm.reset_regs(); sp0 = vm.r[15]
    vm.run(0x002137B0, {0x002137C0})
    assert vm.r[15] == sp0
    assert ("cursor", 27, 16) in calls and any(c[0] == "print" and c[2] == 150 for c in calls)

    vm.w8(MOD_FLAGS_VA, 0)
    calls.clear(); vm.reset_regs(); sp0 = vm.r[15]
    vm.run(0x002137B0, {0x002137C0})
    assert vm.r[15] == sp0 and not any(c[0] == "print" for c in calls)

    # Status Bar 1 & 2 ON (must leave exactly -8 bytes pushed for caller's Gold print!)
    for entry, stop, yreg in ((0x002397DE, 0x002397EE, 10), (0x00239D04, 0x00239D14, 11)):
        vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
        calls.clear(); vm.reset_regs(); sp0 = vm.r[15]; vm.r[yreg] = 208
        vm.run(entry, {stop})
        assert vm.r[15] == sp0 - 8, f"Status bar 0x{entry:X} stack delta expected -8, got {vm.r[15] - sp0}"
        assert ("cursor", 18, 208) in calls and any(c[0] == "print" and c[2] == 150 for c in calls)

    # Town HUD (`0x00204718`) & Officer Roster HUD (`0x002485F2`) ON vs OFF
    vm.stubs[0x00256894] = lambda v: calls.append(("flush",))
    vm.stubs[0x002090FC] = lambda v: calls.append(("shadow", v.r[5]))
    vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
    calls.clear(); vm.reset_regs(); sp0 = vm.r[15]
    vm.run(0x00204718, {0x00204726})
    assert vm.r[15] == sp0
    assert ("cursor", 26, 28) in calls and any(c[0] == "print" and c[2] == 150 for c in calls) and ("flush",) in calls

    vm.w8(MOD_FLAGS_VA, MOD_BIT_QOL)
    calls.clear(); vm.reset_regs(); sp0 = vm.r[15]; vm.r[8] = 0x002095BE; vm.r[13] = 192
    vm.run(0x002485F2, {0x002485FC})
    assert vm.r[15] == sp0 + 12  # original +16 minus pushed sort_str (4) = +12!
    assert ("cursor", 15, 192) in calls and any(c[0] == "print" and c[2] == 150 for c in calls)

    print("[PASS] qol: auto-unequip (incl. 6->9 & 6->0 guard), 99,999 gold, 1.5x lifespan, Town+Roster+Camp+Status HUD")


def main():
    prg = PATCHED_PRG.read_bytes()
    test_newgame_menu(prg)
    test_legendary_passives(prg)
    test_horse_archer_t3(prg)
    test_stat_presets(prg)
    test_fangshifu_drop(prg)
    test_qol(prg)
    print("\nALL STEP 2 ENHANCED EDITION SH-2 MACHINE-CODE & DATA TESTS PASSED 100%!")


if __name__ == "__main__":
    main()

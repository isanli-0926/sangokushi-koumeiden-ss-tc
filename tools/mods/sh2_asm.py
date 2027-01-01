#!/usr/bin/env python3
"""
Clean, self-verifying Hitachi SH-2 Big-Endian Mini-Assembler & Shared Mod ABI
for SEGA SATURN《三國志孔明傳》(T-7629G V1.000).

All Step 2 modular patches share the canonical per-save-slot ABI:
  - GAMESTATE_VA  = 0x0028D1F0
  - GOLD_HI_VA    = 0x0028D30F (warehouse[253]: bit0 = gold>>16, bit1 = gs16>>16)
  - MOD_FLAGS_VA  = 0x0028D310 (warehouse[254]: 6-bit per-save modular toggle mask)
  - OFFICER_RAM   = 0x00298218 (512 x 56B runtime officer table)
  - ITEM_RAM      = 0x0028D61C (255 x 20B runtime item table)
  - BATTLE_UNITS  = 0x002BC488 (45 x 28B active battle unit array)
"""

import struct
from typing import Dict, List, Optional, Tuple

PRG_BASE = 0x00204000

# Canonical Saturn RAM addresses
GAMESTATE_VA = 0x0028D1F0
GOLD_HI_VA   = GAMESTATE_VA + 34 + 253  # 0x0028D30F (persisted in every save!)
MOD_FLAGS_VA = GAMESTATE_VA + 34 + 254  # 0x0028D310 (persisted in every save!)
OFFICER_RAM  = 0x00298218
ITEM_RAM     = 0x0028D61C
BATTLE_UNITS = 0x002BC488

# Per-save modular feature bitmask (stored in MOD_FLAGS_VA)
MOD_BIT_LEGENDARY = 0x01  # bit 0: 11 legendary item passives + Red Hare terrain
MOD_BIT_HARCHER3  = 0x02  # bit 1: Tier-3 連弩騎兵 (#43) promotion, weapons, B1 sprites
MOD_BIT_ALLY      = 0x04  # bit 2: Curated ally stat preset (applied at New Game)
MOD_BIT_ENEMY     = 0x08  # bit 3: Curated enemy boss stat preset (applied at New Game)
MOD_BIT_FANGSHIFU = 0x10  # bit 4: #90 方士服 battle chest drop
MOD_BIT_QOL       = 0x20  # bit 5: Departure auto-unequip, 99,999 gold, 1.5x lifespan, HUD
MOD_ALL_MASK      = 0x3F


def read_at_va(patcher, va: int, length: int) -> bytes:
    off = va - PRG_BASE
    return bytes(patcher.buf[off : off + length])


def expect_and_write(patcher, va: int, expected: bytes, replacement: bytes, label: str):
    assert len(expected) == len(replacement), f"[{label}] len mismatch ({len(expected)} vs {len(replacement)})"
    actual = read_at_va(patcher, va, len(expected))
    if actual != expected:
        raise AssertionError(
            f"[{label}] Original byte mismatch at VA 0x{va:08X}!\n"
            f"  expected: {expected.hex()}\n"
            f"  actual:   {actual.hex()}"
        )
    patcher.write_at_va(va, replacement)


class SH2Asm:
    """
    Minimal, exact SH-2 big-endian assembler with symbolic labels and automatic
    4-byte-aligned literal pool placement at the end of the emitted block.

    All branch displacements & PC-relative pool offsets are strictly bounds-checked.
    """

    def __init__(self, base_va: int):
        assert base_va % 2 == 0, f"SH-2 code base_va 0x{base_va:08X} must be 2-byte aligned"
        self.base_va = base_va
        self.words: List[int] = []
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, str, str]] = []  # (word_idx, kind, target_label)
        self.lit32: List[Tuple[int, int, int]] = []   # (word_idx, rn, value_u32)
        self.lit16: List[Tuple[int, int, int]] = []   # (word_idx, rn, value_u16)
        self.lit_label32: List[Tuple[int, int, str]] = []  # (word_idx, rn, label_name)

    @property
    def pc(self) -> int:
        return self.base_va + len(self.words) * 2

    def label(self, name: str):
        assert name not in self.labels, f"Duplicate label {name!r}"
        self.labels[name] = len(self.words)

    def raw(self, w: int):
        self.words.append(w & 0xFFFF)

    # --- Basic & System ---
    def nop(self):          self.raw(0x0009)
    def rts(self):          self.raw(0x000B)
    def clrt(self):         self.raw(0x0008)
    def sett(self):         self.raw(0x0018)
    def sts_pr(self, rn):   self.raw(0x002A | ((rn & 15) << 8))
    def sts_macl(self, rn): self.raw(0x001A | ((rn & 15) << 8))
    def stsl_pr(self, rn=15):  self.raw(0x4022 | ((rn & 15) << 8))
    def ldsl_pr(self, rn=15):  self.raw(0x4026 | ((rn & 15) << 8))
    def stsl_macl(self, rn=15): self.raw(0x4012 | ((rn & 15) << 8))
    def ldsl_macl(self, rn=15): self.raw(0x4016 | ((rn & 15) << 8))
    def movt(self, rn):     self.raw(0x0029 | ((rn & 15) << 8))

    # --- Moves & Loads/Stores ---
    def mov(self, rm, rn):         self.raw(0x6003 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_imm(self, imm, rn):
        assert -128 <= imm <= 127, f"mov #imm out of range: {imm}"
        self.raw(0xE000 | ((rn & 15) << 8) | (imm & 0xFF))
    def mov_l_pc(self, val: int, rn: int):
        self.lit32.append((len(self.words), rn & 15, val & 0xFFFFFFFF))
        self.raw(0xD000 | ((rn & 15) << 8))
    def mov_l_label(self, label_name: str, rn: int):
        self.lit_label32.append((len(self.words), rn & 15, label_name))
        self.raw(0xD000 | ((rn & 15) << 8))
    def mov_w_pc(self, val: int, rn: int):
        self.lit16.append((len(self.words), rn & 15, val & 0xFFFF))
        self.raw(0x9000 | ((rn & 15) << 8))

    def mov_b_ld(self, rm, rn):    self.raw(0x6000 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_ld(self, rm, rn):    self.raw(0x6001 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_ld(self, rm, rn):    self.raw(0x6002 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_b_ld_inc(self, rm, rn): self.raw(0x6004 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_ld_inc(self, rm, rn): self.raw(0x6005 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_ld_inc(self, rm, rn): self.raw(0x6006 | ((rn & 15) << 8) | ((rm & 15) << 4))

    def mov_b_st(self, rm, rn):    self.raw(0x2000 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_st(self, rm, rn):    self.raw(0x2001 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_st(self, rm, rn):    self.raw(0x2002 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_b_st_dec(self, rm, rn): self.raw(0x2004 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_st_dec(self, rm, rn): self.raw(0x2005 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_st_dec(self, rm, rn): self.raw(0x2006 | ((rn & 15) << 8) | ((rm & 15) << 4))

    def push(self, rm): self.mov_l_st_dec(rm, 15)
    def pop(self, rn):  self.mov_l_ld_inc(15, rn)

    def mov_l_ld_disp(self, disp_bytes, rm, rn):
        assert disp_bytes % 4 == 0 and 0 <= disp_bytes <= 60
        self.raw(0x5000 | ((rn & 15) << 8) | ((rm & 15) << 4) | (disp_bytes // 4))
    def mov_l_st_disp(self, rm, disp_bytes, rn):
        assert disp_bytes % 4 == 0 and 0 <= disp_bytes <= 60
        self.raw(0x1000 | ((rn & 15) << 8) | ((rm & 15) << 4) | (disp_bytes // 4))
    def mov_b_ld_disp_r0(self, disp, rm):
        assert 0 <= disp <= 15
        self.raw(0x8400 | ((rm & 15) << 4) | disp)
    def mov_b_st_disp_r0(self, disp, rn):
        assert 0 <= disp <= 15
        self.raw(0x8000 | ((rn & 15) << 4) | disp)
    def mov_w_ld_disp_r0(self, disp_bytes, rm):
        assert disp_bytes % 2 == 0 and 0 <= disp_bytes <= 30
        self.raw(0x8500 | ((rm & 15) << 4) | (disp_bytes // 2))
    def mov_w_st_disp_r0(self, disp_bytes, rn):
        assert disp_bytes % 2 == 0 and 0 <= disp_bytes <= 30
        self.raw(0x8100 | ((rn & 15) << 4) | (disp_bytes // 2))
    def mov_b_ld_r0(self, rm, rn): self.raw(0x000C | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_ld_r0(self, rm, rn): self.raw(0x000D | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_ld_r0(self, rm, rn): self.raw(0x000E | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_b_st_r0(self, rm, rn): self.raw(0x0004 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_w_st_r0(self, rm, rn): self.raw(0x0005 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mov_l_st_r0(self, rm, rn): self.raw(0x0006 | ((rn & 15) << 8) | ((rm & 15) << 4))

    # --- Extensions & Bitwise & Shifts ---
    def extu_b(self, rm, rn): self.raw(0x600C | ((rn & 15) << 8) | ((rm & 15) << 4))
    def extu_w(self, rm, rn): self.raw(0x600D | ((rn & 15) << 8) | ((rm & 15) << 4))
    def exts_b(self, rm, rn): self.raw(0x600E | ((rn & 15) << 8) | ((rm & 15) << 4))
    def exts_w(self, rm, rn): self.raw(0x600F | ((rn & 15) << 8) | ((rm & 15) << 4))
    def not_(self, rm, rn):   self.raw(0x6007 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def neg(self, rm, rn):    self.raw(0x600B | ((rn & 15) << 8) | ((rm & 15) << 4))
    def tst(self, rm, rn):    self.raw(0x2008 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def and_(self, rm, rn):   self.raw(0x2009 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def xor(self, rm, rn):    self.raw(0x200A | ((rn & 15) << 8) | ((rm & 15) << 4))
    def or_(self, rm, rn):    self.raw(0x200B | ((rn & 15) << 8) | ((rm & 15) << 4))
    def tst_imm(self, imm):   self.raw(0xC800 | (imm & 0xFF))
    def and_imm(self, imm):   self.raw(0xC900 | (imm & 0xFF))
    def xor_imm(self, imm):   self.raw(0xCA00 | (imm & 0xFF))
    def or_imm(self, imm):    self.raw(0xCB00 | (imm & 0xFF))
    def shll(self, rn):       self.raw(0x4000 | ((rn & 15) << 8))
    def shlr(self, rn):       self.raw(0x4001 | ((rn & 15) << 8))
    def shll2(self, rn):      self.raw(0x4008 | ((rn & 15) << 8))
    def shlr2(self, rn):      self.raw(0x4009 | ((rn & 15) << 8))
    def shll8(self, rn):      self.raw(0x4018 | ((rn & 15) << 8))
    def shlr8(self, rn):      self.raw(0x4019 | ((rn & 15) << 8))
    def shll16(self, rn):     self.raw(0x4028 | ((rn & 15) << 8))
    def shlr16(self, rn):     self.raw(0x4029 | ((rn & 15) << 8))
    def shar(self, rn):       self.raw(0x4021 | ((rn & 15) << 8))

    # --- Arithmetic & Compare ---
    def add(self, rm, rn):    self.raw(0x300C | ((rn & 15) << 8) | ((rm & 15) << 4))
    def sub(self, rm, rn):    self.raw(0x3008 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def add_imm(self, imm, rn):
        assert -128 <= imm <= 127, f"add #imm out of range: {imm}"
        self.raw(0x7000 | ((rn & 15) << 8) | (imm & 0xFF))
    def mulu_w(self, rm, rn): self.raw(0x200E | ((rn & 15) << 8) | ((rm & 15) << 4))
    def muls_w(self, rm, rn): self.raw(0x200F | ((rn & 15) << 8) | ((rm & 15) << 4))
    def mul_l(self, rm, rn):  self.raw(0x0007 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def dt(self, rn):         self.raw(0x4010 | ((rn & 15) << 8))

    def cmp_eq(self, rm, rn): self.raw(0x3000 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def cmp_hs(self, rm, rn): self.raw(0x3002 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def cmp_ge(self, rm, rn): self.raw(0x3003 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def cmp_hi(self, rm, rn): self.raw(0x3006 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def cmp_gt(self, rm, rn): self.raw(0x3007 | ((rn & 15) << 8) | ((rm & 15) << 4))
    def cmp_eq_imm(self, imm):
        assert -128 <= imm <= 127
        self.raw(0x8800 | (imm & 0xFF))
    def cmp_pz(self, rn):     self.raw(0x4011 | ((rn & 15) << 8))
    def cmp_pl(self, rn):     self.raw(0x4015 | ((rn & 15) << 8))

    # --- Branches & Calls ---
    def bt(self, label):      self.fixups.append((len(self.words), "bt", label)); self.raw(0x8900)
    def bf(self, label):      self.fixups.append((len(self.words), "bf", label)); self.raw(0x8B00)
    def bt_s(self, label):    self.fixups.append((len(self.words), "bt_s", label)); self.raw(0x8D00)
    def bf_s(self, label):    self.fixups.append((len(self.words), "bf_s", label)); self.raw(0x8F00)
    def bra(self, label):     self.fixups.append((len(self.words), "bra", label)); self.raw(0xA000)
    def bsr(self, label):     self.fixups.append((len(self.words), "bsr", label)); self.raw(0xB000)
    def jsr(self, rn):        self.raw(0x400B | ((rn & 15) << 8))
    def jmp(self, rn):        self.raw(0x402B | ((rn & 15) << 8))

    def emit_bytes(self, data: bytes, align: int = 1):
        """Embed raw data inline (after an rts/bra) with optional alignment."""
        assert align in (1, 2, 4)
        cur_bytes = len(self.words) * 2
        if align == 4 and (self.base_va + cur_bytes) % 4 != 0:
            self.raw(0x0000)
        if len(data) % 2 != 0:
            data = data + b"\x00"
        for i in range(0, len(data), 2):
            self.words.append(struct.unpack(">H", data[i : i + 2])[0])

    def build(self) -> bytes:
        words = list(self.words)
        # Emit 16-bit literals first (deduplicated)
        pool16_map: Dict[int, int] = {}
        for idx, rn, val in self.lit16:
            if val not in pool16_map:
                pool16_map[val] = len(words)
                words.append(val)
            lit_idx = pool16_map[val]
            # EA = pc + 4 + disp * 2 = (idx + 2 + disp) * 2
            disp = lit_idx - idx - 2
            assert 0 <= disp <= 255, f"mov.w literal pool out of range (disp={disp} at idx {idx})"
            words[idx] = 0x9000 | (rn << 8) | disp

        # Align to 4 bytes before 32-bit literal pool
        if (self.base_va + len(words) * 2) % 4 != 0:
            words.append(0x0000)

        # Resolve label-based 32-bit literals
        all_lit32 = list(self.lit32)
        for idx, rn, lname in self.lit_label32:
            assert lname in self.labels, f"Unknown label {lname!r} in mov_l_label"
            all_lit32.append((idx, rn, self.base_va + self.labels[lname] * 2))

        pool32_map: Dict[int, int] = {}
        for idx, rn, val in all_lit32:
            if val not in pool32_map:
                pool32_map[val] = len(words)
                words.append((val >> 16) & 0xFFFF)
                words.append(val & 0xFFFF)
            lit_va = self.base_va + pool32_map[val] * 2
            pc_aligned = (self.base_va + idx * 2 + 4) & ~3
            assert (lit_va - pc_aligned) % 4 == 0
            disp = (lit_va - pc_aligned) // 4
            assert 0 <= disp <= 255, f"mov.l literal pool out of range (disp={disp} at idx {idx})"
            words[idx] = 0xD000 | (rn << 8) | disp

        # Resolve branch fixups
        for idx, kind, lname in self.fixups:
            assert lname in self.labels, f"Unknown branch label {lname!r}"
            target_idx = self.labels[lname]
            disp = target_idx - idx - 2
            if kind in ("bt", "bf", "bt_s", "bf_s"):
                assert -128 <= disp <= 127, f"{kind} to {lname!r} out of range (disp={disp})"
                base_op = {"bt": 0x8900, "bf": 0x8B00, "bt_s": 0x8D00, "bf_s": 0x8F00}[kind]
                words[idx] = base_op | (disp & 0xFF)
            elif kind in ("bra", "bsr"):
                assert -2048 <= disp <= 2047, f"{kind} to {lname!r} out of range (disp={disp})"
                base_op = 0xA000 if kind == "bra" else 0xB000
                words[idx] = base_op | (disp & 0xFFF)
            else:
                raise ValueError(kind)

        return struct.pack(f">{len(words)}H", *words)


def emit_tail_code(patcher, builder_fn, align: int = 4) -> int:
    """Allocate & emit SH2Asm block in Work RAM-L tail at exact aligned VA."""
    # Pre-align patcher tail cursor so builder knows its exact base_va!
    rem = patcher.tail_cursor_va % align
    if rem:
        patcher.alloc_tail(b"\x00" * (align - rem), align=1)
    base_va = patcher.tail_cursor_va
    asm = SH2Asm(base_va)
    builder_fn(asm)
    blob = asm.build()
    got_va = patcher.alloc_tail(blob, align=align)
    assert got_va == base_va, f"Tail VA shifted: expected 0x{base_va:08X}, got 0x{got_va:08X}"
    return base_va


def make_jump_trampoline(site_va: int, target_va: int, reg: int = 0, delay_insn: int = 0x0009) -> bytes:
    """
    Build a 10-byte (if site_va%4==2) or 12-byte (if site_va%4==0) absolute jump trampoline:
      mov.l @(pc_pool), r<reg>
      jmp @r<reg>
      <delay_insn>
      [nop if needed for 4-byte align]
      .long target_va
    """
    if site_va % 4 == 0:
        # site+0: D<r>01  (EA = (site+4)&~3 + 4 = site+8!)
        # site+2: 4<r>2B  jmp @r<reg>
        # site+4: delay_insn
        # site+6: nop
        # site+8: target_va
        return struct.pack(">HHHHI", 0xD001 | (reg << 8), 0x402B | (reg << 8), delay_insn, 0x0009, target_va)
    else:
        # site+0 (mod4=2): D<r>01 (EA = (site+4)&~3 + 4 = (site+2) + 4 = site+6!)
        # site+2: 4<r>2B  jmp @r<reg>
        # site+4: delay_insn
        # site+6: target_va (4-byte aligned!)
        return struct.pack(">HHHI", 0xD001 | (reg << 8), 0x402B | (reg << 8), delay_insn, target_va)


def make_jsr_trampoline(site_va: int, target_va: int, reg: int = 0, delay_insn: int = 0x0009) -> bytes:
    """Same as make_jump_trampoline, using jsr @r<reg> (caller must branch over literal or site skips it)."""
    raise NotImplementedError("Prefer make_jump_trampoline -> tail routine -> jmp back to resume_va!")

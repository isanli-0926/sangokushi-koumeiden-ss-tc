#!/usr/bin/env python3
"""
SH-2 Binary Patcher for Sega Saturn《三国志孔明传》AP_MAIN.PRG (PRG_BASE = 0x00204000).

Injects a clean, stack-free, underflow-proof dual-bank font lookup hook:
- Replaces find_kanji_index @ VA 0x002087E4 (sole caller: render_kanji_4bpp @ VA 0x00208854)
  with a 12-byte trampoline jumping to our dual-bank search routine at VA 0x002EB400.
- Patches VA 0x00208858..0x00208865 inside render_kanji_4bpp so r0 (returned directly as
  a 32-bit glyph bitmap pointer by our hook) is used verbatim instead of (0x0026DA68 + idx*32).
- Dual-bank memory map (strictly inside Work RAM-L, ZERO touch on .bss 0x0028D07C..0x002D3A6C
  or Work RAM-H 0x060xxxxx):
    * Bank 0: reclaimed original font slot 0x0026C970..0x0027E9E8 (73,848 B, up to 2,172 glyphs)
              (or untouched original JP font in Hybrid PoC mode!)
    * Bank 1 + Hook + String Overflow Pool: appended Work RAM-L tail 0x002EB400..0x002FF800 (82,944 B)
- Lookup order: searches Bank 1 FIRST (half-open unsigned [lo, hi) binary search),
  then Bank 0; falls back safely to bank0_bmp[0] (full-width blank space) if not found.
"""

import struct
from pathlib import Path

PRG_BASE = 0x00204000
ORIG_PRG_SIZE = 947146  # 0x0E73CA -> ends at VA 0x002EB3CA

BANK0_TBL_VA = 0x0026C970  # file offset 0x068970
BANK0_BMP_VA = 0x0026DA68  # file offset 0x069A68
BANK0_END_VA = 0x0027E9E8  # file offset 0x07A9E8 (total 73,848 B)
BANK0_MAX_GLYPHS = 2172

TAIL_START_VA = 0x002EB400  # 4-byte aligned free Work RAM-L start (file offset 0x0E7400)
TAIL_LIMIT_VA = 0x002FF800  # Safe ceiling below 0x00300000 (82,944 B total)


def assemble_dual_bank_hook(
    hook_va: int,
    bank1_tbl: int,
    bank1_cnt: int,
    bank1_bmp: int,
    bank0_tbl: int,
    bank0_cnt: int,
    bank0_bmp: int,
) -> bytes:
    """
    Assemble the exact SH-2 machine code for:
        uint8* get_glyph_ptr(uint16 code_r4);

    Uses ONLY scratch registers r0..r7 (ZERO stack pushes, preserves r8..r15 & pr!).
    Input:  r4 = zero-extended uint16 character code (from trampoline delay slot extu.w r4, r4)
    Output: r0 = 32-bit pointer to 32-byte 16x16 1-bpp glyph bitmap.

    Layout starting at hook_va (4-byte aligned):
      +0x00: mov.l @(desc_va), r2      ; r2 -> descriptor array [ {tbl1,cnt1,bmp1}, {tbl0,cnt0,bmp0} ]
      +0x02: mov #2, r3                ; 2 banks to try (wait: we need r3 for bmp -> use r3 in outer, load bmp from @(8,r2)!)
      Actually even cleaner: unroll outer loop or keep bank_ptr in r2 and bank_left in... we have 8 regs r0..r7:
        r4 = target uint16 (constant)
        r2 = ptr to current bank descriptor (12 bytes: +0 tbl, +4 cnt, +8 bmp)
        r3 = remaining banks (2 -> 1 -> 0)
        r1 = current bank tbl ptr
        r5 = lo (0)
        r6 = hi (cnt)
        r7 = mid
        r0 = scratch / loaded code / return ptr
      Look how clean that is! Every single register fits with ZERO stack usage!
    """
    # Let's track exact byte offsets and emit instructions + verify branch displacements!
    # Code section (32 instructions = 64 bytes, 0x00..0x3F), followed by 4-byte aligned literal/descriptor pool at +0x40!
    insns = []

    def emit(word: int):
        insns.append(word)

    # Offsets (in bytes from hook_va):
    # +0x00: D20F -> mov.l @(disp=15 -> ((0x00+4)&~3)+60 = 0x40), r2  ; r2 = &desc[0] (hook_va + 0x44)
    # Wait: let's compute exact pool offset dynamically after emitting all instructions!
    # Placeholders for PC-relative loads:
    # idx 0 (+0x00): mov.l @(pool_desc_ptr), r2
    emit(0xD200)  # patched below -> points to literal holding (hook_va + desc_off)
    # idx 1 (+0x02): mov #2, r3
    emit(0xE302)

    # bank_loop (idx 2, +0x04):
    bank_loop = len(insns)
    # +0x04: mov.l @(0, r2), r1   ; r1 = bank.tbl
    emit(0x5120)
    # +0x06: mov.l @(4, r2), r6   ; r6 = bank.cnt (= hi)
    emit(0x5621)
    # +0x08: mov #0, r5           ; r5 = 0 (= lo)
    emit(0xE500)

    # bsearch_loop (idx 5, +0x0A):
    bsearch_loop = len(insns)
    # +0x0A: cmp/hs r6, r5        ; T = (lo >= hi) unsigned
    emit(0x3562)
    # +0x0C: bt next_bank         ; if lo >= hi, not found in this bank!
    idx_bt_next = len(insns)
    emit(0x8900)  # patched below

    # +0x0E: mov r5, r7           ; r7 = lo
    emit(0x6753)
    # +0x10: add r6, r7           ; r7 = lo + hi
    emit(0x376C)
    # +0x12: shlr r7              ; r7 = mid = (lo + hi) >> 1 (logical right shift!)
    emit(0x4701)
    # +0x14: mov r7, r0           ; r0 = mid
    emit(0x6073)
    # +0x16: shll r0              ; r0 = mid * 2
    emit(0x4000)
    # +0x18: mov.w @(r0, r1), r0  ; r0 = sign-extended tbl[mid]
    emit(0x001D)
    # +0x1A: extu.w r0, r0        ; r0 = uint16 cur
    emit(0x600D)
    # +0x1C: cmp/eq r4, r0        ; T = (cur == target)
    emit(0x3040)
    # +0x1E: bt found             ; if cur == target -> found!
    idx_bt_found = len(insns)
    emit(0x8900)  # patched below

    # +0x20: cmp/hi r0, r4        ; T = (target > cur) unsigned (i.e. cur < target)
    emit(0x3406)
    # +0x22: bf go_left           ; if target <= cur -> hi = mid
    idx_bf_left = len(insns)
    emit(0x8B00)  # patched below

    # go_right: lo = mid + 1
    # +0x24: mov r7, r5           ; r5 = mid
    emit(0x6573)
    # +0x26: bra bsearch_loop
    idx_bra1 = len(insns)
    emit(0xA000)  # patched below
    # +0x28: add #1, r5           ; (delay slot) r5 = mid + 1
    emit(0x7501)

    # go_left (idx 21, +0x2A): hi = mid
    go_left = len(insns)
    # +0x2A: bra bsearch_loop
    idx_bra2 = len(insns)
    emit(0xA000)  # patched below
    # +0x2C: mov r7, r6           ; (delay slot) r6 = mid
    emit(0x6673)

    # next_bank (idx 23, +0x2E):
    next_bank = len(insns)
    # +0x2E: add #12, r2          ; advance r2 to next 12-byte bank descriptor
    emit(0x720C)
    # +0x30: dt r3                ; r3--; T = (r3 == 0)
    emit(0x4310)
    # +0x32: bf bank_loop         ; if r3 != 0, search Bank 0!
    idx_bf_bank = len(insns)
    emit(0x8B00)  # patched below

    # fallback_blank (idx 26, +0x34): not found in either bank -> return bank0_bmp!
    # Note: r2 currently points to desc_end (= &desc[0] + 24), so bank0.bmp is at r2 - 4!
    # +0x34: add #-4, r2
    emit(0x72FC)
    # +0x36: rts
    emit(0x000B)
    # +0x38: mov.l @r2, r0        ; (delay slot) r0 = bank0_bmp (blank space glyph 0!)
    emit(0x6022)

    # found (idx 29, +0x3A): return bank.bmp + (mid << 5)
    found = len(insns)
    # +0x3A: mov.l @(8, r2), r1   ; r1 = bank.bmp
    emit(0x5122)
    # +0x3C: mov r7, r0           ; r0 = mid
    emit(0x6073)
    # +0x3E: shll2 r0             ; r0 = mid * 4
    emit(0x4008)
    # +0x40: shll2 r0             ; r0 = mid * 16
    emit(0x4008)
    # +0x42: shll r0              ; r0 = mid * 32
    emit(0x4000)
    # +0x44: rts
    emit(0x000B)
    # +0x46: add r1, r0           ; (delay slot) r0 = bank.bmp + mid * 32!
    emit(0x301C)

    # Ensure 4-byte alignment for literal pool
    if (len(insns) * 2) % 4 != 0:
        emit(0x0009)  # nop

    pool_off = len(insns) * 2
    desc_off = pool_off + 4  # right after the 4-byte pointer literal!

    # Patch branches & PC-relative literal load
    def disp8(from_idx, to_idx):
        # target_byte = from_byte + 4 + disp * 2 -> disp = (to_idx - from_idx - 2)
        d = to_idx - from_idx - 2
        assert -128 <= d <= 127, f"disp8 out of range: {d}"
        return d & 0xFF

    def disp12(from_idx, to_idx):
        d = to_idx - from_idx - 2
        assert -2048 <= d <= 2047, f"disp12 out of range: {d}"
        return d & 0xFFF

    # Patch idx 0: mov.l @(pool_off), r2 -> ((0 + 4) & ~3) + disp*4 == pool_off
    disp_pool = (pool_off - 4) // 4
    assert 0 <= disp_pool <= 255
    insns[0] = 0xD200 | disp_pool

    insns[idx_bt_next]  = 0x8900 | disp8(idx_bt_next, next_bank)
    insns[idx_bt_found] = 0x8900 | disp8(idx_bt_found, found)
    insns[idx_bf_left]  = 0x8B00 | disp8(idx_bf_left, go_left)
    insns[idx_bra1]     = 0xA000 | disp12(idx_bra1, bsearch_loop)
    insns[idx_bra2]     = 0xA000 | disp12(idx_bra2, bsearch_loop)
    insns[idx_bf_bank]  = 0x8B00 | disp8(idx_bf_bank, bank_loop)

    out = bytearray()
    for w in insns:
        out.extend(struct.pack(">H", w))

    # Literal pool:
    # +pool_off: uint32 VA of desc[0]
    out.extend(struct.pack(">I", hook_va + desc_off))
    # +desc_off: Bank 1 descriptor (tbl, cnt, bmp), Bank 0 descriptor (tbl, cnt, bmp)
    out.extend(struct.pack(">IIIIII", bank1_tbl, bank1_cnt, bank1_bmp, bank0_tbl, bank0_cnt, bank0_bmp))
    return bytes(out)


class APMainPatcher:
    """Patches AP_MAIN.PRG with dual-bank fonts + SH-2 hook + optional string overflow pool."""

    def __init__(self, orig_prg_bytes: bytes):
        assert len(orig_prg_bytes) == ORIG_PRG_SIZE, f"Unexpected AP_MAIN.PRG size: {len(orig_prg_bytes)}"
        # Verify key original opcodes before patching!
        assert orig_prg_bytes[0x0047E4:0x0047E6] == b"\x2F\xE6", "find_kanji_index prologue mismatch"
        assert orig_prg_bytes[0x004854:0x004856] == b"\xBF\xC6", "bsr find_kanji_index mismatch"
        assert orig_prg_bytes[0x004858:0x00485A] == b"\xD3\x2A", "render_kanji_4bpp bitmap load mismatch"

        self.buf = bytearray(orig_prg_bytes)
        # Pad from 0x0E73CA to 0x0E7400 (VA 0x002EB400)
        pad = (TAIL_START_VA - PRG_BASE) - len(self.buf)
        assert pad >= 0
        self.buf.extend(b"\x00" * pad)
        self.tail_cursor_va = TAIL_START_VA

    def alloc_tail(self, data: bytes, align: int = 4) -> int:
        """Append bytes to Work RAM-L free tail and return its Saturn VA."""
        rem = self.tail_cursor_va % align
        if rem:
            pad = align - rem
            self.buf.extend(b"\x00" * pad)
            self.tail_cursor_va += pad
        va = self.tail_cursor_va
        end_va = va + len(data)
        if end_va > TAIL_LIMIT_VA:
            raise MemoryError(
                f"Work RAM-L tail overflow! Needed 0x{end_va:08X} > limit 0x{TAIL_LIMIT_VA:08X} "
                f"(exceeded by {end_va - TAIL_LIMIT_VA} bytes)"
            )
        self.buf.extend(data)
        self.tail_cursor_va = end_va
        return va

    def write_at_va(self, va: int, data: bytes):
        off = va - PRG_BASE
        assert 0 <= off and off + len(data) <= len(self.buf), f"VA 0x{va:08X} out of bounds"
        self.buf[off : off + len(data)] = data

    def install_fonts(self, bank0_entries, bank1_entries):
        """
        Install Bank 0 (None = keep original 2,172 JP glyphs untouched) and Bank 1
        into AP_MAIN.PRG, plus the SH-2 dual-bank lookup hook.
        Each entry list is sorted [(uint16_code, bytes_32), ...].
        """
        # 1. Bank 0 in reclaimed 0x0026C970..0x0027E9E8
        if bank0_entries is None:
            b0_tbl_va = BANK0_TBL_VA
            b0_cnt = 2172
            b0_bmp_va = BANK0_BMP_VA
        else:
            b0_cnt = len(bank0_entries)
            assert 1 <= b0_cnt <= BANK0_MAX_GLYPHS, f"Bank 0 count {b0_cnt} > {BANK0_MAX_GLYPHS}"
            tbl_bytes = bytearray()
            bmp_bytes = bytearray()
            for code, bmp in bank0_entries:
                assert len(bmp) == 32
                tbl_bytes.extend(struct.pack(">H", code))
                bmp_bytes.extend(bmp)
            # Align bitmap table to 4 bytes right after code table inside reclaimed region
            if len(tbl_bytes) % 4 != 0:
                tbl_bytes.extend(b"\x00\x00")
            total_b0 = len(tbl_bytes) + len(bmp_bytes)
            assert BANK0_TBL_VA + total_b0 <= BANK0_END_VA, "Bank 0 overflow!"
            b0_tbl_va = BANK0_TBL_VA
            b0_bmp_va = BANK0_TBL_VA + len(tbl_bytes)
            # Zero-clear reclaimed region first, then write Bank 0
            self.write_at_va(BANK0_TBL_VA, b"\x00" * (BANK0_END_VA - BANK0_TBL_VA))
            self.write_at_va(b0_tbl_va, bytes(tbl_bytes))
            self.write_at_va(b0_bmp_va, bytes(bmp_bytes))

        # 2. Reserve hook slot at start of tail (will be patched once Bank 1 VAs are known)
        dummy_hook = assemble_dual_bank_hook(self.tail_cursor_va, 0, 0, 0, 0, 0, 0)
        hook_va = self.alloc_tail(b"\x00" * len(dummy_hook), align=4)

        # 3. Bank 1 in Work RAM-L tail
        if bank1_entries:
            b1_cnt = len(bank1_entries)
            tbl1 = bytearray()
            bmp1 = bytearray()
            for code, bmp in bank1_entries:
                assert len(bmp) == 32
                tbl1.extend(struct.pack(">H", code))
                bmp1.extend(bmp)
            b1_tbl_va = self.alloc_tail(bytes(tbl1), align=4)
            b1_bmp_va = self.alloc_tail(bytes(bmp1), align=4)
        else:
            b1_tbl_va = 0
            b1_cnt = 0
            b1_bmp_va = 0

        # 4. Assemble and write the real hook at hook_va
        real_hook = assemble_dual_bank_hook(
            hook_va, b1_tbl_va, b1_cnt, b1_bmp_va, b0_tbl_va, b0_cnt, b0_bmp_va
        )
        assert len(real_hook) == len(dummy_hook)
        self.write_at_va(hook_va, real_hook)

        # 5. Patch trampoline at find_kanji_index (VA 0x002087E4):
        #      0x002087E4: D001  mov.l @(0x002087EC), r0
        #      0x002087E6: 402B  jmp @r0
        #      0x002087E8: 644D  extu.w r4, r4
        #      0x002087EA: 0009  nop
        #      0x002087EC: .long hook_va
        trampoline = struct.pack(">HHHHI", 0xD001, 0x402B, 0x644D, 0x0009, hook_va)
        self.write_at_va(0x002087E4, trampoline)

        # 6. Patch render_kanji_4bpp @ VA 0x00208858..0x00208865:
        #      0x00208858: 6403  mov r0, r4    ; r4 = 32-bit glyph ptr returned by hook
        #      0x0020885A: E500  mov #0, r5    ; preserve r5 = 0
        #      0x0020885C..0x00208864: 5x nop
        patch_call = struct.pack(">7H", 0x6403, 0xE500, 0x0009, 0x0009, 0x0009, 0x0009, 0x0009)
        self.write_at_va(0x00208858, patch_call)

        return {
            "hook_va": hex(hook_va),
            "bank0": {"tbl": hex(b0_tbl_va), "cnt": b0_cnt, "bmp": hex(b0_bmp_va)},
            "bank1": {"tbl": hex(b1_tbl_va), "cnt": b1_cnt, "bmp": hex(b1_bmp_va)},
            "tail_used_bytes": self.tail_cursor_va - TAIL_START_VA,
            "tail_free_bytes": TAIL_LIMIT_VA - self.tail_cursor_va,
        }

    def install_op08_margin_hook(self) -> dict:
        """
        Shift text cursor X by +1 tile (+8 px: x=16 -> x=24, L_pad 1px -> 9px) ONLY for
        portrait-less big narration boxes (Op 0x08 style[0] h=128 & style[1] h=112, i.e. box_h > 96).
        Paired with 17 full-width chars/line (24 + 17*16 - 2 = 294 px inside [15..304]),
        this yields symmetric 9 px left / 10 px right padding while leaving portrait dialogues
        (style[3]/[4]) and 3-line town/camp boxes (style[2], IP.E2, h=80) 100% untouched.

        Hooks VA 0x0021B520..0x0021B53B (28 bytes, zero external branch targets) inside
        draw_text_window (0x0021B34A); uses only scratch r1, r2, r3 and returns to 0x0021B53C.
        """
        hook_code = struct.pack(
            ">22HI",
            0x51F1,  # +0x00: mov.l @(4, r15), r1    ; has_portrait
            0x2118,  # +0x02: tst r1, r1
            0x8905,  # +0x04: bt +0x12 (no_portrait)
            0x51F6,  # +0x06: mov.l @(24, r15), r1   ; portrait_side
            0x2118,  # +0x08: tst r1, r1
            0x8D08,  # +0x0A: bt/s +0x1E (done)
            0xE201,  # +0x0C: mov #1, r2             ; portrait on right -> +1 tile
            0xA006,  # +0x0E: bra +0x1E (done)
            0xE207,  # +0x10: mov #7, r2             ; portrait on left -> +7 tiles
            # no_portrait (+0x12):
            0x51F2,  # +0x12: mov.l @(8, r15), r1    ; box_h (80 / 112 / 128)
            0xE260,  # +0x14: mov #96, r2            ; threshold between 80 and 112
            0x3127,  # +0x16: cmp/gt r2, r1          ; T = (box_h > 96)
            0x8D01,  # +0x18: bt/s +0x1E (done)
            0xE202,  # +0x1A: mov #2, r2             ; big Op 0x08 box -> +2 tiles (+8px)
            0xE201,  # +0x1C: mov #1, r2             ; small box (h <= 96) -> +1 tile
            # done (+0x1E):
            0x53F5,  # +0x1E: mov.l @(20, r15), r3   ; box_x >> 3
            0x323C,  # +0x20: add r3, r2             ; tile_x
            0x2F22,  # +0x22: mov.l r2, @r15         ; store tile_x
            0xD301,  # +0x24: mov.l @(+0x2C), r3     ; return VA 0x0021B53C
            0x432B,  # +0x26: jmp @r3
            0x0009,  # +0x28: nop
            0x0009,  # +0x2A: nop
            0x0021B53C,  # +0x2C: .long 0x0021B53C
        )
        hook_va = self.alloc_tail(hook_code, align=4)
        # Verify original bytes at 0x0021B520 before patching
        orig_head = self.buf[0x0021B520 - PRG_BASE : 0x0021B526 - PRG_BASE]
        assert orig_head == bytes.fromhex("51F121188906"), f"Unexpected bytes at 0x0021B520: {orig_head.hex()}"
        trampoline = struct.pack(">HHHHI8H", 0xD301, 0x432B, 0x0009, 0x0009, hook_va, *([0x0009] * 8))
        assert len(trampoline) == 28
        self.write_at_va(0x0021B520, trampoline)
        return {"op08_margin_hook_va": hex(hook_va)}

    def get_bytes(self) -> bytes:
        return bytes(self.buf)

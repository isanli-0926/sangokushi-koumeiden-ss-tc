#!/usr/bin/env python3
"""
Step 2 Module 5 (`fangshifu_drop`, bit 4 = 0x10):
Adds the previously unobtainable legendary robe `#90 方士服` (DEF +20, with
Code 11 divine protection passive when `legendary_passives` is active) into a
100% route-independent Northern Expedition battle chest:
  - `SNR/SNR3D.E2` blk 2 (三章二幕 街亭撤退戰, mandatory on BOTH Historical & IF routes),
    chest #6 @ file offset 0x8FAD: originally `1B A1 14` (`#161 回復肉`).

Dynamic New Game Switch Support:
  - Replaces `0xA1` at `SNR3D.E2[0x8FAE]` with marker item ID `0xF9 (249)`.
  - Hooks script opcode `0x1B` (`0x0020B95C`, give item with popup):
    when the script reads item ID `249`:
      * if `(*(uint8*)MOD_FLAGS_VA & 0x10) != 0` -> resolves to `#90 (0x5A) 方士服`
      * otherwise                               -> resolves to `#161 (0xA1) 回復肉`
  - Both the in-game popup ("獲得了方士服！" vs "獲得了回復肉！") AND the item
    added to the warehouse automatically follow the per-save New Game toggle!
"""

import struct
from typing import Any, Dict

from mods.sh2_asm import (
    GAMESTATE_VA,
    MOD_BIT_FANGSHIFU,
    MOD_FLAGS_VA,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
)

MARKER_ITEM_ID   = 249   # 0xF9 (unused dummy slot, never appears in vanilla scripts)
FANGSHIFU_ID     = 90    # 0x5A (#90 方士服)
ORIG_CHEST_ITEM  = 161   # 0xA1 (#161 回復肉)
CHEST_FILE       = "SNR/SNR3D.E2"
CHEST_OP_OFFSET  = 0x8FAD  # `1B A1 14` -> `1B F9 14`

FN_SCRIPT_READ_U8 = 0x0020CC04
FN_GIVE_ITEM_POP  = 0x00207738
OP1B_HOOK_VA      = 0x0020B95C
SCRIPT_LOOP_NEXT  = 0x0020C486


def apply_fangshifu_drop(ctx) -> Dict[str, Any]:
    patcher = ctx.patcher
    assert CHEST_FILE in ctx.overrides, f"Missing {CHEST_FILE} in overrides!"

    # 1. Patch SNR/SNR3D.E2 chest #6 (`1B A1 14` -> `1B F9 14`)
    snr3d = bytearray(ctx.overrides[CHEST_FILE])
    orig_seq = bytes(snr3d[CHEST_OP_OFFSET : CHEST_OP_OFFSET + 3])
    expected_seq = bytes([0x1B, ORIG_CHEST_ITEM, 0x14])
    if orig_seq != expected_seq:
        raise AssertionError(
            f"[fangshifu_drop] Unexpected bytes at {CHEST_FILE}+0x{CHEST_OP_OFFSET:X}: "
            f"expected {expected_seq.hex()}, got {orig_seq.hex()}"
        )
    snr3d[CHEST_OP_OFFSET + 1] = MARKER_ITEM_ID
    ctx.overrides[CHEST_FILE] = bytes(snr3d)

    # 2. Hook script opcode 0x1B @ 0x0020B95C..0x0020B96F (20B, mod4==0 -> 12B + 4 nops):
    #   0020B95C: D306  mov.l @(0x0020B978), r3  ; =0x0020CC04
    #   0020B95E: 430B  jsr @r3
    #   0020B960: 64E3  mov r14, r4
    #   0020B962: 2F02  mov.l r0, @r15
    #   0020B964: D409  mov.l @(0x0020B98C), r4  ; =0x0028D1F0
    #   0020B966: D30A  mov.l @(0x0020B990), r3  ; =0x00207738
    #   0020B968: 430B  jsr @r3
    #   0020B96A: 6503  mov r0, r5
    #   0020B96C: A58B  bra 0x0020C486
    #   0020B96E: 0009  nop
    orig_op1b = struct.pack(
        ">10H",
        0xD306, 0x430B, 0x64E3, 0x2F02, 0xD409,
        0xD30A, 0x430B, 0x6503, 0xA58B, 0x0009,
    )

    def build_op1b(a: SH2Asm):
        a.mov_l_pc(FN_SCRIPT_READ_U8, 3)
        a.jsr(3)
        a.mov(14, 4)                # r0 = item_id byte from script
        a.extu_b(0, 0)
        a.mov_w_pc(MARKER_ITEM_ID, 1)
        a.cmp_eq(1, 0)
        a.bf("give_item")
        # Resolve marker 249 based on MOD_FLAGS_VA & 0x10!
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_FANGSHIFU)
        a.bt("fallback_orig")
        a.bra("give_item")
        a.mov_imm(FANGSHIFU_ID, 0)  # delay slot: r0 = 90 (方士服)
        a.label("fallback_orig")
        a.mov_w_pc(ORIG_CHEST_ITEM, 0)  # r0 = 161 (回復肉)
        a.label("give_item")
        a.mov_l_st(0, 15)           # @r15 = item_id (matches original)
        a.mov_l_pc(GAMESTATE_VA, 4)
        a.mov_l_pc(FN_GIVE_ITEM_POP, 3)
        a.jsr(3)
        a.mov(0, 5)                 # delay slot: r5 = item_id
        a.mov_l_pc(SCRIPT_LOOP_NEXT, 3)
        a.jmp(3)
        a.nop()

    hk_va = emit_tail_code(patcher, build_op1b)
    expect_and_write(
        patcher, OP1B_HOOK_VA, orig_op1b,
        make_jump_trampoline(OP1B_HOOK_VA, hk_va, reg=0) + struct.pack(">4H", 0x0009, 0x0009, 0x0009, 0x0009),
        "fangshifu_drop hook_op1b",
    )

    info = {
        "file": CHEST_FILE,
        "chest_offset": hex(CHEST_OP_OFFSET),
        "marker_id": MARKER_ITEM_ID,
        "enabled_item": FANGSHIFU_ID,
        "disabled_item": ORIG_CHEST_ITEM,
        "hook_va": hex(hk_va),
    }
    print(f"  [fangshifu_drop] PASS {CHEST_FILE}+0x{CHEST_OP_OFFSET:X} -> #90 方士服 (gated @ {hex(hk_va)})")
    return info

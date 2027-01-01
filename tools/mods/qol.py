#!/usr/bin/env python3
"""
Step 2 Module 6 (`qol`, bit 5 = 0x20):
4 lightweight quality-of-life enhancements, all strictly gated at runtime by
`(*(uint8*)MOD_FLAGS_VA & 0x20) != 0`:

  1. Story Departure Auto-Unequip (`0x00208578`):
     When an officer leaves the player's active army (`old_faction in (0, 6)` ->
     `new_faction not in (0, 6)`), automatically returns all equipped items and
     personal bag slots `0..12` (bytes +41..+53) to the warehouse (`0x002077C2`)
     and clears the slots to `0xFF`. Preserves the classic double 青龍偃月刀 exploit!
  2. Gold Cap `50,000 -> 99,999` (`0x002085BC`, `0x002083BC`, `0x0023C414`):
     Raises all 3 gold/funds caps to `0x0001869F` (99,999), paired with lossless
     17-bit Save/Load persistence in `newgame_menu.py`.
  3. Kongming Lifespan `1.5x` (`0x0020F18A` & `0x0020839C`):
     Scales New Game starting lifespan (`180->270`, `100->150`, `80->120`) and
     raises the lifespan-add cap from `200` to `300`.
  4. Real-Time Kongming Lifespan HUD (`0x002137B0`, `0x002397DE`, `0x00239D04`):
     Displays `孔明壽命%3d` at top-right `(x=27, y=16)` of the Camp menu and
     `壽命%3d` centered `(x=18, y=208)` on the Item/Strategy confirmation bottom bar.
"""

import struct
from typing import Any, Dict, List

from mods.sh2_asm import (
    GAMESTATE_VA,
    MOD_BIT_QOL,
    MOD_FLAGS_VA,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
    read_at_va,
)

GOLD_CAP_VANILLA = 50000
GOLD_CAP_QOL     = 99999
LIFE_CAP_VANILLA = 200
LIFE_CAP_QOL     = 300

TEXT_LAYER_VA    = 0x0028EA08
FN_ADD_WAREHOUSE = 0x002077C2
FN_SET_COLOR     = 0x002090CE
FN_SET_BG        = 0x002090D8
FN_SET_CURSOR    = 0x00209020
FN_PRINT_FMT     = 0x002095BE

CAMP_LIFE_FMT_TC = "孔明壽命%3d"
BAR_LIFE_FMT_TC  = "壽命%3d"


def get_required_strings() -> List[str]:
    return [CAMP_LIFE_FMT_TC, BAR_LIFE_FMT_TC]


def _read_u32_va(patcher, va: int) -> int:
    return struct.unpack(">I", read_at_va(patcher, va, 4))[0]


def apply_qol(ctx) -> Dict[str, Any]:
    patcher = ctx.patcher
    fc = ctx.font_compiler
    assert fc is not None, "qol requires font_compiler"

    camp_fmt_va = patcher.alloc_tail(fc.encode_prg_str(CAMP_LIFE_FMT_TC) + b"\x00", align=4)
    bar_fmt_va  = patcher.alloc_tail(fc.encode_prg_str(BAR_LIFE_FMT_TC) + b"\x00", align=4)

    # ------------------------------------------------------------------
    # 1. Departure Auto-Unequip @ 0x00208578..0x00208583 (12B, mod4==0)
    # ------------------------------------------------------------------
    orig_fac = struct.pack(">6H", 0x6403, 0xE01C, 0x024C, 0x7108, 0x2239, 0x0424)

    def build_auto_unequip(a: SH2Asm):
        # At entry: r0 = officer_ptr (from 0x002084BE), r1 = r15, r3 = 0x00E0, @(8, r15) = new_fac
        a.mov(0, 4)                 # r4 = officer_ptr
        a.tst(4, 4)
        a.bt("do_orig")
        # Gate on MOD_FLAGS_VA & 0x20
        a.mov_l_pc(MOD_FLAGS_VA, 2)
        a.mov_b_ld(2, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("do_orig")
        # Check old_faction = *(officer_ptr + 28) & 0x1F in (0, 6)
        a.mov_imm(28, 0)
        a.mov_b_ld_r0(4, 0)
        a.and_imm(0x1F)
        a.cmp_eq_imm(0)
        a.bt("old_is_ally")
        a.cmp_eq_imm(6)
        a.bf("do_orig")
        a.label("old_is_ally")
        # Check new_faction = @(8, r15) & 0x1F NOT in (0, 6)
        a.mov_b_ld_disp_r0(8, 15)
        a.and_imm(0x1F)
        a.cmp_eq_imm(0)
        a.bt("do_orig")
        a.cmp_eq_imm(6)
        a.bt("do_orig")

        # Officer is leaving player's active army! Return slots 0..12 (+41..+53) to warehouse!
        a.push(8); a.push(9); a.push(10); a.push(11)
        a.mov(4, 8)                 # r8 = officer_ptr
        a.mov(4, 9)
        a.add_imm(41, 9)            # r9 = &officer.slots[0]
        a.mov_imm(13, 10)           # r10 = 13 slots (0..2 equip + 3..12 bag)
        a.mov_l_pc(FN_ADD_WAREHOUSE, 11)
        a.label("slot_loop")
        a.mov_b_ld(9, 5)
        a.extu_b(5, 5)              # r5 = item_id
        a.mov_w_pc(250, 2)          # ignore empty (0xFF) & dummy slots >= 250
        a.cmp_hs(2, 5)
        a.bt("next_slot")
        a.mov_l_pc(GAMESTATE_VA, 4)
        a.jsr(11)                   # 0x002077C2(GameState, item_id)
        a.nop()
        a.mov_imm(-1, 2)            # 0xFF = empty slot
        a.mov_b_st(2, 9)
        a.label("next_slot")
        a.add_imm(1, 9)
        a.dt(10)
        a.bf("slot_loop")
        a.mov(8, 4)                 # restore r4 = officer_ptr
        a.pop(11); a.pop(10); a.pop(9); a.pop(8)

        # Replay exact 0x00208578..0x00208582 (guaranteeing r0=28, r1=r15+8, r4=officer_ptr!)
        a.label("do_orig")
        a.mov(15, 1)
        a.add_imm(8, 1)             # r1 = r15 + 8 (&new_faction)
        a.mov_w_pc(0x00E0, 3)
        a.mov_imm(28, 0)
        a.mov_b_ld_r0(4, 2)
        a.and_(3, 2)
        a.mov_b_st_r0(2, 4)
        a.mov_l_pc(0x00208584, 3)
        a.jmp(3)
        a.nop()

    hk_unequip_va = emit_tail_code(patcher, build_auto_unequip)
    expect_and_write(
        patcher, 0x00208578, orig_fac,
        make_jump_trampoline(0x00208578, hk_unequip_va, reg=2),
        "qol hook_auto_unequip",
    )

    # ------------------------------------------------------------------
    # 2. Gold Cap 50,000 -> 99,999 (all 3 cap sites!)
    # ------------------------------------------------------------------
    # 2a. add_gold (GameState+0) @ 0x002085BC..0x002085C7 (12B, mod4==0)
    orig_g0 = struct.pack(">6H", 0x4F22, 0x7FFC, 0xD62E, 0x2F42, 0xD42C, 0x65F2)

    def build_gold0(a: SH2Asm):
        a.stsl_pr()
        a.add_imm(-4, 15)
        a.mov_l_st(4, 15)
        a.mov(4, 5)
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("van_g0")
        a.mov_l_pc(GOLD_CAP_QOL, 6)
        a.bra("go_g0")
        a.nop()
        a.label("van_g0")
        a.mov_l_pc(GOLD_CAP_VANILLA, 6)
        a.label("go_g0")
        a.mov_l_pc(GAMESTATE_VA, 4)
        a.mov_l_pc(0x002085C8, 3)
        a.jmp(3)
        a.nop()

    hk_g0_va = emit_tail_code(patcher, build_gold0)
    expect_and_write(
        patcher, 0x002085BC, orig_g0,
        make_jump_trampoline(0x002085BC, hk_g0_va, reg=0),
        "qol hook_gold_cap_0",
    )

    # 2b. add_gs16 (GameState+16) @ 0x002083BC..0x002083C7 (12B, mod4==0)
    orig_g16 = struct.pack(">6H", 0x4F22, 0x7FFC, 0xD632, 0x2F42, 0xD42E, 0x65F2)

    def build_gold16(a: SH2Asm):
        a.stsl_pr()
        a.add_imm(-4, 15)
        a.mov_l_st(4, 15)
        a.mov(4, 5)
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("van_g16")
        a.mov_l_pc(GOLD_CAP_QOL, 6)
        a.bra("go_g16")
        a.nop()
        a.label("van_g16")
        a.mov_l_pc(GOLD_CAP_VANILLA, 6)
        a.label("go_g16")
        a.mov_l_pc(GAMESTATE_VA, 4)
        a.mov_l_pc(0x002083C8, 3)
        a.jmp(3)
        a.nop()

    hk_g16_va = emit_tail_code(patcher, build_gold16)
    expect_and_write(
        patcher, 0x002083BC, orig_g16,
        make_jump_trampoline(0x002083BC, hk_g16_va, reg=0),
        "qol hook_gold_cap_16",
    )

    # 2c. Debug/Max Gold @ 0x0023C414..0x0023C425 (18B, mod4==0 -> 12B + 3 nops)
    str_23c444_va = _read_u32_va(patcher, 0x0023C444)
    orig_g3 = struct.pack(">9H", 0xD10B, 0x2F16, 0x490B, 0xE400, 0xD30A, 0x7F04, 0xD20A, 0xA13F, 0x2322)

    def build_gold3(a: SH2Asm):
        a.mov_l_pc(str_23c444_va, 1)
        a.push(1)
        a.jsr(9)
        a.mov_imm(0, 4)
        a.add_imm(4, 15)
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("van_g3")
        a.mov_l_pc(GOLD_CAP_QOL, 2)
        a.bra("go_g3")
        a.nop()
        a.label("van_g3")
        a.mov_l_pc(GOLD_CAP_VANILLA, 2)
        a.label("go_g3")
        a.mov_l_pc(GAMESTATE_VA, 3)
        a.mov_l_pc(0x0023C6A4, 1)
        a.jmp(1)
        a.mov_l_st(2, 3)            # delay slot: GameState->gold = r2

    hk_g3_va = emit_tail_code(patcher, build_gold3)
    expect_and_write(
        patcher, 0x0023C414, orig_g3,
        make_jump_trampoline(0x0023C414, hk_g3_va, reg=0) + struct.pack(">3H", 0x0009, 0x0009, 0x0009),
        "qol hook_gold_cap_3",
    )

    # ------------------------------------------------------------------
    # 3. Kongming Lifespan 1.5x (Init @ 0x0020F18A & Add Cap @ 0x0020839C)
    # ------------------------------------------------------------------
    # 3a. Init @ 0x0020F18A..0x0020F193 (10B, mod4==2) — right after 0x0020F188 stores 180/100/80!
    orig_li = struct.pack(">5H", 0xE221, 0x957E, 0x64D3, 0xD141, 0x84F8)

    def build_life_init(a: SH2Asm):
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("skip_scale")
        a.mov_l_pc(GAMESTATE_VA, 1)
        a.mov_l_ld_disp(4, 1, 2)    # r2 = vanilla lifespan (180/100/80)
        a.mov(2, 3)
        a.shlr(3)                   # r3 = r2 >> 1
        a.add(3, 2)                 # r2 = r2 * 1.5 (270/150/120)
        a.mov_l_st_disp(2, 4, 1)
        a.label("skip_scale")
        # Replay exact 0x0020F18A..0x0020F192
        a.mov_imm(33, 2)
        a.mov_w_pc(255, 5)
        a.mov(13, 4)
        a.mov_l_pc(GAMESTATE_VA, 1)
        a.mov_l_pc(0x0020F194, 3)
        a.jmp(3)
        a.mov_b_ld_disp_r0(8, 15)   # delay slot: r0 = @(8, r15)

    hk_li_va = emit_tail_code(patcher, build_life_init)
    expect_and_write(
        patcher, 0x0020F18A, orig_li,
        make_jump_trampoline(0x0020F18A, hk_li_va, reg=0),
        "qol hook_lifespan_init",
    )

    # 3b. Lifespan Add Cap (200 -> 300) @ 0x0020839C..0x002083A7 (12B, mod4==0)
    orig_la = struct.pack(">6H", 0x4F22, 0x7FFC, 0x966D, 0x2F42, 0xD436, 0x65F2)

    def build_life_add(a: SH2Asm):
        a.stsl_pr()
        a.add_imm(-4, 15)
        a.mov_l_st(4, 15)
        a.mov(4, 5)
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("van_la")
        a.mov_w_pc(LIFE_CAP_QOL, 6)
        a.bra("go_la")
        a.nop()
        a.label("van_la")
        a.mov_w_pc(LIFE_CAP_VANILLA, 6)
        a.label("go_la")
        a.mov_l_pc(GAMESTATE_VA, 4)
        a.mov_l_pc(0x002083A8, 3)
        a.jmp(3)
        a.nop()

    hk_la_va = emit_tail_code(patcher, build_life_add)
    expect_and_write(
        patcher, 0x0020839C, orig_la,
        make_jump_trampoline(0x0020839C, hk_la_va, reg=0),
        "qol hook_lifespan_cap",
    )

    # ------------------------------------------------------------------
    # 4. Real-Time Kongming Lifespan HUD (Camp + Item/Strategy Bottom Bars)
    # ------------------------------------------------------------------
    # 4a. Camp Menu Redraw @ 0x002137B0..0x002137BF (16B, mod4==0 -> 12B + 2 nops)
    orig_camp = struct.pack(">8H", 0xD447, 0xD348, 0x430B, 0xE503, 0xD445, 0xD247, 0x420B, 0xE500)

    def build_camp_hud(a: SH2Asm):
        # Replay set_color(3) & set_bg(0)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_SET_COLOR, 3)
        a.jsr(3)
        a.mov_imm(3, 5)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_SET_BG, 2)
        a.jsr(2)
        a.mov_imm(0, 5)
        # Gate on MOD_FLAGS_VA & 0x20
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("camp_done")
        # Print "孔明壽命%3d" at top-right (x_col=27, y_px=16)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_imm(27, 5)
        a.mov_l_pc(FN_SET_CURSOR, 3)
        a.jsr(3)
        a.mov_imm(16, 6)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld_disp(4, 2, 3)    # r3 = Kongming lifespan
        a.push(3)
        a.mov_l_pc(camp_fmt_va, 1)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        a.add_imm(8, 15)
        a.label("camp_done")
        a.mov_l_pc(0x002137C0, 3)
        a.jmp(3)
        a.nop()

    hk_camp_va = emit_tail_code(patcher, build_camp_hud)
    expect_and_write(
        patcher, 0x002137B0, orig_camp,
        make_jump_trampoline(0x002137B0, hk_camp_va, reg=0) + struct.pack(">HH", 0x0009, 0x0009),
        "qol hook_camp_hud",
    )

    # 4b. Status/Item Bottom Bar 1 @ 0x002397DE..0x002397ED (16B, mod4==2 -> 10B + 3 nops)
    gold_fmt_1_va = _read_u32_va(patcher, 0x00239860)
    orig_bar1 = struct.pack(">8H", 0xD21F, 0xD11F, 0x6322, 0xD416, 0x2F36, 0xD317, 0x430B, 0x2F16)

    def build_bar1(a: SH2Asm):
        # Replay original Gold print (leaving its 2 pushed longs for 0x002397F2 `add #12, r15`!)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_pc(gold_fmt_1_va, 1)
        a.mov_l_ld(2, 3)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.push(3)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        # Gate on MOD_FLAGS_VA & 0x20
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("bar1_done")
        # Print "壽命%3d" at (x_col=18, y_px=r10=208)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_imm(18, 5)
        a.mov_l_pc(FN_SET_CURSOR, 3)
        a.jsr(3)
        a.mov(10, 6)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld_disp(4, 2, 3)
        a.push(3)
        a.mov_l_pc(bar_fmt_va, 1)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        a.add_imm(8, 15)            # clean ONLY our own 8 bytes!
        a.label("bar1_done")
        a.mov_l_pc(0x002397EE, 3)
        a.jmp(3)
        a.nop()

    hk_bar1_va = emit_tail_code(patcher, build_bar1)
    expect_and_write(
        patcher, 0x002397DE, orig_bar1,
        make_jump_trampoline(0x002397DE, hk_bar1_va, reg=0) + struct.pack(">3H", 0x0009, 0x0009, 0x0009),
        "qol hook_status_bar_1",
    )

    # 4c. Status/Strategy Bottom Bar 2 @ 0x00239D04..0x00239D13 (16B, mod4==0 -> 12B + 2 nops)
    gold_fmt_2_va = _read_u32_va(patcher, 0x00239D58)
    orig_bar2 = struct.pack(">8H", 0xD213, 0x6322, 0xD113, 0x2F36, 0xD40C, 0xD310, 0x430B, 0x2F16)

    def build_bar2(a: SH2Asm):
        # Replay original Gold print (leaving its 2 pushed longs for 0x00239D16 `add #12, r15`!)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld(2, 3)
        a.mov_l_pc(gold_fmt_2_va, 1)
        a.push(3)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        # Gate on MOD_FLAGS_VA & 0x20
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("bar2_done")
        # Print "壽命%3d" at (x_col=18, y_px=r11=208)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_imm(18, 5)
        a.mov_l_pc(FN_SET_CURSOR, 3)
        a.jsr(3)
        a.mov(11, 6)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld_disp(4, 2, 3)
        a.push(3)
        a.mov_l_pc(bar_fmt_va, 1)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        a.add_imm(8, 15)
        a.label("bar2_done")
        a.mov_l_pc(0x00239D14, 3)
        a.jmp(3)
        a.nop()

    hk_bar2_va = emit_tail_code(patcher, build_bar2)
    expect_and_write(
        patcher, 0x00239D04, orig_bar2,
        make_jump_trampoline(0x00239D04, hk_bar2_va, reg=0) + struct.pack(">HH", 0x0009, 0x0009),
        "qol hook_status_bar_2",
    )

    # 4d. Town / Camp Overworld Screen @ 0x00204718..0x00204725 (14B, mod4==0 -> 12B + 1 nop)
    #     Runs right BEFORE 0x00256894 flushes the text plane to VDP2 on every Town/Map draw!
    orig_town = struct.pack(">7H", 0xD110, 0x410B, 0x0009, 0xD40B, 0xD30F, 0x430B, 0xE500)

    def build_town_hud(a: SH2Asm):
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("town_flush")
        # Draw "孔明壽命%3d" at top-right (x_col=26, y_px=28), level with the top-left town badge!
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_SET_COLOR, 3)
        a.jsr(3)
        a.mov_imm(3, 5)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_imm(26, 5)
        a.mov_l_pc(FN_SET_CURSOR, 3)
        a.jsr(3)
        a.mov_imm(28, 6)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld_disp(4, 2, 3)
        a.push(3)
        a.mov_l_pc(camp_fmt_va, 1)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(FN_PRINT_FMT, 3)
        a.jsr(3)
        a.push(1)
        a.add_imm(8, 15)
        a.label("town_flush")
        # Replay 0x00204718..0x00204724 (VDP2 flush + 0x002090FC(layer, 0))
        a.mov_l_pc(0x00256894, 1)
        a.jsr(1)
        a.nop()
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_l_pc(0x002090FC, 3)
        a.jsr(3)
        a.mov_imm(0, 5)
        a.mov_l_pc(0x00204726, 3)
        a.jmp(3)
        a.nop()

    hk_town_va = emit_tail_code(patcher, build_town_hud)
    expect_and_write(
        patcher, 0x00204718, orig_town,
        make_jump_trampoline(0x00204718, hk_town_va, reg=0) + struct.pack(">H", 0x0009),
        "qol hook_town_hud",
    )

    # 4e. Officer Roster Bottom Bar @ 0x002485F2..0x002485FB (10B, mod4==2)
    #     Prints "孔明壽命%3d" centered (x_col=15, y_px=r13) between "排序" and "◀ 1/2 ▶"!
    sort_str_va = _read_u32_va(patcher, 0x00248650)
    orig_roster = struct.pack(">5H", 0xD317, 0xD40E, 0x480B, 0x2F36, 0x7F10)

    def build_roster_hud(a: SH2Asm):
        # Replay original "排序" print & pop 16B stack frame
        a.mov_l_pc(sort_str_va, 3)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.jsr(8)
        a.push(3)
        a.add_imm(16, 15)
        # Gate on MOD_FLAGS_VA & 0x20
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_QOL)
        a.bt("roster_done")
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.mov_imm(15, 5)
        a.mov_l_pc(FN_SET_CURSOR, 3)
        a.jsr(3)
        a.mov(13, 6)                # y_px = r13 (exact bottom bar y!)
        a.mov_l_pc(GAMESTATE_VA, 2)
        a.mov_l_ld_disp(4, 2, 3)
        a.push(3)
        a.mov_l_pc(camp_fmt_va, 1)
        a.mov_l_pc(TEXT_LAYER_VA, 4)
        a.jsr(8)                    # r8 == 0x002095BE
        a.push(1)
        a.add_imm(8, 15)
        a.label("roster_done")
        a.mov_l_pc(0x002485FC, 3)
        a.jmp(3)
        a.nop()

    hk_roster_va = emit_tail_code(patcher, build_roster_hud)
    expect_and_write(
        patcher, 0x002485F2, orig_roster,
        make_jump_trampoline(0x002485F2, hk_roster_va, reg=0),
        "qol hook_roster_hud",
    )

    info = {
        "hooks": {
            "auto_unequip": hex(hk_unequip_va),
            "gold_cap_0": hex(hk_g0_va),
            "gold_cap_16": hex(hk_g16_va),
            "gold_cap_3": hex(hk_g3_va),
            "lifespan_init": hex(hk_li_va),
            "lifespan_cap": hex(hk_la_va),
            "camp_hud": hex(hk_camp_va),
            "town_hud": hex(hk_town_va),
            "roster_hud": hex(hk_roster_va),
            "status_bar_1": hex(hk_bar1_va),
            "status_bar_2": hex(hk_bar2_va),
        },
        "strings": {"camp_fmt": hex(camp_fmt_va), "bar_fmt": hex(bar_fmt_va)},
    }
    print(f"  [qol] PASS 11 SH-2 hooks (auto-unequip, 99,999 gold, 1.5x lifespan, Town+Roster+Camp+Status HUD)")
    return info

#!/usr/bin/env python3
"""
Step 2 Module 1 (`legendary_passives`, bit 0 = 0x01):
Implements all 4 unimplemented Koei legendary item passive groups (11 items) +
Red Hare forest/mountain terrain mastery + updated in-game TC item descriptions.

All runtime effects are strictly gated by `*(uint8*)MOD_FLAGS_VA & 0x01` and
scan ONLY equipped slots 0..2 (matching BUG-04), applying symmetrically to both
player and enemy units:
  - Code 7  (#28 雙飛爪, #52 養由基之弓, #57 楚琴弩, #120 赤兔馬):
      Physical attacks always hit (hit_rate = 100);
      #120 赤兔馬 additionally sets passable terrain movement cost (2..254) to 1.
  - Code 9  (#31 鋸齒刀):
      Physical attacks ignore 25% of defender effective DEF (def = def * 3 / 4).
  - Code 10 (#0 倚天之劍, #65 元戎弩):
      Physical crit chance +15% (cap raised 15% -> 30%),
      crit damage multiplier raised 1.2x -> 1.35x (atk * 27 / 20).
  - Code 11 (#6 雌雄雙劍, #90 方士服, #109 伏羲之盾, #119 的盧):
      Immune to enemy physical crits,
      immune to confusion (0x10) and poison (0x20),
      takes -25% damage from offensive strategies (dmg = max(1, dmg * 3 / 4)).
"""

import struct
from typing import Any, Dict, List

from mods.sh2_asm import (
    ITEM_RAM,
    MOD_BIT_LEGENDARY,
    MOD_FLAGS_VA,
    OFFICER_RAM,
    PRG_BASE,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
)

ITEM_DESC_PTR_TBL_VA = 0x0027F068
FN_RAND              = 0x00243264
FN_UDIVSI3           = 0x0025DE60
RED_HARE_ITEM_ID     = 120

# Updated in-game Traditional Chinese descriptions (<= 2 lines, <= 17 full-width chars/line)
LEGENDARY_DESCS_TC: Dict[int, str] = {
    # Code 7: Sure-hit (+ Red Hare terrain mastery)
    28:  "繫以鐵鉤之奇門飛爪，威力不俗。\n【特效】物理攻擊必定命中。",
    52:  "春秋楚國神射手養由基所用名弓。\n【特效】物理攻擊必定命中。",
    57:  "發明弩機之楚人琴氏所製神弩。\n【特效】物理攻擊必定命中。",
    120: "渾身火紅、日行千里之絕世名馬。\n【特效】攻擊必中、山林如履平地。",
    # Code 9: Ignore 25% DEF
    31:  "刀鋒呈鋸齒狀的兇猛彎刀。\n【特效】物理攻擊無視２５％防禦。",
    # Code 10: Crit +15% & Crit Dmg 1.35x
    0:   "與青釭劍成對之絕世寶劍。\n【特效】暴擊率＋１５％、暴傷強化。",
    65:  "可十矢連發之傳說神兵連弩。\n【特效】暴擊率＋１５％、暴傷強化。",
    # Code 11: Crit immunity + Confusion/Poison immunity + -25% Strategy dmg
    6:   "雌雄一對之寶劍，據傳有神明庇佑。\n【特效】免暴與異常、策傷減２５％。",
    90:  "蘊含仙道靈氣的傳說羽士法衣。\n【特效】免暴與異常、策傷減２５％。",
    109: "太古神話流傳至今的聖盾。\n【特效】免暴與異常、策傷減２５％。",
    119: "雖傳凶相卻能躍檀溪救主之駿馬。\n【特效】免暴與異常、策傷減２５％。",
}


def get_required_strings() -> List[str]:
    return list(LEGENDARY_DESCS_TC.values())


def _emit_passive_helpers(patcher) -> tuple:
    """
    Emit two clean, zero-MACL-clobber SH-2 helpers:
      1. has_extra_passive(r4 = officer_id, r5 = extra_code) -> r0 = 1 or 0
      2. has_item_equipped(r4 = officer_id, r5 = item_id)    -> r0 = 1 or 0
    Both check `(*(uint8*)MOD_FLAGS_VA & MOD_BIT_LEGENDARY) != 0` first and scan
    only slots 0..2 of OFFICER_RAM[officer_id]. Preserves r8..r14 and MACL!
    """
    def build_has_extra(a: SH2Asm):
        # Gate on MOD_FLAGS_VA & 0x01
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_LEGENDARY)
        a.bt("ret_zero")
        # Bounds check officer_id < 512
        a.mov_w_pc(512, 1)
        a.cmp_hs(1, 4)
        a.bt("ret_zero")
        # Compute officer_ptr + 41 = OFFICER_RAM + officer_id * 56 + 41
        #   56 = 64 - 8 -> (r4 << 6) - (r4 << 3), ZERO MACL clobber!
        a.mov(4, 1)
        a.shll2(1); a.shll(1)      # r1 = id * 8
        a.mov(1, 2)
        a.shll2(2); a.shll(2)      # r2 = id * 64
        a.sub(1, 2)                # r2 = id * 56
        a.mov_l_pc(OFFICER_RAM, 1)
        a.add(1, 2)
        a.add_imm(41, 2)           # r2 = &officer.slots[0]
        a.mov_l_pc(ITEM_RAM, 3)    # r3 = ITEM_RAM
        a.mov_imm(3, 6)            # r6 = loop count (3 equipped slots: 0..2)

        a.label("slot_loop")
        a.mov_b_ld_inc(2, 1)       # r1 = *r2++
        a.extu_b(1, 1)
        a.mov_w_pc(195, 0)
        a.cmp_hs(0, 1)             # item_id >= 195 (0xFF empty or dummy)?
        a.bt("next_slot")
        # item_ptr = ITEM_RAM + item_id * 20  (20 = 16 + 4, ZERO MACL clobber!)
        a.mov(1, 7)
        a.shll2(7)                 # r7 = id * 4
        a.mov(7, 0)
        a.shll2(0)                 # r0 = id * 16
        a.add(7, 0)                # r0 = id * 20
        a.add(3, 0)                # r0 = &ITEM_RAM[id]
        a.add_imm(16, 0)           # r0 -> extraRaw byte (+16)
        a.mov_b_ld(0, 0)
        a.extu_b(0, 0)
        a.shlr2(0); a.shlr2(0)     # r0 = (extraRaw >> 4) & 0xF
        a.cmp_eq(5, 0)
        a.bt("ret_one")

        a.label("next_slot")
        a.dt(6)
        a.bf("slot_loop")

        a.label("ret_zero")
        a.rts()
        a.mov_imm(0, 0)

        a.label("ret_one")
        a.rts()
        a.mov_imm(1, 0)

    def build_has_item(a: SH2Asm):
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 0)
        a.tst_imm(MOD_BIT_LEGENDARY)
        a.bt("ret_zero")
        a.mov_w_pc(512, 1)
        a.cmp_hs(1, 4)
        a.bt("ret_zero")
        a.mov(4, 1)
        a.shll2(1); a.shll(1)      # r1 = id * 8
        a.mov(1, 2)
        a.shll2(2); a.shll(2)      # r2 = id * 64
        a.sub(1, 2)                # r2 = id * 56
        a.mov_l_pc(OFFICER_RAM, 1)
        a.add(1, 2)
        a.add_imm(41, 2)           # r2 = &officer.slots[0]
        a.mov_imm(3, 6)

        a.label("slot_loop")
        a.mov_b_ld_inc(2, 0)
        a.extu_b(0, 0)
        a.cmp_eq(5, 0)
        a.bt("ret_one")
        a.dt(6)
        a.bf("slot_loop")

        a.label("ret_zero")
        a.rts()
        a.mov_imm(0, 0)

        a.label("ret_one")
        a.rts()
        a.mov_imm(1, 0)

    va_extra = emit_tail_code(patcher, build_has_extra)
    va_item  = emit_tail_code(patcher, build_has_item)
    return va_extra, va_item


def apply_legendary_passives(ctx) -> Dict[str, Any]:
    patcher = ctx.patcher
    fc = ctx.font_compiler
    assert fc is not None, "legendary_passives requires font_compiler"

    fn_has_extra, fn_has_item = _emit_passive_helpers(patcher)

    # ------------------------------------------------------------------
    # Hook A @ 0x0021D526..0x0021D52F (10B, mod4==2):
    #   - Code 10 (attacker @r10): crit_rate r8 += 15 (cap naturally 16..30%)
    #   - Code 7  (attacker @r10): hit_rate @(4, r15) = 100 (sure-hit!)
    #   - Replays rand(100), loads hit_rate into r2, cmp/hs r2, r0 -> 0x0021D530
    # ------------------------------------------------------------------
    orig_a = struct.pack(">5H", 0xD30F, 0x430B, 0xE464, 0x52F1, 0x3022)

    def build_hook_a(a: SH2Asm):
        # Code 10: crit rate +15%
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(10, 4)          # r4 = attacker officer_id (@r10)
        a.jsr(3)
        a.mov_imm(10, 5)
        a.tst(0, 0)
        a.bt("no_crit_boost")
        a.add_imm(15, 8)           # r8 was [1..15] -> now [16..30]!
        a.label("no_crit_boost")

        # Code 7: physical sure-hit -> hit_rate = 100
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(10, 4)
        a.jsr(3)
        a.mov_imm(7, 5)
        a.tst(0, 0)
        a.bt("no_sure_hit")
        a.mov_imm(100, 1)
        a.mov_l_st_disp(1, 4, 15)  # @(4, r15) = 100
        a.label("no_sure_hit")

        # Replay 0x0021D526..0x0021D52E
        a.mov_l_pc(FN_RAND, 3)
        a.jsr(3)
        a.mov_imm(100, 4)
        a.mov_l_ld_disp(4, 15, 2)  # r2 = hit_rate
        a.mov_l_pc(0x0021D530, 3)
        a.jmp(3)
        a.cmp_hs(2, 0)             # delay slot: T = (rand >= hit_rate)

    hook_a_va = emit_tail_code(patcher, build_hook_a)
    expect_and_write(
        patcher, 0x0021D526, orig_a,
        make_jump_trampoline(0x0021D526, hook_a_va, reg=0),
        "legendary HookA surehit+critrate",
    )

    # ------------------------------------------------------------------
    # Hook B @ 0x0021D54A..0x0021D555 (12B, mod4==2 -> 10B + nop):
    #   - Code 9 (attacker @r10, 鋸齒刀): defender effective DEF r14 = (r14 * 3) >> 2
    #   - Replays base physical damage threshold check (2*ATK vs DEF)
    # ------------------------------------------------------------------
    orig_b = struct.pack(">6H", 0x64D3, 0x4400, 0x3E42, 0x8B0A, 0xA00C, 0xEB01)

    def build_hook_b(a: SH2Asm):
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(10, 4)
        a.jsr(3)
        a.mov_imm(9, 5)
        a.tst(0, 0)
        a.bt("no_pierce")
        # r14 = (r14 * 3) >> 2
        a.mov(14, 1)
        a.shll(1)                  # r1 = r14 * 2
        a.add(1, 14)               # r14 = r14 * 3
        a.shlr2(14)                # r14 = (r14 * 3) >> 2
        a.label("no_pierce")
        # Replay 0x0021D54A..0x0021D554
        a.mov(13, 4)
        a.shll(4)                  # r4 = 2 * ATK
        a.cmp_hs(4, 14)            # T = (DEF >= 2*ATK)
        a.bf("go_calc_dmg")
        a.mov_l_pc(0x0021D56E, 3)
        a.jmp(3)
        a.mov_imm(1, 11)           # delay slot: min dmg = 1
        a.label("go_calc_dmg")
        a.mov_l_pc(0x0021D568, 3)
        a.jmp(3)
        a.nop()

    hook_b_va = emit_tail_code(patcher, build_hook_b)
    expect_and_write(
        patcher, 0x0021D54A, orig_b,
        make_jump_trampoline(0x0021D54A, hook_b_va, reg=0) + struct.pack(">H", 0x0009),
        "legendary HookB armor_pierce",
    )

    # ------------------------------------------------------------------
    # Hook C @ 0x0021D56E..0x0021D577 (10B, mod4==2):
    #   - Code 11 (defender @r12): immune to physical critical hits!
    # ------------------------------------------------------------------
    orig_c = struct.pack(">5H", 0xD217, 0x420B, 0xE464, 0x3082, 0x891D)

    def build_hook_c(a: SH2Asm):
        a.mov_l_pc(FN_RAND, 2)
        a.jsr(2)
        a.mov_imm(100, 4)
        a.cmp_hs(8, 0)             # T = (rand >= crit_rate)
        a.bt("skip_crit")
        # Check defender (@r12) for Code 11 crit immunity!
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(12, 4)
        a.jsr(3)
        a.mov_imm(11, 5)
        a.tst(0, 0)
        a.bf("skip_crit")
        a.mov_l_pc(0x0021D578, 3)
        a.jmp(3)
        a.nop()
        a.label("skip_crit")
        a.mov_l_pc(0x0021D5B4, 3)
        a.jmp(3)
        a.nop()

    hook_c_va = emit_tail_code(patcher, build_hook_c)
    expect_and_write(
        patcher, 0x0021D56E, orig_c,
        make_jump_trampoline(0x0021D56E, hook_c_va, reg=0),
        "legendary HookC crit_immune",
    )

    # ------------------------------------------------------------------
    # Hook D @ 0x0021D5A4..0x0021D5B3 (16B, mod4==0 -> 12B + 2 nops):
    #   - Code 10 (attacker @r10): crit dmg = ATK * 27 / 20 (1.35x) instead of 6 / 5 (1.2x)!
    # ------------------------------------------------------------------
    orig_d = struct.pack(">8H", 0x61D3, 0x63D3, 0x4100, 0x4308, 0x313C, 0x420B, 0xE005, 0x6B03)

    def build_hook_d(a: SH2Asm):
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(10, 4)
        a.jsr(3)
        a.mov_imm(10, 5)
        a.mov_l_pc(FN_UDIVSI3, 2)
        a.tst(0, 0)
        a.bt("vanilla_crit")
        # 1.35x ATK = (r13 * 27) / 20; 27 = 16 + 8 + 2 + 1
        a.mov(13, 1)               # r1 = 1*ATK
        a.mov(13, 3); a.shll(3); a.add(3, 1)        # + 2*ATK = 3*ATK
        a.mov(13, 3); a.shll2(3); a.shll(3); a.add(3, 1)  # + 8*ATK = 11*ATK
        a.shll(3); a.add(3, 1)     # + 16*ATK = 27*ATK
        a.jsr(2)
        a.mov_imm(20, 0)           # delay slot: divisor = 20
        a.bra("store_crit")
        a.mov(0, 11)               # delay slot: r11 = crit_dmg
        a.label("vanilla_crit")
        # Vanilla 1.2x ATK = (r13 * 6) / 5
        a.mov(13, 1); a.shll(1)
        a.mov(13, 3); a.shll2(3)
        a.add(3, 1)
        a.jsr(2)
        a.mov_imm(5, 0)
        a.mov(0, 11)
        a.label("store_crit")
        a.mov_l_pc(0x0021D5B4, 3)
        a.jmp(3)
        a.nop()

    hook_d_va = emit_tail_code(patcher, build_hook_d)
    expect_and_write(
        patcher, 0x0021D5A4, orig_d,
        make_jump_trampoline(0x0021D5A4, hook_d_va, reg=0) + struct.pack(">HH", 0x0009, 0x0009),
        "legendary HookD crit_dmg_135",
    )

    # ------------------------------------------------------------------
    # Hook E @ 0x00221CC8..0x00221CD5 (14B, mod4==0 -> 12B + 1 nop):
    #   - Code 11 (target @r12): enemy strategy damage -25% (dmg * 3 / 4, min 1 if >0)
    # ------------------------------------------------------------------
    orig_e = struct.pack(">7H", 0xE01A, 0x00CC, 0x600C, 0xC808, 0x8900, 0x4601, 0x6063)

    def build_hook_e(a: SH2Asm):
        # Replay original defend bit 0x08 check (@(26, r12))
        a.mov_imm(26, 0)
        a.mov_b_ld_r0(12, 0)
        a.extu_b(0, 0)
        a.tst_imm(0x08)
        a.bt("no_def_half")
        a.shlr(6)
        a.label("no_def_half")
        # Save r6 (dmg) across helper call! (r6 is clobbered by fn_has_extra!)
        a.push(6)
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(12, 4)          # r4 = target officer_id (@r12)
        a.jsr(3)
        a.mov_imm(11, 5)
        a.pop(6)
        a.tst(0, 0)
        a.bt("done_strat_dmg")
        # If r6 > 0: r6 = max(1, (r6 * 3) >> 2)
        a.tst(6, 6)
        a.bt("done_strat_dmg")
        a.mov(6, 1)
        a.shll(1)
        a.add(1, 6)
        a.shlr2(6)
        a.tst(6, 6)
        a.bf("done_strat_dmg")
        a.mov_imm(1, 6)
        a.label("done_strat_dmg")
        a.mov_l_pc(0x00221CD6, 3)
        a.jmp(3)
        a.mov(6, 0)                # delay slot: r0 = final dmg

    hook_e_va = emit_tail_code(patcher, build_hook_e)
    expect_and_write(
        patcher, 0x00221CC8, orig_e,
        make_jump_trampoline(0x00221CC8, hook_e_va, reg=0) + struct.pack(">H", 0x0009),
        "legendary HookE strat_dmg_reduce",
    )

    # ------------------------------------------------------------------
    # Hook F @ 0x0023F310..0x0023F31F (16B, mod4==0 -> 12B + 2 nops):
    #   - Code 11 (target battle unit r12 + r14*28): immune to confusion(0x10) & poison(0x20)!
    # ------------------------------------------------------------------
    orig_f = struct.pack(">8H", 0x64EC, 0xE01A, 0x04D7, 0x041A, 0x34CC, 0x024C, 0x22AB, 0x0424)

    def build_hook_f(a: SH2Asm):
        # Compute battle_unit_ptr = r12 + extu.b(r14) * 28 (r13 = 28)
        a.extu_b(14, 4)
        a.mul_l(13, 4)
        a.sts_macl(4)
        a.add(12, 4)               # r4 = battle_unit_ptr
        a.push(4)                  # save battle_unit_ptr!
        a.mov_l_pc(fn_has_extra, 3)
        a.mov_l_ld(4, 4)           # r4 = officer_id (@battle_unit_ptr)
        a.jsr(3)
        a.mov_imm(11, 5)
        a.pop(4)                   # restore battle_unit_ptr
        a.tst(0, 0)
        a.bt("apply_status")
        # Strip confusion (0x10) and poison (0x20) from r10 -> r10 &= 0xCF!
        a.mov(10, 0)
        a.and_imm(0xCF)
        a.mov(0, 10)
        a.label("apply_status")
        a.mov_imm(26, 0)
        a.mov_b_ld_r0(4, 2)
        a.or_(10, 2)
        a.mov_b_st_r0(2, 4)
        a.mov_l_pc(0x0023F320, 3)
        a.jmp(3)
        a.nop()

    hook_f_va = emit_tail_code(patcher, build_hook_f)
    expect_and_write(
        patcher, 0x0023F310, orig_f,
        make_jump_trampoline(0x0023F310, hook_f_va, reg=0) + struct.pack(">HH", 0x0009, 0x0009),
        "legendary HookF status_immune",
    )

    # ------------------------------------------------------------------
    # Hook G @ 0x0021D1CE..0x0021D1DF (18B, mod4==2 -> 10B + 4 nops):
    #   - Red Hare (#120): if passable terrain cost in [2..254], clamp to 1!
    #     (Never overrides 0xFF impassable cliffs/walls/deep water!)
    # ------------------------------------------------------------------
    orig_g = struct.pack(">9H", 0x203F, 0x001A, 0x600F, 0x301C, 0x002C, 0x7F08, 0x4F16, 0x4F26, 0x000B)

    def build_hook_g(a: SH2Asm):
        # At entry: r0 = move_type, r3 = 23, r1 = 0x00284438, r2 = terrain_id, @(4, r15) = unit_ptr
        a.muls_w(3, 0)
        a.sts_macl(0)
        a.exts_w(0, 0)
        a.add(1, 0)
        a.mov_b_ld_r0(2, 0)        # r0 = signed byte cost (0xFF -> -1)
        # Only clamp if 2 <= cost <= 127 (note impassable is 0xFF == -1 < 2!)
        a.mov_imm(2, 1)
        a.cmp_ge(1, 0)             # T = (signed r0 >= 2)
        a.bf("return_cost")
        # Save r0 (cost) on stack, call has_item_equipped(@unit_ptr, 120)
        a.push(0)
        a.mov_l_ld_disp(8, 15, 4)  # @(4 + 4, r15) = unit_ptr!
        a.mov_l_ld(4, 4)           # r4 = officer_id
        a.mov_l_pc(fn_has_item, 3)
        a.jsr(3)
        a.mov_imm(RED_HARE_ITEM_ID, 5)
        a.mov(0, 1)                # r1 = has_red_hare (0 or 1)
        a.pop(0)                   # r0 = original cost
        a.tst(1, 1)
        a.bt("return_cost")
        a.mov_imm(1, 0)            # Red Hare: terrain cost = 1!
        a.label("return_cost")
        a.add_imm(8, 15)
        a.ldsl_macl()
        a.ldsl_pr()
        a.rts()
        a.nop()

    hook_g_va = emit_tail_code(patcher, build_hook_g)
    expect_and_write(
        patcher, 0x0021D1CE, orig_g,
        make_jump_trampoline(0x0021D1CE, hook_g_va, reg=4) + struct.pack(">4H", 0x0009, 0x0009, 0x0009, 0x0009),
        "legendary HookG red_hare_terrain",
    )

    # ------------------------------------------------------------------
    # Update in-game TC item descriptions for all 11 legendary items!
    # ------------------------------------------------------------------
    updated_descs = []
    for item_id, tc_desc in sorted(LEGENDARY_DESCS_TC.items()):
        enc = fc.encode_prg_str(tc_desc) + b"\x00"
        new_va = patcher.alloc_tail(enc, align=4)
        ptr_va = ITEM_DESC_PTR_TBL_VA + item_id * 4
        patcher.write_at_va(ptr_va, struct.pack(">I", new_va))
        updated_descs.append(item_id)

    info = {
        "helpers": {"has_extra": hex(fn_has_extra), "has_item": hex(fn_has_item)},
        "hooks": {
            "surehit_critrate": hex(hook_a_va),
            "armor_pierce": hex(hook_b_va),
            "crit_immune": hex(hook_c_va),
            "crit_dmg_135": hex(hook_d_va),
            "strat_dmg_reduce": hex(hook_e_va),
            "status_immune": hex(hook_f_va),
            "red_hare_terrain": hex(hook_g_va),
        },
        "updated_descriptions": updated_descs,
    }
    print(f"  [legendary_passives] PASS 7 SH-2 hooks + {len(updated_descs)} TC item descriptions")
    return info

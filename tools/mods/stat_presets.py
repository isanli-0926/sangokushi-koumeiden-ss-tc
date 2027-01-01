#!/usr/bin/env python3
"""
Step 2 Modules 3 & 4 (`ally_stats` bit 2 = 0x04, `enemy_stats` bit 3 = 0x08):
Curated officer base stat presets (atk/ldr/int) applied cleanly at New Game
right after `INIT_OFFICERS (0x0020F31E)` unpacks all 512 officers into RAM
`0x00298218` (`56B`/officer, offsets `+29..+31`).

Strict guarantees:
  - ZERO officer base class changes across all 512 officers!
  - Top-tier Shu staples (孔明/關羽/張飛/趙雲/馬超/黃忠/陳到) untouched!
  - 100% gated by New Game per-save switches (`MOD_FLAGS_VA & 0x04` and `0x08`),
    so turning a switch OFF at New Game preserves exact vanilla stats!
  - Both modules share one idempotent hook at `0x0020F356`, so they work
    independently (`--mod ally_stats` alone, `--mod enemy_stats` alone, or both).
"""

import struct
from typing import Any, Dict, List, Tuple

from mods.sh2_asm import (
    MOD_BIT_ALLY,
    MOD_BIT_ENEMY,
    MOD_FLAGS_VA,
    OFFICER_RAM,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
    read_at_va,
)

ROM_OFFICER_TBL_VA = 0x0027FB7C  # 512 x 28B; [12]=atkRaw, [13]=ldrRaw, [14]=intRaw

# (officer_id, name, expected_orig_tuple, new_tuple)
ALLY_PRESETS: List[Tuple[int, str, Tuple[int, int, int], Tuple[int, int, int]]] = [
    # 君主／前期主力
    (1,   "劉備",   (24, 20, 38), (27, 28, 42)),
    (5,   "馬謖",   (23, 24, 42), (26, 27, 45)),
    (20,  "廖化",   (21, 20, 30), (27, 26, 32)),
    (56,  "關平",   (27, 26, 36), (29, 28, 37)),
    (55,  "劉封",   (22, 20, 29), (26, 25, 30)),
    (57,  "周倉",   (28, 21, 14), (30, 25, 16)),
    (53,  "糜芳",   (22, 20, 12), (25, 24, 15)),
    # 二代／北伐核心
    (4,   "姜維",   (30, 29, 47), (32, 31, 48)),
    (7,   "魏延",   (31, 26, 22), (32, 29, 25)),
    (8,   "關興",   (28, 28, 35), (31, 30, 36)),
    (9,   "張苞",   (30, 26, 20), (31, 29, 24)),
    (21,  "關索",   (28, 26, 34), (30, 29, 36)),
    (124, "夏侯霸", (29, 27, 34), (31, 29, 36)),
    (10,  "馬岱",   (27, 25, 23), (29, 29, 28)),
    (11,  "王平",   (25, 26, 33), (29, 29, 37)),
    (26,  "張翼",   (24, 26, 30), (28, 29, 33)),
    (27,  "張嶷",   (24, 19, 33), (29, 25, 35)),
    (28,  "馬忠",   (23, 26, 26), (27, 29, 30)),
    (29,  "高翔",   (21, 22, 24), (26, 28, 27)),
    (24,  "吳懿",   (25, 26, 37), (28, 28, 39)),
    (25,  "吳班",   (25, 23, 23), (28, 27, 25)),
    (34,  "陳式",   (22, 20, 14), (27, 25, 18)),
    (30,  "李嚴",   (28, 25, 40), (30, 28, 41)),
    (58,  "嚴顏",   (28, 29, 36), (30, 31, 37)),
    (44,  "趙統",   (23, 21, 33), (28, 26, 35)),
    (45,  "趙廣",   (24, 22, 32), (28, 27, 34)),
    # 文官／輔助系
    (13,  "龐統",   (20, 30, 49), (22, 31, 50)),
    (15,  "蔣琬",   (20, 24, 42), (21, 28, 45)),
    (16,  "費禕",   (16, 28, 41), (19, 31, 45)),
    (19,  "鄧芝",   (19, 26, 40), (20, 29, 43)),
    (37,  "馬良",   (13, 24, 42), (16, 28, 45)),
    (51,  "孫乾",   (13, 11, 35), (16, 21, 40)),
    (52,  "糜竺",   (13, 11, 32), (16, 21, 38)),
    (32,  "李恢",   (20, 24, 43), (21, 27, 45)),
    (43,  "呂凱",   (14, 10, 33), (17, 21, 39)),
    (18,  "楊儀",   (20, 24, 35), (24, 27, 39)),
    (59,  "王甫",   (17, 23, 36), (19, 27, 40)),
    # 南蠻援軍
    (182, "孟獲",   (30, 27, 21), (33, 30, 24)),
    (188, "祝融",   (26, 21, 16), (30, 27, 22)),
    (187, "孟優",   (27, 23, 19), (29, 28, 21)),
    (216, "高定",   (22, 20, 12), (27, 25, 18)),
]

ENEMY_PRESETS: List[Tuple[int, str, Tuple[int, int, int], Tuple[int, int, int]]] = [
    # 魏軍核心
    (54,  "司馬懿A", (20, 31, 49), (24, 35, 53)),
    (96,  "司馬懿B", (20, 31, 49), (24, 35, 53)),
    (109, "司馬師",  (22, 27, 45), (26, 31, 48)),
    (110, "司馬昭",  (22, 26, 43), (26, 30, 47)),
    (65,  "曹操",    (29, 33, 46), (32, 36, 49)),
    (74,  "張遼",    (30, 30, 41), (33, 33, 43)),
    (91,  "張郃",    (31, 29, 30), (33, 32, 34)),
    (66,  "夏侯惇",  (32, 31, 31), (34, 33, 33)),
    (67,  "夏侯淵",  (30, 30, 28), (33, 32, 31)),
    (75,  "許褚",    (32, 27, 13), (35, 31, 16)),
    (76,  "徐晃",    (30, 28, 24), (32, 31, 28)),
    (82,  "龐德",    (32, 27, 35), (34, 30, 36)),
    (68,  "曹仁",    (27, 26, 30), (30, 31, 33)),
    (99,  "曹真",    (23, 26, 30), (28, 31, 35)),
    (93,  "曹休",    (24, 24, 32), (28, 28, 35)),
    (111, "郝昭",    (28, 29, 41), (31, 33, 43)),
    (114, "郭淮",    (24, 26, 33), (29, 30, 37)),
    (131, "鄧艾",    (28, 31, 46), (31, 34, 49)),
    (138, "鍾會",    (24, 28, 47), (27, 31, 49)),
    (77,  "于禁",    (24, 25, 25), (28, 29, 27)),
    (78,  "樂進",    (26, 22, 22), (29, 26, 24)),
    (79,  "李典",    (24, 23, 23), (27, 27, 26)),
    (70,  "荀彧",    (11, 21, 48), (11, 25, 50)),
    (72,  "郭嘉",    (9,  14, 49), (9,  18, 51)),
    (73,  "程昱",    (8,  27, 45), (8,  31, 47)),
    (80,  "賈詡",    (10, 25, 48), (10, 29, 50)),
    # 吳／蜀／蠻名將
    (150, "周瑜",    (26, 31, 49), (28, 34, 51)),
    (155, "陸遜",    (25, 32, 48), (28, 35, 51)),
    (154, "呂蒙",    (28, 30, 45), (31, 33, 47)),
    (149, "孫權",    (27, 29, 43), (30, 32, 45)),
    (151, "魯肅",    (19, 26, 46), (22, 30, 48)),
    (158, "甘寧",    (30, 28, 30), (33, 31, 30)),
    (159, "凌統",    (27, 23, 29), (30, 26, 29)),
    (160, "周泰",    (28, 26, 30), (31, 29, 30)),
    (170, "黃蓋",    (28, 27, 34), (31, 30, 34)),
    (212, "張任",    (29, 29, 35), (32, 32, 38)),
    (191, "兀突骨",  (28, 23, 13), (31, 28, 16)),
]


def _verify_and_pack_table(patcher, presets: List[Tuple[int, str, Tuple[int, int, int], Tuple[int, int, int]]]) -> bytes:
    """Verify every officer's original ROM stats match our blueprint, then pack 6B records."""
    out = bytearray()
    seen = set()
    for oid, name, exp_orig, new_vals in presets:
        assert 0 <= oid < 512 and oid not in seen, f"Duplicate/invalid officer id {oid}"
        seen.add(oid)
        rom_stats = tuple(read_at_va(patcher, ROM_OFFICER_TBL_VA + oid * 28 + 12, 3))
        if rom_stats != exp_orig:
            raise AssertionError(
                f"Officer #{oid} ({name}) ROM stats mismatch! expected {exp_orig}, actual {rom_stats}"
            )
        atk, ldr, intl = new_vals
        assert 1 <= atk <= 100 and 1 <= ldr <= 100 and 1 <= intl <= 100
        # 6 bytes per entry (2-byte aligned): u16 id, u8 atk, u8 ldr, u8 int, u8 pad
        out.extend(struct.pack(">HBBBB", oid, atk, ldr, intl, 0))
    # Sentinel terminator: id = 0xFFFF
    out.extend(struct.pack(">HBBBB", 0xFFFF, 0, 0, 0, 0))
    return bytes(out)


def _ensure_init_officers_hook(ctx) -> int:
    """Install the shared INIT_OFFICERS (0x0020F356) exit hook once and return its 8B header VA."""
    if "_stat_presets_hdr_va" in ctx.config:
        return ctx.config["_stat_presets_hdr_va"]

    patcher = ctx.patcher
    # 8-byte header in tail: [0]=ally_tbl_va, [4]=enemy_tbl_va
    hdr_va = patcher.alloc_tail(struct.pack(">II", 0, 0), align=4)

    # Original epilogue at 0x0020F356..0x0020F363 (14 bytes = 7 words, mod4==2 -> 10B + 2 nops):
    #   0020F356: 4F16  lds.l @r15+, macl
    #   0020F358: 4F26  lds.l @r15+, pr
    #   0020F35A: 6BF6  mov.l @r15+, r11
    #   0020F35C: 6CF6  mov.l @r15+, r12
    #   0020F35E: 6DF6  mov.l @r15+, r13
    #   0020F360: 000B  rts
    #   0020F362: 6EF6  mov.l @r15+, r14
    orig_ep = struct.pack(">7H", 0x4F16, 0x4F26, 0x6BF6, 0x6CF6, 0x6DF6, 0x000B, 0x6EF6)

    def build_hook(a: SH2Asm):
        # At entry: r11..r14, pr, macl are all already saved on stack!
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_ld(1, 11)           # r11 = mod_flags
        a.mov_l_pc(hdr_va, 12)      # r12 = &hdr
        a.mov_l_pc(OFFICER_RAM, 13) # r13 = OFFICER_RAM

        # Check ally_stats (bit 2 = 0x04)
        a.mov(11, 0)
        a.tst_imm(MOD_BIT_ALLY)
        a.bt("check_enemy")
        a.mov_l_ld(12, 4)           # r4 = ally_tbl_va
        a.tst(4, 4)
        a.bt("check_enemy")
        a.bsr("apply_table")
        a.nop()

        # Check enemy_stats (bit 3 = 0x08)
        a.label("check_enemy")
        a.mov(11, 0)
        a.tst_imm(MOD_BIT_ENEMY)
        a.bt("done")
        a.mov_l_ld_disp(4, 12, 4)   # r4 = enemy_tbl_va
        a.tst(4, 4)
        a.bt("done")
        a.bsr("apply_table")
        a.nop()

        # Original epilogue of INIT_OFFICERS
        a.label("done")
        a.ldsl_macl()
        a.ldsl_pr()
        a.pop(11)
        a.pop(12)
        a.pop(13)
        a.rts()
        a.pop(14)

        # Helper: apply_table(r4 = tbl_va, r13 = OFFICER_RAM)
        # Entry layout (6 bytes): +0 u16 oid (0xFFFF end), +2 atk, +3 ldr, +4 int, +5 pad
        a.label("apply_table")
        a.mov_w_pc(0xFFFF, 5)
        a.extu_w(5, 5)              # r5 = 0x0000FFFF
        a.label("tbl_loop")
        a.mov_w_ld(4, 1)
        a.extu_w(1, 1)              # r1 = officer_id
        a.cmp_eq(5, 1)
        a.bt("tbl_end")
        # r2 = OFFICER_RAM + id * 56 = r13 + (id << 6) - (id << 3)  (no MACL clobber!)
        a.shll2(1); a.shll(1)       # r1 = id * 8
        a.mov(1, 2)
        a.shll2(2); a.shll(2)       # r2 = id * 64
        a.sub(1, 2)                 # r2 = id * 56
        a.add(13, 2)                # r2 = &OFFICER_RAM[id]
        a.add_imm(29, 2)            # r2 -> +29 (atkRaw, ldrRaw, intRaw)
        a.mov_b_ld_disp_r0(2, 4); a.mov_b_st_disp_r0(0, 2)
        a.mov_b_ld_disp_r0(3, 4); a.mov_b_st_disp_r0(1, 2)
        a.mov_b_ld_disp_r0(4, 4); a.mov_b_st_disp_r0(2, 2)
        a.bra("tbl_loop")
        a.add_imm(6, 4)
        a.label("tbl_end")
        a.rts()
        a.nop()

    hk_va = emit_tail_code(patcher, build_hook)
    expect_and_write(
        patcher, 0x0020F356, orig_ep,
        make_jump_trampoline(0x0020F356, hk_va, reg=0) + struct.pack(">HH", 0x0009, 0x0009),
        "stat_presets init_officers_hook",
    )
    ctx.config["_stat_presets_hdr_va"] = hdr_va
    ctx.config["_stat_presets_hook_va"] = hk_va
    return hdr_va


def apply_ally_stats(ctx) -> Dict[str, Any]:
    hdr_va = _ensure_init_officers_hook(ctx)
    blob = _verify_and_pack_table(ctx.patcher, ALLY_PRESETS)
    tbl_va = ctx.patcher.alloc_tail(blob, align=4)
    ctx.patcher.write_at_va(hdr_va + 0, struct.pack(">I", tbl_va))
    print(f"  [ally_stats] PASS {len(ALLY_PRESETS)} Shu/Nanman officers @ {hex(tbl_va)} (0 class changes)")
    return {"count": len(ALLY_PRESETS), "table_va": hex(tbl_va), "hook_va": hex(ctx.config["_stat_presets_hook_va"])}


def apply_enemy_stats(ctx) -> Dict[str, Any]:
    hdr_va = _ensure_init_officers_hook(ctx)
    blob = _verify_and_pack_table(ctx.patcher, ENEMY_PRESETS)
    tbl_va = ctx.patcher.alloc_tail(blob, align=4)
    ctx.patcher.write_at_va(hdr_va + 4, struct.pack(">I", tbl_va))
    print(f"  [enemy_stats] PASS {len(ENEMY_PRESETS)} Wei/Wu/Shu/Nanman bosses @ {hex(tbl_va)} (0 class changes)")
    return {"count": len(ENEMY_PRESETS), "table_va": hex(tbl_va), "hook_va": hex(ctx.config["_stat_presets_hook_va"])}

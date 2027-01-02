#!/usr/bin/env python3
"""
New Game Mod Toggle Menu & Per-Save Persistence for SEGA SATURN《三國志孔明傳》Enhanced Edition.

Architecture:
  1. Hooks Title Menu dispatch entry 0 (VA 0x0027F7B0[0], originally 0x0020F42C New Game):
     - Opens a native Saturn vertical menu (0x0021B6E8) showing:
         [0] 開始遊戲
         [1] 預設：完整加強版（全開） / 預設：純修原版（全關）
         [2] 寶物被動特效（１１件）　[開/關]   (bit 0 = 0x01)
         [3] 弓騎三轉：連弩騎兵　　　[開/關]   (bit 1 = 0x02)
         [4] 我方武將屬性微調　　　　[開/關]   (bit 2 = 0x04)
         [5] 敵方將領屬性強化　　　　[開/關]   (bit 3 = 0x08)
         [6] 方士服戰場寶箱補充　　　[開/關]   (bit 4 = 0x10)
         [7] 便利優化（卸裝金錢壽命）[開/關]   (bit 5 = 0x20)
     - Press A on [2..7] to flip individual mod bit & immediately redraw [開]/[關].
     - Press A on [1] to toggle between All-ON (available mask) and All-OFF (pure bugfix).
     - Press A on [0] to commit `pending_mod_flags` and invoke original 0x0020F42C.
     - Press B (0xFF) to return 0x0000FFFF cleanly back to the Title Screen!
  2. Persists `mod_flags` per save slot in `GameState.warehouse[254]` (VA 0x0028D310)
     and 17-bit gold high bits in `GameState.warehouse[253]` (VA 0x0028D30F):
     - Hooks `SAVE_GAMESTATE` (0x002081B4) to pack bit 16 of GameState+0 and GameState+16
       into GOLD_HI_VA before `warehouse[0..254]` is serialized.
     - Hooks `LOAD_GAMESTATE` (0x0020819E) to unpack bit 16 back into GameState+0/+16.
     - Hooks `INIT_GAMESTATE` (0x0020F138 & 0x0020F1CC) so New Game commits `pending_mod_flags`
       into MOD_FLAGS_VA BEFORE lifespan init & officer init, and preserves it across
       the warehouse zero loop!
     - Caps all 3 warehouse UI item loops (0x0024784A/C, 0x00247962/4, 0x00214F80) at 250
       so dummy slots 250..254 never appear in any shop/equip/warehouse UI.
  3. 100% compatible with existing vanilla/bugfix saves (warehouse[253..254] == 0 ->
     gold unchanged & mod_flags == 0 = Pure Bugfix Edition!).
"""

import struct
from typing import Any, Dict, List

from mods.sh2_asm import (
    GAMESTATE_VA,
    GOLD_HI_VA,
    MOD_ALL_MASK,
    MOD_FLAGS_VA,
    PRG_BASE,
    SH2Asm,
    emit_tail_code,
    expect_and_write,
    make_jump_trampoline,
    read_at_va,
)

# Magic 6-bit signature stamped into bits 7..2 of GOLD_HI_VA (warehouse[253])
# so uninitialized heap garbage during INIT_GAMESTATE (MSAVE.E2 is only 96 B inside a
# 24 KB unzeroed buffer!) or untouched vanilla saves NEVER falsely trigger bit 16 (65,536 gold)!
GOLD_HI_MAGIC    = 0x58
GOLD_HI_MASK     = 0xFC
FN_NEW_GAME      = 0x0020F42C
FN_MENU_WIDGET   = 0x0021B6E8
FN_MEMCPY        = 0x00243732
TITLE_DISPATCH_0 = 0x0027F7B0

# Menu strings (strictly fixed width: 14 full-width chars = 28 bytes for clean alignment!)
# Uses full-width 【開】/【關】 (ASCII '[' and ']' are repurposed as half-width 年/日 in Koei's font!)
MENU_STR_START   = "開始遊戲　　　　　　　　　　"
MENU_STR_ALL_ON  = "一鍵預設：完整加強版（全開）"
MENU_STR_ALL_OFF = "一鍵預設：純修原版（全關）　"
MENU_TOGGLE_ROWS = [
    ("寶物被動特效（１１件）", 0),
    ("弓騎三轉：連弩騎兵　　", 1),
    ("我方武將屬性微調　　　", 2),
    ("敵方將領屬性強化　　　", 3),
    ("方士服戰場寶箱補充　　", 4),
    ("便利優化：卸裝金錢壽命", 5),
]
LBRACK  = "【"
RBRACK  = "】"
TAG_ON  = "開"
TAG_OFF = "關"


def get_required_strings() -> List[str]:
    out = [MENU_STR_START, MENU_STR_ALL_ON, MENU_STR_ALL_OFF, LBRACK, RBRACK, TAG_ON, TAG_OFF]
    for prefix, _ in MENU_TOGGLE_ROWS:
        out.append(f"{prefix}{LBRACK}{TAG_ON}{RBRACK}")
        out.append(f"{prefix}{LBRACK}{TAG_OFF}{RBRACK}")
    return out


def _cap_warehouse_ui_loops(patcher) -> Dict[str, Any]:
    """
    Cap all 3 warehouse UI item list scanners below dummy item #250 so
    warehouse[253] (GOLD_HI_VA) and warehouse[254] (MOD_FLAGS_VA) are
    100.00% invisible in Equip, Warehouse, and Shop Sell screens!
    """
    # 1. 0x0024773C..0x0024784C (Equip/Warehouse filtered by officer): 251 -> 244, 255 -> 250
    expect_and_write(
        patcher, 0x0024784A,
        struct.pack(">HH", 0x00FB, 0x00FF),
        struct.pack(">HH", 0x00F4, 0x00FA),
        "newgame_menu wh_ui_1_bounds",
    )
    # 2. 0x00247870..0x00247964 (Warehouse view all): 251 -> 244, 255 -> 250
    expect_and_write(
        patcher, 0x00247962,
        struct.pack(">HH", 0x00FB, 0x00FF),
        struct.pack(">HH", 0x00F4, 0x00FA),
        "newgame_menu wh_ui_2_bounds",
    )
    # 3. 0x00214EBC..0x00214F80 (Shop sell warehouse list): check preceding bound too!
    #    0x00214EB6 loads 0x00FB (at 0x00214F7E? No, let's check 0x00214F80 == 0x00FF,
    #    and verify 0x00214EB0..0x00214EC0!). At 0x00214F80, 0x00FF -> 0x00FA (250).
    #    Also check if 0x00FB appears in 0x00214F60..0x00214F84:
    expect_and_write(
        patcher, 0x00214F80,
        struct.pack(">H", 0x00FF),
        struct.pack(">H", 0x00FA),
        "newgame_menu wh_ui_3_bound_255",
    )
    # Check if 0x00214EBC's unrolled-4 limit is 0x00FB (around 0x00214EB4 -> pool near 0x00214F7E?):
    # Note 0x00214EB0..0x00214F24 stops unrolled-4 loop at r7, then 0x00214F28 loads 0x00214F80.
    # Let's verify r7 init at 0x00214EB0..0x00214EC4 dynamically via byte inspection!
    # At 0x00214E8C..0x00214EBC, let's locate exact mov.w 0x00FB if present; 0x00214F7E was 0x0009 (nop),
    # meaning the first loop used an earlier pool! Scan 0x00214E8C..0x00214F26 for 0x00FB literal:
    patched_unroll = None
    for va in range(0x00214E8C, 0x00214F26, 2):
        w = struct.unpack(">H", read_at_va(patcher, va, 2))[0]
        if (w >> 12) == 0x9:
            ea = va + 4 + (w & 0xFF) * 2
            val = struct.unpack(">H", read_at_va(patcher, ea, 2))[0]
            if val == 0x00FB:
                expect_and_write(
                    patcher, ea,
                    struct.pack(">H", 0x00FB),
                    struct.pack(">H", 0x00F4),
                    f"newgame_menu wh_ui_3_unroll_0x{ea:08X}",
                )
                patched_unroll = hex(ea)
                break
    return {"wh_ui_1": "0x0024784A", "wh_ui_2": "0x00247962", "wh_ui_3": "0x00214F80", "wh_ui_3_unroll": patched_unroll}


def _install_save_load_hooks(patcher) -> Dict[str, Any]:
    """
    Hook SAVE_GAMESTATE (0x002081B4) & LOAD_GAMESTATE (0x0020819E) to losslessly
    persist bit 16 of GameState+0 (gold) and GameState+16 into GOLD_HI_VA (warehouse[253]),
    while MOD_FLAGS_VA (warehouse[254]) is already copied verbatim by 0x00208266/0x0020818E!
    """
    # --- 1. SAVE_GAMESTATE hook at 0x002081B4 (prologue, 10 bytes: 0x002081B4..0x002081BD) ---
    # Original 0x002081B4..0x002081BD (5 words = 10 bytes):
    #   002081B4: 2FE6  mov.l r14, @-r15
    #   002081B6: 6E53  mov r5, r14
    #   002081B8: 2FD6  mov.l r13, @-r15
    #   002081BA: 6D43  mov r4, r13
    #   002081BC: 4F22  sts.l pr, @-r15
    #   002081BE: 62D2  mov.l @r13, r2   <-- resume here! (note 0x002081B4 is 4-byte aligned -> 12-byte trampoline!
    #                                        so capture 0x002081BE too -> resume at 0x002081C0!)
    orig_save = struct.pack(">6H", 0x2FE6, 0x6E53, 0x2FD6, 0x6D43, 0x4F22, 0x62D2)

    def build_save_hook(a: SH2Asm):
        # Replay prologue: push r14, r14=r5, push r13, r13=r4, push pr
        a.push(14)
        a.mov(5, 14)
        a.push(13)
        a.mov(4, 13)
        a.stsl_pr()
        # Pack magic 0x58 | (bit1 << 1) | bit0 into *(r13 + 287) (warehouse[253])!
        a.mov_l_ld(13, 0)         # r0 = gs->gold (@0, r13)
        a.shlr16(0)               # r0 >>= 16
        a.and_imm(1)              # r0 &= 1
        a.mov(0, 1)               # r1 = bit0
        a.mov_l_ld_disp(16, 13, 0)  # r0 = gs->field16 (@16, r13)
        a.shlr16(0)
        a.and_imm(1)
        a.shll(0)                 # bit1 = ((gs16 >> 16) & 1) << 1
        a.or_(0, 1)               # r1 = packed gold_hi_bits (0..3)
        a.mov_imm(GOLD_HI_MAGIC, 2)
        a.or_(2, 1)               # r1 = 0x58 | bits (magic-stamped!)
        a.mov_w_pc(287, 0)        # r0 = 34 + 253 = 287
        a.mov_b_st_r0(1, 13)      # *(r13 + 287) = r1
        # Replay captured 0x002081BE: mov.l @r13, r2 and jump to 0x002081C0
        a.mov_l_pc(0x002081C0, 3)
        a.jmp(3)
        a.mov_l_ld(13, 2)         # delay slot: mov.l @r13, r2

    save_hook_va = emit_tail_code(patcher, build_save_hook)
    expect_and_write(
        patcher, 0x002081B4, orig_save,
        make_jump_trampoline(0x002081B4, save_hook_va, reg=0),
        "newgame_menu save_gamestate_hook",
    )

    # --- 2. LOAD_GAMESTATE hook at 0x0020819E..0x002081A9 (12 bytes = 6 words, 0x0020819E mod 4 == 2 -> 10B!) ---
    # Original 0x0020819E..0x002081A9:
    #   0020819E: 430B  jsr @r3          ; memcpy(r4=src, r5=r13+289, r6=8)
    #   002081A0: 64E3  mov r14, r4
    #   002081A2: 4F26  lds.l @r15+, pr
    #   002081A4: 6DF6  mov.l @r15+, r13
    #   002081A6: 000B  rts
    #   002081A8: 6EF6  mov.l @r15+, r14
    orig_load = struct.pack(">6H", 0x430B, 0x64E3, 0x4F26, 0x6DF6, 0x000B, 0x6EF6)

    def build_load_hook(a: SH2Asm):
        # Complete the final memcpy(r4=r14, r5=r13+289, r6=8)
        a.jsr(3)
        a.mov(14, 4)
        # Unpack gold_hi_bits ONLY if upper 6 bits carry our exact 0x58 magic signature!
        # Prevents uninitialized MSAVE heap garbage (e.g. 0xFF/0x01 during INIT_GAMESTATE)
        # or vanilla saves from falsely setting bit 16 (65,536 gold)!
        a.mov_w_pc(287, 0)
        a.mov_b_ld_r0(13, 1)      # r1 = *(r13 + 287)
        a.extu_b(1, 1)
        a.mov(1, 0)
        a.and_imm(GOLD_HI_MASK)   # r0 = r1 & 0xFC (zero-extended)
        a.cmp_eq_imm(GOLD_HI_MAGIC)
        a.bf("skip_g16")          # Not an Enhanced save -> leave low-16 gold untouched!
        a.mov_imm(1, 2)
        a.shll16(2)               # r2 = 0x00010000 (65536)
        a.mov(1, 0)
        a.tst_imm(1)              # bit 0 == 0?
        a.bt("skip_g0")
        a.mov_l_ld(13, 3)         # r3 = gs->gold (low 16)
        a.or_(2, 3)               # r3 |= 0x10000
        a.mov_l_st(3, 13)         # gs->gold = r3
        a.label("skip_g0")
        a.mov(1, 0)
        a.tst_imm(2)              # bit 1 == 0?
        a.bt("skip_g16")
        a.mov_l_ld_disp(16, 13, 3)
        a.or_(2, 3)
        a.mov_l_st_disp(3, 16, 13)
        a.label("skip_g16")
        # Epilogue of LOAD_GAMESTATE
        a.ldsl_pr()
        a.pop(13)
        a.rts()
        a.pop(14)

    load_hook_va = emit_tail_code(patcher, build_load_hook)
    # 0x0020819E is mod 4 == 2 -> 10B trampoline + 1 trailing nop = 12B!
    tramp_load = make_jump_trampoline(0x0020819E, load_hook_va, reg=0) + struct.pack(">H", 0x0009)
    expect_and_write(patcher, 0x0020819E, orig_load, tramp_load, "newgame_menu load_gamestate_hook")
    return {"save_hook_va": hex(save_hook_va), "load_hook_va": hex(load_hook_va)}


def apply_newgame_menu(ctx) -> Dict[str, Any]:
    """
    Install the interactive New Game Mod Setup menu, per-save persistence,
    and warehouse dummy-slot masking.
    """
    patcher = ctx.patcher
    fc = ctx.font_compiler
    assert fc is not None, "newgame_menu requires font_compiler"

    # Determine which mod bits are compiled into this build (so preset ON turns on enabled mods!)
    avail_mask = ctx.config.get("available_mod_mask", MOD_ALL_MASK) & MOD_ALL_MASK
    default_flags = ctx.config.get("default_mod_flags", avail_mask) & avail_mask

    # 1. Cap warehouse UI loops so warehouse[253..254] never show up as dummy items
    wh_info = _cap_warehouse_ui_loops(patcher)

    # 2. Install 17-bit Gold + mod_flags Save/Load hooks
    sl_info = _install_save_load_hooks(patcher)

    # 3. Allocate writable state & menu strings in Work RAM-L tail!
    #    Layout of menu state block (4-byte aligned):
    #      +0: uint32 pending_mod_flags (initialized to default_flags)
    #      +4: uint32 avail_mod_mask    (all bits enabled in this build)
    #      +8: uint8  cursor_idx        (0)
    #      +9..11: padding
    state_va = patcher.alloc_tail(struct.pack(">IIBBBB", default_flags, avail_mask, 0, 0, 0, 0), align=4)
    pending_flags_va = state_va
    cursor_va = state_va + 8

    # Encode menu strings (every string is mutable RAM inside Work RAM-L!)
    enc_start   = fc.encode_prg_str(MENU_STR_START) + b"\x00"
    enc_all_on  = fc.encode_prg_str(MENU_STR_ALL_ON) + b"\x00"
    enc_all_off = fc.encode_prg_str(MENU_STR_ALL_OFF) + b"\x00"
    enc_lbrack    = fc.encode_prg_str(LBRACK)
    enc_rbrack    = fc.encode_prg_str(RBRACK)
    enc_on_glyph  = fc.encode_prg_str(TAG_ON)
    enc_off_glyph = fc.encode_prg_str(TAG_OFF)
    assert len(enc_on_glyph) == 2 and len(enc_off_glyph) == 2, "開/關 must be 2-byte custom TC codes"
    on_u16  = struct.unpack(">H", enc_on_glyph)[0]
    off_u16 = struct.unpack(">H", enc_off_glyph)[0]

    str_start_va   = patcher.alloc_tail(enc_start, align=4)
    str_all_on_va  = patcher.alloc_tail(enc_all_on, align=4)
    str_all_off_va = patcher.alloc_tail(enc_all_off, align=4)

    toggle_str_vas: List[int] = []
    toggle_tag_offs: List[int] = []
    for prefix, bit_idx in MENU_TOGGLE_ROWS:
        enc_pref = fc.encode_prg_str(prefix)
        # Format: "<prefix>【開】\0" -> 2-byte kanji sits right after '【' (len(enc_pref) + 2)!
        init_glyph = enc_on_glyph if (default_flags & (1 << bit_idx)) else enc_off_glyph
        full_bytes = enc_pref + enc_lbrack + init_glyph + enc_rbrack + b"\x00"
        sva = patcher.alloc_tail(full_bytes, align=4)
        toggle_str_vas.append(sva)
        toggle_tag_offs.append(len(enc_pref) + len(enc_lbrack))

    # All 6 rows share the exact same prefix byte length (12 full-width chars = 24 bytes -> tag at +25)!
    assert len(set(toggle_tag_offs)) == 1, f"Toggle row prefix lengths differ: {toggle_tag_offs}"
    tag_byte_off = toggle_tag_offs[0]

    # Null-terminated pointer array for 0x0021B6E8 (9 uint32s = 36 bytes):
    #   [0] = str_start_va
    #   [1] = str_all_on_va (dynamically swapped with str_all_off_va!)
    #   [2..7] = toggle_str_vas[0..5]
    #   [8] = 0 (NULL terminator)
    ptr_arr = [str_start_va, str_all_on_va if default_flags else str_all_off_va] + toggle_str_vas + [0]
    ptr_arr_va = patcher.alloc_tail(struct.pack(f">{len(ptr_arr)}I", *ptr_arr), align=4)

    # 4. Hook INIT_GAMESTATE at 0x0020F1C4..0x0020F1CE (end of warehouse-zero loop) AND
    #    before lifespan init (0x0020F138..0x0020F141) so MOD_FLAGS_VA = pending_mod_flags
    #    is ALREADY live before lifespan init AND survives the warehouse-zero loop!
    #
    #    Wait: look at 0x0020F134..0x0020F143:
    #      0020F134: 420B  jsr @r2        ; LOAD_GAMESTATE(GameState, MSAVE_buf+35)
    #      0020F136: 7523  add #35, r5
    #      0020F138: 60F2  mov.l @r15, r0 ; r0 = arg0 (0 = New Game, nonzero = retry/other)
    #      0020F13A: EB02  mov #2, r11
    #      0020F13C: 2008  tst r0, r0
    #      0020F13E: 8F46  bf/s 0x0020F1CE
    #      0020F140: ED00  mov #0, r13
    #    Notice at 0x0020F1A4..0x0020F1CC it zeroes GameState+34+0..254 in triples (r5 = 255 from 0x0020F28C),
    #    and right at 0x0020F1CE: r13 = 0, r11 = 2!
    #    Let's hook 0x0020F138..0x0020F143 (10B trampoline at 0x0020F138 is 4B-aligned -> 12B -> hits 0x0020F144?
    #    No! 0x0020F138..0x0020F143 is 12 bytes = 6 words! Check 0x0020F142: `mov r14, r0`!)
    #    AND at 0x0020F1CC..0x0020F1D7 (12 bytes): AFTER the zero loop finishes, re-write
    #    MOD_FLAGS_VA = pending_mod_flags (ONLY when @r15 == 0 = New Game)!
    #    Let's check exact bytes at 0x0020F138..0x0020F143 and 0x0020F1CE..0x0020F1D9!
    orig_f138 = struct.pack(">6H", 0x60F2, 0xEB02, 0x2008, 0x8F46, 0xED00, 0x60E3)

    def build_init_gs_pre(a: SH2Asm):
        # Replay 0x0020F138..0x0020F140:
        a.mov_l_ld(15, 0)         # r0 = @r15 (arg0: 0 = New Game)
        a.mov_imm(2, 11)          # r11 = 2
        a.mov_imm(0, 13)          # r13 = 0
        a.tst(0, 0)
        a.bf("not_newgame")
        # New Game: write pending_mod_flags into MOD_FLAGS_VA NOW (before lifespan init @ 0x0020F142!)
        a.mov_l_pc(pending_flags_va, 1)
        a.mov_l_ld(1, 2)          # r2 = pending_mod_flags
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_st(2, 1)          # *(uint8*)MOD_FLAGS_VA = pending_mod_flags
        # Replay 0x0020F142 (`mov r14, r0`) and resume at 0x0020F144
        a.mov_l_pc(0x0020F144, 1)
        a.jmp(1)
        a.mov(14, 0)
        a.label("not_newgame")
        a.mov_l_pc(0x0020F1CE, 1)
        a.jmp(1)
        a.nop()

    init_pre_va = emit_tail_code(patcher, build_init_gs_pre)
    expect_and_write(
        patcher, 0x0020F138, orig_f138,
        make_jump_trampoline(0x0020F138, init_pre_va, reg=0),
        "newgame_menu init_gs_pre_hook",
    )

    # Restore MOD_FLAGS_VA right after the warehouse-zero loop @ 0x0020F1CE!
    # Original 0x0020F1CE..0x0020F1D7 (5 words = 10B; 0x0020F1CE mod 4 == 2 -> 10B trampoline!):
    #   0020F1CE: 6AD3  mov r13, r10
    #   0020F1D0: D934  mov.l @(0x0020F2A4), r9  ; =0x002083E4
    #   0020F1D2: 935C  mov.w @(0x0020F28E), r3  ; =0x013E (318)
    #   0020F1D4: D231  mov.l @(0x0020F29C), r2  ; =0x00297678
    #   0020F1D6: 6E22  mov.l @r2, r14
    #   (resume at 0x0020F1D8!)
    orig_f1ce = struct.pack(">5H", 0x6AD3, 0xD934, 0x935C, 0xD231, 0x6E22)

    def build_init_gs_post(a: SH2Asm):
        # If @r15 == 0 (New Game), re-write pending_mod_flags into MOD_FLAGS_VA (which warehouse zero loop cleared!),
        # stamp GOLD_HI_VA = GOLD_HI_MAGIC (0 high bits), and strictly mask GameState+0/+16 to low 16 bits!
        a.mov_l_ld(15, 0)
        a.tst(0, 0)
        a.bf("skip_restore")
        a.mov_l_pc(pending_flags_va, 1)
        a.mov_l_ld(1, 2)
        a.mov_l_pc(MOD_FLAGS_VA, 1)
        a.mov_b_st(2, 1)
        a.mov_imm(GOLD_HI_MAGIC, 2)
        a.mov_l_pc(GOLD_HI_VA, 1)
        a.mov_b_st(2, 1)
        # Belt-and-suspenders: guarantee New Game gold & gs16 never retain stray bit 16 from MSAVE heap!
        a.mov_l_pc(GAMESTATE_VA, 1)
        a.mov_l_ld(1, 2)
        a.extu_w(2, 2)
        a.mov_l_st(2, 1)
        a.mov_l_ld_disp(16, 1, 2)
        a.extu_w(2, 2)
        a.mov_l_st_disp(2, 16, 1)
        a.label("skip_restore")
        # Replay 0x0020F1CE..0x0020F1D6:
        a.mov(13, 10)
        a.mov_l_pc(0x002083E4, 9)
        a.mov_w_pc(0x013E, 3)
        a.mov_l_pc(0x00297678, 2)
        a.mov_l_ld(2, 14)
        a.mov_l_pc(0x0020F1D8, 1)
        a.jmp(1)
        a.nop()

    init_post_va = emit_tail_code(patcher, build_init_gs_post)
    expect_and_write(
        patcher, 0x0020F1CE, orig_f1ce,
        make_jump_trampoline(0x0020F1CE, init_post_va, reg=0),
        "newgame_menu init_gs_post_hook",
    )

    # 5. Assemble the interactive New Game Mod Setup Menu Handler (replaces 0x0027F7B0[0])!
    #    Registers saved: r8..r14, pr.
    #      r8  = current flags (starts from pending_mod_flags)
    #      r9  = ptr_arr_va
    #      r10 = avail_mask
    #      r11 = cursor_va
    #      r12 = FN_MENU_WIDGET (0x0021B6E8)
    def build_newgame_handler(a: SH2Asm):
        a.push(14); a.push(13); a.push(12); a.push(11); a.push(10); a.push(9); a.push(8)
        a.stsl_pr()

        a.mov_l_pc(pending_flags_va, 14)
        a.mov_l_ld(14, 8)            # r8 = current mod_flags
        a.mov_l_ld_disp(4, 14, 10)   # r10 = avail_mask
        a.mov_l_pc(ptr_arr_va, 9)    # r9 = ptr_arr_va
        a.mov_l_pc(cursor_va, 11)    # r11 = &cursor_byte
        a.mov_imm(0, 0)
        a.mov_b_st(0, 11)            # reset cursor to row 0 ("開始遊戲") on menu open
        a.mov_l_pc(FN_MENU_WIDGET, 12)

        # --- Redraw labels & display native menu loop ---
        a.label("menu_loop")
        # Update row [1] preset label: if r8 != 0 -> ALL_ON, else -> ALL_OFF
        a.tst(8, 8)
        a.bt("preset_is_off")
        a.mov_l_pc(str_all_on_va, 1)
        a.bra("set_preset_ptr")
        a.nop()
        a.label("preset_is_off")
        a.mov_l_pc(str_all_off_va, 1)
        a.label("set_preset_ptr")
        a.mov_l_st_disp(1, 4, 9)     # ptr_arr[1] = r1

        # Update toggle tags [開]/[關] for rows [2..7] (bits 0..5)
        a.mov_imm(0, 4)              # r4 = bit_idx (0..5)
        a.mov_imm(1, 5)              # r5 = bit_mask (1 << bit_idx)
        a.mov_w_pc(on_u16, 6)        # r6 = 2-byte TC code for 開
        a.mov_w_pc(off_u16, 7)       # r7 = 2-byte TC code for 關
        a.label("tag_loop")
        a.mov(4, 0)
        a.add_imm(2, 0)              # row = bit_idx + 2
        a.shll2(0)                   # offset in ptr_arr
        a.mov_l_ld_r0(9, 2)          # r2 = ptr_arr[bit_idx + 2] (string VA)
        a.add_imm(tag_byte_off, 2)   # r2 -> 2-byte kanji inside "[開]"
        a.mov(8, 3)
        a.tst(5, 3)                  # T = ((r8 & bit_mask) == 0)
        a.bt("tag_off")
        a.mov(6, 3)                  # r3 = on_u16
        a.bra("tag_write")
        a.nop()
        a.label("tag_off")
        a.mov(7, 3)                  # r3 = off_u16
        a.label("tag_write")
        # Write high byte then low byte (big-endian) safely regardless of byte alignment!
        a.mov(3, 0)
        a.shlr8(0)
        a.mov_b_st(0, 2)             # tag[0] = hi
        a.mov(3, 0)
        a.mov_b_st_disp_r0(1, 2)     # tag[1] = lo
        a.shll(5)                    # bit_mask <<= 1
        a.add_imm(1, 4)              # bit_idx++
        a.mov(4, 0)
        a.cmp_eq_imm(6)
        a.bf("tag_loop")

        # Call native Saturn menu widget:
        #   0x0021B6E8(r4=x_col=4, r5=y_px=32, r6=ptr_arr_va, r7=max_rows=8,
        #              sp+0=0, sp+4=0, sp+8=0, sp+12=cursor_va)
        a.mov_imm(0, 0)
        a.push(11)                   # sp+12: &cursor_byte
        a.push(0)                    # sp+8 : 0
        a.push(0)                    # sp+4 : 0
        a.push(0)                    # sp+0 : 0
        a.mov_imm(5, 4)              # r4 = x_col = 5 (40 px from left, centered on 320px screen!)
        a.mov_imm(32, 5)             # r5 = y_px  = 32
        a.mov(9, 6)                  # r6 = ptr_arr_va
        a.jsr(12)                    # call 0x0021B6E8
        a.mov_imm(8, 7)              # delay slot: r7 = 8 rows
        a.add_imm(16, 15)            # pop 4 stack args

        a.extu_b(0, 13)              # r13 = selection (0..7 or 0xFF)
        a.mov_w_pc(0x00FF, 1)
        a.cmp_eq(1, 13)
        a.bt("cancel_return")

        # Selection 0: 開始遊戲!
        a.tst(13, 13)
        a.bt("start_game")

        # Selection 1: 一鍵預設 (if r8 != 0 -> r8 = 0, else r8 = avail_mask)
        a.mov(13, 0)
        a.cmp_eq_imm(1)
        a.bf("toggle_single")
        a.tst(8, 8)
        a.bt("set_all_on")
        a.bra("menu_loop")
        a.mov_imm(0, 8)              # delay slot: r8 = 0 (all OFF)
        a.label("set_all_on")
        a.bra("menu_loop")
        a.mov(10, 8)                 # delay slot: r8 = avail_mask (all ON)

        # Selection 2..7: flip bit (r13 - 2) masked by avail_mask
        a.label("toggle_single")
        a.mov(13, 2)
        a.add_imm(-2, 2)             # bit_idx = sel - 2 (0..5)
        a.mov_imm(1, 3)              # r3 = 1
        a.label("shift_bit")
        a.tst(2, 2)
        a.bt("shift_done")
        a.shll(3)
        a.bra("shift_bit")
        a.add_imm(-1, 2)             # delay slot
        a.label("shift_done")
        a.and_(10, 3)                # only flip bits compiled into this build
        a.bra("menu_loop")
        a.xor(3, 8)                  # delay slot: r8 ^= bit

        # Commit pending_mod_flags & call original New Game (0x0020F42C)!
        a.label("start_game")
        a.mov_l_st(8, 14)            # *pending_flags_va = r8
        a.mov_l_pc(FN_NEW_GAME, 3)
        a.jsr(3)
        a.nop()
        a.bra("epilogue")            # r0 = return value of FN_NEW_GAME (0 = start game!)
        a.nop()

        # Cancel (B button): save current toggles & return 0x0000FFFF to Title Menu!
        a.label("cancel_return")
        a.mov_l_st(8, 14)
        a.mov_l_pc(0x0000FFFF, 0)

        a.label("epilogue")
        a.ldsl_pr()
        a.pop(8); a.pop(9); a.pop(10); a.pop(11); a.pop(12); a.pop(13); a.pop(14)
        a.rts()
        a.nop()

    handler_va = emit_tail_code(patcher, build_newgame_handler)

    # Patch Title Menu dispatch slot 0 (0x0027F7B0): 0x0020F42C -> handler_va!
    expect_and_write(
        patcher, TITLE_DISPATCH_0,
        struct.pack(">I", FN_NEW_GAME),
        struct.pack(">I", handler_va),
        "newgame_menu title_dispatch_0",
    )

    info = {
        "handler_va": hex(handler_va),
        "state_va": hex(state_va),
        "ptr_arr_va": hex(ptr_arr_va),
        "init_pre_va": hex(init_pre_va),
        "init_post_va": hex(init_post_va),
        "avail_mask": hex(avail_mask),
        "default_flags": hex(default_flags),
        "save_load": sl_info,
        "wh_caps": wh_info,
    }
    print(f"  [newgame_menu] PASS handler={hex(handler_va)} avail={hex(avail_mask)} default={hex(default_flags)}")
    return info

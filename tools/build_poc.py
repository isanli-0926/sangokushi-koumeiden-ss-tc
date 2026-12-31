#!/usr/bin/env python3
"""
Phase 0 Minimal Closed-Loop PoC Builder for Sega Saturn《三国志孔明传》(T-7629G).

Uses Hybrid Mode:
  - Bank 0: keeps original AP_MAIN.PRG 2,172 JP glyphs intact (untranslated UI stays readable).
  - Bank 1: injects exact 1:1 HYPixelXingKai15pxU.ttf Traditional Chinese glyphs into Work RAM-L tail.
  - Patches opening choice + Chapter 1 / Act 1 banner + opening prologue in SNR0M.E2 Block 0 (in-place
    with zero offset drift) + key menu labels in AP_MAIN.PRG.
  - Outputs dist/Koumeiden_TC_PoC.cue + (Track 1).bin + (Track 2).bin.
"""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_builder import FontCompiler, ORIG_PRG
from iso_tool import rebuild_disc
from sh2_patcher import APMainPatcher, PRG_BASE

ROOT = Path(__file__).resolve().parent.parent
ORIG_CORE = ROOT / "build/orig_core"
DIST_DIR = ROOT / "dist"


def patch_inplace(buf: bytearray, off: int, orig_len: int, new_bytes: bytes, label: str):
    if len(new_bytes) > orig_len:
        raise ValueError(
            f"[{label}] encoded length {len(new_bytes)} exceeds in-place slot {orig_len}!"
        )
    buf[off : off + len(new_bytes)] = new_bytes
    # Null-pad remainder so string terminates cleanly and keeps exact original block offsets
    for i in range(len(new_bytes), orig_len):
        buf[off + i] = 0x00


def main():
    orig_prg = ORIG_PRG.read_bytes()
    orig_snr0m = (ORIG_CORE / "SNR/SNR0M.E2").read_bytes()

    # 1. Define Phase 0 PoC Traditional Chinese strings
    # SNR0M.E2 Block 0 offsets (relative to block 0 start @ file offset 6):
    #   0x0000 (len 41): '一．プロローグを見る。\r\n二．プロローグを見ない。'
    #   0x002a (len 19): '一章一幕　孔明の出廬'
    #   0x003e (len 16): '第一章　三國鼎立'
    #   0x004f (len 17): '第一幕　孔明の出廬'
    #   0x0061 (len 235): Prologue page 1
    #   0x014d (len 224): Prologue page 2
    #   0x022e (len 19): '一章一幕　孔明の出廬'
    #   0x0242 (len 16): '献帝所在地　許昌'
    #   0x0253 (len 10): '許昌　宮殿'
    #   0x0260 (len 107): Cao Cao first palace line
    snr0_patches = [
        (0x0000, 41, "一．觀看序幕。\r\n二．跳過序幕。"),
        (0x002A, 19, "一章一幕　孔明出廬"),
        (0x003E, 16, "第一章　三國鼎立"),
        (0x004F, 17, "第一幕　孔明出廬"),
        (
            0x0061,
            235,
            "　\r\n"
            "　時值二世紀末……「黃巾之亂」「董卓\r\n"
            "之亂」戰亂頻仍，漢室威信急速墜落，\r\n"
            "天下自此進入群雄割據的亂世。\r\n"
            "　\r\n"
            "　群雄之一的曹操挾持天子獻帝，迅速\r\n"
            "擴張勢力，並於建安五年（西元二百年）\r\n"
            "官渡之戰擊破河北霸主袁紹。",
        ),
        (
            0x014D,
            224,
            "　\r\n"
            "　其後曹操耗時七年平定河北，隨即將\r\n"
            "目光轉向南方荊州。其宿敵劉備當時正\r\n"
            "依附荊州牧劉表，駐守新野。\r\n"
            "　\r\n"
            "　曹操派大將曹仁討伐劉備，卻在新任\r\n"
            "軍師徐庶的神算鬼謀之前慘遭大敗。",
        ),
        (0x022E, 19, "一章一幕　孔明出廬"),
        (0x0242, 16, "獻帝所在　許昌"),
        (0x0253, 10, "許昌　宮殿"),
        (
            0x0260,
            107,
            "「新野劉備，實乃對朝廷\n"
            "　舉起叛旗的逆賊。\n"
            "「日前竟敢襲擊臣派出的\n"
            "　曹仁部隊，日益猖狂。",
        ),
    ]

    # AP_MAIN.PRG in-place menu string patches (file_off, orig_len, tc_text)
    prg_patches = [
        (0x061EB8, 8, "結束遊戲"),
        (0x061EC4, 8, "讀取進度"),
        (0x061ED0, 8, "儲存進度"),
        (0x061EDC, 8, "武將情報"),
        (0x061EE8, 4, "裝備"),
        (0x061EF0, 4, "倉庫"),
        (0x0633D4, 4, "初級"),
        (0x0633DC, 4, "中級"),
        (0x0633E4, 4, "上級"),
        (0x0633EC, 8, "結束遊戲"),
        (0x0633F8, 8, "讀取進度"),
        (0x063404, 8, " 全撤退 "),
        (0x063410, 8, "結束回合"),
        (0x06341C, 8, "未行動隊"),
        (0x063428, 8, "我軍一覽"),
        (0x063434, 8, "我軍武將"),
        (0x063440, 8, "敵軍一覽"),
        (0x06344C, 8, "敵軍武將"),
        (0x063458, 8, "戰場縮圖"),
        (0x063464, 8, "勝利條件"),
        (0x06493C, 24, "儲存《三國志孔明傳》進度"),
        (0x064974, 24, "    《三國志孔明傳》    "),
    ]

    # 2. Collect all Traditional Chinese chars & compile Hybrid PoC Bank 1 font
    all_text = "".join(t for _, _, t in snr0_patches) + "".join(t for _, _, t in prg_patches)
    fc = FontCompiler()
    b0, b1, cmap = fc.build_hybrid_poc(all_text)
    assert not fc.missing, f"Missing glyphs in PoC: {fc.missing}"
    print(f"PoC font compiled: {len(b1)} TC glyphs in Bank 1 (fallbacks={fc.fallbacks})")
    fc.save_charmap(ROOT / "build/poc_charmap.json")

    # 3. Patch AP_MAIN.PRG
    patcher = APMainPatcher(orig_prg)
    info = patcher.install_fonts(b0, b1)
    for foff, olen, txt in prg_patches:
        enc = fc.encode_prg_str(txt)
        patch_inplace(patcher.buf, foff, olen, enc, f"PRG@0x{foff:06x}")
    patched_prg = patcher.get_bytes()
    print(f"Patched AP_MAIN.PRG: {len(patched_prg):,} bytes | {info}")

    # 4. Patch SNR0M.E2 Block 0 in-place
    fo = struct.unpack("<H", orig_snr0m[:2])[0]
    assert fo == 6, f"Expected SNR0M header 6 bytes, got {fo}"
    snr_buf = bytearray(orig_snr0m)
    for boff, olen, txt in snr0_patches:
        enc = fc.encode_snr_str(txt)
        print(f"  SNR0M blk0+0x{boff:04x}: {len(enc):3d}/{olen:3d} B -> {txt[:24]!r}")
        patch_inplace(snr_buf, fo + boff, olen, enc, f"SNR0M+0x{boff:04x}")

    # 5. Rebuild complete Mode 1 BIN/CUE image
    cue, t1, t2, manifest = rebuild_disc(
        overrides={
            "AP_MAIN.PRG": patched_prg,
            "SNR/SNR0M.E2": bytes(snr_buf),
        },
        out_dir=DIST_DIR,
        base_name="Koumeiden_TC_PoC",
    )
    print(f"\nPhase 0 PoC disc built successfully!")
    print(f"  CUE: {cue}")
    print(f"  Manifest: {manifest}")


if __name__ == "__main__":
    main()

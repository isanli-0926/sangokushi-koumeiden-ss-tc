#!/usr/bin/env python3
"""
Reproducible graphic patcher for Sega Saturn《三國志孔明傳》(T-7629G V1.000) GRP/NL.BIN:
  - Entry 3  (0x00000C, 320x240 8bpp): Title Screen — adds localization credit
                                       "isan 2026-12-31" centered beneath MADE IN JAPAN.
  - Entry 15 (0x0448FC, 320x240 4bpp): Title CONFIG Screen (blue marble, 10 rows) —
                                       cleanly inpaints Japanese labels and renders crisp
                                       WenQuanYi 15px Traditional Chinese at exact cursor X/Y.
  - Entry 16 (0x04DF1C, 320x240 4bpp): In-Game Camp CONFIG Screen (green marble, 9 rows) —
                                       cleanly inpaints Japanese labels and renders crisp
                                       WenQuanYi 15px Traditional Chinese at exact cursor X/Y.

All 3 images are uncompressed raw pixel buffers; output GRP/NL.BIN keeps 100% identical byte size (357,700 B).
"""

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_builder import DEFAULT_TTF, HanyiPixelTTF

ROOT = Path(__file__).resolve().parent.parent
ORIG_NL = ROOT / "build/orig_core/GRP/NL.BIN"

# Verified byte offsets inside GRP/NL.BIN (from AP_MAIN.PRG table @ 0x081F8C)
OFF_TITLE = 0x00000C       # 77,312 B = 512B pal + 320x240 8bpp
OFF_PRESS_START = 0x027734 #  3,232 B =  32B pal +  80x80  4bpp (uses AP_MAIN CLUT @ 0x07B508)
OFF_CFG_BLUE = 0x0448FC    # 38,432 B =  32B pal + 320x240 4bpp (Title CONFIG)
OFF_CFG_GREEN = 0x04DF1C   # 38,432 B =  32B pal + 320x240 4bpp (In-Game Camp CONFIG)

# Compact 10x10 Songti glyphs for Title credit prefix "漢化" (Option 3: italic muted silver)
CREDIT_CJK_10 = {
    "漢": [
        0b0100100100, 0b0011111110, 0b1000100100, 0b0101111110, 0b0001010010,
        0b0101111110, 0b1000010000, 0b0101111110, 0b0100101000, 0b0101000110,
    ],
    "化": [
        0b0010010000, 0b0010010010, 0b0100010100, 0b0100011000, 0b1100110000,
        0b0101010000, 0b0100010001, 0b0100010001, 0b0100010001, 0b0100001110,
    ],
}

# Sleek proportional slim 7px font for Option 3 italic silver Title credit ("漢化：isan 2026-12-31")
SLIM_CREDIT_FONT = {
    'i': (2, [0x2, 0x0, 0x2, 0x2, 0x2, 0x2, 0x2]),
    's': (4, [0x0, 0x0, 0x7, 0x8, 0x6, 0x1, 0xE]),
    'a': (4, [0x0, 0x0, 0x6, 0x1, 0x7, 0x9, 0x7]),
    'n': (4, [0x0, 0x0, 0xE, 0x9, 0x9, 0x9, 0x9]),
    '0': (4, [0x6, 0x9, 0x9, 0x9, 0x9, 0x9, 0x6]),
    '1': (3, [0x2, 0x6, 0x2, 0x2, 0x2, 0x2, 0x7]),
    '2': (4, [0x6, 0x9, 0x1, 0x2, 0x4, 0x8, 0xF]),
    '3': (4, [0xE, 0x1, 0x1, 0x6, 0x1, 0x1, 0xE]),
    '4': (4, [0x2, 0x6, 0xA, 0xA, 0xF, 0x2, 0x2]),
    '5': (4, [0xF, 0x8, 0xE, 0x1, 0x1, 0x9, 0x6]),
    '6': (4, [0x6, 0x8, 0xE, 0x9, 0x9, 0x9, 0x6]),
    '7': (4, [0xF, 0x1, 0x2, 0x2, 0x4, 0x4, 0x4]),
    '8': (4, [0x6, 0x9, 0x9, 0x6, 0x9, 0x9, 0x6]),
    '9': (4, [0x6, 0x9, 0x9, 0x7, 0x1, 0x2, 0xC]),
    '-': (3, [0x0, 0x0, 0x0, 0x7, 0x0, 0x0, 0x0]),
    ':': (2, [0x0, 0x0, 0x2, 0x0, 0x0, 0x2, 0x0]),
    ' ': (3, [0x0] * 7),
}

# Crisp 5x8 uppercase pixel font for PRESS START sub-label
CREDIT_FONT_5X8 = {
    'i': [0b00100, 0b00000, 0b01100, 0b00100, 0b00100, 0b00100, 0b01110, 0b00000],
    's': [0b00000, 0b00000, 0b01110, 0b10000, 0b01110, 0b00001, 0b11110, 0b00000],
    'a': [0b00000, 0b00000, 0b01110, 0b00001, 0b01111, 0b10001, 0b01111, 0b00000],
    'n': [0b00000, 0b00000, 0b10110, 0b11001, 0b10001, 0b10001, 0b10001, 0b00000],
    'P': [0b11110, 0b10001, 0b10001, 0b11110, 0b10000, 0b10000, 0b10000, 0b00000],
    'R': [0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001, 0b00000],
    'E': [0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111, 0b00000],
    'S': [0b01111, 0b10000, 0b10000, 0b01110, 0b00001, 0b00001, 0b11110, 0b00000],
    'T': [0b11111, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00000],
    'A': [0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001, 0b00000],
    '0': [0b01110, 0b10001, 0b10011, 0b10101, 0b11001, 0b10001, 0b01110, 0b00000],
    '1': [0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110, 0b00000],
    '2': [0b01110, 0b10001, 0b00001, 0b00110, 0b01000, 0b10000, 0b11111, 0b00000],
    '3': [0b11110, 0b00001, 0b00001, 0b01110, 0b00001, 0b00001, 0b11110, 0b00000],
    '4': [0b00010, 0b00110, 0b01010, 0b10010, 0b11111, 0b00010, 0b00010, 0b00000],
    '5': [0b11111, 0b10000, 0b11110, 0b00001, 0b00001, 0b10001, 0b01110, 0b00000],
    '6': [0b00110, 0b01000, 0b10000, 0b11110, 0b10001, 0b10001, 0b01110, 0b00000],
    '7': [0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000, 0b00000],
    '8': [0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110, 0b00000],
    '9': [0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b01100, 0b00000],
    '-': [0b00000, 0b00000, 0b00000, 0b11110, 0b00000, 0b00000, 0b00000, 0b00000],
    ':': [0b00000, 0b00000, 0b01100, 0b01100, 0b00000, 0b01100, 0b01100, 0b00000],
    ' ': [0b00000] * 8,
}


def inpaint_4bpp_text(pix: list, is_title_blue: bool, w: int = 320, h: int = 240) -> list:
    """
    Erase all text, drop-shadow, and soft halo fringe pixels (indices 0..3 dilated by 3px,
    plus dark blue shadow-fringe index 14 on green marble / index 12,14 adjacent to text)
    by copying organic marble texture pixels from clean non-text background areas.
    """
    out = list(pix)
    core = [p <= 3 for p in pix]
    # Dilate text mask by 3px in every direction to remove 100% of soft dark drop-shadow halos!
    dirty = list(core)
    for y in range(h):
        for x in range(w):
            if not core[y * w + x]:
                continue
            for dy in range(-3, 4):
                ny = y + dy
                if 0 <= ny < h:
                    base = ny * w
                    for dx in range(-3, 4):
                        nx = x + dx
                        if 0 <= nx < w:
                            dirty[base + nx] = True
    # On green marble (nl_16), idx 14 is pure dark-blue shadow fringe RGB(24,24,49) — erase all of it!
    if not is_title_blue:
        for i, p in enumerate(pix):
            if p == 14:
                dirty[i] = True

    # Copy organic marble texture from clean vertical/diagonal offsets (preserving natural marble grain!)
    offsets = []
    for d in (12, -12, 16, -16, 20, -20, 24, -24, 28, -28):
        offsets.append((0, d))
        offsets.append((d, 0))
        offsets.append((d, d))
        offsets.append((-d, d))

    for y in range(h):
        for x in range(w):
            i = y * w + x
            if not dirty[i]:
                continue
            found = None
            for dx, dy in offsets:
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and not dirty[ny * w + nx]:
                    found = pix[ny * w + nx]
                    break
            if found is None:
                for rad in range(1, 64):
                    for dx, dy in ((0, -rad), (0, rad), (-rad, 0), (rad, 0)):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < w and 0 <= ny < h and not dirty[ny * w + nx]:
                            found = pix[ny * w + nx]
                            break
                    if found is not None:
                        break
            out[i] = found if found is not None else 5
    return out


def draw_cjk_4bpp(pix: list, font: HanyiPixelTTF, x: int, y: int, text: str, fg_idx: int, pitch_x: int = 15, w: int = 320, h: int = 240):
    """Draw 1:1 WenQuanYi 15px glyph string into 4bpp pixel array with Saturn (+1,+1) shadow (idx 1)."""
    cx = x
    for ch in text:
        if ch in (" ", "　"):
            cx += pitch_x // 2 if ch == " " else pitch_x
            continue
        b = font.get_glyph_bytes(ch)
        if not b:
            cx += pitch_x
            continue
        rows = struct.unpack(">16H", b)
        # Draw crisp drop shadow (idx 1) at (+1,+1) and (+1,0) matching original CONFIG legibility
        for r in range(16):
            bits = rows[r]
            if not bits:
                continue
            for c in range(16):
                if bits & (0x8000 >> c):
                    for sx, sy in ((cx + c + 1, y + r + 1), (cx + c + 1, y + r)):
                        if 0 <= sx < w and 0 <= sy < h:
                            pix[sy * w + sx] = 1
        # Draw foreground (fg_idx: 2=gold, 3=off-white)
        for r in range(16):
            bits = rows[r]
            if not bits:
                continue
            for c in range(16):
                if bits & (0x8000 >> c):
                    px, py = cx + c, y + r
                    if 0 <= px < w and 0 <= py < h:
                        pix[py * w + px] = fg_idx
        cx += pitch_x


def patch_config_4bpp(blob: bytes, font: HanyiPixelTTF, is_title_blue: bool) -> bytes:
    """Repaint either nl_15 (Title CONFIG, blue) or nl_16 (Camp CONFIG, green) in Traditional Chinese."""
    pal = blob[:32]
    pix = []
    for byte in blob[32:]:
        pix.append(byte >> 4)
        pix.append(byte & 0xF)

    pix = inpaint_4bpp_text(pix, is_title_blue)

    if is_title_blue:
        # Exact original Y baselines & cursor-aligned X starts from nl_15 measurement:
        rows_spec = [
            # (y, [(x, fg_idx, text), ...])
            (17,  [(33, 2, "難易度"),   (120, 3, "初級"), (185, 3, "中級"), (248, 3, "上級")]),
            (38,  [(40, 2, "音效"),     (122, 3, "立體聲"), (217, 3, "單聲道")]),
            (60,  [(40, 2, "指令"),     (121, 3, "方向鍵"), (217, 3, "橫排")]),
            (82,  [(40, 2, "字幕"),     (123, 3, "顯示"), (218, 3, "關閉")]),
            (105, [(40, 2, "動畫"),     (121, 3, "通常"), (185, 3, "簡易"), (249, 3, "關閉")]),
            (126, [(25, 2, "戰鬥資訊"), (122, 3, "顯示"), (217, 3, "不顯示")]),
            (148, [(25, 2, "待機確認"), (122, 3, "開啟"), (219, 3, "關閉")]),
            (170, [(25, 2, "敵方移動"), (122, 3, "觀看"), (217, 3, "略過")]),
            (192, [(26, 2, "窗色"), (64, 2, "我軍"),
                   (121, 3, "紅"), (160, 3, "藍"), (201, 3, "綠"), (241, 3, "紫"), (280, 3, "黑")]),
            (208, [(64, 2, "敵軍"),
                   (121, 3, "紅"), (160, 3, "藍"), (201, 3, "綠"), (241, 3, "紫"), (281, 3, "黑")]),
        ]
    else:
        # Exact original Y baselines & cursor-aligned X starts from nl_16 measurement (Camp CONFIG, green):
        rows_spec = [
            (16,  [(40, 2, "音效"),     (122, 3, "立體聲"), (217, 3, "單聲道")]),
            (40,  [(40, 2, "指令"),     (121, 3, "方向鍵"), (217, 3, "橫排")]),
            (64,  [(40, 2, "字幕"),     (123, 3, "顯示"), (218, 3, "關閉")]),
            (89,  [(40, 2, "動畫"),     (121, 3, "通常"), (185, 3, "簡易"), (249, 3, "關閉")]),
            (112, [(25, 2, "戰鬥資訊"), (122, 3, "顯示"), (217, 3, "不顯示")]),
            (136, [(25, 2, "待機確認"), (122, 3, "開啟"), (219, 3, "關閉")]),
            (160, [(25, 2, "敵方移動"), (122, 3, "觀看"), (217, 3, "略過")]),
            (184, [(26, 2, "窗色"), (64, 2, "我軍"),
                   (121, 3, "紅"), (160, 3, "藍"), (201, 3, "綠"), (241, 3, "紫"), (280, 3, "黑")]),
            (208, [(64, 2, "敵軍"),
                   (121, 3, "紅"), (160, 3, "藍"), (201, 3, "綠"), (241, 3, "紫"), (281, 3, "黑")]),
        ]

    for y, items in rows_spec:
        for x, fg, txt in items:
            draw_cjk_4bpp(pix, font, x, y, txt, fg_idx=fg, pitch_x=15)

    # Re-pack 4bpp (2 pixels per byte, high nibble first)
    packed = bytearray(len(pix) // 2)
    for i in range(0, len(pix), 2):
        packed[i // 2] = ((pix[i] & 0xF) << 4) | (pix[i + 1] & 0xF)
    out = pal + bytes(packed)
    assert len(out) == len(blob)
    return out


def patch_press_start_4bpp(blob: bytes, font: HanyiPixelTTF) -> bytes:
    """
    Replace the stretched, neon-fringed 80x80 'PRESS START BUTTON' sprite (Entry 8)
    with a sleek, classic Koei-style Traditional Chinese prompt:
        ─── (imperial gold hairline) ───
             請按開始鍵  (WenQuanYi 15px crisp white + dark shadow)
            PRESS START (5x7 imperial gold + dark shadow)
        ─── (imperial gold hairline) ───
    Runtime VDP1 CLUT (@ AP_MAIN 0x07B508):
      0 = transparent, 2 = charcoal shadow RGB(32,32,32),
      10 = imperial gold RGB(246,180,0), 15 = pure white RGB(246,246,246).
    """
    pal = blob[:32]
    w, h = 80, 80
    pix = [0] * (w * h)
    SH = 2
    GOLD = 10
    WHT = 15

    def set_px(x, y, val):
        if 0 <= x < w and 0 <= y < h:
            pix[y * w + x] = val

    # 1. Subtle imperial-gold ornamental rules with tiny diamond tips (y=26 and y=66)
    for ry in (26, 66):
        # Shadow pass
        for x in range(8, 72):
            set_px(x + 1, ry + 1, SH)
        for dx, dy in ((5, 0), (6, -1), (6, 0), (6, 1), (7, 0), (72, 0), (73, -1), (73, 0), (73, 1), (74, 0)):
            set_px(dx + 1, ry + dy + 1, SH)
        # Gold foreground
        for x in range(8, 72):
            set_px(x, ry, GOLD)
        for dx, dy in ((5, 0), (6, -1), (6, 0), (6, 1), (7, 0), (72, 0), (73, -1), (73, 0), (73, 1), (74, 0)):
            set_px(dx, ry + dy, GOLD)

    # 2. Crisp Traditional Chinese headline: "請按開始鍵" (5 chars x 15px = 75px -> x=3..77, y=33..46)
    cx = 3
    y_cjk = 33
    for ch in "請按開始鍵":
        b = font.get_glyph_bytes(ch)
        rows = struct.unpack(">16H", b)
        for r in range(15):
            bits = rows[r]
            if not bits:
                continue
            for c in range(15):
                if bits & (0x8000 >> c):
                    set_px(cx + c + 1, y_cjk + r + 1, SH)
                    set_px(cx + c + 1, y_cjk + r, SH)
        for r in range(15):
            bits = rows[r]
            if not bits:
                continue
            for c in range(15):
                if bits & (0x8000 >> c):
                    set_px(cx + c, y_cjk + r, WHT)
        cx += 15

    # 3. Clean sleek imperial-gold sub-label: "PRESS START" (11 chars -> 63px wide -> x=8..71, y=53..59)
    sub = "PRESS START"
    adv = [4 if ch == " " else 6 for ch in sub]
    cx = (w - (sum(adv) - 1)) // 2
    y_sub = 53
    for ch, dx in zip(sub, adv):
        bm = CREDIT_FONT_5X8.get(ch, CREDIT_FONT_5X8[" "])
        for r in range(7):
            row = bm[r]
            for c in range(5):
                if row & (1 << (4 - c)):
                    set_px(cx + c + 1, y_sub + r + 1, SH)
        for r in range(7):
            row = bm[r]
            for c in range(5):
                if row & (1 << (4 - c)):
                    set_px(cx + c, y_sub + r, GOLD)
        cx += dx

    packed = bytearray(len(pix) // 2)
    for i in range(0, len(pix), 2):
        packed[i // 2] = ((pix[i] & 0xF) << 4) | (pix[i + 1] & 0xF)
    out = pal + bytes(packed)
    assert len(out) == len(blob)
    return out


def patch_title_credit_8bpp(blob: bytes, credit: str = "漢化：isan 2026-12-31") -> bytes:
    """
    Stamp Option 3 sleek italic muted-silver credit ("漢化：isan 2026-12-31") onto
    Title Screen (nl_03, 320x240 8bpp) centered at x=252, y_base=234 directly beneath
    'MADE IN JAPAN' (keeping all 3 original KOEI copyright lines 100% untouched).
    Uses existing Title Screen palette indices: 63 (muted copyright silver RGB 189,197,213)
    and 252 (deep shadow RGB 8,16,32) so palette stays 100% untouched!
    """
    pal = blob[:512]
    pix = bytearray(blob[512:])
    w, h = 320, 240
    FG = 63    # RGB(189, 197, 213) - matches muted ©1997 KOEI copyright silver
    SH = 252   # RGB(8, 16, 32)     - matches copyright drop shadow

    items = []
    for ch in credit:
        if ch in CREDIT_CJK_10:
            items.append(("cjk", ch, 11))
        elif ch == "：":
            items.append(("asc", ":", 4))
        else:
            gw = SLIM_CREDIT_FONT.get(ch, SLIM_CREDIT_FONT[" "])[0]
            items.append(("asc", ch, gw + 1))

    total_w = sum(dx for _, _, dx in items) - 1
    x0 = 252 - total_w // 2
    y_base = 234
    y_cjk = y_base - 9   # 10px tall -> y=225..234
    y_asc = y_base - 6   #  7px tall -> y=228..234

    def put(px, py, val):
        if 0 <= px < w and 0 <= py < h:
            pix[py * w + px] = val

    # Two-pass render (shadows first, then italic foreground) so shadows never clip adjacent glyphs
    for pass_i in (0, 1):
        cx = x0
        for kind, ch, dx in items:
            if kind == "cjk":
                for r, bits in enumerate(CREDIT_CJK_10[ch]):
                    slant = 1 if r < 5 else 0
                    for c in range(10):
                        if bits & (1 << (9 - c)):
                            if pass_i == 0:
                                put(cx + c + slant + 1, y_cjk + r + 1, SH)
                            else:
                                put(cx + c + slant, y_cjk + r, FG)
            else:
                gw, rows = SLIM_CREDIT_FONT.get(ch, SLIM_CREDIT_FONT[" "])
                for r, bits in enumerate(rows):
                    slant = 1 if r < 3 else 0
                    for c in range(gw):
                        if bits & (1 << (gw - 1 - c)):
                            if pass_i == 0:
                                put(cx + c + slant + 1, y_asc + r + 1, SH)
                            else:
                                put(cx + c + slant, y_asc + r, FG)
            cx += dx

    out = pal + bytes(pix)
    assert len(out) == len(blob)
    return out


def build_patched_nl(orig_nl_bytes: bytes = None, credit: str = "漢化：isan 2026-12-31") -> bytes:
    """Return complete patched GRP/NL.BIN (357,700 B, bit-exact size)."""
    if orig_nl_bytes is None:
        orig_nl_bytes = ORIG_NL.read_bytes()
    buf = bytearray(orig_nl_bytes)
    font = HanyiPixelTTF(DEFAULT_TTF)

    # 1. Title Screen credit ("漢化：isan 2026-12-31")
    t_orig = bytes(buf[OFF_TITLE : OFF_TITLE + 77312])
    buf[OFF_TITLE : OFF_TITLE + 77312] = patch_title_credit_8bpp(t_orig, credit=credit)

    # 2. Title PRESS START sprite (80x80 4bpp, Entry 8)
    ps_orig = bytes(buf[OFF_PRESS_START : OFF_PRESS_START + 3232])
    buf[OFF_PRESS_START : OFF_PRESS_START + 3232] = patch_press_start_4bpp(ps_orig, font)

    # 3. Title CONFIG (blue marble)
    cb_orig = bytes(buf[OFF_CFG_BLUE : OFF_CFG_BLUE + 38432])
    buf[OFF_CFG_BLUE : OFF_CFG_BLUE + 38432] = patch_config_4bpp(cb_orig, font, is_title_blue=True)

    # 4. In-Game Camp CONFIG (green marble)
    cg_orig = bytes(buf[OFF_CFG_GREEN : OFF_CFG_GREEN + 38432])
    buf[OFF_CFG_GREEN : OFF_CFG_GREEN + 38432] = patch_config_4bpp(cg_orig, font, is_title_blue=False)

    assert len(buf) == len(orig_nl_bytes)
    return bytes(buf)


def _dump_preview(nl_bytes: bytes, out_dir: Path):
    def pal15(b):
        return [((v & 0x1F) * 255 // 31, ((v >> 5) & 0x1F) * 255 // 31, ((v >> 10) & 0x1F) * 255 // 31)
                for v in struct.unpack(f">{len(b)//2}H", b)]

    def write_png(p: Path, w: int, h: int, rgb: bytes):
        def chunk(tag, body):
            return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        raw = bytearray()
        for y in range(h):
            raw.append(0)
            raw.extend(rgb[y*w*3 : (y+1)*w*3])
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))

    def dec8(blob):
        p = pal15(blob[:512])
        out = bytearray(320 * 240 * 3)
        for i, v in enumerate(blob[512:]):
            r, g, b = p[v]
            out[i*3] = r; out[i*3+1] = g; out[i*3+2] = b
        return bytes(out)

    def dec4(blob):
        p = pal15(blob[:32])
        out = bytearray(320 * 240 * 3)
        for i, byte in enumerate(blob[32:]):
            r, g, b = p[byte >> 4]
            out[i*6] = r; out[i*6+1] = g; out[i*6+2] = b
            r, g, b = p[byte & 0xF]
            out[i*6+3] = r; out[i*6+4] = g; out[i*6+5] = b
        return bytes(out)

    out_dir.mkdir(parents=True, exist_ok=True)
    imgs = [
        dec8(nl_bytes[OFF_TITLE : OFF_TITLE + 77312]),
        dec4(nl_bytes[OFF_CFG_BLUE : OFF_CFG_BLUE + 38432]),
        dec4(nl_bytes[OFF_CFG_GREEN : OFF_CFG_GREEN + 38432]),
    ]
    # Compose 3-up horizontal strip at 1x -> 2x
    pad = 8
    gw = 3 * 320 + 4 * pad
    gh = 240 + 2 * pad
    buf = bytearray([20, 22, 28] * (gw * gh))
    for k, irgb in enumerate(imgs):
        ox = pad + k * (320 + pad)
        for y in range(240):
            dst = ((pad + y) * gw + ox) * 3
            buf[dst : dst + 320 * 3] = irgb[y * 320 * 3 : (y + 1) * 320 * 3]
    write_png(out_dir / "patched_nl_preview.png", gw, gh, bytes(buf))
    print(f"Saved preview -> {out_dir / 'patched_nl_preview.png'}")


if __name__ == "__main__":
    patched = build_patched_nl()
    _dump_preview(patched, ROOT / "build/nl_dump")
    print(f"Built patched GRP/NL.BIN: {len(patched):,} B")

#!/usr/bin/env python3
"""
Exact 1:1 native pixel font builder for Sega Saturn《三国志孔明传》(T-7629G V1.000)
using HYPixelXingKai15pxU.ttf (汉仪像素行楷 15px U, 10,357 glyphs) + seamless
fallback to original AP_MAIN.PRG glyphs for any unmapped Koei gaiji.

Encoding scheme (100% compatible with AP_MAIN.PRG's two double-byte checks at
VA 0x00209346 and VA 0x00243622, and SNR*M.E2 decompressor at VA 0x00209A6A):
- Safe 2-byte lead bytes:  0x81..0x9F, 0xE0..0xFC (60 leads; avoids 0xA0..0xDF half-width katakana!)
- Safe 2-byte trail bytes: 0x40..0x7E, 0x80..0xFC (188 trails; avoids 0x00..0x3F control & 0x7F/0xFD..0xFF)
- Total safe 2-byte code space: 60 * 188 = 11,280 codepoints.
- Reserved 1-byte SNR*M.E2 compression range:
    0x829F..0x82F1 (83 slots) -> encoded as single byte 0x20..0x72 in SNR*M.E2!
    0x8141 ('、'), 0x8142 ('。'), 0x8148 ('？'), 0x8149 ('！') -> encoded as single byte 0x73..0x76 in SNR*M.E2!
    0x8140 ('　') -> full-width blank space (always slot 0 in Bank 0 as safe fallback).
"""

import json
import struct
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TTF = ROOT_DIR / "assets/fonts/WenQuanYi_Bitmap_Song_15px.ttf"
ORIG_PRG = ROOT_DIR / "build/orig_core/AP_MAIN.PRG"

# Original Koei gaiji codepoints in AP_MAIN.PRG (0xF0xx are real non-blank glyphs)
KOEI_GAIJI_UNI = {
    0xF041: "昱", 0xF042: "彧", 0xF043: "郃", 0xF044: "蒯",
    0xF049: "詡", 0xF04A: "鄧", 0xF04C: "龐", 0xF04D: "繇",
    0xF04F: "騭", 0xF050: "畯", 0xF051: "闞", 0xF052: "玠",
    0xF054: "邢", 0xF055: "歆", 0xF056: "闓", 0xF057: "禕",
    0xF059: "琬", 0xF05A: "郝", 0xF05B: "琮", 0xF05D: "褚",
    0xF05F: "郿", 0xF061: "琦", 0xF065: "璝", 0xF06F: "釭",
    0xF072: "綝", 0xF073: "諶", 0xF095: "氅", 0xF096: "駙",
    0xF0A2: "洱", 0xF0A3: "巂",
}

# Fixed Shift-JIS codes required by AP_MAIN.PRG at runtime:
#   - 0x8140 ('　'): full-width space (checked at VA 0x00208E50 & Bank 0 slot 0 fallback)
#   - 0x8141/42/48/49 ('、。？！'): SNR*M.E2 1-byte decompressor (0x73..0x76)
#   - 0x824F..0x8258 ('０'..'９'): emitted dynamically by %w formatter (VA 0x0021BF82 / 0x00208B68)
#     for battle turn banners, damage logs, bonus EXP, max stat boosts & floating numbers!
FIXED_CODES = {
    "　": 0x8140,
    "、": 0x8141,
    "。": 0x8142,
    "？": 0x8148,
    "！": 0x8149,
    "０": 0x824F,
    "１": 0x8250,
    "２": 0x8251,
    "３": 0x8252,
    "４": 0x8253,
    "５": 0x8254,
    "６": 0x8255,
    "７": 0x8256,
    "８": 0x8257,
    "９": 0x8258,
}

# SNR*M 1-byte compressed codepoint range (83 slots: 0x20..0x72 -> 0x827F + b)
COMP_START = 0x829F
COMP_COUNT = 83
COMP_CODES = [COMP_START + i for i in range(COMP_COUNT)]

# All safe 2-byte codepoints in ascending order
def generate_safe_codepoints():
    leads = list(range(0x81, 0xA0)) + list(range(0xE0, 0xFD))
    trails = list(range(0x40, 0x7F)) + list(range(0x80, 0xFD))
    out = []
    for hi in leads:
        for lo in trails:
            out.append((hi << 8) | lo)
    return out

SAFE_CODEPOINTS = generate_safe_codepoints()


class HanyiPixelTTF:
    """Pure-Python 1:1 exact grid extractor for square-grid pixel TTFs (WenQuanYi 15px / HYPixelXingKai 15px)."""

    def __init__(self, path: Path = DEFAULT_TTF, pitch=None, x0=None, y_top=None):
        self.d = path.read_bytes()
        ntab = struct.unpack(">H", self.d[4:6])[0]
        self.tabs = {
            self.d[12 + i * 16 : 16 + i * 16].decode("latin1"): struct.unpack(
                ">II", self.d[20 + i * 16 : 28 + i * 16]
            )
            for i in range(ntab)
        }
        ho = self.tabs["head"][0]
        upm = struct.unpack(">H", self.d[ho + 18 : ho + 20])[0]
        if pitch is None:
            if upm == 1800:  # WenQuanYi Bitmap Song 15px (14x14 inside 15x15 grid, pitch=100)
                pitch, x0, y_top = 100, 0, 1300
            elif upm == 1024:  # yzdnn 16px pixel fonts (pitch=64)
                pitch, x0, y_top = 64, 0, 880
            else:  # HYPixelXingKai15pxU.ttf (upm=1000, pitch=59)
                pitch, x0, y_top = 59, 59, 791
        self.pitch = pitch
        self.x0 = x0
        self.y_top = y_top
        self.idx_fmt = struct.unpack(">h", self.d[ho + 50 : ho + 52])[0]
        self.lo = self.tabs["loca"][0]
        self.go = self.tabs["glyf"][0]
        self.cmap = self._parse_cmap()
        self._cache = {}

    def _parse_cmap(self):
        d = self.d
        co = self.tabs["cmap"][0]
        _, nsub = struct.unpack(">HH", d[co : co + 4])
        cmap = {}
        for i in range(nsub):
            pid, eid, off = struct.unpack(">HHI", d[co + 4 + i * 8 : co + 12 + i * 8])
            sub = co + off
            fmt = struct.unpack(">H", d[sub : sub + 2])[0]
            if pid == 3 and eid == 10 and fmt == 12:
                ng = struct.unpack(">I", d[sub + 12 : sub + 16])[0]
                for j in range(ng):
                    sc, ec, sg = struct.unpack(">III", d[sub + 16 + j * 12 : sub + 28 + j * 12])
                    for c in range(sc, ec + 1):
                        cmap[c] = sg + (c - sc)
                return cmap
        for i in range(nsub):
            pid, eid, off = struct.unpack(">HHI", d[co + 4 + i * 8 : co + 12 + i * 8])
            sub = co + off
            fmt = struct.unpack(">H", d[sub : sub + 2])[0]
            if pid == 3 and eid == 1 and fmt == 4:
                seg2 = struct.unpack(">H", d[sub + 6 : sub + 8])[0]
                ns = seg2 // 2
                endc = struct.unpack(f">{ns}H", d[sub + 14 : sub + 14 + seg2])
                startc = struct.unpack(f">{ns}H", d[sub + 16 + seg2 : sub + 16 + 2 * seg2])
                delta = struct.unpack(f">{ns}h", d[sub + 16 + 2 * seg2 : sub + 16 + 3 * seg2])
                roff = struct.unpack(f">{ns}H", d[sub + 16 + 3 * seg2 : sub + 16 + 4 * seg2])
                for s in range(ns):
                    if startc[s] == 0xFFFF:
                        break
                    for c in range(startc[s], endc[s] + 1):
                        if roff[s] == 0:
                            gid = (c + delta[s]) & 0xFFFF
                        else:
                            addr = sub + 16 + 3 * seg2 + s * 2 + roff[s] + (c - startc[s]) * 2
                            gid = struct.unpack(">H", d[addr : addr + 2])[0]
                            if gid:
                                gid = (gid + delta[s]) & 0xFFFF
                        cmap[c] = gid
                return cmap
        return cmap

    def _get_contours(self, gid: int, tx: int = 0, ty: int = 0):
        d = self.d
        if self.idx_fmt == 0:
            o0 = struct.unpack(">H", d[self.lo + gid * 2 : self.lo + gid * 2 + 2])[0] * 2
            o1 = struct.unpack(">H", d[self.lo + (gid + 1) * 2 : self.lo + (gid + 1) * 2 + 2])[0] * 2
        else:
            o0, o1 = struct.unpack(">II", d[self.lo + gid * 4 : self.lo + gid * 4 + 8])
        if o0 == o1:
            return []
        p = self.go + o0
        ncont = struct.unpack(">h", d[p : p + 2])[0]
        p += 10
        if ncont < 0:
            contours = []
            while True:
                flags, cgid = struct.unpack(">HH", d[p : p + 4])
                p += 4
                if flags & 1:
                    a1, a2 = struct.unpack(">hh", d[p : p + 4])
                    p += 4
                else:
                    a1, a2 = struct.unpack(">bb", d[p : p + 2])
                    p += 2
                if flags & 8:
                    p += 2
                elif flags & 64:
                    p += 4
                elif flags & 128:
                    p += 8
                dx = a1 if (flags & 2) else 0
                dy = a2 if (flags & 2) else 0
                contours.extend(self._get_contours(cgid, tx + dx, ty + dy))
                if not (flags & 32):
                    break
            return contours
        ends = struct.unpack(f">{ncont}H", d[p : p + ncont * 2])
        p += ncont * 2
        npts = ends[-1] + 1
        ilen = struct.unpack(">H", d[p : p + 2])[0]
        p += 2 + ilen
        flags = []
        while len(flags) < npts:
            fl = d[p]
            p += 1
            flags.append(fl)
            if fl & 8:
                rep = d[p]
                p += 1
                flags.extend([fl] * rep)
        xs, cur = [], 0
        for fl in flags:
            if fl & 2:
                dx = d[p]
                p += 1
                cur += dx if (fl & 16) else -dx
            elif not (fl & 16):
                cur += struct.unpack(">h", d[p : p + 2])[0]
                p += 2
            xs.append(cur + tx)
        ys, cur = [], 0
        for fl in flags:
            if fl & 4:
                dy = d[p]
                p += 1
                cur += dy if (fl & 32) else -dy
            elif not (fl & 32):
                cur += struct.unpack(">h", d[p : p + 2])[0]
                p += 2
            ys.append(cur + ty)
        contours = []
        start = 0
        for e in ends:
            contours.append(list(zip(xs[start : e + 1], ys[start : e + 1])))
            start = e + 1
        return contours

    def get_glyph_bytes(self, ch: str):
        """Return 32-byte 16x16 1-bpp MSB-first bitmap (row 15 & col 15 blank), or None."""
        if ch in self._cache:
            return self._cache[ch]
        if ch == "　":
            b = b"\x00" * 32
            self._cache[ch] = b
            return b
        gid = self.cmap.get(ord(ch))
        if gid is None or gid == 0:
            self._cache[ch] = None
            return None
        contours = self._get_contours(gid)
        if not contours:
            self._cache[ch] = None
            return None

        min_x = min(x for c in contours for x, _ in c)
        max_x = max(x for c in contours for x, _ in c)
        min_y = min(y for c in contours for _, y in c)
        max_y = max(y for c in contours for _, y in c)
        P = self.pitch

        x_base = self.x0
        if min_x < x_base and max_x <= x_base + 14 * P:
            x_base = min_x

        y_top = self.y_top
        if max_y > y_top and (max_y - min_y) <= 15 * P:
            y_top = max_y
        elif min_y < y_top - 15 * P and (max_y - min_y) <= 15 * P:
            y_top = min_y + 15 * P

        rows = [0] * 16
        for r in range(16):
            cy = y_top - (r + 0.5) * P
            xs_hit = []
            for pts in contours:
                n = len(pts)
                for i in range(n):
                    x1, y1 = pts[i]
                    x2, y2 = pts[(i + 1) % n]
                    if (y1 > cy) != (y2 > cy):
                        xi = x1 + (cy - y1) * (x2 - x1) / (y2 - y1)
                        xs_hit.append(xi)
            if not xs_hit:
                continue
            xs_hit.sort()
            w = 0
            for c in range(16):
                cx = x_base + (c + 0.5) * P
                cnt = 0
                for xi in xs_hit:
                    if xi < cx:
                        cnt += 1
                    else:
                        break
                if cnt & 1:
                    w |= 0x8000 >> c
            rows[r] = w

        # Shift left/up 1px if touching col 15 or row 15 while col 0 / row 0 is free
        if any(w & 1 for w in rows) and not any(w & 0x8000 for w in rows):
            rows = [(w << 1) & 0xFFFF for w in rows]
        if rows[15] and not rows[0]:
            rows = rows[1:] + [0]
        # Strictly clear col 15 & row 15 for Saturn (+1,+1) shadow safety
        rows = [rows[r] & 0xFFFE if r < 15 else 0 for r in range(16)]
        b = struct.pack(">16H", *rows)
        self._cache[ch] = b
        return b


def load_orig_koei_glyphs(prg_path: Path = ORIG_PRG):
    """Load original AP_MAIN.PRG 2172 glyphs -> (code_to_bytes, char_to_bytes)."""
    prg = prg_path.read_bytes()
    codes = struct.unpack(">2172H", prg[0x068970:0x069A68])
    code_to_bytes = {}
    char_to_bytes = {}
    for i, c in enumerate(codes):
        raw = prg[0x069A68 + i * 32 : 0x069A68 + (i + 1) * 32]
        code_to_bytes[c] = raw
        if not any(raw) and c != 0x8140:
            continue
        if c in KOEI_GAIJI_UNI:
            char_to_bytes[KOEI_GAIJI_UNI[c]] = raw
        else:
            try:
                ch = struct.pack(">H", c).decode("cp932")
                if len(ch) == 1 and ch not in char_to_bytes:
                    char_to_bytes[ch] = raw
            except UnicodeDecodeError:
                pass
    return code_to_bytes, char_to_bytes


class FontCompiler:
    """
    Compiles a set of Traditional Chinese characters (plus optional frequency weights
    for SNR*M.E2 1-byte compression) into Saturn Bank 0 / Bank 1 binary tables.
    """

    def __init__(self, ttf_path: Path = DEFAULT_TTF, orig_prg: Path = ORIG_PRG):
        self.hanyi = HanyiPixelTTF(ttf_path)
        self.orig_by_code, self.orig_by_char = load_orig_koei_glyphs(orig_prg)
        self.char_to_code = {}
        self.code_to_char = {}
        self.code_to_bmp = {}
        self.fallbacks = []
        self.missing = []

    def get_bitmap(self, ch: str):
        bmp = self.hanyi.get_glyph_bytes(ch)
        if bmp is not None:
            return bmp, "hanyi"
        if ch in self.orig_by_char:
            return self.orig_by_char[ch], "koei_orig"
        return None, "missing"

    def build_hybrid_poc(self, tc_chars: str):
        """
        Hybrid PoC mode:
        - Bank 0 remains 100% original AP_MAIN.PRG JP font (2,172 glyphs untouched!),
          so all untranslated menus/text stay readable.
        - Bank 1 stores our Traditional Chinese glyphs mapped into UNUSED Shift-JIS
          slots in 0xE040..0xEAFC (avoiding all original JP Shift-JIS codes except
          deliberately reusing 0x8140..0x8149 punct via Bank 0 or Bank 1!).
        Returns (bank0_dict_none, bank1_entries_sorted, char_to_code).
        """
        used_orig = set(self.orig_by_code.keys())
        # Keep FIXED_CODES pointing to Bank 1 too if we want Hanyi punctuation, or map TC chars into 0xE140+
        # Using 0xE140..0xEAFC guarantees zero collision with original JP Kanji (ends 0xEAA4; wait: 0xEB..0xFC is free!)
        # Actually Bank 1 is searched BEFORE Bank 0, AND any code NOT in used_orig has zero interference with JP!
        free_codes = [c for c in SAFE_CODEPOINTS if c not in used_orig and c >= 0x889F and not (0x829F <= c <= 0x82F1)]
        # Prefer 0xEB40..0xF9FC first (completely unused by Shift-JIS Kanji!)
        preferred = [c for c in free_codes if 0xEB40 <= c <= 0xF9FC] + [c for c in free_codes if c < 0xEB40]

        self.char_to_code = dict(FIXED_CODES)
        self.code_to_char = {v: k for k, v in FIXED_CODES.items()}
        self.code_to_bmp = {}
        self.fallbacks = []
        self.missing = []

        # Put Hanyi glyphs for fixed punctuation into Bank 1 so punctuation matches Hanyi style!
        for ch, code in FIXED_CODES.items():
            bmp, src = self.get_bitmap(ch)
            if bmp is not None:
                self.code_to_bmp[code] = bmp

        idx = 0
        for ch in sorted(set(tc_chars)):
            if ord(ch) < 0x80 or ch in self.char_to_code:
                continue
            bmp, src = self.get_bitmap(ch)
            if bmp is None:
                self.missing.append(ch)
                continue
            if src == "koei_orig":
                self.fallbacks.append(ch)
            code = preferred[idx]
            idx += 1
            self.char_to_code[ch] = code
            self.code_to_char[code] = ch
            self.code_to_bmp[code] = bmp

        bank1 = sorted(self.code_to_bmp.items())
        return None, bank1, dict(self.char_to_code)

    def build_full_tc(self, char_freq: Counter, preserve_orig_jp_chars: str = ""):
        """
        Full Traditional Chinese Release Mode:
        - Assigns FIXED_CODES (　、。？！) to 0x8140/41/42/48/49 (matches SNR*M 0x73..0x76!).
        - Assigns the Top-83 most frequent SNR*M characters (excluding FIXED_CODES and ASCII)
          to 0x829F..0x82F1 so they compress to 1 SINGLE BYTE in SNR0M~5M.E2!
        - Assigns all remaining Traditional Chinese characters (plus optional preserved JP
          chars if any untranslated strings remain) to ascending safe 2-byte codes.
        - Splits the sorted glyph table cleanly across:
            Bank 0: up to 2,172 glyphs (reclaimed AP_MAIN.PRG 0x068970..0x07A9E8 = 73,848 B)
            Bank 1: remaining glyphs (Work RAM-L tail 0x002EB400+)
        Returns (bank0_entries_sorted, bank1_entries_sorted, char_to_code).
        """
        self.char_to_code = {}
        self.code_to_char = {}
        self.code_to_bmp = {}
        self.fallbacks = []
        self.missing = []

        # 1. Fixed codes
        for ch, code in FIXED_CODES.items():
            bmp, src = self.get_bitmap(ch)
            if bmp is None:
                bmp = b"\x00" * 32
            self.char_to_code[ch] = code
            self.code_to_char[code] = ch
            self.code_to_bmp[code] = bmp

        # 2. Top-83 frequent characters -> 0x829F..0x82F1 (1-byte SNR*M compression!)
        ranked = [
            ch for ch, _ in char_freq.most_common()
            if ord(ch) >= 0x80 and ch not in self.char_to_code
        ]
        comp_i = 0
        for ch in ranked:
            if comp_i >= COMP_COUNT:
                break
            bmp, src = self.get_bitmap(ch)
            if bmp is None:
                self.missing.append(ch)
                continue
            if src == "koei_orig":
                self.fallbacks.append(ch)
            code = COMP_CODES[comp_i]
            comp_i += 1
            self.char_to_code[ch] = code
            self.code_to_char[code] = ch
            self.code_to_bmp[code] = bmp

        # 3. Remaining characters -> ascending safe codepoints (skipping FIXED_CODES & COMP_CODES)
        reserved = set(FIXED_CODES.values()) | set(COMP_CODES)
        avail = [c for c in SAFE_CODEPOINTS if c not in reserved]
        ai = 0
        all_rest = sorted(
            (set(char_freq.keys()) | set(preserve_orig_jp_chars))
            - set(self.char_to_code.keys())
        )
        for ch in all_rest:
            if ord(ch) < 0x80:
                continue
            bmp, src = self.get_bitmap(ch)
            if bmp is None:
                self.missing.append(ch)
                continue
            if src == "koei_orig":
                self.fallbacks.append(ch)
            code = avail[ai]
            ai += 1
            self.char_to_code[ch] = code
            self.code_to_char[code] = ch
            self.code_to_bmp[code] = bmp

        all_sorted = sorted(self.code_to_bmp.items())
        # Bank 0 fits exactly up to 2,172 glyphs in reclaimed AP_MAIN.PRG slot!
        bank0 = all_sorted[:2172]
        bank1 = all_sorted[2172:]
        return bank0, bank1, dict(self.char_to_code)

    def encode_prg_str(self, text: str) -> bytes:
        """Encode string for AP_MAIN.PRG / DMES.E2 (raw ASCII + 2-byte custom codes)."""
        out = bytearray()
        for ch in text:
            oc = ord(ch)
            if oc < 0x80:
                out.append(oc)
            else:
                code = self.char_to_code.get(ch)
                if code is None:
                    raise KeyError(f"Unmapped char in PRG string: {ch!r} (U+{oc:04X}) in {text!r}")
                out.append((code >> 8) & 0xFF)
                out.append(code & 0xFF)
        return bytes(out)

    def encode_snr_str(self, text: str) -> bytes:
        """
        Encode string for SNR0M~5M.E2 using the exact decompressor rules at VA 0x00209A6A:
          - Control bytes < 0x20 (e.g. '\n' = 0x0A, 0x00..0x1F) pass verbatim
          - 0x8141 ('、') -> 0x73
          - 0x8142 ('。') -> 0x74
          - 0x8148 ('？') -> 0x75
          - 0x8149 ('！') -> 0x76
          - 0x829F..0x82F1 -> single byte (code - 0x827F) in 0x20..0x72!
          - All other 2-byte chars -> 2 bytes (>= 0x80 lead byte, copied verbatim!)
          - Note: ASCII >= 0x20 CANNOT be emitted raw in SNR*M because 0x20..0x72 triggers
            hiragana/1-byte expansion! Convert ASCII digits/letters in SNR*M to full-width!
        """
        out = bytearray()
        punct_1b = {"、": 0x73, "。": 0x74, "？": 0x75, "！": 0x76}
        for ch in text:
            oc = ord(ch)
            if oc < 0x20:
                out.append(oc)
            elif ch in punct_1b:
                out.append(punct_1b[ch])
            else:
                # Map ASCII printable in SNR*M to full-width equivalent if present
                if 0x20 <= oc <= 0x7E:
                    fw = "　" if ch == " " else chr(oc + 0xFEE0)
                    ch_use = fw if fw in self.char_to_code else ch
                else:
                    ch_use = ch
                code = self.char_to_code.get(ch_use)
                if code is None:
                    raise KeyError(f"Unmapped char in SNR*M string: {ch!r} (U+{oc:04X}) in {text!r}")
                if COMP_START <= code < COMP_START + COMP_COUNT:
                    out.append(code - 0x827F)
                else:
                    assert (code >> 8) >= 0x80, f"SNR*M 2-byte lead must be >= 0x80, got 0x{code:04x}"
                    out.append((code >> 8) & 0xFF)
                    out.append(code & 0xFF)
        return bytes(out)

    def save_charmap(self, path: Path):
        data = {
            "total_chars": len(self.char_to_code),
            "fallbacks": self.fallbacks,
            "missing": self.missing,
            "char_to_code": {k: f"0x{v:04X}" for k, v in sorted(self.char_to_code.items(), key=lambda kv: kv[1])},
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    fc = FontCompiler()
    sample = "諸葛亮關羽張飛趙雲劉備曹操司馬懿龐統張郃「平定戰亂，復興漢室！」"
    b0, b1, cmap = fc.build_hybrid_poc(sample)
    print(f"Hybrid PoC self-test: {len(b1)} glyphs in Bank 1, fallbacks={fc.fallbacks}, missing={fc.missing}")
    enc = fc.encode_prg_str("諸葛亮：平定戰亂！")
    print("Encoded sample hex:", enc.hex())

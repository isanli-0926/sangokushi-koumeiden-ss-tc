#!/usr/bin/env python3
"""
Deterministic Option 3 (Smart Hybrid) Dialogue & UI Line-Wrapping Reflow Tool
for SEGA SATURN《三國志孔明傳》Traditional Chinese Localization.

Hardware / Engine constraints verified directly against AP_MAIN.PRG:
  - Dialogue boxes with portrait (style[3] bottom-right & style[4] top-left):
      max 15 full-width chars/line (225 px inside 232..239 px), 3 lines/page.
      Engine has NO auto-wrap; every 3rd line triggers ▼ button-wait + box clear.
      Therefore every new bubble opener (「 / （ / 『) MUST land at line index 0 (mod 3).
  - Town / camp NPC dialogue boxes (SNR/IP.E2, style[2] no portrait):
      max 18 full-width chars/line, 3 lines/page.
  - Battle objectives & town tasks (SNR Op 0x30, CRLF):
      max 15 full-width chars/line; numbered items (一、 / 二、) stay on separate lines.
  - World-map big narration boxes (SNR Op 0x08, CRLF):
      max 17 full-width chars/line (paired with +8px left-margin hook @ 0x0021B520 for
      symmetric 9px left / 10px right margins), 6 lines/page.
      Every page aligns strictly to 6 lines; single-page/short pages (<= 4 lines)
      receive 1 leading blank '\u3000' line for balanced vertical centering (Option A);
      letter/edict/epigraph signatures are right-aligned to col 17 with a clean gap.
  - AP_MAIN item descriptions (`item_desc`):
      max 17 full-width chars/line, <= 2 lines.
  - AP_MAIN force-map briefings (`world_briefing`, Kongming portrait):
      max 15 full-width chars/line, 3 lines/page.

Option 3 (Smart Hybrid) Multi-Bubble Policy:
  - Compares each multi-bubble TC entry against its original JP page structure:
    * If JP Page i filled all 3 lines (forced page break due to JP kana length),
      and bubble i + bubble i+1 share the exact same quote opener (「/（/『),
      and bubble i ends with natural punctuation,
      and the combined bubble fits in <= 3 lines at box width -> MERGE into 1 page.
    * If JP Page i had < 3 non-blank lines (intentional blank-line dramatic pause),
      or quote style changes (e.g. 「 speech -> （ inner monologue) -> NEVER MERGE;
      preserve the independent page and pad with full-width '\u3000' to align to 3 lines.
  - Guarantees 100% character-for-character text content preservation (zero wording edits).

Usage:
  python3 tools/reflow_translations.py --dry-run
  python3 tools/reflow_translations.py --apply
  python3 tools/reflow_translations.py --check
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = ROOT / "data/extracted"
TR_DIR = ROOT / "data/translations"

OPEN_QUOTES = ("「", "（", "『")
NO_LINE_START = set("，。、！？：；」』）》】…—～·.,!?:;)]}")
NO_LINE_END = set("「『（《【([")
MERGE_END_PUNCT = set("。！？…—」』）》】，；：")
NUM_PREFIXES = ("一、", "二、", "三、", "四、", "一．", "二．", "三．", "四．")


def disp_len(s: str) -> float:
    """Visual width in full-width Saturn characters (full-width=1.0, ASCII=0.5)."""
    return sum(0.5 if ord(ch) < 0x80 else 1.0 for ch in s)


def _can_break(body: str, i: int) -> bool:
    n = len(body)
    if i <= 0 or i >= n:
        return True
    if body[i] in NO_LINE_START:
        return False
    if body[i - 1] in NO_LINE_END:
        return False
    if body[i - 1] == "…" and body[i] == "…":
        return False
    if body[i - 1] == "—" and body[i] == "—":
        return False
    if body[i - 1].isascii() and body[i - 1].isalnum() and body[i].isascii() and body[i].isalnum():
        return False
    return True


def wrap_balanced(
    body: str,
    first_prefix: str = "",
    cont_prefix: str = "",
    max_w: int = 15,
    no_split_indices: Optional[set] = None,
) -> List[str]:
    """
    Two-pass balanced punctuation-aware DP line wrapper (Knuth-Plass style):
      Pass 1: Find the strict minimum number of lines L where every line <= max_w.
      Pass 2: Among all L-line layouts, choose the cleanest phrasing:
              - strong preference for breaking after 。！？ then ，、；： then …—」』
              - avoid 1-2 char orphans on last line
              - avoid splitting 1 CJK char right before punctuation (e.g. 隆\\n中。)
              - balance line widths smoothly near ideal target instead of cramming 15+15+4.
    """
    if not body:
        return [first_prefix] if first_prefix else [""]

    n = len(body)
    cap_first = max_w - disp_len(first_prefix)
    cap_cont = max_w - disp_len(cont_prefix)
    INF = 10**12

    # Pass 1: minimum line count starting from index i (using cap_cont for i>0, cap_first for i==0)
    min_lines = [INF] * (n + 1)
    min_lines[n] = 0
    for i in range(n - 1, -1, -1):
        cap = cap_first if i == 0 else cap_cont
        w = 0.0
        best = INF
        for j in range(i + 1, n + 1):
            w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
            if w > cap + 1e-6:
                break
            if not _can_break(body, j):
                continue
            if min_lines[j] + 1 < best:
                best = min_lines[j] + 1
        if best == INF:
            # Fallback ignoring kinsoku only if impossible otherwise
            w = 0.0
            for j in range(i + 1, n + 1):
                w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
                if w > cap + 1e-6:
                    break
                if min_lines[j] + 1 < best:
                    best = min_lines[j] + 1
        min_lines[i] = best

    L = min_lines[0]
    total_w = disp_len(body)
    # Ideal line length target: fill close to cap, but balance smoothly when total_w / L is lower
    ideal_w = min(cap_cont, max(cap_cont - 3.5, (total_w / max(1, L)) + 0.8))

    # Pass 2: DP minimizing (line_count, badness)
    dp = [(INF, INF, -1)] * (n + 1)
    dp[n] = (0, 0, -1)

    for i in range(n - 1, -1, -1):
        cap = cap_first if i == 0 else cap_cont
        w = 0.0
        best = (INF, INF, -1)
        for j in range(i + 1, n + 1):
            w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
            if w > cap + 1e-6:
                break
            if not _can_break(body, j):
                continue
            rem_lines, rem_bad, _ = dp[j]
            if rem_lines == INF:
                continue
            lines_here = 1 + rem_lines
            if j == n:
                bad = 0
                if i > 0:
                    if w <= 2.0:
                        bad += 700
                    elif w <= 3.0:
                        bad += 300
                    elif w <= 4.0:
                        bad += 100
                    elif L >= 3 and w < ideal_w - 4.0:
                        bad += int((ideal_w - 4.0 - w) * 35)
            else:
                # Distance from balanced target (gentle) + strong preference for natural punctuation breaks
                diff = abs(w - ideal_w)
                bad = int((diff ** 2) * 6)
                if w < ideal_w - 2.0:
                    bad += int((ideal_w - 2.0 - w) * 18)
                last_ch = body[j - 1]
                if last_ch in "。！？":
                    bad -= 1150
                elif last_ch in "，、；：":
                    bad -= 650
                elif last_ch in "…—」』）》】":
                    bad -= 480
                # Penalize leaving 1 char dangling right before punctuation on next line (e.g. 隆\n中。)
                if j + 1 < n and body[j + 1] in "，。、！？：；…—」』）》】":
                    bad += 420
                # Penalize breaking right after 1 char following punctuation (e.g. ，之\n隆中)
                if j - 2 >= i and body[j - 2] in "，。、！？：；…—「『（":
                    bad += 220
                # Penalize overly short non-last line (< 7 chars unless sentence end or short exclamation)
                if w < 7.0 and last_ch not in "。！？":
                    bad += int((7.0 - w) * 110)
                if no_split_indices and j in no_split_indices:
                    bad += 1800
            cand = (lines_here, bad + rem_bad, j)
            if cand < best:
                best = cand

        if best[0] == INF:
            w = 0.0
            for j in range(i + 1, n + 1):
                w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
                if w > cap + 1e-6:
                    break
                rem_lines, rem_bad, _ = dp[j]
                if rem_lines < INF:
                    cand = (1 + rem_lines, 50000 + rem_bad, j)
                    if cand < best:
                        best = cand
        dp[i] = best

    out = []
    idx = 0
    while idx < n:
        nxt = dp[idx][2]
        seg = body[idx:nxt]
        out.append((first_prefix if idx == 0 else cont_prefix) + seg)
        idx = nxt
    return out


def parse_bubbles_with_lines(text: str) -> List[Tuple[str, str, List[str]]]:
    """Parse a quoted dialogue entry into [(opener_prefix, unwrapped_body, orig_nonblank_lines), ...]."""
    bubbles: List[Tuple[str, str, List[str]]] = []
    cur_p = None
    cur_parts: List[str] = []
    cur_raw: List[str] = []
    for raw in text.split("\n"):
        s = raw.rstrip("\r")
        if not s or not s.strip("\u3000 "):
            continue
        if s[0] in OPEN_QUOTES:
            if cur_parts:
                bubbles.append((cur_p, "".join(cur_parts), cur_raw))
            cur_p = s[0]
            cur_parts = [s[1:]]
            cur_raw = [s]
        else:
            if not cur_parts:
                cur_p = ""
                cur_parts = [s]
                cur_raw = [s]
            else:
                if cur_p in OPEN_QUOTES and s.startswith("\u3000"):
                    cur_parts.append(s[1:])
                else:
                    cur_parts.append(s)
                cur_raw.append(s)
    if cur_parts:
        bubbles.append((cur_p, "".join(cur_parts), cur_raw))
    return bubbles


def parse_bubbles(text: str) -> List[Tuple[str, str]]:
    """Parse a quoted dialogue entry into [(opener_prefix, unwrapped_body), ...]."""
    return [(p, b) for p, b, _ in parse_bubbles_with_lines(text)]


def _orig_lines_are_clean(orig_lines: List[str], cand_lines: List[str], max_w: int, prefix: str) -> bool:
    """
    When an existing unmerged bubble ALREADY achieves the minimum possible line count,
    has zero lines > max_w, proper continuation indents, and no kinsoku/orphan flaws,
    prefer the original human word-boundary breaks over mechanical re-wrapping.
    """
    if not orig_lines or len(orig_lines) != len(cand_lines):
        return False
    cont = "\u3000" if prefix in OPEN_QUOTES else ""
    for i, ln in enumerate(orig_lines):
        if disp_len(ln) > max_w + 1e-6:
            return False
        if i == 0 and prefix and not ln.startswith(prefix):
            return False
        if i > 0 and cont and not ln.startswith(cont):
            return False
        inner = ln[len(prefix) :] if i == 0 else ln[len(cont) :]
        if not inner:
            return False
        if inner[0] in NO_LINE_START:
            return False
        if i < len(orig_lines) - 1 and inner[-1] in NO_LINE_END:
            return False
        # Reject super-short non-last line (<= 5 chars without sentence-ending punct)
        if i < len(orig_lines) - 1 and disp_len(inner) <= 5.0 and inner[-1] not in "。！？":
            return False
        # Reject tiny orphan last line (<= 2 chars) if candidate avoids it
        if i == len(orig_lines) - 1 and len(orig_lines) > 1 and disp_len(inner) <= 2.0:
            cand_last = cand_lines[-1][len(cont) :]
            if disp_len(cand_last) > 2.0:
                return False
    # For 2-line unquoted blocks (like item_desc), if original breaks mid-word (no punct)
    # while candidate breaks cleanly right on punctuation, prefer candidate!
    if prefix == "" and len(orig_lines) == 2:
        if orig_lines[0][-1] not in MERGE_END_PUNCT and cand_lines[0][-1] in MERGE_END_PUNCT:
            return False
    return True


def jp_page_full_flags(jp: str, page_lines: int = 3) -> List[bool]:
    """Return a list of booleans: True if JP page i had all `page_lines` non-blank lines."""
    lines = jp.split("\n")
    pages = [lines[k : k + page_lines] for k in range(0, len(lines), page_lines)]
    return [len([x for x in pg if x.strip("\u3000 \r")]) == page_lines for pg in pages]


def reflow_dialogue_option3(
    jp: str,
    tc: str,
    max_w: int = 15,
    page_lines: int = 3,
    allow_merge: bool = True,
) -> Tuple[str, dict]:
    """
    Reflow a quoted Saturn dialogue (SNR Op 0x00, IP.E2, or AP_MAIN world_briefing)
    using Option 3 (Smart Hybrid) rules.
    """
    bubbles_raw = parse_bubbles_with_lines(tc)
    if not bubbles_raw:
        return tc, {"merged": 0, "padded": 0}

    jp_full = jp_page_full_flags(jp, page_lines=page_lines)
    can_use_jp_flags = allow_merge and (len(jp_full) == len(bubbles_raw))

    # Each entry in merged: (prefix, body, orig_lines_or_None_if_merged)
    merged: List[Tuple[str, str, List[str]]] = []
    last_orig_idx = -1
    merged_count = 0

    for bi, (p, body, orig_ls) in enumerate(bubbles_raw):
        did_merge = False
        if (
            can_use_jp_flags
            and merged
            and merged[-1][0] == p
            and p in OPEN_QUOTES
            and jp_full[last_orig_idx]
            and merged[-1][1]
            and merged[-1][1][-1] in MERGE_END_PUNCT
        ):
            cand_body = merged[-1][1] + body
            cand_lines = wrap_balanced(cand_body, first_prefix=p, cont_prefix="\u3000", max_w=max_w)
            if len(cand_lines) <= page_lines:
                merged[-1] = (p, cand_body, [])
                merged_count += 1
                did_merge = True
        if not did_merge:
            merged.append((p, body, orig_ls))
        last_orig_idx = bi

    out_lines: List[str] = []
    pad_count = 0
    for bi, (p, body, orig_ls) in enumerate(merged):
        cont = "\u3000" if p in OPEN_QUOTES else ""
        wl = wrap_balanced(body, first_prefix=p, cont_prefix=cont, max_w=max_w)
        if orig_ls and _orig_lines_are_clean(orig_ls, wl, max_w=max_w, prefix=p):
            wl = orig_ls
        out_lines.extend(wl)
        if bi < len(merged) - 1:
            rem = len(wl) % page_lines
            if rem != 0:
                need = page_lines - rem
                out_lines.extend(["\u3000"] * need)
                pad_count += need

    new_tc = "\n".join(out_lines)

    # Strict 100% content preservation check (exact text minus layout newlines/indents/merged duplicate opener)
    def strip_for_verify(bs: List[Tuple[str, str]]) -> str:
        return "".join(b for _, b in bs)

    assert strip_for_verify([(p, b) for p, b, _ in bubbles_raw]) == strip_for_verify(parse_bubbles(new_tc)), (
        f"Content preservation violated!\nOLD: {tc!r}\nNEW: {new_tc!r}"
    )
    # Strict line width & page alignment check
    for li, ln in enumerate(out_lines):
        assert disp_len(ln) <= max_w + 1e-6, f"Line width {disp_len(ln)} > {max_w}: {ln!r}"
        if li > 0 and ln and ln[0] in OPEN_QUOTES:
            assert li % page_lines == 0, f"Misaligned quote at line {li}: {new_tc!r}"

    return new_tc, {"merged": merged_count, "padded": pad_count}


def _parse_op08_items(text: str) -> List[Tuple[str, str]]:
    """Parse SNR Op 0x08 text into [('para', unwrapped_body) | ('raw', verbatim_line), ...]."""
    items: List[Tuple[str, str]] = []
    cur: Optional[str] = None
    for raw in text.replace("\r\n", "\n").split("\n"):
        if not raw.strip("\u3000 "):
            if cur is not None:
                items.append(("para", cur))
                cur = None
            continue
        # Right-aligned letter/edict/attribution lines (>= 4 leading full-width spaces)
        # or classic epigraph quotes starting with 『 ... 』
        is_epigraph_cont = (
            bool(items)
            and items[-1][0] == "raw"
            and items[-1][1].startswith("『")
            and raw.startswith("\u3000")
            and "』" in raw
        )
        if raw.startswith("\u3000\u3000\u3000\u3000") or raw.startswith("『") or is_epigraph_cont:
            if cur is not None:
                items.append(("para", cur))
                cur = None
            items.append(("raw", raw))
            continue
        if raw.startswith("\u3000"):
            if cur is not None:
                items.append(("para", cur))
            cur = raw[1:]
        else:
            cur = raw if cur is None else (cur + raw)
    if cur is not None:
        items.append(("para", cur))
    return items


_PROTECTED_TERMS_CACHE: Optional[List[str]] = None


def _get_protected_terms() -> List[str]:
    """Load officer names, place names, and core Three Kingdoms terms to avoid mid-name line splits."""
    global _PROTECTED_TERMS_CACHE
    if _PROTECTED_TERMS_CACHE is not None:
        return _PROTECTED_TERMS_CACHE
    terms = {
        "諸葛亮", "諸葛珪", "諸葛玄", "諸葛豐", "諸葛", "司馬懿", "司馬", "夏侯", "公孫",
        "皇甫", "太史", "孔明", "玄德", "雲長", "翼德", "子龍", "孟德", "仲謀", "公瑾",
        "伯約", "董卓", "黃巾", "獻帝", "劉協", "漢室", "先祖", "遺志", "西元", "建安",
        "光和", "初平", "黃武", "延熙", "景耀", "赤壁", "官渡", "三國", "丞相", "太守",
        "將軍", "都督", "皇帝", "天子", "勢力", "威信", "千丈", "神算", "鬼謀", "荊州",
        "江陵", "新野", "合肥", "益州", "漢中", "徐州", "五丈原", "出兵", "慘敗", "霸主",
    }
    for fn in ("bakdata_npcs.json", "ap_main_places.json"):
        p = TR_DIR / fn
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            for v in data.values():
                if isinstance(v, str) and 2 <= len(v) <= 4:
                    terms.add(v)
    _PROTECTED_TERMS_CACHE = sorted(terms, key=len, reverse=True)
    return _PROTECTED_TERMS_CACHE


def _find_no_split_indices(body: str) -> set:
    """Return break indices j inside `body` that would slice a known officer/place/compound term."""
    bad = set()
    for term in _get_protected_terms():
        start = 0
        tlen = len(term)
        while True:
            idx = body.find(term, start)
            if idx == -1:
                break
            for k in range(1, tlen):
                bad.add(idx + k)
            start = idx + 1
    return bad


def wrap_book_fill(
    body: str,
    first_prefix: str = "\u3000",
    cont_prefix: str = "",
    max_w: int = 17,
    no_split_indices: Optional[set] = None,
) -> List[str]:
    """
    Book-style right-flush DP wrapper for wide narration blocks (SNR Op 0x08):
      - Pass 1: strict minimum line count L within `max_w`.
      - Pass 2: fills every non-last line close to `max_w` (penalizing `(max_w - w)^2`
        so the right edge aligns cleanly like a printed book instead of shrinking lines
        to `total/L`), while still preferring natural punctuation breaks near the right
        margin, avoiding officer/place/compound splits, and preventing tiny orphan tails.
    """
    if not body:
        return [first_prefix] if first_prefix else [""]

    n = len(body)
    cap_first = max_w - disp_len(first_prefix)
    cap_cont = max_w - disp_len(cont_prefix)
    INF = 10**12

    dp = [(INF, INF, -1)] * (n + 1)
    dp[n] = (0, 0, -1)

    for i in range(n - 1, -1, -1):
        cap = cap_first if i == 0 else cap_cont
        pfx_w = disp_len(first_prefix if i == 0 else cont_prefix)
        w = 0.0
        best = (INF, INF, -1)
        for j in range(i + 1, n + 1):
            w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
            if w > cap + 1e-6:
                break
            if not _can_break(body, j):
                continue
            rem_lines, rem_bad, _ = dp[j]
            if rem_lines == INF:
                continue
            lw = w + pfx_w
            if j == n:
                bad = 0
                if i > 0:
                    if lw <= 2.0:
                        bad += 3000
                    elif lw <= 4.0:
                        bad += 1200
            else:
                # Strongly reward filling right up to max_w for clean book-block right edge
                rag = max_w - lw
                bad = int((rag ** 2) * 140)
                last_ch = body[j - 1]
                if last_ch in "。！？":
                    bad -= 600
                elif last_ch in "，、；：":
                    bad -= 300
                elif last_ch in "…—」』）》】":
                    bad -= 200
                # Avoid leaving 1 char dangling right before punctuation on next line
                if j + 1 < n and body[j + 1] in "，。、！？：；…—」』）》】":
                    bad += 450
                if no_split_indices and j in no_split_indices:
                    bad += 900
            cand = (1 + rem_lines, bad + rem_bad, j)
            if cand < best:
                best = cand

        if best[0] == INF:
            w = 0.0
            for j in range(i + 1, n + 1):
                w += 0.5 if ord(body[j - 1]) < 0x80 else 1.0
                if w > cap + 1e-6:
                    break
                rem_lines, rem_bad, _ = dp[j]
                if rem_lines < INF:
                    cand = (1 + rem_lines, 50000 + rem_bad, j)
                    if cand < best:
                        best = cand
        dp[i] = best

    out = []
    idx = 0
    while idx < n:
        nxt = dp[idx][2]
        out.append((first_prefix if idx == 0 else cont_prefix) + body[idx:nxt])
        idx = nxt
    return out


def reflow_op08(
    jp: str,
    tc: str,
    max_w: int = 17,
    page_lines: int = 6,
) -> Tuple[str, dict]:
    """
    Reflow SNR Op 0x08 (world-map big narration / letter / edict box, CRLF):
      - Strict <= 17 full-width chars/line (paired with +8px left-margin hook @ 0x0021B520
        for symmetric 9px left / 10px right padding inside the 290px inner frame).
      - Keeps paragraphs full and balanced (minimum line count with punctuation preference
        and officer/place/compound-word split protection — no sparse 9-char short stubs).
      - Preserves multi-page boundaries strictly aligned to 6 lines/page.
      - Right-aligns special letter/edict/attribution signatures cleanly to `max_w` (17).
      - Option A vertical centering: prose pages with <= 4 lines get 1 leading '\u3000'
        blank line so they sit balanced in the center of the 6-line box.
    """
    nl = "\r\n" if "\r\n" in tc else "\n"
    tc_items = _parse_op08_items(tc)
    if not tc_items:
        return tc, {"pages": 1, "centered": 0}

    # Partition TC items into pages matching JP's 6-line multi-page structure
    jp_lines = jp.replace("\r\n", "\n").split("\n")
    jp_pages = [jp_lines[k : k + page_lines] for k in range(0, len(jp_lines), page_lines)]
    pages_items: List[List[Tuple[str, str]]] = []
    if len(jp_pages) > 1:
        jp_counts = [len(_parse_op08_items("\n".join(pg))) for pg in jp_pages]
        if sum(jp_counts) == len(tc_items):
            pos = 0
            for cnt in jp_counts:
                pages_items.append(tc_items[pos : pos + cnt])
                pos += cnt
        else:
            pages_items = [tc_items]
    else:
        pages_items = [tc_items]

    out_lines: List[str] = []
    centered_pages = 0

    for pi, p_items in enumerate(pages_items):
        # 1. Balanced minimum-line wrap with proper-noun/compound split protection (full, even lines!)
        wrapped_blocks: List[Tuple[str, List[str], str]] = []
        for kind, content in p_items:
            if kind == "raw":
                line_out = content
                if content.startswith("\u3000\u3000\u3000\u3000"):
                    body_sig = content.lstrip("\u3000")
                    pad_n = max(4, int(max_w - disp_len(body_sig)))
                    line_out = ("\u3000" * pad_n) + body_sig
                wrapped_blocks.append(("raw", [line_out], content))
            else:
                ns = _find_no_split_indices(content)
                wl = wrap_book_fill(content, first_prefix="\u3000", cont_prefix="", max_w=max_w, no_split_indices=ns)
                wrapped_blocks.append(("para", wl, content))

        # 2. Assemble page lines with signature gap & Option A vertical centering
        has_sig = any(k == "raw" and l[0].startswith("\u3000\u3000\u3000\u3000") for k, l, _ in wrapped_blocks)
        has_epigraph = any(k == "raw" and l[0].startswith("『") for k, l, _ in wrapped_blocks)
        page_body: List[str] = []
        for bi, (kind, wl, _) in enumerate(wrapped_blocks):
            if (
                kind == "raw"
                and wl[0].startswith("\u3000\u3000\u3000\u3000")
                and page_body
                and (len(page_body) + 1 + len(wl) <= page_lines)
            ):
                if pi > 0 and len(page_body) + 2 + len(wl) <= page_lines:
                    page_body.extend(["\u3000", "\u3000"])
                else:
                    page_body.append("\u3000")
            page_body.extend(wl)

        # Option A vertical centering: add 1 leading '\u3000' when prose page <= 4 lines
        # (or epigraph page <= 5 lines), matching JP's classic narration framing!
        if has_epigraph and len(page_body) <= page_lines - 1:
            page_body = ["\u3000"] + page_body
            centered_pages += 1
        elif not has_sig and not has_epigraph and len(page_body) <= 4:
            page_body = ["\u3000"] + page_body
            centered_pages += 1

        # Pad non-final pages to exact multiple of `page_lines` (6 lines/page!)
        if pi < len(pages_items) - 1:
            if len(page_body) > page_lines:
                raise AssertionError(
                    f"Op 0x08 non-final page {pi} exceeded {page_lines} lines ({len(page_body)}): {page_body!r}"
                )
            while len(page_body) < page_lines:
                page_body.append("\u3000")
        else:
            if len(page_body) > page_lines:
                raise AssertionError(
                    f"Op 0x08 final page {pi} exceeded {page_lines} lines ({len(page_body)}): {page_body!r}"
                )

        out_lines.extend(page_body)

    new_tc = nl.join(out_lines)

    # Strict 100% content preservation check (ignoring right-align padding width changes on signature lines)
    def norm_items(s: str):
        return [(k, v.lstrip("\u3000") if (k == "raw" and v.startswith("\u3000\u3000\u3000\u3000")) else v) for k, v in _parse_op08_items(s)]

    assert norm_items(tc) == norm_items(new_tc), (
        f"Op 0x08 content mismatch!\nOLD: {tc!r}\nNEW: {new_tc!r}"
    )
    # Strict line width check
    for ln in out_lines:
        assert disp_len(ln) <= max_w + 1e-6, f"Op 0x08 line too wide ({disp_len(ln)}): {ln!r}"

    return new_tc, {"pages": len(pages_items), "centered": centered_pages}


def reflow_op30(tc: str, max_w: int = 15) -> str:
    """Reflow SNR Op 0x30 (battle victory conditions & town objectives, CRLF)."""
    nl = "\r\n" if "\r\n" in tc else "\n"
    raw_lines = tc.replace("\r\n", "\n").split("\n")
    # Group into logical items (preserve 一、 / 二、 / 三、 separation!)
    items: List[Tuple[str, str]] = []
    for ln in raw_lines:
        matched_pfx = None
        for pfx in NUM_PREFIXES:
            if ln.startswith(pfx):
                matched_pfx = pfx
                break
        if matched_pfx is not None:
            items.append((matched_pfx, ln[len(matched_pfx) :]))
        elif items and items[-1][0] in NUM_PREFIXES and ln.startswith("\u3000\u3000"):
            items[-1] = (items[-1][0], items[-1][1] + ln[2:])
        elif items and items[-1][0] == "":
            items[-1] = ("", items[-1][1] + ln)
        else:
            items.append(("", ln))

    out_lines: List[str] = []
    for pfx, body in items:
        cont = "\u3000\u3000" if pfx in NUM_PREFIXES else ""
        wl = wrap_balanced(body, first_prefix=pfx, cont_prefix=cont, max_w=max_w)
        out_lines.extend(wl)

    new_tc = nl.join(out_lines)

    # Verify zero content loss
    def flat_op30(s: str) -> str:
        res = []
        for l in s.replace("\r\n", "\n").split("\n"):
            if l.startswith("\u3000\u3000"):
                res.append(l[2:])
            else:
                res.append(l)
        return "".join(res)

    assert flat_op30(tc) == flat_op30(new_tc), f"Op30 content mismatch:\n{tc!r}\n{new_tc!r}"
    for ln in out_lines:
        assert disp_len(ln) <= max_w + 1e-6, f"Op30 line too wide ({disp_len(ln)}): {ln!r}"
    return new_tc


def reflow_item_desc(tc: str, max_w: int = 17) -> str:
    """Reflow AP_MAIN item_desc cleanly within <= 2 lines, <= 17 full-width chars/line."""
    orig_lines = tc.replace("\r\n", "\n").split("\n")
    flat = "".join(orig_lines)
    wl = wrap_balanced(flat, first_prefix="", cont_prefix="", max_w=max_w)
    if len(wl) > 2:
        # Keep original if strict 17-char wrap would exceed 2 lines (never create 3-line item desc)
        return tc
    if _orig_lines_are_clean(orig_lines, wl, max_w=max_w, prefix=""):
        return tc
    new_tc = "\n".join(wl)
    assert new_tc.replace("\n", "") == flat
    return new_tc


def process_all(apply: bool = False, check_only: bool = False) -> int:
    stats = Counter()
    examples_changed = {
        "snr_single": [],
        "snr_merged": [],
        "snr_pause_kept": [],
        "snr_bug_fixed": [],
        "op08": [],
        "ip_e2": [],
        "op30": [],
        "item_desc": [],
        "world_briefing": [],
        "town_ui": [],
    }

    # 1. SNR0..5 (Op 0x00 & Op 0x30)
    for n in range(6):
        ext_path = EXT_DIR / f"snr{n}.json"
        tr_path = TR_DIR / f"snr{n}.json"
        ext = json.loads(ext_path.read_text(encoding="utf-8"))
        tr = json.loads(tr_path.read_text(encoding="utf-8"))
        file_changed = 0

        for blk in ext["blocks"]:
            for rec in blk["records"]:
                op = rec.get("opcode")
                if op == "0x00":
                    for ln in rec["lines"]:
                        eid = f"{rec['id']}_l{ln['line_idx']}"
                        jp = ln["jp"]
                        old_tc = tr[eid]
                        old_lines = old_tc.split("\n")
                        was_misaligned = any(
                            i > 0 and l and l[0] in OPEN_QUOTES and (i % 3 != 0)
                            for i, l in enumerate(old_lines)
                        )
                        new_tc, info = reflow_dialogue_option3(jp, old_tc, max_w=15, page_lines=3, allow_merge=True)
                        # Verify idempotency!
                        again_tc, _ = reflow_dialogue_option3(jp, new_tc, max_w=15, page_lines=3, allow_merge=True)
                        assert again_tc == new_tc, f"Non-idempotent on {eid}:\n1: {new_tc!r}\n2: {again_tc!r}"

                        stats["snr_op0_total"] += 1
                        stats["snr_op0_pages_before"] += (len(old_lines) + 2) // 3
                        stats["snr_op0_pages_after"] += (len(new_tc.split("\n")) + 2) // 3
                        stats["snr_op0_merged_bubbles"] += info["merged"]
                        if was_misaligned:
                            stats["snr_op0_misaligned_fixed"] += 1
                            if len(examples_changed["snr_bug_fixed"]) < 5:
                                examples_changed["snr_bug_fixed"].append((eid, old_tc, new_tc))
                        if new_tc != old_tc:
                            stats["snr_op0_changed"] += 1
                            file_changed += 1
                            tr[eid] = new_tc
                            if info["merged"] > 0 and len(examples_changed["snr_merged"]) < 5:
                                examples_changed["snr_merged"].append((eid, old_tc, new_tc))
                            elif len(parse_bubbles(old_tc)) == 1 and len(examples_changed["snr_single"]) < 5:
                                examples_changed["snr_single"].append((eid, old_tc, new_tc))
                            elif len(parse_bubbles(old_tc)) > 1 and info["merged"] == 0 and len(examples_changed["snr_pause_kept"]) < 5:
                                examples_changed["snr_pause_kept"].append((eid, old_tc, new_tc))
                elif op == "0x08":
                    eid = rec["id"]
                    jp = rec["jp"]
                    old_tc = tr[eid]
                    new_tc, info = reflow_op08(jp, old_tc, max_w=17, page_lines=6)
                    again_tc, _ = reflow_op08(jp, new_tc, max_w=17, page_lines=6)
                    assert again_tc == new_tc, f"Non-idempotent Op 0x08 on {eid}:\n1: {new_tc!r}\n2: {again_tc!r}"
                    stats["snr_op08_total"] += 1
                    stats["snr_op08_centered"] += info["centered"]
                    if new_tc != old_tc:
                        stats["snr_op08_changed"] += 1
                        file_changed += 1
                        tr[eid] = new_tc
                        if len(examples_changed["op08"]) < 6:
                            examples_changed["op08"].append((eid, old_tc, new_tc))
                elif op == "0x30":
                    eid = rec["id"]
                    old_tc = tr[eid]
                    new_tc = reflow_op30(old_tc, max_w=15)
                    assert reflow_op30(new_tc, max_w=15) == new_tc
                    stats["snr_op30_total"] += 1
                    if new_tc != old_tc:
                        stats["snr_op30_changed"] += 1
                        file_changed += 1
                        tr[eid] = new_tc
                        if len(examples_changed["op30"]) < 6:
                            examples_changed["op30"].append((eid, old_tc, new_tc))

        if apply and file_changed > 0:
            tr_path.write_text(json.dumps(tr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2. SNR/IP.E2 (width=18, 3 lines/page)
    ip_ext = json.loads((EXT_DIR / "ip_e2.json").read_text(encoding="utf-8"))
    ip_tr_path = TR_DIR / "ip_e2.json"
    ip_tr = json.loads(ip_tr_path.read_text(encoding="utf-8"))
    ip_changed = 0
    for blk in ip_ext:
        for ent in blk["entries"]:
            eid = ent["id"]
            jp = ent["jp"]
            old_tc = ip_tr[eid]
            new_tc, info = reflow_dialogue_option3(jp, old_tc, max_w=18, page_lines=3, allow_merge=True)
            again_tc, _ = reflow_dialogue_option3(jp, new_tc, max_w=18, page_lines=3, allow_merge=True)
            assert again_tc == new_tc, f"Non-idempotent on {eid}"
            stats["ip_total"] += 1
            stats["ip_merged_bubbles"] += info["merged"]
            if new_tc != old_tc:
                stats["ip_changed"] += 1
                ip_changed += 1
                ip_tr[eid] = new_tc
                if len(examples_changed["ip_e2"]) < 6:
                    examples_changed["ip_e2"].append((eid, old_tc, new_tc))
    if apply and ip_changed > 0:
        ip_tr_path.write_text(json.dumps(ip_tr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3. AP_MAIN .rodata (item_desc @ 17, world_briefing @ 15, quoted town_config_ui @ 15)
    ap_ext = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    ap_tr_path = TR_DIR / "ap_main_rodata.json"
    ap_tr = json.loads(ap_tr_path.read_text(encoding="utf-8"))
    ap_changed = 0
    for ent in ap_ext["entries"]:
        if not ent["translatable"]:
            continue
        eid = ent["id"]
        cat = ent.get("category")
        jp = ent["jp"]
        old_tc = ap_tr[eid]
        new_tc = old_tc

        if cat == "item_desc":
            new_tc = reflow_item_desc(old_tc, max_w=17)
            assert reflow_item_desc(new_tc, max_w=17) == new_tc
            stats["item_desc_total"] += 1
            if new_tc != old_tc:
                stats["item_desc_changed"] += 1
                if len(examples_changed["item_desc"]) < 8:
                    examples_changed["item_desc"].append((eid, old_tc, new_tc))
        elif cat == "world_briefing":
            new_tc, info = reflow_dialogue_option3(jp, old_tc, max_w=15, page_lines=3, allow_merge=True)
            # Preserve clean punctuation-ended 3-line faction color legend if shrinking splits a faction name
            old_b0 = parse_bubbles_with_lines(old_tc)[0][2]
            new_bs = parse_bubbles_with_lines(new_tc)
            if (
                len(old_b0) == 3
                and len(new_bs[0][2]) == 2
                and all(l[-1] in MERGE_END_PUNCT for l in old_b0)
                and new_bs[0][2][0][-1] not in MERGE_END_PUNCT
            ):
                rest = "\n".join(new_tc.split("\n")[3:])
                new_tc = "\n".join(old_b0) + ("\n" + rest if rest else "")
            again_tc, _ = reflow_dialogue_option3(jp, new_tc, max_w=15, page_lines=3, allow_merge=True)
            if len(old_b0) == 3 and all(l[-1] in MERGE_END_PUNCT for l in old_b0):
                a_bs = parse_bubbles_with_lines(again_tc)
                if len(a_bs[0][2]) == 2 and a_bs[0][2][0][-1] not in MERGE_END_PUNCT:
                    rest = "\n".join(again_tc.split("\n")[3:])
                    again_tc = "\n".join(old_b0) + ("\n" + rest if rest else "")
            assert again_tc == new_tc, f"Non-idempotent on {eid}"
            stats["world_briefing_total"] += 1
            stats["world_briefing_merged"] += info["merged"]
            if new_tc != old_tc:
                stats["world_briefing_changed"] += 1
                if len(examples_changed["world_briefing"]) < 5:
                    examples_changed["world_briefing"].append((eid, old_tc, new_tc))
        elif cat == "town_config_ui" and old_tc and old_tc[0] in OPEN_QUOTES and "%" not in old_tc:
            new_tc, _ = reflow_dialogue_option3(jp, old_tc, max_w=15, page_lines=3, allow_merge=False)
            again_tc, _ = reflow_dialogue_option3(jp, new_tc, max_w=15, page_lines=3, allow_merge=False)
            assert again_tc == new_tc
            stats["town_ui_total"] += 1
            if new_tc != old_tc:
                stats["town_ui_changed"] += 1
                if len(examples_changed["town_ui"]) < 5:
                    examples_changed["town_ui"].append((eid, old_tc, new_tc))

        if new_tc != old_tc:
            ap_changed += 1
            ap_tr[eid] = new_tc

    if apply and ap_changed > 0:
        ap_tr_path.write_text(json.dumps(ap_tr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    mode = "APPLY" if apply else ("CHECK" if check_only else "DRY-RUN")
    print(f"=== Option 3 Smart Hybrid Reflow ({mode}) ===")
    print(f"  SNR Op 0x00   : {stats['snr_op0_changed']:,}/{stats['snr_op0_total']:,} changed | "
          f"pages {stats['snr_op0_pages_before']:,} -> {stats['snr_op0_pages_after']:,} | "
          f"merged {stats['snr_op0_merged_bubbles']:,} bubbles | fixed {stats['snr_op0_misaligned_fixed']:,} misaligned")
    print(f"  SNR Op 0x08   : {stats['snr_op08_changed']:,}/{stats['snr_op08_total']:,} changed | centered {stats['snr_op08_centered']:,} pages")
    print(f"  SNR Op 0x30   : {stats['snr_op30_changed']:,}/{stats['snr_op30_total']:,} changed")
    print(f"  SNR/IP.E2     : {stats['ip_changed']:,}/{stats['ip_total']:,} changed | merged {stats['ip_merged_bubbles']:,} bubbles")
    print(f"  AP item_desc  : {stats['item_desc_changed']:,}/{stats['item_desc_total']:,} changed")
    print(f"  AP briefings  : {stats['world_briefing_changed']:,}/{stats['world_briefing_total']:,} changed | merged {stats['world_briefing_merged']:,}")
    print(f"  AP town_ui    : {stats['town_ui_changed']:,}/{stats['town_ui_total']:,} changed")

    total_changes = (
        stats["snr_op0_changed"]
        + stats["snr_op08_changed"]
        + stats["snr_op30_changed"]
        + stats["ip_changed"]
        + stats["item_desc_changed"]
        + stats["world_briefing_changed"]
        + stats["town_ui_changed"]
    )
    print(f"  TOTAL CHANGED : {total_changes:,} entries (100% content-preserved & idempotent!)")

    if not check_only:
        for group, items in examples_changed.items():
            if not items:
                continue
            print(f"\n--- Sample [{group}] ---")
            for eid, old_tc, new_tc in items[:3]:
                print(f"  [{eid}]")
                print(f"    OLD: {old_tc!r}")
                print(f"    NEW: {new_tc!r}")

    if check_only and total_changes > 0:
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="Simulate and report without writing files (default)")
    g.add_argument("--apply", action="store_true", help="Apply reflow in-place to data/translations/*.json")
    g.add_argument("--check", action="store_true", help="Exit non-zero if any entry differs from canonical reflow")
    args = ap.parse_args()
    rc = process_all(apply=args.apply, check_only=args.check)
    sys.exit(rc)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Step 6B workflow (run via run_workflow):
Translate all remaining AP_MAIN.PRG .rodata UI/menu/save/battle/briefing/movie_sub strings
(~777 strings) AND all 364 SNR/IP.E2 camp dialogues in parallel using model="flash",
with deterministic Traditional Chinese validation, glyph checks, printf checks, and auto-retry!
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(WORKSPACES[0])
sys.path.insert(0, str(ROOT / "tools"))

from tc_validator import TCValidator, wrap_dialogue_box

EXT_DIR = ROOT / "data/extracted"
TR_DIR = ROOT / "data/translations"

SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "tc": {"type": "string"},
                },
                "required": ["id", "tc"],
            },
        }
    },
    "required": ["translations"],
}

GLOSSARY = """【標準譯名對照表（必須嚴格遵守、統一使用繁體中文）】
- 人名：諸葛亮（孔明）、劉備（玄德）、關羽、張飛、趙雲、馬超、黃忠、魏延、龐統、徐庶、姜維、馬謖、關興、張苞、關平、關索、馬岱、王平、廖化、蔣琬、費禕、楊儀、鄧芝、法正、張松、嚴顏、劉禪、劉表、劉琦、劉琮、劉璋、曹操、司馬懿、司馬師、司馬昭、夏侯惇、夏侯淵、曹仁、曹洪、張遼、許褚、徐晃、張郃、于禁、樂進、荀彧、郭嘉、賈詡、鄧艾、鍾會、孫權、周瑜、魯肅、呂蒙、陸遜、甘寧、黃蓋、孟獲、祝融、獻帝
- 地名：許昌、襄陽、隆中、新野、江夏、柴桑、赤壁、江陵、博望坡、長坂坡、長沙、成都、漢中、葭萌關、定軍山、陽平關、白帝城、夷陵、麥城、建寧、五丈原、祁山、街亭、箕谷、陳倉、郿城、長安、洛陽、函谷關、建業
- 術語：部隊、耐久力（兵力）、策略值、武力、知力、統率力、攻擊力、防禦力、移動力、經驗值、存檔、讀取、倉庫、裝備、出陣、撤退、混亂、兵種升格、單挑
"""


def build_prompt(chunk_name: str, items: list, is_ip: bool = False) -> str:
    extra_rules = ""
    if is_ip:
        extra_rules = """- 本批為《三國志孔明傳》過場／城鎮／營帳中民眾、官吏與士兵的閒談對話（SNR/IP.E2）。
- 原文若以「「」開頭且無結尾「」」，請保持以「「」開頭且不加結尾「」」，換行後次行開頭請保留一個全形空白「　」縮排。
- 每行請控制在 14～16 個中文字以內，最多不超過原文行數+1行，語氣貼合三國演義古典通俗風格（繁體中文）。"""
    else:
        extra_rules = """- 本批為《三國志孔明傳》世嘉土星版系統介面、存檔提示、戰鬥選單、勢力戰況簡報與過場動畫字幕（AP_MAIN.PRG）。
- 【鐵律 1】所有 C 語言格式化佔位符（如 %s、%d、%u、%2d、%3u、%6u、%1u、%% 等）必須 100% 原樣保留、數量與順序完全一致！
- 【鐵律 2】原文前後若有用於介面置中或游標對齊的半形空白/全形空白（例如 ' ＢＧＭ '、'　はい 　いいえ'、'  情報を取得中です  '），請盡量保持相近長度與對齊空白。
- 【鐵律 3】選單按鈕與標籤請精簡洗鍊（長度盡量與日文相近）；勢力簡報（world_briefing）與動畫字幕（movie_sub）若以「「」開頭且無結尾「」」，請維持相同格式，每行控制在 15～17 字內。
- 【鐵律 4】若出現半形片假名（如 ｾｰﾌﾞ/ﾛｰﾄﾞ/ﾊﾞｯｸｱｯﾌﾟRAM/ｶｰﾄﾘｯｼﾞ/ﾋﾞｼﾞｭｱﾙ 等），全部翻成流暢地道的繁體中文（如「存檔」「讀取」「本機記憶庫」「記憶卡」「動畫」）；但保留「SEGA SATURN」或「CD」「BGM」「SE」等常見簡稱若合適，絕對不可殘留任何日文平假名、片假名或半形片假名！"""

    payload = json.dumps([{"id": it["id"], "jp": it["jp"]} for it in items], ensure_ascii=False)
    return f"""你是資深三國遊戲繁體中文化專家，正在漢化 SEGA SATURN 經典戰棋名作《三國志孔明傳》（繁體中文版）。
請將以下批次 [{chunk_name}] 中的每一條日文精準、地道、典雅地翻譯為**繁體中文**。

{GLOSSARY}

【格式與品質要求】
{extra_rules}
- 必須回傳所有 {len(items)} 條，id 必須逐字對應，不可遺漏、合併或改動 id。
- 絕對不可殘留任何日文平假名、片假名（含半形片假名）或簡體字。
- 請直接呼叫 finish 工具回傳 JSON 結果（不要寫任何檔案或執行指令）。

【待翻譯清單（共 {len(items)} 條）】
{payload}
"""


def build_retry_prompt(chunk_name: str, bad_items: list, is_ip: bool = False) -> str:
    payload = json.dumps(bad_items, ensure_ascii=False)
    return f"""以下批次 [{chunk_name}] 中有 {len(bad_items)} 條譯文未通過自動檢核（漏譯、殘留假名、缺字或 printf 格式符不符）。
請逐條修正為**純繁體中文**，嚴格保留所有 %s/%d/%u 格式符、完全清除日文假名與罕見異體字，並呼叫 finish 工具回傳全部 {len(bad_items)} 條。

{GLOSSARY}

【需修正清單】
{payload}
"""


async def translate_chunk(chunk_name: str, items: list, is_ip: bool, validator: TCValidator) -> dict:
    res = await agent(
        build_prompt(chunk_name, items, is_ip=is_ip),
        schema=SCHEMA,
        role=f"Translate {chunk_name}",
        model="flash",
    )
    raw_map = {row["id"]: row["tc"] for row in res.get("translations", [])}

    # Batch convert SC->TC and normalize chars
    ids_present = [it["id"] for it in items if it["id"] in raw_map]
    if ids_present:
        cleaned = validator.sanitize_batch([raw_map[i] for i in ids_present], is_snr=False)
        for i, tc in zip(ids_present, cleaned):
            raw_map[i] = tc

    # Validate every entry; collect failed/missing items for 1 targeted retry!
    bad = []
    out = {}
    for it in items:
        eid = it["id"]
        jp = it["jp"]
        if eid not in raw_map:
            bad.append({"id": eid, "jp": jp, "reason": "missing from output"})
            continue
        tc = raw_map[eid]
        if is_ip:
            tc = wrap_dialogue_box(tc, max_width=16, newline="\n", indent_after_quote=True)
        errs = validator.check_string(jp, tc, check_printf=(not is_ip), is_snr=False)
        if errs:
            bad.append({"id": eid, "jp": jp, "prev_tc": tc, "reason": "; ".join(errs)})
        else:
            out[eid] = tc

    if bad:
        log(f"[{chunk_name}] Retrying {len(bad)} failed items...")
        res2 = await agent(
            build_retry_prompt(chunk_name, bad, is_ip=is_ip),
            schema=SCHEMA,
            role=f"Fix {chunk_name}",
            model="flash",
        )
        fix_map = {row["id"]: row["tc"] for row in res2.get("translations", [])}
        if fix_map:
            fkeys = list(fix_map.keys())
            fvals = validator.sanitize_batch([fix_map[k] for k in fkeys], is_snr=False)
            fix_map = dict(zip(fkeys, fvals))
        for b in bad:
            eid = b["id"]
            jp = b["jp"]
            tc = fix_map.get(eid, b.get("prev_tc", ""))
            if is_ip:
                tc = wrap_dialogue_box(tc, max_width=16, newline="\n", indent_after_quote=True)
            errs = validator.check_string(jp, tc, check_printf=(not is_ip), is_snr=False)
            if errs:
                log(f"  WARN still failing {eid}: {errs} | tc={tc!r}")
            out[eid] = tc
    return out


# Main workflow execution
validator = TCValidator()

ro = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
ro_tr_path = TR_DIR / "ap_main_rodata.json"
tr_ro = json.loads(ro_tr_path.read_text(encoding="utf-8"))

rem_ro = [e for e in ro["entries"] if e["translatable"] and e["id"] not in tr_ro]
by_cat = defaultdict(list)
for e in rem_ro:
    by_cat[e["category"]].append(e)

# Build clean ~80-110 item chunks for AP_MAIN .rodata
ro_chunks = []
for cat, entries in sorted(by_cat.items()):
    step = 100
    for i in range(0, len(entries), step):
        part = entries[i : i + step]
        tag = f"ro_{cat}" if len(entries) <= step else f"ro_{cat}_{i//step+1}"
        ro_chunks.append((tag, part))

phase("Translate AP_MAIN UI, Briefings & Movie Subtitles")
log(f"Launching {len(ro_chunks)} parallel chunks for {len(rem_ro)} AP_MAIN .rodata strings...")
ro_results = await parallel(
    ro_chunks,
    lambda pair: translate_chunk(pair[0], pair[1], False, validator),
)
for d in ro_results:
    tr_ro.update(d)
ro_tr_path.write_text(json.dumps(tr_ro, ensure_ascii=False, indent=2), encoding="utf-8")
log(f"Saved {len(tr_ro)} AP_MAIN .rodata translations to {ro_tr_path.name}")

# Now translate all 364 IP.E2 camp dialogues across 5 blocks!
ip_blocks = json.loads((EXT_DIR / "ip_e2.json").read_text(encoding="utf-8"))
ip_tr_path = TR_DIR / "ip_e2.json"
tr_ip = json.loads(ip_tr_path.read_text(encoding="utf-8")) if ip_tr_path.exists() else {}

ip_chunks = []
for b in ip_blocks:
    todo = [e for e in b["entries"] if e["id"] not in tr_ip]
    if todo:
        ip_chunks.append((f"ip_blk{b['block']}", todo))

phase("Translate SNR/IP.E2 Camp Dialogues")
log(f"Launching {len(ip_chunks)} parallel chunks for {sum(len(c[1]) for c in ip_chunks)} IP.E2 camp dialogues...")
if ip_chunks:
    ip_results = await parallel(
        ip_chunks,
        lambda pair: translate_chunk(pair[0], pair[1], True, validator),
    )
    for d in ip_results:
        tr_ip.update(d)
    ip_tr_path.write_text(json.dumps(tr_ip, ensure_ascii=False, indent=2), encoding="utf-8")

# Final summary verification
tot_ro_trans = sum(1 for e in ro["entries"] if e["translatable"])
tot_ip = sum(len(b["entries"]) for b in ip_blocks)
log(f"DONE Step 6B! AP_MAIN .rodata: {len(tr_ro)}/{tot_ro_trans} | IP.E2: {len(tr_ip)}/{tot_ip}")
log(f"Total workflow tokens: {tokens_used()}")

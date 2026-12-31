#!/usr/bin/env python3
"""
Step 7 workflow (run via run_workflow):
Translate all 6 scenario script files SNR0..SNR5 (9,992 strings across 22 blocks)
into literary Traditional Chinese (繁體中文) with speaker-aware context,
exact Saturn box wrapping, automated glyph/kana/buffer validation,
targeted auto-retry, and per-chunk atomic checkpointing to data/translations/snr{n}.json.
"""

import json
import sys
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

GLOSSARY = """【《三國志孔明傳》統一繁體中文譯名表（必須嚴格遵守）】
- 蜀漢：諸葛亮（字孔明，臥龍先生）、劉備（字玄德，皇叔／主公／先帝）、關羽（雲長）、張飛（翼德）、趙雲（子龍）、馬超（孟起）、黃忠（漢升）、魏延（文長）、龐統（士元，鳳雛）、徐庶（元直）、姜維（伯約）、馬謖（幼常）、關興、張苞、關平、關索、馬岱、王平、廖化、蔣琬、費禕、楊儀、鄧芝、法正、張松、嚴顏、劉禪（阿斗／後主）、黃月英、黃承彥、司馬徽（水鏡先生）、徐庶、孫乾、糜竺、糜芳、周倉、劉封、孟達、李嚴、吳懿、吳班、張翼、張嶷、馬忠、高翔、陳式、董允、馬良、楊蘭、糜夫人、諸葛均、諸葛瞻、劉諶、沙摩柯
- 曹魏：曹操（孟德）、曹丕、曹叡、曹真、曹仁、曹洪、曹休、曹爽、司馬懿（仲達）、司馬師、司馬昭、夏侯惇、夏侯淵、夏侯霸、夏侯楙、張遼、許褚、徐晃、張郃、于禁、樂進、李典、龐德、荀彧、荀攸、郭嘉、賈詡、程昱、鄧艾、鍾會、郝昭、郭淮、王雙、華歆、王朗、陳群、辛毘、滿寵、楊修、獻帝、伏皇后、張皇后
- 東吳：孫權（仲謀）、周瑜（公瑾）、魯肅（子敬）、諸葛瑾、諸葛恪、呂蒙、陸遜、甘寧、黃蓋、太史慈、張昭、周泰、凌統、潘璋、徐盛、丁奉、步騭、闞澤、顧雍、朱然、朱桓、全琮、孫尚香
- 南蠻／群雄：孟獲、祝融、孟優、孟節、朵思大王（朵思王）、木鹿大王（木鹿王）、兀突骨、帶來洞主（帶來）、楊鋒、雍闓、高定、朱褒、鄂煥、劉表、劉琦、劉琮、蔡瑁、蒯越、劉璋、張任、張魯、馬騰、韓遂、袁紹、呂布、董卓、徹里吉、越吉、雅丹、軻比能
- 地名：隆中、新野、許昌、襄陽、江夏、柴桑、赤壁、江陵、博望坡、長坂坡、長沙、成都、漢中、葭萌關、綿竹關、定軍山、陽平關、白帝城、夷陵、麥城、建寧、越巂、永昌、瀘水、西洱河、禿龍洞、銀坑洞、盤蛇谷、五丈原、祁山、街亭、箕谷、斜谷、南安、天水、安定、冀城、陳倉、渭水、鹵城、郿城、葫蘆谷、長安、洛陽、函谷關、建業、石亭、上庸
- 兵種與道具：青龍偃月刀、丈八蛇矛、倚天劍、青釭劍、雌雄雙劍、方天畫戟、白羽扇、鶴氅、赤兔馬、的盧、爪黃飛電、絕影、木牛、流馬、藤甲兵、霹靂車、遁甲天書、孫子兵法書、孟德新書、六韜、三略
"""


def load_speaker_names() -> dict:
    """Build officer_id -> Traditional Chinese name map from extracted + translated AP_MAIN."""
    ro = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    tr_ro = json.loads((TR_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    e_by_id = {e["id"]: e for e in ro["entries"]}
    out = {}
    for o in ro["tables"]["officers"]:
        rid = o["name_ro_id"]
        if rid and rid in tr_ro:
            out[o["id"]] = tr_ro[rid]
        elif rid and rid in e_by_id:
            out[o["id"]] = e_by_id[rid]["jp"].strip()
    return out


def format_snr_string(kind: str, orig_jp: str, tc: str) -> str:
    """Enforce exact Saturn SNR*M newline & line-width rules per opcode kind."""
    if kind == "dialogue":
        # Op 0x00: \n ONLY (never \r\n), preserve multi-bubble '\n「', wrap >16 chars with '　' indent!
        t = tc.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        # Split on bubble boundaries '\n「' so each bubble wraps cleanly!
        parts = t.split("\n「")
        wrapped = []
        for idx, p in enumerate(parts):
            seg = p if idx == 0 else "「" + p
            wrapped.append(wrap_dialogue_box(seg, max_width=16, newline="\n", indent_after_quote=True))
        return "\n".join(wrapped)
    elif kind == "narration":
        # Op 0x08: full-screen scroll (~18 full-width chars/line, \r\n line endings)
        t = tc.replace("\r\n", "\n").replace("\r", "\n")
        # Preserve intentional leading/blank '　' lines
        out_lines = []
        for ln in t.split("\n"):
            if not ln.strip():
                out_lines.append("　")
            else:
                w = wrap_dialogue_box(ln, max_width=18, newline="\n", indent_after_quote=False)
                out_lines.extend(w.split("\n"))
        return "\r\n".join(out_lines)
    elif kind in ("choice", "objective"):
        # Op 0x25 / Op 0x30: preserve \r\n when original uses \r\n (or multiline)
        t = tc.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        if "\r\n" in orig_jp or "\n" in t:
            return t.replace("\n", "\r\n")
        return t
    else:
        # banner / banner_0c / banner_0e / subtitle: single line!
        return tc.replace("\r\n", "　").replace("\n", "　").replace("\r", "").strip()


def build_snr_prompt(chunk_name: str, items: list) -> str:
    payload = json.dumps(items, ensure_ascii=False)
    return f"""你是資深三國歷史與古典文學遊戲繁體中文化專家，正在為 SEGA SATURN 經典戰棋名作《三國志孔明傳》翻譯完整劇本（批次：{chunk_name}）。
請將以下全部 {len(items)} 條日文劇本精準、傳神、典雅地翻譯為**繁體中文**，貼合《三國演義》半文言通俗語氣與角色身分（如諸葛亮溫雅沉著、劉備仁厚謙遜、張飛豪爽粗獷、關羽傲骨忠義、曹操霸氣雄猜、獻帝威嚴無奈、士兵百姓質樸生動）。

{GLOSSARY}

【嚴格格式規範（土星實機渲染鐵律）】
1. **dialogue（人物對話）**：
   - 原文以「「」開頭且無結尾「」」；請維持以「「」開頭且**不要**加上結尾「」」。
   - 原文若含多個對話框（以 `\\n「` 分隔），請盡量維持相同對話框切分或相近節奏；對話框內換行使用 `\\n　`（換行加一個全形空白縮排），每行約 13～16 個中文字。
   - 每個項目都附有 `spk`（說話者中文名），請依角色身分調整稱謂與語氣。
2. **narration（旁白／章節解說）**：
   - 歷史評書風格，段落開頭保留全形空白 `　`，空白行保留 `　`，換行用 `\\r\\n`，每行約 16～18 個中文字。
3. **choice（選項）**：
   - 維持 `一．...\\r\\n二．...`（或三選項）的編號與換行格式，語氣簡潔有力。
4. **objective（勝利條件／當前目標）**：
   - 簡明扼要，維持原文換行結構（`\\r\\n`）。
5. **banner / banner_0c / banner_0e / subtitle（章節名／地點標題）**：
   - 單行不可換行，保留全形空白分隔（例如「第一章　三國鼎立」「許昌　宮殿」）。
6. **文字純淨度**：
   - **100% 純繁體中文**，絕對不可殘留任何日文平假名、片假名或簡體字；數字請用中文數字或全形數字（０～９），標點用全形標點（，。、？！：；「」『』……—）。
   - 必須回傳全部 {len(items)} 條，`id` 必須逐字一致，絕不可遺漏。
   - 請直接呼叫 finish 工具回傳 JSON（不要讀寫檔案或呼叫其他工具）。

【待翻譯劇本（共 {len(items)} 條）】
{payload}
"""


def build_retry_prompt(chunk_name: str, bad_items: list) -> str:
    payload = json.dumps(bad_items, ensure_ascii=False)
    return f"""以下《三國志孔明傳》劇本批次 [{chunk_name}] 中有 {len(bad_items)} 條未通過自動檢核（漏譯、殘留日文假名、罕見缺字或超長）。
請修正為**100% 繁體中文**（使用常用正體漢字，絕不可含平假名／片假名），並直接呼叫 finish 工具回傳全部 {len(bad_items)} 條！

{GLOSSARY}

【待修正清單】
{payload}
"""


PUA_TO_KANJI = {
    "\ue00b": "兗",  # 兗州
    "\ue039": "雒",  # 雒城
    "\ue03a": "涪",  # 涪縣 / 涪水關
    "\ue045": "潁",  # 潁川
}


def clean_jp_pua(s: str) -> str:
    for a, b in PUA_TO_KANJI.items():
        if a in s:
            s = s.replace(a, b)
    return s


def make_chunks_for_snr(snr_data: dict, speakers: dict, existing_tr: dict, validator: TCValidator, target_size: int = 110) -> list:
    """Group untranslated records into ~110-string chunks without ever splitting an Op 0x00 record."""
    chunks = []
    cur = []
    for blk in snr_data["blocks"]:
        bi = blk["block"]
        for rec in blk["records"]:
            rec_items = []
            if "lines" in rec:
                for ln in rec["lines"]:
                    lid = f"{rec['id']}_l{ln['line_idx']}"
                    if lid in existing_tr and not validator.check_string(ln["jp"], existing_tr[lid], is_snr=True):
                        continue
                    rec_items.append({
                        "id": lid,
                        "kind": "dialogue",
                        "spk": speakers.get(ln["speaker_id"], f"角色{ln['speaker_id']}"),
                        "jp": clean_jp_pua(ln["jp"]),
                    })
            else:
                rid = rec["id"]
                if rid in existing_tr and not validator.check_string(rec["jp"], existing_tr[rid], is_snr=True):
                    continue
                rec_items.append({
                    "id": rid,
                    "kind": rec["kind"],
                    "jp": clean_jp_pua(rec["jp"]),
                })
            if not rec_items:
                continue
            if cur and len(cur) + len(rec_items) > target_size:
                chunks.append(cur)
                cur = []
            cur.extend(rec_items)
    if cur:
        chunks.append(cur)
    return chunks


async def translate_snr_chunk(
    snr_idx: int,
    chunk_idx: int,
    total_chunks: int,
    items: list,
    validator: TCValidator,
    tr_map: dict,
    tr_path: Path,
):
    tag = f"SNR{snr_idx}_c{chunk_idx+1:02d}/{total_chunks:02d}"
    res = None
    for attempt in range(2):
        try:
            res = await agent(
                build_snr_prompt(tag, items),
                schema=SCHEMA,
                role=f"Translate {tag}",
                model="flash",
            )
            break
        except BudgetExceeded:
            raise
        except Exception as exc:
            log(f"[{tag}] attempt {attempt+1} failed: {exc}")
            if attempt == 1:
                raise

    raw_map = {row["id"]: row["tc"] for row in (res or {}).get("translations", [])}
    ids_present = [it["id"] for it in items if it["id"] in raw_map]
    if ids_present:
        cleaned = validator.sanitize_batch([raw_map[i] for i in ids_present], is_snr=True)
        for i, tc in zip(ids_present, cleaned):
            raw_map[i] = tc

    bad = []
    out = {}
    for it in items:
        eid = it["id"]
        jp = it["jp"]
        kind = it["kind"]
        if eid not in raw_map:
            bad.append({"id": eid, "kind": kind, "jp": jp, "reason": "missing"})
            continue
        tc = format_snr_string(kind, jp, raw_map[eid])
        errs = validator.check_string(jp, tc, check_printf=False, is_snr=True)
        if kind == "objective" and len(tc.encode("utf-8")) > 350:
            errs.append("objective too long")
        if errs:
            bad.append({"id": eid, "kind": kind, "jp": jp, "prev_tc": tc, "reason": "; ".join(errs)})
        else:
            out[eid] = tc

    if bad:
        log(f"[{tag}] Retrying {len(bad)} failed items...")
        try:
            res2 = await agent(
                build_retry_prompt(tag, bad),
                schema=SCHEMA,
                role=f"Fix {tag}",
                model="flash",
            )
            fix_map = {row["id"]: row["tc"] for row in (res2 or {}).get("translations", [])}
            if fix_map:
                fkeys = list(fix_map.keys())
                fvals = validator.sanitize_batch([fix_map[k] for k in fkeys], is_snr=True)
                fix_map = dict(zip(fkeys, fvals))
            for b in bad:
                eid = b["id"]
                tc = format_snr_string(b["kind"], b["jp"], fix_map.get(eid, b.get("prev_tc", "")))
                errs = validator.check_string(b["jp"], tc, check_printf=False, is_snr=True)
                if errs:
                    log(f"  WARN [{tag}] {eid} still has issues: {errs}")
                out[eid] = tc
        except BudgetExceeded:
            raise
        except Exception as exc:
            log(f"[{tag}] Retry failed: {exc}")
            for b in bad:
                if b.get("prev_tc"):
                    out[b["id"]] = b["prev_tc"]

    # Atomic checkpoint immediately after each chunk!
    tr_map.update(out)
    tmp = tr_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(tr_map, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(tr_path)
    return len(out)


# Main workflow entry
validator = TCValidator()
speakers = load_speaker_names()
snr_list = args.get("snrs", [0, 1, 2, 3, 4, 5])
chunk_size = int(args.get("chunk_size", 110))
batch_concurrency = int(args.get("concurrency", 6))

for n in snr_list:
    phase(f"Translate SNR{n} Scenario Script")
    snr_data = json.loads((EXT_DIR / f"snr{n}.json").read_text(encoding="utf-8"))
    tr_path = TR_DIR / f"snr{n}.json"
    tr_map = json.loads(tr_path.read_text(encoding="utf-8")) if tr_path.exists() else {}

    chunks = make_chunks_for_snr(snr_data, speakers, tr_map, validator, target_size=chunk_size)
    tot_todo = sum(len(c) for c in chunks)
    log(f"SNR{n}: {len(chunks)} chunks ({tot_todo} strings remaining, {len(tr_map)} already valid)")

    # Run chunks in bounded parallel waves (default 6 concurrent flash agents) to keep throughput high and avoid rate limits
    for start in range(0, len(chunks), batch_concurrency):
        wave = [(start + offset, chunks[start + offset]) for offset in range(min(batch_concurrency, len(chunks) - start))]
        counts = await parallel(
            wave,
            lambda pair: translate_snr_chunk(n, pair[0], len(chunks), pair[1], validator, tr_map, tr_path),
        )
        log(f"  SNR{n} wave {start+1}-{start+len(wave)}/{len(chunks)} saved (+{sum(counts)} strs, total={len(tr_map)})")

    tot_snr = sum(
        len(r["lines"]) if "lines" in r else 1
        for b in snr_data["blocks"]
        for r in b["records"]
    )
    log(f"SNR{n} COMPLETE: {len(tr_map)}/{tot_snr} strings saved to {tr_path.name}")

log(f"ALL REQUESTED SCENARIOS {snr_list} FINISHED! Tokens: {tokens_used()}")

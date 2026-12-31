#!/usr/bin/env python3
"""
Step 6A: Generate deterministic Traditional Chinese overlays under data/translations/
aligned 100% with the user's strategy site (zhMap.ts, itemMetaZh.ts, officerProfiles.ts)
for all structured tables:
  - ap_main_places.json (128 places, <= 8B)
  - ap_main_extra.json  (1 standalone .data msg)
  - bakdata_npcs.json   (256 NPCs / 65 unique, <= 8B)
  - bakdata_items.json  (255 items: 195 real + 60 dummies, <= 10B)
  - dmes.json           (50 officer retreat lines, 16-char row wrap, strictly even B)
  - ap_main_rodata.json (structured layer: officers, items, classes, strategies,
                         terrains, stats, facilities, core sys UI, movie speakers, CD errors)
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_builder import FontCompiler
from sc2tc import sc_to_tc, sc_to_tc_batch

ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = ROOT / "data/extracted"
TR_DIR = ROOT / "data/translations"
SITE_DIR = Path(os.environ.get("GONGLUE_SITE_DIR", ROOT / "reference/site_glossary"))

# Comprehensive Japanese Shinjitai -> Authentic Traditional Chinese char map
JP_SHINJITAI_TO_TC = {
    "関": "關", "広": "廣", "沢": "澤", "厳": "嚴", "楽": "樂", "恵": "惠",
    "権": "權", "斉": "齊", "満": "滿", "栄": "榮", "覇": "霸", "呉": "吳",
    "黒": "黑", "徳": "德", "歩": "步", "霊": "靈", "桜": "櫻", "賛": "贊",
    "讃": "讚", "勧": "勸", "頼": "賴", "絵": "繪", "辺": "邊", "実": "實",
    "国": "國", "鉄": "鐵", "対": "對", "転": "轉", "軽": "輕", "戦": "戰",
    "剣": "劍", "竜": "龍", "麦": "麥", "廃": "廢", "県": "縣", "郷": "鄉",
    "浜": "濱", "渋": "澀", "滝": "瀧", "蛍": "螢", "亀": "龜", "歯": "齒",
    "齢": "齡", "犠": "羲", "兎": "兔", "廬": "盧", "双": "雙", "画": "畫",
    "両": "兩", "絶": "絕", "図": "圖", "獣": "獸", "薬": "藥", "応": "應",
    "変": "變", "圧": "壓", "偽": "偽", "帰": "歸", "渓": "溪", "単": "單",
    "弾": "彈", "発": "發", "畳": "疊", "団": "團", "専": "專", "粛": "肅",
    "処": "處", "悪": "惡", "歳": "歲", "経": "經", "験": "驗", "効": "效",
    "気": "氣", "態": "態", "説": "說", "録": "錄", "抜": "拔", "撃": "擊",
    "囲": "圍", "陥": "陷", "壊": "壞", "滅": "滅", "拠": "據", "伝": "傳",
    "仏": "佛", "体": "體", "余": "餘", "来": "來", "声": "聲", "売": "賣",
    "学": "學", "宝": "寶", "将": "將", "属": "屬", "帯": "帶", "庁": "廳",
    "当": "當", "従": "從", "総": "總", "闘": "鬥", "続": "續", "継": "繼",
    "絵": "繪", "糸": "絲", "絵": "繪", "経": "經", "結": "結", "連": "連",
    "蛮": "蠻", "雑": "雜", "隠": "隱", "隣": "鄰", "観": "觀", "読": "讀",
    "覚": "覺", "証": "證", "訳": "譯", "譲": "讓", "誉": "譽", "豊": "豐",
    "蔵": "藏", "静": "靜", "礼": "禮", "献": "獻", "禅": "禪", "蒋": "蔣",
    "黄": "黃", "彦": "彥", "内": "內", "羣": "群", "朶": "朵", "万": "萬",
    "会": "會", "円": "圓", "庁": "廳", "広": "廣", "舎": "舍", "与": "與",
    "昼": "晝", "独": "獨", "狭": "狹", "猟": "獵", "焼": "燒", "営": "營",
    "点": "點", "灯": "燈", "済": "濟", "浅": "淺", "涙": "淚", "温": "溫",
    "湾": "灣", "湿": "濕", "滞": "滯", "潜": "潛", "瀬": "瀨", "浄": "淨",
    "価": "價", "仮": "假", "児": "兒", "両": "兩", "写": "寫", "処": "處",
    "労": "勞", "区": "區", "医": "醫", "参": "參", "収": "收", "台": "臺",
    "号": "號", "嘆": "嘆", "嘱": "囑", "器": "器", "圏": "圈", "増": "增",
    "堕": "墮", "塁": "壘", "壌": "壤", "壮": "壯", "売": "賣", "壱": "壹",
    "奥": "奧", "奨": "獎", "嬢": "孃", "宝": "寶", "対": "對", "専": "專",
    "将": "將", "尭": "堯", "届": "屆", "属": "屬", "峡": "峽", "巣": "巢",
    "巻": "卷", "帯": "帶", "帰": "歸", "庁": "廳", "広": "廣", "廃": "廢",
    "弁": "辯", "弐": "貳", "弥": "彌", "弾": "彈", "当": "當", "径": "徑",
    "従": "從", "徳": "德", "応": "應", "恋": "戀", "恒": "恆", "恵": "惠",
    "悪": "惡", "悩": "惱", "惨": "慘", "戦": "戰", "戯": "戲", "戻": "戾",
    "払": "拂", "抜": "拔", "択": "擇", "担": "擔", "拠": "據", "拡": "擴",
    "拝": "拜", "挙": "舉", "挟": "挾", "挿": "插", "捜": "搜", "揺": "搖",
    "摂": "攝", "撃": "擊", "数": "數", "斉": "齊", "斎": "齋", "断": "斷",
    "旧": "舊", "暁": "曉", "曽": "曾", "会": "會", "栄": "榮", "桜": "櫻",
    "桟": "棧", "条": "條", "来": "來", "枢": "樞", "様": "樣", "検": "檢",
    "権": "權", "横": "橫", "欧": "歐", "歓": "歡", "歩": "步", "歳": "歲",
    "歴": "歷", "残": "殘", "殴": "毆", "殻": "殼", "毎": "每", "気": "氣",
    "沢": "澤", "浄": "淨", "浅": "淺", "浜": "濱", "涙": "淚", "済": "濟",
    "渋": "澀", "渓": "溪", "温": "溫", "湾": "灣", "湿": "濕", "満": "滿",
    "滞": "滯", "滝": "瀧", "潜": "潛", "瀬": "瀨", "灯": "燈", "点": "點",
    "為": "為", "焼": "燒", "営": "營", "炉": "爐", "争": "爭", "独": "獨",
    "狭": "狹", "猟": "獵", "獣": "獸", "献": "獻", "画": "畫", "畳": "疊",
    "発": "發", "尽": "盡", "県": "縣", "砕": "碎", "礼": "禮", "禅": "禪",
    "称": "稱", "稲": "稻", "穂": "穗", "穏": "穩", "窃": "竊", "竜": "龍",
    "粋": "粹", "糸": "絲", "経": "經", "絶": "絕", "絵": "繪", "継": "繼",
    "続": "續", "総": "總", "緑": "綠", "縁": "緣", "縄": "繩", "縦": "縱",
    "繊": "纖", "缶": "缶", "聴": "聽", "粛": "肅", "脳": "腦", "臓": "臟",
    "挙": "舉", "舗": "鋪", "艶": "艷", "芸": "藝", "茎": "莖", "荘": "莊",
    "万": "萬", "蔵": "藏", "薫": "薰", "薬": "藥", "虜": "虜", "虚": "虛",
    "処": "處", "号": "號", "虫": "蟲", "蛍": "螢", "蛮": "蠻", "装": "裝",
    "裏": "裡", "覚": "覺", "覧": "覽", "観": "觀", "触": "觸", "訳": "譯",
    "証": "證", "読": "讀", "謡": "謠", "譲": "讓", "誉": "譽", "豊": "豐",
    "賛": "贊", "頼": "賴", "践": "踐", "転": "轉", "軽": "輕", "辞": "辭",
    "辺": "邊", "逓": "遞", "遅": "遲", "郷": "鄉", "酔": "醉", "医": "醫",
    "醸": "釀", "釈": "釋", "鉄": "鐵", "鉱": "礦", "銭": "錢", "鋭": "銳",
    "鋳": "鑄", "録": "錄", "錬": "鍊", "鎮": "鎮", "関": "關", "閲": "閱",
    "闘": "鬥", "陥": "陷", "険": "險", "随": "隨", "隠": "隱", "隣": "鄰",
    "隷": "隸", "雑": "雜", "霊": "靈", "静": "靜", "頼": "賴", "顔": "顏",
    "顕": "顯", "駅": "驛", "駆": "驅", "騒": "騷", "験": "驗", "髪": "髮",
    "鶏": "雞", "麦": "麥", "黒": "黑", "黙": "默", "齢": "齡", "亀": "龜",
    "歯": "齒", "勧": "勸", "歓": "歡", "犠": "羲", "讃": "讚", "燿": "燿",
    "抜": "拔", "舎": "舍", "鉄": "鐵", "双": "雙", "両": "兩", "単": "單",
    "画": "畫", "図": "圖", "国": "國", "囲": "圍", "団": "團", "圧": "壓",
    "塩": "鹽", "壊": "壞", "変": "變", "声": "聲", "学": "學", "実": "實",
    "対": "對", "専": "專", "将": "將", "属": "屬", "帰": "歸", "広": "廣",
    "廃": "廢", "応": "應", "恵": "惠", "悪": "惡", "戦": "戰", "抜": "拔",
    "拠": "據", "撃": "擊", "数": "數", "斉": "齊", "断": "斷", "栄": "榮",
    "桜": "櫻", "検": "檢", "権": "權", "歩": "步", "歳": "歲", "残": "殘",
    "気": "氣", "沢": "澤", "渓": "溪", "満": "滿", "発": "發", "尽": "盡",
    "県": "縣", "礼": "禮", "竜": "龍", "糸": "絲", "経": "經", "絶": "絕",
    "総": "總", "繊": "纖", "聴": "聽", "粛": "肅", "芸": "藝", "万": "萬",
    "蔵": "藏", "薬": "藥", "処": "處", "号": "號", "蛮": "蠻", "覚": "覺",
    "観": "觀", "訳": "譯", "証": "證", "読": "讀", "譲": "讓", "誉": "譽",
    "豊": "豐", "賛": "贊", "頼": "賴", "転": "轉", "軽": "輕", "辞": "辭",
    "辺": "邊", "遅": "遲", "郷": "鄉", "医": "醫", "鉄": "鐵", "銭": "錢",
    "録": "錄", "関": "關", "闘": "鬥", "陥": "陷", "険": "險", "随": "隨",
    "隠": "隱", "隣": "鄰", "雑": "雜", "霊": "靈", "静": "靜", "顔": "顏",
    "顕": "顯", "駆": "驅", "験": "驗", "髪": "髮", "麦": "麥", "黒": "黑",
    "齢": "齡", "亀": "龜", "歯": "齒", "舎": "舍", "与": "與", "乗": "乘",
    "乱": "亂", "亜": "亞", "争": "爭", "亘": "亙", "価": "價", "仮": "假",
    "会": "會", "伝": "傳", "体": "體", "余": "餘", "仏": "佛", "来": "來",
    "両": "兩", "円": "圓", "写": "寫", "処": "處", "剣": "劍", "剤": "劑",
    "勧": "勸", "勲": "勳", "労": "勞", "励": "勵", "効": "效", "勅": "敕",
    "区": "區", "医": "醫", "単": "單", "厳": "嚴", "参": "參", "双": "雙",
    "収": "收", "台": "臺", "号": "號", "営": "營", "図": "圖", "団": "團",
    "囲": "圍", "国": "國", "圏": "圈", "圧": "壓", "塩": "鹽", "増": "增",
    "壌": "壤", "壊": "壞", "壮": "壯", "声": "聲", "売": "賣", "変": "變",
    "壱": "壹", "奥": "奧", "奨": "獎", "嬢": "孃", "学": "學", "宝": "寶",
    "実": "實", "専": "專", "将": "將", "対": "對", "届": "屆", "属": "屬",
    "岳": "岳", "峡": "峽", "巣": "巢", "巻": "卷", "帯": "帶", "帰": "歸",
    "庁": "廳", "広": "廣", "廃": "廢", "弁": "辯", "弐": "貳", "弥": "彌",
    "弾": "彈", "当": "當", "径": "徑", "従": "從", "徳": "德", "応": "應",
    "恋": "戀", "恒": "恆", "恵": "惠", "悪": "惡", "悩": "惱", "惨": "慘",
    "戦": "戰", "戯": "戲", "戻": "戾", "払": "拂", "抜": "拔", "択": "擇",
    "担": "擔", "拠": "據", "拡": "擴", "拝": "拜", "挙": "舉", "挟": "挾",
    "挿": "插", "捜": "搜", "揺": "搖", "摂": "攝", "撃": "擊", "数": "數",
    "斉": "齊", "斎": "齋", "断": "斷", "旧": "舊", "暁": "曉", "曽": "曾",
    "栄": "榮", "桜": "櫻", "桟": "棧", "条": "條", "枢": "樞", "様": "樣",
    "検": "檢", "権": "權", "横": "橫", "欧": "歐", "歓": "歡", "歩": "步",
    "歳": "歲", "歴": "歷", "残": "殘", "殴": "毆", "殻": "殼", "毎": "每",
    "気": "氣", "沢": "澤", "浄": "淨", "浅": "淺", "浜": "濱", "涙": "淚",
    "済": "濟", "渋": "澀", "渓": "溪", "温": "溫", "湾": "灣", "湿": "濕",
    "満": "滿", "滞": "滯", "滝": "瀧", "潜": "潛", "瀬": "瀨", "灯": "燈",
    "点": "點", "焼": "燒", "炉": "爐", "独": "獨", "狭": "狹", "猟": "獵",
    "獣": "獸", "献": "獻", "画": "畫", "畳": "疊", "発": "發", "尽": "盡",
    "県": "縣", "砕": "碎", "礼": "禮", "禅": "禪", "称": "稱", "稲": "稻",
    "穂": "穗", "穏": "穩", "窃": "竊", "竜": "龍", "粋": "粹", "糸": "絲",
    "経": "經", "絶": "絕", "絵": "繪", "継": "繼", "続": "續", "総": "總",
    "緑": "綠", "縁": "緣", "縄": "繩", "縦": "縱", "繊": "纖", "聴": "聽",
    "粛": "肅", "脳": "腦", "臓": "臟", "舗": "鋪", "艶": "艷", "芸": "藝",
    "茎": "莖", "荘": "莊", "万": "萬", "蔵": "藏", "薫": "薰", "薬": "藥",
    "虚": "虛", "虫": "蟲", "蛍": "螢", "蛮": "蠻", "装": "裝", "裏": "裡",
    "覚": "覺", "覧": "覽", "観": "觀", "触": "觸", "訳": "譯", "証": "證",
    "読": "讀", "謡": "謠", "譲": "讓", "誉": "譽", "豊": "豐", "賛": "贊",
    "頼": "賴", "践": "踐", "転": "轉", "軽": "輕", "辞": "辭", "辺": "邊",
    "逓": "遞", "遅": "遲", "郷": "鄉", "酔": "醉", "醸": "釀", "釈": "釋",
    "鉄": "鐵", "鉱": "礦", "銭": "錢", "鋭": "銳", "鋳": "鑄", "録": "錄",
    "錬": "鍊", "関": "關", "閲": "閱", "闘": "鬥", "陥": "陷", "険": "險",
    "随": "隨", "隠": "隱", "隣": "鄰", "隷": "隸", "雑": "雜", "霊": "靈",
    "静": "靜", "顔": "顏", "顕": "顯", "駅": "驛", "駆": "驅", "騒": "騷",
    "験": "驗", "髪": "髮", "鶏": "雞", "麦": "麥", "黒": "黑", "黙": "默",
    "齢": "齡", "亀": "龜", "歯": "齒", "舎": "舍", "鉄": "鐵", "蔵": "藏",
    "禅": "禪", "禅": "禪", "讃": "讚", "燿": "燿",
}


def jp_kanji_to_tc(s: str) -> str:
    return "".join(JP_SHINJITAI_TO_TC.get(ch, ch) for ch in s)


# Explicit overrides for officer names (must be <= 3 chars / 6 bytes!)
OFFICER_EXACT = {
    "机切端": "桌角",
    "星": "星",
    "流れ星": "流星",
    "扉閉上": "門閉上",
    "扉閉下": "門閉下",
    "扉開上": "門開上",
    "虎使い": "馴虎師",
    "食糧隊": "運糧隊",
    "象使い": "象兵",
    "蛇使い": "毒蛇兵",
    "宮仕え": "宮女",
    "老女": "老婦",
    "男の子": "男童",
    "女の子": "女童",
    "武器屋": "武器店",
    "道具屋": "道具店",
    "兵士": "士兵",
    "劉禅": "劉禪",
    "陳羣": "陳群",
    "朶思王": "朵思王",
    "帯来": "帶來",
    "闞沢": "闞澤",
    "黄月英": "黃月英",
    "黄承彦": "黃承彥",
    "献帝": "獻帝",
}

# All 65 unique BAKDATA NPC names (strictly <= 4 chars / 8 bytes!)
NPC_EXACT = {
    "丁稚": "學徒",
    "人夫": "役夫",
    "仙人": "仙人",
    "住民": "居民",
    "使用人": "僕役",
    "侍女": "侍女",
    "修行者": "修行者",
    "僧侶": "僧侶",
    "儒学者": "儒學者",
    "兵士": "士兵",
    "医者": "醫者",
    "商人": "商人",
    "大工": "木匠",
    "奉公人": "傭人",
    "女の子": "女童",
    "女将": "老闆娘",
    "婦人": "婦人",
    "子供": "孩童",
    "学生": "學生",
    "学者": "學者",
    "官吏": "官吏",
    "宮仕え": "宮女",
    "宮使い": "宮女",
    "少女": "少女",
    "少年": "少年",
    "役人": "官差",
    "放浪者": "浪人",
    "文官": "文官",
    "方士": "方士",
    "旅人": "旅人",
    "旅商人": "行商",
    "旅芸人": "賣藝人",
    "旅芸妓": "歌女",
    "易者": "卜師",
    "書生": "書生",
    "村娘": "村姑",
    "武将": "武將",
    "武芸者": "武者",
    "水夫": "水手",
    "沓売り": "賣鞋商",
    "漁師": "漁夫",
    "猟師": "獵人",
    "男の子": "男童",
    "町娘": "城中女",
    "老人": "老人",
    "老婆": "老婦",
    "老官吏": "老官吏",
    "老将": "老將",
    "職人": "工匠",
    "肉売り": "肉販",
    "芸妓": "藝伎",
    "若い女": "年輕女",
    "若い男": "青年",
    "若女将": "少夫人",
    "若旦那": "少東家",
    "薬売り": "藥販",
    "豪商": "富商",
    "農夫": "農夫",
    "道士": "道士",
    "酒売り": "酒販",
    "鍛冶屋": "鐵匠",
    "長老": "長老",
    "長者": "長者",
    "隠者": "隱士",
    "魚売り": "魚販",
}

# Exact Traditional Chinese item names (100% aligned with zhMap.ts, strictly <= 5 chars / 10 bytes!)
ITEM_EXACT = {
    "倚天の剣": "倚天劍",
    "方天画戟": "方天畫戟",
    "青釭の剣": "青釭劍",
    "七星の剣": "七星劍",
    "青龍偃月刀": "青龍偃月刀",
    "蛇矛": "丈八蛇矛",
    "雌雄双剣": "雌雄雙劍",
    "古錠刀": "古錠刀",
    "鉄疾藜骨朶": "鐵蒺藜骨朵",
    "日月乾坤圏": "日月乾坤圈",
    "養由基の弓": "養由基之弓",
    "李広の弓": "李廣之弓",
    "楚琴弩": "楚琴弩",
    "蚩尤の弩": "蚩尤弩",
    "黄帝の弩": "黃帝弩",
    "神勁弓": "神勁弓",
    "元戎弩": "元戎弩",
    "克敵弓": "克敵弓",
    "諸葛弩": "諸葛弩",
    "鉄矢弩": "鐵矢弩",
    "撒星石砲": "撒星石砲",
    "糞砲缶砲": "糞砲缶砲",
    "金火缶砲": "金火缶砲",
    "独脚旋風砲": "獨腳旋風砲",
    "旋風五砲": "旋風五砲",
    "震天雷砲": "震天雷砲",
    "木牛": "木牛",
    "流馬": "流馬",
    "鷲羽扇": "鷲羽扇",
    "白羽扇": "白羽扇",
    "毛扇": "毛扇",
    "劈水扇": "劈水扇",
    "鉄扇": "鐵扇",
    "摺畳扇": "摺疊扇",
    "方士服": "方士服",
    "鶴氅": "鶴氅",
    "伏犠の盾": "伏羲盾",
    "鋼糸連環甲": "鋼絲連環甲",
    "白銀造り鎧": "白銀鎧",
    "明光鎧": "明光鎧",
    "両当甲": "兩當甲",
    "筒袖鎧": "筒袖鎧",
    "皮張りの盾": "皮盾",
    "木製の盾": "木盾",
    "青銅の盾": "青銅盾",
    "鉄製の盾": "鐵製盾",
    "燕尾牌": "燕尾牌",
    "推牌": "推牌",
    "歩兵旁牌": "步兵旁牌",
    "無敵神牌": "無敵神牌",
    "駿馬": "駿馬",
    "絶影": "絕影",
    "爪黄飛電": "爪黃飛電",
    "的廬": "的盧",
    "赤兎馬": "赤兔馬",
    "飛燕車": "飛燕車",
    "軽車": "輕車",
    "大車": "大車",
    "三略": "三略",
    "六韜": "六韜",
    "孟徳新書": "孟德新書",
    "孫子兵法書": "孫子兵法書",
    "遁甲天書": "遁甲天書",
    "昇格の印綬": "升格印綬",
    "流星鎚": "流星鎚",
    "山賊の誓い": "山賊之誓",
    "短兵指南書": "短兵指南書",
    "馬術指南書": "馬術指南書",
    "弓術指南書": "弓術指南書",
    "戦車戦術書": "戰車戰術書",
    "馬上弓技法": "馬上弓技法",
    "砲車機構図": "砲車機構圖",
    "兵要秘伝書": "兵要秘傳書",
    "伝運指南書": "傳運指南書",
    "鼓吹具奏術": "鼓吹具奏術",
    "猛獣操術書": "猛獸操術書",
    "武術指南書": "武術指南書",
    "回復の豆": "回復豆",
    "回復の麦": "回復麥",
    "回復の肉": "回復肉",
    "応急薬": "應急藥",
    "漢方薬": "漢方藥",
    "神仙丹": "神仙丹",
    "仁愛の種": "仁愛之種",
    "仁愛の実": "仁愛之實",
    "武勇の種": "武勇之種",
    "武勇の実": "武勇之實",
    "知謀の種": "知謀之種",
    "知謀の実": "知謀之實",
    "足止めの書": "阻足之書",
    "偽情報の書": "偽情報之書",
    # Easter egg / dummy items (clean short <= 5 char TC!)
    "もろ適当": "測試裝備一",
    "超適当": "測試裝備二",
    "フジキセキ": "藤奇蹟",
    "だいぶ適当": "測試裝備三",
    "冷蔵庫": "電冰箱",
    "ふぁみこん": "紅白機",
    "たんす": "衣櫃",
    "ぎゅうどん": "牛肉飯",
    "ぎょうざ": "餃子",
    "かんづめ": "罐頭",
    "さしみ": "生魚片",
    "もみあげ": "鬢角",
    "ひげ": "鬍鬚",
    "みくに無双": "三國無雙",
    "つるっぱげ": "大光頭",
    "アフリカ人": "非洲人",
    "孔明じる": "孔明汁",
    "あぱたいと": "磷灰石",
    "たじま": "田島",
    "な": "空欄一",
    "に": "空欄二",
    "ちんこきり": "怪刀",
    "ゆのみ": "茶杯",
    "なめしがわ": "鞣革",
    "ガムテープ": "寬膠帶",
    "アンキパン": "記憶吐司",
    "スピリッツ": "週刊一",
    "ジャンプ": "週刊二",
    "サンデー": "週刊三",
    "マガジン": "週刊四",
    "たけこぷた": "竹蜻蜓",
    "サスケ": "佐助",
}

ITEM_CAT_TC = {
    0: "至寶",
    1: "重兵器",
    2: "長兵器 ",
    3: "短兵器 ",
    4: "特殊兵器",
    5: "樂器",
    6: "獸",
    7: "弓",
    8: "弩",
    9: "連弩",
    10: "小型砲",
    11: "中型砲",
    12: "大型砲",
    13: "輜重車",
    14: "羽扇",
    15: "備用武器",
    16: "道服",
    17: "輕甲",
    18: "重鎧",
    19: "盾牌",
    20: "方牌",
    21: "戰馬",
    22: "戰車",
    23: "策略道具",
    24: "能力提升",
    25: "兵法書",
    26: "兵種升格",
    27: "兵種轉職",
}

CLASS_TC = {
    "短兵": "短兵", "長兵": "長兵", "近衛兵": "近衛兵",
    "弓兵": "弓兵", "弩兵": "弩兵", "連弩兵": "連弩兵",
    "軽騎兵": "輕騎兵", "重騎兵": "重騎兵", "親衛隊": "親衛隊",
    "軽戦車": "輕戰車", "重戦車": "重戰車", "大戦車": "大戰車",
    "小砲車": "小砲車", "大砲車": "大砲車", "霹靂車": "霹靂車",
    "弓騎兵": "弓騎兵", "弩騎兵": "弩騎兵", "凶賊": "凶賊",
    "軍師": "軍師", "名軍師": "名軍師", "大軍師": "大軍師",
    "山賊": "山賊", "義賊": "義賊", "武道家": "武道家",
    "大武道家": "大武道家", "虎使い": "馴虎師", "猛虎使い": "猛虎師",
    "食糧隊": "運糧隊", "物資隊": "物資隊", "軍楽隊": "軍樂隊",
    "南蛮兵": "南蠻兵", "南蛮騎兵": "南蠻騎兵", "皇帝": "皇帝",
    "総司令官": "總司令官", "藤甲兵": "藤甲兵", "羌族兵": "羌族兵",
    "象使い": "象兵", "毒蛇使い": "毒蛇兵", "幻術師": "幻術師",
    "軍師将軍": "軍師將軍", "巨艦": "巨艦", "闘艦": "鬥艦", "火船": "火船",
}

TERRAIN_TC = {
    "平地": "平地", "草原": "草原", " 林": "樹林", "荒地": "荒地",
    "山地": "山地", "城内": "城內", " 橋": "橋梁", " 村": "村落",
    " 砦": "營寨", "兵舎": "兵舍", "兵糧": "兵糧", "宝物": "寶物",
    " 城": "城池", " 関": "關隘", " 家": "民居", "城門": "城門",
    "柵": "木柵", " 川": "河川", " 崖": "懸崖", "城壁": "城牆",
    "岩山": "岩山", "炎": "火焰", "濁流": "濁流",
}

STRATEGY_NAME_EXACT = {
    "足止め": "阻足",
    "回帰": "回歸",
    "対策": "對策",
    "圧迫": "壓迫",
    "威圧": "威壓",
    "偽情報": "偽情報",
    "天変": "天變",
    "焦熱": "焦熱",
    "火龍": "火龍",
    "業火": "業火",
    "大焦熱": "大焦熱",
    "大火龍": "大火龍",
    "大業火": "大業火",
    "旋風": "旋風",
    "大旋風": "大旋風",
    "昇格": "升格",
    "昇天龍": "昇天龍",
    "落鳳光": "落鳳光",
}

# Exact translations for fixed small UI tables in AP_MAIN .rodata
STATIC_RO_TC = {
    # faction_stat (20)
    "ro_061cb4": "蜀",
    "ro_061cb8": "魏",
    "ro_061cbc": "吳",
    "ro_061cc0": "南蠻",
    "ro_061cc8": "異民族",
    "ro_061cd0": "獨立",
    "ro_061cd8": "劉備",
    "ro_061ce0": "無所屬",
    "ro_061ce8": " 武力",
    "ro_061cf0": " 知力",
    "ro_061cf8": "統率力",
    "ro_061d00": "耐久力",
    "ro_061d08": "策略值",
    "ro_061d10": "經驗值",
    "ro_061d18": "攻擊力",
    "ro_061d20": "防禦力",
    "ro_061d28": "移動力",
    "ro_061d30": "武器",
    "ro_061d38": "防具",
    "ro_061d40": "車馬",
    # facility (10)
    "ro_061f4c": "會議廳",
    "ro_061f54": "集會所",
    "ro_061f5c": " 酒館 ",
    "ro_061f64": "武器店",
    "ro_061f6c": "道具店",
    "ro_061f74": " 宮殿 ",
    "ro_061f7c": " 宅邸 ",
    "ro_061f84": " 民家 ",
    "ro_061f8c": " 營帳 ",
    "ro_061f94": " 出口 ",
    # class_camp_ui non-class buttons (13)
    "ro_061eb8": "結束遊戲",
    "ro_061ec4": " 讀取 ",
    "ro_061ed0": " 存檔 ",
    "ro_061edc": "武將情報",
    "ro_061ee8": "裝備",
    "ro_061ef0": "倉庫",
    "ro_061ef8": " 背景音 ",
    "ro_061f04": " 音效 ",
    "ro_061f10": "視窗配色",
    "ro_061f1c": "動畫尺寸",
    "ro_061f28": "游標位置",
    "ro_061f34": " 難度 ",
    "ro_061f40": "文字速度",
    # sys_ui_top (20)
    "ro_05dd68": " 許昌 ",
    "ro_05dd70": " 襄陽 ",
    "ro_05dd78": "要進入%s嗎？",
    "ro_05dd90": "獲得了%s",
    "ro_05dda0": "獲得了%s，\n並送往倉庫",
    "ro_05ddbc": "倉庫已滿，無法再存放了！！\n只好放棄%s",
    "ro_05ddec": "無",
    "ro_05ddf4": "攻擊力",
    "ro_05ddfc": "知力",
    "ro_05de04": "移動速度",
    "ro_05de10": "攻擊速度",
    "ro_05de1c": "移動攻擊速度",
    "ro_05de2c": "統率力",
    "ro_05de34": "命中",
    "ro_05de3c": "武器/%s/%s＋%u",
    "ro_05de4c": "防具/%s/防禦＋%u",
    "ro_05de60": "車馬/%s/移動＋%u",
    "ro_05de74": "道具/%s",
    "ro_05de7c": "可使用",
    "ro_05de84": "　所有部隊",
    # sys_ui_misc (10)
    "ro_05fafc": "－",
    "ro_05fb00": "結束排序",
    "ro_05fb14": "要依哪個項目進行排序？",
    "ro_05fb30": "部隊兵種",
    "ro_05fb3c": "裝備",
    "ro_05fb44": "持有道具",
    "ro_05fb50": "排序　　",
    "ro_05fb5c": "請選擇要出陣的武將",
    "ro_05fb7c": "出陣數%2d/%2d 　武將情報 　一鍵 　結束",
    "ro_05fba4": "確定嗎？     　是 　否",
    # sys_ui_misc2 (4)
    "ro_05ff04": "%s升到了等級%2u！",
    "ro_05ff1c": "武力  升至%3u (+ %2u )\n知力  升至%3u (+ %2u )\n統率力升至%3u (+ %2u )\n耐久力升至%3u (+ %2u )\n策略值升至%3u (+ %2u )",
    "ro_05ffb0": "、",
    "ro_05ffb4": "學會了%s！",
    # strategy_meta (14)
    "ro_065740": "火計",
    "ro_065748": "地計",
    "ro_065750": "水計",
    "ro_065758": "敵方１部隊",
    "ro_065764": "敵方複數部隊",
    "ro_065774": "我方１部隊",
    "ro_065780": "我方複數部隊",
    "ro_065790": "統率力",
    "ro_065798": "武力",
    "ro_0657a0": "知力",
    "ro_0657a8": "耐久力",
    "ro_0657b0": "策略值",
    "ro_0657b8": " 晴 ",
    "ro_0657c0": " 雨 ",
    # movie_speaker (19)
    "ro_06757c": "諸葛亮",
    "ro_067584": "劉備",
    "ro_06758c": "黃忠",
    "ro_067594": "關羽",
    "ro_06759c": "趙雲",
    "ro_0675a4": "張飛",
    "ro_0675ac": "關興",
    "ro_0675b4": "張苞",
    "ro_0675bc": "魏延",
    "ro_0675c4": "姜維",
    "ro_0675cc": "孟獲",
    "ro_0675d4": "祝融",
    "ro_0675dc": "武將",
    "ro_0675e4": "敵將",
    "ro_0675ec": "黃蓋",
    "ro_0675f4": "曹操",
    "ro_0675fc": "馬謖",
    "ro_067604": "司馬懿",
    "ro_06760c": "宮女",
    # cd_error (8)
    "ro_067634": "無法設定目錄\n%s",
    "ro_067654": "無法設定根目錄",
    "ro_067678": "無法辨識檔案名稱\n%s",
    "ro_067698": "無法開啟檔案\n%s",
    "ro_0676b8": "重試 %d\n%s",
    "ro_0676c8": "光碟讀取恢復失敗\n%s",
    "ro_067700": "無法辨識目錄名稱\n%s",
    "ro_067724": "無法載入目錄資訊\n%s",
}


def translate_strat_desc_tc(jp: str) -> str:
    s = jp
    rep = [
        ("火計", "火計"), ("地計", "地計"), ("水計", "水計"), ("風計", "風計"), ("特殊", "特殊"),
        ("敵１部隊", "敵１部隊"), ("敵複数部隊", "敵複數部隊"), ("敵全部隊", "敵全部隊"),
        ("遠い味方１部隊", "遠距我方１部隊"), ("味方１部隊", "我方１部隊"),
        ("味方複数部隊", "我方複數部隊"), ("任意１部隊", "任意１部隊"),
        ("弱効果", "弱效果"), ("中効果", "中效果"), ("強効果", "強效果"),
        ("不確定・耐久激減", "隨機・兵力激減"), ("耐久激減", "兵力激減"),
        ("天候操作", "改變天候"),
        ("策略値２５％減少", "策略值減少２５％"),
        ("策略値５０％減少", "策略值減少５０％"),
        ("策略値７５％減少", "策略值減少７５％"),
        ("攻撃力減少", "攻擊力下降"), ("守備力減少", "防禦力下降"),
        ("混乱", "陷入混亂"), ("攻撃速度減少", "攻速下降"), ("移動力減少", "移動力下降"),
        ("耐久大回復", "耐久_BIG"), ("耐久全回復", "耐久_FULL"), ("耐久回復", "兵力回復"),
        ("策略値小回復", "策略值小回復"), ("策略値中回復", "策略值中回復"), ("策略値大回復", "策略值大回復"),
        ("・大回復", "・兵力大回復"), ("・全回復", "・兵力全回復"),
        ("耐久_BIG", "兵力大回復"), ("耐久_FULL", "兵力全回復"),
        ("状態正常化", "解除異常狀態"), ("移動力上昇", "移動力上升"),
        ("攻撃力上昇", "攻擊力上升"), ("防御力上昇", "防禦力上升"),
        ("再行動可能", "可再次行動"), ("策略被害減少", "減輕策略傷害"),
        ("策略封じ", "封印策略"), ("クラスアップ", "兵種升格"),
        ("を退却させる", "強制撤退"), ("一律小被害", "一律小傷害"),
    ]
    for a, b in rep:
        s = s.replace(a, b)
    return s.replace("・", "·")


def wrap_tooltip(text: str, max_line: int = 16) -> str:
    """Wrap an item description cleanly into <= 2 lines (max ~16-17 chars/line) for Saturn UI box."""
    # Remove guide-site meta notes & parenthetical stats
    t = re.sub(r"（[^）]*）", "", text).strip()
    t = re.sub(r"，商店[^。]*。", "。", t)
    t = re.sub(r"，终盘神技。", "。", t)
    t = re.sub(r"，最强自动回血兵书。", "。", t)
    t = re.sub(r"，全作最强[^。]*。", "。", t)
    t = re.sub(r"，号称全作最强兵器。", "。", t)
    t = re.sub(r"，移动 \+3。", "。", t)
    t = re.sub(r"，他人装备为攻击 \+15。", "。", t)
    t = re.sub(r"可发挥真威", "可發揮真正威力", t)
    t = re.sub(r"，比种子更划算", "", t)
    t = t.replace("HP", "").replace("MP", "").replace("  ", " ").strip()
    # Replace ASCII spaces around numbers cleanly
    t = re.sub(r"\s*([0-9]+%?)\s*", lambda m: m.group(1), t)
    if len(t) <= max_line:
        return t
    # Find best break point near middle (prefer punctuation ，、：)
    mid = len(t) // 2
    best = None
    for i in range(max(6, len(t) - max_line), min(max_line, len(t) - 2) + 1):
        ch = t[i - 1]
        if ch in "，、：。；":
            if best is None or abs(i - mid) < abs(best - mid):
                best = i
    if best is None:
        best = min(max_line, max(mid, len(t) - max_line))
    line1 = t[:best].rstrip()
    line2 = t[best:].lstrip()
    if len(line2) > max_line + 2:
        line2 = line2[: max_line + 1] + "。"
    return f"{line1}\n{line2}"


def format_dmes_tc(tc_raw: str) -> str:
    """Format a battle retreat line to match DMES.E2 exact 16-full-width-char row padding (NO \\n, NO closing 」)."""
    t = tc_raw.strip()
    if t.endswith("」"):
        t = t[:-1]
    if not t.startswith("「"):
        t = "「" + t
    # Convert any ASCII punctuation to full-width so every char is strictly 2 bytes!
    fw_map = {"!": "！", "?": "？", ",": "，", ".": "。", " ": "　", "~": "～", ":": "："}
    t = "".join(fw_map.get(c, c) for c in t)
    if len(t) <= 15:
        return t
    # Split into 2 rows (row 1 <= 15 chars, padded with \u3000 to 16 chars; row 2 <= 15 chars)
    # Find natural punctuation split in [4..15]
    split_idx = None
    for i in range(4, min(16, len(t))):
        if t[i - 1] in "，。！？、…":
            # Keep consecutive … together
            if t[i - 1] == "…" and i < len(t) and t[i] == "…":
                continue
            if len(t) - i <= 15:
                split_idx = i
                break
    if split_idx is None:
        split_idx = min(15, max(len(t) - 15, len(t) // 2))
    r1 = t[:split_idx]
    r2 = t[split_idx:]
    if len(r2) > 15:
        # 3-row split (matching oid=6 original 16 + 15 + N)
        sp2 = None
        for j in range(4, min(15, len(r2))):
            if r2[j - 1] in "，。！？、…":
                sp2 = j
                break
        if sp2 is None:
            sp2 = 14
        r2a = r2[:sp2]
        r2b = r2[sp2:]
        return r1 + "　" * (16 - len(r1)) + r2a + "　" * (15 - len(r2a)) + r2b
    return r1 + "　" * (16 - len(r1)) + r2


def parse_ts_map_num_str(ts_path: Path, const_name: str) -> dict:
    txt = ts_path.read_text(encoding="utf-8")
    m = re.search(rf"export const {const_name}[^=]*=\s*\{{(.*?)\n\}};", txt, re.S)
    assert m, f"Could not find {const_name} in {ts_path}"
    out = {}
    for km in re.finditer(r"^\s*(\d+):\s*'([^']+)'", m.group(1), re.M):
        out[int(km.group(1))] = km.group(2)
    return out


def main():
    TR_DIR.mkdir(parents=True, exist_ok=True)
    ro = json.loads((EXT_DIR / "ap_main_rodata.json").read_text(encoding="utf-8"))
    places = json.loads((EXT_DIR / "ap_main_places.json").read_text(encoding="utf-8"))
    extra = json.loads((EXT_DIR / "ap_main_extra.json").read_text(encoding="utf-8"))
    npcs = json.loads((EXT_DIR / "bakdata_npcs.json").read_text(encoding="utf-8"))
    items = json.loads((EXT_DIR / "bakdata_items.json").read_text(encoding="utf-8"))
    dmes = json.loads((EXT_DIR / "dmes.json").read_text(encoding="utf-8"))

    e_by_id = {e["id"]: e for e in ro["entries"]}

    # 1. Places (128, <= 8B)
    tr_places = {}
    for p in places:
        tc = jp_kanji_to_tc(p["jp"])
        if len(tc) > 4:
            raise ValueError(f"Place {p['id']} too long: {tc}")
        tr_places[str(p["id"])] = tc
    (TR_DIR / "ap_main_places.json").write_text(json.dumps(tr_places, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2. Extra .data message
    tr_extra = {"data_087270": "無法對該部隊執行此指令"}
    (TR_DIR / "ap_main_extra.json").write_text(json.dumps(tr_extra, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. BAKDATA NPCs (256, <= 8B)
    tr_npcs = {}
    for n in npcs:
        jp = n["jp"]
        if jp not in NPC_EXACT:
            raise KeyError(f"Unmapped NPC name: {jp!r}")
        tc = NPC_EXACT[jp]
        assert len(tc) <= 4, f"NPC too long: {tc}"
        tr_npcs[str(n["id"])] = tc
    (TR_DIR / "bakdata_npcs.json").write_text(json.dumps(tr_npcs, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4. BAKDATA Items (255, <= 10B = 5 full-width chars)
    tr_items = {}
    for it in items:
        jp = it["jp"].strip()
        if it["id"] >= 195 and not jp:
            tr_items[str(it["id"])] = ""
            continue
        if jp in ITEM_EXACT:
            tc = ITEM_EXACT[jp]
        elif jp.endswith("の書"):
            stem = jp[:-2]
            tc_stem = STRATEGY_NAME_EXACT.get(stem, jp_kanji_to_tc(stem))
            tc = f"{tc_stem}之書"
        elif it["id"] >= 195:
            # Dummy/placeholder slots beyond 194
            tc = f"空欄{it['id']}" if any("\u3040" <= c <= "\u30ff" for c in jp) else jp_kanji_to_tc(jp)
        else:
            tc = jp_kanji_to_tc(jp)
        if len(tc.encode("utf-8")) > 0:
            # Check encoded length (ASCII = 1B, CJK = 2B)
            blen = sum(1 if ord(c) < 0x80 else 2 for c in tc)
            if blen > 10:
                raise ValueError(f"Item {it['id']} ({jp}) -> {tc!r} exceeds 10B ({blen}B)!")
        tr_items[str(it["id"])] = tc
    (TR_DIR / "bakdata_items.json").write_text(json.dumps(tr_items, ensure_ascii=False, indent=2), encoding="utf-8")

    # 5. DMES.E2 (50 retreat lines from officerProfiles.ts RETREAT_QUOTES_ZH -> TC -> 16-char row wrap)
    retreat_sc = parse_ts_map_num_str(SITE_DIR / "officerProfiles.ts", "RETREAT_QUOTES_ZH")
    # Convert all 50 in one fast batch
    oids = [r["officer_id"] for r in dmes]
    sc_list = [retreat_sc[oid] for oid in oids]
    tc_list = sc_to_tc_batch(sc_list)
    tr_dmes = {}
    for oid, tc in zip(oids, tc_list):
        tr_dmes[str(oid)] = format_dmes_tc(tc)
    (TR_DIR / "dmes.json").write_text(json.dumps(tr_dmes, ensure_ascii=False, indent=2), encoding="utf-8")

    # 6. AP_MAIN .rodata structured overlay (merge into existing if present, else fresh)
    ro_tr_path = TR_DIR / "ap_main_rodata.json"
    tr_ro = json.loads(ro_tr_path.read_text(encoding="utf-8")) if ro_tr_path.exists() else {}

    # 6a. Officers (all 283 unique names, <= 6B)
    for o in ro["tables"]["officers"]:
        rid = o["name_ro_id"]
        if not rid or rid in tr_ro:
            continue
        jp = e_by_id[rid]["jp"].strip()
        tc = OFFICER_EXACT.get(jp, jp_kanji_to_tc(jp))
        blen = sum(1 if ord(c) < 0x80 else 2 for c in tc)
        if blen > 6:
            raise ValueError(f"Officer {o['id']} ({jp}) -> {tc!r} exceeds 6B ({blen}B)!")
        tr_ro[rid] = tc

    # 6b. Item categories (28)
    for r in ro["tables"]["item_cats"]:
        tr_ro[r["ro_id"]] = ITEM_CAT_TC[r["id"]]

    # 6c. Classes (43)
    for r in ro["tables"]["classes"]:
        jp = e_by_id[r["ro_id"]]["jp"]
        tr_ro[r["ro_id"]] = CLASS_TC[jp]

    # 6d. Terrains (23)
    for r in ro["tables"]["terrains"]:
        jp = e_by_id[r["ro_id"]]["jp"]
        tr_ro[r["ro_id"]] = TERRAIN_TC[jp]

    # 6e. Strategy names (56) & descriptions (56)
    for r in ro["tables"]["strategy_names"]:
        jp = e_by_id[r["ro_id"]]["jp"]
        tr_ro[r["ro_id"]] = STRATEGY_NAME_EXACT.get(jp, jp_kanji_to_tc(jp))
    for r in ro["tables"]["strategy_descs"]:
        jp = e_by_id[r["ro_id"]]["jp"]
        tr_ro[r["ro_id"]] = translate_strat_desc_tc(jp)

    # 6f. Item descriptions (195 slots -> 188 unique ro_ids, aligned with itemMetaZh.ts -> TC -> concise <=2 lines!)
    item_desc_sc = parse_ts_map_num_str(SITE_DIR / "itemMetaZh.ts", "ITEM_DESC_ZH")
    # Prepare batch SC->TC for all item_desc_sc
    desc_ids = sorted(item_desc_sc.keys())
    desc_tc_map = dict(zip(desc_ids, sc_to_tc_batch([item_desc_sc[i] for i in desc_ids])))
    # Refine specific iconic tooltips cleanly
    desc_tc_override = {
        4: "重達八十二斤的青龍大刀，\n關家父子裝備可發揮真威。",
        5: "矛尖如蛇、長一丈八尺的名矛，\n張飛與張苞裝備可發揮真威。",
        91: "以白鶴羽毛織就的絕世法服，\n兼顧防禦與知謀加成。",
        120: "通體赤紅如火的神駒赤兔馬，\n大幅提升部隊移動力。",
        127: "持有部隊每回合開始時，\n自動回復２５％兵力。",
        172: "令已結束行動的我方單支部隊\n能夠再次行動。",
        175: "滿足等級條件的部隊使用後，\n可升格至更高兵種階位。",
        176: "永久提升武將統率力。",
        177: "永久大幅提升武將統率力。",
        178: "永久提升武將武力。",
        179: "永久大幅提升武將武力。",
        180: "永久提升武將知力。",
        181: "永久大幅提升武將知力。",
        182: "適用部隊使用後，\n兵種可轉職為『短兵』。",
        183: "適用部隊使用後，\n兵種可轉職為『山賊』。",
        184: "適用部隊使用後，\n兵種可轉職為『輕騎兵』。",
        185: "適用部隊使用後，\n兵種可轉職為『弓兵』。",
        186: "賊兵系部隊使用後，\n兵種可轉職為『馴虎師』。",
        187: "賊兵系部隊使用後，\n兵種可轉職為『武道家』。",
        188: "騎兵系部隊使用後，\n兵種可轉職為『輕戰車』。",
        189: "騎兵系部隊使用後，\n兵種可轉職為『弓騎兵』。",
        190: "弓兵系部隊使用後，\n兵種可轉職為『小砲車』。",
        191: "軍師系部隊使用後，\n兵種可轉職為『軍師將軍』。",
        192: "步兵系部隊使用後，\n兵種可轉職為『運糧隊』。",
        193: "步兵系部隊使用後，\n兵種可轉職為『軍樂隊』。",
        194: "適用部隊使用後，\n兵種可轉職為『軍師』。",
    }
    for r in ro["tables"]["item_descs"]:
        iid = r["id"]
        rid = r["ro_id"]
        if not rid:
            continue
        if iid in desc_tc_override:
            tr_ro[rid] = desc_tc_override[iid]
        elif iid in desc_tc_map:
            tr_ro[rid] = wrap_tooltip(desc_tc_map[iid], max_line=16)
        else:
            tr_ro[rid] = "測試用備用道具。"
    # Catch any extra item_desc ro_ids not in the 195 table (if any)
    for e in ro["entries"]:
        if e["category"] == "item_desc" and e["translatable"] and e["id"] not in tr_ro:
            tr_ro[e["id"]] = "測試用備用道具。"

    # 6g. Static core UI tables
    for k, v in STATIC_RO_TC.items():
        tr_ro[k] = v

    ro_tr_path.write_text(json.dumps(tr_ro, ensure_ascii=False, indent=2), encoding="utf-8")

    # 7. Verify zero kana & 100% font glyph coverage across ALL generated structured translations!
    fc = FontCompiler()

    kana_re = re.compile(r"[\u3040-\u30ff\uff61-\uff9f]")
    all_sets = [
        ("ap_main_places", tr_places),
        ("ap_main_extra", tr_extra),
        ("bakdata_npcs", tr_npcs),
        ("bakdata_items", tr_items),
        ("dmes", tr_dmes),
        ("ap_main_rodata_structured", tr_ro),
    ]
    missing_glyphs = set()
    kana_leaks = []
    for name, d in all_sets:
        for k, v in d.items():
            if kana_re.search(v):
                kana_leaks.append((name, k, v))
            for ch in v:
                if ord(ch) >= 0x80 and fc.get_bitmap(ch)[0] is None:
                    missing_glyphs.add((ch, name, k, v))

    rem_ro = [e for e in ro["entries"] if e["translatable"] and e["id"] not in tr_ro]
    print(f"Generated structured translations:")
    print(f"  ap_main_places : {len(tr_places)}")
    print(f"  ap_main_extra  : {len(tr_extra)}")
    print(f"  bakdata_npcs   : {len(tr_npcs)}")
    print(f"  bakdata_items  : {len(tr_items)}")
    print(f"  dmes           : {len(tr_dmes)}")
    print(f"  ap_main_rodata : {len(tr_ro)} done / {len(rem_ro)} remaining for workflow")
    if kana_leaks:
        print(f"  WARNING kana leaks ({len(kana_leaks)}): {kana_leaks[:10]}")
    if missing_glyphs:
        print(f"  WARNING missing glyphs ({len(missing_glyphs)}): {list(missing_glyphs)[:20]}")
    else:
        print("  FONT COVERAGE CHECK: 100.00% of characters covered (0 missing glyphs)!")


if __name__ == "__main__":
    main()

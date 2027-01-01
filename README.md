# 《三國志孔明傳》SEGA SATURN 繁體中文漢化工程 v1.0.0

> **Sangokushi Koumeiden (Japan, `T-7629G V1.000`) — Traditional Chinese Localization & Open-Source ROM Hacking Toolchain**  
> 作者：**isan**（[B 站主頁](https://space.bilibili.com/7878035)）

本倉庫開源世嘉土星（SEGA SATURN）經典戰棋名作 **《三國志孔明傳》（日版 `T-7629G V1.000`）** 的**全套繁體中文漢化工具鏈、12,618 條全劇本／系統譯文 JSON、SH-2 雙字庫掛鉤、無損 Mode 1 光碟重建器與自動化回歸測試套件**。

> ⚠️ **重要聲明（請先閱讀）**  
> 本倉庫**僅提供原創開源漢化工具鏈、繁體中文譯文資料、圖形重繪腳本與說明文件，絕不包含任何光榮（KOEI）／世嘉（SEGA）原版遊戲光碟鏡像（ROM / ISO / BIN）、解包原檔或土星 BIOS**。構建光碟前請自備合法備份的正版日文原版鏡像（Redump 標準雙軌 BIN/CUE）。
>
> 🧪 **測試狀態與 Bug 回饋**  
> 本版已完成全部 12,618 條譯文自動化檢核、SH-2 全部 2,836 字形實跑校驗、ECMA-130 全 213,681 扇區 0 錯誤校驗與多場景無頭模擬器實機驗證，但**尚未完成全主線多分支通關實測**。遊玩過程中如遇任何錯字、換行溢出、顯示異常或運行問題，歡迎透過 **[GitHub Issues](../../issues)** 或在 **[B 站私信作者](https://space.bilibili.com/7878035)** 回饋（建議附上截圖與模擬器／實機環境）。

---

## 📸 世嘉土星實機畫面預覽

| 標題畫面（重繪金飾「請按開始鍵」＋署名） | 標題藍底 `CONFIG` 圖片選單繁體化 |
| :---: | :---: |
| ![標題畫面](docs/previews/01_title.png) | ![標題設定選單](docs/previews/02_config_blue.png) |

| 營地綠底「功能→設定」圖片選單繁體化 | 存檔記憶庫系統介面（`AP_MAIN.PRG`） |
| :---: | :---: |
| ![營地設定選單](docs/previews/03_config_green.png) | ![存檔介面](docs/previews/08_backup_ram.png) |

| 許昌宮殿劇情對話（`SNR0`） | 新野城鎮地圖與設施選單 |
| :---: | :---: |
| ![許昌宮殿對話](docs/previews/04_palace_dialogue.png) | ![新野城鎮地圖](docs/previews/05_xinye_town.png) |

| 武將名冊總表與排序提示 | 諸葛亮裝備頁（保留原版片假名讀音欄） |
| :---: | :---: |
| ![武將名冊總表](docs/previews/06_officer_roster.png) | ![諸葛亮裝備介面](docs/previews/07_equip_screen.png) |

---

## ✨ v1.0.0 核心特性一覽

- **全遊戲可讀文本 100.00% 繁體中文化（12,618 / 12,618 條，0 假名殘留、0 缺字、0 printf 不符）**：
  - `AP_MAIN.PRG` `.rodata`（1,572 條）：系統選單、存檔管理、戰鬥指令／紀錄、283 名武將姓名、43 兵種、23 地形、56 策略名與說明、188 條道具說明、27 篇勢力簡報、191 條過場動畫字幕與 19 名說話者（自動原位寫入 1,462 條＋指標重定位 110 條）。
  - `AP_MAIN.PRG` 地名與獨立提示（129 條）：128 處城鎮／戰場地名＋指令提示。
  - `SNR/BAKDATA.E2`（511 條）：256 名 NPC＋195 件正式道具＋60 件開發廢案／彩蛋道具。
  - `SNR/DMES.E2`（50 條）：全部 50 條武將敗退台詞（嚴格滿足原版 `add #2, r4` 偶數字節與無 `0x73` 限制、16 字滿寬排版）。
  - `SNR/IP.E2`（364 條）：全部 5 區塊城鎮／營帳民眾與將士對話。
  - `SNR/SNR0~5D/M.E2`（9,992 條）：全六卷主線、支線、單挑、選項、勝利條件與章節標題（100% 精確腳本位元組碼偏移重定位，零覆蓋、零越界）。
- **對話框滿寬排版與智慧翻頁優化（`tools/reflow_translations.py`）**：
  - 依土星對話框硬體寬度（有頭像框 `15` 全形字、無頭像營帳框 `18` 全形字、道具說明 `17` 全形字）與 3 行翻頁規則重排 **5,259 條**譯文（零字詞改動）：徹底修復 **465 處**多氣泡翻頁錯位與 **39 處**右邊框超寬風險，並以智能折衷策略自動合併 **622 處**日版因假名過長被迫拆頁的連貫長句，同時 100% 保留原版刻意留空行的戲劇停頓演出。
- **1:1 原生點陣字庫 + SH-2 雙字庫掛鉤（零模糊、零陰影切邊）**：
  - 採用開源 **文泉驛點陣宋體 15px**（構建時自動從官方 Release 下載並核對 SHA-256），透過純 Python TrueType `glyf` 輪廓 1:1 精確提取 `14×14` 點陣（完整覆蓋全部 **2,836 / 2,836** 繁中用字，含 `郃、郿、巂、闓、璝、綝、釭` 等三國罕見字，**0 回退、0 缺字**），天然保留第 15 行與第 15 列空白給土星 `(+1, +1)` 硬體陰影。
  - 掛鉤 `AP_MAIN.PRG` `VA 0x002087E4`（`find_kanji_index`）跳轉至 `VA 0x002EB400` 無堆疊、防下溢雙字庫二分搜尋（Bank 0 沿用原字庫槽 `2,172` 字＋Bank 1 置於 Work RAM-L 尾端 `664` 字），`.bss` 區域 100% 未動，Work RAM-L 尾端仍餘 **57 KB** 空間。
  - 依全劇本字頻自動將前 83 個高頻漢字配置至 `0x829F..0x82F1` 啟用 `SNR*M.E2` 單字節壓縮，使全六卷劇本體積全數低於原版日文。
- **標題與設定圖片無痕重繪（`GRP/NL.BIN` 原位等長修補）**：
  - 標題畫面（Entry 3）加上柔銀細斜體署名 `漢化：isan 2026-12-31`。
  - 重繪標題 `PRESS START BUTTON` 精靈圖（Entry 8）：修正原版 VDP1 色盤 7/8 號色導致的螢光綠／紫雜邊，改以原色盤帝王金＋純白＋炭黑陰影重繪上下金線＋「請按開始鍵／PRESS START」。
  - 標題藍底 `CONFIG`（Entry 15）與營地綠底「設定」（Entry 16）兩張 4bpp 預渲染圖片皆已無痕修補大理石底紋並以文泉驛 15px 繁體重繪，全部黃色游標箭頭 0 偏移精準對齊。
  - 依設計保留裝備／武將詳情頁右側原版半形片假名讀音欄（維持五十音排序相容）。
- **無損 Mode 1 BIN/CUE 重建與全扇區 ECC 校驗**：
  - 完整保留 `IP.BIN`、ISO9660 PVD、Path Tables、目錄結構與 `Track 2` CDDA 音軌，以 C 語言實作的 ECMA-130 Mode 1 編碼器重算全部 **213,681 個扇區**的 EDC 與 P/Q ECC（`0 mismatches`），經原始 502 MB 光碟回環測試達 **100.00% 位元一致**。

---

## 🔍 所需原版日文光碟校驗資訊（Redump 標準）

請自備正版日版《三國志孔明傳》（`T-7629G V1.000`）雙軌 BIN/CUE 鏡像，放於任意資料夾中（構建過程對原檔**全程唯讀**）：

| 軌道檔案 | 檔案大小 | SHA-256 |
| :--- | ---: | :--- |
| `Sangokushi Koumeiden (Japan) (Track 1).bin` | `502,601,232` B | `d1743dd368a811ba061ca216dcf917d2b6dd9e45656f92c6aa212ecb38f8ca55` |
| `Sangokushi Koumeiden (Japan) (Track 2).bin` | `3,880,800` B | `0e5c16977bdd6faf9819bb917f4e2bfc6b98a3f27ed32106c429a3748e151246` |

---

## 🚀 一鍵從源碼建置繁中光碟（macOS / Linux）

### 環境需求
- Python 3.8+（僅使用標準庫，**零第三方 pip 套件依賴**）
- C 編譯器（`clang` 或 `gcc`，用於自動編譯 `tools/ecc_mode1.c`）

### 建置指令

```bash
# 1. Clone 本倉庫
git clone https://github.com/isanli-0926/sangokushi-koumeiden-ss-tc.git
cd sangokushi-koumeiden-ss-tc

# 2. 一鍵建置繁體中文光碟（約 15 秒完成）
# 會自動編譯 ecc_mode1、下載開源文泉驛 15px 字庫（核對 SHA-256）、解包原盤、修補並校驗全部 213,681 扇區
python3 tools/build_rom.py --orig-dir "/path/to/Sangokushi Koumeiden (Japan)"

# （選用）建置「原版 Bug 修復版」繁中光碟（保留原版難度與經典良性秘技，僅修復 6 項原盤實錘 Bug）
python3 tools/build_rom.py --profile bugfix --name Koumeiden_TC_bugfix --orig-dir "/path/to/Sangokushi Koumeiden (Japan)"

# （選用）建置「模組化加強版」繁中光碟（內建 Bug 修復基底＋開局模組開關選單＋全部 6 大加強模組）
python3 tools/build_rom.py --profile enhanced --name Koumeiden_TC_enhanced --orig-dir "/path/to/Sangokushi Koumeiden (Japan)"
```

完成後即可在 `dist/` 取得可直接運行的光碟鏡像：
- 純淨漢化版（`--profile vanilla`，預設）：`dist/Koumeiden_TC.cue`
- 原版 Bug 修復版（`--profile bugfix`）：`dist/Koumeiden_TC_bugfix.cue`
- 模組化加強版（`--profile enhanced`）：`dist/Koumeiden_TC_enhanced.cue`

### 🛠️ 選用模組：原版 Bug 修復包（`--profile bugfix`）

透過 `tools/mods/bugfix.py` 以可插拔模組實作，**原版數值、難度與三大經典良性秘技（雙青龍偃月刀、雙軍樂隊互刷經驗、撤退保留經驗）100% 原樣保留**，僅針對 SH-2 反彙編實錘的 6 項原盤程式／資料缺陷進行精準修復：

| 編號 | 修復項目 | 說明 |
| :--- | :--- | :--- |
| `BUG-01` | 物理閃避率無符號下溢 | 修正 `VA 0x0021D4D4` 高敏捷高階防守方 `100 - dodge < 0` 下溢成 `0xFFFFFFxx` 反而變成 **100% 必中**的嚴重 Bug，改為有符號運算並保底 `[5%, 100%]` 命中率。 |
| `BUG-02` | 格擋減傷分支寫反與位元組回繞 | 修正 `VA 0x0021D5C2` 格擋條件跳轉反轉（原版 `防 > 攻` 零減傷、`防 <= 攻` 反而誤減傷最高 50%）及 `0x0021D5EE` 差值超過 255 回繞問題。 |
| `BUG-03` | 空部隊越界哨兵死碼（全盤 3 處） | 修正 `0x0021D488`（物理傷害）、`0x00221BCC`（策略修正）、`0x0023F33C`（戰場狀態/HP 事件）對 `extu.b(0xFF)` 誤與 `0x0000FFFF` 判等導致越界讀寫 RAM 的 Bug。 |
| `BUG-04` | 裝備加成槽位迴圈不一致 | 統一攻／防／智／移動（`0x00211852` 等 4 處）與敏捷／UI 面板一致僅掃描前 3 格裝備槽（`0..2`）；四本回血兵書（`0x0021D7C2`）維持全 13 格掃描不變。 |
| `BUG-05` | 食糧隊→物資隊轉職技能斷層 | 修正 `0x00284734` 策略學習表，使 `物資隊(28)` 完整繼承 `食糧隊(27)` 全部 10 項回復／援軍／施療策略並保留既有技能（共 19 項）。 |
| `BUG-06` | 漏放絕版策略書補回商店 | 將原盤全流程 0 來源的 2 本正式定價策略書（`#139 大山嵐之書`、`#145 大洪水之書`，各 7,000 金）補回五丈原與函谷關道具店。 |

### 🌟 選用模組：模組化加強版（`--profile enhanced`）

建立在 `bugfix` 基底之上，並於標題畫面選擇「從頭開始」時彈出**原生土星模組開關選單**（支援一鍵切換「完整加強版（全開）」／「純修原版（全關）」與 6 項獨立開關，寫入各存檔槽獨立記憶，完全相容舊版存檔；嚴格保留原版三大良性秘技，不改動任何武將原始兵種，亦不加入快進與 6 個隱藏策略）：

| 模組名 | 實作檔案 | 內容摘要 |
| :--- | :--- | :--- |
| `newgame_menu` | `tools/mods/newgame_menu.py` | 標題「從頭開始」彈出原生模組設定介面（按 B 返回標題）；按存檔獨立持久化開關與 17 位元 99,999 金錢（完全隱藏佔位槽位）。 |
| `legendary_passives` | `tools/mods/legendary_passives.py` | 補完原盤預留未寫的 `7 / 9 / 10 / 11` 四組共 11 件神器被動特效（物理必中＋赤兔山林地形 1 消、鋸齒刀無視 25% 防禦、暴率 +15% 與 1.35× 暴傷、免暴／免混亂中毒／策傷 -25%），並更新 11 件道具說明。 |
| `horse_archer_t3` | `tools/mods/horse_archer_t3.py` | 新增弓騎系三階「**連弩騎兵**（`#43`）」：`#16 弩騎兵` Lv.30 可升格，移 7／速 7／射程 3，解鎖全系列連弩（`#60..#65`），含定製 **B1 版「白馬銀鎧・近衛連弩」** 地圖精靈（`HEX/HEXU.BIN`）與三連箭雨戰鬥動畫（`HEX/HEXC.BIN`），並將策略表安全擴充至 `56×64`。 |
| `ally_stats` / `enemy_stats` | `tools/mods/stat_presets.py` | 我方 41 名冷門／輔助／北伐／南蠻武將與敵方 37 名中後期名將 Boss 四維精調（頂級主力與雜兵不動，**0 兵種改動**）。 |
| `fangshifu_drop` | `tools/mods/fangshifu_drop.py` | 將原盤絕版仙袍 `#90 方士服` 投入三章二幕街亭撤退戰必經寶箱（`SNR3D.E2+0x8FAD`，史實／IF 雙線皆可取得，動態服從開局開關）。 |
| `qol` | `tools/mods/qol.py` | 劇情離隊自動卸裝回倉庫（含主裝 `0..2` 與背包 `3..12`，保護雙青龍偃月刀）、金錢上限 `99,999`、孔明壽命 1.5 倍（`270/150/120`，上限 `300`）、城鎮／名冊／狀態介面即時顯示孔明壽命。 |

### 執行全套自動化回歸測試

```bash
# 驗證 12,618 條譯文覆蓋率、二進位邊界、SH-2 迷你解譯器實跑全部 2,836 字形、以及 Mode 1 全扇區 ECC
KOUMEIDEN_ORIG_DIR="/path/to/Sangokushi Koumeiden (Japan)" python3 tests/test_full_rom.py

# 若建置了 --profile bugfix，可執行 SH-2 機器碼前後對照與良性秘技保留專項測試
python3 tests/test_bugfixes.py

# 若建置了 --profile enhanced，可執行全套 Step 2 SH-2 虛擬機指令級實跑測試
python3 tests/test_enhanced.py

# （選用）驗證零翻譯無損回環：證明解包→重組 SNR0~5D/M、IP.E2、DMES.E2、BAKDATA.E2 達 100% 位元一致
python3 tools/repack_all.py --verify-identity
```

### 自訂譯文或更換字體

- **潤色譯文**：直接編輯 `data/translations/*.json` 中任一條目，重新執行 `python3 tools/build_rom.py --orig-dir ...` 約 11 秒即可產出新版光碟。
- **更換字體**：替換 `assets/fonts/` 下的 15px/16px 點陣 TTF 並在 `tools/font_builder.py` 指定 `DEFAULT_TTF` 即可一鍵重編（支援自動偵測常見點陣網格）。

---

## 📁 專案目錄結構

```text
├── data/translations/       # 全部 12,618 條繁體中文譯文 JSON（AP_MAIN / BAKDATA / DMES / IP / SNR0~5）
├── docs/previews/           # 世嘉土星模擬器實機驗證截圖（2× 無損最近鄰放大）
├── tools/
│   ├── build_rom.py         # 一鍵端對端建置腳本（編譯 ECC → 下載字庫 → 解包 → 打包 → 校驗）
│   ├── extract_all.py       # 全量精確解包器（含 AP_MAIN 2,753 處指標與 SNR 100% 字節碼覆蓋）
│   ├── repack_all.py        # 全量打包器（含動態字頻壓縮、指標重定位與零翻譯回環驗證）
│   ├── font_builder.py      # 純 Python 1:1 點陣 TTF 輪廓取模與雙字庫編譯器
│   ├── sh2_patcher.py       # SH-2 雙字庫二分搜尋掛鉤與 Work RAM-L 尾端配置器
│   ├── patch_graphics.py    # GRP/NL.BIN 無損修補器（標題署名、PRESS START 與藍／綠 CONFIG 圖）
│   ├── iso_tool.py          # 無損 ISO9660 + BIN/CUE 串流重建工具
│   ├── ecc_mode1.c          # ECMA-130 Mode 1 2352B EDC + P/Q ECC 高速編碼與校驗器
│   ├── tc_validator.py      # 繁中譯文自動檢核器（printf / 假名殘留 / 字庫覆蓋 / 對話框換行）
│   ├── reflow_translations.py # 確定性對話框滿寬重排與 3 行翻頁對齊工具（方案 3 智能折衷）
│   ├── sc2tc.py             # 簡轉繁與三國專名異體校正工具
│   └── mods/                # 可插拔模組化補丁系統（vanilla / bugfix / enhanced 與自訂模組組合）
└── tests/
    ├── test_full_rom.py     # 全量自動化回歸測試套件（譯文、二進位邊界、SH-2 實跑、ECC 校驗）
    ├── test_bugfixes.py     # 原版 Bug 修復 SH-2 實跑前後對照與良性秘技保留驗證套件
    ├── test_enhanced.py     # 模組化加強版 SH-2 虛擬機全功能指令級驗證套件
    ├── test_sh2_hook.py     # 內建週期精確迷你 SH-2 解譯器，直接實跑驗證修補後的字庫檢索碼
    └── saturn_headless.c    # 無頭 libretro（yabause）自動化截圖測試驅動程式
```

---

## 🎮 模擬器與實機運行說明

本光碟鏡像採標準 Redump 雙軌結構與純英文 ASCII 檔名，相容主流土星模擬器與 ODE 硬體（Fenrir / Satiator / Saroo 等）：
- **RetroArch — Beetle Saturn (`mednafen_saturn`)**：推薦，還原度最高（需自備合法日版土星 BIOS `sega_101.bin` 放入 RetroArch `system/` 目錄）。
- **RetroArch — Yabause (`yabause`)**：內建 HLE BIOS，載入 `Koumeiden_TC.cue` 即可直接開機遊玩（以上實機截圖均於此核心實測驗證）。
- **SSF / Kronos / Ymir / Yaba Sanshiro**：均支援直接載入 `.cue`。

---

## 📄 授權協議

本倉庫原創程式碼、工具鏈與繁體中文譯文採 **[MIT License](LICENSE)** 開源發布。  
構建時自動下載之 **文泉驛點陣宋體 15px** 依其上游授權（[WenQuanYi-Bitmap-Song-TTF](https://github.com/AmusementClub/WenQuanYi-Bitmap-Song-TTF)，GPL-2.0 with Font Exception）使用。

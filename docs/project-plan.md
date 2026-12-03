# 樹莓派 4B 會議記錄與會議紀要工具：專案計畫

## 1. 功能

一台小盒子放在會議桌上，在網頁按下「開始」就開始錄音。會議結束後，它會：

1. 儲存錄音檔。
2. 在樹莓派上直接把語音轉成文字，不需要網路。
3. 產生會議紀要：摘要、決議事項、待辦事項（負責人與期限）。
4. 與AI對話，獲取會議中所講的訊息
5. 在會議結束輸出將會議訊息透過graphrag儲存進資料庫
6. 在網頁上顯示所有內容，同一網路下的筆電或手機都能開啟，並可匯出 PDF 或 Markdown。

## 2. 硬體清單

| 項目 | 用途 |
|---|---|
| Raspberry Pi 4B（4GB 或 8GB） | 主機 |
| 128GB microSD 卡 | 作業系統與錄音檔 |
| 官方 5V 3A USB-C 電源 | 穩定供電 |
| USB 麥克風 (改由無硬件暫時改由耳機替代) | 收錄全場聲音 |

> 目前清單沒有實體按鈕，開始／停止錄音改由**網頁上的按鈕**控制（之後若加裝 GPIO 按鈕，可直接接上同一個 API）。

## 3. 軟體架構

| 層級 | 選用 |
|---|---|
| 作業系統 | Raspberry Pi OS Lite（64 位元） |
| 錄音 | `sounddevice` / `arecord` → 16kHz 單聲道 WAV（耳機麥克風或 USB 麥克風皆可） |
| 語音轉文字 | `faster-whisper` 或 `whisper.cpp`，*base* / *small* 模型，int8 量化，在樹莓派上離線執行 |
| 會議紀要 | 大型語言模型 API（例如 Claude API）產生摘要、決議、待辦；離線時用規則式擷取作備援 |
| GraphRAG 知識庫 | `LightRAG` 或 `nano-graphrag`（比微軟 `graphrag` 輕量，適合樹莓派）；圖存成 NetworkX 檔案，向量用 `nano-vectordb`；選配 Neo4j |
| 向量嵌入 | API 嵌入模型，或本機小模型（如 `bge-small`） |
| AI 對話 | 問題 → GraphRAG 查詢（local / global 模式）→ 大型語言模型根據檢索結果回答，並附上逐字稿出處 |
| 後端 | Python + FastAPI，SQLite（會議、逐字稿、紀要） |
| 網頁介面 | HTML + JavaScript 或 Vue：錄音控制、會議列表、紀要、AI 對話視窗 |
| 開機自動啟動 | `systemd` 服務 |

**資料流程：**

```
網頁「開始」→ 錄製 WAV → 網頁「停止」
   → Whisper 分段轉逐字稿
   → 大型語言模型產生會議紀要
   → GraphRAG：擷取人物／專案／決議／待辦等實體與關係 → 寫入知識圖譜＋向量庫
   → SQLite 儲存 → 網頁顯示、匯出 PDF / Markdown
使用者在網頁提問 → GraphRAG 檢索（可跨多場會議）→ AI 回答＋引用出處
```

## 4. 組員分工（5 人）

| 組員 | 角色 | 負責內容 | 交付成果 |
|---|---|---|---|
| **A** | 組長兼系統整合 | 採購零件；設定樹莓派（作業系統、SSH、Wi-Fi）；`systemd` 自動啟動；整合所有模組成完整流程；主持每週會議；統籌期末報告 | 可運作的裝置、`main.py`、部署文件 |
| **B** | 錄音與語音轉文字 | 耳機麥克風設定與測試；錄音模組（開始、停止、暫停）；Whisper 模型安裝與比較（速度／準確度）；分段轉寫避免記憶體不足；中英文支援 | `recorder.py`、`transcriber.py`、效能比較表 |
| **C** | 會議紀要與 LLM 介面 | 撰寫共用的大型語言模型呼叫模組（API 金鑰管理、重試、費用控制）；設計提示詞把逐字稿轉成摘要、決議、待辦（誰／做什麼／何時）；離線備援；紀要範本 | `llm_client.py`、`summarizer.py`、紀要範本、範例輸出 |
| **D** | GraphRAG 知識庫 | 安裝並設定 LightRAG / nano-graphrag；定義實體與關係類型（人物、專案、決議、待辦、日期）；會議結束時自動把逐字稿與紀要寫入圖譜；跨會議合併同一實體；圖譜備份 | `graph_store.py`、實體設計文件、圖譜視覺化截圖 |
| **E** | AI 對話與網頁介面 | FastAPI 伺服器與 SQLite 資料表；網頁：錄音控制、會議列表、逐字稿／紀要檢視、搜尋、匯出 PDF/Markdown；AI 對話視窗（呼叫 D 的查詢介面，顯示回答與出處）；期末簡報 | `app/`、網頁介面、`chat.py`、簡報 |

全員共同負責：GitHub 儲存庫（每人在自己的分支開發，透過 Pull Request 合併）、測試、期末報告與展示。

**模組介面約定（第 1 週先講好，各組才能平行開發）：**

- B → `transcribe(wav_path) -> list[{start, end, text}]`
- C → `summarize(transcript) -> {summary, decisions, action_items}`
- D → `index_meeting(meeting_id, transcript, minutes)`、`query(question, mode) -> {answer_context, sources}`
- E → 呼叫以上函式並提供 REST API：`/api/record/start`、`/api/record/stop`、`/api/meetings`、`/api/chat`
- 實際的檔案位置：`transcriber/transcriber.py`、`llm/summarizer.py`、`knowledge/graph_store.py`（已建好空殼，照註解實作即可）

## 5. 時程（8 週）

| 週次 | 里程碑 | 主要負責人 |
|---|---|---|
| 1 | 提案、採購、建立儲存庫、設定樹莓派、訂好模組介面 | A（全員） |
| 2 | 耳機麥克風能錄音；Whisper 能轉寫測試檔；LLM 介面可呼叫 | B、C |
| 3 | 網頁可開始／停止錄音；GraphRAG 在筆電上跑通範例 | A、E、D |
| 4 | 一場完整會議從錄音到逐字稿；產生第一版會議紀要 | B、C |
| 5 | 會議結束自動寫入 GraphRAG；能用程式查詢 | D |
| 6 | 網頁 AI 對話可用（含出處）；紀要檢視與匯出 | E、D |
| 7 | 全系統整合、`systemd` 自動啟動、實測一小時會議與跨會議提問 | 全員 |
| 8 | 修正錯誤、優化、報告、展示 | 全員 |

## 6. 儲存庫結構

```
meeting-minutes-tool/
├── main.py        # A：程式進入點，組裝所有模組
├── config.py      # A：設定（環境變數）
├── core/          # A：controller.py（統合控制）、pipeline.py（會後處理）、storage.py（SQLite）
├── device/        # A：network.py（區網 IP）
├── deploy/        # A：systemd 服務檔
├── recorder/      # B：backends.py、recorder.py（錄音與暫停／分段合併）
├── transcriber/   # B：transcriber.py
├── llm/           # C：llm_client.py、summarizer.py、prompts/
├── knowledge/     # D：graph_store.py（GraphRAG；不叫 graphrag 以免和套件撞名）
├── app/           # E：server.py（FastAPI）、static/（網頁）、chat.py
├── tests/         # 整合測試
├── data/          # 錄音檔、SQLite、log、知識圖譜檔案（不進 git）
└── docs/          # 計畫、報告、圖表
```

## 7. 風險與對策

| 風險 | 對策 |
|---|---|
| 耳機麥克風只收得到配戴者的聲音 | 開發測試階段先用；正式展示前換成全向 USB 麥克風或麥克風陣列 |
| 沒有風扇，轉寫時 CPU 過熱降頻 | 至少貼散熱片；會後再轉寫（不做即時）；用 `vcgencmd measure_temp` 監控溫度 |
| Whisper 在樹莓派上太慢 | *base* 模型＋int8 量化；分段 30 秒處理 |
| GraphRAG 建圖要大量呼叫 LLM，樹莓派跑不動本機模型 | 用 LLM API；選輕量的 LightRAG / nano-graphrag；必要時由筆電代跑建圖 |
| 需要網路與 API 費用 | 語音轉文字保持離線；LLM 步驟排隊，有網路時再處理；設定每月用量上限 |
| AI 回答捏造會議內容 | 回答必須附逐字稿出處；檢索不到就回答「會議中沒有提到」 |
| SD 卡損毀 | 定期把 `data/` 備份到 USB 或雲端；網頁提供安全關機 |
| 隱私疑慮 | 錄音時網頁明確顯示「錄音中」；資料存本機；送 API 前告知與會者；網頁提供刪除功能 |

## 8. 驗收標準

- 網頁按鈕能穩定地開始與停止錄音，並正確顯示狀態。
- 一小時的會議能在樹莓派上約 60 分鐘內完成轉寫。
- 紀要列出摘要、決議與待辦事項（含負責人）。
- 會議結束後自動寫入 GraphRAG，不需手動操作。
- 在網頁問「上次會議誰負責 X？」這類問題，AI 能正確回答並附出處，也能跨多場會議回答。
- 同一網路下的任何裝置都能檢視並匯出紀要。

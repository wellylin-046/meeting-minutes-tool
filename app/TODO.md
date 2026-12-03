# app/ 待辦（組員 E）

已完成：錄音控制 API、會議列表、錄音播放、事件紀錄、狀態面板與即時聲波圖（`/api/audio/live`）、kiosk 版面（網址加 `?kiosk`）、網頁錄音（瀏覽器麥克風，`POST /api/record/chunk`）、逐字稿檢視（點一段跳到錄音時間、搜尋、下載 TXT／SRT）。

開發時不需要等其他人：
`MMT_AUDIO_BACKEND=dummy MMT_DUMMY=all python main.py`，錄一段就會有假的逐字稿、紀要與知識庫。

- [x] 逐字稿檢視：顯示時間軸，點一段跳到錄音的那個時間
- [x] 紀要檢視：摘要、決議、待辦（表格）
- [x] 紀要人工修訂：可編輯摘要、決議與待辦，儲存後更新匯出內容
- [x] 搜尋會議（標題、逐字稿內容）
- [x] 匯出 Markdown 與 PDF
- [x] 修改會議標題（`PATCH /api/meetings/{id}`）
- [x] `chat.py` 與 `POST /api/chat`：問題 → `knowledge.query()` → LLM 回答，附出處（實際問答需設定 LLM API，正式模式需 D 完成知識庫）
- [x] AI 對話視窗：顯示回答與出處，點出處跳到該會議逐字稿
- [ ] 網頁錄音實機測試：iPhone Safari、Android Chrome（HTTPS 自簽憑證）、鎖螢幕／切換 App 時的行為
- [ ] kiosk 觸控螢幕操作測試（按鈕大小、`confirm()` 對話框是否好按）
- [ ] 期末簡報

單獨測試：`python -m unittest tests.test_web`

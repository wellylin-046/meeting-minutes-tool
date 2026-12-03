# core/ 待辦（組員 A）

已完成：MeetingController（錄音狀態、資料庫、斷電救回、超時自動停止）、Pipeline（背景依序處理、未實作步驟自動略過、`MMT_DUMMY` 假資料）、SQLite 儲存。

- [ ] B、C、D 模組完成後拿掉 `MMT_DUMMY`，跑一場完整會議端對端測試
- [ ] 刪除會議時通知知識庫刪除（等 D 提供 `delete_meeting()`）
- [ ] LLM 步驟沒網路時排隊、有網路再重試（目前會直接標記失敗）
- [ ] Pipeline 的步驟進度（例如轉寫 35%）回報給網頁
- [ ] 網頁「安全關機」按鈕（`sudo shutdown`，需設定 sudoers）
- [ ] `data/` 定期備份到 USB 隨身碟
- [ ] 實測 1 小時會議 + 跨會議提問（第 7 週）

單獨測試：`python -m unittest tests.test_pipeline tests.test_system`

# knowledge/ 待辦（組員 D）

介面：`index_meeting(meeting_id, transcript, minutes)`、`query(question, mode) -> {"answer_context", "sources"}`。
輸入可直接用 `tests/fixtures/` 的逐字稿與紀要，不需要等 B、C。
還沒完成前可用 `MMT_DUMMY=index` 讓系統改用 `dummy.py`（記憶體內關鍵字比對，給 E 做對話視窗）。

- [ ] 在筆電上跑通 LightRAG（或 nano-graphrag）官方範例
- [ ] 實體與關係設計文件：人物、專案、決議、待辦、日期；寫在 `docs/`
- [ ] 實作 `index_meeting()`：逐字稿每段保留 `meeting_id` 與 `start`，查詢時才能附出處
- [ ] `minutes` 可能是 `None`（紀要失敗時），仍要能寫入逐字稿
- [ ] 實作 `query()`：local / global / hybrid 模式；查不到要回傳空 `sources`，不要捏造
- [ ] 資料存在 `data/knowledge/`；重新處理同一場會議時要先刪掉舊資料，避免重複
- [ ] 刪除會議時同步刪除圖譜資料（需要和 A 討論加一個 `delete_meeting()` 介面）
- [ ] 跨會議合併同一實體（同一個人在不同會議）
- [ ] 評估在樹莓派上的建圖時間；太慢的話改由筆電代跑
- [ ] 圖譜備份與視覺化截圖

單獨測試：`python -m unittest tests.test_knowledge`

# tests/ 待辦（全員）

結構：
- `fixtures/`：共用假資料（`transcript.json`、`minutes.json`、`make_wav()`；可放 `speech.wav`）
- `contracts.py`：檢查模組回傳格式是否符合介面約定
- `test_recorder.py`（B）、`test_transcriber.py`（B）、`test_summarizer.py`（C）、`test_knowledge.py`（D）、`test_web.py`（E）、`test_pipeline.py` / `test_system.py`（A）
- 真正的模組還沒實作時，對應的測試會自動 skip

全部跑：`python -m unittest discover tests`

- [ ] 各組實作後，確認自己的 `test_real_*` 從 skip 變成通過
- [ ] 需要 API 金鑰的測試：沒有金鑰時 `skipTest`，不要讓別人的測試失敗
- [ ] 增加更多 fixtures：英文會議、沒有待辦的會議、很長的逐字稿
- [ ] 錄一段真的展示用會議錄音，做端對端測試
- [ ] 設定 GitHub Actions 自動跑測試（Pull Request 時）

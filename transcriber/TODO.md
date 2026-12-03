# transcriber/ 待辦（組員 B）

介面：`transcribe(wav_path) -> [{"start", "end", "text"}]`（見 `transcriber.py` 頂端）。
還沒完成前可用 `MMT_DUMMY=transcribe` 讓系統改用 `dummy.py`（回傳 `tests/fixtures/transcript.json`）。

- [x] 安裝 `faster-whisper`，在筆電上先轉一段中文錄音
- [x] 實作 `transcribe()`：base 模型、`compute_type="int8"`、`language="zh"`、VAD 跳過靜音；錄音每 300 秒分段讀入避免記憶體不足（`MMT_WHISPER_CHUNK`），Whisper 內部再以 30 秒視窗處理
- [x] 模型只載入一次（模組層級快取），不要每場會議重新載入
- [x] 繁體輸出（Whisper 常輸出簡體，可用 `initial_prompt` 或 `opencc` 轉換）
- [ ] 用真的中文錄音確認辨識品質（目前只用合成音測過流程）
- [ ] 中英夾雜測試（專有名詞如 LightRAG、Raspberry Pi）
- [x] 靜音錄音不能當掉（回傳空列表即可）
- [ ] 效能比較表：tiny / base / small × 樹莓派 / 筆電，記錄轉寫 1 分鐘所需時間、CPU 溫度（`vcgencmd measure_temp`）、字錯率
- [x] 把 `faster-whisper` 加進 `requirements.txt`
- [ ] 放一段真的錄音到 `tests/fixtures/speech.wav`（不進 git），測試會自動用它

單獨測試：`python -m unittest tests.test_transcriber`

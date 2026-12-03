# llm/ 待辦（組員 C）

介面：`summarize(transcript) -> {"summary", "decisions", "action_items": [{"owner", "task", "due"}]}`。
輸入可直接用 `tests/fixtures/transcript.json`，不需要等 B 的語音轉文字。
還沒完成前可用 `MMT_DUMMY=summarize` 讓系統改用 `dummy.py`（回傳 `tests/fixtures/minutes.json`）。

- [x] `llm_client.py`：共用的 OpenAI 相容 LLM 呼叫（`MMT_LLM_API_KEY`；逾時、暫時性錯誤重試、錯誤訊息）
- [ ] 費用控制：記錄每次 token 用量，超過每月上限時拒絕呼叫
- [ ] `prompts/`：把逐字稿轉成摘要／決議／待辦的提示詞，要求輸出 JSON
- [x] 實作 `summarize()`：解析 JSON、驗證欄位，`due` 轉成 `YYYY-MM-DD`（沒提到或格式不符就 `null`）
- [ ] 長逐字稿（1 小時）超過上下文長度時分段摘要再合併
- [ ] 離線備援：沒網路時用規則式擷取（例如「XX 負責…」「決定…」）
- [ ] 空逐字稿不要呼叫 API，直接回傳空紀要
- [ ] 範例輸出存到 `docs/`；把需要的套件加進 `requirements.txt`、設定加進 `config.example.env`

單獨測試：`python -m unittest tests.test_summarizer`

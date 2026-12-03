# 開發與測試規則

這些規則適用於整個專案。

## 修改程式碼時

- 先查看相關模組、呼叫端、現有測試和 `TODO.md`，依專案既有介面實作。
- 新增或修正行為時，新增或更新對應測試；以外部可觀察的行為為測試重點。
- 優先執行涵蓋本次修改的單元或整合測試。若修改共用流程、API 或跨模組行為，完成前也執行完整測試套件。
- 測試失敗時先閱讀完整 traceback，重現並修正原因，再重跑失敗測試；不要為了讓測試變綠而移除有效斷言或把測試改成 skip。
- 不要在未取得使用者要求前呼叫會產生費用的外部 LLM API；使用 dummy、mock 或 fixtures 驗證一般流程。
- `test_real_summarizer` 只有在已設定 `MMT_LLM_API_KEY` 且使用者明確同意費用後，才設定 `MMT_RUN_PAID_LLM_TESTS=1` 執行；一般測試保持略過此付費測試。

## 測試指令

Windows CMD（從專案根目錄執行）：

```cmd
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Linux／Raspberry Pi（從專案根目錄執行）：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

優先用 `python -m unittest tests.test_<module> -v` 執行單一模組的測試；完整套件使用上方指令。

## 回報驗證結果

- 宣稱測試通過前，必須實際執行測試並檢視完整結果；回報執行的指令、通過／失敗／略過數量。
- `skipped` 不算通過。說明略過原因，以及它留下的未驗證範圍。
- 若環境、依賴、憑證、麥克風或硬體阻礙測試，清楚標示未驗證項目；不要推測為通過。
- 不要在輸出、截圖或提交內容中暴露 API 金鑰、憑證或其他秘密。

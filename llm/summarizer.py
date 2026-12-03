"""【組員 C】會議紀要。

介面約定：
    summarize(transcript: list[dict]) -> dict
    回傳 {
        "summary": "本次會議討論了…",
        "decisions": ["決定採用 LightRAG"],
        "action_items": [{"owner": "B", "task": "測試麥克風", "due": "2026-11-24"}],
    }

共用的大型語言模型呼叫請寫在 llm/llm_client.py，給 D、E 一起用。
還沒實作前丟 NotImplementedError，系統會把這步標記為 skipped。
"""

import json
import re

from .llm_client import chat_completion


def summarize(transcript: list[dict]) -> dict:
    if not transcript:
        return {"summary": "", "decisions": [], "action_items": []}
    text = "\n".join(f"[{item.get('start', 0):.1f}s] {item.get('text', '')}" for item in transcript)
    content = chat_completion([
        {"role": "system", "content": "你是會議紀要助理。只根據逐字稿整理，不要臆測；以繁體中文輸出 JSON，欄位為 summary（字串）、decisions（字串陣列）、action_items（含 owner、task、due 的物件陣列）。未提及的負責人或日期用空字串。"},
        {"role": "user", "content": text},
    ], temperature=0.1, max_tokens=3000)
    cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content, flags=re.I)
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise RuntimeError("LLM 紀要不是有效 JSON") from e
    if not isinstance(result, dict) or not isinstance(result.get("summary"), str):
        raise RuntimeError("LLM 紀要缺少 summary 欄位")
    decisions = result.get("decisions", [])
    actions = result.get("action_items", [])
    if not isinstance(decisions, list) or not isinstance(actions, list):
        raise RuntimeError("LLM 紀要欄位格式錯誤")
    normalized = []
    for item in actions:
        if not isinstance(item, dict) or not isinstance(item.get("task"), str):
            continue
        due = item.get("due")
        if due:
            due = str(due)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
                due = ""
        normalized.append({"owner": str(item.get("owner") or ""), "task": item["task"], "due": due or None})
    return {"summary": result["summary"], "decisions": [str(x) for x in decisions], "action_items": normalized}

"""以知識庫檢索結果回答問題，並保留可跳轉的逐字稿來源。"""
from __future__ import annotations

import os

from knowledge import graph_store
from llm.llm_client import chat_completion


def answer(question: str, mode: str = "hybrid", dummy_steps: set[str] | frozenset[str] | None = None) -> dict:
    question = question.strip()
    if not question:
        raise ValueError("問題不可空白")
    if mode not in ("local", "global", "hybrid"):
        raise ValueError("mode 僅支援 local、global、hybrid")
    dummy = ({x.strip().lower() for x in os.environ.get("MMT_DUMMY", "").split(",")}
             if dummy_steps is None else set(dummy_steps))
    store = __import__("knowledge.dummy", fromlist=["query"]) if "all" in dummy or "index" in dummy else graph_store
    result = store.query(question, mode=mode)
    context = str(result.get("answer_context") or "")
    sources = result.get("sources") or []
    if not sources or not context.strip():
        return {"answer": "知識庫中沒有找到足以回答這個問題的會議內容。", "sources": []}
    answer_text = chat_completion([
        {"role": "system", "content": "你是會議助理。只使用提供的會議資料回答；資料不足時明確說不知道。不要虛構決議、日期或負責人。回答以繁體中文撰寫。"},
        {"role": "user", "content": f"問題：{question}\n\n會議資料：\n{context}"},
    ], temperature=0.1, max_tokens=1200)
    safe_sources = []
    for source in sources:
        if not isinstance(source, dict) or not source.get("meeting_id"):
            continue
        try:
            start = max(0.0, float(source.get("start") or 0))
        except (TypeError, ValueError):
            start = 0.0
        safe_sources.append({"meeting_id": str(source["meeting_id"]), "start": start,
                             "text": str(source.get("text") or "")})
    return {"answer": answer_text, "sources": safe_sources}

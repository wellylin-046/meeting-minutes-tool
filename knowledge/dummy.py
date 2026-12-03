"""GraphRAG 的假實作：把逐字稿存在記憶體裡，query() 用關鍵字比對。

MMT_DUMMY=index（或 all）時系統改用這個，讓 E 在 D 還沒完成前就能做 AI 對話視窗。
程式重開資料就會消失；不會真的建知識圖譜。
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_meetings: dict[str, dict] = {}


def index_meeting(meeting_id: str, transcript: list[dict], minutes: dict | None) -> None:
    with _lock:
        _meetings[meeting_id] = {"transcript": list(transcript), "minutes": minutes}


def query(question: str, mode: str = "hybrid") -> dict:
    """把問題拆成字元，挑出重疊最多的前 3 段逐字稿當出處。"""
    chars = {c for c in question if not c.isspace() and c not in "，。？！?!,.的了嗎呢是誰"}
    scored = []
    with _lock:
        for mid, m in _meetings.items():
            for seg in m["transcript"]:
                score = sum(c in seg["text"] for c in chars)
                if score:
                    scored.append((score, mid, seg))
    scored.sort(key=lambda x: -x[0])
    sources = [{"meeting_id": mid, "start": seg["start"], "text": seg["text"]} for _, mid, seg in scored[:3]]
    context = "\n".join(s["text"] for s in sources) or "會議中沒有提到相關內容。"
    return {"answer_context": f"[dummy:{mode}] {context}", "sources": sources}


def reset() -> None:
    """測試用：清空。"""
    with _lock:
        _meetings.clear()

"""summarize() 的假實作：不呼叫任何 API，回傳 tests/fixtures/minutes.json。

MMT_DUMMY=summarize（或 all）時系統改用這個，讓 D、E 在 C 還沒完成前也有紀要可用。
"""
from __future__ import annotations

from tests.fixtures import load_minutes


def summarize(transcript: list[dict]) -> dict:
    minutes = load_minutes()
    if not transcript:
        minutes["summary"] = "（逐字稿是空的）"
    return minutes

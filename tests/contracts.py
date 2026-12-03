"""模組介面約定的檢查函式（見 docs/project-plan.md 第 4 節）。

真正的模組與 dummy 都要通過，各組可以在自己的測試裡直接呼叫：
    from tests.contracts import check_transcript
    check_transcript(self, transcribe("a.wav"))
"""
from __future__ import annotations

import json
import unittest


def check_transcript(tc: unittest.TestCase, transcript) -> None:
    tc.assertIsInstance(transcript, list, "transcribe() 要回傳 list")
    last_start = -1.0
    for i, seg in enumerate(transcript):
        tc.assertIsInstance(seg, dict, f"第 {i} 段不是 dict")
        tc.assertTrue({"start", "end", "text"} <= seg.keys(), f"第 {i} 段缺少 start/end/text：{seg}")
        tc.assertIsInstance(seg["start"], (int, float))
        tc.assertIsInstance(seg["end"], (int, float))
        tc.assertIsInstance(seg["text"], str)
        tc.assertLessEqual(seg["start"], seg["end"], f"第 {i} 段 start > end")
        tc.assertGreaterEqual(seg["start"], last_start, f"第 {i} 段時間沒有依序排列")
        last_start = seg["start"]
    json.dumps(transcript, ensure_ascii=False)  # 要能存進 SQLite（JSON）


def check_minutes(tc: unittest.TestCase, minutes) -> None:
    tc.assertIsInstance(minutes, dict, "summarize() 要回傳 dict")
    tc.assertIsInstance(minutes.get("summary"), str, "缺少 summary（字串）")
    tc.assertIsInstance(minutes.get("decisions"), list, "缺少 decisions（list）")
    for d in minutes["decisions"]:
        tc.assertIsInstance(d, str)
    tc.assertIsInstance(minutes.get("action_items"), list, "缺少 action_items（list）")
    for item in minutes["action_items"]:
        tc.assertTrue({"owner", "task", "due"} <= item.keys(), f"待辦缺少 owner/task/due：{item}")
        tc.assertIsInstance(item["task"], str)
    json.dumps(minutes, ensure_ascii=False)


def check_query_result(tc: unittest.TestCase, result) -> None:
    tc.assertIsInstance(result, dict, "query() 要回傳 dict")
    tc.assertIsInstance(result.get("answer_context"), str, "缺少 answer_context（字串）")
    tc.assertIsInstance(result.get("sources"), list, "缺少 sources（list）")
    for src in result["sources"]:
        tc.assertTrue({"meeting_id", "start", "text"} <= src.keys(), f"出處缺少 meeting_id/start/text：{src}")
    json.dumps(result, ensure_ascii=False)

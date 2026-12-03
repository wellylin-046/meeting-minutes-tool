"""【組員 C】會議紀要單獨測試：python -m unittest tests.test_summarizer

輸入用 tests/fixtures/transcript.json（不需要錄音、不需要 B 的模組）。
真正的 summarize() 還沒實作時會自動 skip。
"""
import os
import unittest

from tests.contracts import check_minutes
from tests.fixtures import load_transcript


class SummarizerTest(unittest.TestCase):
    def test_dummy_follows_contract(self):
        from llm import dummy
        check_minutes(self, dummy.summarize(load_transcript()))

    def test_real_summarizer(self):
        if not os.environ.get("MMT_LLM_API_KEY"):
            self.skipTest("未設定 MMT_LLM_API_KEY，不呼叫外部 LLM")
        if os.environ.get("MMT_RUN_PAID_LLM_TESTS") != "1":
            self.skipTest("需明確設定 MMT_RUN_PAID_LLM_TESTS=1 才執行可能計費的 API 測試")
        from llm.summarizer import summarize
        try:
            minutes = summarize(load_transcript())
        except NotImplementedError as e:
            self.skipTest(str(e))
        check_minutes(self, minutes)
        self.assertTrue(minutes["summary"].strip())
        owners = {i["owner"] for i in minutes["action_items"]}
        # 假逐字稿裡明確提到「小華負責…」
        self.assertIn("小華", owners, f"沒有抓到待辦負責人：{minutes['action_items']}")

    def test_real_summarizer_empty_transcript(self):
        from llm.summarizer import summarize
        try:
            minutes = summarize([])
        except NotImplementedError as e:
            self.skipTest(str(e))
        check_minutes(self, minutes)


if __name__ == "__main__":
    unittest.main()

"""【組員 D】GraphRAG 知識庫單獨測試：python -m unittest tests.test_knowledge

輸入用 tests/fixtures 的逐字稿與紀要（不需要 B、C 的模組）。
真正的 graph_store 還沒實作時會自動 skip。
"""
import unittest

from tests.contracts import check_query_result
from tests.fixtures import load_minutes, load_transcript


class KnowledgeTest(unittest.TestCase):
    def test_dummy_index_and_query(self):
        from knowledge import dummy
        dummy.reset()
        dummy.index_meeting("m1", load_transcript(), load_minutes())
        result = dummy.query("誰負責提示詞？")
        check_query_result(self, result)
        self.assertIn("小華", result["answer_context"])
        self.assertEqual(result["sources"][0]["meeting_id"], "m1")
        check_query_result(self, dummy.query("火星"))

    def test_real_index_and_query(self):
        from knowledge import graph_store
        try:
            graph_store.index_meeting("test-fixture", load_transcript(), load_minutes())
            result = graph_store.query("誰負責撰寫會議紀要的提示詞？")
        except NotImplementedError as e:
            self.skipTest(str(e))
        check_query_result(self, result)
        self.assertTrue(result["sources"], "應該要找得到出處")

    def test_real_index_without_minutes(self):
        """紀要步驟失敗時 minutes 會是 None，也要能寫入。"""
        from knowledge import graph_store
        try:
            graph_store.index_meeting("test-no-minutes", load_transcript(), None)
        except NotImplementedError as e:
            self.skipTest(str(e))


if __name__ == "__main__":
    unittest.main()

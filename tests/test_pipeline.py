"""【組員 A】會後處理流程單獨測試（全部用 dummy，不需要錄音）：python -m unittest tests.test_pipeline"""
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from config import parse_dummy_steps
from core.pipeline import Pipeline
from core.storage import Storage
from tests.contracts import check_minutes, check_transcript
from tests.fixtures import make_wav


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.disable(logging.ERROR)

    @classmethod
    def tearDownClass(cls):
        logging.disable(logging.NOTSET)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.storage = Storage(tmp / "t.db")
        self.storage.create_meeting("m1", "測試")
        self.storage.update_meeting("m1", audio_path=str(make_wav(tmp / "a.wav", 1.0)))

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def run_pipeline(self, dummy_steps):
        p = Pipeline(self.storage, dummy_steps=dummy_steps)
        p.start()
        p.submit("m1")
        end = time.time() + 5
        while time.time() < end and (p.is_busy("m1")):
            time.sleep(0.05)
        p.stop()
        return self.storage.get_meeting("m1")

    def test_all_dummy(self):
        m = self.run_pipeline(parse_dummy_steps("all"))
        self.assertEqual(m["status"], "done", m)
        self.assertEqual(m["steps"], {"transcribe": "done", "summarize": "done", "index": "done"})
        check_transcript(self, m["transcript"])
        check_minutes(self, m["minutes"])
        self.assertAlmostEqual(m["transcript"][-1]["end"], 1.0, delta=0.01)  # 依錄音長度縮放

    def test_no_transcript_skips_rest(self):
        with mock.patch("transcriber.transcriber.transcribe", side_effect=NotImplementedError("x")):
            m = self.run_pipeline(frozenset({"summarize", "index"}))
        self.assertEqual(m["steps"], {"transcribe": "skipped", "summarize": "skipped", "index": "skipped"})
        self.assertEqual(m["status"], "done")

    def test_failing_step_marks_failed(self):
        with mock.patch("llm.summarizer.summarize", side_effect=RuntimeError("API 壞了")):
            m = self.run_pipeline(frozenset({"transcribe", "index"}))
        self.assertEqual(m["steps"]["summarize"], "failed")
        self.assertEqual(m["steps"]["index"], "done")  # 紀要失敗仍會用 minutes=None 寫入知識庫
        self.assertEqual(m["status"], "failed")
        self.assertIn("summarize", m["error"])

    def test_parse_dummy_steps(self):
        self.assertEqual(parse_dummy_steps(""), frozenset())
        self.assertEqual(parse_dummy_steps("Transcribe, index"), {"transcribe", "index"})
        self.assertRaises(ValueError, parse_dummy_steps, "whisper")


if __name__ == "__main__":
    unittest.main()

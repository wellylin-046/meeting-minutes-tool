"""【組員 B】語音轉文字單獨測試：python -m unittest tests.test_transcriber

- dummy 一定要通過（確認約定本身沒問題）
- 真正的 transcribe() 還沒實作時會自動 skip
- 放一段真的錄音到 tests/fixtures/speech.wav，就會改用它測試，並檢查有轉出文字
"""
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from tests.contracts import check_transcript
from tests.fixtures import SPEECH_WAV, make_wav


class TranscriberTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.wav = SPEECH_WAV if SPEECH_WAV.exists() else make_wav(Path(self._tmp.name) / "a.wav", 3.0)

    def tearDown(self):
        self._tmp.cleanup()

    def test_dummy_follows_contract(self):
        from transcriber import dummy
        result = dummy.transcribe(str(self.wav))
        check_transcript(self, result)
        self.assertTrue(result)

    def test_real_transcriber(self):
        from transcriber.transcriber import transcribe
        try:
            result = transcribe(str(self.wav))
        except NotImplementedError as e:
            self.skipTest(str(e))
        check_transcript(self, result)
        if SPEECH_WAV.exists():
            self.assertTrue("".join(s["text"] for s in result).strip(), "speech.wav 沒有轉出任何文字")

    def test_real_transcriber_silence(self):
        """全靜音的錄音不應該當掉，回傳空列表或空白文字都可以。"""
        from transcriber.transcriber import transcribe
        silent = make_wav(Path(self._tmp.name) / "silent.wav", 2.0, silent=True)
        try:
            result = transcribe(str(silent))
        except NotImplementedError as e:
            self.skipTest(str(e))
        check_transcript(self, result)

    def test_transcribe_chunks_offsets_times_and_carries_prompt(self):
        from types import SimpleNamespace

        from transcriber import transcriber

        class FakeModel:
            def __init__(self):
                self.calls = []

            def transcribe(self, audio, **kwargs):
                self.calls.append((audio, kwargs))
                text = f"第 {len(self.calls)} 段"
                return iter([SimpleNamespace(start=0.1, end=0.4, text=text)]), None

        model = FakeModel()
        wav = make_wav(Path(self._tmp.name) / "chunks.wav", 1.2)
        with mock.patch.dict("os.environ", {"MMT_WHISPER_CHUNK": "0.5"}), \
                mock.patch.object(transcriber, "get_model", return_value=model), \
                mock.patch.object(transcriber, "to_traditional", side_effect=lambda text: text):
            result = transcriber.transcribe(str(wav))

        self.assertEqual(result, [
            {"start": 0.1, "end": 0.4, "text": "第 1 段"},
            {"start": 0.6, "end": 0.9, "text": "第 2 段"},
        ])
        self.assertEqual(len(model.calls), 2)  # 最後不足 0.3 秒的尾段不送模型
        self.assertEqual(model.calls[0][1]["language"], "zh")
        self.assertTrue(model.calls[0][1]["vad_filter"])
        self.assertIn("第 1 段", model.calls[1][1]["initial_prompt"])


if __name__ == "__main__":
    unittest.main()

"""【組員 B】錄音模組單獨測試（不需要麥克風）：python -m unittest tests.test_recorder"""
import logging
import tempfile
import time
import unittest
import wave
from pathlib import Path

from recorder import (Recorder, RecorderError, RecorderState, audio_level, create_backend,
                      merge_segments, read_tail, summarize_wave, wav_duration)
from tests.fixtures import make_wav


class RecorderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.disable(logging.WARNING)

    @classmethod
    def tearDownClass(cls):
        logging.disable(logging.NOTSET)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_pause_resume_makes_segments_and_merges(self):
        rec = Recorder(create_backend("dummy", 16000, 1, None), self.dir)
        rec.start("m1")
        time.sleep(0.4)
        rec.pause()
        self.assertEqual(rec.state, RecorderState.PAUSED)
        self.assertEqual(len(list((self.dir / "m1").glob("segment_*.wav"))), 1)
        time.sleep(0.3)
        rec.resume()
        time.sleep(0.4)
        out = rec.stop()
        self.assertEqual(out.name, "meeting.wav")
        self.assertAlmostEqual(wav_duration(out), 0.8, delta=0.25)
        self.assertEqual(list((self.dir / "m1").glob("segment_*")), [])

    def test_invalid_transitions(self):
        rec = Recorder(create_backend("dummy", 16000, 1, None), self.dir)
        self.assertRaises(RecorderError, rec.pause)
        self.assertRaises(RecorderError, rec.stop)
        rec.start("m2")
        self.assertRaises(RecorderError, rec.start, "m3")
        self.assertRaises(RecorderError, rec.resume)
        time.sleep(0.2)
        rec.stop()

    def test_live_reads_current_sound(self):
        rec = Recorder(create_backend("dummy", 16000, 1, None), self.dir)
        self.assertEqual(rec.live(), [])
        rec.start("m4")
        time.sleep(0.5)
        samples = rec.live(0.1)
        self.assertEqual(len(samples), 1600)
        rec.pause()
        self.assertEqual(rec.live(), [])  # 暫停時沒有聲音
        rec.stop()

    def test_read_tail_and_summary(self):
        p = make_wav(self.dir / "a.wav", seconds=1.0)
        self.assertEqual(len(read_tail(p, 0.25, 16000)), 4000)
        self.assertEqual(len(read_tail(p, 5, 16000)), 16000)  # 不夠長就給全部
        s = summarize_wave(read_tail(p, 0.5, 16000), points=100)
        self.assertEqual(len(s["wave"]), 100)
        self.assertTrue(all(-1 <= v <= 1 for v in s["wave"]))
        self.assertGreater(s["peak_db"], -20)
        self.assertEqual(summarize_wave([])["peak_db"], -120.0)
        self.assertEqual(read_tail(self.dir / "missing.wav", 0.1, 16000), [])

    def test_audio_level(self):
        for name, sample, expect_peak in (("silent", 0, -120.0), ("loud", 16384, -6.0)):
            p = self.dir / f"{name}.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                w.writeframes(sample.to_bytes(2, "little", signed=True) * 1600)
            self.assertAlmostEqual(audio_level(p)[0], expect_peak, delta=0.1)

    def test_merge_skips_broken_segments(self):
        good = make_wav(self.dir / "segment_000.wav", seconds=0.5)
        broken = self.dir / "segment_001.wav"
        broken.write_bytes(b"not a wav")
        out = merge_segments([good, broken], self.dir / "meeting.wav")
        self.assertAlmostEqual(wav_duration(out), 0.5, delta=0.01)
        self.assertRaises(RecorderError, merge_segments, [], self.dir / "x.wav")

    def test_no_mic_reason(self):
        """arecord -l 是空的、PipeWire 也沒有麥克風才算「確定沒有麥克風」。"""
        from unittest import mock

        from recorder import backends
        b = backends.ArecordBackend()
        usb = [("1", "USB Audio Device", "0", "USB Audio")]
        cases = [([], None, True), ([], [], True), (usb, None, False), (None, None, False),
                 ([], [{"id": "pipewire:bt", "name": "藍牙耳機"}], False)]
        for cards, sources, missing in cases:
            with mock.patch.object(backends, "capture_cards", return_value=cards), \
                    mock.patch.object(backends, "pipewire_sources", return_value=sources):
                self.assertEqual(b.no_mic_reason() is not None, missing, (cards, sources))
        with mock.patch.object(backends, "capture_cards", return_value=usb), \
                mock.patch.object(backends, "pipewire_sources", return_value=None):
            self.assertIn("plughw:1,0", [d["id"] for d in b.list_devices()])

    def test_recorder_detects_unexpected_backend_exit(self):
        class CrashingBackend(create_backend("dummy", 16000, 1, None).__class__):
            def start(self, path):
                path.write_bytes(b"partial audio")
                self.running = True

            def stop(self):
                self.running = False

            def failure_reason(self):
                return None if self.running else "錄音裝置已中斷"

        backend = CrashingBackend()
        rec = Recorder(backend, self.dir)
        rec.start("crashed")
        backend.running = False  # 模擬 arecord 在使用者按停止前自行結束

        self.assertEqual(rec.check_health(), "錄音裝置已中斷")
        self.assertEqual(rec.state, RecorderState.PAUSED)
        self.assertEqual(rec.check_health(), "錄音裝置已中斷")

    def test_arecord_backend_reports_exited_process(self):
        from unittest.mock import Mock

        from recorder.backends import ArecordBackend

        backend = ArecordBackend()
        backend._proc = Mock()
        backend._proc.poll.return_value = 1
        backend._proc.returncode = 1
        backend._errlog = self.dir / "arecord.log"
        backend._errlog.write_text("Input/output error", encoding="utf-8")

        reason = backend.failure_reason()

        self.assertIn("錄音程序意外結束", reason)
        self.assertIn("Input/output error", reason)


if __name__ == "__main__":
    unittest.main()

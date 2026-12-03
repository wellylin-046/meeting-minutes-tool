"""系統整合測試（不需要麥克風）：python -m unittest discover tests"""
import logging
import tempfile
import time
import unittest
import warnings
import wave
from pathlib import Path

# 新版 starlette 建議改用 httpx2，對測試結果沒有影響，先不顯示
warnings.filterwarnings("ignore", message=".*httpx.*deprecated.*")
from fastapi.testclient import TestClient  # noqa: E402

from config import Config, parse_dummy_steps
from core.storage import Storage
from main import build_app


def make_config(tmp: str) -> Config:
    # 系統整合測試不呼叫任何外部 LLM；只測轉寫與控制器整合。
    return Config(data_dir=Path(tmp), audio_backend="dummy",
                  dummy_steps=parse_dummy_steps("summarize,index"))


def wait_for(client, mid, statuses, timeout=60):  # 真的轉文字（Whisper）可能要幾秒
    end = time.time() + timeout
    while time.time() < end:
        m = client.get(f"/api/meetings/{mid}").json()
        if m["status"] in statuses:
            return m
        time.sleep(0.1)
    raise AssertionError(f"{mid} 一直沒有變成 {statuses}，目前 {m['status']}")


class SystemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.disable(logging.WARNING)  # 測試中刻意製造的斷電等情境，不要印出警告

    @classmethod
    def tearDownClass(cls):
        logging.disable(logging.NOTSET)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_record_pause_resume_stop(self):
        with TestClient(build_app(self.config)) as c:
            r = c.post("/api/record/start", json={"title": "測試會議"})
            self.assertEqual(r.status_code, 200, r.text)
            mid = r.json()["id"]
            self.assertEqual(c.get("/api/status").json()["state"], "recording")

            time.sleep(0.8)
            self.assertEqual(c.post("/api/record/pause").json()["state"], "paused")
            time.sleep(0.5)  # 暫停的時間不應該錄進去
            self.assertEqual(c.post("/api/record/resume").json()["state"], "recording")
            time.sleep(0.8)
            self.assertEqual(c.post("/api/record/stop").status_code, 200)
            self.assertEqual(c.get("/api/status").json()["state"], "idle")

            m = wait_for(c, mid, ("done", "failed"))
            self.assertEqual(m["status"], "done", m)
            self.assertEqual(m["title"], "測試會議")
            # transcribe 已實作：有裝 faster-whisper 會 done，沒裝會 skipped
            self.assertIn(m["steps"]["transcribe"], ("done", "skipped"))
            self.assertEqual({k: v for k, v in m["steps"].items() if k != "transcribe"},
                             {"summarize": "done", "index": "done"})

            audio = Path(m["audio_path"])
            with wave.open(str(audio), "rb") as w:
                seconds = w.getnframes() / w.getframerate()
            self.assertGreater(seconds, 1.2)
            self.assertLess(seconds, 2.2)
            self.assertEqual(list(audio.parent.glob("segment_*")), [])  # 分段已合併刪除

            types = [e["type"] for e in m["events"]]
            self.assertEqual(types[:5], ["start", "pause", "resume", "stop", "level"])
            self.assertIn("dummy", m["warning"])
            self.assertEqual(c.get(f"/api/meetings/{mid}/audio").status_code, 200)

    def test_invalid_actions_return_409(self):
        with TestClient(build_app(self.config)) as c:
            self.assertEqual(c.post("/api/record/stop").status_code, 409)
            self.assertEqual(c.post("/api/record/pause").status_code, 409)
            c.post("/api/record/start")
            self.assertEqual(c.post("/api/record/start").status_code, 409)
            self.assertEqual(c.post("/api/record/resume").status_code, 409)
            time.sleep(0.3)
            c.post("/api/record/stop")

    def test_delete_and_reprocess(self):
        with TestClient(build_app(self.config)) as c:
            mid = c.post("/api/record/start").json()["id"]
            self.assertEqual(c.delete(f"/api/meetings/{mid}").status_code, 409)  # 錄音中不能刪
            time.sleep(0.3)
            c.post("/api/record/stop")
            wait_for(c, mid, ("done",))
            self.assertEqual(c.post(f"/api/meetings/{mid}/process").status_code, 200)
            wait_for(c, mid, ("done",))
            self.assertEqual(c.delete(f"/api/meetings/{mid}").status_code, 200)
            self.assertEqual(c.get(f"/api/meetings/{mid}").status_code, 404)
            self.assertFalse((self.config.recordings_dir / mid).exists())

    def test_recover_after_power_loss(self):
        # 模擬斷電：資料庫還是 recording，資料夾裡只剩分段檔
        self.config.ensure_dirs()
        storage = Storage(self.config.db_path)
        storage.create_meeting("crashed", "斷電的會議")
        storage.close()
        seg_dir = self.config.recordings_dir / "crashed"
        seg_dir.mkdir(parents=True)
        with wave.open(str(seg_dir / "segment_000.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes(b"\x01\x00" * 16000)

        with TestClient(build_app(self.config)) as c:
            m = wait_for(c, "crashed", ("done", "failed"))
            self.assertEqual(m["status"], "done")
            self.assertAlmostEqual(m["duration_sec"], 1.0)
            self.assertTrue(Path(m["audio_path"]).exists())
            self.assertIn("recovered", [e["type"] for e in m["events"]])


if __name__ == "__main__":
    unittest.main()

"""【組員 E】網頁 API 單獨測試（全部 dummy：不需要麥克風、也不需要 B/C/D 的模組）

    python -m unittest tests.test_web
"""
import logging
import os
import tempfile
import time
import unittest
import warnings
from collections import namedtuple
from pathlib import Path
from unittest import mock

warnings.filterwarnings("ignore", message=".*httpx.*deprecated.*")
from fastapi.testclient import TestClient  # noqa: E402

from config import Config, parse_dummy_steps  # noqa: E402
from main import build_app  # noqa: E402
from recorder.backends import DummyBackend  # noqa: E402


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.disable(logging.WARNING)

    @classmethod
    def tearDownClass(cls):
        logging.disable(logging.NOTSET)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.config = Config(data_dir=Path(self._tmp.name), audio_backend="dummy",
                             dummy_steps=parse_dummy_steps("all"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_index_page(self):
        with TestClient(build_app(self.config)) as c:
            r = c.get("/")
            self.assertEqual(r.status_code, 200)
            self.assertIn("wave-canvas", r.text)
            self.assertIn("編輯紀要", r.text)
            self.assertIn("儲存修訂", r.text)

    def test_start_rejected_when_recording_disk_space_is_insufficient(self):
        usage = namedtuple("Usage", "total used free")
        with TestClient(build_app(self.config)) as c, \
                mock.patch("core.controller.shutil.disk_usage", return_value=usage(1000, 900, 100)):
            response = c.post("/api/record/start", json={"source": "device"})

            self.assertEqual(response.status_code, 409)
            self.assertIn("磁碟空間不足", response.json()["detail"])
            self.assertEqual(c.get("/api/status").json()["state"], "idle")
            self.assertEqual(c.get("/api/meetings").json(), [])

    def test_unexpected_recorder_exit_updates_status_and_warns(self):
        class InterruptibleBackend(DummyBackend):
            failed = False

            def failure_reason(self):
                return "錄音裝置已中斷" if self.failed else None

        backend = InterruptibleBackend(16000, 1)
        with mock.patch("recorder.create_backend", return_value=backend), \
                TestClient(build_app(self.config)) as c:
            mid = c.post("/api/record/start", json={"source": "device"}).json()["id"]
            backend.failed = True

            status = c.get("/api/status").json()

            self.assertEqual(status["state"], "paused")
            self.assertIn("錄音裝置已中斷", status["recording_error"])
            self.assertEqual(c.get(f"/api/meetings/{mid}").json()["status"], "paused")

    def test_live_waveform(self):
        with TestClient(build_app(self.config)) as c:
            idle = c.get("/api/audio/live").json()
            self.assertEqual(idle["state"], "idle")
            self.assertEqual(idle["wave"], [])
            c.post("/api/record/start")
            time.sleep(0.6)
            live = c.get("/api/audio/live", params={"points": 50}).json()
            self.assertEqual(live["state"], "recording")
            self.assertLessEqual(len(live["wave"]), 50)
            self.assertTrue(live["wave"])
            self.assertIn("peak_db", live)
            c.post("/api/record/stop")

    def test_full_meeting_with_dummy_data(self):
        with TestClient(build_app(self.config)) as c:
            self.assertEqual(c.get("/api/status").json()["dummy_steps"], ["index", "summarize", "transcribe"])
            mid = c.post("/api/record/start", json={"title": "網頁測試"}).json()["id"]
            time.sleep(0.4)
            c.post("/api/record/stop")
            end = time.time() + 10
            while time.time() < end:
                m = c.get(f"/api/meetings/{mid}").json()
                if m["status"] in ("done", "failed"):
                    break
                time.sleep(0.1)
            self.assertEqual(m["status"], "done", m)
            self.assertTrue(m["transcript"])
            self.assertIn("summary", m["minutes"])

            # 逐字稿下載
            txt = c.get(f"/api/meetings/{mid}/transcript.txt")
            self.assertEqual(txt.status_code, 200)
            self.assertIn(m["transcript"][0]["text"], txt.text)
            self.assertIn("[00:00:00]", txt.text)
            srt = c.get(f"/api/meetings/{mid}/transcript.srt").text
            self.assertTrue(srt.startswith("1\n00:00:00,000 --> "), srt[:40])
            self.assertEqual(c.get(f"/api/meetings/{mid}/transcript.pdf").status_code, 404)

    def test_search_rename_export_and_chat(self):
        from unittest import mock

        from knowledge import dummy as knowledge_dummy
        from tests.fixtures import load_minutes, load_transcript

        knowledge_dummy.reset()
        knowledge_dummy.index_meeting("source-meeting", load_transcript(), load_minutes())
        with TestClient(build_app(self.config)) as c:
            mid = c.post("/api/record/start", json={"title": "搜尋測試會議"}).json()["id"]
            time.sleep(0.25)
            c.post("/api/record/stop")
            end = time.time() + 10
            while time.time() < end:
                meeting = c.get(f"/api/meetings/{mid}").json()
                if meeting["status"] in ("done", "failed"):
                    break
                time.sleep(0.05)
            self.assertEqual(meeting["status"], "done", meeting)

            self.assertEqual([x["id"] for x in c.get("/api/meetings", params={"q": "搜尋測試"}).json()], [mid])
            transcript_query = c.get("/api/meetings", params={"q": "小華負責"}).json()
            self.assertIn(mid, [x["id"] for x in transcript_query])

            updated = c.patch(f"/api/meetings/{mid}", json={"title": "更新後標題"})
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(updated.json()["title"], "更新後標題")
            self.assertIn("更新後標題", c.get(f"/api/meetings/{mid}/export.md").text)
            pdf = c.get(f"/api/meetings/{mid}/export.pdf")
            self.assertEqual(pdf.status_code, 200, pdf.text[:300])
            self.assertTrue(pdf.content.startswith(b"%PDF"))

            with mock.patch("chat.chat_completion", return_value="小華負責撰寫提示詞。"):
                response = c.post("/api/chat", json={"question": "誰負責撰寫會議紀要的提示詞？"})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["answer"], "小華負責撰寫提示詞。")
            self.assertTrue(result["sources"])
            self.assertEqual(result["sources"][0]["meeting_id"], "source-meeting")
        knowledge_dummy.reset()

    def test_minutes_can_be_edited_and_exported(self):
        with TestClient(build_app(self.config)) as c:
            started = c.post("/api/record/start", json={"title": "紀要修訂測試"})
            self.assertEqual(started.status_code, 200, started.text)
            mid = started.json()["id"]
            self.assertEqual(c.patch(f"/api/meetings/{mid}/minutes", json={
                "summary": "尚在錄音", "decisions": [], "action_items": [],
            }).status_code, 409)
            time.sleep(0.25)
            self.assertEqual(c.post("/api/record/stop").status_code, 200)

            deadline = time.time() + 10
            while time.time() < deadline:
                meeting = c.get(f"/api/meetings/{mid}").json()
                if meeting["status"] in ("done", "failed"):
                    break
                time.sleep(0.05)
            self.assertEqual(meeting["status"], "done", meeting)

            revised = {
                "summary": "人工修訂後的摘要",
                "decisions": ["改用人工確認過的決議"],
                "action_items": [{"owner": "小明", "task": "完成紀要修訂", "due": "2026-12-10"}],
            }
            response = c.patch(f"/api/meetings/{mid}/minutes", json=revised)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["minutes"], revised)
            self.assertEqual(c.get(f"/api/meetings/{mid}").json()["minutes"], revised)

            report = c.get(f"/api/meetings/{mid}/export.md")
            self.assertIn("人工修訂後的摘要", report.text)
            self.assertIn("改用人工確認過的決議", report.text)
            self.assertIn("完成紀要修訂", report.text)

            invalid = c.patch(f"/api/meetings/{mid}/minutes", json={"summary": "缺少其他欄位"})
            self.assertEqual(invalid.status_code, 422)
            invalid_task = c.patch(f"/api/meetings/{mid}/minutes", json={
                "summary": "摘要", "decisions": [],
                "action_items": [{"owner": "小明", "task": "   ", "due": None}],
            })
            self.assertEqual(invalid_task.status_code, 422)
            self.assertEqual(c.patch("/api/meetings/missing/minutes", json=revised).status_code, 404)

    def test_browser_recording(self):
        """網頁錄音：start(source=browser) → 傳 PCM → 暫停時丟掉 → 停止後錄音長度等於傳過去的量。"""
        import struct
        import wave
        second = struct.pack("<h", 1000) * 16000 * 1  # 16kHz 單聲道 1 秒
        with TestClient(build_app(self.config)) as c:
            m = c.post("/api/record/start", json={"title": "網頁錄音", "source": "browser"}).json()
            token, mid = m["browser_token"], m["id"]
            self.assertEqual(c.get("/api/status").json()["source"], "browser")
            # 別的網頁（token 不對）不能塞資料
            self.assertEqual(c.post("/api/record/chunk", params={"token": "x"}, content=second).status_code, 409)
            for _ in range(2):
                r = c.post("/api/record/chunk", params={"token": token}, content=second)
                self.assertEqual(r.json()["state"], "recording")
            live = c.get("/api/audio/live").json()
            self.assertTrue(live["wave"])  # 聲波圖讀得到網頁傳來的聲音
            c.post("/api/record/pause")
            self.assertEqual(c.post("/api/record/chunk", params={"token": token}, content=second).json()["state"],
                             "paused")
            c.post("/api/record/resume")
            c.post("/api/record/chunk", params={"token": token}, content=second + b"\x01")  # 半個樣本要丟掉
            c.post("/api/record/stop")
            self.assertEqual(c.post("/api/record/chunk", params={"token": token}, content=second).status_code, 409)
            meeting = c.get(f"/api/meetings/{mid}").json()
            with wave.open(meeting["audio_path"], "rb") as w:
                self.assertEqual(w.getnframes(), 3 * 16000)
            self.assertEqual(meeting["duration_sec"], 3.0)
            self.assertIn("網頁麥克風", [e["detail"] for e in meeting["events"]])
            self.assertIsNone(meeting["warning"])  # 不是 dummy 測試音，也不是靜音

    def test_switch_microphone(self):
        """網頁切換裝置麥克風：錄音中不能切、切換後存在 settings.json，重開也記得。"""
        with TestClient(build_app(self.config)) as c:
            d = c.get("/api/audio/devices").json()
            self.assertEqual(d["backend"], "dummy")
            self.assertEqual(d["current"], "")
            self.assertTrue(d["devices"])
            r = c.post("/api/audio/device", json={"device": "plughw:9,0"}).json()
            self.assertEqual(r["current"], "plughw:9,0")
            self.assertIn("plughw:9,0", [x["id"] for x in r["devices"]])  # 找不到的裝置也要列出來
            self.assertEqual(c.get("/api/status").json()["audio_device"], "plughw:9,0")
            c.post("/api/record/start")
            self.assertEqual(c.post("/api/audio/device", json={"device": ""}).status_code, 409)
            self.assertEqual(c.post("/api/audio/test").status_code, 409)
            c.post("/api/record/stop")
        # 重新啟動（新的 app、同一個資料夾）
        with TestClient(build_app(self.config)) as c:
            self.assertEqual(c.get("/api/audio/devices").json()["current"], "plughw:9,0")
            c.post("/api/audio/device", json={"device": None})
            self.assertEqual(c.get("/api/status").json()["audio_device"], "default")

    def test_microphone_is_not_configured_by_env(self):
        with mock.patch.dict("os.environ", {"MMT_AUDIO_DEVICE": "plughw:9,0"}):
            self.assertIsNone(Config.from_env().audio_device)

    def test_mic_test(self):
        with TestClient(build_app(self.config)) as c:
            r = c.post("/api/audio/test", params={"seconds": 0.5})
            self.assertEqual(r.status_code, 200, r.text)
            r = r.json()
            self.assertGreater(r["peak_db"], -40)  # dummy 測試音有聲音
            self.assertTrue(r["wave"])
            self.assertEqual(c.get("/api/status").json()["state"], "idle")
            self.assertEqual(c.get("/api/meetings").json(), [])  # 試音不會變成一場會議
            self.assertFalse((self.config.recordings_dir / ".mictest.wav").exists())

    def test_no_microphone(self):
        """裝置上完全沒有麥克風（例如樹莓派只有耳機孔）：清單顯示原因，不能用裝置麥克風錄，網頁麥克風照常。"""
        from unittest import mock

        from recorder.backends import NO_MIC_TEXT, DummyBackend
        self.config.ssl_certfile, self.config.ssl_port = "cert.pem", 8443
        with mock.patch.object(DummyBackend, "no_mic_reason", return_value=NO_MIC_TEXT), \
                TestClient(build_app(self.config)) as c:
            warning = c.get("/api/audio/devices").json()["warning"]
            self.assertIn("耳機孔", warning)
            self.assertIn(":8443", warning)   # 告訴使用者網頁麥克風要開的 https 網址
            r = c.post("/api/record/start")
            self.assertEqual(r.status_code, 409)
            self.assertIn("耳機孔", r.json()["detail"])
            self.assertEqual(c.post("/api/audio/test").status_code, 409)
            self.assertEqual(c.get("/api/meetings").json(), [])
            r = c.post("/api/record/start", json={"source": "browser"})
            self.assertEqual(r.status_code, 200, r.text)
            c.post("/api/record/stop")

    def test_addresses(self):
        self.config.ssl_auto = False
        with TestClient(build_app(self.config)) as c:
            s = c.get("/api/status").json()
            self.assertTrue(s["address"].startswith("http://"))
            self.assertIsNone(s["https_address"])
            self.assertIsNone(c.get("/api/audio/devices").json()["warning"])
        self.config.ssl_certfile, self.config.ssl_keyfile = "cert.pem", "key.pem"
        with TestClient(build_app(self.config)) as c:
            s = c.get("/api/status").json()
            self.assertRegex(s["address"], r"^http://.*:8000$")       # HTTP 照常（kiosk 用）
            self.assertRegex(s["https_address"], r"^https://.*:8443$")

    def test_ssl_auto_generates_certificate_by_default(self):
        import ssl

        from main import server_configs
        from app.tls import ensure_certificate
        with TestClient(build_app(self.config)) as c:
            self.assertRegex(c.get("/api/status").json()["https_address"], r"^https://.*:8443$")
        cert, key = Path(self.config.ssl_certfile), Path(self.config.ssl_keyfile)
        self.assertTrue(cert.is_relative_to(self.config.data_dir))
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)   # 憑證與私鑰可用且相符
        self.assertEqual([c.port for c in server_configs(self.config, object())], [8000, 8443])

        before = cert.read_bytes()
        self.config.ssl_certfile = self.config.ssl_keyfile = None
        ensure_certificate(self.config)   # 重新啟動沿用同一張，瀏覽器不用再按一次「繼續前往」
        self.assertEqual(cert.read_bytes(), before)

    def test_ssl_auto_disabled_or_custom_certificate(self):
        from app.tls import ensure_certificate
        self.config.ssl_auto = False
        ensure_certificate(self.config)
        self.assertIsNone(self.config.ssl_certfile)
        self.config.ssl_auto, self.config.ssl_certfile = True, "custom.pem"
        ensure_certificate(self.config)
        self.assertEqual(self.config.ssl_certfile, "custom.pem")
        self.assertFalse(self.config.ssl_dir.exists())

    def test_ssl_auto_failure_keeps_http(self):
        with mock.patch("app.tls.certificate._generate", side_effect=OSError("唯讀")), \
                TestClient(build_app(self.config)) as c:
            self.assertIsNone(c.get("/api/status").json()["https_address"])

    def test_ssl_auto_env(self):
        for value, expected in ((None, True), ("", True), ("1", True), ("0", False)):
            with self.subTest(value=value), mock.patch.dict("os.environ"):
                os.environ.pop("MMT_SSL_AUTO", None)
                if value is not None:
                    os.environ["MMT_SSL_AUTO"] = value
                self.assertEqual(Config.from_env().ssl_auto, expected)

    def test_server_configs(self):
        from main import server_configs
        app = object()
        [only] = server_configs(self.config, app)
        self.assertEqual((only.port, only.ssl_certfile), (8000, None))
        self.config.ssl_certfile, self.config.ssl_keyfile = "cert.pem", "key.pem"
        http, https = server_configs(self.config, app)
        self.assertEqual((http.port, http.ssl_certfile, http.lifespan), (8000, None, "auto"))
        self.assertEqual((https.port, https.ssl_certfile, https.lifespan), (8443, "cert.pem", "off"))
        self.config.ssl_port = 8000   # 同一個埠 = 只開 HTTPS（舊設定）
        [only] = server_configs(self.config, app)
        self.assertEqual((only.port, only.ssl_certfile, only.lifespan), (8000, "cert.pem", "auto"))

    def test_unknown_source(self):
        with TestClient(build_app(self.config)) as c:
            self.assertEqual(c.post("/api/record/start", json={"source": "x"}).status_code, 409)
            self.assertEqual(c.get("/api/status").json()["state"], "idle")


if __name__ == "__main__":
    unittest.main()

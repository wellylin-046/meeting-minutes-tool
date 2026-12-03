"""MeetingController：統合所有模組的核心。

網頁（以及之後的實體按鈕）只呼叫這裡的方法；這裡負責
錄音器狀態、資料庫紀錄、會後處理排程與當機救回。
"""
from __future__ import annotations

import json
import logging
import secrets
import shutil
import threading
import time
from datetime import datetime

from config import Config
from device.network import local_ip
from recorder import (BrowserBackend, Recorder, RecorderError, RecorderState, audio_level,
                      find_segments, merge_segments, read_tail, summarize_wave, wav_duration)

from .pipeline import Pipeline
from .storage import Storage, now_iso

log = logging.getLogger(__name__)


# 峰值低於 -40 dBFS（約滿格的 1%）視為沒錄到聲音
SILENCE_PEAK_DB = -40.0
# 網頁錄音：超過這麼多秒沒收到音訊（分頁關掉、手機鎖螢幕、斷線）就自動暫停
BROWSER_TIMEOUT_SEC = 15.0
SOURCES = ("device", "browser")   # 裝置上的麥克風 / 網頁（瀏覽器）的麥克風
SOURCE_TEXT = {"device": "裝置麥克風", "browser": "網頁麥克風"}


class StateError(RuntimeError):
    """目前狀態不允許這個操作（例如沒在錄音卻按停止）。"""


def fmt_elapsed(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


class MeetingController:
    def __init__(self, config: Config, storage: Storage, recorder: Recorder,
                 pipeline: Pipeline):
        self.config = config
        self.storage = storage
        self.recorder = recorder
        self.pipeline = pipeline
        self.meeting_id: str | None = None
        self.source = "device"
        self._browser = BrowserBackend(sample_rate=config.sample_rate, channels=1)
        self._browser_token: str | None = None
        self._lock = threading.RLock()
        self._stop_ticker = threading.Event()
        self._ticker: threading.Thread | None = None
        self._ip = local_ip()
        self._load_settings()

    # ---------- 生命週期 ----------

    def startup(self) -> None:
        log.info("錄音後端：%s，裝置：%s", self.config.audio_backend, self.config.audio_device or "default")
        if self.config.dummy_steps:
            log.warning("會後處理使用 dummy 假資料：%s", ", ".join(sorted(self.config.dummy_steps)))
        self.pipeline.start()
        self.recover()
        self._ticker = threading.Thread(target=self._tick_loop, name="ticker", daemon=True)
        self._ticker.start()
        log.info("系統就緒：%s", "、".join(a for a in (self.http_address, self.https_address) if a))

    def shutdown(self) -> None:
        self._stop_ticker.set()
        if self._ticker:
            self._ticker.join(2)
        if self.recorder.state != RecorderState.IDLE:
            try:
                self.stop(reason="shutdown", process=False)  # 開機後 recover() 會接著處理
            except Exception:
                log.exception("關機時停止錄音失敗")
        self.pipeline.stop()
        self.storage.close()

    def recover(self) -> None:
        """救回上次當機／斷電時沒結束的會議。"""
        for m in self.storage.find_by_status("recording", "paused"):
            mid = m["id"]
            segments = find_segments(self.recorder.meeting_dir(mid))
            try:
                path = merge_segments(segments, self.recorder.meeting_dir(mid) / "meeting.wav")
            except RecorderError as e:
                self.storage.update_meeting(mid, status="failed", ended_at=now_iso(), error=f"中斷且無法救回：{e}")
                self.storage.add_event(mid, "error", "錄音中斷，沒有可用的音訊")
                continue
            self.storage.update_meeting(mid, audio_path=str(path), ended_at=now_iso(),
                                        duration_sec=round(wav_duration(path), 1))
            self.storage.add_event(mid, "recovered", f"從 {len(segments)} 個分段救回")
            log.warning("救回中斷的會議 %s", mid)
            self.pipeline.submit(mid)
        for m in self.storage.find_by_status("processing"):
            self.pipeline.submit(m["id"])

    # ---------- 麥克風選擇（網頁上切換，存在 data/settings.json，重開機後保留） ----------

    @property
    def _settings_path(self):
        return self.config.data_dir / "settings.json"

    def _load_settings(self) -> None:
        try:
            settings = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            log.exception("無法讀取 %s，忽略", self._settings_path)
            return
        if "audio_device" in settings:
            self._apply_device(settings["audio_device"])
            log.info("使用網頁上選的麥克風：%s", self.config.audio_device or "default")

    def _apply_device(self, device: str | None) -> None:
        self.recorder.backend.set_device(device or None)
        self.config.audio_device = self.recorder.backend.device

    def audio_devices(self) -> dict:
        devices = self.recorder.backend.list_devices()
        current = self.config.audio_device or ""
        if current and all(d["id"] != current for d in devices):  # 設定的裝置目前沒接上
            devices.append({"id": current, "name": f"{current}（目前找不到這個裝置）"})
        return {"backend": self.config.audio_backend, "current": current, "devices": devices,
                "warning": self._no_mic_reason()}

    def _no_mic_reason(self) -> str | None:
        """裝置上沒有任何麥克風時的說明（含手機／筆電改用網頁麥克風的網址）。"""
        reason = self.recorder.backend.no_mic_reason()
        if reason and self.https_address:
            reason += f"（手機／筆電開 {self.https_address}）"
        return reason

    @property
    def http_address(self) -> str | None:
        return None if self.config.https_only else f"http://{self._ip}:{self.config.port}"

    @property
    def https_address(self) -> str | None:
        if not self.config.ssl_certfile:
            return None
        return f"https://{self._ip}:{self.config.ssl_port}"

    def set_audio_device(self, device: str | None) -> dict:
        with self._lock:
            if self.recorder.state != RecorderState.IDLE:
                raise StateError("錄音中不能切換麥克風，請先停止錄音")
            self._apply_device((device or "").strip() or None)
            settings = {}
            try:
                settings = json.loads(self._settings_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            settings["audio_device"] = self.config.audio_device or ""
            self._settings_path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
            log.info("切換麥克風：%s", self.config.audio_device or "default")
        return self.audio_devices()

    def test_mic(self, seconds: float = 2.0) -> dict:
        """試音：用目前選的裝置麥克風錄幾秒，回傳音量讓網頁判斷有沒有收到聲音（不會存成會議）。"""
        seconds = min(max(seconds, 0.5), 5.0)
        path = self.config.recordings_dir / ".mictest.wav"
        with self._lock:
            if self.recorder.state != RecorderState.IDLE:
                raise StateError("錄音中不能試音")
            if reason := self._no_mic_reason():
                raise RecorderError(reason)
            backend = self.recorder.backend
            try:
                backend.start(path)
                time.sleep(seconds)
            finally:
                backend.stop()
            try:
                peak, rms = audio_level(path)
                samples = read_tail(path, seconds, backend.sample_rate, backend.channels)
            except Exception as e:
                raise RecorderError(f"試音失敗：{e}") from e
            finally:
                path.unlink(missing_ok=True)
        return {"device": self.config.audio_device or "default", "peak_db": peak, "rms_db": rms,
                "wave": summarize_wave(samples, 120)["wave"]}

    # ---------- 錄音控制 ----------

    def start(self, title: str | None = None, source: str = "device") -> dict:
        """source="browser" 時改收網頁傳來的音訊（write_browser_audio），回傳值多一個 browser_token。"""
        with self._lock:
            if self.recorder.state != RecorderState.IDLE:
                raise StateError("已經有會議在錄音")
            if source not in SOURCES:
                raise StateError(f"未知的錄音來源 {source!r}，可用：{', '.join(SOURCES)}")
            if source == "device" and (reason := self._no_mic_reason()):
                raise RecorderError(reason)
            required_bytes = (self.config.sample_rate * self.config.channels * 2
                              * max(1, self.config.max_minutes) * 60)
            try:
                free_bytes = shutil.disk_usage(self.config.recordings_dir).free
            except OSError as e:
                raise RecorderError(f"無法確認錄音磁碟空間：{e}") from e
            if free_bytes < required_bytes:
                required_mb = required_bytes / 1_000_000
                free_mb = free_bytes / 1_000_000
                raise RecorderError(
                    f"磁碟空間不足：剩餘 {free_mb:.1f} MB，依 {self.config.max_minutes} 分鐘錄音設定"
                    f"至少需要 {required_mb:.1f} MB。請清理錄音磁碟後再試。")
            now = datetime.now()
            mid = now.strftime("%Y%m%d-%H%M%S")
            n = 1
            while self.storage.exists(mid):
                n += 1
                mid = f"{now:%Y%m%d-%H%M%S}-{n}"
            title = (title or "").strip() or f"會議 {now:%Y-%m-%d %H:%M}"
            self.storage.create_meeting(mid, title)
            try:
                self.recorder.start(mid, self._browser if source == "browser" else None)
            except RecorderError as e:
                self.storage.update_meeting(mid, status="failed", ended_at=now_iso(), error=str(e))
                self.storage.add_event(mid, "error", str(e))
                raise
            self.storage.add_event(mid, "start", SOURCE_TEXT[source])
            self.meeting_id = mid
            self.source = source
            self._browser_token = secrets.token_urlsafe(16) if source == "browser" else None
            result = self.storage.get_meeting(mid)
            if self._browser_token:
                result["browser_token"] = self._browser_token
            return result

    def write_browser_audio(self, token: str, pcm: bytes) -> dict:
        """收網頁錄音的一小段 PCM（16-bit、單聲道、config.sample_rate）。

        只接受開始錄音那個網頁（token 相符）傳來的資料；暫停中收到的會直接丟掉。
        """
        with self._lock:
            if self.source != "browser" or not self._browser_token or token != self._browser_token:
                raise StateError("目前沒有由這個網頁進行的錄音")
            if self.recorder.state == RecorderState.RECORDING:
                self._browser.write(pcm)
            return {"state": self.recorder.state.value}

    def pause(self) -> dict:
        with self._lock:
            self._check_recorder_health()
            if self.recorder.state != RecorderState.RECORDING:
                raise StateError("目前沒有在錄音")
            self.recorder.pause()
            self.storage.update_meeting(self.meeting_id, status="paused")
            self.storage.add_event(self.meeting_id, "pause", fmt_elapsed(self.recorder.elapsed))
            return self.status()

    def resume(self) -> dict:
        with self._lock:
            if self.recorder.state != RecorderState.PAUSED:
                raise StateError("目前沒有暫停")
            self.recorder.resume()
            self.storage.update_meeting(self.meeting_id, status="recording")
            self.storage.add_event(self.meeting_id, "resume")
            return self.status()

    def stop(self, reason: str = "manual", process: bool = True) -> dict:
        with self._lock:
            self._check_recorder_health()
            if self.recorder.state == RecorderState.IDLE:
                raise StateError("目前沒有在錄音")
            mid, self.meeting_id = self.meeting_id, None
            source, self.source, self._browser_token = self.source, "device", None
            elapsed = self.recorder.elapsed
            try:
                path = self.recorder.stop()
            except RecorderError as e:
                self.storage.update_meeting(mid, status="failed", ended_at=now_iso(), error=str(e))
                self.storage.add_event(mid, "error", str(e))
                raise
            if source == "browser":  # 網路斷斷續續時，實際收到的音訊長度才準
                try:
                    elapsed = wav_duration(path)
                except Exception:
                    log.exception("無法讀取錄音長度")
            self.storage.update_meeting(mid, ended_at=now_iso(), duration_sec=round(elapsed, 1),
                                        audio_path=str(path))
            self.storage.add_event(mid, "stop", f"{reason}，長度 {fmt_elapsed(elapsed)}")
            self._check_level(mid, path, source)
        if process:
            self.pipeline.submit(mid)
        return self.storage.get_meeting(mid)

    def _check_level(self, meeting_id: str, path, source: str = "device") -> None:
        try:
            peak, rms = audio_level(path)
        except Exception:
            log.exception("無法分析音量")
            return
        self.storage.add_event(meeting_id, "level", f"峰值 {peak} dBFS，平均 {rms} dBFS")
        warning = None
        if source == "device" and self.config.audio_backend == "dummy":
            warning = "dummy 測試模式：這是測試音，不是麥克風錄音"
        elif peak < SILENCE_PEAK_DB and source == "browser":
            warning = (f"錄音幾乎沒有聲音（峰值 {peak} dBFS），請檢查瀏覽器是否允許使用麥克風、"
                       f"系統設定中選的輸入裝置是否正確")
            log.warning("%s：%s", meeting_id, warning)
        elif peak < SILENCE_PEAK_DB:
            warning = (f"錄音幾乎沒有聲音（峰值 {peak} dBFS），請檢查麥克風是否靜音、"
                       f"網頁的「麥克風」是否選對")
            log.warning("%s：%s", meeting_id, warning)
        self.storage.update_meeting(meeting_id, warning=warning)

    # ---------- 會議管理 ----------

    def reprocess(self, meeting_id: str) -> dict:
        m = self._get_finished(meeting_id)
        if not m["audio_path"]:
            raise StateError("這場會議沒有錄音檔")
        if self.pipeline.is_busy(meeting_id):
            raise StateError("這場會議正在處理中")
        self.pipeline.submit(meeting_id)
        return self.storage.get_meeting(meeting_id)

    def delete(self, meeting_id: str) -> None:
        self._get_finished(meeting_id)
        if self.pipeline.is_busy(meeting_id):
            raise StateError("處理中的會議不能刪除，請等處理完成")
        self.storage.delete_meeting(meeting_id)
        shutil.rmtree(self.recorder.meeting_dir(meeting_id), ignore_errors=True)
        log.info("已刪除會議 %s", meeting_id)

    def _get_finished(self, meeting_id: str) -> dict:
        m = self.storage.get_meeting(meeting_id)
        if m is None:
            raise KeyError(meeting_id)
        if meeting_id == self.meeting_id:
            raise StateError("這場會議還在錄音")
        return m

    # ---------- 狀態與顯示 ----------

    def status(self) -> dict:
        with self._lock:
            self._check_recorder_health()
            return self._status_unlocked()

    def _status_unlocked(self) -> dict:
        mid = self.meeting_id
        meeting = self.storage.get_meeting(mid) if mid else None
        return {
            "state": self.recorder.state.value,
            "recording_error": self.recorder.health_error,
            "meeting": {"id": mid, "title": meeting["title"]} if meeting else None,
            "elapsed_sec": round(self.recorder.elapsed, 1) if mid else 0,
            "source": self.source if mid else None,
            "processing": {"meeting_id": self.pipeline.current, "step": self.pipeline.current_step}
            if self.pipeline.current else None,
            "address": self.http_address or self.https_address,
            "https_address": self.https_address,
            "audio_backend": self.config.audio_backend,
            "audio_device": self.config.audio_device or "default",
            "dummy_steps": sorted(self.config.dummy_steps),
            "sample_rate": self.config.sample_rate,
        }

    def _check_recorder_health(self) -> None:
        reason = self.recorder.check_health()
        if reason and self.meeting_id:
            meeting = self.storage.get_meeting(self.meeting_id)
            if meeting and meeting["status"] == "recording":
                self.storage.update_meeting(self.meeting_id, status="paused")
                self.storage.add_event(self.meeting_id, "error", reason)

    def live(self, seconds: float = 0.1, points: int = 200) -> dict:
        """網頁聲波圖用：目前錄到的聲音。暫停／待機時 wave 是空的。"""
        seconds = min(max(seconds, 0.02), 2.0)
        return {"state": self.recorder.state.value,
                **summarize_wave(self.recorder.live(seconds), min(max(points, 10), 1000))}

    def _check_browser_timeout(self) -> None:
        with self._lock:
            if (self.source == "browser" and self.recorder.state == RecorderState.RECORDING
                    and time.monotonic() - self._browser.last_write > BROWSER_TIMEOUT_SEC):
                log.warning("超過 %.0f 秒沒收到網頁音訊，自動暫停", BROWSER_TIMEOUT_SEC)
                self.pause()
                self.storage.add_event(self.meeting_id, "warning",
                                       f"超過 {BROWSER_TIMEOUT_SEC:.0f} 秒沒收到網頁的聲音（分頁關閉或斷線），自動暫停")

    def _tick_loop(self) -> None:
        last_ip_check = 0
        while not self._stop_ticker.wait(1.0):
            try:
                last_ip_check += 1
                if last_ip_check >= 30:  # Wi-Fi 可能晚連上或換 IP
                    self._ip, last_ip_check = local_ip(), 0
                if (self.recorder.state != RecorderState.IDLE
                        and self.recorder.elapsed >= self.config.max_minutes * 60):
                    log.warning("超過 %d 分鐘，自動停止", self.config.max_minutes)
                    self.stop(reason=f"超過 {self.config.max_minutes} 分鐘自動停止")
                with self._lock:
                    self._check_recorder_health()
                self._check_browser_timeout()
            except Exception:
                log.exception("ticker 錯誤")

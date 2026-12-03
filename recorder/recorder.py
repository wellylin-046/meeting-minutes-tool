"""錄音控制：開始 / 暫停 / 繼續 / 停止。

每次「開始」或「繼續」會錄一個分段檔 segment_000.wav、segment_001.wav…，
「停止」時把分段合併成 meeting.wav。這樣暫停不需要後端支援，
當機時已錄的分段也還在，重開機後可以救回來（見 MeetingController.recover）。
"""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
import wave
from array import array
from enum import Enum
from pathlib import Path

from .backends import AudioBackend, RecorderError

log = logging.getLogger(__name__)

FINAL_NAME = "meeting.wav"


class RecorderState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"


class Recorder:
    def __init__(self, backend: AudioBackend, recordings_dir: Path):
        self.backend = backend          # 預設（裝置上的麥克風）
        self.active = backend           # 這場會議實際使用的後端（網頁錄音時是 BrowserBackend）
        self.recordings_dir = recordings_dir
        self.state = RecorderState.IDLE
        self._lock = threading.Lock()
        self._dir: Path | None = None
        self._segments: list[Path] = []
        self._elapsed_before = 0.0
        self._segment_started: float | None = None
        self.health_error: str | None = None

    @property
    def elapsed(self) -> float:
        """實際錄到的秒數（不含暫停時間）。"""
        started = self._segment_started
        running = time.monotonic() - started if started is not None else 0.0
        return self._elapsed_before + running

    def live(self, seconds: float = 0.1) -> list[int]:
        """目前正在錄的聲音（最近 seconds 秒的樣本，-32768~32767）。沒在錄音時回傳空列表。

        直接讀正在寫入的分段檔尾端，所以 arecord / sounddevice / dummy 都適用，
        也不會跟錄音搶麥克風。
        """
        if self.state != RecorderState.RECORDING or not self._segments:
            return []
        return read_tail(self._segments[-1], seconds, self.active.sample_rate, self.active.channels)

    def check_health(self) -> str | None:
        """Detect an unexpectedly ended backend and keep its partial segment stoppable."""
        with self._lock:
            if self.state == RecorderState.RECORDING:
                reason = self.active.failure_reason()
                if reason:
                    self.active.stop()
                    if self._segment_started is not None:
                        self._elapsed_before += time.monotonic() - self._segment_started
                        self._segment_started = None
                    self.state = RecorderState.PAUSED
                    self.health_error = reason
                    log.error("錄音中斷：%s", reason)
            return self.health_error

    def meeting_dir(self, meeting_id: str) -> Path:
        return self.recordings_dir / meeting_id

    def start(self, meeting_id: str, backend: AudioBackend | None = None) -> None:
        """backend 不給就用預設的；網頁錄音時傳入 BrowserBackend。"""
        with self._lock:
            if self.state != RecorderState.IDLE:
                raise RecorderError("已經在錄音中")
            self.active = backend or self.backend
            self._dir = self.meeting_dir(meeting_id)
            self._dir.mkdir(parents=True, exist_ok=True)
            self._segments = []
            self._elapsed_before = 0.0
            self.health_error = None
            try:
                self._start_segment()
            except RecorderError:
                self.active = self.backend
                raise
            self.state = RecorderState.RECORDING
            log.info("開始錄音 %s", meeting_id)

    def pause(self) -> None:
        with self._lock:
            if self.state != RecorderState.RECORDING:
                raise RecorderError("目前沒有在錄音，無法暫停")
            self._end_segment()
            self.state = RecorderState.PAUSED

    def resume(self) -> None:
        with self._lock:
            if self.state != RecorderState.PAUSED:
                raise RecorderError("目前沒有暫停，無法繼續")
            self._start_segment()
            self.state = RecorderState.RECORDING
            self.health_error = None

    def stop(self) -> Path:
        """停止錄音並回傳合併後的 WAV 路徑。"""
        with self._lock:
            if self.state == RecorderState.IDLE:
                raise RecorderError("目前沒有在錄音")
            if self.state == RecorderState.RECORDING:
                self._end_segment()
            segments, out_dir = self._segments, self._dir
            self.state = RecorderState.IDLE
            self._segments, self._dir = [], None
            self._elapsed_before = 0.0
            self.active = self.backend
            self.health_error = None
        out = merge_segments(segments, out_dir / FINAL_NAME)
        log.info("錄音完成：%s", out)
        return out

    def _start_segment(self) -> None:
        path = self._dir / f"segment_{len(self._segments):03d}.wav"
        self.active.start(path)  # 失敗會丟 RecorderError，狀態不變
        self._segments.append(path)
        self._segment_started = time.monotonic()

    def _end_segment(self) -> None:
        self.active.stop()
        self._elapsed_before += time.monotonic() - self._segment_started
        self._segment_started = None


WAV_HEADER = 44  # arecord 與 Python wave 寫的 PCM 標頭都是 44 bytes


def read_tail(path: Path, seconds: float, sample_rate: int, channels: int = 1) -> list[int]:
    """讀「還在寫入中」的 16-bit WAV 最後 seconds 秒，回傳第一聲道的樣本。"""
    frame = 2 * channels
    want = int(seconds * sample_rate) * frame
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            if size <= WAV_HEADER:
                return []
            start = max(WAV_HEADER, WAV_HEADER + (size - WAV_HEADER - want) // frame * frame)
            f.seek(start)
            data = f.read(want)
    except OSError:  # 分段剛切換或被合併刪除
        return []
    data = data[: len(data) // frame * frame]
    samples = array("h", data)
    if sys.byteorder == "big":
        samples.byteswap()
    return list(samples[::channels])


def summarize_wave(samples: list[int], points: int = 200) -> dict:
    """把樣本整理成網頁畫聲波圖用的資料：峰值、RMS（dBFS）與降採樣的波形（-1~1）。"""
    if not samples:
        return {"peak_db": -120.0, "rms_db": -120.0, "wave": []}
    peak = max(max(samples), -min(samples))
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    step = max(1, len(samples) // points)
    # 每格取絕對值最大的樣本，短促的聲音才不會被降採樣吃掉
    wave_ = [round(max(samples[i:i + step], key=abs) / 32768, 3) for i in range(0, len(samples), step)]

    def db(v: float) -> float:
        return round(20 * math.log10(v / 32768), 1) if v > 0 else -120.0

    return {"peak_db": db(peak), "rms_db": db(rms), "wave": wave_[:points]}


def find_segments(meeting_dir: Path) -> list[Path]:
    return sorted(meeting_dir.glob("segment_*.wav"))


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def audio_level(path: Path) -> tuple[float, float]:
    """回傳 (峰值 dBFS, RMS dBFS)，用來判斷是不是錄到一片寂靜。只支援 16-bit。"""
    peak, total, count = 0, 0, 0
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            return 0.0, 0.0
        while data := w.readframes(65536):
            samples = array("h", data)
            if sys.byteorder == "big":
                samples.byteswap()
            if samples:
                peak = max(peak, max(samples), -min(samples))
                total += sum(s * s for s in samples)
                count += len(samples)

    def db(v: float) -> float:
        return round(20 * math.log10(v / 32768), 1) if v > 0 else -120.0

    return db(peak), db(math.sqrt(total / count) if count else 0)


def merge_segments(segments: list[Path], out_path: Path, delete: bool = True) -> Path:
    """把分段 WAV 依序接成一個檔；壞掉或空的分段會略過。"""
    valid: list[Path] = []
    for seg in segments:
        if not seg.exists():
            continue
        try:
            with wave.open(str(seg), "rb") as w:
                if w.getnframes() > 0:
                    valid.append(seg)
        except (wave.Error, EOFError) as e:
            log.warning("略過無法讀取的分段 %s：%s", seg.name, e)
    if not valid:
        raise RecorderError("沒有錄到任何音訊，請檢查麥克風")

    with wave.open(str(valid[0]), "rb") as first:
        params = (first.getnchannels(), first.getsampwidth(), first.getframerate())

    tmp = out_path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as out:
        out.setnchannels(params[0])
        out.setsampwidth(params[1])
        out.setframerate(params[2])
        for seg in valid:
            with wave.open(str(seg), "rb") as w:
                if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != params:
                    log.warning("分段 %s 格式不同，略過", seg.name)
                    continue
                while data := w.readframes(65536):
                    out.writeframes(data)
    tmp.replace(out_path)

    if delete:
        for seg in segments:
            seg.unlink(missing_ok=True)
    return out_path

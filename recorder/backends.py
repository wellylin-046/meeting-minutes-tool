"""錄音後端：把麥克風的聲音寫成一個 WAV 檔。

- arecord     ：樹莓派內建（alsa-utils），不需額外套件，預設使用
- sounddevice ：Python 套件，跨平台（Windows / macOS 開發用）
- dummy       ：不需要麥克風，寫入合成的「說話聲」，給開發與自動測試用
"""
from __future__ import annotations

import json
import logging
import math
import os
import queue
import re
import signal
import struct
import subprocess
import threading
import time
import wave
from abc import ABC, abstractmethod
from pathlib import Path

log = logging.getLogger(__name__)


class RecorderError(RuntimeError):
    """錄音相關錯誤，訊息會直接顯示在網頁上。"""


class AudioBackend(ABC):
    def __init__(self, sample_rate: int = 16000, channels: int = 1, device: str | None = None):
        self.sample_rate = sample_rate
        self.channels = channels
        self.device = device

    @abstractmethod
    def start(self, path: Path) -> None:
        """開始把音訊寫入 path，失敗要丟 RecorderError。"""

    @abstractmethod
    def stop(self) -> None:
        """停止並把檔案正確關閉；沒在錄音時呼叫也要安全。"""

    def list_devices(self) -> list[dict]:
        """可選的麥克風：[{"id": 填進 device 的值（"" = 預設）, "name": 顯示名稱}]。"""
        return [{"id": "", "name": "系統預設"}]

    def set_device(self, device: str | None) -> None:
        """換麥克風，下一個錄音分段開始生效（只在沒錄音時呼叫）。"""
        self.device = device or None

    def no_mic_reason(self) -> str | None:
        """確定這台機器沒有任何麥克風時回傳原因（給網頁顯示）；有麥克風或無法判斷時回傳 None。"""
        return None

    def failure_reason(self) -> str | None:
        """Unexpected recording failure, if the backend can detect one."""
        return None


NO_MIC_TEXT = ("這台機器找不到任何麥克風（arecord -l 是空的）。"
               "樹莓派的 3.5mm 耳機孔只能輸出聲音、沒有麥克風輸入，耳麥插在上面錄不到；"
               "請接 USB 麥克風或 USB 音效卡（插上後按「重新整理」），或把錄音來源改成「這個網頁的麥克風」")


def capture_cards() -> list[tuple[str, str, str, str]] | None:
    """`arecord -l` 列出的錄音硬體：[(卡號, 卡名, 裝置號, 裝置名)]；沒有 arecord 時回傳 None。"""
    try:
        out = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=5,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    # card 1: Device [USB Audio Device], device 0: USB Audio [USB Audio]
    return re.findall(r"^card (\d+): \S+ \[(.*?)\], device (\d+): .*?\[(.*?)\]", out, re.M)


def normalize_alsa_device(device: str | None) -> str | None:
    """讓只填卡號也能用：'3' → 'plughw:3,0'、'3,1' → 'plughw:3,1'。"""
    if not device:
        return None
    device = device.strip()
    if re.fullmatch(r"\d+", device):
        return f"plughw:{device},0"
    if re.fullmatch(r"\d+,\d+", device):
        return f"plughw:{device}"
    return device


PIPEWIRE_PREFIX = "pipewire:"   # 裝置寫成 pipewire:<node.name> = 透過 PipeWire 錄指定的麥克風


def pipewire_sources() -> list[dict] | None:
    """PipeWire 上的麥克風（node.name、名稱）；這台沒有 PipeWire 時回傳 None。"""
    try:
        if subprocess.run(["pgrep", "-x", "pipewire"], capture_output=True, timeout=3).returncode != 0:
            return None
        out = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout
        objects = json.loads(out or "[]")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    sources = []
    for o in objects:
        props = (o.get("info") or {}).get("props") or {}
        if o.get("type") == "PipeWire:Interface:Node" and props.get("media.class") == "Audio/Source":
            name = props.get("node.name")
            if name:
                sources.append({"id": PIPEWIRE_PREFIX + name,
                                "name": props.get("node.description") or props.get("node.nick") or name})
    return sources


class ArecordBackend(AudioBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        normalized = normalize_alsa_device(self.device)
        if normalized != self.device:
            log.info("麥克風 %s 轉成 arecord 裝置 %s", self.device, normalized)
        self.device = normalized
        self._proc: subprocess.Popen | None = None
        self._errlog: Path | None = None

    def set_device(self, device: str | None) -> None:
        self.device = normalize_alsa_device(device)

    def list_devices(self) -> list[dict]:
        devices = [{"id": "", "name": "系統預設（default）"}]
        # 有 PipeWire（桌面版）時，直接開 plughw 常會「裝置忙碌」，改列 PipeWire 的麥克風
        sources = pipewire_sources()
        if sources:
            return devices + sources
        for card, card_name, dev, dev_name in capture_cards() or []:
            name = card_name if dev_name in card_name else f"{card_name} - {dev_name}"
            devices.append({"id": f"plughw:{card},{dev}", "name": f"{name}（plughw:{card},{dev}）"})
        return devices

    def no_mic_reason(self) -> str | None:
        # 藍牙等麥克風不在 arecord -l 裡，所以 PipeWire 也沒有麥克風時才算「確定沒有」
        if capture_cards() == [] and not pipewire_sources():
            return NO_MIC_TEXT
        return None

    def start(self, path: Path) -> None:
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(self.sample_rate),
               "-c", str(self.channels), "-t", "wav"]
        # LC_ALL=C：錯誤訊息固定為英文，下面才判斷得出錯誤類型
        env = {**os.environ, "LC_ALL": "C"}
        if self.device and self.device.startswith(PIPEWIRE_PREFIX):
            cmd += ["-D", "pipewire"]
            env["PIPEWIRE_NODE"] = self.device[len(PIPEWIRE_PREFIX):]
        elif self.device:
            cmd += ["-D", self.device]
        cmd.append(str(path))

        # stderr 寫到檔案而不是 PIPE，避免長時間錄音時 overrun 警告塞滿管線卡住
        self._errlog = path.with_suffix(".arecord.log")
        with open(self._errlog, "wb") as err:
            try:
                self._proc = subprocess.Popen(cmd, stderr=err, env=env)
            except FileNotFoundError as e:
                raise RecorderError("找不到 arecord，請執行 sudo apt install alsa-utils") from e

        time.sleep(0.3)  # 裝置不存在時 arecord 會馬上結束
        if self._proc.poll() is not None:
            msg = self._errlog.read_text(errors="replace").strip()
            self._proc = None
            hint = "用 arecord -l 確認裝置"
            if "unknown pcm" in msg.lower() or "no such file" in msg.lower():
                hint = f"找不到裝置 {self.device or 'default'!r}，請在網頁的「麥克風」按「重新整理」後重選"
            elif "busy" in msg.lower():
                hint = "裝置被 PipeWire / PulseAudio 佔用，請在網頁的「麥克風」改選系統預設或 PipeWire 的麥克風"
            raise RecorderError(f"arecord 無法開始錄音：{msg or '未知錯誤'}（{hint}）")

    def failure_reason(self) -> str | None:
        proc = self._proc
        if proc is None or proc.poll() is None:
            return None
        details = ""
        if self._errlog and self._errlog.exists():
            details = self._errlog.read_text(errors="replace").strip()
        reason = f"錄音程序意外結束（結束碼 {proc.returncode}），請檢查麥克風連線與裝置設定"
        return f"{reason}：{details}" if details else reason

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)  # SIGINT 讓 arecord 補寫 WAV 標頭再結束
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log.warning("arecord 沒有回應，強制結束")
                proc.kill()
                proc.wait()
        if self._errlog and self._errlog.exists():
            msg = self._errlog.read_text(errors="replace").strip()
            if msg:
                log.warning("arecord 訊息：%s", msg)
            self._errlog.unlink()


class SounddeviceBackend(AudioBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stream = None
        self._wav: wave.Wave_write | None = None
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._running = False
        self._writer: threading.Thread | None = None

    def list_devices(self) -> list[dict]:
        devices = [{"id": "", "name": "系統預設"}]
        try:
            import sounddevice as sd
            for i, d in enumerate(sd.query_devices()):
                if d["max_input_channels"] > 0:
                    devices.append({"id": str(i), "name": d["name"]})
        except Exception:  # 沒裝 sounddevice 或沒有音效卡
            pass
        return devices

    def start(self, path: Path) -> None:
        try:
            import sounddevice as sd
        except (ImportError, OSError) as e:
            raise RecorderError("未安裝 sounddevice：pip install sounddevice") from e

        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(self.channels)
        self._wav.setsampwidth(2)
        self._wav.setframerate(self.sample_rate)

        def callback(indata, frames, time_info, status):  # 在音訊執行緒中，只做最少的事
            if status:
                log.warning("sounddevice 狀態：%s", status)
            self._queue.put(bytes(indata))

        device = int(self.device) if self.device and self.device.isdigit() else self.device
        try:
            self._stream = sd.RawInputStream(samplerate=self.sample_rate, channels=self.channels,
                                             dtype="int16", device=device, callback=callback)
            self._stream.start()
        except Exception as e:
            self._stream = None
            self._wav.close()
            raise RecorderError(f"無法開啟麥克風：{e}") from e

        self._running = True
        self._writer = threading.Thread(target=self._write_loop, name="sd-writer", daemon=True)
        self._writer.start()

    def _write_loop(self) -> None:
        while self._running or not self._queue.empty():
            try:
                data = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            self._wav.writeframes(data)

    def stop(self) -> None:
        if self._stream is None:
            return
        self._stream.stop()
        self._stream.close()
        self._stream = None
        self._running = False
        self._writer.join()
        self._wav.close()


class DummyBackend(AudioBackend):
    """不需要麥克風：以真實速度寫入「像說話」的測試音（一段一段音節、中間有停頓）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def list_devices(self) -> list[dict]:
        return [{"id": "", "name": "測試音（dummy，不會錄到麥克風）"}]

    def start(self, path: Path) -> None:
        log.warning("dummy 測試模式：寫入合成測試音，不會錄到麥克風")
        wav = wave.open(str(path), "wb")
        wav.setnchannels(self.channels)
        wav.setsampwidth(2)
        wav.setframerate(self.sample_rate)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(wav,), name="dummy-audio", daemon=True)
        self._thread.start()

    @staticmethod
    def sample(t: float) -> float:
        """t 秒時的振幅（-1~1）：每 0.25 秒一個音節，約每 2 秒停頓一次。"""
        syllable = int(t / 0.25)
        phase = (t % 0.25) / 0.25
        if syllable % 8 in (6, 7):          # 句子之間的停頓
            return 0.0
        envelope = math.sin(math.pi * phase) ** 2 * (0.35 + 0.25 * math.sin(syllable * 1.7))
        pitch = 180 + 40 * math.sin(syllable * 0.9)
        return envelope * (0.7 * math.sin(2 * math.pi * pitch * t)
                           + 0.3 * math.sin(2 * math.pi * pitch * 2.5 * t))

    def _run(self, wav: wave.Wave_write) -> None:
        chunk = self.sample_rate // 10  # 每 0.1 秒寫一次
        n = 0
        deadline = time.monotonic()
        try:
            while not self._stop.is_set():
                frames = bytearray()
                for i in range(chunk):
                    v = int(20000 * self.sample((n + i) / self.sample_rate))
                    frames += struct.pack("<h", v) * self.channels
                n += chunk
                wav.writeframes(bytes(frames))
                deadline += 0.1
                self._stop.wait(max(0.0, deadline - time.monotonic()))
        finally:
            wav.close()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join()
        self._thread = None


class BrowserBackend(AudioBackend):
    """網頁錄音：瀏覽器用 getUserMedia 收音，轉成 16-bit PCM 後一小段一小段 POST 過來，這裡寫進 WAV。

    不是用 MMT_AUDIO_BACKEND 選的，而是網頁上選「這個瀏覽器的麥克風」時，
    Recorder 這場會議改用它（見 Recorder.start(backend=...)）。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self._file = None
        self._wav: wave.Wave_write | None = None
        self.last_write = 0.0   # 最後一次收到音訊的時間（time.monotonic），用來偵測網頁斷線

    def start(self, path: Path) -> None:
        with self._lock:
            self._file = open(path, "wb")
            self._wav = wave.open(self._file, "wb")
            self._wav.setnchannels(self.channels)
            self._wav.setsampwidth(2)
            self._wav.setframerate(self.sample_rate)
            self._wav.writeframes(b"")  # 先寫標頭，聲波圖才讀得到
            self._file.flush()
            self.last_write = time.monotonic()

    def write(self, pcm: bytes) -> None:
        """寫入一段 16-bit little-endian PCM（格式要跟 sample_rate / channels 一致）。"""
        frame = 2 * self.channels
        pcm = pcm[: len(pcm) // frame * frame]
        with self._lock:
            if self._wav is None:
                raise RecorderError("目前沒有在用網頁錄音")
            if pcm:
                self._wav.writeframes(pcm)
                self._file.flush()  # 讓聲波圖（讀檔案尾端）馬上看得到
            self.last_write = time.monotonic()

    def stop(self) -> None:
        with self._lock:
            if self._wav is None:
                return
            self._wav.close()
            self._file.close()
            self._wav = self._file = None


BACKENDS = {
    "arecord": ArecordBackend,
    "sounddevice": SounddeviceBackend,
    "dummy": DummyBackend,
}


def create_backend(name: str, sample_rate: int, channels: int, device: str | None) -> AudioBackend:
    try:
        cls = BACKENDS[name]
    except KeyError:
        raise ValueError(f"未知的錄音後端 {name!r}，可用：{', '.join(BACKENDS)}") from None
    return cls(sample_rate=sample_rate, channels=channels, device=device)

"""各模組開發／測試共用的假資料（fixtures）。

    from tests.fixtures import load_transcript, load_minutes, make_wav

- transcript.json：一場假的會議逐字稿（transcribe 的輸出、summarize 的輸入）
- minutes.json   ：對應的會議紀要（summarize 的輸出、index_meeting 的輸入）
- make_wav()     ：產生測試用 WAV（合成的「說話聲」或靜音）
- speech.wav     ：（選用，不進 git）放一段真的中文錄音，transcriber 測試會自動拿來用
"""
from __future__ import annotations

import json
import struct
import wave
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent
SPEECH_WAV = FIXTURES_DIR / "speech.wav"


def load_transcript() -> list[dict]:
    return json.loads((FIXTURES_DIR / "transcript.json").read_text(encoding="utf-8"))


def load_minutes() -> dict:
    return json.loads((FIXTURES_DIR / "minutes.json").read_text(encoding="utf-8"))


def make_wav(path: Path, seconds: float = 2.0, sample_rate: int = 16000, silent: bool = False) -> Path:
    """寫一個 16-bit 單聲道 WAV。不是真的語音，只用來測格式與流程。"""
    from recorder.backends import DummyBackend

    n = int(seconds * sample_rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(
            struct.pack("<h", 0 if silent else int(20000 * DummyBackend.sample(i / sample_rate)))
            for i in range(n)))
    return path

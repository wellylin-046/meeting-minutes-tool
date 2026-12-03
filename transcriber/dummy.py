"""transcribe() 的假實作：不管輸入什麼，都回傳 tests/fixtures/transcript.json。

MMT_DUMMY=transcribe（或 all）時系統改用這個，讓 C、D、E 在 B 還沒完成前也有逐字稿可用。
時間軸會依錄音長度等比例縮放，看起來比較像真的。
"""
from __future__ import annotations

import wave

from tests.fixtures import load_transcript


def transcribe(wav_path: str) -> list[dict]:
    transcript = load_transcript()
    try:
        with wave.open(str(wav_path), "rb") as w:
            duration = w.getnframes() / w.getframerate()
    except (OSError, wave.Error, EOFError):
        return transcript
    total = transcript[-1]["end"] or 1.0
    scale = duration / total if duration > 0 else 1.0
    return [{**seg, "start": round(seg["start"] * scale, 2), "end": round(seg["end"] * scale, 2)}
            for seg in transcript]

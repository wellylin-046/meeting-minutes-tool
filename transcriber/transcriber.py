"""【組員 B】語音轉文字。

介面約定：
    transcribe(wav_path: str) -> list[dict]
    回傳 [{"start": 0.0, "end": 3.2, "text": "大家好，我們開始開會"}, ...]

實作：faster-whisper（預設 base、int8、CPU），離線執行。
- 錄音分段讀取（預設每段 300 秒），長時間會議也不會一次把整個檔案載入記憶體
- 每段把上一段結尾的文字當 initial_prompt，讓專有名詞、用字前後一致
- 開 VAD（語音偵測）跳過靜音，靜音錄音回傳空列表
- 用 OpenCC 轉成繁體（台灣用字）；沒裝 opencc 就保留原樣
- 模型在模組層級快取，只載入一次

可用環境變數調整（見 config.example.env）：
    MMT_WHISPER_MODEL    tiny | base | small | medium | 本機模型資料夾（預設 base）
    MMT_WHISPER_DEVICE   cpu | cuda | auto（預設 cpu）
    MMT_WHISPER_COMPUTE  int8 | int8_float16 | float16 | float32（預設 int8）
    MMT_WHISPER_LANGUAGE zh | en | …，留空 = 自動偵測（預設 zh）
    MMT_WHISPER_THREADS  CPU 執行緒數，0 = 自動（預設 0）
    MMT_WHISPER_CHUNK    每次讀進記憶體的秒數（預設 300）
    MMT_WHISPER_PROMPT   額外的提示詞（例如會議常出現的專有名詞）
"""
from __future__ import annotations

import logging
import os
import threading
import wave
from functools import lru_cache

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000  # Whisper 需要 16kHz 單聲道
# 用繁體中文的提示詞，Whisper 會傾向輸出繁體與全形標點
DEFAULT_PROMPT = "以下是繁體中文的會議錄音逐字稿，內容可能中英夾雜，例如 Raspberry Pi、Whisper、LightRAG。"

_model = None
_model_lock = threading.Lock()


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def get_model():
    """載入（並快取）Whisper 模型。第一次會下載模型到 ~/.cache/huggingface。"""
    global _model
    with _model_lock:
        if _model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:  # 系統會把這步標記為 skipped，而不是失敗
                raise NotImplementedError("未安裝 faster-whisper：pip install faster-whisper opencc") from e

            name = _env("MMT_WHISPER_MODEL", "base")
            device = _env("MMT_WHISPER_DEVICE", "cpu")
            compute = _env("MMT_WHISPER_COMPUTE", "int8")
            threads = int(_env("MMT_WHISPER_THREADS", "0"))
            log.info("載入 Whisper 模型 %s（%s, %s）", name, device, compute)
            _model = WhisperModel(name, device=device, compute_type=compute, cpu_threads=threads)
        return _model


@lru_cache(maxsize=1)
def _converter():
    try:
        import opencc
        return opencc.OpenCC("s2twp")  # 簡體 → 繁體（台灣用字，例如「软件」→「軟體」）
    except Exception:  # 沒裝 opencc：保留 Whisper 的原始輸出
        log.warning("沒有安裝 opencc，逐字稿可能出現簡體字（pip install opencc）")
        return None


def to_traditional(text: str) -> str:
    conv = _converter()
    return conv.convert(text) if conv else text


def read_chunks(wav_path: str, chunk_sec: float):
    """分段讀取 WAV，逐段產生 (開始秒數, 16kHz 單聲道 float32 numpy 陣列)。"""
    import numpy as np

    with wave.open(str(wav_path), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        if width not in (1, 2, 4):
            raise ValueError(f"不支援的 WAV 取樣寬度：{width * 8} bit")
        dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
        scale = float(2 ** (width * 8 - 1))
        frames_per_chunk = max(1, int(chunk_sec * rate))
        offset = 0
        while True:
            raw = w.readframes(frames_per_chunk)
            if not raw:
                break
            audio = np.frombuffer(raw, dtype=dtype).astype(np.float32)
            if width == 1:
                audio -= 128.0
            audio /= scale
            if channels > 1:
                audio = audio[: len(audio) // channels * channels].reshape(-1, channels).mean(axis=1)
            n = len(audio)
            if rate != SAMPLE_RATE and n:
                # 線性內插重新取樣（錄音模組預設就是 16kHz，這裡只是保險）
                target = int(round(n * SAMPLE_RATE / rate))
                audio = np.interp(np.linspace(0, n - 1, target), np.arange(n), audio).astype(np.float32)
            yield offset / rate, audio
            offset += n


def transcribe(wav_path: str) -> list[dict]:
    model = get_model()
    language = _env("MMT_WHISPER_LANGUAGE", "zh")
    language = None if language.lower() == "auto" else language
    chunk_sec = float(_env("MMT_WHISPER_CHUNK", "300"))
    extra = _env("MMT_WHISPER_PROMPT", "")
    base_prompt = f"{DEFAULT_PROMPT}{extra}"

    result: list[dict] = []
    previous = ""
    for offset, audio in read_chunks(wav_path, chunk_sec):
        if len(audio) < SAMPLE_RATE * 0.3:  # 太短（< 0.3 秒）的尾巴直接略過
            continue
        segments, _info = model.transcribe(
            audio,
            language=language,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            initial_prompt=f"{base_prompt}{previous[-100:]}",
            condition_on_previous_text=True,
        )
        for seg in segments:
            text = to_traditional(seg.text.strip())
            if not text:
                continue
            start = round(offset + seg.start, 2)
            if result and start < result[-1]["start"]:  # 保證時間依序排列
                start = result[-1]["start"]
            end = round(max(offset + seg.end, start), 2)
            result.append({"start": start, "end": end, "text": text})
            previous = text
    log.info("逐字稿完成：%s，共 %d 段", wav_path, len(result))
    return result

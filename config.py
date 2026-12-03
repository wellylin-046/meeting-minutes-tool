"""系統設定：全部可用環境變數覆寫（見 config.example.env）。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    data_dir: Path
    audio_backend: str = "arecord"          # arecord | sounddevice | dummy
    audio_device: str | None = None         # 目前的麥克風；在網頁上選，存在 data/settings.json
    sample_rate: int = 16000
    channels: int = 1
    host: str = "0.0.0.0"
    port: int = 8000
    max_minutes: int = 180                  # 超過自動停止，避免忘記關
    ssl_auto: bool = True                   # 沒有指定憑證時自動產生自簽憑證（見 app/tls/）
    ssl_certfile: str | None = None         # 有憑證就另外開 HTTPS（手機／筆電用網頁錄音需要）
    ssl_keyfile: str | None = None
    ssl_port: int = 8443                    # HTTPS 的埠；設成跟 port 一樣 = 只開 HTTPS（舊行為）
    dummy_steps: frozenset[str] = frozenset()  # 會後處理改用假資料的步驟：transcribe / summarize / index
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.openai.com/v1/chat/completions"
    llm_model: str = "gpt-4o-mini"

    @property
    def https_only(self) -> bool:
        """有憑證且 HTTPS 埠跟主埠相同：只開一個 HTTPS 伺服器。"""
        return bool(self.ssl_certfile) and self.ssl_port == self.port

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meetings.db"

    @property
    def ssl_dir(self) -> Path:
        return self.data_dir / "ssl"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.recordings_dir, self.log_dir):
            d.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        return cls(
            data_dir=Path(env("MMT_DATA_DIR", str(BASE_DIR / "data"))),
            audio_backend=env("MMT_AUDIO_BACKEND", "arecord"),
            sample_rate=int(env("MMT_SAMPLE_RATE", "16000")),
            channels=int(env("MMT_CHANNELS", "1")),
            host=env("MMT_HOST", "0.0.0.0"),
            port=int(env("MMT_PORT", "8000")),
            max_minutes=int(env("MMT_MAX_MINUTES", "180")),
            ssl_auto=_env_bool("MMT_SSL_AUTO", True) if env("MMT_SSL_AUTO") else True,  # 留空 = 預設開啟
            ssl_certfile=env("MMT_SSL_CERT") or None,
            ssl_keyfile=env("MMT_SSL_KEY") or None,
            ssl_port=int(env("MMT_SSL_PORT") or "8443"),
            dummy_steps=parse_dummy_steps(env("MMT_DUMMY", "")),
            llm_api_key=env("MMT_LLM_API_KEY") or None,
            llm_base_url=env("MMT_LLM_BASE_URL", "https://api.openai.com/v1/chat/completions"),
            llm_model=env("MMT_LLM_MODEL", "gpt-4o-mini"),
        )


DUMMY_STEP_NAMES = ("transcribe", "summarize", "index")


def parse_dummy_steps(value: str) -> frozenset[str]:
    """MMT_DUMMY=all 或 transcribe,summarize（逗號分隔）。"""
    names = {v.strip().lower() for v in value.split(",") if v.strip()}
    if "all" in names:
        return frozenset(DUMMY_STEP_NAMES)
    unknown = names - set(DUMMY_STEP_NAMES)
    if unknown:
        raise ValueError(f"MMT_DUMMY 有未知的步驟 {sorted(unknown)}，可用：all, {', '.join(DUMMY_STEP_NAMES)}")
    return frozenset(names)

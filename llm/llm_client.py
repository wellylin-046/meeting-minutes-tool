"""共用的 OpenAI 相容 Chat Completions 呼叫。"""
from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def chat_completion(messages: list[dict[str, str]], *, temperature: float = 0.2,
                    max_tokens: int = 2000) -> str:
    api_key = os.environ.get("MMT_LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("尚未設定 MMT_LLM_API_KEY，請在環境變數或 /etc/meeting-minutes.env 設定模型 API 金鑰")
    endpoint = os.environ.get("MMT_LLM_BASE_URL", "https://api.openai.com/v1/chat/completions").strip()
    model = os.environ.get("MMT_LLM_MODEL", "gpt-4o-mini").strip()
    payload = json.dumps({"model": model, "messages": messages, "temperature": temperature,
                          "max_tokens": max_tokens}, ensure_ascii=False).encode("utf-8")
    request = Request(endpoint, data=payload, headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
    })
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
            return str(data["choices"][0]["message"]["content"])
        except HTTPError as e:
            # 只重試暫時性伺服器錯誤與限流，不重試認證或請求錯誤。
            if e.code not in (429, 500, 502, 503, 504) or attempt == 2:
                detail = e.read().decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"LLM API 回應 HTTP {e.code}: {detail}") from e
            last_error = e
        except (URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError) as e:
            if attempt == 2:
                raise RuntimeError(f"LLM API 呼叫失敗：{e}") from e
            last_error = e
        time.sleep(2 ** attempt)
    raise RuntimeError(f"LLM API 呼叫失敗：{last_error}")

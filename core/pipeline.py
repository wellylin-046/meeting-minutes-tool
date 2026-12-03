"""會後處理流程：逐字稿 → 會議紀要 → GraphRAG。

在背景執行緒依序處理，一次一場（樹莓派資源有限）。
各組模組還沒實作時（丟 NotImplementedError）該步驟標記為 skipped，不會讓流程失敗。
模組用 importlib 延遲載入，Whisper 等大套件只有真的用到時才載入。
MMT_DUMMY 指定的步驟改用各資料夾的 dummy.py（同樣介面、回傳固定假資料）。
"""
from __future__ import annotations

import importlib
import logging
import queue
import threading
import time
from typing import Any, Callable

from .storage import Storage

log = logging.getLogger(__name__)

# (步驟名稱, 模組, 函式) —— 介面約定見 docs/project-plan.md 第 4 節
STEP_TRANSCRIBE = ("transcribe", "transcriber.transcriber", "transcribe")
STEP_SUMMARIZE = ("summarize", "llm.summarizer", "summarize")
STEP_INDEX = ("index", "knowledge.graph_store", "index_meeting")
STEP_NAMES = [s[0] for s in (STEP_TRANSCRIBE, STEP_SUMMARIZE, STEP_INDEX)]
DUMMY_MODULES = {
    "transcribe": "transcriber.dummy",
    "summarize": "llm.dummy",
    "index": "knowledge.dummy",
}


class Pipeline:
    def __init__(self, storage: Storage, on_change: Callable[[], None] | None = None,
                 dummy_steps: frozenset[str] | set[str] = frozenset()):
        self.storage = storage
        self.dummy_steps = frozenset(dummy_steps)
        self.on_change = on_change or (lambda: None)
        self.current: str | None = None
        self.current_step: str | None = None
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._pending: set[str] = set()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="pipeline", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        if self._thread:
            self._queue.put(None)
            self._thread.join(timeout)

    def is_busy(self, meeting_id: str) -> bool:
        return meeting_id == self.current or meeting_id in self._pending

    def submit(self, meeting_id: str) -> None:
        if self.is_busy(meeting_id):
            return
        self.storage.update_meeting(meeting_id, status="processing", error=None)
        self._pending.add(meeting_id)
        self._queue.put(meeting_id)

    def _loop(self) -> None:
        while (meeting_id := self._queue.get()) is not None:
            self._pending.discard(meeting_id)
            self.current = meeting_id
            try:
                self._process(meeting_id)
            except Exception as e:  # 保底：不讓背景執行緒死掉
                log.exception("處理 %s 失敗", meeting_id)
                self.storage.update_meeting(meeting_id, status="failed", error=str(e))
            finally:
                self.current = self.current_step = None
                self.on_change()

    def _process(self, meeting_id: str) -> None:
        meeting = self.storage.get_meeting(meeting_id)
        if meeting is None:  # 排隊期間被刪除
            return
        steps = {name: "pending" for name in STEP_NAMES}
        self.storage.update_meeting(meeting_id, steps=steps)

        status, transcript = self._run(meeting_id, steps, STEP_TRANSCRIBE, meeting["audio_path"])
        if status == "done":
            self.storage.update_meeting(meeting_id, transcript=transcript)
            s_status, minutes = self._run(meeting_id, steps, STEP_SUMMARIZE, transcript)
            if s_status == "done":
                self.storage.update_meeting(meeting_id, minutes=minutes)
            self._run(meeting_id, steps, STEP_INDEX, meeting_id, transcript,
                      minutes if s_status == "done" else None)
        else:
            for name in ("summarize", "index"):
                steps[name] = "skipped"
            self.storage.update_meeting(meeting_id, steps=steps)

        failed = [n for n, s in steps.items() if s == "failed"]
        self.storage.update_meeting(
            meeting_id, status="failed" if failed else "done",
            error=f"步驟失敗：{', '.join(failed)}" if failed else None)

    def _run(self, meeting_id: str, steps: dict, step: tuple, *args: Any) -> tuple[str, Any]:
        name, module, func = step
        if name in self.dummy_steps:
            module = DUMMY_MODULES[name]
        self.current_step = name
        steps[name] = "running"
        self.storage.update_meeting(meeting_id, steps=steps)
        self.on_change()
        t0 = time.monotonic()
        result = None
        try:
            fn = getattr(importlib.import_module(module), func)
            result = fn(*args)
            status, detail = "done", f"{time.monotonic() - t0:.1f}s"
            if name in self.dummy_steps:
                detail += "（dummy 假資料）"
        except NotImplementedError as e:
            status, detail = "skipped", str(e) or "尚未實作"
        except Exception as e:
            log.exception("步驟 %s 失敗（%s）", name, meeting_id)
            status, detail = "failed", f"{type(e).__name__}: {e}"
        steps[name] = status
        self.storage.update_meeting(meeting_id, steps=steps)
        self.storage.add_event(meeting_id, f"step_{status}", f"{name}：{detail}")
        return status, result

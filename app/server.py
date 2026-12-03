"""網頁伺服器（FastAPI）：錄音控制 API 與控制面板。

組員 E 之後在這裡加上紀要檢視、匯出、AI 對話（/api/chat）等功能。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from io import BytesIO
from html import escape
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from core.controller import MeetingController, StateError
from recorder import RecorderError

STATIC_DIR = Path(__file__).parent / "static"


class StartRequest(BaseModel):
    title: str | None = None
    source: str = "device"   # device：裝置上的麥克風；browser：網頁（瀏覽器）的麥克風

class DeviceRequest(BaseModel):
    device: str | None = None   # list_devices() 的 id；"" 或 null = 系統預設

class MeetingPatchRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)

class ActionItemPatchRequest(BaseModel):
    owner: str = Field(default="", max_length=120)
    task: str = Field(min_length=1, max_length=2000)
    due: str | None = Field(default=None, max_length=40)

class MinutesPatchRequest(BaseModel):
    summary: str = Field(max_length=20000)
    decisions: list[str] = Field(max_length=100)
    action_items: list[ActionItemPatchRequest] = Field(max_length=100)

class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    mode: str = "hybrid"


MAX_CHUNK_BYTES = 2_000_000  # 網頁錄音每段約 0.25 秒（8 KB），這裡只是防呆


def ts(sec: float, srt: bool = False) -> str:
    ms = int(round((sec or 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}" if srt else f"{h:02d}:{m:02d}:{s:02d}"


def transcript_text(meeting: dict, fmt: str) -> str:
    segs = meeting.get("transcript") or []
    if fmt == "srt":
        return "\n".join(f"{i}\n{ts(x['start'], True)} --> {ts(x['end'], True)}\n{x['text']}\n"
                         for i, x in enumerate(segs, 1))
    lines = [meeting["title"], meeting["created_at"].replace("T", " ")[:16], ""]
    lines += [f"[{ts(x['start'])}] {x['text']}" for x in segs]
    return "\n".join(lines) + "\n"


def meeting_markdown(meeting: dict) -> str:
    minutes = meeting.get("minutes") or {}
    lines = [f"# {meeting['title']}", "", f"- 日期：{meeting['created_at'].replace('T', ' ')[:16]}",
             f"- 時長：{fmt_duration(meeting.get('duration_sec'))}", ""]
    if minutes.get("summary"):
        lines += ["## 摘要", "", str(minutes["summary"]), ""]
    decisions = minutes.get("decisions") or []
    if decisions:
        lines += ["## 決議", ""] + [f"- {item}" for item in decisions] + [""]
    actions = minutes.get("action_items") or []
    if actions:
        lines += ["## 待辦", "", "| 負責人 | 任務 | 到期日 |", "|---|---|---|"]
        lines += [f"| {item.get('owner') or ''} | {item.get('task') or ''} | {item.get('due') or ''} |"
                  for item in actions]
        lines.append("")
    transcript = meeting.get("transcript") or []
    if transcript:
        lines += ["## 逐字稿", ""]
        lines += [f"- **{ts(item.get('start'))}** {item.get('text', '')}" for item in transcript]
        lines.append("")
    return "\n".join(lines)


def fmt_duration(seconds: float | None) -> str:
    return ts(seconds) if seconds is not None else "—"


def meeting_pdf(meeting: dict) -> bytes:
    """建立含繁中字型的 PDF；沒有可用 CJK 字型時回報安裝提示。"""
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError as e:
        raise RuntimeError("PDF 匯出需要 reportlab，請安裝 requirements.txt") from e

    font_paths = [
        Path("C:/Windows/Fonts/msjh.ttc"), Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"), Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    ]
    font_path = next((p for p in font_paths if p.exists()), None)
    if not font_path:
        raise RuntimeError("找不到繁中字型；Windows 請安裝微軟正黑體，Raspberry Pi 請安裝 fonts-noto-cjk")
    if "MMTChinese" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("MMTChinese", str(font_path), subfontIndex=0 if font_path.suffix == ".ttc" else 0))

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    body = ParagraphStyle("MMTBody", parent=styles["BodyText"], fontName="MMTChinese", fontSize=10,
                          leading=16, alignment=TA_LEFT, wordWrap="CJK")
    title = ParagraphStyle("MMTTitle", parent=styles["Title"], fontName="MMTChinese", fontSize=20,
                           leading=26, wordWrap="CJK")
    heading = ParagraphStyle("MMTHeading", parent=styles["Heading2"], fontName="MMTChinese", fontSize=14,
                             leading=20, wordWrap="CJK")
    story = [Paragraph(escape(meeting["title"]), title),
             Paragraph(f"日期：{escape(meeting['created_at'].replace('T', ' ')[:16])}　時長：{fmt_duration(meeting.get('duration_sec'))}", body),
             Spacer(1, 8)]
    minutes = meeting.get("minutes") or {}
    if minutes.get("summary"):
        story += [Paragraph("摘要", heading), Paragraph(escape(str(minutes["summary"])), body), Spacer(1, 6)]
    for label, key in (("決議", "decisions"),):
        values = minutes.get(key) or []
        if values:
            story.append(Paragraph(label, heading))
            story.extend(Paragraph("• " + escape(str(value)), body) for value in values)
            story.append(Spacer(1, 6))
    actions = minutes.get("action_items") or []
    if actions:
        story.append(Paragraph("待辦", heading))
        rows = [["負責人", "任務", "到期日"]]
        rows.extend([[str(x.get("owner") or ""), str(x.get("task") or ""), str(x.get("due") or "")] for x in actions])
        table = Table([[Paragraph(escape(cell), body) for cell in row] for row in rows], colWidths=[30*mm, 105*mm, 35*mm], repeatRows=1)
        table.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "MMTChinese"), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9eef5")),
                                   ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
        story += [table, Spacer(1, 8)]
    transcript = meeting.get("transcript") or []
    if transcript:
        story.append(Paragraph("逐字稿", heading))
        story.extend(Paragraph(f"<font color='#1f4e8c'>[{ts(x.get('start'))}]</font> {escape(str(x.get('text', '')))}", body) for x in transcript)
    doc.build(story)
    return buffer.getvalue()


def create_app(controller: MeetingController) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        controller.startup()
        yield
        controller.shutdown()  # systemd stop / Ctrl+C 時會安全結束錄音

    app = FastAPI(title="Meeting Minutes Tool", lifespan=lifespan)
    storage = controller.storage

    def guard(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (StateError, RecorderError) as e:
            raise HTTPException(status_code=409, detail=str(e))
        except KeyError:
            raise HTTPException(status_code=404, detail="找不到這場會議")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    def status():
        return controller.status()

    @app.get("/api/audio/live")
    def audio_live(seconds: float = 0.1, points: int = 200):
        """目前的聲音（聲波圖）：{state, peak_db, rms_db, wave: [-1~1, ...]}"""
        return controller.live(seconds, points)

    @app.get("/api/audio/devices")
    def audio_devices():
        """裝置上可選的麥克風：{backend, current, devices: [{id, name}]}"""
        return controller.audio_devices()

    @app.post("/api/audio/device")
    def audio_device(req: DeviceRequest):
        """切換裝置麥克風（只能在沒錄音時），會記住到下次開機。"""
        return guard(controller.set_audio_device, req.device)

    @app.post("/api/audio/test")
    def audio_test(seconds: float = 2.0):
        """試音：用裝置麥克風錄 seconds 秒，回傳 {device, peak_db, rms_db, wave}"""
        return guard(controller.test_mic, seconds)

    @app.post("/api/record/start")
    def record_start(req: StartRequest | None = None):
        return guard(controller.start, req.title if req else None, req.source if req else "device")

    @app.post("/api/record/chunk")
    async def record_chunk(request: Request, token: str):
        """網頁錄音：body 是 16-bit little-endian、單聲道、sample_rate（預設 16kHz）的 PCM。"""
        data = await request.body()
        if len(data) > MAX_CHUNK_BYTES:
            raise HTTPException(status_code=413, detail="音訊片段太大")
        return guard(controller.write_browser_audio, token, data)

    @app.post("/api/record/pause")
    def record_pause():
        return guard(controller.pause)

    @app.post("/api/record/resume")
    def record_resume():
        return guard(controller.resume)

    @app.post("/api/record/stop")
    def record_stop():
        return guard(controller.stop)

    @app.get("/api/meetings")
    def meetings(q: str = Query(default="", max_length=200)):
        return storage.search_meetings(q)

    @app.get("/api/meetings/{meeting_id}")
    def meeting(meeting_id: str):
        m = storage.get_meeting(meeting_id)
        if m is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        m["events"] = storage.list_events(meeting_id)
        return m

    @app.patch("/api/meetings/{meeting_id}")
    def meeting_update(meeting_id: str, req: MeetingPatchRequest):
        if storage.get_meeting(meeting_id) is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        title = req.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="會議標題不可空白")
        storage.update_meeting(meeting_id, title=title)
        return storage.get_meeting(meeting_id)

    @app.patch("/api/meetings/{meeting_id}/minutes")
    def meeting_minutes_update(meeting_id: str, req: MinutesPatchRequest):
        meeting = storage.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        if meeting["status"] in ("recording", "paused", "processing"):
            raise HTTPException(status_code=409, detail="會議處理完成後才能修改紀要")

        summary = req.summary.strip()
        decisions = [item.strip() for item in req.decisions if item.strip()]
        action_items = []
        for item in req.action_items:
            task = item.task.strip()
            if not task:
                raise HTTPException(status_code=422, detail="待辦任務不可空白")
            action_items.append({
                "owner": item.owner.strip(),
                "task": task,
                "due": item.due.strip() if item.due and item.due.strip() else None,
            })

        minutes = {"summary": summary, "decisions": decisions, "action_items": action_items}
        storage.update_meeting(meeting_id, minutes=minutes)
        storage.add_event(meeting_id, "minutes_edited", "使用者人工修訂紀要")
        return {"minutes": minutes}

    @app.get("/api/meetings/{meeting_id}/export.md")
    def meeting_markdown_export(meeting_id: str):
        m = storage.get_meeting(meeting_id)
        if m is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        return PlainTextResponse(meeting_markdown(m), media_type="text/markdown; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{meeting_id}.md"'})

    @app.get("/api/meetings/{meeting_id}/export.pdf")
    def meeting_pdf_export(meeting_id: str):
        m = storage.get_meeting(meeting_id)
        if m is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        try:
            content = meeting_pdf(m)
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{meeting_id}.pdf"'})

    @app.post("/api/chat")
    def chat(req: ChatRequest):
        from chat import answer
        try:
            return answer(req.question.strip(), req.mode, dummy_steps=controller.config.dummy_steps)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except NotImplementedError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

    @app.get("/api/meetings/{meeting_id}/audio")
    def meeting_audio(meeting_id: str):
        m = storage.get_meeting(meeting_id)
        if m is None or not m["audio_path"] or not Path(m["audio_path"]).exists():
            raise HTTPException(status_code=404, detail="沒有錄音檔")
        return FileResponse(m["audio_path"], media_type="audio/wav", filename=f"{meeting_id}.wav")

    @app.get("/api/meetings/{meeting_id}/transcript.{fmt}")
    def meeting_transcript(meeting_id: str, fmt: str):
        """下載逐字稿：txt（含時間）或 srt（字幕檔）。"""
        if fmt not in ("txt", "srt"):
            raise HTTPException(status_code=404, detail="只支援 txt、srt")
        m = storage.get_meeting(meeting_id)
        if m is None:
            raise HTTPException(status_code=404, detail="找不到這場會議")
        if not m.get("transcript"):
            raise HTTPException(status_code=404, detail="這場會議還沒有逐字稿")
        return PlainTextResponse(transcript_text(m, fmt), headers={
            "Content-Disposition": f'attachment; filename="{meeting_id}.{fmt}"'})

    @app.post("/api/meetings/{meeting_id}/process")
    def meeting_process(meeting_id: str):
        return guard(controller.reprocess, meeting_id)

    @app.delete("/api/meetings/{meeting_id}")
    def meeting_delete(meeting_id: str):
        guard(controller.delete, meeting_id)
        return {"deleted": meeting_id}

    return app

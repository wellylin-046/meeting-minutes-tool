"""【組員 D】GraphRAG 知識庫。

（資料夾叫 knowledge 而不是 graphrag，避免和 pip 的 graphrag 套件撞名。）

介面約定：
    index_meeting(meeting_id: str, transcript: list[dict], minutes: dict | None) -> None
        會議結束後由系統自動呼叫，把內容寫入知識圖譜。minutes 可能是 None（紀要步驟沒成功時）。
    query(question: str, mode: str = "hybrid") -> dict
        給 AI 對話（組員 E）用，回傳 {"answer_context": "...", "sources": [{"meeting_id", "start", "text"}]}

建議：LightRAG 或 nano-graphrag，資料存在 data/knowledge/。
還沒實作前丟 NotImplementedError，系統會把這步標記為 skipped。
"""


def index_meeting(meeting_id: str, transcript: list[dict], minutes: dict | None) -> None:
    raise NotImplementedError("graph_store 尚未實作（組員 D）")


def query(question: str, mode: str = "hybrid") -> dict:
    raise NotImplementedError("graph_store 尚未實作（組員 D）")

import asyncio
import os
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
API_TOKEN = os.getenv("ORANGE_PI_API_TOKEN", "").strip()

app = FastAPI(
    title="스마트 분리수거 도우미 API",
    version="2.0.0",
    description="Orange Pi의 STT/RKLLM/TTS 처리 결과를 웹 대시보드로 전달하는 API",
)

BIN_LABELS = {
    "paper": "종이",
    "plastic": "플라스틱",
    "can": "캔",
    "vinyl": "비닐",
    "glass": "유리",
    "general": "일반쓰레기",
    "food": "음식물쓰레기",
}


class PiEvent(BaseModel):
    """Orange Pi가 처리 단계별로 전송하는 이벤트.

    type 예시: listening, stt, llm_started, llm, tts_started, completed, error
    필드는 필요한 단계에 맞춰 일부만 보내도 된다.
    """

    model_config = ConfigDict(extra="allow")

    type: str = Field(default="completed", min_length=1, max_length=40)
    question: Optional[str] = Field(default=None, max_length=5000)
    query: Optional[str] = Field(default=None, max_length=20000)
    answer: Optional[str] = Field(default=None, max_length=10000)
    raw_output: Optional[str] = Field(default=None, max_length=20000)
    function: Optional[str] = None
    function_label: Optional[str] = None
    action: Optional[str] = None
    open_bins: list[str] = Field(default_factory=list)

    stt_time: Optional[float] = None
    llm_time: Optional[float] = None
    tts_time: Optional[float] = None
    response_ms: Optional[float] = None
    ttft_ms: Optional[float] = None
    tokens_per_second: Optional[float] = None
    generated_tokens: Optional[int] = None
    speaker_status: Optional[str] = None
    message: Optional[str] = None


class ConnectionManager:
    def __init__(self) -> None:
        self.active: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.active.discard(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        disconnected: list[WebSocket] = []
        for socket in list(self.active):
            try:
                await socket.send_json(payload)
            except Exception:
                disconnected.append(socket)
        for socket in disconnected:
            self.disconnect(socket)


manager = ConnectionManager()

state: dict[str, Any] = {
    "status": "waiting",
    "connected": False,
    "last_event": None,
    "question": "",
    "query": "",
    "answer": "",
    "raw_output": "",
    "function": "",
    "function_label": "대기 중",
    "action": "",
    "open_bins": [],
    "stt_time": None,
    "llm_time": None,
    "tts_time": None,
    "response_ms": None,
    "ttft_ms": None,
    "tokens_per_second": None,
    "generated_tokens": None,
    "speaker_status": "waiting",
    "updated_at": None,
}


def check_pi_token(x_api_key: Optional[str]) -> None:
    """토큰 환경변수가 설정된 경우에만 Orange Pi 요청을 인증한다."""
    if API_TOKEN and x_api_key != API_TOKEN:
        raise HTTPException(status_code=401, detail="유효하지 않은 API 키입니다.")


def event_payload(event: PiEvent) -> dict[str, Any]:
    data = event.model_dump(exclude_none=True)
    data["updated_at"] = time.time()
    return data


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "web-dashboard",
        "orange_pi_connected": state["connected"],
        "last_event": state["last_event"],
    }


@app.get("/api/state")
async def get_state() -> dict[str, Any]:
    """웹 페이지가 처음 열릴 때 마지막 수신 상태를 가져온다."""
    return dict(state)


@app.post("/api/ingest")
async def ingest_event(
    event: PiEvent,
    x_api_key: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Orange Pi가 STT/LLM/TTS 진행 상황 또는 최종 결과를 전송한다."""
    check_pi_token(x_api_key)
    payload = event_payload(event)

    # 수신된 값만 상태에 반영하여, 단계별 이벤트에서 앞서 받은 값을 보존한다.
    for key, value in payload.items():
        if key not in {"type", "message", "updated_at"}:
            state[key] = value

    event_type = payload["type"]
    state["last_event"] = event_type
    state["updated_at"] = payload["updated_at"]
    state["connected"] = True

    if event_type in {"listening", "stt_started"}:
        state["status"] = "listening"
    elif event_type in {"stt", "llm_started"}:
        state["status"] = "thinking"
    elif event_type == "tts_started":
        state["status"] = "speaking"
    elif event_type == "completed":
        state["status"] = "completed"
    elif event_type == "error":
        state["status"] = "error"

    if event_type == "stt" and event.question:
        state["function_label"] = "음성 인식 완료"
    elif event_type == "llm_started":
        state["function_label"] = "답변 생성 중"
    elif event_type == "tts_started":
        state["function_label"] = "음성 출력 중"
    elif event_type == "completed":
        state["function_label"] = state.get("function_label") or "처리 완료"
        if payload.get("speaker_status") is None:
            state["speaker_status"] = "completed"
    elif event_type == "error":
        state["function_label"] = "오류"

    outgoing = {**dict(state), "type": event_type, "message": payload.get("message")}
    await manager.broadcast(outgoing)
    return {"ok": True, "received": event_type, "state": dict(state)}


@app.websocket("/ws")
async def websocket_dashboard(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        await websocket.send_json({"type": "snapshot", **dict(state)})
        while True:
            # 브라우저 연결을 유지한다. 클라이언트 ping 메시지도 허용한다.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


@app.post("/api/chat")
async def chat_not_supported() -> None:
    """구형 브라우저 입력 경로 안내. 추론은 Orange Pi에서 수행한다."""
    raise HTTPException(
        status_code=410,
        detail="이 웹 서버에서는 LLM을 실행하지 않습니다. Orange Pi의 /api/ingest로 결과를 전송하세요.",
    )


WEB_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    index_file = WEB_DIR / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="web/index.html 파일이 없습니다.")
    return FileResponse(str(index_file))

"""对话接口：SSE 流式与非流式两个入口。

SSE 事件与 app/agent/runtime.py 的事件协议一一对应，前端按 type 分发。
"""

import json
import uuid
from collections.abc import Generator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agent.runtime import run_turn, stream_turn
from app.database import get_db
from app.models import ChatMessage, ChatSession
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/api", tags=["chat"])


def _ensure_session(db: Session, session_id: str, user_id: str, title: str) -> None:
    """会话不存在时创建（幂等）。"""
    if db.query(ChatSession).filter(ChatSession.session_id == session_id).first():
        return
    db.add(ChatSession(session_id=session_id, user_id=user_id, title=title[:60]))
    db.commit()


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    """非流式对话：一次返回最终回答与本轮事件。"""
    session_id = req.session_id or uuid.uuid4().hex
    _ensure_session(db, session_id, req.user_id, req.message)
    result = run_turn(req.user_id, session_id, req.message)
    return ChatResponse(
        session_id=session_id,
        answer=result["answer"],
        intent=result["intent"],
        tools=result["tools"],
        audit=result["audit"],
        usage=result["usage"],
        cost=result["cost"],
        events=result["events"],
    )


@router.post("/chat/stream")
def chat_stream(req: ChatRequest, db: Session = Depends(get_db)) -> StreamingResponse:
    """流式对话：SSE（text/event-stream）。"""
    session_id = req.session_id or uuid.uuid4().hex
    _ensure_session(db, session_id, req.user_id, req.message)

    def event_stream() -> Generator[str, None, None]:
        hello = json.dumps(
            {"type": "session", "session_id": session_id}, ensure_ascii=False
        )
        yield f"data: {hello}\n\n"
        for event in stream_turn(req.user_id, session_id, req.message):
            payload = json.dumps(event, ensure_ascii=False, default=str)
            yield f"data: {payload}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 让 nginx 不缓冲 SSE
        },
    )


@router.get("/sessions")
def list_sessions(user_id: str = "", db: Session = Depends(get_db)) -> dict:
    """会话列表（按创建时间倒序）。"""
    query = db.query(ChatSession)
    if user_id:
        query = query.filter(ChatSession.user_id == user_id)
    rows = query.order_by(ChatSession.id.desc()).limit(50).all()
    return {
        "count": len(rows),
        "sessions": [
            {
                "session_id": row.session_id,
                "user_id": row.user_id,
                "title": row.title,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
    }


@router.get("/sessions/{session_id}/messages")
def session_messages(session_id: str, db: Session = Depends(get_db)) -> dict:
    """某会话的历史消息（前端刷新后恢复对话用）。"""
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
        .all()
    )
    return {
        "session_id": session_id,
        "count": len(rows),
        "messages": [
            {
                "role": row.role,
                "content": row.content,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
    }


@router.get("/sessions/{session_id}/trace")
def session_trace(session_id: str, db: Session = Depends(get_db)) -> dict:
    """某会话的轨迹事件（工具调用 / 闸门 / 纠偏 / 审计）。"""
    from app.models import TraceEvent

    rows = (
        db.query(TraceEvent)
        .filter(TraceEvent.session_id == session_id)
        .order_by(TraceEvent.id)
        .all()
    )
    return {
        "session_id": session_id,
        "count": len(rows),
        "events": [
            {
                "turn_id": row.turn_id,
                "step": row.step,
                "event_type": row.event_type,
                "tool": row.tool,
                "args": row.args,
                "result": row.result,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
    }

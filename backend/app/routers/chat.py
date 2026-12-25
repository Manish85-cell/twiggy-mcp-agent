"""Genie chat: JSON, Server-Sent Events, history and context."""
import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import get_contextual_suggestions
from app.agent.genie import MCPUnavailableError, run_genie_turn
from app.agent.llm import LLMBackend, LLMError
from app.agent.mcp_client import resolve_mcp_url
from app.auth import get_current_user
from app.database import SessionLocal, get_db
from app.models import ChatMessage, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["genie"])

HEARTBEAT_SECONDS = 15.0
SESSION_PATTERN = r"^[A-Za-z0-9_\-]{1,64}$"

_bearer = HTTPBearer(auto_error=False)
# Keeps streaming turns alive (and referenced) if the client disconnects.
_running_turns: set[asyncio.Task] = set()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, pattern=SESSION_PATTERN)

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be blank")
        return value.strip()


def get_chat_llm() -> LLMBackend | None:
    """Overridden in tests. None means: build the backend from settings."""
    return None


def _mcp_url(request: Request) -> str:
    # The listening socket's port (not the client-controlled Host header).
    server = request.scope.get("server")
    return resolve_mcp_url(server[1] if server else None)


def _error(exc: Exception) -> tuple[int, str, str]:
    if isinstance(exc, LLMError):
        logger.warning("LLM failure: %s", exc)
        return 503, "LLM_UNAVAILABLE", "The assistant is unavailable right now. Please retry."
    if isinstance(exc, MCPUnavailableError):
        return 502, "MCP_UNAVAILABLE", str(exc)
    logger.error("Chat turn failed", exc_info=exc)
    return 500, "INTERNAL_ERROR", "Something went wrong. Please check your orders and retry."


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    backend: LLMBackend | None = Depends(get_chat_llm),
):
    try:
        return await run_genie_turn(
            db, user, credentials.credentials, body.message, body.session_id,
            llm_backend=backend, mcp_url=_mcp_url(request),
        )
    except (LLMError, MCPUnavailableError) as exc:
        code, error_code, detail = _error(exc)
        raise HTTPException(code, detail={"error_code": error_code, "message": detail}) from exc


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    backend: LLMBackend | None = Depends(get_chat_llm),
) -> StreamingResponse:
    queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()
    user_id, token, url = user.id, credentials.credentials, _mcp_url(request)
    session_id = body.session_id or uuid.uuid4().hex

    async def run_turn() -> None:
        try:
            async with SessionLocal() as db:
                current = await db.get(User, user_id)
                await run_genie_turn(
                    db, current, token, body.message, session_id,
                    event_callback=lambda event, data: queue.put_nowait((event, data)),
                    llm_backend=backend, mcp_url=url,
                )
        except Exception as exc:
            _, error_code, detail = _error(exc)
            queue.put_nowait(("error", {"error_code": error_code, "message": detail}))
        finally:
            queue.put_nowait(None)

    async def stream() -> AsyncIterator[str]:
        # The turn is not cancelled on disconnect: it may be placing an order.
        task = asyncio.create_task(run_turn())
        _running_turns.add(task)
        task.add_done_callback(_running_turns.discard)
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if item is None:
                return
            event, data = item
            yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/history")
async def chat_history(
    session_id: str = Query(pattern=SESSION_PATTERN),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = await db.scalars(
        select(ChatMessage)
        .where(ChatMessage.user_id == user.id, ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at)
    )
    return {
        "session_id": session_id,
        "messages": [
            {
                "id": row.id,
                "role": row.role,
                "content": row.content,
                "tool_calls": row.tool_calls or [],
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
    }


@router.get("/context", status_code=status.HTTP_200_OK)
async def chat_context(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    return await get_contextual_suggestions(db, user)

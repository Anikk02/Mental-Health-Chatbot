"""HTTP endpoint for chat generation and background turn persistence."""
import logging
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)

from ..deps import get_current_user_optional
from ...core.exceptions import ModelNotReadyError
from ...db.repositories import ChatRepository
from ...ml.embedder import Embedder
from ...models.schemas.chat import ChatRequest, ChatResponse
from ...services.chat_service import ChatService

router = APIRouter()
logger = logging.getLogger(__name__)
service = ChatService()
repo = ChatRepository()
embedder = Embedder()


async def persist_chat_turn(doc):
    """Add an embedding when possible, then save the completed chat turn."""
    try:
        doc["embedding"] = (await embedder.embed([doc["user_input"]]))[0]
    except Exception:
        # Persistence should continue even if optional semantic embedding fails.
        doc["embedding"] = None

    try:
        await repo.save_message(doc)
    except Exception:
        logger.exception("Failed to persist chat turn")


@router.post("/api/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    user = Depends(get_current_user_optional),
):
    """Generate a response, maintain the anonymous session cookie, and persist."""
    text = payload.user_input.strip()
    if not text:
        raise HTTPException(400, "Message cannot be empty")

    session_id = (
        str(user["_id"]) if user else (request.cookies.get("lamira_session") or str(uuid4()))
    )
    is_secure = request.url.scheme == "https"
    response.set_cookie(
        "lamira_session",
        session_id,
        httponly=True,
        samesite="none" if is_secure else "lax",
        secure=is_secure,
        max_age=60 * 60 * 24 * 30,
    )

    try:
        reply, crisis, row = await service.process(user, session_id, text)
    except ModelNotReadyError as exc:
        raise HTTPException(503, str(exc)) from exc

    background.add_task(persist_chat_turn, row)
    return {"bot_response": reply, "crisis": crisis}

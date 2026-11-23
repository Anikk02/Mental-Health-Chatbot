from typing import List

from fastapi import APIRouter, Depends, Query
from ...api.deps import ensure_user_scope, get_current_user
from ...db.repositories import ChatRepository
from ...core.serialization import to_str_id
from ...models.schemas.analytics import HistoryItem

router = APIRouter()
repo = ChatRepository()


@router.get("/api/history", response_model=List[HistoryItem])
async def history(
    limit: int = Query(50, ge=1, le=200),
    user = Depends(get_current_user),
):
    """Return a bounded chat history for the authenticated user."""
    return [to_str_id(row) for row in await repo.get_history(user["_id"], limit)]


@router.get("/{user_id}/history", response_model=List[HistoryItem], deprecated=True)
async def legacy_history(
    user_id: str,
    limit: int = Query(50, ge=1, le=200),
    user=Depends(get_current_user),
):
    """Support the old user-in-path URL while enforcing authenticated ownership."""
    ensure_user_scope(user_id, user)
    return [to_str_id(row) for row in await repo.get_history(user["_id"], limit)]

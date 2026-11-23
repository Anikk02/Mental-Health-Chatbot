from fastapi import APIRouter, Depends, Query
from ...api.deps import ensure_user_scope, get_current_user
from ...services.analytics_service import AnalyticsService
from ...models.schemas.analytics import MoodStats

router = APIRouter()
service = AnalyticsService()


@router.get("/api/mood", response_model=MoodStats)
async def mood(
    limit: int = Query(200, ge=1, le=1000),
    user = Depends(get_current_user),
):
    """Return aggregated mood and risk metrics for the authenticated user."""
    return await service.get_mood_stats(user["_id"], limit)


@router.get("/{user_id}/mood", response_model=MoodStats, deprecated=True)
async def legacy_mood(
    user_id: str,
    limit: int = Query(200, ge=1, le=1000),
    user=Depends(get_current_user),
):
    """Support the old user-in-path URL without exposing other users' analytics."""
    ensure_user_scope(user_id, user)
    return await service.get_mood_stats(user["_id"], limit)

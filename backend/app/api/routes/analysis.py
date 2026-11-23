from fastapi import APIRouter, Depends, Query
from ...api.deps import ensure_user_scope, get_current_user
from ...services.analytics_service import AnalyticsService
from ...models.schemas.analytics import ResponseAnalysis

router = APIRouter()
service = AnalyticsService()


@router.get("/api/response-analysis", response_model=ResponseAnalysis)
async def response_analysis(
    limit: int = Query(200, ge=1, le=1000),
    user = Depends(get_current_user),
):
    """Return response-quality metrics scoped to the authenticated user."""
    return await service.get_response_analysis(user["_id"], limit)


@router.get(
    "/{user_id}/response-analysis",
    response_model=ResponseAnalysis,
    deprecated=True,
)
async def legacy_response_analysis(
    user_id: str,
    limit: int = Query(200, ge=1, le=1000),
    user=Depends(get_current_user),
):
    """Support the old path shape while restricting results to the caller."""
    ensure_user_scope(user_id, user)
    return await service.get_response_analysis(user["_id"], limit)

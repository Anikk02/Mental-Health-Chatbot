"""Readiness endpoints for monitoring the backend and its dependencies."""
from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


def _build_health_response(app):
    """Summarize readiness flags initialized by the application lifespan."""
    state = app.state
    model_ready = bool(getattr(state, "model_ready", False))
    database_ready = bool(getattr(state, "database_ready", False))
    classifier_ready = bool(getattr(state, "classifier_ready", False))
    embedder_ready = bool(getattr(state, "embedder_ready", False))
    failed = bool(
        getattr(state, "model_error", False)
        or getattr(state, "database_error", False)
    )
    if model_ready and database_ready and classifier_ready and embedder_ready:
        status = "ready"
    elif failed:
        status = "error"
    else:
        status = "loading"

    return {
        "status": status,
        "model_ready": model_ready,
        "database_ready": database_ready,
        "classifier_ready": classifier_ready,
        "embedder_ready": embedder_ready,
        "indexes_ready": bool(getattr(state, "indexes_ready", False)),
    }


@router.get("/health")
async def health(request: Request):
    """Report backend readiness for deployment health checks."""
    return _build_health_response(request.app)


@router.get("/api/health")
async def api_health(request: Request):
    """Retain the API-prefixed health URL for existing clients."""
    return _build_health_response(request.app)

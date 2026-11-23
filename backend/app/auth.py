"""Backward-compatible authentication exports; handlers live under api.routes."""
from .api.routes.auth import router
from .api.deps import get_current_user

__all__ = ["router", "get_current_user"]

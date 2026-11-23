from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from ..config import JWT_SECRET_KEY, JWT_ALGORITHM
from ..db.repositories import UserRepository
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)
users = UserRepository()


async def get_current_user_optional(token=Depends(oauth2)):
    """Resolve a valid bearer token, allowing anonymous access when absent."""
    if not token:
        return None
    if len(JWT_SECRET_KEY) < 32:
        raise HTTPException(503, "Authentication is not configured")
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        username = payload.get("sub")
    except JWTError as exc:
        raise HTTPException(401, "Invalid token") from exc
    user = await users.find_by_username(username)
    token_version = int(payload.get("ver", 0))
    current_version = int(user.get("token_version", 0)) if user else -1
    if not user or token_version != current_version:
        raise HTTPException(401, "Invalid token")
    return user


async def get_current_user(user=Depends(get_current_user_optional)):
    """Require the optional-user dependency to resolve an authenticated user."""
    if user is None:
        raise HTTPException(401, "Authentication required")
    return user


def ensure_user_scope(requested_user_id, authenticated_user):
    """Reject legacy user-scoped URLs that target another account."""
    requested = str(requested_user_id).strip()
    allowed_identifiers = {
        str(authenticated_user.get("_id", "")),
        str(authenticated_user.get("username", "")),
        str(authenticated_user.get("email", "")).lower(),
    }
    if requested.lower() not in {value.lower() for value in allowed_identifiers}:
        raise HTTPException(403, "You can only access your own data")

import asyncio
import time
from collections import defaultdict, deque
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

class RateLimitMiddleware(BaseHTTPMiddleware):
    """Small per-process sliding-window limiter for sensitive auth endpoints."""
    LIMITS = {
        "/signup": (10, 60),
        "/login": (40, 60),
        "/refresh": (60, 60),
        "/password-reset/request": (5, 3600),
        "/password-reset/confirm": (10, 3600),
        "/resend-verification": (5, 3600),
        "/2fa/setup": (5, 3600),
        "/2fa/verify": (10, 300),
    }

    def __init__(self, app):
        """Initialize per-process request counters and their synchronization lock."""
        super().__init__(app)
        self.hits = defaultdict(deque)
        self.lock = asyncio.Lock()
        self.next_sweep = 0

    async def dispatch(self, request, call_next):
        """Apply a sliding-window limit to requests under the authentication API."""
        path = request.url.path
        if not path.startswith("/api/auth/") or request.method == "OPTIONS":
            return await call_next(request)

        suffix = path.removeprefix("/api/auth")
        limit, window = next(
            (value for route, value in self.LIMITS.items() if suffix == route),
            (120, 60),
        )
        ip = request.client.host if request.client else "unknown"
        key = (ip, path)
        now = time.monotonic()
        async with self.lock:
            if len(self.hits) > 20000 and now >= self.next_sweep:
                stale = [
                    item
                    for item, events in self.hits.items()
                    if not events or now - events[-1] > 3600
                ]
                for item in stale:
                    self.hits.pop(item, None)
                self.next_sweep = now + 600

            bucket = self.hits[key]
            while bucket and bucket[0] <= now - window:
                bucket.popleft()
            if len(bucket) >= limit:
                retry = max(1, int(window - (now - bucket[0])))
                return JSONResponse(
                    {"detail": "Too many requests. Slow down."},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
            bucket.append(now)
        return await call_next(request)

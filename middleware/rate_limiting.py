# middleware/rate_limiting.py
import logging
import time
from typing import Callable, Dict, Optional, Tuple

from fastapi import Request, status
from fastapi.responses import JSONResponse

from middleware.bot_detection import extract_client_ip


class RateLimiter:
    """Persistent sliding-window rate limiter."""

    def __init__(self, window_size: int = 60, max_requests: int = 100) -> None:
        self.window_size = window_size
        self.max_requests = max_requests
        self.windows: Dict[str, Dict[int, int]] = {}
        self.last_cleanup = time.time()
        self.cleanup_interval = 300

    def reset(self) -> None:
        self.windows.clear()

    def _get_key(self, request: Request) -> str:
        ip = extract_client_ip(request)
        user = getattr(request.state, "user", None)
        user_id = getattr(user, "username", getattr(user, "id", "anonymous"))
        return f"{ip}:{user_id}:{request.url.path}"

    async def _cleanup_old_windows(self) -> None:
        now = time.time()
        if now - self.last_cleanup < self.cleanup_interval:
            return
        cutoff = int(now) - self.window_size
        for key in list(self.windows.keys()):
            window = self.windows[key]
            for ts in [ts for ts in window if ts < cutoff]:
                del window[ts]
            if not window:
                del self.windows[key]
        self.last_cleanup = now

    async def check_rate_limit(self, request: Request) -> Tuple[bool, Optional[int]]:
        await self._cleanup_old_windows()
        key = self._get_key(request)
        now = int(time.time())
        window = self.windows.setdefault(key, {})

        cutoff = now - self.window_size
        for ts in list(window.keys()):
            if ts < cutoff:
                del window[ts]

        current_count = sum(window.values())
        if current_count >= self.max_requests:
            oldest_ts = min(window.keys()) if window else now
            retry_after = max(1, oldest_ts + self.window_size - now)
            return False, retry_after

        window[now] = window.get(now, 0) + 1
        return True, None


# Module-level singletons so request counters persist across HTTP requests
ANALYTICS_LIMITER = RateLimiter(window_size=60, max_requests=30)
SUBMISSION_LIMITER = RateLimiter(window_size=3600, max_requests=20)
GENERAL_LIMITER = RateLimiter(window_size=60, max_requests=120)


def reset_rate_limiters() -> None:
    ANALYTICS_LIMITER.reset()
    SUBMISSION_LIMITER.reset()
    GENERAL_LIMITER.reset()


async def rate_limiting_middleware(request: Request, call_next: Callable):
    exclude_paths = ("/", "/health", "/metrics", "/api/docs", "/docs", "/openapi.json")
    path = request.url.path
    if path in {"/", "/health"} or any(
        path.startswith(prefix) for prefix in exclude_paths[1:]
    ):
        return await call_next(request)

    if "/api/analytics" in path:
        limiter = ANALYTICS_LIMITER
    elif request.method == "POST" and path in {
        "/api/constitutions",
        "/constitutions",
        "/api/constitutions/submit",
    }:
        limiter = SUBMISSION_LIMITER
    else:
        limiter = GENERAL_LIMITER

    allowed, retry_after = await limiter.check_rate_limit(request)
    if not allowed:
        logging.warning("Rate limit exceeded for %s", path)
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": "Rate limit exceeded. Please try again later."},
            headers={"Retry-After": str(retry_after or 1)},
        )
    return await call_next(request)

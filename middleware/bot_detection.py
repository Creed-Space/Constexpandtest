# middleware/bot_detection.py
import logging
import re

from fastapi import Request


def extract_client_ip(request: Request) -> str:
    """Return client IP without trusting spoofable X-Forwarded-For unless explicitly enabled."""
    import os

    if os.getenv("SUPEREGO_TRUST_PROXY_HEADERS", "false").lower() == "true":
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip() or "unknown"
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class BotDetection:
    """Basic bot detection to prevent metric manipulation."""

    def __init__(self) -> None:
        self.bot_patterns = [
            r"[bB]ot",
            r"[cC]rawler",
            r"[sS]pider",
            r"[sS]craper",
            r"PhantomJS",
            r"HeadlessChrome",
            r"Googlebot",
            r"bingbot",
            r"Baiduspider",
            r"Yandex",
            r"DuckDuckBot",
            r"Slurp",
        ]
        self.bot_regex = re.compile("|".join(self.bot_patterns))

    def is_bot(self, request: Request) -> bool:
        user_agent = request.headers.get("User-Agent", "")
        if not user_agent or self.bot_regex.search(user_agent):
            return True
        if not request.headers.get("Accept-Language"):
            return True
        if len(request.headers) < 4:
            return True
        return False

    async def check_request(self, request: Request) -> bool:
        analytics_paths = (
            "/api/analytics/",
            "/api/constitutions/star/",
            "/api/marketplace/constitutions/",
        )
        if not any(path in request.url.path for path in analytics_paths):
            return True
        if self.is_bot(request):
            logging.warning(
                "Bot detected: %s - %s",
                extract_client_ip(request),
                request.headers.get("User-Agent"),
            )
            return False
        return True

# middleware/ip_throttling.py
import hashlib
import time
from typing import Dict, List

from fastapi import Request

from middleware.bot_detection import extract_client_ip


class IPThrottler:
    """Sliding-window per-IP action throttler."""

    def __init__(self) -> None:
        self.view_windows: Dict[str, List[float]] = {}
        self.download_windows: Dict[str, List[float]] = {}
        self.star_windows: Dict[str, List[float]] = {}
        self.cleanup_interval = 3600
        self.last_cleanup = time.time()

        self.view_limit = (10, 60)
        self.download_limit = (5, 3600)
        self.star_limit = (20, 3600)

    async def _cleanup_old_records(self) -> None:
        now = time.time()
        if now - self.last_cleanup < self.cleanup_interval:
            return
        for store, (_, window_sec) in (
            (self.view_windows, self.view_limit),
            (self.download_windows, self.download_limit),
            (self.star_windows, self.star_limit),
        ):
            for key, timestamps in list(store.items()):
                kept = [ts for ts in timestamps if now - ts < window_sec]
                if kept:
                    store[key] = kept
                else:
                    del store[key]
        self.last_cleanup = now

    def _get_ip_hash(self, request: Request) -> str:
        ip = extract_client_ip(request)
        return hashlib.sha256(ip.encode("utf-8")).hexdigest()

    async def _check_bucket(
        self,
        store: Dict[str, List[float]],
        key: str,
        max_count: int,
        window_sec: int,
    ) -> bool:
        await self._cleanup_old_records()
        now = time.time()
        timestamps = [ts for ts in store.get(key, []) if now - ts < window_sec]
        if len(timestamps) >= max_count:
            store[key] = timestamps
            return False
        timestamps.append(now)
        store[key] = timestamps
        return True

    async def check_view_limit(self, request: Request, constitution_id: str) -> bool:
        key = f"{self._get_ip_hash(request)}:{constitution_id}"
        return await self._check_bucket(self.view_windows, key, *self.view_limit)

    async def check_download_limit(self, request: Request, constitution_id: str) -> bool:
        key = f"{self._get_ip_hash(request)}:{constitution_id}"
        return await self._check_bucket(
            self.download_windows, key, *self.download_limit
        )

    async def check_star_limit(self, request: Request) -> bool:
        key = self._get_ip_hash(request)
        return await self._check_bucket(self.star_windows, key, *self.star_limit)

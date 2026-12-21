import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter to mitigate brute-force attacks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def get_client_ip(self, request: Request) -> str:
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            first_ip = xff.split(",")[0].strip()
            if first_ip:
                return first_ip
        xri = request.headers.get("x-real-ip", "").strip()
        if xri:
            return xri
        if request.client and request.client.host:
            return request.client.host
        return "unknown"

    def check_and_record(
        self,
        bucket: str,
        key: str,
        max_attempts: int,
        window_seconds: int,
        error_message: str = "Quá nhiều lần thử. Vui lòng đợi một lát rồi thử lại.",
    ) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        full_key = (bucket, key)

        with self._lock:
            q = self._buckets[full_key]
            while q and q[0] <= cutoff:
                q.popleft()

            if len(q) >= max_attempts:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=429,
                    detail=f"{error_message} (Thử lại sau {retry_after} giây)",
                    headers={"Retry-After": str(retry_after)},
                )

            q.append(now)

            # Opportunistic memory cleanup if many distinct IPs hit the server
            if len(self._buckets) > 5000:
                stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
                for k in stale:
                    self._buckets.pop(k, None)

    def reset(self, bucket: str, key: str) -> None:
        with self._lock:
            self._buckets.pop((bucket, key), None)

    def clear_all(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()

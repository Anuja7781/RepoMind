import secrets
import threading
import time

from app.schemas import DatabaseGraphResult


class DatabaseGraphStoreFullError(Exception):
    """Raised when the temporary Database Graph result store is at capacity."""


class DatabaseGraphStore:
    def __init__(
        self,
        ttl_seconds: int = 600,
        max_entries: int = 64,
        clock=time.monotonic,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, DatabaseGraphResult]] = {}

    def _remove_expired(self, now: float) -> None:
        expired = [
            graph_id
            for graph_id, (expires_at, _) in self._entries.items()
            if expires_at <= now
        ]
        for graph_id in expired:
            del self._entries[graph_id]

    def store(self, result: DatabaseGraphResult) -> tuple[str, int]:
        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            if self.max_entries <= 0:
                raise DatabaseGraphStoreFullError
            if len(self._entries) >= self.max_entries:
                oldest_id = min(self._entries, key=lambda key: self._entries[key][0])
                del self._entries[oldest_id]
            graph_id = secrets.token_urlsafe(24)
            self._entries[graph_id] = (now + self.ttl_seconds, result)
        return graph_id, self.ttl_seconds

    def retrieve(self, graph_id: str) -> DatabaseGraphResult | None:
        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            entry = self._entries.get(graph_id)
            return entry[1] if entry else None

    def cleanup_expired(self) -> None:
        with self._lock:
            self._remove_expired(self._clock())

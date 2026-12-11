import hashlib
import secrets
import threading
import time

from app.schemas import RepositoryAnalysis


class AnalysisTransferStoreFullError(Exception):
    """Raised when the temporary analysis transfer store is at capacity."""


class AnalysisTransferStore:
    def __init__(
        self,
        ttl_seconds: int = 600,
        max_entries: int = 8,
        clock=time.monotonic,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, RepositoryAnalysis]] = {}
        self._entry_user_ids: dict[str, str] = {}
        self._snapshots: dict[str, tuple[float, RepositoryAnalysis]] = {}
        self._snapshot_user_ids: dict[str, str] = {}
        self._expired_snapshots: dict[str, float] = {}

    @staticmethod
    def _key(result_id: str) -> str:
        return hashlib.sha256(result_id.encode("utf-8")).hexdigest()

    def _remove_expired(self, now: float) -> None:
        expired_keys = [
            key for key, (expires_at, _) in self._entries.items()
            if expires_at <= now
        ]
        for key in expired_keys:
            del self._entries[key]
            self._entry_user_ids.pop(key, None)
        expired_snapshot_ids = [
            analysis_id
            for analysis_id, (expires_at, _) in self._snapshots.items()
            if expires_at <= now
        ]
        for analysis_id in expired_snapshot_ids:
            del self._snapshots[analysis_id]
            self._snapshot_user_ids.pop(analysis_id, None)
            self._expired_snapshots[analysis_id] = now
        while len(self._expired_snapshots) > max(1, self.max_entries * 4):
            oldest_id = min(
                self._expired_snapshots,
                key=self._expired_snapshots.get,
            )
            del self._expired_snapshots[oldest_id]

    def store(self, analysis: RepositoryAnalysis, user_id: str | None = None) -> tuple[str, int]:
        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            if len(self._entries) >= self.max_entries:
                raise AnalysisTransferStoreFullError

            result_id = secrets.token_urlsafe(32)
            self._entries[self._key(result_id)] = (
                now + self.ttl_seconds,
                analysis,
            )
            if user_id is not None:
                self._entry_user_ids[self._key(result_id)] = user_id
        return result_id, self.ttl_seconds

    def retrieve(self, result_id: str, user_id: str | None = None) -> RepositoryAnalysis | None:
        now = self._clock()
        key = self._key(result_id)
        with self._lock:
            self._remove_expired(now)
            owner = self._entry_user_ids.get(key)
            if user_id is not None and owner is not None and owner != user_id:
                return None
            entry = self._entries.get(key)
            return entry[1] if entry else None

    def store_snapshot(self, analysis: RepositoryAnalysis, user_id: str | None = None) -> None:
        analysis_id = analysis.analysis_id
        if not analysis_id:
            raise ValueError("A repository analysis ID is required to store its snapshot.")

        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            if self.max_entries <= 0:
                raise AnalysisTransferStoreFullError
            if analysis_id not in self._snapshots and len(self._snapshots) >= self.max_entries:
                oldest_id = min(
                    self._snapshots,
                    key=lambda key: self._snapshots[key][0],
                )
                del self._snapshots[oldest_id]
            self._snapshots[analysis_id] = (
                now + self.ttl_seconds,
                analysis,
            )
            if user_id is not None:
                self._snapshot_user_ids[analysis_id] = user_id
            else:
                self._snapshot_user_ids.pop(analysis_id, None)
            self._expired_snapshots.pop(analysis_id, None)

    def retrieve_snapshot(self, analysis_id: str, user_id: str | None = None) -> RepositoryAnalysis | None:
        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            owner = self._snapshot_user_ids.get(analysis_id)
            if user_id is not None and owner is not None and owner != user_id:
                return None
            entry = self._snapshots.get(analysis_id)
            return entry[1] if entry else None

    def snapshot_expired(self, analysis_id: str) -> bool:
        now = self._clock()
        with self._lock:
            self._remove_expired(now)
            return analysis_id in self._expired_snapshots

    def cleanup_expired(self) -> None:
        with self._lock:
            self._remove_expired(self._clock())

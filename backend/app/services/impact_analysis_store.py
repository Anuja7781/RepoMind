import threading

from app.schemas import ImpactResult


class ImpactResultNotFoundError(Exception):
    pass


class ImpactAnalysisStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[str, ImpactResult] = {}

    def save(self, result: ImpactResult) -> ImpactResult:
        with self._lock:
            self._results[result.impact_id] = result
        return result

    def get(self, impact_id: str) -> ImpactResult:
        with self._lock:
            result = self._results.get(impact_id)
        if result is None:
            raise ImpactResultNotFoundError(impact_id)
        return result

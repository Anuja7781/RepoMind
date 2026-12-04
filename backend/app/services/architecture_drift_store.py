import hashlib
import threading
import json
from datetime import datetime, timezone

from app.schemas import (
    ArchitectureBaseline,
    ArchitectureBaselineCreateRequest,
    ArchitectureDriftResult,
    ArchitectureExpected,
    RepositoryAnalysis,
)
from app.services.architecture_drift_analyzer import ArchitectureDriftAnalyzer


class ArchitectureBaselineNotFoundError(Exception):
    pass


class ArchitectureBaselineNotConfirmedError(Exception):
    pass


class ArchitectureBaselineInvalidError(Exception):
    pass


class ArchitectureBaselineRepositoryMismatchError(Exception):
    pass


class ArchitectureDriftStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._baselines: dict[str, ArchitectureBaseline] = {}
        self._results: dict[str, ArchitectureDriftResult] = {}

    def create_baseline(
        self,
        request: ArchitectureBaselineCreateRequest,
        analysis: RepositoryAnalysis,
    ) -> ArchitectureBaseline:
        if not request.confirmed:
            raise ArchitectureBaselineNotConfirmedError
        if not analysis.owner.strip() or not analysis.name.strip():
            raise ArchitectureBaselineInvalidError("Repository owner and name are required.")
        if not analysis.architecture_analysis.components:
            raise ArchitectureBaselineInvalidError(
                "Baseline cannot be created without at least one recovered architecture component."
            )
        if request.branch and not request.branch.strip():
            raise ArchitectureBaselineInvalidError("Branch metadata cannot be blank.")
        if request.commit_id and not request.commit_id.strip():
            raise ArchitectureBaselineInvalidError("Commit metadata cannot be blank.")

        analyzer = ArchitectureDriftAnalyzer()
        suggested = analyzer.suggest(analysis)
        repository_id = f"{analysis.owner}/{analysis.name}"
        branch = (
            request.branch
            or analysis.coverage.branch
            or analysis.default_branch
            or ""
        ).strip()
        if not branch:
            raise ArchitectureBaselineInvalidError("A branch or default branch is required.")
        commit_id = (
            request.commit_id or analysis.coverage.commit_id or ""
        ).strip() or None
        architecture_payload = json.dumps(
            {
                "components": [item.model_dump(mode="json") for item in suggested.components],
                "relationships": [item.model_dump(mode="json") for item in suggested.relationships],
                "rules": [item.model_dump(mode="json") for item in suggested.rules],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        fingerprint = (
            f"{repository_id}:{branch}:{commit_id or ''}:{architecture_payload}"
        )
        baseline_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:32]
        with self._lock:
            existing = self._baselines.get(baseline_id)
        if existing is not None:
            return existing
        baseline = ArchitectureBaseline(
            baseline_id=baseline_id,
            repository=repository_id,
            branch=branch,
            commit_id=commit_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            version=1,
            confirmed=True,
            name=request.name,
            description="Confirmed baseline created from source-recovered architecture.",
            components=suggested.components,
            relationships=suggested.relationships,
            rules=suggested.rules,
        )
        with self._lock:
            self._baselines[baseline_id] = baseline
        return baseline

    def get_baseline(self, baseline_id: str) -> ArchitectureBaseline:
        with self._lock:
            baseline = self._baselines.get(baseline_id)
        if baseline is None:
            raise ArchitectureBaselineNotFoundError
        return baseline

    def save_result(self, result: ArchitectureDriftResult) -> ArchitectureDriftResult:
        with self._lock:
            self._results[result.analysis_id] = result
        return result

    def get_result(self, analysis_id: str) -> ArchitectureDriftResult:
        with self._lock:
            result = self._results.get(analysis_id)
        if result is None:
            raise KeyError(analysis_id)
        return result

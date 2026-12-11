from app.schemas import RepositoryAnalysis, SecurityAnalysis, SecurityFinding
from app.services.scheduler import PRODUCTION_INTERVALS, changes_for_category


def repository(security_count: int) -> RepositoryAnalysis:
    findings = [
        SecurityFinding(
            id=f"finding-{index}",
            rule="test-rule",
            severity="high",
            category="test",
            title=f"Finding {index}",
            file="app.py",
            line=index,
            evidence="test evidence",
            description="test",
            recommendation="fix",
            confidence="high",
        )
        for index in range(security_count)
    ]
    return RepositoryAnalysis(
        analysis_id=f"analysis-{security_count}",
        normalized_repository_url="https://github.com/octocat/Hello-World",
        name="Hello-World",
        owner="octocat",
        description="Test",
        default_branch="master",
        stars=1,
        forks=1,
        repository_size=1,
        languages={"Python": 1},
        security_analysis=SecurityAnalysis(
            findings=findings,
            total_findings=len(findings),
            high_count=len(findings),
            files_scanned=1,
        ),
    )


def test_change_detection_distinguishes_new_and_resolved_findings():
    previous = repository(1)
    current = repository(2)

    new_changes = changes_for_category(previous.model_dump(mode="json"), current, "security")
    assert new_changes
    assert new_changes[0]["new"] == 1
    assert new_changes[0]["resolved"] == 0

    resolved_changes = changes_for_category(current.model_dump(mode="json"), previous, "security")
    assert resolved_changes
    assert resolved_changes[0]["resolved"] == 1


def test_unchanged_analysis_has_no_security_change():
    analysis = repository(1)
    assert changes_for_category(
        analysis.model_dump(mode="json"),
        analysis,
        "security",
    ) == []


def test_production_schedule_excludes_one_minute_test_interval():
    assert 60 not in PRODUCTION_INTERVALS
    assert {900, 1800, 3600, 21600, 43200, 86400}.issubset(PRODUCTION_INTERVALS)

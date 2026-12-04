import base64
import binascii
import os
from datetime import datetime, timezone
from pathlib import PurePosixPath
from uuid import uuid4
from urllib.parse import quote, urlparse

import httpx

from app.schemas import (
    AnalysisCoverage,
    RepositoryAnalysis,
    RepositoryStructureItem,
    SourceFile,
)
from app.services.architecture_analyzer import ArchitectureAnalyzer
from app.services.ast_parser import ASTParser
from app.services.config import get_github_token
from app.services.dependency_analyzer import DependencyAnalyzer
from app.services.dependency_graph import build_dependency_graph
from app.services.entity_graph import build_entity_graph
from app.services.documentation_analyzer import DocumentationAnalyzer
from app.services.bug_risk_analyzer import BugRiskAnalyzer
from app.services.metrics_analyzer import build_metrics
from app.services.security_analyzer import SecurityAnalyzer


SOURCE_FILE_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".cpp": "cpp",
    ".c": "c",
    ".h": "c",
    ".html": "html",
    ".css": "css",
}

MAX_SOURCE_FILE_BYTES = 1_000_000
MAX_ENCODED_CONTENT_CHARS = 2_000_000
MAX_REPOSITORY_TREE_ITEMS = 10_000
RUNTIME_CONFIG_FILENAMES = {
    "dockerfile",
    "procfile",
    "start.bat",
    "run.bat",
    "start.sh",
    "run.sh",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
    "makefile",
    "package.json",
    "pyproject.toml",
    "fly.toml",
    "render.yaml",
    "vercel.json",
}
EXCLUDED_SOURCE_DIRECTORIES = {
    "venv", ".venv", "env", "__pycache__", "node_modules",
    "vendor", "dist", "build", "coverage", ".next", "target",
}


class RepositoryNotFoundError(Exception):
    """Raised when GitHub cannot find the requested repository."""


class GitHubAPIError(Exception):
    """Raised when GitHub cannot be reached or returns an unexpected error."""


class RepositoryLimitError(Exception):
    """Raised when repository size prevents a complete, bounded analysis."""


class GitHubService:
    api_base_url = "https://api.github.com"

    def __init__(self) -> None:
        self.source_skip_reasons: dict[str, int] = {}
        self.files_retrieved = 0
        self.files_failed = 0
        self.eligible_source_files = 0
        self.tree_fallback_used = False
        self.runtime_config_warnings: list[str] = []

    def _skip_source(self, reason: str) -> None:
        self.source_skip_reasons[reason] = self.source_skip_reasons.get(reason, 0) + 1
        if reason in {
            "content_not_found",
            "invalid_content_payload",
            "unsupported_encoding",
            "invalid_content",
            "github_rate_limit",
        }:
            self.files_failed += 1

    async def analyze_repository(self, repository_url: str) -> RepositoryAnalysis:
        self.source_skip_reasons = {}
        self.files_retrieved = 0
        self.files_failed = 0
        self.eligible_source_files = 0
        self.tree_fallback_used = False
        self.runtime_config_warnings = []
        owner, repository = self._repository_parts(repository_url)
        endpoint = f"{self.api_base_url}/repos/{owner}/{repository}"
        github_token = get_github_token()

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10.0),
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {github_token}",
                },
            ) as client:
                response = await client.get(endpoint)
                if response.status_code == 404:
                    raise RepositoryNotFoundError
                response.raise_for_status()
                repository_data = self._validate_repository_payload(response.json())
                actual_owner = repository_data["owner"]["login"]
                actual_name = repository_data["name"]
                if (
                    actual_owner.casefold() != owner.casefold()
                    or actual_name.casefold() != repository.casefold()
                ):
                    raise GitHubAPIError(
                        "GitHub returned repository metadata that did not match the requested repository."
                    )
                default_branch = repository_data["default_branch"]
                branch_response = await client.get(
                    f"{endpoint}/branches/{quote(default_branch, safe='')}"
                )
                commit_sha = None
                if branch_response.status_code == 200:
                    branch_payload = branch_response.json()
                    if isinstance(branch_payload, dict):
                        commit_payload = branch_payload.get("commit")
                        if isinstance(commit_payload, dict):
                            candidate_sha = commit_payload.get("sha")
                            if isinstance(candidate_sha, str) and candidate_sha:
                                commit_sha = candidate_sha

                languages_response = await client.get(f"{endpoint}/languages")
                languages_response.raise_for_status()
                languages = self._validate_languages_payload(languages_response.json())

                tree_response = await client.get(
                    f"{endpoint}/git/trees/{quote(default_branch, safe='')}?recursive=1"
                )
                tree_response.raise_for_status()
                tree_items, tree_truncated = self._validate_tree_payload(
                    tree_response.json()
                )
                if tree_truncated:
                    tree_items = await self._fetch_contents_tree(client, endpoint)
                    tree_truncated = True

                source_files = await self._fetch_source_files(
                    client,
                    endpoint,
                    tree_items,
                )
                runtime_config_files = await self._fetch_runtime_config_files(
                    client,
                    endpoint,
                    tree_items,
                )
        except RepositoryNotFoundError:
            raise
        except (RepositoryLimitError, GitHubAPIError):
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
            raise GitHubAPIError(
                "GitHub returned an invalid response or the API request failed."
            ) from error

        structure = [
            RepositoryStructureItem(
                path=item["path"],
                type=item["type"],
                size=item.get("size"),
            )
            for item in tree_items
        ]
        ast_parser = ASTParser()
        ast_analysis = [
            analysis
            for source_file in source_files
            if (analysis := ast_parser.analyze_source_file(source_file)) is not None
        ]
        dependency_analysis = DependencyAnalyzer().analyze(ast_analysis)

        analysis_id = uuid4().hex
        analysis = RepositoryAnalysis(
            analysis_id=analysis_id,
            normalized_repository_url=(
                f"https://github.com/{repository_data['owner']['login']}/{repository_data['name']}"
            ),
            name=repository_data["name"],
            owner=repository_data["owner"]["login"],
            description=repository_data.get("description"),
            default_branch=default_branch,
            stars=repository_data["stargazers_count"],
            forks=repository_data["forks_count"],
            repository_size=repository_data["size"],
            languages=languages,
            structure=structure,
            source_files=source_files,
            runtime_config_files=runtime_config_files,
            ast_analysis=ast_analysis,
            dependency_analysis=dependency_analysis,
            dependency_graph=build_dependency_graph(dependency_analysis, ast_analysis),
            entity_graph=build_entity_graph(ast_analysis, dependency_analysis),
            architecture_analysis=ArchitectureAnalyzer().analyze(
                ast_analysis,
                dependency_analysis,
                source_files,
            ),
            tree_item_count=len(tree_items),
            source_files_count=len(source_files),
            ast_files_count=len(ast_analysis),
            source_files_skipped=sum(self.source_skip_reasons.values()),
            source_skip_reasons=self.source_skip_reasons,
            analysis_warnings=self._analysis_warnings(),
        )
        analysis.security_analysis = SecurityAnalyzer().analyze(source_files)
        analysis.metrics = build_metrics(analysis)
        analysis.documentation_analysis = DocumentationAnalyzer().analyze(analysis)
        analysis.bug_risk_analysis = BugRiskAnalyzer().analyze(
            source_files,
            ast_analysis,
            dependency_analysis,
            analysis.entity_graph,
            analysis.security_analysis,
        )
        files_skipped = sum(self.source_skip_reasons.values())
        failed = self.files_failed
        if tree_truncated:
            coverage_status = "partially_complete"
        elif files_skipped or failed:
            coverage_status = "partially_complete"
        elif not source_files:
            coverage_status = "incomplete"
        else:
            coverage_status = "complete"
        limitations = list(self._analysis_warnings())
        limitations.append(
            "Eligible source files, security-scanned files, bug-risk-analyzed files, AST-parsed files, and graph-included files are separate coverage populations."
        )
        limitations.append(
            "Security scans are limited to supported source languages. Unsupported, excluded, oversized, non-file, and retrieval-failed items are not analyzed."
        )
        limitations.append(
            "Graph-included files are files represented in dependency or entity relationships; this can be lower than AST-parsed file count."
        )
        if tree_truncated:
            limitations.append(
                "GitHub returned a truncated recursive tree; the Contents API fallback was used."
            )
        ast_percent = (
            round(len(ast_analysis) / len(source_files) * 100, 2)
            if source_files
            else 0.0
        )
        graph_percent = (
            round(
                len(analysis.dependency_graph.edges)
                / max(1, len(dependency_analysis))
                * 100,
                2,
            )
            if dependency_analysis
            else (100.0 if not ast_analysis else 0.0)
        )
        detected_languages = sorted({
            source_file.language for source_file in source_files
        })
        analysis.coverage = AnalysisCoverage(
            status=coverage_status,
            repository=f"{repository_data['owner']['login']}/{repository_data['name']}",
            branch=default_branch,
            commit_id=commit_sha,
            analyzed_at=datetime.now(timezone.utc).isoformat(),
            files_discovered=len(tree_items),
            eligible_source_files=self.eligible_source_files,
            files_retrieved=self.files_retrieved,
            files_analyzed=len(source_files),
            files_processed=len(source_files),
            files_ast_parsed=sum(not item.syntax_error for item in ast_analysis),
            files_ast_parse_failed=sum(item.syntax_error for item in ast_analysis),
            files_security_scanned=analysis.security_analysis.files_scanned,
            files_bug_risk_analyzed=analysis.bug_risk_analysis.files_analyzed,
            files_dependency_graph_included=len({
                edge.source
                for edge in analysis.dependency_graph.edges
            } | {
                edge.target
                for edge in analysis.dependency_graph.edges
            }),
            files_failed=failed,
            files_skipped=files_skipped,
            files_excluded=self.source_skip_reasons.get("excluded_directory", 0),
            files_retrieval_failed=sum(
                self.source_skip_reasons.get(reason, 0)
                for reason in ("content_not_found", "github_rate_limit")
            ),
            files_parse_failed=sum(item.syntax_error for item in ast_analysis),
            ast_coverage_percent=ast_percent,
            graph_coverage_percent=graph_percent,
            languages_supported=sorted(SOURCE_FILE_EXTENSIONS.values()),
            languages_detected=detected_languages,
            methods_used=[
                "GitHub repository metadata",
                "recursive Git tree or Contents API fallback",
                "source content retrieval",
                "Python AST where supported",
                "dependency graph",
                "entity graph",
                "static security heuristics",
                "deterministic bug-risk heuristics",
            ],
            limitations=limitations,
            warnings=self._analysis_warnings(),
        )
        return analysis

    @staticmethod
    def _validate_repository_payload(payload: object) -> dict:
        if not isinstance(payload, dict):
            raise GitHubAPIError("GitHub returned an invalid repository response.")
        owner = payload.get("owner")
        if (
            not isinstance(payload.get("name"), str)
            or not isinstance(owner, dict)
            or not isinstance(owner.get("login"), str)
            or not isinstance(payload.get("default_branch"), str)
            or not payload["default_branch"]
            or any(
                isinstance(payload.get(field), bool)
                or not isinstance(payload.get(field), int)
                or payload[field] < 0
                for field in ("stargazers_count", "forks_count", "size")
            )
            or (
                payload.get("description") is not None
                and not isinstance(payload.get("description"), str)
            )
        ):
            raise GitHubAPIError("GitHub returned an invalid repository response.")
        return payload

    @staticmethod
    def _validate_languages_payload(payload: object) -> dict[str, int]:
        if not isinstance(payload, dict) or any(
            not isinstance(language, str)
            or isinstance(size, bool)
            or not isinstance(size, int)
            or size < 0
            for language, size in payload.items()
        ):
            raise GitHubAPIError("GitHub returned an invalid language response.")
        return payload

    @staticmethod
    def _validate_tree_payload(payload: object) -> tuple[list[dict], bool]:
        if not isinstance(payload, dict):
            raise GitHubAPIError("GitHub returned an invalid repository tree response.")
        items = payload.get("tree")
        truncated = payload.get("truncated", False)
        if not isinstance(items, list) or not isinstance(truncated, bool):
            raise GitHubAPIError("GitHub returned an invalid repository tree response.")
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not item.get("path")
                or len(item["path"]) > 1024
                or not isinstance(item.get("type"), str)
                or (
                    item.get("size") is not None
                    and (
                        isinstance(item.get("size"), bool)
                        or not isinstance(item.get("size"), int)
                        or item["size"] < 0
                    )
                )
            ):
                raise GitHubAPIError("GitHub returned an invalid repository tree entry.")
        return items, truncated

    def _analysis_warnings(self) -> list[str]:
        warnings = []
        if self.source_skip_reasons.get("file_too_large"):
            warnings.append(
                f"Source files larger than {MAX_SOURCE_FILE_BYTES:,} bytes were skipped."
            )
        warnings.extend(self.runtime_config_warnings)
        return warnings

    async def _fetch_source_files(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        tree_items: list[dict],
    ) -> list[SourceFile]:
        source_files: list[SourceFile] = []
        _ = 0

        for item in tree_items:
            if item.get("type") != "blob":
                self._skip_source("not_blob")
                continue

            path = item.get("path", "")
            if self._is_excluded_source_path(path):
                self._skip_source("excluded_directory")
                continue

            language = self._source_language(path)
            if not language:
                self._skip_source("unsupported_extension")
                continue
            self.eligible_source_files += 1

            file_size = item.get("size") or 0
            if file_size > MAX_SOURCE_FILE_BYTES:
                self._skip_source("file_too_large")
                continue

            file_response = await client.get(
                f"{endpoint}/contents/{quote(path, safe='')}"
            )
            if file_response.status_code in {403, 429}:
                self._skip_source("github_rate_limit")
                continue
            if file_response.status_code == 404:
                self._skip_source("content_not_found")
                continue
            file_response.raise_for_status()

            try:
                file_payload = file_response.json()
            except ValueError:
                self._skip_source("invalid_content_payload")
                continue
            if not isinstance(file_payload, dict):
                self._skip_source("invalid_content_payload")
                continue
            if file_payload.get("type") != "file":
                self._skip_source("content_not_file")
                continue
            self.files_retrieved += 1

            content = file_payload.get("content")
            encoding = file_payload.get("encoding")
            if encoding != "base64" or not isinstance(content, str):
                self._skip_source("unsupported_encoding")
                continue
            if len(content) > MAX_ENCODED_CONTENT_CHARS:
                self._skip_source("file_too_large")
                continue

            try:
                compact_content = "".join(content.split())
                if len(compact_content) > MAX_ENCODED_CONTENT_CHARS:
                    self._skip_source("file_too_large")
                    continue
                decoded_bytes = base64.b64decode(compact_content, validate=True)
            except (binascii.Error, ValueError):
                self._skip_source("invalid_content")
                continue

            if len(decoded_bytes) > MAX_SOURCE_FILE_BYTES:
                self._skip_source("file_too_large")
                continue
            decoded_content = decoded_bytes.decode("utf-8", errors="replace")
            stored_bytes = decoded_content.encode("utf-8")
            if len(stored_bytes) > MAX_SOURCE_FILE_BYTES:
                self._skip_source("file_too_large")
                continue
            source_files.append(
                SourceFile(
                    path=path,
                    language=language,
                    content=decoded_content,
                )
            )

        return source_files

    async def _fetch_runtime_config_files(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        tree_items: list[dict],
    ) -> list[SourceFile]:
        config_files: list[SourceFile] = []

        for item in tree_items:
            path = item.get("path", "")
            if (
                item.get("type") != "blob"
                or self._is_excluded_source_path(path)
                or PurePosixPath(path).name.casefold() not in RUNTIME_CONFIG_FILENAMES
            ):
                continue

            if (item.get("size") or 0) > MAX_SOURCE_FILE_BYTES:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' was too large to inspect."
                )
                continue

            response = await client.get(
                f"{endpoint}/contents/{quote(path, safe='')}"
            )
            if response.status_code in {403, 429}:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' could not be retrieved because GitHub rate-limited the request."
                )
                continue
            if response.status_code == 404:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' disappeared during analysis."
                )
                continue
            response.raise_for_status()

            try:
                payload = response.json()
            except ValueError:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' returned an invalid GitHub response."
                )
                continue
            if (
                not isinstance(payload, dict)
                or payload.get("type") != "file"
                or payload.get("encoding") != "base64"
                or not isinstance(payload.get("content"), str)
            ):
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' had an unsupported GitHub content format."
                )
                continue

            encoded_content = "".join(payload["content"].split())
            if len(encoded_content) > MAX_ENCODED_CONTENT_CHARS:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' was too large to inspect."
                )
                continue
            try:
                decoded_bytes = base64.b64decode(encoded_content, validate=True)
            except (binascii.Error, ValueError):
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' could not be decoded."
                )
                continue
            if len(decoded_bytes) > MAX_SOURCE_FILE_BYTES:
                self.runtime_config_warnings.append(
                    f"Runtime configuration file '{path}' was too large to inspect."
                )
                continue

            config_files.append(
                SourceFile(
                    path=path,
                    language="configuration",
                    content=decoded_bytes.decode("utf-8", errors="replace"),
                )
            )

        return config_files

    @staticmethod
    def _source_language(path: str) -> str | None:
        _, extension = os.path.splitext(path)
        return SOURCE_FILE_EXTENSIONS.get(extension.lower())

    @staticmethod
    def _is_excluded_source_path(path: str) -> bool:
        return any(
            directory in EXCLUDED_SOURCE_DIRECTORIES
            for directory in PurePosixPath(path).parts
        )

    async def _fetch_contents_tree(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
    ) -> list[dict]:
        """Fallback for truncated recursive Git trees using GitHub Contents API."""
        self.tree_fallback_used = True
        items: list[dict] = []
        queue = [""]
        seen: set[str] = set()

        while queue:
            directory = queue.pop(0)
            if directory in seen:
                continue
            seen.add(directory)
            url = f"{endpoint}/contents"
            if directory:
                url = f"{endpoint}/contents/{quote(directory, safe='/')}"
            response = await client.get(url)
            if response.status_code in {403, 429}:
                self._skip_source("github_rate_limit")
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                continue
            for item in payload:
                if not isinstance(item, dict):
                    continue
                path = item.get("path")
                item_type = item.get("type")
                if not isinstance(path, str) or not isinstance(item_type, str):
                    continue
                normalized = {
                    "path": path,
                    "type": "blob" if item_type == "file" else "tree",
                    "size": item.get("size") if isinstance(item.get("size"), int) else None,
                }
                items.append(normalized)
                if item_type == "dir":
                    queue.append(path)
                if len(items) >= MAX_REPOSITORY_TREE_ITEMS:
                    break
            if len(items) >= MAX_REPOSITORY_TREE_ITEMS:
                break

        return items

    @staticmethod
    def _repository_parts(repository_url: str) -> tuple[str, str]:
        parsed = urlparse(repository_url)
        parts = parsed.path.strip("/").split("/")
        if (
            parsed.scheme != "https"
            or parsed.netloc.casefold() != "github.com"
            or len(parts) != 2
            or not all(parts)
            or parsed.query
            or parsed.fragment
        ):
            raise GitHubAPIError("The requested GitHub repository URL is invalid.")
        return parts[0], parts[1]
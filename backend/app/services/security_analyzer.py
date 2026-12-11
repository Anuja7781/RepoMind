import ast
import hashlib
import re
import time
import json
from urllib.parse import urlparse
import httpx
from collections.abc import Callable, Iterable

from app.schemas import SecurityAnalysis, SecurityFinding, SourceFile


SUPPORTED_LANGUAGES = {"python", "javascript", "typescript"}
SQL_PATTERN = re.compile(
    r"\b(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP|TRUNCATE|WITH)\b",
    re.IGNORECASE,
)
PLACEHOLDER_VALUES = {
    "example",
    "test",
    "testing",
    "changeme",
    "your_api_key",
    "your-secret",
    "placeholder",
    "replace-me",
    "replace_me",
    "dummy",
}

RULE_METADATA = {
    "ssrf": ("SEC-016", "CWE-918", "A10:2025", "Server-side request forgery", "SSRF"),
    "path_traversal": ("SEC-017", "CWE-22", "A01:2025", "Path traversal", "Path Traversal"),
    "broken_access_control": ("SEC-018", "CWE-284", "A01:2025", "Broken access control", "Broken Access Control"),
    "idor": ("SEC-019", "CWE-639", "A01:2025", "Insecure direct object reference", "IDOR"),
    "auth_weakness": ("SEC-020", "CWE-287", "A07:2025", "Authentication weakness", "Authentication"),
    "session_weakness": ("SEC-021", "CWE-613", "A07:2025", "Session management weakness", "Session Management"),
    "unsafe_upload": ("SEC-022", "CWE-434", "A04:2025", "Unsafe file upload", "Unrestricted Upload"),
    "information_exposure": ("SEC-023", "CWE-200", "A02:2025", "Sensitive information exposure", "Sensitive Data Exposure"),
    "security_headers": ("SEC-024", "CWE-693", "A02:2025", "Missing or insecure security headers", "Security Headers"),
    "security_misconfiguration": ("SEC-025", "CWE-16", "A02:2025", "Security misconfiguration", "Security Misconfiguration"),
    "unsafe_dependency": ("SEC-015", "CWE-1104", "A03:2025", "Known vulnerable dependency", "Unsafe Dependency"),
    "hardcoded_secret": ("SEC-001", "CWE-798", "A07:2021", "Hardcoded credential-like value", "Hardcoded Secret"),
    "eval": ("SEC-002", "CWE-95", "A03:2021", "Dynamic code execution", "Code Injection"),
    "exec": ("SEC-003", "CWE-95", "A03:2021", "Dynamic code execution", "Code Injection"),
    "shell_true": ("SEC-004", "CWE-78", "A03:2021", "Shell command execution", "Command Injection"),
    "pickle": ("SEC-005", "CWE-502", "A08:2021", "Unsafe deserialization", "Unsafe Deserialization"),
    "weak_crypto": ("SEC-006", "CWE-327", "A02:2021", "Weak cryptographic primitive", "Cryptography"),
    "sql_concat": ("SEC-007", "CWE-89", "A03:2021", "SQL injection", "Injection"),
    "http_url": ("SEC-008", "CWE-319", "A02:2021", "Unencrypted external HTTP", "Transport Security"),
    "permissive_cors": ("SEC-009", "CWE-942", "A05:2021", "Overly permissive CORS", "Access Control"),
    "debug_true": ("SEC-010", "CWE-489", "A05:2021", "Debug mode enabled", "Configuration"),
    "unsafe_file": ("SEC-011", "CWE-732", "A05:2021", "Overly broad file permissions", "File Safety"),
    "new_function": ("SEC-012", "CWE-95", "A03:2021", "Dynamic function construction", "Code Injection"),
    "dangerous_dom": ("SEC-013", "CWE-79", "A03:2021", "Unsafe HTML assignment", "Cross-Site Scripting"),
    "child_process_shell": ("SEC-014", "CWE-78", "A03:2021", "Child-process command execution", "Command Injection"),
}

RULE_CATALOG = {
    "SEC-001": {
        "name": "Hardcoded Secret",
        "description": "Credential-like source value is committed in source code.",
        "owasp": "A02:2025",
        "asvs": "V14.3.1",
        "reference": "https://cwe.mitre.org/data/definitions/798.html",
    },
    "SEC-002": {
        "name": "Dynamic Code Execution - eval",
        "description": "Python eval executes dynamically supplied code.",
        "owasp": "A05:2025",
        "asvs": "V5.2.1",
        "reference": "https://cwe.mitre.org/data/definitions/95.html",
    },
    "SEC-003": {
        "name": "Dynamic Code Execution - exec",
        "description": "Python exec executes dynamically supplied code.",
        "owasp": "A05:2025",
        "asvs": "V5.2.1",
        "reference": "https://cwe.mitre.org/data/definitions/95.html",
    },
    "SEC-004": {
        "name": "Shell Command Injection",
        "description": "A subprocess may execute an attacker-controlled command through a shell.",
        "owasp": "A05:2025",
        "asvs": "V5.2.4",
        "reference": "https://cwe.mitre.org/data/definitions/78.html",
    },
    "SEC-005": {
        "name": "Unsafe Deserialization",
        "description": "Object deserialization can instantiate attacker-controlled data structures.",
        "owasp": "A08:2025",
        "asvs": "V5.5.1",
        "reference": "https://cwe.mitre.org/data/definitions/502.html",
    },
    "SEC-006": {
        "name": "Weak Cryptography",
        "description": "A weak cryptographic primitive or legacy hash is used.",
        "owasp": "A04:2025",
        "asvs": "V11.2.1",
        "reference": "https://cwe.mitre.org/data/definitions/327.html",
    },
    "SEC-007": {
        "name": "SQL Injection",
        "description": "Untrusted input reaches a SQL execution sink through dynamic query construction.",
        "owasp": "A05:2025",
        "asvs": "V5.3.4",
        "reference": "https://cwe.mitre.org/data/definitions/89.html",
    },
    "SEC-008": {
        "name": "Cleartext HTTP",
        "description": "Sensitive or external communication uses cleartext HTTP.",
        "owasp": "A04:2025",
        "asvs": "V9.1.1",
        "reference": "https://cwe.mitre.org/data/definitions/319.html",
    },
    "SEC-009": {
        "name": "Permissive CORS",
        "description": "Cross-origin browser access is configured with a wildcard origin.",
        "owasp": "A01:2025",
        "asvs": "V4.2.1",
        "reference": "https://cwe.mitre.org/data/definitions/942.html",
    },
    "SEC-010": {
        "name": "Debug Mode Enabled",
        "description": "Debug behavior is explicitly enabled in source.",
        "owasp": "A02:2025",
        "asvs": "V14.2.1",
        "reference": "https://cwe.mitre.org/data/definitions/489.html",
    },
    "SEC-011": {
        "name": "Unsafe File Permission",
        "description": "Filesystem permissions are set broadly.",
        "owasp": "A01:2025",
        "asvs": "V12.1.1",
        "reference": "https://cwe.mitre.org/data/definitions/732.html",
    },
    "SEC-013": {
        "name": "Cross-Site Scripting Sink",
        "description": "Untrusted HTML reaches a browser HTML parsing sink.",
        "owasp": "A05:2025",
        "asvs": "V5.3.3",
        "reference": "https://cwe.mitre.org/data/definitions/79.html",
    },
    "SEC-014": {
        "name": "Node.js Command Injection",
        "description": "Untrusted input reaches shell command execution.",
        "owasp": "A05:2025",
        "asvs": "V5.2.4",
        "reference": "https://cwe.mitre.org/data/definitions/78.html",
    },
    "SEC-015": {
        "name": "Unsafe Dependency Version",
        "description": "An installed package version matches an open-source vulnerability advisory.",
        "owasp": "A03:2025",
        "asvs": "V14.2.5",
        "reference": "https://osv.dev/",
    },
    "SEC-016": {"name": "Server-Side Request Forgery", "description": "Untrusted input reaches a server-side outbound network request.", "owasp": "A10:2025", "asvs": "V12.6.1", "reference": "https://cwe.mitre.org/data/definitions/918.html"},
    "SEC-017": {"name": "Path Traversal", "description": "Untrusted input reaches a filesystem path operation.", "owasp": "A01:2025", "asvs": "V12.3.1", "reference": "https://cwe.mitre.org/data/definitions/22.html"},
    "SEC-018": {"name": "Broken Access Control", "description": "A protected route or resource operation lacks an identifiable authorization check.", "owasp": "A01:2025", "asvs": "V4.1.1", "reference": "https://cwe.mitre.org/data/definitions/284.html"},
    "SEC-019": {"name": "Insecure Direct Object Reference", "description": "A caller-supplied object identifier reaches a record or file lookup without confirmed ownership enforcement.", "owasp": "A01:2025", "asvs": "V4.1.5", "reference": "https://cwe.mitre.org/data/definitions/639.html"},
    "SEC-020": {"name": "Authentication Weakness", "description": "Authentication implementation uses a weak verification or session pattern.", "owasp": "A07:2025", "asvs": "V2.1.1", "reference": "https://cwe.mitre.org/data/definitions/287.html"},
    "SEC-021": {"name": "Session Management Weakness", "description": "Session behavior appears to use insecure cookies or deterministic identifiers.", "owasp": "A07:2025", "asvs": "V3.2.1", "reference": "https://cwe.mitre.org/data/definitions/613.html"},
    "SEC-022": {"name": "Unsafe File Upload", "description": "Uploaded content is accepted or persisted without sufficient validation context.", "owasp": "A04:2025", "asvs": "V12.1.2", "reference": "https://cwe.mitre.org/data/definitions/434.html"},
    "SEC-023": {"name": "Sensitive Information Exposure", "description": "Sensitive values or verbose errors are exposed through source-visible responses or logs.", "owasp": "A02:2025", "asvs": "V13.1.3", "reference": "https://cwe.mitre.org/data/definitions/200.html"},
    "SEC-024": {"name": "Missing or Insecure Security Headers", "description": "A web response omits or weakens security headers.", "owasp": "A02:2025", "asvs": "V14.4.1", "reference": "https://cwe.mitre.org/data/definitions/693.html"},
    "SEC-025": {"name": "Security Misconfiguration", "description": "The source enables unsafe operational settings or fallback behavior.", "owasp": "A02:2025", "asvs": "V14.1.1", "reference": "https://cwe.mitre.org/data/definitions/16.html"},
}

def _corrected_code_for_rule(rule: str) -> str | None:
    examples = {
        "sql_concat": "cursor.execute(\"SELECT * FROM users WHERE id = %s\", (user_id,))",
        "eval": "ast.literal_eval(user_input)  # only for literal Python values",
        "exec": "Remove dynamic execution; use an explicit allow-listed operation.",
        "shell_true": "subprocess.run(['git', 'status'], shell=False, check=True)",
        "pickle": "Use json or a maintained, schema-validated serialization format.",
        "dangerous_dom": "element.textContent = userSuppliedText",
        "child_process_shell": "child_process.execFile('git', ['status'])",
        "hardcoded_secret": "api_key = os.environ['API_KEY']",
        "weak_crypto": "hashlib.sha256(data).digest()",
        "permissive_cors": "cors({ origin: 'https://trusted.example' })",
        "debug_true": "DEBUG = os.getenv('DEBUG', 'false').lower() == 'true'",
        "unsafe_file": "os.chmod(path, 0o600)",
        "ssrf": "validated_url = validate_and_resolve_server_url(user_url)\nresponse = httpx.get(validated_url)",
        "path_traversal": "safe_path = (base_dir / filename).resolve(); safe_path.relative_to(base_dir.resolve())",
        "broken_access_control": "Require the application authorization dependency before accessing the resource.",
        "idor": "Select the record with both id and the authenticated owner's id.",
        "auth_weakness": "Use a modern password hash such as Argon2id with a high work factor.",
        "session_weakness": "Set Secure=True, HttpOnly=True, SameSite='lax', and rotate the session ID after login.",
        "unsafe_upload": "Validate MIME type, extension allow-list, size, and store under a generated random name.",
        "information_exposure": "Log an internal reference and return a sanitized generic error.",
        "security_headers": "set CSP, HSTS, X-Content-Type-Options, Referrer-Policy and frame protection headers.",
        "security_misconfiguration": "Disable debug and permissive fallbacks in production configuration.",
    }
    return examples.get(rule)

RULES = tuple(RULE_METADATA)
SOURCE_VARIABLE = re.compile(
    r"^(?:user_input|untrusted(?:_input)?|request_data|request_body|payload|"
    r"user_id|username|user_name|search_term|query_param|form_data|command|cmd)$",
    re.IGNORECASE,
)
JS_UNTRUSTED_SOURCE = re.compile(
    r"(?:\breq(?:uest)?\s*\.\s*(?:body|query|params|headers|cookies)\b"
    r"|\brequest\s*\.\s*(?:GET|POST|args|form|json|query_params|path_params)\b"
    r"|\b(?:window\s*\.\s*)?location\s*\.\s*(?:search|hash)\b"
    r"|\binput\s*\.\s*value\b"
    r"|\b(?:event|message)\s*\.\s*data\b"
    r"|\bprocess\s*\.\s*argv\b"
    r"|\b(?:input|user[_$]?input|untrusted[_$]?(?:input)?|request[_$]?(?:data|body)|"
    r"payload|user[_$]?id|username|search[_$]?term|query[_$]?param|"
    r"form[_$]?data|command|cmd)\b)",
    re.IGNORECASE,
)


def normalized_finding_fingerprint(
    rule_id: str,
    file_path: str,
    line: int | None,
    evidence: str,
    column: int | None = None,
) -> str:
    normalized_path = "/".join(
        part for part in str(file_path).replace("\\", "/").split("/") if part not in {"", "."}
    ).casefold()
    normalized_evidence = re.sub(r"\s+", " ", str(evidence).strip()).casefold()
    normalized_evidence = re.sub(r"\b\d+\b", "#", normalized_evidence)
    digest = hashlib.sha256(
        f"{rule_id}|{normalized_path}|{line or 0}|{column or 0}|{normalized_evidence}".encode("utf-8")
    ).hexdigest()
    return digest


def calculate_security_posture(
    findings: list | None,
    coverage_fraction: float | None,
    resolved_count: int = 0,
) -> tuple[float | None, float, dict[str, float], str]:
    if findings is None or coverage_fraction is None:
        return None, 0.0, {}, "Repository posture unavailable: security assessment data or coverage is missing."
    coverage = max(0.0, min(1.0, float(coverage_fraction)))
    weights = {
        "critical": 10.0,
        "high": 7.0,
        "medium": 4.0,
        "low": 1.0,
        "informational": 0.0,
    }
    confidence_factors = {"high": 1.0, "confirmed": 1.0, "medium": 0.75, "low": 0.45}
    risk = 0.0
    severity_risk: dict[str, float] = {}
    for finding in findings:
        if hasattr(finding, "severity"):
            severity = str(finding.severity).casefold()
            confidence = str(finding.confidence).casefold()
        else:
            severity = str(finding.get("severity", "")).casefold()
            confidence = str(finding.get("confidence", "")).casefold()
        contribution = weights.get(severity, 0.0) * confidence_factors.get(confidence, 0.75)
        risk += contribution
        severity_risk[severity] = severity_risk.get(severity, 0.0) + contribution
    risk = max(0.0, risk - min(risk, max(0, resolved_count) * 0.25))
    posture = 10.0 * coverage * (1.0 / (1.0 + (risk / 25.0)))
    posture = round(max(0.0, min(10.0, posture)), 1)
    formula = (
        "RepoMind posture = 10 x coverage x (1 / (1 + aggregate risk / 25)); "
        "aggregate risk = sum(unique finding severity weight x confidence factor). "
        "Weights: critical 10, high 7, medium 4, low 1, informational 0; "
        "confidence factors: high/confirmed 1.00, medium 0.75, low 0.45."
    )
    return posture, risk, severity_risk, formula


def consolidate_recommendations(findings: list[SecurityFinding]) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    for finding in findings:
        key = str(finding.rule_id or finding.rule)
        if key not in grouped:
            grouped[key] = {
                "rule_id": key,
                "title": finding.rule_name or finding.title,
                "recommendation": finding.recommendation,
                "locations": [],
                "finding_count": 0,
            }
        location = finding.file
        if finding.line is not None:
            location += f":{finding.line}"
            if finding.line_end is not None and finding.line_end != finding.line:
                location += f"-{finding.line_end}"
        locations = grouped[key]["locations"]
        if location not in locations:
            locations.append(location)
        grouped[key]["finding_count"] = int(grouped[key]["finding_count"]) + 1
    return sorted(grouped.values(), key=lambda item: str(item["rule_id"]))


def normalize_security_presentation(
    security_payload: dict | None,
    coverage_payload: dict | None = None,
) -> dict:
    if not isinstance(security_payload, dict):
        return {
            "status": "unavailable",
            "findings": [],
            "total_findings": 0,
            "critical_count": 0,
            "high_count": 0,
            "medium_count": 0,
            "low_count": 0,
            "informational_count": 0,
            "security_risk_score": None,
            "unique_finding_count": 0,
            "assessment_coverage": None,
            "consolidated_recommendations": [],
            "summary": "Security assessment data is unavailable.",
        }

    presentation = dict(security_payload)
    raw_findings = security_payload.get("findings")
    raw_findings = raw_findings if isinstance(raw_findings, list) else []
    unique_by_fingerprint: dict[str, dict] = {}
    for finding in raw_findings:
        if not isinstance(finding, dict):
            continue
        fingerprint = str(finding.get("fingerprint") or "")
        if not fingerprint:
            rule_id = str(finding.get("rule_id") or finding.get("rule") or "")
            fingerprint = normalized_finding_fingerprint(
                rule_id,
                str(finding.get("file") or ""),
                finding.get("line") if isinstance(finding.get("line"), int) else None,
                str(finding.get("evidence") or ""),
                finding.get("column") if isinstance(finding.get("column"), int) else None,
            )
        finding_copy = dict(finding)
        finding_copy["fingerprint"] = fingerprint
        unique_by_fingerprint[fingerprint] = finding_copy

    unique_findings = list(unique_by_fingerprint.values())
    counts = {
        severity: sum(
            str(finding.get("severity", "")).casefold() == severity
            for finding in unique_findings
        )
        for severity in ("critical", "high", "medium", "low", "informational")
    }
    presentation["findings"] = unique_findings
    presentation["total_findings"] = len(unique_findings)
    presentation["critical_count"] = counts["critical"]
    presentation["high_count"] = counts["high"]
    presentation["medium_count"] = counts["medium"]
    presentation["low_count"] = counts["low"]
    presentation["informational_count"] = counts["informational"]
    presentation["unique_finding_count"] = len(unique_findings)

    assessment_coverage = security_payload.get("assessment_coverage")
    if isinstance(assessment_coverage, (int, float)):
        coverage_fraction = max(0.0, min(1.0, float(assessment_coverage)))
    elif isinstance(coverage_payload, dict):
        scanned = coverage_payload.get("files_security_scanned")
        eligible = coverage_payload.get("eligible_source_files")
        if not isinstance(scanned, int):
            scanned = security_payload.get("files_scanned")
        if isinstance(scanned, int) and isinstance(eligible, int) and eligible > 0:
            coverage_fraction = max(0.0, min(1.0, scanned / eligible))
        elif isinstance(scanned, int):
            coverage_fraction = max(0.0, min(1.0, scanned / max(1, scanned)))
        else:
            coverage_fraction = None
    else:
        coverage_fraction = None
    presentation["assessment_coverage"] = coverage_fraction

    if security_payload.get("status") == "unavailable" or not unique_findings and coverage_fraction is None:
        posture = None
        formula = str(
            security_payload.get("security_risk_formula")
            or "Repository posture unavailable: security assessment data or coverage is missing."
        )
    else:
        posture, _, _, formula = calculate_security_posture(
            unique_findings,
            coverage_fraction,
        )
    presentation["security_risk_score"] = posture
    if "security_risk_formula" not in presentation or not posture is None:
        presentation["security_risk_formula"] = formula if unique_findings or coverage_fraction is not None else (
            "Repository posture unavailable: security assessment data or coverage is missing."
        )

    grouped: dict[str, dict[str, object]] = {}
    for finding in unique_findings:
        rule_id = str(finding.get("rule_id") or finding.get("rule") or "")
        if rule_id not in grouped:
            grouped[rule_id] = {
                "rule_id": rule_id,
                "title": finding.get("rule_name") or finding.get("title") or rule_id,
                "recommendation": finding.get("recommendation") or "Review this security finding and apply the documented remediation.",
                "locations": [],
                "finding_count": 0,
            }
        location = str(finding.get("file") or "Unknown file")
        line = finding.get("line")
        if isinstance(line, int):
            location += f":{line}"
        if location not in grouped[rule_id]["locations"]:
            grouped[rule_id]["locations"].append(location)
        grouped[rule_id]["finding_count"] = int(grouped[rule_id]["finding_count"]) + 1
    presentation["consolidated_recommendations"] = sorted(
        grouped.values(),
        key=lambda item: str(item["rule_id"]),
    )
    return presentation


def _normalized_identifier(value: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _is_secret_name(value: str) -> bool:
    words = set(_normalized_identifier(value).split("_"))
    return bool(words & {"password", "passwd", "secret", "token"}) or (
        "api" in words and "key" in words
    ) or ("access" in words and "key" in words)


def _is_source_variable(value: str) -> bool:
    return bool(SOURCE_VARIABLE.match(_normalized_identifier(value)))


def _is_placeholder(value: str) -> bool:
    normalized = value.strip().lower()
    return (
        normalized in PLACEHOLDER_VALUES
        or normalized.startswith(("your_", "your-", "example_", "example-"))
        or normalized.startswith("${")
        or len(normalized) < 8
    )


def _redact_evidence(value: str) -> str:
    return re.sub(
        r"""(?ix)
        ((?:["']?(?:[a-z0-9_-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)[a-z0-9_-]*)["']?)
        \s*[:=]\s*)
        (["'])[^"']*\2
        """,
        r"\1\2[REDACTED]\2",
        value,
    )


_OSV_CACHE: dict[str, list[dict]] = {}


def _dependency_queries(source_files: list[SourceFile]) -> list[tuple[SourceFile, int, str, str, str]]:
    queries: list[tuple[SourceFile, int, str, str, str]] = []
    for source_file in source_files:
        path = source_file.path.casefold()
        if path.endswith("requirements.txt") or path.endswith(".in"):
            ecosystem = "PyPI"
            for index, line in enumerate(source_file.content.splitlines(), 1):
                match = re.match(r"\s*([A-Za-z0-9_.-]+)\s*(?:==|===)\s*([A-Za-z0-9_.!-]+)", line)
                if match:
                    queries.append((source_file, index, ecosystem, match.group(1), match.group(2)))
        elif path.endswith("package.json"):
            try:
                package = json.loads(source_file.content)
            except json.JSONDecodeError:
                continue
            dependencies = {
                **package.get("dependencies", {}),
                **package.get("devDependencies", {}),
            }
            for name, version in dependencies.items():
                cleaned = re.sub(r"^[~^<>=*\s]+", "", str(version))
                if cleaned and re.match(r"^\d", cleaned):
                    line = source_file.content.find(str(name))
                    line_number = source_file.content.count("\n", 0, max(line, 0)) + 1
                    queries.append((source_file, line_number, "npm", str(name), cleaned))
    return queries


def _query_osv(ecosystem: str, package: str, version: str) -> list[dict]:
    cache_key = f"{ecosystem}:{package}:{version}"
    if cache_key in _OSV_CACHE:
        return _OSV_CACHE[cache_key]
    try:
        response = httpx.post(
            "https://api.osv.dev/v1/query",
            json={"version": version, "package": {"name": package, "ecosystem": ecosystem}},
            timeout=4.0,
        )
        response.raise_for_status()
        vulns = response.json().get("vulns", [])
    except (httpx.HTTPError, json.JSONDecodeError, ValueError):
        vulns = []
    _OSV_CACHE[cache_key] = vulns
    return vulns


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _literal_string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _iter_python_assignments(node: ast.AST) -> Iterable[tuple[str, ast.AST]]:
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        value = node.value
        if value is None:
            return
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                yield target.id, value
            elif isinstance(target, (ast.Tuple, ast.List)):
                for item in target.elts:
                    if isinstance(item, ast.Name):
                        yield item.id, value


class SecurityAnalyzer:
    rules = RULES

    def analyze(self, source_files: list[SourceFile]) -> SecurityAnalysis:
        scan_started = time.monotonic()
        findings: list[SecurityFinding] = []
        seen: set[tuple[str, int, str, int | None, str]] = set()
        triggered: set[str] = set()
        skipped: dict[str, int] = {}
        parse_failed = 0

        def add(
            source_file: SourceFile,
            line: int,
            rule: str,
            severity: str,
            confidence: str,
            title: str,
            description: str,
            recommendation: str,
            impact: str,
            *,
            line_end: int | None = None,
            column: int | None = None,
            evidence: str | None = None,
            detection_method: str,
            cvss: dict[str, object] | None = None,
            advisory: dict[str, object] | None = None,
            untrusted_source: str | None = None,
            vulnerable_sink: str | None = None,
        ) -> None:
            source_lines = source_file.content.splitlines()
            end = max(line, line_end or line)
            actual_evidence = evidence
            if actual_evidence is None and 1 <= line <= len(source_lines):
                actual_evidence = "\n".join(source_lines[line - 1:min(end, line + 4)])
            actual_evidence = _redact_evidence((actual_evidence or "").strip())
            rule_id, cwe, owasp, _, category = RULE_METADATA[rule]
            fingerprint = normalized_finding_fingerprint(
                rule_id,
                source_file.path,
                line,
                actual_evidence,
                column,
            )
            dedup_key = (rule_id, source_file.path.replace("\\", "/").casefold(), line, column, fingerprint)
            if dedup_key in seen:
                return
            seen.add(dedup_key)
            catalog = RULE_CATALOG.get(rule_id, {})
            confidence_score = {"high": 90, "medium": 70, "low": 45}.get(confidence, 50)
            severity_points = {"critical": 10, "high": 8, "medium": 5, "low": 2, "informational": 1}.get(severity, 1)
            taint_bonus = 2.0 if "taint" in detection_method or "ast" in detection_method else 0.0
            evidence_bonus = 1.0 if actual_evidence else 0.0
            repo_risk = round(
                min(10.0, (severity_points * 0.55) + taint_bonus + evidence_bonus + (confidence_score / 100.0)),
                1,
            )
            status_label = "confirmed" if confidence == "high" and actual_evidence else "potential"
            if severity == "informational":
                status_label = "informational"
            findings.append(SecurityFinding(
                id=f"security-{fingerprint[:20]}",
                rule=rule,
                severity=severity,
                category=category,
                title=title,
                file=source_file.path,
                line=line,
                line_end=end,
                column=column,
                evidence=actual_evidence,
                evidence_status="extracted" if actual_evidence else "unavailable",
                description=description,
                impact=impact,
                recommendation=recommendation,
                confidence=confidence,
                rule_id=rule_id,
                cwe=cwe,
                owasp=catalog.get("owasp") or owasp,
                detection_method=detection_method,
                false_positive_cases=[
                    "Static analysis cannot establish every trust boundary; verify the data source and deployment context."
                ],
                rule_name=catalog.get("name"),
                rule_description=catalog.get("description"),
                rule_version="2025.1",
                asvs=catalog.get("asvs"),
                cwe_description=f"{cwe} mapping identifies the weakness category; exact exploitability must be verified.",
                owasp_name=catalog.get("owasp") or owasp,
                status_label=status_label,
                severity_rationale=f"{severity.title()} based on the rule's sink, attack reachability, and potential impact; not an official CVSS score.",
                confidence_score=confidence_score,
                confidence_rationale=f"{confidence.title()} confidence: extracted source evidence was available and the detector identified a matching sink; runtime reachability may remain unverified.",
                repo_risk_score=repo_risk,
                repo_risk_factors={
                    "severity": round(severity_points * 0.55, 2),
                    "taint_or_ast": taint_bonus,
                    "source_evidence": evidence_bonus,
                    "confidence": round(confidence_score / 100.0, 2),
                },
                corrected_code=_corrected_code_for_rule(rule),
                references=[
                    "https://owasp.org/Top10/",
                    "https://owasp.org/www-project-application-security-verification-standard/",
                    "https://cwe.mitre.org/",
                    catalog.get("reference"),
                ] if catalog.get("reference") else [
                    "https://owasp.org/Top10/",
                    "https://owasp.org/www-project-application-security-verification-standard/",
                    "https://cwe.mitre.org/",
                ],
                vulnerability_path=[
                    "Repository source",
                    actual_evidence.splitlines()[0][:160] if actual_evidence else "Evidence unavailable",
                    title,
                ],
                cvss=cvss,
                advisory=advisory,
                untrusted_source=untrusted_source,
                vulnerable_sink=vulnerable_sink,
                fingerprint=fingerprint,
                finding_group_id=f"{rule_id}:{source_file.path.replace(chr(92), '/').casefold()}",
            ))
            triggered.add(rule)

        def add_python(
            source_file: SourceFile,
            node: ast.AST,
            rule: str,
            severity: str,
            confidence: str,
            title: str,
            description: str,
            recommendation: str,
            impact: str,
            *,
            evidence: str | None = None,
            line: int | None = None,
            line_end: int | None = None,
            column: int | None = None,
            untrusted_source: str | None = None,
            vulnerable_sink: str | None = None,
        ) -> None:
            add(
                source_file,
                line or getattr(node, "lineno", 1),
                rule,
                severity,
                confidence,
                title,
                description,
                recommendation,
                impact,
                line_end=line_end or getattr(node, "end_lineno", None),
                column=column if column is not None else getattr(node, "col_offset", 0) + 1,
                evidence=evidence,
                detection_method="python_ast",
                untrusted_source=untrusted_source,
                vulnerable_sink=vulnerable_sink,
            )

        files_scanned = 0
        for source_file in source_files:
            language = source_file.language.lower()
            if language not in SUPPORTED_LANGUAGES:
                skipped[language] = skipped.get(language, 0) + 1
                continue
            files_scanned += 1
            if language == "python":
                try:
                    tree = ast.parse(source_file.content, filename=source_file.path)
                except SyntaxError:
                    parse_failed += 1
                    continue
                _PythonSecurityVisitor(source_file, add_python).visit(tree)
            else:
                self._analyze_javascript(source_file, add)

            combined = source_file.content.lower()
            web_framework = (
                "fastapi" in combined
                or "flask" in combined
                or "django" in combined
                or "express()" in combined
                or "from \"express\"" in combined
            )
            if web_framework:
                if "securityheadersmiddleware" in combined or "helmet" in combined or "csp" in combined:
                    continue
                header_markers = (
                    "content-security-policy",
                    "strict-transport-security",
                    "x-content-type-options",
                )
                missing_headers = [header for header in header_markers if header not in combined]
                if missing_headers:
                    line = next(
                        (
                            index
                            for index, source_line in enumerate(source_file.content.splitlines(), 1)
                            if "fastapi" in source_line.lower()
                            or "flask" in source_line.lower()
                            or "express" in source_line.lower()
                        ),
                        1,
                    )
                    add(
                        source_file,
                        line,
                        "security_headers",
                        "medium",
                        "medium",
                        "Potential missing security headers",
                        "A recognized web application context does not contain explicit configuration for "
                        + ", ".join(missing_headers[:3])
                        + "; framework defaults or middleware elsewhere may provide them.",
                        "Configure CSP, HSTS, X-Content-Type-Options and frame protection using application middleware or platform headers.",
                        "The response may permit script injection, MIME sniffing, downgrade, or framing behavior.",
                        evidence="\n".join(source_file.content.splitlines()[max(0, line - 1):line]),
                        detection_method="framework_context_scan",
                    )

        dependency_queries = _dependency_queries(source_files)
        for source_file, line, ecosystem, package, version in dependency_queries:
            for advisory in _query_osv(ecosystem, package, version):
                identifiers = [item for item in advisory.get("aliases", []) if item.startswith(("CVE-", "GHSA-"))]
                primary_id = identifiers[0] if identifiers else advisory.get("id", "OSV advisory")
                summary = advisory.get("summary") or advisory.get("details") or "Known vulnerable dependency"
                severity_text = str(advisory.get("database_specific", {}).get("severity", "medium")).lower()
                advisory_severity = severity_text if severity_text in {"critical", "high", "medium", "low"} else "medium"
                affected_ranges = [
                    affected.get("introduced", "")
                    for affected in advisory.get("affected", [])
                    if isinstance(affected, dict)
                ]
                fixed_versions: list[str] = []
                for affected in advisory.get("affected", []):
                    for range_item in affected.get("ranges", []) if isinstance(affected, dict) else []:
                        for event in range_item.get("events", []):
                            if "fixed" in event:
                                fixed_versions.append(event["fixed"])
                cvss_vectors = [
                    severity_item.get("score")
                    for severity_item in advisory.get("severity", [])
                    if isinstance(severity_item, dict)
                    and str(severity_item.get("type", "")).upper().startswith("CVSS")
                ]
                cvss = (
                    {
                        "score": None,
                        "version": "OSV CVSS vector",
                        "vector": cvss_vectors[0],
                    }
                    if cvss_vectors
                    else None
                )
                references = [
                    reference.get("url")
                    for reference in advisory.get("references", [])
                    if isinstance(reference, dict) and reference.get("url")
                ]
                evidence = "\n".join(source_file.content.splitlines()[max(0, line - 1):line])
                add(
                    source_file,
                    line,
                    "unsafe_dependency",
                    advisory_severity,
                    "high",
                    f"Known vulnerability in {package}",
                    f"{primary_id}: {summary}",
                    f"Upgrade {package} to a fixed version; first verified fixed versions: {', '.join(dict.fromkeys(fixed_versions)) or 'unknown'}.",
                    "The installed package version matched an advisory record and may expose the application to the vulnerability.",
                    evidence=evidence,
                    detection_method="osv_dependency_query",
                    cvss=cvss,
                    advisory={
                        "identifier": primary_id,
                        "osv_id": advisory.get("id"),
                        "package": package,
                        "ecosystem": ecosystem,
                        "installed_version": version,
                        "fixed_versions": fixed_versions,
                        "published": advisory.get("published"),
                        "modified": advisory.get("modified"),
                        "source": "OSV.dev",
                        "references": references,
                    },
                    vulnerable_sink=f"{ecosystem} package {package}",
                )

        counts = {
            severity: sum(finding.severity == severity for finding in findings)
            for severity in ("critical", "high", "medium", "low", "informational")
        }
        files_skipped = sum(skipped.values())
        status = "completed" if files_scanned else "no_eligible_files"
        summary = (
            "Static heuristic analysis; findings are indicators for review, not proof of exploitability or security."
        )
        coverage_denominator = files_scanned + files_skipped + parse_failed
        assessment_coverage = (
            round(files_scanned / coverage_denominator, 3)
            if coverage_denominator > 0
            else None
        )
        posture, aggregate_risk, risk_factors, posture_formula = calculate_security_posture(
            findings,
            assessment_coverage,
        )
        consolidated_recommendations = consolidate_recommendations(findings)
        return SecurityAnalysis(
            status=status,
            summary=summary,
            findings=findings,
            total_findings=len(findings),
            critical_count=counts["critical"],
            high_count=counts["high"],
            medium_count=counts["medium"],
            low_count=counts["low"],
            informational_count=counts["informational"],
            files_scanned=files_scanned,
            files_parse_failed=parse_failed,
            rules_applied=list(self.rules),
            rules_triggered=sorted(triggered),
            files_skipped=files_skipped,
            skipped_reasons=skipped,
            limitations=[
                "SQL input tracking is limited to recognizable sources and local assignments; interprocedural flows and framework-specific sources may not be detected.",
                "JavaScript and TypeScript checks use comment-aware lexical patterns, not a full language parser or taint analysis.",
                "Only Python, JavaScript, and TypeScript source files are supported by these rules; unsupported languages are skipped.",
                "Static source analysis does not verify runtime controls, deployment configuration, or whether a reported secret is still valid.",
            ],
            rule_catalog_version="repomind-security-rules-2025.1",
            security_risk_score=posture,
            security_risk_formula=posture_formula,
            security_risk_factors={**risk_factors, "aggregate_risk": round(aggregate_risk, 2)},
            unique_finding_count=len(findings),
            assessment_coverage=assessment_coverage,
            consolidated_recommendations=consolidated_recommendations,
            scan_duration_seconds=round(time.monotonic() - scan_started, 3),
        )

    def _analyze_javascript(
        self,
        source_file: SourceFile,
        add: Callable[..., None],
    ) -> None:
        content = _strip_js_comments(source_file.content)
        code = _mask_js_strings(content)
        assignment_pattern = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=")
        assignments = []
        for match in assignment_pattern.finditer(code):
            expression, expression_end = _extract_js_assignment_expression(content, match.end())
            assignments.append((match, match.group(1), expression, expression_end))
        tainted_variables: set[str] = set()
        for _, variable, expression, _ in assignments:
            if _js_value_may_be_untrusted(expression, tainted_variables):
                tainted_variables.add(variable)
            else:
                tainted_variables.discard(variable)

        def report(
            index: int,
            rule: str,
            severity: str,
            confidence: str,
            title: str,
            description: str,
            recommendation: str,
            impact: str,
            *,
            end_index: int | None = None,
            evidence: str | None = None,
        ) -> None:
            line = source_file.content.count("\n", 0, index) + 1
            line_end = source_file.content.count("\n", 0, end_index if end_index is not None else index) + 1
            line_start_offset = source_file.content.rfind("\n", 0, index) + 1
            column = index - line_start_offset + 1
            add(
                source_file,
                line,
                rule,
                severity,
                confidence,
                title,
                description,
                recommendation,
                impact,
                line_end=line_end,
                column=column,
                evidence=evidence,
                detection_method="javascript_lexical_heuristic",
            )

        network_sink = re.compile(r"\b(?:fetch|axios(?:\.(?:get|post|put|delete))?|http(?:s)?\.request)\s*\(")
        for match in network_sink.finditer(code):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            if args and _js_value_may_be_untrusted(args[0], tainted_variables):
                report(
                    match.start(), "ssrf", "high", "medium",
                    "Potential server-side request forgery",
                    "Caller-controlled data reaches a server-side outbound network sink.",
                    "Allow-list destinations and schemes, block private ranges, and validate redirects.",
                    "The server may make attacker-selected requests.",
                    end_index=end,
                )

        filesystem_sink = re.compile(r"\b(?:readFile|readFileSync|writeFile|writeFileSync|sendFile)\s*\(")
        for match in filesystem_sink.finditer(code):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            if args and _js_value_may_be_untrusted(args[0], tainted_variables):
                rule = "unsafe_upload" if re.search(r"\bupload\b|multer|formidable", content[:match.start()], re.I) else "path_traversal"
                report(
                    match.start(), rule, "high", "medium",
                    "Potential unsafe file operation" if rule == "unsafe_upload" else "Potential path traversal",
                    "Caller-controlled data reaches a filesystem operation.",
                    "Validate and canonicalize paths or uploaded names and enforce an approved base directory.",
                    "An attacker may access or overwrite unintended files.",
                    end_index=end,
                )

        for match in re.finditer(r"\b(?:setHeader|header)\s*\(\s*(['\"])([^'\"]+)\1\s*,", content, re.I):
            header = match.group(2).lower()
            if header in {"x-powered-by", "server"}:
                report(
                    match.start(), "security_misconfiguration", "low", "medium",
                    "Potential sensitive server header exposure",
                    "The response or framework exposes server implementation information.",
                    "Remove server banner and framework-version response headers.",
                    "Implementation details can assist targeted attacks.",
                )

        for match in re.finditer(r"\b(?:setCookie|cookie)\s*\(", content, re.I):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            config = " ".join(args)
            if not re.search(r"\b(?:secure|httpOnly)\s*[:=]\s*true\b", config, re.I):
                report(
                    match.start(), "session_weakness", "medium", "medium",
                    "Potential insecure session cookie",
                    "Cookie configuration does not show Secure and HttpOnly protections.",
                    "Set Secure=true and httpOnly=true, plus an appropriate SameSite policy.",
                    "The session cookie may be sent insecurely or exposed to scripts.",
                    end_index=end,
                )

        for match in re.finditer(r"\b(?:multer|formidable|upload)\b", content, re.I):
            if re.search(r"\.(?:originalname|name)\b", content[max(0, match.start()-200):match.end()+300], re.I):
                report(
                    match.start(), "unsafe_upload", "high", "medium",
                    "Potential unsafe upload filename handling",
                    "Upload metadata or a caller-controlled filename is used in file handling code.",
                    "Generate a server-side name and validate type, size and extension.",
                    "A malicious upload may overwrite files or execute unsafe content.",
                )

        for match in re.finditer(r"\b(?:console\.(?:log|debug)|logger\.(?:debug|info))\s*\(", content, re.I):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            if args and re.search(r"password|passwd|secret|token|authorization", args[0], re.I):
                report(
                    match.start(), "information_exposure", "medium", "high",
                    "Potential credential logging",
                    "A credential-like value appears to reach application logging.",
                    "Remove credentials and secrets from logs and emit a non-sensitive reference.",
                    "Secrets may be disclosed to log readers or log aggregation systems.",
                    end_index=end,
                )

        combined_lower = content.lower()
        if re.search(r"\b(?:express|fastify|koa)\b", combined_lower):
            if not re.search(r"(?:helmet|content-security-policy|strict-transport-security|x-content-type-options)", combined_lower):
                report(
                    0, "security_headers", "medium", "low",
                    "Potential missing security response headers",
                    "A web framework is present but no security-header middleware or equivalent header configuration was found.",
                    "Add Helmet or equivalent CSP, HSTS, MIME-sniffing and frame protection headers.",
                    "Browser protections may be missing or weaker than intended.",
                )

        for match in re.finditer(r"(?<![\w$.])eval\s*\(", code):
            args, end = _extract_js_call_arguments(content, match.end() - 1)
            if not args or re.match(r"""\s*(['"]).*\1\s*$""", args[0], re.DOTALL):
                continue
            tainted = _js_value_may_be_untrusted(args[0], tainted_variables)
            report(
                match.start(), "eval", "high" if tainted else "medium", "medium" if tainted else "low", "Dynamic eval execution",
                "The code calls the global eval function with dynamically supplied code.",
                "Avoid eval and use a constrained parser or explicit dispatch.",
                "If attacker-controlled text reaches this call, it can execute code in the application context.",
                end_index=end,
            )

        for match in re.finditer(r"\bnew\s+Function\s*\(", code):
            args, end = _extract_js_call_arguments(content, match.end() - 1)
            if not args or all(re.match(r"""\s*(['"]).*\1\s*$""", argument, re.DOTALL) for argument in args):
                continue
            tainted = _js_value_may_be_untrusted(args[-1], tainted_variables)
            report(
                match.start(), "new_function", "high" if tainted else "medium", "medium" if tainted else "low", "Dynamic Function construction",
                "The Function constructor compiles a string as executable JavaScript.",
                "Avoid dynamic function construction and use explicit, validated operations.",
                "If untrusted text reaches this constructor, it can execute code in the application context.",
                end_index=end,
            )

        for match in re.finditer(r"\b(?:innerHTML|outerHTML)\s*=", code):
            rhs_match = re.search(r"=\s*([^;\n]+)", content[match.end() - 1:])
            rhs = rhs_match.group(1).strip() if rhs_match else ""
            if not rhs or not _js_value_may_be_untrusted(rhs, tainted_variables):
                continue
            end_index = match.end() + (rhs_match.end() if rhs_match else 0)
            report(
                match.start(), "dangerous_dom", "high", "medium", "Potentially unsafe HTML assignment",
                "A value that may be untrusted is assigned to an HTML-parsing DOM property.",
                "Prefer textContent or sanitize untrusted HTML with a maintained allow-list sanitizer.",
                "Untrusted markup may execute script or alter the page in the user's origin.",
                end_index=end_index,
            )

        for match in re.finditer(r"\binsertAdjacentHTML\s*\(", code):
            args, end = _extract_js_call_arguments(content, match.end() - 1)
            if args and _js_value_may_be_untrusted(args[0], tainted_variables):
                report(
                    match.start(), "dangerous_dom", "high", "medium", "Potentially unsafe HTML insertion",
                    "A value that may be untrusted is passed to insertAdjacentHTML.",
                    "Prefer textContent or sanitize untrusted HTML with a maintained allow-list sanitizer.",
                    "Untrusted markup may execute script or alter the page in the user's origin.",
                    end_index=end,
                )

        for match in re.finditer(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=", code):
            name = match.group(1)
            literal = re.match(r"""\s*(['"])([^'"\n]{8,})\1""", content[match.end():])
            if literal and _is_secret_name(name) and not _is_placeholder(literal.group(2)):
                report(
                    match.start(), "hardcoded_secret", "high", "high", "Potential hardcoded secret",
                    "A credential-like JavaScript variable contains a non-placeholder string literal.",
                    "Move the credential to a secret manager or server-side environment and rotate exposed credentials.",
                    "A committed credential may be extracted and used to access the associated service.",
                    end_index=match.end() + literal.end(),
                )
        for match in re.finditer(
            r"""(?ix)(["']?[\w-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)[\w-]*["']?)\s*:\s*(['"])([^'"]{8,})\2""",
            content,
        ):
            key, value = match.group(1).strip("'\""), match.group(3)
            prefix = code[:match.start()].rstrip()
            quoted_key = match.group(1).startswith(("'", '"'))
            is_property_position = prefix.endswith(("{", ",")) if quoted_key else not code[match.start()].isspace()
            if is_property_position and _is_secret_name(key) and not _is_placeholder(value):
                report(
                    match.start(), "hardcoded_secret", "high", "high", "Potential hardcoded secret",
                    "A credential-like object property contains a non-placeholder string literal.",
                    "Move the credential to a secret manager or server-side environment and rotate exposed credentials.",
                    "A committed credential may be extracted and used to access the associated service.",
                    end_index=match.end(),
                )

        for match in re.finditer(r"\bDEBUG\s*=\s*true\b|\bdebug\s*:\s*true\b", code):
            report(
                match.start(), "debug_true", "medium", "medium", "Debug mode enabled",
                "A debug flag is explicitly enabled in source; the deployment environment is not known.",
                "Disable debug mode in production configuration.",
                "Production debug output can disclose internal details or enable unsafe diagnostic behavior.",
            )

        for match in re.finditer(r"\bcreateHash\s*\(", code, re.IGNORECASE):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            algorithm = re.match(r"""\s*(['"])(md5|sha1)\1\s*""", args[0], re.IGNORECASE) if args else None
            if not algorithm:
                continue
            report(
                match.start(), "weak_crypto", "medium", "low", "Potential weak hash primitive",
                "The code requests MD5 or SHA-1; the analyzer cannot determine whether this hash protects security-sensitive data.",
                "Use a modern authenticated hash or a purpose-built password hashing algorithm where security is required.",
                "Collision-prone hashes are unsuitable for integrity or security decisions; non-security checksums may be acceptable.",
                end_index=end,
            )

        for match in re.finditer(r"\b(?:cors|CORS)\s*\(\s*\{", code):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            config = args[0] if args else ""
            if re.search(r"\borigin\s*:\s*(['\"])\*\1", config, re.IGNORECASE):
                report(
                    match.start(), "permissive_cors", "medium", "medium", "Wildcard CORS origin",
                    "A CORS configuration explicitly allows every origin.",
                    "Restrict allowed origins to trusted applications and avoid credentialed wildcard access.",
                    "An overly broad cross-origin policy can expose responses to untrusted websites.",
                    end_index=end,
                )
        for match in re.finditer(r"\b(?:setHeader|header)\s*\(", code, re.IGNORECASE):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            if len(args) >= 2 and args[0].strip("'\"").lower() == "access-control-allow-origin" and args[1].strip("'\"") == "*":
                report(
                    match.start(), "permissive_cors", "medium", "medium", "Wildcard CORS response header",
                    "The response sets Access-Control-Allow-Origin to a wildcard.",
                    "Restrict allowed origins to trusted applications.",
                    "An overly broad cross-origin policy can expose responses to untrusted websites.",
                    end_index=end,
                )

        for match in re.finditer(r"\b(?:fs|filesystem)\s*\.\s*chmod(?:Sync)?\s*\(", code, re.IGNORECASE):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            if len(args) >= 2 and re.fullmatch(r"\s*(?:0o777|0o666|511|438)\s*", args[1]):
                report(
                    match.start(), "unsafe_file", "medium", "high", "Overly broad file permissions",
                    "A file permission call grants broad write access to group or other users.",
                    "Use the least-privilege mode required by the application.",
                    "Other local users or processes may modify sensitive files.",
                    end_index=end,
                )

        for match in re.finditer(r"\bchild_process\s*\.\s*(exec|execSync|spawn|spawnSync)\s*\(", code):
            args, end = _extract_js_call_arguments(content, match.end() - 1)
            if not args:
                continue
            command = args[0]
            uses_shell = bool(re.search(r"\bshell\s*:\s*true\b", ",".join(args[1:]), re.IGNORECASE))
            shell_api = match.group(1) in {"exec", "execSync"}
            if (shell_api or uses_shell) and _js_value_may_be_untrusted(command, tainted_variables):
                report(
                    match.start(), "child_process_shell", "high", "medium", "Potential command injection",
                    "A command value that may be untrusted reaches a shell-interpreting child-process API.",
                    "Avoid shell interpretation and pass validated arguments as an array.",
                    "Attacker-controlled shell syntax may execute unintended commands with the application's privileges.",
                    end_index=end,
                )

        sql_variables: dict[str, tuple[int, int, str]] = {}
        for match, variable, expression, expression_end in assignments:
            if _js_sql_is_unsafe(expression, sql_variables, tainted_variables):
                sql_variables[variable] = (match.start(), expression_end, expression)
            elif expression in sql_variables:
                sql_variables[variable] = sql_variables[expression]

        for match in re.finditer(r"\b(?:query|execute|raw)\s*\(", code, re.IGNORECASE):
            args, end = _extract_js_call_arguments(content, match.end() - 1)
            if not args:
                continue
            expression = args[0].strip()
            origin = sql_variables.get(expression)
            if origin is not None:
                start = origin[0]
                report(
                    start, "sql_concat", "high", "medium", "Potential SQL injection",
                    "Locally constructed SQL containing a user-controlled value reaches a query execution sink.",
                    "Use parameterized queries and pass untrusted values separately.",
                    "An attacker may alter the SQL statement and access or modify data outside the intended operation.",
                    end_index=end,
                )
            elif _js_sql_is_unsafe(expression, sql_variables, tainted_variables):
                report(
                    match.start(), "sql_concat", "high", "medium", "Potential SQL injection",
                    "SQL text is dynamically constructed with a value that may be user-controlled before execution.",
                    "Use parameterized queries and pass untrusted values separately.",
                    "An attacker may alter the SQL statement and access or modify data outside the intended operation.",
                    end_index=end,
                )

        network_call = re.compile(
            r"\b(?:fetch|axios\s*\.\s*(?:get|post|put|delete|request)|"
            r"requests?\s*\.\s*(?:get|post|put|delete|request)|"
            r"httpx\s*\.\s*(?:get|post|put|delete|request)|"
            r"(?:https?|urllib)\s*\.\s*(?:get|urlopen))\s*\(",
            re.IGNORECASE,
        )
        for match in network_call.finditer(code):
            args, end = _extract_js_call_arguments(content, content.find("(", match.start()))
            url_match = re.match(r"""\s*(['"])(https?://[^'"]+)\1""", args[0], re.IGNORECASE) if args else None
            if not url_match:
                continue
            url = url_match.group(2).lower()
            if url.startswith(("http://localhost", "http://127.0.0.1", "http://[::1]")):
                continue
            if url.startswith("http://"):
                report(
                    match.start(), "http_url", "low", "medium", "HTTP used for a network request",
                    "A recognized network client is given an external URL using unencrypted HTTP.",
                    "Use HTTPS for external network communication.",
                    "Network traffic may be observed or modified in transit.",
                    end_index=end,
                )


class _PythonSecurityVisitor(ast.NodeVisitor):
    def __init__(
        self,
        source_file: SourceFile,
        report: Callable[..., None],
        *,
        tainted_names: dict[str, str] | None = None,
        sql_names: dict[str, tuple[bool, bool, int, int, int]] | None = None,
    ) -> None:
        self.source_file = source_file
        self.report = report
        self.tainted_names = dict(tainted_names or {})
        self.sql_names = dict(sql_names or {})
        self.lines = source_file.content.splitlines()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function_scope(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function_scope(node)

    def _visit_function_scope(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        parameter_names = [
            argument.arg
            for argument in (
                list(node.args.posonlyargs)
                + list(node.args.args)
                + list(node.args.kwonlyargs)
            )
        ]
        tainted = {
            name: "medium"
            for name in parameter_names
            if _is_source_variable(name)
        }
        route_decorator = any(
            _dotted_name(decorator.func if isinstance(decorator, ast.Call) else decorator).lower().endswith(
                ("route", "get", "post", "put", "delete", "patch")
            )
            for decorator in node.decorator_list
        )
        auth_dependency = any(
            "auth" in argument.arg.lower() or "current_user" in argument.arg.lower()
            for argument in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        )
        mutating_sink = any(
            isinstance(statement, ast.Call)
            and _dotted_name(statement.func).lower().rsplit(".", 1)[-1]
            in {"delete", "update", "execute", "commit", "save"}
            for statement in ast.walk(node)
        )
        if route_decorator and mutating_sink and not auth_dependency:
            self.report(
                self.source_file, node, "broken_access_control", "high", "medium",
                "Potential missing authorization context",
                "A route with mutating operations has no recognizable authenticated-user or authorization parameter.",
                "Require a server-side authorization dependency or role check before the mutation.",
                "The operation may be reachable without the intended authorization context.",
                evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
            )
        visitor = _PythonSecurityVisitor(
            self.source_file,
            self.report,
            tainted_names=tainted,
        )
        for statement in node.body:
            visitor.visit(statement)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for statement in node.body:
            self.visit(statement)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        self._check_assignment_secret(node)
        self._update_assignments(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)
        self._check_assignment_secret(node)
        self._update_assignments(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.target, ast.Name) and self._taint_confidence(node.value):
            self.tainted_names[node.target.id] = self._taint_confidence(node.value)

    def visit_Call(self, node: ast.Call) -> None:
        call_name = _dotted_name(node.func)
        leaf = call_name.rsplit(".", 1)[-1]

        if leaf in {"set_cookie", "setcookie"}:
            cookie_keywords = {keyword.arg for keyword in node.keywords}
            if "secure" not in cookie_keywords or "httponly" not in cookie_keywords:
                self.report(
                    self.source_file, node, "session_weakness", "medium", "high",
                    "Potential insecure session cookie",
                    "A cookie is set without one or more of Secure or HttpOnly options.",
                    "Set Secure=True, HttpOnly=True and an appropriate SameSite policy.",
                    "The cookie may be exposed through script or insecure transport.",
                    evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                )

        if leaf in {"save", "save_as", "write", "savefile"} and node.args:
            taint = self._taint_confidence(node.args[0])
            if taint:
                self.report(
                    self.source_file, node, "unsafe_upload", "high", taint,
                    "Potential unsafe file upload",
                    "Caller-controlled or uploaded content reaches a file persistence operation.",
                    "Validate size and type, reject dangerous names, and store under a generated name outside executable directories.",
                    "The upload may enable executable content or overwrite an unintended file.",
                    evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                    untrusted_source="uploaded or caller-controlled file",
                    vulnerable_sink=call_name,
                )

        if leaf in {"print", "log", "debug", "info", "exception", "error"}:
            if any(_is_python_input_source(arg) or any(_is_secret_name(name.id) for name in ast.walk(arg) if isinstance(name, ast.Name)) for arg in node.args):
                self.report(
                    self.source_file, node, "information_exposure", "medium", "medium",
                    "Potential sensitive information exposure",
                    "Request-controlled or credential-like values may be passed to logging or output.",
                    "Log sanitized identifiers and avoid credentials, secrets, tokens, and raw stack data.",
                    "Sensitive application data may be disclosed to logs or users.",
                    evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                )

        if node.args:
            first_arg = node.args[0]
            taint = self._taint_confidence(first_arg)
            if taint and leaf in {"get", "post", "put", "delete", "request", "urlopen", "get_object"}:
                if leaf in {"get", "post", "put", "delete", "request", "urlopen"}:
                    self.report(
                        self.source_file, node, "ssrf", "high", taint,
                        "Potential server-side request forgery",
                        "Caller-controlled data reaches a server-side outbound network request.",
                        "Allow-list destination hosts and schemes, resolve DNS, block private/link-local ranges, and validate redirects.",
                        "The server may make attacker-selected internal or external requests.",
                        evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                        untrusted_source="request-controlled value",
                        vulnerable_sink=call_name,
                    )

            if taint and leaf in {"open", "send_file", "send_from_directory", "get_file", "read_text", "read_bytes"}:
                self.report(
                    self.source_file, node, "path_traversal", "high", taint,
                    "Potential path traversal",
                    "Caller-controlled data reaches a filesystem path operation.",
                    "Resolve the path, enforce it remains below an approved base directory, and reject traversal segments.",
                    "An attacker may read or write files outside the intended directory.",
                    evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                    untrusted_source="request-controlled value",
                    vulnerable_sink=call_name,
                )

            if taint and leaf in {"get", "find", "filter", "find_one", "execute", "raw"}:
                names = ", ".join(item.id for item in ast.walk(first_arg) if isinstance(item, ast.Name))
                if re.search(r"\b(id|user|account|document|order|record)\b", names, re.IGNORECASE):
                    self.report(
                        self.source_file, node, "idor", "high", taint,
                        "Potential insecure direct object reference",
                        "A caller-controlled identifier reaches a record or object lookup.",
                        "Authorize the authenticated principal against the record owner or required role before returning or modifying it.",
                        "One user may access or modify another user's object.",
                        evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                        untrusted_source="caller-controlled object identifier",
                        vulnerable_sink=call_name,
                    )

        if leaf == "filter":
            for keyword in node.keywords:
                taint = self._taint_confidence(keyword.value)
                if taint and keyword.arg and re.search(r"\b(id|user_id|account_id|record_id)\b", keyword.arg, re.I):
                    self.report(
                        self.source_file, node, "idor", "high", taint,
                        "Potential insecure direct object reference",
                        "A caller-controlled identifier is used in a record lookup.",
                        "Authorize the authenticated principal against the record owner or required role.",
                        "One user may access or modify another user's object.",
                        evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                        untrusted_source="caller-controlled object identifier",
                        vulnerable_sink=call_name,
                    )

        if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"} and node.args:
            code_arg = node.args[0]
            if not isinstance(code_arg, ast.Constant) or not isinstance(code_arg.value, str):
                rule = node.func.id
                taint = self._taint_confidence(code_arg)
                self.report(
                    self.source_file, node, rule, "high" if taint else "medium", taint or "low",
                    "Dynamic eval execution" if rule == "eval" else "Dynamic exec execution",
                    f"The built-in {rule} function executes dynamically supplied code; the source's trust boundary is not established.",
                    "Avoid dynamic code execution and use a constrained parser or explicit dispatch.",
                    "If attacker-controlled text reaches this call, it can execute code in the application context.",
                )

        if leaf in {"run", "Popen", "call", "check_call", "check_output"} and any(
            keyword.arg == "shell"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in node.keywords
        ):
            command = node.args[0] if node.args else None
            if command is not None and self._taint_confidence(command):
                self.report(
                    self.source_file, node, "shell_true", "high", self._taint_confidence(command),
                    "Potential shell command injection",
                    "A value that may be untrusted reaches a subprocess call with shell interpretation enabled.",
                    "Avoid shell=True and pass validated arguments as a list.",
                    "Attacker-controlled shell syntax may execute commands with the application's privileges.",
                )

        if any(
            keyword.arg == "debug"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in node.keywords
        ):
            self.report(
                self.source_file, node, "debug_true", "medium", "medium", "Debug mode enabled",
                "A debug option is explicitly enabled in source; the deployment environment is not known.",
                "Disable debug mode in production configuration.",
                "Production debug output can disclose internal details or enable unsafe diagnostic behavior.",
            )

        if leaf in {"load", "loads"} and call_name.split(".")[0] in {"pickle", "cPickle"}:
            self.report(
                self.source_file, node, "pickle", "high", "medium", "Unsafe deserialization",
                "Pickle deserialization can execute code when the serialized data is untrusted.",
                "Use a safe data format and validate untrusted input.",
                "Malicious serialized data may execute code during deserialization.",
            )
        if leaf == "load" and call_name.startswith("yaml.") and not any(
            keyword.arg == "Loader"
            and _dotted_name(keyword.value).split(".")[-1] in {"SafeLoader", "CSafeLoader"}
            for keyword in node.keywords
        ):
            self.report(
                self.source_file, node, "pickle", "high", "medium", "Potential unsafe YAML deserialization",
                "yaml.load is used without an explicit safe loader.",
                "Use yaml.safe_load or an explicit SafeLoader.",
                "Unsafe YAML constructors may instantiate attacker-controlled objects.",
            )

        if leaf in {"md5", "sha1"} and (
            call_name.startswith("hashlib.")
            or call_name in {"MD5.new", "SHA1.new"}
        ):
            self.report(
                self.source_file, node, "weak_crypto", "medium", "low", "Potential weak hash primitive",
                f"{leaf.upper()} is collision-prone; the analyzer cannot determine whether it protects security-sensitive data.",
                "Use a modern authenticated hash or a purpose-built password hashing algorithm where security is required.",
                "Collision-prone hashes are unsuitable for security decisions; non-security checksums may be acceptable.",
            )
        if leaf == "new" and call_name.startswith("hashlib.") and node.args:
            algorithm = _literal_string(node.args[0])
            if algorithm and algorithm.lower() in {"md5", "sha1"}:
                self.report(
                    self.source_file, node, "weak_crypto", "medium", "low", "Potential weak hash primitive",
                    f"{algorithm.upper()} is collision-prone; the analyzer cannot determine whether it protects security-sensitive data.",
                    "Use a modern authenticated hash or a purpose-built password hashing algorithm where security is required.",
                    "Collision-prone hashes are unsuitable for security decisions; non-security checksums may be acceptable.",
                )

        if leaf in {"chmod", "fchmod"} and len(node.args) >= 2:
            mode = node.args[1]
            if isinstance(mode, ast.Constant) and isinstance(mode.value, int) and mode.value & 0o022:
                self.report(
                    self.source_file, node, "unsafe_file", "medium", "high", "Overly broad file permissions",
                    "A file permission call grants write access to group or other users.",
                    "Use the least-privilege mode required by the application.",
                    "Other local users or processes may modify files written with this mode.",
                )

        if leaf in {"execute", "executemany", "raw", "query"} and node.args:
            self._check_sql_sink(node)

        if call_name.split(".")[-1] in {"get", "post", "put", "delete", "request", "urlopen"} and node.args:
            url = _literal_string(node.args[0])
            if url and url.lower().startswith("http://") and not url.lower().startswith(
                ("http://localhost", "http://127.0.0.1", "http://[::1]")
            ):
                if any(part in call_name.lower() for part in ("requests.", "httpx.", "urllib.", "urlopen")):
                    self.report(
                        self.source_file, node, "http_url", "low", "medium", "HTTP used for a network request",
                        "A recognized network client is given an external URL using unencrypted HTTP.",
                        "Use HTTPS for external network communication.",
                        "Network traffic may be observed or modified in transit.",
                    )

        if leaf.lower() in {"cors", "corsmiddleware"} or any(
            keyword.arg == "allow_origins" for keyword in node.keywords
        ):
            wildcard = any(
                _contains_wildcard(argument)
                for argument in node.args
            ) or any(
                keyword.arg in {"origins", "allow_origins", "origin"}
                and _contains_wildcard(keyword.value)
                for keyword in node.keywords
            )
            if wildcard:
                self.report(
                    self.source_file, node, "permissive_cors", "medium", "medium", "Wildcard CORS origin",
                    "A CORS configuration explicitly allows every origin.",
                    "Restrict allowed origins to trusted applications.",
                    "An overly broad cross-origin policy can expose responses to untrusted websites.",
                )

        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        self.generic_visit(node)

    def _check_assignment_secret(self, node: ast.Assign | ast.AnnAssign) -> None:
        value = node.value
        if value is None:
            return
        names = [
            name for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            for name in _assignment_target_names(target)
        ]
        if any("password" in name.lower() for name in names) and isinstance(value, ast.Call):
            weak_hash = any(
                isinstance(item, ast.Call)
                and _dotted_name(item.func).lower().rsplit(".", 1)[-1] in {"md5", "sha1"}
                for item in ast.walk(value)
            )
            if weak_hash:
                self.report(
                    self.source_file, node, "auth_weakness", "high", "medium",
                    "Potential weak password hashing",
                    "A password-related value appears to use a fast or collision-prone hash.",
                    "Use Argon2id or a similarly purpose-built adaptive password hashing algorithm.",
                    "Passwords protected by weak hashes may be recovered through offline cracking.",
                    evidence=_source_lines(self.lines, node.lineno, node.end_lineno or node.lineno),
                )
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            candidates = names
            if not any(_is_secret_name(name) for name in candidates) or _is_placeholder(value.value):
                return
            self.report(
                self.source_file, node, "hardcoded_secret", "high", "high", "Potential hardcoded secret",
                "A credential-like assignment contains a non-placeholder string literal.",
                "Move the credential to a secret manager or server-side environment and rotate exposed credentials.",
                "A committed credential may be extracted and used to access the associated service.",
            )
        if isinstance(value, ast.Dict):
            for key, item in zip(value.keys, value.values):
                key_value = _literal_string(key) if key is not None else None
                secret_value = _literal_string(item)
                if (
                    key_value
                    and secret_value
                    and _is_secret_name(key_value)
                    and not _is_placeholder(secret_value)
                ):
                    self.report(
                        self.source_file, node, "hardcoded_secret", "high", "high", "Potential hardcoded secret",
                        "A credential-like object property contains a non-placeholder string literal.",
                        "Move the credential to a secret manager or server-side environment and rotate exposed credentials.",
                        "A committed credential may be extracted and used to access the associated service.",
                    )

        debug_assignment = (
            isinstance(value, ast.Constant)
            and value.value is True
            and any(name.lower() == "debug" for name in names)
        )
        if debug_assignment:
            self.report(
                self.source_file, node, "debug_true", "medium", "medium", "Debug mode enabled",
                "A debug flag is explicitly enabled in source; the deployment environment is not known.",
                "Disable debug mode in production configuration.",
                "Production debug output can disclose internal details or enable unsafe diagnostic behavior.",
            )

    def _update_assignments(self, node: ast.Assign | ast.AnnAssign) -> None:
        value = node.value
        if value is None:
            return
        taint = self._taint_confidence(value)
        has_sql = self._contains_sql(value)
        unsafe_sql = has_sql and bool(taint)
        for name, _ in _iter_python_assignments(node):
            if taint:
                self.tainted_names[name] = taint
            else:
                self.tainted_names.pop(name, None)
            if has_sql or name in self.sql_names:
                start = getattr(value, "lineno", getattr(node, "lineno", 1))
                end = getattr(value, "end_lineno", getattr(node, "end_lineno", start))
                column = getattr(value, "col_offset", 0) + 1
                self.sql_names[name] = (
                    has_sql or self.sql_names.get(name, (False, False, start, end, column))[0],
                    unsafe_sql or self.sql_names.get(name, (False, False, start, end, column))[1],
                    self.sql_names.get(name, (False, False, start, end, column))[2] if not has_sql else start,
                    max(end, self.sql_names.get(name, (False, False, start, end, column))[3]),
                    column,
                )

    def _check_sql_sink(self, node: ast.Call) -> None:
        query = node.args[0]
        has_sql = self._contains_sql(query)
        unsafe = has_sql and bool(self._taint_confidence(query))
        origin_line = getattr(query, "lineno", node.lineno)
        origin_end = getattr(query, "end_lineno", node.end_lineno or node.lineno)
        column = getattr(query, "col_offset", node.col_offset) + 1
        if isinstance(query, ast.Name) and query.id in self.sql_names:
            sql, is_unsafe, start, end, sql_column = self.sql_names[query.id]
            has_sql = has_sql or sql
            unsafe = unsafe or is_unsafe
            if is_unsafe:
                origin_line, origin_end, column = start, end, sql_column
        if not (has_sql and unsafe):
            return
        confidence = self._taint_confidence(query) or "medium"
        evidence = _source_lines(self.lines, origin_line, max(origin_end, node.end_lineno or node.lineno))
        self.report(
            self.source_file,
            node,
            "sql_concat",
            "high",
            confidence,
            "Potential SQL injection",
            "Locally constructed SQL containing a value identified as user-controlled reaches a SQL execution sink.",
            "Use parameterized queries and pass untrusted values separately.",
            "An attacker may alter the SQL statement and access or modify data outside the intended operation.",
            evidence=evidence,
            line=origin_line,
            line_end=max(origin_end, node.end_lineno or node.lineno),
            column=column,
        )

    def _contains_sql(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in self.sql_names:
            return self.sql_names[node.id][0]
        return any(
            isinstance(item, ast.Constant)
            and isinstance(item.value, str)
            and SQL_PATTERN.search(item.value)
            for item in ast.walk(node)
        )

    def _taint_confidence(self, node: ast.AST) -> str:
        confidences = [
            self.tainted_names[item.id]
            for item in ast.walk(node)
            if isinstance(item, ast.Name) and item.id in self.tainted_names
        ]
        if _is_python_input_source(node):
            confidences.append("high")
        for item in ast.walk(node):
            if isinstance(item, ast.Name) and _is_source_variable(item.id):
                confidences.append("medium")
        if "high" in confidences:
            return "high"
        if "medium" in confidences:
            return "medium"
        return "low" if confidences else ""


def _assignment_target_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [name for item in node.elts for name in _assignment_target_names(item)]
    return []


def _source_lines(lines: list[str], start: int, end: int) -> str:
    if not lines or start < 1 or start > len(lines):
        return ""
    bounded_end = min(max(start, end), min(len(lines), start + 5))
    return "\n".join(lines[start - 1:bounded_end])


def _is_python_input_source(node: ast.AST) -> bool:
    if isinstance(node, ast.Call) and _dotted_name(node.func).split(".")[-1] == "input":
        return True
    for item in ast.walk(node):
        dotted = _dotted_name(item)
        if re.search(
            r"(?:^|\.)(?:request\.(?:args|form|json|data|GET|POST|query_params|path_params)|"
            r"(?:args|GET|POST|query_params|path_params))$",
            dotted,
            re.IGNORECASE,
        ):
            return True
        if isinstance(item, ast.Attribute) and item.attr in {"argv"}:
            if "sys" in _dotted_name(item):
                return True
    return False


def _contains_wildcard(node: ast.AST) -> bool:
    return any(
        isinstance(item, ast.Constant) and item.value == "*"
        for item in ast.walk(node)
    )


def _strip_js_comments(source: str) -> str:
    output = list(source)
    index = 0
    quote: str | None = None
    escaped = False
    while index < len(source):
        char = source[index]
        next_char = source[index + 1] if index + 1 < len(source) else ""
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
            index += 1
            continue
        if char == "/" and next_char == "/":
            while index < len(source) and source[index] != "\n":
                output[index] = " "
                index += 1
            continue
        if char == "/" and next_char == "*":
            output[index] = output[index + 1] = " "
            index += 2
            while index < len(source):
                if source[index] == "*" and index + 1 < len(source) and source[index + 1] == "/":
                    output[index] = output[index + 1] = " "
                    index += 2
                    break
                if source[index] != "\n":
                    output[index] = " "
                index += 1
            continue
        index += 1
    return "".join(output)


def _mask_js_strings(source: str) -> str:
    output = list(source)
    index = 0
    quote: str | None = None
    escaped = False
    while index < len(source):
        char = source[index]
        if quote:
            if char != "\n":
                output[index] = " "
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
            output[index] = " "
        index += 1
    return "".join(output)


def _extract_js_call_arguments(source: str, open_paren: int) -> tuple[list[str], int]:
    if open_paren < 0 or open_paren >= len(source) or source[open_paren] != "(":
        return [], open_paren
    arguments: list[str] = []
    start = open_paren + 1
    paren_depth = bracket_depth = brace_depth = 0
    quote: str | None = None
    escaped = False
    index = start
    while index < len(source):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
        elif char == "(":
            paren_depth += 1
        elif char == ")":
            if paren_depth == 0 and bracket_depth == 0 and brace_depth == 0:
                tail = source[start:index].strip()
                if tail:
                    arguments.append(tail)
                return arguments, index + 1
            paren_depth = max(0, paren_depth - 1)
        elif char == "[":
            bracket_depth += 1
        elif char == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth = max(0, brace_depth - 1)
        elif char == "," and paren_depth == bracket_depth == brace_depth == 0:
            arguments.append(source[start:index].strip())
            start = index + 1
        index += 1
    return arguments, len(source)


def _extract_js_assignment_expression(source: str, start: int) -> tuple[str, int]:
    index = start
    while index < len(source) and source[index] in " \t":
        index += 1
    expression_start = index
    paren_depth = bracket_depth = brace_depth = 0
    quote: str | None = None
    escaped = False
    while index < len(source):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in {"'", '"', "`"}:
            quote = char
        elif char == "(":
            paren_depth += 1
        elif char == ")":
            paren_depth = max(0, paren_depth - 1)
        elif char == "[":
            bracket_depth += 1
        elif char == "]":
            bracket_depth = max(0, bracket_depth - 1)
        elif char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth = max(0, brace_depth - 1)
        elif char == ";" and paren_depth == bracket_depth == brace_depth == 0:
            return source[expression_start:index].strip(), index + 1
        elif char == "\n" and paren_depth == bracket_depth == brace_depth == 0:
            return source[expression_start:index].strip(), index
        index += 1
    return source[expression_start:index].strip(), index


def _js_value_may_be_untrusted(
    value: str,
    tainted_variables: set[str] | None = None,
) -> bool:
    value = value.strip()
    if value.startswith(("'", '"')) and value.endswith(("'", '"')):
        return False
    return bool(JS_UNTRUSTED_SOURCE.search(value)) or any(
        re.search(rf"\b{re.escape(name)}\b", value)
        for name in tainted_variables or set()
    )


def _js_sql_is_unsafe(
    expression: str,
    sql_variables: dict[str, tuple[int, int, str]],
    tainted_variables: set[str] | None = None,
) -> bool:
    sql_present = bool(SQL_PATTERN.search(expression)) or any(
        name in sql_variables and re.search(rf"\b{re.escape(name)}\b", expression)
        for name in sql_variables
    )
    return (
        sql_present
        and _js_value_may_be_untrusted(expression, tainted_variables)
        and (
            "+" in expression
            or bool(re.search(r"`[^`]*\$\{", expression, re.DOTALL))
            or ".concat(" in expression
        )
    )

import ast
import hashlib
import re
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
        ) -> None:
            source_lines = source_file.content.splitlines()
            end = max(line, line_end or line)
            actual_evidence = evidence
            if actual_evidence is None and 1 <= line <= len(source_lines):
                actual_evidence = "\n".join(source_lines[line - 1:min(end, line + 4)])
            actual_evidence = _redact_evidence((actual_evidence or "").strip())
            dedup_key = (
                source_file.path,
                line,
                rule,
                column,
                actual_evidence,
            )
            if dedup_key in seen:
                return
            seen.add(dedup_key)

            rule_id, cwe, owasp, _, category = RULE_METADATA[rule]
            finding_digest = hashlib.sha256(
                f"{rule}:{source_file.path}:{line}:{end}:{column}:{actual_evidence}".encode()
            ).hexdigest()[:20]
            findings.append(SecurityFinding(
                id=f"security-{finding_digest}",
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
                owasp=owasp,
                detection_method=detection_method,
                false_positive_cases=[
                    "Static analysis cannot establish every trust boundary; verify the data source and deployment context."
                ],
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

        counts = {
            severity: sum(finding.severity == severity for finding in findings)
            for severity in ("critical", "high", "medium", "low", "informational")
        }
        files_skipped = sum(skipped.values())
        status = "completed" if files_scanned else "no_eligible_files"
        summary = (
            "Static heuristic analysis; findings are indicators for review, not proof of exploitability or security."
        )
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

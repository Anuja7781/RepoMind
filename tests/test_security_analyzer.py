from app.schemas import SourceFile
from app.services.security_analyzer import (
    SecurityAnalyzer,
    calculate_security_posture,
    normalized_finding_fingerprint,
    normalize_security_presentation,
)


def test_python_rules_report_evidence_backed_findings_once_per_rule_line():
    source = SourceFile(
        path="unsafe.py",
        language="python",
        content=(
            "eval(user_input)\n"
            "exec(user_input)\n"
            "subprocess.run(command, shell=True)\n"
            "password = 'secret-value'\n"
            "pickle.loads(data)\n"
            "DEBUG = True\n"
            "hashlib.md5(value)\n"
            "query = 'SELECT * FROM users WHERE id=' + user_id\n"
            "cursor.execute(query)\n"
            "requests.get('http://example.com')\n"
        ),
    )

    result = SecurityAnalyzer().analyze([source])
    rules = {finding.rule for finding in result.findings}

    assert {"eval", "exec", "shell_true", "hardcoded_secret", "pickle", "debug_true", "weak_crypto", "sql_concat", "http_url"} <= rules
    assert all(finding.file == "unsafe.py" and finding.line and finding.evidence for finding in result.findings)
    assert len({(finding.file, finding.line, finding.rule) for finding in result.findings}) == len(result.findings)
    assert result.files_scanned == 1
    assert result.status == "completed"


def test_javascript_rules_and_unsupported_files_are_traced():
    javascript = SourceFile(
        path="unsafe.ts",
        language="typescript",
        content=(
            "eval(input)\n"
            "const fn = new Function(code)\n"
            "element.innerHTML = req.body.content\n"
            "child_process.exec(command)\n"
            "fetch('http://example.com')\n"
            "cors({ origin: '*' });\n"
        ),
    )
    stylesheet = SourceFile(path="styles.css", language="css", content="body {}\n")

    result = SecurityAnalyzer().analyze([javascript, stylesheet])
    rules = {finding.rule for finding in result.findings}

    assert {"eval", "new_function", "dangerous_dom", "child_process_shell", "http_url", "permissive_cors"} <= rules
    assert result.files_scanned == 1
    assert result.files_skipped == 1
    assert result.skipped_reasons == {"css": 1}


def test_safe_source_has_no_findings():
    result = SecurityAnalyzer().analyze([
        SourceFile(path="safe.py", language="python", content="def add(left, right):\n    return left + right\n")
    ])

    assert result.status == "completed"
    assert result.total_findings == 0
    assert result.findings == []


def test_duplicate_eval_at_different_call_sites_remains_distinct():
    source = SourceFile(
        path="unsafe.py",
        language="python",
        content="eval(first)\neval(second)\n",
    )
    result = SecurityAnalyzer().analyze([source])
    eval_findings = [finding for finding in result.findings if finding.rule == "eval"]
    assert len(eval_findings) == 2
    assert len({finding.id for finding in eval_findings}) == 2
    assert {finding.line for finding in eval_findings} == {1, 2}


def test_pytorch_model_eval_is_not_dynamic_code_execution():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="model.py",
            language="python",
            content="model.eval()\nmodel.train()\n",
        )
    ])
    assert not any(finding.rule in {"eval", "exec"} for finding in result.findings)


def test_builtin_eval_and_exec_remain_detectable():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="dynamic.py",
            language="python",
            content="eval(user_input)\nexec(user_input)\n",
        )
    ])
    rules = {finding.rule for finding in result.findings}
    assert "eval" in rules
    assert "exec" in rules


def test_attribute_named_eval_is_not_builtin_eval():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="attribute.py",
            language="python",
            content="service.eval(value)\nobj.execute(code)\n",
        )
    ])
    assert not any(finding.rule in {"eval", "exec"} for finding in result.findings)


def test_sql_rule_does_not_flag_arithmetic_or_counter_operations():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="signal_processor.py",
            language="python",
            content=(
                "score = mag_selected * (1.0 + 0.25 * harmonic_score)\n"
                "self._num_updates += 1\n"
            ),
        )
    ])
    assert not any(finding.rule == "sql_concat" for finding in result.findings)


def test_parameterized_sql_is_not_reported_as_concatenation():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="database.py",
            language="python",
            content=(
                "query = 'SELECT * FROM users WHERE id = %s'\n"
                "cursor.execute(query, (user_id,))\n"
            ),
        )
    ])
    assert not any(finding.rule == "sql_concat" for finding in result.findings)


def test_direct_sql_concatenation_remains_detectable():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="database.py",
            language="python",
            content=(
                "query = 'SELECT * FROM users WHERE id=' + user_id\n"
                "cursor.execute(query)\n"
            ),
        )
    ])
    assert any(finding.rule == "sql_concat" for finding in result.findings)


def test_user_controlled_sql_variable_reaching_execute_is_detectable():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="database.py",
            language="python",
            content=(
                "query = 'DELETE FROM users WHERE name=' + request.args['name']\n"
                "cursor.execute(query)\n"
            ),
        )
    ])
    assert any(finding.rule == "sql_concat" for finding in result.findings)


def _analyze(content: str, language: str = "python"):
    return SecurityAnalyzer().analyze([
        SourceFile(path=f"fixture.{ 'py' if language == 'python' else 'ts' }", language=language, content=content)
    ])


def test_sql_taint_follows_multiline_fstring_and_percent_formatting_to_sink():
    source = SourceFile(
        path="database.py",
        language="python",
        content=(
            "user_input = request.args['name']\n"
            "query = (\n"
            "    f'SELECT * FROM users WHERE name={user_input}'\n"
            ")\n"
            "cursor.execute(\n"
            "    query\n"
            ")\n"
            "other_query = 'DELETE FROM users WHERE id=%s' % request.args['id']\n"
            "cursor.execute(other_query)\n"
        ),
    )
    result = SecurityAnalyzer().analyze([source])
    findings = [finding for finding in result.findings if finding.rule == "sql_concat"]

    assert len(findings) == 2
    assert {finding.line for finding in findings} == {3, 8}
    assert all(finding.line_end >= finding.line for finding in findings)
    assert all("request.args" in finding.evidence or "user_input" in finding.evidence for finding in findings)
    assert all(finding.detection_method == "python_ast" for finding in findings)


def test_sql_parameterization_arithmetic_and_unrelated_concatenation_are_not_findings():
    result = _analyze(
        "cursor.execute('SELECT * FROM users WHERE id=%s', (request.args['id'],))\n"
        "score = left + right\n"
        "counter += 1\n"
        "message = prefix + suffix\n"
        "model.eval()\n"
    )
    assert not any(finding.rule == "sql_concat" for finding in result.findings)
    assert not any(finding.rule in {"eval", "exec"} for finding in result.findings)


def test_sql_constant_construction_without_untrusted_input_or_execution_is_not_reported():
    result = _analyze(
        "query = 'SELECT * FROM users' + ' ORDER BY created_at'\n"
        "cursor.execute('SELECT * FROM users')\n"
    )
    assert not any(finding.rule == "sql_concat" for finding in result.findings)


def test_js_template_sql_injection_is_detected_but_parameterized_query_is_not():
    result = _analyze(
        "db.query(`SELECT * FROM users WHERE id=${req.query.id}`)\n"
        "db.query('SELECT * FROM users WHERE id = ?', [req.query.id])\n",
        "typescript",
    )
    findings = [finding for finding in result.findings if finding.rule == "sql_concat"]
    assert len(findings) == 1
    assert findings[0].line == 1
    assert "req.query.id" in findings[0].evidence
    assert findings[0].confidence == "medium"


def test_js_sql_tracking_follows_local_aliases_to_the_execution_sink():
    result = _analyze(
        "const userId = req.query.id;\n"
        "const sql = `SELECT * FROM users WHERE id=${userId}`;\n"
        "db.query(sql);\n",
        "typescript",
    )
    findings = [finding for finding in result.findings if finding.rule == "sql_concat"]
    assert len(findings) == 1
    assert "SELECT" in findings[0].evidence
    assert "db.query(sql)" in findings[0].evidence


def test_js_comments_and_attribute_eval_do_not_create_findings():
    result = _analyze(
        "// eval(userInput); element.innerHTML = req.body.html;\n"
        "service.eval(userInput)\n"
        "const note = 'child_process.exec(command)';\n",
        "typescript",
    )
    assert result.findings == []


def test_active_rules_have_safe_and_suspicious_representative_patterns():
    cases = [
        ("hardcoded_secret", "apiKey = 'a-real-api-key-value'\n", "apiKey = os.getenv('API_KEY')\n", "python"),
        ("eval", "eval(user_input)\n", "model.eval()\neval('1 + 1')\n", "python"),
        ("exec", "exec(user_input)\n", "service.exec(code)\n", "python"),
        ("shell_true", "subprocess.run(command, shell=True)\n", "subprocess.run(['git', 'status'], shell=False)\n", "python"),
        ("pickle", "pickle.loads(payload)\n", "yaml.safe_load(payload)\n", "python"),
        ("weak_crypto", "hashlib.md5(data)\n", "hashlib.sha256(data)\n", "python"),
        ("http_url", "requests.get('http://example.test/api')\n", "requests.get('http://localhost/api')\n", "python"),
        ("permissive_cors", "cors({ origin: '*' })\n", "const wildcard = '*';\n", "typescript"),
        ("debug_true", "DEBUG = True\n", "DEBUG = False\n", "python"),
        ("unsafe_file", "os.chmod(path, 0o777)\n", "open(path, 'w')\n", "python"),
        ("new_function", "const fn = new Function(req.body.code)\n", "const fn = new Function('return 1')\n", "typescript"),
        ("dangerous_dom", "element.innerHTML = req.body.content\n", "element.textContent = req.body.content\n", "typescript"),
        ("child_process_shell", "child_process.exec(req.query.command)\n", "child_process.spawn('git', ['status'])\n", "typescript"),
    ]

    for rule, vulnerable, safe, language in cases:
        unsafe_result = _analyze(vulnerable, language)
        safe_result = _analyze(safe, language)
        assert any(finding.rule == rule for finding in unsafe_result.findings), rule
        assert not any(finding.rule == rule for finding in safe_result.findings), rule


def test_secrets_are_redacted_and_camel_case_names_are_recognized():
    result = _analyze(
        "apiKey = 'a-real-api-key-value'\n"
        "config = {'accessToken': 'another-real-token-value'}\n"
    )
    findings = [finding for finding in result.findings if finding.rule == "hardcoded_secret"]
    assert len(findings) == 2
    assert all("[REDACTED]" in finding.evidence for finding in findings)
    assert all("a-real-api-key-value" not in finding.evidence for finding in findings)
    assert all(finding.confidence == "high" for finding in findings)
    javascript = _analyze("const apiKey = 'a-real-api-key-value';\n", "typescript")
    js_finding = next(finding for finding in javascript.findings if finding.rule == "hardcoded_secret")
    assert "[REDACTED]" in js_finding.evidence
    assert "a-real-api-key-value" not in js_finding.evidence


def test_findings_use_stable_ids_and_preserve_distinct_call_sites_on_same_line():
    source = SourceFile(
        path="dynamic.py",
        language="python",
        content="eval(first); eval(second)\n",
    )
    analyzer = SecurityAnalyzer()
    first = analyzer.analyze([source]).findings
    second = analyzer.analyze([source]).findings
    assert len(first) == 2
    assert len({finding.id for finding in first}) == 2
    assert {finding.id for finding in first} == {finding.id for finding in second}
    assert {finding.column for finding in first} == {1, 14}


def test_summary_counts_match_findings_and_confidence_does_not_change_severity():
    result = _analyze("eval(user_input)\n")
    finding = result.findings[0]
    assert finding.severity == "high"
    assert finding.confidence == "medium"
    assert result.high_count == 1
    assert result.total_findings == len(result.findings)
    assert result.critical_count + result.high_count + result.medium_count + result.low_count + result.informational_count == result.total_findings


def test_missing_python_evidence_coverage_is_counted_without_claiming_safety():
    result = SecurityAnalyzer().analyze([
        SourceFile(path="broken.py", language="python", content="def broken(:\n"),
        SourceFile(path="unknown.rs", language="rust", content="fn main() {}\n"),
    ])
    assert result.files_scanned == 1
    assert result.files_parse_failed == 1
    assert result.files_skipped == 1
    assert result.status == "completed"
    assert result.findings == []


def test_no_supported_files_has_explicit_incomplete_status():
    result = SecurityAnalyzer().analyze([
        SourceFile(path="styles.css", language="css", content="body {}\n"),
    ])
    assert result.status == "no_eligible_files"
    assert result.files_scanned == 0
    assert result.files_skipped == 1


def test_security_posture_and_finding_risk_are_documented_not_cvss():
    result = _analyze("eval(user_input)\n")
    finding = result.findings[0]

    assert finding.rule_version == "2025.1"
    assert finding.rule_name
    assert finding.asvs
    assert finding.status_label in {"confirmed", "potential", "informational"}
    assert 0 <= finding.repo_risk_score <= 10
    assert 0 <= finding.confidence_score <= 100
    assert finding.corrected_code
    assert finding.references
    assert 0 <= result.security_risk_score <= 10
    assert "severity weight" in result.security_risk_formula


def test_dependency_manifest_matching_is_not_a_fake_cve(monkeypatch):
    import app.services.security_analyzer as security_module

    monkeypatch.setattr(
        security_module,
        "_query_osv",
        lambda ecosystem, package, version: [{
            "id": "OSV-TEST-1",
            "summary": "Test advisory",
            "affected": [{"ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.0.0"}]}]}],
            "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}],
            "aliases": ["CVE-2025-0001"],
            "database_specific": {"severity": "HIGH"},
            "published": "2025-01-01T00:00:00Z",
            "modified": "2025-01-02T00:00:00Z",
            "references": [{"url": "https://nvd.nist.gov/vuln/detail/CVE-2025-0001"}],
        }],
    )
    result = SecurityAnalyzer().analyze([
        SourceFile(path="requirements.txt", language="text", content="example-package==1.0.0\n"),
    ])

    findings = [finding for finding in result.findings if finding.rule == "unsafe_dependency"]
    assert len(findings) == 1
    assert findings[0].advisory["package"] == "example-package"
    assert findings[0].advisory["installed_version"] == "1.0.0"
    assert findings[0].advisory["fixed_versions"] == ["2.0.0"]
    assert findings[0].advisory["source"] == "OSV.dev"
    assert findings[0].cvss["vector"].startswith("CVSS:")


def test_ssrf_taint_reaches_outbound_request_in_python():
    result = _analyze(
        "def fetch(request):\n"
        "    return requests.get(request.args['url'])\n"
    )
    finding = next((item for item in result.findings if item.rule == "ssrf"), None)
    assert finding is not None
    assert finding.line == 2
    assert "requests.get" in finding.evidence
    assert finding.cwe == "CWE-918"
    assert finding.owasp == "A10:2025"
    assert finding.asvs == "V12.6.1"


def test_path_traversal_and_safe_baseline():
    unsafe = _analyze(
        "def download(request):\n"
        "    return open(request.args['file'], 'rb')\n"
    )
    safe = _analyze(
        "safe_path = (base_dir / 'document.txt').resolve()\n"
        "open(safe_path, 'rb')\n"
    )
    assert any(item.rule == "path_traversal" for item in unsafe.findings)
    assert not any(item.rule == "path_traversal" for item in safe.findings)


def test_idor_object_lookup_is_taint_backed():
    result = _analyze(
        "def get_record(request):\n"
        "    record = session.query(User).filter(id=request.args['id']).first()\n"
        "    return record\n"
    )
    finding = next((item for item in result.findings if item.rule == "idor"), None)
    assert finding is not None
    assert finding.cwe == "CWE-639"
    assert finding.owasp == "A01:2025"
    assert finding.untrusted_source == "caller-controlled object identifier"


def test_broken_access_control_requires_route_mutation_without_auth_context():
    unsafe = _analyze(
        "@app.delete('/records/{record_id}')\n"
        "def delete_record(record_id):\n"
        "    session.execute(delete(Record).where(Record.id == record_id))\n"
    )
    safe = _analyze(
        "@app.delete('/records/{record_id}')\n"
        "def delete_record(record_id, current_user):\n"
        "    session.execute(delete(Record).where(Record.id == record_id))\n"
    )
    assert any(item.rule == "broken_access_control" for item in unsafe.findings)
    assert not any(item.rule == "broken_access_control" for item in safe.findings)


def test_auth_session_upload_and_exposure_rules_are_exact():
    result = _analyze(
        "password_hash = hashlib.md5(password).hexdigest()\n"
        "response.set_cookie('session', session_id)\n"
        "stored = uploaded_file.save(request.args['name'])\n"
        "logger.info(password)\n"
    )
    rules = {item.rule for item in result.findings}
    assert {"auth_weakness", "session_weakness", "unsafe_upload", "information_exposure"} <= rules
    for rule in {"auth_weakness", "session_weakness", "unsafe_upload", "information_exposure"}:
        finding = next(item for item in result.findings if item.rule == rule)
        assert finding.line
        assert finding.evidence
        assert finding.status_label in {"confirmed", "potential"}


def test_security_headers_and_misconfiguration_are_context_checked():
    result = _analyze(
        "from fastapi import FastAPI\n"
        "app = FastAPI(debug=True)\n"
    )
    rules = {item.rule for item in result.findings}
    assert "debug_true" in rules
    assert "security_headers" in rules

    safe = _analyze(
        "app = FastAPI()\n"
        "app.add_middleware(SecurityHeadersMiddleware)\n"
        "headers = {'Content-Security-Policy': 'default-src self'}\n"
    )
    assert not any(item.rule == "security_headers" for item in safe.findings)


def test_javascript_ssrf_path_upload_and_session_rules():
    result = _analyze(
        "const url = req.query.url;\n"
        "fetch(url);\n"
        "const file = req.query.file;\n"
        "fs.readFile(file);\n"
        "res.cookie('session', token);\n"
        "console.log(password);\n",
        "typescript",
    )
    rules = {item.rule for item in result.findings}
    assert {"ssrf", "path_traversal", "session_weakness", "information_exposure"} <= rules


def test_security_posture_score_cases():
    def finding(severity="medium", confidence="medium"):
        return type("Finding", (), {"severity": severity, "confidence": confidence})()

    posture, _, _, _ = calculate_security_posture([], 1.0)
    assert posture == 10.0

    posture, _, _, _ = calculate_security_posture([finding("low", "high")], 1.0)
    assert 9.0 <= posture <= 10.0

    posture, _, _, _ = calculate_security_posture([finding("medium", "high")], 1.0)
    assert 7.0 <= posture < 10.0

    posture, _, _, _ = calculate_security_posture([finding("high", "high")], 1.0)
    assert 5.0 <= posture < 9.0

    mixed = [
        finding("high", "medium"),
        finding("medium", "medium"),
        finding("low", "high"),
    ]
    posture, risk, _, _ = calculate_security_posture(mixed, 1.0)
    assert 0.0 < posture < 10.0
    assert risk > 0

    reported_31 = [
        *(finding("high", "medium") for _ in range(5)),
        *(finding("medium", "medium") for _ in range(26)),
    ]
    posture, risk, _, _ = calculate_security_posture(reported_31, 110 / 112)
    assert posture == 1.9
    assert risk > 0

    posture, _, _, _ = calculate_security_posture([finding("medium", "low")], 1.0)
    low_confidence_posture = posture
    posture, _, _, _ = calculate_security_posture([finding("medium", "high")], 1.0)
    assert low_confidence_posture > posture

    posture, _, _, _ = calculate_security_posture([finding("medium", "medium")], 0.5)
    assert posture < 5.1

    posture, _, _, _ = calculate_security_posture(None, 1.0)
    assert posture is None
    posture, _, _, _ = calculate_security_posture([], None)
    assert posture is None


def test_resolved_findings_improve_posture():
    finding = type("Finding", (), {"severity": "high", "confidence": "high"})()
    before, _, _, _ = calculate_security_posture([finding], 1.0)
    after, _, _, _ = calculate_security_posture([finding], 1.0, resolved_count=1)
    assert after > before


def test_finding_fingerprints_are_stable_normalized_and_deduplicated():
    first = normalized_finding_fingerprint("SEC-024", "src\\\\app.py", 12, "header CSP missing")
    second = normalized_finding_fingerprint("SEC-024", "src/app.py", 12, " header   CSP missing ")
    assert first == second

    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="app.py",
            language="python",
            content=(
                "app = FastAPI(debug=True)\n"
                "app = FastAPI(debug=True)\n"
            ),
        )
    ])
    fingerprints = [
        finding.fingerprint
        for finding in result.findings
        if finding.rule == "debug_true"
    ]
    assert len(fingerprints) == len(set(fingerprints))


def test_duplicate_security_findings_use_unique_count_and_consolidated_recommendations():
    result = SecurityAnalyzer().analyze([
        SourceFile(
            path="app.py",
            language="python",
            content=(
                "app = FastAPI(debug=True)\n"
                "app = FastAPI()\n"
                "app.add_middleware(SecurityHeadersMiddleware)\n"
            ),
        )
    ])
    assert result.unique_finding_count == len(result.findings)
    recommendations = {
        item["rule_id"]: item
        for item in result.consolidated_recommendations
    }
    assert all(item["finding_count"] >= 1 for item in recommendations.values())


def test_saved_31_finding_snapshot_is_normalized_not_rewritten():
    findings = [
        {
            "rule": "security-rule",
            "rule_id": "SEC-TEST",
            "file": f"src/file-{index}.py",
            "line": index,
            "column": 1,
            "evidence": f"finding {index}",
            "severity": "high" if index < 5 else "medium",
            "confidence": "medium",
            "title": f"Finding {index}",
        }
        for index in range(31)
    ]
    presentation = normalize_security_presentation(
        {
            "status": "completed",
            "findings": findings,
            "total_findings": 31,
            "security_risk_score": 0.0,
            "unique_finding_count": 0,
            "assessment_coverage": None,
        },
        {
            "status": "partially_complete",
            "eligible_source_files": 112,
            "files_security_scanned": 110,
        },
    )
    assert presentation["total_findings"] == 31
    assert presentation["unique_finding_count"] == 31
    assert presentation["high_count"] == 5
    assert presentation["medium_count"] == 26
    assert presentation["assessment_coverage"] == 110 / 112
    assert presentation["security_risk_score"] == 1.9


def test_saved_missing_coverage_does_not_get_zero_score():
    presentation = normalize_security_presentation(
        {
            "status": "completed",
            "findings": [{
                "rule_id": "SEC-007",
                "severity": "high",
                "confidence": "high",
                "file": "db.py",
                "line": 4,
                "evidence": "cursor.execute(query)",
            }],
        },
        None,
    )
    assert presentation["security_risk_score"] is None
    assert presentation["assessment_coverage"] is None
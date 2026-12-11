import ast
import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.schemas import RepositoryAnalysis, SourceFile
from app.services.rag.config import chunk_overlap_chars, chunk_size_chars


EXCLUDED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "coverage",
    ".next",
    "target",
    "site-packages",
    "generated",
}
EXCLUDED_GENERATED_FILES = {
    "cargo.lock",
    "composer.lock",
    "go.sum",
    "package-lock.json",
    "pipfile.lock",
    "poetry.lock",
    "pnpm-lock.yaml",
    "yarn.lock",
}
SENSITIVE_NAMES = {
    ".env",
    "id_rsa",
    "id_ed25519",
    "credentials",
    "credentials.json",
    "secrets",
    "secrets.py",
    "secret.yaml",
    "secret.yml",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore"}
DOCUMENTATION_SUFFIXES = {".md", ".mdx", ".rst", ".txt", ".adoc"}
LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".swift": "swift",
    ".kt": "kotlin",
    ".scala": "scala",
    ".sh": "shell",
    ".sql": "sql",
    ".json": "json",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".xml": "xml",
    ".html": "html",
    ".css": "css",
}
SECRET_ASSIGNMENT = re.compile(
    r"""(?im)^\s*["']?(?:[a-z0-9]+[_-])?(?:api[_-]?key|access[_-]?(?:key|token)|auth[_-]?token|"""
    r"""aws[_-]?access[_-]?key[_-]?id|client[_-]?secret|connection[_-]?string|"""
    r"""database[_-]?url|password|passwd|private[_-]?key|secret|token)["']?"""
    r"""\s*[:=]\s*(?P<value>"[^"]+"|'[^']+'|[A-Za-z0-9._~+/=:-]{6,})"""
)
TOKEN_SHAPES = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9_]{24,}|gsk_[A-Za-z0-9_-]{20,}|"
    r"AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{24,}|"
    r"xox[baprs]-[A-Za-z0-9-]{20,}|AIza[0-9A-Za-z_-]{30,}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{16,})\b"
)
PLACEHOLDER_VALUES = {
    "changeme",
    "change-me",
    "example",
    "example-key",
    "placeholder",
    "replace-me",
    "your-secret",
    "your-token",
}


@dataclass(frozen=True)
class CodeChunk:
    repository_id: str
    commit_sha: str
    file_path: str
    language: str
    symbol_name: str | None
    line_start: int
    line_end: int
    content: str
    chunk_key: str


@dataclass(frozen=True)
class _Segment:
    start_line: int
    text: str
    symbol_name: str | None


_JS_DECLARATION = re.compile(
    r"^\s*(?:(?:export|default|async|declare|abstract|static)\s+)*"
    r"(?:function|class|interface|enum|type)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_JS_ARROW = re.compile(
    r"^\s*(?:(?:export|default|async)\s+)*(?:const|let|var)\s+"
    r"([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function\b|\([^;\n]*\)\s*=>|"
    r"[A-Za-z_$][\w$]*\s*=>)",
    re.MULTILINE,
)
_BLOCK_DECLARATION = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|async|virtual|"
    r"override|synchronized|inline|constexpr|export|default|sealed|open)\s+)*"
    r"(?:class|interface|enum|struct|trait|fn|func|def)\s+"
    r"([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)


def _sensitive_path(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    parts = PurePosixPath(normalized).parts
    name = PurePosixPath(normalized).name
    if name in SENSITIVE_NAMES or name.startswith(".env"):
        return True
    if PurePosixPath(name).suffix in SENSITIVE_SUFFIXES:
        return True
    if any(
        part in {
            "secret",
            "secrets",
            "credential",
            "credentials",
            "private-keys",
            "private_keys",
        }
        for part in parts[:-1]
    ):
        return True
    if "secret" in name or "credential" in name:
        return True
    return False


def _excluded_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    parts = PurePosixPath(normalized).parts
    if not normalized or normalized.startswith("/") or ".." in parts:
        return True
    if len(normalized) > 1024:
        return True
    if PurePosixPath(normalized).name.casefold() in EXCLUDED_GENERATED_FILES:
        return True
    if PurePosixPath(normalized).name.casefold().endswith((".min.js", ".min.css", ".map")):
        return True
    return any(part.casefold() in EXCLUDED_DIRECTORIES for part in parts)


def _contains_secret(content: str) -> bool:
    for match in SECRET_ASSIGNMENT.finditer(content):
        value = match.group("value").strip("\"'").strip().casefold()
        if value not in PLACEHOLDER_VALUES and not value.startswith(
            ("${", "{{", "os.getenv", "os.environ", "process.env", "env.", "settings.")
        ):
            return True
    return bool(TOKEN_SHAPES.search(content) or "-----BEGIN PRIVATE KEY-----" in content)


def _is_binary(content: str) -> bool:
    if "\x00" in content:
        return True
    if not content:
        return False
    controls = sum(
        1 for char in content
        if ord(char) < 32 and char not in "\n\r\t\f\b"
    )
    return controls / len(content) > 0.02


def _source_language(source: SourceFile) -> str:
    suffix = PurePosixPath(source.path).suffix.casefold()
    if suffix in DOCUMENTATION_SUFFIXES:
        return "markdown"
    detected = LANGUAGE_BY_SUFFIX.get(suffix)
    return detected or source.language.casefold() or "text"


def _python_segments(source: SourceFile) -> list[_Segment] | None:
    try:
        tree = ast.parse(source.content, filename=source.path)
    except (SyntaxError, ValueError):
        return None

    lines = source.content.splitlines(keepends=True)
    def segment(node: ast.AST, symbol: str) -> _Segment:
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start)
        return _Segment(start, "".join(lines[start - 1:end]), symbol)

    segments: list[_Segment] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            segments.append(segment(node, node.name))
        elif isinstance(node, ast.ClassDef):
            segments.append(segment(node, node.name))
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    segments.append(segment(child, f"{node.name}.{child.name}"))
    return segments or None


def _declaration_segments(source: SourceFile) -> list[_Segment] | None:
    language = _source_language(source)
    patterns = [_JS_DECLARATION, _JS_ARROW] if language in {"javascript", "typescript"} else [_BLOCK_DECLARATION]
    declarations: list[tuple[int, str]] = []
    lines = source.content.splitlines(keepends=True)
    for pattern in patterns:
        declarations.extend((match.start(), match.group(1)) for match in pattern.finditer(source.content))
    declarations = sorted(set(declarations))
    if not declarations:
        return None

    segments: list[_Segment] = []
    for index, (start_offset, symbol) in enumerate(declarations):
        end_offset = declarations[index + 1][0] if index + 1 < len(declarations) else len(source.content)
        start_line = source.content.count("\n", 0, start_offset) + 1
        text = source.content[start_offset:end_offset]
        if text.strip():
            segments.append(_Segment(start_line, text, symbol))
    return segments


def _line_segment(source: SourceFile) -> list[_Segment]:
    return [_Segment(1, source.content, None)]


def _split_segment(
    segment: _Segment,
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[int, int, str]]:
    text = segment.text
    if not text:
        return []
    if len(text) <= max_chars:
        return [(segment.start_line, segment.start_line + text.count("\n") - int(text.endswith("\n")), text)]

    windows: list[tuple[int, int, str]] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start, end)
            if boundary > start:
                end = boundary + 1
        if end <= start:
            end = min(start + max_chars, len(text))
        chunk_text = text[start:end]
        start_line = segment.start_line + text.count("\n", 0, start)
        end_line = segment.start_line + text.count("\n", 0, end)
        if end < len(text) or chunk_text.endswith("\n"):
            end_line -= 1
        windows.append((start_line, max(start_line, end_line), chunk_text))
        if end >= len(text):
            break
        next_start = max(start + 1, end - overlap_chars)
        if next_start < len(text):
            boundary = text.find("\n", next_start, min(end, next_start + 200))
            if boundary >= 0:
                next_start = boundary + 1
        start = next_start
    return windows


def _make_chunk(
    repository_id: str,
    commit_sha: str,
    source: SourceFile,
    language: str,
    symbol: str | None,
    line_start: int,
    line_end: int,
    content: str,
) -> CodeChunk:
    normalized = content.replace("\r\n", "\n").rstrip()
    identity = "\0".join(
        (source.path, language, symbol or "", str(line_start), str(line_end), normalized)
    )
    return CodeChunk(
        repository_id=repository_id,
        commit_sha=commit_sha,
        file_path=source.path,
        language=language,
        symbol_name=symbol,
        line_start=line_start,
        line_end=line_end,
        content=content,
        chunk_key=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
    )


def chunk_source_file(
    source: SourceFile,
    repository_id: str,
    commit_sha: str,
    *,
    max_chars: int | None = None,
    overlap_chars: int | None = None,
) -> list[CodeChunk]:
    if _excluded_path(source.path) or _sensitive_path(source.path):
        return []
    if _is_binary(source.content) or _contains_secret(source.content):
        return []

    language = _source_language(source)
    if language == "python":
        segments = _python_segments(source)
    elif language not in {"markdown", "text"}:
        segments = _declaration_segments(source)
    else:
        segments = None
    if not segments:
        segments = _line_segment(source)

    size = max_chars if max_chars is not None else chunk_size_chars()
    overlap = overlap_chars if overlap_chars is not None else chunk_overlap_chars()
    if size < 256 or overlap < 0 or overlap >= size:
        raise ValueError("Chunk size must be at least 256 and overlap must be smaller than size.")

    chunks: list[CodeChunk] = []
    seen: set[str] = set()
    for segment in segments:
        for line_start, line_end, content in _split_segment(segment, size, overlap):
            key = hashlib.sha256(
                "\0".join(
                    (source.path, str(line_start), str(line_end), content.replace("\r\n", "\n").rstrip())
                ).encode("utf-8")
            ).hexdigest()
            if not content.strip() or key in seen or _contains_secret(content):
                continue
            seen.add(key)
            chunks.append(
                _make_chunk(
                    repository_id,
                    commit_sha,
                    source,
                    language,
                    segment.symbol_name,
                    line_start,
                    line_end,
                    content,
                )
            )
    return chunks


def chunk_repository(
    analysis: RepositoryAnalysis,
    repository_id: str,
    commit_sha: str,
    documentation_files: list[SourceFile] | None = None,
) -> list[CodeChunk]:
    files = [
        *analysis.source_files,
        *analysis.runtime_config_files,
        *(documentation_files or []),
    ]
    unique_files: dict[str, SourceFile] = {}
    for source in files:
        unique_files.setdefault(source.path.replace("\\", "/"), source)

    chunks: list[CodeChunk] = []
    seen_keys: set[str] = set()
    for source in unique_files.values():
        for chunk in chunk_source_file(source, repository_id, commit_sha):
            if chunk.chunk_key not in seen_keys:
                seen_keys.add(chunk.chunk_key)
                chunks.append(chunk)
    return chunks

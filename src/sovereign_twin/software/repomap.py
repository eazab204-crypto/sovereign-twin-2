"""A map of the repository, not a listing of it.

A directory listing tells a planner what exists; it does not tell it what matters.
This module builds a ranked map: the files that the rest of the repository refers
to most, each with the tags it defines, cut to a token budget.

The ranking is a small graph walk, in the shape Aider uses for its repository
map: each file's tags are the things it defines, each reference to a tag is an
edge, and a file's score rises when files that are themselves important refer to
it. The seed is the set of files named on the command line or, with none, every
file.

Extraction is per language and dependency-free on purpose:

* Python is read with the standard library's `ast`, which is exact.
* JavaScript and TypeScript are read with a conservative regex tagger, which is
  a heuristic and is described as one.
* Any other extension is not guessed at. A file that does not parse is skipped
  with a reason, never fatal, and a repository with no recognised file falls back
  to a plain tree.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

#: Directories that are never part of the map.
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "node_modules", ".venv", "venv", "env", "dist", "build", ".tox", ".idea", ".vscode",
})

#: Extensions the map understands, and the language each one is read as.
LANGUAGES = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

#: A file larger than this is not read: a map is for orientation, not for vendored blobs.
MAX_FILE_BYTES = 512 * 1024

#: Rough characters per token, used only to cut the map to its budget.
CHARS_PER_TOKEN = 4

#: How many tags one file contributes to the map.
MAX_TAGS_PER_FILE = 12


@dataclass(frozen=True)
class Tag:
    """One thing a file defines, and the line it is defined on."""

    path: str
    name: str
    kind: str
    line: int


@dataclass
class FileMap:
    """What one file defines, and what it refers to."""

    path: str
    language: str
    tags: list[Tag] = field(default_factory=list)
    references: set[str] = field(default_factory=set)
    imports: set[str] = field(default_factory=set)
    relative_imports: list[tuple[int, str]] = field(default_factory=list)
    score: float = 0.0
    skipped: str | None = None


_JS_PATTERNS = (
    (re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", re.M), "def"),
    (re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)", re.M), "class"),
    (re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(", re.M), "def"),
    (re.compile(r"^\s*(?:export\s+)?(?:interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M), "class"),
    (re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:React\.)?(?:memo|forwardRef)", re.M), "def"),
)

_JS_IMPORT = re.compile(r"""(?:from\s+|require\(\s*)['"]([^'"]+)['"]""")


def _python_file(path: str, text: str) -> FileMap:
    file_map = FileMap(path=path, language="python")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        file_map.skipped = f"syntax error at line {exc.lineno}: {exc.msg}"
        return file_map
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            file_map.tags.append(Tag(path=path, name=node.name, kind="def", line=node.lineno))
        elif isinstance(node, ast.ClassDef):
            file_map.tags.append(Tag(path=path, name=node.name, kind="class", line=node.lineno))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                file_map.references.add(alias.name.split(".")[0])
                file_map.imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # A relative import names a sibling file, which is the strongest
                # edge there is: it says "this file is not usable without that one".
                file_map.relative_imports.append((node.level, node.module or ""))
            if node.module:
                file_map.references.add(node.module.split(".")[0])
                file_map.imports.add(node.module)
                for alias in node.names:
                    file_map.imports.add(f"{node.module}.{alias.name}")
            for alias in node.names:
                file_map.references.add(alias.name)
        elif isinstance(node, ast.Name):
            file_map.references.add(node.id)
        elif isinstance(node, ast.Attribute):
            file_map.references.add(node.attr)
    return file_map


def _script_file(path: str, text: str, language: str) -> FileMap:
    file_map = FileMap(path=path, language=language)
    for pattern, kind in _JS_PATTERNS:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            file_map.tags.append(Tag(path=path, name=match.group(1), kind=kind, line=line))
    for match in _JS_IMPORT.finditer(text):
        module = match.group(1)
        file_map.imports.add(module)
        file_map.references.add(module.split("/")[-1].split(".")[0])
    for word in re.findall(r"[A-Za-z_$][\w$]*", text):
        file_map.references.add(word)
    return file_map


def read_file(root: Path, path: Path) -> FileMap:
    """Read one file into a map, or record why it was skipped."""
    relative = str(path.relative_to(root)).replace("\\", "/")
    language = LANGUAGES.get(path.suffix.lower())
    if language is None:
        return FileMap(path=relative, language="", skipped=f"no extractor for {path.suffix or 'no extension'}")
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return FileMap(path=relative, language=language, skipped="larger than the map reads")
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return FileMap(path=relative, language=language, skipped=f"unreadable: {exc.strerror or exc}")
    if language == "python":
        return _python_file(relative, text)
    return _script_file(relative, text, language)


def collect(root: str | Path) -> tuple[list[FileMap], list[str]]:
    """Every readable file under root, plus the reasons the rest were skipped."""
    base = Path(root).resolve()
    files: list[FileMap] = []
    skipped: list[str] = []
    for path in sorted(base.rglob("*")):
        if path.is_dir() or any(part in SKIP_DIRS for part in path.relative_to(base).parts[:-1]):
            continue
        file_map = read_file(base, path)
        if file_map.skipped:
            skipped.append(f"{file_map.path}: {file_map.skipped}")
            continue
        files.append(file_map)
    return files, skipped


def rank(files: list[FileMap], *, iterations: int = 8, damping: float = 0.85) -> None:
    """Score files by how much the rest of the repository refers to their tags.

    A tag defined in one file and mentioned in another is an edge from the second
    to the first. The score of a file is the sum of the scores of the files that
    refer to it, damped, so a file that many important files refer to comes out on
    top. Ties are broken by the number of tags, then by path, so the order is
    stable across runs.
    """
    if not files:
        return
    by_tag: dict[str, list[str]] = {}
    for file_map in files:
        for tag in file_map.tags:
            by_tag.setdefault(tag.name, []).append(file_map.path)
    base = 1.0 / len(files)
    for file_map in files:
        file_map.score = base
    # A reference to a name that half the repository defines (``get``, ``run``,
    # ``state``) says almost nothing; a reference to a name one file defines says
    # a lot. Weighting each reference by how rare its tag is keeps generic words
    # from deciding the order.
    import math

    # An import is a deliberate statement that one file needs another, which a
    # shared identifier is not. Resolve each imported module to the file it names
    # (by path suffix, which works for absolute and relative imports alike) and
    # give that edge its own weight.
    by_suffix: dict[str, str] = {}
    for file_map in files:
        stem = file_map.path[:-3] if file_map.path.endswith(".py") else file_map.path
        by_suffix[stem.replace("/", ".")] = file_map.path
        by_suffix[stem.replace("/", ".").replace(".__init__", "")] = file_map.path

    def resolve(module: str) -> str | None:
        parts = module.split(".")
        for start in range(len(parts)):
            candidate = ".".join(parts[start:])
            if candidate in by_suffix:
                return by_suffix[candidate]
        return None

    import_edges: dict[str, dict[str, float]] = {file_map.path: {} for file_map in files}
    known_paths = {file_map.path for file_map in files}

    def resolve_relative(importer: str, level: int, module: str) -> str | None:
        directory = Path(importer).parent
        for _ in range(max(level - 1, 0)):
            directory = directory.parent
        if directory == Path("."):
            directory = Path("")
        tail = module.replace(".", "/")
        for candidate in (directory / f"{tail}.py", directory / tail / "__init__.py"):
            text = str(candidate).replace("\\", "/")
            if text in known_paths:
                return text
        return None

    for file_map in files:
        for module in file_map.imports:
            target = resolve(module)
            if target and target != file_map.path:
                import_edges[file_map.path][target] = 1.0
        for level, module in file_map.relative_imports:
            target = resolve_relative(file_map.path, level, module)
            if target and target != file_map.path:
                import_edges[file_map.path][target] = 1.5

    rarity = {name: 1.0 / math.log(2 + len(paths)) for name, paths in by_tag.items()}
    for _ in range(iterations):
        next_scores = {file_map.path: (1.0 - damping) * base for file_map in files}
        for file_map in files:
            weighted: dict[str, float] = {}
            for reference in file_map.references:
                weight = rarity.get(reference)
                if weight is None:
                    continue
                for target in by_tag[reference]:
                    if target != file_map.path:
                        weighted[target] = max(weighted.get(target, 0.0), weight)
            for target, weight in import_edges[file_map.path].items():
                weighted[target] = max(weighted.get(target, 0.0), weight)
            if not weighted:
                continue
            total = sum(weighted.values())
            for target, weight in weighted.items():
                next_scores[target] += damping * file_map.score * weight / total
        for file_map in files:
            file_map.score = next_scores[file_map.path]
    files.sort(key=lambda item: (-round(item.score, 12), -len(item.tags), item.path))


def render(files: list[FileMap], *, max_tokens: int) -> tuple[str, list[str], int]:
    """Cut the ranked files to a token budget and render the map."""
    lines: list[str] = []
    included: list[str] = []
    spent = 0
    budget_chars = max(max_tokens, 1) * CHARS_PER_TOKEN
    for file_map in files:
        header = f"{file_map.path}:"
        # Compact on purpose: a map that spends its whole budget on one file's
        # forty methods is a listing, not a map.
        body = [f"  {tag.kind} {tag.name}:L{tag.line}" for tag in file_map.tags[:MAX_TAGS_PER_FILE]]
        block = "\n".join([header, *body])
        cost = len(block) + 1
        if spent + cost > budget_chars and included:
            break
        lines.append(block)
        included.append(file_map.path)
        spent += cost
    return "\n".join(lines), included, spent // CHARS_PER_TOKEN


def tree(root: str | Path, *, max_entries: int = 200) -> str:
    """The fallback: a plain tree, for a repository the map cannot read."""
    base = Path(root).resolve()
    entries: list[str] = []
    for path in sorted(base.rglob("*")):
        if any(part in SKIP_DIRS for part in path.relative_to(base).parts):
            continue
        entries.append(str(path.relative_to(base)).replace("\\", "/"))
        if len(entries) >= max_entries:
            entries.append("...")
            break
    return "\n".join(entries)


def build(root: str | Path, *, max_tokens: int = 1000) -> dict:
    """The map of a repository: ranked files, their tags, and what was left out."""
    base = Path(root).resolve()
    if not base.is_dir():
        raise NotADirectoryError(str(base))
    files, skipped = collect(base)
    if not files:
        return {
            "root": str(base),
            "map": tree(base),
            "files": [],
            "tokens": 0,
            "fallback": "tree",
            "reason": "no file with a language this map reads",
            "skipped": skipped[:50],
        }
    rank(files)
    rendered, included, tokens = render(files, max_tokens=max_tokens)
    return {
        "root": str(base),
        "map": rendered,
        "files": included,
        "tokens": tokens,
        "fallback": None,
        "ranked": [
            {"path": item.path, "score": round(item.score, 6), "tags": len(item.tags)}
            for item in files[:20]
        ],
        "skipped": skipped[:50],
    }

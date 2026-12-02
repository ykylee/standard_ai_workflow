"""Repository code-map and WATCHES reverse-index helpers.

Provides fast, exclusion-safe symbol indexing (via ``code_outline``) and
``WATCHES`` reverse lookup so agents can locate code and affected checks
without broad repository greps.
"""

from __future__ import annotations

import ast
import fnmatch
import subprocess
import warnings
from pathlib import Path
from typing import Any

from workflow_kit.common.code_outline import extract_symbols

DEFAULT_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "__pycache__",
        "node_modules",
        "dist",
        "site",
        "ai-workflow",
        "build",
    }
)

_CODE_SUFFIXES = frozenset({".py", ".go", ".js", ".mjs"})


def _is_excluded(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    for part in parts[:-1]:
        if part in DEFAULT_EXCLUDED_DIRS or part.startswith(".venv"):
            return True
    return False


def iter_tracked_files(repo_root: Path) -> list[str]:
    """List repository files using ``git ls-files`` with exclusion-safe fallback."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        out = [
            line.strip()
            for line in proc.stdout.splitlines()
            if line.strip() and not _is_excluded(line.strip())
        ]
        return sorted(out)

    fallback: list[str] = []
    for p in repo_root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(repo_root).as_posix()
        if not _is_excluded(rel):
            fallback.append(rel)
    return sorted(fallback)


def scan_check_watches(tests_dir: Path) -> list[tuple[str, tuple[str, ...], str]]:
    """Return ``(check_filename, watches_globs, watches_all_reason)`` for each check."""
    if not tests_dir.is_dir():
        return []
    out: list[tuple[str, tuple[str, ...], str]] = []
    for path in sorted(tests_dir.glob("check_*.py")):
        watches: tuple[str, ...] = ()
        all_reason = ""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            out.append((path.name, (), ""))
            continue
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                value = node.value
                if target.id == "WATCHES" and isinstance(value, (ast.Tuple, ast.List)):
                    globs = [
                        e.value
                        for e in value.elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)
                    ]
                    if len(globs) == len(value.elts):
                        watches = tuple(globs)
                elif (
                    target.id == "WATCHES_ALL_REASON"
                    and isinstance(value, ast.Constant)
                    and isinstance(value.value, str)
                ):
                    all_reason = value.value.strip()
        out.append((path.name, watches, all_reason))
    return out


def _matches_watch(rel_posix: str, pattern: str) -> bool:
    if fnmatch.fnmatch(rel_posix, pattern):
        return True
    if pattern.endswith("/*"):
        prefix = pattern[:-1]
        if rel_posix.startswith(prefix):
            return True
    return False


def tests_for_files(repo_root: Path, files: list[str]) -> dict[str, Any]:
    """Find ``check_*.py`` scripts whose ``WATCHES`` match any of ``files``."""
    norm_files: list[str] = []
    for raw in files:
        p = Path(raw)
        if p.is_absolute():
            try:
                norm_files.append(p.resolve().relative_to(repo_root.resolve()).as_posix())
            except ValueError:
                norm_files.append(p.as_posix())
        else:
            norm_files.append(raw.replace("\\", "/").lstrip("./"))

    tests_dir = repo_root / "workflow-source" / "tests"
    if not tests_dir.is_dir():
        tests_dir = repo_root / "tests"

    matched_checks: list[dict[str, Any]] = []
    always_checks: list[str] = []

    for check_name, watches, all_reason in scan_check_watches(tests_dir):
        if all_reason:
            always_checks.append(check_name)
            continue
        if not watches:
            continue
        hits = [
            f for f in norm_files if any(_matches_watch(f, pat) for pat in watches)
        ]
        if hits:
            matched_checks.append({"check": check_name, "matched_files": hits})

    return {
        "files": norm_files,
        "checks": matched_checks,
        "watches_all_checks": always_checks,
    }


def build_code_map(
    repo_root: Path,
    *,
    query: str | None = None,
    include_docs: bool = False,
) -> dict[str, Any]:
    """Build a compact symbol/line index across tracked source files."""
    suffixes = set(_CODE_SUFFIXES)
    if include_docs:
        suffixes.add(".md")
    q = query.strip().lower() if query else ""

    entries: list[dict[str, Any]] = []
    for rel_posix in iter_tracked_files(repo_root):
        path = repo_root / rel_posix
        if path.suffix.lower() not in suffixes:
            continue
        try:
            source = path.read_text(encoding="utf-8")
            spans = extract_symbols(path, source)
        except Exception:
            continue

        if q:
            path_hit = q in rel_posix.lower()
            sym_list = [
                {
                    "name": s.name,
                    "kind": s.kind,
                    "lines": f"{s.start_line}-{s.end_line}",
                }
                for s in spans
                if path_hit or q in s.name.lower()
            ]
            if not path_hit and not sym_list:
                continue
        else:
            sym_list = [
                {
                    "name": s.name,
                    "kind": s.kind,
                    "lines": f"{s.start_line}-{s.end_line}",
                }
                for s in spans
            ]

        entries.append(
            {
                "path": rel_posix,
                "lines": len(source.splitlines()),
                "symbols": sym_list,
            }
        )

    return {
        "repo_root": str(repo_root),
        "query": query or "",
        "file_count": len(entries),
        "files": entries,
    }

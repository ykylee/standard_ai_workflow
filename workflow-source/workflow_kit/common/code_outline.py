"""Lightweight multi-language symbol/heading outline extractor.

Shared by ``smart_context_reader`` (Python/Go/JS/Markdown outline & extract)
and ``wk code-map`` (repository symbol index).
"""

from __future__ import annotations

import ast
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_CODE_SUFFIXES = frozenset({".py", ".go", ".js", ".mjs", ".md"})


@dataclass(frozen=True)
class SymbolSpan:
    """A single top-level symbol or Markdown heading span in a source file."""

    name: str
    kind: str
    start_line: int
    end_line: int
    signature: str


def _python_symbols(source: str) -> list[SymbolSpan]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    lines = source.splitlines()
    out: list[SymbolSpan] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno
            end = node.end_lineno or node.lineno
            sig = lines[start - 1].strip() if 0 < start <= len(lines) else node.name
            out.append(
                SymbolSpan(
                    name=node.name,
                    kind=type(node).__name__,
                    start_line=start,
                    end_line=end,
                    signature=sig,
                )
            )
    return out


def _brace_end_line(lines: list[str], start_idx: int) -> int:
    depth = 0
    seen_open = False
    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        for ch in line:
            if ch == "{":
                depth += 1
                seen_open = True
            elif ch == "}":
                depth -= 1
                if seen_open and depth <= 0:
                    return idx + 1
        if not seen_open and idx > start_idx + 2:
            return start_idx + 1
    return len(lines)


_GO_FUNC_RE = re.compile(r"^func\s+(?:\([^)]+\)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_GO_TYPE_RE = re.compile(r"^type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b")


def _go_symbols(source: str) -> list[SymbolSpan]:
    lines = source.splitlines()
    out: list[SymbolSpan] = []
    for idx, raw in enumerate(lines):
        m_func = _GO_FUNC_RE.match(raw)
        if m_func:
            end = _brace_end_line(lines, idx)
            out.append(SymbolSpan(m_func.group(1), "func", idx + 1, end, raw.strip().rstrip("{").strip()))
            continue
        m_type = _GO_TYPE_RE.match(raw)
        if m_type:
            end = _brace_end_line(lines, idx)
            out.append(SymbolSpan(m_type.group(1), "type", idx + 1, end, raw.strip().rstrip("{").strip()))
    return out


_JS_DECL_RE = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:(function)\s+([A-Za-z_$][A-Za-z0-9_$]*)|(class)\s+([A-Za-z_$][A-Za-z0-9_$]*)|const\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\()"
)


def _js_symbols(source: str) -> list[SymbolSpan]:
    lines = source.splitlines()
    out: list[SymbolSpan] = []
    for idx, raw in enumerate(lines):
        m = _JS_DECL_RE.match(raw)
        if not m:
            continue
        name = m.group(2) or m.group(4) or m.group(5)
        if not name:
            continue
        kind = m.group(1) or m.group(3) or "const"
        end = _brace_end_line(lines, idx) if "{" in raw else idx + 1
        out.append(SymbolSpan(name, kind, idx + 1, end, raw.strip().rstrip("{").strip()))
    return out


_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


def _markdown_symbols(source: str) -> list[SymbolSpan]:
    lines = source.splitlines()
    headings: list[tuple[int, int, str]] = []
    in_fence = False
    for idx, raw in enumerate(lines):
        stripped = raw.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _MD_HEADING_RE.match(raw)
        if m:
            headings.append((idx + 1, len(m.group(1)), m.group(2).strip()))

    out: list[SymbolSpan] = []
    total = len(lines)
    for i, (line_no, level, title) in enumerate(headings):
        end = total
        for next_line, next_level, _ in headings[i + 1 :]:
            if next_level <= level:
                end = next_line - 1
                break
        out.append(SymbolSpan(title, f"h{level}", line_no, max(line_no, end), f"{'#' * level} {title}"))
    return out


def extract_symbols(path: Path, source: str) -> list[SymbolSpan]:
    """Extract symbols or headings from a supported source/document file."""
    suffix = path.suffix.lower()
    if suffix == ".py":
        return _python_symbols(source)
    if suffix == ".go":
        return _go_symbols(source)
    if suffix in {".js", ".mjs"}:
        return _js_symbols(source)
    if suffix == ".md":
        return _markdown_symbols(source)
    raise ValueError(f"unsupported_suffix:{suffix}")

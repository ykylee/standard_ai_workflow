"""Project glossary parser, query helper, and path-integrity verifier."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_GLOSSARY_RELPATH = Path("docs/GLOSSARY.md")
_HEADING_RE = re.compile(r"^###\s+(.+?)\s*$")
_FIELD_RE = re.compile(r"^-\s+\*\*(별칭|정의|문서|소스|검증)\*\*:\s*(.+?)\s*$")
_CODE_PATH_RE = re.compile(r"`([^`]+)`")


@dataclass(frozen=True)
class GlossaryEntry:
    """Single domain term entry parsed from ``docs/GLOSSARY.md``."""

    term: str
    section: str
    aliases: tuple[str, ...]
    definition: str
    docs: tuple[str, ...]
    sources: tuple[str, ...]
    tests: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "term": self.term,
            "section": self.section,
            "aliases": list(self.aliases),
            "definition": self.definition,
            "docs": list(self.docs),
            "sources": list(self.sources),
            "tests": list(self.tests),
        }


def _split_paths(raw: str) -> tuple[str, ...]:
    ticks = _CODE_PATH_RE.findall(raw)
    if ticks:
        return tuple(t.strip() for t in ticks if t.strip())
    return tuple(p.strip() for p in raw.split(",") if p.strip())


def load_glossary(repo_root: Path, glossary_path: Path | None = None) -> list[GlossaryEntry]:
    """Parse ``docs/GLOSSARY.md`` into structured :class:`GlossaryEntry` items."""
    path = glossary_path or (repo_root / DEFAULT_GLOSSARY_RELPATH)
    lines = path.read_text(encoding="utf-8").splitlines()

    entries: list[GlossaryEntry] = []
    section = ""
    current_term: str | None = None
    fields: dict[str, str] = {}

    def _flush() -> None:
        if current_term is None:
            return
        aliases_raw = fields.get("별칭", "")
        aliases = tuple(a.strip() for a in aliases_raw.split(",") if a.strip())
        entries.append(
            GlossaryEntry(
                term=current_term,
                section=section,
                aliases=aliases,
                definition=fields.get("정의", "").strip(),
                docs=_split_paths(fields.get("문서", "")),
                sources=_split_paths(fields.get("소스", "")),
                tests=_split_paths(fields.get("검증", "")),
            )
        )

    for line in lines:
        if line.startswith("## "):
            _flush()
            current_term = None
            fields = {}
            section = line[3:].strip()
            continue
        m_head = _HEADING_RE.match(line)
        if m_head:
            _flush()
            current_term = m_head.group(1).strip()
            fields = {}
            continue
        if current_term is not None:
            m_field = _FIELD_RE.match(line)
            if m_field:
                fields[m_field.group(1)] = m_field.group(2)

    _flush()
    return entries


def query_glossary(
    repo_root: Path,
    *,
    query: str | None = None,
    glossary_path: Path | None = None,
) -> dict[str, Any]:
    """Search glossary entries by term, alias, or definition substring."""
    entries = load_glossary(repo_root, glossary_path=glossary_path)
    q = query.strip().lower() if query else ""
    if q:
        matched = [
            e
            for e in entries
            if q in e.term.lower()
            or any(q in a.lower() for a in e.aliases)
            or q in e.definition.lower()
        ]
    else:
        matched = entries

    return {
        "query": query or "",
        "count": len(matched),
        "entries": [e.to_dict() for e in matched],
    }


def verify_glossary(
    repo_root: Path,
    *,
    glossary_path: Path | None = None,
) -> dict[str, Any]:
    """Verify every referenced doc, source, and test path exists on disk."""
    entries = load_glossary(repo_root, glossary_path=glossary_path)
    missing: list[dict[str, str]] = []
    checked_paths = 0

    for entry in entries:
        for category, rels in (
            ("docs", entry.docs),
            ("sources", entry.sources),
            ("tests", entry.tests),
        ):
            for rel in rels:
                checked_paths += 1
                if not (repo_root / rel).exists():
                    missing.append(
                        {"term": entry.term, "category": category, "path": rel}
                    )

    return {
        "ok": len(missing) == 0 and len(entries) > 0,
        "entry_count": len(entries),
        "checked_paths": checked_paths,
        "missing": missing,
    }

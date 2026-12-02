"""Shared callable implementations for the first read-only MCP bundle."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

from workflow_kit.common.change_types import classify_impacted_doc_file
from workflow_kit.common.docs import missing_metadata_fields
from workflow_kit.common.errors import build_error_result
from workflow_kit.common.git import GitLogError, summarize_git_history
from workflow_kit.common.markdown import (
    find_broken_links,
    markdown_targets,
    rel_link_from_doc,
    resolve_relative_target,
)
from workflow_kit.common.paths import resolve_existing_path
from workflow_kit.common.project_docs import parse_backlog, task_label
from workflow_kit.common.rotation import rotate_handoff_tasks
from workflow_kit.common.state.roadmap import build_roadmap_state

DATE_NAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\.md$")


def dedupe_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        normalized = item.strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def extract_index_candidates(index_path: Path) -> list[Path]:
    candidates: list[Path] = []
    for target in markdown_targets(index_path):
        candidate = (index_path.parent / target).resolve()
        if candidate.exists() and candidate.suffix == ".md":
            candidates.append(candidate)
    return candidates


def discover_backlog_files(backlog_dir: Path) -> list[Path]:
    files = [path for path in backlog_dir.glob("*.md") if DATE_NAME_RE.search(path.name)]
    return sorted(files, key=lambda path: path.name)


def latest_backlog_payload(*, backlog_dir_path: str | None, work_backlog_index_path: str | None, tool_version: str) -> dict[str, Any]:
    warnings: list[str] = []
    candidates: list[Path] = []

    if work_backlog_index_path:
        index_path = resolve_existing_path(work_backlog_index_path)
        candidates = extract_index_candidates(index_path)
        if not candidates:
            warnings.append("backlog index 에서 링크된 backlog 후보를 찾지 못했다.")

    if not candidates and backlog_dir_path:
        backlog_dir = resolve_existing_path(backlog_dir_path)
        candidates = discover_backlog_files(backlog_dir)
        if not candidates:
            warnings.append("backlog 디렉터리에서 날짜형 markdown 파일을 찾지 못했다.")

    latest = str(candidates[-1]) if candidates else None
    return {
        "status": "ok",
        "tool_version": tool_version,
        "latest_backlog_path": latest,
        "candidates": [str(path) for path in candidates],
        "warnings": warnings,
    }


def check_doc_metadata_payload(*, doc_dir_path: str, tool_version: str) -> dict[str, Any]:
    doc_dir = resolve_existing_path(doc_dir_path)
    checked_files: list[str] = []
    missing_metadata: list[dict[str, Any]] = []

    for path in sorted(doc_dir.rglob("*.md")):
        checked_files.append(str(path))
        missing = missing_metadata_fields(path)
        if missing:
            missing_metadata.append({"path": str(path), "missing_fields": missing})

    return {
        "status": "ok",
        "tool_version": tool_version,
        "checked_files": checked_files,
        "missing_metadata": missing_metadata,
        "warnings": [],
    }


def check_doc_links_payload(*, doc_dir_path: str, tool_version: str) -> dict[str, Any]:
    doc_dir = resolve_existing_path(doc_dir_path)
    checked_files: list[str] = []
    broken_links: list[dict[str, Any]] = []

    for path in sorted(doc_dir.rglob("*.md")):
        checked_files.append(str(path))
        broken = find_broken_links(path)
        if broken:
            broken_links.append({"path": str(path), "broken_links": broken})

    return {
        "status": "ok",
        "tool_version": tool_version,
        "checked_files": checked_files,
        "broken_links": broken_links,
        "warnings": [],
    }


def suggest_impacted_docs_payload(
    *,
    changed_files: list[str],
    session_handoff_path: str | None,
    latest_backlog_path: str | None,
    work_backlog_index_path: str | None,
    tool_version: str,
) -> dict[str, Any]:
    impacted_documents: list[str] = []
    reasoning_notes: list[str] = []
    warnings: list[str] = []

    if session_handoff_path:
        impacted_documents.append(str(resolve_existing_path(session_handoff_path)))
    if latest_backlog_path:
        impacted_documents.append(str(resolve_existing_path(latest_backlog_path)))
    if work_backlog_index_path:
        impacted_documents.append(str(resolve_existing_path(work_backlog_index_path)))

    has_code_or_doc = False
    for changed in changed_files:
        kind = classify_impacted_doc_file(changed)
        reasoning_notes.append(f"`{changed}` 는 `{kind}` 유형 변경으로 해석했다.")
        if kind in {"code", "config"} and not any([session_handoff_path, latest_backlog_path, work_backlog_index_path]):
            warnings.append("코드/설정 변경이지만 상태 문서 후보 경로가 제공되지 않았다.")
        if kind in {"code", "doc"}:
            has_code_or_doc = True
        if kind == "doc":
            impacted_documents.append(changed)

    if has_code_or_doc:
        glossary_rel = Path("docs/GLOSSARY.md")
        glossary_abs: Path | None = None
        if glossary_rel.is_file():
            glossary_abs = glossary_rel
        elif session_handoff_path:
            handoff_p = Path(session_handoff_path)
            for parent in handoff_p.parents:
                cand = parent / "docs" / "GLOSSARY.md"
                if cand.is_file():
                    glossary_abs = cand
                    break
        if glossary_abs is not None:
            impacted_documents.append(glossary_abs.as_posix())
            reasoning_notes.append("코드/문서 변경에 따라 용어집 교차 인덱스(`docs/GLOSSARY.md`) 정합 확인 대상으로 포함했다.")

    return {
        "status": "ok",
        "tool_version": tool_version,
        "impacted_documents": dedupe_strings(impacted_documents),
        "reasoning_notes": reasoning_notes,
        "warnings": dedupe_strings(warnings),
    }


def check_quickstart_stale_links_payload(
    *,
    quickstart_paths: list[str],
    project_profile_path: str | None,
    session_handoff_path: str | None,
    work_backlog_index_path: str | None,
    agents_path: str | None,
    tool_version: str,
) -> dict[str, Any]:
    checked_files: list[str] = []
    broken_links: list[dict[str, Any]] = []
    missing_expected_links: list[dict[str, Any]] = []
    stale_link_warnings: list[str] = []
    reasoning_notes: list[str] = []

    resolved_quickstart_paths = [resolve_existing_path(item) for item in quickstart_paths]

    expected_targets: list[Path] = []
    for raw in (project_profile_path, session_handoff_path, work_backlog_index_path, agents_path):
        if raw:
            expected_targets.append(resolve_existing_path(raw))

    for quickstart_path in resolved_quickstart_paths:
        checked_files.append(str(quickstart_path))
        raw_targets = markdown_targets(quickstart_path)
        target_set = set(raw_targets)
        quickstart_text = quickstart_path.read_text(encoding="utf-8")

        broken: list[str] = []
        for raw_target in raw_targets:
            resolved = resolve_relative_target(quickstart_path, raw_target)
            if not resolved.exists():
                broken.append(raw_target)
        if broken:
            broken_links.append({"path": str(quickstart_path), "broken_links": sorted(set(broken))})
            stale_link_warnings.append(
                f"{quickstart_path.name} 문서에 존재하지 않는 상대 링크가 있어 quickstart 진입이 stale 되었을 가능성이 있다."
            )

        missing_for_doc: list[str] = []
        for expected in expected_targets:
            rel_target = rel_link_from_doc(quickstart_path, expected)
            if rel_target not in target_set and expected.name not in quickstart_text:
                missing_for_doc.append(rel_target)
        if missing_for_doc:
            missing_expected_links.append({"path": str(quickstart_path), "missing_targets": missing_for_doc})
            stale_link_warnings.append(
                f"{quickstart_path.name} 문서가 현재 워크플로우 핵심 진입 문서 일부를 직접 가리키지 않아 onboarding 흐름이 약할 수 있다."
            )

        reasoning_notes.append(
            f"`{quickstart_path.name}` 문서에서 상대 링크 무결성과 핵심 진입 문서 링크 존재 여부를 함께 점검했다."
        )

    return {
        "status": "ok",
        "tool_version": tool_version,
        "checked_files": checked_files,
        "broken_links": broken_links,
        "missing_expected_links": missing_expected_links,
        "stale_link_warnings": stale_link_warnings,
        "reasoning_notes": reasoning_notes,
        "warnings": [],
    }


def create_backlog_entry_payload(
    *,
    task_id: str,
    task_name: str,
    request_date: str,
    status: str | None,
    priority: str | None,
    tool_version: str,
    workspace_root: str = ".",
    wbs: str | None = None,
    wbs_exempt_reason: str | None = None,
) -> dict[str, Any]:
    # ADR-027 M-004 (스펙 §6): CLI(backlog-update)와 **같은 단일 게이트 함수**를
    # 거친다 — 판정이 두 곳이면 한 곳만 고쳐져 조용히 갈린다. roadmap 부재
    # 프로젝트는 not_applicable 로 기존 동작 그대로다.
    from workflow_kit.common.state.roadmap import evaluate_wbs_gate

    gate = evaluate_wbs_gate(
        resolve_existing_path(workspace_root),
        wbs=wbs,
        exempt_reason=wbs_exempt_reason,
    )
    if not gate.allowed:
        return {
            "status": "error",
            "tool_version": tool_version,
            "error_code": "wbs_gate_denied",
            "gate_code": gate.code,
            "gate_detail": gate.detail,
            "draft_entry": [],
            "warnings": [f"task 생성이 로드맵 게이트에 막혔다: {gate.detail}"],
        }
    # 라벨은 **정본 표에서만** 가져온다 (`TASK_FIELD_LABELS`). 여기가 리터럴을 들고
    # 있으면 정본을 바꿔도 이 자리만 옛 표기로 남는다 — MCP 번들이 만든 task 를
    # 소비자의 리더가 못 읽게 되는 갈라짐의 씨앗이다.
    draft_entry = [
        f"## {task_id} {task_name}",
        "",
        f"- {task_label('status')}: {status or 'planned'}",
        f"- {task_label('priority')}: {priority or 'high'}",
        f"- {task_label('request_date')}: {request_date}",
        *(f"- {task_label(key)}:" for key in (
            "completion_date",
            "owner",
            "host_name",
            "host_ip",
            "affected_documents",
            "summary",
            "progress",
            "done_criteria",
            "result",
            "next_step",
            "risks",
            "follow_up",
        )),
    ]
    return {
        "status": "ok",
        "tool_version": tool_version,
        "draft_entry": draft_entry,
        "gate_code": gate.code,
        "wbs": wbs,
        "warnings": (
            [f"로드맵 게이트 예외로 초안을 낸다 — 사유: {wbs_exempt_reason}"]
            if gate.code == "exempt_declared" else []
        ),
    }


def create_session_handoff_draft_payload(
    *,
    latest_backlog_path: str | None,
    git_summary: str | None = None,
    tool_version: str,
) -> dict[str, Any]:
    warnings: list[str] = []
    done_items: list[str] = []
    in_progress_items: list[str] = []

    if latest_backlog_path:
        path = resolve_existing_path(latest_backlog_path)
        backlog = parse_backlog(path)
        # backlog type 이 dict[str, object] → .get 결과 object 명시적 narrow
        backlog_ip_raw = backlog.get("in_progress_items", [])
        backlog_done_raw = backlog.get("done_items", [])
        backlog_warn_raw = backlog.get("warnings", [])
        backlog_ip = cast("list[object]", backlog_ip_raw) if isinstance(backlog_ip_raw, list) else []
        backlog_done = cast("list[object]", backlog_done_raw) if isinstance(backlog_done_raw, list) else []
        backlog_warn = cast("list[object]", backlog_warn_raw) if isinstance(backlog_warn_raw, list) else []
        in_progress_items.extend(str(item) for item in backlog_ip)
        done_items.extend(str(item) for item in backlog_done)
        warnings.extend(str(warning) for warning in backlog_warn)

    if not done_items and not in_progress_items:
        warnings.append("최신 백로그에서 진행 중이거나 완료된 작업을 찾지 못했다.")

    draft_handoff = [
        "# Session Handoff Draft",
        "",
        "- Purpose: Compact restore context for the next AI agent session.",
        "- Status: draft",
        f"- Created: {Path(latest_backlog_path).stem if latest_backlog_path else 'N/A'}",
        "",
        "## Current Focus",
        "",
        "- N/A",
        "",
    ]

    if git_summary:
        draft_handoff.extend([
            "## Git Summary",
            "",
            git_summary,
            "",
        ])

    draft_handoff.extend([
        "## Work Status",
        "",
    ])
    for item in in_progress_items:
        draft_handoff.append(f"- {item}: in_progress")
    if not in_progress_items:
        draft_handoff.append("- N/A: in_progress")

    draft_handoff.append("- N/A: blocked")
    for item in done_items:
        draft_handoff.append(f"- {item}: done")
    if not done_items:
        draft_handoff.append("- N/A: done")

    draft_handoff.extend([
        "",
        "## Next Actions",
        "",
        "- [ ] Define the next concrete task.",
        "",
        "## Risks & Blockers",
        "",
        "- N/A",
    ])

    return {
        "status": "ok",
        "tool_version": tool_version,
        "draft_handoff": draft_handoff,
        "source_context": {
            "latest_backlog_path": latest_backlog_path,
            "has_git_summary": bool(git_summary)
        },
        "warnings": warnings,
    }


def create_environment_record_stub_payload(
    *,
    hostname: str,
    os_type: str,
    tool_version: str,
) -> dict[str, Any]:
    draft_record = [
        "## 환경 및 호스트 정보",
        "",
        f"- 호스트명: {hostname}",
        f"- OS 유형: {os_type}",
        "- Python 버전: N/A",
        "- 주요 가상환경: .venv",
        "- 프로젝트 루트: N/A",
        "",
        "### 검증 도구 상태",
        "",
        "- [ ] git",
        "- [ ] python3",
        "- [ ] pip",
        "",
        "### 특이 사항",
        "",
        "- N/A",
    ]
    return {
        "status": "ok",
        "tool_version": tool_version,
        "draft_record": draft_record,
        "source_context": {"hostname": hostname, "os_type": os_type},
        "warnings": [],
    }


def summarize_git_history_payload(
    *,
    repo_path: str,
    commit_range: str,
    tool_version: str,
) -> dict[str, Any]:
    resolved_repo_path = resolve_existing_path(repo_path)
    try:
        summary_data = summarize_git_history(resolved_repo_path, commit_range)
    except GitLogError as exc:
        # git 저장소가 아닌 경로 · 풀 수 없는 범위는 '커밋 0건' 이 아니다 (TASK-2026-11-15-main-002).
        return build_error_result(
            tool_version=tool_version,
            error=str(exc),
            error_code="git_log_failed",
            warnings=[line for line in exc.stderr.splitlines()[-3:] if line.strip()],
            source_context={"repo_path": str(resolved_repo_path), "commit_range": commit_range,
                            "returncode": exc.returncode},
        )

    from dataclasses import asdict

    return {
        "status": "ok",
        "tool_version": tool_version,
        "commit_count": summary_data["commit_count"],
        "range": commit_range,
        "markdown": summary_data["markdown"],
        "entries": [asdict(e) for e in summary_data["entries"]],
        "warnings": [],
    }


def rotate_workflow_logs_payload(
    *,
    handoff_path: str,
    max_done_items: int = 10,
    tool_version: str,
) -> dict[str, Any]:
    path = resolve_existing_path(handoff_path)
    result = rotate_handoff_tasks(path, max_done_items)
    if result["status"] != "ok":
        # 오류 경로는 ErrorOutput 계약 — error · error_code · source_context 가 없으면 성공 아닌 응답이
        # output contract 위반으로 덮인다 (TASK-2026-11-04-main-002).
        return build_error_result(
            tool_version=tool_version,
            error=str(result.get("message") or result.get("reason") or "handoff 를 줄이지 못했다."),
            error_code="handoff_done_section_missing",
            warnings=["handoff 에 '최근 완료 작업' 절이 있는지 확인한다."],
            source_context={"handoff_path": str(path)},
        )

    return {
        "status": "ok",
        "tool_version": tool_version,
        "rotated": result.get("rotated", False),
        "rotated_count": result.get("rotated_count", 0),
        "remaining_count": result.get("remaining_count", 0),
        "rotated_items": result.get("rotated_items", []),
        "written_paths": [str(path)] if result.get("rotated") else [],
        "warnings": [],
    }


def assess_milestone_progress_payload(
    *,
    workspace_root: str = ".",
    tool_version: str,
    matrix_path: str | None = None,
    backlog_path: str | None = None,
) -> dict[str, Any]:
    """ADR-027 M-003: 정본은 roadmap 층이다 (roadmap/ SSOT + task `wbs:` 링크).

    이전 구현(`common.milestones` 의 데모 휴리스틱 — phase→thread 매핑 하드코딩,
    이 저장소의 maturity_matrix 전용)은 함수까지 은퇴했다 (49차 규칙).

    옛 입력(matrix_path / backlog_path)은 **받되 쓰지 않는다** — 은퇴한 인자로
    부른 호출자를 argparse 오류로 죽이면 이유를 못 듣는다 (50차 규칙, v1.3.0
    §1.5 선례). 받았다는 사실과 왜 무시되는지를 warnings 로 말한다.
    """
    deprecated_warnings: list[str] = []
    if matrix_path or backlog_path:
        deprecated_warnings.append(
            "matrix_path/backlog_path 는 deprecated 다 — 진척의 정본이 roadmap 층"
            "(ai-workflow/memory/active/roadmap/)으로 바뀌어 이 인자는 무시된다 (ADR-027). "
            "workspace_root 하나만 주면 된다."
        )
    root = resolve_existing_path(workspace_root)
    state = build_roadmap_state(root)
    if state is None:
        return {
            "status": "ok",
            "tool_version": tool_version,
            "roadmap_present": False,
            "milestone_id": None,
            "milestone_name": None,
            "progress_percentage": 0.0,
            "done_count": 0,
            "total_count": 0,
            "suggestion": "roadmap/ 이 없다 — 해당 없음. 도입은 ADR-027 / roadmap_milestone_wbs_spec.md 참조.",
            "warnings": deprecated_warnings,
        }
    current = next(
        (m for m in state.milestones if m.id == state.current_milestone_id), None
    )
    milestones_brief = [
        {
            "id": m.id,
            "sdlc_phase": m.sdlc_phase.value,
            "declared_status": m.declared_status.value,
            "derived_status": m.derived_status.value,
            "progress": round(m.progress, 4),
        }
        for m in state.milestones
    ]
    return {
        "status": "ok",
        "tool_version": tool_version,
        "roadmap_present": True,
        "milestone_id": current.id if current else None,
        "milestone_name": current.title if current else None,
        "sdlc_phase": current.sdlc_phase.value if current else None,
        "progress_percentage": round(current.progress * 100.0, 2) if current else 0.0,
        "done_count": current.done_leaves if current else 0,
        "total_count": current.total_leaves if current else 0,
        "milestones": milestones_brief,
        "issues_count": len(state.issues),
        "suggestion": (
            f"{current.id} 진행 중 — 남은 leaf {current.total_leaves - current.done_leaves}개"
            if current
            else "진행 중 마일스톤이 없다 — 로드맵에서 다음 마일스톤을 in_progress 로 선언한다."
        ),
        "warnings": deprecated_warnings,
    }


def smart_context_reader_payload(
    *,
    file_path: str,
    symbols: list[str] | None = None,
    mode: str = "extract",
    tool_version: str,
) -> dict[str, Any]:
    from workflow_kit.common.code_outline import SUPPORTED_CODE_SUFFIXES, extract_symbols

    path = resolve_existing_path(file_path)

    warnings: list[str] = []
    extracted_content: list[str] = []
    not_found_symbols: list[str] = []

    if path.suffix.lower() not in SUPPORTED_CODE_SUFFIXES:
        warnings.append(f"지원하지 않는 파일 형식입니다: {path.name}")
        return {
            "status": "error",
            "tool_version": tool_version,
            "extracted_content": [],
            "not_found_symbols": symbols or [],
            "warnings": warnings,
        }

    if mode not in {"extract", "outline"}:
        warnings.append(f"지원하지 않는 mode 입니다: {mode} (extract | outline)")
        return {
            "status": "error",
            "tool_version": tool_version,
            "extracted_content": [],
            "not_found_symbols": symbols or [],
            "warnings": warnings,
        }

    try:
        source = path.read_text(encoding="utf-8")
        spans = extract_symbols(path, source)
    except SyntaxError as e:
        warnings.append(f"구문 오류가 있어 파일을 분석할 수 없습니다: {e}")
        return {
            "status": "error",
            "tool_version": tool_version,
            "extracted_content": [],
            "not_found_symbols": symbols or [],
            "warnings": warnings,
        }
    except Exception as e:
        warnings.append(f"파일을 읽는 중 오류 발생: {e}")
        return {
            "status": "error",
            "tool_version": tool_version,
            "extracted_content": [],
            "not_found_symbols": symbols or [],
            "warnings": warnings,
        }

    lines = source.splitlines()
    found_symbols: set[str] = set()

    for span in spans:
        if not symbols or span.name in symbols:
            if mode == "outline":
                extracted_content.append(
                    f"L{span.start_line}-{span.end_line} [{span.kind}] {span.signature}"
                )
            else:
                content = "\n".join(lines[span.start_line - 1 : span.end_line])
                extracted_content.append(
                    f"--- Symbol: {span.name} ({span.kind}, L{span.start_line}-{span.end_line}) ---\n{content}"
                )
            found_symbols.add(span.name)

    if symbols:
        not_found_symbols = [s for s in symbols if s not in found_symbols]
        if not_found_symbols:
            warnings.append(f"다음 심볼을 찾을 수 없습니다: {', '.join(not_found_symbols)}")

    return {
        "status": "ok",
        "tool_version": tool_version,
        "extracted_content": extracted_content,
        "not_found_symbols": not_found_symbols,
        "warnings": warnings,
    }


def code_map_payload(
    *,
    repo_root: str | None = None,
    query: str | None = None,
    include_docs: bool = False,
    tool_version: str,
) -> dict[str, Any]:
    from workflow_kit.common.code_map import build_code_map

    root = resolve_existing_path(repo_root) if repo_root else Path.cwd()
    data = build_code_map(root, query=query, include_docs=include_docs)
    return {
        "status": "ok",
        "tool_version": tool_version,
        "warnings": [],
        **data,
    }


def tests_for_payload(
    *,
    files: list[str],
    repo_root: str | None = None,
    tool_version: str,
) -> dict[str, Any]:
    from workflow_kit.common.code_map import tests_for_files

    root = resolve_existing_path(repo_root) if repo_root else Path.cwd()
    data = tests_for_files(root, files)
    return {
        "status": "ok",
        "tool_version": tool_version,
        "warnings": [],
        **data,
    }


def glossary_lookup_payload(
    *,
    repo_root: str | None = None,
    query: str | None = None,
    verify: bool = False,
    tool_version: str,
) -> dict[str, Any]:
    from workflow_kit.common.glossary import query_glossary, verify_glossary

    root = resolve_existing_path(repo_root) if repo_root else Path.cwd()
    if verify:
        vres = verify_glossary(root)
        return {
            "status": "ok" if vres["ok"] else "error",
            "tool_version": tool_version,
            "query": query or "",
            "count": vres["entry_count"],
            "entries": [],
            "ok": vres["ok"],
            "checked_paths": vres["checked_paths"],
            "missing": vres["missing"],
            "warnings": [] if vres["ok"] else [f"누락된 용어집 경로 {len(vres['missing'])}건"],
        }
    qres = query_glossary(root, query=query)
    return {
        "status": "ok",
        "tool_version": tool_version,
        "query": qres["query"],
        "count": qres["count"],
        "entries": qres["entries"],
        "ok": True,
        "checked_paths": 0,
        "missing": [],
        "warnings": [],
    }

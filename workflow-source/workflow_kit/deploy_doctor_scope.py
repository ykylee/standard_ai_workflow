"""Project/global scope and marker drift probes for deploy_doctor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workflow_kit.bootstrap_lib.harnesses import HARNESS_SPECS
from workflow_kit.deploy_doctor_specs import GLOBAL_DECLARATION_HOMES
from workflow_kit.upgrade_diff import compare_marker, parse_version_marker, read_kit_version


def _declared_relpaths() -> dict[str, tuple[str, ...]]:
    """`HARNESS_SPECS` 에서 하네스별 산출물 경로를 **읽어** 온다.

    손 목록을 만들지 않는다 — registry 가 정본이고 이 탐침은 파생이다 (§2).
    """
    return {
        name: tuple(spec.entry_files) + tuple(spec.extra_files)
        for name, spec in HARNESS_SPECS.items()
    }


def _file_marker(path: Path) -> str | None:
    try:
        return parse_version_marker(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _file_fork(path: Path) -> str | None:
    """이 산출물이 **포크됐다고 스스로 선언**하는가 (§3 소유권 4분류)."""
    from workflow_kit.upgrade_diff import parse_fork_declaration  # noqa: PLC0415

    try:
        return parse_fork_declaration(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _resolve_kit_version(project_root: Path) -> tuple[str | None, str]:
    """비교 기준이 될 kit 버전과 **그 출처**를 함께 돌려준다.

    `ai-workflow/VERSION` 은 bootstrap 채널이 남기는 파일이라, 플러그인 채널로만
    설치한 프로젝트와 소스 저장소 자신에는 **없다**. 그때 기준을 포기하면 드리프트
    절이 통째로 죽는다 — 실제로 이 저장소에서 `CLAUDE.md` 의 마커가 `1.0.0-beta`
    (kit 은 1.2.0) 인데도 아무 말도 못 하는 상태였다. 없으면 **돌고 있는 패키지**
    버전으로 떨어지고, 출처를 출력에 밝힌다.
    """
    from_file = read_kit_version(project_root)
    if from_file is not None:
        return from_file, "ai-workflow/VERSION"
    try:
        from workflow_kit.plugin_payload import current_kit_version

        return current_kit_version(), "running package"
    except Exception:
        return None, "unknown"


def _probe_project_scope(project_root: Path) -> dict[str, Any]:
    """프로젝트에 존재하는 산출물과 그 버전 마커를 본다.

    **존재는 적용이 아니다.** 파일이 있다는 사실만으로 "이 하네스가 적용됐다" 고
    말하면 과보고가 된다 — 실측(2026-08-16): 이 저장소의 `AGENTS.md` 는 다른
    도구가 쓴 파일인데, 그 하나가 codex/grok-build/minimax-code/opencode/pi-dev
    **5개 하네스를 적용됨으로** 만들었다. 그래서 `applied_harnesses` 는 kit 소유
    표식(버전 마커, §3)이 있는 하네스만 센다. 마커가 **공유 파일**에만 있으면 그
    파일을 선언한 하네스 모두가 아니라 고유 파일로 확인된 쪽의 몫이다 — 판정
    정본은 `common.harness_presence` (TASK-2026-09-29-main-004). 적용이 아닌데
    파일이 있는 쪽은 `candidate_harnesses` 로 따로 보고한다 — 숨기지 않는다.
    """
    declared = _declared_relpaths()
    kit_version, kit_version_source = _resolve_kit_version(project_root)

    harnesses: dict[str, Any] = {}
    # 적용 판정은 정본 한 곳(`harness_presence`)이 한다 — 공유 파일(`AGENTS.md`)의
    # 마커가 그 파일을 선언한 모든 하네스를 적용됨으로 만들던 것 (main-004).
    from workflow_kit.common.harness_presence import detect_harnesses  # noqa: PLC0415

    applied, candidates = detect_harnesses(project_root)
    for harness, relpaths in sorted(declared.items()):
        present: list[dict[str, Any]] = []
        for rel in relpaths:
            path = project_root / rel
            if not path.is_file():
                continue
            record: dict[str, Any] = {"path": rel, "marker": _file_marker(path)}
            fork_note = _file_fork(path)
            if fork_note is not None:
                record["fork"] = fork_note
            present.append(record)
        if not present:
            continue
        marked = [record for record in present if record["marker"] is not None]
        harnesses[harness] = {
            "files_present": present,
            "files_declared": len(relpaths),
            "files_marked": len(marked),
        }

    return {
        "project_root": str(project_root),
        "kit_version": kit_version,
        "kit_version_source": kit_version_source,
        "applied_harnesses": sorted(applied),
        "candidate_harnesses": sorted(candidates),
        "harnesses": harnesses,
    }


# ---------------------------------------------------------------------------
# global_scope — 사용자 홈의 설치 선언
# ---------------------------------------------------------------------------


def _probe_global_scope(home: Path) -> dict[str, Any]:
    """글로벌 선언 거주지를 **읽기만** 한다 (§5.1 비침투, §5.2 report-only)."""
    homes: list[dict[str, Any]] = []
    declared_harnesses: list[str] = []
    for entry in GLOBAL_DECLARATION_HOMES:
        path = home / entry.relpath
        record: dict[str, Any] = {
            "harness": entry.harness,
            "path": str(Path("~") / entry.relpath),
            "exists": path.is_file(),
            "declares_kit": False,
        }
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                record["unreadable"] = True
            else:
                record["declares_kit"] = any(key in text for key in entry.probe_keys)
        if record["declares_kit"]:
            declared_harnesses.append(entry.harness)
        homes.append(record)

    return {
        "home": str(home),
        "declared_harnesses": sorted(declared_harnesses),
        "homes": homes,
    }


# ---------------------------------------------------------------------------
# drift — 마커 대 kit 버전, 스코프 간 어긋남
# ---------------------------------------------------------------------------


def _probe_drift(project: dict[str, Any], global_scope: dict[str, Any]) -> dict[str, Any]:
    """버전 어긋남을 보고한다 (§5.3, §7 gap 3).

    **마커가 같아도 내용이 낡을 수 있다** — 2026-08-16 에 Codex 플러그인이 정확히
    그 상태였다 (버전 `1.2.0` 동일, 페이로드만 구버전). 마커 비교는 드리프트의
    *일부*만 잡는다는 사실을 출력이 스스로 말해야 한다.
    """
    kit_version = project.get("kit_version")
    stale: list[dict[str, Any]] = []
    unmarked: list[str] = []
    forked: list[dict[str, Any]] = []

    for harness, info in sorted(project.get("harnesses", {}).items()):
        for record in info["files_present"]:
            marker = record["marker"]
            if record.get("fork") is not None:
                # 포크된 진입점은 **낡은 것이 아니라 갈라진 것**이다 (§3 소유권 4분류).
                # 여기에 "재적용 대상" 을 붙이면 그 조언이 파괴적이 된다 — 실측
                # (2026-08-20): 이 저장소의 CLAUDE.md 는 마커가 낡았고, 조언대로
                # 재적용하면 측정으로 얻은 운영 규칙 90여 줄이 TODO placeholder 로
                # 바뀐다. 마커는 그대로 실어 **어느 버전에서 갈라졌는지** 남긴다.
                forked.append(
                    {
                        "harness": harness,
                        "path": record["path"],
                        "forked_from": marker,
                        "kit_version": kit_version,
                        "note": record["fork"],
                    }
                )
                continue
            if marker is None:
                unmarked.append(record["path"])
                continue
            if kit_version is None:
                continue
            if compare_marker(marker, kit_version) < 0:
                stale.append(
                    {
                        "harness": harness,
                        "path": record["path"],
                        "marker": marker,
                        "kit_version": kit_version,
                    }
                )

    both_scopes = sorted(
        set(project.get("applied_harnesses", [])) & set(global_scope.get("declared_harnesses", []))
    )

    findings: list[str] = []
    if stale:
        findings.append(f"kit 버전보다 낡은 마커 {len(stale)}건 — 재적용 대상이다")
    if forked:
        # 발견이 아니라 **선언된 상태**다. 숨기지도 않는다 — 갈라진 시점을 같이 낸다.
        joined = ", ".join(
            f"{item['path']}(v{item['forked_from']} 에서)" for item in forked
        )
        findings.append(
            f"프로젝트가 포크한 진입 파일 {len(forked)}건 — 재적용은 **파괴적**이다: {joined}. "
            "kit 변경을 반영하려면 그 버전과 diff 해 손으로 병합한다"
        )
    if both_scopes:
        findings.append(
            f"글로벌·프로젝트 양쪽 설치 {len(both_scopes)}건 ({', '.join(both_scopes)}) — "
            "오류가 아니라 상태다. 로드는 하네스 우선순위(대개 project 우선)를 따른다"
        )
    return {
        "kit_version": kit_version,
        "stale_markers": stale,
        "forked_files": forked,
        "unmarked_files": unmarked,
        "installed_in_both_scopes": both_scopes,
        "findings": findings,
        "limitation": (
            "마커 비교는 버전이 같고 내용만 낡은 경우를 원리적으로 못 본다 — "
            "그 자리는 `content_drift` 절이 페이로드 해시로 본다 "
            "(TASK-2026-08-18-main-005)"
        ),
    }

#!/usr/bin/env python3
"""ADR-027 roadmap ↔ task 참조 무결성 + 파생 계약 검사 (M-002).

주장:
1. **이 저장소의 roadmap 은 무결하다** — dangling 0, 선언·파생 불일치 0.
2. **파생은 스펙 §7.2 그대로다**: 분모는 선언한 leaf 수(링크를 지우면 진척이
   내려가지 떠오르지 않는다), done 판정은 WBS 완료 + deliverable 실재 둘 다.
3. **불일치는 자동 수정이 아니라 보고다** — declared_derived_mismatch ·
   done_milestone_open_task · deliverable_missing · exempt_without_reason 이
   되주입에서 red 로 잡힌다.
"""
from __future__ import annotations

#: 이 검사의 입력 표면 (spec `core/test_impact_tiering_spec.md` §2).
#: 게이트 채취 실측에서 뽑아 넓은 쪽으로 올렸다 — 좁으면 meta-watch 가 red 로 잡는다.
WATCHES = (
    "ai-workflow/memory/active/*",
    "workflow-source/pyproject.toml",
    "workflow-source/workflow_kit/*",
)

import json
import sys
import tempfile
from pathlib import Path

#: 이 검사가 강제하는 정본 요구 (spec `core/test_impact_tiering_spec.md` §7).
ENFORCES = ("goal-links-must-resolve",)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from workflow_kit.common.state.roadmap import (  # noqa: E402
    build_roadmap_state,
    collect_task_wbs_links,
    generate_roadmap_state,
    resolve_task_goals,
    state_path,
)

FAILURES: list[str] = []


def _record(case: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"PASS: {case}")
    else:
        print(f"FAIL: {case}{(' — ' + detail) if detail else ''}")
        FAILURES.append(case)


INDEX_TEXT = """# Roadmap — fixture

## Milestones

- **M-001** [concept] 컨셉 — status: {m1_status}
  - path: [`./M-001-concept.md`](./M-001-concept.md)
"""

M1_TEXT = """---
id: M-001
title: 컨셉
sdlc_phase: concept
status: {m1_status}
order: 1
parallel_allowed: []
deliverables:
{deliverables}---

# M-001

## WBS

- **WBS-1.1** 컨셉 노트
- **WBS-1.2** 리뷰
"""

TASK_TEXT = """---
id: {task_id}
status: {status}
created_at: 2026-08-25
kind: generic
{extra}---

# {task_id} — fixture task
"""


def _fixture(root: Path, *, m1_status: str = "in_progress", deliverables: str = "  - README.md\n",
             tasks: list[tuple[str, str, str]] | None = None) -> Path:
    """tasks: (task_id, status, extra frontmatter lines)."""
    roadmap = root / "ai-workflow" / "memory" / "active" / "roadmap"
    roadmap.mkdir(parents=True)
    (roadmap / "index.md").write_text(INDEX_TEXT.format(m1_status=m1_status), encoding="utf-8")
    (roadmap / "M-001-concept.md").write_text(
        M1_TEXT.format(m1_status=m1_status, deliverables=deliverables), encoding="utf-8")
    (root / "README.md").write_text("fixture\n", encoding="utf-8")
    tasks_dir = root / "ai-workflow" / "memory" / "active" / "main" / "backlog" / "tasks"
    tasks_dir.mkdir(parents=True)
    for task_id, status, extra in (tasks or []):
        (tasks_dir / f"{task_id}.md").write_text(
            TASK_TEXT.format(task_id=task_id, status=status, extra=extra), encoding="utf-8")
    return root


def test_repo_roadmap_is_clean() -> None:
    """이 저장소: issue 0 — 무결성 결함을 안고 push 하지 않는다."""
    state = build_roadmap_state(REPO_ROOT)
    problems: list[str] = []
    if state is None:
        problems.append("저장소 roadmap 부재")
    elif state.issues:
        problems.append(f"issues: {[(i.code, i.detail) for i in state.issues]}")
    _record("test_repo_roadmap_is_clean", not problems, "; ".join(problems))


NESTED_M1_TEXT = """---
id: M-001
title: 컨셉
sdlc_phase: concept
status: in_progress
order: 1
parallel_allowed: []
deliverables: []
---

# M-001

## WBS

- **WBS-1.1** 부모
  - **WBS-1.1.1** 자식
- **WBS-1.2** 리뷰
"""


def test_dangling_and_non_leaf_links_detected() -> None:
    """되주입 3종: 없는 참조 → dangling, 중간 노드 참조 → not_leaf, 형식 위반 → ref_format."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), tasks=[
            ("TASK-2026-08-25-main-001", "in_progress", "wbs: M-001/WBS-1.9\n"),
            ("TASK-2026-08-25-main-002", "in_progress", "wbs: banana\n"),
            ("TASK-2026-08-25-main-003", "in_progress", "wbs: M-001/WBS-1.1\n"),
        ])
        (root / "ai-workflow" / "memory" / "active" / "roadmap" / "M-001-concept.md").write_text(
            NESTED_M1_TEXT, encoding="utf-8")
        state = build_roadmap_state(root)
        codes = [i.code for i in state.issues] if state else []
        if "wbs_dangling_link" not in codes:
            problems.append(f"dangling 미검출: {codes}")
        if "wbs_ref_format" not in codes:
            problems.append(f"형식 위반 참조 미검출: {codes}")
        if "wbs_link_not_leaf" not in codes:
            problems.append(f"중간 노드 참조 미검출: {codes}")
    _record("test_dangling_and_non_leaf_links_detected", not problems, "; ".join(problems))


def test_denominator_is_declared_leaves() -> None:
    """분모는 선언 leaf 수다 — 링크가 0 이어도 leaf 2개가 분모에 남는다 (50차 규칙)."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), tasks=[
            ("TASK-2026-08-25-main-001", "done", "wbs: M-001/WBS-1.1\n"),
        ])
        state = build_roadmap_state(root)
        m1 = state.milestones[0] if state and state.milestones else None
        if m1 is None:
            problems.append("파생 실패")
        else:
            if m1.total_leaves != 2 or m1.done_leaves != 1:
                problems.append(f"분모/분자 어긋남: {m1.done_leaves}/{m1.total_leaves} (기대 1/2)")
            if abs(m1.progress - 0.5) > 1e-9:
                problems.append(f"progress {m1.progress} ≠ 0.5")
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp))  # 링크 0
        state = build_roadmap_state(root)
        m1 = state.milestones[0] if state and state.milestones else None
        if m1 is not None and (m1.total_leaves != 2 or m1.progress != 0.0):
            problems.append(f"링크 0 인데 분모가 줄었다: {m1.done_leaves}/{m1.total_leaves}")
    _record("test_denominator_is_declared_leaves", not problems, "; ".join(problems))


def test_done_needs_wbs_and_deliverables_both() -> None:
    """done 은 WBS 완료 + deliverable 실재 **둘 다**다 — 산출물이 없으면 100% 여도 done 이 아니다."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), m1_status="done", deliverables="  - missing/file.md\n", tasks=[
            ("TASK-2026-08-25-main-001", "done", "wbs: M-001/WBS-1.1\n"),
            ("TASK-2026-08-25-main-002", "done", "wbs: M-001/WBS-1.2\n"),
        ])
        state = build_roadmap_state(root)
        codes = [i.code for i in state.issues] if state else []
        m1 = state.milestones[0] if state and state.milestones else None
        if m1 is None:
            problems.append("파생 실패")
        else:
            if m1.derived_status.value == "done":
                problems.append("산출물 부재인데 파생이 done 이다")
            if "deliverable_missing" not in codes:
                problems.append(f"deliverable_missing 미보고: {codes}")
            if "declared_derived_mismatch" not in codes:
                problems.append(f"선언 done ≠ 파생 의 불일치 미보고: {codes}")
    _record("test_done_needs_wbs_and_deliverables_both", not problems, "; ".join(problems))


def test_done_milestone_open_task_detected() -> None:
    """되주입: done 선언 마일스톤 아래 열린 task — 역행이 보고된다."""
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), m1_status="done", tasks=[
            ("TASK-2026-08-25-main-001", "done", "wbs: M-001/WBS-1.1\n"),
            ("TASK-2026-08-25-main-002", "in_progress", "wbs: M-001/WBS-1.2\n"),
        ])
        state = build_roadmap_state(root)
        codes = [i.code for i in state.issues] if state else []
        ok = "done_milestone_open_task" in codes
    _record("test_done_milestone_open_task_detected", ok, f"issues={codes}")


def test_exempt_is_counted_and_needs_reason() -> None:
    """게이트 우회는 침묵이 아니라 선언이다 — exempt 는 세어지고, 사유 없는 exempt 는 issue."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), tasks=[
            ("TASK-2026-08-25-main-001", "in_progress", "wbs: exempt\nwbs_exempt_reason: CI red 긴급 수리\n"),
            ("TASK-2026-08-25-main-002", "in_progress", "wbs: exempt\n"),
        ])
        state = build_roadmap_state(root)
        if state is None:
            problems.append("파생 실패")
        else:
            if len(state.exempt_tasks) != 2:
                problems.append(f"exempt 집계 {len(state.exempt_tasks)} ≠ 2")
            reasonless = [i for i in state.issues if i.code == "exempt_without_reason"]
            if len(reasonless) != 1:
                problems.append(f"사유 없는 exempt 검출 {len(reasonless)} ≠ 1")
    _record("test_exempt_is_counted_and_needs_reason", not problems, "; ".join(problems))


GOAL_LINK_M1_TEXT = """---
id: M-001
title: 컨셉
sdlc_phase: concept
status: in_progress
order: 1
parallel_allowed: []
deliverables: []
goals: [G1, G9]
wbs_goals:
  - WBS-1.1 -> G1
  - WBS-1.9 -> G1
---

# M-001

## WBS

- **WBS-1.1** 첫 leaf
- **WBS-1.2** 리뷰
"""

PURPOSE_TEXT = """## 1. Goals

- **G1**: 첫 목표
- **G2**: 둘째 목표
"""


def test_goal_declarations_must_reach_real_goals() -> None:
    """되주입 2종: 없는 goal 참조 → goal_dangling_link, 없는 leaf 키 → wbs_goals_dangling_node.

    선언 기반 coverage 의 사슬은 `task.wbs → milestone.goals → PURPOSE §1` 이다.
    끝 칸이 허공을 가리키면 coverage 가 **조용히 낮아진다** — 낮은 값의 원인이
    '일을 안 했다' 로 오독되므로 끊긴 링크는 issue 로 지목돼야 한다.
    """
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp))
        active = root / "ai-workflow" / "memory" / "active"
        (active / "PURPOSE.md").write_text(PURPOSE_TEXT, encoding="utf-8")
        (active / "roadmap" / "M-001-concept.md").write_text(GOAL_LINK_M1_TEXT, encoding="utf-8")
        state = build_roadmap_state(root)
        codes = [i.code for i in state.issues] if state else []
        if "goal_dangling_link" not in codes:
            problems.append(f"없는 goal(G9) 미검출: {codes}")
        if "wbs_goals_dangling_node" not in codes:
            problems.append(f"없는 leaf 키(WBS-1.9) 미검출: {codes}")
    _record("test_goal_declarations_must_reach_real_goals", not problems, "; ".join(problems))


def test_goal_source_missing_is_named_as_such() -> None:
    """PURPOSE.md 가 없으면 '전부 dangling' 이 아니라 **읽을 정본이 없다** 고 말한다.

    원인을 goal 선언 쪽으로 돌리면 고칠 자리를 오도한다.
    """
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp))
        (root / "ai-workflow" / "memory" / "active" / "roadmap" / "M-001-concept.md").write_text(
            GOAL_LINK_M1_TEXT, encoding="utf-8")
        state = build_roadmap_state(root)
        codes = [i.code for i in state.issues] if state else []
        if "goal_source_missing" not in codes:
            problems.append(f"PURPOSE 부재 미검출: {codes}")
        if "goal_dangling_link" in codes:
            problems.append("PURPOSE 부재인데 goal 선언 쪽을 지목했다 — 원인 오도")
    _record("test_goal_source_missing_is_named_as_such", not problems, "; ".join(problems))


def test_source_paths_are_posix_on_any_host() -> None:
    """roadmap_state.json 은 커밋되는 생성물이다 — 호스트마다 구분자가 바뀌면 교차 호스트 diff 가 난다.

    Windows 호스트를 흉내 낸다: relative_to 가 PureWindowsPath 를 돌려주게 하면
    `str()` 은 역슬래시를 내고 `as_posix()` 만 슬래시를 낸다.
    """
    from pathlib import PureWindowsPath
    from unittest import mock

    problems: list[str] = []
    host_path = type(Path())
    original = host_path.relative_to

    def windows_relative_to(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return PureWindowsPath(*original(self, *args, **kwargs).parts)

    with tempfile.TemporaryDirectory() as tmp:
        root = _fixture(Path(tmp), tasks=[
            ("TASK-2026-08-25-main-001", "in_progress", "wbs: exempt\nwbs_exempt_reason: 교차 호스트\n"),
        ])
        with mock.patch.object(host_path, "relative_to", windows_relative_to):
            state = build_roadmap_state(root)
        if state is None:
            problems.append("파생 실패")
        else:
            paths = [t.source_path for t in state.exempt_tasks]
            if not paths:
                problems.append("exempt task 가 집계되지 않았다")
            problems.extend(f"역슬래시 경로: {p}" for p in paths if "\\" in p)
    _record("test_source_paths_are_posix_on_any_host", not problems, "; ".join(problems))


def _multi_fixture(root: Path, specs: list[tuple[str, str, list[str]]]) -> Path:
    """specs: (id, status, parallel_allowed) — order 는 목록 순서."""
    roadmap = root / "ai-workflow" / "memory" / "active" / "roadmap"
    roadmap.mkdir(parents=True)
    index = ["# Roadmap — fixture", "", "## Milestones", ""]
    for order, (mid, status, parallel) in enumerate(specs, start=1):
        slug = f"{mid}-m{order}.md"
        index += [f"- **{mid}** [implementation] 마일스톤 {order} — status: {status}",
                  f"  - path: [`./{slug}`](./{slug})"]
        par = "".join(f"\n  - {p}" for p in parallel) or " []"
        (roadmap / slug).write_text(
            f"---\nid: {mid}\ntitle: 마일스톤 {order}\nsdlc_phase: implementation\nstatus: {status}\n"
            f"order: {order}\nparallel_allowed:{par}\ndeliverables: []\n---\n\n# {mid}\n\n## WBS\n\n"
            f"- **WBS-{order}.1** 일\n", encoding="utf-8")
    (roadmap / "index.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    return root


def test_current_milestone_skips_parallel_background() -> None:
    """스펙 §7.1 — 다른 in_progress 의 parallel_allowed 에 오른 마일스톤은 배경이다."""
    scenarios = [
        # (이름, specs, 기대 current)
        ("단독", [("M-001", "done", []), ("M-002", "in_progress", [])], "M-002"),
        ("상시 배경 1", [("M-001", "in_progress", []), ("M-002", "done", []),
                       ("M-003", "in_progress", ["M-001"])], "M-003"),
        ("배경 2단", [("M-001", "in_progress", []), ("M-002", "in_progress", ["M-001"]),
                    ("M-003", "in_progress", ["M-001", "M-002"])], "M-003"),
        ("planned 의 선언은 배경을 만들지 않는다", [("M-001", "in_progress", []),
                                              ("M-002", "planned", ["M-001"])], "M-001"),
        ("순환 → order 첫 in_progress", [("M-001", "in_progress", ["M-002"]),
                                       ("M-002", "in_progress", ["M-001"])], "M-001"),
        ("열린 것 없음", [("M-001", "done", []), ("M-002", "planned", [])], None),
    ]
    bad: list[str] = []
    for name, specs, expected in scenarios:
        with tempfile.TemporaryDirectory() as tmp:
            state = build_roadmap_state(_multi_fixture(Path(tmp), specs))
            got = state.current_milestone_id if state else "<no state>"
            if got != expected:
                bad.append(f"{name}: {got} ≠ {expected}")
    _record("current_milestone_skips_parallel_background", not bad, "; ".join(bad))


SLASH_ROADMAP_INDEX = """# Roadmap — slash branch fixture

## Milestones

- **M-022** [implementation] 슬래시 브랜치 로드맵 링크 — status: in_progress
  - path: [`./M-022-slash-branch.md`](./M-022-slash-branch.md)
"""

SLASH_ROADMAP_MILESTONE = """---
id: M-022
title: 슬래시 브랜치 로드맵 링크
sdlc_phase: implementation
status: in_progress
order: 22
parallel_allowed: []
deliverables: []
goals: [G1]
---

# M-022

## WBS

- **WBS-22.1** 슬래시 브랜치 task
- **WBS-22.2** 한 단계 브랜치 task
"""

SLASH_PURPOSE = """## 1. Goals

- **G1**: 슬래시 브랜치 목표
"""


def test_slash_branch_task_reaches_linked_task_ids_and_goals() -> None:
    """슬래시 브랜치(2단계) task 가 로드맵 링크·linked_task_ids·goal 사슬에 닿는다.

    TASK-2026-09-30-feat-auto-20260930-f3de0dba-003: 한 단계 glob 은
    `active/feat/auto-20260930-f3de0dba/` 아래 task 를 조용히 놓쳐
    `wbs:` 선언이 버려지고 leaf 파생 상태가 `planned` 에서 `done` 으로 가지 못했다.
    같은 fixture 에서 한 단계(`main`) 브랜치 링크와 형제 공유 디렉터리 decoy 를 함께 잰다.
    """
    problems: list[str] = []
    slash_id = "TASK-2026-09-30-feat-auto-20260930-f3de0dba-003"
    main_id = "TASK-2026-09-30-main-001"
    decoys = {
        "roadmap": "TASK-2026-09-30-decoy-001",
        "memory_index/entries": "TASK-2026-09-30-decoy-002",
        "environments": "TASK-2026-09-30-decoy-003",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        active = root / "ai-workflow" / "memory" / "active"
        roadmap = active / "roadmap"
        roadmap.mkdir(parents=True)
        (active / "PURPOSE.md").write_text(SLASH_PURPOSE, encoding="utf-8")
        (roadmap / "index.md").write_text(SLASH_ROADMAP_INDEX, encoding="utf-8")
        (roadmap / "M-022-slash-branch.md").write_text(SLASH_ROADMAP_MILESTONE, encoding="utf-8")

        slash_file = active / "feat" / "auto-20260930-f3de0dba" / "backlog" / "tasks" / f"{slash_id}.md"
        slash_file.parent.mkdir(parents=True)
        slash_file.write_text(
            f"---\nid: {slash_id}\nstatus: planned\nwbs: M-022/WBS-22.1\n---\n\n# {slash_id}\n",
            encoding="utf-8",
        )
        main_file = active / "main" / "backlog" / "tasks" / f"{main_id}.md"
        main_file.parent.mkdir(parents=True)
        main_file.write_text(
            f"---\nid: {main_id}\nstatus: in_progress\nwbs: M-022/WBS-22.2\n---\n\n# {main_id}\n",
            encoding="utf-8",
        )
        for rel, decoy_id in decoys.items():
            sibling = active / rel
            sibling.mkdir(parents=True, exist_ok=True)
            (sibling / f"{decoy_id}.md").write_text(
                f"---\nid: {decoy_id}\nstatus: done\nwbs: M-022/WBS-22.1\n---\n",
                encoding="utf-8",
            )

        links = {link.task_id: link for link in collect_task_wbs_links(root)}
        if slash_id not in links:
            problems.append("슬래시 브랜치 task 가 collect_task_wbs_links 에서 누락됐다")
        elif "/active/feat/auto-20260930-f3de0dba/" not in "/" + links[slash_id].source_path:
            problems.append(f"슬래시 task source_path 가 branch namespace 가 아니다: {links[slash_id].source_path}")
        if main_id not in links:
            problems.append("한 단계 브랜치(main) task 가 collect_task_wbs_links 에서 누락됐다")
        elif "/active/main/" not in "/" + links[main_id].source_path:
            problems.append(f"main task source_path 가 어긋났다: {links[main_id].source_path}")
        leaked = sorted(set(decoys.values()) & set(links))
        if leaked:
            problems.append(f"형제 디렉터리 decoy 가 링크로 오인됐다: {leaked}")

        resolution = resolve_task_goals(root)
        if resolution.goals_by_task.get(slash_id) != ["G1"]:
            problems.append(f"슬래시 task goal 사슬 미해결: {resolution.goals_by_task.get(slash_id)!r}")
        if resolution.goals_by_task.get(main_id) != ["G1"]:
            problems.append(f"한 단계 브랜치 task goal 사슬 회귀: {resolution.goals_by_task.get(main_id)!r}")

        def leaves(state):  # type: ignore[no-untyped-def]
            m22 = next((m for m in state.milestones if m.id == "M-022"), None) if state else None
            return {} if m22 is None else {node.id: node for node in m22.wbs}

        before = leaves(build_roadmap_state(root))
        leaf1 = before.get("WBS-22.1")
        leaf2 = before.get("WBS-22.2")
        if leaf1 is None or leaf1.linked_task_ids != [slash_id] or leaf1.derived_status.value != "planned":
            problems.append(f"슬래시 task 초기 leaf 상태 어긋남: {leaf1!r}")
        if leaf2 is None or leaf2.linked_task_ids != [main_id] or leaf2.derived_status.value != "in_progress":
            problems.append(f"main task leaf 상태 회귀: {leaf2!r}")

        slash_file.write_text(
            f"---\nid: {slash_id}\nstatus: done\nwbs: M-022/WBS-22.1\n---\n\n# {slash_id}\n",
            encoding="utf-8",
        )
        after = leaves(build_roadmap_state(root))
        leaf1_done = after.get("WBS-22.1")
        if leaf1_done is None or leaf1_done.linked_task_ids != [slash_id] or leaf1_done.derived_status.value != "done":
            problems.append(f"슬래시 task done 이 파생에 닿지 않았다: {leaf1_done!r}")

    _record("test_slash_branch_task_reaches_linked_task_ids_and_goals", not problems, "; ".join(problems))


def test_depth_two_branch_task_reaches_roadmap_state_json() -> None:
    """depth-2 브랜치 namespace 의 wbs 링크 task 가 roadmap_state.json linked_task_ids 로 뜬다.

    TASK-2026-09-30-feat-auto-20260930-44d69c3f-002: 한 단계 glob 은
    `active/feat/auto-20260930-44d69c3f/backlog/tasks/` 아래 task 를 놓쳐
    wbs 링크·goal coverage·파생 상태가 모두 비었다. 생성된 JSON 파일 자체를 되읽어 고정한다.
    """
    problems: list[str] = []
    task_id = "TASK-2026-09-30-feat-auto-20260930-44d69c3f-002"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        active = root / "ai-workflow" / "memory" / "active"
        roadmap = active / "roadmap"
        roadmap.mkdir(parents=True)
        (active / "PURPOSE.md").write_text(SLASH_PURPOSE, encoding="utf-8")
        (roadmap / "index.md").write_text(SLASH_ROADMAP_INDEX, encoding="utf-8")
        (roadmap / "M-022-slash-branch.md").write_text(SLASH_ROADMAP_MILESTONE, encoding="utf-8")
        task_file = active / "feat" / "auto-20260930-44d69c3f" / "backlog" / "tasks" / f"{task_id}.md"
        task_file.parent.mkdir(parents=True)
        task_file.write_text(
            f"---\nid: {task_id}\nstatus: done\nwbs: M-022/WBS-22.1\n---\n\n# {task_id}\n",
            encoding="utf-8",
        )

        links = {link.task_id: link for link in collect_task_wbs_links(root)}
        if task_id not in links:
            problems.append("depth-2 task 가 collect_task_wbs_links 에서 누락됐다")
        elif "feat/auto-20260930-44d69c3f/backlog/tasks/" not in links[task_id].source_path:
            problems.append(f"source_path 가 depth-2 namespace 가 아니다: {links[task_id].source_path}")
        if resolve_task_goals(root).goals_by_task.get(task_id) != ["G1"]:
            problems.append(f"depth-2 task goal 사슬 미해결: {resolve_task_goals(root).goals_by_task.get(task_id)!r}")

        generate_roadmap_state(root)
        state_file = state_path(root)
        if not state_file.is_file():
            problems.append(f"roadmap_state.json 이 생성되지 않았다: {state_file}")
        else:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            m22 = next((m for m in state.get("milestones", []) if m.get("id") == "M-022"), None)
            leaf = next((n for n in (m22 or {}).get("wbs", []) if n.get("id") == "WBS-22.1"), None)
            if leaf is None:
                problems.append("roadmap_state.json 에 M-022/WBS-22.1 이 없다")
            else:
                if leaf.get("linked_task_ids") != [task_id]:
                    problems.append(f"linked_task_ids 가 어긋났다: {leaf.get('linked_task_ids')!r}")
                if leaf.get("derived_status") != "done":
                    problems.append(f"depth-2 task done 이 파생에 닿지 않았다: {leaf.get('derived_status')!r}")

    _record("test_depth_two_branch_task_reaches_roadmap_state_json", not problems, "; ".join(problems))


def main() -> int:
    cases = [
        test_current_milestone_skips_parallel_background,
        test_repo_roadmap_is_clean,
        test_dangling_and_non_leaf_links_detected,
        test_denominator_is_declared_leaves,
        test_done_needs_wbs_and_deliverables_both,
        test_done_milestone_open_task_detected,
        test_exempt_is_counted_and_needs_reason,
        test_goal_declarations_must_reach_real_goals,
        test_goal_source_missing_is_named_as_such,
        test_source_paths_are_posix_on_any_host,
        test_slash_branch_task_reaches_linked_task_ids_and_goals,
        test_depth_two_branch_task_reaches_roadmap_state_json,
    ]
    for case in cases:
        case()
    total = len(cases)
    print(f"\n{total - len(FAILURES)}/{total} passed")
    if FAILURES:
        raise AssertionError(f"{len(FAILURES)} case(s) failed: {FAILURES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

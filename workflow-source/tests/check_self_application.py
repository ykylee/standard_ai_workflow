#!/usr/bin/env python3
"""이 저장소가 **자기 워크플로우를 스스로 따르는가** (v1.0.2+).

## 왜 필요한가

이 저장소는 11개 하네스용 진입점과 상태 문서 규약을 만들어 배포한다. 그런데
2026-07-27 조사에서 드러난 것은:

- 루트에 `CLAUDE.md` 도 `AGENTS.md` 도 **없었다**. 진입점을 배포하는 저장소가 자기
  진입점을 한 번도 만든 적이 없다.
- `session_handoff.md` 가 없어 `session-start` 가 `missing_required_document` 로
  **실행조차 되지 않았다**. 그런데 린터는 같은 시각 `status: ok` 였다.
- 배포본 `ai-workflow/core/` 21개 문서가 전부 정본과 갈라져 있었다.

배포하는 것을 우리가 쓰지 않으면 그것이 동작하는지 알 방법이 없다. 그래서 자기 적용을
**문서의 다짐이 아니라 검사**로 둔다 (`core/workflow_design_principles.md` §5).

## 판정 규칙

1. **원리 ↔ 검사 매핑이 실재한다** — 설계 원칙 문서 §5.1 표가 가리키는 검사 파일이
   전부 존재해야 한다. 없는 검사를 가리키는 표는 지켜지는 것처럼 보이는 장식이다.
2. **자기 진입점을 가진다** — 루트 진입점이 존재하고, 정본에서 생성된 규칙(§1 · §8)을
   담고 있어야 한다.
2b. **자기 harness 산출물을 *전부* 가진다** — `HARNESS_SPECS["claude-code"]` 가 선언한
   파일(`entry_files` + `extra_files`)이 전부 실재해야 한다. 2번만 있을 때는
   `entry_files` 한 장만 보고 있어서, `.claude/` 가 통째로 없는데도 green 이었다
   (2026-08-05). 요구 목록을 손으로 유지하면 정본과 갈라진다.
3. **자기 상태를 자기 규약대로 둔다** — 브랜치 메모리에 state / handoff / backlog 가
   모두 있어야 한다.
4. **자기 린터가 자기 저장소에서 통과한다** — issue 0.
5. **자기 session-start 가 자기 저장소에서 돈다** — `status: ok`.

**한계 (과장하지 않는다)**: 2번은 파일 내용만 본다. 실제 에이전트 세션이 그 파일을
로드하는지까지는 확인하지 못한다. 4·5번은 이 저장소의 현재 상태에 의존하므로, 소비자
프로젝트에서는 의미가 없다 — 그래서 이 검사는 배포 대상이 아니라 우리 tests/ 에만 둔다.

Test list (8 case):
1. test_principle_check_mapping_exists
2. test_repo_has_own_entrypoints
2b. test_repo_has_own_harness_overlay
2c. test_repo_has_own_mcp_config
2d. test_repo_declares_its_own_run_commands
3. test_repo_has_own_state_documents
4. test_own_linter_passes_on_own_repo
5. test_own_session_start_runs_on_own_repo

Cross-ref: `core/workflow_design_principles.md` §5, `core/global_workflow_standard.md` §8.4.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
sys.path.insert(0, str(SOURCE_ROOT))
sys.path.insert(0, str(SOURCE_ROOT / "scripts"))

from workflow_kit.bootstrap_lib.harnesses import HARNESS_SPECS  # noqa: E402
from workflow_kit.bootstrap_lib.mcp import MCP_CONFIG_RENDERERS, write_mcp_config_files  # noqa: E402
from workflow_kit.bootstrap_lib.paths import Paths  # noqa: E402
from workflow_kit.common.paths import (  # noqa: E402
    memory_active_dir,
    state_path_for_workspace,
)
from _hub_entry import hub_entry_problem  # noqa: E402
from workflow_kit.common.standard_rules import load_standard_rules  # noqa: E402
from workflow_kit.common.state.memory_index import (  # noqa: E402
    TELEMETRY_SKIP_ROOT_ENV,
    telemetry_path,
)

PRINCIPLES_DOC = SOURCE_ROOT / "core" / "workflow_design_principles.md"

#: 이 저장소가 자기 자신에게 적용하는 harness. Claude Code 로 개발하므로 claude-code.
SELF_HARNESS = "claude-code"
#: 있으면 내용까지 검증하되, 없다고 실패시키지는 않는 *다른 harness* 의 진입점.
#: `.gitignore` 의 "Workflow layer (selective tracking)" 이 이것들을 의도적으로
#: 제외하므로 요구하면 깨끗한 clone 과 CI 에서 반드시 실패한다.
OPTIONAL_ENTRYPOINTS = ("AGENTS.md", "ANTIGRAVITY.md")
LINTER = SOURCE_ROOT / "skills" / "workflow-linter" / "scripts" / "run_workflow_linter.py"
SESSION_START = SOURCE_ROOT / "skills" / "session-start" / "scripts" / "run_session_start.py"
PROFILE = REPO_ROOT / "docs" / "PROJECT_PROFILE.md"

FAILURES: list[str] = []


def _record(case: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"PASS: {case}")
    else:
        print(f"FAIL: {case}{(' — ' + detail) if detail else ''}")
        FAILURES.append(case)


def _branch_dir() -> Path:
    """이 저장소의 현재 브랜치 메모리 디렉터리."""
    return state_path_for_workspace(REPO_ROOT).parent


def _self_application_target() -> tuple[Path, str]:
    """자기 적용을 **어느 브랜치 메모리로** 검증할지 + 그 근거.

    이 검사가 묻는 것은 "이 *저장소* 가 자기 kit 을 쓰는가" 이지 "이 *브랜치* 에서
    세션을 시작한 적이 있는가" 가 아니다. 그런데 현재 브랜치 디렉터리만 보다 보니,
    **session-start 를 아직 안 돌린 새 브랜치에서는 무조건 3건이 FAIL** 했다.
    smoke 는 `branches: ["**"]` 로 모든 브랜치·PR 에서 도므로, 브랜치를 하나 따는
    순간 자기 변경과 무관하게 CI 가 red 가 된다 — 위양성을 내는 검사는 무시당하고,
    그러면 같은 검사가 잡아 줄 진짜 결함도 함께 무시된다(§2.48).

    브랜치 메모리 부재는 **결함이 아니라 선언된 상태**다(CLAUDE.md self-bootstrap:
    state.json 이 없으면 session-start 는 graceful skip 하고 scaffold 를 제안한다).
    그래서 없으면 기존 브랜치 메모리로 검증하되, **바꿔치기한 사실을 반드시 밝힌다** —
    조용히 대체하면 "이 브랜치가 자기 적용된다" 는 거짓을 말하게 된다.
    """
    current = _branch_dir()
    if (current / "state.json").is_file():
        return current, "current-branch"

    active = memory_active_dir(REPO_ROOT)
    fallbacks = sorted(
        (p.parent for p in active.rglob("state.json") if p.parent != current),
        key=lambda p: (p.name != "main", p.as_posix()),
    )
    if not fallbacks:
        return current, "none"
    chosen = fallbacks[0]
    return chosen, f"fallback:{chosen.relative_to(active).as_posix()}"


def _run_json(argv: list[str]) -> dict:
    # 자기 도구를 **실제 저장소에서** 부르므로 사용 지표(memory_index telemetry)에
    # 섞이지 않게 표식을 스스로 건다 (TASK-2026-09-23-main-018). 러너는 자식에게 이
    # 표식을 넘기지만, 이 검사는 CLAUDE.md 가 커밋 전마다 **단독으로** 돌리라는
    # 검사라 러너 밖에서 돈다 — 표식 없이 커밋마다 session-start 1건이 붙었다.
    env = {**os.environ, TELEMETRY_SKIP_ROOT_ENV: str(REPO_ROOT)}
    completed = subprocess.run(argv, cwd=REPO_ROOT, capture_output=True, text=True, env=env, encoding="utf-8", errors="replace")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"status": "error", "_stdout": completed.stdout[-400:], "_stderr": completed.stderr[-400:]}


# --- Case 1 ----------------------------------------------------------------


def test_principle_check_mapping_exists() -> None:
    if not PRINCIPLES_DOC.exists():
        _record("test_principle_check_mapping_exists", False, f"설계 원칙 문서가 없다: {PRINCIPLES_DOC}")
        return
    text = PRINCIPLES_DOC.read_text(encoding="utf-8")
    referenced = sorted(set(re.findall(r"`(tests/check_[a-z0-9_]+\.py)`", text)))
    missing = [rel for rel in referenced if not (SOURCE_ROOT / rel).exists()]
    _record(
        "test_principle_check_mapping_exists",
        bool(referenced) and not missing,
        f"참조 {len(referenced)}건 중 부재 {missing}" if missing else "매핑 표에 검사 참조가 없다",
    )


# --- Case 2 ----------------------------------------------------------------


def test_repo_has_own_entrypoints() -> None:
    rules = load_standard_rules(SOURCE_ROOT)
    verify = next((p for p in rules.principles if "검증" in p), rules.principles[0])
    # v1.1.7 (TASK-2026-08-11-main-026): §11 도 탐침한다. 이전에는 §1/§8 만 봐서,
    # §11 이전 마커를 단 낡은 루트 진입점(실측: AGENTS.md)이 그대로 통과했다 —
    # 낡은 진입점은 그 세션의 에이전트에게 낡은 규칙이다.
    memory_cmd = rules.memory_commands[0][1]
    contract_probe = rules.parse_contract[0]
    required = HARNESS_SPECS[SELF_HARNESS].entry_files
    problems: list[str] = []
    for name in (*required, *OPTIONAL_ENTRYPOINTS):
        path = REPO_ROOT / name
        if not path.exists():
            if name in required:
                problems.append(f"{name} 없음")
            continue
        text = path.read_text(encoding="utf-8")
        if hub_entry_problem(REPO_ROOT, name, text) is None:
            continue
        if verify not in text:
            problems.append(f"{name}: §1 원칙 누락")
        if rules.close_order not in text:
            problems.append(f"{name}: §8 종료 순서 누락")
        if memory_cmd not in text:
            problems.append(f"{name}: §11 메모리 갱신 경로 누락")
        if contract_probe not in text:
            problems.append(f"{name}: §11.2 파싱 계약 누락")
    _record("test_repo_has_own_entrypoints", not problems, "; ".join(problems))


# --- Case 2b ---------------------------------------------------------------


def _git_ignores(rel: str) -> bool | None:
    """`.gitignore` 정본에게 묻는다. True=무시됨, False=추적 대상, None=판정 불가.

    이름 목록으로 "이건 로컬 산출물" 을 손으로 유지하면 `.gitignore` 의 *약한 사본*
    이 되고, 사본은 반드시 갈라진다. 무엇이 추적 대상인지는 git 이 정본이다.
    """
    try:
        completed = subprocess.run(
            ["git", "check-ignore", "-q", "--", rel],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode == 0:
        return True
    if completed.returncode == 1:
        return False
    return None


def test_repo_has_own_harness_overlay() -> None:
    """자기 harness 가 *선언한 파일 전부* 가 저장소에 실재하는가.

    2026-08-05 조사에서 드러난 것: 루트 `CLAUDE.md` 는 slash command 3종을 광고하는데
    `.claude/` 디렉터리 자체가 없었다. 같은 renderer 가 한 세트로 내보내는 산출물에서
    **진입점 한 장만 가져온 상태** 였고, 이 검사의 요구 목록이 `HarnessSpec` 의 손복사본
    (`entry_files` 만 나열)이라 `extra_files` 를 아예 보지 않았다 — 그래서 green 이었다.

    이제 요구 목록을 `HARNESS_SPECS` 정본에서 파생한다. harness 에 파일이 추가되면
    이 검사가 자동으로 그것을 요구한다.
    """
    spec = HARNESS_SPECS[SELF_HARNESS]
    declared = (*spec.entry_files, *spec.extra_files)
    if not declared:
        _record("test_repo_has_own_harness_overlay", False,
                f"{SELF_HARNESS} spec 이 파일을 하나도 선언하지 않는다 — 대상 0건은 통과가 아니다")
        return

    # overlay 위임 (60차, main-010): entry 파일이 `overlay: plugin-only` 를
    # 선언하면 extra_files 는 플러그인 채널로 소비된다 — 부재가 계약이다.
    # 요구 목록에서 빼되 **조용히 넘기지 않는다** (아래 info 로 말한다).
    from workflow_kit.upgrade_diff import parse_overlay_declaration
    delegated: list[str] = []
    entry_path = REPO_ROOT / spec.entry_files[0]
    if entry_path.is_file() and parse_overlay_declaration(
        entry_path.read_text(encoding="utf-8")
    ) == "plugin-only":
        delegated = list(spec.extra_files)
        declared = tuple(spec.entry_files)
    if delegated:
        print(f"  [info] overlay plugin-only 위임으로 요구하지 않음: {delegated}")

    missing: list[str] = []
    ignored: list[str] = []
    undecided: list[str] = []
    for rel in declared:
        if (REPO_ROOT / rel).exists():
            continue
        verdict = _git_ignores(rel)
        if verdict is True:
            ignored.append(rel)
        elif verdict is False:
            missing.append(rel)
        else:
            undecided.append(rel)

    # 무시 대상은 결함이 아니지만 **조용히 넘기지 않는다** — 검사가 무엇을 안 봤는지
    # 말하지 않으면 "적용됨" 과 "면제됨" 이 같은 모양이 된다.
    if ignored:
        print(f"  [info] .gitignore 가 제외하므로 요구하지 않음: {ignored}")
    problems = [f"부재: {missing}"] if missing else []
    if undecided:
        problems.append(f"git 판정 불가(부재로 처리하지 않음, 사유 미상): {undecided}")
    _record(
        "test_repo_has_own_harness_overlay",
        not problems,
        f"{SELF_HARNESS} 가 선언한 {len(declared)}개 중 — " + "; ".join(problems),
    )


# --- Case 2c ---------------------------------------------------------------


def test_repo_has_own_mcp_config() -> None:
    """자기 harness 의 MCP 설정을 실제로 심었는가.

    `core/mcp_installation_by_harness.md` §4 는 Claude Code 행(`<root>/.mcp.json`)을
    처음부터 싣고 있었는데 **그것을 만드는 렌더러가 없었다** — 표가 존재하지 않는
    배송을 선언하고 있었다 (2026-08-05). 그리고 그 사실을 아무 검사도 묻지 않았다.

    기대 경로를 `.mcp.json` 이라고 적지 않는다. 임시 디렉터리에 실제로 한 번
    emit 시켜서 **writer 가 고르는 파일명을 배운 뒤** 저장소에 그것이 있는지 본다 —
    출력 경로를 아는 자리는 `write_mcp_config_files` 하나여야 한다.
    """
    if SELF_HARNESS not in MCP_CONFIG_RENDERERS:
        _record("test_repo_has_own_mcp_config", False,
                f"{SELF_HARNESS} 에 MCP 렌더러가 없다 — 설치 문서 §4 가 선언하는 배송이 비어 있다")
        return

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        args = argparse.Namespace(force=True, mcp_bridge="jsonrpc-bridge")
        fields = {name: target for name in Paths.__dataclass_fields__}
        emitted = write_mcp_config_files(args, Paths(**fields), [SELF_HARNESS])
        relatives = sorted(
            Path(path).relative_to(target).as_posix() for path in emitted.values()
        )

    if not relatives:
        _record("test_repo_has_own_mcp_config", False,
                f"{SELF_HARNESS} 로 emit 된 MCP 설정이 0건 — 대상 0건은 통과가 아니다")
        return
    missing = [rel for rel in relatives if not (REPO_ROOT / rel).exists()]
    _record("test_repo_has_own_mcp_config", not missing,
            f"writer 가 내놓는 {relatives} 중 부재 {missing}" if missing else "")


# --- Case 2d ---------------------------------------------------------------


def _generated_run_default_labels() -> list[str]:
    """생성기가 실제로 내는 실행 기본값 **라벨**을 파생한다.

    이 자리는 절 제목을 리터럴(`## 프로젝트 실행 기본값`)로 들고 있었다. 그런데
    생성기는 라벨 영어 전환 뒤 `## Project run defaults` 를 낸다 — 즉 이 검사는
    **CLAUDE.md 를 재적용하는 순간 red** 가 되는 잠복 결함이었고, 재적용을 한
    번도 안 해서 green 으로 남아 있었을 뿐이다. 53차 규칙 그대로다:
    *검사가 리터럴로 든 기대값은 계약이 아니라 그 시점 상수다.*

    제목은 표기 전환에 따라 갈리지만 **라벨은 두 표기에서 같다** (`install` /
    `run` / …). 그래서 제목이 아니라 라벨을 계약으로 삼고, 그 라벨조차
    생성기 원문에서 읽어 온다.
    """
    src_path = SOURCE_ROOT / "workflow_kit" / "bootstrap_lib" / "harnesses" / "claude_code.py"
    try:
        lines = src_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for index, line in enumerate(lines):
        if not line.startswith("- **") or "**" not in line[4:]:
            continue
        labels: list[str] = []
        for candidate in lines[index:]:
            if candidate.startswith("- **") and "**" in candidate[4:]:
                labels.append(candidate.split("**")[1])
                continue
            break
        # 실행 기본값 블록은 5개 라벨이 연속으로 오고 그 첫째가 install 이다.
        if len(labels) >= 5 and labels[0] == "install":
            return labels
    return []


def _run_defaults_section(text: str, first_label: str) -> str | None:
    """`- **<first_label>**:` 를 담은 `## ` 절의 본문. 없으면 None.

    절을 **제목이 아니라 내용**으로 찾는다 — 제목의 언어가 바뀌어도 계약은
    같은 자리에 있다.
    """
    needle = f"- **{first_label}**:"
    sections = text.split("\n## ")
    for section in sections:
        if needle in section:
            return section
    return None


def test_repo_declares_its_own_run_commands() -> None:
    """자기 진입점의 "프로젝트 실행 기본값" 이 placeholder 로 남아 있지 않은가.

    bootstrap 산출물은 이 자리를 `TODO: … 명령 입력` 으로 내보내고 "실제 프로젝트
    명령으로 보정 후 commit" 이라고 적는다. 그런데 **이 저장소는 그 보정을 한 번도
    하지 않았다** — 실행 기본값을 배포하는 저장소가 자기 것은 TODO 로 두고 있었다
    (2026-08-05). 새 세션은 저 자리를 읽고 명령을 찾으므로, TODO 는 "명령이 없다" 가
    아니라 **"찾지 못했다"** 로 이어진다.

    내용까지는 보지 않는다 — 명령이 실제로 도는지는 이 검사가 판정할 수 없다
    (`quick test` 는 인자 자리가 비어 있고, `install` 은 네트워크가 필요하다).
    여기서 막는 것은 **placeholder 로 되돌아가는 것** 하나다.
    """
    entry = REPO_ROOT / "CLAUDE.md"
    runbook = REPO_ROOT / "docs" / "LOCAL_GATE.md"
    if not entry.is_file():
        _record("test_repo_declares_its_own_run_commands", False, "CLAUDE.md 부재")
        return
    expected_labels = _generated_run_default_labels()
    if not expected_labels:
        _record("test_repo_declares_its_own_run_commands", False,
                "생성기에서 실행 기본값 라벨을 파생하지 못했다 — 진입점 생성 규약이 바뀌었는가")
        return
    entry_text = entry.read_text(encoding="utf-8")
    section = _run_defaults_section(entry_text, expected_labels[0])
    if section is None and "docs/LOCAL_GATE.md" in entry_text and runbook.is_file():
        section = _run_defaults_section(runbook.read_text(encoding="utf-8"), expected_labels[0])
    if section is None:
        _record("test_repo_declares_its_own_run_commands", False,
                f"CLAUDE.md 또는 연결된 LOCAL_GATE.md 에 `- **{expected_labels[0]}**:` 를 담은 `## ` 절이 없다")
        return
    labels = [line.split("**")[1] for line in section.splitlines()
              if line.startswith("- **") and "**" in line[4:]]
    absent = [label for label in expected_labels if label not in labels]
    if absent:
        _record("test_repo_declares_its_own_run_commands", False,
                f"실행 기본값에 없는 항목 {absent} — 생성기는 {expected_labels} 를 낸다")
        return
    todo = [line.split("**")[1] for line in section.splitlines()
            if line.startswith("- **") and "TODO" in line]
    _record("test_repo_declares_its_own_run_commands", not todo,
            f"placeholder 로 남은 항목 {todo}")


# --- Case 3 ----------------------------------------------------------------


def test_repo_has_own_state_documents() -> None:
    branch_dir, provenance = _self_application_target()
    if provenance == "none":
        _record("test_repo_has_own_state_documents", False,
                f"어느 브랜치에도 상태 문서가 없다 ({memory_active_dir(REPO_ROOT)})")
        return
    if provenance != "current-branch":
        print(f"  [info] 현재 브랜치({_branch_dir().name})에 상태 문서가 없어 "
              f"{provenance} 로 검증한다 — session-start 미실행 상태다")
    required = {
        "state.json": branch_dir / "state.json",
        "session_handoff.md": branch_dir / "session_handoff.md",
        "backlog/": branch_dir / "backlog",
    }
    missing = [f"{name} ({path})" for name, path in required.items() if not path.exists()]
    shared = memory_active_dir(REPO_ROOT)
    if not shared.is_dir():
        missing.append(f"active/ ({shared})")
    _record("test_repo_has_own_state_documents", not missing, "; ".join(missing))


# --- Case 4 ----------------------------------------------------------------


def test_own_linter_passes_on_own_repo() -> None:
    branch_dir, provenance = _self_application_target()
    # 경로를 **전부 명시**한다. state.json 만 넘기면 린터는 handoff/backlog 를 profile
    # 에서 *현재 브랜치* 기준으로 다시 해석하므로, fallback 대상과 갈라져
    # `missing_required_document` 가 난다 — 인자 하나만 바꾸면 나머지가 딴 데를 본다.
    backlogs = sorted((branch_dir / "backlog").glob("*.md"), reverse=True)
    argv = [
        sys.executable, str(LINTER),
        "--project-profile-path", str(PROFILE),
        "--state-json-path", str(branch_dir / "state.json"),
        "--session-handoff-path", str(branch_dir / "session_handoff.md"),
    ]
    if backlogs:
        argv += ["--latest-backlog-path", str(backlogs[0])]
    if provenance != "current-branch":
        print(f"  [info] 린터를 {provenance} 의 문서로 실행한다")
    result = _run_json(argv)
    issues = result.get("issues", [])
    _record(
        "test_own_linter_passes_on_own_repo",
        result.get("status") in ("ok", "success") and not issues,
        f"status={result.get('status')} issues={[i.get('code') for i in issues][:3]}",
    )


# --- Case 5 ----------------------------------------------------------------


def test_own_session_start_runs_on_own_repo() -> None:
    branch_dir, _ = _self_application_target()
    backlogs = sorted((branch_dir / "backlog").glob("*.md"), reverse=True)
    if not backlogs:
        _record("test_own_session_start_runs_on_own_repo", False, "backlog 문서가 없어 실행할 수 없다")
        return
    events = telemetry_path(REPO_ROOT)
    before = _line_count(events)
    result = _run_json([
        sys.executable, str(SESSION_START),
        "--session-handoff-path", str(branch_dir / "session_handoff.md"),
        "--work-backlog-index-path", str(backlogs[0]),
        "--project-profile-path", str(PROFILE),
    ])
    grew = _line_count(events) - before
    _record(
        "test_own_session_start_runs_on_own_repo",
        result.get("status") in ("ok", "success") and grew == 0,
        f"status={result.get('status')} error={result.get('error_code') or result.get('error')} "
        f"telemetry +{grew}줄 (검사 실행은 사용 지표가 아니다 — 0 이어야 한다)",
    )


def _line_count(path: Path) -> int:
    """없으면 0. 같은 시각의 실제 세션이 쓰면 늘 수 있다 — 드물고, 그때는 재실행."""
    try:
        with path.open("rb") as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0


def main() -> int:
    # 케이스 목록이 곧 총계다. `total` 을 따로 두면 손복사본이 되고, 실제로
    # case 를 하나 늘렸을 때 `total = 5` 가 그대로 남아 "3/5" 처럼 갈라졌다.
    cases = (
        test_principle_check_mapping_exists,
        test_repo_has_own_entrypoints,
        test_repo_has_own_harness_overlay,
        test_repo_has_own_mcp_config,
        test_repo_declares_its_own_run_commands,
        test_repo_has_own_state_documents,
        test_own_linter_passes_on_own_repo,
        test_own_session_start_runs_on_own_repo,
    )
    for case in cases:
        case()
    total = len(cases)
    print(f"\n{total - len(FAILURES)}/{total} passed")
    if FAILURES:
        raise AssertionError(f"{len(FAILURES)} case(s) failed: {FAILURES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

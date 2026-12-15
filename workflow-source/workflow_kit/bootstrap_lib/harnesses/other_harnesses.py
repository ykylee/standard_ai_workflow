"""Aider, Goose, Custom, CodeWhale, and Mavis harness renderers."""

from __future__ import annotations

import argparse

from workflow_kit.bootstrap_lib.harnesses import register_harness_builder
from workflow_kit.bootstrap_lib.paths import (
    Paths,
)
from workflow_kit.bootstrap_lib.writes import write_text
from workflow_kit.common.standard_rules import (
    find_memory_command,
    load_standard_rules,
    render_entrypoint_rules,
    render_memory_update_section,
)


def render_aider_conventions(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``CONVENTIONS.md`` (Aider 진입점) + .aider/conventions.md 동일.

    Aider 는 ``--read`` flag 또는 ``.aider.conf.yml`` 의 ``read`` list 에 등록된
    파일을 자동 read. CONVENTIONS.md 를 root 와 .aider/ 양쪽에 emit 하면
    Aider 의 default 동작과 ``.aider.conf.yml`` 명시 read 둘 다 cover.
    """
    _STANDARD_RULES = render_entrypoint_rules()
    return f"""# Aider Conventions (CONVENTIONS.md)

- **Role**: the conventions document Aider *reads automatically at session start* in this repository.
- **Location**: both the root `CONVENTIONS.md` and `.aider/conventions.md` (identical content).
- Aider reads the root `CONVENTIONS.md` automatically (when it is listed in `read:` in `.aider.conf.yml`).
- Audience: Aider, repository maintainer
- Last updated: {args.today}

## Standard AI workflow entry

This project follows the standard AI workflow. Read in this order:

1. `ai-workflow/memory/active/<branch>/state.json`
2. `ai-workflow/memory/active/<branch>/sessions`
3. `ai-workflow/memory/active/<branch>/backlog`
4. `docs/PROJECT_PROFILE.md`
5. (if present) `ai-workflow/memory/active/PURPOSE.md`

{_STANDARD_RULES}

## Reporting rules

- Report to the user in Korean; keep code, commands, paths, and configuration keys verbatim
- Keep only the *facts the next session actually needs* in the handoff and backlog

## Aider-specific config

- Confirm `CONVENTIONS.md` is listed in `read:` in `.aider.conf.yml`
- Commit messages: Korean with English technical terms
- On a weak-model fallback (3.5 / 4o-mini), read this file first — it is the light one

## Read next

- `harnesses/aider/apply_guide.md` (apply procedure)
- `ai-workflow/README.md`
"""


def render_aider_config_example(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.aider.conf.yml.example`` (Aider 가 자동 read 하는 파일 목록)."""
    return f"""# Aider config example (v0.10.2+)
#
# The file list Aider reads in this project, plus model settings.
# Usage: `cp .aider.conf.yml.example .aider.conf.yml`, then edit as needed.

# Conventions / workflow documents to auto-read
read:
  - CONVENTIONS.md
  - ai-workflow/memory/active/<branch>/state.json
  - ai-workflow/memory/active/<branch>/sessions
  - ai-workflow/memory/active/<branch>/backlog
  - docs/PROJECT_PROFILE.md
  - ai-workflow/memory/active/PURPOSE.md

# model: default
model: claude-3-5-sonnet-20241022

# weak model (commit message + lint)
weak-model: claude-3-5-haiku-20241022

# auto-commit
auto-commits: false
# Let Aider write only the *commit message*; a reviewer decides the actual commit

# commit message language: Korean
commit-language: ko

# lint command (smoke test)
lint-cmd: {context.get('smoke_check_command', 'echo TODO: lint command')}

# test command
test-cmd: {context.get('quick_test_command', 'echo TODO: test command')}
"""


def write_aider_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate Aider harness overlay files (v0.10.2+)."""
    generated: dict[str, str] = {}
    conventions = paths.target_root / "CONVENTIONS.md"
    aider_conventions = paths.target_root / ".aider" / "conventions.md"
    aider_config = paths.target_root / ".aider.conf.yml.example"

    body = render_aider_conventions(args, context)
    write_text(conventions, body, force=args.force, rel_to=paths.target_root)
    generated["aider_conventions_root"] = str(conventions)
    write_text(aider_conventions, body, force=args.force, rel_to=paths.target_root)
    generated["aider_conventions_aider_dir"] = str(aider_conventions)
    write_text(aider_config, render_aider_config_example(args, context), force=args.force, rel_to=paths.target_root)
    generated["aider_config_example"] = str(aider_config)

    return generated


# ---------------------------------------------------------------------------
# Goose adapter (v0.10.2+)
# ---------------------------------------------------------------------------
def render_goose_config(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.goose/config.yaml`` (Goose extension 등록 config).

    명령 문자열은 전부 정본 §11.1 에서 꺼낸다 (`find_memory_command`) — 여기 박힌
    `wk …` 손 사본이 §11.1 개명 시 낡던 결함(TASK-026)과, `on_session_end` 가
    존재하지 않는 `skills/` 경로 + 없는 플래그를 부르던 결함(TASK-022 잔여)의 처방.
    """
    rules = load_standard_rules()
    session_start_cmd = find_memory_command(rules, "Restore session-start baseline")
    backlog_update_cmd = find_memory_command(rules, "Register / update a task")
    doc_sync_cmd = find_memory_command(rules, "Sync affected documents")
    refresh_state_cmd = find_memory_command(rules, "Regenerate state.json")
    return f"""# Goose config (v0.10.2+)
#
# Goose enters the workflow through extension registration. This config registers the
# *key entry points* of standard_ai_workflow as Goose pre/post hooks.
# Usage: Goose loads it automatically (or `goose config load`).

version: 1
project:
  name: {context.get('project_name', 'TODO')}
  workflow: standard-ai-workflow

# Register the standard AI workflow entry points
entry_points:
  session_start:
    description: "restore the state.json + handoff + work_backlog baseline"
    command: "{session_start_cmd}"
    trigger: on_session_start
  backlog_update:
    description: "register/update a task + scope-creep warning"
    command: "{backlog_update_cmd}"
    trigger: manual
  doc_sync:
    description: "sync affected documents (advisory)"
    command: "{doc_sync_cmd}"
    trigger: manual

# This project's *entry documents* (Goose reads them at startup)
read_files:
  - ai-workflow/memory/active/<branch>/state.json
  - ai-workflow/memory/active/<branch>/sessions
  - ai-workflow/memory/active/<branch>/backlog
  - docs/PROJECT_PROFILE.md
  - ai-workflow/memory/active/PURPOSE.md

# Goose *pre/post hooks* — regenerate state.json at session close (canonical §11)
hooks:
  on_session_end:
    - "{refresh_state_cmd}"

# language: Korean
language: ko
"""


def write_goose_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate Goose harness overlay files (v0.10.2+)."""
    generated: dict[str, str] = {}
    goose_config = paths.target_root / ".goose" / "config.yaml"

    write_text(goose_config, render_goose_config(args, context), force=args.force, rel_to=paths.target_root)
    generated["goose_config"] = str(goose_config)

    return generated


# ---------------------------------------------------------------------------
# Custom adapter (v0.10.2+) — a *neutral* adapter the caller wires up
# ---------------------------------------------------------------------------
def render_custom_skill_template(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.workflow-kits/custom/SKILL.md`` (custom adapter 의 *neutral* 진입점).

    Custom adapter 는 *어떤 특정 하네스에도 종속되지 않는* 중립 진입점.
    Caller 가 자사의 internal harness / IDE / CLI 에 맞게 wire-up.
    """
    return f"""# Custom Workflow Kit Skill Template (v0.10.2+)

- **Role**: the *neutral entry point* of the standard AI workflow — the caller wires it up to
  their own harness / IDE / CLI. This file is a *reference template* only; no tool loads it automatically.
- **Location**: `.workflow-kits/custom/SKILL.md`
- Audience: custom harness users (callers)
- Last updated: {args.today}

## Entry contract

This skill's *contract* matches the output schemas of the three standard AI workflow skills:

1. **session-start**: restore the baseline from `state.json` + `session_handoff.md` + `work_backlog.md` + `PROJECT_PROFILE.md` + `PURPOSE.md` (if present). Report, in Korean, a one-line summary, 3–5 next-task candidates, and the recommended next action.
2. **backlog-update**: register/update today's task + scope-creep warning (matched against PURPOSE.md §3 excluded areas). Four task states (`planned` / `in_progress` / `blocked` / `done`).
3. **doc-sync**: identify affected documents + candidate anchor updates (advisory).

## Caller wire-up examples

Import, include, or reference this file from your own harness / IDE / CLI.

```bash
# e.g. an in-house internal CLI
ln -s .workflow-kits/custom/SKILL.md ~/.internal-cli/standard-ai-workflow.md
```

```python
# e.g. loading this file as a *reference doc* from an in-house Python tool
with open(".workflow-kits/custom/SKILL.md") as f:
    workflow_skill = f.read()
# → append to the caller tool's system prompt
```

## self-bootstrap (when PURPOSE.md / state.json are absent)

When this skill's caller invokes session-start:
1. `state.json` missing → create an empty placeholder and offer to scaffold it
2. `PURPOSE.md` missing → 4-element placeholder + suggest a light `init` call
3. `work_backlog.md` missing → empty index + guidance for registering the first task

{render_memory_update_section()}

## Read next

- `harnesses/custom/apply_guide.md` (caller wire-up procedure)
- `ai-workflow/README.md`
"""


def write_custom_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate the standard entry and conflict-free caller customization layers."""
    generated: dict[str, str] = {}
    custom_skill = paths.target_root / ".workflow-kits" / "custom" / "SKILL.md"

    write_text(custom_skill, render_custom_skill_template(args, context), force=args.force, rel_to=paths.target_root)
    generated["custom_skill_template"] = str(custom_skill)

    custom_root = paths.target_root / ".workflow-kits" / "custom"
    standard_entry = custom_root / "standard" / "ENTRY.md"
    write_text(
        standard_entry,
        f"""# Standard workflow entry (kit managed)

이 파일은 standard-ai-workflow 업데이트가 관리합니다. 적용처별 지침은 `../project/INSTRUCTIONS.md`,
이 환경에서만 필요한 지침은 `../local/INSTRUCTIONS.md` 에 작성하세요.

## Load order

1. `ENTRY.md` (this file)
2. `../project/INSTRUCTIONS.md` (tracked, project-owned)
3. `../local/INSTRUCTIONS.md` (ignored, machine-only)

프로젝트와 로컬 지침은 이 순서로 함께 읽고 적용합니다. 프로젝트 지침은 표준 규칙을
구체화하고, 로컬 지침은 해당 환경의 경로·도구 설정을 보탭니다. 충돌 시 안전하고
더 제한적인 규칙을 따르며, 프로젝트 전체에 영향을 주는 변경은 project 파일에 둡니다.

## Harness integration

자체 하네스의 system prompt 또는 instruction loader 에 위 파일을 순서대로 추가하세요.
경로는 저장소 루트 기준 상대경로입니다. 하네스별 자동 로딩 파일을 이 디렉터리에
생성하지 마세요. bootstrap 업데이트와 적용처의 Git 변경이 분리됩니다.

`../SKILL.md` 는 구버전 호환 참조 파일입니다. 새 연결은 이 파일을 사용하세요.
""",
        force=args.force,
        rel_to=paths.target_root,
    )
    generated["custom_standard_entry"] = str(standard_entry)

    project_instructions = custom_root / "project" / "INSTRUCTIONS.md"
    write_text(
        project_instructions,
        """# Project custom harness instructions

이 파일은 적용처 저장소가 소유합니다. bootstrap/update 는 기존 내용을 덮어쓰지 않습니다.
팀 공통 규칙, 하네스 사용 방법, 저장소별 금지/필수 조건을 여기에 작성하세요.

## Project rules

- TODO: 프로젝트 고유 규칙을 작성하세요.

## Harness wiring

`../standard/ENTRY.md` 다음에 이 파일과 `../local/INSTRUCTIONS.md` 를 읽도록 연결하세요.
""",
        force=args.force,
        rel_to=paths.target_root,
    )
    generated["custom_project_instructions"] = str(project_instructions)

    local_root = custom_root / "local"
    local_root.mkdir(parents=True, exist_ok=True)
    local_ignore = local_root / ".gitignore"
    write_text(local_ignore, "*\n!.gitignore\n", force=args.force, rel_to=paths.target_root)
    generated["custom_local_gitignore"] = str(local_ignore)
    local_instructions = local_root / "INSTRUCTIONS.md"
    write_text(
        local_instructions,
        """# Local custom harness instructions

이 파일은 현재 개발 환경 전용이며 Git 에 포함되지 않습니다. 사용자별 경로, 로컬 도구
호출 방식 등 비밀이 아닌 환경 메모를 작성하세요. 토큰·비밀번호·개인 키는 여기에 두지 마세요.
""",
        force=args.force,
        rel_to=paths.target_root,
    )
    generated["custom_local_instructions"] = str(local_instructions)

    return generated


def render_codewhale_skill(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.codewhale/skills/codewhale-workflow/SKILL.md`` (CodeWhale 진입점).

    CodeWhale 의 Constitution 은 이미 검증/병렬화/컨텍스트 관리/계획 수립 규칙을
    내장하므로, 본 skill 은 *additive rule* 만 포함 — Constitution 과 중복되는
    규칙은 의도적으로 제외.
    """
    # Ensure smoke check has a sensible default
    smoke_check = str(context['smoke_check_command'])
    if "TODO" in smoke_check:
        if context['primary_stack'] == 'python':
            smoke_check = "python3 --version"
        elif context['primary_stack'] == 'node':
            smoke_check = "node --version"

    _STANDARD_CLOSE_ORDER = load_standard_rules().close_order
    return f"""# CodeWhale Standard AI Workflow Skill

- Skill name: `codewhale-workflow`
- Purpose: provide the additive rules for running the standard AI workflow inside CodeWhale.
- Scope: session start order, Korean reporting, backlog/handoff management, project-profile-driven exploration
- Audience: CodeWhale agent, repository maintainer
- Status: draft
- Last updated: {args.today}
- Related: `ai-workflow/memory/active/<branch>/state.json`, `ai-workflow/memory/active/<branch>/sessions`, `ai-workflow/memory/active/<branch>/backlog`, `docs/PROJECT_PROFILE.md`

## Important — relationship to the Constitution

CodeWhale's Constitution (Articles I–VIII) already embeds the rules below, so this skill
**does not repeat them**:

- Never declare done without verification → Constitution Article II (Verification)
- Parallel execution / independent-work fan-out → Constitution Article III (Momentum)
- Context management / plan pattern → Constitution Regulations
- Sub-agent delegation strategy → Constitution Regulations (Orchestration)
- Execution discipline (tool usage, scope discipline) → Constitution Statutes

This skill injects only the **workflow-specific value** the Constitution does not provide.

## 1. Session start order

At CodeWhale session start, read the workflow state docs in this order:

1. `ai-workflow/memory/active/<branch>/state.json` — the current baseline
2. `ai-workflow/memory/active/<branch>/sessions` — the previous session's handoff
3. `ai-workflow/memory/active/<branch>/backlog` — the work backlog index
4. `docs/PROJECT_PROFILE.md` — project-specific rules
5. (if present) `ai-workflow/memory/active/PURPOSE.md` — the project's purpose

## 2. Language and reporting

- Write user-facing work reports, status summaries, document drafts, handoff, and backlog updates in **Korean**.
- Keep code, commands, file paths, configuration keys, and external product names verbatim.
- Follow the Constitution Statutes' language rule (match the user's message language), but this section wins for user-facing deliverables.

## 3. Task status values

| Status | Meaning |
| --- | --- |
| `planned` | Ready to start, not yet underway |
| `in_progress` | Being worked on in this session or continuing into the next |
| `blocked` | Cannot proceed — external dependency or pending decision |
| `done` | Meets its completion criteria and has verification evidence |

## 4. Memory layers

- `ai-workflow/memory/active/` — workflow state docs (source of truth for session restore, backlog status, handoff)
- The `docs/...` paths in `PROJECT_PROFILE.md` — where the real project documents live
- `ai-workflow/` is a **meta layer** for session restore and workflow state. Exclude it from ordinary project code/document exploration.

## 5. Session close

{_STANDARD_CLOSE_ORDER}

1. **Update memory**: update `state.json`, `session_handoff.md`, `work_backlog.md`
2. **Final verification**: run `workflow-linter` (document consistency)
3. Write the **next-session starting point** and a **close summary** into the handoff
4. **commit + push**: a single commit that includes the memory update

## 6. Backlog management

- Minimum fields per work item: name, status, priority, requested date, completed date, owner, host name, host IP, affected documents, description, progress, completion criteria, result, next-session starting point, remaining risks, follow-up
- Dated backlog: `ai-workflow/memory/active/<branch>/backlog/YYYY-MM-DD.md`

## 7. Default verification commands

```bash
# smoke check
{smoke_check}
# lint
{context.get('lint_command', 'echo TODO: lint command')}
# type check
{context.get('type_check_command', 'echo TODO: type check command')}
# quick test
{context.get('quick_test_command', 'echo TODO: quick test command')}
```

## 8. CodeWhale-specific operation

- CodeWhale's `agent` tool (explore/plan/review/implementer/verifier) lines up with the worker split in the workflow agent topology.
- The main orchestrator (parent) stays on coordination, integration, and user reporting, and delegates bulk exploration, implementation, and verification to sub-agents.
- Per Constitution Article VII (Domain Context), this workflow acts as CodeWhale's operating context.

{render_memory_update_section()}

## Read next

- `ai-workflow/README.md`
- `harnesses/codewhale/apply_guide.md`
- `workflow-source/core/workflow_harness_distribution.md` (CodeWhale section)
"""


def write_codewhale_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate CodeWhale harness overlay files (v0.10.4+).

    CodeWhale 의 진입점 = ``.codewhale/skills/codewhale-workflow/SKILL.md``
    (project-local skill). Constitution 이 이미 검증/병렬화/컨텍스트 관리 규칙을
    내장하므로, 단일 skill 파일만 emit.
    """
    generated: dict[str, str] = {}

    codewhale_root = paths.target_root / ".codewhale" / "skills" / "codewhale-workflow"
    skill_file = codewhale_root / "SKILL.md"

    write_text(skill_file, render_codewhale_skill(args, context), force=args.force, rel_to=paths.target_root)
    generated["codewhale_skill"] = str(skill_file)

    return generated


def write_mavis_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """mavis 데스크탑 런타임 — project-local 산출물 0.

    mavis 는 *글로벌 한 곳* (``~/.minimax/mcp/mcp.json``) 만 읽으므로 본
    builder 는 no-op. ``--enable-mcp`` 와 함께 호출될 때
    :func:`bootstrap_lib.mcp.write_mavis_global_mcp_files` 가 별도 진입으로
    글로벌 merge 를 맡는다 (메인 bootstrap CLI).
    """
    return {}


register_harness_builder("aider", write_aider_harness_files)
register_harness_builder("goose", write_goose_harness_files)
register_harness_builder("custom", write_custom_harness_files)
register_harness_builder("codewhale", write_codewhale_harness_files)
register_harness_builder("mavis", write_mavis_harness_files)

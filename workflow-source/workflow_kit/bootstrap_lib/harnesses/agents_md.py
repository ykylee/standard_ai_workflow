"""AGENTS.md-based harness renderers (antigravity, codex, pi-dev)."""

from __future__ import annotations

import argparse
from pathlib import Path

from workflow_kit.bootstrap_lib.harnesses import register_harness_builder
from workflow_kit.bootstrap_lib.harnesses.entry_sections import language_section, read_first_section
from workflow_kit.bootstrap_lib.paths import (
    Paths,
    codex_config_example_path,
)
from workflow_kit.bootstrap_lib.writes import write_text
from workflow_kit.common.standard_rules import (
    load_standard_rules,
    render_entrypoint_rules,
)

#: pi-dev 전용 장의 제목 — 합쳐졌는지 판정하는 표식이자 idempotency key.
PI_DEV_SUPPLEMENT_HEADING = "# Pi Coding Agent Profile (pi-dev only)"


def antigravity_agents_path(paths: Paths) -> Path:
    return paths.target_root / "ANTIGRAVITY.md"


def render_antigravity_agents(args: argparse.Namespace, paths: Paths, context: dict[str, object]) -> str:
    harness_note = (
        "This draft reflects an analysis of the existing codebase. The inferred commands and document paths may need to be corrected against the real repository."
        if args.adoption_mode == "existing"
        else "This is a new-project draft. Verify that the project's own run commands and document structure are correct."
    )
    # Ensure smoke check has a sensible default if still TODO
    smoke_check = str(context['smoke_check_command'])
    if "TODO" in smoke_check:
        if context['primary_stack'] == 'python':
            smoke_check = "python3 --version"
        elif context['primary_stack'] == 'node':
            smoke_check = "node --version"

    _STANDARD_RULES = render_entrypoint_rules()
    _READ_FIRST = read_first_section(extra=())
    _LANGUAGE = language_section()
    return f"""# ANTIGRAVITY.md

- Purpose: Provide the workflow entry rules and core working principles Antigravity should read first in this repository.
- Scope: session restore, the order to consult workflow state docs, user-facing report language, default run/verify commands
- Audience: Antigravity, repository maintainer, workflow designer
- Status: draft
- Last updated: {args.today}
- Related: `ai-workflow/memory/active/<branch>/state.json`, `ai-workflow/memory/active/<branch>/sessions`, `ai-workflow/memory/active/<branch>/backlog`, `docs/PROJECT_PROFILE.md`

{_READ_FIRST}

{_STANDARD_RULES}

{_LANGUAGE}

## Project run defaults

- Install: `{context['install_command']}`
- Run locally: `{context['run_command']}`
- Quick test: `{context['quick_test_command']}`
- Isolated test: `{context['isolated_test_command']}`
- Smoke check: `{smoke_check}`

## Antigravity-specific working principles

### 1. Using Artifacts (work evidence)
The Antigravity agent manages every significant decision and result as an Artifact.
- **Implementation Plan**: before any complex change, write a plan document so the intent is shared.
- **Task List**: break the work into units and record progress as it happens.
- **Walkthrough**: after finishing, submit a summary of the changes and the verification results.

### 2. Browser integration and sub-agents
When UI verification or external environment manipulation is needed, use the dedicated **browser sub-agent** rather than driving tools directly, and capture screenshots and recordings as evidence.

### 3. Workflow skill integration
Treat the tools under `ai-workflow/skills/` and `scripts/` as Antigravity **Specialized Skills**. For complex state updates or backlog sync, call those tools rather than editing files by hand.

## Documentation conventions

- Documentation home: `{context['doc_home']}`
- Operations docs: `{context['operations_dir']}`
- Backlog location: `{context['backlog_dir']}`
- Session handoff: `{context['session_doc_path']}`

## Antigravity notes

- Antigravity reads `ANTIGRAVITY.md` at the project root, so start policy here and defer operational detail to the `ai-workflow/` documents.
- Treat instructions written in `ANTIGRAVITY.md` as strong directives that take precedence over the system prompt.
- Where possible, keep the main agent on coordination and integration, and split bounded read/write/verify work into an appropriate sub-agent such as the browser sub-agent.
- Hand each sub-agent an explicit scope and exit condition, and collect only the key facts and results back into the main agent.
- {harness_note}
"""


def render_codex_agents(args: argparse.Namespace, paths: Paths, context: dict[str, object]) -> str:
    harness_note = (
        "This draft reflects an analysis of the existing codebase. The inferred commands and document paths may need to be corrected against the real repository."
        if args.adoption_mode == "existing"
        else "This is a new-project draft. Verify that the project's own run commands and document structure are correct."
    )
    # Ensure smoke check has a sensible default if still TODO
    smoke_check = str(context['smoke_check_command'])
    if "TODO" in smoke_check:
        if context['primary_stack'] == 'python':
            smoke_check = "python3 --version"
        elif context['primary_stack'] == 'node':
            smoke_check = "node --version"

    _STANDARD_RULES = render_entrypoint_rules()
    _READ_FIRST = read_first_section(extra=())
    _LANGUAGE = language_section()
    return f"""# AGENTS.md

- Purpose: Provide the workflow entry rules and core working principles Codex should read first in this repository.
- Scope: session restore, the order to consult workflow state docs, user-facing report language, default run/verify commands
- Audience: Codex, repository maintainer, workflow designer
- Status: draft
- Last updated: {args.today}
- Related: `ai-workflow/memory/active/<branch>/state.json`, `ai-workflow/memory/active/<branch>/sessions`, `ai-workflow/memory/active/<branch>/backlog`, `docs/PROJECT_PROFILE.md`

{_READ_FIRST}

{_STANDARD_RULES}

{_LANGUAGE}

## Project run defaults

- Install: `{context['install_command']}`
- Run locally: `{context['run_command']}`
- Quick test: `{context['quick_test_command']}`
- Isolated test: `{context['isolated_test_command']}`
- Smoke check: `{smoke_check}`

## Documentation conventions

- Documentation home: `{context['doc_home']}`
- Operations docs: `{context['operations_dir']}`
- Backlog location: `{context['backlog_dir']}`
- Session handoff: `{context['session_doc_path']}`

## Codex notes

- Codex reads `AGENTS.md` at the project root, so start policy here and defer operational detail to the `ai-workflow/` documents.
- For OpenAI-related questions, prefer a setup that consults the OpenAI documentation MCP first.
- Where possible, keep the main agent on coordination and integration, and split bounded read/write/verify work into worker-style sub-agents.
- Hand each worker its owned files and exit condition explicitly, and collect only the key facts and results back into the main agent.
- When running `main` and `small` models together, it is more efficient to put the main agent on hard judgment and integration, and workers on bounded-scope exploration, drafting, and verification.
- {harness_note}
"""


def render_codex_config_example() -> str:
    return """# Merge this into ~/.codex/config.toml if you want Codex-wide defaults.

[mcp_servers.openaiDeveloperDocs]
url = "https://developers.openai.com/mcp"
default_tools_approval_mode = "approve"
supports_parallel_tool_calls = true
"""


def write_codex_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    codex_config = codex_config_example_path(paths)
    write_text(codex_config, render_codex_config_example(), force=args.force, rel_to=paths.target_root)
    return {
        "codex_config_example": str(codex_config),
    }


def pi_dev_agents_supplement(
    args: argparse.Namespace,
    context: dict[str, object],
    *,
    base: str,
) -> str:
    """codex 판 `AGENTS.md` 뒤에 붙일 **pi-dev 전용 장**을 만들어 합친 문서를 돌려준다.

    v1.0.2 — pi-dev 와 codex/opencode 는 같은 root `AGENTS.md` 를 읽는다. 이전에는
    나중에 도는 쪽이 조용히 덮어써서 한쪽 하네스의 지침이 통째로 사라졌다. 파일이
    하나뿐이라면 답은 덮어쓰기가 아니라 합치기다.

    공통 규칙 블록(`## 작업 원칙` / `## 세션 종료 순서`)은 base 에 이미 있으므로
    다시 넣지 않는다 — 정본에서 생성되는 블록을 한 파일에 두 번 두면 그 자체가
    사본이 된다 (`check_standard_single_source.py` 가 보는 규약).

    이미 붙어 있으면 그대로 돌려준다 (idempotent — bootstrap 재실행 안전).
    """
    if PI_DEV_SUPPLEMENT_HEADING in base:
        return base
    body = render_pi_dev_agents(args, context)
    # pi-dev 판에서 harness-specific 장(`## 1.` 이후)만 떼어 낸다.
    marker = "## 1. Session start routine"
    idx = body.find(marker)
    specific = body[idx:] if idx >= 0 else body
    # base 에 이미 있는 **생성 블록**은 빼고 붙인다. 한 파일에 두 번 들어가면 그
    # 자체가 사본이고, 나중에 한쪽만 고쳐지면 갈라진다. v1.1.7 (TASK-028) 부터
    # pi-dev 단독판은 전체 블록(§1·§3·§8·§11)을 실으므로, 병합 시에는 그 블록을
    # **통째로** 제거한다 (렌더 문자열이 같으므로 exact substring 제거가 성립).
    specific = specific.replace(render_entrypoint_rules(), "")
    close_order = load_standard_rules().close_order
    specific = "\n".join(
        line for line in specific.splitlines() if close_order not in line
    )
    return (
        base.rstrip()
        + f"\n\n---\n\n{PI_DEV_SUPPLEMENT_HEADING}\n\n"
        + "> This repository uses codex/opencode and pi-dev together. The shared rules above\n"
        + "> apply to both harnesses; what follows is specific to the Pi Coding Agent.\n\n"
        + specific.strip()
        + "\n"
    )


def render_pi_dev_agents(args: argparse.Namespace, context: dict[str, object]) -> str:
    # v1.1.7 (TASK-2026-08-11-main-028): §8 한 줄만 pull 하던 것을 전체 생성 블록으로.
    # 단독 사용 시에도 §1·§3·§8·§11 이 실린다. codex 와 병합될 때는
    # `render_codex_pi_dev_shared_agents` 가 이 블록을 통째로 제거해 중복을 막는다.
    _STANDARD_RULES = render_entrypoint_rules()
    return f"""# AGENTS.md (Pi Coding Agent Profile)

- **Mandate**: this repository follows the 'Standard AI Workflow'. Base every action on the state in the documents below.
- **Priority Docs**:
    1. `ai-workflow/memory/active/<branch>/state.json` (source of truth for the current session)
    2. `ai-workflow/memory/active/<branch>/sessions` (what the previous session handed over)
    3. `ai-workflow/memory/active/<branch>/backlog` (task list)

## 1. Session start routine (mandatory)
At session start, read `ai-workflow/memory/active/<branch>/state.json` first and take in `current_focus` and `next_documents`. Then read `session_handoff.md` and resume from where the previous session stopped.

## 2. Working principles (Research → Strategy → Execution)
- **Research**: use `grep_search` and `read_file` to establish the current state of the code and documents objectively.
- **Strategy**: plan the change and decide which documents to update before and after the work.
- **Execution**: carry out the change with the `edit`, `write`, and `bash` tools.

## 3. Workflow state management
- Whenever a task's status changes, update the matching dated document under `ai-workflow/memory/active/<branch>/backlog/`.
- Before closing the session, update `ai-workflow/memory/active/<branch>/state.json` and `session_handoff.md` so the next agent keeps the context.
- Update state documents with the tools under "Memory Update Paths" below — writing by hand silently breaks the parsing contract.

## 4. Tool usage
- For complex workflow control (automatic state updates and the like), use the `wk` tools under "Memory Update Paths" below.
- Prefer handling every tool result as structured JSON.

## 5. Language
- Use Korean when reporting to the user or writing documents.
- Keep code and technical names verbatim.

{_STANDARD_RULES}
"""


def write_pi_dev_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    # Pi Coding Agent primarily uses AGENTS.md at the root
    # We will also create a pi-dev specific apply guide if possible
    return {}


def write_antigravity_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    return {}


register_harness_builder("codex", write_codex_harness_files)
register_harness_builder("pi-dev", write_pi_dev_harness_files)
register_harness_builder("antigravity", write_antigravity_harness_files)

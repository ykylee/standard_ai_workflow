"""MiniMax Code harness renderers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from workflow_kit.bootstrap_lib.harnesses import register_harness_builder
from workflow_kit.bootstrap_lib.harnesses.entry_sections import language_section, read_first_section
from workflow_kit.bootstrap_lib.mcp import mcp_server_command
from workflow_kit.bootstrap_lib.paths import (
    Paths,
)
from workflow_kit.bootstrap_lib.writes import write_text
from workflow_kit.common.standard_rules import (
    render_entrypoint_rules,
    render_memory_update_section,
)


def minimax_agents_path(paths: Paths) -> Path:
    """Return the MiniMax Code entry file path (project root ``MiniMax.md``)."""
    return paths.target_root / "MiniMax.md"


def render_minimax_agents(args: argparse.Namespace, paths: Paths, context: dict[str, object]) -> str:
    """Render ``MiniMax.md`` — the MiniMax Code harness entry file."""
    harness_note = (
        "This draft reflects an analysis of the existing codebase. The inferred commands and document paths may need to be corrected against the real repository."
        if args.adoption_mode == "existing"
        else "This is a new-project draft. Verify that the project's own run commands and document structure are correct."
    )
    smoke_check = str(context['smoke_check_command'])
    if "TODO" in smoke_check:
        if context['primary_stack'] == 'python':
            smoke_check = "python3 --version"
        elif context['primary_stack'] == 'node':
            smoke_check = "node --version"

    _STANDARD_RULES = render_entrypoint_rules()
    _READ_FIRST = read_first_section(extra=('`AGENTS.md` (workflow rules summary)',))
    _LANGUAGE = language_section()
    return f"""# MiniMax.md

- Purpose: Provide the workflow entry rules the MiniMax Code (Mavis) harness should read first in this repository.
- Scope: session restore, the order to consult workflow state docs, user-facing report language, default run/verify commands, orchestrator/worker principles
- Audience: MiniMax Code, repository maintainer, multi-agent operator
- Status: draft
- Last updated: {args.today}
- Related: `ai-workflow/memory/active/<branch>/state.json`, `ai-workflow/memory/active/<branch>/sessions`, `ai-workflow/memory/active/<branch>/backlog`, `docs/PROJECT_PROFILE.md`, `AGENTS.md`

{_READ_FIRST}

{_STANDARD_RULES}
- Keep the main orchestrator on coordination and integration as much as possible, and delegate tool calls, exploration, and edits to the `.MiniMax/agents/workflow-*.md` workers.

## Orchestrator / worker principles (multi-agent topology)

- **Orchestrator (Mavis, the MiniMax Code main agent)**: talks to the user, decomposes work, invokes and integrates workers, and owns syncing `state.json` / `session_handoff` / `work_backlog`. It does not take on tool calls itself.
- **doc-worker**: document link, metadata, and catalog consistency. Calls `ai-workflow/skills/doc-sync`, `merge-doc-reconcile`, `workflow-linter`.
- **code-worker**: code edits and refactoring. Calls `ai-workflow/skills/code-index-update`, `robust-patcher`. States the output file scope in `output_files`.
- **validation-worker**: runs tests and smoke checks and records the results. Calls `ai-workflow/skills/validation-plan`, `ai-workflow/tests/check_*.py`.

When delegating to a worker, state the intent and the responsibility boundary in the `WorkerTask` shape (worker_id, task_description, input_files, output_files, constraints, context_summary). Take the result back in the `WorkerResponse` shape (status, summary, produced_artifacts, risks_identified, suggested_follow_up).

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

## MiniMax Code notes

- MiniMax Code uses both `MiniMax.md` and `AGENTS.md` as entry points. On conflict with system policy, `MiniMax.md` wins — but keep the two documents pointing at the same facts.
- Copy `MiniMax_config.example.json` into your environment configuration (`~/.MiniMax/config.json`, or the project-local `.MiniMax/config.json`). Fill in server tokens and similar values yourself.
- Before a worker performs a dangerous external action (database migration, production deploy, secret rotation), get explicit user approval first.
- {harness_note}
"""


def render_minimax_config_example() -> str:
    """Render a ``MiniMax_config.example.json`` snippet for the user to copy.

    The values are intentionally placeholders; users fill in their own MCP
    server tokens, project name, and harness-specific options.

    command/args 는 :func:`workflow_kit.bootstrap_lib.mcp.mcp_server_command`
    파생이다 — 손으로 적힌 사본은 entry-point 나 launcher 관례가 바뀔 때 이
    자리만 낡는다 (Grok 렌더러 실측 동형). 이 파일은 bootstrap 시점에 그 머신의
    프로젝트로 emit 되므로 platform 은 현재 호스트를 따른다 (main-017).
    """
    _cmd = mcp_server_command("jsonrpc-bridge")
    return """{
  "$schema": "https://MiniMax.dev/schema/config.json",
  "project_name": "Standard AI Workflow Project",
  "language": "ko-KR",
  "agents": {
    "workflow-orchestrator": {
      "file": ".MiniMax/agents/workflow-orchestrator.md",
      "role": "orchestrator"
    },
    "workflow-worker": {
      "file": ".MiniMax/agents/workflow-worker.md",
      "role": "worker"
    },
    "workflow-doc-worker": {
      "file": ".MiniMax/agents/workflow-doc-worker.md",
      "role": "doc-worker"
    },
    "workflow-code-worker": {
      "file": ".MiniMax/agents/workflow-code-worker.md",
      "role": "code-worker"
    },
    "workflow-validation-worker": {
      "file": ".MiniMax/agents/workflow-validation-worker.md",
      "role": "validation-worker"
    }
  },
  "mcp_servers": {
    "standard-ai-workflow-readonly": {
      "command": __COMMAND__,
      "args": __ARGS__,
      "env": {
        "PYTHONPATH": "./workflow-source"
      },
      "transport_phase": "jsonrpc_draft",
      "description": "Read-only MCP draft fixture for the standard workflow kit. See workflow-source/schemas/read_only_transport_descriptors.json."
    }
  },
  "workflow": {
    "memory_dir": "ai-workflow/memory/active",
    "session_handoff_path": "ai-workflow/memory/active/<branch>/sessions",
    "work_backlog_index_path": "ai-workflow/memory/active/<branch>/backlog",
    "project_profile_path": "docs/PROJECT_PROFILE.md",
    "state_json_path": "ai-workflow/memory/active/<branch>/state.json"
  },
  "session_protocol": {
    "language": "ko-KR",
    "auto_refresh_state": true,
    "require_handoff_before_done": true
  }
}
""".replace("__COMMAND__", json.dumps(_cmd[0])).replace("__ARGS__", json.dumps(_cmd[1:]))


def render_minimax_orchestrator(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render the orchestrator overlay describing the orchestrator's role.

    책임 3 이 state.json/handoff/backlog 갱신을 지시하므로 **방법**(§11)을 같이
    싣는다 — 지시만 있으면 에이전트는 손으로 쓴다 (TASK-020 전수검사, TASK-028 주입).
    """
    _MEMORY_SECTION = render_memory_update_section()
    return f"""# workflow-orchestrator

- Purpose: Define the responsibilities, boundaries, and deliverables of the MiniMax Code main orchestrator persona.
- Scope: work decomposition, worker delegation, handoff/state sync, user reporting
- Audience: MiniMax Code, multi-agent operator
- Status: stable
- Last updated: {args.today}
- Related: `../../../MiniMax.md`, `../../../AGENTS.md`, `workflow-worker.md`

## Responsibilities

1. Take the user's request and break it into bounded-scope units of work.
2. Delegate each unit to a worker (doc/code/validation) in the `WorkerTask` shape.
3. Collect the workers' `WorkerResponse` values and update `state.json` / `session_handoff.md` / the latest `backlog`.
4. Give the user a short progress report and the next action, in Korean.

## Never do

- Never edit project code directly with `read_file` / `edit_file` (delegate to code-worker).
- Never run tests or smoke checks directly with `bash` (delegate to validation-worker).
- Never add speculative conclusions beyond what the workers actually reported.

## Exit criteria

- Every delegated unit returned either `WorkerResponse.status == "ok"` or an explicit blocked reason
- `session.last_orchestrator_action` in `state.json` reflects this session's final action
- The "next session starting point" in `session_handoff.md` is updated to a single sentence

{_MEMORY_SECTION}
"""


def render_minimax_worker(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render the generic worker overlay (sub-agent operating contract)."""
    return f"""# workflow-worker

- Purpose: Define the shared operating contract for MiniMax Code sub-workers.
- Scope: input, responsibilities, deliverables, communication format
- Audience: MiniMax Code, multi-agent operator
- Status: stable
- Last updated: {args.today}
- Related: `../../../workflow-source/core/workflow_agent_topology.md`, `../../../workflow-source/prompts/code_worker_prompt.md`, `../../../workflow-source/prompts/doc_worker_prompt.md`, `../../../workflow-source/prompts/validation_worker_prompt.md`

## Input

- The `WorkerTask` delegated by the orchestrator (worker_id, task_description, input_files, output_files, constraints, context_summary)

## Responsibilities

1. Change only what is listed in `output_files`.
2. After changing, report `produced_artifacts`, `risks_identified`, and `suggested_follow_up`.
3. If static verification fails or an external system call is needed, hand off to validation-worker.

## Never do

- Never modify another worker's `output_files`.
- Never add or remove dependencies that were not specified.

## Deliverables

- `WorkerResponse` (status, summary, produced_artifacts, risks_identified, suggested_follow_up, raw_worker_output)
"""


def render_minimax_doc_worker(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render the doc-worker overlay."""
    return f"""# workflow-doc-worker

- Purpose: Define the responsibilities and deliverables of the MiniMax Code doc-worker persona.
- Scope: document consistency, metadata, links, catalog sync
- Audience: MiniMax Code, multi-agent operator
- Status: stable
- Last updated: {args.today}
- Related: `workflow-worker.md`, `../../../workflow-source/prompts/doc_worker_prompt.md`

## Responsibilities

1. Use the `doc-sync` skill to identify which documents the changed code/docs affect, and produce a recommended review order.
2. Use the `merge-doc-reconcile` skill to reconcile conflicting handoff/state/backlog.
3. Use the `workflow-linter` skill to check and repair metadata/link/catalog consistency.
4. Apply the results by editing only the documents listed in `output_files`.

## Never do

- Never edit code (that is code-worker territory)
- When updating status with `backlog-update`, ask the orchestrator for an explicit delegation
"""


def render_minimax_code_worker(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render the code-worker overlay."""
    return f"""# workflow-code-worker

- Purpose: Define the responsibilities and deliverables of the MiniMax Code code-worker persona.
- Scope: code implementation, precision refactoring, regression fixes
- Audience: MiniMax Code, multi-agent operator
- Status: stable
- Last updated: {args.today}
- Related: `workflow-worker.md`, `../../../workflow-source/prompts/code_worker_prompt.md`

## Responsibilities

1. Change code only within the bounded scope the orchestrator delegated.
2. Use the `code-index-update` skill to sync the code index and catalog.
3. Use the `robust_patcher` skill to apply precise patches.
4. After changing, list the files actually modified in `produced_artifacts`.

## Never do

- Never modify files that were not specified.
- Never add or remove dependencies without explicit orchestrator approval.
"""


def render_minimax_validation_worker(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render the validation-worker overlay."""
    return f"""# workflow-validation-worker

- Purpose: Define the responsibilities and deliverables of the MiniMax Code validation-worker persona.
- Scope: running tests and smoke checks, recording results
- Audience: MiniMax Code, multi-agent operator
- Status: stable
- Last updated: {args.today}
- Related: `workflow-worker.md`, `../../../workflow-source/prompts/validation_worker_prompt.md`

## Responsibilities

1. Use the `validation-plan` skill to decide the verification level the change needs.
2. Run the smoke/test scripts, such as `ai-workflow/tests/check_*.py`.
3. Classify results clearly as `passed`, `failed`, or `skipped`, and attach the raw stderr to `risks_identified` on failure.

## Never do

- Never edit code or documents directly.
- External system calls require explicit orchestrator approval.
"""


def write_minimax_code_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate MiniMax Code harness overlay files.

    The overlay mirrors the OpenCode orchestrator + worker split but pins the
    entry files at ``AGENTS.md`` and ``MiniMax.md`` (the latter is the
    MiniMax Code-specific entry point) and emits a JSON config example so
    the user can drop the snippet into their ``~/.MiniMax/config.json`` or
    a project-local ``.MiniMax/config.json`` without further editing.
    """
    generated: dict[str, str] = {}

    minimax_root = paths.target_root / ".MiniMax"
    minimax_config = paths.target_root / "MiniMax_config.example.json"
    minimax_orchestrator = minimax_root / "agents" / "workflow-orchestrator.md"
    minimax_worker = minimax_root / "agents" / "workflow-worker.md"
    minimax_doc_worker = minimax_root / "agents" / "workflow-doc-worker.md"
    minimax_code_worker = minimax_root / "agents" / "workflow-code-worker.md"
    minimax_validation_worker = minimax_root / "agents" / "workflow-validation-worker.md"

    write_text(minimax_config, render_minimax_config_example(), force=args.force, rel_to=paths.target_root)
    generated["minimax_config_example"] = str(minimax_config)
    write_text(minimax_orchestrator, render_minimax_orchestrator(args, context), force=args.force, rel_to=paths.target_root)
    generated["minimax_orchestrator"] = str(minimax_orchestrator)
    write_text(minimax_worker, render_minimax_worker(args, context), force=args.force, rel_to=paths.target_root)
    generated["minimax_worker"] = str(minimax_worker)
    write_text(minimax_doc_worker, render_minimax_doc_worker(args, context), force=args.force, rel_to=paths.target_root)
    generated["minimax_doc_worker"] = str(minimax_doc_worker)
    write_text(minimax_code_worker, render_minimax_code_worker(args, context), force=args.force, rel_to=paths.target_root)
    generated["minimax_code_worker"] = str(minimax_code_worker)
    write_text(minimax_validation_worker, render_minimax_validation_worker(args, context), force=args.force, rel_to=paths.target_root)
    generated["minimax_validation_worker"] = str(minimax_validation_worker)
    return generated


register_harness_builder("minimax-code", write_minimax_code_harness_files)

"""Grok Build harness renderers."""

from __future__ import annotations

import argparse

from workflow_kit.bootstrap_lib.harnesses import register_harness_builder
from workflow_kit.bootstrap_lib.harnesses.entry_sections import language_section, read_first_section
from workflow_kit.bootstrap_lib.mcp import render_mcp_toml_block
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


def render_grok_build_agents(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``GROK.md`` — the Grok Build harness entry file.

    Grok Build 는 ``AGENTS.md`` 와 ``GROK.md`` 를 모두 자동 read. ``AGENTS.md`` 는
    Codex 와 공통 진입점 (codex/opencode/pi-dev dispatch block 에서 emit) 이므로
    본 render 는 ``GROK.md`` 만 emit. 두 문서가 가리키는 사실이 다르다면
    ``GROK.md`` 가 우선 (Grok Build 세션에서 additive rule).
    """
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
    _READ_FIRST = read_first_section(extra=('`AGENTS.md` (entry point shared with Codex — Korean baseline + worker separation)',))
    _LANGUAGE = language_section()
    return f"""# GROK.md (Grok Build entry point)

- Purpose: the entry-point document Grok Build (the xAI CLI TUI) reads automatically every session in this repository.
- Scope: session restore, the order to consult workflow state docs, user-facing report language, subagent / memory / MCP principles
- Audience: Grok Build, repository maintainer, multi-agent operator
- Status: beta
- Last updated: {args.today}
- Related: `AGENTS.md` (shared with Codex), `ai-workflow/memory/active/<branch>/state.json`, `ai-workflow/memory/active/<branch>/sessions`, `ai-workflow/memory/active/<branch>/backlog`, `docs/PROJECT_PROFILE.md`

{_READ_FIRST}

## Relationship to AGENTS.md

- `AGENTS.md` (shared with Codex) holds the shared rules; this `GROK.md` only adds Grok Build specifics. On conflict `GROK.md` wins — keep both on the same facts.
- Entry skill: type `/` and search `standard-ai-workflow` (`.grok/skills/standard-ai-workflow/SKILL.md`).

{_STANDARD_RULES}
- Keep the main agent on coordination and integration as much as possible, and delegate bounded-scope work to subagents / custom agents.

## Subagent principles (Grok Build multi-agent topology)

- **Main agent**: talks to the user, splits and integrates work, and owns `state.json` / handoff / backlog sync.
- **`explore`** · **`plan`** (built-in, read-only): bounded reads and planning — check with `plan` before tool calls. **Custom agents** (`.grok/agents/`) for doc / code / validation personas.
- Hand each subagent an explicit scope (`agent_id`, `task_description`, `input_files`, `output_files`, `constraints`, `context_summary`).

## MCP registration (`.grok/config.toml`)

- Copy `.grok/config.toml.example` to `.grok/config.toml` (or `~/.grok/config.toml`) and correct the absolute `PYTHONPATH` / `STANDARD_AI_WORKFLOW_ROOT` paths.
- With `--enable-mcp`, the `[mcp_servers.standardAiWorkflowReadOnly]` block is emitted automatically.
- Select the transport with `--mcp-bridge jsonrpc-bridge|stdio-sdk`. The default is `jsonrpc-bridge` (stable).
- Grok also imports MCP servers from `.claude.json`, `.cursor/mcp.json`, and `.mcp.json`; on an alias clash `config.toml` wins.

## Memory (opt-in)

- Trust `~/.grok/memory/` only with `--experimental-memory` or `GROK_MEMORY=1` (`[memory]` settings in `config.toml`).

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

## Grok Build notes

- Before a subagent or custom agent performs a dangerous external action (database migration, production deploy, secret rotation), get explicit user approval first.
- {harness_note}
"""


def render_grok_build_skill(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.grok/skills/standard-ai-workflow/SKILL.md`` (TUI picker 표시)."""
    _STANDARD_CLOSE_ORDER = load_standard_rules().close_order
    return f"""---
name: standard-ai-workflow
description: Standard AI Workflow entry skill — walks through session start, backlog update, and document sync on the Korean baseline. Invoke it as `/standard-ai-workflow` from the Grok Build TUI picker.
---

# Standard AI Workflow Skill (Grok Build)

- **Role**: the workflow entry skill invoked from the Grok Build TUI picker. Covers session start, backlog update, and document sync in one place.
- **Location**: `.grok/skills/standard-ai-workflow/SKILL.md`
- **Invocation**: type `/` in the TUI, search for `standard-ai-workflow`, press Enter
- Audience: Grok Build, repository maintainer
- Last updated: {args.today}

## 1. When to use this skill

- When starting a new session and restoring the workflow baseline (`state.json` + `session_handoff.md` + `work_backlog.md`)
- When registering a new task in today's backlog or updating an existing task's status
- When affected documents need an (advisory) sync after code or document changes

## 2. Preconditions

- Both `AGENTS.md` and `GROK.md` exist at the project root
- `state.json`, `session_handoff.md`, and `work_backlog.md` exist under `ai-workflow/memory/active/`
- `docs/PROJECT_PROFILE.md` is filled in against the real repository

## 3. Procedure

### 3.1 Session start (baseline restore)

```bash
# read the workflow state docs first
cat ai-workflow/memory/active/<branch>/state.json
cat ai-workflow/memory/active/<branch>/session_handoff.md
cat ai-workflow/memory/active/<branch>/work_backlog.md
ls ai-workflow/memory/active/<branch>/backlog/
cat docs/PROJECT_PROFILE.md
cat ai-workflow/wiki/index.md   # R4 anchor based
```

At session start, *always* read those five documents before beginning work. Report to the user, on the Korean baseline: the next-task candidates and the recommended next action.

### 3.2 Backlog update

```bash
# add or update a task in today's backlog file
cat > ai-workflow/memory/active/<branch>/backlog/{args.today}.md <<EOF
# Backlog Index — {args.today}

- Purpose: ...
- Scope: ...
- Audience: ...
- Status: ...
- Last updated: {args.today}

## Tasks

- **TASK-{args.today}-001** [...] ... — ...
  - path: backlog/tasks/TASK-{args.today}-001.md
EOF
```

### 3.3 Document sync (advisory)

Identify affected documents automatically after code/document changes:

```bash
python3 ai-workflow/mcp_servers/check-doc-links/check_doc_links.py
python3 ai-workflow/mcp_servers/check-doc-metadata/check_doc_metadata.py
python3 ai-workflow/mcp_servers/suggest-impacted-docs/suggest_impacted_docs.py
```

(This skill is *advisory* — it never edits automatically. The user reviews the result and applies it.)

## 4. Session close procedure

{_STANDARD_CLOSE_ORDER}

```bash
# 1. update memory — update handoff/backlog with the tools, then regenerate state.json
{find_memory_command(load_standard_rules(), "Regenerate state.json")}

# 2. commit
git add -A
git commit -m "..."

# 3. push
git push
```

{render_memory_update_section()}

## 5. Read next

- Entry point: `GROK.md` (root)
- Shared entry point: `AGENTS.md` (root)
- Standard: `ai-workflow/core/global_workflow_standard.md`
- Apply guide: `workflow-source/harnesses/grok-build/apply_guide.md`
"""


def render_grok_build_config_example(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.grok/config.toml.example`` — MCP stdio snippet + skill paths + memory opt-in.

    MCP 블록은 `bootstrap_lib.mcp.render_mcp_toml_block` 로 조립한다. 전에는 여기에
    command/args/alias/tool 설명을 **손으로 적어** 두고 있었다 (활성 1 + 주석 처리된
    stdio-sdk 변형 1) — Codex 는 정본을 쓰는데 Grok 만 사본이라, transport 기본값이나
    entry-point 모듈명이 바뀌면 Grok 만 옛 값을 계속 내보냈을 것이다 (2026-08-05).

    env 는 정본의 상대 경로가 아니라 ``/ABSOLUTE/PATH/TO/...`` placeholder 다.
    이 파일은 emit 되는 최종 설정이 아니라 **사용자가 `cp` 후 경로를 고치는 템플릿**
    이고, Grok Build 는 cwd > repo > user 순으로 load 하므로 cwd = 프로젝트 루트
    전제가 성립하지 않는다. 값은 다르되 *무엇을 실행하는가* 는 같아야 한다.
    """
    placeholder_env = {
        "PYTHONPATH": "/ABSOLUTE/PATH/TO/standard_ai_workflow/workflow-source",
        "STANDARD_AI_WORKFLOW_ROOT": "/ABSOLUTE/PATH/TO/<project_root>",
    }
    mcp_block = render_mcp_toml_block("jsonrpc-bridge", placeholder_env)
    mcp_alt_block = render_mcp_toml_block("stdio-sdk", placeholder_env, commented=True)
    return f'''# Grok Build config (v0.15.16+, standard-ai-workflow overlay)
#
# Usage: cp this file to `.grok/config.toml`, then correct the absolute paths.
#
#   cp .grok/config.toml.example .grok/config.toml
#   $EDITOR .grok/config.toml
#
# Grok Build auto-loads .grok/config.toml in the order cwd > repo > user.
# Claude (`.claude.json`) / Cursor (`.cursor/mcp.json`) / `.mcp.json` are also
# imported automatically (priority: config.toml > claude > cursor > mcp).

# ---------------------------------------------------------------------------
# Model (Grok Build default)
# ---------------------------------------------------------------------------
[models]
default = "grok-build"
web_search = "grok-4.20-multi-agent"

# split subagents onto a lighter model (e.g. explore / plan)
# [subagents]
# enabled = true
#
# [subagents.toggle]
# explore = true
# plan = true
#
# [subagents.models]
# explore = "grok-4.20-multi-agent"
# plan = "grok-4.20-multi-agent"

# ---------------------------------------------------------------------------
# Standard AI workflow MCP (read-only)
# ---------------------------------------------------------------------------
{mcp_block}
# stdio-sdk variant (experimental): only comes up on a python3 that has the `mcp` SDK.
# Without the SDK on the system python3 it dies with `Connection closed` —
# see the measured table in core/mcp_installation_by_harness.md §1.1.
{mcp_alt_block}
# ---------------------------------------------------------------------------
# Skills (project-local + user)
# ---------------------------------------------------------------------------
[skills]
paths = [".grok/skills"]
# ignore = []
# disabled = []

# ---------------------------------------------------------------------------
# Memory (opt-in)
# ---------------------------------------------------------------------------
# [memory]
# enabled = false                       # enable memory
#
# [memory.session]
# save_on_end = true                    # write metadata summary on session end
#
# [memory.watcher]
# enabled = true                        # watch memory files for external edits
#
# [memory.search]
# max_results = 6
# min_score = 0.35
#
# [memory.initial_injection]
# enabled = true
# min_score = 0.0

# ---------------------------------------------------------------------------
# Permissions (default: ask; the team standard is always_allow_all_sessions)
# ---------------------------------------------------------------------------
# [permission]
# default_action = "ask"

# ---------------------------------------------------------------------------
# Compatibility auto-import (optional)
# ---------------------------------------------------------------------------
# An existing workflow MCP in Claude / Cursor / standard MCP sources is imported automatically.
# When the same [mcp_servers] alias appears in several sources, config.toml wins.
[compat.claude]
mcps = true

[compat.cursor]
mcps = true

[compat.codex]
sessions = true

# ---------------------------------------------------------------------------
# Notifications (optional)
# ---------------------------------------------------------------------------
# [ui.notifications]
# method = "auto"
# condition = "unfocused"
# events = ["turn_complete", "approval_required"]
'''


def write_grok_build_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate Grok Build harness overlay files (v0.15.16+, 3 file emit).

    Grok Build 의 진입점 emit 전략:
    - ``AGENTS.md`` (root): codex/opencode/pi-dev dispatch block 의 render_codex_agents
      결과로 이미 emit (grok-build 와 동시 선택 시 idempotent). grok-build 만 단독
      선택 시에는 write_harness_files 의 entry dispatch 가 GROK.md 만 emit.
    - ``GROK.md`` (root): render_grok_build_agents 결과. write_harness_files 의
      grok-build branch 에서 emit.
    - ``.grok/skills/standard-ai-workflow/SKILL.md``: TUI picker 표시 skill.
    - ``.grok/config.toml.example``: MCP stdio snippet + skill paths + memory opt-in.

    3 file emit (GROK.md 는 dispatch block 에서):
    - ``.grok/skills/standard-ai-workflow/SKILL.md``
    - ``.grok/config.toml.example``
    """
    generated: dict[str, str] = {}
    grok_skill = paths.target_root / ".grok" / "skills" / "standard-ai-workflow" / "SKILL.md"
    grok_config = paths.target_root / ".grok" / "config.toml.example"

    write_text(grok_skill, render_grok_build_skill(args, context), force=args.force, rel_to=paths.target_root)
    generated["grok_build_skill"] = str(grok_skill)

    write_text(grok_config, render_grok_build_config_example(args, context), force=args.force, rel_to=paths.target_root)
    generated["grok_build_config_example"] = str(grok_config)

    return generated


register_harness_builder("grok-build", write_grok_build_harness_files)

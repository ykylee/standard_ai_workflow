"""Claude Code harness renderers."""

from __future__ import annotations

import argparse

from workflow_kit.bootstrap_lib.harnesses import register_harness_builder
from workflow_kit.bootstrap_lib.harnesses.entry_sections import language_section, read_first_section
from workflow_kit.bootstrap_lib.paths import (
    Paths,
)
from workflow_kit.bootstrap_lib.writes import write_text
from workflow_kit.common.standard_rules import (
    find_memory_command,
    load_standard_rules,
    render_entrypoint_rules,
)

#: 진입 문서의 slash command 한 줄 설명. **목록 자체가 아니라 설명만** 여기 있다 —
#: 무엇이 있는지는 `PLUGIN_SKILLS` 가 정본이고, 여기 없는 slug 도 목록에는 반드시
#: 나온다 (아래 fallback). 고치려던 결함이 정확히 *누락* 이므로, 설명을 빠뜨려
#: 명령이 통째로 사라지는 일은 구조적으로 못 하게 한다.
_ENTRY_COMMAND_BLURBS: dict[str, str] = {
    # 짧게 쓴다 — 절 크기는 `check_entry_diet` case 1 의 줄어듦 기준(옛 생성물 대비 15%)에 든다.
    "session-start": "restore the session baseline",
    "backlog-update": "register or update a task",
    "doc-sync": "sync affected documents (advisory)",
    "session-end": "update memory and regenerate `state.json` at close",
    "compact-relay": "record working state before a compaction",
    "plan-import": "apply plan responses",
    "workbench": "read plans and answer decisions in a browser",
}


def render_entry_command_list() -> str:
    """진입 문서가 안내할 slash command 목록. `PLUGIN_SKILLS` 에서 **파생한다**.

    손으로 쓴 산문이었을 때 (TASK-2026-08-20-main-013): main-008 이 4번째 명령
    (`session-end`)을 배선하고 진입 SKILL.md 도 4종을 안내하게 됐는데, **자동
    read 되는 `CLAUDE.md` 만 3종에 머물렀다.** 같은 어긋남("광고는 4단계인데
    배선은 3개")이 네 번째 자리에서 살아남은 것이다 — 사용자 노출이 가장 큰
    자리에서.

    산문은 그물에 안 걸린다. 그래서 목록을 산문에서 빼내 파생으로 만든다.
    """
    from workflow_kit.plugin_payload import PLUGIN_SKILLS  # noqa: PLC0415

    lines = []
    for spec in PLUGIN_SKILLS:
        blurb = _ENTRY_COMMAND_BLURBS.get(spec.slug)
        suffix = f" — {blurb}" if blurb else ""
        lines.append(f"- `/workflow-{spec.slug}`{suffix}")
    return "\n".join(lines)


def render_claude_code_agents(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``CLAUDE.md`` (Claude Code 진입점) — v0.10.2 진입점 정정.

    Claude Code 는 *root 진입점* 으로 ``CLAUDE.md`` 를 자동 read (v0.10.1 의
    잘못된 가정 정정). 본 render 는 표준 AI workflow 의 *지시* + AGENTS.md 와의
    *정합* 을 한국어로 명시. 기존 AGENTS.md 가 있으면 `@AGENTS.md` import 안내.
    """
    _STANDARD_RULES = render_entrypoint_rules()
    _READ_FIRST = read_first_section(extra=(
        "Relationship to AGENTS.md: Claude Code does not read `AGENTS.md` — if the project has one, "
        "add a single `@AGENTS.md` line to this file.",
        "Missing `state.json` / `PURPOSE.md` is not a failure — session-start skips them and offers to scaffold.",
    ))
    _LANGUAGE = language_section()
    _ENTRY_COMMANDS = render_entry_command_list()
    return f"""# CLAUDE.md (Claude Code entry point)

- Purpose: the entry rules Claude Code needs every session in this repository
- Scope: session restore, working principles, session close order, run commands
- Audience: Claude Code, repository maintainer
- Status: beta
- Last updated: {args.today}
- Related: `ai-workflow/memory/active/<branch>/state.json`, `docs/PROJECT_PROFILE.md`

{_READ_FIRST}

## Entry slash commands (additive)

{_ENTRY_COMMANDS}

{_STANDARD_RULES}

{_LANGUAGE}

## Project run defaults

- **install**: {context.get('install_command', 'TODO')}
- **run**: {context.get('run_command', 'TODO')}
- **quick test**: {context.get('quick_test_command', 'TODO')}
- **isolated test**: {context.get('isolated_test_command', 'TODO')}
- **smoke check**: {context.get('smoke_check_command', 'TODO')}

These commands are inferred. Correct them to the project's real commands before committing.
"""


def render_claude_code_session_start_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-session-start.md`` slash command.

    Claude Code 의 `/workflow-session-start` slash command. session-start skill 의
    *진입점* 으로 작동 (AGENTS.md 가 없는 skill-only 진입 환경). command body 는
    표준 session-start skill 의 *역할* 을 한국어로 설명.

    frontmatter 의 `description` 은 필수다. 없으면 Claude Code 가 **첫 줄을 설명으로
    쓰는데**, 그 자리에는 `write_text` 가 찍는 버전 마커가 앉는다 — 실제로 명령 목록에
    `<!-- standard-ai-workflow-kit: v… -->` 가 설명으로 떴다 (2026-08-05 실측).
    """
    return f"""---
description: Standard AI workflow session start — restore the current baseline from state.json + session_handoff.md + backlog and report the next candidate tasks.
---

# /workflow-session-start

> Claude Code slash command. The *session-start* entry point of the standard AI workflow.

## Role

This command restores the *current baseline* from `ai-workflow/memory/active/`:

1. Read `state.json` — `latest_backlog_path` + `in_progress_items` + `recent_done_items`
2. Read `session_handoff.md` — what the previous session handed over
3. Read `work_backlog.md` — the anchor for the current task list
4. Read `PROJECT_PROFILE.md` — project metadata
5. Read `PURPOSE.md` if present — directional intent one-liner + body excerpt ≤200 tokens

## Usage

This work goes **through the tools** — hand-editing the documents silently breaks the parsing contract (canonical §11).

```bash
{find_memory_command(load_standard_rules(), "Restore session-start baseline")} --help
```

## Procedure

1. Read `ai-workflow/memory/active/<branch>/state.json` first and summarize the current baseline
2. Pick 3–7 candidate follow-up tasks from the anchors in `session_handoff.md` + `work_backlog.md`
3. Report, in Korean: a one-line summary, 3–5 next-task candidates, and the recommended next action
4. When the tool output carries `roadmap_context` (ADR-027 — the project has
   `ai-workflow/memory/active/roadmap/`), fold the current milestone, SDLC phase, and
   next WBS candidates into the report; no roadmap → skip silently
4. **No intermediate reasoning, repeated summaries, or self-explanation** — give the user the *conclusion* only

## Language and context rules

- User-facing reports are in Korean
- Code, commands, file paths, and configuration keys stay verbatim
- Keep only the *facts the next session actually needs* in the handoff / backlog, to minimize context buildup

## next step

After reporting the summary and candidates, once the user confirms:
- `/workflow-backlog-update` to register today's work
- or `/workflow-doc-sync` to sync affected documents

## Related documents

- `ai-workflow/memory/active/<branch>/state.json`
- `ai-workflow/memory/active/<branch>/sessions`
- `ai-workflow/memory/active/<branch>/backlog`
- `docs/PROJECT_PROFILE.md`
- (if present) `ai-workflow/memory/active/PURPOSE.md`
"""


def render_claude_code_compact_relay_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-compact-relay.md`` slash command (ADR-030).

    본문은 플러그인 스킬 ``compact-relay`` 의 렌더러를 **그대로** 쓴다 — 두 채널이 같은 절차를
    다른 사본으로 들고 있으면 갈라진다 (session-end 가 bootstrap 에만 없던 선례). bootstrap
    채널은 hook 을 깔지 않으므로 이 채널의 소비자는 본문이 말하는 "hook 없는 하네스" 경로
    (기록 → `/compact` → 압축 뒤 checkpoint 파일을 직접 읽기) 를 밟는다.
    """
    from workflow_kit.plugin_payload import PLUGIN_SKILLS  # noqa: PLC0415

    spec = next(s for s in PLUGIN_SKILLS if s.slug == "compact-relay")
    return f"""---
description: Standard AI workflow compact relay — before a context compaction, record verified versus unverified facts and the next step in the branch memory, then resume from that record.
---

# /workflow-compact-relay

> Claude Code slash command. The *compact-relay* entry point of the standard AI workflow.

{spec.body(load_standard_rules())}
"""


def render_claude_code_plan_import_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-plan-import.md`` slash command (ADR-031).

    본문은 플러그인 스킬 ``plan-import`` 의 렌더러를 그대로 쓴다 — compact-relay 와 같은 이유다
    (두 채널이 같은 절차를 다른 사본으로 들고 있으면 갈라진다).
    """
    from workflow_kit.plugin_payload import PLUGIN_SKILLS  # noqa: PLC0415

    spec = next(s for s in PLUGIN_SKILLS if s.slug == "plan-import")
    return f"""---
description: Standard AI workflow plan import — check the plan responses waiting in the branch inbox, archive the eligible ones and recompute the task's decision states.
---

# /workflow-plan-import

> Claude Code slash command. The *plan-import* entry point of the standard AI workflow.

{spec.body(load_standard_rules())}
"""


def render_claude_code_workbench_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-workbench.md`` slash command (ADR-032).

    본문은 플러그인 스킬 ``workbench`` 의 렌더러를 그대로 쓴다 — compact-relay 와 같은 이유다
    (두 채널이 같은 절차를 다른 사본으로 들고 있으면 갈라진다).
    """
    from workflow_kit.plugin_payload import PLUGIN_SKILLS  # noqa: PLC0415

    spec = next(s for s in PLUGIN_SKILLS if s.slug == "workbench")
    return f"""---
description: Standard AI workflow workbench — guide the owner to start the browser server for reading task plans and progress and answering open decisions.
---

# /workflow-workbench

> Claude Code slash command. The *workbench* entry point of the standard AI workflow.

{spec.body(load_standard_rules())}
"""


def render_claude_code_session_end_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-session-end.md`` slash command.

    **왜 뒤늦게 생겼나** (TASK-2026-08-20-main-008): 플러그인 채널은 처음부터
    스킬 4종(session-start / backlog-update / doc-sync / **session-end**)을
    내보냈는데, bootstrap 채널은 3종만 emit 했다. 두 채널이 같은 킷의 같은
    절차를 서로 다른 집합으로 노출하고 있었고, `.claude/` 로 쓰는 프로젝트에서는
    **세션 종료 절차만 진입점이 없었다**.

    더 나쁜 것은 진입 스킬(`render_claude_code_skill`)의 `description` 이 이미
    "세션을 종료하며 handoff 를 남길 때 사용한다" 고 **약속**하고 있었다는 점이다 —
    광고와 배선이 어긋나면 모델은 있지도 않은 명령을 찾는다.

    frontmatter 의 `description` 은 필수다 (session-start 주석 참조).
    """
    return f"""---
description: Standard AI workflow session end — update the handoff and backlog, regenerate state.json, and leave the state so the next session resumes directly.
---

# /workflow-session-end

> Claude Code slash command. The *session-end* entry point of the standard AI workflow.

## Role

Close the session, leaving the state so the next session can pick it up directly.

## Order

{load_standard_rules().close_order}

## Procedure

1. Update `session_handoff.md` — current baseline, in-progress / blocked / recently-done lists.
2. Bring the task statuses in today's backlog in line with the actual results
   (`planned` / `in_progress` / `blocked` / `done`).
3. **Regenerate** `state.json` — never hand-edit it (see the parsing contract below).
4. Judge memory_index promotion candidates once (advisory, writes nothing).
5. If new domain terms or module boundaries were introduced, update the glossary (Hub Wiki `topics/glossary.md` via `hub_wiki_ingest` and/or `docs/GLOSSARY.md`) and verify links via MCP `glossary_lookup(verify=true)` (fallback: `{find_memory_command(load_standard_rules(), "Regenerate state.json at session close").split(" --command")[0]} --command=glossary --verify`).
6. Make sure the updates from 1–5 land in the **same commit**, then push.

## Usage

This work goes **through the tools** — hand-editing the documents silently breaks the parsing contract (canonical §11).

```bash
{find_memory_command(load_standard_rules(), "Regenerate state.json at session close")} --help
```

If the CLI is missing, do not skip silently — report the installation guidance and stop
(`INSTALLATION_AND_USAGE.md` §3). A hand-written `state.json` that was never regenerated
diverges from its input documents.

## Language and context rules

- User-facing reports are in Korean
- Code, commands, file paths, and configuration keys stay verbatim
- Keep only the *facts the next session actually needs* in the handoff / backlog

## Related documents

- `ai-workflow/memory/active/<branch>/session_handoff.md`
- `ai-workflow/memory/active/<branch>/backlog`
- `ai-workflow/memory/active/<branch>/state.json`
"""


def render_claude_code_backlog_update_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-backlog-update.md`` slash command.

    backlog-update skill 의 *진입점*. task_brief + affected_documents vs
    PURPOSE.md §3 Research Scope *제외 영역* 매칭 → scope creep 경고.

    `description` 이 필수인 이유는 ``render_claude_code_session_start_command`` 참조.
    """
    return f"""---
description: Standard AI workflow backlog update — register/update a task in today's backlog and warn about scope creep when it overlaps PURPOSE.md's excluded areas.
---

# /workflow-backlog-update

> Claude Code slash command. The *backlog-update* entry point of the standard AI workflow.

## Role

Register or update today's work item in `ai-workflow/memory/active/<branch>/backlog/<YYYY-MM-DD>.md`.

## Usage

This work goes **through the tools** — hand-editing the documents silently breaks the parsing contract (canonical §11).

```bash
{find_memory_command(load_standard_rules(), "Register / update a task")} --help
```

## Procedure

1. Check the index anchor in `ai-workflow/memory/active/<branch>/backlog`
2. Today's `backlog/YYYY-MM-DD.md` file:
   - create it if absent
   - append to the existing entries if present
3. **in-scope check** (match against PURPOSE.md §3 Research Scope *excluded areas*):
   - `task_brief` + `affected_documents` vs excluded areas, by substring / first-2-token match
   - on a match, emit one `scope_creep_warnings` line (hard warning)
4. Task status: one of `planned` / `in_progress` / `blocked` / `done`
5. State priority, owner, and acceptance criteria
6. **roadmap gate** (ADR-027 §6) — when `ai-workflow/memory/active/roadmap/` exists,
   creating a task requires `--wbs M-NNN/WBS-N.N`; off-roadmap work is declared with
   `--wbs exempt --wbs-exempt-reason "<why>"`. Projects without a roadmap are unaffected.

## When PURPOSE.md is absent

`scope_creep_warnings = []` (graceful skip). No body reference is possible — advisory only.

## Read next

- `ai-workflow/memory/active/<branch>/backlog`
- (if present) `ai-workflow/memory/active/PURPOSE.md`
- The documents that will be affected

## Language rules

- Work reports, status summaries, update text = Korean
- Code, file paths, external product names = verbatim
"""


def render_claude_code_doc_sync_command(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/commands/workflow-doc-sync.md`` slash command.

    doc-sync skill 의 *진입점*. 영향 받은 문서 후보 추천 + 허브 / index 갱신 포인트.

    `description` 이 필수인 이유는 ``render_claude_code_session_start_command`` 참조.
    """
    return f"""---
description: Standard AI workflow document sync — derive affected-document candidates from the changed files and propose wiki-index update points as advisory.
---

# /workflow-doc-sync

> Claude Code slash command. The *doc-sync* entry point of the standard AI workflow.

## Role

After the work, identify the affected-document candidates and lay out the hub / index
update points under `ai-workflow/memory/active/`.

## Usage

This work goes **through the tools** — hand-editing the documents silently breaks the parsing contract (canonical §11).

```bash
{find_memory_command(load_standard_rules(), "Sync affected documents")} --help
```

## Procedure

1. Identify the current changed-file list and the affected-document candidates
2. Check the page catalog against the `ai-workflow/wiki/index.md` anchors
3. Emit *advisory* update points for the affected pages:
   - Candidate new concept / decision / pattern pages
   - Existing pages whose `last_touched` should be refreshed
4. When PURPOSE.md is absent: *advisory only* (no hard scope check)

## Output format

- The affected-document list (path + one-line summary)
- Recommended anchors / cross-references
- confidence (high / medium / low)

## Read next

- `ai-workflow/wiki/index.md`
- (if present) `ai-workflow/memory/active/PURPOSE.md`

## Language rules

- Update-point reports = Korean
- File paths, anchors, configuration keys = verbatim
"""


def render_claude_code_skill(args: argparse.Namespace, context: dict[str, object]) -> str:
    """Render ``.claude/skills/standard-ai-workflow/SKILL.md`` (model-invoked skill).

    slash command 4종과 **호출 주체가 다르다**: command 는 사용자가 `/` 로 부르고,
    skill 은 모델이 `description` 을 보고 스스로 고른다. 사용자가 "세션 시작하자" 처럼
    *명령 이름을 모르는 채* 말할 때 진입할 자리가 그동안 없었다.

    frontmatter 는 정적으로 유지한다 — ``tests/check_harness_skill_frontmatter.py``
    의 case 0 이 값 보간을 거부한다 (보간값이 `: ` 나 줄바꿈을 담으면 YAML 이
    조용히 깨진다).
    """
    _STANDARD_RULES = render_entrypoint_rules()
    return f"""---
name: standard-ai-workflow
description: The standard AI workflow entry point for this repository. Use it when starting or resuming a session, registering/updating a task in the backlog, syncing affected documents after a change, or leaving a handoff at session close.
---

# Standard AI Workflow

- **Role**: the entry skill that covers session start, backlog update, document sync, and session close in one place.
- **Location**: `.claude/skills/standard-ai-workflow/SKILL.md`
- **Invocation**: the model selects it automatically when the situation matches the `description` above. To invoke it directly,
  `/workflow-session-start`, `/workflow-backlog-update`, `/workflow-doc-sync`, `/workflow-session-end`, `/workflow-compact-relay`, `/workflow-plan-import`, `/workflow-workbench` slash command.
- Last updated: {args.today}

## 1. Session start — always read these first

1. `ai-workflow/memory/active/<branch>/state.json` — the current baseline
2. `ai-workflow/memory/active/<branch>/sessions` — the previous session's handoff
3. `ai-workflow/memory/active/<branch>/backlog` — the work backlog index
4. `docs/PROJECT_PROFILE.md` — project metadata
5. (if present) `ai-workflow/memory/active/PURPOSE.md` — directional intent

After reading, report in Korean only: **a one-line baseline summary, 3–5 next-task
candidates, and the recommended next action.** No intermediate reasoning, repeated
summaries, or self-explanation.

If `state.json` or `PURPOSE.md` is absent, do not treat it as a failure — *skip gracefully*
and offer to scaffold it.

## 2. Backlog update

Register today's work in `ai-workflow/memory/active/<branch>/backlog/<YYYY-MM-DD>.md` and
`./tasks/<TASK-ID>.md`. Use only the four status values `planned` / `in_progress` /
`blocked` / `done`. If it overlaps an excluded area in `PURPOSE.md` §3, leave a one-line
scope-creep warning.

## 3. Document sync (advisory)

Derive affected-document candidates from the changed files and *recommend* update points
against the `ai-workflow/wiki/index.md` anchors. Never apply them automatically.

## 4. Session close

Close the session so the next one resumes directly: update `session_handoff.md`, bring
today's backlog task statuses in line with the actual results, **regenerate** `state.json`
(never hand-edit it), and judge memory_index promotion candidates once. All of it lands in
the **same commit** as the work it describes — see the close order below.

{_STANDARD_RULES}

## Language and context principles

- User-facing reports, status summaries, and document text are in Korean.
- Code, commands, file paths, configuration keys, and external product names stay verbatim.
- Keep only the facts the next session needs in the handoff and backlog.
- `ai-workflow/` is the workflow meta layer. Do not include it in the default project code/document search scope.
"""


def write_claude_code_harness_files(
    args: argparse.Namespace,
    paths: Paths,
    context: dict[str, object],
) -> dict[str, str]:
    """Generate Claude Code harness overlay files (v1.0.4+, 3 slash command + 1 skill).

    Claude Code 의 진입점 = CLAUDE.md (root, 자동 read) + .claude/commands/*.md
    (slash command, 사용자 호출) + .claude/skills/*/SKILL.md (모델 자동 선택).
    본 함수는 `.claude/` 아래 4개 파일을 emit 한다. CLAUDE.md 자체는
    ``write_harness_files`` 의 진입점 dispatch 에서 emit (``render_claude_code_agents``).

    4 slash command (v1.3.1+: session-end 합류 — 플러그인 채널과 집합을 맞춘다):
    - ``workflow-session-start`` — baseline 복원
    - ``workflow-backlog-update`` — 작업 등록/갱신
    - ``workflow-doc-sync`` — 영향 문서 동기화
    - ``workflow-session-end`` — 세션 종료 (handoff/backlog 갱신 + state 재생성)
    - ``workflow-compact-relay`` — 압축 전 작업 상태 기록 (ADR-030, hook 없는 채널 경로)
    - ``workflow-plan-import`` — 계획 응답 반영 (ADR-031)
    - ``workflow-workbench`` — 계획·진척 워크벤치 띄우는 법 (ADR-032)

    1 skill (v1.0.4+):
    - ``standard-ai-workflow`` — 위 4종의 *모델 호출* 진입점. opencode / grok-build 는
      진작 skill 을 내보내고 있었는데 claude-code 만 없었다.
    """
    generated: dict[str, str] = {}
    claude_root = paths.target_root / ".claude" / "commands"

    session_start_cmd = claude_root / "workflow-session-start.md"
    backlog_update_cmd = claude_root / "workflow-backlog-update.md"
    doc_sync_cmd = claude_root / "workflow-doc-sync.md"
    session_end_cmd = claude_root / "workflow-session-end.md"
    compact_relay_cmd = claude_root / "workflow-compact-relay.md"
    plan_import_cmd = claude_root / "workflow-plan-import.md"
    workbench_cmd = claude_root / "workflow-workbench.md"
    skill_file = paths.target_root / ".claude" / "skills" / "standard-ai-workflow" / "SKILL.md"

    write_text(session_start_cmd, render_claude_code_session_start_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_session_start_command"] = str(session_start_cmd)
    write_text(backlog_update_cmd, render_claude_code_backlog_update_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_backlog_update_command"] = str(backlog_update_cmd)
    write_text(doc_sync_cmd, render_claude_code_doc_sync_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_doc_sync_command"] = str(doc_sync_cmd)
    write_text(session_end_cmd, render_claude_code_session_end_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_session_end_command"] = str(session_end_cmd)
    write_text(compact_relay_cmd, render_claude_code_compact_relay_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_compact_relay_command"] = str(compact_relay_cmd)
    write_text(plan_import_cmd, render_claude_code_plan_import_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_plan_import_command"] = str(plan_import_cmd)
    write_text(workbench_cmd, render_claude_code_workbench_command(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_workbench_command"] = str(workbench_cmd)
    write_text(skill_file, render_claude_code_skill(args, context), force=args.force, rel_to=paths.target_root)
    generated["claude_code_skill"] = str(skill_file)

    return generated


register_harness_builder("claude-code", write_claude_code_harness_files)

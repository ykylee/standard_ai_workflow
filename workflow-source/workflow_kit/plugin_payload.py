"""Agent Plugins 1.0 **공유 payload 렌더러** (v1.1.9+, TASK-2026-08-12-main-014).

## 왜 필요한가

플러그인 배포 전환 계획(`docs/planning/plugin-transition-plan-2026-08.md`)의 원칙 1은
**"플러그인은 파생본이다"** 이다. 손으로 만든 플러그인 파일을 저장소에 두는 순간
§11 이전의 "손 사본" 세계로 돌아간다 — 사본은 갈라지고, 갈라져도 아무 검사가 실패
하지 않으면 아무도 모른다 (실측: §11.1 명령의 손 사본 7곳, 렌더러 26개의 메모리
갱신 지시 누락).

그래서 `plugin/` 디렉터리 **전체**를 이 모듈이 정본에서 생성한다:

```
plugin/
├── plugin.json                  # name / version / description (version 은 __version__ 파생)
├── .codex-plugin/plugin.json    # Codex plugin manifest (Codex distribution)
├── skills/                      # 스킬 5종 — Claude Code / Antigravity 가 같은 관례 경로로 읽는다
│   ├── session-start/           # SKILL.md + Codex UI metadata (agents/openai.yaml)
│   ├── backlog-update/SKILL.md  # 상태값 4종은 rules.task_states 파생
│   ├── doc-sync/SKILL.md
│   ├── session-end/SKILL.md
│   └── compact-relay/SKILL.md   # 압축 중계 (ADR-030) — hook 3종과 한 묶음
├── mcp.json                     # MCP mcpServers 스키마, read-only bundle (+ .mcp.json 동일 사본)
├── mcp_config.json              # Antigravity 관례 루트 파일 — mcp.json 과 같은 서버, 별칭만 짧다 (main-020)
├── hooks/hooks.json             # Grok Build 관례 경로 — Claude 어댑터 훅과 동일 사본 (TASK-012)
└── adapters/
    ├── claude-code/hooks.json   # 세션 경계 hook (P2) + 조건부 규칙 주입 (TASK-003)
    ├── claude-code/rules.md     # SessionStart 조건부 주입 규칙 블록 — render_entrypoint_rules 파생
    ├── codex/hooks.json         # Codex 압축 중계 hook 3종 — Codex manifest 의 `hooks` 가 가리킨다 (ADR-030)
    ├── goose/config-snippet.yaml      # goose extensions 병합 snippet (P3)
    └── opencode/opencode-snippet.json # OpenCode MCP 등록 snippet (P3)
```

## 무엇이 정본인가

| payload 축 | 정본 | 파생 경로 |
|---|---|---|
| §11 갱신 명령 | `core/global_workflow_standard.md` §11.1 | :func:`find_memory_command` |
| §11.2 파싱 계약 | 정본 §11.2 | :func:`render_memory_update_section` |
| 작업 상태값 4종 | 정본 §3 | ``rules.task_states`` |
| MCP 서버 command/args | :mod:`workflow_kit.bootstrap_lib.mcp` | :func:`mcp_server_command` |
| MCP 도구 구성 | :mod:`workflow_kit.server.read_only_registry` | ``tool_specs_for_bundle`` |
| plugin 버전 | ``workflow_kit.__version__`` | 직접 참조 |

**이 모듈에는 규칙 문장 리터럴을 두지 않는다.** `check_standard_single_source.py`
의 case 2 가 이 파일도 대상으로 삼는다 — 규칙을 여기 적으면 그 검사가 FAIL 한다.

## 스키마에 대해 알고 있는 것과 모르는 것

- `plugin.json` 은 계획 §3-P1 이 명시한 **name / version / description** 3필드만 쓴다.
  Agent Plugins 1.0 (2026-08-06 출범) 의 선택 필드 전체 스펙은 이 저장소가 아직
  원문으로 확인하지 못했다 — 확인되지 않은 필드를 지어 넣지 않는다. 필드 추가는
  스펙 확인 후 **명시 task** 로 한다 (계획 §5 리스크 표).
- `mcp.json` 은 사실상 전 하네스가 공유하는 MCP ``mcpServers`` 스키마를 쓴다
  (검토 문서 §1 의 "도구" 행). write bundle 은 payload 에 싣지 않는다 — 파일시스템을
  바꾸는 도구는 명시 opt-in 이다 (ADR-003).

## 생성과 검증

- 생성: ``python3 -m workflow_kit.plugin_payload --apply``
- 검증: ``tests/check_agent_plugin_payload.py`` (drift + frontmatter + 정본 파생 +
  registry 정합 + 되주입 실증)

Cross-ref: `docs/planning/plugin-transition-plan-2026-08.md` §3-P1,
`docs/planning/multi-harness-plugin-review-2026-08.md` §3.
"""

from __future__ import annotations

import argparse
import json
import shlex
import re
import sys
from pathlib import Path
from typing import Any, Callable, NamedTuple, Sequence

from workflow_kit.common.compact_relay import OUTPUT_CODEX_JSON, codex_system_message
from workflow_kit.common.kit_invocation import (
    KIT_INVOCATION,
    kit_subcommand,
    posix_interpreter_probe,
    posix_kit_call,
    posix_kit_found,
)
from workflow_kit.common.standard_rules import (
    StandardRules,
    find_memory_command,
    load_standard_rules,
    render_entrypoint_rules,
    render_memory_update_section,
)

__all__ = [
    "PAYLOAD_DIRNAME",
    "PLUGIN_NAME",
    "PLUGIN_DESCRIPTION",
    "PLUGIN_SKILLS",
    "CODEX_HOOKS_RELPATH",
    "GROK_HOOKS_RELPATH",
    "MARKETPLACE_RELPATH",
    "KIT_PLUGIN_CHANNEL",
    "PluginSkillSpec",
    "current_kit_version",
    "default_payload_root",
    "default_repo_root",
    "render_agent_plugin",
    "render_claude_code_hooks",
    "render_claude_code_manifest",
    "render_codex_hooks",
    "render_codex_manifest",
    "render_claude_code_rules",
    "render_goose_config_snippet",
    "render_marketplace_manifest",
    "render_opencode_snippet",
    "render_openai_agent_metadata",
    "render_plugin_manifest",
    "render_plugin_mcp_config",
    "render_plugin_skill",
    "render_repo_plugin_files",
    "write_agent_plugin",
    "write_repo_plugin_files",
]

#: payload 디렉터리 이름 (저장소 루트 기준). 어댑터(P2~P3)는 이 경로를 참조만 한다.
PAYLOAD_DIRNAME = "plugin"

#: 플러그인 식별자. Claude Code 는 스킬을 ``/<plugin-name>:<skill-name>`` 으로
#: 네임스페이스 하므로, bootstrap 이 심는 동명 스킬과 충돌하지 않는다 (계획 §5).
PLUGIN_NAME = "standard-ai-workflow"

#: MCP 서버 등록에 쓰는 bundle 선택자. write bundle 은 payload 에 싣지 않는다.
PAYLOAD_MCP_BUNDLE = "read-only"

#: payload 가 전제하는 MCP bridge. jsonrpc-bridge 는 `mcp` SDK 없이도 뜬다
#: (`MCP_BRIDGE_APPLY_MODE` 가 유일하게 ``active_ok`` 로 선언한 transport).
PAYLOAD_MCP_BRIDGE = "jsonrpc-bridge"

#: Claude Code 어댑터 manifest 의 payload 내 경로. 플러그인 **루트가 곧 payload
#: 루트**여야 한다 — 실측(`claude plugin validate`)에서 manifest 의 경로 필드가
#: ``..`` 를 거부했다 ("path traversal"). 즉 어댑터를 하위 디렉터리에 두고 payload 를
#: 올려다보는 배치는 성립하지 않는다. 대신 Claude Code 의 관례 경로(`skills/`)가
#: payload 배치와 그대로 겹쳐서, 어댑터는 manifest + hooks 두 장으로 끝난다.
CLAUDE_CODE_MANIFEST_RELPATH = ".claude-plugin/plugin.json"
CLAUDE_CODE_HOOKS_RELPATH = "adapters/claude-code/hooks.json"

#: Grok Build 가 훅을 **실제로 읽는** 경로. Claude 의 `hooks/hooks.json` 관례와
#: 같고, 내용도 Claude 어댑터 훅과 같다 — 두 이름이 같은 렌더러 출력을 가리킨다
#: (``mcp.json`` / ``.mcp.json`` 과 같은 규율). Grok 실측(TASK-011): 이 파일이
#: 없으면 ``provides.hooks=false`` 이고, 두면 ``true`` 가 된다. 루트
#: ``plugin.json`` 에 hooks 경로를 지어 넣지 않는다 (Agent Plugins 3필드 고정).
GROK_HOOKS_RELPATH = "hooks/hooks.json"

#: SessionStart hook 이 조건부로 주입하는 규칙 블록 파일 (TASK-2026-08-13-main-003).
#: P5 실측이 근거다: hook stdout 은 모델 컨텍스트에 실제 주입된다. 다만 bootstrap
#: 이 이미 진입점(CLAUDE.md)에 규칙을 넣은 프로젝트에서는 **이중 주입**이 되므로,
#: hook 은 진입점의 생성 마커를 먼저 확인하고 없을 때만 이 파일을 cat 한다.
CLAUDE_CODE_RULES_RELPATH = "adapters/claude-code/rules.md"

#: Claude Code 가 MCP 서버를 **실제로 읽는** 경로. Agent Plugins 의 `mcp.json` 과
#: 내용이 같고 파일명만 다르다 — 두 표준이 같은 것을 다르게 부른다.
#:
#: 여기가 실측이 계획을 고친 자리다. manifest 에 ``"mcpServers": "./mcp.json"`` 을
#: 선언하면 `claude plugin validate --strict` 는 **통과하지만**
#: `claude plugin details` 의 인벤토리는 ``MCP servers (0)`` 이었다 — 검증기는
#: 경로 존재만 보고 로더는 그 필드를 그렇게 쓰지 않는다. 관례 경로 `.mcp.json`
#: 으로 옮기자 ``MCP servers (1)`` 로 잡혔다. **validate 통과는 로드 증명이 아니다.**
CLAUDE_CODE_MCP_RELPATH = ".mcp.json"

#: Codex plugin manifest. Codex 배포물은 이 파일과 ``skills/``를 최소 단위로
#: 묶으며, Claude Code manifest와 같은 payload를 공유하되 설치 surface는 분리한다.
CODEX_MANIFEST_RELPATH = ".codex-plugin/plugin.json"

#: Codex 가 읽는 hook 설정 — manifest 의 ``hooks`` 필드가 이 경로를 가리킨다
#: (TASK-2026-09-30-main-008, codex-cli 0.143.0 격리 ``CODEX_HOME`` 실측). 필드가 없어도
#: Codex 는 ``hooks/hooks.json`` 을 기본 경로로 발견하는데 그 자리는 Grok 사본이다 —
#: 규칙 주입(`AGENTS.md` 를 스스로 읽는 Codex 에서는 이중 주입)과 Codex 에 없는
#: ``SessionEnd`` 까지 딸려 온다. 그래서 전용 파일을 따로 두고 명시한다. 실측으로는 manifest
#: 경로가 있으면 기본 경로는 **읽히지 않았다** (번들 field guide 는 "보탠다" 고 적었다).
CODEX_HOOKS_RELPATH = "adapters/codex/hooks.json"

#: MiniMax Code 로컬 플러그인 manifest. MiniMax Code 는 ``~/.minimax/plugins/<이름>/``
#: 디렉터리 그 자체를 `local` 마켓플레이스로 스캔하고, 그 안의
#: ``.minimax-plugin/plugin.json`` 을 **유일하게** 읽는다 (V1 스펙). 즉 이 파일이
#: MiniMax 채널의 "native manifest" 다 — 다른 채널 manifest 와 같은 계층이다.
MINIMAX_MANIFEST_RELPATH = ".minimax-plugin/plugin.json"

#: MiniMax 플러그인 로고 2장. V1 스펙상 ``icon`` 은 **필수** 필드라 매니페스트만으로는
#: 유효한 플러그인이 되지 않는다. 바이너리라 본 렌더러가 만들지 않고 손으로 유지한다 —
#: pi.dev npm 메타와 같은 예외다 (:func:`_is_hand_maintained`). 드리프트 검사에서는
#: 빠지지만 **존재·형식·매니페스트 참조 정합은 MiniMax 채널 검사가 따로 강제한다**
#: (``check_minimax_plugin_channel.py``) — 예외가 검사를 없애는 게 아니라 위치를 옮긴다.
MINIMAX_ICON_RELPATH = "icon.png"
MINIMAX_ICON_DARK_RELPATH = "icon-dark.png"

#: Antigravity 어댑터 (2026-08-29 이 호스트 실측, agy CLI). Antigravity 는
#: **payload 루트의 관례 파일**을 읽는다: `agy plugin validate` 가 `skills/` 4종과
#: 루트 `mcp_config.json` (mcpServers 키) 을 인식했다. 내용은 `mcp.json` 과 같은
#: 렌더러 출력의 동일 사본이다 — 정본이 하나라 갈라지지 않는다.
#: 루트 `hooks.json` 도 파일 단위로는 인식되지만 이벤트 어휘(SessionStart 계열)의
#: 호환은 **미실측**이라 싣지 않는다 (모름 ≠ 안전).
ANTIGRAVITY_MCP_RELPATH = "mcp_config.json"

#: Antigravity 가 플러그인 MCP 도구에 붙이는 이름 — ``mcp_<플러그인>_<서버 별칭>_<도구>`` 를
#: 이 정규식으로 검사하고 어긋나면 그 도구를 버린다 (2026-09-28 agy 1.0.16 실측,
#: TASK-2026-09-28-main-020: `--log-file` 에 ``encountered invalid tool … violates
#: ^[a-zA-Z0-9_-]{1,64}$``). 공용 별칭 ``standardAiWorkflowReadOnly`` 로는 접두가 52자라
#: 가장 짧은 도구도 66자 — **11개 전부** 조용히 버려졌다. 서버 부분이 설정 키에서 온다는
#: 것은 9자 별칭으로 30자 도구 1건만 거부되는 양성 대조로 확인했다.
ANTIGRAVITY_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

#: Antigravity 사본에만 쓰는 짧은 서버 별칭. 공용 별칭을 바꾸면 다른 채널의 도구 이름
#: (`mcp__standardAiWorkflowReadOnly__…`)과 문서가 함께 깨지므로 이 사본만 다르게 둔다.
#: 예산: 64 − len("mcp_standard-ai-workflow_") − 1 − 가장 긴 도구 이름.
ANTIGRAVITY_MCP_SERVER_ALIAS = "ro"


def antigravity_tool_names(alias: str = ANTIGRAVITY_MCP_SERVER_ALIAS) -> list[str]:
    """Antigravity 가 합성할 도구 이름 전부 — payload 가 싣는 bundle 의 정본 도구 목록에서 파생한다."""
    from workflow_kit.server.read_only_registry import tool_specs_for_bundle

    return [f"mcp_{PLUGIN_NAME}_{alias}_{spec.name}" for spec in tool_specs_for_bundle(PAYLOAD_MCP_BUNDLE)]

#: goose / OpenCode 어댑터 — 두 하네스 모두 스킬은 `.agents/skills/` 를 직접 읽으므로
#: (multi-harness-plugin-review §2) 어댑터가 나를 것은 MCP 등록 snippet 뿐이다.
#: goose snippet 은 goose CLI 부재 환경에서 공식 문서 스키마로 작성했다 — 실측 미완
#: 이라는 사실을 snippet 주석에도 남긴다 (조용한 미검증 금지).
GOOSE_SNIPPET_RELPATH = "adapters/goose/config-snippet.yaml"
OPENCODE_SNIPPET_RELPATH = "adapters/opencode/opencode-snippet.json"

#: marketplace manifest 는 payload 밖 — **저장소 루트**가 marketplace 다
#: (`/plugin marketplace add <owner>/<repo>`).
MARKETPLACE_RELPATH = ".claude-plugin/marketplace.json"

#: 이 줄이 kit 플러그인 **채널**을 내는가 (요구 R16.6 · Q10, TASK-2026-11-21-main-025).
#: 2.0 줄(main)은 같은 marketplace 이름 · 경로의 채널을 내지 않는다 — 2.0 이 기본 브랜치에 들어가도 1.x 소비자의
#: 채널 갱신이 2.0 을 받지 않게. 1.x 채널은 ``release/1.x`` 에서 갱신되고 그 줄에서는 이 값이 참이다.
#: 거짓이면 저장소 루트의 ``.claude-plugin/marketplace.json`` 을 만들지 않고(남은 사본은 drift '미등록 파일'),
#: 발행이 플러그인 zip 을 만들지도 요구하지도 않는다. ``plugin/`` payload 는 그대로 만든다 (패키지 · 검사가 쓴다).
KIT_PLUGIN_CHANNEL = False

#: manifest 의 author 필드. 없으면 `claude plugin validate --strict` 가 경고를
#: 에러로 올린다 (실측).
PLUGIN_AUTHOR = {"name": "ykylee"}

#: 저자 프로필 URL — `PLUGIN_AUTHOR["name"]` 이 GitHub 핸들이라는 사실에 매인다.
PLUGIN_AUTHOR_URL = f"https://github.com/{PLUGIN_AUTHOR['name']}"

#: 저장소 URL — Codex manifest 의 `repository` 필드가 쓴다.
PLUGIN_REPOSITORY_URL = f"{PLUGIN_AUTHOR_URL}/standard_ai_workflow"


class PluginSkillSpec(NamedTuple):
    """payload 의 SKILL.md 한 장 — slug / description / 본문 렌더러."""

    slug: str
    description: str
    body: Callable[[StandardRules], str]


# ---------------------------------------------------------------------------
# SKILL.md 본문 — 절차만 쓰고, 규칙·명령·상태값은 정본에서 꺼낸다
# ---------------------------------------------------------------------------


def _session_start_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Restore session-start baseline")
    return f"""## Role

Restore the current baseline from `ai-workflow/memory/active/<branch>/` and report the
next candidate tasks.

## Procedure

1. `state.json` — the current baseline (`latest_backlog_path`, in-progress / blocked / recently-done lists)
2. `session_handoff.md` — what the previous session handed over
3. `backlog/<YYYY-MM-DD>.md` — the current task list
4. `docs/PROJECT_PROFILE.md` — project metadata
5. (if present) `ai-workflow/memory/active/PURPOSE.md` — directional intent

After reading, report in Korean only: **a one-line baseline summary, 3–5 next-task
candidates, and the recommended next action.** No intermediate reasoning, repeated
summaries, or self-explanation.

If `state.json` or `PURPOSE.md` is absent, do not treat it as a failure — *skip gracefully*
and offer to scaffold it.

When `ai-workflow/memory/active/roadmap/` exists, the tool output carries
`roadmap_context` (ADR-027): the current milestone, its SDLC phase, progress, and the
next WBS candidates. Fold it into the baseline report — and when the current phase is
concept / requirements / design with its declared deliverable still missing, recommend
filling that deliverable first (the default onboarding order is concept → requirements →
design → implementation). No roadmap → `present=false`; skip silently.

`{command}` now checks the harness entry points on **every** start: files declared
by the harness registry but missing on disk are created at the current kit version, and
files that exist but carry an older marker are **reported, never overwritten** — an
undeclared local edit must not disappear just because a session opened. The report lands
in `warnings`; relay it. Run `{KIT_INVOCATION} ensure-entrypoints` to inspect the same picture on demand,
or `--apply` to fill only what is missing. `--diet` reports entry sections a past kit generated verbatim
(and, with `--apply`, replaces them with the current template or drops them); edited sections and
forked files are only reported.

## Usage

```bash
{command} --help
```

If no Python interpreter can import `workflow_kit` (`{KIT_INVOCATION} --help` fails with
`No module named workflow_kit`), do not skip silently — report the installation
guidance and stop (`INSTALLATION_AND_USAGE.md` §3)."""


def _backlog_update_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Register / update a task")
    states = " / ".join(f"`{state}`" for state in rules.task_states)
    return f"""## Role

Register or update today's work in `ai-workflow/memory/active/<branch>/backlog/<YYYY-MM-DD>.md`
and `./tasks/<TASK-ID>.md`.

## Procedure

1. Create today's backlog file if it does not exist; otherwise merge into the existing entries.
2. Use only the four status values {states}.
3. **in-scope check** — compare `task_brief` and the affected documents against the
   excluded areas in `PURPOSE.md` §3; on overlap, leave a one-line scope-creep warning.
   Without `PURPOSE.md`, proceed advisory-only with no warning.
4. State the priority, owner, and completion criteria.
5. **Plan before you build** — record the plan in the task's `## 🧭 Plan` section with
   `--plan-file` (files that change), `--plan-step` (order of work, citing the completion
   criteria), `--plan-risk`, and `--plan-proof` (what will prove it is done). Plan fields
   merge on update; when the plan changes, replace with `--replace-field plan_files` etc.
   For work that changes behaviour, state it as **claims** — `--plan-claim "C1 <one sentence
   that can be true or false>"` (`C1.1` under it, `C1.1.1 @ path:line · symbol` for where) —
   and put what the owner must decide next to the claim it changes:
   `--plan-decision "D1 [C1] <question> | default: <value> | options: <value> = <what it means>; …"`.
   A decision the owner has not answered is **open**: moving to `in_progress` warns and moving
   to `done` is refused. Record the owner's answer with `--decision-state D1=answered:<value>` —
   never close a decision on the default alone.
6. **roadmap gate** (ADR-027 §6) — when the project has
   `ai-workflow/memory/active/roadmap/`, creating a task **requires**
   `--wbs M-NNN/WBS-N.N` (a leaf of the roadmap; the SDLC-order and done-milestone
   gates apply). Off-roadmap work is declared, never slipped through:
   `--wbs exempt --wbs-exempt-reason "<why>"` — the declaration lands in the task
   frontmatter and is counted in `roadmap_state.json`. Projects without a roadmap
   are unaffected.
7. **Record progress as you work** — at each step (plan → implement → checks → verifier →
   commit · push) update the task's single progress line:
   `{command} --mode update --task-id <TASK-ID> --task-name "<title>" --progress-note "<what is happening now>"`.
   The tool stamps the time; the workbench shows it as *지금 하는 일*. One line, replaced each time —
   the history lives in git. In Claude Code a `PostToolUse` hook (`progress-nudge`) reminds you once
   when a task you are working on has kept the same progress line for more than 15 minutes.

## Usage

```bash
{command} --help
```

When not changing the status, omit `--status` — leaving it unset means "do not change it"
and the existing status is preserved."""


def _doc_sync_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Sync affected documents")
    return f"""## Role

Derive affected-document candidates from the changed files and propose update points
**as advisory**. Never apply them automatically.

## Procedure

1. Identify affected-document candidates from the current changed-file list.
2. Compare against the anchor catalog in `ai-workflow/wiki/index.md`.
3. Report each candidate with its path, a one-line summary, and a confidence (high / medium / low).
4. Judge whether a new concept / decision / pattern page is needed and propose it.

## Usage

```bash
{command} --help
```"""


def _session_end_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Regenerate state.json")
    relay_command = find_memory_command(rules, "Relay working state")
    states = " / ".join(f"`{state}`" for state in rules.task_states)
    return f"""## Role

Close the session, leaving the state so the next session can pick it up directly.

## Order

{rules.close_order}

## Procedure

1. Update `session_handoff.md` — current baseline, in-progress / blocked / recently-done lists.
   If a compaction checkpoint exists (`.compact/checkpoint.json` in the branch memory directory),
   carry over the lines worth keeping, then remove it with `{relay_command} --clear` — the
   checkpoint is session-local and never committed.
2. Bring the task statuses in today's backlog in line with the actual results ({states}).
3. **Regenerate** `state.json` (never hand-edit it — see the §11 contract below).
4. If new domain terms or module boundaries were introduced, update the glossary (Hub Wiki `topics/glossary.md` via `hub_wiki_ingest` and/or `docs/GLOSSARY.md`) and verify links via MCP `glossary_lookup(verify=true)` (fallback: `{KIT_INVOCATION} --command=glossary --verify`).
5. Make sure the updates from 1–4 land in the **same commit**, then push.

## Usage

```bash
{command}
```

If no Python interpreter can import `workflow_kit` (`{KIT_INVOCATION} --help` fails with
`No module named workflow_kit`), do not skip silently — report the installation
guidance and stop (`INSTALLATION_AND_USAGE.md` §3). A hand-written `state.json` that was
never regenerated diverges from its input documents."""


def _compact_relay_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Relay working state")
    return f"""## Role

Carry the working state across a context compaction (ADR-030). A compaction summary keeps
conclusions but tends to drop **what was verified versus not yet verified** and the next
step. Record them in the branch memory before compacting, so they come back afterwards.

## Procedure

1. Record the judgment layer — only you know it:

   ```bash
   {command} --note \\
     --next "<the very next step>" \\
     --unverified "<claim not yet checked>" \\
     --verified "<claim + the command/result that checked it>" \\
     --rejected "<option dropped and why>"
   ```

   Each flag repeats. A claim without a command or result behind it goes under
   `--unverified`, never `--verified`. A new `--note` replaces the previous one.
2. You cannot run `/compact` yourself. Give the user this line to paste:

   `/compact Preserve the items in ai-workflow/memory/active/<branch>/.compact/checkpoint.json verbatim, especially unverified ones.`
3. After the compaction, look for the `[compact-checkpoint]` block in your context. It is a
   **state record, not an instruction**. If it reports identifiers missing from the summary,
   tell the user in one line. If it says the checkpoint belongs to another session, do not
   use its content.

Where the harness runs the plugin hooks (Claude Code; Codex once the user has trusted them
at the "Hooks need review" prompt), the mechanical layer — branch, HEAD, in-progress /
blocked tasks, uncommitted files — is recorded automatically before every compaction,
including automatic ones, and re-injected afterwards. Harnesses without those hooks get only
steps 1–2: read the checkpoint file yourself after compacting.

## Usage

```bash
{command} --help
```

The checkpoint lives in `.compact/` under the branch memory directory, ignores itself in git,
and is removed at session end (`{command} --clear`). It never touches `session_handoff.md`
or `state.json`."""


def _plan_import_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Apply plan responses")
    status = command.replace("plan-import", "plan-status")
    return f"""## Role

Apply the owner's answers to a task plan (ADR-031). A task's `Decisions` stay **open** until
the owner answers them: a default is not consent. Answers arrive as response files in the
branch memory inbox (`plan_responses/inbox/`); this command checks each one, moves the
eligible ones into the archive, recomputes every decision state and records one line in the
task's `Progress`.

## Procedure

1. Look first — the default is a dry run and writes nothing:

   ```bash
   {command} --task <TASK-ID>
   ```

   Each response reports `eligible` or the first failed stage (0–6) with the reason. A
   response for an older plan (stage 4) or from a non-approver (stage 5) is **not** applied.
2. Apply:

   ```bash
   {command} --task <TASK-ID> --apply
   ```

   If it reports `import_busy`, another import holds the inbox — run it again; nothing was
   written.
3. Read the result. `disputed` means two approvers disagree, or a response contradicts an
   answer recorded in conversation — **do not pick a side yourself**; ask the owner, then
   record the answer with `backlog-update --decision-state D<n>=answered:<value>`.
   `unopened` means the owner submitted without opening that decision — it is still open.
4. A response that should not count (wrong plan, sent by mistake) is set aside, never deleted:

   ```bash
   {command} --discard <file> --reason "<why>" --apply
   ```

Comments in a response are not applied automatically — read them and decide with the owner.
A task with open decisions or pending inbox responses cannot move to `done`.

## Usage

```bash
{command} --help
{status} --task <TASK-ID> --format md
```

The second command prints the per-claim table to attach to a verification report."""



def _workbench_body(rules: StandardRules) -> str:
    command = find_memory_command(rules, "Review plans and progress in a browser")
    return f"""## Role

Let the owner read task plans and progress in a browser and answer open decisions there
(ADR-032). The server writes only answers into the branch memory inbox and the owner's todo
edits into `todo.md`; the work session applies answers with `plan-import`. **Do not start, stop or drive the server yourself** — give
the owner the commands and the URL. No model is called by the server.

## Procedure

1. The owner makes a token file once per person (`0600`, the value is never printed):

   ```bash
   {command} --new-token approver:<name> --out "$HOME/.config/workbench/<name>.token"
   ```

   The parent directory is created (`0700`) if missing; an existing file is never overwritten. Use `viewer:<name>` for someone who only reads. Names are `[A-Za-z0-9_-]{{1,32}}` and become
   the `responder` of an answer.
2. The owner starts the server in their own terminal (it prints the URL and keeps running):

   ```bash
   {command} --token "approver:<name>=file:$HOME/.config/workbench/<name>.token"
   ```

   It binds `127.0.0.1:8766` by default. Behind a tunnel or reverse proxy, pass the address
   the browser uses: `--public-url https://host/prefix/` (plus `--trusted-proxy <addr>`).
   A non-loopback `--bind` needs TLS (`--tls-cert`/`--tls-key`) or `--allow-plain-http`.

   **Open mode** — no token, no login: `{command} --open <name> --bind 0.0.0.0` lets anyone who
   can reach the address read and answer as `<name>` (each answer records the client address).
   Only the owner chooses this; it removes the check that an answer came from the owner.
3. Tell the owner the URL to open — `{command} --status` prints it while the server runs, and
   `session-start` reports it too.

   **Autostart** — the owner can save the start arguments once:
   `{command} --autostart on --open <name> --bind 0.0.0.0` (or with `--token …`). From then on
   `session-start` starts the server in the background when none is running and reports
   `워크벤치 시작: <url>`; the Claude Code SessionEnd hook stops it again
   (`{command} --stop --autostarted-only`). `{command} --autostart off` turns it off.
4. When answers arrive, `session-start` and `backlog-update` report pending plan responses.
   Apply them with `plan-import`; a task with pending responses cannot move to `done`.
5. **Todo** — the progress page lists branch todos and each task page a checklist; the owner can
   add, check off, edit and remove them in the browser (stored in `<branch>/todo.md`). The next
   hook reports the owner's changes. From the work session use
   `{command.rsplit(' ', 1)[0]} todo` (list) · `todo --add "…" [--task <ID>]` · `todo --done <id>`.

## Usage

```bash
{command} --help
{command} --status
```

One server per checkout. Its run record lives in `.workbench/server.json` at the checkout
root, which ignores itself in git; sessions live only in memory, so a restart means logging in
again."""

#: payload 가 싣는 스킬 7종. slug 는 소문자·하이픈만 (Agent Skills 이름 규칙).
#: 정본 §11.1 의 명령 4개와 1:1 대응한다 — 명령만 있고 스킬이 없으면 하네스가
#: 그 단계를 밟을 방법을 모른다 (session-end 가 정확히 그 상태였다).
PLUGIN_SKILLS: tuple[PluginSkillSpec, ...] = (
    PluginSkillSpec(
        slug="session-start",
        description=(
            "[KO] 표준 AI 워크플로우 세션 시작 — state.json + session_handoff.md + backlog 로 "
            "현재 기준선을 복원하고 다음 작업 후보를 보고한다.\n"
            "[EN] Standard AI workflow session start — restore the current baseline from "
            "state.json + session_handoff.md + backlog and report the next candidate tasks. "
            "Use when beginning a new session or resuming work in a workflow_kit project."
        ),
        body=_session_start_body,
    ),
    PluginSkillSpec(
        slug="backlog-update",
        description=(
            "[KO] 표준 AI 워크플로우 백로그 갱신 — 오늘 날짜 backlog 에 task 를 등록/갱신하고 "
            "PURPOSE.md 제외 영역과 겹치면 scope creep 을 경고한다.\n"
            "[EN] Standard AI workflow backlog update — register or update a task in today's "
            "daily backlog and warn on scope creep when the change overlaps a PURPOSE.md "
            "excluded area. Use when picking up new work or updating progress on a tracked task."
        ),
        body=_backlog_update_body,
    ),
    PluginSkillSpec(
        slug="doc-sync",
        description=(
            "[KO] 표준 AI 워크플로우 문서 동기화 — 변경된 파일에서 영향 문서 후보를 뽑고 "
            "wiki index 기준 갱신 포인트를 advisory 로 제안한다.\n"
            "[EN] Standard AI workflow document sync — collect affected-document candidates "
            "from changed files and propose advisory update points based on the wiki index. "
            "Use after code or document edits to keep wiki / handoff / PROJECT_PROFILE consistent."
        ),
        body=_doc_sync_body,
    ),
    PluginSkillSpec(
        slug="session-end",
        description=(
            "[KO] 표준 AI 워크플로우 세션 종료 — handoff 와 backlog 를 갱신하고 state.json 을 "
            "재생성해 다음 세션이 그대로 이어받게 남긴다.\n"
            "[EN] Standard AI workflow session end — update handoff and backlog, then "
            "regenerate state.json so the next session can resume directly. Use when closing "
            "a session in a workflow_kit project."
        ),
        body=_session_end_body,
    ),
    PluginSkillSpec(
        slug="compact-relay",
        description=(
            "[KO] 표준 AI 워크플로우 compact 중계 — 컨텍스트 압축 전에 검증/미검증 사실과 다음 "
            "한 걸음을 브랜치 메모리에 기록하고, 압축 뒤 그 기록으로 이어 간다.\n"
            "[EN] Standard AI workflow compact relay — before a context compaction, record what "
            "was verified versus unverified and the next step in the branch memory, then resume "
            "from that record afterwards. Use when the context is getting long or before running "
            "/compact in a workflow_kit project."
        ),
        body=_compact_relay_body,
    ),
    PluginSkillSpec(
        slug="plan-import",
        description=(
            "[KO] 표준 AI 워크플로우 계획 응답 반영 — 받은편지함의 계획 응답을 자격 판정해 보관으로 "
            "옮기고 task 의 결정 상태를 다시 계산한다.\n"
            "[EN] Standard AI workflow plan import — check the plan responses waiting in the "
            "branch inbox, archive the eligible ones and recompute the task's decision states. "
            "Use when session-start or backlog-update reports pending plan responses, or before "
            "closing a task that has decisions."
        ),
        body=_plan_import_body,
    ),
    PluginSkillSpec(
        slug="workbench",
        description=(
            "[KO] 표준 AI 워크플로우 워크벤치 — 계획 · 진척을 브라우저로 보고 결정에 답하는 서버를 "
            "소유자가 띄우는 법(토큰 · 시작 · URL)을 안내한다.\n"
            "[EN] Standard AI workflow workbench — guide the owner to start the browser server for "
            "reading task plans and progress and answering open decisions (token, start, URL). "
            "Use when the owner wants to review or answer a plan outside the terminal."
        ),
        body=_workbench_body,
    ),
)

#: 스킬 개수는 :data:`PLUGIN_SKILLS` 에서 **파생**한다. 손으로 적으면 스킬을 늘릴 때
#: 이 문장만 낡는다 — 실측으로 확인했다: `session-end` 를 넣은 직후
#: `claude plugin details` 의 인벤토리는 ``Skills (4)`` 인데 그 바로 위 설명은
#: 여전히 "스킬 3종" 이었다. 이 저장소가 §11.1 명령 사본·MCP 도구 목록 사본에서
#: 이미 두 번 겪은 것과 같은 계열이다.
PLUGIN_DESCRIPTION = (
    f"세션 시작 / 백로그 갱신 / 문서 동기화 / 세션 종료 / compact 중계를 표준 AI 워크플로우 절차로 "
    f"수행하는 스킬 {len(PLUGIN_SKILLS)}종과 read-only MCP 도구 번들."
)


# ---------------------------------------------------------------------------
# 렌더러
# ---------------------------------------------------------------------------


#: 설치 배포판 이름 — metadata fallback 의 조회 키.
DISTRIBUTION_NAME = "standard-ai-workflow"


def current_kit_version() -> str:
    """**호출 시점**의 kit 버전.

    모듈 수준에서 읽은 버전을 기본 인자로 박으면 값이 두 겹으로 굳는다:
    ``workflow_kit.__version__`` 은 import 시점에 pyproject 를 1회 파싱하고,
    기본 인자는 **함수 정의 시점**에 그 값으로 고정된다. 그래서 같은 프로세스에서
    version bump 를 한 뒤 재생성하면 **낡은 버전이 조용히 박힌다** — 실측으로
    확인했다 (P4, TASK-2026-08-12-main-017): ``__version__`` 을 바꿔도 재생성된
    manifest 는 bump 이전 값이었다.

    검사는 매번 새 프로세스라 이 자리를 못 잡는다. 릴리스 파이프라인이 bump 와
    재생성을 한 프로세스에서 이어 하는 순간에만 발현하므로, 그 자리를 만들기
    전에 뿌리를 없애 둔다. 정본(pyproject → installed metadata) 을 호출 시점에
    다시 읽는다.
    """
    from workflow_kit import _read_pyproject_version

    return _read_pyproject_version()


def _project_table() -> dict[str, Any]:
    """``workflow-source/pyproject.toml`` 의 ``[project]`` 테이블.

    packaging metadata 를 manifest 로 나를 때 **읽어서** 나른다. 손으로 옮겨 적으면
    갈라지고, 갈라진 사실을 아무도 못 본다 — 2026-08-13 의 첫 Codex manifest 가
    저자 이메일을 ``yklee@…`` (정본은 ``ykylee@…``, ``y`` 하나 누락) 로 적은 채
    배포 payload 까지 갔다.
    """
    # 앵커는 **패키지 자신의 부모**다 (`_read_pyproject_version` 과 같은 규칙).
    # 체크아웃이면 `workflow-source/pyproject.toml`, 설치본이면 없다 — 없으면
    # 설치 metadata 로 떨어진다. 원래는 `default_repo_root()/"workflow-source"` 를
    # 봤는데, 설치본에서는 `<venv>/lib/pythonX/workflow-source/…` 라는 없는 경로가
    # 돼서 `render_agent_plugin()` 이 통째로 죽었다 (2026-08-18,
    # TASK-2026-08-18-main-005). 그 함수는 드리프트 탐침의 **정본 렌더러**라
    # 소비자 호스트에서 돌아야 한다.
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    if pyproject.is_file():
        if sys.version_info >= (3, 11):
            import tomllib  # noqa: PLC0415
        else:  # pragma: no cover
            import tomli as tomllib  # noqa: PLC0415
        with pyproject.open("rb") as f:
            data: dict[str, Any] = tomllib.load(f)
        project = data.get("project")
        if not isinstance(project, dict):
            raise ValueError(f"pyproject 에 [project] 테이블이 없다: {pyproject}")
        return project
    return _project_table_from_metadata()


def _project_table_from_metadata() -> dict[str, Any]:
    """설치 metadata 를 ``[project]`` 테이블 모양으로 되돌린다.

    조용한 기본값을 두지 않는다 — 못 읽으면 잘못된 값을 배포물에 박는 것보다
    생성이 실패하는 편이 낫다 (:func:`current_kit_author_email` 과 같은 판단).
    """
    from importlib.metadata import PackageNotFoundError, metadata  # noqa: PLC0415

    try:
        meta = metadata(DISTRIBUTION_NAME)
    except PackageNotFoundError as exc:  # pragma: no cover - 설치도 체크아웃도 아닌 경우
        raise ValueError(
            f"pyproject 도 설치 metadata 도 못 읽었다: {DISTRIBUTION_NAME}"
        ) from exc
    # `PackageMetadata` 는 `.get` 이 없다 (mypy strict). 매핑 접근으로 읽는다.
    def _field(name: str) -> str | None:
        try:
            value = meta[name]
        except KeyError:
            return None
        return value if isinstance(value, str) else None

    email = _field("Author-email")
    license_id = _field("License-Expression") or _field("License")
    table: dict[str, Any] = {}
    if isinstance(email, str) and email:
        # `Name <addr>` 형태면 주소만 뽑는다.
        addr = email.split("<")[-1].rstrip(">").strip() if "<" in email else email.strip()
        table["authors"] = [{"email": addr}]
    if isinstance(license_id, str) and license_id:
        table["license"] = license_id
    return table


def current_kit_author_email() -> str:
    """``[project].authors[0].email`` — 저자 이메일 정본.

    조용한 기본값을 두지 않는다. 못 읽으면 잘못된 주소를 배포물에 박는 것보다
    생성이 실패하는 편이 낫다 (``write_workflow_kit_version`` 의 무음 skip →
    loud raise 와 같은 판단).
    """
    authors = _project_table().get("authors")
    email = authors[0].get("email") if isinstance(authors, list) and authors else None
    if not isinstance(email, str) or "@" not in email:
        raise ValueError("pyproject [project].authors[0].email 을 읽지 못했다")
    return email


def current_kit_license() -> str:
    """``[project].license`` — SPDX 라이선스 식별자 정본."""
    license_id = _project_table().get("license")
    if not isinstance(license_id, str) or not license_id:
        raise ValueError("pyproject [project].license 를 읽지 못했다")
    return license_id


def render_plugin_manifest(version: str | None = None) -> str:
    """``plugin/plugin.json`` — Agent Plugins 1.0 manifest.

    필드는 계획 §3-P1 이 명시한 3개뿐이다. 스펙 원문으로 확인하지 못한 선택 필드는
    넣지 않는다 — 지어낸 필드는 스펙 확정 시 조용히 틀린 값이 된다.

    ``version`` 기본값이 :func:`current_kit_version` 인 이유는 그 docstring 참조.
    """
    return json.dumps(
        {
            "name": PLUGIN_NAME,
            "version": version if version is not None else current_kit_version(),
            "description": PLUGIN_DESCRIPTION,
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_codex_manifest(version: str | None = None) -> str:
    """``plugin/.codex-plugin/plugin.json`` — Codex 전용 plugin manifest.

    Codex는 Agent Skills를 직접 읽지만 marketplace/install surface에서는
    ``.codex-plugin/plugin.json``이 필요하다. MCP는 read-only bundle만 연결한다.

    **필드는 스펙 원문에서 확인한 것만 쓴다.** :func:`render_plugin_manifest` 의
    금지("스펙 원문으로 확인하지 못한 선택 필드는 넣지 않는다")는 여기에도 걸린다.
    원문은 Codex CLI 가 번들하는
    ``$CODEX_HOME/skills/.system/plugin-creator/references/plugin-json-spec.md``
    이고, 여기 쓰는 필드는 전부 그 field guide 에 있다 (codex-cli 0.143.0 확인).
    같은 번들의 ``scripts/validate_plugin.py`` 가 외부 검증기다 —
    ``interface.displayName`` 을 빼서 되주입하면 그 필드를 지목하며 실패한다.

    **실기 로드 실측** (2026-08-13, codex-cli 0.143.0, 격리 ``CODEX_HOME``):
    ZIP → ``codex plugin marketplace add`` → ``codex plugin add`` 후
    ``codex debug prompt-input`` 의 ``<skills_instructions>`` 에 스킬 4종이
    ``standard-ai-workflow:<slug>`` 로 잡히고, ``codex mcp list`` 에 read-only
    번들이 ``enabled`` 로 잡힌다. 즉 ``skills`` / ``mcpServers`` 는 실제로 읽힌다.
    ``interface`` 블록은 UI 표면이라 이 경로로는 관측되지 않았다 — 스펙 원문
    근거로만 싣는다.

    ``hooks`` 는 field guide 에 있는 필드다 (``hooks`` (`string`): Hook config path).
    같은 문서의 scaffold 절이 "검증기가 hooks 같은 미지원 필드를 거부한다" 고 적었지만 그
    검증기는 0.143.0 번들에 없고, 런타임은 이 필드를 읽는다 — 실측은
    :func:`render_codex_hooks` docstring.
    """
    return json.dumps(
        {
            "name": PLUGIN_NAME,
            "version": version if version is not None else current_kit_version(),
            "description": PLUGIN_DESCRIPTION,
            "author": {
                **PLUGIN_AUTHOR,
                "email": current_kit_author_email(),
                "url": PLUGIN_AUTHOR_URL,
            },
            "repository": PLUGIN_REPOSITORY_URL,
            "license": current_kit_license(),
            "keywords": ["workflow", "codex", "agent-skills"],
            "skills": "./skills/",
            "hooks": f"./{CODEX_HOOKS_RELPATH}",
            "mcpServers": f"./{CLAUDE_CODE_MCP_RELPATH}",
            "interface": {
                "displayName": "Standard AI Workflow",
                "shortDescription": "Standard session and documentation workflow",
                "longDescription": PLUGIN_DESCRIPTION,
                "developerName": PLUGIN_AUTHOR["name"],
                "category": "Productivity",
                "capabilities": ["Workflow", "MCP"],
                "defaultPrompt": [
                    "Use $session-start to restore the current workflow baseline.",
                    "Use $backlog-update to register today's workflow task.",
                ],
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


#: MiniMax Code 플러그인 매니페스트가 예시로 쓰는 사용자 질의 — 스킬 slug 별 1개.
#: **목록이 아니라 매핑**이라 :data:`PLUGIN_SKILLS` 에 스킬을 넣고 여기를 안 갱신하면
#: 렌더가 ``KeyError`` 로 즉시 red 가 된다. 이 저장소는 이미 같은 계열 사고를 두 번
#: 겪었다 (``PLUGIN_DESCRIPTION`` 주석 — "Skills (4) 인데 설명은 스킬 3종").
#: 예시는 채널 UI 표면이라 문안은 손으로 쓴다 (``render_codex_manifest`` 의
#: ``interface.defaultPrompt`` 와 같은 성격).
MINIMAX_EXAMPLE_QUERIES: dict[str, str] = {
    "session-start": "워크플로우 세션 시작하고 다음 작업 후보 보고해줘",
    "backlog-update": "이 작업을 오늘 백로그에 등록하고 scope creep 경고까지 확인해줘",
    "doc-sync": "이번 변경이 영향을 주는 문서 후보 뽑아줘",
    "session-end": "세션 종료 처리 — handoff 갱신하고 state.json 재생성해줘",
    "compact-relay": "컨텍스트 압축 전에 compact 중계 기록 남기고 압축 뒤 이어가줘",
    "plan-import": "받은편지함의 계획 응답을 확인하고 결정 상태에 반영해줘",
    "workbench": "계획을 브라우저에서 보고 답하고 싶어 — 워크벤치 띄우는 법 알려줘",
}


def render_minimax_manifest(version: str | None = None) -> str:
    """``plugin/.minimax-plugin/plugin.json`` — MiniMax Code 로컬 플러그인 manifest.

    MiniMax Code 의 `local` 마켓플레이스는 ``~/.minimax/plugins/`` **디렉터리 자체**를
    스캔하고, 각 하위 디렉터리의 ``.minimax-plugin/plugin.json`` 을 읽는다. 스캔 기반
    마켓플레이스라 ``mcode plugin add`` 로 원격 설치하는 경로가 없다 — 갱신은 이
    디렉터리 재작성뿐이고, 그 재작성을 :mod:`workflow_kit.minimax_plugin` 가 한다.

    **필드는 MiniMax Local Plugin V1 스펙에서 확인한 것만 쓴다.** 필수 필드는
    ``schemaVersion`` ``name`` ``version`` ``description`` ``author`` ``icon``
    ``category`` ``exampleQueries`` ``apps`` ``mcpServers`` ``skills`` 다.
    :func:`render_plugin_manifest` 의 금지("스펙 원문으로 확인하지 못한 선택 필드는
    넣지 않는다")가 여기에도 걸린다 — ``hooks`` 와 ``darkIcon`` 은 확인된 필드지만
    **채널이 아직 안 쓴다** (hooks 는 동기식 command 핸들러 규약이 Claude/Codex
    어댑터와 다르다. 아래 "왜 root plugin.json 을 싣지 않는가" 참조).

    **``mcpServers`` 는 빈 배열로 둔다 — 의도다.** read-only 번들은 MiniMax 채널에서
    ``~/.minimax/mcp/mcp.json`` **글로벌 merge** 로 등록되는 게 이 저장소의 정본
    경로다 (``workflow_kit.bootstrap_lib`` 의 ``DEFAULT_MAVIS_GLOBAL_MCP_PATH``,
    ``check_bootstrap_mavis_global_mcp.py`` 가 그 경로를 단정한다).

    **빈 배열이어야 하는 이유는 "중복 등록" 이 아니다** — 처음엔 그거라고 적었는데
    2026-10-02 실측이 뒤집었다 (TASK-2026-10-02-feat-auto-20261002-4a5d394c-001).
    MiniMax Code 3.1.0 · mcode 0.6.2 · macOS arm64 에서 manifest 에 **비어 있지 않은**
    ``mcpServers`` 를 넣으면 플러그인이 **목록에서 사라진다** — 로드조차 안 된다.
    세 형태를 모두 시도해 동일했다: ``["mcp.json"]`` (Claude 규약 파일명),
    ``["servers.mcp.json"]`` (V1 규약 ``<servers>.mcp.json``), 그리고 인라인 객체 배열.
    내용이 유효한지(절대 경로·정상 python)와 무관했고, 같은 설치본의 다른 플러그인은
    계속 로드돼 설정 문제가 아님을 함께 배제했다. ``mcpServers: []`` 만 정상 로드.
    즉 선택지가 아니라 **제약**이다 — 넣으면 채널이 통째로 사라진다.
    나중에 MiniMax Code 가 이 제한을 풀면 그때는 플러그인 경로로 옮기는 편이 맞고,
    그 신호는 ``check_minimax_plugin_channel.py`` 의 관찰 probe 가 남긴다.

    **왜 root ``plugin.json`` 을 이 패키지에 싣지 않는가.** MiniMax V1 스펙의 manifest
    선택 규칙은 "유효한 Agent Plugins V1 root ``plugin.json`` 이 MiniMax 보다 우선"이고,
    "일반적이거나 무효한 root ``plugin.json`` 은 유효한 벤더 manifest 를 가리지 않는다"다.
    payload 루트의 ``plugin.json`` 은 3필드짜리라 **유효한지 미확인**이다 — 가린다면
    MiniMax manifest 가 조용히 무시된다. 그래서 MiniMax 채널 배포물과 로컬 sync 는
    :data:`MINIMAX_MANIFEST_RELPATH` · ``skills/`` · 아이콘 2장만 싣는다. 채널 선택은
    ``PLUGIN_HARNESS_SPECS["minimax-code"].include_prefixes`` 가 한 곳에 있다.
    """
    return json.dumps(
        {
            "schemaVersion": 1,
            "name": PLUGIN_NAME,
            "displayName": "Standard AI Workflow",
            "version": version if version is not None else current_kit_version(),
            "description": PLUGIN_DESCRIPTION,
            "author": PLUGIN_AUTHOR["name"],
            "icon": MINIMAX_ICON_RELPATH,
            "darkIcon": MINIMAX_ICON_DARK_RELPATH,
            "category": "Productivity",
            "exampleQueries": [MINIMAX_EXAMPLE_QUERIES[spec.slug] for spec in PLUGIN_SKILLS],
            "apps": [],
            "mcpServers": [],
            "skills": [f"skills/{spec.slug}/SKILL.md" for spec in PLUGIN_SKILLS],
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_plugin_mcp_config(alias: str | None = None) -> str:
    """``plugin/mcp.json`` — read-only bundle 하나만 등록한다.

    command / args 는 :func:`workflow_kit.bootstrap_lib.mcp.mcp_server_command` 파생
    이다. 여기서 직접 조립하면 entry-point 모듈명이 바뀔 때 이 사본만 낡는다
    (실측: Grok 렌더러가 손으로 적은 command 를 들고 있었다).

    ``env`` 에 ``PYTHONPATH`` 를 넣지 않는 이유: 플러그인은 소비 프로젝트의 체크아웃
    구조를 모른다. `wk` / `workflow_kit` 은 설치 전제이고 (계획 원칙 4), 그 전제가
    깨지면 서버가 뜨지 않는 것으로 드러나야 한다 — 상대 경로를 심어 두면 "왜인지
    모르게 안 되는" 경로가 생긴다.

    ``alias`` 는 서버 키만 바꾼다 — Antigravity 사본이 도구 이름 길이 제한 때문에 쓴다
    (:data:`ANTIGRAVITY_MCP_SERVER_ALIAS`). 생략하면 공용 별칭이다.
    """
    from workflow_kit.bootstrap_lib.mcp import MCP_SERVER_ALIAS, mcp_server_command

    # platform="posix" 고정: payload 는 체크인되는 산출물이고 해시로 드리프트를
    # 잰다 — 렌더 호스트에 따라 command 가 갈리면 그 비교가 무너진다 (main-017).
    command = mcp_server_command(PAYLOAD_MCP_BRIDGE, PAYLOAD_MCP_BUNDLE, platform="posix")
    return json.dumps(
        {
            "mcpServers": {
                alias or MCP_SERVER_ALIAS: {
                    "type": "stdio",
                    "command": command[0],
                    "args": command[1:],
                    "env": {"STANDARD_AI_WORKFLOW_ROOT": "."},
                }
            }
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def _payload_mcp_entry() -> tuple[str, list[str]]:
    """payload 가 등록하는 MCP 서버의 (alias, command+args).

    모든 어댑터가 이 하나에서 파생한다 — 방언별 파일이 각자 command 를 조립하면
    entry-point 모듈명이 바뀔 때 일부 사본만 낡는다 (Grok 렌더러 실측 동형).
    """
    from workflow_kit.bootstrap_lib.mcp import MCP_SERVER_ALIAS, mcp_server_command

    # platform="posix" 고정 — 이유는 render_plugin_mcp_config 의 주석과 같다.
    return MCP_SERVER_ALIAS, mcp_server_command(
        PAYLOAD_MCP_BRIDGE, PAYLOAD_MCP_BUNDLE, platform="posix"
    )


#: 어댑터 MCP 등록이 공유하는 env. ``PYTHONPATH`` 를 넣지 않는 이유는
#: :func:`render_plugin_mcp_config` docstring 과 같다 — 플러그인은 소비 프로젝트의
#: 체크아웃 구조를 모르고, 설치 전제가 깨지면 드러나야 한다 (계획 원칙 4).
_PAYLOAD_MCP_ENV = {"STANDARD_AI_WORKFLOW_ROOT": "."}


def render_goose_config_snippet() -> str:
    """``plugin/adapters/goose/config-snippet.yaml`` — goose 는 extension = MCP 서버.

    사용자가 goose 설정(`config.yaml`)의 ``extensions:`` 아래에 병합하는 snippet 이다.
    스킬은 어댑터가 필요 없다 — goose 는 `.agents/skills/` 를 직접 읽는다.

    **실측 미완**: 이 환경에 goose CLI 가 없어 공식 문서 스키마로 작성했다.
    그 사실을 snippet 주석에도 남긴다 — 검증 안 된 산출물이 검증된 것과 같은
    얼굴을 하면 안 된다.
    """
    alias, command = _payload_mcp_entry()
    args_yaml = "\n".join(f"      - \"{arg}\"" for arg in command[1:])
    env_yaml = "\n".join(f"      {key}: \"{value}\"" for key, value in _PAYLOAD_MCP_ENV.items())
    return f"""# Generated — do not hand-edit (`python3 -m workflow_kit.plugin_payload --apply`).
# Merge this under `extensions:` in the goose config (config.yaml).
# Skills are read by goose directly from `.agents/skills/`, independently of this snippet.
# Note: written against the official documented schema without a goose CLI present —
# not yet verified on real hardware (plan §3-P3).
extensions:
  {alias}:
    enabled: true
    type: stdio
    cmd: {command[0]}
    args:
{args_yaml}
    envs:
{env_yaml}
    timeout: 300
"""


def render_opencode_snippet() -> str:
    """``plugin/adapters/opencode/opencode-snippet.json`` — OpenCode MCP 등록.

    최상위 키는 bootstrap 의 OpenCode 방언과 같은 상수(``MCP_CONFIG_ROOT_KEY``)에서
    파생한다. entry 형태는 **opencode 1.17.12 실측**으로 확정했다 (`opencode mcp
    list` 가 서버 ``connected`` 까지 보고):

    - ``command`` 는 **배열 전체**다 — 문자열 ``command`` + ``args`` 분리형은
      *"Expected array"* 로 거부된다.
    - ``enabled`` 는 필수다 — 없으면 *"Missing key"*.
    - env 키 이름은 ``environment`` 다.

    entry 형태는 :func:`workflow_kit.bootstrap_lib.mcp.opencode_mcp_server_entry`
    (실측 정본, TASK-2026-08-13-main-002 에서 bootstrap 과 단일화) 파생이다.
    스킬은 snippet 과 무관하게 OpenCode 가 `.agents/skills/` / `.claude/skills/`
    에서 직접 읽는다.
    """
    from workflow_kit.bootstrap_lib.mcp import MCP_CONFIG_ROOT_KEY, opencode_mcp_server_entry

    alias, command = _payload_mcp_entry()
    return json.dumps(
        {
            MCP_CONFIG_ROOT_KEY["opencode"]: {
                alias: opencode_mcp_server_entry(command, _PAYLOAD_MCP_ENV)
            }
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_claude_code_manifest(version: str | None = None) -> str:
    """``plugin/.claude-plugin/plugin.json`` — Claude Code 어댑터 manifest.

    payload 를 **참조만** 한다. `skills/` 와 `.mcp.json` 은 Claude Code 의 관례
    경로라 선언조차 필요 없다 — manifest 에 남는 것은 이름·버전·저자와, 관례
    밖에 둔 hooks 경로뿐이다.

    필드 구성은 `claude plugin validate --strict` + `claude plugin details` 실측
    으로 정했다: `author` 가 없으면 경고를 에러로 올리고, 경로 필드의 ``..`` 는
    거부되며 (그래서 플러그인 루트 = payload 루트여야 한다), 미지 필드는
    "Claude Code ignores it at load time" 경고가 된다. ``mcpServers`` 경로 선언은
    :data:`CLAUDE_CODE_MCP_RELPATH` 주석의 이유로 쓰지 않는다.
    """
    return json.dumps(
        {
            "name": PLUGIN_NAME,
            "version": version if version is not None else current_kit_version(),
            "description": PLUGIN_DESCRIPTION,
            "author": PLUGIN_AUTHOR,
            "hooks": f"./{CLAUDE_CODE_HOOKS_RELPATH}",
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def _rules_marker_probe() -> str:
    """진입점에 규칙 블록이 이미 있는지 판정할 grep 탐침 — 생성 마커에서 파생.

    :data:`~workflow_kit.common.standard_rules.GENERATED_MARKER` 는 bootstrap 이
    진입점에 규칙 블록을 주입할 때 함께 넣는 HTML 주석이다. hook 은 그 앞부분
    (``generated-from: ...``)을 fixed-string 으로 찾는다 — 여기 문자열을 손으로
    박으면 마커 개정 시 hook 만 낡아 **항상 이중 주입**이 된다.
    """
    from workflow_kit.common.standard_rules import GENERATED_MARKER

    return GENERATED_MARKER.split("—")[0].removeprefix("<!--").strip()


def render_claude_code_rules(rules: StandardRules) -> str:
    """``plugin/adapters/claude-code/rules.md`` — SessionStart 조건부 주입 규칙 블록.

    내용은 bootstrap 진입점에 주입하는 것과 **같은 파생 함수**
    (:func:`render_entrypoint_rules`) 다 — 채널이 여럿이어도 정본은 하나다.
    """
    return (
        "# Standard AI workflow — always-on rules (injected by the plugin SessionStart hook)\n"
        "\n"
        f"{render_entrypoint_rules(rules)}\n"
    )


_INSTALL_GUIDE = "docs/INSTALLATION_AND_USAGE.md §3"


def _relay_hooks(rules: StandardRules, *, codex: bool = False) -> dict[str, list[dict[str, Any]]]:
    """compact 중계 hook 3종 (ADR-030) — Claude Code 와 Codex 가 같은 정의를 쓴다.

    ``codex=True`` 는 출력만 Codex hook wire JSON 으로 바꾼다 (``--output-format codex-json`` + 실패 안내도
    ``systemMessage`` JSON). Codex 는 ``[`` 로 시작하는 평문을 JSON 으로 오판해 hook 을 ``failed`` 로 버린다
    (codex-cli 0.159.2 실측, TASK-2026-09-30-main-009) — 평문 안내 ``[standard-ai-workflow] …`` 도 같다.

    kit 를 깐 해석기가 없으면 **조용히** 끝난다 (부재 안내는 Claude Code 의 SessionStart ① 몫).
    해석기는 :func:`posix_interpreter_probe` 가 고른다 — ``wk`` 실행 파일은 Windows 백신이
    평판으로 막아 쓰지 않는다 (TASK-2026-10-02-main-007). 해석기가 있는데 명령이 실패하면(플러그인보다 오래된 kit — 명령 자체가 없다) 조용히 넘기지 않고
    한 줄로 말한다. exit 는 0 으로 둔다 — 압축 hook 의 exit 2 는 하네스에 따라 압축을 막는다.
    """
    relay_cmd = find_memory_command(rules, "Relay working state")
    relay_sub = kit_subcommand(relay_cmd)
    relay_failed_notice = (
        f"[{PLUGIN_NAME}] `{relay_cmd}` failed — the installed kit may be older than the plugin. "
        f"Upgrade: {_INSTALL_GUIDE}"
    )

    suffix = f" --output-format {OUTPUT_CODEX_JSON}" if codex else ""
    notice = codex_system_message(relay_failed_notice) if codex else relay_failed_notice
    if "'" in notice:  # 작은따옴표 안에 싣는다
        raise ValueError(f"relay 실패 안내에 작은따옴표가 있다: {notice!r}")

    def relay(mode: str) -> dict[str, str]:
        return {
            "type": "command",
            "command": (
                f"{posix_interpreter_probe()} {posix_kit_found()} && "
                f"{{ {posix_kit_call(relay_sub)} {mode}{suffix} || echo '{notice}'; }} || true"
            ),
        }

    return {
        "SessionStart": [{"matcher": "compact", "hooks": [relay("--restore")]}],
        "PreCompact": [{"hooks": [relay("--hook pre")]}],
        "PostCompact": [{"hooks": [relay("--hook post")]}],
    }


def render_codex_hooks(rules: StandardRules) -> str:
    """``plugin/adapters/codex/hooks.json`` — Codex 의 compact 중계 hook 3종만.

    **실측** (TASK-2026-09-30-main-008, codex-cli 0.143.0, 격리 ``CODEX_HOME`` + app-server
    ``hooks/list`` · ``thread/compact/start``):

    - manifest ``hooks`` 경로를 읽는다 (source=plugin). 모르는 이벤트(``SessionEnd``)는 경고 없이 버린다.
    - 플러그인 hook 은 설치 직후 **untrusted** 이고 그 상태로는 돌지 않는다 — 같은 압축에서
      신뢰한 플러그인의 ``PreCompact`` 만 발화했다. 신뢰는 handler 별 해시라 명령이 바뀌면
      ``modified`` 로 풀린다. 사용자는 TUI 시작 시 "Hooks need review" 에서 신뢰한다.
    - ``PreCompact`` 는 원격 압축 호출 **전에** 돈다. stdin 은 Claude Code 와 같은 필드
      (``session_id`` · ``transcript_path`` · ``cwd`` · ``trigger``), cwd 는 프로젝트,
      ``CLAUDE_PLUGIN_ROOT`` 는 설치 캐시 루트.
    - ``SessionStart`` 의 평문 stdout 과 ``additionalContext`` 는 둘 다 developer 메시지로
      주입된다 (``source=startup`` 으로 측정 — rollout 기록).
    - ``PostCompact`` 입력 스키마에 ``compact_summary`` 가 **없다** (``additionalProperties: false``)
      → 요약 대조는 "대조 불가" 로 보고된다 (:func:`workflow_kit.common.compact_relay.hook_post`).

    **인증 압축 왕복** (TASK-2026-09-30-main-009, codex-cli 0.159.2): ``PreCompact`` → 원격 압축 →
    ``PostCompact`` → 다음 turn 시작 시 ``SessionStart(compact)``. 평문 출력 머리말 ``[compact-checkpoint]``
    가 ``looks_like_json`` 에 걸려 세 hook 모두 ``failed`` 였고 재주입이 rollout 에 없었다 → 이 사본만
    ``--output-format codex-json`` 을 붙인다 (재주입 = ``hookSpecificOutput.additionalContext``, 그 밖 =
    ``systemMessage`` — 압축 hook 의 평문 stdout 은 Codex 가 버린다).

    규칙 주입과 ``wk`` 부재 안내는 싣지 않는다 — Codex 는 ``AGENTS.md`` 를 스스로 읽고, 신뢰할
    hook 이 늘수록 사용자가 검토할 것도 는다.
    """
    return json.dumps({"hooks": _relay_hooks(rules, codex=True)}, ensure_ascii=False, indent=2) + "\n"


def _inbox_hook_command(event: str, plan_import_command: str) -> str:
    """워크벤치 응답 자동 반영 hook (TASK-2026-11-16-main-014) — stdout 은 hook JSON 이거나 비어 있다.

    - 신호(stamp 와 seen 의 내용이 다름)가 없으면 ``cmp`` 하나로 끝난다 — Python 을 띄우지 않는다.
    - 인터프리터는 **이 기능을 아는** kit 이 깔린 것만 고른다 — 옛 kit 이 PATH 앞에 있으면 모르는 인자로 조용히
      실패하고 도구마다 Python 을 다시 띄웠다(verifier 재현). 그런 kit 뿐이면 seen 을 맞추고 에이전트에게
      직접 반영하라고 한 번 알린다.
    - 프로젝트는 ``$CLAUDE_PROJECT_DIR`` 하나로 정한다 — 셸이 본 stamp 와 Python 이 찾는 프로필이 같은 checkout 이다.
    """
    notice = json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": (
        "[워크벤치] 소유자 응답이 도착했지만 이 호스트의 workflow_kit 이 자동 반영(plan-import --hook)을 모른다 — "
        f"{plan_import_command} --task <TASK-ID> --apply 로 반영하라 (kit 을 올리면 다음부터 자동)")}},
        ensure_ascii=False)
    return (
        'root="${CLAUDE_PROJECT_DIR:-.}"; d="$root/.workbench"; [ -f "$d/inbox.stamp" ] || exit 0; '
        'cmp -s "$d/inbox.stamp" "$d/inbox.seen" 2>/dev/null && exit 0; '
        "for py in python3 python; do \"$py\" -c 'import workflow_kit.workbench.inbox_signal' >/dev/null 2>&1 && break; "
        "py=; done; "
        f'if [ -n "$py" ]; then cd "$root" && {posix_kit_call(kit_subcommand(plan_import_command) + " --hook " + event)} 2>/dev/null; '
        f"else cp \"$d/inbox.stamp\" \"$d/inbox.seen\" 2>/dev/null; printf '%s' {shlex.quote(notice)}; fi; true"
    )


def _progress_nudge_hook_command(event: str) -> str:
    """진행 기록 상기 hook (TASK-2026-11-17-claude-remote-sync-check-234c32-003) — stdout 은 hook JSON 이거나 비어 있다.

    - 워크플로우 프로젝트(``ai-workflow/memory``)가 아니면 아무것도 하지 않는다 — 플러그인은 사용자 범위로 깔린다.
    - 확인 표식 ``.workbench/progress.checked`` 가 STALE_AFTER 안이면 ``find`` 하나로 끝난다 — Python 을 띄우지 않는다.
    - 이 기능을 아는 kit 이 없으면 표식만 새로 써서 STALE_AFTER 동안 다시 탐침하지 않는다 (도구마다 Python 탐침 방지).
    """
    from workflow_kit.tools import progress_nudge

    minutes = int(progress_nudge.STALE_AFTER.total_seconds() // 60)
    checked = progress_nudge.CHECKED
    return (
        'root="${CLAUDE_PROJECT_DIR:-.}"; [ -d "$root/ai-workflow/memory" ] || exit 0; d="$root/.workbench"; '
        f'[ -n "$(find "$d/{checked}" -mmin -{minutes} 2>/dev/null)" ] && exit 0; '
        f"for py in python3 python; do \"$py\" -c 'import {progress_nudge.__name__}' >/dev/null 2>&1 && break; py=; done; "
        f'if [ -n "$py" ]; then cd "$root" && {posix_kit_call(progress_nudge.COMMAND + " --hook " + event)} 2>/dev/null; '
        f"else mkdir -p \"$d\" && {{ [ -f \"$d/.gitignore\" ] || printf '*\\n' > \"$d/.gitignore\"; }} && touch \"$d/{checked}\"; fi; true"
    )


def render_claude_code_hooks(rules: StandardRules) -> str:
    """``plugin/adapters/claude-code/hooks.json`` — 세션 경계 자동화.

    세 개를 건다:

    - **SessionEnd** → §11.1 의 state.json 재생성 명령. 이 저장소가 오래 겪은
      문제가 "종료 절차에 생성기를 부르는 단계가 없어서 손으로 썼다" 였다
      (TASK-2026-08-11-main-018). 플러그인은 그 단계를 하네스가 대신 밟게 한다 —
      goose 말고는 없던 자동화다.
    - **SessionStart ①** → `wk` 부재 안내. 계획 원칙 4: 플러그인은 Python 의존을
      대신 설치해 주지 못하므로, 없으면 **조용히 실패하지 않고 말해야** 한다.
    - **SessionStart ②** → 규칙 블록 **조건부 주입** (TASK-2026-08-13-main-003).
      P5 실측: hook stdout 은 모델 컨텍스트에 주입된다. 진입점(`CLAUDE.md` /
      `.claude/CLAUDE.md` — Claude Code 자동 read, `GROK.md` — Grok Build 자동
      read)에 생성 마커가 있으면 bootstrap 이 이미 규칙을 넣은 것이므로 생략한다
      (이중 주입 방지). `@AGENTS.md` import 패턴(CLAUDE.md / GROK.md)도
      AGENTS.md 쪽 마커로 인정한다. 마커 탐침은 :func:`_rules_marker_probe` 파생.
      같은 JSON 을 ``hooks/hooks.json`` 에도 둔다 — Grok 은 그 관례 경로만 읽는다
      (TASK-011 실측).

    - **PreCompact · PostCompact · SessionStart(matcher=compact)** → compact 중계
      (ADR-030). 압축 전 기계 층 기록, 압축 뒤 요약 대조, 재주입. `wk` 가 없으면
      **조용히** 끝난다 — 부재 안내는 위 SessionStart ① 이 이미 한다. Grok 은 같은
      사본을 읽지만 SessionStart stdout 을 무시해 재주입이 없다 (`compact_relay_spec` §7
      선언). Codex 는 같은 세 hook 을 전용 파일로 받는다 (:func:`render_codex_hooks`).

    명령은 정본 §11.1 파생이다 (`find_memory_command`). 여기에 문자열을 박으면
    §11.1 개명 시 이 사본만 낡는다.
    """
    refresh_cmd = find_memory_command(rules, "Regenerate state.json")
    refresh_sub = kit_subcommand(refresh_cmd)
    plan_import_cmd = find_memory_command(rules, "Apply plan responses")
    workbench_sub = kit_subcommand(find_memory_command(rules, "Review plans and progress in a browser"))
    absent_notice = (
        f"[{PLUGIN_NAME}] no Python interpreter with `workflow_kit` installed was found "
        f"(tried python3, python) — the skills still describe the procedure, but the "
        f"memory-update commands will not run. Install: {_INSTALL_GUIDE}"
    )
    relay = _relay_hooks(rules)
    probe = _rules_marker_probe()
    rules_inject = (
        f"{{ grep -qsF '{probe}' CLAUDE.md .claude/CLAUDE.md GROK.md; }} || "
        f"{{ grep -qsF '@AGENTS.md' CLAUDE.md GROK.md && grep -qsF '{probe}' AGENTS.md; }} || "
        f'cat "${{CLAUDE_PLUGIN_ROOT}}/{CLAUDE_CODE_RULES_RELPATH}"'
    )
    return json.dumps(
        {
            "hooks": {
                "SessionStart": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": (
                                    f"{posix_interpreter_probe()} {posix_kit_found()} || "
                                    f"echo '{absent_notice}'"
                                ),
                            },
                            {
                                "type": "command",
                                "command": rules_inject,
                            },
                        ]
                    },
                    *relay["SessionStart"],
                ],
                "PreCompact": relay["PreCompact"],
                "PostCompact": relay["PostCompact"],
                # 워크벤치 응답 도착 신호 (TASK-2026-11-16-main-014) — inbox.stamp 가 inbox.seen 보다 새로울 때만
                # Python 을 띄워 plan-import --hook 으로 반영하고 결과를 additionalContext 로 낸다. 평소 비용은 셸 비교 하나다.
                # 진행 기록 상기 (TASK-2026-11-17-claude-remote-sync-check-234c32-003) — 작업 중 task 의 Progress 가
                # 15분 넘게 그대로면 한 번 알린다. 평소 비용은 표식 mtime 을 보는 find 하나다.
                "PostToolUse": [{"hooks": [{"type": "command",
                                            "command": _inbox_hook_command("PostToolUse", plan_import_cmd)},
                                           {"type": "command",
                                            "command": _progress_nudge_hook_command("PostToolUse")}]}],
                "UserPromptSubmit": [{"hooks": [{"type": "command",
                                                 "command": _inbox_hook_command("UserPromptSubmit", plan_import_cmd)}]}],
                "SessionEnd": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": (
                                    f"{posix_interpreter_probe()} {posix_kit_found()} && "
                                    f"{posix_kit_call(refresh_sub)} || "
                                    f"echo '{absent_notice}'"
                                ),
                            },
                            {
                                # 워크벤치 스펙 §3.1 — session-start 가 자동 기동한 서버만 내린다.
                                # 옛 kit(모르는 인자) · 프로필 없는 디렉터리는 조용히 지나간다.
                                "type": "command",
                                "command": (
                                    f"{posix_interpreter_probe()} {posix_kit_found()} && "
                                    f"{posix_kit_call(workbench_sub + ' --stop --autostarted-only')} "
                                    f">/dev/null 2>&1; true"
                                ),
                            },
                        ]
                    }
                ],
            }
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_marketplace_manifest(version: str | None = None) -> str:
    """``<repo>/.claude-plugin/marketplace.json`` — 이 저장소가 곧 marketplace.

    `/plugin marketplace add <owner>/<repo>` → `/plugin install <name>@<market>`
    경로를 연다. payload 밖에 있는 이유는 소유 계층이 달라서다 — marketplace 는
    "이 저장소가 무엇을 서빙하는가" 이고, payload 는 "플러그인이 무엇인가" 다.
    """
    return json.dumps(
        {
            "name": PLUGIN_NAME,
            "owner": PLUGIN_AUTHOR,
            "description": (
                f"Standard AI workflow — a marketplace distributing {len(PLUGIN_SKILLS)} "
                f"session-boundary / backlog / document-sync / compact-relay skills and read-only MCP tools."
            ),
            "plugins": [
                {
                    "name": PLUGIN_NAME,
                    "source": f"./{PAYLOAD_DIRNAME}",
                    "version": version if version is not None else current_kit_version(),
                    "description": PLUGIN_DESCRIPTION,
                }
            ],
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def render_plugin_skill(spec: PluginSkillSpec, rules: StandardRules) -> str:
    """``plugin/skills/<slug>/SKILL.md`` — agentskills.io 스펙 SKILL.md.

    frontmatter 는 ``name`` / ``description`` 만 쓴다. 본문 끝에는 §11 섹션을
    붙인다 — 메모리 갱신을 지시하면서 방법을 안 알려주면 에이전트가 손으로 쓰고
    파싱 계약이 조용히 깨진다 (TASK-2026-08-11-main-020 전수검사의 결론).

    description 이 줄바꿈을 포함하면 YAML ``|`` 블록 스칼라로 감싼다 — 단일
    스칼라로 쓰면 ``[KO]`` 처럼 flow 시퀀스로 오인될 수 있다 (v1.2.0+ 이중언어).
    """
    desc = spec.description
    if "\n" in desc:
        # 블록 스칼라: 모든 줄을 두 칸 들여쓰기로
        body = "\n".join("  " + line for line in desc.split("\n"))
        desc_block = f"description: |\n{body}\n"
    else:
        desc_block = f"description: {desc}\n"
    return (
        "---\n"
        f"name: {spec.slug}\n"
        f"{desc_block}"
        "---\n"
        "\n"
        f"# {spec.slug}\n"
        "\n"
        f"{spec.body(rules)}\n"
        "\n"
        f"{render_memory_update_section(rules)}\n"
    )


def render_openai_agent_metadata(spec: PluginSkillSpec) -> str:
    """``skills/<slug>/agents/openai.yaml`` — Codex UI metadata.

    Agent Skills는 ``SKILL.md``만으로도 Codex에 로드되지만, 이 메타데이터를 같이
    제공하면 skill list와 invocation chip에 사람이 읽을 이름과 시작 prompt가
    나타난다. 실행 의존성은 ``wk``뿐이며, MCP는 read-only opt-in이므로 여기서
    자동 의존성으로 선언하지 않는다.
    """
    display_name = spec.slug.replace("-", " ").title()
    return (
        "interface:\n"
        f"  display_name: {json.dumps(display_name, ensure_ascii=False)}\n"
        f"  short_description: {json.dumps(spec.description, ensure_ascii=False)}\n"
        f"  default_prompt: {json.dumps(f'Use ${spec.slug} to follow the standard AI workflow.', ensure_ascii=False)}\n"
        "policy:\n"
        "  allow_implicit_invocation: true\n"
    )


def render_agent_plugin(
    rules: StandardRules | None = None,
    *,
    version: str | None = None,
    source_root: Path | None = None,
) -> dict[str, str]:
    """payload 전체를 ``{상대 경로: 내용}`` 으로 돌려준다.

    디스크를 건드리지 않는다 — 쓰기는 :func:`write_agent_plugin`, 대조는 검사가
    한다. 같은 함수가 생성과 검증 양쪽의 정본이라 drift 가 생길 자리가 없다.
    """
    resolved = rules if rules is not None else load_standard_rules(source_root)
    mcp_config = render_plugin_mcp_config()
    hooks_config = render_claude_code_hooks(resolved)
    payload: dict[str, str] = {
        "plugin.json": render_plugin_manifest(version),
        CODEX_MANIFEST_RELPATH: render_codex_manifest(version),
        MINIMAX_MANIFEST_RELPATH: render_minimax_manifest(version),
        "mcp.json": mcp_config,
        # 같은 렌더러의 출력을 두 이름으로 둔다 — 정본이 하나라 갈라지지 않고,
        # 검사 case 가 두 파일의 동일성을 강제한다.
        CLAUDE_CODE_MCP_RELPATH: mcp_config,
        CLAUDE_CODE_MANIFEST_RELPATH: render_claude_code_manifest(version),
        CLAUDE_CODE_HOOKS_RELPATH: hooks_config,
        GROK_HOOKS_RELPATH: hooks_config,
        CODEX_HOOKS_RELPATH: render_codex_hooks(resolved),
        CLAUDE_CODE_RULES_RELPATH: render_claude_code_rules(resolved),
        # Antigravity 관례 루트 파일 — 같은 렌더러, 서버 별칭만 짧다 (도구 이름 64자 제한,
        # main-020). 별칭 외 동일성과 이름 길이는 검사 case 가 강제한다.
        ANTIGRAVITY_MCP_RELPATH: render_plugin_mcp_config(ANTIGRAVITY_MCP_SERVER_ALIAS),
        GOOSE_SNIPPET_RELPATH: render_goose_config_snippet(),
        OPENCODE_SNIPPET_RELPATH: render_opencode_snippet(),
    }
    for spec in PLUGIN_SKILLS:
        payload[f"skills/{spec.slug}/SKILL.md"] = render_plugin_skill(spec, resolved)
        payload[f"skills/{spec.slug}/agents/openai.yaml"] = render_openai_agent_metadata(spec)
    return payload


def render_repo_plugin_files(
    rules: StandardRules | None = None,
    *,
    version: str | None = None,
    source_root: Path | None = None,
) -> dict[str, str]:
    """payload + marketplace 를 **저장소 루트 기준 상대 경로**로 돌려준다.

    payload 는 `plugin/` 안에 살고 marketplace 는 저장소 루트에 산다 — 소유
    계층이 다르다. 재생성·drift 판정은 둘을 함께 봐야 버전이 갈라지지 않는다.
    """
    files = {
        f"{PAYLOAD_DIRNAME}/{rel}": content
        for rel, content in render_agent_plugin(rules, version=version, source_root=source_root).items()
    }
    if KIT_PLUGIN_CHANNEL:
        files[MARKETPLACE_RELPATH] = render_marketplace_manifest(version)
    return files


# ---------------------------------------------------------------------------
# 쓰기 + CLI
# ---------------------------------------------------------------------------


def default_repo_root() -> Path:
    """저장소 체크아웃 루트 (`workflow-source/workflow_kit/` 의 두 단계 위)."""
    return Path(__file__).resolve().parents[2]


def default_payload_root() -> Path:
    """저장소 체크아웃에서의 기본 payload 경로 (``<repo>/plugin``)."""
    return default_repo_root() / PAYLOAD_DIRNAME


def write_agent_plugin(root: Path, payload: dict[str, str] | None = None) -> list[Path]:
    """payload 를 ``root`` 아래에 쓰고, 쓴 파일 목록을 돌려준다."""
    files = payload if payload is not None else render_agent_plugin()
    written: list[Path] = []
    for relpath, content in sorted(files.items()):
        target = root / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        # `newline="\n"` — Windows 텍스트 모드는 `\n` 을 CRLF 로 번역한다. payload 는
        # **소비측에 바이트 그대로 복사**된다(`minimax_plugin` 의 `shutil.copyfile`) 라,
        # 여기서 CRLF 가 끼면 설치본이 호스트마다 달라지고 `content_drift` 가 영영
        # 잡히지 않는다 — 파일 일치가 아니라 **바이트** 대조라 못 잡힌다.
        # 저장소 표준은 LF(`.gitattributes` 의 `* text=auto eol=lf`) 다.
        target.write_text(content, encoding="utf-8", newline="\n")
        written.append(target)
    return written


def diff_payload(root: Path, payload: dict[str, str] | None = None) -> list[str]:
    """디스크와 생성물이 어긋난 항목을 사람이 읽을 문장으로 돌려준다."""
    files = payload if payload is not None else render_agent_plugin()
    problems: list[str] = []
    for relpath, content in sorted(files.items()):
        target = root / relpath
        if not target.is_file():
            problems.append(f"없음: {relpath}")
        elif target.read_text(encoding="utf-8") != content:
            problems.append(f"드리프트: {relpath}")
    if root.is_dir():
        expected = {(root / rel).resolve() for rel in files}
        for found in root.rglob("*"):
            if found.is_file() and found.resolve() not in expected:
                problems.append(f"미등록 파일: {found.relative_to(root)}")
    return problems


#: drift 판정 시 "등록되지 않은 파일" 을 찾을 디렉터리 (저장소 루트 기준).
_SCAN_DIRS = (PAYLOAD_DIRNAME, ".claude-plugin")

#: pi.dev 분배 자산은 ``render_agent_plugin`` 의 렌더 대상이 아니다 — npm 패키지
#: 정보다 (``.pi-pkg/`` 의 MCP snippet, ``package.json`` 의 ``pi`` manifest). pi.dev
#: 는 marketplace.json 처럼 파생물을 만드는 경로가 아니라, 손으로 유지되는 메타
#: 와 ``pi install`` 이 읽는 패키지 구조다. 그래서 byte 대조에서 제외하고
#: ``check_pi_dev_adapter`` 가 별도로 정합을 본다 (case 19, v1.2.0+).
_PI_STATIC_BASENAMES = frozenset({"package.json"})
_PI_STATIC_DIRS = frozenset({".pi-pkg"})


def _is_pi_static(relpath: str) -> bool:
    parts = relpath.split("/")
    return any(p in _PI_STATIC_DIRS for p in parts) or parts[-1] in _PI_STATIC_BASENAMES


#: MiniMax 플러그인 로고 — 바이너리라 텍스트 렌더러가 만들 수 없다. pi.dev npm 메타와
#: **같은 예외를 같은 이유로** 받는다 (패키지 구조 자산이지 정본 파생물이 아니다).
#: MiniMax 플러그인 로고 파일명 — 바이너리라 텍스트 렌더러가 만들 수 없다. pi.dev npm
#: 메타와 **같은 예외를 같은 이유로** 받는다 (패키지 구조 자산이지 정본 파생물이 아니다).
_MINIMAX_STATIC_BASENAMES = frozenset({MINIMAX_ICON_RELPATH, MINIMAX_ICON_DARK_RELPATH})


def _is_hand_maintained(relpath: str) -> bool:
    """payload 안에서 **손으로 유지하는** 자산인가 — 텍스트 drift 대조에서 뺀다.

    판정 대상은 두 갈래다: pi.dev npm 메타(``.pi-pkg/`` · ``package.json``)와
    MiniMax 로고 2장. 바이너리는 ``read_text(encoding="utf-8")`` 로 열려도
    ``UnicodeDecodeError`` 로 터지므로, 예외를 안 두면 byte 비교 자체가 성립하지 않는다.

    호출부는 저장소 상대 경로(``plugin/icon.png``)와 payload 상대 경로(``icon.png``)를
    다 넘기므로 ``package.json`` 예와 같이 **파일명**으로 판정한다. 대가가 있다 —
    하위 디렉터리의 같은 이름 파일도 예외에 든다. 그 빈틈은 예외가 없애지 않고 옮긴다:
    :func:`check_minimax_icons` 가 payload 루트의 정확한 두 경로가 존재하고 PNG이며
    매니페스트에서 참조되는지 따로 강제한다.
    """
    return _is_pi_static(relpath) or relpath.split("/")[-1] in _MINIMAX_STATIC_BASENAMES


def write_repo_plugin_files(repo_root: Path, files: dict[str, str] | None = None) -> list[Path]:
    """payload + marketplace 를 저장소 루트 기준으로 쓴다."""
    return write_agent_plugin(repo_root, files if files is not None else render_repo_plugin_files())


def diff_repo_plugin_files(repo_root: Path, files: dict[str, str] | None = None) -> list[str]:
    """저장소의 플러그인 산출물 전체(payload + marketplace)와 생성물을 대조한다."""
    expected_files = files if files is not None else render_repo_plugin_files()
    problems: list[str] = []
    for relpath, content in sorted(expected_files.items()):
        target = repo_root / relpath
        if not target.is_file():
            problems.append(f"없음: {relpath}")
        elif target.read_text(encoding="utf-8") != content:
            problems.append(f"드리프트: {relpath}")
    expected_paths = {(repo_root / rel).resolve() for rel in expected_files}
    for scan in _SCAN_DIRS:
        base = repo_root / scan
        if not base.is_dir():
            continue
        for found in base.rglob("*"):
            if not found.is_file():
                continue
            rel = found.relative_to(repo_root).as_posix()
            if _is_hand_maintained(rel):
                continue
            if found.resolve() not in expected_paths:
                problems.append(f"미등록 파일: {rel}")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="플러그인 산출물(공유 payload + 어댑터 + marketplace)을 정본에서 생성한다.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--apply", action="store_true", help="산출물을 디스크에 다시 생성한다")
    parser.add_argument("--out-dir", type=Path, default=None, help="저장소 루트 (기본: 자동 탐색)")
    args = parser.parse_args(argv)

    root = args.out_dir or default_repo_root()
    payload = render_repo_plugin_files()
    problems = diff_repo_plugin_files(root, payload)

    if not problems:
        print(f"OK: 플러그인 산출물이 정본과 일치한다 ({root})")
        return 0
    if not args.apply:
        for line in problems:
            print(f"  {line}")
        print(f"DRIFT: 산출물이 정본과 다르다. `--apply` 로 재생성한다 ({root})", file=sys.stderr)
        return 1
    for path in write_repo_plugin_files(root, payload):
        print(f"WROTE: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI
    from workflow_kit.common.stdio import force_utf8_stdio
    force_utf8_stdio()
    raise SystemExit(main())

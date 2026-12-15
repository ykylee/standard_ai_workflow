"""Per-harness overlay registry for ``bootstrap_workflow_kit``.

The bootstrap entry script stays the source of truth for the actual file
renderers (kept in the same file for visibility) but delegates the
"which harness produces which file" lookup through this module. New harnesses
only have to register an entry here, an :class:`HarnessSpec` describing the
entry-point files, and one ``write_*_harness_files`` function on the bootstrap
side.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class HarnessSpec:
    """Declarative description of a single harness overlay."""

    name: str
    description: str
    entry_files: tuple[str, ...]
    """Files created at the project root, relative to the target root."""

    extra_files: tuple[str, ...] = ()
    """Optional secondary files (configs, skills, agents)."""

    long_description: str = ""
    """One-paragraph description shown in the kit ``harnesses/`` index."""


#: Canonical list of supported harness identifiers.
#: Keep in sync with ``HARNESS_SPECS`` keys and the ``--harness`` argparse choices.
SUPPORTED_HARNESSES: tuple[str, ...] = (
    "codex",
    "opencode",
    "pi-dev",
    "antigravity",
    "minimax-code",
    "mavis",
    "claude-code",
    "aider",
    "goose",
    "grok-build",
    "codewhale",
    "custom",
)


#: Declarative metadata for each supported harness. The bootstrap script reads
#: this to decide which files to emit, which docs to copy, and which descriptions
#: to surface in the generated ``harnesses/`` index.
HARNESS_SPECS: dict[str, HarnessSpec] = {
    "codex": HarnessSpec(
        name="codex",
        description="Codex CLI용 overlay. AGENTS.md 진입점과 .codex/config.toml.example 작성.",
        entry_files=("AGENTS.md",),
        extra_files=(".codex/config.toml.example",),
        long_description=(
            "Codex CLI 환경에 표준 AI 워크플로우를 도입할 때 사용하는 오버레이. "
            "루트의 `AGENTS.md` 진입점과 `.codex/config.toml.example` 설정 예시를 함께 생성한다."
        ),
    ),
    "opencode": HarnessSpec(
        name="opencode",
        description="OpenCode용 overlay. AGENTS.md + opencode.json + .opencode/agents, skills 작성.",
        entry_files=("AGENTS.md", "opencode.json"),
        extra_files=(
            ".opencode/skills/standard-ai-workflow/SKILL.md",
            ".opencode/agents/workflow-orchestrator.md",
            ".opencode/agents/workflow-worker.md",
            ".opencode/agents/workflow-doc-worker.md",
            ".opencode/agents/workflow-code-worker.md",
            ".opencode/agents/workflow-validation-worker.md",
        ),
        long_description=(
            "OpenCode CLI 환경용 오버레이. 메인 orchestrator와 doc/code/validation worker "
            "분리 패턴을 함께 적용해 다중 에이전트 토폴로지를 그대로 재현한다."
        ),
    ),
    "pi-dev": HarnessSpec(
        name="pi-dev",
        description="Pi Coding Agent용 overlay. AGENTS.md 진입점 작성 (Codex와 동일 위치).",
        entry_files=("AGENTS.md",),
        long_description=(
            "Pi Coding Agent 환경용 오버레이. Codex와 동일한 `AGENTS.md` 진입점을 사용한다. "
            "동시에 두 하네스를 선택하지 않는 것을 권장한다."
        ),
    ),
    "antigravity": HarnessSpec(
        name="antigravity",
        description="Antigravity용 overlay. ANTIGRAVITY.md 진입점 작성.",
        entry_files=("ANTIGRAVITY.md",),
        long_description=(
            "Antigravity 하네스용 오버레이. 워크플로우 표준 문서와 apply 가이드를 함께 노출한다."
        ),
    ),
    "minimax-code": HarnessSpec(
        name="minimax-code",
        description="MiniMax Code용 overlay. MiniMax.md + MiniMax_config.example.json + orchestrator/worker 분리.",
        # 선언은 **이 하네스의 bootstrap 이 실제로 쓰는 경로**와 대소문자까지 같아야 한다.
        # 소문자로 선언돼 있는 동안 대소문자 구분 FS 에서 6건이 영구 부재로 분류돼
        # 세션마다 자기 복구가 돌았다 (TASK-2026-09-29-main-002, GitHub #29).
        # `AGENTS.md` 는 codex/opencode 채널이 쓰는 공유 파일이라 이 하네스는 쓰지 않는다.
        entry_files=("MiniMax.md",),
        extra_files=(
            "MiniMax_config.example.json",
            ".MiniMax/agents/workflow-orchestrator.md",
            ".MiniMax/agents/workflow-worker.md",
            ".MiniMax/agents/workflow-doc-worker.md",
            ".MiniMax/agents/workflow-code-worker.md",
            ".MiniMax/agents/workflow-validation-worker.md",
        ),
        long_description=(
            "MiniMax Code(미니맥스 코드) 환경용 오버레이. 메인 orchestrator + doc/code/validation "
            "worker 분화 패턴과 한국어 우선 보고 원칙, 백로그/handoff 자동 동기화 규칙을 "
            "MiniMax.md + .MiniMax/agents/ 구조로 한 번에 적용한다 (root AGENTS.md 는 codex 채널이 쓴다)."
        ),
    ),
    "mavis": HarnessSpec(
        name="mavis",
        description="mavis 데스크탑 런타임 overlay. project-local 산출물 0 — 표준 §6.5.2 의 글로벌 mcp.json merge 만 emit.",
        entry_files=(),
        extra_files=(),
        long_description=(
            "mavis 데스크탑 런타임은 *글로벌 한 곳* (DATA_DIR = ~/.minimax/mcp/mcp.json) "
            "만 읽는다. workspace 단위 자동 로드 ❌, AGENTS.md / MiniMax.md 자동 read ❌. "
            "따라서 본 harness 는 project-local 산출물을 내지 않고, --enable-mcp 와 "
            "같이 호출돼 *호스트 글로벌 mcp.json 에 standardAiWorkflowReadOnly 블록을 "
            "atomic merge* 한다. backup / builtin 5종 보존 / 절대 경로 env 규칙은 "
            "정본 §6.5.2 에서 그대로 승계. registry 와의 연계는 다음 사이클."
        ),
    ),
    "claude-code": HarnessSpec(
        name="claude-code",
        description="Claude Code용 overlay. CLAUDE.md 진입점 (root) + .claude/commands/workflow-{session-start,backlog-update,doc-sync,session-end,compact-relay,plan-import,workbench}.md 7개 slash command + .claude/skills/standard-ai-workflow/SKILL.md.",
        entry_files=("CLAUDE.md",),
        extra_files=(
            ".claude/commands/workflow-session-start.md",
            ".claude/commands/workflow-backlog-update.md",
            ".claude/commands/workflow-doc-sync.md",
            ".claude/commands/workflow-session-end.md",
            ".claude/commands/workflow-compact-relay.md",
            ".claude/commands/workflow-plan-import.md",
            ".claude/commands/workflow-workbench.md",
            ".claude/skills/standard-ai-workflow/SKILL.md",
        ),
        long_description=(
            "Claude Code 환경용 오버레이. CLAUDE.md 를 root 진입점 (자동 read) 으로 emit + "
            ".claude/commands/ 아래 7개 slash command (`/workflow-session-start`, "
            "`/workflow-backlog-update`, `/workflow-doc-sync`, `/workflow-session-end`, "
            "`/workflow-compact-relay`, `/workflow-plan-import`, `/workflow-workbench`) 를 "
            "*additive tool* 로 emit + "
            ".claude/skills/standard-ai-workflow/SKILL.md 를 *모델 호출* 진입점으로 emit "
            "(v1.0.4+; command 는 사용자가 이름을 알아야 부르지만 skill 은 모델이 "
            "description 을 보고 스스로 고른다 — opencode / grok-build 는 진작 skill 을 "
            "내보내고 있었고 claude-code 만 없었다). "
            "v0.10.1 의 skill-only 진입 설계 오류 정정 (Claude Code 도 CLAUDE.md 자동 read). "
            "AGENTS.md 를 직접 read 하지는 않으므로, 기존 AGENTS.md 가 있으면 CLAUDE.md 에서 "
            "`@AGENTS.md` import 또는 symlink 으로 통합 가능."
        ),
    ),
    "aider": HarnessSpec(
        name="aider",
        description="Aider용 overlay. CONVENTIONS.md 진입점 (root + .aider/conventions.md 양쪽) + .aider.conf.yml.example.",
        entry_files=("CONVENTIONS.md",),
        extra_files=(
            ".aider/conventions.md",
            ".aider.conf.yml.example",
        ),
        long_description=(
            "Aider 환경용 오버레이. Aider 는 ``--read`` flag 또는 ``.aider.conf.yml`` 의 "
            "``read`` list 에 등록된 파일을 자동 read. CONVENTIONS.md 를 root 와 "
            "``.aider/conventions.md`` 양쪽에 emit (Aider default 동작 + "
            "``.aider.conf.yml`` 명시 read 둘 다 cover). .aider.conf.yml.example 은 "
            "caller 가 ``cp`` 로 실제 ``.aider.conf.yml`` 생성. commit-language: ko."
        ),
    ),
    "goose": HarnessSpec(
        name="goose",
        description="Goose용 overlay. .goose/config.yaml (extension 등록 + entry_points 3종 + read_files).",
        entry_files=(),
        extra_files=(".goose/config.yaml",),
        long_description=(
            "Goose 환경용 오버레이. Goose 는 *extension* 등록 메커니즘. 본 config 는 "
            "표준 AI workflow 의 3 skill (session-start / backlog-update / doc-sync) 을 "
            "Goose 의 entry_points 로 등록 + read_files (5종) 명시. on_session_end hook 으로 "
            "handoff 자동 갱신 (session-start skill 의 update-handoff flag). language: ko."
        ),
    ),
    "grok-build": HarnessSpec(
        name="grok-build",
        description="Grok Build (xAI CLI TUI)용 overlay. GROK.md 진입점 + .grok/skills/ + .grok/config.toml.example.",
        # `AGENTS.md` 는 codex 채널이 쓰는 공유 파일이고 이 하네스의 bootstrap 은 쓰지
        # 않는다 — 선언해 두면 grok 단독 프로젝트에서 영구 부재가 된다 (main-002).
        entry_files=("GROK.md",),
        extra_files=(
            ".grok/skills/standard-ai-workflow/SKILL.md",
            ".grok/config.toml.example",
        ),
        long_description=(
            "Grok Build (xAI CLI TUI) 환경용 오버레이. Codex 와 동일한 `AGENTS.md` root 진입점 + "
            "Grok Build 전용 `GROK.md` (한국어 baseline + subagent 활용 + MCP 등록 + memory opt-in) + "
            "`.grok/skills/standard-ai-workflow/SKILL.md` (TUI picker 표시) + "
            "`.grok/config.toml.example` (MCP stdio snippet + skill paths + memory opt-in). "
            "Grok Build 는 Claude (`.claude.json`) / Cursor (`.cursor/mcp.json`) / `.mcp.json` "
            "호환성을 가지므로 기존 workflow MCP 등록을 자동 import 가능 (config > claude > cursor > mcp). "
            "AGENTS.md 와 GROK.md 의 baseline 원칙은 *동일하게 유지* 하며, GROK.md 는 additive rule 만 포함."
        ),
    ),
    "codewhale": HarnessSpec(
        name="codewhale",
        description="CodeWhale용 overlay. .codewhale/skills/codewhale-workflow/SKILL.md 진입점 (Constitution 보강).",
        entry_files=(),
        extra_files=(".codewhale/skills/codewhale-workflow/SKILL.md",),
        long_description=(
            "CodeWhale 환경용 오버레이. CodeWhale의 Constitution 은 이미 검증/병렬화/컨텍스트 관리 "
            "규칙을 내장하므로, 워크플로우 고유 가치(세션 시작 순서, 한국어 보고, 백로그/handoff 관리, "
            "프로젝트 프로파일 기반 탐색)만 얇은 skill 패키지로 주입한다. "
            "Constitution 과 충돌하지 않는 additive rule 만 포함."
        ),
    ),
    "custom": HarnessSpec(
        name="custom",
        description="Custom harness scaffold. .workflow-kits/custom/standard, project, local layers.",
        entry_files=(),
        extra_files=(
            ".workflow-kits/custom/SKILL.md",
            ".workflow-kits/custom/standard/ENTRY.md",
            ".workflow-kits/custom/project/INSTRUCTIONS.md",
            ".workflow-kits/custom/local/.gitignore",
            ".workflow-kits/custom/local/INSTRUCTIONS.md",
        ),
        long_description=(
            "Custom adapter. Kit-managed standard entry, tracked caller-owned project rules, "
            "and gitignored machine-local rules are split into separate files. Wire them into "
            "the caller harness in the documented load order; updates preserve caller layers."
        ),
    ),
}


def harness_names() -> tuple[str, ...]:
    """Return the tuple of supported harness names (mirrors :data:`SUPPORTED_HARNESSES`)."""
    return SUPPORTED_HARNESSES


def spec_for(name: str) -> HarnessSpec:
    """Return the :class:`HarnessSpec` for ``name`` or raise :class:`KeyError`."""
    return HARNESS_SPECS[name]


__all__ = [
    "HARNESS_SPECS",
    "HARNESS_FILE_BUILDERS",
    "HarnessSpec",
    "SUPPORTED_HARNESSES",
    "harness_names",
    "spec_for",
]


#: Type alias for the ``write_*_harness_files`` callables. Each builder is
#: defined in :mod:`bootstrap_workflow_kit` and registered at import time
#: below. Keeping the dict at module scope makes the dispatcher easy to extend
#: without touching ``write_harness_files``.
HARNESS_FILE_BUILDERS: dict[str, Callable[..., dict[str, str]]] = {}


def register_harness_builder(name: str, builder: Callable[..., dict[str, str]]) -> None:
    """Register a ``write_*_harness_files`` implementation under ``name``."""
    if name not in HARNESS_SPECS:
        raise KeyError(f"Unknown harness: {name}")
    HARNESS_FILE_BUILDERS[name] = builder

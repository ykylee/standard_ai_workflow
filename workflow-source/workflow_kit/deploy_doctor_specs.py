"""Data classes and declarative specification tables for deploy_doctor."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GlobalDeclarationHome:
    """하네스별 **설치 선언의 거주지** (컨셉 §5.4).

    선언이 어디 사는지를 기록해 두지 않으면, 그 자리를 재작성하는 외부 도구가
    선언을 지웠을 때 *무엇이 사라졌는지*조차 알 수 없다 — 실측 1회.
    """

    harness: str
    relpath: str
    """홈 기준 상대 경로."""

    probe_keys: tuple[str, ...] = ()
    """이 파일 안에서 kit 설치를 가리키는 표식 (문자열 포함 검사)."""


#: 글로벌 선언 거주지 **정본**. 새 하네스의 글로벌 채널을 지원하면 여기 한 줄을
#: 더한다 — 손 목록을 따로 만들지 않는다 (컨셉 §2 선언 계약).
GLOBAL_DECLARATION_HOMES: tuple[GlobalDeclarationHome, ...] = (
    GlobalDeclarationHome(
        harness="claude-code",
        relpath=".claude/settings.json",
        probe_keys=("standard-ai-workflow",),
    ),
    GlobalDeclarationHome(
        harness="codex",
        relpath=".codex/config.toml",
        probe_keys=("standard-ai-workflow",),
    ),
    GlobalDeclarationHome(
        # Antigravity 의 글로벌 MCP 정본 (2026-08-29 이 호스트 실측):
        # `~/.gemini/antigravity/mcp_config.json` 은 이 파일로의 symlink 다.
        harness="antigravity",
        relpath=".gemini/config/mcp_config.json",
        probe_keys=("standardAiWorkflow", "standard-ai-workflow"),
    ),
    GlobalDeclarationHome(
        harness="grok-build",
        relpath=".grok/config.toml",
        probe_keys=("standard-ai-workflow", "standardAiWorkflow"),
    ),
    GlobalDeclarationHome(
        harness="mavis",
        relpath=".minimax/mcp/mcp.json",
        probe_keys=("standardAiWorkflow", "standard-ai-workflow"),
    ),
    GlobalDeclarationHome(
        harness="opencode",
        relpath=".config/opencode/opencode.json",
        probe_keys=("standard-ai-workflow", "standardAiWorkflow"),
    ),
)


@dataclass(frozen=True)
class PluginInstallCache:
    """플러그인 채널이 **페이로드 사본을 두는 자리** (컨셉 §7 gap 3).

    마커 비교로는 "버전이 같고 내용만 낡은" 상태를 원리적으로 못 잡는다. 잡으려면
    사본이 어디 있는지 알아야 하고, 그 자리는 채널마다 다르다. 경로는 2026-08-18
    이 호스트 실측이고 `docs/INSTALLATION_AND_USAGE.md` §7.0.2 와 같은 출처다.
    """

    harness: str
    glob: str
    """홈 기준 glob. 매치 결과가 payload 루트다."""

    ignored: tuple[str, ...] = ()
    """채널이 자기 용도로 넣는 파일 — 드리프트가 아니다."""


#: 페이로드 사본의 거주지 **정본**. 사본을 두지 않는 채널은 여기 없다:
#: pi-dev 는 `~/.pi/agent/settings.json` 의 `packages[]` **경로 참조**라 사본이
#: 없어 내용 드리프트가 성립하지 않는다.
PLUGIN_INSTALL_CACHES: tuple[PluginInstallCache, ...] = (
    PluginInstallCache(
        harness="claude-code",
        glob=".claude/plugins/cache/*/standard-ai-workflow/*",
        # `.in_use` 는 클라이언트가 쓰는 사용 표식이다.
        ignored=(".in_use",),
    ),
    PluginInstallCache(
        harness="codex",
        glob=".codex/plugins/cache/*/standard-ai-workflow/*",
    ),
    PluginInstallCache(
        harness="grok-build",
        glob=".grok/installed-plugins/*standard-ai-workflow*",
    ),
    PluginInstallCache(
        # `agy plugin install` 의 사본 — 버전 디렉터리가 없다 (2026-08-29 실측:
        # 재실행은 디렉터리를 갈아엎지 않는 병합 복사, uninstall 은 통째 제거).
        harness="antigravity",
        glob=".gemini/config/plugins/standard-ai-workflow",
    ),
    PluginInstallCache(
        # MiniMax Code 의 `local` 마켓플레이스는 `~/.minimax/plugins/` **디렉터리
        # 자체**를 스캔한다 — 캐시도 버전 디렉터리도 없고, 설치된 이름이 곧 그
        # 디렉터리다 (2026-10-19 실측: mcode 0.6.2, `mcode plugin list` →
        # `standard-ai-workflow@local`). 그래서 이 축의 "설치본"은 파일 한 장이
        # 아니라 **디렉터리 전체**다. 비교 대상은 채널 스펙의 접두 목록
        # (`.minimax-plugin/plugin.json` · `skills/` · 아이콘 2장)에서 파생된다
        # (`_channel_expected`) — 루트 `plugin.json` 은 채널이 싣지 않으므로
        # 기대치에도 없다.
        harness="minimax-code",
        glob=".minimax/plugins/standard-ai-workflow",
    ),
)

#: 채널을 **실행하는 프로세스**의 `ps comm` 이름. `runtime_load` 절이 "지금 돌고
#: 있는 호스트가 이 설치를 봤는가" 를 판정할 때 쓴다. 사본을 두는 채널
#: (:data:`PLUGIN_INSTALL_CACHES`) 과 1:1 로 대응한다 — 사본이 없으면 설치 시각이
#: 없고, 설치 시각이 없으면 이 판정이 성립하지 않는다.
HARNESS_CLI_COMMANDS: dict[str, tuple[str, ...]] = {
    "claude-code": ("claude",),
    "codex": ("codex",),
    "grok-build": ("grok",),
    # IDE 프로세스명은 미실측 — CLI(`agy`) 만 선언한다 (모름 ≠ 안전).
    "antigravity": ("agy",),
    # MiniMax Code **데스크톱 앱**이 플러그인을 로드한다 (2026-10-19 실측:
    # `ps -Ao comm=` → `/Applications/MiniMax Code.app/Contents/MacOS/MiniMax Code`,
    # `Path(...).name` = `MiniMax Code`). CLI(`mcode`) 는 node 프로세스로 뜨므로
    # 이름이 잡히지 않는다 — 로더가 CLI 가 아니라는 뜻이라 넣지 않는다.
    # Windows 에서는 프로세스명이 `MiniMax Code.exe` 다. 다른 채널과 마찬가지로
    # 이 축은 POSIX 프로세스명(= 확장자 없음)을 전제한다.
    "minimax-code": ("MiniMax Code",),
}

#: 어느 채널에서든 사본 안에 있어도 드리프트로 세지 않는 것들.
_UNIVERSAL_IGNORED = (".git", "__pycache__", ".DS_Store")


@dataclass(frozen=True)
class ChannelPrerequisite:
    """설치 **전에** 성립해야 하는 것 (컨셉 §7 gap 4).

    두 종류를 **구분해서** 담는다. 측정할 수 있는 것(실행 파일 존재)과 측정할 수
    없는 것(네트워크 도달성, 내려받은 ZIP)은 성질이 다르고, 섞으면 탐침이
    "모름" 을 "괜찮음" 으로 보고하게 된다 — 이 저장소가 이미 규칙으로 삼은
    *모름 ≠ 안전* 이다.
    """

    channel: str
    executables: tuple[str, ...] = ()
    """`shutil.which` 로 **측정 가능한** 전제."""

    declared: tuple[str, ...] = ()
    """측정하지 않고 **선언만** 하는 전제 (네트워크 등). 탐침은 이것을 통과로 세지 않는다."""

    note: str = ""

    launcher_adaptive: bool = False
    """True 면 ``executables`` 의 ``"python3"`` 를 프로브 시점에
    :func:`workflow_kit.common.python_launcher.python_launcher` 로 해석한다
    (win32: ``python``). **bootstrap 채널만** 켠다 — emit 이 같은 정본으로
    플랫폼을 따르기 때문이다 (main-017). 플러그인 채널은 켜지 않는다: payload 가
    ``python3`` 리터럴을 체크인하므로 (해시 고정, POSIX 관례) 그쪽 전제는 문자
    그대로 ``python3`` 이고, win32 로 완화하면 payload 가 spawn 못 하는 상태를
    preflight 가 green 으로 보고하는 거짓 안심이 된다."""


#: 모든 플러그인 채널이 공유하는 전제. read-only MCP 서버는 `python3 -m workflow_kit.server…`
#: 로 뜬다 — 없으면 설치는 성공해도 **기능이 없는 상태**가 된다. 스킬 · hook 의 메모리 갱신
#: 명령은 `wk` 실행 파일이 아니라 `python -m workflow_kit` 으로 돈다 (TASK-2026-10-02-main-007,
#: wk.exe 는 Windows 백신이 평판으로 막는다) — 그 해석기는 이름 하나로 잴 수 없어
#: :func:`_probe_kit_interpreters` 가 import 탐침으로 따로 잰다.
#:
#: `python3` 는 win32 에서도 **리터럴 그대로** 잰다 (launcher_adaptive ❌):
#: 플러그인 payload 의 mcp.json 이 `python3` 를 체크인하므로 (platform="posix"
#: 고정 — 해시 안정), 이 채널들이 실제로 spawn 하는 이름이 그것이다. 전제를
#: 플랫폼으로 완화하면 payload 가 못 뜨는 호스트를 green 으로 보고하게 된다.
_PLUGIN_COMMON = ("python3",)

#: 채널별 설치 전제 **정본**. `docs/INSTALLATION_AND_USAGE.md` §7.0.0 표는 여기서
#: 파생되고, `check_installation_usage` 가 복제를 검출한다 (컨셉 §2 선언 계약).
CHANNEL_PREREQUISITES: tuple[ChannelPrerequisite, ...] = (
    ChannelPrerequisite(
        channel="claude-code",
        executables=("claude", *_PLUGIN_COMMON),
        declared=("GitHub marketplace 도달 (네트워크)",),
    ),
    ChannelPrerequisite(
        channel="codex",
        executables=("codex", "unzip", *_PLUGIN_COMMON),
        declared=("GitHub Release 의 Codex ZIP 을 미리 내려받아 둘 것",),
        note="marketplace 가 로컬 디렉터리라 네트워크는 ZIP 내려받을 때만 필요하다",
    ),
    ChannelPrerequisite(
        channel="antigravity",
        executables=("agy", *_PLUGIN_COMMON),
        declared=("로컬 체크아웃 (`agy plugin install <경로>/plugin`) 또는 `plugin@marketplace` 소스",),
        note="설치본은 무버전 사본 (`~/.gemini/config/plugins/<name>/`) — 재설치가 곧 갱신이다",
    ),
    ChannelPrerequisite(
        channel="grok-build",
        executables=("grok", *_PLUGIN_COMMON),
        declared=("GitHub marketplace 도달 (네트워크)", "`--trust` 없이는 MCP·훅이 비활성"),
    ),
    ChannelPrerequisite(
        channel="pi-dev",
        executables=("pi", *_PLUGIN_COMMON),
        declared=("로컬 경로 또는 git 태그 지정",),
        note="경로 참조 설치라 사본이 없다",
    ),
    ChannelPrerequisite(
        channel="minimax-code",
        executables=(*_PLUGIN_COMMON,),
        declared=("쓰기 가능한 `~/.minimax/plugins/`", "데스크톱 앱이 떠 있어야 `mcode plugin list` 로 인정을 확인한다"),
        # mcode CLI 는 **선택**이다. 갱신 surface 는 `python -m workflow_kit.minimax_plugin`
        # 이고, `mcode` 는 그 반영이 런타임에 인식됐는지 확인하는 창구일 뿐이다. CLI 를
        # 전제로 재면 "앱이 안 깔린 호스트 = 채널 설치 불가" 가 되어 사실과 다르다.
        note="로컬 마켓플레이스가 디렉터리 스캔이라 전용 갱신 명령이 없다 — sync 가 그 surface 다",
    ),
    ChannelPrerequisite(
        channel="bootstrap",
        executables=("python3",),
        declared=("PEP 668 인터프리터면 venv 필요 (§7.1)",),
        note="플러그인 미지원 하네스·오프라인 경로. `wk` 는 이 채널이 설치한다",
        launcher_adaptive=True,
    ),
)

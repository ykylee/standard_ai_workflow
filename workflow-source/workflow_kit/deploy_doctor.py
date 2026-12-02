"""`wk doctor` — 배포 **post-apply 탐침** (컨셉 §2 의 1탐침, §7 gap 1).

## 왜 필요한가

지금까지 배포의 검증은 **"설치 명령이 성공했다"** 가 전부였다. 출력을 보는 도구가
없었다. 그래서 아래가 전부 조용히 성립했다 (전부 이 저장소에서 실제로 밟았다):

- 버전 문자열은 `1.2.0` 으로 같은데 **페이로드 내용만 낡은** 플러그인
  (2026-08-16 실측 — Codex 채널. 버전 비교로는 안 걸린다).
- 설치 선언이 사는 자리(`~/.claude/settings.json`)를 외부 도구가 재작성해
  **선언이 소실**된 상태 (실측 1회).
- 글로벌과 프로젝트에 **둘 다** 깔려 서로 다른 버전이 로드되는 상태 (§5.3).
- 개발 의존성이 빠진 인터프리터로 검사를 돌려 **의존성 부재를 코드 결함으로**
  읽은 상태 (main-019, 그리고 2026-08-16 에 또 한 번).

## 계약

- **report-only.** 이 모듈은 **아무것도 쓰지 않는다.** 양쪽 기설치는 오류가 아니라
  상태이고, 어느 쪽도 임의로 지우지 않는다 (§5.2). 제거는 사용자 결정이다.
- **rc 는 기본 0.** 발견은 보고이지 실패가 아니다. `--strict` 를 준 경우에만
  발견이 rc 1 이 된다 — CI 에 걸고 싶은 쪽이 명시적으로 고른다.
- **`project_root` / `home` 은 주입 인자다.** 실 홈을 읽는 탐침은 fixture 로
  검증할 수 없다 — 검사가 실제 사용자 홈을 건드리게 되기 때문이다.

## 이름 주의

:mod:`workflow_kit.cli.doctor` 는 **다른 물건**이다 (7종 baseline 평가). 이 모듈은
*배포 산출물*의 설치 현황을 본다. 둘을 섞지 않는다.

Cross-ref: `core/workflow_deployment_idempotency.md` §2 · §5 · §7,
`docs/INSTALLATION_AND_USAGE.md` §7.0.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from workflow_kit.common.paths import user_home
from workflow_kit.common.python_launcher import python_launcher

__all__ = [
    "GLOBAL_DECLARATION_HOMES",
    "GlobalDeclarationHome",
    "CHANNEL_PREREQUISITES",
    "ChannelPrerequisite",
    "PLUGIN_INSTALL_CACHES",
    "PluginInstallCache",
    "HARNESS_CLI_COMMANDS",
    "probe",
    "main",
]


from workflow_kit.deploy_doctor_content import (  # noqa: F401
    INSTALL_PATH_DECLARATIONS,
    VOLATILE_PATH_PREFIXES,
    _canonical_payload,
    _canonical_version,
    _channel_expected,
    _claude_marketplace_sources,
    _claude_served_root,
    _codex_marketplace_sources,
    _compare_cache,
    _declared_install_roots,
    _declared_install_roots_grok,
    _installed_version,
    _is_pi_static,
    _is_volatile_path,
    _probe_content_drift,
    _resolve_install_roots,
    _serves_cache,
    _sha256,
    _version_behind,
)
from workflow_kit.deploy_doctor_provenance import (  # noqa: F401
    REPO_SOURCE_RELPATH,
    _is_under,
    _kit_resolution_verdict,
    _package_py_digest,
    _pip_absence_verdict,
    _probe_environment,
    _probe_kit_interpreters,
    _probe_kit_provenance,
    _pyproject_version,
    _repo_source_version,
    _running_kit_version,
)
from workflow_kit.deploy_doctor_runtime import (  # noqa: F401
    _MCP_CHILD_PROBE,
    _MCP_INTERPRETER_LABELS,
    _antigravity_plugin_enabled,
    _claude_plugin_keys,
    _codex_plugin_enabled,
    _declared_install_epoch,
    _grok_plugin_enabled,
    _install_epoch,
    _iso,
    _mcp_commands,
    _mcp_kit_version,
    _mcp_placement,
    _minimax_plugin_enabled,
    _parse_etime,
    _plugin_enable_measured_on,
    _probe_mcp_interpreter,
    _probe_plugin_enabled,
    _probe_runtime_load,
    _read_enabled_plugins,
    _run_mcp_child_probe,
    _running_processes,
    _tree_newest_mtime,
)
from workflow_kit.deploy_doctor_scope import (  # noqa: F401
    _declared_relpaths,
    _file_fork,
    _file_marker,
    _probe_drift,
    _probe_global_scope,
    _probe_project_scope,
    _resolve_kit_version,
)
from workflow_kit.deploy_doctor_specs import (  # noqa: F401
    CHANNEL_PREREQUISITES,
    GLOBAL_DECLARATION_HOMES,
    HARNESS_CLI_COMMANDS,
    PLUGIN_INSTALL_CACHES,
    ChannelPrerequisite,
    GlobalDeclarationHome,
    PluginInstallCache,
)


def _probe_preflight() -> dict[str, Any]:
    """채널별로 **설치 전에** 전제가 성립하는지 본다.

    `environment` 절과 다른 물건이다. 그쪽은 *지금 이 인터프리터*가 검사를 돌릴
    만한가를 보고, 여기는 *어느 채널로 설치할 수 있는가*를 본다. gap 4 의 잔여가
    이 자리였다 — 전제가 문서에 흩어져 있고 설치 전에 재는 도구가 없었다.

    **측정한 것과 선언만 한 것을 섞지 않는다.** 네트워크 도달성은 여기서 재지
    않으므로 `installable` 은 "실행 파일 전제는 충족" 이라는 뜻이지 "설치가
    성공한다" 는 뜻이 아니다. 출력이 그 차이를 스스로 말한다.
    """
    channels: list[dict[str, Any]] = []
    for entry in CHANNEL_PREREQUISITES:
        # launcher_adaptive 채널의 "python3" 는 잰 이름을 플랫폼으로 해석한다
        # (win32: "python") — emit 과 같은 정본을 따른다 (main-017). 결과 키는
        # **잰 이름**이다: 무엇을 which 했는지가 곧 판정의 증거다.
        found: dict[str, str | None] = {}
        for name in entry.executables:
            measured = (
                python_launcher()
                if entry.launcher_adaptive and name == "python3"
                else name
            )
            found[measured] = shutil.which(measured)
        missing = sorted(name for name, path in found.items() if path is None)
        record: dict[str, Any] = {
            "channel": entry.channel,
            "executables": found,
            "missing_executables": missing,
            "declared_unmeasured": list(entry.declared),
            "installable": not missing,
        }
        if entry.note:
            record["note"] = entry.note
        channels.append(record)

    ready = [c["channel"] for c in channels if c["installable"]]
    blocked = [c for c in channels if not c["installable"]]
    findings: list[str] = []
    for c in blocked:
        findings.append(
            f"{c['channel']} 채널은 지금 설치할 수 없다 — 없는 실행 파일: "
            f"{', '.join(c['missing_executables'])} "
            "(설치 안내는 docs/INSTALLATION_AND_USAGE.md §7.0.0)"
        )
    return {
        "ready_channels": ready,
        "blocked_channels": [c["channel"] for c in blocked],
        "channels": channels,
        "findings": findings,
        "measurement_note": (
            "실행 파일 존재만 측정한다. 네트워크 도달성·내려받은 아카이브는 "
            "`declared_unmeasured` 로 남긴다 — 모름을 통과로 세지 않는다"
        ),
    }

def probe(
    project_root: Path | None = None,
    home: Path | None = None,
    *,
    now: float | None = None,
    processes: Sequence[dict[str, Any]] | None = None,
    mcp_which: Callable[[str], str | None] | None = None,
    mcp_run_child: Callable[[str, Path], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """보고서를 만든다 — 아무것도 쓰지 않는다.

    Args:
        project_root: 검사할 프로젝트 루트 (기본: CWD).
        home: 사용자 홈 (기본: ``Path.home()``). fixture 주입용.
        now: 지금 시각 (epoch). `runtime_load` 판정의 기준점이고 fixture 주입용.
        processes: 실행 중 프로세스 목록. 주지 않으면 `ps` 로 잰다 — 실 호스트의
            프로세스를 읽는 탐침은 주입 없이는 검사할 수 없다 (`home` 과 같은 이유).
        mcp_which / mcp_run_child: `mcp_interpreter` 절의 PATH 해석 · 자식 해석기 탐침.
            주지 않으면 실 호스트의 해석기를 띄운다 (`processes` 와 같은 이유).
    """
    resolved_project = (project_root or Path.cwd()).resolve()
    resolved_home = (home or user_home()).resolve()

    environment = _probe_environment(resolved_project)
    preflight = _probe_preflight()
    project = _probe_project_scope(resolved_project)
    global_scope = _probe_global_scope(resolved_home)
    drift = _probe_drift(project, global_scope)
    content_drift = _probe_content_drift(
        resolved_home, frozenset(global_scope.get("declared_harnesses") or ()))
    runtime_load = _probe_runtime_load(resolved_home, now=now, processes=processes)
    mcp_interpreter = _probe_mcp_interpreter(
        resolved_project, content_drift, _canonical_payload()[0],
        which=mcp_which or shutil.which,
        run_child=mcp_run_child or _run_mcp_child_probe,
    )
    plugin_enabled = _probe_plugin_enabled(resolved_home, resolved_project, content_drift)

    findings = [
        *environment["findings"],
        *preflight["findings"],
        *drift["findings"],
        *content_drift["findings"],
        *mcp_interpreter["findings"],
        *plugin_enabled["findings"],
        *runtime_load["findings"],
    ]
    return {
        "status": "ok",
        "report_only": True,
        "environment": environment,
        "preflight": preflight,
        "project_scope": project,
        "global_scope": global_scope,
        "drift": drift,
        "content_drift": content_drift,
        "mcp_interpreter": mcp_interpreter,
        "plugin_enabled": plugin_enabled,
        "runtime_load": runtime_load,
        "finding_count": len(findings),
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# 사람이 읽는 출력
# ---------------------------------------------------------------------------


_PROVENANCE_LABELS: dict[str, str] = {
    "not_importable": "workflow_kit 을 못 읽어 대조하지 못했다",
    "no_repo_source": "이 프로젝트에는 kit 소스가 없다 — 대조 대상 없음 (측정 안 됨)",
    "running_is_repo_source": "저장소 소스 자신이 돌고 있다",
    "in_sync": "저장소 소스와 .py 내용 일치",
    "version_mismatch": "저장소 소스와 **버전이 다르다**",
    "content_drift_same_version": "**버전은 같은데 내용이 다르다**",
    "content_drift_unknown_version": "내용이 다른데 **버전을 확인할 수 없다**",
}


def _render_provenance(record: dict[str, Any]) -> list[str]:
    """돌고 있는 kit 사본의 출처 한 줄 — 판정은 늘 찍는다 (침묵 금지)."""
    verdict = record.get("verdict")
    if not verdict:
        return []
    running = record.get("running_version") or "(모름)"
    repo = record.get("repo_version") or "(모름)"
    versions = running if running == repo else f"{running} vs 저장소 {repo}"
    line = f"  kit 사본    : {versions} — {_PROVENANCE_LABELS.get(verdict, verdict)}"
    if record.get("differing_count"):
        line += f" (.py {record['differing_count']}개 어긋남)"
    out = [line]
    if verdict.startswith("content_drift") and record.get("differing_files"):
        out.append(f"    어긋난 파일: {', '.join(record['differing_files'][:5])}")
    if verdict in (
        "in_sync",
        "version_mismatch",
        "content_drift_same_version",
        "content_drift_unknown_version",
    ):
        out.append(
            "    (미측정) `.py` 만 대조한다 — 자산 파일은 채널마다 담기는 것이 달라 "
            "포장 차이가 내용 차이로 새어 나온다"
        )
    return out


def _render_text(report: dict[str, Any]) -> str:
    lines: list[str] = ["=== python -m workflow_kit doctor — 배포 탐침 (report-only) ==="]

    env = report["environment"]
    lines.append("")
    lines.append("[environment]")
    lines.append(f"  python      : {env['python_version']} ({env['executable']})")
    lines.append(f"  virtualenv  : {'yes' if env['in_virtualenv'] else 'no'}")
    kit_py = [e["name"] for e in env["kit_interpreters"] if e["imports_kit"]]
    lines.append(f"  kit 해석기  : {', '.join(kit_py) or '(없음)'}")
    lines.append(f"  workflow_kit: {env['modules'].get('workflow_kit') or '(import 실패)'}")
    lines.extend(_render_provenance(env.get("kit_provenance") or {}))

    project = report["project_scope"]
    lines.append("")
    lines.append("[project_scope]")
    lines.append(f"  root        : {project['project_root']}")
    lines.append(
        f"  kit version : {project['kit_version'] or '(알 수 없음)'}"
        f" ({project['kit_version_source']})"
    )
    if project["applied_harnesses"]:
        for harness in project["applied_harnesses"]:
            info = project["harnesses"][harness]
            lines.append(
                f"  - {harness}: 마커 {info['files_marked']}"
                f" / 존재 {len(info['files_present'])}"
                f" / 선언 {info['files_declared']}"
            )
    else:
        lines.append("  - kit 마커를 단 산출물이 없다")
    if project["candidate_harnesses"]:
        lines.append(
            "  · 마커 없이 파일만 있는 하네스: "
            f"{', '.join(project['candidate_harnesses'])}"
        )
        lines.append("    (공유 진입점이거나 다른 도구가 쓴 파일이다 — 적용으로 세지 않는다)")

    global_scope = report["global_scope"]
    lines.append("")
    lines.append("[global_scope]")
    for record in global_scope["homes"]:
        if record["declares_kit"]:
            state = "선언 있음"
        elif record["exists"]:
            state = "파일만 있음"
        else:
            state = "-"
        lines.append(f"  - {record['harness']:<12} {record['path']:<32} {state}")

    drift = report["drift"]
    lines.append("")
    lines.append("[drift]")
    for record in drift["stale_markers"]:
        lines.append(
            f"  - 낡음 {record['path']} (marker v{record['marker']} < kit v{record['kit_version']})"
        )
    for record in drift.get("forked_files", []):
        lines.append(
            f"  - 포크됨 {record['path']} (v{record['forked_from']} 에서 갈라짐"
            f" / kit v{record['kit_version']}) — 재적용은 파괴적이다"
        )
    if drift["installed_in_both_scopes"]:
        lines.append(f"  - 양쪽 설치: {', '.join(drift['installed_in_both_scopes'])}")
    if (
        not drift["stale_markers"]
        and not drift.get("forked_files")
        and not drift["installed_in_both_scopes"]
    ):
        lines.append("  - 마커 기준 어긋남 없음")
    lines.append(f"  ! {drift['limitation']}")

    pf = report.get("preflight") or {}
    lines.append("")
    lines.append("[preflight] 채널별 설치 전제 (설치 **전에** 잰다)")
    for channel in pf.get("channels", []):
        state = "설치 가능" if channel["installable"] else "막힘"
        lines.append(f"  - {channel['channel']}: {state}")
        if channel["missing_executables"]:
            lines.append(f"      없는 실행 파일: {', '.join(channel['missing_executables'])}")
        for item in channel.get("declared_unmeasured", []):
            lines.append(f"      (미측정 전제) {item}")
    if pf:
        lines.append(f"  ! {pf['measurement_note']}")

    content = report.get("content_drift") or {}
    lines.append("")
    lines.append(f"[content_drift] 정본 페이로드 {content.get('canonical_files', 0)}개와 해시 대조")
    if content.get("canonical_error"):
        lines.append(f"  ! 정본을 만들지 못했다: {content['canonical_error']}")
    caches = content.get("caches") or []
    if not caches:
        lines.append("  = 설치 사본 없음 (플러그인 채널 미설치)")
    for cache in caches:
        if not cache.get("active"):
            continue
        state = "in-sync" if cache.get("in_sync") else "DRIFT"
        if cache.get("behind") and cache.get("served", True):
            state += f", BEHIND < v{cache.get('canonical_version')}"
        lines.append(
            f"  - {cache['harness']} v{cache.get('installed_version') or '?'} "
            f"[{state}] 대조 {cache.get('files_compared', 0)}개 "
            f"(어느 사본인가: {cache.get('active_source')})"
        )
        for item in cache.get("differs", []):
            lines.append(f"      다름 {item['path']}: {item['expected'][:12]} != {item['actual'][:12]}")
        for rel in cache.get("missing", []):
            lines.append(f"      없음 {rel}")
    for old_copy in content.get("superseded") or []:
        lines.append(
            f"  ~ {old_copy['harness']} v{old_copy.get('installed_version') or '?'} — "
            "선언된 설치본이 아니다 (갱신 뒤 남은 옛 디렉터리). 발견으로 세지 않는다. "
            f"{old_copy.get('path')}"
        )
    for gap in content.get("no_copy") or []:
        mark = " ← 글로벌 선언은 있다" if gap.get("declared_globally") else ""
        lines.append(f"  = {gap['harness']}: 사본 0 — {gap['why']}{mark}")
    for harness, why in sorted((content.get("not_applicable") or {}).items()):
        lines.append(f"  = {harness}: {why}")
    # 사본에 닿는 경유지 — 사본 행과 나란히 찍어야 둘이 갈린 것을 사람이 본다.
    for src in content.get("marketplace_sources") or []:
        # 채널을 행에서 읽는다 — 리터럴 `codex` 를 박아 두면 claude 행이 codex 로
        # 찍힌다 (이 자리가 실제로 한동안 codex 전용이었다).
        harness = str(src.get("harness") or "codex")
        if not src.get("declared"):
            state = "source 선언 없음 — 해석 불가"
        elif src.get("volatile"):
            state = f"source 가 휘발 경로: {src['source']}"
        elif src.get("exists") is False:
            state = f"source 부재: {src['source']}"
        elif src.get("serves_cache") is False:
            state = (
                f"`{src.get('source_type')}` 소스 — **캐시가 아니라** "
                f"{src.get('served_root') or '알 수 없는 경로'} 가 읽힌다"
            )
        elif src.get("exists") is None:
            state = f"`{src.get('source_type') or '알 수 없음'}` 소스 — 캐시가 읽히는 것으로 본다 (미확인)"
        else:
            state = f"source 정상: {src['source']}"
        lines.append(f"  · {harness} marketplace `{src['marketplace']}` — {state}")
    for c in content.get("unserved") or []:
        lines.append(
            f"  = {c['harness']} 선언된 설치본이지만 **읽히지 않는다**: {c.get('path')} "
            f"(내용 일치 {c.get('in_sync')}) — 드리프트를 발견으로 세지 않는다"
        )
    for item in content.get("declared_unmeasured", []):
        lines.append(f"  (미측정) {item}")

    mcp = report.get("mcp_interpreter") or {}
    if mcp:
        lines.append("")
        lines.append("[mcp_interpreter] 플러그인 MCP 가 실제로 띄우는 해석기의 kit")
        lines.append(
            f"  설치본 버전 : {', '.join(mcp['installed_versions']) or '(없음)'}"
            f" · command 출처 {mcp['command_source']}")
        for rec in mcp["interpreters"]:
            label = _MCP_INTERPRETER_LABELS.get(rec["verdict"], rec["verdict"])
            lines.append(
                f"  - `{rec['command']}` → {rec['resolved'] or '(PATH 에 없음)'}: "
                f"kit {rec['kit_version'] or '(모름)'} — {label}")
            if rec.get("origin"):
                lines.append(f"      출처 {rec['origin']} ({rec['placement']})"
                             + (f" · editable → {rec['editable_url']}" if rec.get("editable_url") else ""))
        lines.append(f"  ! {mcp['measurement_note']}")

    enabled = report.get("plugin_enabled") or {}
    if enabled:
        lines.append("")
        lines.append("[plugin_enabled] 설치본을 하네스가 **켜 두었는가** (설치 ≠ 활성)")
        for harness, error in (enabled.get("read_errors") or {}).items():
            lines.append(f"  = {harness}: {error}")
        for rec in enabled.get("plugins") or []:
            if rec.get("enabled") is True:
                state = f"enabled ({rec.get('decided_by')})"
            elif rec.get("enabled") is False:
                state = f"DISABLED — 명시 false ({rec.get('decided_by')})"
            elif rec.get("basis") == "discovery":
                state = "enabled — 자동 발견 루트 (config.json 에 항목 없음)"
            elif rec.get("basis") == "default":
                state = "enabled — 기본 로드 (enabled/disabled 어느 목록에도 없음)"
            else:
                state = "DISABLED — 활성 선언 없음"
            lines.append(f"  - {rec['harness']} `{rec['key']}`: {state}")
        lines.append(f"  ! {enabled['measurement_note']}")
        for item in enabled.get("declared_unmeasured", []):
            lines.append(f"  (미측정) {item}")

    runtime = report.get("runtime_load") or {}
    lines.append("")
    lines.append("[runtime_load] 실행 중 호스트가 이 설치를 봤는가 (세션이 아니라 **프로세스**)")
    if runtime.get("process_error"):
        lines.append(f"  ! {runtime['process_error']}")
    channels = runtime.get("channels") or []
    if not channels:
        lines.append("  = 설치 사본 없음 (플러그인 채널 미설치)")
    for channel in channels:
        lines.append(
            f"  - {channel['harness']}: 설치 {channel.get('installed_at') or '?'} "
            f"(출처 {channel.get('install_time_source')}) · 최신 호스트 "
            f"{len(channel['current_hosts'])}개 / 낡은 호스트 {len(channel['stale_hosts'])}개"
        )
        for proc in channel["stale_hosts"]:
            lines.append(f"      낡음 pid {proc['pid']} ({proc['command']}) 시작 {proc['started_at']}")
    if runtime:
        lines.append(f"  ! {runtime['measurement_note']}")
        for item in runtime.get("declared_unmeasured", []):
            lines.append(f"  (미측정) {item}")

    lines.append("")
    if report["findings"]:
        lines.append(f"발견 {report['finding_count']}건:")
        lines.extend(f"  - {item}" for item in report["findings"])
    else:
        lines.append("발견 0건.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m workflow_kit doctor",
        description="배포 post-apply 탐침 — 설치 현황·버전·환경 전제를 보고한다 (report-only).",
    )
    parser.add_argument("--project-root", type=Path, default=None)
    parser.add_argument("--home", type=Path, default=None, help="사용자 홈 override (fixture 용)")
    parser.add_argument("--json", action="store_true", help="JSON 으로 출력한다")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="발견이 하나라도 있으면 rc 1 (기본은 발견이 있어도 rc 0 — 보고는 실패가 아니다)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    home = args.home
    if home is None:
        env_home = os.environ.get("WORKFLOW_DOCTOR_HOME")
        home = Path(env_home) if env_home else None

    report = probe(project_root=args.project_root, home=home)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_text(report))

    if args.strict and report["finding_count"]:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI
    raise SystemExit(main())

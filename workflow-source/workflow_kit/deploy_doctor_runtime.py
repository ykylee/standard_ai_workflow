"""MCP interpreter, runtime load, and plugin-enabled probes for deploy_doctor."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from workflow_kit.deploy_doctor_content import _resolve_install_roots
from workflow_kit.deploy_doctor_provenance import _is_under, _pyproject_version
from workflow_kit.deploy_doctor_specs import HARNESS_CLI_COMMANDS, PLUGIN_INSTALL_CACHES

_MCP_CHILD_PROBE = r"""
import json, site, sys
roots = [sys.prefix, getattr(sys, "base_prefix", sys.prefix)]
try:
    roots += list(site.getsitepackages())
except Exception:
    pass
try:
    roots.append(site.getusersitepackages())
except Exception:
    pass
out = {"executable": sys.executable,
       "python_version": "%d.%d.%d" % sys.version_info[:3],
       "install_roots": roots,
       "origin": None, "import_error": None, "dists": []}
try:
    import workflow_kit
    out["origin"] = getattr(workflow_kit, "__file__", None)
except Exception as exc:
    out["import_error"] = "%s: %s" % (type(exc).__name__, exc)
try:
    from importlib import metadata
    for dist in metadata.distributions():
        name = (dist.metadata["Name"] if "Name" in dist.metadata else "") or ""
        if name.replace("-", "_").lower() != "standard_ai_workflow":
            continue
        editable_url = None
        raw = dist.read_text("direct_url.json")
        if raw:
            info = json.loads(raw)
            if (info.get("dir_info") or {}).get("editable"):
                editable_url = info.get("url")
        out["dists"].append({"version": dist.version,
                             "location": str(dist.locate_file("")),
                             "editable_url": editable_url})
except Exception as exc:
    out["dists_error"] = "%s: %s" % (type(exc).__name__, exc)
print(json.dumps(out))
"""

#: 판정 라벨 → 사람이 읽는 문장. 판정은 늘 찍는다 (침묵 금지).
_MCP_INTERPRETER_LABELS: dict[str, str] = {
    "no_plugin_installed": "플러그인 설치 사본이 없다 — 이 해석기를 띄우는 채널이 없다 (측정은 남긴다)",
    "command_not_found": "MCP command 가 PATH 에 없다 — preflight 절이 채널별로 보고한다",
    "probe_failed": "해석기를 띄웠지만 결과를 읽지 못했다 — **모름은 통과가 아니다**",
    "not_importable": "workflow_kit 이 import 되지 않는다 — MCP 서버가 뜨지 않는다",
    "version_unknown": "workflow_kit 은 뜨는데 **버전을 확인할 수 없다**",
    "version_mismatch": "설치본과 **버전이 다르다**",
    "in_sync": "설치본과 버전 일치",
}


def _mcp_commands(canonical: dict[str, str] | None) -> tuple[list[str], str]:
    """정본 payload 의 `.mcp.json` 에서 MCP 서버 command 를 **파생**한다.

    손으로 `python3` 을 적으면 payload 가 command 를 바꿨을 때 탐침만 옛 이름을
    잰다 (컨셉 §2 선언 계약: 정본에서 파생). 못 읽으면 payload 가 체크인하는
    관례값으로 떨어지되 그 사실을 출처 라벨로 남긴다.
    """
    if canonical is not None:
        for rel in (".mcp.json", "mcp.json"):
            raw = canonical.get(rel)
            if raw is None:
                continue
            try:
                servers = json.loads(raw).get("mcpServers") or {}
            except (json.JSONDecodeError, AttributeError):
                continue
            commands = sorted({
                str(spec["command"]) for spec in servers.values()
                if isinstance(spec, dict) and spec.get("command")
            })
            if commands:
                return commands, f"정본 payload `{rel}`"
    return ["python3"], "관례값 — 정본 payload 의 MCP 설정을 읽지 못했다"


def _run_mcp_child_probe(executable: str, cwd: Path) -> dict[str, Any]:
    """``executable`` 로 자식 탐침을 돌린다. MCP 호스트처럼 **프로젝트 cwd** 에서 띄운다 —
    `python3 -m` 은 cwd 를 `sys.path` 앞에 넣으므로 cwd 가 해석 결과를 바꿀 수 있다.

    ``PYTHONPATH`` 는 **뺀다**. 플러그인 `.mcp.json` 은 그것을 설정하지 않는데, doctor 를
    개발 모드(`PYTHONPATH=workflow-source`)로 띄우면 그 값이 자식에 새어 저장소 소스가
    해석된 것처럼 보인다 (2026-09-25 실측: 실제로는 site-packages wheel 인데
    `project_checkout` 으로 보고됐다).

    스크립트는 **stdin 으로**(`python -`) 넘긴다 — argv 에 싣지 않는다. Windows 에서
    PATH 가 `python3.CMD` 같은 배치 shim 을 돌려주면 그 인자를 cmd.exe 가 다시 해석하며
    **첫 개행에서 자른다** — 탐침은 `import json, site, sys` 한 줄만 돌고 아무것도 찍지
    않은 채 끝났다 (TASK-2026-09-29-main-013, 소유자 전달 Windows 실측). stdin 은
    shim 을 지나도 바이트 그대로 자식에 닿고, 인자는 개행 없는 `-` 하나만 남는다."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    try:
        proc = subprocess.run(  # noqa: S603 - PATH 해석 결과를 그대로 띄운다 (탐침 대상 자체)
            [executable, "-"], input=_MCP_CHILD_PROBE,
            cwd=str(cwd), capture_output=True, text=True, timeout=30, env=env, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"probe_error": f"{type(exc).__name__}: {exc}"}
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [""]
        return {"probe_error": f"exit {proc.returncode}: {tail[0][:200]}"}
    try:
        data = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        return {"probe_error": f"출력을 JSON 으로 읽지 못했다 ({exc})"}
    return data if isinstance(data, dict) else {"probe_error": "출력이 JSON 객체가 아니다"}


def _mcp_kit_version(origin: Path, dists: list[dict[str, Any]]) -> tuple[str | None, str]:
    """자식이 해석한 **그 사본**의 버전 — `_running_kit_version` 과 같은 순서.

    (1) 사본 옆 ``pyproject.toml`` (editable 체크아웃), (2) 사본이 놓인 자리에 설치된
    배포본 메타데이터 (wheel), (3) 모름. 다른 자리의 배포본 값을 빌려 쓰지 않는다.
    """
    package_root = origin.parent
    from_file = _pyproject_version(package_root.parent / "pyproject.toml")
    if from_file:
        return from_file, "pyproject.toml (사본 옆)"
    try:
        parent = package_root.parent.resolve()
    except OSError:
        parent = package_root.parent
    for dist in dists:
        try:
            located = Path(str(dist.get("location") or "")).resolve()
        except OSError:
            continue
        if located == parent and dist.get("version"):
            return str(dist["version"]), "installed metadata (같은 자리의 배포본)"
    return None, "모름 — 사본 옆 버전 선언도, 같은 자리의 배포본도 없다"


def _mcp_placement(origin: Path, project_root: Path, install_roots: Sequence[str]) -> str:
    """해석된 사본의 자리 — `_kit_resolution_verdict` 와 같은 세 칸.

    그 함수는 **doctor 자신의** `sys.prefix` 로 가르므로 재사용하지 않는다 — 여기서
    잴 것은 자식 해석기의 설치 루트다. 루트는 실행 파일 경로에서 추측하지 않고 자식이
    알려 준 값(`sys.prefix` · `base_prefix` · `site.getsitepackages()` · user site)을
    쓴다 — homebrew 는 site-packages 가 `bin` 의 부모 밑에 없어 추측이 정상 wheel 을
    `foreign_path` 로 오판했다 (2026-09-25 실측).
    """
    if _is_under(origin, project_root):
        return "project_checkout"
    for root in install_roots:
        if root and _is_under(origin, Path(root)):
            return "interpreter_site_packages"
    return "foreign_path"


def _probe_mcp_interpreter(
    project_root: Path,
    content_drift: dict[str, Any],
    canonical: dict[str, str] | None,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run_child: Callable[[str, Path], dict[str, Any]] = _run_mcp_child_probe,
) -> dict[str, Any]:
    """플러그인 MCP 가 띄우는 해석기가 **어떤 kit** 을 import 하는가.

    `content_drift` 는 플러그인 **사본**(skills·mcp.json)만 대조한다. 그런데 MCP
    서버는 사본 안의 코드가 아니라 `python3 -m workflow_kit…` — PATH 의 해석기에
    깔린 kit — 으로 뜬다. 87차(2026-09-23) 실측: 시스템 homebrew python 의 kit 이
    **옛 worktree 를 가리키는 editable 1.2.0** 이었는데 사본은 in-sync 라 doctor 는
    조용했다. 사본이 최신이어도 실제로 도는 서버는 1.2.0 이었다.

    판정 (``verdict``):
    - ``no_plugin_installed``: 대조할 설치본이 없다 — 측정은 남기되 발견은 내지 않는다.
    - ``command_not_found``: command 가 PATH 에 없다 — preflight 가 채널별로 이미
      발견을 내므로 중복하지 않는다.
    - ``probe_failed`` / ``not_importable`` / ``version_unknown`` / ``version_mismatch``: 발견.
    - ``in_sync``: 설치본 버전 전부와 같다.

    자리(``placement``)가 ``foreign_path`` 면 버전과 **별개로** 발견이다 — editable 이
    프로젝트 밖(옛 worktree 등)을 가리키면 버전이 같아도 내용은 그 체크아웃의 것이다.
    """
    commands, command_source = _mcp_commands(canonical)
    installed = sorted({
        str(c["installed_version"])
        for c in content_drift.get("caches", [])
        if c.get("active") and c.get("served", True) and c.get("installed_version")
    })
    harnesses = sorted({
        str(c["harness"]) for c in content_drift.get("caches", [])
        if c.get("active") and c.get("served", True)
    })
    findings: list[str] = []
    interpreters: list[dict[str, Any]] = []

    for command in commands:
        record: dict[str, Any] = {
            "command": command, "resolved": which(command), "executable": None,
            "python_version": None, "origin": None, "placement": None,
            "kit_version": None, "kit_version_source": None, "editable_url": None,
            "error": None,
        }
        interpreters.append(record)
        if record["resolved"] is None:
            record["verdict"] = "command_not_found"
            continue
        data = run_child(record["resolved"], project_root)
        if data.get("probe_error"):
            record["verdict"] = "probe_failed"
            record["error"] = data["probe_error"]
        else:
            record["executable"] = data.get("executable")
            record["python_version"] = data.get("python_version")
            dists = [d for d in data.get("dists") or [] if isinstance(d, dict)]
            origin_raw = data.get("origin")
            if not origin_raw:
                record["verdict"] = "not_importable"
                record["error"] = data.get("import_error")
            else:
                origin = Path(str(origin_raw))
                record["origin"] = str(origin.parent)
                roots = [str(r) for r in data.get("install_roots") or [] if r]
                record["placement"] = _mcp_placement(origin, project_root, roots)
                version, source = _mcp_kit_version(origin, dists)
                record["kit_version"], record["kit_version_source"] = version, source
                record["editable_url"] = next(
                    (d.get("editable_url") for d in dists if d.get("editable_url")), None)
                if version is None:
                    record["verdict"] = "version_unknown"
                elif installed and any(v != version for v in installed):
                    record["verdict"] = "version_mismatch"
                else:
                    record["verdict"] = "in_sync"

        if not harnesses:
            # 띄우는 채널이 없으면 무엇도 발견이 아니다 — 판정만 남는다.
            record["measured_verdict"] = record["verdict"]
            record["verdict"] = "no_plugin_installed"
            continue

        who = (f"`{command}` → {record['resolved']}"
               + (f" (실행 {record['executable']})" if record["executable"]
                  and record["executable"] != record["resolved"] else ""))
        channels = ", ".join(harnesses)
        verdict = record["verdict"]
        if verdict == "probe_failed":
            findings.append(
                f"플러그인 MCP 해석기({who})를 띄웠지만 kit 을 확인하지 못했다 — "
                f"{record['error']}. 채널 {channels} 의 MCP 서버가 어떤 코드로 뜨는지 모른다")
        elif verdict == "not_importable":
            findings.append(
                f"플러그인 MCP 해석기({who})에 workflow_kit 이 없다 — 채널 {channels} 의 "
                f"MCP 서버가 뜨지 않는다 ({record['error']}). 그 해석기에 kit 을 설치한다 "
                "(docs/INSTALLATION_AND_USAGE.md §3)")
        elif verdict == "version_unknown":
            findings.append(
                f"플러그인 MCP 해석기({who})의 workflow_kit 버전을 확인할 수 없다 — "
                f"출처 {record['origin']}. 설치본 {', '.join(installed) or '(버전 없음)'} "
                "과 같은 코드라는 근거가 없다")
        elif verdict == "version_mismatch":
            findings.append(
                f"플러그인 MCP 해석기({who})가 workflow_kit {record['kit_version']} 을 "
                f"import 한다 — 설치본은 {', '.join(installed)} ({channels}). 사본이 최신이어도 "
                f"MCP 서버는 {record['kit_version']} 코드로 뜬다. 출처 {record['origin']}")
        if record["placement"] == "foreign_path":
            findings.append(
                f"플러그인 MCP 해석기({who})가 workflow_kit 을 프로젝트 밖·해석기 밖 경로에서 "
                f"해석한다 — {record['origin']}"
                + (f" (editable → {record['editable_url']})" if record["editable_url"] else "")
                + ". 그 체크아웃이 옮겨지거나 낡으면 MCP 서버도 따라간다 "
                "(2026-09-23 실측: 옛 worktree 를 가리키는 editable 1.2.0)")

    return {
        "command_source": command_source,
        "installed_versions": installed,
        "plugin_harnesses": harnesses,
        "interpreters": interpreters,
        "findings": findings,
        "measurement_note": (
            "MCP 호스트의 환경은 doctor 를 띄운 셸의 PATH 로 근사하고 PYTHONPATH 는 뺀다 "
            "(플러그인 .mcp.json 이 설정하지 않는다) — 하네스가 다른 PATH 로 서버를 "
            "띄우면 해석 결과가 다를 수 있다"
            + (" · 이 실행의 PYTHONPATH 는 무시됐다" if os.environ.get("PYTHONPATH") else "")
        ),
    }


# ---------------------------------------------------------------------------
# runtime_load — 지금 돌고 있는 호스트가 이 설치를 봤는가 (main-009)
# ---------------------------------------------------------------------------


def _parse_etime(raw: str) -> float | None:
    """``ps -o etime`` 의 ``[[dd-]hh:]mm:ss`` 를 초로.

    ``lstart`` 를 쓰지 않는 이유: 그쪽은 **로케일로 번역된** 요일·월 이름을 낸다
    (이 호스트 실측: ``2026년 8월 16일 일요일 22시 53분 10초``). 어느 로케일에서도
    같은 모양인 필드는 ``etime`` 뿐이라, 시작 시각을 직접 읽지 않고 지금에서 뺀다.
    """
    text = raw.strip()
    if not text:
        return None
    days = 0
    if "-" in text:
        head, _, text = text.partition("-")
        try:
            days = int(head)
        except ValueError:
            return None
    parts = text.split(":")
    if not 2 <= len(parts) <= 3:
        return None
    try:
        nums = [int(part) for part in parts]
    except ValueError:
        return None
    hours, minutes, seconds = ([0, *nums] if len(nums) == 2 else nums)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _running_processes() -> tuple[list[dict[str, Any]], str | None]:
    """``(프로세스 목록, 실패 사유)``. 실패하면 목록은 비고 사유가 남는다."""
    ps_path = shutil.which("ps")
    if ps_path is None:
        return [], "ps 실행 파일이 없다 — 이 플랫폼에서는 실행 중 호스트를 못 센다"
    try:
        completed = subprocess.run(  # noqa: S603
            [ps_path, "-Ao", "pid=,etime=,comm="],
            capture_output=True,
            text=True,
            timeout=15,
            check=False, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"ps 호출 실패: {type(exc).__name__}: {exc}"
    if completed.returncode != 0:
        return [], f"ps 가 rc {completed.returncode} 로 끝났다"

    found: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) < 3:
            continue
        pid_raw, etime_raw, command = fields
        elapsed = _parse_etime(etime_raw)
        if elapsed is None:
            continue
        try:
            pid = int(pid_raw)
        except ValueError:
            continue
        found.append({"pid": pid, "command": command.strip(), "elapsed_sec": elapsed})
    return found, None


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


def _declared_install_epoch(home: Path) -> tuple[float | None, str | None]:
    """claude-code 가 **스스로 말하는** 설치/갱신 시각. 없으면 ``(None, 사유)``."""
    path = home / ".claude" / "plugins" / "installed_plugins.json"
    if not path.is_file():
        return None, "installed_plugins.json 이 없다"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"installed_plugins.json 을 읽지 못했다: {type(exc).__name__}"
    stamps: list[float] = []
    for key, entries in (payload.get("plugins") or {}).items():
        if "standard-ai-workflow" not in key:
            continue
        for entry in entries if isinstance(entries, list) else []:
            for field in ("lastUpdated", "installedAt"):
                raw = entry.get(field) if isinstance(entry, dict) else None
                if not isinstance(raw, str) or not raw:
                    continue
                try:
                    stamps.append(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp())
                except ValueError:
                    continue
    if not stamps:
        return None, "installed_plugins.json 에 이 플러그인의 시각 기록이 없다"
    return max(stamps), None


def _tree_newest_mtime(root: Path) -> tuple[float | None, int]:
    """설치 사본 **트리 전체**에서 가장 최근 mtime 과 훑은 항목 수.

    TASK-2026-09-22-main-003. 이전에는 `root.stat().st_mtime` 하나였는데, 그러면
    **병합 복사로 갱신되는 채널에서 낡은 값을 낸다.**

    2026-09-22 실측 (v1.10.0 채널 재적용): antigravity 의 `agy plugin install` 은
    디렉터리를 갈아엎지 않는 병합 복사라(§7.0.2 표에 그렇게 적혀 있다) 최상위
    디렉터리 mtime 이 안 움직인다. 재설치 직후 내부 파일은 `09-22 03:01` 인데
    디렉터리는 `09-18 00:16` 그대로였고, 이 절은 그 값을 설치 시각으로 보고했다.
    결과: **09-18~09-22 사이에 시작한 호스트를 '최신' 으로 센다** — 그 프로세스는
    09-22 내용을 본 적이 없는데도 그렇다. codex·grok-build 는 디렉터리를 새로
    만들어 갱신됐으므로, 판정이 **채널의 설치 방식에 따라 조용히 갈렸다.**

    트리 최댓값도 여전히 폴백이다 — 선언 기록(`installed_plugins.json`)이 있는
    채널과 근거가 다르므로 호출자가 출처를 결과에 남긴다.
    """
    newest: float | None = None
    scanned = 0
    try:
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                stat = current.stat()
            except OSError:
                continue
            scanned += 1
            if newest is None or stat.st_mtime > newest:
                newest = stat.st_mtime
            if current.is_dir():
                try:
                    stack.extend(current.iterdir())
                except OSError:
                    continue
    except OSError:
        return None, scanned
    return newest, scanned


def _install_epoch(harness: str, root: Path, home: Path) -> tuple[float | None, str]:
    """설치 시각과 **그 값을 어디서 읽었는지**.

    폴백을 조용히 하지 않는다 — 무엇을 정본으로 봤는지 결과에 남기지 않으면
    통과도 실패도 근거가 못 된다.
    """
    if harness == "claude-code":
        declared, _why = _declared_install_epoch(home)
        if declared is not None:
            return declared, "installed_plugins.json"
    newest, scanned = _tree_newest_mtime(root)
    if newest is None:
        return None, "설치 사본을 읽지 못했다"
    return newest, (
        f"설치 사본 **트리**의 최신 mtime ({scanned}개 훑음 — "
        "선언 기록이 없는 채널의 폴백)"
    )


def _probe_runtime_load(
    home: Path,
    *,
    now: float | None = None,
    processes: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """**설치가 실행 중인 호스트에 실제로 로드됐는가** (2026-08-20, main-009).

    `content_drift` 가 "파일이 같은가" 를 재고 노출 여부를 미측정으로 선언했던
    자리 중 **한 칸을 측정으로 옮긴다**. 실측된 사례는 이렇다: 플러그인이 in-sync
    이고 `claude plugin details` 도 `Skills (4)` 로 셌는데 세션에서 부르면
    `Unknown skill` 이었다. 원인은 충돌도 파손도 아니라 **시간**이었다 — 호스트
    프로세스가 설치보다 35시간 먼저 시작했고, 플러그인은 프로세스 시작 때 로드된다.

    이것이 조용한 이유는 **단위 착시**다. 대화를 새로 열면(`/clear`) "새 세션" 이
    되지만 프로세스는 그대로다. 그래서 이 절은 세션이 아니라 **프로세스**를 잰다.
    """
    now_epoch = time.time() if now is None else now
    if processes is None:
        listed, list_error = _running_processes()
    else:
        listed, list_error = list(processes), None

    channels: list[dict[str, Any]] = []
    findings: list[str] = []
    skipped_superseded = 0
    for entry in PLUGIN_INSTALL_CACHES:
        commands = HARNESS_CLI_COMMANDS.get(entry.harness, ())
        for root, active, _active_source in _resolve_install_roots(entry, home):
            if not active:
                # 옛 버전 디렉터리마다 같은 발견을 복제하지 않는다. 설치 시각은
                # 플러그인 단위로 선언되므로 잔재까지 돌면 **글자까지 같은**
                # 발견이 사본 개수만큼 나온다 (2026-08-20 실측).
                skipped_superseded += 1
                continue
            epoch, source = _install_epoch(entry.harness, root, home)
            stale: list[dict[str, Any]] = []
            fresh: list[dict[str, Any]] = []
            for proc in listed:
                if Path(str(proc.get("command", ""))).name not in commands:
                    continue
                started = now_epoch - float(proc.get("elapsed_sec") or 0)
                record = {
                    "pid": proc.get("pid"),
                    "command": proc.get("command"),
                    "started_at": _iso(started),
                }
                (stale if epoch is not None and started < epoch else fresh).append(record)
            channels.append(
                {
                    "harness": entry.harness,
                    "path": str(root),
                    "installed_at": _iso(epoch),
                    "install_time_source": source,
                    "stale_hosts": stale,
                    "current_hosts": fresh,
                }
            )
            if stale:
                # 프로세스마다 같은 문장을 내지 않는다 — 사유는 채널당 하나이고
                # 다른 것은 pid 뿐이다.
                who = ", ".join(f"pid {proc['pid']}({proc['started_at']})" for proc in stale)
                findings.append(
                    f"{entry.harness} 호스트 {len(stale)}개가 설치({_iso(epoch)})보다 먼저 "
                    f"시작했다 — {who}. 플러그인은 **프로세스 시작 때** 로드되므로 CLI 를 "
                    "재시작하기 전까지 그 프로세스에는 스킬이 노출되지 않는다. 대화를 새로 "
                    "여는 것(`/clear`)으로는 부족하다 "
                    "(2026-08-20 실측, docs/INSTALLATION_AND_USAGE.md §7.0.1)"
                )

    return {
        "now": _iso(now_epoch),
        "process_error": list_error,
        "hosts_seen": sum(len(c["stale_hosts"]) + len(c["current_hosts"]) for c in channels),
        "superseded_skipped": skipped_superseded,
        "channels": channels,
        "stale": [c["harness"] for c in channels if c["stale_hosts"]],
        "findings": findings,
        "measurement_note": (
            "실행 중 호스트가 0개인 것은 통과가 아니라 **해당 없음**이다 — "
            "낡을 프로세스가 없다는 뜻일 뿐이다"
        ),
        "not_applicable": {
            "pi-dev": "경로 참조라 사본이 없다 — 설치 시각을 잴 자리가 없다",
        },
        "declared_unmeasured": [
            "프로세스 식별은 `ps` 의 `comm` 이름에 의존한다 — 런처가 다른 이름으로 "
            "뜨면(예: `node`) 이 절은 그 호스트를 세지 못한다",
            "재시작이 최신인 호스트라도 하네스가 스킬을 **노출하는지**까지는 "
            "이 절이 재지 않는다 — 마지막 한 칸은 실제 호출로만 재진다",
        ]
        + ([f"프로세스 목록을 얻지 못했다: {list_error}"] if list_error else []),
    }


# ---------------------------------------------------------------------------
# plugin_enabled — 설치는 됐는데 **꺼져 있는가** (2026-09-28, main-017)
# ---------------------------------------------------------------------------


#: claude-code 가 `enabledPlugins` 를 읽는 설정 파일과 우선순위 (좁은 것이 이긴다).
#: 프로젝트 쪽 둘은 project_root 기준, 사용자 쪽은 home 기준이다.
_CLAUDE_ENABLED_SETTINGS: tuple[tuple[str, str], ...] = (
    ("project-local", ".claude/settings.local.json"),
    ("project", ".claude/settings.json"),
    ("user", ".claude/settings.json"),
)


def _claude_plugin_keys(home: Path) -> tuple[list[dict[str, Any]], str | None]:
    """설치 기록이 말하는 ``<plugin>@<marketplace>`` 키와 설치 scope."""
    path = home / ".claude" / "plugins" / "installed_plugins.json"
    if not path.is_file():
        return [], "installed_plugins.json 이 없다"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], f"installed_plugins.json 을 읽지 못했다: {type(exc).__name__}"
    keys: list[dict[str, Any]] = []
    for key, entries in (payload.get("plugins") or {}).items():
        if "standard-ai-workflow" not in key:
            continue
        scopes = sorted(
            {str(item.get("scope")) for item in (entries if isinstance(entries, list) else [])
             if isinstance(item, dict) and item.get("scope")}
        )
        keys.append({"key": key, "install_scopes": scopes})
    if not keys:
        return [], "installed_plugins.json 에 이 플러그인의 기록이 없다"
    return keys, None


def _read_enabled_plugins(path: Path) -> tuple[dict[str, Any] | None, bool, str | None]:
    """``(enabledPlugins 매핑 | None, 키가 있었는가, 못 읽은 사유)``.

    파일 부재는 사유가 아니라 ``(None, False, None)`` 이다. 키 부재와 빈 매핑을
    구분해 돌려준다 — 부재는 선언이 지워진 상태이고, 이 절이 잡으려는 것이 그것이다.
    """
    if not path.is_file():
        return None, False, None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, False, f"{type(exc).__name__}"
    if not isinstance(payload, dict) or "enabledPlugins" not in payload:
        return {}, False, None
    mapping = payload.get("enabledPlugins")
    return (mapping if isinstance(mapping, dict) else {}), True, None


def _codex_plugin_enabled(home: Path) -> tuple[list[dict[str, Any]], str | None]:
    """codex 의 활성 선언 — `~/.codex/config.toml` 의 ``[plugins."<plugin>@<market>"]``
    블록 안 ``enabled = true|false`` (2026-09-28 이 호스트 실측, main-018).

    codex 에는 enable/disable 명령이 없다 (`codex plugin --help` = add · list ·
    marketplace · remove). 선언은 파일에만 있고, `codex plugin list` 의
    `installed, enabled` 가 그 값을 되읽는다. 블록은 있는데 ``enabled`` 줄이
    없으면 부재(None)로 적는다 — 기본값을 추측하지 않는다.
    """
    path = home / ".codex" / "config.toml"
    if not path.is_file():
        return [], "config.toml 이 없다"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"config.toml 을 읽지 못했다: {type(exc).__name__}"
    records: list[dict[str, Any]] = []
    for m in re.finditer(
        r'^\[plugins\."([^"]*standard-ai-workflow[^"]*)"\](.*?)(?=^\[|\Z)',
        text, re.MULTILINE | re.DOTALL,
    ):
        flag = re.search(r"^\s*enabled\s*=\s*(true|false)\b", m.group(2), re.MULTILINE)
        records.append({
            "harness": "codex",
            "key": m.group(1),
            "enabled": (flag.group(1) == "true") if flag else None,
            "decided_by": "~/.codex/config.toml" if flag else None,
            "basis": "declared",
        })
    if not records:
        return [], "config.toml 에 이 플러그인의 [plugins] 블록이 없다"
    return records, None


def _grok_plugin_enabled(home: Path) -> tuple[list[dict[str, Any]], str | None]:
    """grok-build 의 활성 선언 — `~/.grok/config.toml` ``[plugins]`` 의
    ``enabled = [...]`` / ``disabled = [...]`` 두 목록 (2026-09-28 실측, main-018:
    `grok plugin disable <이름>` 이 enabled 에서 빼고 disabled 에 넣는다, enable 은
    반대). 이름은 설치 기록(`registry.json` 의 ``repos[].plugins``)에서 온다 —
    디렉터리 이름(`plugin-<hash>`)은 하네스의 것이라 쓰지 않는다.

    양쪽 목록 어디에도 없으면 ``enabled=None, basis="default"`` — **기본 로드**다
    (2026-09-28 실측, main-019). ``enabled`` 줄을 지운 상태 · ``enabled = []`` 에서
    `grok inspect --json` 의 스킬 4 · MCP 1 이 enabled 와 같았고, 실제 `grok -p`
    세션의 프롬프트가 enabled 와 **바이트 동일**(19420 토큰 전량 캐시 적중)이었다.
    disabled 에서만 스킬·MCP 가 빠졌다(18927 토큰). 그래서 부재는 발견이 아니다 —
    끄는 선언은 disabled 목록 하나다. `inspect` 의 ``plugins[].enabled`` 는 disabled
    에서도 true 라 판정에 쓰지 않는다.
    """
    reg = home / ".grok" / "installed-plugins" / "registry.json"
    if not reg.is_file():
        return [], "registry.json 이 없다"
    try:
        payload = json.loads(reg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], f"registry.json 을 읽지 못했다: {type(exc).__name__}"
    names: list[str] = []
    for repo in (payload.get("repos") or {}).values():
        if not isinstance(repo, dict):
            continue
        for name in (repo.get("plugins") or {}):
            if "standard-ai-workflow" in str(name) and str(name) not in names:
                names.append(str(name))
    if not names:
        return [], "registry.json 에 이 플러그인의 기록이 없다"
    cfg = home / ".grok" / "config.toml"
    enabled_list: list[str] = []
    disabled_list: list[str] = []
    cfg_error: str | None = None
    if cfg.is_file():
        try:
            text = cfg.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            text, cfg_error = "", f"config.toml 을 읽지 못했다: {type(exc).__name__}"
        block = re.search(r"^\[plugins\](.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
        if block:
            def _names(field: str) -> list[str]:
                arr = re.search(rf"^\s*{field}\s*=\s*\[(.*?)\]", block.group(1),
                                re.MULTILINE | re.DOTALL)
                return re.findall(r'"([^"]+)"', arr.group(1)) if arr else []
            enabled_list, disabled_list = _names("enabled"), _names("disabled")
    else:
        cfg_error = "config.toml 이 없다"
    records: list[dict[str, Any]] = []
    for name in names:
        enabled: bool | None = None
        if name in disabled_list:
            enabled = False
        elif name in enabled_list:
            enabled = True
        records.append({
            "harness": "grok-build",
            "key": name,
            "enabled": enabled,
            "decided_by": "~/.grok/config.toml" if enabled is not None else None,
            "basis": "declared" if enabled is not None else "default",
        })
    return records, cfg_error


def _antigravity_plugin_enabled(home: Path) -> tuple[list[dict[str, Any]], str | None]:
    """antigravity 의 활성 선언 — `~/.gemini/config/config.json` 의
    ``plugins.<이름>.enabled`` (2026-09-28 이 호스트 실측, main-018).

    사본은 무버전 디렉터리(`~/.gemini/config/plugins/<이름>/`)이고, 하네스 문서는
    그 자리를 **자동 발견 루트**(Global Discovery)로 둔다. 그래서 `config.json`
    의 항목 부재는 결함이 아니라 발견 로드의 정상 상태다 — 실측에서 IDE 가
    관리하는 플러그인 5개만 항목이 있었고 우리 것은 없었다. 명시 ``false`` 만
    꺼진 것으로 적는다. `agy plugin enable|disable` 은 이 파일을 쓰지 않는다
    (실측: 두 명령 다 rc 0 · 무출력 · 파일 변화 없음) — 되살리는 자리는 IDE 의
    플러그인 패널 또는 이 파일이다.

    실행 실측 (2026-09-28 Linux, agy 1.0.16, main-019): 첫 `agy -p` 가 마이그레이션
    ``PLUGIN_ENABLEMENT`` 로 발견된 플러그인에 ``enabled: true`` 를 **써 넣는다** —
    그래서 이 버전 이후엔 항목이 있는 것이 보통이다. 세 상태를 `--log-file` 의 MCP
    로드 줄로 쟀다: true · 부재 → 로드, false → 미로드. false 는 **이름 단위**라
    워크스페이스 `plugins.json` 으로 등록한 같은 이름의 사본까지 끈다. 반대로
    `plugins.json` 의 ``exclude`` / ``include_only`` 는 **자기 ``entries`` 안에서만**
    거른다 — 워크스페이스·전역 어느 `plugins.json` 으로도 자동 발견 루트의 이
    설치본은 꺼지지 않았다 (이름 바꾼 사본으로 entry 로드 · exclude 제외를 양성 대조).
    그래서 이 절은 `plugins.json` 을 읽지 않는다.
    """
    entry = next(e for e in PLUGIN_INSTALL_CACHES if e.harness == "antigravity")
    copy_dir = home / entry.glob
    if not copy_dir.is_dir():
        return [], "설치 사본이 없다"
    name = copy_dir.name
    path = home / ".gemini" / "config" / "config.json"
    enabled: bool | None = None
    error: str | None = None
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            payload, error = {}, f"config.json 을 읽지 못했다: {type(exc).__name__}"
        item = ((payload.get("plugins") or {}) if isinstance(payload, dict) else {}).get(name)
        if isinstance(item, dict) and isinstance(item.get("enabled"), bool):
            enabled = item["enabled"]
    return [{
        "harness": "antigravity",
        "key": name,
        "enabled": enabled,
        "decided_by": "~/.gemini/config/config.json" if enabled is not None else None,
        "basis": "declared" if enabled is not None else "discovery",
    }], error


def _minimax_plugin_enabled(home: Path) -> tuple[list[dict[str, Any]], str | None]:
    """minimax-code 의 활성 선언 — `~/.minimax/v2/sqlite/runtime-state.sqlite` 의
    ``local_runtime_plugin_local_disabled`` 테이블 (2026-10-19 실측, mcode 0.6.2).

    MiniMax Code 의 ``local`` 마켓플레이스는 **디렉터리 스캔**이라 "설치 기록"
    파일이 없다 — 설치를 말하는 것은 그 디렉터리가 존재한다는 사실뿐이다. 그리고
    MiniMax Code 에는 켜고 끄는 명령이 **있다** (``mcode plugin enable|disable``).
    claude-code 처럼 "선언이 지워져서 꺼진" 형태가 아니라, 명령이 상태를 직접
    기록한다. 그 기록이 사는 곳이 이 **SQLite** 다 — 로컬 런타임이 함께 쓰는 DB 라
    JSON 설정 파일이 아니다 (2026-10-19 실측: disable → 행 1개 → enable → 행 0개).

    표의 ``canonical_root`` 은 플러그인 디렉터리의 **절대 경로**다
    (``/Users/<user>/.minimax/plugins/standard-ai-workflow``). 행이 있으면 꺼져 있고
    없으면 켜져 있다 — 끄는 선언이 하나뿐인 형태라 부재가 "꺼짐" 을 대신하지
    않는다 (grok-build 의 disabled 목록과 같은 규칙).

    DB 는 **읽기 전용**으로 연다 (``mode=ro``) — doctor 는 report-only 라 사용자의
    런타임 상태를 고치지 않는다. 못 읽으면 "모름" 을 보고하고 통과로 세지 않는다.
    """
    entry = next((e for e in PLUGIN_INSTALL_CACHES if e.harness == "minimax-code"), None)
    if entry is None:
        return [], "분배 레지스트리에 minimax-code 채널이 없다"
    copy_dir = home / entry.glob
    if not copy_dir.is_dir():
        return [], "설치 사본이 없다"
    db = home / ".minimax" / "v2" / "sqlite" / "runtime-state.sqlite"
    if not db.is_file():
        return [], "runtime-state.sqlite 이 없다 — MiniMax 로컬 런타임이 이 경로에 DB 를 두지 않는다"
    try:
        # 경로를 **URL-quote** 한다 — 홈에 `?`/`#` 가 있으면 쿼리 문자열로 오인돼
        # `mode=ro` 가 잘리고 SQLite 가 **쓰기 모드**로 열린다(그리고 잘린 경로에
        # 새 파일을 만든다). doctor 는 report-only 라 이게 깨지면 안 된다
        # (2026-10-19 verifier 실측: `?` 포함 홈에서 0바이트 파일이 생김).
        con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT canonical_root FROM local_runtime_plugin_local_disabled"
            ).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        return [], f"runtime-state.sqlite 을 읽지 못했다: {type(exc).__name__}"
    # 기록된 경로와 비교 기준은 **같은 형태**로 맞춘다 — DB 는 정규화된 절대 경로를
    # 담고, 여기서는 home 기준 상대 경로를 조립한다. macOS 의 `/var` → `/private/var`
    # 처럼 심볼릭 링크가 걸린 홈에서는 문자열이 어긋난다.
    def _norm(value: str) -> str:
        try:
            return os.path.realpath(value)
        except OSError:
            return value

    target = _norm(str(copy_dir))
    disabled = { _norm(str(row[0])) for row in rows if row and row[0] }
    return [{
        "harness": "minimax-code",
        "key": f"{copy_dir.name}@local",
        "enabled": target not in disabled,
        "decided_by": "~/.minimax/v2/sqlite/runtime-state.sqlite 의 "
                      "local_runtime_plugin_local_disabled",
        "basis": "declared",
    }], None


#: 채널별 되살리는 명령 — 발견 문장에 그대로 실린다. codex 에는 enable 명령이 없다.
_PLUGIN_ENABLE_REMEDY: dict[str, str] = {
    "claude-code": "`claude plugin enable {key}`",
    "codex": "`~/.codex/config.toml` 의 `[plugins.\"{key}\"]` 블록에 `enabled = true` "
             "(codex 에는 enable 명령이 없다 — `codex plugin add {key}` 도 블록을 다시 쓴다)",
    "grok-build": "`grok plugin enable {key}`",
    "antigravity": "Antigravity 의 플러그인 패널에서 켜거나 `~/.gemini/config/config.json` 의 "
                   "`plugins.{key}.enabled` 를 true 로 (`agy plugin enable` 은 이 파일을 쓰지 않는다 — 실측)",
    "minimax-code": "`mcode plugin enable {key}`",
}

#: 채널별 활성 판정의 **실측일** — 발견 문장이 인용하는 날짜다. 기본값은 4채널의
#: 실측일(2026-09-28)이고, minimax-code 는 표 구조를 처음 실측한 날(2026-10-19).
#: 날짜를 채널마다 다르게 쓰는 이유: "몇 개 채널을 봤다" 가 아니라 "이 채널의
#: 판정 근거를 언제 실측했는가" 를 독자가 알 수 있어야 한다.
_PLUGIN_ENABLE_MEASURED_ON: dict[str, str] = {
    "minimax-code": "2026-10-19",
}


def _plugin_enable_measured_on(harness: str) -> str:
    return _PLUGIN_ENABLE_MEASURED_ON.get(harness, "2026-09-28")


def _probe_plugin_enabled(
    home: Path, project_root: Path, content_drift: dict[str, Any]
) -> dict[str, Any]:
    """**설치본이 있는데 하네스가 그것을 켜 두었는가** (2026-09-28 실측, main-017 → main-018).

    95차 세션 시작(macOS)에 `/workflow-*` 스킬이 없었다. 사본은 정본과 in-sync 였고
    `installed_plugins.json` 도 1.13.0 을 가리켰는데, `claude plugin list` 는
    `✘ disabled` 였다 — `~/.claude/settings.json` 에 `enabledPlugins` 키 자체가
    없었다 (`plugin update` 직후로 추정). `content_drift` · `runtime_load` 는
    파일과 프로세스를 재므로 이 상태를 green 으로 보고했다. **설치와 활성은
    다른 축이다** — 설치 기록은 사본이 *어디* 있는지, 이 키는 그것을 *읽을지*
    말한다. 재지 않은 축을 통과로 두는 것이 §0 의 *모름 ≠ 안전* 이다.

    키 **부재**와 명시 **false** 를 구분해 적는다. 부재는 도구가 선언을 지운
    것(외부 도구 재작성, 갱신)이고 false 는 사람이 끈 것이라 처방이 다르다.

    96차(main-018)에 codex · grok-build · antigravity 를 같은 절에 더했다. 선언
    자리는 채널마다 다르다 — codex 는 `config.toml` 블록의 `enabled`, grok 은
    `[plugins]` 의 enabled/disabled 두 목록, antigravity 는 `config.json` 의
    `plugins.<이름>.enabled` 이되 **부재가 정상**(자동 발견 루트)이다. 각 리더의
    docstring 이 실측 근거를 든다.
    """
    active_harnesses = {
        c["harness"] for c in (content_drift.get("caches") or []) if c.get("active")
    }
    keys, keys_error = _claude_plugin_keys(home)
    sources: list[dict[str, Any]] = []
    for scope, rel in _CLAUDE_ENABLED_SETTINGS:
        path = (home if scope == "user" else project_root) / rel
        mapping, has_key, error = _read_enabled_plugins(path)
        sources.append(
            {
                "scope": scope,
                "path": (Path("~") / rel).as_posix() if scope == "user" else rel,
                "exists": path.is_file(),
                "has_enabled_plugins": has_key,
                "mapping": mapping,
                "read_error": error,
            }
        )

    plugins: list[dict[str, Any]] = []
    findings: list[str] = []
    for item in keys:
        key = item["key"]
        enabled: bool | None = None
        decided_by: str | None = None
        for src in sources:
            mapping = src.get("mapping")
            if isinstance(mapping, dict) and key in mapping:
                enabled = bool(mapping[key])
                decided_by = src["path"]
                break
        plugins.append({
            "harness": "claude-code",
            "key": key,
            "install_scopes": item["install_scopes"],
            "enabled": enabled,
            "decided_by": decided_by,
            "basis": "declared",
        })

    # 읽기 실패는 **사본이 있는 채널**에서만 뜻이 있다 — 안 깔린 채널의 "파일이 없다" 는
    # 미측정이 아니라 해당 없음이고, content_drift 의 `no_copy` 가 그것을 말한다.
    read_errors: dict[str, str] = {}
    if keys_error and "claude-code" in active_harnesses:
        read_errors["claude-code"] = keys_error
    for harness, reader in (
        ("codex", _codex_plugin_enabled),
        ("grok-build", _grok_plugin_enabled),
        ("antigravity", _antigravity_plugin_enabled),
        ("minimax-code", _minimax_plugin_enabled),
    ):
        records, error = reader(home)
        plugins.extend(records)
        if error and harness in active_harnesses:
            read_errors[harness] = error

    looked = ", ".join(f"`{s['path']}`" for s in sources if s["exists"])
    disabled: list[str] = []
    for rec in plugins:
        harness, key = rec["harness"], rec["key"]
        if harness not in active_harnesses:
            # 사본이 없으면 켜고 말고가 없다 — content_drift 의 `no_copy` 가 그 사실을 말한다.
            continue
        if rec["enabled"] is True:
            continue
        if rec["enabled"] is None and rec.get("basis") in ("discovery", "default"):
            # antigravity: 항목 부재 = 자동 발견 로드. grok: 양쪽 목록 부재 = 기본 로드.
            # 둘 다 실행 실측(main-018 · main-019) — 발견이 아니다.
            continue
        disabled.append(f"{harness}:{key}")
        remedy = _PLUGIN_ENABLE_REMEDY[harness].format(key=key)
        measured_on = _plugin_enable_measured_on(harness)
        if rec["enabled"] is False:
            findings.append(
                f"{harness} 플러그인 `{key}` 가 **명시적으로 꺼져 있다** "
                f"(`{rec['decided_by']}` 의 활성 선언 = false). 설치본은 있으나 하네스가 "
                "읽지 않으므로 스킬·MCP 가 노출되지 않는다 — 의도가 아니면 "
                f"{remedy} ({measured_on} 실측, docs/RELEASE.md §2.8)"
            )
        elif harness == "claude-code":
            findings.append(
                f"claude-code 플러그인 `{key}` 의 **enabledPlugins 선언이 없다** "
                f"(읽은 설정: {looked or '없음'}). 설치본은 있으나 `claude plugin list` 가 "
                "disabled 로 보이는 상태다 — 갱신·외부 도구 재작성이 선언을 지운 경우로, "
                f"{remedy} 가 되살린다 ({measured_on} 실측, docs/RELEASE.md §2.8)"
            )
        else:
            findings.append(
                f"{harness} 플러그인 `{key}` 의 **활성 선언이 없다** (설치 명령이 적어 두는 "
                "선언이 사라진 상태 — 하네스가 이 사본을 읽는다는 근거가 없다). "
                f"{remedy} 가 되살린다 ({measured_on} 실측, docs/RELEASE.md §2.8)"
            )

    return {
        "plugins": plugins,
        "settings_read": [
            {k: v for k, v in s.items() if k != "mapping"} for s in sources
        ],
        "keys_error": keys_error,
        "read_errors": read_errors,
        "disabled": disabled,
        "findings": findings,
        "measurement_note": (
            "설치 기록은 사본이 *어디* 있는지, 활성 선언은 그것을 *읽을지* 말한다 — "
            "둘은 다른 축이라 하나가 green 이어도 다른 하나를 대신하지 못한다. 선언 자리: "
            "claude-code `enabledPlugins` · codex `[plugins.\"…\"] enabled` · grok-build "
            "`[plugins] disabled`(양쪽 목록 부재 = 기본 로드) · antigravity "
            "`config.json plugins.<이름>.enabled`(부재 = 자동 발견; 워크스페이스 `plugins.json` "
            "의 exclude 는 자기 entries 만 걸러 이 설치본을 끄지 못한다) · minimax-code "
            "`runtime-state.sqlite` 의 `local_runtime_plugin_local_disabled`(행 = 꺼짐; "
            "MiniMax 는 `mcode plugin enable|disable` 가 상태를 직접 기록한다)"
        ),
        "not_applicable": {
            "pi-dev": "경로 참조라 켜고 끄는 선언이 없다",
        },
        "declared_unmeasured": [
            "antigravity IDE 패널의 토글이 어디에 쓰이는지는 미실측이다 (CLI `agy` 로만 쟀다) — "
            "이 절은 `config.json` 의 명시 false 만 잰다",
            "grok-build 가 disabled 일 때 `grok inspect` 는 플러그인 hooks 를 여전히 나열한다 — "
            "실제 세션에서 그 hook 이 실행되는지는 미실측이다",
        ]
        + [f"{h}: 선언을 읽지 못했다: {e}" for h, e in read_errors.items()],
    }

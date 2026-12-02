"""Kit provenance, interpreter, and environment probes for deploy_doctor."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workflow_kit.common.kit_invocation import HOOK_INTERPRETERS, KIT_MODULE
from workflow_kit.deploy_doctor_content import _sha256


def _pip_absence_verdict(prefix: Path, executable: str) -> tuple[str, str | None]:
    """venv 에 pip 이 없을 때의 판정 — (판정 라벨, finding 문구 또는 None).

    잰 단위가 틀리면 처방이 헛돈다 (2026-08-24 실측, main-009): 이 탐침은 pip 을
    **자기 인터프리터**에서 import 하는데, `wk` 가 `uv tool install` 로 깔려
    있으면 그 인터프리터는 개발 `.venv` 가 아니라 wk 의 도구 venv 다. uv tool
    venv 는 설계상 pip 없이 돌고 루트의 `uv-receipt.toml` 로 자신을 선언한다 —
    그 부재는 결함이 아니므로 finding 을 내지 않는다 (추측이 아니라 선언을
    읽는다). 판정 라벨은 payload 에 남아, 안 낸 이유가 조용히 사라지지 않는다.

    finding 을 낼 때는 잰 인터프리터를 명시한다 — 독자가 ensurepip 을 엉뚱한
    venv 에 적용하지 않도록 (실측: 처방이 pip 이 이미 있는 저장소 `.venv` 를
    향해 헛돌았다).
    """
    if (prefix / "uv-receipt.toml").exists():
        return ("by_design_uv_tool", None)
    return (
        "defect",
        f"venv 에 pip 이 없다 (잰 인터프리터: {executable}) — "
        "`python3 -m ensurepip --upgrade` 한 번으로 채운다",
    )


def _is_under(path: Path, root: Path) -> bool:
    """``path`` 가 ``root`` 아래인가 — resolve 실패는 False 로 둔다."""
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def _kit_resolution_verdict(
    origin: Path | None,
    project_root: Path,
    executable: str,
) -> tuple[str, str | None]:
    """실행 인터프리터가 ``workflow_kit`` 을 어디서 해석했는가 — (판정 라벨, finding).

    '탐침은 잰 단위가 맞아야 한다'의 **4번째 단위 = 해석되는 패키지의 출처**
    (TASK-2026-08-25-main-019). 2026-08-25 실측: PATH 의 전역 도구가 .pth 로
    *다른 체크아웃*의 workflow_kit(v1.1.8-beta)을 해석했고, 성공 코드를 내며
    그 사본의 산출물(legacy 라벨 task 4건 + 백슬래시 state.json)을 이 저장소에
    썼다 — 원복·재등록으로 수습했다. 도구가 조용히 남의 코드를 돌리는 상태는
    운영자에게 **두 경로를 명시해** 도달해야 한다.

    판정:
    - ``project_checkout``: project root 아래 (source checkout / editable 자기
      저장소) — by design.
    - ``interpreter_site_packages``: 실행 인터프리터의 prefix 아래 (wheel /
      uv tool 설치) — by design.
    - ``not_importable``: workflow_kit 자체가 안 잡힘 — ``modules`` 절이 이미
      부재를 말하므로 여기서 finding 을 중복하지 않는다.
    - ``foreign_path``: 둘 다 아님 — **project root 밖의 다른 체크아웃**이
      실행되고 있다. finding 에 잰 인터프리터·해석 출처·project root 를 전부
      명시한다 (처방이 엉뚱한 곳으로 가지 않게, main-009 와 같은 원칙).
    """
    if origin is None:
        return ("not_importable", None)
    if _is_under(origin, project_root):
        return ("project_checkout", None)
    for prefix in {sys.prefix, getattr(sys, "base_prefix", sys.prefix)}:
        if _is_under(origin, Path(prefix)):
            return ("interpreter_site_packages", None)
    return (
        "foreign_path",
        "실행 인터프리터가 workflow_kit 을 project root 밖의 다른 경로에서 해석한다 — "
        f"잰 인터프리터: {executable} · 해석 출처: {origin} · project root: "
        f"{project_root}. 이 상태로 도구를 돌리면 이 저장소가 아니라 그 사본의 "
        "코드가 실행된다 (2026-08-25 실측: 다른 체크아웃 v1.1.8-beta 산출물 오염)",
    )


REPO_SOURCE_RELPATH: tuple[str, ...] = ("workflow-source", "workflow_kit")


def _package_py_digest(root: Path) -> tuple[str, dict[str, str]]:
    """패키지 트리의 ``.py`` 내용 해시 — (트리 해시, {상대 경로: 파일 해시}).

    ``.py`` **만** 센다. 나머지는 채널마다 담기는 것이 달라 내용 차이가 아니라
    포장 차이가 발견으로 새어 나온다 — wheel 은 ``package-data`` 로 고른 자산만
    담고, ``tools/.score_history.jsonl`` 같은 런타임 산출물은 소스 트리에만 있다.
    이 절이 답하려는 질문은 '어느 코드가 도는가' 이므로 실행되는 코드가 단위다.
    """
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        files[path.relative_to(root).as_posix()] = _sha256(body)
    tree = _sha256("\n".join(f"{rel}:{digest}" for rel, digest in sorted(files.items())))
    return tree, files


def _pyproject_version(pyproject: Path) -> str | None:
    """``[project] version`` 한 줄. 못 읽으면 ``None``."""
    try:
        text = pyproject.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else None


def _repo_source_version(package_root: Path) -> str | None:
    """저장소 소스가 스스로 말하는 버전 — ``workflow-source/pyproject.toml``.

    돌고 있는 패키지의 :func:`current_kit_version` 을 쓰면 안 된다. 그 함수는
    **자기 사본**의 버전을 돌려주므로, 비교의 양변이 같은 값으로 붕괴해 이 절이
    영구히 통과한다 (v1.7.1 에 닫은 '존재가 정합으로 읽히는 자리' 와 같은 모양).
    """
    return _pyproject_version(package_root.parent / "pyproject.toml")


def _running_kit_version(package_root: Path) -> tuple[str | None, str]:
    """**돌고 있는 사본**이 스스로 말하는 버전 + 그 출처 라벨.

    :func:`plugin_payload.current_kit_version` 을 그대로 쓰면 잰 단위가 어긋난다.
    그 함수의 2단계 폴백(`importlib.metadata`)은 *사본* 이 아니라 **인터프리터에
    설치된 배포본**을 읽으므로, 사본 옆에 버전 선언이 없으면 무관한 dist 의 값이
    사본의 버전으로 둔갑한다 — 2026-08-31 실측: `/tmp` 사본(내용은 1.7.0 파생)이
    이 호스트의 낡은 editable 메타데이터를 물어 **1.2.0** 으로 보고됐다.

    그래서 순서를 사본에 고정한다: (1) 사본 옆 ``pyproject.toml``, (2) **그 자리에
    설치된** 배포본의 메타데이터, (3) 모름. 모름은 같음으로 세지 않는다.
    """
    from_file = _pyproject_version(package_root.parent / "pyproject.toml")
    if from_file:
        return from_file, "pyproject.toml (사본 옆)"
    try:
        from importlib.metadata import distributions  # noqa: PLC0415

        parent = package_root.parent.resolve()
        for dist in distributions():
            try:
                located = Path(str(dist.locate_file(""))).resolve()
            except (OSError, ValueError):
                continue
            if located != parent:
                continue
            name = dist.metadata["Name"] if "Name" in dist.metadata else ""
            if (name or "").replace("-", "_") != "standard_ai_workflow":
                continue
            if dist.version:
                return dist.version, "installed metadata (같은 자리의 배포본)"
    except Exception:  # noqa: BLE001
        pass
    return None, "모름 — 사본 옆에 버전 선언이 없다"


def _probe_kit_provenance(project_root: Path, origin: Path | None) -> dict[str, Any]:
    """돌고 있는 kit 사본이 **저장소 소스와 같은 내용인가** — 탐침의 자기 측정.

    doctor 는 배포된 페이로드에 대해서는 '버전은 같은데 내용만 낡음' 을 해시로
    잡으면서(`content_drift`), **자기 자신**에게는 그 규율을 쓰지 않았다. 그래서
    2026-08-31 실측에서 전역 ``wk`` (릴리스 v1.7.0 휠) 가 저장소 소스(같은 1.7.0
    자칭, 35a7a859 이후 미발행)와 갈라진 채로 돌면서, **지원 종료된 gemini-cli 를
    '막힘' 으로 · 신설 antigravity 를 부재로** 보고했다. 두 오답 모두 출력에
    단서가 없었고 ``kit version : 1.7.0 (running package)`` 한 줄뿐이었다.

    버전 문자열이 같다는 것은 사본이 최신이라는 증거가 아니다. cross-host
    federation 이 깨지는 지점도 정확히 여기다 — 호스트마다 '같은 1.7.0' 이 다른
    내용일 수 있다 (TASK-2026-08-31-main-002).

    판정:
    - ``no_repo_source``: 이 프로젝트에 kit 소스가 없다 — 비교 대상이 없으므로
      **측정 안 됨**이다. 소비자 프로젝트의 정상 상태라 finding 은 아니지만,
      침묵이 아니라 라벨로 남긴다.
    - ``running_is_repo_source``: 도는 사본이 곧 저장소 소스다 (by design).
    - ``in_sync``: 다른 사본인데 ``.py`` 내용이 전부 일치한다.
    - ``version_mismatch``: 버전 문자열부터 다르다.
    - ``content_drift_same_version``: **버전은 같은데 내용이 다르다** — 이 task 가
      닫으려는 침묵.
    """
    repo_package = project_root.joinpath(*REPO_SOURCE_RELPATH)
    running = origin.parent if origin is not None and origin.is_file() else origin
    findings: list[str] = []
    record: dict[str, Any] = {
        "running_origin": str(running) if running else None,
        "repo_source": str(repo_package) if repo_package.is_dir() else None,
        "running_version": None,
        "running_version_source": None,
        "repo_version": None,
        "differing_files": [],
        "differing_count": 0,
        "findings": findings,
    }

    if running is None or not running.is_dir():
        record["verdict"] = "not_importable"
        return record
    if not repo_package.is_dir():
        record["verdict"] = "no_repo_source"
        return record

    running_version, version_source = _running_kit_version(running)
    record["running_version"] = running_version
    record["running_version_source"] = version_source
    record["repo_version"] = _repo_source_version(repo_package)

    if running.resolve() == repo_package.resolve():
        record["verdict"] = "running_is_repo_source"
        return record

    running_tree, running_files = _package_py_digest(running)
    repo_tree, repo_files = _package_py_digest(repo_package)
    differing = sorted(
        rel
        for rel in set(running_files) | set(repo_files)
        if running_files.get(rel) != repo_files.get(rel)
    )
    record["differing_count"] = len(differing)
    record["differing_files"] = differing[:10]

    if running_tree == repo_tree:
        # 내용이 같으면 버전 문자열 차이는 라벨 문제지 실행되는 코드의 문제가 아니다.
        record["verdict"] = "in_sync"
        return record

    where = f"실행 {running} · 저장소 {repo_package}"
    sample = ", ".join(differing[:3])
    detail = f".py {len(differing)}개가 어긋난다" + (f" (예: {sample})" if sample else "")

    if running_version and record["repo_version"] and running_version != record["repo_version"]:
        record["verdict"] = "version_mismatch"
        findings.append(
            "실행 중인 kit 이 저장소 소스와 버전이 다르다 — "
            f"실행 {running_version} · 저장소 {record['repo_version']}, {detail}. "
            f"{where}. 이 보고서는 저장소 코드가 아니라 그 사본의 판단이다"
        )
        return record

    if not running_version or not record["repo_version"]:
        # 모름을 같음으로 세지 않는다 — 내용이 갈라진 것은 이미 사실이다.
        record["verdict"] = "content_drift_unknown_version"
        findings.append(
            "실행 중인 kit 이 저장소 소스와 내용이 다른데 **버전을 확인할 수 없다** — "
            f"실행 {running_version or '(모름)'} ({version_source}) · "
            f"저장소 {record['repo_version'] or '(모름)'}, {detail}. {where}"
        )
        return record

    record["verdict"] = "content_drift_same_version"
    findings.append(
        "실행 중인 kit 이 저장소 소스와 **버전은 같고 내용이 다르다** — 양쪽 다 "
        f"{running_version} 인데 {detail}. {where}. 버전 문자열은 사본이 최신이라는 "
        "증거가 아니다 (2026-08-31 실측: 전역 wk 가 지원 종료된 채널을 '막힘' 으로, "
        "신설 채널을 부재로 보고했고 출력에 단서가 없었다)"
    )
    return record

def _probe_kit_interpreters(
    which: Callable[[str], str | None] = shutil.which,
) -> list[dict[str, Any]]:
    """hook 과 같은 순서로 해석기 후보를 찾아 ``workflow_kit`` import 가 되는지 잰다.

    플러그인 hook 은 :data:`HOOK_INTERPRETERS` 를 차례로 시험해 kit 를 import 하는 첫
    해석기를 쓴다 (:func:`workflow_kit.common.kit_invocation.posix_interpreter_probe`).
    이름이 PATH 에 있다는 것만으로는 부족하다 — 다른 Python 이거나 Windows Store 별칭일
    수 있다. 그래서 이름 해석과 import 를 둘 다 남긴다.
    """
    entries: list[dict[str, Any]] = []
    for name in HOOK_INTERPRETERS:
        resolved = which(name)
        imports_kit = False
        if resolved:
            try:
                proc = subprocess.run(
                    [resolved, "-c", f"import {KIT_MODULE}"],
                    capture_output=True, timeout=30, check=False,
                )
                imports_kit = proc.returncode == 0
            except (OSError, subprocess.SubprocessError):
                imports_kit = False
        entries.append({"name": name, "resolved": resolved, "imports_kit": imports_kit})
    return entries


def _probe_environment(project_root: Path) -> dict[str, Any]:
    """인터프리터·venv·PATH 전제를 본다.

    **의존성 부재를 코드 결함으로 읽는 사고**가 이 저장소에서 두 번 났다. 그
    전제를 여기서 먼저 말해 준다 — 검사 결과를 해석하기 *전에*.
    """
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    stdlib = Path(getattr(sys, "base_prefix", sys.prefix)) / "lib"
    externally_managed = [str(p) for p in stdlib.glob("python3*/EXTERNALLY-MANAGED")]

    findings: list[str] = []
    if not in_venv:
        findings.append(
            "venv 밖의 인터프리터다 — 개발 의존성(mypy/jsonschema/mcp)이 없으면 "
            "검사가 의존성 부재를 코드 결함으로 보고한다"
        )
    if not in_venv and externally_managed:
        findings.append(
            "PEP 668 externally-managed 인터프리터다 — pip install 이 거부된다"
        )

    modules: dict[str, str | None] = {}
    pip_absence: str | None = None
    for name in ("pip", "workflow_kit"):
        try:
            module = __import__(name)
        except Exception:
            modules[name] = None
            if name == "pip" and in_venv:
                pip_absence, pip_finding = _pip_absence_verdict(
                    Path(sys.prefix), sys.executable
                )
                if pip_finding:
                    findings.append(pip_finding)
            continue
        modules[name] = getattr(module, "__file__", None)

    kit_interpreters = _probe_kit_interpreters()
    if not any(entry["imports_kit"] for entry in kit_interpreters):
        tried = ", ".join(entry["name"] for entry in kit_interpreters)
        findings.append(
            f"PATH 의 해석기({tried}) 중 `workflow_kit` 를 import 하는 것이 없다 — 플러그인 hook 과 "
            "스킬이 지시하는 `python -m workflow_kit` 메모리 갱신 명령이 돌지 않는다 "
            "(docs/INSTALLATION_AND_USAGE.md §3)"
        )

    kit_origin = modules.get("workflow_kit")
    kit_resolution, kit_finding = _kit_resolution_verdict(
        Path(kit_origin) if kit_origin else None, project_root, sys.executable
    )
    if kit_finding:
        findings.append(kit_finding)

    provenance = _probe_kit_provenance(
        project_root, Path(kit_origin) if kit_origin else None
    )
    findings.extend(provenance["findings"])

    return {
        "python_version": sys.version.split()[0],
        "executable": sys.executable,
        "in_virtualenv": in_venv,
        "externally_managed_markers": externally_managed,
        "modules": modules,
        # pip 부재 시의 판정 (None = pip 존재). by_design_uv_tool 은 finding 을
        # 내지 않은 이유의 기록이다 — 조용한 통과는 근거가 못 된다.
        "pip_absence": pip_absence,
        # workflow_kit 해석 출처의 판정 (main-019). foreign_path 만 finding 이
        # 되지만 by-design 라벨도 payload 에 남긴다 — 조용한 통과 금지.
        "kit_resolution": kit_resolution,
        # 돌고 있는 사본이 저장소 소스와 같은 내용인가 (main-002). 버전 문자열이
        # 같아도 내용은 갈라질 수 있다 — 판정은 늘 남긴다 (조용한 통과 금지).
        "kit_provenance": provenance,
        # hook 이 고르는 해석기 후보와 각자의 import 탐침 결과 (main-007).
        "kit_interpreters": kit_interpreters,
        # legacy (v1.18.0 까지의 판정 필드) — 판정에는 더 쓰지 않지만 doctor --json 을 읽던
        # 소비자가 키를 잃지 않게 값은 남긴다 (RELEASE.md §1.5, v1.19.0).
        "wk_on_path": shutil.which("wk"),
        "findings": findings,
    }

"""Plugin cache and content-drift probes for deploy_doctor."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workflow_kit.deploy_doctor_specs import (
    _UNIVERSAL_IGNORED,
    PLUGIN_INSTALL_CACHES,
    PluginInstallCache,
)
from workflow_kit.upgrade_diff import compare_marker


def _is_pi_static(relpath: str) -> bool:
    """payload 안에서 손으로 유지되는 자산인가 — 렌더 대상이 아닌 패키지 구조 자산.

    pi.dev npm 메타(``.pi-pkg/`` · ``package.json``)와 MiniMax 플러그인 로고 2장이
    여기에 든다. 로고는 바이너리라 ``read_text(encoding="utf-8")`` 가
    ``UnicodeDecodeError`` 로 터진다 — 예외를 안 두면 아래 content_drift 가
    ``differs: unreadable`` 로 적색을 낸다.
    """
    try:
        from workflow_kit.plugin_payload import _is_hand_maintained as impl  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return False
    return impl(relpath)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_payload() -> tuple[dict[str, str] | None, str | None]:
    """정본 페이로드 ``{상대 경로: 내용}``. 못 만들면 ``(None, 사유)``.

    생성기와 **같은 함수**(:func:`plugin_payload.render_agent_plugin`)를 쓴다 —
    비교 기준을 따로 두면 그 기준 자체가 드리프트한다.
    """
    try:
        from workflow_kit.plugin_payload import render_agent_plugin  # noqa: PLC0415

        return render_agent_plugin(), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def _installed_version(root: Path, manifest_rel: str | None) -> str | None:
    """설치 사본이 스스로 말하는 버전. 매니페스트 → 루트 plugin.json → 캐시 디렉터리 이름 순.

    무버전 사본 채널(antigravity 의 `~/.gemini/config/plugins/<name>/`)은 디렉터리
    이름이 버전이 아니다 — payload 공용 매니페스트(`plugin.json`)의 version 을 읽는다.
    """
    candidates = [manifest_rel, "plugin.json"] if manifest_rel else ["plugin.json"]
    for rel in candidates:
        manifest = root / rel
        if manifest.is_file():
            try:
                declared = json.loads(manifest.read_text(encoding="utf-8")).get("version")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                declared = None
            if isinstance(declared, str) and declared:
                return declared
    return root.name or None


def _canonical_version(expected: dict[str, str], manifest_rel: str | None) -> str | None:
    """정본 페이로드가 스스로 말하는 버전 — :func:`_installed_version` 과 같은 순서.

    비교 기준을 사본과 **같은 자리**에서 읽는다. 패키지 버전을 따로 읽으면
    매니페스트 생성기와 그 출처가 갈릴 때 뒤처짐 판정이 거짓이 된다.
    """
    for rel in ([manifest_rel, "plugin.json"] if manifest_rel else ["plugin.json"]):
        body = expected.get(rel)
        if body is None:
            continue
        try:
            declared = json.loads(body).get("version")
        except (json.JSONDecodeError, AttributeError):
            declared = None
        if isinstance(declared, str) and declared:
            return declared
    return None


def _version_behind(installed: str | None, canonical: str | None) -> bool | None:
    """``installed < canonical`` 인가. 둘 중 하나라도 버전으로 못 읽으면 ``None``.

    ``None`` 은 '뒤처지지 않음' 이 아니라 '판정 못 함' 이다 — 무버전 사본은
    디렉터리 이름이 버전 자리에 오므로 파싱 실패가 흔하다.
    """
    if not installed or not canonical:
        return None
    try:
        return compare_marker(installed, canonical) < 0
    except ValueError:
        return None


def _channel_expected(harness: str, canonical: dict[str, str]) -> tuple[dict[str, str], str | None]:
    """이 채널이 **실제로 설치하는** 파일만 남긴 정본 + 매니페스트 상대 경로.

    채널마다 담는 것이 다르다 — codex 는 매니페스트·MCP·skills 만 담고, 정본
    payload 20개를 그대로 기대하면 **없음 10건**이 거짓 드리프트가 된다 (2026-08-18
    실측). 목록을 손으로 적지 않고 `PLUGIN_HARNESS_SPECS.include_prefixes` 에서
    파생한다 (컨셉 §2 선언 계약: registry 가 정본, 탐침은 파생).
    """
    try:
        from workflow_kit.plugin_distribution import (  # noqa: PLC0415
            PLUGIN_HARNESS_SPECS,
            _included,
        )
    except Exception:  # noqa: BLE001 - registry 를 못 읽으면 좁히지 않는다
        return canonical, None
    spec = PLUGIN_HARNESS_SPECS.get(harness)
    if spec is None:
        # 등록된 패키지 정의가 없는 채널(grok-build 등)은 payload 전체가 기대치다.
        return canonical, None
    return (
        {rel: body for rel, body in canonical.items() if _included(rel, spec)},
        spec.manifest_relpath,
    )


def _compare_cache(
    root: Path,
    canonical: dict[str, str],
    ignored: tuple[str, ...],
    *,
    full_payload: dict[str, str] | None = None,
) -> dict[str, Any]:
    """설치 사본 하나를 정본과 **내용으로** 대조한다. 쓰지 않는다.

    ``canonical`` 은 이 채널이 담기로 한 것, ``full_payload`` 는 payload 전체다.
    둘을 나누는 이유: claude-code 의 GitHub marketplace 설치는 `plugin/` 을 **통째로**
    복사하므로 채널 계약 밖의 파일이 정상적으로 함께 온다. 그것을 '미등록 파일' 로
    부르면 매 실행 잡음이 10건씩 난다 (2026-08-18 실측).
    """
    skip = set(ignored) | set(_UNIVERSAL_IGNORED)
    known = set(full_payload or canonical)

    def _skipped(rel: str) -> bool:
        return any(part in skip for part in rel.split("/"))

    differs: list[dict[str, str]] = []
    missing: list[str] = []
    for rel, content in sorted(canonical.items()):
        target = root / rel
        if not target.is_file():
            missing.append(rel)
            continue
        try:
            actual = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            differs.append({"path": rel, "expected": _sha256(content), "actual": "unreadable"})
            continue
        if actual != content:
            differs.append({"path": rel, "expected": _sha256(content), "actual": _sha256(actual)})

    extra: list[str] = []
    for found in sorted(root.rglob("*")):
        if not found.is_file():
            continue
        rel = found.relative_to(root).as_posix()
        if rel in known or _skipped(rel) or _is_pi_static(rel):
            continue
        extra.append(rel)

    return {
        "path": str(root),
        "files_compared": len(canonical),
        "differs": differs,
        "missing": missing,
        "extra": extra,
        "in_sync": not (differs or missing),
    }


def _declared_install_roots(home: Path) -> tuple[list[str], set[str], str | None]:
    """하네스가 **스스로 말하는** 설치 경로. 없으면 ``(빈 집합, 사유)``.

    claude-code 의 `installed_plugins.json` 은 `installPath` 로 *어느 사본이
    설치본인지* 선언한다. 이것을 읽지 않으면 glob 매치가 전부 동등한 설치로
    보인다 — 그리고 그 순간 갱신이 보고를 **나쁘게** 만든다 (아래).
    """
    path = home / ".claude" / "plugins" / "installed_plugins.json"
    if not path.is_file():
        return [], set(), "installed_plugins.json 이 없다"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], set(), f"installed_plugins.json 을 읽지 못했다: {type(exc).__name__}"
    roots: set[str] = set()
    raw_roots: list[str] = []
    for key, entries in (payload.get("plugins") or {}).items():
        if "standard-ai-workflow" not in key:
            continue
        for item in entries if isinstance(entries, list) else []:
            raw = item.get("installPath") if isinstance(item, dict) else None
            if isinstance(raw, str) and raw:
                # 선언된 경로와 glob 이 찾은 경로는 **같은 곳을 다르게 적을 수 있다**
                # (macOS 의 `/var` → `/private/var` 심볼릭 링크가 그렇다). 문자열
                # 하나만 담으면 정상 설치가 '선언에 없는 사본' 으로 뒤집힌다.
                raw_roots.append(str(Path(raw)))
                roots.add(str(Path(raw)))
                try:
                    roots.add(str(Path(raw).resolve()))
                except OSError:
                    pass
    if not roots:
        return [], set(), "installed_plugins.json 에 이 플러그인의 installPath 가 없다"
    return raw_roots, roots, None


def _declared_install_roots_grok(home: Path) -> tuple[list[str], set[str], str | None]:
    """grok-build 의 `installed-plugins/registry.json` 이 말하는 설치 경로.

    grok 은 설치 디렉터리를 **플러그인 이름이 아니라** `plugin-<hash>` 로 짓고
    (2026-08-29 이 호스트 실측: `plugin-da9172c3`), 이름 → 경로 매핑을 이
    파일에 적는다. 즉 이름으로 glob 하는 방식은 **원리적으로** 이 채널을 못
    찾는다 — 디렉터리 이름 규칙은 하네스의 것이지 우리 것이 아니다.
    """
    path = home / ".grok" / "installed-plugins" / "registry.json"
    if not path.is_file():
        return [], set(), "registry.json 이 없다"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return [], set(), f"registry.json 을 읽지 못했다: {type(exc).__name__}"
    roots: set[str] = set()
    raw_roots: list[str] = []
    for repo in (payload.get("repos") or {}).values():
        if not isinstance(repo, dict):
            continue
        names = repo.get("plugins") or {}
        if not any("standard-ai-workflow" in str(k) for k in names):
            continue
        raw = repo.get("path")
        if isinstance(raw, str) and raw:
            raw_roots.append(str(Path(raw)))
            roots.add(str(Path(raw)))
            try:
                roots.add(str(Path(raw).resolve()))
            except OSError:
                pass
    if not roots:
        return [], set(), "registry.json 에 이 플러그인을 담은 repo 가 없다"
    return raw_roots, roots, None


#: 사본이 **거기 있는 것만으로는 부족한** 자리 — 하네스가 그 사본을 찾아가는
#: 경유지가 따로 있고, 그 경유지가 사라지면 사본이 멀쩡해도 못 쓴다.
#:
#: codex 가 그렇다: 설치 캐시(`~/.codex/plugins/cache/…`)와 **marketplace 소스**가
#: 따로 있고, `config.toml` 의 `[marketplaces.<이름>].source` 가 후자를 가리킨다.
#: 2026-08-31 이 호스트 실측 — 그 source 가 사흘 전 끝난 Claude Code 세션의
#: 스크래치패드(`/private/tmp/claude-501/…/scratchpad/…`)를 가리키고 있었다.
#: 캐시는 정본과 in-sync 였고 `content_drift` 는 통과라고 말했다. macOS 가
#: `/private/tmp` 를 비우는 순간 플러그인이 사라지는데, **탐침 어디에도 그 단서가
#: 없었다** (TASK-2026-08-31-main-004).
#:
#: 휘발 판정은 **경로 규칙**으로 한다 — 지금 존재하는지만 보면 비워지기 전에는
#: 늘 통과다. 있으나 곧 없어질 자리를 '있음' 으로 세지 않는다.
def _volatile_path_prefixes() -> tuple[str, ...]:
    """Return host temporary roots that can disappear independently of a plugin install."""
    prefixes = ["/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/"]
    if os.name == "nt":
        # Windows' user temp directory is the counterpart of POSIX /tmp. The
        # configured marketplace may exist now and still disappear at cleanup.
        prefixes.append(str(Path(tempfile.gettempdir()).resolve()) + os.sep)
    return tuple(prefixes)


VOLATILE_PATH_PREFIXES: tuple[str, ...] = _volatile_path_prefixes()


def _is_volatile_path(path: str) -> bool:
    candidate = os.path.normcase(os.path.abspath(path))
    for prefix in VOLATILE_PATH_PREFIXES:
        normalized = os.path.normcase(os.path.abspath(prefix))
        normalized = normalized.rstrip("\\/") + os.sep
        if candidate.startswith(normalized):
            return True
    return False


def _codex_marketplace_sources(home: Path) -> list[dict[str, object]]:
    """codex 가 이 플러그인을 얻는 **marketplace 소스**와 그 상태.

    `[plugins."<이름>@<마켓>"]` 에서 마켓 이름을 얻고, `[marketplaces.<마켓>].source`
    가 실제로 어디를 가리키는지 본다. 이름을 추측하지 않는다 — 선언을 읽는다.
    """
    path = home / ".codex" / "config.toml"
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    markets = {
        m.group(1)
        for m in re.finditer(
            r'^\[plugins\."[^"@]*standard-ai-workflow[^"@]*@([^"]+)"\]', text, re.MULTILINE
        )
    }
    out: list[dict[str, object]] = []
    for market in sorted(markets):
        block = re.search(
            rf'^\[marketplaces\.(?:"{re.escape(market)}"|{re.escape(market)})\]'
            r'(.*?)(?=^\[|\Z)',
            text, re.MULTILINE | re.DOTALL,
        )
        source: str | None = None
        if block:
            src = re.search(r'^\s*source\s*=\s*"([^"]+)"', block.group(1), re.MULTILINE)
            source = src.group(1) if src else None
        resolved = Path(source) if source else None
        # **홈 안쪽은 휘발이 아니다.** 홈이 어디에 있든 그것은 이 하네스의 거처이고,
        # 거처와 같은 수명을 갖는다 — 홈이 `/var/folders` 아래인 환경(샌드박스·
        # 주입된 홈)에서 접두사만 보면 정상 설치가 전부 휘발로 잡힌다.
        # 우리가 재려는 것은 "설정이 **자기 거처 밖의** 임시 자리를 가리키는가" 다.
        inside_home = False
        if resolved is not None:
            try:
                resolved.resolve().relative_to(home.resolve())
                inside_home = True
            except (ValueError, OSError):
                inside_home = False
        out.append({
            "marketplace": market,
            "source": source,
            "declared": source is not None,
            "exists": bool(resolved and resolved.is_dir()),
            "volatile": bool(
                source
                and not inside_home
                and _is_volatile_path(source)
            ),
        })
    return out


def _claude_marketplace_sources(home: Path) -> list[dict[str, object]]:
    """claude-code 의 **marketplace 소스**와, 그래서 *무엇이 서빙되는가*.

    codex 의 같은 자리(:func:`_codex_marketplace_sources`)와 부류가 같다 — 사본이
    거기 있다는 것만으로는 부족하고, 하네스가 그 사본을 찾아가는 경유지를 선언에서
    읽는다. 다만 이 채널에서는 한 칸 더 간다: **소스 유형이 무엇이 읽히는지를
    바꾼다.**

    `directory` 소스(로컬 경로를 `claude plugin marketplace add <경로>` 로 등록한
    개발 호스트)에서는 하네스가 캐시 사본이 아니라 **소스 디렉터리 자신**을 읽는다.
    2026-09-18 되주입으로 확정했다 (TASK-2026-09-18-main-005): 캐시 사본에 넣은
    마커가 중립 cwd 에서 띄운 새 프로세스의 스킬 지시문에 **나타나지 않았다**.
    두 사본이 byte 동일이라 파일 비교로는 원리적으로 못 가르는 자리였다.

    그래서 이것을 읽지 않으면 `content_drift` 는 **아무도 안 읽는 사본**을 재고
    그 in-sync 를 노출의 증거처럼 내놓는다. 유형을 모르면 모른다고 적는다 —
    원격 소스(`github`)가 무엇을 서빙하는지는 이 호스트에서 잴 수 없다.
    """
    markets: set[str] = set()
    installed = home / ".claude" / "plugins" / "installed_plugins.json"
    if installed.is_file():
        try:
            payload = json.loads(installed.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            payload = {}
        for key in (payload.get("plugins") or {}):
            if "standard-ai-workflow" not in key or "@" not in key:
                continue
            markets.add(key.rsplit("@", 1)[1])
    if not markets:
        return []

    known = home / ".claude" / "plugins" / "known_marketplaces.json"
    registry: dict[str, Any] = {}
    if known.is_file():
        try:
            raw = json.loads(known.read_text(encoding="utf-8"))
            registry = raw if isinstance(raw, dict) else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            registry = {}

    out: list[dict[str, object]] = []
    for market in sorted(markets):
        entry = registry.get(market)
        entry = entry if isinstance(entry, dict) else {}
        src = entry.get("source")
        src = src if isinstance(src, dict) else {}
        source_type = src.get("source") if isinstance(src.get("source"), str) else None
        # 유형마다 위치를 적는 key 가 다르다 — 이름을 추측하지 않고 둘 다 본다.
        location = src.get("path") or src.get("repo") or src.get("url")
        install_location = entry.get("installLocation")
        row: dict[str, Any] = {
            "harness": "claude-code",
            "marketplace": market,
            "source_type": source_type,
            "source": location if isinstance(location, str) else None,
            "install_location": install_location if isinstance(install_location, str) else None,
            "declared": bool(entry),
        }
        if source_type == "directory":
            root = Path(str(install_location or location or ""))
            row["exists"] = bool(str(root) and root.is_dir())
            # 홈 안쪽은 휘발이 아니다 — codex 쪽과 같은 규칙을 쓴다.
            inside_home = False
            try:
                root.resolve().relative_to(home.resolve())
                inside_home = True
            except (ValueError, OSError):
                inside_home = False
            row["volatile"] = bool(
                str(root)
                and not inside_home
                and any(str(root).startswith(pre) for pre in VOLATILE_PATH_PREFIXES)
            )
            # **캐시가 아니라 소스가 읽힌다.** 플러그인이 소스 안 어디에 있는지는
            # 마켓플레이스 선언이 쥔다 — 경로를 짐작하지 않고 그 파일을 읽는다.
            row["serves_cache"] = False
            served, why = _claude_served_root(root)
            row["served_root"] = str(served) if served is not None else None
            row["served_root_exists"] = bool(served is not None and served.is_dir())
            row["served_root_why"] = why
        else:
            # `github` 등 원격 소스: 캐시 사본이 곧 읽히는 것으로 본다. 그러나
            # **그것을 이 호스트에서 확인한 적은 없다** — 아는 척하지 않는다.
            row["exists"] = None
            row["volatile"] = False
            row["serves_cache"] = True
            row["served_root"] = None
            row["served_root_exists"] = False
            row["served_root_why"] = (
                f"소스 유형 `{source_type or '알 수 없음'}` — 캐시 사본이 읽히는 것으로 "
                "본다 (이 호스트에서 되주입으로 확인한 적은 없다)"
            )
        out.append(row)
    return out


def _serves_cache(harness: str, claude_sources: list[dict[str, object]]) -> bool:
    """이 채널의 **캐시 사본**이 실제로 읽히는가.

    축이 있는 채널은 claude-code 하나다 (2026-09-18 실측 기준). 나머지는 경유지가
    사본을 가리키므로 캐시가 곧 읽히는 것이고, 모르는 것을 모른다고 적는 자리는
    행(row)의 `served_root_why` 다 — 여기서 False 를 남발하면 정상이 시끄러워진다.
    """
    if harness != "claude-code" or not claude_sources:
        return True
    return any(src.get("serves_cache") is not False for src in claude_sources)


def _claude_served_root(marketplace_root: Path) -> tuple[Path | None, str]:
    """directory 소스에서 **실제로 읽히는** 플러그인 루트. 못 정하면 ``(None, 사유)``.

    `<소스>/.claude-plugin/marketplace.json` 의 `plugins[].source` 가 정본이다
    (이 저장소에서는 `./plugin`). 관례로 `plugin/` 을 가정하지 않는다 — 가정은
    다른 저장소에서 조용히 틀린다.
    """
    manifest = marketplace_root / ".claude-plugin" / "marketplace.json"
    if not manifest.is_file():
        return None, f"마켓플레이스 선언이 없다: {manifest}"
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"마켓플레이스 선언을 읽지 못했다: {type(exc).__name__}"
    for item in payload.get("plugins") or []:
        if not isinstance(item, dict):
            continue
        if "standard-ai-workflow" not in str(item.get("name") or ""):
            continue
        rel = item.get("source")
        if not isinstance(rel, str) or not rel:
            return None, "마켓플레이스 선언에 이 플러그인의 source 가 없다"
        return (marketplace_root / rel).resolve(), "마켓플레이스 선언의 plugins[].source"
    return None, "마켓플레이스 선언에 이 플러그인 항목이 없다"


#: 설치 경로를 **스스로 선언하는** 채널의 리더. 여기 없는 채널은 glob 매치를
#: 전부 설치로 본다 (그 폴백은 조용히 하지 않는다 — §0).
INSTALL_PATH_DECLARATIONS: dict[
    str, Callable[[Path], tuple[list[str], set[str], str | None]]
] = {
    "claude-code": _declared_install_roots,
    "grok-build": _declared_install_roots_grok,
}

#: 위 선언을 **어디서 읽었는지** — 보고에 그대로 실린다. 출처를 안 밝히면
#: 읽는 사람이 판정의 근거를 되짚을 수 없다.
_DECLARATION_SOURCE: dict[str, str] = {
    "claude-code": "installed_plugins.json 의 installPath",
    "grok-build": "installed-plugins/registry.json 의 repos[].path",
}


def _resolve_install_roots(
    entry: PluginInstallCache, home: Path
) -> list[tuple[Path, bool, str]]:
    """``(사본, 지금 로드되는 것인가, 그 판정의 출처)``.

    **버전을 올리면 옛 디렉터리가 남는다** (2026-08-20 실측: `plugin update` 뒤
    `cache/.../1.2.0` 과 `1.3.0` 이 나란히 있었다). 그 잔재를 설치본과 동등하게
    세면 두 가지가 함께 깨진다 — 아무도 안 읽는 사본이 드리프트로 보고되고
    (게다가 `installed_version` 이 **옛 버전**을 말한다), 사본 개수만큼 같은
    발견이 복제된다. 즉 **갱신에 성공한 직후 보고가 나빠진다.**

    선언이 없는 채널은 glob 매치를 전부 설치로 본다 — 그러나 그 폴백을 조용히
    하지 않는다 (§0 *폴백은 조용히 하지 않는다*). 재지 못한 것을 잰 것처럼
    보이게 하지 않는 것이 이 절의 계약이다.
    """
    reader = INSTALL_PATH_DECLARATIONS.get(entry.harness)
    raw_declared, declared, why = reader(home) if reader is not None else ([], set(), None)
    fallback = (
        f"선언 없음 — glob 매치를 전부 설치로 본다 ({why})"
        if reader is not None
        else "이 채널은 설치 경로를 선언하지 않는다 — glob 매치를 전부 설치로 본다"
    )
    # 선언된 경로는 glob 이 못 찾아도 사본이다. grok 은 설치 디렉터리를
    # `plugin-<hash>` 로 지어 **이름 glob 이 원리적으로 못 맞춘다** — 선언을
    # 합치지 않으면 실재하는 사본이 0개로 보이고, 그 침묵이 통과처럼 읽힌다
    # (2026-08-29 실측: grok 설치본이 content_drift 에서 통째로 빠져 있었다).
    #
    # 합칠 때는 **실경로로 중복을 접는다**. 선언 집합은 raw 와 resolve 를 둘 다
    # 담고(macOS 의 `/var` → `/private/var`), 접지 않으면 같은 사본이 두 번 세어져
    # 발견과 채널 행이 복제된다 — 그 복제는 이 파일이 한 번 고친 적 있는 실패다.
    candidates: dict[str, Path] = {}
    for cand in list(home.glob(entry.glob)) + [Path(d) for d in raw_declared]:
        if not cand.is_dir():
            continue
        try:
            key = str(cand.resolve())
        except OSError:
            key = str(cand)
        candidates.setdefault(key, cand)
    found: list[tuple[Path, bool, str]] = []
    for _key, root in sorted(candidates.items()):
        if declared:
            # 정규화는 **선언 쪽에서** 끝난다 (`_declared_install_roots` 가 raw 와
            # resolve 를 둘 다 담는다). 여기서 다시 resolve 하는 분기는 `probe` 가
            # `home` 을 이미 resolve 하는 한 도달할 수 없고, 도달 불가능한 분기는
            # 검사되지 않은 분기다 — 되주입해도 red 가 안 났다 (2026-08-20 실측).
            found.append((root, str(root) in declared, _DECLARATION_SOURCE[entry.harness]))
        else:
            found.append((root, True, fallback))
    return found


def _probe_content_drift(
    home: Path, declared_harnesses: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """설치 사본의 **내용**이 정본과 같은가.

    마커 비교(:func:`_probe_drift`)가 원리적으로 못 보는 자리다 — 2026-08-16 에
    Codex 설치본이 버전 문자열은 정본과 같은 `1.2.0` 인데 페이로드만 구버전이었고,
    claude-code 는 그 상태에서 `plugin update` 를 **버전만 보고 거절**했다. 즉
    낡음이 보고되지도, 고쳐지지도 않았다. 그래서 비교 대상을 버전이 아니라
    **내용 해시**로 바꾼다.
    """
    canonical, error = _canonical_payload()
    caches: list[dict[str, Any]] = []
    # 사본이 0개인 채널은 **출력에서 사라진다** — 그러면 '설치 안 됨' 과 '못 찾음'
    # 이 똑같이 침묵으로 보이고, 침묵은 통과처럼 읽힌다. 2026-08-29 에 정확히 그
    # 일이 있었다: grok 은 사본이 실재하는데 이름 glob 이 못 맞춰 0개였고, 아무
    # 줄도 안 나와서 세션 내내 아무도 못 봤다. 0개도 한 줄을 남긴다 (main-003).
    no_copy: list[dict[str, Any]] = []
    # 사본을 세기 **전에** 경유지를 읽는다 — 어느 사본이 읽히는지가 여기서 갈린다.
    claude_sources = _claude_marketplace_sources(home)
    for entry in PLUGIN_INSTALL_CACHES:
        roots = _resolve_install_roots(entry, home)
        if not roots:
            reader = INSTALL_PATH_DECLARATIONS.get(entry.harness)
            why = (reader(home)[2] if reader is not None else None) or (
                f"설치 사본이 없다 (glob `{entry.glob}` 매치 0)")
            no_copy.append({
                "harness": entry.harness,
                "why": why,
                "declared_globally": entry.harness in declared_harnesses,
            })
            continue
        for root, active, active_source in roots:
            record: dict[str, Any] = {"harness": entry.harness}
            if canonical is None:
                record.update({"path": str(root), "skipped": "정본 페이로드를 만들지 못했다"})
            else:
                expected, manifest_rel = _channel_expected(entry.harness, canonical)
                record.update(
                    _compare_cache(root, expected, entry.ignored, full_payload=canonical)
                )
                record["installed_version"] = _installed_version(root, manifest_rel)
                record["canonical_version"] = _canonical_version(expected, manifest_rel)
                record["behind"] = _version_behind(
                    record["installed_version"], record["canonical_version"])
            record["active"] = active
            record["active_source"] = active_source
            # **선언된 설치본이 읽히는 사본이라는 보장은 없다** (main-006).
            # claude-code 의 directory 소스에서는 소스 디렉터리가 읽히고 이 캐시는
            # 아무도 안 읽는다. 그 사실을 레코드에 적지 않으면 in-sync 가 노출의
            # 증거처럼 읽힌다. 다른 채널은 축이 없으므로 그대로 True 다.
            record["served"] = _serves_cache(entry.harness, claude_sources)
            caches.append(record)

    # directory 소스에서 **실제로 읽히는** 루트를 캐시와 나란히 대조한다. 이것을
    # 안 재면 그 호스트에서는 아무것도 재지 않은 것이 된다 — 캐시는 안 읽히고
    # 소스는 안 재니까.
    if canonical is not None:
        for src in claude_sources:
            if src.get("serves_cache") is not False:
                continue
            served_raw = src.get("served_root")
            if not served_raw or not src.get("served_root_exists"):
                continue
            served_root = Path(str(served_raw))
            if any(
                c.get("path") == str(served_root) and c.get("harness") == "claude-code"
                for c in caches
            ):
                continue
            expected, manifest_rel = _channel_expected("claude-code", canonical)
            served_record: dict[str, Any] = {"harness": "claude-code"}
            served_record.update(
                _compare_cache(served_root, expected, (".in_use",), full_payload=canonical)
            )
            served_record["installed_version"] = _installed_version(served_root, manifest_rel)
            served_record["canonical_version"] = _canonical_version(expected, manifest_rel)
            served_record["behind"] = _version_behind(
                served_record["installed_version"], served_record["canonical_version"])
            served_record["active"] = True
            served_record["active_source"] = (
                f"known_marketplaces.json 의 `{src.get('marketplace')}` — "
                f"{src.get('source_type')} 소스라 이 경로가 읽힌다 "
                f"({src.get('served_root_why')})"
            )
            served_record["served"] = True
            caches.append(served_record)

    # 지금 로드되는 사본만 발견을 낸다. 옛 버전 디렉터리는 **지우지도 숨기지도**
    # 않는다 — `superseded` 로 남겨 사람이 정리할 수 있게 하되, 아무도 안 읽는
    # 사본 때문에 매 실행 거짓 발견이 나지는 않게 한다.
    # 읽히지 않는 사본의 드리프트는 발견이 아니다 — `superseded` 와 같은 규율이다
    # (아무도 안 읽는 사본으로 매 실행 거짓 발견을 만들지 않는다). 대신 그 사본이
    # 읽히지 않는다는 **사실 자체**를 아래에서 발견으로 낸다.
    out_of_sync = [
        c for c in caches
        if c.get("in_sync") is False and c.get("active") and c.get("served", True)
    ]
    unserved = [c for c in caches if c.get("active") and not c.get("served", True)]
    # **버전이 뒤처진** 읽히는 사본 (TASK-2026-09-23-main-014). 내용 드리프트와
    # 같은 사본이지만 원인과 처방이 다르다 — 이쪽은 개발 중 재배포가 아니라
    # **발행 뒤 이 호스트의 채널 재적용이 빠진** 것이다. 87차 실측: 설치본이
    # 1.9.1 로 두 릴리스 뒤처져 있었는데 발견은 "내용이 다르다" 뿐이라, 무엇을
    # 해야 하는지(재적용)가 안 보였다. 읽히지 않는 사본은 `out_of_sync` 와 같은
    # 규율로 발견에서 뺀다.
    behind = [
        c for c in caches
        if c.get("behind") and c.get("active") and c.get("served", True)
    ]
    superseded = [
        {
            "harness": c["harness"],
            "path": c.get("path"),
            "installed_version": c.get("installed_version"),
            "in_sync": c.get("in_sync"),
        }
        for c in caches
        if not c.get("active")
    ]
    findings: list[str] = []
    for gap in no_copy:
        if not gap["declared_globally"]:
            continue
        # 선언은 있는데 실체가 없다 — 하네스는 그것을 못 쓴다. 이 상태가 이전에는
        # 어디에서도 발견으로 세지 않았다 (global_scope 는 '선언 있음' 이라 말하고,
        # content_drift 는 침묵했다).
        findings.append(
            f"{gap['harness']} 는 글로벌 선언이 있는데 설치 사본이 0개다 — "
            f"{gap['why']}. 선언만 남고 실체가 없는 상태이므로 하네스는 이 스킬을 "
            "로드할 수 없다. 재설치는 docs/INSTALLATION_AND_USAGE.md §7.0.2 의 "
            "채널별 절차를 따른다"
        )
    # 사본이 아니라 **경유지**를 본다. 사본이 in-sync 여도 marketplace 소스가
    # 사라지면 하네스는 그 사본에 닿지 못한다 (main-004).
    codex_sources = _codex_marketplace_sources(home)
    marketplace_sources = codex_sources + claude_sources
    for src in claude_sources:
        if not src.get("declared"):
            findings.append(
                f"claude-code 가 marketplace `{src['marketplace']}` 로 이 플러그인을 "
                "설치했다고 선언했는데 known_marketplaces.json 에 그 marketplace 가 "
                "없다 — 어느 사본이 읽히는지 해석할 수 없다"
            )
            continue
        if src.get("serves_cache") is False:
            if not src.get("served_root_exists"):
                findings.append(
                    f"claude-code marketplace `{src['marketplace']}` 는 "
                    f"{src.get('source_type')} 소스라 소스 디렉터리가 읽히는데 그 "
                    f"경로를 정할 수 없다 — {src.get('served_root_why')}. "
                    "캐시 사본이 in-sync 여도 하네스가 무엇을 읽는지 모르는 상태다"
                )
            else:
                # 오류가 아니라 **상태**다 (양쪽 기설치 보고와 같은 부류). 그러나
                # 이 상태를 모르면 캐시 in-sync 를 노출의 증거로 읽게 된다.
                findings.append(
                    f"claude-code marketplace `{src['marketplace']}` 가 "
                    f"`{src.get('source_type')}` 소스다 — 오류가 아니라 상태이지만, "
                    f"하네스가 읽는 것은 캐시 사본이 아니라 {src['served_root']} 다 "
                    "(2026-09-18 되주입 실증). 그래서 이 절은 캐시 대신 그 경로를 "
                    "대조하고, 캐시의 드리프트는 발견으로 세지 않는다. 소스를 고치면 "
                    "재설치 없이 다음 **프로세스 시작**에 반영된다 "
                    "(docs/INSTALLATION_AND_USAGE.md §7.0.2 읽는 법 8)"
                )
        if src.get("volatile"):
            findings.append(
                f"claude-code marketplace `{src['marketplace']}` 의 소스가 **휘발 "
                f"경로**에 있다: {src.get('source')} — 지금은 존재하지만 OS 가 "
                "비우면 플러그인이 사라진다"
            )
        elif src.get("exists") is False:
            findings.append(
                f"claude-code marketplace `{src['marketplace']}` 의 소스가 존재하지 "
                f"않는다: {src.get('source')} — 설치 캐시가 멀쩡해도 하네스가 이 "
                "플러그인에 닿지 못한다"
            )
    for src in codex_sources:
        if not src["declared"]:
            findings.append(
                f"codex 가 marketplace `{src['marketplace']}` 를 통해 이 플러그인을 "
                "쓴다고 선언했는데 그 marketplace 의 source 가 config.toml 에 없다 — "
                "해석 불가"
            )
        elif not src["exists"]:
            findings.append(
                f"codex marketplace `{src['marketplace']}` 의 source 가 존재하지 "
                f"않는다: {src['source']} — 설치 캐시가 멀쩡해도 하네스가 이 "
                "플러그인에 닿지 못한다. docs/INSTALLATION_AND_USAGE.md §7.0 의 "
                "codex 절차로 다시 등록한다"
            )
        elif src["volatile"]:
            findings.append(
                f"codex marketplace `{src['marketplace']}` 의 source 가 **휘발 경로**에 "
                f"있다: {src['source']} — 지금은 존재하지만 OS 가 비우면 플러그인이 "
                "사라진다. 항구 경로(예: `~/.codex/local-marketplaces/`)에 풀고 "
                "`codex plugin marketplace add` 를 그쪽으로 다시 건다"
            )
    for c in behind:
        findings.append(
            f"{c['harness']} 설치본이 정본보다 **낮은 버전**이다 — 설치 "
            f"{c.get('installed_version')} < 정본 {c.get('canonical_version')}"
            + (f" (내용도 다름 {len(c['differs'])} / 없음 {len(c['missing'])})"
               if c.get("in_sync") is False else "")
            + ". 발행 뒤 이 호스트의 채널 재적용이 빠진 상태다 — docs/RELEASE.md §2.8 "
            "의 채널별 갱신 명령을 따른다"
        )
    for c in out_of_sync:
        if c in behind:
            continue
        findings.append(
            f"{c['harness']} 설치 사본의 내용이 정본과 다르다 — "
            f"다름 {len(c['differs'])} / 없음 {len(c['missing'])} "
            f"(설치 버전 {c.get('installed_version') or '알 수 없음'}, kit 과 같아도 내용은 다를 수 있다). "
            "복구는 docs/INSTALLATION_AND_USAGE.md §7.0.2 의 채널별 절차를 따른다"
        )
    return {
        "canonical_files": 0 if canonical is None else len(canonical),
        "canonical_error": error,
        "caches": caches,
        "out_of_sync": [c["harness"] for c in out_of_sync],
        # 읽히는 사본 중 정본보다 낮은 버전 (main-014). `out_of_sync` 와 겹칠 수
        # 있다 — 발견은 이쪽 한 줄로 합친다.
        "behind": [
            {
                "harness": c["harness"],
                "installed_version": c.get("installed_version"),
                "canonical_version": c.get("canonical_version"),
            }
            for c in behind
        ],
        # 선언에 없는 사본 — 갱신 뒤 남은 옛 버전 디렉터리가 여기 온다.
        "superseded": superseded,
        # 사본 0 인 채널 — 침묵으로 지우지 않는다 (main-003).
        "no_copy": no_copy,
        # 선언된 설치본이지만 **읽히지 않는** 사본 (main-006). 발견을 내지 않는
        # 대신 여기 남긴다 — 조용히 지우면 '잰 적 없음' 과 구분이 안 된다.
        "unserved": [
            {
                "harness": c["harness"],
                "path": c.get("path"),
                "installed_version": c.get("installed_version"),
                "in_sync": c.get("in_sync"),
            }
            for c in unserved
        ],
        # 사본에 닿는 **경유지** 상태 (main-004). 사본과 별개로 깨질 수 있다.
        "marketplace_sources": marketplace_sources,
        "findings": findings,
        # 사본을 두지 않는 채널은 내용 드리프트가 성립하지 않는다.
        "not_applicable": {
            "pi-dev": "경로 참조라 사본이 없다 — 원본이 곧 설치본이다",
        },
        # 이 절이 재는 것은 **파일이 같은가** 이지 **하네스가 그것을 실제로 노출하는가**
        # 가 아니다. 둘은 갈릴 수 있고 실제로 갈렸다 (2026-08-20 실측):
        # 설치본의 `skills/` 4종이 정본과 in-sync 였고 `claude plugin details` 도
        # `Skills (4)` 로 셌는데, **세션에는 그중 하나도 로드되지 않았다**
        # (`Unknown skill: standard-ai-workflow:doc-sync`).
        #
        # 재지 못하는 것을 통과로 세지 않는다 — `installable` 이 "설치 성공" 이
        # 아니듯, `in_sync` 도 "쓸 수 있음" 이 아니다 (main-019 와 같은 원칙).
        #
        # 이 미측정은 **한 칸 좁아졌다** (2026-08-20, main-009). 위 실측의 원인이
        # 규명됐기 때문이다: 충돌도 파손도 아니라 **호스트 프로세스가 설치보다
        # 먼저 시작했다**. 그 조건은 이제 잴 수 있고 `runtime_load` 절이 잰다.
        # 남는 미측정은 그 뒤의 한 칸 — 재시작이 최신이어도 하네스가 실제로
        # 노출하는지는 **실제 호출**로만 재진다.
        "declared_unmeasured": [
            "하네스가 이 사본을 실제로 세션에 노출하는지 — 파일 일치는 노출의 증거가 아니다 "
            "(2026-08-20 실측: in-sync + 인벤토리 4종인데 세션 로드 0종). "
            "원인 중 **설치보다 먼저 시작한 호스트**는 `runtime_load` 절이 재고, "
            "*어느 사본이 읽히는가* 는 `marketplace_sources` 의 소스 유형이 잰다 "
            "(2026-09-18, main-006). 남는 것은 그 뒤 한 칸 — 재시작이 최신이고 "
            "읽히는 사본이 in-sync 여도 **실제 호출**이 성공하는지는 이 탐침 밖이다",
            "`github` 등 원격 소스가 캐시 사본을 읽는다는 것은 **가정이다** — "
            "directory 소스는 2026-09-18 에 되주입으로 확정했지만(캐시에 넣은 마커가 "
            "새 프로세스에 안 보였다) 원격 소스는 이 호스트에서 재현할 수 없었다. "
            "그 셀을 확인으로 적지 않는다",
        ],
    }

#!/usr/bin/env python3
"""`plugin/` payload 가 **정본에서 생성된 파생물인가** (v1.1.9+).

## 왜 필요한가

플러그인 배포 전환 계획(`docs/planning/plugin-transition-plan-2026-08.md`)의 원칙 1은
"플러그인은 파생본이다" 이고, §5 리스크 표는 그 실패 모드를 이렇게 적어 뒀다:
**"플러그인 산출물이 손 편집으로 오염"**. 이 저장소는 그 실패를 이미 두 번 실측했다
— §11.1 명령의 손 사본 7곳, 그리고 MCP 도구 목록이 13개 중 10개에서 멈춰 있던 사본.
사본은 갈라지고, 갈라져도 아무 검사가 실패하지 않으면 아무도 모른다.

그래서 `plugin/` 은 `state.json` 과 같은 지위다 — **생성물**이고, 손으로 고치면
이 검사가 FAIL 한다.

## 판정 규칙 (19 case)

1. **디스크 == 생성물** — `render_agent_plugin()` 재생성 결과와 완전 일치.
   미등록 파일이 payload 안에 있어도 FAIL (손으로 끼워 넣은 파일을 잡는다).
2. **frontmatter 스키마** — agentskills.io / skill-lint 규칙 (유효한 YAML 매핑,
   `name` 은 1–64자 소문자 `[a-z0-9-]`, `description` 은 1–1024자).
3. **§11 이 실린다** — 각 SKILL.md 가 정본 §11.1 명령과 §11.2 계약을 담는다.
   메모리 갱신을 지시하면서 방법을 안 알려주면 에이전트가 손으로 쓴다.
4. **version == `workflow_kit.__version__`** — 릴리스 bump 와 어긋난 manifest 는
   marketplace 가 낡은 버전을 광고하게 만든다 (P4 에서 릴리스 게이트로 강제).
5. **mcp.json == registry 파생** — read-only bundle 서버 하나만, command/args 는
   `mcp_server_command()` 와 일치, write 도구는 payload 에 없다 (ADR-003 opt-in).
6. **렌더러에 규칙 리터럴 없음** — `plugin_payload.py` 가 §1·§3·§8·§11 문장을
   직접 들고 있으면 그건 사본이다.
7. **탐지기가 동작한다** — temp 사본을 오염시키면 1번이 실제로 FAIL 해야 한다.
8. **Claude Code 어댑터가 로드되는 형태** — `claude plugin details` 실측이 못박은
   계약을 코드로 고정한다 (관례 경로 `.mcp.json`, manifest 의 `mcpServers` 경로
   필드 금지, `..` 금지, hook 2종이 `wk` 부재를 검사).
9. **marketplace 가 payload 를 가리키고 버전이 동기** — `/plugin install` 경로.
10. **버전이 호출 시점에 결정된다** — bump→재생성 stale 함정. 디스크 대조(1번)는
    매번 새 프로세스라 이 자리를 못 잡는다 (P4 실측).
11. **릴리스 게이트가 플러그인 드리프트를 막는다** — 파이프라인은 판정만 하고
    쓰지 않는다 (bump 부수효과로 쓰면 원본 오염을 낳았다).
12. **설명 문장의 스킬 개수가 실제와 맞는다** — 사용자에게 가장 먼저 보이는
    문장인데 아무 검사도 보고 있지 않았다 (session-end 추가 시 실측).
13. **판정 대상이 작업 트리다** — 모듈이 로드된 위치를 보면 사본을 릴리스하며
    원본의 정합을 확인하게 된다 (P4 구현 중 실제로 냈던 사고의 뿌리).
14. **Antigravity 어댑터가 로드되는 형태다** — `agy plugin validate` 실측(2026-08-29)이
    못박은 계약 (루트 `mcp_config.json` = `mcp.json` 동일 사본, mcpServers 인식).
15. **goose/OpenCode snippet 이 방언 상수 파생이다** — 최상위 키·command 를 손으로
    적으면 그 사본만 낡는다. goose 는 실기 검증 미완 표기를 강제한다.
16. **Codex UI metadata가 각 skill에 있다** — `agents/openai.yaml`은 표시 이름,
    기본 prompt, 암시적 호출 정책을 모두 선언한다.
17. **Codex plugin manifest가 있다** — Codex marketplace가 읽는
    `.codex-plugin/plugin.json`이 skills 및 read-only MCP를 선언한다.
18. **Codex manifest 의 배포 신원이 packaging metadata 파생이다** — 저자 이메일과
    라이선스를 손으로 적으면 그 사본이 갈라진다 (실제로 `yklee@` 로 갈라졌다).
19. **Grok Build 가 훅을 로드하는 형태다** — 관례 경로 ``hooks/hooks.json`` 이
    Claude 어댑터 훅과 같고, SessionStart 탐침이 ``GROK.md`` 를 본다
    (TASK-011 실측: 이 파일이 없으면 ``provides.hooks=false``).
20. **pi.dev (pi-coding-agent) 어댑터가 로드되는 형태다** — pi 는 marketplace.json
    대신 npm/git 패키지 + ``pi`` manifest + ``pi-package`` keyword 로 갤러리에
    등록한다. ``pi.skills`` 경로가 실제 skill 집합과 일치하고, 각 SKILL.md
    description 은 [KO]+[EN] 이중 언어 (pi 시스템 프롬프트가 영어라 영문 매칭
    보장 필요)이며, MCP snippet 이 동봉되고 read-only alias 만 등록된다.

**한계**: Agent Plugins 1.0 (Claude Code 쪽) 의 선택 필드 전체 스펙은 아직 원문
확인이 안 됐다 (2026-08-06 출범). 이 검사는 계획 §3-P1 이 명시한 3필드
(name/version/description)를 **고정**한다 — 스펙 확인 후 필드를 늘릴 때 이 검사가
먼저 FAIL 하므로, 갱신이 명시 task 를 거치게 된다 (계획 §5 리스크 완화
"스키마를 fixture 로 고정").

Codex 쪽(`.codex-plugin/plugin.json`)은 사정이 다르다 — 원문을 확인했다.
Codex CLI 가 번들하는 `plugin-creator` 스킬의
`references/plugin-json-spec.md` 가 field guide 이고, 같은 번들의
`scripts/validate_plugin.py` 가 외부 검증기다 (codex-cli 0.143.0). 실기 로드도
실측했다 — `render_codex_manifest` docstring 참조. 이 검사는 CI 에 codex 가 없어도
돌아야 하므로 codex 를 부르지 않는다: **구조와 파생만** 본다 (case 16·17·18).
codex 를 쓴 실측은 재현 절차를 docstring 에 남기는 방식으로 고정한다.

Cross-ref: `workflow_kit/plugin_payload.py`, `docs/planning/plugin-transition-plan-2026-08.md` §3-P1.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
sys.path.insert(0, str(SOURCE_ROOT))

from workflow_kit import __version__ as KIT_VERSION  # noqa: E402
from workflow_kit.common.kit_invocation import (  # noqa: E402
    kit_subcommand,
    posix_interpreter_probe,
    posix_kit_call,
    posix_kit_found,
)
from workflow_kit.common.standard_rules import find_memory_command, load_standard_rules  # noqa: E402
from workflow_kit.plugin_payload import (  # noqa: E402
    CLAUDE_CODE_HOOKS_RELPATH,
    CLAUDE_CODE_MANIFEST_RELPATH,
    CLAUDE_CODE_MCP_RELPATH,
    GROK_HOOKS_RELPATH,
    CODEX_MANIFEST_RELPATH,
    ANTIGRAVITY_MCP_RELPATH,
    GOOSE_SNIPPET_RELPATH,
    KIT_PLUGIN_CHANNEL,
    MARKETPLACE_RELPATH,
    MINIMAX_MANIFEST_RELPATH,
    OPENCODE_SNIPPET_RELPATH,
    PAYLOAD_DIRNAME,
    PAYLOAD_MCP_BRIDGE,
    PAYLOAD_MCP_BUNDLE,
    PLUGIN_AUTHOR,
    PLUGIN_NAME,
    PLUGIN_SKILLS,
    default_payload_root,
    default_repo_root,
    diff_payload,
    diff_repo_plugin_files,
    render_agent_plugin,
    render_marketplace_manifest,
    render_repo_plugin_files,
    write_agent_plugin,
)

REQUIRES_QUIET_REPO = True
"""이 check 는 **원본 저장소의 산출물을 byte 대조**한다 (case 1·11·13) — 전역 상태
관찰이다. 병렬 구간에서 다른 check 의 transient write 와 race 하면 위양성이 난다.
CLAUDE.md 의 `REQUIRES_QUIET_REPO` 규약 그대로 정숙 구간에서 돈다.

실제로 그 race 는 실재한다: 릴리스 검사 여럿이 원본 `pyproject.toml` 의 version 을
bump 했다 되돌리고 (실측: 1.1.8 → 1.1.9 → 1.1.8, 왕복 86ms), case 1 의 재생성은
그 version 을 **호출 시점에** 읽는다 (P4 의 `current_kit_version()`).
"""

PAYLOAD_ROOT = default_payload_root()
RENDERER = SOURCE_ROOT / "workflow_kit" / "plugin_payload.py"
NAME_RE = re.compile(r"^(?!-)(?!.*--)[a-z0-9-]{1,64}(?<!-)$")

#: manifest 가 선언해도 되는 필드 — 계획 §3-P1 의 계약. 스펙 확인 전까지 고정.
MANIFEST_FIELDS = {"name", "version", "description"}

#: payload 가 MCP command 를 고정하는 플랫폼.
#:
#: payload 는 **체크인되는 산출물**이라 렌더 호스트와 무관하게 같은 내용이어야 한다
#: (해시로 드리프트를 재므로 호스트마다 command 가 갈리면 그 비교가 무너진다).
#: 그래서 payload 렌더러는 `platform="posix"` 를 명시해 고정한다
#: (`workflow_kit/plugin_payload.py` · `workflow_kit/common/python_launcher.py` 참조).
#:
#: 기대값도 **같은 고정**으로 파생해야 한다 — 호스트 기본값으로 재면 Windows 에서만
#: `python` vs payload 의 `python3` 으로 갈려 3개 case 가 red 가 된다 (2026-10-31 실측).
#: 여기서 파생하지 않으면 payload 가 손으로 적은 값과 같아져 검사 목적을 잃는다 —
#: 기대값은 정본 함수(`mcp_server_command`) 가 만든 값이어야 한다.
PAYLOAD_MCP_PLATFORM = "posix"

FAILURES: list[str] = []


def _expected_payload_mcp_command() -> list[str]:
    """payload 가 실어야 하는 MCP command — 정본 함수에서 **파생**한다.

    `mcp_server_command` 를 플랫폼 고정으로 호출할 뿐이다. 직접 배열을 적으면
    entry-point 모듈명이 바뀔 때 이 검사가 못 잡는다 (파생 규칙의 존재 이유).
    """
    from workflow_kit.bootstrap_lib.mcp import mcp_server_command

    return mcp_server_command(
        PAYLOAD_MCP_BRIDGE, PAYLOAD_MCP_BUNDLE, platform=PAYLOAD_MCP_PLATFORM
    )


def _record(name: str, ok: bool, detail: str = "") -> None:
    print(f"\n[{name}]")
    if ok:
        print("  PASS" + (f": {detail}" if detail else ""))
    else:
        print(f"  FAIL: {detail}")
        FAILURES.append(name)


def _yaml():
    try:
        import yaml  # noqa: PLC0415
    except ImportError:
        return None
    return yaml


def _skill_frontmatter(text: str) -> str | None:
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    return m.group(1) if m else None


def test_payload_matches_generator() -> None:
    """1) 디스크의 산출물(payload + 어댑터 + marketplace)이 재생성 결과와 같은가."""
    if not PAYLOAD_ROOT.is_dir():
        _record(
            "test_payload_matches_generator",
            False,
            f"{PAYLOAD_ROOT.relative_to(REPO_ROOT)} 부재 — "
            "`python3 -m workflow_kit.plugin_payload --apply` 로 생성한다",
        )
        return
    problems = diff_repo_plugin_files(default_repo_root())
    _record(
        "test_payload_matches_generator",
        not problems,
        "; ".join(problems[:5]) if problems else f"산출물 {len(render_repo_plugin_files())}개 일치",
    )


def test_skill_frontmatter_valid() -> None:
    """2) SKILL.md frontmatter 가 agentskills.io 규칙을 지키는가."""
    yaml = _yaml()
    if yaml is None:
        _record("test_skill_frontmatter_valid", False, "PyYAML 부재 — dev extra 에 선언돼 있어야 한다")
        return
    payload = render_agent_plugin()
    problems: list[str] = []
    slugs = {spec.slug for spec in PLUGIN_SKILLS}
    seen: set[str] = set()
    for relpath, content in payload.items():
        if not relpath.endswith("SKILL.md"):
            continue
        fm = _skill_frontmatter(content)
        if fm is None:
            problems.append(f"{relpath}: frontmatter 없음")
            continue
        try:
            data = yaml.safe_load(fm)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{relpath}: YAML 파싱 실패 {type(e).__name__}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{relpath}: frontmatter 가 매핑이 아니다")
            continue
        name = data.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            problems.append(f"{relpath}: name 형식 위반 {name!r}")
        else:
            seen.add(name)
            if not relpath.startswith(f"skills/{name}/"):
                problems.append(f"{relpath}: name({name}) 과 디렉터리가 어긋난다")
        desc = data.get("description")
        if not isinstance(desc, str) or not 1 <= len(desc) <= 1024:
            problems.append(f"{relpath}: description 누락 또는 길이 위반")
    if seen != slugs:
        problems.append(f"스킬 집합 불일치: 선언 {sorted(slugs)} vs 산출 {sorted(seen)}")
    _record(
        "test_skill_frontmatter_valid",
        not problems,
        "; ".join(problems[:5]) if problems else f"스킬 {len(seen)}종 frontmatter 유효",
    )


def test_codex_skill_metadata() -> None:
    """Codex skill 목록/칩을 위한 agents/openai.yaml이 모든 skill에 있는가."""
    yaml = _yaml()
    if yaml is None:
        # 같은 파일의 case 2 와 같은 판정이다 — PyYAML 은 dev extra 에 선언돼 있고,
        # 없으면 "검사를 못 돌린 것"이지 "통과"가 아니다. 처음 이 case 는 여기서
        # `continue` 로 조용히 넘어가 PyYAML 부재 환경에서 fail-open 이었다.
        _record("test_codex_skill_metadata", False, "PyYAML 부재 — dev extra 에 선언돼 있어야 한다")
        return
    payload = render_agent_plugin()
    problems: list[str] = []
    for spec in PLUGIN_SKILLS:
        relpath = f"skills/{spec.slug}/agents/openai.yaml"
        content = payload.get(relpath)
        if content is None:
            problems.append(f"{relpath} 누락")
            continue
        metadata = yaml.safe_load(content)
        interface = metadata.get("interface", {}) if isinstance(metadata, dict) else {}
        if not all(interface.get(key) for key in ("display_name", "short_description", "default_prompt")):
            problems.append(f"{relpath} interface 필드 누락")
        elif f"${spec.slug}" not in str(interface["default_prompt"]):
            problems.append(f"{relpath} default_prompt에 ${spec.slug} 호출이 없다")
        if metadata.get("policy", {}).get("allow_implicit_invocation") is not True:
            problems.append(f"{relpath} allow_implicit_invocation=true 누락")
    _record(
        "test_codex_skill_metadata",
        not problems,
        "; ".join(problems[:4]) if problems else f"Codex metadata {len(PLUGIN_SKILLS)}개 skill 일치",
    )


def test_codex_plugin_manifest() -> None:
    """Codex marketplace/install surface의 manifest를 검증한다."""
    payload = render_agent_plugin()
    manifest = json.loads(payload[CODEX_MANIFEST_RELPATH])
    problems: list[str] = []
    if manifest.get("name") != PLUGIN_NAME:
        problems.append("Codex manifest name 불일치")
    if manifest.get("version") != KIT_VERSION:
        problems.append("Codex manifest version 불일치")
    if manifest.get("skills") != "./skills/":
        problems.append("Codex manifest skills 경로 불일치")
    if manifest.get("mcpServers") != f"./{CLAUDE_CODE_MCP_RELPATH}":
        problems.append("Codex manifest read-only MCP 경로 불일치")
    interface = manifest.get("interface", {})
    if not all(interface.get(key) for key in ("displayName", "shortDescription", "longDescription", "developerName", "category")):
        problems.append("Codex manifest interface 필수 필드 누락")
    _record(
        "test_codex_plugin_manifest",
        not problems,
        "; ".join(problems) if problems else "Codex manifest + skills + read-only MCP 선언",
    )


def test_codex_manifest_identity_derived() -> None:
    """18) Codex manifest 의 배포 신원이 packaging metadata 파생인가.

    첫 Codex manifest 는 저자 이메일을 손으로 적었고 `yklee@…` — 정본
    (`pyproject [project].authors[0].email`) 의 `ykylee@…` 에서 `y` 하나가
    빠진 채 배포 payload 까지 갔다. 사본이 갈라진 것을 아무도 보지 못했다.
    이 case 는 **pyproject 를 직접 읽어** 대조한다 — 렌더러가 쓰는 helper 로
    대조하면 helper 가 틀렸을 때 같이 틀린다 (자기 자신과의 비교).
    """
    if sys.version_info >= (3, 11):
        import tomllib  # noqa: PLC0415
    else:  # pragma: no cover
        import tomli as tomllib  # noqa: PLC0415
    with (SOURCE_ROOT / "pyproject.toml").open("rb") as f:
        project = tomllib.load(f)["project"]
    manifest = json.loads(render_agent_plugin()[CODEX_MANIFEST_RELPATH])
    problems: list[str] = []
    if manifest["author"].get("email") != project["authors"][0]["email"]:
        problems.append(
            f"author.email {manifest['author'].get('email')!r} != pyproject {project['authors'][0]['email']!r}"
        )
    if manifest.get("license") != project["license"]:
        problems.append(f"license {manifest.get('license')!r} != pyproject {project['license']!r}")
    if manifest["author"].get("url") != f"https://github.com/{PLUGIN_AUTHOR['name']}":
        problems.append(f"author.url 이 PLUGIN_AUTHOR 파생이 아니다: {manifest['author'].get('url')!r}")
    _record(
        "test_codex_manifest_identity_derived",
        not problems,
        "; ".join(problems) if problems else "author.email / license / author.url 이 정본 파생",
    )


def test_skills_carry_memory_section() -> None:
    """3) 각 SKILL.md 가 정본 §11 명령·계약을 담는가."""
    rules = load_standard_rules(SOURCE_ROOT)
    payload = render_agent_plugin(rules)
    memory_cmd = rules.memory_commands[0][1]
    contract_probe = rules.parse_contract[0]
    problems: list[str] = []
    for relpath, content in payload.items():
        if not relpath.endswith("SKILL.md"):
            continue
        if memory_cmd not in content:
            problems.append(f"{relpath}: §11.1 갱신 명령 누락")
        if contract_probe not in content:
            problems.append(f"{relpath}: §11.2 파싱 계약 누락")
    _record(
        "test_skills_carry_memory_section",
        not problems,
        "; ".join(problems[:5]) if problems else "스킬 전부 §11 명령 + 계약 포함",
    )


def test_manifest_version_matches_kit() -> None:
    """4) plugin.json 이 kit 버전과 계약 필드를 지키는가."""
    manifest = json.loads(render_agent_plugin()["plugin.json"])
    problems: list[str] = []
    if set(manifest) != MANIFEST_FIELDS:
        problems.append(
            f"필드 집합 {sorted(manifest)} != 계약 {sorted(MANIFEST_FIELDS)} "
            "(Agent Plugins 스펙 확인 후 명시 task 로만 늘린다 — 계획 §5)"
        )
    if manifest.get("version") != KIT_VERSION:
        problems.append(f"version {manifest.get('version')!r} != __version__ {KIT_VERSION!r}")
    if not manifest.get("description"):
        problems.append("description 이 비어 있다")
    _record(
        "test_manifest_version_matches_kit",
        not problems,
        "; ".join(problems[:3]) if problems else f"manifest 3필드 + version {KIT_VERSION}",
    )


def test_mcp_matches_read_only_bundle() -> None:
    """5) mcp.json 이 registry 의 read-only bundle 파생인가."""
    from workflow_kit.bootstrap_lib.mcp import (
        MCP_SERVER_ALIAS,
        MCP_WRITE_SERVER_ALIAS,
    )
    from workflow_kit.server.read_only_registry import tool_specs_for_bundle

    config = json.loads(render_agent_plugin()["mcp.json"])
    servers = config.get("mcpServers", {})
    problems: list[str] = []
    if set(servers) != {MCP_SERVER_ALIAS}:
        problems.append(f"서버 alias {sorted(servers)} != {{{MCP_SERVER_ALIAS}}}")
    if MCP_WRITE_SERVER_ALIAS in servers:
        problems.append(
            f"write bundle({MCP_WRITE_SERVER_ALIAS}) 이 payload 에 실렸다 — "
            "파일을 바꾸는 도구는 명시 opt-in 이다 (ADR-003)"
        )
    entry = servers.get(MCP_SERVER_ALIAS, {})
    expected = _expected_payload_mcp_command()
    if [entry.get("command"), *entry.get("args", [])] != expected:
        problems.append(f"command/args 가 mcp_server_command 파생이 아니다: {entry.get('args')}")
    if not tool_specs_for_bundle(PAYLOAD_MCP_BUNDLE):
        problems.append(f"registry 의 {PAYLOAD_MCP_BUNDLE} bundle 이 비었다")
    if any(not spec.read_only for spec in tool_specs_for_bundle(PAYLOAD_MCP_BUNDLE)):
        problems.append("read-only bundle 에 write 도구가 섞였다 — registry 선언을 확인하라")
    _record(
        "test_mcp_matches_read_only_bundle",
        not problems,
        "; ".join(problems[:3])
        if problems
        else f"read-only bundle {len(tool_specs_for_bundle(PAYLOAD_MCP_BUNDLE))}개 도구, write 미탑재",
    )


def test_renderer_has_no_rule_literals() -> None:
    """6) 렌더러가 규칙 문장을 직접 들고 있지 않은가."""
    rules = load_standard_rules(SOURCE_ROOT)
    src = RENDERER.read_text(encoding="utf-8")
    literals = [
        *rules.principles,
        *rules.parse_contract,
        rules.close_order,
        *(cmd for _, cmd in rules.memory_commands),
    ]
    hits = [text for text in literals if text in src]
    _record(
        "test_renderer_has_no_rule_literals",
        not hits,
        f"규칙 리터럴 사본 {hits[:2]} — 정본 파생 함수를 거쳐야 한다"
        if hits
        else f"리터럴 사본 0건 ({len(literals)}개 문장 대조)",
    )


def test_detector_catches_drift() -> None:
    """7) 오염을 실제로 잡는가 (temp 사본에서 실증 — 저장소는 건드리지 않는다)."""
    payload = render_agent_plugin()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "plugin"
        write_agent_plugin(root, payload)
        if diff_payload(root, payload):
            _record("test_detector_catches_drift", False, "갓 생성한 payload 가 이미 드리프트로 판정된다")
            return

        # (a) 손 편집
        target = root / "skills" / PLUGIN_SKILLS[0].slug / "SKILL.md"
        target.write_text(target.read_text(encoding="utf-8") + "\n손으로 덧붙인 줄\n", encoding="utf-8")
        if not diff_payload(root, payload):
            _record("test_detector_catches_drift", False, "손 편집을 검출하지 못했다")
            return
        write_agent_plugin(root, payload)

        # (b) 파일 삭제
        (root / "plugin.json").unlink()
        if not diff_payload(root, payload):
            _record("test_detector_catches_drift", False, "파일 삭제를 검출하지 못했다")
            return
        write_agent_plugin(root, payload)

        # (c) 미등록 파일 끼워 넣기
        (root / "skills" / "hand-written" / "SKILL.md").parent.mkdir(parents=True, exist_ok=True)
        (root / "skills" / "hand-written" / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        if not diff_payload(root, payload):
            _record("test_detector_catches_drift", False, "미등록 파일을 검출하지 못했다")
            return
        shutil.rmtree(root / "skills" / "hand-written")

        if diff_payload(root, payload):
            _record("test_detector_catches_drift", False, "복원 후에도 드리프트가 남는다")
            return
    _record("test_detector_catches_drift", True, "손 편집 / 삭제 / 미등록 파일 3종 전부 검출")


def test_claude_code_adapter() -> None:
    """8) Claude Code 어댑터가 **로드되는 형태**인가 (실측으로 고정한 계약).

    `claude plugin details` 실측이 두 가지를 못박았다:
    - manifest 에 ``mcpServers`` 경로 필드를 선언하면 validate 는 통과하지만
      서버가 **로드되지 않는다** (인벤토리 0). 관례 경로 `.mcp.json` 만 잡힌다.
    - 경로 필드의 ``..`` 는 거부된다 → 플러그인 루트 = payload 루트.
    """
    payload = render_agent_plugin()
    problems: list[str] = []

    manifest = json.loads(payload[CLAUDE_CODE_MANIFEST_RELPATH])
    if manifest.get("name") != PLUGIN_NAME or manifest.get("version") != KIT_VERSION:
        problems.append(f"manifest name/version 불일치: {manifest.get('name')} {manifest.get('version')}")
    if not manifest.get("author"):
        problems.append("author 누락 — `claude plugin validate --strict` 가 경고를 에러로 올린다")
    if "mcpServers" in manifest:
        problems.append(
            "manifest 에 mcpServers 경로 필드가 있다 — validate 는 통과하지만 "
            "로더가 무시한다 (실측: 인벤토리 MCP servers 0). 관례 경로 .mcp.json 을 쓴다"
        )
    for key, value in manifest.items():
        if isinstance(value, str) and ".." in value:
            problems.append(f"{key} 에 '..' 경로 — Claude Code 가 traversal 로 거부한다")

    if payload.get(CLAUDE_CODE_MCP_RELPATH) != payload.get("mcp.json"):
        problems.append(f"{CLAUDE_CODE_MCP_RELPATH} 와 mcp.json 의 내용이 다르다 — 같은 렌더러 파생이어야 한다")

    hooks = json.loads(payload[CLAUDE_CODE_HOOKS_RELPATH]).get("hooks", {})
    # 세션 경계 2종 + compact 중계 2종 (ADR-030 — PreCompact / PostCompact, 재주입은
    # SessionStart 의 matcher=compact 그룹) + 워크벤치 응답 반영 2종 (PostToolUse / UserPromptSubmit,
    # TASK-2026-11-16-main-014 — 동작은 check_workbench_inbox_hook 이 잰다). 중계 hook 의 파생은 check_compact_relay case 11.
    expected_events = {"SessionStart", "SessionEnd", "PreCompact", "PostCompact", "PostToolUse", "UserPromptSubmit"}
    if set(hooks) != expected_events:
        problems.append(f"hook 이벤트 {sorted(hooks)} != {sorted(expected_events)}")
    rules = load_standard_rules(SOURCE_ROOT)
    # 표의 **마지막 행**을 재생성 명령으로 가정하던 자리 (2026-08-14 실측: §11.1 에
    # 행을 하나 추가하자 깨졌다). 위치가 아니라 **목적**으로 찾는다 — 렌더러가
    # 쓰는 것과 같은 정본 helper 다.
    refresh_cmd = find_memory_command(rules, "Regenerate state.json")
    # hook 은 `wk` 실행 파일 대신 탐침으로 고른 해석기로 kit 모듈을 부른다 (TASK-2026-10-02-main-007 —
    # Windows 의 wk.exe 는 서명 없는 설치별 런처라 평판 기반 백신이 막는다).
    refresh_call = posix_kit_call(kit_subcommand(refresh_cmd))
    probe = posix_interpreter_probe()

    def _commands(event: str) -> list[str]:
        return [
            entry.get("command", "")
            for matcher in hooks.get(event, [])
            for entry in matcher.get("hooks", [])
        ]

    # kit 를 부르거나 그 부재를 알리는 hook 은 해석기 탐침을 가진다 (원칙 4).
    end_cmds = [cmd for cmd in _commands("SessionEnd") if refresh_call in cmd]
    if not end_cmds:
        problems.append(f"SessionEnd 가 §11.1 재생성 명령({refresh_cmd})을 부르지 않는다")
    notice_cmds = [
        cmd for cmd in _commands("SessionStart")
        if "installed was found" in cmd and f"{posix_kit_found()} ||" in cmd
    ]
    if not notice_cmds:
        problems.append("SessionStart 에 kit 해석기 부재 안내 hook 이 없다")
    if not all(cmd.startswith(probe) for cmd in end_cmds + notice_cmds):
        problems.append("kit 를 다루는 hook 에 해석기 탐침이 없다 — 조용한 실패 금지 (계획 원칙 4)")
    # `wk` 실행 파일을 직접 부르는 hook 이 다시 생기면 Windows 에서 백신에 막힌다.
    bare_wk = [
        cmd for event in hooks for cmd in _commands(event)
        if re.search(r"(^|[\s;&|{(])wk\s", cmd)
    ]
    if bare_wk:
        problems.append(f"hook 이 `wk` 실행 파일을 부른다 (main-007): {bare_wk[:2]}")

    # 조건부 규칙 주입 (TASK-2026-08-13-main-003) — P5 실측(hook stdout 주입 성립)의
    # 실채널. 진입점 마커가 있으면 생략해야 한다 (이중 주입 방지).
    from workflow_kit.common.standard_rules import GENERATED_MARKER, render_entrypoint_rules
    from workflow_kit.plugin_payload import CLAUDE_CODE_RULES_RELPATH

    probe = GENERATED_MARKER.split("—")[0].removeprefix("<!--").strip()
    inject_cmds = [cmd for cmd in _commands("SessionStart") if "CLAUDE_PLUGIN_ROOT" in cmd]
    if len(inject_cmds) != 1:
        problems.append(f"규칙 주입 hook 이 {len(inject_cmds)}개 — SessionStart 에 정확히 1개여야 한다")
    else:
        inject = inject_cmds[0]
        if probe not in inject:
            problems.append("주입 hook 이 생성 마커 탐침을 쓰지 않는다 — 항상 이중 주입이 된다")
        if CLAUDE_CODE_RULES_RELPATH not in inject:
            problems.append(f"주입 hook 이 {CLAUDE_CODE_RULES_RELPATH} 를 cat 하지 않는다")
        if "CLAUDE.md" not in inject or ".claude/CLAUDE.md" not in inject:
            problems.append("주입 hook 이 Claude Code 자동 read 진입점 2종을 확인하지 않는다")
    rules_doc = payload.get(CLAUDE_CODE_RULES_RELPATH, "")
    if render_entrypoint_rules(rules) not in rules_doc:
        problems.append(f"{CLAUDE_CODE_RULES_RELPATH} 가 진입점 규칙 블록 파생이 아니다")

    _record(
        "test_claude_code_adapter",
        not problems,
        "; ".join(problems[:4])
        if problems
        else "manifest 계약 + hooks(세션 경계 + 조건부 규칙 주입) + .mcp.json == mcp.json",
    )


def test_marketplace_manifest() -> None:
    """9) marketplace 가 payload 를 가리키고 버전이 동기인가."""
    market = json.loads(render_marketplace_manifest())  # 렌더러 계약 — 채널을 내는 줄(1.x)이 쓴다
    problems: list[str] = []
    if not market.get("description"):
        problems.append("description 누락 — `validate --strict` 가 경고를 에러로 올린다")
    if not market.get("owner"):
        problems.append("owner 누락")
    entries = market.get("plugins", [])
    if len(entries) != 1:
        problems.append(f"plugins 항목 {len(entries)}개 — 1개여야 한다")
    else:
        entry = entries[0]
        if entry.get("source") != f"./{PAYLOAD_DIRNAME}":
            problems.append(f"source {entry.get('source')!r} 가 payload 를 가리키지 않는다")
        if entry.get("version") != KIT_VERSION:
            problems.append(f"version {entry.get('version')!r} != __version__ {KIT_VERSION!r}")
        if entry.get("name") != PLUGIN_NAME:
            problems.append(f"name {entry.get('name')!r} != {PLUGIN_NAME!r}")
    _record(
        "test_marketplace_manifest",
        not problems,
        "; ".join(problems[:3]) if problems else f"marketplace → ./{PAYLOAD_DIRNAME}, version {KIT_VERSION}",
    )


#: 버전 문자열을 **복사해 담는** 산출물. bump 를 따라가야 하는 것이 정확히 이 3장
#: + marketplace 다 (gemini-extension.json 은 2026-08-29 gemini-cli 지원 종료로 은퇴).
VERSION_BEARING_RELPATHS = (
    f"{PAYLOAD_DIRNAME}/plugin.json",
    f"{PAYLOAD_DIRNAME}/{CODEX_MANIFEST_RELPATH}",
    f"{PAYLOAD_DIRNAME}/{CLAUDE_CODE_MANIFEST_RELPATH}",
    # MiniMax manifest — 채널이 셋이 됐으므로 버전 경로도 셋이다
    # (TASK-2026-10-02-main-009). 여기 빠뜨리면 게이트는 4장만 세고
    # MiniX 매니페스트의 버전 드리프트를 놓친다 — 게이트가 조용히 약해지는 방향이
    # 그 반대라 이 리스트는 **반드시** 따라 늘린다.
    f"{PAYLOAD_DIRNAME}/{MINIMAX_MANIFEST_RELPATH}",
    MARKETPLACE_RELPATH,
)

#: 저장소에 실제로 있는 것 — 채널을 내지 않는 줄(2.0)은 marketplace 가 없다 (R16.6). 디스크 대조 · 게이트 검출 수는 이것으로.
ON_DISK_VERSION_BEARING_RELPATHS = tuple(r for r in VERSION_BEARING_RELPATHS if r != MARKETPLACE_RELPATH or KIT_PLUGIN_CHANNEL)


def test_channel_decision_marketplace() -> None:
    """9b) 채널 판단 (R16.6 · Q10) — 2.0 줄은 marketplace 를 내지 않고, 남은 사본을 drift 로 본다.

    ``KIT_PLUGIN_CHANNEL`` 하나가 정한다. 참(1.x)이면 렌더 묶음에 marketplace 가 있고 저장소에 있어야 한다.
    거짓(2.0)이면 묶음에 없고, 저장소 사본에 marketplace 가 있으면 '미등록 파일' 이다.
    """
    import shutil
    import tempfile

    files = render_repo_plugin_files()
    on_disk = (default_repo_root() / MARKETPLACE_RELPATH).is_file()
    problems: list[str] = []
    if KIT_PLUGIN_CHANNEL != (MARKETPLACE_RELPATH in files):
        problems.append(f"채널={KIT_PLUGIN_CHANNEL} 인데 렌더 묶음의 marketplace={MARKETPLACE_RELPATH in files}")
    if KIT_PLUGIN_CHANNEL != on_disk:
        problems.append(f"채널={KIT_PLUGIN_CHANNEL} 인데 저장소의 marketplace 있음={on_disk}")
    if not KIT_PLUGIN_CHANNEL:
        with tempfile.TemporaryDirectory(prefix="channel-") as d:
            root = Path(d)
            for rel, content in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(content, encoding="utf-8")
            clean = diff_repo_plugin_files(root, files)
            (root / MARKETPLACE_RELPATH).parent.mkdir(parents=True, exist_ok=True)
            (root / MARKETPLACE_RELPATH).write_text(render_marketplace_manifest(), encoding="utf-8")
            stray = diff_repo_plugin_files(root, files)
            shutil.rmtree(root / ".claude-plugin")
        if clean:
            problems.append(f"깨끗한 사본이 drift: {clean[:3]}")
        if f"미등록 파일: {MARKETPLACE_RELPATH}" not in stray:
            problems.append(f"남은 marketplace 를 drift 로 못 봤다: {stray[:3]}")
    _record("test_channel_decision_marketplace", not problems, "; ".join(problems) or f"채널={KIT_PLUGIN_CHANNEL}")


def test_version_resolved_at_call_time() -> None:
    """10) 버전이 **호출 시점**에 결정되는가 (bump→재생성 stale 함정).

    P4 실측(TASK-2026-08-12-main-017)이 잡은 자리다. 버전이 두 겹으로 굳어 있었다:
    ``workflow_kit.__version__`` 은 import 시점 1회 파싱이고, 렌더러의
    ``version: str = KIT_VERSION`` 기본 인자는 **함수 정의 시점** 고정이다. 그래서
    릴리스 파이프라인이 한 프로세스에서 bump 한 뒤 재생성하면 낡은 버전이 조용히
    박힌다 — 실측에서 ``__version__`` 을 바꿔도 재생성 결과는 bump 이전 값이었다.

    검사는 매번 새 프로세스라 **디스크 대조(case 1)로는 영영 안 잡힌다.** 그래서
    호출 시점 결정 자체를 판정한다: :func:`current_kit_version` 을 갈아끼우면
    재생성 결과가 따라와야 한다. 기본 인자 고정이 되살아나면 여기서 FAIL 한다.
    """
    import workflow_kit.plugin_payload as pp

    sentinel = "v0.0.0-callsite"
    original = pp.current_kit_version
    try:
        pp.current_kit_version = lambda: sentinel  # type: ignore[assignment]
        rendered = pp.render_repo_plugin_files()
        rendered.setdefault(MARKETPLACE_RELPATH, pp.render_marketplace_manifest())
    finally:
        pp.current_kit_version = original  # type: ignore[assignment]

    problems: list[str] = []
    for relpath in VERSION_BEARING_RELPATHS:
        doc = json.loads(rendered[relpath])
        found = doc["plugins"][0]["version"] if relpath == MARKETPLACE_RELPATH else doc["version"]
        if found != sentinel:
            problems.append(
                f"{relpath}: {found!r} != {sentinel!r} — 버전이 import/정의 시점에 굳었다"
            )

    # 명시 인자 경로도 같은 3장을 덮어야 한다 (파이프라인이 쓰는 계약).
    explicit = render_repo_plugin_files(version="v0.0.0-explicit")
    explicit.setdefault(MARKETPLACE_RELPATH, render_marketplace_manifest("v0.0.0-explicit"))
    for relpath in VERSION_BEARING_RELPATHS:
        doc = json.loads(explicit[relpath])
        found = doc["plugins"][0]["version"] if relpath == MARKETPLACE_RELPATH else doc["version"]
        if found != "v0.0.0-explicit":
            problems.append(f"{relpath}: 명시 version 인자가 반영되지 않는다 ({found!r})")

    _record(
        "test_version_resolved_at_call_time",
        not problems,
        "; ".join(problems[:3])
        if problems
        else f"manifest {len(VERSION_BEARING_RELPATHS)}장이 호출 시점 버전을 따른다",
    )


def test_release_gate_catches_plugin_drift() -> None:
    """11) 릴리스 파이프라인이 플러그인 정합을 **보고하고, 게이트가 막는가**.

    manifest 3장은 pyproject version 을 복사해 담으므로, 어긋난 채 릴리스하면
    marketplace 가 낡은 버전을 광고한다 (v1.1.7 stamp 누락 동형).

    **파이프라인은 쓰지 않는다** — 이게 소유자 판정이다 (2026-08-12). 처음에는
    bump 가 곧바로 재생성하게 짰는데, 릴리스 검사 여럿이 *원본 저장소*에서 bump 를
    apply 한 뒤 되돌리고 (실측: pyproject 가 86ms 만에 1.1.8→1.1.9→1.1.8) 그 복원은
    플러그인을 모른다 — manifest 만 낡은 채 남아 전량 검사가 매번 FAIL 했다. 그래서
    `state.json` 과 같은 규율로 바꿨다: 생성물은 사람이 명령으로 재생성하고,
    **게이트가 정합을 강제한다.**

    그래서 이 case 가 고정하는 것은 셋이다: ①bump 3경로가 상태를 보고한다
    ②파이프라인 어디에도 플러그인 **쓰기**가 없다 ③`cmd_validate` 가 어긋남을
    ``ok=False`` 로 낸다.
    """
    from workflow_kit.tools import release_pipeline as rp

    src = (SOURCE_ROOT / "workflow_kit" / "tools" / "release_pipeline.py").read_text(encoding="utf-8")
    lines = src.splitlines()
    problems: list[str] = []

    # ① bump 3경로가 정합을 보고한다.
    call_lines = [
        i for i, line in enumerate(lines)
        if "write_workflow_kit_version(" in line and not line.lstrip().startswith("def ")
    ]
    for i in call_lines:
        if "plugin_payload_status(" not in "\n".join(lines[i : i + 12]):
            problems.append(
                f"release_pipeline.py:{i + 1} 의 bump 뒤에 plugin_payload_status 보고가 없다"
            )
    if not call_lines:
        problems.append("bump 호출 지점을 찾지 못했다 — 검사가 낡았다")

    # ② 파이프라인은 플러그인 산출물을 쓰지 않는다 (오염 재발 차단).
    for writer in ("write_repo_plugin_files", "write_agent_plugin"):
        if writer in src:
            problems.append(
                f"release_pipeline.py 가 {writer} 를 부른다 — 파이프라인은 판정만 한다"
            )

    # ③ 게이트가 어긋남을 잡는다 + 판정이 원본을 건드리지 않는다.
    before = {
        rel: (default_repo_root() / rel).read_bytes() for rel in ON_DISK_VERSION_BEARING_RELPATHS
    }
    drifted = rp.plugin_payload_status("v0.0.0-gatetest")
    if not drifted.get("ok"):
        problems.append(f"판정 실패: {drifted.get('error')}")
    else:
        if drifted.get("in_sync"):
            problems.append("다른 버전인데 in_sync=True — 게이트가 못 잡는다")
        if drifted.get("drifted_count") != len(ON_DISK_VERSION_BEARING_RELPATHS):
            problems.append(
                f"{drifted.get('drifted_count')}장을 짚었다 — "
                f"버전 담은 {len(ON_DISK_VERSION_BEARING_RELPATHS)}장이어야 한다"
            )
        if not drifted.get("fix"):
            problems.append("fix 명령이 비어 있다 — 어긋났을 때 무엇을 하라는 안내가 없다")

    in_sync = rp.plugin_payload_status(rp.read_workflow_kit_version())
    if not in_sync.get("in_sync"):
        problems.append(f"현재 산출물이 정본과 어긋나 있다: {in_sync.get('drifted')}")

    for rel, original in before.items():
        if (default_repo_root() / rel).read_bytes() != original:
            problems.append(f"판정이 {rel} 을 건드렸다 — 읽기만 해야 한다")

    _record(
        "test_release_gate_catches_plugin_drift",
        not problems,
        "; ".join(problems[:3])
        if problems
        else f"bump {len(call_lines)}경로 보고 + 쓰기 0 + 게이트가 {len(ON_DISK_VERSION_BEARING_RELPATHS)}장 검출",
    )


def test_descriptions_count_skills() -> None:
    """12) 설명 문장이 말하는 스킬 개수가 실제와 맞는가.

    P4 에서 `session-end` 를 넣은 직후 실측이 잡은 자리다: `claude plugin details`
    인벤토리는 ``Skills (4)`` 인데, 바로 위에 뜨는 플러그인 설명은 여전히
    **"스킬 3종"** 이었다. 개수를 손으로 적어 둔 사본이라 스킬을 늘릴 때 갈라진다 —
    §11.1 명령 사본 7곳, MCP 도구 목록이 13 중 10 에서 멈춰 있던 사본과 같은 계열.

    사용자에게 **가장 먼저 보이는 문장**이라 틀리면 바로 눈에 띄는데, 정작 어떤
    검사도 보고 있지 않았다.
    """
    expected = len(PLUGIN_SKILLS)
    files = render_repo_plugin_files()
    manifest = json.loads(files[f"{PAYLOAD_DIRNAME}/plugin.json"])
    market_entry = json.loads(files.get(MARKETPLACE_RELPATH) or render_marketplace_manifest())
    targets = {
        "plugin.json description": manifest["description"],
        "marketplace description": market_entry["description"],
        "marketplace plugins[0].description": market_entry["plugins"][0]["description"],
    }
    problems: list[str] = []
    for label, text in targets.items():
        found = re.findall(r"스킬\s*(\d+)\s*종", text)
        if not found:
            continue  # 개수를 말하지 않는 문장은 갈라질 자리가 없다
        for n in found:
            if int(n) != expected:
                problems.append(f"{label}: '스킬 {n}종' != 실제 {expected}종")
    _record(
        "test_descriptions_count_skills",
        not problems,
        "; ".join(problems[:3]) if problems else f"설명 문장이 스킬 {expected}종을 정확히 말한다",
    )


def test_status_targets_working_tree() -> None:
    """13) 정합 판정이 **작업 트리**를 보는가 (모듈이 로드된 위치가 아니라).

    P4 구현 중 실제로 낸 사고의 뿌리다. 목적지를
    ``plugin_payload.default_repo_root()`` (= *모듈이 로드된 위치*) 로 잡았더니,
    릴리스 검사가 sandbox 사본에서 파이프라인을 돌리는데 ``PYTHONPATH`` 는 원본
    소스를 가리키므로 **사본의 작업이 원본 저장소의 manifest 3장을 `v0.7.29-beta`
    로 덮어썼다.** 지금은 쓰기가 없으니 덮일 일은 없지만, 판정이 엉뚱한 트리를 보면
    **사본을 릴리스하면서 원본의 정합을 확인하는** 셈이 된다 — 게이트가 무의미해진다.

    아래는 그 둘이 **갈라진 상황**을 직접 만든다: 파이프라인의 작업 트리만 temp 로
    옮기고 판정을 돌려, 판정 대상이 temp 인지 본다. 모듈 위치에서 오면 FAIL 한다.
    """
    import tempfile

    from workflow_kit.tools import release_pipeline as rp  # noqa: PLC0415

    repo = default_repo_root()
    targets = [repo / rel for rel in ON_DISK_VERSION_BEARING_RELPATHS]
    if not all(p.is_file() for p in targets):
        _record("test_status_targets_working_tree", False, "산출물 부재 — 먼저 생성한다")
        return

    before = {p: p.read_bytes() for p in targets}
    problems: list[str] = []
    original_repo_root = rp.REPO_ROOT

    with tempfile.TemporaryDirectory() as tmp:
        work_tree = Path(tmp) / "repo"
        (work_tree / "workflow-source").mkdir(parents=True)
        try:
            # 파이프라인의 작업 트리만 옮긴다 — 모듈은 그대로 원본에서 로드된 상태다.
            rp.REPO_ROOT = work_tree / "workflow-source"
            result = rp.plugin_payload_status("v0.0.0-treetest")
        finally:
            rp.REPO_ROOT = original_repo_root

        if not result.get("ok"):
            problems.append(f"판정 실패: {result.get('error')}")
        elif Path(result.get("repo_root", "")) != work_tree:
            problems.append(
                f"판정 대상이 작업 트리가 아니다: {result.get('repo_root')} != {work_tree}"
            )
        elif result.get("in_sync"):
            problems.append("빈 작업 트리인데 in_sync=True — 엉뚱한 트리를 본다")

    for path, original in before.items():
        if path.read_bytes() != original:
            problems.append(f"원본이 오염됐다: {path.relative_to(repo)}")
            path.write_bytes(original)  # 검사가 저장소를 오염된 채 두지 않는다

    _record(
        "test_status_targets_working_tree",
        not problems,
        "; ".join(problems[:3]) if problems else "판정이 작업 트리를 보고 원본은 무손상",
    )


def test_antigravity_adapter() -> None:
    """14) Antigravity 어댑터가 **로드되는 형태**인가 (agy CLI 2026-08-29 실측으로 고정한 계약).

    `agy plugin validate` / `agy plugin install` 실측이 못박은 것: Antigravity 는
    payload 루트의 관례 파일을 읽는다 — `skills/` 4종과 루트 `mcp_config.json`
    (mcpServers 키). 이 case 는 그 형태를 고정한다:

    - `mcp_config.json` 이 payload 에 실재하고 **서버 별칭 하나만 빼면 `mcp.json` 과 같다** —
      같은 렌더러 출력이라 정본이 하나다. 별칭이 다른 이유는 도구 이름 64자 제한이다
      (2026-09-28 agy 실측, main-020): Antigravity 가 합성하는 `mcp_<플러그인>_<별칭>_<도구>`
      가 **전부** 정규식을 통과해야 한다 — 이름 목록은 정본 도구 목록에서 파생한다.
    - mcpServers 는 read-only bundle 하나, command 는 `mcp_server_command` 파생,
      `PYTHONPATH` 금지 (체크아웃 전제 금지 — 계획 원칙 4).
    - 루트 `hooks.json` 은 싣지 않는다 — 이벤트 어휘 호환이 미실측이다 (모름 ≠ 안전).
    """
    from workflow_kit.bootstrap_lib.mcp import (
        MCP_SERVER_ALIAS,
        MCP_WRITE_SERVER_ALIAS,
    )
    from workflow_kit.plugin_payload import (
        ANTIGRAVITY_MCP_SERVER_ALIAS,
        ANTIGRAVITY_TOOL_NAME_RE,
        antigravity_tool_names,
    )

    rules = load_standard_rules(SOURCE_ROOT)
    payload = render_agent_plugin(rules)
    problems: list[str] = []

    config_text = payload.get(ANTIGRAVITY_MCP_RELPATH)
    if config_text is None:
        problems.append(f"{ANTIGRAVITY_MCP_RELPATH} 가 payload 에 없다")
    else:
        shared = json.loads(payload.get("mcp.json") or "{}").get("mcpServers", {})
        own = json.loads(config_text).get("mcpServers", {})
        if list(own.values()) != list(shared.values()):
            problems.append(f"{ANTIGRAVITY_MCP_RELPATH} 의 서버 정의가 mcp.json 과 다르다 — 별칭 외엔 같아야 한다")

    if "hooks.json" in payload:
        problems.append("루트 hooks.json 이 실렸다 — 이벤트 어휘 호환 미실측 (모름 ≠ 안전)")

    servers = json.loads(config_text or "{}").get("mcpServers", {})
    if set(servers) != {ANTIGRAVITY_MCP_SERVER_ALIAS}:
        problems.append(f"mcpServers alias {sorted(servers)} != {{{ANTIGRAVITY_MCP_SERVER_ALIAS}}}")
    if MCP_WRITE_SERVER_ALIAS in servers:
        problems.append(f"write bundle({MCP_WRITE_SERVER_ALIAS}) 이 실렸다 — opt-in 이다 (ADR-003)")
    # 실제 렌더된 파일의 별칭으로 합성한다 — 상수만 보면 렌더러가 별칭을 안 써도 통과한다.
    for alias in servers:
        too_long = [n for n in antigravity_tool_names(alias) if not ANTIGRAVITY_TOOL_NAME_RE.match(n)]
        if too_long:
            problems.append(
                f"Antigravity 가 버릴 도구 이름 {len(too_long)}개 (64자 제한): {too_long[0]} ({len(too_long[0])}자)"
            )
    # 판정 자체가 살아 있는가 — 공용 별칭은 실측에서 11/11 이 거부됐다.
    if all(ANTIGRAVITY_TOOL_NAME_RE.match(n) for n in antigravity_tool_names(MCP_SERVER_ALIAS)):
        problems.append("공용 별칭으로도 전부 통과한다 — 실측(전부 거부)과 판정이 어긋난다")
    entry = next(iter(servers.values()), {})
    expected_cmd = _expected_payload_mcp_command()
    if [entry.get("command"), *entry.get("args", [])] != expected_cmd:
        problems.append(f"command/args 가 mcp_server_command 파생이 아니다: {entry.get('args')}")
    if "PYTHONPATH" in entry.get("env", {}):
        problems.append("env 에 PYTHONPATH — 플러그인은 체크아웃 구조를 모른다 (원칙 4)")

    _record(
        "test_antigravity_adapter",
        not problems,
        "; ".join(problems[:4])
        if problems
        else "mcp_config.json = mcp.json 과 별칭 외 동일 + 도구 이름 64자 이내 + MCP 파생 + hooks 미탑재",
    )


def test_goose_opencode_snippets() -> None:
    """15) goose / OpenCode snippet 이 방언 상수·registry 파생인가.

    두 하네스는 스킬을 `.agents/skills/` 에서 직접 읽으므로 어댑터가 나를 것은
    MCP 등록뿐이다. snippet 이 각자 command 를 조립하면 entry-point 개명 시 일부
    사본만 낡는다 — OpenCode 최상위 키는 `MCP_CONFIG_ROOT_KEY` 파생이어야 한다
    (예시 스크립트가 `mcp_servers` 를 잘못 가르치던 실측 사고의 재발 방지).

    goose snippet 은 실기 검증 미완이다 (goose CLI 부재 환경) — 그 사실이 snippet
    주석에 남아 있는지도 본다. 검증 안 된 산출물이 검증된 얼굴을 하면 안 된다.
    """
    from workflow_kit.bootstrap_lib.mcp import (
        MCP_CONFIG_ROOT_KEY,
        MCP_SERVER_ALIAS,
    )

    payload = render_agent_plugin()
    expected_cmd = _expected_payload_mcp_command()
    problems: list[str] = []

    opencode = json.loads(payload[OPENCODE_SNIPPET_RELPATH])
    root_key = MCP_CONFIG_ROOT_KEY["opencode"]
    if set(opencode) != {root_key}:
        problems.append(f"opencode 최상위 키 {sorted(opencode)} != {{{root_key!r}}} (방언 상수 파생)")
    oc_entry = opencode.get(root_key, {}).get(MCP_SERVER_ALIAS, {})
    if not oc_entry:
        problems.append(f"opencode snippet 에 {MCP_SERVER_ALIAS} 항목이 없다")
    else:
        # opencode 1.17.12 실측 계약: command 는 배열 전체, enabled 필수,
        # env 키는 `environment`. (문자열 command + args 분리형은 거부된다.)
        if oc_entry.get("command") != expected_cmd:
            problems.append(f"opencode command 가 배열 파생이 아니다: {oc_entry.get('command')}")
        if oc_entry.get("enabled") is not True:
            problems.append("opencode enabled 누락 — 1.17.12 가 Missing key 로 거부한다")
        if "env" in oc_entry:
            problems.append("opencode 는 env 가 아니라 environment 를 쓴다 (실측)")
        if "PYTHONPATH" in oc_entry.get("environment", {}):
            problems.append("opencode environment 에 PYTHONPATH — 체크아웃 전제 금지 (원칙 4)")

    goose_text = payload[GOOSE_SNIPPET_RELPATH]
    yaml = _yaml()
    if yaml is None:
        problems.append("PyYAML 부재 — goose snippet 을 파싱하지 못한다")
    else:
        goose = yaml.safe_load(goose_text)
        entry = (goose or {}).get("extensions", {}).get(MCP_SERVER_ALIAS, {})
        if not entry:
            problems.append(f"goose snippet 에 extensions.{MCP_SERVER_ALIAS} 가 없다")
        elif [entry.get("cmd"), *entry.get("args", [])] != expected_cmd:
            problems.append(f"goose cmd/args 가 파생이 아니다: {entry.get('args')}")
        if "PYTHONPATH" in (entry.get("envs") or {}):
            problems.append("goose envs 에 PYTHONPATH — 체크아웃 전제 금지 (원칙 4)")
    if "not yet verified on real hardware" not in goose_text:
        problems.append("goose snippet 에 실기 검증 미완 표기가 없다 — 미검증을 침묵시키지 않는다")

    _record(
        "test_goose_opencode_snippets",
        not problems,
        "; ".join(problems[:4])
        if problems
        else "snippet 2장 전부 방언 상수·command 파생 + 미검증 표기",
    )


def _grok_hooks_problems(payload: dict[str, str]) -> list[str]:
    """Grok 훅 계약 — case 19 본판정과 되주입이 같은 함수를 쓴다."""
    problems: list[str] = []
    grok_hooks = payload.get(GROK_HOOKS_RELPATH)
    claude_hooks = payload.get(CLAUDE_CODE_HOOKS_RELPATH)
    if grok_hooks is None:
        problems.append(f"{GROK_HOOKS_RELPATH} 누락 — Grok 은 이 관례 경로만 읽는다")
        return problems
    if grok_hooks != claude_hooks:
        problems.append(
            f"{GROK_HOOKS_RELPATH} 와 {CLAUDE_CODE_HOOKS_RELPATH} 가 다르다 — "
            "같은 렌더러 파생이어야 한다 (mcp.json / .mcp.json 과 같은 규율)"
        )
    hooks = json.loads(grok_hooks).get("hooks", {})
    inject_cmds = [
        entry.get("command", "")
        for matcher in hooks.get("SessionStart", [])
        for entry in matcher.get("hooks", [])
        if "CLAUDE_PLUGIN_ROOT" in entry.get("command", "")
    ]
    if len(inject_cmds) != 1:
        problems.append(f"규칙 주입 hook 이 {len(inject_cmds)}개 — SessionStart 에 정확히 1개여야 한다")
    elif "GROK.md" not in inject_cmds[0]:
        problems.append("주입 hook 이 GROK.md 를 탐침하지 않는다 — Grok bootstrap 이중 주입/누락")
    manifest = json.loads(payload["plugin.json"])
    if "hooks" in manifest:
        problems.append(
            "루트 plugin.json 에 hooks 경로 필드가 있다 — "
            "Grok 은 관례 경로 hooks/hooks.json 을 쓰고, Agent Plugins 3필드 계약을 지킨다"
        )
    return problems


def test_grok_build_hooks() -> None:
    """19) Grok Build 가 훅을 **로드하는 형태**인가 (TASK-011 실측으로 고정한 계약).

    `grok plugin install ./plugin --trust` 후 inspect 실측이 못박은 것:
    - 스킬 4 + MCP 1 은 현재 payload 그대로 로드된다.
    - 훅은 ``hooks/hooks.json`` 이 있을 때만 ``provides.hooks=true``.
      Claude 어댑터 경로(`adapters/claude-code/hooks.json`)는 Grok 이 안 읽는다.
    - 루트 ``plugin.json`` 에 hooks 경로를 선언하지 않는다 (3필드 고정).
    """
    payload = render_agent_plugin()
    problems = _grok_hooks_problems(payload)

    # 되주입 ①: 탐침에서 GROK.md 를 빼면 이 판정이 FAIL 해야 한다.
    stripped = {
        **payload,
        GROK_HOOKS_RELPATH: payload[GROK_HOOKS_RELPATH].replace("GROK.md", "X.md"),
        CLAUDE_CODE_HOOKS_RELPATH: payload[CLAUDE_CODE_HOOKS_RELPATH].replace("GROK.md", "X.md"),
    }
    if not _grok_hooks_problems(stripped):
        problems.append("탐침에서 GROK.md 를 빼도 판정이 통과한다")

    # 되주입 ②: 두 훅 파일을 갈라놓으면 FAIL 해야 한다.
    split = {**payload, GROK_HOOKS_RELPATH: payload[GROK_HOOKS_RELPATH] + "\n"}
    if not _grok_hooks_problems(split):
        problems.append("두 훅 파일을 갈라놓아도 판정이 통과한다")

    _record(
        "test_grok_build_hooks",
        not problems,
        "; ".join(problems[:4])
        if problems
        else "hooks/hooks.json == Claude 훅 + GROK.md 탐침 + 되주입 2종",
    )


def test_pi_dev_adapter() -> None:
    """20) pi.dev (pi-coding-agent) 마켓플레이스 어댑터가 로드되는 형태인가 (v1.2.0+).

    pi 는 marketplace.json 이 없다 — npm/git 패키지 + ``pi`` manifest + ``pi-package``
    keyword 로 pi.dev 갤러리에 등록한다 (https://pi.dev/packages). ``pi install <pkg>``
    가 ``package.json`` 의 ``pi.skills`` 경로를 읽어 ``skills/`` 를 discover 한다.
    각 skill 디렉터리는 ``SKILL.md`` (frontmatter ``name``+``description``) 형식이다
    — Agent Skills 표준 그대로 받아들이므로 기존 SKILL.md 가 그대로 호환된다.

    pi 의 시스템 프롬프트는 영어라 skill description 이 한국어 only 면 매칭이 약해진다.
    그래서 [KO]+[EN] 이중 언어 표기로 정렬한다 (PLUGIN_SKILLS 와 동일).

    MCP 등록은 settings.json 의 ``mcpServers`` 섹션이 표준 경로다 — 패키지 안의
    snippet 으로 동봉한다.

    판정 항목:
    - ``plugin/package.json`` 존재 + ``pi-package`` keyword
    - ``pi.skills`` 경로가 payload 디렉터리의 실제 skill 디렉터리 집합과 일치
    - 각 SKILL.md description 이 [KO] + [EN] 두 표기를 모두 담는다 (영문 매칭 보장)
    - ``plugin/.pi-pkg/mcp-settings-snippet.json`` 가 존재하고 ``mcpServers`` 키를
      가지며 read-only alias 만 등록한다 (write 는 opt-in). **pi v0.84.2 는 MCP
      를 기본 지원하지 않는다** (No MCP 설계 — extension 으로 추가 가능). 이
      스니펫은 (1) Claude Code 등 MCP 호환 클라이언트에서 그대로 쓰거나 (2) 향후
      pi 버전에서 MCP 지원이 추가될 때 참고용이다. pi 사용자 입장에서의 1차 가치
      는 4종 skill 이다.

    **노출 실측 (2026-08-30, macOS · pi 0.84.1)**: 이 계약이 파일 수준에서
    맞는 것과 pi 가 실제로 노출하는 것은 다르다 — 이 저장소는 2026-08-20 에
    "in-sync 인데 세션 로드 0종" 으로 그 차이에 데였다. 그래서 잰다:
    `pi install <payload 경로>` 후 RPC `get_commands` (모델 호출 없음) 로
    **skill 4종이 전부** `skill:session-start` / `-end` / `backlog-update` /
    `doc-sync` 로 잡혔고, 출처는 설치본의 `skills/<name>/SKILL.md`, scope 는
    `user`, 그 호스트의 다른 skill 38종과 이름 충돌 0건이었다.
    """
    from workflow_kit.bootstrap_lib.mcp import MCP_SERVER_ALIAS, MCP_WRITE_SERVER_ALIAS

    problems: list[str] = []

    # 1) plugin/package.json 존재 + pi-package keyword + pi.skills 경로
    pkg_path = PAYLOAD_ROOT / "package.json"
    if not pkg_path.exists():
        problems.append(f"{pkg_path} 부재 — pi.dev 등록 불가")
    else:
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(f"package.json JSON 파싱 실패: {exc}")
            pkg = {}
        # version 은 kit 을 따라야 한다. 이 파일은 byte 대조 대상이 아니라
        # (`_PI_STATIC_BASENAMES`) 손으로 유지되는 npm 메타인데, 그 예외가
        # **버전까지 덮어** 2026-08-30 에 kit 1.7.0 / 매니페스트 1.2.0 으로
        # 5개 minor 동안 갈라져 있었다. 구조는 손 유지가 맞지만 버전은 아니다.
        from workflow_kit.plugin_payload import current_kit_version  # noqa: PLC0415

        kit_version = current_kit_version()
        if str(pkg.get("version")) != str(kit_version):
            problems.append(
                f"package.json version {pkg.get('version')!r} != kit {kit_version!r} — "
                "npm/git 배포 시 갤러리가 낡은 버전을 광고한다 "
                "(bump 는 release_pipeline.write_pi_package_version 이 맞춘다)"
            )
        keywords = pkg.get("keywords") or []
        if "pi-package" not in keywords:
            problems.append(f"keywords 에 'pi-package' 부재 (갤러리 비공개) — 현재: {keywords}")
        pi_manifest = pkg.get("pi") or {}
        skills_paths = pi_manifest.get("skills") or []
        if not skills_paths:
            problems.append("pi.skills 경로가 비어있다 — pi 가 스킬을 못 발견한다")
        else:
            # skills 경로 해석 (payload 루트 기준 상대)
            declared_skills: set[str] = set()
            for sp in skills_paths:
                skill_root = (PAYLOAD_ROOT / sp).resolve()
                if not skill_root.exists():
                    problems.append(f"pi.skills 경로가 실제 디스크에 없다: {sp}")
                    continue
                declared_skills |= {p.parent.name for p in skill_root.glob("*/SKILL.md")}
            actual_skills = {spec.slug for spec in PLUGIN_SKILLS}
            if declared_skills != actual_skills:
                problems.append(
                    f"pi.skills 가 실제 skill 과 불일치: declared={sorted(declared_skills)} "
                    f"actual={sorted(actual_skills)}"
                )

    # 2) 각 SKILL.md description 이 [KO] + [EN] 두 표기를 모두 담는다
    for spec in PLUGIN_SKILLS:
        skill_md = PAYLOAD_ROOT / "skills" / spec.slug / "SKILL.md"
        if not skill_md.exists():
            problems.append(f"{skill_md} 부재")
            continue
        try:
            text = skill_md.read_text(encoding="utf-8")
        except OSError as exc:
            problems.append(f"{skill_md} read 실패: {exc}")
            continue
        yaml = _yaml()
        if yaml is None:
            problems.append("PyYAML 부재 — frontmatter 검증 스킵")
            break
        try:
            fm = yaml.safe_load(text.split("---", 2)[1])
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{skill_md} frontmatter 파싱 실패: {exc}")
            continue
        desc = (fm or {}).get("description") or ""
        if "[KO]" not in desc or "[EN]" not in desc:
            problems.append(
                f"{spec.slug} description 에 [KO]/[EN] 표기 누락 — pi 매칭 약화"
            )
        if len(desc) > 1024:
            problems.append(
                f"{spec.slug} description 길이 {len(desc)} > 1024 (pi Agent Skills spec)"
            )

    # 3) pi 용 MCP snippet 동봉 + read-only alias 만 등록
    pi_mcp = PAYLOAD_ROOT / ".pi-pkg" / "mcp-settings-snippet.json"
    if not pi_mcp.exists():
        problems.append(f"{pi_mcp} 부재 — pi 사용자가 MCP 등록 스니펫을 못 받는다")
    else:
        try:
            snippet = json.loads(pi_mcp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(f"pi MCP snippet JSON 파싱 실패: {exc}")
            snippet = {}
        servers = ((snippet or {}).get("mcpServers") or {})
        if not servers:
            problems.append("pi MCP snippet 에 mcpServers 가 없다")
        if set(servers) != {MCP_SERVER_ALIAS}:
            problems.append(
                f"pi MCP servers {sorted(servers)} != read-only alias {{{MCP_SERVER_ALIAS}}} 만 — "
                f"write({MCP_WRITE_SERVER_ALIAS}) 는 opt-in (ADR-003)"
            )

    _record(
        "test_pi_dev_adapter",
        not problems,
        "; ".join(problems[:4])
        if problems
        else "package.json (pi-package+pi.skills) + SKILL.md [KO]/[EN] + pi MCP snippet",
    )


def test_bootstrap_channel_matches_plugin_skill_set() -> None:
    """두 배포 채널이 **같은 스킬 집합**을 노출한다 (TASK-2026-08-20-main-008).

    플러그인 채널은 처음부터 4종(session-start / backlog-update / doc-sync /
    session-end)을 실었는데, bootstrap 채널(`.claude/commands/`)은 3종만
    emit 했다. `.claude/` 로 쓰는 프로젝트에서는 **세션 종료 절차만 진입점이
    없었고**, 정작 진입 스킬의 `description` 은 "세션 종료" 를 이미 약속하고
    있었다 — 광고와 배선이 어긋나면 모델은 있지도 않은 명령을 찾는다.

    한쪽만 늘어나는 것을 막으려면 **집합을 대조**해야 한다. 개수만 세면
    이름이 어긋난 채로 통과한다.

    **세 번째 자리가 빠져 있었다** (TASK-2026-08-20-main-012). 처음 판은
    생성기와 이 저장소의 `.claude/commands/` 만 봤고, `HARNESS_SPECS` 의
    **선언**은 안 봤다. 그래서 main-008 이 생성기와 산출물을 4종으로 맞춘
    뒤에도 레지스트리는 3종으로 남았고, 그 레지스트리에서 파생하는
    `wk doctor` 는 `workflow-session-end.md` 를 **아예 못 봤다** — 마커가
    없는데도 낡음으로도 미표식으로도 보고되지 않았다. 그물이 두 자리만
    보면 세 번째 자리에서 갈린다.
    """
    from workflow_kit.bootstrap_lib.harnesses import HARNESS_SPECS
    from workflow_kit.plugin_payload import PLUGIN_SKILLS

    plugin_slugs = {spec.slug for spec in PLUGIN_SKILLS}

    # 1) 생성기가 각 slug 에 대응하는 slash command 를 emit 하는가
    renderers_src = (
        SOURCE_ROOT / "workflow_kit" / "bootstrap_lib" / "harnesses" / "claude_code.py"
    ).read_text(encoding="utf-8")
    missing_renderer = [
        slug for slug in sorted(plugin_slugs)
        if f'"workflow-{slug}.md"' not in renderers_src
    ]

    # 2) 이 저장소 자신은 **플러그인 단일 채널**이다 (60차 소유자 결정,
    #    TASK-2026-08-25-main-010). 이전 판은 로컬 사본이 플러그인 집합을
    #    담는지를 자기 적용으로 쟀지만, 두 채널이 같은 스킬을 이중 노출해
    #    프로젝트 overlay 를 걷었다 — CLAUDE.md 가 `overlay: plugin-only` 를
    #    선언하고, `.claude/` 아래 workflow overlay 사본이 **없어야** 한다.
    #    (session-start 자기 복구가 되살리면 여기서 잡힌다.)
    from workflow_kit.upgrade_diff import parse_overlay_declaration
    overlay_mode = parse_overlay_declaration(
        (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    )
    commands_dir = REPO_ROOT / ".claude" / "commands"
    local_slugs = {
        f.stem[len("workflow-"):] for f in commands_dir.glob("workflow-*.md")
    } if commands_dir.is_dir() else set()
    local_skill = (REPO_ROOT / ".claude" / "skills" / "standard-ai-workflow" / "SKILL.md").exists()

    # 3) 레지스트리가 그 집합을 **선언**하는가 — `wk doctor` 는 여기서 파생한다
    declared = (
        *HARNESS_SPECS["claude-code"].entry_files,
        *HARNESS_SPECS["claude-code"].extra_files,
    )
    declared_slugs = {
        rel[len(".claude/commands/workflow-"):-len(".md")]
        for rel in declared
        if rel.startswith(".claude/commands/workflow-") and rel.endswith(".md")
    }
    missing_declared = sorted(plugin_slugs - declared_slugs)
    extra_declared = sorted(declared_slugs - plugin_slugs)

    problems: list[str] = []
    if missing_renderer:
        problems.append(f"생성기가 emit 안 하는 slug: {missing_renderer}")
    if overlay_mode != "plugin-only":
        problems.append(
            f"CLAUDE.md 의 overlay 선언이 'plugin-only' 가 아니다: {overlay_mode!r} "
            "— 이 저장소는 플러그인 단일 채널이다 (60차 결정)"
        )
    if local_slugs or local_skill:
        problems.append(
            f"플러그인 단일화 후에도 프로젝트 overlay 사본이 남아 있다: "
            f"commands={sorted(local_slugs)} skill={local_skill} — 되살리지 말고 걷어낸다"
        )
    if missing_declared:
        problems.append(
            f"HARNESS_SPECS[claude-code] 가 선언 안 하는 slug: {missing_declared} "
            "— 선언에서 파생하는 wk doctor 가 그 파일을 못 본다"
        )
    if extra_declared:
        problems.append(f"플러그인에 없는데 선언된 명령: {extra_declared}")
    _record("test_bootstrap_channel_matches_plugin_skill_set", not problems, "; ".join(problems))


def test_generated_entry_document_advertises_every_command() -> None:
    """**생성기가 내는 진입 문서**가 모든 slash command 를 안내한다 (main-013).

    `test_entry_skill_advertises_every_command` 는 이 저장소의 `SKILL.md` 를
    본다. 그런데 실제로 어긋난 자리는 거기가 아니라 **`CLAUDE.md` 렌더러**
    였다 — main-008 이 4번째 명령을 배선하고 SKILL.md 도 4종을 안내하게 된
    뒤에도, *세션 시작에 자동 read 되는* 진입 문서만 3종에 머물렀다. 노출이
    가장 큰 자리가 마지막까지 남은 것이다.

    산출물이 아니라 **생성기 출력**을 본다. 저장소 사본만 보면 이 저장소가
    포크한 `CLAUDE.md`(main-012)를 재는 셈이 되어, 소비 프로젝트가 받는
    문서의 결함을 못 본다.
    """
    import argparse

    from workflow_kit.bootstrap_lib.harnesses.renderers import render_claude_code_agents
    from workflow_kit.plugin_payload import PLUGIN_SKILLS

    args = argparse.Namespace(today="2026-01-01", project_name="T", project_slug="t")
    try:
        rendered = render_claude_code_agents(args, {})
    except Exception as exc:  # noqa: BLE001
        _record(
            "test_generated_entry_document_advertises_every_command",
            False,
            f"진입 문서를 렌더하지 못했다: {type(exc).__name__}: {exc}",
        )
        return
    absent = [
        spec.slug for spec in PLUGIN_SKILLS
        if f"/workflow-{spec.slug}" not in rendered
    ]
    _record(
        "test_generated_entry_document_advertises_every_command",
        not absent,
        f"생성된 진입 문서가 안 가리키는 명령: {sorted(absent)} — "
        "자동 read 되는 문서라 모델은 여기 없는 명령을 찾지 못한다",
    )


def test_entry_skill_advertises_every_command() -> None:
    """진입 스킬이 **모든** slash command 를 가리킨다.

    `description` 은 4단계를 약속하는데 본문은 3개만 안내하던 상태를 막는다.
    이전 판은 이 저장소의 `.claude/skills/` 사본을 쟀지만, 그 사본은 플러그인
    단일화(60차, main-010)로 걷혔다 — **생성기 출력을 잰다** (저장소 사본을
    재면 소비 프로젝트가 받는 문서의 결함을 못 본다, 54차 규칙).
    """
    import argparse as _argparse

    from workflow_kit.bootstrap_lib.harnesses.renderers import render_claude_code_skill
    from workflow_kit.plugin_payload import PLUGIN_SKILLS

    text = render_claude_code_skill(
        _argparse.Namespace(project_name="fixture", project_slug="fixture",
                            today="2026-01-01", force=False),
        {"project_name": "fixture", "project_slug": "fixture"},
    )
    absent = [
        spec.slug for spec in PLUGIN_SKILLS
        if f"/workflow-{spec.slug}" not in text
    ]
    _record(
        "test_entry_skill_advertises_every_command",
        not absent,
        f"진입 스킬이 안 가리키는 명령: {sorted(absent)}",
    )


def main() -> int:
    # 총계는 **세어서** 낸다 — `total = 22` 리터럴이었을 때는 case 를 늘려도
    # 숫자가 안 따라왔고, 그 숫자가 곧 "몇 개를 쟀나" 의 유일한 증거다.
    cases = [
        test_payload_matches_generator,
        test_skill_frontmatter_valid,
        test_codex_skill_metadata,
        test_codex_plugin_manifest,
        test_codex_manifest_identity_derived,
        test_skills_carry_memory_section,
        test_manifest_version_matches_kit,
        test_mcp_matches_read_only_bundle,
        test_renderer_has_no_rule_literals,
        test_detector_catches_drift,
        test_claude_code_adapter,
        test_marketplace_manifest,
        test_channel_decision_marketplace,
        test_version_resolved_at_call_time,
        test_release_gate_catches_plugin_drift,
        test_descriptions_count_skills,
        test_status_targets_working_tree,
        test_antigravity_adapter,
        test_goose_opencode_snippets,
        test_grok_build_hooks,
        test_pi_dev_adapter,
        test_bootstrap_channel_matches_plugin_skill_set,
        test_generated_entry_document_advertises_every_command,
        test_entry_skill_advertises_every_command,
    ]
    for case in cases:
        case()
    total = len(cases)
    print(f"\n{total - len(FAILURES)}/{total} passed")
    if FAILURES:
        raise AssertionError(f"{len(FAILURES)} case(s) failed: {FAILURES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

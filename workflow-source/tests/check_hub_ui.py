#!/usr/bin/env python3
"""허브 화면 (M-037 WBS-37.1) — 인증 · 화면 머리 · 읽기 범위 · 결정 답 권한.

정본: ``core/hub_spec.md`` §4.6 · §4.7 (요구 R13.2 · R13.2a · R13.4 · R4.6 · R5.8 · R5.10, 소유자 2026-11-21
'결정 답은 승인된 human 만'). 실제 허브 프로세스를 띄워 HTTP 로 잰다. 실브라우저 왕복은 게이트가 아니라
task Proof 의 CDP 실측이다 (워크벤치 선례 — 게이트는 브라우저를 띄우지 않는다).

1. 공용 토큰 꺼짐 — 토큰 없는 /api 읽기 · 등록 401, 정적 화면은 200 + CSP(script-src 'self') · Referrer-Policy
2. 상대 경로 — HTML · JS 의 링크 · 스크립트 · fetch 가 '/' 로 시작하지 않고, /ui 리다이렉트도 상대
3. 공용 토큰 켜짐 — 읽기 200 · 결정 답 403 · 등록 200(토큰 1회, 해시만 저장) · 같은 이름 409 · 거두면 401 ·
   없는 이름으로 serve 거절
4. 읽기 범위 — 콜사인 토큰은 자기 프로젝트만 (목록 1개 · 남의 프로젝트 403), task 상세에 계획 · 결정 상태 · 이력
5. 결정 답 권한 — agent · 승인 전 human 403 (화면 · MCP 둘 다), 남의 이름 responder 403, 승인은 소유자만,
   승인된 human 의 화면 답 → 반영 · 이력에 콜사인 이름 · 경로 ui
6. 위조 방지 — application/json 아닌 POST 415 · 쓰기 0, 낡은 계획 지문 409, 선택지 밖 값 400
7. 콜사인 표 (WBS-37.2) — 맡은 열린 task 와 진행 한 줄 · 마지막 활동 · 클라이언트 판(X-Hub-Client) · 거둔 콜사인은 보관,
   콜사인 화면의 handoff 는 다른 콜사인도 읽고(G3) 남의 프로젝트는 403
8. 받은 지침 판 (R7.8) — 진입 파일을 다시 렌더하고 세션 시작에서 그 판을 재면 '최신', 지침 새 판 뒤 '옛 지침',
   진입 파일 판이 섞이면 기록을 바꾸지 않는다
9. 화면 승인 — agent · 승인 전 human 403, 소유자 200 → 그 human 의 can_answer true
10. 지침 제안 (WBS-37.3 · R7.7 · D11) — agent · 승인 전 human 의 변경은 판 불변 · 제안 1, 승인된 human 의 변경은 판 +1,
    사람 승인 → 판 +1 · 거절 → 판 불변, agent 의 승인 403 · web 쓰기 403, 화면 · MCP 같은 함수
11. 지침 판 지키기 — 낡은 base 의 제안 · 승인 409, 렌더 예산을 넘는 본문은 판을 올리기 전 422 (admin guide set 도)
12. 위키 읽기 — 목록 · 검색 · 페이지 · 생성물 index.md 를 web 공용 토큰 · 콜사인 토큰으로, 남의 프로젝트 403
"""

from __future__ import annotations

CHECK_TIMEOUT_S = 240

WATCHES = (
    "workflow-source/workflow_kit/*",
    "hub-go/*",
    "workflow-source/pyproject.toml",
    "workflow-source/tests/check_hub_core.py",
)

import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = REPO_ROOT / "workflow-source"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_hub_core import Hub, _resolve_go_hub, _env  # noqa: E402
from workflow_kit.common import plan_claims, plan_responses  # noqa: E402

STATIC = SOURCE_ROOT / "workflow_kit" / "hub" / "static"

HUB_JS = "\n".join(
    (STATIC / name).read_text(encoding="utf-8")
    for name in ("hub_core.js", "hub_decide.js", "hub_orch.js", "hub_project.js", "hub.js")
)
if "nodes.flat(Infinity).filter((node) => node !== null && node !== undefined" not in HUB_JS:
    raise SystemExit("root render must discard null/undefined nodes before replaceChildren")
if 'people.some((c) => c.id !== p.owner_callsign)' not in HUB_JS:
    raise SystemExit("owner transfer must be enabled when there is an eligible human other than the current owner")
if 'api(`projects/${encodeURIComponent(pid)}/callsigns`, { token })' not in HUB_JS or 'callsignSection(pid, d.principal, cr)' not in HUB_JS:
    raise SystemExit("orchestration screen must fetch and render callsigns, including environment pairing controls")

_failures: list[str] = []
_passes: list[str] = []

PLAN = (
    "- Claims: C1 화면에서 결정에 답한다\n"
    "- Decisions: D1 [C1] 어느 저장소? | default: sqlite | options: sqlite = 파일 하나; pg = 서버 | state: proposed\n"
)


def _record(case: str, ok: bool, detail: str = "") -> None:
    (_passes if ok else _failures).append(case if ok else f"{case}: {detail}")
    print(f"  {case}: {'PASS' if ok else 'FAIL'}{(' — ' + detail) if detail and not ok else ''}")


def _req(base: str, path: str, *, token: str | None = None, method: str = "GET", body: Any = None,
         ctype: str = "application/json", raw: bytes | None = None, follow: bool = True,
         cookie: str | None = None, origin: str | None = None,
         fetch_site: str | None = None) -> tuple[int, Any, Any]:
    headers = {}
    if fetch_site:
        headers["sec-fetch-site"] = fetch_site
    if token:
        headers["authorization"] = f"Bearer {token}"
    if cookie:
        headers["cookie"] = cookie
    if path.startswith("/api/account/") or cookie:
        headers["origin"] = origin if origin is not None else base.rstrip("/")
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    if data is not None:
        headers["content-type"] = ctype

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a: Any, **k: Any) -> None:
            return None

    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with opener.open(req, timeout=20) as r:
            text = r.read().decode("utf-8")
            return r.status, (json.loads(text) if "json" in (r.headers.get("content-type") or "") else text), r.headers
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8")
        try:
            return e.code, json.loads(text), e.headers
        except json.JSONDecodeError:
            return e.code, text, e.headers


def _admin(db: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "workflow_kit", "hub", "admin", "--db", str(db), *args],
                          capture_output=True, encoding="utf-8", env=_env(), timeout=60)


def _project(hub: Hub, name: str, callsign: str = "owner-a") -> tuple[str, str]:
    st, reg, _ = hub.call("hub_project_register", {"remote_url": f"git@github.com:acme/{name}.git", "display_name": name,
                                                     "callsign": callsign, "kind": "human"})
    assert st == 200, reg
    return reg["project_id"], reg["token"]


def _task(hub: Hub, tok: str) -> str:
    st, out, _ = hub.call("hub_task_create", {"title": "저장소 백엔드 정하기", "plan_md": PLAN,
                                                "fields": {"done_criteria": ["[C1] 답이 반영된다"]}}, tok)
    assert st == 200, out
    return str(out["task"]["id"])


def _event_count(db: Path) -> int:
    with sqlite3.connect(db) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM event").fetchone()[0])


def case_1_2_off(tmp: Path) -> None:
    db = tmp / "off.db"
    hub = Hub(db)
    try:
        pid, _tok = _project(hub, "off")
        s1, _, _ = _req(hub.base, "/api/projects")
        s2, _, _ = _req(hub.base, f"/api/projects/{pid}/tasks")
        s3, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", method="POST",
                        body={"callsign": "web-x", "kind": "human"})
        s4, html, h4 = _req(hub.base, "/ui/")
        s5, js, h5 = _req(hub.base, "/ui/hub.js")
        s6, _, h6 = _req(hub.base, "/ui", follow=False)
        csp = h4.get("content-security-policy") or ""
        ok1 = (s1 == s2 == s3 == 401 and s4 == 200 and s5 == 200 and "script-src 'self'" in csp
               and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
               and h4.get("referrer-policy") == "same-origin" and "script-src 'self'" in (h5.get("content-security-policy") or ""))
        _record("case 1 (공용 토큰 꺼짐 — 토큰 없는 읽기 · 등록 401, 화면 머리 CSP)", ok1,
                f"{s1} {s2} {s3} {s4} {s5} csp={csp!r}")

        # 2 상대 경로 — 화면이 내리는 HTML · JS 의 주소가 '/' 로 시작하지 않는다 (R13.4).
        src_html = (STATIC / "index.html").read_text(encoding="utf-8")
        src_js = HUB_JS
        _, core_js, _ = _req(hub.base, "/ui/hub_core.js")
        abs_attr = re.findall(r'(?:href|src|action)="(/[^"]*)"', html + src_html)
        abs_fetch = re.findall(r'fetch\(\s*["\'`](/[^"\'`]*)', js + core_js + src_js)
        inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html) + re.findall(r'\son[a-z]+="', html)
        loc = h6.get("location") or ""
        ok2 = (not abs_attr and not abs_fetch and not inline and "../api/" in core_js and s6 == 307 and loc == "ui/")
        _record("case 2 (상대 경로 — 링크 · 스크립트 · fetch · 리다이렉트, 인라인 스크립트 없음)", ok2,
                f"abs_attr={abs_attr} abs_fetch={abs_fetch} inline={inline} redirect={s6} {loc!r}")
    finally:
        hub.stop()


def case_3_web_on(tmp: Path) -> None:
    db = tmp / "on.db"
    # 없는 이름으로는 뜨지 않는다.
    Hub(db).stop()
    bad = subprocess.run([sys.executable, "-m", "workflow_kit", "hub", "serve", "--db", str(db), "--port", "1",
                          "--web-token-name", "nope"], capture_output=True, encoding="utf-8", env=_env(), timeout=60)
    issued = _admin(db, "token", "issue", "--role", "web", "--name", "screen")
    hub = Hub(db, extra=("--web-token-name", "screen"))
    try:
        pid, tok = _project(hub, "on")
        tid = _task(hub, tok)
        s1, projects, _ = _req(hub.base, "/api/projects")
        s2, tasks, _ = _req(hub.base, f"/api/projects/{pid}/tasks")
        s3, detail, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid}")
        digest = detail.get("plan", {}).get("digest") if isinstance(detail, dict) else None
        s4, deny, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid}/responses", method="POST",
                           body={"plan_digest": digest, "values": {"D1": "pg"}})
        s5, reg, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", method="POST",
                          body={"callsign": "yk-web", "kind": "human", "label": "브라우저"})
        s6, dup, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", method="POST",
                          body={"callsign": "yk-web", "kind": "human"})
        token = reg.get("token", "") if isinstance(reg, dict) else ""
        raw_db = db.read_bytes()
        s7, me, _ = _req(hub.base, "/api/session", token=token)
        _admin(db, "token", "revoke", "--name", "screen")
        s8, _, _ = _req(hub.base, "/api/projects")
        ok = (bad.returncode == 2 and issued.returncode == 0
              and s1 == 200 and [p["id"] for p in projects["projects"]] == [pid] and projects["principal"]["kind"] == "web"
              and s2 == 200 and len(tasks["tasks"]) == 1 and s3 == 200
              and s4 == 403 and deny.get("error_code") == "forbidden"
              and s5 == 200 and token.startswith("wfh_") and token.encode() not in raw_db and reg.get("human_pending") is True
              and s6 == 409 and dup.get("error_code") == "callsign_taken"
              and s7 == 200 and me["principal"]["callsign"] == "yk-web" and s8 == 401)
        _record("case 3 (공용 토큰 켜짐 — 읽기 200 · 답 403 · 등록 1회 토큰 · 409 · 거두면 401 · 없는 이름 거절)", ok,
                f"bad={bad.returncode} {s1} {s2} {s3} {s4}/{deny} {s5} {s6} {s7} {s8}")
    finally:
        hub.stop()


def case_4_5_6(tmp: Path) -> None:
    db = tmp / "scope.db"
    hub = Hub(db)
    try:
        pid, owner = _project(hub, "alpha")
        pid_b, owner_b = _project(hub, "beta", "owner-b")
        tid = _task(hub, owner)
        _, agent_reg, _ = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "bot-a", "kind": "agent"})
        _, human_reg, _ = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "yk-b", "kind": "human"})
        agent, human = agent_reg["token"], human_reg["token"]

        # 4 읽기 범위
        s1, mine, _ = _req(hub.base, "/api/projects", token=owner)
        s2, other, _ = _req(hub.base, f"/api/projects/{pid_b}/tasks", token=owner)
        s3, detail, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid}", token=agent)
        s4, evs, _ = _req(hub.base, f"/api/projects/{pid}/events", token=owner_b)
        plan = detail["plan"]
        ok4 = (s1 == 200 and [p["id"] for p in mine["projects"]] == [pid] and s2 == 403 and s4 == 403
               and s3 == 200 and plan["open_decisions"] == ["D1"] and plan["decisions"][0]["options"][1][0] == "pg"
               and any(e["op"] == "create" for e in detail["events"]) and detail["task"]["plan_md"] == PLAN)
        _record("case 4 (읽기 범위 — 콜사인 토큰은 자기 프로젝트만, 상세에 계획 · 결정 · 이력)", ok4,
                f"{s1} {s2} {s3} {s4} open={plan.get('open_decisions')}")

        # 5 결정 답 권한
        path = f"/api/projects/{pid}/tasks/{tid}/responses"
        form = {"plan_digest": plan["digest"], "values": {"D1": "pg"}, "opened": {"D1": True}}
        a1, _, _ = _req(hub.base, path, token=agent, method="POST", body=form)
        a2, _, _ = _req(hub.base, path, token=human, method="POST", body=form)
        parsed_plan = plan_claims.parse_plan(PLAN.splitlines() + ["- Completion criteria: [C1] 답이 반영된다"])

        def body(responder: str) -> str:
            return plan_responses.render_response(task_id=tid, plan=parsed_plan, responder=responder,
                                                  received_at="2026-11-21T09:00:00+09:00", values={"D1": "pg"})

        m1, _, _ = hub.call("hub_plan_respond", {"task_id": tid, "body": body("bot-a")}, agent)
        m2, forged, _ = hub.call("hub_plan_respond", {"task_id": tid, "body": body("yk-b")}, owner)
        p1, _, _ = hub.call("hub_callsign_approve", {"callsign": "yk-b"}, agent)
        p2, appr, _ = hub.call("hub_callsign_approve", {"callsign": "yk-b"}, owner)
        b1, me, _ = _req(hub.base, f"/api/projects/{pid}", token=human)
        a3, done, _ = _req(hub.base, path, token=human, method="POST", body=form)
        _, after, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid}", token=owner)
        resp_events = [e for e in after["events"] if e["op"] == "plan_response"]
        ok5 = (a1 == a2 == m1 == m2 == p1 == 403 and forged.get("detail", {}).get("field") == "responder"
               and p2 == 200 and appr.get("changed") is True and b1 == 200 and me["principal"]["can_answer"] is True
               and a3 == 200 and done.get("accepted") is True and after["plan"]["open_decisions"] == []
               and len(resp_events) == 1 and resp_events[0]["callsign"] == "yk-b" and resp_events[0]["via"] == "ui"
               and resp_events[0]["after"]["responder"] == "yk-b")
        _record("case 5 (결정 답 — 승인된 human 만 · responder = 그 콜사인 · 승인은 소유자 · 이력에 이름)", ok5,
                f"agent={a1} pending={a2} mcp_agent={m1} forged={m2} approve_by_agent={p1} approve={p2} "
                f"answer={a3}/{done} events={resp_events}")

        # 6 위조 방지 · 입력
        tid2 = _task(hub, owner)
        _, d2, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid2}", token=owner)
        before = _event_count(db)
        f1, _, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid2}/responses", token=owner, method="POST",
                        raw=json.dumps({"plan_digest": d2["plan"]["digest"], "values": {"D1": "pg"}}).encode(),
                        ctype="text/plain")
        f2, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", method="POST",
                        raw=b'{"callsign":"csrf-x","kind":"agent","a":"=1"}', ctype="text/plain")
        written = _event_count(db) - before
        f3, stale, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid2}/responses", token=owner, method="POST",
                            body={"plan_digest": "0" * 64, "values": {"D1": "pg"}})
        f4, badv, _ = _req(hub.base, f"/api/projects/{pid}/tasks/{tid2}/responses", token=owner, method="POST",
                           body={"plan_digest": d2["plan"]["digest"], "values": {"D1": "mysql"}})
        # 목록은 최근 것부터 · 전체 수 (테스트베드 실측: 649개에서 가장 오래된 200개만 보였다)
        l1, latest, _ = _req(hub.base, f"/api/projects/{pid}/tasks?limit=1", token=owner)
        ok6 = (f1 == 415 and f2 in (401, 415) and written == 0 and f3 == 409 and stale.get("error_code") == "version_conflict"
               and f4 == 400 and badv.get("detail", {}).get("field") == "values.D1"
               and l1 == 200 and [t["id"] for t in latest.get("tasks", [])] == [tid2] and latest.get("total") == 2)
        _record("case 6 (위조 방지 — text/plain POST 415 · 쓰기 0, 낡은 지문 409, 선택지 밖 400)", ok6,
                f"{f1} {f2} written={written} {f3} {f4}/{badv} latest={l1}/{latest}")
    finally:
        hub.stop()


def _tool(base: str, name: str, args: dict[str, Any], token: str, client: str | None = None) -> tuple[int, Any]:
    headers = {"content-type": "application/json", "authorization": f"Bearer {token}"}
    if client:
        headers["x-hub-client"] = client
    req = urllib.request.Request(f"{base}/v1/tools/{name}", data=json.dumps(args).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def case_7_8_9(tmp: Path) -> None:
    db = tmp / "board.db"
    hub = Hub(db)
    try:
        pid, owner = _project(hub, "board")
        _, owner_b = _project(hub, "other", "owner-b")
        regs = {cs: hub.call("hub_callsign_register", {"project_id": pid, "callsign": cs, "kind": kind})[1]["token"]
                for cs, kind in (("bot-a", "agent"), ("yk-c", "human"), ("old-d", "agent"))}
        bot = regs["bot-a"]
        tid = _task(hub, owner)
        hub.call("hub_task_claim", {"id": tid}, bot)
        hub.call("hub_task_progress", {"id": tid, "note": "화면 표를 만든다"}, bot)
        c1, _ = _tool(hub.base, "hub_handoff_put", {"handoff": {"baseline": "기준선 X", "in_progress": [tid],
                                                                 "next": ["다음은 Y"]}}, bot, client="hub-client/9.9")
        rv = _admin(db, "callsign", "revoke", "--project", pid, "--callsign", "old-d")
        s1, board, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=regs["yk-c"])
        rows = {c["id"]: c for c in board.get("callsigns", [])} if isinstance(board, dict) else {}
        b = rows.get("bot-a", {})
        s2, one, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/bot-a", token=regs["yk-c"])
        s3, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/bot-a", token=owner_b)
        s4, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=owner_b)
        s5, nobody, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/nobody", token=owner)
        ok7 = (c1 == 200 and rv.returncode == 0 and s1 == 200 and set(rows) == {"owner-a", "bot-a", "yk-c", "old-d"}
               and [t["id"] for t in b.get("open_tasks", [])] == [tid] and b["open_tasks"][0]["progress_note"].endswith("화면 표를 만든다")
               and b.get("last_seen_at") and b.get("client_version_seen") == "hub-client/9.9"
               and rows["old-d"]["archived"] is True and rows["yk-c"]["human_approved"] is False
               and all(r["guide_state"] == "never" for r in rows.values())
               and s2 == 200 and one["handoff"]["handoff"]["baseline"] == "기준선 X" and one["handoff"]["version"] == 1
               and one["callsign"]["handoff_updated_at"] and s3 == 403 and s4 == 403 and s5 == 404)
        _record("case 7 (콜사인 표 — 지금 하는 일 · 마지막 활동 · 클라이언트 판 · 보관 · handoff 읽기)", ok7,
                f"{c1} rv={rv.returncode} {s1} bot={b} {s2} {s3} {s4} {s5}")

        # 8 받은 지침 판 — 렌더 → 세션 시작 2단계에서 판을 잰다.
        def entry_head(content: str) -> str:
            return "".join(line + "\n" for line in content.splitlines()[:40])

        def start_with(heads: dict[str, str]) -> tuple[int, Any]:
            return _tool(hub.base, "hub_session_start", {"repo_results": {f"entry_head:{p}": {"rc": 0, "output": o}
                                                                          for p, o in heads.items()}}, bot)

        g1, cl = _tool(hub.base, "hub_guide_render", {"harness": "claude-code"}, bot)
        g2, cx = _tool(hub.base, "hub_guide_render", {"harness": "codex"}, bot)
        st1, out1 = start_with({cl["path"]: entry_head(cl["step"]["content"]), cx["path"]: entry_head(cx["step"]["content"])})
        _, after1, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=owner)
        r1 = {c["id"]: c for c in after1["callsigns"]}["bot-a"]
        guide = tmp / "guide.md"
        guide.write_text("# 새 지침\n", encoding="utf-8")
        gs = _admin(db, "guide", "set", "--project", pid, "--file", str(guide))
        _, after2, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=owner)
        r2 = {c["id"]: c for c in after2["callsigns"]}["bot-a"]
        # 섞인 판: 두 진입 파일 중 하나만 새 판 — 어느 쪽이 먼저 읽혀도 기록이 바뀌면 안 되므로 양쪽 순서를 다 잰다.
        g3, cx2 = _tool(hub.base, "hub_guide_render", {"harness": "codex"}, bot)
        st2, _ = start_with({cl["path"]: entry_head(cl["step"]["content"]), cx["path"]: entry_head(cx2["step"]["content"])})
        _, mid, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=owner)
        r_mid = {c["id"]: c for c in mid["callsigns"]}["bot-a"]
        g4, cl2 = _tool(hub.base, "hub_guide_render", {"harness": "claude-code"}, bot)
        st3, _ = start_with({cl["path"]: entry_head(cl2["step"]["content"]), cx["path"]: entry_head(cx["step"]["content"])})
        _, after3, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=owner)
        r3 = {c["id"]: c for c in after3["callsigns"]}["bot-a"]
        ok8 = (g1 == g2 == g3 == g4 == 200 and st1 == 200 and st3 == 200 and r_mid["guide_version_seen"] == r1["guide_version_seen"] and out1["hub"]["guide"]["changed"] is False
               and r1["guide_state"] == "current" and r1["guide_version_seen"] == after1["guide_current"]
               and gs.returncode == 0 and r2["guide_state"] == "stale" and after2["guide_current"] != after1["guide_current"]
               and st2 == 200 and r3["guide_state"] == "stale" and r3["guide_version_seen"] == r1["guide_version_seen"])
        _record("case 8 (받은 지침 판 — 렌더 · 세션 시작 뒤 최신, 새 판 뒤 옛 지침, 섞이면 기록 불변)", ok8,
                f"{g1} {g2} {g3} {st1} r1={r1.get('guide_state')}/{r1.get('guide_version_seen')} cur={after1.get('guide_current')} "
                f"gs={gs.returncode} r2={r2.get('guide_state')} {st2} r3={r3.get('guide_state')}/{r3.get('guide_version_seen')}")

        # 9 화면 승인
        path = f"/api/projects/{pid}/callsigns/yk-c/approve"
        a1, _, _ = _req(hub.base, path, token=bot, method="POST", body={})
        a2, _, _ = _req(hub.base, path, token=regs["yk-c"], method="POST", body={})
        a3, _, _ = _req(hub.base, path, token=owner_b, method="POST", body={})
        a4, ok_appr, _ = _req(hub.base, path, token=owner, method="POST", body={})
        _, me, _ = _req(hub.base, f"/api/projects/{pid}", token=regs["yk-c"])
        ok9 = (a1 == a2 == a3 == 403 and a4 == 200 and ok_appr.get("changed") is True and me["principal"]["can_answer"] is True)
        _record("case 9 (화면 승인 — 소유자만, 승인 뒤 결정에 답할 수 있다)", ok9, f"{a1} {a2} {a3} {a4} {me.get('principal')}")
    finally:
        hub.stop()


def case_10_11_12(tmp: Path) -> None:
    db = tmp / "guide.db"
    Hub(db).stop()
    _admin(db, "token", "issue", "--role", "web", "--name", "screen")
    hub = Hub(db, extra=("--web-token-name", "screen"))
    try:
        pid, owner = _project(hub, "guide")
        _, owner_b = _project(hub, "guide-b", "owner-b")
        regs = {cs: hub.call("hub_callsign_register", {"project_id": pid, "callsign": cs, "kind": kind})[1]["token"]
                for cs, kind in (("bot-a", "agent"), ("yk-p", "human"))}
        bot, pending = regs["bot-a"], regs["yk-p"]
        gpath = f"/api/projects/{pid}/guide"

        def version() -> int:
            return int(_req(hub.base, gpath)[1]["version"])

        # 10 제안 · 승인
        e1, d1 = _tool(hub.base, "hub_guide_propose", {"base_version": 0, "body": "# 지침 A\n", "note": "봇 제안"}, bot)
        e2, d2, _ = _req(hub.base, gpath, token=pending, method="POST", body={"base_version": 0, "body": "# 지침 B\n"})
        v_after_props = version()
        e3, _, _ = _req(hub.base, f"{gpath}/proposals/{d1.get('proposal_id')}", token=bot, method="POST", body={"approve": True})
        e4, _, _ = _req(hub.base, f"{gpath}/proposals/{d1.get('proposal_id')}", method="POST", body={"approve": True})
        e5, ap, _ = _req(hub.base, f"{gpath}/proposals/{d1.get('proposal_id')}", token=owner, method="POST", body={"approve": True})
        v1 = version()
        e6, dup, _ = _req(hub.base, f"{gpath}/proposals/{d1.get('proposal_id')}", token=owner, method="POST", body={"approve": False})
        e7, direct = _tool(hub.base, "hub_guide_propose", {"base_version": 1, "body": "# 지침 C\n"}, owner)
        v2 = version()
        e8, d8 = _tool(hub.base, "hub_guide_propose", {"base_version": 2, "body": "# 지침 D\n"}, bot)
        e9, rej = _tool(hub.base, "hub_guide_decide", {"proposal_id": d8.get("proposal_id"), "approve": False}, owner)
        s_view, view, _ = _req(hub.base, gpath)
        statuses = {x["id"]: x["status"] for x in view.get("proposals", [])}
        _, ev, _ = _req(hub.base, f"/api/projects/{pid}/events?target_kind=guide", token=owner)
        ok10 = (e1 == 200 and d1.get("status") == "open" and e2 == 200 and d2.get("status") == "open" and v_after_props == 0
                and e3 == 403 and e4 == 403 and e5 == 200 and ap.get("applied_version") == 1 and v1 == 1
                and e6 == 409 and dup.get("error_code") == "already_decided"
                and e7 == 200 and direct.get("status") == "approved" and direct.get("applied_version") == 2 and v2 == 2
                and e8 == 200 and e9 == 200 and rej.get("status") == "rejected" and version() == 2
                and s_view == 200 and view["body"] == "# 지침 C\n" and statuses.get(d2.get("proposal_id")) == "open"
                and view["can_decide"] is False and "+# 지침 A" in next((x["diff"] for x in view.get("proposals", []) if x["id"] == d1.get("proposal_id")), "")
                and [e["callsign"] for e in ev["events"] if e["op"] == "set"] == ["owner-a", "owner-a"])
        _record("case 10 (지침 제안 — agent · 승인 전 human 은 제안, 사람만 판을 올린다, 승인 · 거절 · web 403)", ok10,
                f"{e1}/{d1} {e2}/{d2.get('status')} v={v_after_props} {e3} {e4} {e5} v1={v1} {e6} {e7}/{direct} v2={v2} {e8} {e9}")

        # 11 판 지키기 — 지금 판은 2, yk-p 의 제안(기준 0)은 낡았다.
        f1, stale_p = _tool(hub.base, "hub_guide_propose", {"base_version": 1, "body": "# 낡은\n"}, bot)
        f2, stale_d, _ = _req(hub.base, f"{gpath}/proposals/{d2.get('proposal_id')}", token=owner, method="POST", body={"approve": True})
        big = "# 큰 지침\n" + ("가나다라마바사 " * 1200)
        f3, budget = _tool(hub.base, "hub_guide_propose", {"base_version": 2, "body": big}, owner)
        f3b, budget_b = _tool(hub.base, "hub_guide_propose", {"base_version": 2, "body": big}, bot)
        (tmp / "big.md").write_text(big, encoding="utf-8")
        f4 = _admin(db, "guide", "set", "--project", pid, "--file", str(tmp / "big.md"))
        _, still, _ = _req(hub.base, gpath)
        stale_flag = next((x["stale"] for x in still.get("proposals", []) if x["id"] == d2.get("proposal_id")), None)
        ok11 = (f1 == 409 and stale_p.get("error_code") == "version_conflict" and f2 == 409
                and f3 == 422 and budget.get("error_code") == "entry_budget_exceeded" and f3b == 422
                and f4.returncode != 0 and "entry_budget_exceeded" in f4.stdout and still["version"] == 2 and stale_flag is True
                and len([x for x in still["proposals"] if x["body_md"] == big]) == 0)
        _record("case 11 (지침 판 지키기 — 낡은 base 409, 예산 초과 422 · admin 도 거절, 판 불변)", ok11,
                f"{f1} {f2}/{stale_d} {f3}/{budget.get('error_code')} {f3b} admin={f4.returncode}:{f4.stdout[:120]} v={still['version']}")

        # 12 위키 읽기
        hub.call("hub_wiki_ingest", {"summary": "첫 페이지", "pages": [
            {"path": "concepts/hub.md", "body": "---\ntitle: 허브\n---\n# 허브\n\n[화면](../decisions/ui.md) 을 본다.\n", "expected_version": 0},
            {"path": "decisions/ui.md", "body": "# 화면 결정\n\n허브 화면은 상대 경로.\n", "expected_version": 0}]}, owner)
        w1, lst, _ = _req(hub.base, f"/api/projects/{pid}/wiki")
        w2, hits, _ = _req(hub.base, f"/api/projects/{pid}/wiki?q=%EC%83%81%EB%8C%80", token=bot)
        w3, page, _ = _req(hub.base, f"/api/projects/{pid}/wiki/page?path=concepts/hub.md", token=pending)
        w4, idx, _ = _req(hub.base, f"/api/projects/{pid}/wiki/page?path=index.md")
        w5, _, _ = _req(hub.base, f"/api/projects/{pid}/wiki", token=owner_b)
        w6, _, _ = _req(hub.base, f"/api/projects/{pid}/wiki/page?path=../etc.md", token=owner)
        w7, _, _ = _req(hub.base, f"/api/projects/{pid}/wiki/page?path=nope.md", token=owner)
        ok12 = (w1 == 200 and sorted(x["path"] for x in lst["pages"]) == ["concepts/hub.md", "decisions/ui.md"]
                and "index.md" in lst["generated"] and w2 == 200 and [h["path"] for h in hits["hits"]] == ["decisions/ui.md"]
                and w3 == 200 and "../decisions/ui.md" in page["body"] and w4 == 200 and idx.get("generated") is True
                and "[[concepts/hub]]" in idx["body"] and w5 == 403 and w6 == 400 and w7 == 404)
        _record("case 12 (위키 읽기 — 목록 · 검색 · 페이지 · index.md, 남의 프로젝트 403)", ok12,
                f"{w1} {w2}/{hits} {w3} {w4} {w5} {w6} {w7}")
    finally:
        hub.stop()


def case_13_14_15(tmp: Path) -> None:
    db = tmp / "orch_ui.db"
    Hub(db).stop()
    _admin(db, "token", "issue", "--role", "web", "--name", "screen")
    hub = Hub(db, extra=("--web-token-name", "screen"))
    try:
        pid, owner = _project(hub, "orch-ui")
        _, owner_b = _project(hub, "orch-ui-b", "owner-b")
        bot = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "bot-a", "kind": "agent"})[1]["token"]
        hum_p = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "yk-p", "kind": "human"})[1]["token"]

        tid = _task(hub, owner)
        s_o = hub.call("hub_session_start", {"session": {"harness": "claude-code"}}, owner)[1]["session"]["id"]
        s_w = hub.call("hub_session_start", {"session": {"harness": "codex", "kind": "worker"}}, bot)[1]["session"]["id"]

        # 13 오케스트레이션 화면 API (조회 · 비소유자 제어 403 · 소유자 lease/halt/중계 초대/승인/거두기 · unacknowledged)
        st_unauth_orch, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration", token=owner_b)
        st_l_deny, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/lease", token=bot,
                               method="POST", body={"action": "declare", "session": s_o})
        st_l_pen, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/lease", token=hum_p,
                              method="POST", body={"action": "declare", "session": s_o})
        st_l_ok, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/lease", token=owner,
                             method="POST", body={"action": "declare", "session": s_o})

        st_inv_deny, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/relays/invite",
                                 token=bot, method="POST", body={})
        st_inv_ok, inv_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/relays/invite",
                                     token=owner, method="POST", body={})
        invite_code = inv_doc.get("invite", "") if isinstance(inv_doc, dict) else ""
        # 중계 등록 (초대 코드 소비)
        req_reg = urllib.request.Request(
            f"{hub.base}/v1/relay/register",
            data=json.dumps({"invite": invite_code, "name": "pc-ui", "harnesses": ["fake"]}).encode("utf-8"),
            method="POST",
            headers={"content-type": "application/json"},
        )
        with urllib.request.urlopen(req_reg, timeout=20) as rr:
            host_id = json.loads(rr.read().decode("utf-8"))["host_id"]

        _, sr_doc = _tool(hub.base, "hub_orch_request_session",
                          {"session": s_o, "host_id": host_id, "dir_alias": "w", "harness": "fake"}, owner)
        rid = sr_doc["request"]["id"]
        _, _as = _tool(hub.base, "hub_orch_assign", {"session": s_o, "task_id": tid, "to_session": s_w}, owner)
        # unacknowledged 1건 표시를 위해 inbox_message 한 건을 강제로 unacknowledged 로 둔다
        with sqlite3.connect(str(db)) as c:
            c.execute(
                "INSERT INTO inbox_message (project_id, id, to_kind, to_id, from_callsign, from_session, "
                "from_orchestrator, kind, body_json, ref_task, state, delivered_via, delivered_at, created_at) "
                "VALUES (?, 'MSG-20261122-aaaaaaaaaaaa', 'session', ?, 'owner-a', ?, 1, 'note', '\"지연\"', ?, "
                "'unacknowledged', 'piggyback', '2026-11-22T00:00:00+00:00', '2026-11-22T00:00:00+00:00')",
                (pid, s_w, s_o, tid),
            )

        st_proj, proj_doc, _ = _req(hub.base, f"/api/projects/{pid}", token=owner)
        st_orch, orch_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration")  # web 공용 토큰 읽기
        st_apr_deny, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/approvals/{rid}",
                                 token=bot, method="POST", body={"decision": "approve"})
        st_apr_ok, apr_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/approvals/{rid}",
                                     token=owner, method="POST", body={"decision": "approve", "note": "웹 승인"})
        st_halt_deny, _, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/halt",
                                  token=hum_p, method="POST", body={"on": True})
        st_halt_ok, halt_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/halt",
                                       token=owner, method="POST", body={"on": True})
        st_halt_off, halt_off, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/halt",
                                        token=owner, method="POST", body={"on": False})
        st_rel_ok, rel_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/lease",
                                     token=owner, method="POST", body={"action": "release"})
        st_rev_ok, rev_doc, _ = _req(hub.base, f"/api/projects/{pid}/orchestration/relays/{host_id}/revoke",
                                     token=owner, method="POST", body={})

        ok13 = (st_unauth_orch == 403 and st_l_deny == 403 and st_l_pen == 403 and st_l_ok == 200
                and st_inv_deny == 403 and st_inv_ok == 200 and invite_code.startswith("wri_")
                and st_orch == 200 and len(orch_doc.get("sessions", [])) == 2
                and len(orch_doc.get("assignments", [])) == 1 and len(orch_doc.get("unacknowledged", [])) == 1
                and orch_doc.get("requests", [{}])[0].get("state") == "pending_approval"
                and len(orch_doc.get("hosts", [])) == 1 and orch_doc.get("orchestrator", {}).get("session") == s_o
                and st_apr_deny == 403 and st_apr_ok == 200 and apr_doc.get("request", {}).get("state") == "approved"
                and st_halt_deny == 403 and st_halt_ok == 200 and halt_doc.get("halted") is True
                and st_halt_off == 200 and halt_off.get("halted") is False
                and st_rel_ok == 200 and rel_doc.get("released") is True
                and st_rev_ok == 200 and rev_doc.get("revoked") is True)
        _record("case 13 (오케스트레이션 화면 — 조회 · 승인 대기 · halt · lease · unacknowledged · 중계 초대/거두기 · 비소유자 403)", ok13,
                f"unauth={st_unauth_orch} lease={st_l_deny}/{st_l_pen}/{st_l_ok} inv={st_inv_deny}/{st_inv_ok} "
                f"orch={st_orch} apr={st_apr_deny}/{st_apr_ok} halt={st_halt_deny}/{st_halt_ok} rev={st_rev_ok}")

        # 14 로드맵 화면 API
        st_rm_empty, rm_empty, _ = _req(hub.base, f"/api/projects/{pid}/roadmap")
        r1, _ = _tool(hub.base, "hub_roadmap_put", {"path": "index.md", "expected_version": 0, "body": (
            "# Roadmap — orch-ui\n\n## Milestones\n\n"
            "- **M-001** [implementation] 첫 마일스톤 — status: in_progress\n"
            "  - path: [`./M-001-first.md`](./M-001-first.md)\n")}, owner)
        r2, _ = _tool(hub.base, "hub_roadmap_put", {"path": "M-001-first.md", "expected_version": 0, "body": (
            "---\nid: M-001\ntitle: 첫 마일스톤\nsdlc_phase: implementation\nstatus: in_progress\n"
            "order: 1\nparallel_allowed: []\ndeliverables: []\n---\n\n# M-001\n\n## WBS\n\n- **WBS-1.1** 첫 작업\n")}, owner)
        st_rm_ok, rm_doc, _ = _req(hub.base, f"/api/projects/{pid}/roadmap")
        st_rm_403, _, _ = _req(hub.base, f"/api/projects/{pid}/roadmap", token=owner_b)
        rm_state = rm_doc.get("roadmap_state") if isinstance(rm_doc, dict) else None
        ok14 = (st_rm_empty == 200 and rm_empty.get("roadmap_state") is None
                and r1 == 200 and r2 == 200 and st_rm_ok == 200 and st_rm_403 == 403
                and isinstance(rm_state, dict) and rm_state.get("current_milestone_id") == "M-001"
                and rm_state.get("milestones", [{}])[0].get("wbs", [{}])[0].get("id") == "WBS-1.1")
        _record("case 14 (로드맵 화면 — 미등록 None · 등록 뒤 마일스톤/WBS 파생 · 남의 프로젝트 403)", ok14,
                f"empty={st_rm_empty}/{rm_empty} put={r1}/{r2} rm={st_rm_ok}/{st_rm_403}")

        # 15 프로젝트 요약 KPI + 1.x UX 규약(모바일 열 숨김 없음 · 결정 라디오 카드/클레임 트리)
        sum_doc = proj_doc.get("summary") if isinstance(proj_doc, dict) else {}
        css_src = (STATIC / "hub.css").read_text(encoding="utf-8")
        js_src = HUB_JS
        ok15 = (st_proj == 200 and sum_doc.get("open_decision_tasks") == 1 and sum_doc.get("pending_approvals") == 1
                and sum_doc.get("unacknowledged") == 1 and sum_doc.get("open_assignments") == 1
                and sum_doc.get("unknown_sessions") == 0 and sum_doc.get("sessions_total") == 2
                and "nth-child(n+4)" not in css_src
                and 'details", { class: "claim"' in js_src and 'type: "radio"' in js_src and "showRefreshNotice" in js_src)
        _record("case 15 (요약 KPI · 모바일 열 보존 · 주장 트리/라디오 결정 · dirty 보호 자동 갱신)", ok15,
                f"summary={sum_doc}")
    finally:
        hub.stop()


def case_16_accounts_confirmations(tmp: Path) -> None:
    db = tmp / "account-confirm.db"
    hub = Hub(db)
    try:
        pid, owner = _project(hub, "account-confirm")
        pid_b, owner_b = _project(hub, "account-confirm-other", "owner-other")
        agent = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "agent-ask", "kind": "agent"})[1]["token"]
        agent_session = hub.call("hub_session_start", {"session": {"harness": "codex", "kind": "worker"}}, agent)[1]["session"]["id"]
        status, enrolled, headers = _req(hub.base, "/api/account/enroll", method="POST", token=owner,
                                         body={"username": "project-owner", "display_name": "Project Owner",
                                               "password": "long-test-password-123"})
        cookie_header = headers.get("set-cookie", "")
        session_cookie = cookie_header.split(";", 1)[0]
        s_link, linked, _ = _req(hub.base, "/api/account/link", method="POST", token=owner_b,
                                 body={}, cookie=session_cookie)
        s_projects, projects, _ = _req(hub.base, "/api/projects", cookie=session_cookie)
        s_account_project, account_project, _ = _req(hub.base, f"/api/projects/{pid}", cookie=session_cookie)
        s_task, requested = _tool(hub.base, "hub_approval_request", {"session": agent_session, "title": "배포 설정",
                                  "question": "운영 반영을 진행할까요?", "details": "검증 완료"}, agent)
        request_id = requested.get("request", {}).get("id", "")
        s_list, pending, _ = _req(hub.base, f"/api/projects/{pid}/confirmations", cookie=session_cookie)
        owner_session = hub.call("hub_session_start", {"session": {"harness": "codex"}}, owner)[1]["session"]["id"]
        s_agent_decide, agent_decide = _tool(hub.base, "hub_inbox_ack", {"session": owner_session,
                                       "message_id": request_id, "decision": "seen"}, owner)
        s_csrf, _, _ = _req(hub.base, f"/api/projects/{pid}/confirmations/{request_id}", method="POST",
                            body={"decision": "approve"}, cookie=session_cookie, origin="https://evil.example")
        s_decide, approved, _ = _req(hub.base, f"/api/projects/{pid}/confirmations/{request_id}", method="POST",
                                     body={"decision": "approve", "note": "진행 승인"}, cookie=session_cookie)
        s_reject_req, rejected_request = _tool(hub.base, "hub_approval_request", {"session": agent_session,
                                           "title": "운영 비밀 교체", "question": "지금 교체할까요?"}, agent)
        rejected_id = rejected_request.get("request", {}).get("id", "")
        s_reject, rejected, _ = _req(hub.base, f"/api/projects/{pid}/confirmations/{rejected_id}", method="POST",
                                     body={"decision": "reject", "note": "변경 창이 아니다"}, cookie=session_cookie)
        s_inbox, inbox = _tool(hub.base, "hub_inbox_list", {"session": agent_session}, agent)
        results = [m for m in inbox.get("messages", []) if m.get("body", {}).get("event") == "confirmation_result"]
        s_replay, replay, _ = _req(hub.base, f"/api/projects/{pid}/confirmations/{request_id}", method="POST",
                                   body={"decision": "approve", "note": "진행 승인"}, cookie=session_cookie)
        s_wrong, _, _ = _req(hub.base, f"/api/projects/{pid}/confirmations", token=agent)
        s_login, logged, login_headers = _req(hub.base, "/api/account/login", method="POST",
                                              body={"username": "project-owner", "password": "long-test-password-123"})
        s_bad_login, _, _ = _req(hub.base, "/api/account/login", method="POST",
                                 body={"username": "project-owner", "password": "wrong"})
        for _ in range(7):
            _req(hub.base, "/api/account/login", method="POST",
                 body={"username": "project-owner", "password": "wrong"})
        s_locked, locked, _ = _req(hub.base, "/api/account/login", method="POST",
                                   body={"username": "project-owner", "password": "wrong"})
        raw_db = db.read_bytes()
        ok = (status == 200 and "httponly" in cookie_header.lower() and "samesite=strict" in cookie_header.lower()
              and s_link == 200 and linked.get("linked", {}).get("project_id") == pid_b
              and s_projects == 200 and projects.get("principal", {}).get("kind") == "account"
              and {p["id"] for p in projects["projects"]} == {pid, pid_b}
              and s_account_project == 200 and account_project.get("principal", {}).get("auth_mode") == "account"
              and s_task == 200 and s_list == 200 and len(pending.get("requests", [])) == 1
              and s_agent_decide == 403 and agent_decide.get("error_code") == "human_decision_required"
              and s_csrf == 403 and s_decide == 200 and approved.get("request", {}).get("state") == "approved"
              and s_reject_req == 200 and s_reject == 200 and rejected.get("request", {}).get("state") == "rejected"
              and s_inbox == 200 and len(results) == 2
              and {m["body"].get("decision") for m in results} == {"approve", "reject"}
              and s_replay == 200 and replay.get("unchanged") is True
              and s_wrong == 403 and s_login == 200 and logged.get("account", {}).get("username") == "project-owner"
              and bool(login_headers.get("set-cookie")) and s_bad_login == 401 and s_locked == 429
              and locked.get("error_code") == "login_rate_limited"
              and b"long-test-password-123" not in raw_db and owner.encode() not in raw_db)
        _record("case 16 (허브 계정 등록/로그인 쿠키 · 확인 요청 결정 · 받은편지함 결과 · 멱등성 · 권한 경계)", ok,
                f"enroll={status} projects={s_projects} request={s_task}:{requested}/{s_list} decision={s_decide} inbox={s_inbox} replay={s_replay} wrong={s_wrong} login={s_login}/{s_bad_login}")
    finally:
        hub.stop()


def case_17_proxy_origin(tmp: Path, impl: str, cmd: list[str] | None) -> None:
    """리버스 프록시 뒤 — Host 가 안쪽 주소이고 X-Forwarded-Proto 가 없어도 공개 주소 출처로 등록 · 로그인 · 결정이 된다."""
    hub = Hub(tmp / f"proxy-{impl}.db", extra=("--public-url", "https://home.example/workflow"), cmd_prefix=cmd)
    try:
        _, owner = _project(hub, "proxy-origin")
        body = {"username": "proxy-owner", "display_name": "P", "password": "long-test-password-123"}
        enroll = lambda origin: _req(hub.base, "/api/account/enroll", method="POST", token=owner, body=body, origin=origin)  # noqa: E731
        short = _req(hub.base, "/api/account/enroll", method="POST", token=owner, body={**body, "password": "short-7"}, origin="https://home.example")
        body["password"] = "eight-ch"
        bad = [enroll(o)[0] for o in ("https://evil.example", "http://home.example", "https://home.example.evil", "https://home.example:8443", "null")]
        st, _, head = enroll("https://home.example")
        cookie = head.get("set-cookie", "")
        login = lambda origin: _req(hub.base, "/api/account/login", method="POST", body=body, origin=origin)  # noqa: E731
        st_login, _, _ = login("https://home.example")
        site = lambda origin, fetch: _req(hub.base, "/api/account/login", method="POST", body=body, origin=origin, fetch_site=fetch)  # noqa: E731
        # 홈랩 프록시 실측(2026-11-24): 자기 Origin 을 http 로 바꾼다 — same-origin 표식이 있을 때만 받는다
        st_rw, _, rw_head = site("http://home.example", "same-origin")
        rw_bad = [site(o, f)[0] for o, f in (("http://home.example", "cross-site"), ("http://home.example", "same-site"),
                                             ("http://evil.example", "same-origin"), ("http://home.example:81", "same-origin"))]
        rw_ok = st_rw == 200 and rw_bad == [403] * 4 and "secure" in rw_head.get("set-cookie", "").lower()
        st_lan, _, lan_head = login(hub.base)  # 안쪽 주소로 직접 — 그대로 된다
        lan = lan_head.get("set-cookie", "")
        session = cookie.split(";", 1)[0]
        act = lambda origin: _req(hub.base, "/api/account/logout", method="POST", body={}, cookie=session, origin=origin)[0]  # noqa: E731
        st_evil, st_out = act("https://evil.example"), act("https://home.example")
        ok = (bad == [403] * 5 and short[0] == 400 and short[1].get("detail", {}).get("field") == "password" and st == 200 and st_login == 200 and st_lan == 200 and "secure" in cookie.lower()
              and "path=/workflow" in cookie.lower() and "secure" not in lan.lower() and "path=/" in lan.lower()
              and "path=/workflow" not in lan.lower() and st_evil == 403 and st_out == 200 and rw_ok)
        _record(f"case 17 (프록시 뒤 공개 주소 출처 · 쿠키 Secure/Path) [{impl}]", ok,
                f"bad={bad} short={short[:2]} enroll={st} login={st_login}/{st_lan} cookie={cookie.split(';', 1)[1:]} lan={lan.split(';', 1)[1:]} logout={st_evil}/{st_out} rewritten={st_rw}/{rw_bad}")
    finally:
        hub.stop()


def case_18_open_signup(tmp: Path, impl: str, cmd: list[str] | None) -> None:
    """토큰 없는 가입 — 가입만으로는 아무 프로젝트도 열리지 않고, 참여하면 승인 전 사람 콜사인, 실행 승인은 소유자만."""
    db = tmp / f"signup-{impl}.db"
    hub = Hub(db, cmd_prefix=cmd)
    try:
        pid, owner = _project(hub, "signup")
        post = lambda path, body, cookie="", token=None: _req(hub.base, path, method="POST", body=body, cookie=cookie or None, token=token)  # noqa: E731
        user = {"username": "new-user", "display_name": "New", "password": "eight-ch"}
        st, _, head = post("/api/account/enroll", user)
        cookie = head.get("set-cookie", "").split(";", 1)[0]
        got: dict[str, Any] = {"signup": st, "dup": post("/api/account/enroll", user)[0],
                               "bad token": post("/api/account/enroll", {**user, "username": "other"}, token="nope")[0]}
        agent = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "agent-s", "kind": "agent"})[1]["token"]
        got["agent token"] = post("/api/account/enroll", {**user, "username": "other"}, token=agent)[0]
        got["projects"] = _req(hub.base, "/api/projects", cookie=cookie)[1]["projects"]
        got["read"] = [_req(hub.base, f"/api/projects/{pid}{p}", cookie=cookie)[0] for p in ("", "/tasks", "/callsigns", "/confirmations", "/wiki")]
        got["register"] = post(f"/api/projects/{pid}/callsigns", {"callsign": "sneaky", "kind": "human"}, cookie)[0]
        got["admin"] = _req(hub.base, "/api/harness-reports", cookie=cookie)[0]
        got["join none"] = post("/api/account/join", {"project": pid, "callsign": "new-h"})[0]
        got["join missing"] = post("/api/account/join", {"project": "https://github.com/no/such", "callsign": "new-h"}, cookie)[0]
        got["join taken"] = post("/api/account/join", {"project": pid, "callsign": "agent-s"}, cookie)[0]
        st_j, joined, _ = post("/api/account/join", {"project": pid, "callsign": "new-h"}, cookie)
        got["join"] = (st_j, joined.get("joined", {}).get("human_pending"), "token" in json.dumps(joined))
        got["join again"] = post("/api/account/join", {"project": pid, "callsign": "new-h2"}, cookie)[0]
        me = _req(hub.base, f"/api/projects/{pid}", cookie=cookie)[1]["principal"]
        got["me"] = (me["role"], me["human_approved"], me["can_manage"])
        got["confirmations"] = _req(hub.base, f"/api/projects/{pid}/confirmations", cookie=cookie)[0]
        got["self approve"] = post(f"/api/projects/{pid}/callsigns/new-h/approve", {}, cookie)[0]
        got["owner approve"] = hub.call("hub_callsign_approve", {"callsign": "new-h"}, owner)[0]
        me2 = _req(hub.base, f"/api/projects/{pid}", cookie=cookie)[1]["principal"]
        got["approved me"] = (me2["role"], me2["human_approved"], me2["can_manage"])
        got["still not owner"] = _req(hub.base, f"/api/projects/{pid}/confirmations", cookie=cookie)[0]
        import sqlite3  # noqa: PLC0415
        with sqlite3.connect(db) as c:
            c.execute("UPDATE hub_account_login_attempt SET attempts = 30 WHERE username_hash = 'signup:open'")
        got["limit"] = post("/api/account/enroll", {**user, "username": "late"})[0]
        got["login ok"] = post("/api/account/login", user)[0]
        with sqlite3.connect(db) as c:
            c.execute("UPDATE hub_account_login_attempt SET window_started_at = '2000-01-01T00:00:00+00:00' WHERE username_hash = 'signup:open'")
        got["window"] = post("/api/account/enroll", {**user, "username": "late"})[0]
        want = {"signup": 200, "dup": 409, "bad token": 403, "agent token": 403, "projects": [], "read": [403] * 5, "register": 403, "admin": 403,
                "join none": 401, "join missing": 404, "join taken": 409, "join": (200, True, False), "join again": 409,
                "me": ("editor", False, False), "confirmations": 403, "self approve": 403, "owner approve": 200,
                "approved me": ("editor", True, False), "still not owner": 403, "limit": 429, "login ok": 200, "window": 200}
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        _record(f"case 18 (토큰 없는 가입 · 참여 승인 전 · 실행 승인은 소유자만 · 가입 상한) [{impl}]", not diff, f"diff={diff}")
    finally:
        hub.stop()


def case_19_account_admin(tmp: Path, impl: str, cmd: list[str] | None) -> None:
    """계정 관리자 권한 — 서버 CLI 로 첫 관리자, 관리자 계정은 admin 토큰과 같은 관리 화면, 화면에서 주고 거둠, 거두면 즉시."""
    db = tmp / f"account-admin-{impl}.db"
    hub = Hub(db, cmd_prefix=cmd)
    prefix = list(cmd) if cmd is not None else [sys.executable, "-m", "workflow_kit", "hub"]

    def admin_cli(*args: str) -> tuple[int, Any]:
        cp = subprocess.run([*prefix, "admin", "--db", str(db), "account", *args], capture_output=True,
                            encoding="utf-8", env=_env(), timeout=60)
        try:
            return cp.returncode, json.loads(cp.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return cp.returncode, {"stdout": cp.stdout[-300:], "stderr": cp.stderr[-300:]}

    try:
        pid, _owner = _project(hub, "account-admin")
        post = lambda path, body, cookie: _req(hub.base, path, method="POST", body=body, cookie=cookie)  # noqa: E731

        def enroll(name: str) -> str:
            st, _, head = post("/api/account/enroll", {"username": name, "display_name": name.title(), "password": "eight-ch"}, None)
            assert st == 200, (name, st)
            return head.get("set-cookie", "").split(";", 1)[0]

        boss, plain = enroll("boss"), enroll("plain")
        kind = lambda cookie: _req(hub.base, "/api/session", cookie=cookie)[1].get("principal", {}).get("kind")  # noqa: E731
        got: dict[str, Any] = {
            "before kind": kind(boss), "before accounts": _req(hub.base, "/api/accounts", cookie=boss)[0],
            "before reports": _req(hub.base, "/api/harness-reports", cookie=boss)[0],
            "before project": _req(hub.base, f"/api/projects/{pid}/callsigns", cookie=boss)[0],
            "cli usage": admin_cli("admin", "--username", "boss")[0] != 0,
            "cli missing": admin_cli("admin", "--username", "nobody", "--grant")[1].get("error_code"),
        }
        rc, granted = admin_cli("admin", "--username", "boss", "--grant")
        got["cli grant"] = (rc, granted.get("is_admin"), granted.get("changed"))
        got["cli again"] = admin_cli("admin", "--username", "BOSS", "--grant")[1].get("changed")
        got["cli list"] = sorted((a["username"], a["is_admin"]) for a in admin_cli("list")[1].get("accounts", []))
        session = _req(hub.base, "/api/session", cookie=boss)[1]
        got["after kind"] = (session.get("principal", {}).get("kind"), (session.get("account") or {}).get("username"))
        st_acc, accs, _ = _req(hub.base, "/api/accounts", cookie=boss)
        got["accounts"] = (st_acc, sorted((a["username"], a["is_admin"]) for a in accs.get("accounts", [])),
                           "password" in json.dumps(accs))
        got["reports"] = _req(hub.base, "/api/harness-reports", cookie=boss)[0]
        st_p, projects, _ = _req(hub.base, "/api/projects", cookie=boss)
        got["projects"] = (st_p, [p["id"] for p in projects.get("projects", [])], (projects.get("account") or {}).get("username"))
        got["project"] = _req(hub.base, f"/api/projects/{pid}/callsigns", cookie=boss)[0]
        got["plain forbidden"] = post("/api/accounts/boss/admin", {"admin": False}, plain)[0]
        got["bad body"] = post("/api/accounts/plain/admin", {"admin": "yes"}, boss)[0]
        got["unknown"] = post("/api/accounts/nobody/admin", {"admin": True}, boss)[0]
        got["grant plain"] = post("/api/accounts/plain/admin", {"admin": True}, boss)[:2][0]
        got["plain kind"] = kind(plain)
        got["revoke boss"] = post("/api/accounts/boss/admin", {"admin": False}, plain)[0]
        got["boss now"] = (kind(boss), _req(hub.base, "/api/accounts", cookie=boss)[0], _req(hub.base, "/api/harness-reports", cookie=boss)[0])
        with sqlite3.connect(db) as conn:
            got["events"] = [tuple(r) for r in conn.execute(
                "SELECT target_id, op, callsign FROM event WHERE target_kind = 'hub_account' AND op LIKE '%admin' ORDER BY seq")]
        want = {"before kind": "account", "before accounts": 403, "before reports": 403, "before project": 403,
                "cli usage": True, "cli missing": "not_found", "cli grant": (0, True, True), "cli again": False,
                "cli list": [("boss", True), ("plain", False)], "after kind": ("admin", "boss"),
                "accounts": (200, [("boss", True), ("plain", False)], False), "reports": 200,
                "projects": (200, [pid], "boss"), "project": 200, "plain forbidden": 403, "bad body": 400, "unknown": 404,
                "grant plain": 200, "plain kind": "admin", "revoke boss": 200, "boss now": ("account", 403, 403),
                "events": [("boss", "grant_admin", "admin:hub"), ("plain", "grant_admin", "account:boss"),
                           ("boss", "revoke_admin", "account:plain")]}
        diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
        _record(f"case 19 (계정 관리자 권한 — CLI 첫 부여 · admin 토큰과 같은 관리 화면 · 화면에서 주고 거둠 · 즉시 반영) [{impl}]",
                not diff, f"diff={diff}")
    finally:
        hub.stop()


def case_20_admin_callsigns(tmp: Path, impl: str, cmd_prefix: list[str] | None) -> None:
    db = tmp / f"callsign-admin-{impl}.db"
    hub = Hub(db, cmd_prefix=cmd_prefix)
    try:
        pid, owner = _project(hub, f"callsign-admin-{impl}")
        other_pid, other_owner = _project(hub, f"callsign-admin-other-{impl}", "owner-other")
        target = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "new-owner", "kind": "human"})[1]["token"]
        pending = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "pending-human", "kind": "human"})[1]["token"]
        admin_result = _admin(db, "token", "issue", "--role", "admin", "--name", f"callsign-admin-{impl}")
        admin = json.loads(admin_result.stdout)["token"]

        project_status, projects, _ = _req(hub.base, "/api/projects", token=admin)
        listed = {p["id"]: p for p in projects.get("projects", [])}
        board_status, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=admin)
        cross_project_owner, _, _ = _req(hub.base, f"/api/projects/{other_pid}/callsigns", token=owner)
        non_admin_approve, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/pending-human/approve",
                                       token=other_owner, method="POST", body={})
        non_admin_transfer, _, _ = _req(hub.base, f"/api/projects/{pid}/owner", token=owner, method="POST",
                                        body={"callsign": "new-owner", "expected_version": listed.get(pid, {}).get("version", 1)})
        unapproved_transfer, unapproved, _ = _req(hub.base, f"/api/projects/{pid}/owner", token=admin, method="POST",
                                                  body={"callsign": "new-owner", "expected_version": listed[pid]["version"]})
        approved_status, approved, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/new-owner/approve",
                                            token=admin, method="POST", body={})
        pending_status, pending_approved, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/pending-human/approve",
                                                   token=admin, method="POST", body={})
        transfer_status, transfer, _ = _req(hub.base, f"/api/projects/{pid}/owner", token=admin, method="POST",
                                            body={"callsign": "new-owner", "expected_version": listed[pid]["version"]})
        stale_status, stale, _ = _req(hub.base, f"/api/projects/{pid}/owner", token=admin, method="POST",
                                      body={"callsign": "new-owner", "expected_version": listed[pid]["version"]})
        _, updated_board, _ = _req(hub.base, f"/api/projects/{pid}/callsigns", token=admin)
        roles = {c["id"]: c for c in updated_board["callsigns"]}
        _, events, _ = _req(hub.base, f"/api/projects/{pid}/events?target_kind=project&target_id={pid}", token=admin)
        owner_events = [e for e in events["events"] if e["op"] == "owner_transfer"]
        old_owner_authority, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/pending-human/approve",
                                         token=owner, method="POST", body={})
        new_owner_authority, _, _ = _req(hub.base, f"/api/projects/{pid}/callsigns/pending-human/approve",
                                         token=target, method="POST", body={})
        enroll_status, _, enroll_headers = _req(hub.base, "/api/account/enroll", token=target, method="POST",
                                               body={"username": f"project-admin-{impl}", "display_name": "Project Admin",
                                                     "password": "long-test-password-123"})
        account_cookie = enroll_headers.get("set-cookie", "").split(";", 1)[0]
        prefix = list(cmd_prefix) if cmd_prefix is not None else [sys.executable, "-m", "workflow_kit", "hub"]
        grant = subprocess.run([*prefix, "admin", "--db", str(db), "account", "admin", "--username",
                                f"project-admin-{impl}", "--grant"], capture_output=True, encoding="utf-8",
                               env=_env(), timeout=60)
        account_projects_status, account_projects, _ = _req(hub.base, "/api/projects", cookie=account_cookie)
        account_transfer_status, account_transfer, _ = _req(
            hub.base, f"/api/projects/{pid}/owner", method="POST", cookie=account_cookie,
            body={"callsign": "pending-human", "expected_version": transfer.get("version")})
        ok = (admin_result.returncode == 0 and project_status == board_status == 200
              and set((pid, other_pid)).issubset(listed) and listed[pid]["version"] >= 1
              and cross_project_owner == 403 and non_admin_approve == non_admin_transfer == 403
              and unapproved_transfer == 409 and unapproved.get("error_code") == "owner_requires_approved_human"
              and approved_status == pending_status == 200 and approved.get("changed") is True
              and pending_approved.get("human_approved") is True
              and transfer_status == 200 and transfer.get("previous_owner") == "owner-a"
              and transfer.get("owner_callsign") == "new-owner" and transfer.get("version") == listed[pid]["version"] + 1
              and stale_status == 409 and stale.get("error_code") == "version_conflict"
              and roles["owner-a"]["role"] == "editor" and roles["new-owner"]["role"] == "owner"
              and len(owner_events) == 1 and owner_events[0]["callsign"] == f"admin:callsign-admin-{impl}"
              and old_owner_authority == 403 and new_owner_authority == 200
              and enroll_status == 200 and grant.returncode == 0 and account_projects_status == 200
              and account_projects["principal"]["kind"] == "admin"
              and account_transfer_status == 200 and account_transfer.get("previous_owner") == "new-owner"
              and account_transfer.get("owner_callsign") == "pending-human")
        _record(f"case 20 system admin project callsign management [{impl}]", ok,
                f"admin={admin_result.returncode} projects={project_status} board={board_status} cross={cross_project_owner} "
                f"nonadmin={non_admin_approve}/{non_admin_transfer} unapproved={unapproved_transfer} "
                f"approve={approved_status}/{pending_status} transfer={transfer_status}/{transfer} stale={stale_status} "
                f"roles={roles.get('owner-a', {}).get('role')}/{roles.get('new-owner', {}).get('role')} "
                f"actor={owner_events[0].get('callsign') if owner_events else None} old/new={old_owner_authority}/{new_owner_authority} "
                f"account={enroll_status}/{grant.returncode}/{account_projects_status}/{account_transfer_status}")
    finally:
        hub.stop()


def main() -> int:
    print("check_hub_ui")
    with tempfile.TemporaryDirectory(prefix="hub-ui-") as d:
        tmp = Path(d)
        case_1_2_off(tmp)
        case_3_web_on(tmp)
        case_4_5_6(tmp)
        case_7_8_9(tmp)
        case_10_11_12(tmp)
        case_13_14_15(tmp)
        case_16_accounts_confirmations(tmp)
        case_17_proxy_origin(tmp, "python", None)
        case_18_open_signup(tmp, "python", None)
        case_19_account_admin(tmp, "python", None)
        case_20_admin_callsigns(tmp, "python", None)
        go_cmd, reason = _resolve_go_hub(tmp)
        if go_cmd is None:
            print(f"    [unmeasured] go 허브 미측정: {reason}")
        else:
            case_17_proxy_origin(tmp, "go", go_cmd)
            case_18_open_signup(tmp, "go", go_cmd)
            case_19_account_admin(tmp, "go", go_cmd)
            case_20_admin_callsigns(tmp, "go", go_cmd)
    print(f"PASS {len(_passes)} · FAIL {len(_failures)}")
    for f in _failures:
        print(f"  FAIL {f}")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())

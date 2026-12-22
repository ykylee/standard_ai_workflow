#!/usr/bin/env python3
"""허브 화면을 실제 브라우저로 그린다 — 전 화면 (TASK-2026-11-25-claude-plex-001).

API 응답만 재면 화면이 깨져도 green 이다: 로드맵 화면은 M-053 부터 카드 대신 ``[object HTMLElement]`` 만 보였다.
Chrome headless 의 ``--dump-dom`` 으로 그린다 (Python 허브 · Go 허브 둘 다). 계정 쿠키는 앞에 둔 프록시가 싣는다.
브라우저가 없으면 **미측정**이라고 알린다 — 통과로 세지 않는다.

1. 화면 목록 — hub.js 의 ``view*`` 함수가 하나도 빠짐없이 아래 표에 있다
2. 전 화면 — ``[object `` · JS 오류 · '불러오는 중' · 오류 알림이 없고 그 화면의 내용이 있다
3. 로드맵 — 열린 마일스톤이 먼저, 완료는 접기 안
5. 확인 요청 — 문서 차이가 줄마다 맞고, 보이지 않는 문자를 드러내고, 낡은 요청의 승인 단추를 끈다 · 미확인 메시지 정리
4. 오케스트레이션 — 미확인 메시지 본문(객체 · 문자열), 계정 로그인 소유자의 승인 · 정지 · 거두기 · lease · 초대 버튼이 실제로 동작
8. 넓은 폭(1280 · 1920) 운영 규모 · 긴 이름 진척 띠 넘침 0 · 탭 사이 제목 · 탭 막대 자리 같음 (2026-11-27 소유자 보고)
7. 재채점 P3 — 탭 aria-current · 현재 마일스톤 이름표 · 단추 44px(넓은 · 좁은 폭) · 용어집이 개요 밖에도
6. 재채점 P2 — 진척 띠와 로드맵 화면의 마일스톤 순서가 같다 · DCR 이름 하나 · '지금' 0건이면 다음 필터로 떨어지고 알린다
"""

from __future__ import annotations

CHECK_TIMEOUT_S = 300

WATCHES = (
    "workflow-source/workflow_kit/*",
    "hub-go/*",
    "workflow-source/pyproject.toml",
    "workflow-source/tests/check_hub_core.py",
    "workflow-source/tests/check_hub_ui.py",
)

import html
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_hub_ui as ui  # noqa: E402
from check_hub_core import Hub, _resolve_go_hub  # noqa: E402

DOC_OLD = "\n".join(["머리", *(f"앞{i}" for i in range(6)), "옛 줄", "가운데", "지울 줄", *(f"뒤{i}" for i in range(6)), ""])
DOC_NEW = "\n".join(["머리", *(f"앞{i}" for i in range(6)), "새 줄 <script>1</script>", "가운데", *(f"뒤{i}" for i in range(6)),
                     "끝\u202e문\u2028단\u0000값\u200b\u3164\u00a0\U000e0041", ""])
# 화면이 보여야 할 차이 — 줄 앞 표시까지 그대로. 앞뒤 두 줄만, 나머지는 접는다.
DIFF = ["⋯ 바뀌지 않은 줄", "  앞4", "  앞5", "- 옛 줄", "+ 새 줄 <script>1</script>", "  가운데", "- 지울 줄", "  뒤0", "  뒤1", "⋯ 바뀌지 않은 줄", "  뒤4", "  뒤5",
        "+ 끝U+202E문U+2028단U+0000값U+200BU+3164U+00A0U+E0041", "  "]

DATA_ACTS = r'data-acts="([^"]*)"'
_fails: list[str] = []
_count = 0

# 화면 함수 → (해시 경로, 있어야 할 글). {pid} 등은 실행 때 채운다.
SCREENS: dict[str, tuple[str, str]] = {
    "viewProjects": ("", "screens-demo"), "viewHarnesses": ("harnesses", "하네스"), "viewProject": ("p/{pid}", "허브 화면 재정비"),
    "viewOrchestration": ("p/{pid}/orch", "배정한 task 를 확인해 주세요"), "viewConfirmations": ("p/{pid}/confirmations", "배포 전 확인"),
    "viewDecisions": ("p/{pid}/decide", "배포 전 확인"),
    "viewIdeas": ("p/{pid}/ideas", "이력 화면에서 검색할 수 있으면 좋겠다"), "viewRoadmap": ("p/{pid}/roadmap", "허브 화면 재정비"), "viewCallsign": ("p/{pid}/c/bot-a", "bot-a"), "viewGuide": ("p/{pid}/guide", "지침"),
    "viewWiki": ("p/{pid}/w", "온보딩 안내"), "viewKnowledge": ("p/{pid}/k/{ref}", "온보딩 안내"), "viewDcrs": ("p/{pid}/dcr", "ADR 확정을 승인 즉시로 바꾸기"),
    "viewWikiPage": ("p/{pid}/wp/topics%2Fone.md", "온보딩 안내"), "viewTask": ("p/{pid}/t/{tid}", "답이 반영된다"), "viewEvents": ("p/{pid}/events", "register"),
    "viewEnvironments": ("environments", "개발 환경 관리"),
}
PROBE = """<script>
window.addEventListener('error',e=>document.documentElement.dataset.err=(document.documentElement.dataset.err||'')+e.message+';');
window.addEventListener('unhandledrejection',e=>document.documentElement.dataset.err=(document.documentElement.dataset.err||'')+String(e.reason)+';');
window.confirm=()=>true;
setInterval(()=>{const D=document.documentElement;D.dataset.wover=D.scrollWidth-D.clientWidth;
D.dataset.wout=[...document.querySelectorAll('main *')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.right>D.clientWidth+1}).length;
const h1=document.querySelector('main h1'),nv=document.querySelector('main .nav-links');if(h1&&nv){const a=h1.getBoundingClientRect(),b=nv.getBoundingClientRect();
D.dataset.head=[a.left,a.top,b.left,b.top,b.width].map(Math.round).join(',');}},400);
setInterval(()=>{const bh=[...document.querySelectorAll('main button,main .admin-entry-button')].filter(e=>e.checkVisibility()).map(e=>[Math.round(e.getBoundingClientRect().height),(e.textContent||'').trim().slice(0,12)]).sort((a,b)=>a[0]-b[0]);
if(bh.length)document.documentElement.dataset.btnh=bh[0][0]+':'+bh[0][1];},400);
setInterval(()=>{const x=[...document.querySelectorAll('.exact')].map(e=>getComputedStyle(e).unicodeBidi+'/'+getComputedStyle(e).whiteSpace);
if(x.length)document.documentElement.dataset.exact=[...new Set(x)].join(',');},400);
(async()=>{const acts=new URL(location.href).searchParams.get('acts');if(!acts)return;const z=t=>new Promise(r=>setTimeout(r,t));await z(1500);const log=[];
for(const a of acts.split('|')){if(a[0]==='@'){const d=document.querySelector('[data-keep="'+a.slice(1)+'"]');d.open=true;d.dataset.old='1';await z(10500);
if(!document.querySelector('[data-old]'))document.documentElement.dataset.renders='1';continue;}
if(a[0]==='!'){const [l,v]=a.slice(1).split('=');const g=window.fetch;window.fetch=async(...x)=>{const r=await g(...x);const f=document.querySelector('[aria-label="'+l+'"]');
if(f&&!f.value){f.value=v;f.dispatchEvent(new Event('input',{bubbles:true}));}await z(300);return r;};await z(11500);continue;}
if(a[0]==='^'){const t=a.slice(1);const b=[...document.querySelectorAll('button')].find(x=>x.textContent===t&&!x.disabled);let n=0;const g=window.fetch;
window.fetch=(...x)=>{if(((x[1]||{}).method||'GET')==='POST')n++;return g(...x);};log.push(a+(b?'':':없음'));
if(b){b.click();const row=[...b.parentElement.querySelectorAll('button')].map(x=>x.disabled?'off':'on').join(',');b.click();await z(1500);
document.documentElement.dataset.dbl=n+'/'+row;}window.fetch=g;continue;}
if(a[0]==='~'){const [l,v]=a.slice(1).split('=');const f=document.querySelector('[aria-label="'+l+'"]');f.value=v;f.dispatchEvent(new Event('input',{bubbles:true}));continue;}const b=[...document.querySelectorAll('button')].find(x=>x.textContent===a&&!x.disabled);log.push(a+(b?'':':없음'));if(b){b.click();await z(900);}}
const tt=document.querySelector('[aria-label="task 제목"]');if(tt)document.documentElement.dataset.title=tt.value;
const kept=document.querySelector('textarea[aria-label="아이디어"]');if(kept&&kept.value)document.documentElement.dataset.kept=kept.value.length;
document.documentElement.dataset.acts=log.join('|');})();
</script>"""


def _record(case: str, ok: bool, detail: str = "") -> None:
    global _count
    _count += 1
    if not ok:
        _fails.append(f"{case}: {detail}")
    print(f"  {'PASS' if ok else 'FAIL'}: {case}{(' — ' + detail) if detail and not ok else ''}")


def browser() -> str | None:
    return next((p for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser") if (p := shutil.which(n))), None)


def proxy(hub: Hub, cookie: str) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def _go(self) -> None:
            if self.path.startswith("/narrow?"):  # 휴대폰 폭 — Chrome 창은 500px 아래로 줄지 않는다
                page = (b"<!doctype html><iframe width=360 height=800 src='/ui/" + urllib.parse.unquote(self.path[8:]).encode() + b"'></iframe><script>setTimeout(()=>{const d="
                        b"document.querySelector('iframe').contentDocument.documentElement;document.body.dataset.w=d.scrollWidth+'/'+d.clientWidth;"
                        b"document.body.dataset.text=d.innerText;"
                        # 표 안쪽 가로 넘침 — 페이지 폭은 그대로여도 표가 옆으로 밀리면 휴대폰에서 못 읽는다
                        b"document.body.dataset.tw=Math.max(0,...[...d.querySelectorAll('.table-wrap')].map(e=>e.scrollWidth-e.clientWidth));"
                        # 탭이 보이는 폭 밖으로 밀려 숨었는지 (가로 스크롤 안에 숨은 탭도 센다)
                        b"const nv=[...d.querySelectorAll('.nav-links a')];document.body.dataset.nav=nv.length+'/'+nv.filter(a=>{const r=a.getBoundingClientRect();"
                        b"const p=a.parentElement.getBoundingClientRect();return r.right>Math.min(p.right,d.clientWidth)+1||r.width===0}).length;"
                        # 화면 오른쪽 밖으로 삐져나온 요소 수 — 페이지 폭이 그대로여도 카드 안에서 넘친 것을 잡는다
                        b"const bh=[...d.querySelectorAll('main button,main .admin-entry-button')].filter(e=>e.checkVisibility()).map(e=>Math.round(e.getBoundingClientRect().height));document.body.dataset.btnh=bh.length?Math.min(...bh):-1;"
                        b"const outs=[...d.querySelectorAll('main *')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.right>d.clientWidth+1});document.body.dataset.out=outs.length;"
                        b"document.body.dataset.outs=outs.slice(0,6).map(e=>e.tagName.toLowerCase()+'.'+[...e.classList].join('.')+':'+(e.textContent||'').trim().slice(0,20)).join(' | ');"
                        # 한국어 낱자 끊김 — 한글이 든 낱말이 두 줄에 걸친 것 (TASK-2026-11-26-claude-plex-023, 재채점 B 측정 방식)
                        b"const br=[];const D=d.ownerDocument;const tw=D.createTreeWalker(d.querySelector('main'),NodeFilter.SHOW_TEXT);let n;"
                        b"while((n=tw.nextNode())){const pe=n.parentElement;if(!pe||pe.closest('pre')||!pe.checkVisibility())continue;const re=/\\S+/g;let m;"
                        b"while((m=re.exec(n.data))){if(!/[\\uac00-\\ud7a3]/.test(m[0]))continue;const g=D.createRange();g.setStart(n,m.index);g.setEnd(n,m.index+m[0].length);"
                        b"if(new Set([...g.getClientRects()].filter(x=>x.width>0).map(x=>Math.round(x.top))).size>1)br.push(m[0]+'@'+pe.tagName.toLowerCase()+(pe.className?'.'+pe.className.split(' ')[0]:''));}}"
                        b"document.body.dataset.br=JSON.stringify(br.slice(0,12))+'#'+br.length;"
                        # 아래 탭 막대 · 승인 막대 (TASK-2026-11-26-claude-plex-025) — 위치 · 크기 · 단추 순서
                        b"const bar=d.querySelector('.nav-links');if(bar){const b=bar.getBoundingClientRect();const items=[...bar.children].map(c=>{const e=c.tagName==='DETAILS'?c.querySelector('summary'):c;"
                        b"const r=e.getBoundingClientRect();return [Math.round(r.width),Math.round(r.height),(e.textContent||'').trim().slice(0,12)]});"
                        b"document.body.dataset.bar=JSON.stringify({top:Math.round(b.top),bottom:Math.round(b.bottom),vh:d.clientHeight,items})}"
                        # 승인 폼이 있는 카드의 단추를 재서 모바일 탭 막대에 가려지는지 확인한다
                        b"const span=[...d.querySelectorAll('.dq, .decision')].find(c=>c.querySelector('.decide-actions'));"
                        b"const act=span?span.querySelector('.decide-actions'):null;if(act){const r=act.getBoundingClientRect();"
                        b"document.body.dataset.act=JSON.stringify({bottom:Math.round(r.bottom),bs:[...act.querySelectorAll('button')].map(x=>{const q=x.getBoundingClientRect();return [x.textContent,Math.round(q.left),Math.round(q.height)]})})}"
                        b"else document.body.dataset.act=JSON.stringify({cards:[...d.querySelectorAll('.dq,.decision')].map(c=>[c.className,Boolean(c.querySelector('.decide-actions'))]),err:d.documentElement.dataset.err||''})"
                        b"},4000)</script>")
                self.send_response(200)
                self.send_header("content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page)
                return
            size = int(self.headers.get("content-length") or 0)
            headers = {k: v for k, v in self.headers.items() if k.lower() in ("accept", "content-type", "authorization", "sec-fetch-site")}
            headers["cookie"] = cookie
            headers["origin"] = hub.base
            req = urllib.request.Request(hub.base + self.path, method=self.command, headers=headers, data=self.rfile.read(size) if size else None)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    status, body, ctype = r.status, r.read(), r.headers.get("content-type") or ""
            except urllib.error.HTTPError as e:
                status, body, ctype = e.code, e.read(), e.headers.get("content-type") or ""
            if "text/html" in ctype:
                body = body.replace(b"<head>", b"<head>" + PROBE.encode(), 1)
            self.send_response(status)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _go

        def log_message(self, *a: Any) -> None:
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def draw(exe: str, tmp: Path, port: int, route: str, acts: str = "", budget: int = 9500, narrow: bool = False, size: str = "") -> str:
    from urllib.parse import quote

    url = f"http://127.0.0.1:{port}/ui/{'?acts=' + quote(acts) if acts else ''}#/{route}"
    if narrow:
        url = f"http://127.0.0.1:{port}/narrow?{quote('#/' + route)}"
    with tempfile.TemporaryDirectory(prefix="chrome-", dir=tmp, ignore_cleanup_errors=True) as prof:
        r = subprocess.run([exe, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run",
                            "--password-store=basic", "--disable-background-networking", "--no-proxy-server",  # 키링(D-Bus) 25초 대기를 피한다
                            f"--user-data-dir={prof}", f"--virtual-time-budget={budget}", *([f"--window-size={size}"] if size else []), "--dump-dom", url],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    return r.stdout


def problems(dom: str, want: str) -> list[str]:
    text = html.unescape(re.sub(r"<(script|style)\b.*?</\1>", "", dom, flags=re.S))
    out = [f"'{bad}'" for bad in ("[object ", "불러오는 중", "허브에 닿지 않는다", "undefined") if bad in text]
    err = re.search(r'<html[^>]*data-err="([^"]*)"', dom)
    if err:
        out.append(f"JS 오류 {err[1][:120]}")
    if re.search(r'class="[^"]*\bbad\b', dom):
        out.append("오류 알림")
    if want not in text:
        out.append(f"내용 없음 '{want}'")
    return out


# 로드맵 순서(M-001 · M-003 · M-004 · M-002)와 화면 순서(현재 M-002 → 진행 중 M-004 → 예정 M-003)가 다르게 —
# 진행 중 배경 M-004 가 로드맵 순서상 현재 M-002 보다 앞서므로 rank 의 현재 분기 제거가 red 로 잡힌다 (TASK-2026-11-25-claude-plex-002)
MILES = [("M-001", "계정 · 권한", 1), ("M-003", "워크벤치 정리", 2), ("M-004", "Go 허브 이전", 3), ("M-002", "허브 화면 재정비", 4)]


def seed(hub: Hub, db: Path, impl: str) -> dict[str, str]:
    pid, owner = ui._project(hub, "screens-demo")
    bot = hub.call("hub_callsign_register", {"project_id": pid, "callsign": "bot-a", "kind": "agent"})[1]["token"]
    _, _, head = ui._req(hub.base, "/api/account/enroll", method="POST", token=owner,
                         body={"username": f"scr-{impl}", "display_name": "Owner", "password": "long-test-password-123"})
    # 관리자 전용 화면(개발 환경 포함)도 같은 브라우저 쿠키로 렌더링한다.
    with sqlite3.connect(db) as c:
        c.execute("UPDATE hub_account SET is_admin=1 WHERE username=?", (f"scr-{impl}",))

    def must(name: str, args: dict[str, Any], tok: str) -> dict[str, Any]:
        st, out, _ = hub.call(name, args, tok)
        assert st == 200, (name, out)
        return out

    tid = ui._task(hub, owner)
    so = must("hub_session_start", {"session": {"harness": "claude-code"}}, owner)["session"]["id"]
    sw = must("hub_session_start", {"session": {"harness": "codex", "kind": "worker"}}, bot)["session"]["id"]
    must("hub_wiki_ingest", {"pages": [{"path": "topics/one.md", "body": "---\ntitle: 온보딩 안내\n---\n\n# 온보딩 안내\n\n본문\n", "expected_version": 0}], "summary": "한 장"}, owner)
    dcr = must("hub_dcr_create", {"title": "ADR 확정을 승인 즉시로 바꾸기", "rationale": "이유", "proposal": "제안", "target_refs": []}, bot)
    assert dcr
    miles = MILES

    wbs = {"M-001": "계정 관리자 권한", "M-002": "개요 화면 진척 띠", "M-003": "워크벤치 결정 응답 정리", "M-004": "Go 허브 화면 API 맞추기"}
    # 진행 중 배경 M-004 가 현재 M-002 보다 로드맵 순서상 앞서도록 — M-004 는 M-002 를 parallel_allowed 에 두지 않는다.
    parallel = {"M-001": [], "M-003": [], "M-004": [], "M-002": ["M-001", "M-003", "M-004"]}

    def roadmap(version: int, first: str) -> None:
        status = {"M-001": first, "M-002": "in_progress", "M-003": "planned", "M-004": "in_progress"}
        must("hub_roadmap_put", {"path": "index.md", "expected_version": version, "body": "# Roadmap — s\n\n## Milestones\n\n" + "".join(
            f"- **{i}** [implementation] {t} — status: {status[i]}\n  - path: [`./{i}-x.md`](./{i}-x.md)\n" for i, t, _ in miles)}, owner)
        for i, t, n in miles:
            must("hub_roadmap_put", {"path": f"{i}-x.md", "expected_version": version, "body": f"---\nid: {i}\ntitle: {t}\nsdlc_phase: implementation\nstatus: {status[i]}\n"
                                     f"order: {n}\nparallel_allowed: [{', '.join(parallel[i])}]\ndeliverables: []\n---\n\n# {i}\n\n## WBS\n\n- **WBS-{n}.1** {wbs[i]}\n"}, owner)

    roadmap(0, "in_progress")
    must("hub_idea_add", {"body": "이력 화면에서 검색할 수 있으면 좋겠다"}, bot)
    t1 = must("hub_task_create", {"title": "계정 관리자 권한 추가", "wbs": "M-001/WBS-1.1", "fields": {"done_criteria": ["끝"]}}, owner)["task"]
    must("hub_task_claim", {"id": t1["id"]}, owner)
    t1 = must("hub_task_get", {"id": t1["id"]}, owner)["task"]
    must("hub_task_close", {"id": t1["id"], "expected_version": t1["version"], "validation_result": "확인"}, owner)
    roadmap(1, "done")  # done 선언은 task 가 끝난 뒤 (그 전에는 WBS 게이트가 task 를 막는다)
    # 완료 task 링크 접기 — 열린 마일스톤(M-002) WBS 에 완료 2건 · 진행 1건을 둔다
    for title in ("완료한 화면 작업 하나", "완료한 화면 작업 둘"):
        t = must("hub_task_create", {"title": title, "wbs": "M-002/WBS-4.1", "fields": {"done_criteria": ["끝"]}}, owner)["task"]
        must("hub_task_claim", {"id": t["id"]}, owner)
        t = must("hub_task_get", {"id": t["id"]}, owner)["task"]
        must("hub_task_close", {"id": t["id"], "expected_version": t["version"], "validation_result": "확인"}, owner)
    t_open = must("hub_task_create", {"title": "남은 화면 작업", "wbs": "M-002/WBS-4.1", "fields": {"done_criteria": ["끝"]}}, owner)["task"]
    must("hub_task_claim", {"id": t_open["id"]}, owner)
    # 보이지 않는 문자를 드러내는지 — task 화면 · 하네스 제보 화면 (TASK-2026-11-25-claude-plex-009)
    hidden_task = must("hub_task_create", {"title": "숨은 제목\u202e 제목", "wbs": "M-003/WBS-2.1",
        "description": "설명 \u2066문장",
        "fields": {"done_criteria": ["기준 \u200b하나"], "result": "결과 \u2069값",
                   "category": {"level_1": "분류1\u202e", "level_2": "분류2", "level_3": "분류3"},
                   "tests": [{"id": "hidden-1", "name": "테스트\u2066이름", "required": True,
                              "runs": [{"status": "passed", "summary": "요약\u200b값"}]}]}}, owner)["task"]
    must("hub_task_claim", {"id": hidden_task["id"]}, owner)
    must("hub_task_progress", {"id": hidden_task["id"], "note": "진척 \u202e메모"}, owner)
    hidden_task = must("hub_task_get", {"id": hidden_task["id"]}, owner)["task"]
    must("hub_task_close", {"id": hidden_task["id"], "expected_version": hidden_task["version"], "validation_result": "검증 \u200d값"}, owner)
    report_common = {"platforms": ["linux"], "mcp_transports": ["streamable-http"], "config_formats": ["mcp-http-json-v1"],
                     "entry_file_candidates": ["AGENTS.md"], "mcp_config_candidates": ["harness-mcp.json"],
                     "documentation_url": "https://example.com/docs"}
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO harness_report(id,project_id,harness_id,report_json,submitted_by,submitted_at,status) "
                  "VALUES (?,?,?,?,?,?,'pending')",
                  ("HR-111111111111", pid, "hidden-pending",
                   json.dumps({**report_common, "harness_id": "hidden-pending", "display_name": "Hidden Harness\u202e",
                               "version": "1.0\u200d", "notes": "제보 메모\u2066"}, ensure_ascii=False),
                   "bot-a", "2026-11-25T00:00:00+00:00"))
        c.execute("INSERT INTO harness_report(id,project_id,harness_id,report_json,submitted_by,submitted_at,status,reviewed_by,reviewed_at,decision_note) "
                  "VALUES (?,?,?,?,?,?,'rejected',?,?,?)",
                  ("HR-222222222222", pid, "hidden-rejected",
                   json.dumps({**report_common, "harness_id": "hidden-rejected", "display_name": "Hidden Reject\u200b",
                               "version": "", "notes": "거절 대상"}, ensure_ascii=False),
                   "bot-a", "2026-11-25T00:01:00+00:00", "admin", "2026-11-25T00:02:00+00:00", "거절 메모\u200b"))
    must("hub_approval_request", {"session": sw, "title": "배포 전 확인", "question": "3.9.0 을 홈랩 허브에 배포해도 될까요?"}, bot)
    must("hub_project_doc_put", {"name": "purpose", "body": DOC_OLD, "expected_version": 0}, owner)
    must("hub_project_doc_put", {"name": "profile", "body": "옛 프로필\n", "expected_version": 0}, owner)
    must("hub_approval_request", {"session": sw, "title": "목적 문서 고치기", "question": "프로젝트 목적 문서를 이 내용으로 바꿀까요?", "action": {
        "type": "project_doc_put", "name": "purpose", "body": DOC_NEW, "expected_version": 1}}, bot)
    must("hub_approval_request", {"session": sw, "title": "제\u202e목", "question": "질\u200b문", "details": "설\u2066명", "action": {
        "type": "project_doc_put", "name": "profile", "body": "새 프로필\n", "expected_version": 1}}, bot)
    must("hub_project_doc_put", {"name": "profile", "body": "그 사이 바뀜\n", "expected_version": 1}, owner)  # 요청을 낡게 한다
    must("hub_approval_request", {"session": sw, "title": "원본 등록", "question": "온보딩 문서를 등록할까요?", "action": {
        "type": "knowledge_source_register", "source_id": "onboard-docs", "repo_key": "github.com/acme/screens-demo",
        "allowlist": ["docs/a.md", "docs/b.md"]}}, bot)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO migration_1x (project_id,id,at,callsign,status,plan_json) VALUES (?,?,'2026-11-25T00:00:00+00:00',?,'done',?)",
                  (pid, "MIG-0001", "bot-a", json.dumps({"detected": {"branch": "main\u202e", "head": "abcdef1234567890", "uncommitted": []}})))
    must("hub_approval_request", {"session": sw, "title": "이관 표식", "question": "이관 표식을 남길까요?", "action": {
        "type": "migrate_marker", "migration_id": "MIG-0001", "marker": "issue"}}, bot)
    must("hub_guide_propose", {"base_version": must("hub_guide_get", {}, bot)["version"], "body": "# 지침\n\n새 규\u202e칙\n", "note": "메\u200b모"}, bot)
    st, _, _ = ui._req(hub.base, f"/api/projects/{pid}/orchestration/lease", token=owner, method="POST", body={"action": "declare", "session": so})
    assert st == 200
    _, inv, _ = ui._req(hub.base, f"/api/projects/{pid}/orchestration/relays/invite", token=owner, method="POST", body={})
    reg = urllib.request.Request(hub.base + "/v1/relay/register", method="POST", headers={"content-type": "application/json"},
                                 data=json.dumps({"invite": inv["invite"], "name": "pc", "harnesses": ["fake"]}).encode())
    with urllib.request.urlopen(reg, timeout=20) as r:
        host = json.loads(r.read())["host_id"]
    for alias in ("w1", "w2"):
        must("hub_orch_request_session", {"session": so, "host_id": host, "dir_alias": alias, "harness": "fake", "prompt": "지\u202e시  두칸\ufffc"}, owner)
    must("hub_orch_assign", {"session": so, "task_id": tid, "to_session": sw}, owner)
    with sqlite3.connect(db) as c:
        for n, body in (("a", {"title": "새 배정 알림", "text": "배정한 task 를 확인해 주세요\u200b",
                              "state": "planned\u202e", "decision": "go\u2069", "extra": "추가\u200d"}),
                        ("b", "문자열 본문\u2066")):
            c.execute("INSERT INTO inbox_message (project_id,id,to_kind,to_id,from_callsign,from_session,from_orchestrator,kind,body_json,ref_task,state,"
                      "delivered_via,delivered_at,created_at) VALUES (?,?,'session',?,'owner-a',?,1,'note',?,?,'unacknowledged','piggyback',?,?)",
                      (pid, f"MSG-20261122-{n * 12}", sw, so, json.dumps(body, ensure_ascii=False), tid, "2026-11-22T00:00:00+00:00", "2026-11-22T00:00:00+00:00"))
    with sqlite3.connect(db) as c:  # 신호가 이틀 끊긴 세션(허브가 만료) · 스스로 끝낸 세션 — 세션 표 밖 접힌 묶음으로 간다
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
        for sid, status in (("S-20261120-0000dead", "active"), ("S-20261120-0000done", "ended")):
            c.execute("INSERT INTO session (project_id,id,callsign,harness,harness_session_id,kind,status,last_signal_at,started_at,ended_at) "
                      "VALUES (?,?,'bot-a','codex',?,'worker',?,?,?,?)", (pid, sid, sid, status, old, old, old if status == "ended" else None))
    with sqlite3.connect(db) as c:  # 객체가 아닌 본문의 approval 이 확인 요청 화면을 막지 않는다
        for n, raw in (("d", '"글"'), ("e", "[1]")):
            c.execute("INSERT INTO inbox_message (project_id,id,to_kind,to_id,from_callsign,from_session,from_orchestrator,kind,body_json,state,created_at) "
                      "VALUES (?,?,'callsign','owner-a','bot-a','',0,'approval',?,'queued',?)", (pid, f"MSG-20261121-{n * 12}", raw, "2026-11-21T00:00:00+00:00"))
    found = must("hub_knowledge_search", {"query": "온보딩"}, owner)
    ref = next((str(x.get("ref")) for x in found.get("results") or found.get("hits") or []), "")
    from urllib.parse import quote
    return {"owner": owner, "bot": bot, "pid": pid, "tid": tid, "htid": hidden_task["id"], "ref": quote(ref, safe=""),
            "cookie": head.get("set-cookie", "").split(";", 1)[0], "host": host}


APPROVE_TILES = {"확인 요청", "세션 승인", "결정 변경(DCR)", "지침 제안"}
REVIEW_TILES = {"열린 결정 task", "막힌 task"}
RAW_STATUS = {"in_progress", "planned", "blocked", "done", "working", "idle", "waiting", "ended", "unknown"}


def decide_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """결정 탭 한 큐 · 오른손 엄지 (TASK-2026-11-26-claude-plex-025)."""
    pid = env["pid"]
    dq = html.unescape(doms["viewDecisions"])
    api = lambda path: ui._req(hub.base, f"/api/projects/{pid}/{path}", token=env["owner"])[1]  # noqa: E731
    want = {"confirm": len(api("confirmations")["requests"]),
            "session": sum(r["state"] == "pending_approval" for r in api("orchestration")["requests"]),
            "dcr": sum(x["status"] == "open" for x in api("dcr")["dcrs"]),
            "guide": sum(x["status"] == "open" for x in api("guide")["proposals"])}
    got = {k: len(re.findall(rf'<section class="card dq" data-kind="{k}"', dq)) for k in want}
    shape = re.findall(r'<section class="card dq" data-kind="(\w+)"[^>]*><div class="dq-head"><span class="chip open">([^<]+)</span><h3 class="exact">', dq)
    forms = len(re.findall(r'<div class="decide-form">', dq))
    order = [dq.find(f'id="dq-{k}"') for k in ("confirm", "session", "dcr", "guide")]
    _record(f"[{impl}] 결정 탭 — 확인 요청 · 세션 승인 · DCR · 지침 제안이 한 화면 · 한 카드 모양 · 수는 API 와 같다",
            got == want and all(want.values()) and len(shape) == sum(want.values()) and forms == sum(want.values())
            and 0 < order[0] < order[1] < order[2] < order[3] and "owner-a 가 pc 에서 fake 세션을 띄우려 해요" in dq,
            f"got={got} want={want} shape={len(shape)} forms={forms} order={order}")
    ndom = draw(exe, tmp, port, f"p/{pid}/decide", narrow=True, budget=12000)  # 속성값은 이스케이프된 채로 찾고 값만 푼다
    bar, act = re.search(r'data-bar="([^"]*)"', ndom), re.search(r'data-act="([^"]*)"', ndom)
    b = json.loads(html.unescape(bar[1])) if bar else {}
    a = json.loads(html.unescape(act[1])) if act else {}
    bs = a.get("bs") or []
    ok_bar = bool(b) and abs(b["bottom"] - b["vh"]) <= 1 and len(b["items"]) == 5 and all(w > 0 and h >= 44 for w, h, _ in b["items"])
    ok_act = ([x[0] for x in bs] == ["거절", "승인"] and bs[1][1] > bs[0][1] and all(x[2] >= 44 for x in bs)
              and bool(b) and 0 < a.get("bottom", 0) <= b["top"] + 1)  # 승인 · 거절이 화면에 보이고 탭 막대에 가리지 않는다
    _record(f"[{impl}] 좁은 폭 — 탭은 화면 아래 막대(5칸 · 44px 이상), 승인 막대는 그 위 · 승인 오른쪽 · 거절 왼쪽",
            ok_bar and ok_act, f"bar={b} act={a}")


def overview_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """개요 재정비(TASK-2026-11-26-claude-plex-008) — 사람이 결정할 일 · 진척 띠 · 한국어 상태 · 좁은 폭 표."""
    ov = html.unescape(doms["viewProject"])
    pid = env["pid"]
    want = len(ui._req(hub.base, f"/api/projects/{pid}/confirmations", token=env["owner"])[1]["requests"])
    summary = ui._req(hub.base, f"/api/projects/{pid}", token=env["owner"])[1]["summary"]
    tiles = {m[2]: (m[1], int(m[3])) for m in re.finditer(r'<a class="(?:need|look)" href="([^"]*)" data-decide="([^"]*)"><span class="n">(\d+)</span>', ov)}
    first = (summary.get("open_decision_task_ids") or [""])[0]
    # 승인할 것은 모두 '결정' 탭의 그 묶음으로 간다 (TASK-2026-11-26-claude-plex-025)
    ok = (tiles.get("확인 요청") == (f"#/p/{pid}/decide?focus=confirm", want) and want > 0
          and tiles.get("열린 결정 task") == (f"#/p/{pid}/t/{first}", summary["open_decision_tasks"]) and first
          and tiles.get("결정 변경(DCR)", ("", 0))[0] == f"#/p/{pid}/decide?focus=dcr" and tiles.get("지침 제안", ("", 0))[0] == f"#/p/{pid}/decide?focus=guide"
          and ov.find('id="decide-h"') < ov.find('id="rail-h"') < ov.find('id="tasks-h"'))
    _record(f"[{impl}] 개요 — 사람이 결정할 일: 수는 각 화면 API 와 같고 그 화면으로 간다 · 결정 → 진척 → task 순", bool(ok), f"{tiles} want={want} first={first}")
    # 두 묶음 (TASK-2026-11-26-claude-plex-013) — 승인할 것(주황 need)이 먼저, 살펴볼 것(무채색 look)이 뒤, 묶음당 4칸 이하
    ia, ir, end = ov.find('data-group="approve"'), ov.find('data-group="review"'), ov.find('id="rail-h"')
    grouped = {k: re.findall(r'<a class="(need|look)[^"]*" href="[^"]*" data-decide="([^"]*)"', ov[a:b]) for k, a, b in (("approve", ia, ir), ("review", ir, end))}
    _record(f"[{impl}] 개요 — 결정 두 묶음: 승인할 것(실행 경계) 먼저 · 살펴볼 것 뒤, 묶음당 4칸 이하",
            0 < ia < ir < end and 0 < len(grouped["approve"]) <= 4 and 0 < len(grouped["review"]) <= 4
            and all(c == "need" and l in APPROVE_TILES for c, l in grouped["approve"])
            and all(c == "look" and l in REVIEW_TILES for c, l in grouped["review"]) and "승인할 것" in ov[ia:ir] and "살펴볼 것" in ov[ir:end],
            f"{grouped} at={ia},{ir},{end}")
    rail = re.search(r'<div class="rail"[^>]*>(.*?)</div>', ov, re.S)
    segs = re.findall(r'<a role="listitem"[^>]*class="([^"]*)"', rail[1]) if rail else []
    _record(f"[{impl}] 개요 — 진척 띠: 마일스톤마다 한 칸 · 현재 하나", len(segs) == 4 and sum("current" in c for c in segs) == 1, f"{segs}")
    raw = {v: sorted({t for t in re.findall(r'<span class="chip[^"]*"[^>]*>([^<]*)</span>', html.unescape(doms[v])) if t in RAW_STATUS})
           for v in ("viewProject", "viewRoadmap", "viewOrchestration", "viewTask")}
    _record(f"[{impl}] 상태는 한국어 낱말 — 원문 enum 꼬리표 없음", not any(raw.values()), f"{raw}")
    dom = draw(exe, tmp, port, f"p/{pid}", narrow=True, budget=12000)
    w = re.search(r'data-w="(\d+)/(\d+)"', dom)
    tw = re.search(r'data-tw="(-?\d+)"', dom)
    _record(f"[{impl}] 개요 360px — 페이지 · 표 안쪽 모두 가로 넘침 없음", bool(w and tw) and w[1] == w[2] and tw[1] == "0", f"w={w and w.groups()} tw={tw and tw[1]}")
    # 재채점 P2 · P3 (TASK-2026-11-26-claude-plex-012)
    orch = doms["viewOrchestration"]
    _record(f"[{impl}] 오케스트레이션 — 활성 콜사인에 환경 연결 코드 발급 단추 표시",
            "환경 연결 코드" in orch, "콜사인 섹션 또는 pairing 단추가 렌더되지 않음")
    at_appr, at_msg = orch.find('id="approvals"'), orch.find("미확인 메시지")
    folded = re.search(r'<details class="card" data-keep="orch-unack"[^>]*>', orch)
    _record(f"[{impl}] 오케스트레이션 — 사람 승인이 메시지보다 위, 메시지는 접힘 · 세션 승인 타일은 결정 탭의 그 묶음으로",
            0 < at_appr < at_msg and bool(folded) and " open" not in folded[0] and tiles.get("세션 승인", ("", 0))[0] == f"#/p/{pid}/decide?focus=session",
            f"approvals={at_appr} msg={at_msg} folded={folded and folded[0]} tile={tiles.get('세션 승인')}")
    st2, out2, _ = hub.call("hub_task_create", {"title": "배포 채널 정하기", "plan_md": ui.PLAN, "wbs": "exempt", "wbs_exempt_reason": "화면 검사",
                                               "fields": {"done_criteria": ["[C1] 답이 반영된다"]}}, env["owner"])
    assert st2 == 200, out2  # 열린 결정 task 가 둘이면 타일은 한 task 가 아니라 목록으로 간다
    many = ui._req(hub.base, f"/api/projects/{pid}", token=env["owner"])[1]["summary"]["open_decision_task_ids"]
    ov2 = html.unescape(draw(exe, tmp, port, f"p/{pid}"))
    tile2 = re.search(r'<a class="look" href="([^"]*)" data-decide="열린 결정 task">', ov2)
    lst = html.unescape(draw(exe, tmp, port, f"p/{pid}?decisions=open"))
    titles = [ui._req(hub.base, f"/api/projects/{pid}/tasks/{t}", token=env["owner"])[1]["task"]["title"] for t in many]
    _record(f"[{impl}] '열린 결정 task' 둘 이상 — 타일이 목록으로, 목록엔 그 task 만", len(many) == 2 and bool(tile2) and tile2[1] == f"#/p/{pid}?decisions=open"
            and all(t in lst for t in titles) and "답이 필요한 결정이 있는 task" in lst and lst.count('<td class="t-title">') == 2
            and ">필터 해제</a>" in lst and re.search(r'class="look on"[^>]*data-decide="열린 결정 task" aria-current="true"', lst) is not None, f"{many} tile={tile2 and tile2[1]}")
    ev = html.unescape(doms["viewEvents"])
    raw_ops = sorted({m for m in re.findall(r'<td class="t-title"><span title="([a-z_]+)">([^<]*)</span>', ev) if m[0] == m[1]})
    _record(f"[{impl}] 이력 — 동작명이 영어 원문만으로 나오지 않는다", not raw_ops and "<td class=\"t-title\">" in ev, f"{raw_ops}")
    # 탭 다섯 (TASK-2026-11-26-claude-plex-025) — 개요 · 결정(대기 수) · 오케스트레이션 · 로드맵 + 더 보기(여섯)
    wide = doms["viewProject"]
    nav_html = re.search(r'<nav class="nav-links"[^>]*>(.*?)</nav>', wide, re.S)
    nav_html = nav_html[1] if nav_html else ""
    direct = re.findall(r'(?:^|</a>)<a href="[^"]*"[^>]*>([^<]+)', nav_html.split('<details', 1)[0])
    more = re.findall(r'<a href="[^"]*"[^>]*>([^<]+)</a>', nav_html.split('<details', 1)[1] if "<details" in nav_html else "")
    count = re.search(r'<span class="count" data-decide-count=""[^>]*>(\d+)</span>', nav_html)
    pending = (len(ui._req(hub.base, f"/api/projects/{pid}/confirmations", token=env["owner"])[1]["requests"]) + summary["pending_approvals"]
               + sum(x["status"] == "open" for x in ui._req(hub.base, f"/api/projects/{pid}/dcr", token=env["owner"])[1]["dcrs"])
               + sum(x["status"] == "open" for x in ui._req(hub.base, f"/api/projects/{pid}/guide", token=env["owner"])[1]["proposals"]))
    _record(f"[{impl}] 탭 다섯 — 개요 · 결정(대기 수) · 오케스트레이션 · 로드맵 · 더 보기(여섯)",
            direct == ["개요", "결정", "오케스트레이션", "로드맵"] and len(more) == 6 and "더 보기" in nav_html
            and bool(count) and int(count[1]) == pending > 0, f"direct={direct} more={more} count={count and count[1]} pending={pending}")


def dcr_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """DCR 을 웹에서 승인 · 거절한다 (TASK-2026-11-26-claude-plex-011) — 근거 없으면 막고, 비소유자는 403."""
    pid = env["pid"]
    st, out, _ = hub.call("hub_dcr_create", {"title": "거절할 결정", "rationale": "이유", "proposal": "제안", "target_refs": []}, env["bot"])
    assert st == 200, out
    listed = {d["title"]: d["id"] for d in ui._req(hub.base, f"/api/projects/{pid}/dcr", token=env["owner"])[1]["dcrs"]}
    yes, no = listed["ADR 확정을 승인 즉시로 바꾸기"], listed["거절할 결정"]
    blank = draw(exe, tmp, port, f"p/{pid}/dcr/{yes}", "승인", 12000)  # 근거 없이 누르면 막힌다
    still = ui._req(hub.base, f"/api/projects/{pid}/dcr/{yes}", token=env["owner"])[1]["status"]
    _record(f"[{impl}] DCR — 근거 없이 승인하면 막는다", still == "open" and "판단 근거를 적어야" in html.unescape(blank), f"status={still}")
    # 결정 메모 칸은 화면마다 같은 모양 (TASK-2026-11-26-claude-plex-013) — 꼬리표 달린 여러 줄 칸 하나 + 승인 · 거절, 한 줄 입력 없음
    forms = {v: (len(re.findall(r'<div class="decide-form"><label class="field">[^<]*<textarea', d)), d.count(">거절</button>"),
                 len(re.findall(r'<input type="text"[^>]*메모', d)))
             for v, d in (("확인 요청", doms["viewConfirmations"]), ("중계 승인", doms["viewOrchestration"]), ("DCR", blank))}
    _record(f"[{impl}] 결정 메모 — 확인 요청 · 중계 승인 · DCR 이 같은 모양", all(f > 0 and f == r and t == 0 for f, r, t in forms.values()), f"{forms}")
    draw(exe, tmp, port, f"p/{pid}/dcr/{yes}", "~판단 근거=화면에서 승인한다|승인", 12000)
    draw(exe, tmp, port, f"p/{pid}/dcr/{no}", "~판단 근거=범위가 맞지 않는다|거절", 12000)
    got = {k: ui._req(hub.base, f"/api/projects/{pid}/dcr/{v}", token=env["owner"])[1] for k, v in (("yes", yes), ("no", no))}
    bot = ui._req(hub.base, f"/api/projects/{pid}/dcr/{no}/decision", method="POST", token=env["bot"],
                  body={"decision": "approve", "rationale": "r", "expected_version": got["no"]["version"]})[0]
    shown = html.unescape(draw(exe, tmp, port, f"p/{pid}/dcr/{yes}"))
    _record(f"[{impl}] DCR — 화면 단추로 승인(ADR 확정) · 거절, 비소유자 403, 끝난 DCR 엔 단추 없음",
            got["yes"]["status"] == "accepted" and bool(got["yes"].get("adr_path")) and got["no"]["status"] == "rejected" and bot == 403
            and ">승인</button>" not in shown and got["yes"]["adr_path"] in shown,
            f"yes={got['yes']['status']}/{got['yes'].get('adr_path')} no={got['no']['status']} bot={bot}")


def answer_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """보지 않은 결정에 답이 나가지 않는다 · 로그아웃 링크는 로그인으로 (TASK-2026-11-26-claude-plex-008 재채점 P1)."""
    pid, tid = env["pid"], env["tid"]
    task = doms["viewTask"]
    radios = re.findall(r'<input type="radio"[^>]*>', task)
    boxes = re.findall(r'<input type="checkbox"[^>]*열어 보고 확인함[^>]*>', task)
    before = ui._req(hub.base, f"/api/projects/{pid}/tasks/{tid}", token=env["owner"])[1]["plan"]["responses"]
    dom = html.unescape(draw(exe, tmp, port, f"p/{pid}/t/{tid}", "응답 보내기", 12000))
    after = ui._req(hub.base, f"/api/projects/{pid}/tasks/{tid}", token=env["owner"])[1]["plan"]["responses"]
    _record(f"[{impl}] 결정 — 미리 고르지 않고, 고르지 않은 채 보내면 막는다", bool(radios) and not any(" checked" in r for r in radios)
            and bool(boxes) and not any(" checked" in b for b in boxes) and "아직 답하지 않은 결정이 있어요" in dom and after == before,
            f"radios={radios} boxes={boxes} responses {before}->{after}")
    direct = int(hub.base.rsplit(":", 1)[1].split("/")[0])
    out = html.unescape(draw(exe, tmp, direct, f"p/{pid}"))
    _record(f"[{impl}] 로그아웃으로 연 프로젝트 링크 — 로그인 양식이 먼저", "허브 계정 로그인" in out and "콜사인 토큰으로 열기" in out, out[-300:])


def reveal_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """보이지 않는 문자를 본문 요소마다 드러낸다 — .exact 요소별 확인 · 메시지 모든 칸 · 하네스 제보 · task (TASK-2026-11-25-claude-plex-009)."""
    pid = env["pid"]
    conf, guide, orch = doms["viewConfirmations"], doms["viewGuide"], doms["viewOrchestration"]
    st_plan, out_plan, _ = hub.call("hub_task_create", {"title": "계획 숨은 글자 검사", "wbs": "exempt", "wbs_exempt_reason": "화면 검사 fixture",
        "plan_md": "- Claims: C1 화면에서 결정에 답한다\u202e\n- Decisions: D1 [C1] 어느 저장소? | default: sqlite | options: sqlite = 파일 하나; pg = 서버 | state: proposed\n",
        "fields": {"done_criteria": ["끝"]}}, env["owner"])
    assert st_plan == 200, out_plan
    plan_dom = draw(exe, tmp, port, f"p/{pid}/t/{out_plan['task']['id']}")
    exact_targets = {
        "확인 요청 제목": (conf, '<h2 class="exact">제<mark class="hidden-char">U+202E</mark>목</h2>'),
        "확인 요청 질문": (conf, '<p class="exact">질<mark class="hidden-char">U+200B</mark>문</p>'),
        "확인 요청 설명": (conf, '<pre class="wrap exact">설<mark class="hidden-char">U+2066</mark>명</pre>'),
        "확인 요청 문서 차이": (conf, '<pre class="wrap exact" data-doc-diff="purpose">'),
        "지침 제안 메모": (guide, '<div class="exact">메<mark class="hidden-char">U+200B</mark>모</div>'),
        "지침 지금 본문": (guide, '<summary>지금 본문</summary><pre class="wrap exact">'),
        "지침 바뀐 줄": (guide, '<pre class="diff exact">'),
        "오케스트레이션 승인 제목": (orch, '<strong class="exact">owner-a 가 pc 에서 fake 세션을 띄우려 해요</strong>'),
        "task 계획 원문": (doms["viewTask"], '<summary>계획 원문</summary><pre class="wrap exact">'),
        "task 계획 주장": (plan_dom, '<summary>C1 — <span class="exact">화면에서 결정에 답한다<mark class="hidden-char">U+202E</mark></span></summary>'),
        "task 계획 기본값 안내": (plan_dom, '<label class="muted exact"><input'),
        "확인 요청 지식 원본": (conf, '<span class="mono exact">onboard-docs</span>'),
        "확인 요청 지식 저장소": (conf, '<span class="mono exact">github.com/acme/screens-demo</span>'),
        "확인 요청 이관 브랜치": (conf, '브랜치 <span class="exact">main<mark class="hidden-char">U+202E</mark></span>'),
    }
    missing = [k for k, (d, s) in exact_targets.items() if s not in d]
    _record(f"[{impl}] 본문 요소마다 .exact — 한 곳만 떼어도 red", not missing, f"missing={missing}")

    # 메시지 본문 — 텍스트 · 상태 · 결정 · 모르는 칸을 빠짐없이, 보이지 않는 문자 드러냄
    at = orch.find("새 배정 알림")
    start = orch.rfind('<div class="decision">', 0, at) if at > 0 else -1
    end = orch.find('<div class="decision">', at) if at > 0 else -1
    card = orch[start:end if end > 0 else start + 4000] if start >= 0 else ""
    want_card = ["<div class=\"exact\">새 배정 알림</div>",
                 '<div class="exact">배정한 task 를 확인해 주세요<mark class="hidden-char">U+200B</mark></div>',
                 '<span class="chip planned">planned<mark class="hidden-char">U+202E</mark></span>',
                 '<span class="chip planned">go<mark class="hidden-char">U+2069</mark></span>',
                 '<span class="exact">추가<mark class="hidden-char">U+200D</mark></span>',
                 'title="extra"']
    raw_card = [f"U+{ord(ch):04X}" for ch in "\u202e\u2066\u200b\u2069\u200d" if ch in html.unescape(card)]
    _record(f"[{impl}] 메시지 본문 — 모든 칸 · state · decision · 보이지 않는 문자",
            bool(card) and all(x in card for x in want_card) and not raw_card
            and '<div class="exact">문자열 본문<mark class="hidden-char">U+2066</mark></div>' in orch,
            f"card={'yes' if card else 'no'} missing={[x for x in want_card if x not in card]} raw={raw_card}")

    # 하네스 제보 — 대기 카드 제목 · JSON · 처리 결과 메모
    hp = doms["viewHarnesses"]
    pre = re.search(r'<pre class="wrap exact">(.*?)</pre>', hp, re.S)
    pending_ok = ('<h2 class="exact">Hidden Harness<mark class="hidden-char">U+202E</mark> · hidden-pending</h2>' in hp
                  and bool(pre) and all(f'>{u}</mark>' in pre[1] for u in ("U+202E", "U+200D", "U+2066")))
    _record(f"[{impl}] 하네스 제보 대기 — 제목 · JSON 본문 · 보이지 않는 문자", pending_ok, (pre[1][:200] if pre else hp[-300:]))

    hr = draw(exe, tmp, port, "harnesses?status=rejected")
    hpre = re.search(r'<pre class="wrap exact">(.*?)</pre>', hr, re.S)
    rejected_ok = ('<h2 class="exact">Hidden Reject<mark class="hidden-char">U+200B</mark> · hidden-rejected</h2>' in hr
                   and '<span class="exact">거절 메모<mark class="hidden-char">U+200B</mark></span>' in hr
                   and bool(hpre) and '>U+200B</mark>' in hpre[1]
                   and not any(ch in html.unescape(re.sub(r"<[^>]+>", "", hr)) for ch in "\u202e\u2066\u2069\u200d\u200b"))
    _record(f"[{impl}] 하네스 제보 처리 결과 — 제목 · 거절 메모 · JSON · 보이지 않는 문자", rejected_ok, hr[-500:])

    # task 화면 — 제목 · 설명 · 진척 · 분류 · 기준 · 결과 · 검증 · 테스트 · 이력 변경값
    td = draw(exe, tmp, port, f"p/{pid}/t/{env['htid']}")
    ts, te = td.find('<h1 class="exact">숨은 제목'), td.find("</section>", td.find('<h1 class="exact">숨은 제목'))
    tcard = td[ts:te] if ts >= 0 and te > ts else ""
    want_task = ['<h1 class="exact">숨은 제목<mark class="hidden-char">U+202E</mark> 제목</h1>',
                 '<p class="exact">설명 <mark class="hidden-char">U+2066</mark>문장</p>',
                 '<span class="exact">분류1<mark class="hidden-char">U+202E</mark> / 분류2 / 분류3</span>',
                 '<span class="exact">기준 <mark class="hidden-char">U+200B</mark>하나</span>',
                 '<p class="exact">결과 <mark class="hidden-char">U+2069</mark>값</p>',
                 '<p class="exact">검증 <mark class="hidden-char">U+200D</mark>값</p>',
                 '<span class="exact">테스트<mark class="hidden-char">U+2066</mark>이름</span>',
                 '<span class="exact">요약<mark class="hidden-char">U+200B</mark>값</span>']
    marks = [tcard.count(f">{u}</mark>") for u in ("U+202E", "U+2066", "U+200B", "U+2069", "U+200D")]
    visible = html.unescape(re.sub(r"<[^>]+>", "", tcard))
    raw_task = [f"U+{ord(ch):04X}" for ch in "\u202e\u2066\u200b\u2069\u200d" if ch in visible]
    event_pres = re.findall(r'바뀐 값</summary><pre class="wrap exact">(.*?)</pre>', td, re.S)
    progress_exact = re.search(r'<span class="exact">\[[^\]]+\] 진척 <mark class="hidden-char">U\+202E</mark>메모</span>', tcard)
    _record(f"[{impl}] task 화면 — 제목 · 설명 · 진척 · 기준 · 결과 · 검증 · 테스트 · 이력의 보이지 않는 문자",
            bool(tcard) and all(x in tcard for x in want_task) and bool(progress_exact)
            and marks == [3, 2, 2, 1, 1] and not raw_task
            and any('mark class="hidden-char"' in b for b in event_pres),
            f"marks={marks} raw={raw_task} missing={[x for x in want_task if x not in tcard]} event_pres={len(event_pres)}")

    # task 목록 제목 링크 · 로드맵 WBS task 링크 — task 제목의 보이지 않는 문자를 .exact 로 드러낸다
    all_dom = draw(exe, tmp, port, f"p/{pid}/s/all")
    title_link = f'<a class="exact" href="#/p/{pid}/t/{env["htid"]}">숨은 제목<mark class="hidden-char">U+202E</mark> 제목</a>'
    wbs_link = f'<a class="exact" href="#/p/{pid}/t/{env["htid"]}" title="{env["htid"]}">숨은 제목<mark class="hidden-char">U+202E</mark> 제목</a>'
    _record(f"[{impl}] task 목록 · 로드맵 WBS task 링크 — 제목의 보이지 않는 문자와 .exact",
            title_link in all_dom and wbs_link in doms["viewRoadmap"],
            f"list={title_link in all_dom} wbs={wbs_link in doms['viewRoadmap']}")

    styles = {name: re.findall(r'data-exact="([^"]*)"', d)[:1] for name, d in (("harnesses", hr), ("task", td))}
    _record(f"[{impl}] 보이지 않는 문자를 드러내는 요소의 계산된 .exact 스타일", all(x == ["bidi-override/pre-wrap"] for x in styles.values()), f"{styles}")


def p2_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """재채점 P2 (TASK-2026-11-26-claude-plex-030) — 마일스톤 순서 · DCR 이름 하나 · '지금' 0건이면 다음 필터."""
    ov, rm = html.unescape(doms["viewProject"]), html.unescape(doms["viewRoadmap"])
    rail = re.search(r'<div class="rail"[^>]*>(.*?)</div><div class="rail-legend"', ov, re.S)
    rail_open = re.findall(r'<a role="listitem"[^>]*class="[^"]*\bopen\b[^"]*"[^>]*>.*?<span class="lbl">([^<]*)</span>', rail[1] if rail else "", re.S)
    names = {t for _, t, _ in MILES}
    rm_open = [t for t in re.findall(r"<h2>([^<]*)</h2>", rm.split('data-keep="rm-done"', 1)[0]) if t in names]
    want_open = ["허브 화면 재정비", "Go 허브 이전", "워크벤치 정리"]
    _record(f"[{impl}] 진척 띠의 열린 마일스톤 순서 = 로드맵 화면 순서 — 현재가 배경보다 앞", len(rail_open) == 3 and rail_open == rm_open == want_open,
            f"rail={rail_open} roadmap={rm_open} want={want_open}")
    odd = {v: sorted(set(re.findall(r"결정 변경(?!\(DCR\))\S*", re.sub(r"<[^>]+>", " ", html.unescape(re.sub(r"<(script|style)\b.*?</\1>", "", d, flags=re.S))))))
           for v, d in doms.items()}
    odd = {v: x for v, x in odd.items() if x}
    _record(f"[{impl}] DCR 이름은 '결정 변경(DCR)' 하나 — 전 화면", not odd and "결정 변경(DCR) 기록" in ov, f"{odd}")
    pid, owner = env["pid"], env["owner"]
    moved = []
    for st in ("in_progress", "blocked"):
        for t in ui._req(hub.base, f"/api/projects/{pid}/tasks?status={st}&limit=100", token=owner)[1]["tasks"]:
            code, out, _ = hub.call("hub_task_update", {"id": t["id"], "expected_version": t["version"], "values": {"status": "planned"}}, owner)
            assert code == 200, out
            moved.append(t["id"])
    counts = ui._req(hub.base, f"/api/projects/{pid}", token=owner)[1]["project"]["task_counts"]
    planned = ui._req(hub.base, f"/api/projects/{pid}/tasks?status=planned&limit=100", token=owner)[1]["tasks"]
    now = html.unescape(draw(exe, tmp, port, f"p/{pid}"))
    tab = re.search(r'<a href="[^"]*/s/planned[^"]*" class="on" aria-current="true">', now)
    rows = now.count('<td class="t-title">')
    _record(f"[{impl}] '지금' 0건 — 다음 비지 않은 필터(예정)로 떨어지고 알린다 · 그 탭이 켜지고 목록이 그 task",
            not counts.get("in_progress") and not counts.get("blocked") and 'data-fell-back="planned"' in now
            and "지금 막히거나 진행 중인 task 가 없어 '예정' task 를 보여요" in now and bool(tab)
            and rows == min(25, len(planned)) > 0 and all(t["title"] in now for t in planned[:25]),
            f"moved={moved} counts={counts} tab={bool(tab)} rows={rows} planned={len(planned)}")
    pick = html.unescape(draw(exe, tmp, port, f"p/{pid}?milestone=M-002"))
    _record(f"[{impl}] '지금' 0건이어도 분류 필터를 고른 때는 떨어지지 않는다", "data-fell-back" not in pick and "지금 막히거나 진행 중인 task 가 없어요" in pick, pick[-200:])


def p3_cases(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str], doms: dict[str, str]) -> None:
    """재채점 P3 (TASK-2026-11-26-claude-plex-031) — 탭 aria-current · 현재 마일스톤 이름표 · 단추 44px · 용어집 · 좁은 폭 단추."""
    want = {"viewProject": "개요", "viewDecisions": "결정", "viewOrchestration": "오케스트레이션", "viewRoadmap": "로드맵", "viewDcrs": "결정 변경(DCR) 기록",
            "viewIdeas": "아이디어", "viewEvents": "이력", "viewGuide": "지침"}
    cur = {}
    for v in want:
        nav = re.search(r'<nav class="nav-links"[^>]*>(.*?)</nav>', doms[v], re.S)
        cur[v] = [html.unescape(re.sub(r"<[^>]+>", "", m)).strip() for m in re.findall(r'aria-current="page">(.*?)</a>', nav[1] if nav else "", re.S)]
    _record(f"[{impl}] 프로젝트 탭 — 현재 탭 하나에만 aria-current=page (더 보기 안 항목 포함)",
            all(len(cur[v]) == 1 and re.sub(r"\d+$", "", cur[v][0]).strip() == want[v] for v in want), f"{cur}")
    ov = html.unescape(doms["viewProject"])
    rail = re.search(r'<div class="rail"[^>]*>(.*?)</div><div class="rail-legend"', ov, re.S)
    labels = re.findall(r'aria-label="([^"]*)"', rail[1] if rail else "")
    cur_seg = re.findall(r'<a role="listitem"[^>]*aria-label="([^"]*)"[^>]*class="[^"]*\bcurrent\b', rail[1] if rail else "")
    _record(f"[{impl}] 진척 띠 — 현재 칸의 이름표가 '현재 마일스톤' 이라고 말한다 · 다른 칸은 아니다",
            len(cur_seg) == 1 and cur_seg[0].startswith("현재 마일스톤 · ") and sum(x.startswith("현재 마일스톤") for x in labels) == 1, f"{cur_seg} {labels}")
    low = {v: m[1] for v, d in doms.items() if (m := re.search(r'data-btnh="([^"]*)"', d)) and int(m[1].split(":", 1)[0]) < 44}
    seen = sum('data-btnh="' in d for d in doms.values())
    _record(f"[{impl}] 넓은 폭 — 보이는 단추 높이 44px 이상 (전 화면)", not low and seen >= 8, f"low={low} 잰 화면={seen}")
    narrow = {}
    for route in ("p/{pid}/decide", "p/{pid}/orch", "p/{pid}/confirmations", "p/{pid}/t/{tid}"):
        m = re.search(r'data-btnh="(-?\d+)"', draw(exe, tmp, port, route.format(**env), narrow=True, budget=12000))
        narrow[route] = int(m[1]) if m else None
    _record(f"[{impl}] 좁은 폭 — 보이는 단추 높이 44px 이상", all(x is not None and x >= 44 for x in narrow.values()), f"{narrow}")
    heads = {}
    for route in ("p/{pid}", "p/{pid}/decide", "p/{pid}/orch", "p/{pid}/roadmap", "p/{pid}/dcr", "p/{pid}/ideas", "p/{pid}/events"):
        m = re.search(r'data-head="([^"]*)"', draw(exe, tmp, port, route.format(**env), size="1280,900"))
        heads[route.rsplit("/", 1)[-1].format(**env)[:12]] = m[1] if m else None
    _record(f"[{impl}] 탭을 옮겨도 제목 · 탭 막대 자리가 같다 (1280 · 짧은 화면 · 긴 화면)", None not in heads.values() and len(set(heads.values())) == 1, f"{heads}")
    gl = {v: 'data-keep="glossary"' in doms[v] for v in ("viewProject", "viewDecisions", "viewOrchestration", "viewRoadmap")}
    _record(f"[{impl}] 용어집 — 개요 · 결정 · 오케스트레이션 · 로드맵에서 연다", all(gl.values()), f"{gl}")


def many_milestones(impl: str, exe: str, tmp: Path, port: int, hub: Hub, env: dict[str, str]) -> None:
    """운영 허브처럼 마일스톤이 수십 개면 진척 띠가 휴대폰 화면 밖으로 넘쳤다 — 접어서 7칸 이하로 (2026-11-26 소유자 보고).
    맨 끝에서 돈다 — 마일스톤을 늘리면 앞 case 들의 4칸 전제가 깨진다."""
    pid, owner = env["pid"], env["owner"]
    # 이름 길이도 운영처럼 — 짧은 이름만 두면 넓은 폭에서 띠가 이름 길이만큼 늘어 넘치는 것을 못 본다 (2026-11-27 소유자 보고)
    extra = [(f"M-{n:03d}", f"추가 마일스톤 {n} — 주장 트리 계획 implementation 단계의 원격 동기화 검증과 잠금 정리") for n in range(5, 35)]
    st, got, _ = hub.call("hub_roadmap_get", {}, owner)
    assert st == 200, got
    cur = next(d for d in got["docs"] if d["path"] == "index.md")
    body, ver = cur["body_md"], cur["version"]
    lines = "".join(f"- **{i}** [implementation] {t} — status: planned\n  - path: [`./{i}-x.md`](./{i}-x.md)\n" for i, t in extra)
    for i, t in extra:
        st, out, _ = hub.call("hub_roadmap_put", {"path": f"{i}-x.md", "expected_version": 0, "body": f"---\nid: {i}\ntitle: {t}\nsdlc_phase: implementation\nstatus: planned\n"
                                                  f"order: {int(i[2:])}\ndeliverables: []\n---\n\n# {i}\n\n## WBS\n\n- **WBS-{int(i[2:])}.1** 일\n"}, owner)
        assert st == 200, out
    st, out, _ = hub.call("hub_roadmap_put", {"path": "index.md", "expected_version": ver, "body": body.rstrip("\n") + "\n" + lines}, owner)
    assert st == 200, out
    n = len(ui._req(hub.base, f"/api/projects/{pid}/roadmap", token=owner)[1]["roadmap_state"]["milestones"])
    dom = draw(exe, tmp, port, f"p/{pid}", narrow=True, budget=12000)
    wide = html.unescape(draw(exe, tmp, port, f"p/{pid}"))
    rail = re.search(r'<div class="rail"[^>]*>(.*?)</div><div class="rail-legend"', wide, re.S)
    segs = re.findall(r'<a role="listitem"', rail[1]) if rail else []
    w = re.search(r'data-w="(\d+)/(\d+)"', dom)
    out_n = re.search(r'data-out="(\d+)"', dom)
    _record(f"[{impl}] 마일스톤 {n}개 — 진척 띠는 7칸 이하로 접히고 360px 에서 화면 밖으로 넘치지 않는다",
            n >= 30 and 0 < len(segs) <= 7 and bool(rail) and "남은 마일스톤" in rail[1] and rail[1].count(' current"') == 1
            and bool(w) and w[1] == w[2] and bool(out_n) and out_n[1] == "0",
            f"n={n} segs={len(segs)} w={w and w.groups()} out={out_n and out_n[1]}")
    wide_bad = {}
    for size in ("1280,1000", "1920,1100"):
        for route in (f"p/{pid}", f"p/{pid}/roadmap"):
            wd = draw(exe, tmp, port, route, size=size)
            ov, wo = re.search(r'data-wover="(-?\d+)"', wd), re.search(r'data-wout="(\d+)"', wd)
            if not (ov and wo and int(ov[1]) <= 0 and wo[1] == "0"):
                wide_bad[f"{size.split(',')[0]} {route.rsplit('/', 1)[-1]}"] = (ov and ov[1], wo and wo[1])
    _record(f"[{impl}] 마일스톤 {n}개 · 긴 이름 — 넓은 폭(1280 · 1920) 개요 · 로드맵 가로 넘침 0 · 화면 밖 요소 0", not wide_bad, f"{wide_bad}")
    rdom = draw(exe, tmp, port, f"p/{pid}/roadmap", narrow=True, budget=12000)
    rw, rout = re.search(r'data-w="(\d+)/(\d+)"', rdom), re.search(r'data-out="(\d+)"', rdom)
    _record(f"[{impl}] 마일스톤 {n}개 — 로드맵 화면 360px 에서 화면 밖으로 넘치지 않는다", bool(rw and rout) and rw[1] == rw[2] and rout[1] == "0",
            f"w={rw and rw.groups()} out={rout and rout[1]}")


def measure(impl: str, cmd: list[str] | None, exe: str, tmp: Path) -> None:
    db = tmp / f"{impl}.db"
    hub = Hub(db, cmd_prefix=cmd)
    srv = None
    try:
        env = seed(hub, db, impl)
        srv = proxy(hub, env["cookie"])
        port = srv.server_address[1]
        doms: dict[str, str] = {}
        for view, (route, want) in SCREENS.items():
            doms[view] = draw(exe, tmp, port, route.format(**env))
            bad = problems(doms[view], want)
            _record(f"[{impl}] {view}", not bad, " · ".join(bad))
        overview_cases(impl, exe, tmp, port, hub, env, doms)
        decide_cases(impl, exe, tmp, port, hub, env, doms)  # DCR 을 결정하는 dcr_cases 보다 먼저 — 네 묶음이 모두 차 있을 때
        dcr_cases(impl, exe, tmp, port, hub, env, doms)
        answer_cases(impl, exe, tmp, port, hub, env, doms)
        reveal_cases(impl, exe, tmp, port, hub, env, doms)
        rm = doms["viewRoadmap"]
        rm_text = html.unescape(rm)
        done_blocks = re.findall(r'<details class="wbs-done"[^>]*>.*?</details>', rm_text, re.S)
        folded = next((b for b in done_blocks if "완료한 화면 작업 하나" in b and "완료한 화면 작업 둘" in b), "")
        outside = re.sub(r'<details class="wbs-done"[^>]*>.*?</details>', '', rm_text, flags=re.S)
        _record(f"[{impl}] 로드맵 WBS — 완료한 task 링크는 접히고 열린 링크는 보인다",
                bool(folded) and " open" not in folded.split(">", 1)[0] and "완료한 task (2)" in folded
                and all(" open" not in b.split(">", 1)[0] for b in done_blocks)
                and "남은 화면 작업" in outside and "남은 화면 작업" not in folded,
                f"blocks={len(done_blocks)} folded={folded[:160]!r} outside_open={'남은 화면 작업' in outside}")
        fold = rm.find('data-keep="rm-done"')
        at = [rm.find(f"<h2>{t}") for t in ("허브 화면 재정비", "Go 허브 이전", "워크벤치 정리", "계정 · 권한")]
        _record(f"[{impl}] 로드맵 — 현재 · 진행 중 · 예정 · 완료 순", at[0] > 0 and at == sorted(at), f"{at}")
        kept = draw(exe, tmp, port, f"p/{env['pid']}/roadmap", "@rm-done", 14000)
        folds = re.findall(r'<details[^>]*data-keep="rm-done"[^>]*>', kept)
        _record(f"[{impl}] 자동 갱신이 펼친 접기를 닫지 않는다", len(folds) == 1 and " open" in folds[0] and 'data-renders="1"' in kept, f"{folds}")
        _record(f"[{impl}] 로드맵 — 열린 것 먼저 · 완료는 접기", 0 < rm.find("<h2>허브 화면 재정비") < fold < rm.find("<h2>계정 · 권한"), f"접기 {fold}")
        orch = doms["viewOrchestration"]
        _record(f"[{impl}] 오케스트레이션 — 메시지 본문", all(x in orch for x in ("새 배정 알림", "배정한 task 를 확인해 주세요", "문자열 본문")))
        _record(f"[{impl}] 오케스트레이션 — 지시문 · 메시지의 보이지 않는 문자", [orch.count(f">{u}</mark>") for u in ("U+202E", "U+FFFC", "U+200B", "U+2066", "U+2069", "U+200D")] == [3, 2, 1, 1, 1, 1])
        # 승인 카드 — "누가 어느 PC 에서 무엇을" 이 제목, ID 는 보조 줄 · 승인 대기가 리스 제어 위 (TASK-2026-11-26-claude-plex-017)
        text = html.unescape(orch)
        # 주어는 콜사인이어야 한다 — requested_by 는 오케스트레이터 세션 ID 라 문장 꼴만 보면 'S-… 가' 도 통과했다 (TASK-2026-11-26-claude-plex-023)
        heads = re.findall(r'<strong class="exact">(owner-a 가 pc 에서 fake 세션을 띄우려 해요)</strong>', text)
        ids = re.findall(r'<div class="row muted req-ids"><span class="mono">(SR-\d+)</span><span class="mono">PC (H-[^<]+)</span>', text)
        at_head, at_appr, at_lease = orch.find("<h1>오케스트레이션"), orch.find('id="approvals"'), orch.find("<h2>오케스트레이터</h2>")
        _record(f"[{impl}] 오케스트레이션 — 승인 카드 주어는 콜사인 · ID 는 보조 줄 · 머리(제목 · 탭) 맨 위, 승인 대기가 리스 제어 위",
                len(heads) == 2 and len(ids) == 2 and "하네스 fake" not in text and "권한 기본" in text
                and not re.search(r'<strong class="exact">S-\d{8}-[0-9a-f]{8} 가', text) and "요청 세션 S-" in text
                and 0 < at_head < at_appr < at_lease,
                f"heads={heads} ids={ids} head@{at_head} approvals@{at_appr} lease@{at_lease}")
        # 좁은 폭(360) 전 화면 — 한국어 낱자 끊김 0 · 화면 밖 요소 0 (재채점 B 의 390px 측정을 게이트로)
        narrow_bad = []
        for route in ("p/{pid}", "p/{pid}/t/{tid}", "p/{pid}/orch", "p/{pid}/confirmations", "p/{pid}/dcr", "p/{pid}/roadmap"):
            ndom = draw(exe, tmp, port, route.format(**env), narrow=True, budget=12000)
            br, out_n = re.search(r'data-br="([^"]*)"', ndom), re.search(r'data-out="(\d+)"', ndom)
            words = html.unescape(br[1]) if br else None
            if words is None or not out_n or not words.endswith("#0") or out_n[1] != "0":
                narrow_bad.append(f"{route.rsplit('/', 1)[-1].format(**env)[:12]}: 끊김={words and words[:200]} 밖={out_n and out_n[1]}")
        _record(f"[{impl}] 좁은 폭 전 화면 — 한국어 낱자 끊김 0 · 화면 밖 요소 0", not narrow_bad, " | ".join(narrow_bad))
        conf_head = doms["viewConfirmations"]
        at_nav, at_lead = conf_head.find('class="nav-links'), conf_head.find("승인하거나 거절하면 결과가")
        task_dom = html.unescape(doms["viewTask"])
        _record(f"[{impl}] 확인 요청 머리 카드가 탭 줄로 끝나지 않는다 · task 주석 칸 이름표 · DCR 목록 '결정 대기' 중복 없음",
                0 < at_nav < at_lead
                and re.search(r'<label class="field wide">계획 전체 주석 \(선택\)<textarea', task_dom) is not None
                and "결정 대기" not in html.unescape(doms["viewDcrs"]),
                f"nav@{at_nav} lead@{at_lead}")
        # 끝난 세션은 살아 있는 세션 표 밖 접힌 묶음 — 신호가 24시간 끊긴 세션은 허브가 만료 (TASK-2026-11-26-claude-plex-019)
        live_table = orch.split('class="ended-sessions"', 1)[0]
        ended_box = orch.split('class="ended-sessions"', 1)[1] if 'class="ended-sessions"' in orch else ""
        _record(f"[{impl}] 오케스트레이션 — 끝난 세션은 접힌 묶음 · 신호 끊겨 만료 / 끝냄 구분",
                "S-20261120-0000dead" not in live_table and "S-20261120-0000done" not in live_table
                and "S-20261120-0000dead" in ended_box and "S-20261120-0000done" in ended_box
                and "신호 끊겨 만료 1" in html.unescape(ended_box) and re.search(r'<details class="ended-sessions"[^>]*>', orch) is not None
                and " open" not in (re.search(r'<details class="ended-sessions"[^>]*>', orch) or [""])[0],
                f"live_has={[x for x in ('dead', 'done') if 'S-20261120-0000' + x in live_table]} box={html.unescape(ended_box)[:300]!r}")
        _record(f"[{impl}] 오케스트레이션 — 정리 안내문", "세션이 끝났으면 같은 콜사인" in orch and "읽음으로 표시" in orch and "hub_" not in re.sub(r"<[^>]+>", "", orch.split("<body", 1)[-1]) and "읽음으로 정리" in orch)
        guide = doms["viewGuide"]
        _record(f"[{impl}] 지침 제안 — 보이지 않는 문자", guide.count(">U+202E</mark>") == 1 and guide.count(">U+200B</mark>") == 1
                and re.search(r'<pre class="diff exact">[^<]*\+새 규<mark', guide) is not None)
        exact = {v: re.findall(r'data-exact="([^"]*)"', doms[v])[:1] for v in ("viewConfirmations", "viewOrchestration", "viewGuide")}
        _record(f"[{impl}] 승인 글은 저장된 순서 · 공백 그대로", all(x == ["bidi-override/pre-wrap"] for x in exact.values()), f"{exact}")
        conf = doms["viewConfirmations"]
        src = re.search(r'<section class="card" data-action="knowledge_source_register">.*?</section>', conf, re.S)
        _record(f"[{impl}] 확인 요청 — 지식 원본 등록 카드", bool(src) and "지식 원본 등록" in src[0] and 'data-source-paths="2"' in src[0]
                and "docs/a.md" in html.unescape(src[0]) and "onboard-docs" in html.unescape(src[0]), (src[0] if src else conf)[-400:])
        _record(f"[{impl}] 확인 요청 — 문서 차이", all(x in conf for x in (
            'class="diff-del">- 옛 줄', 'class="diff-add">+ 새 줄 &lt;script&gt;', "1판 → 2판", 'data-doc-diff="purpose"', "추가 2줄 · 삭제 2줄")))
        pre = re.search(r'<pre[^>]*data-doc-diff="purpose"[^>]*>(.*?)</pre>', conf, re.S)
        shown = html.unescape(re.sub(r"<[^>]+>", "", pre[1])).removesuffix("\n").split("\n") if pre else []
        _record(f"[{impl}] 확인 요청 — 차이가 줄마다 맞다", shown == DIFF, f"{shown}")
        raw = [f"U+{ord(ch):04X}" for ch in "\u202e\u2028\u0000\u200b\u3164\u00a0\U000e0041\u2066" if ch in html.unescape(conf)]
        marks = [conf.count(f">{u}</mark>") for u in ("U+202E", "U+2028", "U+0000", "U+200B", "U+3164", "U+00A0", "U+E0041", "U+2066")]
        _record(f"[{impl}] 확인 요청 — 보이지 않는 문자를 드러낸다 (본문 · 제목 · 질문 · 설명)",
                not raw and marks == [4, 2, 2, 3, 2, 2, 2, 1] and "보이지 않는 문자 7개" in conf, f"{raw} {marks}")
        cards = {t: c for c in re.findall(r'<section class="card">.*?(?=<section class="card"><div class="row"><h2|$)', conf, re.S)
                 for t in ("purpose", "profile") if f'data-doc-diff="{t}"' in c}
        approve = {t: re.search(r'<button type="button"([^>]*)>승인<', c) for t, c in cards.items()}
        _record(f"[{impl}] 확인 요청 — 낡은 요청은 알리고 승인 단추를 끈다", {t: bool(m and "disabled" in m[1]) for t, m in approve.items()} == {"purpose": False, "profile": True}
                and ["낡은 요청 — 문서가 지금 2판" in cards.get(t, "") for t in ("purpose", "profile")] == [False, True], f"{ {t: m and m[0] for t, m in approve.items()} }")
        odd = [ui._req(hub.base, f"/api/projects/{env['pid']}/confirmations/MSG-20261121-{n * 12}", method="POST", token=env["owner"], body={"decision": "approve"})[0] for n in "de"]
        _record(f"[{impl}] 확인 요청 — 객체가 아닌 본문은 404", odd == [404, 404], f"{odd}")
        close = f"/api/projects/{env['pid']}/orchestration/messages/{{}}/close"
        mid = f"MSG-20261122-{'a' * 12}"
        pending = next(r["id"] for r in ui._req(hub.base, f"/api/projects/{env['pid']}/confirmations", token=env["owner"])[1]["requests"])
        codes = [ui._req(hub.base, close.format(m), method="POST", token=t, body={})[0] for m, t in (
            (mid, env["bot"]), ("MSG-20261122-cccccccccccc", env["owner"]), (pending, env["owner"]))]
        _record(f"[{impl}] 미확인 정리 — 비소유자 403 · 없는 것 404 · 사람 확인 요청 403", codes == [403, 404, 403], f"{codes}")
        dom = draw(exe, tmp, port, f"p/{env['pid']}/orch", "읽음으로 정리")
        with sqlite3.connect(db) as c:
            left = c.execute("SELECT state, ack_by_session FROM inbox_message WHERE id LIKE 'MSG-20261122-%' ORDER BY state").fetchall()
        again = ui._req(hub.base, close.format(mid if "aaaa" not in dom else f"MSG-20261122-{'b' * 12}"), method="POST", token=env["owner"], body={})[0]
        _record(f"[{impl}] 미확인 정리 — 소유자 단추", sorted(left)[0] == ("acked", "web:owner-a") and [x[0] for x in left] == ["acked", "unacknowledged"] and again == 409, f"{left} {again}")
        acts = ["승인", "거절", "이 세션에 넘기기", "전체 정지", "정지 풀기", "거두기", "오케스트레이터 내려놓기", "오케스트레이터 지정", "중계 초대 코드 발급"]
        dom = draw(exe, tmp, port, f"p/{env['pid']}/orch", "|".join(acts), 16000)
        with sqlite3.connect(db) as c:
            state = (sorted(c.execute("SELECT state, decided_by FROM session_request").fetchall()), c.execute("SELECT revoked_at IS NOT NULL FROM relay_host").fetchone()[0],
                     c.execute("SELECT COUNT(*) FROM orchestrator_lease").fetchone()[0],
                     [r[0] for r in c.execute("SELECT op FROM event WHERE target_kind = 'orchestrator_lease' ORDER BY seq")])
        done = re.search(r'data-acts="([^"]*)"', dom)
        ok = bool(done) and html.unescape(done[1]) == "|".join(acts) and "1회용 초대 코드" in dom and state[0] == [("approved", "owner-a"), ("rejected", "owner-a")] and state[1:3] == (1, 1)
        ops = state[3]
        ok = ok and ops[0] == "declare" and ops[-1] == "declare" and "release" in ops and "transfer" in ops and len([o for o in ops if o not in ("declare", "release", "transfer")]) == 2
        _record(f"[{impl}] 오케스트레이션 — 계정 로그인 소유자 조작", ok, f"{done and done[1]} {state}")
        # 관리자 계정 — 쿠키 세션만으로 관리 화면이 열리고, 계정 권한 단추가 실브라우저에서 같은 출처 POST 로 동작한다
        with sqlite3.connect(db) as c:
            c.execute("UPDATE hub_account SET is_admin = 1")
            admins = c.execute("SELECT COUNT(*) FROM hub_account").fetchone()[0]
        dom = draw(exe, tmp, port, "harnesses")
        bad = problems(dom, "계정 관리자 권한") + (["로그인 양식이 떴다"] if "관리자 모드로 로그인" in dom else [])
        _record(f"[{impl}] 관리자 계정 — 토큰 없이 관리 화면 · 계정 권한 표", not bad, " · ".join(bad))
        dom = draw(exe, tmp, port, "harnesses", "관리자 거두기", 12000)
        with sqlite3.connect(db) as c:
            left = c.execute("SELECT COUNT(*) FROM hub_account WHERE is_admin = 1").fetchone()[0]
        done = re.search(r'data-acts="([^"]*)"', dom)
        _record(f"[{impl}] 관리자 계정 — 화면 단추로 권한 거두기", bool(done) and html.unescape(done[1]) == "관리자 거두기"
                and admins >= 1 and left == admins - 1, f"{done and done[1]} admins={admins} left={left}")
        # 두 번 누름 방지 (decisionForm) — 같은 단추를 곧바로 두 번 눌러도 POST 는 하나, 첫 누름 직후 두 단추가 꺼진다
        dom = draw(exe, tmp, port, f"p/{env['pid']}/confirmations", "^승인", 12000)
        dbl = re.search(r'data-dbl="([^"]*)"', dom)
        _record(f"[{impl}] 결정 단추 두 번 누름 — POST 1 · 보내는 동안 승인 · 거절 꺼짐", bool(dbl) and dbl[1] == "1/off,off",
                f"{dbl and dbl[1]} acts={re.findall(DATA_ACTS, dom)}")
        # 결정 탭에서 실제로 승인 — 같은 폼 · 같은 문법이 그 자리에서 동작한다
        before = len(ui._req(hub.base, f"/api/projects/{env['pid']}/confirmations", token=env["owner"])[1]["requests"])
        dom = draw(exe, tmp, port, f"p/{env['pid']}/decide", "승인", 12000)
        after = len(ui._req(hub.base, f"/api/projects/{env['pid']}/confirmations", token=env["owner"])[1]["requests"])
        acted = re.search(r'data-acts="([^"]*)"', dom)
        _record(f"[{impl}] 결정 탭 — 첫 확인 요청을 그 자리에서 승인한다", bool(acted) and acted[1] == "승인" and after == before - 1,
                f"acts={acted and acted[1]} before={before} after={after}")
        p3_cases(impl, exe, tmp, port, hub, env, doms)
        p2_cases(impl, exe, tmp, port, hub, env, doms)  # task 를 예정으로 옮긴다 — 진행 중 task 를 기대는 case 들 뒤
        many_milestones(impl, exe, tmp, port, hub, env)
    finally:
        if srv:
            srv.shutdown()
            srv.server_close()
        hub.stop()


def main() -> int:
    print("check_hub_screens")
    route = ui.HUB_JS[ui.HUB_JS.index("async function route("):]  # 길에서 부르는 것이 정본 — 정의 방식(함수 · const)에 기대지 않는다
    views = set(re.findall(r"await (\w+)\((?:parts|\))", route)) | set(re.findall(r"(?:function\s+|const\s+)(view[A-Z]\w*)\s*(?:=\s*async\b|\()", ui.HUB_JS))
    _record("화면 목록이 hub.js 와 같다", views == set(SCREENS), f"{sorted(views ^ set(SCREENS))}")
    missed: list[str] = []
    exe = browser()
    if exe is None:
        print("    [unmeasured] 화면 미측정: Chrome · Chromium 이 없다")
        missed.append("브라우저")
    else:
        with tempfile.TemporaryDirectory(prefix="hub-screens-", ignore_cleanup_errors=True) as d:
            tmp = Path(d)
            measure("python", None, exe, tmp)
            go_cmd, reason = _resolve_go_hub(tmp)
            if go_cmd is None:
                print(f"    [unmeasured] go 허브 미측정: {reason}")
                missed.append("go 허브")
                if reason.startswith("go build"):  # 도구가 없는 것과 코드가 깨진 것은 다르다
                    _record("go 허브 빌드", False, reason[:200])
            else:
                measure("go", go_cmd, exe, tmp)
    note = f" · 미측정 {len(missed)} ({', '.join(missed)})" if missed else ""
    print(f"{_count - len(_fails)}/{_count} PASS{note}")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())

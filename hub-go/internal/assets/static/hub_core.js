// 허브 화면 공통 상태 · DOM · 인증 · 내비게이션 (hub_spec §4.6 · §4.7)
const app = document.getElementById("app");
const crumbs = document.getElementById("crumbs");
const adminLink = document.getElementById("admin-link");
const whoEl = document.getElementById("who");
const live = document.getElementById("live");
export const appState = {
  hubHost: location.host,
  pendingFlash: null,
  dirty: false,
  signedInAccount: false,
  noticeNode: null,
  renderedHash: null,
  focusedHash: null,
  routeFn: null,
};
export function setRoute(fn) { appState.routeFn = fn; }
export function route(opts) { return appState.routeFn ? appState.routeFn(opts) : undefined; }
// --- 저장소 · 요청 --------------------------------------------------------------

const keyOf = (pid) => `hub:${appState.hubHost}:${pid}:token`;
function storedToken(pid) {
  try { return localStorage.getItem(keyOf(pid)); } catch (e) { return null; }
}
function storeToken(pid, token) {
  try { localStorage.setItem(keyOf(pid), token); return true; } catch (e) { return false; }
}
function forgetToken(pid) {
  try { localStorage.removeItem(keyOf(pid)); } catch (e) { /* 저장소 없음 */ }
}
function storedProjects() {
  const out = [];
  try {
    const prefix = `hub:${appState.hubHost}:`;
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(prefix) && k.endsWith(":token")) out.push(k.slice(prefix.length, -":token".length));
    }
  } catch (e) { /* 저장소 없음 */ }
  return out;
}
function storedAdminToken() {
  try { return localStorage.getItem(`hub:${appState.hubHost}:admin-token`) || ""; } catch (e) { return ""; }
}
function storeAdminToken(token) {
  try { localStorage.setItem(`hub:${appState.hubHost}:admin-token`, token); return true; } catch (e) { return false; }
}

async function api(path, opts) {
  opts = opts || {};
  const headers = { "accept": "application/json" };
  if (opts.token && (!appState.signedInAccount || opts.forceToken)) headers["authorization"] = "Bearer " + opts.token;
  if (opts.body !== undefined) headers["content-type"] = "application/json";
  const res = await fetch("../api/" + path, {
    method: opts.method || "GET", headers, credentials: "same-origin", cache: "no-store",
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (e) { data = { error_code: "bad_response", message: "응답이 JSON 이 아니에요" }; }
  return { status: res.status, data };
}

// --- DOM · 편집 보호 자동 갱신 ----------------------------------------------------

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c === undefined || c === null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
function when(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d)) return el("span", {}, iso);
  const z = (n) => String(n).padStart(2, "0");
  return el("time", { datetime: iso, title: iso },
    `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())} ${z(d.getHours())}:${z(d.getMinutes())}`);
}
// 상태 낱말 — 화면은 한국어 하나로 말하고, 원래 값은 title 에 남긴다 (PRODUCT.md 원칙 2).
// DCR 은 화면 어디서나 이 이름 하나 — 목록 화면은 뒤에 '기록' 만 붙인다 (재채점 P2: 이름이 세 가지였다)
const DCR_NAME = "결정 변경(DCR)", DCR_LOG = `${DCR_NAME} 기록`;
const STATUS_LABEL = {
  planned: "예정", in_progress: "진행 중", blocked: "막힘", done: "끝남", idle: "대기", working: "일하는 중", waiting: "기다림",
  ended: "끝남", open: "열림", pending: "대기", pending_approval: "승인 대기", approved: "승인됨", rejected: "거절됨", declined: "거절함",
  returned: "돌려받음", offered: "제안됨", accepted: "수락함", dispatched: "보냄", reported: "보고됨", answered: "답함", proposed: "제안됨",
  unknown: "신호 끊김", failed: "실패", halted: "정지", refused_by_host: "PC 가 거절", unack: "미확인", unacknowledged: "미확인",
  queued: "대기", delivered: "전달됨", acked: "읽음", high: "높음", medium: "보통", low: "낮음",
  note: "알림", spawn: "세션 띄우기", stop: "멈춤", assignment: "배정", approval: "승인 요청",
};
const statusLabel = (s) => STATUS_LABEL[s] || s;
const PHASE_LABEL = { concept: "구상", requirements: "요구 사항", design: "설계", implementation: "구현", release: "발행", operations: "운영", operation: "운영" };
const VIA_LABEL = { http: "API", ui: "화면", mcp: "MCP", relay: "PC 중계", cli: "명령줄", a2a: "A2A", piggyback: "다른 응답에 덧붙여", wait: "대기 중 받음", push: "바로 보냄" };
const OP_LABEL = { create: "만듦", update: "고침", claim: "맡음", release: "놓음", close: "닫음", progress: "진행 기록", link_commit: "커밋 연결",
  register: "등록", approve: "승인", reject: "거절", declare: "지정", transfer: "넘김", delete: "지움", archive: "보관", respond: "응답",
  enqueue: "보낼 줄에 넣음", request: "요청", offer: "제안함", put: "씀", propose: "제안", issue: "발급", decide: "결정", ack: "읽음",
  assign: "배정", recall: "거둬들임", halt: "정지", resume: "정지 풀기", revoke: "거둠", invite: "초대", accept: "수락", decline: "거절함",
  report: "보고", ingest: "위키에 넣음", seen: "봄", reply: "회신", add: "추가", claim_idea: "맡음", start: "시작", end: "끝냄", wait: "기다림", expire: "만료" };
const viaLabel = (v) => VIA_LABEL[v] || v;
const chip = (text, cls) => STATUS_LABEL[text]
  ? el("span", { class: "chip " + (cls || text), title: text }, STATUS_LABEL[text])
  : el("span", { class: "chip " + (cls || text) }, reveal(text));
const alertBox = (kind, text, ...extra) => el("div", { class: "alert " + kind, role: kind === "bad" ? "alert" : "status" }, text, ...extra);
// 사람이 승인 · 거절하는 자리는 모두 같은 모양이다 — 꼬리표 달린 메모 칸 · 그 아래 설명 · 승인 / 거절 · 결과 자리.
// onDecide(decision, memoText, msg, memo) — 화면마다 보내는 곳만 다르다.
let memoSeq = 0;
// 주 동작(승인)은 오른쪽 — 오른손 엄지가 닿는 자리, 거절은 왼쪽 (TASK-2026-11-26-claude-plex-025).
// memo=false 는 메모를 받지 않는 결정(지침 제안)이다 — 보내지 않을 칸을 그리지 않는다.
const decisionForm = ({ required = false, memo: withMemo = true, hint = "", name = "", approveLabel = "승인", approveDisabled = false, onDecide }) => {
  const hintId = `memo-hint-${++memoSeq}`;
  const label = required ? "판단 근거" : "결정 메모";
  const memo = withMemo ? el("textarea", { rows: "2", required: required || undefined, "aria-label": name ? `${label} — ${name}` : label,
    "aria-describedby": hint ? hintId : null }) : null;
  const msg = el("div");
  // 보내는 동안 두 단추를 끄고 자동 새로고침을 멈춘다 — 두 번 누름 · 요청 도중 다시 그리기를 막는다
  const go = (decision) => async () => {
    const node = msg.parentNode;
    for (const b of buttons) b.disabled = true;
    node?.setAttribute("aria-busy", "true");
    appState.dirty = true;
    msg.replaceChildren(el("span", { class: "muted" }, "보내는 중…"));
    try { await onDecide(decision, memo ? memo.value.trim() : "", msg, memo); }
    finally {
      node?.removeAttribute("aria-busy");
      buttons[0].disabled = Boolean(approveDisabled);
      buttons[1].disabled = false;
      if (msg.textContent === "보내는 중…") msg.replaceChildren();
    }
  };
  const buttons = [el("button", { type: "button", disabled: approveDisabled || undefined, onclick: go("approve") }, approveLabel),
    el("button", { type: "button", class: "danger", onclick: go("reject") }, "거절")];
  return el("div", { class: "decide-form" },
    memo ? el("label", { class: "field" }, `${label} (${required ? "필수" : "선택"})`, memo) : null,
    hint ? el("p", { class: "muted", id: hintId }, hint) : null,
    el("div", { class: "row decide-actions" }, buttons[1], buttons[0]), msg);
};

function hideRefreshNotice() {
  if (appState.noticeNode) { appState.noticeNode.remove(); appState.noticeNode = null; }
}
function showRefreshNotice() {
  if (appState.noticeNode) return;
  const btn = el("button", { type: "button", class: "ghost", onclick: () => { appState.dirty = false; hideRefreshNotice(); route(); } }, "지금 새로고침");
  appState.noticeNode = el("div", { class: "alert warn refresh-notice", role: "status" },
    "쓰거나 펼쳐 둔 내용이 있어 자동 새로고침을 잠시 멈췄어요 — 최신 상태를 보려면 새로고침을 눌러 주세요.", btn);
  document.body.insertBefore(appState.noticeNode, app);
}
function markDirty() { appState.dirty = true; }

app.addEventListener("input", markDirty);
app.addEventListener("change", markDirty);

function render(...nodes) {
  // 요청이 오가는 동안 쓰기 시작했으면 같은 화면을 다시 그리지 않는다 — 적던 글을 지우지 않게.
  if (appState.dirty && appState.renderedHash === location.hash) { showRefreshNotice(); return; }
  appState.renderedHash = location.hash;
  const flash = appState.pendingFlash;
  appState.pendingFlash = null;
  // 동작 결과는 늘 있는 live 영역으로도 읽힌다 — 새로 그린 알림 상자는 보조기술이 놓칠 수 있다.
  if (live) live.textContent = flash ? flash.text : "";
  hideRefreshNotice();
  // 배열을 그대로 넘기면 '[object HTMLElement]' 글자가 된다 — 펼쳐서 넣는다. 자동 갱신은 펼쳐 둔 접기를 닫지 않는다.
  const open = new Set([...app.querySelectorAll("details[data-keep][open]")].map((d) => d.dataset.keep));
  app.replaceChildren(...(flash ? [alertBox(flash.kind, flash.text)] : []),
    ...nodes.flat(Infinity).filter((node) => node !== null && node !== undefined && node !== false));
  app.querySelectorAll("details[data-keep]").forEach((d) => { if (open.has(d.dataset.keep)) d.open = true; });
}
function setCrumbs(items) {
  crumbs.replaceChildren(...items.flatMap((it, i) => [i ? el("span", {}, "›") : null,
    it.href ? el("a", { href: it.href }, it.text) : el("span", {}, it.text)]).filter(Boolean));
}
function setWho(principal) {
  if (!principal) { whoEl.textContent = ""; return; }
  if (principal.kind === "admin") { whoEl.textContent = `허브 관리자 ${principal.name || ""}`; return; }
  if (principal.kind === "account") { whoEl.textContent = `허브 계정 ${principal.name || ""}`; return; }
  if (principal.auth_mode === "account") { whoEl.textContent = `허브 계정 ${principal.account?.display_name || principal.name || ""}`; return; }
  if (principal.kind === "callsign") {
    whoEl.textContent = `${principal.callsign} (${principal.callsign_kind === "human" ? "사람" : "에이전트"}${principal.callsign_kind === "human" && !principal.human_approved ? " · 승인 전" : ""} · ${{ owner: "소유자", editor: "편집자", viewer: "읽기 전용" }[principal.role] || principal.role})`;
  } else {
    whoEl.textContent = `공용 읽기 전용 토큰`;
  }
}
function errorText(r) {
  const d = r.data || {};
  // 사람 말이 먼저, 코드는 괄호 안에 — 무엇이 막혔고 어떻게 풀지를 앞에 둔다.
  const lead = { 401: "로그인이 필요해요 — 허브 계정으로 로그인하거나 유효한 콜사인 토큰을 넣어 주세요.", 403: "이 일을 할 권한이 없어요.",
    404: "찾는 것이 없어요 (지워졌거나 주소가 틀렸어요).", 409: "그 사이 다른 쪽이 먼저 바꿨어요 — 새로고침해서 지금 상태를 확인해 주세요.",
    429: "요청이 너무 잦아요 — 잠시 뒤에 다시 해 주세요." }[r.status];
  const said = d.message ? d.message : "";
  return `${lead ? `${lead} ` : ""}${said}${said || lead ? " " : ""}(${r.status}${d.error_code ? ` ${d.error_code}` : ""})`;
}

// 탭은 다섯 — 자주 가는 넷 + 더 보기. 사람이 승인할 것은 '결정' 한 곳이다 (TASK-2026-11-26-claude-plex-025).
// 좁은 폭에서는 이 막대가 화면 아래에 붙는다(오른손 엄지 영역, hub.css). 더 보기는 오른쪽 끝에서 위로 열린다.
const MORE_SHORT = { dcr: "DCR 기록" };
// 처음 온 사람의 낱말 풀이 — 개요만이 아니라 결정 · 오케스트레이션 · 로드맵 머리에도 (재채점 P3)
function glossary() {
  return el("details", { class: "account glossary", "data-keep": "glossary" }, el("summary", {}, "처음이라면 — 이 화면의 낱말"),
      el("dl", {},
        el("dt", {}, "콜사인"), el("dd", {}, "허브에서 사람과 에이전트를 구분하는 이름. 사람은 계정에 콜사인을 연결해 써요."),
        el("dt", {}, "task"), el("dd", {}, "한 사람(또는 에이전트)이 맡아 끝내는 일 하나. 완료 기준을 검증해야 끝남이 돼요."),
        el("dt", {}, "마일스톤 · WBS"), el("dd", {}, "로드맵의 큰 단계와 그 안의 세부 작업. 진척 띠의 한 칸이 마일스톤 하나예요."),
        el("dt", {}, "확인 요청"), el("dd", {}, "에이전트가 실행 전에 사람의 승인을 받는 요청. 승인해야 그 일이 실행돼요."),
        el("dt", {}, DCR_NAME), el("dd", {}, "프로젝트 결정을 바꾸자는 제안. 소유자가 승인하면 결정 기록(ADR)이 돼요."),
        el("dt", {}, "PC 중계 · 오케스트레이터"), el("dd", {}, "중계는 PC 에서 에이전트 세션을 띄워 주는 프로그램, 오케스트레이터는 에이전트에게 일을 나누는 세션이에요.")));
}
function projectNav(pid, active, decideCount) {
  const base = `#/p/${encodeURIComponent(pid)}`;
  const main = [["tasks", "개요", base], ["decide", "결정", `${base}/decide`], ["orch", "오케스트레이션", `${base}/orch`],
    ["roadmap", "로드맵", `${base}/roadmap`]];
  const more = [["ideas", "아이디어", `${base}/ideas`], ["wiki", "지식", `${base}/w`], ["guide", "지침", `${base}/guide`],
    ["events", "이력", `${base}/events`], ["dcr", DCR_LOG, `${base}/dcr`], ["confirmations", "확인 요청 기록", `${base}/confirmations`]];
  const on = active === "confirmations" ? "decide" : active;
  const moreOn = more.find(([id]) => id === active);
  const count = el("span", { class: "count", "data-decide-count": "", hidden: true });
  if (typeof decideCount === "number") { count.textContent = String(decideCount); count.hidden = !decideCount; }
  else fillDecideCount(pid, count);
  return el("nav", { class: "nav-links", "aria-label": "프로젝트 판" },
    main.map(([id, label, href]) => el("a", { href, class: on === id ? "on" : "", "aria-current": on === id ? "page" : null },
      label, id === "decide" ? count : null)),
    el("details", { class: "nav-more" + (moreOn ? " on" : "") },
      // 좁은 폭의 아래 막대 한 칸(화면 폭의 1/5)에는 DCR 의 긴 이름이 낱자로 갈린다 — 그 칸만 줄인 이름, 전체 이름은 title
      el("summary", moreOn ? { title: moreOn[1] } : {}, moreOn ? (MORE_SHORT[moreOn[0]]
        ? [el("span", { class: "lbl-full" }, moreOn[1]), el("span", { class: "lbl-short" }, MORE_SHORT[moreOn[0]])] : moreOn[1]) : "더 보기"),
      el("div", { class: "nav-more-menu" }, more.map(([id, label, href]) =>
        el("a", { href, class: active === id ? "on" : "", "aria-current": active === id ? "page" : null }, label)))));
}

// 결정 탭의 대기 건수 — 화면마다 한 번 묻고 20초 동안은 같은 값을 쓴다 (자동 새로고침이 매번 넷을 묻지 않게).
const decideCountCache = new Map();
async function fillDecideCount(pid, node) {
  const hit = decideCountCache.get(pid);
  let n = hit && Date.now() - hit.at < 20000 ? hit.n : null;
  if (n === null) {
    const token = storedToken(pid);
    const root = `projects/${encodeURIComponent(pid)}`;
    const [conf, proj, dcrs, guide] = await Promise.all([api(`${root}/confirmations`, { token }), api(root, { token }),
      api(`${root}/dcr`, { token }), api(`${root}/guide`, { token })]);
    n = (conf.status === 200 ? (conf.data.requests || []).length : 0)
      + (proj.status === 200 ? proj.data.summary?.pending_approvals || 0 : 0)
      + (dcrs.status === 200 ? (dcrs.data.dcrs || []).filter((x) => x.status === "open").length : 0)
      + (guide.status === 200 ? (guide.data.proposals || []).filter((x) => x.status === "open").length : 0);
    decideCountCache.set(pid, { n, at: Date.now() });
  }
  node.textContent = String(n);
  node.hidden = !n;
  node.setAttribute("aria-label", `기다리는 결정 ${n}건`);
}

// --- 토큰 넣기 · 등록 · 지우기 ------------------------------------------------------

function tokenForm(onDone) {
  const input = el("input", { type: "text", placeholder: "wfh_…", autocomplete: "off", "aria-label": "콜사인 토큰" });
  const msg = el("div");
  return el("form", { class: "row", onsubmit: async (ev) => {
    ev.preventDefault();
    const token = input.value.trim();
    if (!token) return;
    const r = await api("session", { token });
    if (r.status !== 200 || r.data.principal.kind !== "callsign") { msg.replaceChildren(alertBox("bad", errorText(r))); return; }
    storeToken(r.data.principal.project_id, token);
    input.value = "";
    appState.dirty = false;
    onDone(r.data.principal.project_id);
  } }, el("label", {}, "토큰 넣기", input), el("button", { type: "submit" }, "이 브라우저에 저장"), msg);
}

function accountPanel(account, onDone) {
  const status = el("div");
  if (account) {
    const linkToken = el("input", { type: "password", required: true, autocomplete: "off", placeholder: "wfh_…" });
    const joinProject = el("input", { type: "text", required: true, autocomplete: "off", placeholder: "P-… 또는 github.com/…" });
    const joinCallsign = el("input", { type: "text", required: true, autocomplete: "off", placeholder: "예: yk-desk" });
    return el("section", { class: "card" }, el("h2", {}, "허브 계정"),
      el("p", {}, `${account.display_name} (${account.username})로 로그인됨`),
      el("form", { class: "row", onsubmit: async (ev) => { ev.preventDefault(); const r = await api("account/join", { method: "POST", body: { project: joinProject.value.trim(), callsign: joinCallsign.value.trim() } }); if (r.status !== 200) { status.replaceChildren(alertBox("bad", errorText(r))); return; } appState.pendingFlash = { kind: "ok", text: `${r.data.joined.callsign}로 참여를 요청했어요 — 프로젝트 소유자가 승인하면 결정에 답할 수 있어요.` }; appState.dirty = false; onDone(); } }, el("label", { class: "field" }, "프로젝트 ID 또는 git 주소", joinProject), el("label", { class: "field" }, "쓸 콜사인", joinCallsign), el("button", { type: "submit" }, "프로젝트 참여 요청")),
      el("form", { class: "row", onsubmit: async (ev) => { ev.preventDefault(); const r = await api("account/link", { method: "POST", token: linkToken.value.trim(), forceToken: true, body: {} }); if (r.status !== 200) status.replaceChildren(alertBox("bad", errorText(r))); else { linkToken.value = ""; status.replaceChildren(alertBox("ok", `콜사인을 연결했어요: ${r.data.linked.callsign}`)); onDone(); } } }, el("label", { class: "field" }, "다른 프로젝트의 승인된 사람 콜사인 토큰", linkToken), el("button", { type: "submit" }, "콜사인 연결")), status,
      el("button", { class: "ghost", onclick: async () => { const r = await api("account/logout", { method: "POST", body: {} }); if (r.status === 200) { appState.signedInAccount = false; location.hash = "#/"; onDone(); } else status.replaceChildren(alertBox("bad", errorText(r))); } }, "로그아웃"));
  }
  const loginUser = el("input", { type: "text", required: true, autocomplete: "username" });
  const loginPass = el("input", { required: true, type: "password", autocomplete: "current-password" });
  const enrollToken = el("input", { type: "password", autocomplete: "off", placeholder: "wfh_…" });
  const enrollUser = el("input", { type: "text", required: true, autocomplete: "username" });
  const enrollName = el("input", { type: "text", required: true, autocomplete: "name" });
  const enrollPass = el("input", { required: true, type: "password", autocomplete: "new-password", minlength: "8" });
  return el("section", { class: "card" }, el("h2", {}, "허브 계정 로그인"),
    el("p", { class: "muted" }, "처음이면 토큰 없이 바로 가입해요. 가입 뒤 프로젝트에 참여하면 소유자가 승인해요. 이미 사람 콜사인 토큰이 있으면 함께 넣어 바로 연결해요."),
    el("form", { class: "row", onsubmit: async (ev) => { ev.preventDefault(); const r = await api("account/login", { method: "POST", body: { username: loginUser.value, password: loginPass.value } }); if (r.status !== 200) status.replaceChildren(alertBox("bad", errorText(r))); else { appState.signedInAccount = true; appState.dirty = false; onDone(); } } }, el("label", { class: "field" }, "계정 이름", loginUser), el("label", { class: "field" }, "비밀번호", loginPass), el("button", { type: "submit" }, "로그인")),
    el("details", {}, el("summary", {}, "새 계정 만들기"),
      el("form", { class: "row", onsubmit: async (ev) => { ev.preventDefault(); const r = await api("account/enroll", { method: "POST", token: enrollToken.value.trim() || undefined, body: { username: enrollUser.value, display_name: enrollName.value, password: enrollPass.value } }); if (r.status !== 200) status.replaceChildren(alertBox("bad", errorText(r))); else { appState.signedInAccount = true; enrollToken.value = ""; appState.dirty = false; onDone(); } } }, el("label", { class: "field" }, "계정 이름", enrollUser), el("label", { class: "field" }, "표시 이름", enrollName),
        el("label", { class: "field" }, "비밀번호 (8자 이상)", enrollPass), el("label", { class: "field" }, "사람 콜사인 토큰 (선택 — 넣으면 바로 연결)", enrollToken), el("button", { type: "submit" }, "가입"))), status);
}

function registerForm(pid, onDone) {
  const name = el("input", { type: "text", placeholder: "콜사인 (예: yk-desk)", autocomplete: "off", "aria-label": "콜사인" });
  const kind = el("select", { "aria-label": "종류" }, el("option", { value: "human" }, "사람"), el("option", { value: "agent" }, "에이전트"));
  const label = el("input", { type: "text", placeholder: "설명 (선택)", autocomplete: "off", "aria-label": "설명" });
  const msg = el("div");
  return el("div", {},
    el("form", { class: "row", onsubmit: async (ev) => {
      ev.preventDefault();
      const r = await api(`projects/${encodeURIComponent(pid)}/callsigns`, {
        method: "POST", token: storedToken(pid), body: { callsign: name.value.trim(), kind: kind.value, label: label.value } });
      if (r.status !== 200) { msg.replaceChildren(alertBox("bad", errorText(r))); return; }
      const saved = storeToken(pid, r.data.token);
      appState.dirty = false;
      if (!saved) {
        msg.replaceChildren(alertBox("warn", `등록했지만 이 브라우저에 토큰을 저장하지 못했어요. 다시 볼 수 없으니 지금 복사해 두세요: ${r.data.token}`));
        return;
      }
      appState.pendingFlash = { kind: "ok", text: `${r.data.callsign} 로 등록했어요 — 토큰은 이 브라우저에만 있고 다시 나오지 않아요.${r.data.human_pending ? " 사람 콜사인은 소유자가 승인하기 전까지 결정에 답할 수 없어요." : ""}` };
      onDone();
    } }, name, kind, label, el("button", { type: "submit" }, "콜사인 등록")), msg);
}

function forgetButton(pid, onDone) {
  return el("button", { class: "ghost", type: "button", onclick: () => {
    if (!confirm("이 브라우저에서 콜사인 토큰을 지워요. 토큰은 허브가 다시 내주지 않아요 — 다시 쓰려면 새 콜사인을 등록해야 해요. 지울까요?")) return;
    forgetToken(pid);
    appState.dirty = false;
    onDone();
  } }, "이 브라우저에서 콜사인 지우기");
}


const HIDDEN_CHARS = /(?![\n\t ])[\p{C}\p{Z}\p{Default_Ignorable_Code_Point}\u2800\u2D7F\uFFFC\u{1107F}\u{13441}\u{13442}\u{16FE4}\u{1D159}]/gu;
function reveal(text) {
  const s = String(text ?? ""), out = [];
  let at = 0;
  for (const m of s.matchAll(HIDDEN_CHARS)) {
    out.push(s.slice(at, m.index), el("mark", { class: "hidden-char" }, `U+${m[0].codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}`));
    at = m.index + m[0].length;
  }
  return [...out, s.slice(at)];
}
const hiddenCount = (text) => (String(text ?? "").match(HIDDEN_CHARS) || []).length;

// 승인할 문서 본문 — 허브가 보관한 요청 본문과 요청 때 판의 줄 단위 차이. 자르지 않는다.
function lineDiff(before, after) {
  const a = before ? before.split("\n") : [], b = after ? after.split("\n") : [];
  let s = 0, t = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s += 1;
  while (t < a.length - s && t < b.length - s && a[a.length - 1 - t] === b[b.length - 1 - t]) t += 1;
  const x = a.slice(s, a.length - t), y = b.slice(s, b.length - t), out = a.slice(0, s).map((l) => [" ", l]);
  if (x.length * y.length > 4e6) {
    x.forEach((l) => out.push(["-", l])); y.forEach((l) => out.push(["+", l]));
  } else {
    const w = y.length + 1, m = new Uint32Array((x.length + 1) * w);
    for (let i = x.length - 1; i >= 0; i -= 1) for (let j = y.length - 1; j >= 0; j -= 1) {
      m[i * w + j] = x[i] === y[j] ? m[(i + 1) * w + j + 1] + 1 : Math.max(m[(i + 1) * w + j], m[i * w + j + 1]);
    }
    let i = 0, j = 0;
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) { out.push([" ", x[i]]); i += 1; j += 1; }
      else if (i < x.length && (j >= y.length || m[(i + 1) * w + j] >= m[i * w + j + 1])) { out.push(["-", x[i]]); i += 1; }
      else { out.push(["+", y[j]]); j += 1; }
    }
  }
  return out.concat(a.slice(a.length - t).map((l) => [" ", l]));
}


async function projectHead(pid, label) {
  const token = storedToken(pid);
  const pr = await api(`projects/${encodeURIComponent(pid)}`, { token });
  const base = `#/p/${encodeURIComponent(pid)}`;
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: pr.status === 200 ? pr.data.project.display_name : pid, href: base }, { text: label }]);
  setWho(pr.status === 200 ? pr.data.principal : null);
  return { token, base, pr };
}


export {
  app, crumbs, adminLink, whoEl, live,
  storedToken, storeToken, forgetToken, storedProjects, storedAdminToken, storeAdminToken,
  api, el, when,
  DCR_NAME, DCR_LOG, STATUS_LABEL, statusLabel, PHASE_LABEL, VIA_LABEL, OP_LABEL, viaLabel,
  chip, alertBox, decisionForm,
  hideRefreshNotice, showRefreshNotice, markDirty, render, setCrumbs, setWho, errorText,
  glossary, projectNav, fillDecideCount,
  tokenForm, accountPanel, registerForm, forgetButton,
  reveal, hiddenCount, lineDiff, projectHead,
};

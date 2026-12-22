import {
  appState, route,
  storedToken, api, el, when,
  DCR_NAME, DCR_LOG, OP_LABEL, chip, alertBox, decisionForm,
  render, setCrumbs, setWho, errorText, glossary, projectNav,
  reveal, hiddenCount, lineDiff, projectHead,
} from "./hub_core.js";
import { MSG_VALUE } from "./hub_orch.js";

async function viewConfirmations(pid) {
  const token = storedToken(pid);
  const [project, result] = await Promise.all([
    api(`projects/${encodeURIComponent(pid)}`, { token }),
    api(`projects/${encodeURIComponent(pid)}/confirmations`, { token }),
  ]);
  const base = `#/p/${encodeURIComponent(pid)}`;
  setCrumbs([{ text: "프로젝트", href: "#/" },
    { text: project.status === 200 ? project.data.project.display_name : pid, href: base },
    { text: "에이전트 확인 요청" }]);
  setWho(project.status === 200 ? project.data.principal : null);
  if (result.status !== 200) {
    render(el("section", { class: "card" }, el("h1", {}, "에이전트 확인 요청"), projectNav(pid, "confirmations"),
      alertBox("bad", errorText(result))));
    return;
  }
  const requests = result.data.requests || [];
  const actingAccount = project.status === 200 && project.data.principal?.auth_mode === "account";
  const cards = requests.map((req) => {
    const decide = confirmDecide(pid, req, token);
    return el("section", { class: "card" },
      el("div", { class: "row" }, el("h2", { class: "exact" }, reveal(req.title)), staleDoc(req) ? chip("낡은 요청", "unack") : chip("승인 대기", "blocked")),
      el("div", { class: "muted" }, `${req.requested_by} · `, when(req.created_at)),
      confirmAction(req, actingAccount),
      el("p", { class: "muted" }, "요청한 에이전트의 설명"), el("p", { class: "exact" }, reveal(req.question)), req.details ? el("pre", { class: "wrap exact" }, reveal(req.details)) : null,
      decisionForm({ name: req.id, hint: "메모는 결과와 함께 요청한 에이전트에게 가요.",
        approveDisabled: (Boolean(req.action) && !actingAccount) || staleDoc(req), onDecide: decide }));
  });
  render(el("section", { class: "card" }, el("h1", {}, "에이전트 확인 요청"), projectNav(pid, "confirmations"),
    el("p", { class: "muted" }, "승인하거나 거절하면 결과가 요청한 에이전트의 받은편지함으로 가요. 에이전트는 결과를 확인한 뒤에 일을 이어 가요.")),
    ...(cards.length ? cards : [el("section", { class: "card muted" }, "기다리는 확인 요청이 없어요.")]));
}

// --- 화면: 결정 — 사람이 승인 · 거절할 것을 한 큐로 (TASK-2026-11-26-claude-plex-025) ---------------------
// 확인 요청 · 세션 승인 · DCR · 지침 제안이 탭 넷으로 흩어져 있었다. 한 화면 · 한 카드 모양 · 한 승인 문법으로 모은다.

async function viewDecisions(pid, focus) {
  const { token, base, pr } = await projectHead(pid, "결정");
  const root = `projects/${encodeURIComponent(pid)}`;
  const [conf, orc, dcrs, guide] = await Promise.all([
    api(`${root}/confirmations`, { token }), api(`${root}/orchestration`, { token }),
    api(`${root}/dcr`, { token }), api(`${root}/guide`, { token })]);
  const principal = pr.status === 200 ? pr.data.principal : null;
  const canManage = Boolean(principal && principal.can_manage);
  const actingAccount = principal?.auth_mode === "account";
  const openDcr = dcrs.status === 200 ? (dcrs.data.dcrs || []).filter((x) => x.status === "open") : [];
  const dcrDetail = await Promise.all(openDcr.map((x) => api(`${root}/dcr/${encodeURIComponent(x.id)}`, { token })));

  const confirmCards = conf.status === 200 ? (conf.data.requests || []).map((req) => decisionCard("confirm", req.id,
    `${req.requested_by} — ${req.title}`,
    [when(req.created_at), staleDoc(req) ? chip("낡은 요청", "unack") : null],
    [el("p", { class: "exact dq-ask" }, reveal(req.question)), req.details ? el("pre", { class: "wrap exact" }, reveal(req.details)) : null,
      confirmAction(req, actingAccount)],
    decisionForm({ name: req.id, hint: "메모는 결과와 함께 요청한 에이전트에게 가요.",
      approveDisabled: (Boolean(req.action) && !actingAccount) || staleDoc(req), onDecide: confirmDecide(pid, req, token) }))) : conf;
  const sessionCards = orc.status === 200 ? orc.data.requests.filter((x) => x.state === "pending_approval").map((req) => {
    const info = sessionReqInfo(req, orc.data);
    return decisionCard("session", req.id, info.headline, [when(req.created_at)],
      [el("div", { class: "exact" }, reveal(info.detailText)), info.ids],
      orc.data.principal?.can_manage ? decisionForm({ name: req.id, hint: "메모는 결과와 함께 요청한 쪽에 가요.", onDecide: sessionReqDecide(pid, req) }) : ownerOnly());
  }) : orc;
  const dcrCards = dcrs.status === 200 ? dcrDetail.filter((r) => r.status === 200).map((r) => {
    const d = r.data;
    return decisionCard("dcr", d.id, `${d.author} — ${d.title}`,
      [`${d.version}판 · `, el("a", { href: `${base}/dcr/${encodeURIComponent(d.id)}` }, "감사 기록까지 보기")],
      [el("h4", {}, "근거"), el("pre", { class: "wiki dq-ask exact" }, reveal(d.rationale)),
        el("details", {}, el("summary", {}, "제안 본문"), el("pre", { class: "wiki exact" }, reveal(d.proposal_md)))],
      canManage ? decisionForm({ required: true, name: d.id, onDecide: dcrDecide(pid, d, token),
        hint: "승인하면 결정 기록(ADR)이 허브 위키 decisions/ 에 바로 남고, 거절해도 근거가 감사 기록에 남아요." }) : ownerOnly());
  }) : dcrs;
  const guideCards = guide.status === 200 ? (guide.data.proposals || []).filter((x) => x.status === "open").map((prop) =>
    decisionCard("guide", prop.id, `${prop.proposed_by} — 지침 ${prop.base_version}판 고치기`, [when(prop.proposed_at)],
      [prop.note ? el("p", { class: "exact dq-ask" }, reveal(prop.note)) : null,
        prop.stale ? alertBox("warn", "기준 판이 지금 판이 아니에요 — 승인할 수 없어요. 새 판 위에서 다시 제안해야 해요.") : null,
        el("details", {}, el("summary", {}, "바뀐 줄"), el("pre", { class: "diff exact" }, prop.diff ? reveal(prop.diff) : "(차이 없음)"))],
      guide.data.can_decide ? decisionForm({ memo: false, name: prop.id, approveDisabled: prop.stale, onDecide: guideDecide(pid, prop),
        hint: "승인하면 지침이 새 판이 되고 각 저장소의 진입 파일 영역이 다음 세션 시작에 바뀌어요." }) : ownerOnly())) : guide;

  const groups = [["confirm", confirmCards], ["session", sessionCards], ["dcr", dcrCards], ["guide", guideCards]];
  const count = (x) => Array.isArray(x) ? x.length : 0;
  const total = groups.reduce((a, [, x]) => a + count(x), 0);
  const filled = groups.filter(([, x]) => !Array.isArray(x) || x.length);
  const empty = groups.filter(([, x]) => Array.isArray(x) && !x.length).map(([k]) => DQ_KIND[k]);
  const sections = filled.map(([key, x]) => el("section", { class: "dq-group", id: `dq-${key}`, "aria-labelledby": `dq-h-${key}` },
    el("h2", { id: `dq-h-${key}` }, DQ_KIND[key], el("span", { class: "muted" }, Array.isArray(x) ? ` ${x.length}건` : "")),
    Array.isArray(x) ? x : el("section", { class: "card" }, alertBox("warn", `${DQ_KIND[key]}을 읽지 못했어요 — ${errorText(x)}`))));
  render(el("section", { class: "card" }, el("h1", {}, "결정"), projectNav(pid, "decide", total), glossary(),
    el("p", { class: "muted" }, total ? `기다리는 결정 ${total}건 — ` + groups.filter(([, x]) => count(x)).map(([k, x]) => `${DQ_KIND[k]} ${count(x)}`).join(" · ")
      : "지금 기다리는 결정이 없어요.", empty.length && total ? ` · 없음: ${empty.join(", ")}` : "")),
    ...sections);
  const target = focus && document.getElementById(`dq-${focus}`);
  if (target && appState.focusedHash !== location.hash) { appState.focusedHash = location.hash; target.scrollIntoView({ block: "start" }); }
}

// --- 화면: 아이디어 박스 — 사람이 적고 에이전트가 회신한다 -------------------------------------

const IDEA_STATUS = { new: ["검토 대기", "planned"], reviewing: ["검토 중", "in_progress"], replied: ["회신 도착", "open"],
  adopted: ["task 로 만듦", "done"], kept: ["보관", "ended"], closed: ["닫음", "ended"] };
const IDEA_VERDICT = { do: "추천", conditional: "조건부", hold: "보류", exists: "이미 있음", question: "질문" };
const ideaChip = (status) => chip(...(IDEA_STATUS[status] || [status, "unknown"]));

async function viewIdeas(pid, id) {
  const token = storedToken(pid);
  const root = `projects/${encodeURIComponent(pid)}`;
  const base = `#/p/${encodeURIComponent(pid)}`;
  const [project, result] = await Promise.all([api(root, { token }), api(`${root}/ideas${id ? `/${encodeURIComponent(id)}` : ""}`, { token })]);
  const principal = project.status === 200 ? project.data.principal : null;
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: project.status === 200 ? project.data.project.display_name : pid, href: base },
    id ? { text: "아이디어", href: `${base}/ideas` } : { text: "아이디어" }, ...(id ? [{ text: id }] : [])]);
  setWho(principal);
  const head = (title, ...rest) => el("section", { class: "card" }, el("h1", {}, title), projectNav(pid, "ideas"), ...rest);
  if (result.status !== 200) { render(head("아이디어", alertBox("bad", errorText(result)))); return; }
  const canWrite = principal?.auth_mode === "account" && principal.callsign_kind === "human" && principal.human_approved;
  const readOnly = canWrite ? null : alertBox("warn", "적고 처리하려면 허브 계정으로 로그인한 승인된 사람이어야 해요.");
  render(...(id ? ideaDetail(`${principal?.callsign}/${pid}/${id}`, root, base, result.data.idea, canWrite, readOnly, head, result.data.similar) : ideaList(root, base, result.data, canWrite, readOnly, head)));
}

function ideaList(root, base, data, canWrite, readOnly, head) {
  const text = el("textarea", { rows: "4", placeholder: "떠오른 생각을 대충 적어 주세요", "aria-label": "아이디어" });
  const msg = el("div");
  const send = el("button", { type: "submit" }, "적어 두기");
  let key = "", sent = "";
  const form = el("form", { onsubmit: async (ev) => {
    ev.preventDefault();
    if (!text.value.trim()) { msg.replaceChildren(alertBox("bad", "내용을 적어 주세요.")); return; }
    if (!key || sent !== text.value) { key = `web-${Date.now()}-${Math.random().toString(36).slice(2)}`; sent = text.value; }  // 같은 글의 재시도는 한 번만 적힌다
    send.disabled = true;
    text.readOnly = true;  // 성공하면 다시 그릴 때까지 잠근다 — 그 사이 쓴 글이 두 번 적히지 않게
    const unlock = () => { send.disabled = false; text.readOnly = false; };
    let similar = [];
    try {
      const r = await api(`${root}/ideas`, { method: "POST", body: { body: text.value, request_id: key } });
      if (r.status !== 200) { unlock(); msg.replaceChildren(alertBox("bad", errorText(r))); return; }  // 적던 글은 그대로 둔다
      similar = r.data.similar || [];
    } catch (e) { unlock(); msg.replaceChildren(alertBox("bad", "허브에 연결할 수 없어요 — 적은 글은 그대로 있어요. 다시 눌러 주세요.")); return; }
    appState.pendingFlash = { kind: "ok", text: "적어 두었어요 — 다음에 에이전트 세션이 열릴 때 검토해 회신해요."
      + (similar.length ? ` 비슷한 아이디어: ${similar.map((x) => x.id).join(" · ")}` : "") };
    appState.dirty = false;
    route();
  } }, text, el("div", { class: "row" }, send), msg);
  const groups = [["회신 도착", ["replied"]], ["검토 대기", ["new", "reviewing"]], ["처리됨", ["adopted", "kept", "closed"]]];
  const item = (i) => el("li", {}, el("a", { href: `${base}/ideas/${encodeURIComponent(i.id)}`, class: "exact" }, reveal(i.excerpt)), el("div", { class: "muted" },
    i.unread ? chip(`새 회신 ${i.unread}`, "unack") : null, ideaChip(i.status), i.verdict ? ` ${IDEA_VERDICT[i.verdict]} · ` : " ", i.id, ` · ${i.author}${i.added_via === "agent" ? " (에이전트가 적음)" : ""} · `, when(i.updated_at),
    i.claimed_by ? ` · ${i.claimed_by}` : "", i.task_id ? el("a", { href: `${base}/t/${encodeURIComponent(i.task_id)}` }, ` ${i.task_id}`) : null));
  return [head("아이디어", el("p", { class: "muted" }, "대충 적어 두면 에이전트가 검토해 회신해요. 회신은 다음 에이전트 세션이 열릴 때 나와요."),
    data.unread_total ? alertBox("info", `아직 안 본 회신 ${data.unread_total}건`) : null, readOnly, canWrite ? form : null),
    ...groups.map(([label, states]) => {
      const rows = data.ideas.filter((i) => states.includes(i.status));
      const list = rows.length ? el("ul", { class: "hits" }, rows.map(item)) : el("p", { class: "muted" }, "없음");
      return el("section", { class: "card" }, label === "처리됨" ? el("details", { "data-keep": "ideas-done" }, el("summary", {}, `${label} ${rows.length}`), list)
        : [el("h2", {}, `${label} ${rows.length}`), list]);
    }),
    data.total > data.ideas.length ? el("p", { class: "muted" }, `전체 ${data.total}건 가운데 ${data.ideas.length}건만 보여요.`) : null];
}

// 허브 WBS 게이트의 거절을 이 화면의 칸 이름으로 말한다 (게이트 문구는 CLI 옵션으로 설명한다)
function ideaGateText(r) {
  const warn = r.data?.error_code === "gate_denied" ? (r.data.detail?.warnings || []) : [];
  if (warn.includes("exempt_reason_required")) return "로드맵 밖 일이면 'WBS 면제 사유' 칸을 채워 주세요.";
  if (warn.includes("wbs_required")) return "이 프로젝트는 로드맵이 있어 WBS 가 필요해요 — 'WBS' 칸에 M-NNN/WBS-N.N 을 적거나, 로드맵 밖이면 'WBS 면제 사유' 를 적어 주세요.";
  if (warn.includes("wbs_ref_format")) return "'WBS' 칸은 M-NNN/WBS-N.N 꼴이에요 (예: M-007/WBS-7.2).";
  return "";
}

const ideaDrafts = new Map();  // 아이디어마다 적던 글 — 다른 처리를 눌러 다시 그려도 남는다
function ideaDetail(key, root, base, idea, canWrite, readOnly, head, similar) {
  similar = similar || [];
  const msg = el("div");
  const typed = ideaDrafts.get(key) || {};
  ideaDrafts.set(key, typed);
  const reply = [...idea.entries].reverse().find((e) => e.kind === "reply" && e.draft);
  const draft = reply?.draft || {};
  const linkTask = [...idea.entries].reverse().find((e) => e.kind === "reply" && e.task_id)?.task_id || "";
  const act = (body, done, sent) => async (ev) => {
    const fields = [...app.querySelectorAll("textarea, input")], button = ev.currentTarget;
    const lock = (on) => { button.disabled = on; fields.forEach((f) => { f.readOnly = on; }); };
    lock(true);
    let r;
    try { r = await api(`${root}/ideas/${encodeURIComponent(idea.id)}`, { method: "POST", body: { expected_version: idea.version, ...body() } }); }
    catch (e) { lock(false); msg.replaceChildren(alertBox("bad", "허브에 연결할 수 없어요 — 적던 글은 그대로 있어요.")); return; }
    if (r.status !== 200) { lock(false); msg.replaceChildren(alertBox("bad", ideaGateText(r) || errorText(r) + (r.data?.error_code === "version_conflict" ? " · 새로고침해 바뀐 내용을 본 뒤 다시 해 주세요 (적던 글은 남아요)." : ""))); return; }
    (sent || []).forEach((name) => delete typed[name]);
    appState.pendingFlash = { kind: "ok", text: done(r.data) };
    appState.dirty = false;
    route();
  };
  const part = (label, value) => value ? [el("div", { class: "muted" }, label), el("div", { class: "exact" }, reveal(value))] : [];
  const entry = (e) => el("section", { class: "card", "data-idea-entry": e.kind },
    el("div", { class: "row" }, el("strong", {}, { idea: "아이디어", ask: "더 묻기", reply: "회신" }[e.kind]), e.kind === "reply" ? chip(IDEA_VERDICT[e.verdict] || e.verdict, "answered") : null,
      el("span", { class: "muted" }, `${e.author} · `, when(e.at))),
    ...(e.kind !== "reply" ? [el("div", { class: "exact" }, reveal(e.body))] : [
      ...part("이렇게 이해했어요", e.understood), ...part("이유", e.reason), ...part("예상 범위", e.scope), ...part("다음 한 걸음", e.next),
      e.refs.length ? [el("div", { class: "muted" }, "근거"), el("ul", {}, e.refs.map((x) => el("li", { class: "exact" }, reveal(x))))] : null,
      e.task_id ? [el("div", { class: "muted" }, "이미 맡은 task"), el("a", { href: `${base}/t/${encodeURIComponent(e.task_id)}`, "data-reply-task": e.task_id }, e.task_id)] : null,
      (e.related_ideas || []).length ? [el("div", { class: "muted" }, "비슷한 아이디어"), el("div", { class: "row" }, e.related_ideas.map((x) => el("a", { href: `${base}/ideas/${encodeURIComponent(x)}` }, x)))] : null,
      ...part("확인하지 않은 것", e.unverified)]));
  const out = [head(idea.id, el("div", { class: "row" }, ideaChip(idea.status), idea.claimed_by ? el("span", { class: "muted" }, `${idea.claimed_by} 검토 중`) : null,
    idea.added_via === "agent" ? chip("에이전트가 적음", "unack") : null, idea.task_id ? el("a", { href: `${base}/t/${encodeURIComponent(idea.task_id)}` }, idea.task_id) : null),
    idea.added_via === "agent" && !idea.asked_by_human ? el("p", { class: "muted" }, "에이전트가 대신 적은 아이디어예요. 사람이 '더 묻기' 를 보내야 다음 세션의 검토 대기에 올라요.") : null, readOnly),
    ...idea.entries.map(entry),
    similar.length ? el("section", { class: "card", "data-similar": String(similar.length) }, el("h2", {}, "비슷한 아이디어"),
      el("ul", { class: "hits" }, similar.map((x) => el("li", {}, el("a", { href: `${base}/ideas/${encodeURIComponent(x.id)}`, class: "exact" }, reveal(x.excerpt)),
        el("div", { class: "muted" }, ideaChip(x.status), ` ${x.id} · 겹침 ${x.score}%`))))) : null];
  // 사람이 열어 본 회신은 읽음으로 — 판(version)을 바꾸지 않아 적던 처리와 부딪치지 않는다
  if (canWrite && idea.unread) api(`${root}/ideas/${encodeURIComponent(idea.id)}`, { method: "POST", body: { action: "seen" } }).catch(() => {});
  if (!canWrite || idea.status === "adopted") return out;
  const ask = el("textarea", { rows: "3", placeholder: "덧붙이거나 더 물을 것", "aria-label": "더 묻기" });
  const title = el("input", { type: "text", "aria-label": "task 제목" }), wbs = el("input", { type: "text", "aria-label": "WBS", placeholder: "M-007/WBS-7.2" });
  const exempt = el("input", { type: "text", "aria-label": "WBS 면제 사유" }), done = el("textarea", { rows: "4", "aria-label": "완료 기준" });
  const form = { title: draft.title || "", wbs: draft.wbs || "", exempt: draft.wbs_exempt_reason || "", done: (draft.done_criteria || []).join("\n"), ...typed.form };
  const boxes = { title, wbs, exempt, done }, hiddenNote = el("div");
  const check = () => {  // 초안이 아니라 등록될 칸의 값을 센다
    const all = Object.values(boxes).map((f) => f.value).join("\n"), n = hiddenCount(all);
    hiddenNote.replaceChildren(...(n ? [alertBox("warn", `등록할 내용에 보이지 않는 문자 ${n}개 — 아래처럼 들어 있어요.`), el("pre", { class: "wrap exact" }, reveal(all))] : []));
  };
  Object.entries(boxes).forEach(([name, f]) => {
    f.value = form[name];
    f.addEventListener("input", () => { typed.form = Object.fromEntries(Object.entries(boxes).map(([k, b]) => [k, b.value])); typed.base ??= reply?.seq ?? 0; check(); });
  });
  check();
  ask.value = typed.ask || "";
  ask.addEventListener("input", () => { typed.ask = ask.value; });
  const newer = typed.form && typed.base !== (reply?.seq ?? 0);
  const lines = () => done.value.split("\n").map((s) => s.trim()).filter(Boolean);
  const adopt = act(() => ({ action: "adopt", title: title.value.trim(), wbs: wbs.value.trim() || (exempt.value.trim() ? "exempt" : ""),
    ...(exempt.value.trim() ? { wbs_exempt_reason: exempt.value.trim() } : {}), done_criteria: lines() }), (d) => `${d.task.id} 로 만들었어요.`);
  return [...out, el("section", { class: "card" }, el("h2", {}, "처리"), msg, ask,
    el("div", { class: "row" }, el("button", { type: "button", onclick: act(() => ({ action: "ask", body: ask.value }), () => "보냈어요 — 다시 검토 대기예요.", ["ask"]) }, "더 묻기"),
      el("button", { type: "button", class: "ghost", onclick: act(() => ({ action: "keep" }), () => "보관했어요.") }, "보관"),
      el("button", { type: "button", class: "ghost", onclick: act(() => ({ action: "close" }), () => "닫았어요.") }, "닫기"))),
  linkTask ? el("section", { class: "card", "data-link-task": linkTask }, el("h2", {}, "이미 있는 task 로 처리"),
    el("p", { class: "muted" }, `회신에 따르면 이 일은 이미 ${linkTask} 에서 하고 있어요. 이 task 에 연결하면 새 task 를 만들지 않아요.`),
    el("button", { type: "button", onclick: act(() => ({ action: "link", task_id: linkTask }), () => `${linkTask} 에 연결했어요.`) }, "이 task 로 처리")) : null,
  el("section", { class: "card" }, el("h2", {}, "task 로 만들기"),
    el("p", { class: "muted" }, draft.title ? `회신이 채운 초안이에요. 고쳐서 등록해 주세요. 원문은 task 설명에 그대로 들어가요.` : "원문은 task 설명에 그대로 들어가요."),
    newer ? alertBox("warn", "그 사이 새 회신의 초안이 왔어요. 아래는 전에 고치던 내용이에요.", el("button", { type: "button", class: "ghost", onclick: () => { delete typed.form; delete typed.base; appState.dirty = false; route(); } }, "새 초안으로 바꾸기")) : null,
    hiddenNote,
    el("div", { class: "task-filters" }, el("label", {}, "제목", title), el("label", {}, "WBS", wbs), el("label", {}, "WBS 면제 사유 (WBS 가 없을 때)", exempt)),
    el("label", { class: "idea-done" }, "완료 기준 (한 줄에 하나)", done),
    el("div", { class: "row" }, el("button", { type: "button", onclick: (ev) => {
      // 로드맵 밖(exempt)은 사유가 있어야 허브 WBS 게이트를 지난다 — 보내기 전에 그 칸을 가리킨다
      if (wbs.value.trim() === "exempt" && !exempt.value.trim()) {
        msg.replaceChildren(alertBox("bad", "로드맵 밖 일이면 'WBS 면제 사유' 칸을 채워 주세요 — 아직 보내지 않았어요."));
        exempt.focus();
        return undefined;
      }
      return adopt(ev);
    } }, "task 로 등록")))];
}

// 보이지 않거나 글자 순서를 뒤집는 문자를 드러낸다 — 사람이 본 글과 쓰일 글이 같아야 한다.

// --- 결정 큐 조각 — 확인 요청 · 세션 승인 · DCR · 지침 제안이 같은 카드 · 같은 승인 문법 (TASK-2026-11-26-claude-plex-025) ---

function confirmAction(req, actingAccount) {
  return req.action ? el("section", { class: "card", "data-action": req.action.type },
      el("h3", {}, "승인하면 실행되는 일"),
      ...(req.action.type === "project_doc_put" ? docPutCard(req) : req.action.type === "knowledge_source_register" ? [
      el("p", {}, "지식 원본 등록 · ", el("span", { class: "mono exact" }, reveal(req.action.summary.source_id)), " · 저장소 ", el("span", { class: "mono exact" }, reveal(req.action.summary.repo_key))),
      el("p", { class: "muted" }, `승인하면 요청한 콜사인 ${req.requested_by} 만 24시간 안에 한 번 실행할 수 있어요. 아래 경로의 문서 ${req.action.summary.paths}개만 스냅샷으로 받아요.`),
      el("ul", { "data-source-paths": String(req.action.summary.paths) }, req.action.summary.allowlist.map((x) => el("li", { class: "mono exact" }, reveal(x))))] : [
      el("p", {}, `${{ migrate_import: "1.x 기록 들여오기", migrate_marker: "'허브로 옮김' 표식" }[req.action.type] || req.action.type} · ${req.action.summary.migration_id}`),
      el("p", { class: "muted" }, `승인하면 요청한 콜사인 ${req.requested_by} 만 24시간 안에 한 번 실행할 수 있어요. 브랜치 `, el("span", { class: "exact" }, reveal(req.action.summary.branch)), ` · ${String(req.action.summary.head).slice(0, 8)} · 미커밋 파일 ${req.action.summary.uncommitted}개`),
      req.action.summary.files ? el("ul", {}, Object.entries(req.action.summary.files).map(([k, n]) => el("li", {}, `${k}: ${n}개 파일`))) : null,
      req.action.summary.marker ? el("p", {}, `표식 동작: ${req.action.summary.marker}`) : null]),
      actingAccount ? null : alertBox("warn", "이 승인은 허브 계정 로그인이 필요해요. 홈에서 계정으로 로그인한 뒤 승인해 주세요.")) : null;
}

function confirmDecide(pid, req, token) {
  return async (decision, note, msg) => {
    const r = await api(`projects/${encodeURIComponent(pid)}/confirmations/${encodeURIComponent(req.id)}`, {
      method: "POST", token, body: { decision, note },
    });
    // 오류는 그 카드 안에 — 다시 그리지 않으니 적던 메모가 남는다
    if (r.status !== 200) { appState.dirty = true; msg.replaceChildren(alertBox("bad", errorText(r))); return; }
    appState.pendingFlash = { kind: "ok", text: `요청 ${req.id} ${decision === "approve" ? "승인" : "거절"} — 허브 받은편지함으로 결과를 보냈어요.` };
    appState.dirty = false;
    route();
  };
}

// requested_by 는 콜사인이 아니라 요청한 오케스트레이터 세션 ID 다 — 콜사인으로 풀고, ID 는 보조 줄에 (TASK-2026-11-26-claude-plex-023)
function sessionReqInfo(req, d) {
  const hostName = (hid) => (d.hosts.find((h) => h.host_id === hid) || {}).name || hid || "—";
  const sessionName = (sid) => (d.sessions.find((x) => x.id === sid) || {}).callsign || sid || "—";
  const target = req.target || {};
  const who = sessionName(req.requested_by);
  const headline = req.kind === "stop"
    ? `${who} 가 세션 ${sessionName(target.session)} 을 멈추려 해요`
    : `${who} 가 ${hostName(req.host_id)} 에서 ${target.harness || "—"} 세션을 띄우려 해요`;
  const mode = target.permission_mode || "default";
  const detailText = req.kind === "stop"
    ? (target.reason ? `사유: ${target.reason}` : "사유 없음")
    : `작업 폴더 별칭 ${target.dir_alias || "—"} · 권한 ${MSG_VALUE[mode] || mode}${target.prompt ? ` · 지시: ${target.prompt}` : ""}`;
  const ids = el("div", { class: "row muted req-ids" }, el("span", { class: "mono" }, req.id), el("span", { class: "mono" }, `PC ${req.host_id || "—"}`),
    req.requested_by ? el("span", { class: "mono" }, `요청 세션 ${req.requested_by}`) : null,
    req.kind === "stop" && target.session ? el("span", { class: "mono" }, `세션 ${target.session}`) : null, when(req.created_at));
  return { headline, detailText, ids };
}

function sessionReqDecide(pid, req) {
  return async (decision, note, msg) => {
    const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/approvals/${encodeURIComponent(req.id)}`, {
      method: "POST", token: storedToken(pid), body: { decision, note } });
    if (res.status !== 200) { appState.dirty = true; msg.replaceChildren(alertBox("bad", errorText(res))); return; }
    appState.dirty = false;
    appState.pendingFlash = { kind: "ok", text: `${req.id} 를 ${decision === "approve" ? "승인" : "거절"}했어요.` };
    route();
  };
}

function dcrDecide(pid, d, token) {
  return async (decision, why, msg, memo) => {
    // 오류는 자동 새로고침이 지우지 않게 한다 (appState.dirty — 읽기 전에 사라지면 왜 막혔는지 모른다).
    if (!why) { appState.dirty = true; msg.replaceChildren(alertBox("bad", "판단 근거를 적어야 결정할 수 있어요 — 근거는 ADR 과 감사 기록에 남아요.")); memo.focus(); return; }
    const res = await api(`projects/${encodeURIComponent(pid)}/dcr/${encodeURIComponent(d.id)}/decision`, {
      method: "POST", token, body: { decision, rationale: why, expected_version: d.version } });
    if (res.status !== 200) {
      appState.dirty = true;
      const code = res.data?.error_code;
      msg.replaceChildren(alertBox("bad", code === "stale_decision_base"
        ? "이 DCR 이 가리키는 문서가 그 사이 바뀌었어요 — 승인할 수 없어요. 제안한 쪽이 새 판 위에서 다시 올려야 해요."
        : code === "version_conflict" ? "다른 사람이 먼저 이 DCR 을 바꿨어요 — 새로고침해서 지금 상태를 확인해 주세요." : errorText(res)));
      return;
    }
    appState.dirty = false;
    appState.pendingFlash = { kind: "ok", text: decision === "approve"
      ? `${d.id} 를 승인했어요${res.data?.adr_path ? ` — ADR ${res.data.adr_path}` : ""}.` : `${d.id} 를 거절했어요.` };
    route();
  };
}

function guideDecide(pid, prop) {
  return async (decision, _note, msg) => {
    const r = await api(`projects/${encodeURIComponent(pid)}/guide/proposals/${encodeURIComponent(prop.id)}`, {
      method: "POST", token: storedToken(pid), body: { approve: decision === "approve" } });
    if (r.status !== 200) { appState.dirty = true; msg.replaceChildren(alertBox("bad", errorText(r))); return; }
    appState.dirty = false;
    appState.pendingFlash = { kind: "ok", text: decision === "approve" ? `${prop.id} 를 승인했어요 — 지침 판 ${r.data.guide_version}` : `${prop.id} 를 거절했어요.` };
    route();
  };
}

const DQ_KIND = { confirm: "확인 요청", session: "세션 승인", dcr: DCR_NAME, guide: "지침 제안" };
// 한 모양: 종류 꼬리표 · 누가 무엇을(제목) · 때 · 근거 · 결정 메모 폼. 판단 근거(질문 · 차이)가 실행 내용보다 먼저다.
function decisionCard(kind, id, headline, meta, body, form) {
  return el("section", { class: "card dq", "data-kind": kind, "data-id": id },
    el("div", { class: "dq-head" }, chip(DQ_KIND[kind], "open"), el("h3", { class: "exact" }, reveal(headline))),
    el("div", { class: "row muted dq-meta" }, meta),
    body, form);
}
const ownerOnly = () => el("p", { class: "muted" }, "승인 · 거절은 이 프로젝트의 소유자가 해요 — 허브 계정으로 로그인한 승인된 소유자에게 단추가 보여요.");

const staleDoc = (req) => req.action?.type === "project_doc_put" && req.action.current_version !== req.action.summary.version;

function docPutCard(req) {
  const d = req.action.summary;
  const rows = lineDiff(d.base, d.proposed);
  const near = new Set();
  rows.forEach(([mark], i) => { if (mark !== " ") for (let k = i - 2; k <= i + 2; k += 1) near.add(k); });
  const body = [];
  rows.forEach(([mark, text], i) => {
    if (near.has(i)) body.push(el("span", { class: mark === "+" ? "diff-add" : mark === "-" ? "diff-del" : "" }, `${mark} `, reveal(text), "\n"));
    else if (near.has(i - 1) || i === 0) body.push(el("span", { class: "muted" }, "⋯ 바뀌지 않은 줄\n"));
  });
  const changed = rows.filter(([mark]) => mark !== " ");
  return [
    el("p", {}, `프로젝트 문서 쓰기 · ${d.name} · ${d.version}판 → ${d.version + 1}판`),
    el("p", { class: "muted" }, `승인하면 요청한 콜사인 ${req.requested_by} 만 24시간 안에 아래 본문 그대로 한 번 쓸 수 있어요. 그 사이 문서가 바뀌면 쓸 수 없어요. sha256 ${d.sha256.slice(0, 12)}`),
    el("p", {}, `추가 ${changed.filter(([mark]) => mark === "+").length}줄 · 삭제 ${changed.filter(([mark]) => mark === "-").length}줄`),
    staleDoc(req) ? alertBox("warn", `낡은 요청 — 문서가 지금 ${req.action.current_version}판이라 승인해도 쓸 수 없어요. 거절하고 다시 요청받아 주세요.`) : null,
    hiddenCount(d.proposed) ? alertBox("warn", `새 본문에 보이지 않는 문자 ${hiddenCount(d.proposed)}개 — U+… 로 표시했어요.`) : null,
    changed.length ? el("pre", { class: "wrap exact", "data-doc-diff": d.name }, body) : el("p", { class: "muted" }, "줄 차이가 없어요."),
    el("details", { "data-keep": `doc-${req.id}` }, el("summary", {}, "새 본문 전체"), el("pre", { class: "wrap exact" }, reveal(d.proposed))),
  ];
}


function proposalCard(pid, prop, canDecide) {
  const open = prop.status === "open";
  return el("div", { class: "decision" },
    el("div", { class: "row" }, el("strong", { class: "mono" }, prop.id),
      chip(open ? "열림" : prop.status === "approved" ? "승인" : "거절", open ? "open" : prop.status === "approved" ? "answered" : "planned"),
      `${prop.proposed_by} · `, when(prop.proposed_at), ` · 기준 ${prop.base_version}판`,
      prop.applied_version ? ` → v${prop.applied_version}` : null,
      prop.decided_by && prop.decided_by !== prop.proposed_by ? ` · 결정 ${prop.decided_by}` : null),
    prop.note ? el("div", { class: "exact" }, reveal(prop.note)) : null,
    prop.stale ? alertBox("warn", "기준 판이 지금 판이 아니에요 — 승인할 수 없어요. 새 판 위에서 다시 제안해야 해요.") : null,
    el("details", { open: open || undefined }, el("summary", {}, "바뀐 줄"), el("pre", { class: "diff exact" }, prop.diff ? reveal(prop.diff) : "(차이 없음)")),
    open && canDecide ? decisionForm({ memo: false, name: prop.id, approveDisabled: prop.stale, onDecide: guideDecide(pid, prop) }) : null);
}

async function viewGuide(pid) {
  const { token } = await projectHead(pid, "지침");
  const r = await api(`projects/${encodeURIComponent(pid)}/guide`, { token });
  if (r.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r)))); return; }
  const g = r.data;
  const open = g.proposals.filter((x) => x.status === "open");
  let editor = el("p", { class: "muted" }, "고치려면 허브 계정으로 로그인하거나 이 프로젝트의 콜사인 토큰을 넣어 주세요.");
  if (g.can_propose) {
    const text = el("textarea", { class: "guide-edit", "aria-label": "지침 본문" });
    text.value = g.body;
    const note = el("input", { type: "text", placeholder: "무엇을 왜 바꾸나 (한 줄)", "aria-label": "변경 메모" });
    const msg = el("div");
    editor = el("form", { onsubmit: async (ev) => {
      ev.preventDefault();
      const res = await api(`projects/${encodeURIComponent(pid)}/guide`, {
        method: "POST", token: storedToken(pid), body: { base_version: g.version, body: text.value, note: note.value } });
      if (res.status !== 200) { msg.replaceChildren(alertBox("bad", errorText(res))); return; }
      appState.dirty = false;
      appState.pendingFlash = res.data.applied_version
        ? { kind: "ok", text: `지침 판을 ${res.data.guide_version} 로 올렸어요.` }
        : { kind: "ok", text: `제안 ${res.data.proposal_id} 를 올렸어요 — 승인된 사람 콜사인이 승인하면 판이 올라요.` };
      route();
    } }, text, el("div", { class: "row" }, note,
      el("button", { type: "submit" }, g.can_decide ? "판 올리기" : "제안 올리기")), msg);
  }
  render(
    el("section", { class: "card" }, el("h1", {}, "프로젝트 지침"), projectNav(pid, "guide"),
      el("div", { class: "row muted" }, "지금 판 ", el("span", { class: "mono" }, g.guide_version), `· 열린 제안 ${open.length}`),
      el("p", { class: "muted" }, g.can_decide ? "승인된 사람 콜사인이라 고치면 바로 새 판이 되고, 열린 제안을 승인하거나 거절할 수 있어요."
        : "에이전트나 아직 승인받지 않은 사람 콜사인이 고치면 제안으로 남아요."),
      el("details", {}, el("summary", {}, "지금 본문"), el("pre", { class: "wrap exact" }, reveal(g.body || "(비어 있어요 — 표준 규칙만 적용돼요)"))),
      el("h2", {}, "고치기"), editor),
    el("section", { class: "card" }, el("h2", {}, "제안"),
      g.proposals.length ? g.proposals.map((x) => proposalCard(pid, x, g.can_decide)) : el("p", { class: "muted" }, "제안이 없어요.")),
    el("section", { class: "card" }, el("h2", {}, "판 이력"),
      g.history.length ? el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, el("tr", {}, ["판", "누가", "언제", "크기"].map((h) => el("th", {}, h)))),
        el("tbody", {}, g.history.map((h) => el("tr", {}, el("td", { class: "mono" }, `v${h.version}`), el("td", {}, h.updated_by),
          el("td", { class: "muted nowrap" }, when(h.updated_at)), el("td", { class: "muted" }, `${h.size}자`))))))
        : el("p", { class: "muted" }, "아직 올린 판이 없어요 — 표준 규칙만 적용돼요.")));
}


const DCR_STATUS = { open: ["열림", "open"], accepted: ["승인됨", "approved"], rejected: ["거절됨", "planned"] };
const dcrChip = (st) => { const [t, c] = DCR_STATUS[st] || [st, "planned"]; return el("span", { class: "chip " + c, title: st }, t); };

async function viewDcrs(pid, id) {
  const { token, base, pr } = await projectHead(pid, DCR_LOG);
  const r = await api(`projects/${encodeURIComponent(pid)}/dcr${id ? `/${encodeURIComponent(id)}` : ""}`, { token });
  const principal = pr.status === 200 ? pr.data.principal : null;
  const canDecide = Boolean(principal && principal.can_manage);  // 소유자 — 요약 API 가 계산한다 (계정 로그인 포함)
  let body;
  if (r.status !== 200) body = alertBox("bad", errorText(r));
  else if (id) {
    const d = r.data;
    let decideBox = null;
    if (d.status === "open" && canDecide) {
      const decide = dcrDecide(pid, d, token);
      decideBox = el("section", { class: "decide-box", "aria-labelledby": "dcr-decide-h" },
        el("h2", { id: "dcr-decide-h" }, "결정"),
        decisionForm({ required: true, onDecide: decide,
          hint: "승인하면 결정 기록(ADR)이 허브 위키 decisions/ 에 바로 남고, 거절해도 근거가 감사 기록에 남아요." }));
    } else if (d.status === "open") {
      decideBox = el("p", { class: "muted" }, "승인 · 거절은 이 프로젝트의 소유자가 해요 — 허브 계정으로 로그인한 승인된 소유자에게 단추가 보여요.");
    }
    body = el("div", {},
      el("div", { class: "row" }, dcrChip(d.status), el("span", { class: "muted" }, `제안 ${d.author} · ${d.version}판`), el("span", { class: "mono muted" }, d.id)),
      el("h2", {}, "근거"), el("pre", { class: "wiki exact" }, reveal(d.rationale)), el("h2", {}, "제안"), el("pre", { class: "wiki exact" }, reveal(d.proposal_md)),
      decideBox,
      el("h2", {}, "감사 기록"), el("ul", {}, d.timeline.map((e) => el("li", {}, when(e.at), ` · ${e.actor} · ${OP_LABEL[e.op] ? `${OP_LABEL[e.op]} (${e.op})` : e.op}`))),
      d.adr_path ? el("p", {}, "확정된 ADR ", el("span", { class: "mono" }, d.adr_path)) : null);
  } else {
    const order = { open: 0, accepted: 1, rejected: 2 };
    const list = r.data.dcrs.slice().sort((x, y) => (order[x.status] ?? 3) - (order[y.status] ?? 3));
    body = list.length ? el("ul", { class: "hits" }, list.map((d) => el("li", {}, dcrChip(d.status), " ",
      el("a", { href: `${base}/dcr/${encodeURIComponent(d.id)}`, class: "exact" }, reveal(d.title)), el("span", { class: "muted" }, ` · 제안 ${d.author}`),
      d.status === "open" && canDecide ? el("span", { class: "muted" }, " · 내가 승인 · 거절할 수 있어요") : null)))
      : el("p", { class: "muted" }, `등록된 ${DCR_NAME} 이 없어요.`);
  }
  render(el("section", { class: "card" }, el("h1", {}, id ? (r.status === 200 ? r.data.title : `DCR ${id}`) : [el("span", { class: "nowrap" }, DCR_NAME), " 기록"]), projectNav(pid, "dcr"), body));
}


export {
  viewConfirmations, viewDecisions, viewIdeas, viewGuide, viewDcrs,
  sessionReqInfo, sessionReqDecide, proposalCard,
};

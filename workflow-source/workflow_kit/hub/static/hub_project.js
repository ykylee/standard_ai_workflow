import {
  appState, route, adminLink,
  storedToken, storedProjects, storedAdminToken, api, el, when,
  DCR_NAME, statusLabel, PHASE_LABEL, OP_LABEL, viaLabel, chip, alertBox,
  render, setCrumbs, setWho, errorText, glossary, projectNav, reveal,
  tokenForm, accountPanel, registerForm, forgetButton, projectHead,
} from "./hub_core.js";
import { callsignSection } from "./hub_orch.js";

// --- 화면: 프로젝트 목록 -------------------------------------------------------------

async function viewProjects() {
  setCrumbs([{ text: "프로젝트" }]);
  const seen = new Map();
  let principal = null;
  const errors = [];
  const adminToken = storedAdminToken();
  if (adminToken) {
    const session = await api("session", { token: adminToken });
    if (session.status === 200 && session.data.principal.kind === "admin") principal = session.data.principal;
    else if (session.status === 401 || session.status === 403 || session.status === 200) {
      try { localStorage.removeItem(`hub:${appState.hubHost}:admin-token`); } catch (e) { /* 저장소 없음 */ }
    } else errors.push(`관리자 세션 확인: ${errorText(session)}`);
  }
  const projectList = await api("projects", { token: principal?.kind === "admin" ? adminToken : undefined });
  if (projectList.status === 200) { principal = principal || projectList.data.principal; projectList.data.projects.forEach((p) => seen.set(p.id, p)); }
  if (!appState.signedInAccount) for (const pid of storedProjects()) {
    const r = await api("projects", { token: storedToken(pid) });
    if (r.status === 200) r.data.projects.forEach((p) => seen.set(p.id, p));
    else errors.push(`${pid}: ${errorText(r)}`);
  }
  setWho(principal);
  adminLink.textContent = principal?.kind === "admin" ? "관리 화면" : "하네스 제보 관리";
  const cards = [...seen.values()].map((p) => el("a", { class: "card", href: `#/p/${encodeURIComponent(p.id)}` },
    el("h2", {}, p.display_name),
    el("div", { class: "mono muted" }, p.id),
    el("div", { class: "row" }, ...["in_progress", "blocked", "planned", "done"].map((s) => chip(`${statusLabel(s)} ${p.task_counts[s] || 0}`, s))),
    storedToken(p.id) ? el("div", { class: "muted" }, "이 브라우저에 콜사인 토큰 있음") : null));
  render(
    accountPanel(projectList.status === 200 && projectList.data.account ? projectList.data.account : null, () => route()),
    el("section", { class: "card" }, el("h1", {}, "프로젝트"),
      cards.length ? el("div", { class: "grid" }, cards)
        : el("p", { class: "muted" }, projectList.status === 401
          ? "로그인하지 않으면 프로젝트가 보이지 않아요 (허브 기본 설정). 허브 계정으로 로그인하거나 콜사인 토큰을 넣어 주세요."
          : "등록된 프로젝트가 없어요.")),
    el("section", { class: "card admin-entry" }, el("div", {}, el("h2", {}, "허브 전체 관리"),
      el("p", { class: "muted" }, "하네스 등록 제보를 검토하고 사람 담당자 명부와 계정 관리자 권한을 관리해요. 관리자 토큰이나 관리자 계정이 필요해요.")),
      el("a", { class: "admin-entry-button", href: "#/harnesses" }, principal?.kind === "admin" ? "하네스 제보 관리" : "관리자 로그인")),
    errors.length ? el("section", { class: "card" }, errors.map((e) => alertBox("bad", e))) : null,
    el("section", { class: "card" }, el("h2", {}, "이 브라우저에 콜사인 토큰 넣기"), tokenForm(() => route())));
}


// --- 화면: 프로젝트 · KPI · task 목록 --------------------------------------------------

const STATUSES = ["", "all", "blocked", "in_progress", "planned", "done"];

// 마일스톤 순서는 한 곳에서 — 진척 띠와 로드맵 화면이 같은 순서로 보인다 (재채점 P2, TASK-2026-11-26-claude-plex-030).
// 열린 것: 현재 → 진행 중(선언이나 파생) → 나머지, 같은 무리 안은 로드맵 순서 그대로. 끝난 것: 로드맵 순서.
const milestoneDone = (m) => m.derived_status === "done" && m.declared_status === "done";
function milestoneOrder(st) {
  const rank = (m) => m.id === st.current_milestone_id ? 0 : [m.declared_status, m.derived_status].includes("in_progress") ? 1 : 2;
  const ms = st.milestones || [];
  return { open: ms.filter((m) => !milestoneDone(m)).sort((a, b) => rank(a) - rank(b)), done: ms.filter(milestoneDone) };
}

async function viewProject(pid, status, query) {
  query = query || new URLSearchParams();
  const token = storedToken(pid);
  const pr = await api(`projects/${encodeURIComponent(pid)}`, { token });
  if (pr.status !== 200) {
    setCrumbs([{ text: "프로젝트", href: "#/" }, { text: pid }]);
    // 공유받은 링크로 처음 온 사람이 길을 잃지 않게 — 로그인이 먼저, 토큰은 접어 둔다.
    render(pr.status === 401 && !appState.signedInAccount ? accountPanel(null, () => route()) : null,
      el("section", { class: "card" }, alertBox(pr.status === 401 ? "info" : "bad",
        pr.status === 401 ? "이 프로젝트를 보려면 로그인해 주세요." : errorText(pr)),
      token ? forgetButton(pid, route) : null,
      el("details", { class: "account" }, el("summary", {}, "콜사인 토큰으로 열기"), tokenForm(() => route()))));
    return;
  }
  const { project, principal, summary } = pr.data;
  setWho(principal);
  // 기본 '지금'(막힘 + 진행 중)이 0건이면 빈 목록부터 보이지 않는다 — 다음 비지 않은 필터로 떨어지고 그렇게 했다고 알린다.
  // 분류 필터 · 열린 결정 목록을 고른 때는 사람이 고른 조건이므로 그대로 둔다.
  const FACETS = ["roadmap", "milestone", "wbs", "category_level_1", "category_level_2", "category_level_3"];
  let fellBack = "";
  {
    const c = project.task_counts || {};
    if (!status && query.get("decisions") !== "open" && !FACETS.some((k) => query.get(k))
        && !(c.blocked || 0) && !(c.in_progress || 0)) {
      fellBack = ["planned", "done"].find((s) => (c[s] || 0) > 0) || "";
      if (fellBack) status = fellBack;
    }
  }
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: project.display_name }]);
  const pageLimit = Number(query.get("limit") || 25);
  const pageOffset = Number(query.get("offset") || 0);
  const listQuery = new URLSearchParams({ limit: String(pageLimit), offset: String(pageOffset) });
  for (const key of FACETS) {
    if (query.get(key)) listQuery.set(key, query.get(key));
  }
  // 기본 탭 '지금' = 막힘 + 진행 중 (진척을 보러 온 사람이 먼저 봐야 할 task). '전체' 는 s/all.
  const decisionMode = query.get("decisions") === "open";
  const nowMode = !status && !decisionMode;
  if (status && status !== "all") listQuery.set("status", status);
  const nowQuery = (st) => { const q = new URLSearchParams(listQuery); q.set("status", st); q.set("limit", "100"); q.set("offset", "0"); return q; };
  const root = `projects/${encodeURIComponent(pid)}`;
  // 사람이 결정할 일은 화면마다 따로 있다 — 각 화면의 API 를 그대로 읽어 센다 (못 읽은 것은 '확인 못 함', 0 으로 세지 않는다).
  const [tr0, trBlocked, cr, conf, dcr, guide, rm] = await Promise.all([
    api(`${root}/tasks?${nowMode ? nowQuery("in_progress") : listQuery}`, { token }),
    nowMode ? api(`${root}/tasks?${nowQuery("blocked")}`, { token }) : Promise.resolve(null), api(`${root}/callsigns`, { token }),
    api(`${root}/confirmations`, { token }), api(`${root}/dcr`, { token }),
    api(`${root}/guide`, { token }), api(`${root}/roadmap`, { token })]);
  // '열린 결정 task' 타일 — 그 task 들만 (요약 API 가 ID 를 준다)
  let trDecisions = null;
  if (decisionMode) {
    const ids = (summary?.open_decision_task_ids || []).slice(0, 50);
    const got = await Promise.all(ids.map((id) => api(`${root}/tasks/${encodeURIComponent(id)}`, { token })));
    trDecisions = { status: 200, data: { tasks: got.filter((g) => g.status === 200).map((g) => g.data.task), total: ids.length, facets: {} } };
  }
  const tr = decisionMode ? trDecisions : nowMode && tr0.status === 200 && trBlocked && trBlocked.status === 200
    ? { status: 200, data: { ...tr0.data, tasks: [...trBlocked.data.tasks, ...tr0.data.tasks], total: (trBlocked.data.total || 0) + (tr0.data.total || 0) } }
    : nowMode && trBlocked && trBlocked.status !== 200 ? trBlocked : tr0;
  const base = `#/p/${encodeURIComponent(pid)}`;
  const sum = summary || {};
  const sc = sum.session_counts || {};
  const activeSessions = (sc.idle || 0) + (sc.working || 0) + (sc.waiting || 0);
  const unknownSessions = sum.unknown_sessions || 0;
  const orch = sum.orchestrator;
  const tc = project.task_counts || {};
  const totalTasks = Object.values(tc).reduce((a, b) => a + b, 0);

  const counted = (r, pick) => r.status === 200 ? pick(r.data) : null;
  // 두 묶음 — 승인하면 실행 · 확정되는 것(되돌리기 어렵다, 주황)과 답하거나 풀어야 진행되는 것(무채색). 급한 묶음이 먼저다.
  const groups = [
    { key: "approve", title: "승인할 것", hint: "승인하면 실행되거나 확정돼요", tile: "need", items: [
      ["확인 요청", counted(conf, (d) => (d.requests || []).length), `${base}/decide?focus=confirm`, "에이전트가 기다려요"],
      ["세션 승인", sum.pending_approvals || 0, `${base}/decide?focus=session`, "세션 띄우기 · 멈춤"],
      [DCR_NAME, counted(dcr, (d) => (d.dcrs || []).filter((x) => x.status === "open").length), `${base}/decide?focus=dcr`, "승인 · 거절"],
      ["지침 제안", counted(guide, (d) => (d.proposals || []).filter((x) => x.status === "open").length), `${base}/decide?focus=guide`, "새 판으로 올릴지"]] },
    { key: "review", title: "살펴볼 것", hint: "답하거나 풀어야 일이 진행돼요", tile: "look", items: [
      ["열린 결정 task", sum.open_decision_tasks || 0, (sum.open_decision_task_ids || []).length === 1
        ? `${base}/t/${encodeURIComponent(sum.open_decision_task_ids[0])}` : `${base}?decisions=open`, "그 task 에서 답해 주세요"],
      ["막힌 task", tc.blocked || 0, `${base}/s/blocked`, "풀 사람이 필요해요"]] },
  ];
  const decisions = groups.flatMap((g) => g.items);
  const unread = decisions.filter(([, n]) => n === null);
  const shown = groups.map((g) => ({ ...g, need: g.items.filter(([, n]) => n) })).filter((g) => g.need.length);
  const groupTotal = (g) => g.need.reduce((a, [, n]) => a + n, 0);
  const decideRow = el("section", { "aria-labelledby": "decide-h" },
    el("div", { class: "decide-head" }, el("h2", { id: "decide-h" }, "사람이 결정할 일"),
      el("span", { class: "muted" }, shown.length ? shown.map((g) => `${g.title} ${groupTotal(g)}건`).join(" · ") : "지금 없음",
        unread.length ? ` · 확인 못 함: ${unread.map(([l]) => l).join(", ")} (이 계정에 권한이 없어요)` : "",
        // 확인 요청 · 중계 승인을 알린 메시지도 섞여 있다 — 결정 수에 더하지 않는다 (같은 일을 두 번 세지 않는다).
        (sum.unacknowledged || 0) > 0 ? [" · ", el("a", { href: `${base}/orch` }, `읽지 않은 에이전트 메시지 ${sum.unacknowledged}건`)] : null)),
    shown.length
      ? el("div", { class: "decide-groups" + (shown.length === 1 ? " one" : "") }, shown.map((g) =>
        el("div", { class: "decide-group", "data-group": g.key, role: "group", "aria-labelledby": `dg-${g.key}` },
          el("h3", { id: `dg-${g.key}` }, g.title, el("span", { class: "muted" }, g.hint)),
          el("div", { class: `decide c-${g.need.length}` }, g.need.map(([label, n, href, what]) => {
            const on = decisionMode && label === "열린 결정 task";
            return el("a", { class: g.tile + (on ? " on" : ""), href, "data-decide": label, "aria-current": on ? "true" : null },
              el("span", { class: "n" }, String(n)), el("span", {}, label), el("span", { class: "what" }, what));
          })))))
      : el("div", { class: "decide-clear" }, "모든 결정이 처리됐어요. 새 요청이 오면 여기에 먼저 보여요."));

  const attention = [];
  if (fellBack) {
    attention.push(alertBox("info", `지금 막히거나 진행 중인 task 가 없어 '${statusLabel(fellBack)}' task 를 보여요 — `,
      el("a", { href: `${base}/s/all`, "data-fell-back": fellBack }, "전체 보기")));
  }
  if (orch && orch.halted) {
    attention.push(alertBox("bad", "오케스트레이션이 정지돼 있어요 — 에이전트에게 새 일을 나누지 않아요. ", el("a", { href: `${base}/orch` }, "오케스트레이션에서 풀기")));
  }
  if (unknownSessions > 0) {
    attention.push(alertBox("bad", `신호가 끊긴 세션 ${unknownSessions}개 — `, el("a", { href: `${base}/orch` }, "오케스트레이션에서 확인")));
  }
  if ((sum.ideas_unread || 0) > 0) {
    attention.push(alertBox("info", `아이디어에 새 회신 ${sum.ideas_unread}건 — `, el("a", { href: `${base}/ideas`, "data-ideas-unread": String(sum.ideas_unread) }, "아이디어 보기")));
  }

  const st = rm.status === 200 ? rm.data.roadmap_state : null;
  let progress;
  if (!st || !(st.milestones || []).length) {
    progress = el("section", { class: "card", "aria-labelledby": "rail-h" }, el("h2", { id: "rail-h" }, "진척"),
      el("p", { class: "muted" }, rm.status === 200 ? "로드맵이 아직 없어요 — 마일스톤을 등록하면 여기에 진척 띠가 생겨요. " : `로드맵을 읽지 못했어요 (${rm.status}). `,
        el("a", { href: `${base}/roadmap` }, "로드맵 화면")));
  } else {
    const isDone = milestoneDone;
    const { open: openMs, done: doneMs } = milestoneOrder(st);
    const ms = [...doneMs, ...openMs];  // 띠는 왼쪽 끝난 것 → 오른쪽 열린 것, 열린 것은 로드맵 화면과 같은 순서
    const cur = ms.find((m) => m.id === st.current_milestone_id) || openMs[0];
    const tenth = (p) => Math.max(0, Math.min(100, Math.round((p || 0) * 10) * 10));
    // 마일스톤이 많으면(운영 허브는 60개 넘게) 한 칸씩 그리면 띠가 화면 밖으로 넘친다 —
    // 끝난 것은 한 칸으로 접고, 열린 것은 지금 것을 포함해 RAIL_OPEN 개까지, 나머지는 '남은 N개' 한 칸.
    const RAIL_MAX = 7, RAIL_OPEN = 5;
    const seg = (m) => {
      const pct = isDone(m) ? 100 : tenth(m.progress);
      const label = `${cur && m.id === cur.id ? "현재 마일스톤 · " : ""}${m.id} ${m.title} — ${isDone(m) ? "끝남" : `세부 작업 ${m.done_leaves || 0}/${m.total_leaves || 0} 끝남`}`;
      return el("a", { role: "listitem", href: `${base}/roadmap`, title: label, "aria-label": label,
        class: `w-${Math.max(1, Math.min(8, m.total_leaves || 1))}${isDone(m) ? "" : " open"}${cur && m.id === cur.id ? " current" : ""}` },
        el("span", { class: "bar" }, el("span", { class: `fill pct-${pct}` })), el("span", { class: "lbl" }, m.title || m.id), el("span", { class: "lbl-id" }, m.id));
    };
    const bundle = (n, done, text, kind) => el("a", { role: "listitem", href: `${base}/roadmap`, title: text, "aria-label": text, "data-rail": kind,
      class: `w-${Math.max(1, Math.min(8, n))}${done ? "" : " open"} fold` },
      el("span", { class: "bar" }, el("span", { class: `fill pct-${done ? 100 : 0}` })), el("span", { class: "lbl" }, text), el("span", { class: "lbl-id" }, "\u00a0"));
    let segs;
    if (ms.length <= RAIL_MAX) segs = ms.map(seg);
    else {
      const shownOpen = openMs.slice(0, RAIL_OPEN);  // 현재가 맨 앞이라 늘 들어간다
      const rest = openMs.length - shownOpen.length;
      segs = [doneMs.length ? bundle(doneMs.length, true, `끝난 마일스톤 ${doneMs.length}개`, "done") : null,
        ...shownOpen.map(seg), rest > 0 ? bundle(rest, false, `남은 마일스톤 ${rest}개`, "rest") : null].filter(Boolean);
    }
    const rail = el("div", { class: "rail", role: "list", "aria-label": "마일스톤 진척" }, segs);
    const doneCount = ms.filter(isDone).length;
    progress = el("section", { class: "card", "aria-labelledby": "rail-h" },
      el("div", { class: "decide-head" }, el("h2", { id: "rail-h" }, "진척"), el("a", { href: `${base}/roadmap` }, "로드맵 전체")),
      el("div", { class: "rail-wrap" }, rail,
        el("div", { class: "rail-legend" },
          cur ? el("span", {}, "지금 ", el("b", {}, `${cur.id} ${cur.title}`), ` · 세부 작업 ${cur.done_leaves || 0}/${cur.total_leaves || 0} 끝남`) : el("span", {}, "모든 마일스톤이 끝났어요"),
          el("span", {}, `마일스톤 ${ms.length}개 중 ${doneCount}개 끝남`),
          el("span", {}, `task 진행 중 ${tc.in_progress || 0} · 막힘 ${tc.blocked || 0} · 끝남 ${tc.done || 0} / 전체 ${totalTasks}`))));
  }

  const statusFilters = el("nav", { class: "filters", "aria-label": "상태로 거르기" }, STATUSES.map((s) => {
    const next = new URLSearchParams(query);
    next.set("limit", String(pageLimit)); next.set("offset", "0");
    next.delete("status"); next.delete("decisions");
    const suffix = next.toString() ? `?${next}` : "";
    const on = !decisionMode && s === (status || "");
    return el("a", { href: `${s ? `${base}/s/${encodeURIComponent(s)}` : base}${suffix}`, class: on ? "on" : "",
      "aria-current": on && !decisionMode ? "true" : null }, s === "" ? `지금 (막힘 · 진행 중 ${(tc.blocked || 0) + (tc.in_progress || 0)})` : s === "all" ? `전체 ${totalTasks}` : `${statusLabel(s)} ${tc[s] || 0}`);
  }));
  const category = (t) => t.fields?.category ? [t.fields.category.level_1, t.fields.category.level_2, t.fields.category.level_3].filter(Boolean).join(" / ") : "";
  // 아무 task 도 '지금 하는 일' 을 적지 않았으면 빈 열을 그리지 않는다
  const hasDoing = tr.status === 200 && tr.data.tasks.some((t) => t.progress_note);
  const rows = tr.status === 200 ? tr.data.tasks.map((t) => el("tr", {},
    el("td", { class: "t-title" }, el("a", { class: "exact", href: `${base}/t/${encodeURIComponent(t.id)}` }, reveal(t.title || t.id)),
      el("span", { class: "t-id" }, t.id), category(t) ? el("span", { class: "t-cat exact" }, reveal(category(t))) : null),
    el("td", { class: "t-status" }, chip(t.status)),
    el("td", { class: "t-more", "data-label": "맡은 이" }, t.assignee || "—"),
    hasDoing ? el("td", { class: "t-more" }, t.progress_note ? el("div", { class: "clamp-2 exact", title: t.progress_note }, reveal(t.progress_note)) : "") : null,
    el("td", { class: "t-more nowrap" }, when(t.updated_at)))) : [];
  const facets = tr.data?.facets || {};
  const filterOptions = (key, label, values) => el("label", {}, label,
    el("select", { name: key, "aria-label": label },
      el("option", { value: "" }, "전체"),
      (values || []).map((value) => el("option", { value, selected: query.get(key) === value },
        key === "roadmap" ? (value === "linked" ? "연결됨" : "미지정") : value))));
  const listFilters = el("details", { class: "facets", "data-keep": "facets", open: FACETS.some((k) => query.get(k)) },
    el("summary", {}, "분류로 거르기"),
    el("form", { class: "task-filters", onsubmit: (ev) => {
      ev.preventDefault();
      const next = new URLSearchParams();
      for (const key of FACETS) {
        const value = ev.currentTarget.elements.namedItem(key)?.value || "";
        if (value) next.set(key, value);
      }
      next.set("limit", String(pageLimit));
      next.set("view", query.get("view") || "table");
      location.hash = `${base}${status ? `/s/${encodeURIComponent(status)}` : ""}?${next}`;
    } },
      filterOptions("roadmap", "로드맵 연결", ["linked", "unlinked"]),
      filterOptions("milestone", "마일스톤", facets.milestones),
      filterOptions("wbs", "WBS", facets.wbs),
      filterOptions("category_level_1", "분류 1", facets.category_level_1),
      filterOptions("category_level_2", "분류 2", facets.category_level_2),
      filterOptions("category_level_3", "분류 3", facets.category_level_3),
      el("button", { type: "submit" }, "분류 적용")));
  const viewMode = query.get("view") === "card" ? "card" : "table";
  const pageQuery = (offset, view = viewMode) => {
    const next = new URLSearchParams(query);
    next.set("limit", String(pageLimit)); next.set("offset", String(offset)); next.set("view", view);
    if (status) next.set("status", status); else next.delete("status");
    return `${base}${status ? `/s/${encodeURIComponent(status)}` : ""}?${next}`;
  };
  const total = tr.data?.total || 0;
  const page = Math.floor(pageOffset / pageLimit) + 1;
  const pageCount = Math.max(1, Math.ceil(total / pageLimit));
  const cards = tr.status === 200 ? tr.data.tasks.map((t) => el("a", { class: "card task-card", href: `${base}/t/${encodeURIComponent(t.id)}` },
    el("div", { class: "row" }, chip(t.status), chip(t.priority, "planned"), el("span", { class: "mono muted" }, t.id)),
    el("h3", { class: "exact" }, reveal(t.title)),
    el("p", { class: "muted" }, t.wbs || "로드맵 미지정", " · ", category(t) ? el("span", { class: "exact" }, reveal(category(t))) : "분류 없음"),
    t.progress_note ? el("p", { class: "exact" }, reveal(t.progress_note)) : null,
    el("div", { class: "muted" }, `맡은 이 ${t.assignee || "—"} · `, when(t.updated_at)))) : [];
  const listView = viewMode === "card"
    ? cards.length ? el("div", { class: "grid task-cards" }, cards) : el("p", { class: "muted" }, nowMode ? "지금 막히거나 진행 중인 task 가 없어요 — '전체' 탭에서 모두 볼 수 있어요." : "조건에 맞는 task 가 없어요.")
    : rows.length ? el("div", { class: "table-wrap" }, el("table", { class: "tasks stack" },
        el("colgroup", {}, ["c-title", "c-status", "c-who", hasDoing ? "c-doing" : null, "c-when"].filter(Boolean).map((c) => el("col", { class: c }))),
        el("thead", {}, el("tr", {}, ["task", "상태", "맡은 이", hasDoing ? "지금 하는 일" : null, "고친 때"].filter(Boolean).map((h) => el("th", { scope: "col" }, h)))),
        el("tbody", {}, rows))) : el("p", { class: "muted" }, nowMode ? "지금 막히거나 진행 중인 task 가 없어요 — '전체' 탭에서 모두 볼 수 있어요." : "조건에 맞는 task 가 없어요.");
  const pagination = nowMode || decisionMode ? null : tr.status === 200 ? el("div", { class: "row pagination" },
    el("span", { class: "muted" }, `${total}개 · ${page}/${pageCount}페이지`),
    el("a", { class: page <= 1 ? "disabled" : "", "aria-disabled": page <= 1 ? "true" : null, href: pageQuery(Math.max(0, pageOffset - pageLimit)) }, "이전"),
    el("a", { class: page >= pageCount ? "disabled" : "", "aria-disabled": page >= pageCount ? "true" : null, href: pageQuery(Math.min((pageCount - 1) * pageLimit, pageOffset + pageLimit)) }, "다음")) : null;
  const who = principal.auth_mode === "account"
    ? el("details", { class: "account", "data-keep": "account" }, el("summary", {}, "내 계정 · 프로젝트 참여 · 콜사인 연결"), accountPanel(principal.account, route))
    : principal.kind === "callsign"
    ? el("div", { class: "row" }, forgetButton(pid, route))
    : el("details", { class: "account", "data-keep": "account", open: true }, el("summary", {}, "이 브라우저의 콜사인"), registerForm(pid, route), tokenForm(() => route()));
  render(
    el("section", { class: "card project-head" },
      // 제목 바로 아래 탭 — 다른 탭 화면과 탭 막대 자리가 같아야 옮길 때 화면이 흔들리지 않는다. 프로젝트 정보 줄은 탭 아래로.
      el("h1", {}, project.display_name),
      projectNav(pid, "tasks"),
      el("div", { class: "meta" }, el("span", { class: "mono" }, project.id), el("span", {}, `소유자 ${project.owner_callsign}`)),
      glossary(),
      who),
    ...attention,
    decideRow,
    progress,
    el("section", { class: "card", "aria-labelledby": "tasks-h" },
      el("div", { class: "decide-head" }, el("h2", { id: "tasks-h" }, decisionMode ? "답이 필요한 결정이 있는 task" : "task",
        decisionMode ? el("a", { class: "clear-filter", href: base }, "필터 해제") : null),
        el("div", { class: "row view-switch" }, el("span", { class: "muted" }, "보기"),
          el("a", { class: viewMode === "table" ? "on" : "", href: pageQuery(pageOffset, "table") }, "표"),
          el("a", { class: viewMode === "card" ? "on" : "", href: pageQuery(pageOffset, "card") }, "카드"))),
      el("div", { class: "task-tools" }, statusFilters), listFilters,
      tr.status !== 200 ? alertBox("bad", errorText(tr))
        : listView, pagination),
    callsignSection(pid, principal, cr));
}


// --- 화면: 로드맵 (M-053 WBS-53.1) -----------------------------------------------------

function renderWbsNode(base, node, titles, milestoneId) {
  titles = titles || new Map();
  const linked = node.linked_task_ids || [];
  const taskList = (ids) => el("ul", { class: "wbs-tasks" }, ids.map((tid) => {
    const t = titles.get(tid);
    return el("li", {}, t ? chip(t.status) : null, " ", el("a", { class: "exact", href: `${base}/t/${encodeURIComponent(tid)}`, title: tid }, t ? reveal(t.title) : tid));
  }));
  // 완료 task 링크는 운영 마일스톤에서 수십 개가 펼쳐진다 — 완료한 것만 접고 열린 것은 그대로 보인다.
  const isDone = (tid) => (titles.get(tid) || {}).status === "done";
  const openIds = linked.filter((tid) => !isDone(tid));
  const doneIds = linked.filter(isDone);
  const keep = milestoneId ? `wbs-done-${milestoneId}-${node.id}` : `wbs-done-${node.id}`;
  return el("li", { class: "wbs-node" },
    el("div", { class: "row" }, chip(node.derived_status), el("span", {}, node.title), el("span", { class: "mono muted" }, node.id),
      node.total_leaves ? el("span", { class: "muted" }, `${node.done_leaves}/${node.total_leaves} 끝남`) : null),
    openIds.length ? taskList(openIds) : null,
    doneIds.length
      ? el("details", { class: "wbs-done", "data-keep": keep },
        el("summary", {}, `완료한 task (${doneIds.length})`), taskList(doneIds))
      : null,
    node.children && node.children.length
      ? el("ul", { class: "wbs-list" }, node.children.map((ch) => renderWbsNode(base, ch, titles, milestoneId))) : null);
}

// 로드맵 경고 코드 → 쉬운 말 (원래 코드는 줄의 title 에)
const ISSUE_HELP = {
  wbs_milestone_number_mismatch: "WBS 번호의 앞자리가 속한 마일스톤 번호와 달라요",
  duplicate_wbs_id: "같은 WBS 번호가 두 번 나와요", wbs_id_format: "WBS 번호 형식이 틀렸어요", wbs_node_invalid: "WBS 항목을 읽지 못했어요",
  milestone_parse_error: "마일스톤 문서 머리말을 읽지 못했어요", milestone_filename_format: "마일스톤 파일 이름 형식이 틀렸어요",
  duplicate_milestone_id: "같은 마일스톤 번호가 두 번 나와요", index_id_mismatch: "문서 안 번호와 파일 이름의 번호가 달라요",
  index_missing_file: "목록에 있는 마일스톤의 문서가 없어요", index_entry_missing_for_file: "마일스톤 문서가 목록에 빠져 있어요",
  index_status_mismatch: "목록의 상태와 문서의 상태가 달라요", index_status_vocab: "목록에 모르는 상태 낱말이 있어요",
  index_entry_without_path: "목록 항목에 문서 경로가 없어요", order_mismatch: "목록 순서와 문서의 순서 값이 달라요",
  declared_derived_mismatch: "적힌 상태와 task 로 계산한 상태가 달라요", deliverable_missing: "선언한 산출물이 없어요",
  goal_source_missing: "목표 문서가 없어요", exempt_without_reason: "로드맵 밖 task 에 사유가 없어요",
};

// 로드맵에 묶인 task 의 제목 · 상태 — 목록 API 를 100건씩 읽는다 (ID 만 보이면 무엇인지 다시 찾아야 한다).
async function linkedTaskTitles(pid, token) {
  const out = new Map();
  for (let offset = 0; offset < 1000; offset += 100) {
    const r = await api(`projects/${encodeURIComponent(pid)}/tasks?roadmap=linked&limit=100&offset=${offset}`, { token });
    if (r.status !== 200) break;
    for (const t of r.data.tasks) out.set(t.id, t);
    if (offset + 100 >= (r.data.total || 0)) break;
  }
  return out;
}

async function viewRoadmap(pid) {
  const { token, base, pr } = await projectHead(pid, "로드맵");
  if (pr.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(pr)))); return; }
  const r = await api(`projects/${encodeURIComponent(pid)}/roadmap`, { token });
  if (r.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r)))); return; }
  const st = r.data.roadmap_state;
  if (!st) {
    render(el("section", { class: "card" }, el("h1", {}, "로드맵"), projectNav(pid, "roadmap"),
      el("p", { class: "muted" }, r.data.reason || "로드맵이 없어요.")));
    return;
  }
  const titles = await linkedTaskTitles(pid, token);
  // 상태는 하나로 보인다 — 로드맵에 적힌 상태(선언)와 task 로 계산한 상태(파생)가 다르면 그때만 알린다.
  const card = (m) => el("section", { class: "card" },
    el("div", { class: "row" }, chip(m.derived_status), m.id === st.current_milestone_id ? chip("현재 마일스톤", "in_progress") : null,
      el("span", { class: "mono muted" }, m.id), el("span", { class: "muted", title: m.sdlc_phase }, PHASE_LABEL[m.sdlc_phase] || m.sdlc_phase)),
    el("h2", {}, m.title),
    m.declared_status !== m.derived_status ? alertBox("warn", `로드맵 문서에는 '${statusLabel(m.declared_status)}' 로 적혀 있지만 task 로 계산하면 '${statusLabel(m.derived_status)}' 상태예요 — 로드맵 문서나 task 상태를 맞춰 주세요.`) : null,
    el("div", { class: "meter" },
      el("div", { class: "muted" }, `세부 작업 ${m.done_leaves} / ${m.total_leaves} 끝남 (${Math.round((m.progress || 0) * 100)}%)`),
      el("progress", { value: m.progress || 0, max: 1, "aria-label": `${m.id} 진척` })),
    m.wbs && m.wbs.length ? el("ul", { class: "wbs-list" }, m.wbs.map((w) => renderWbsNode(base, w, titles, m.id))) : null);
  const order = milestoneOrder(st);
  const open = order.open;
  const done = order.done.reverse();  // 완료 접기 안은 최근 것부터
  render(
    el("section", { class: "card" }, el("h1", {}, "로드맵"), projectNav(pid, "roadmap"), glossary(),
      el("div", { class: "row muted" }, `마일스톤 ${st.milestones.length}개 (열림 ${open.length} · 완료 ${done.length})`,
        st.current_milestone_id ? ` · 현재 ${st.current_milestone_id}` : "",
        st.exempt_tasks ? ` · 로드맵 밖(면제) task ${st.exempt_tasks.length}건` : "")),
    st.issues && st.issues.length ? el("section", { class: "card" }, el("h2", {}, `로드맵 경고 (${st.issues.length})`),
      el("p", { class: "muted" }, "로드맵 문서끼리 맞지 않는 곳이에요. 화면은 그대로 보이지만 진척 계산이 틀릴 수 있어요 — 로드맵 문서를 고쳐 주세요."),
      el("ul", {}, st.issues.map((i) => el("li", { title: i.code }, ISSUE_HELP[i.code] ? [el("strong", {}, ISSUE_HELP[i.code]), " — ", i.detail] : i.detail || i.code)))) : null,
    open.map(card),
    done.length ? el("details", { class: "card", "data-keep": "rm-done" }, el("summary", {}, `완료한 마일스톤 (${done.length})`), done.map(card)) : null);
}


const pageHref = (base, path) => `${base}/wp/${encodeURIComponent(path)}`;

async function viewWiki(pid, query) {
  const { token, base } = await projectHead(pid, "지식");
  const q = (query || "").trim();
  const r = await api(`projects/${encodeURIComponent(pid)}/wiki${q ? `?q=${encodeURIComponent(q)}` : ""}`, { token });
  const input = el("input", { type: "search", placeholder: "검색어 (모두 들어간 문서를 찾아요)", "aria-label": "위키 검색" });
  input.value = q;
  const search = el("form", { class: "row", role: "search", onsubmit: (ev) => {
    ev.preventDefault();
    appState.dirty = false;
    location.hash = input.value.trim() ? `${base}/w/q/${encodeURIComponent(input.value.trim())}` : `${base}/w`;
  } }, input, el("button", { type: "submit" }, "검색"), q ? el("a", { href: `${base}/w` }, "전체 목록") : null);
  let body;
  if (r.status !== 200) body = alertBox("bad", errorText(r));
  else if (q) body = r.data.hits.length ? el("ul", { class: "hits" }, r.data.hits.map((h) => el("li", {},
    el("a", { href: h.kind === "wiki" ? pageHref(base, h.path) : `${base}/k/${encodeURIComponent(h.ref)}` }, h.title), " ", el("span", { class: "mono muted" }, h.path || h.canonical_ref || ""),
    h.snippet || h.excerpt ? el("div", { class: "muted" }, h.snippet || h.excerpt) : null))) : el("p", { class: "muted" }, "맞는 문서가 없어요.");
  else body = el("div", {},
    el("div", { class: "row" }, (r.data.generated || []).map((g) => el("a", { href: pageHref(base, g) }, g)), el("span", { class: "muted" }, "(자동 생성)")),
    r.data.pages.length ? el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, el("tr", {}, ["페이지", "경로", "판", "고친 이", "고친 때"].map((h) => el("th", {}, h)))),
      el("tbody", {}, r.data.pages.map((pg) => el("tr", {}, el("td", {}, el("a", { href: pageHref(base, pg.path) }, pg.title)),
        el("td", { class: "mono muted" }, pg.path), el("td", { class: "mono" }, `v${pg.version}`), el("td", {}, pg.updated_by || "—"),
        el("td", { class: "muted nowrap" }, when(pg.updated_at)))))))
      : el("p", { class: "muted" }, "위키 페이지가 없어요."));
  render(el("section", { class: "card" }, el("h1", {}, "프로젝트 지식"), projectNav(pid, "wiki"), search,
    r.status === 200 && q ? el("p", { class: "muted" }, `${r.data.total}건`) : null, body));
}

async function viewKnowledge(pid, ref) {
  const { token } = await projectHead(pid, "문서");
  const r = await api(`projects/${encodeURIComponent(pid)}/knowledge/ref?ref=${encodeURIComponent(ref)}`, { token });
  let body = "";
  if (r.status === 200) {
    body = typeof r.data.body === "string" ? r.data.body
      : r.data.proposal_md ? `## Context\n\n${r.data.rationale || ""}\n\n## Proposal\n\n${r.data.proposal_md}`
        : JSON.stringify(r.data.body ?? r.data, null, 2);
  }
  render(el("section", { class: "card" }, el("h1", {}, r.status === 200 ? r.data.title || r.data.path || r.data.id : "문서"), projectNav(pid, "wiki"),
    r.status === 200 ? el("div", {}, el("p", { class: "muted mono" }, `${r.data.authority || "hub"} · ${r.data.ref} · ${r.data.status || `v${r.data.revision}`}`),
      el("pre", { class: "wiki" }, body)) : alertBox("bad", errorText(r))));
}


function wikiLinks(path, text) {
  const dir = path.includes("/") ? path.slice(0, path.lastIndexOf("/") + 1) : "";
  const out = new Map();
  for (const m of text.matchAll(/\[([^\]]*)\]\(([^)\s]+?\.md)(#[^)]*)?\)/g)) {
    const href = m[2];
    if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith("/")) continue;
    const parts = [];
    for (const seg of (dir + href).split("/")) {
      if (seg === "..") { if (!parts.length) { parts.length = 0; parts.push(null); break; } parts.pop(); }
      else if (seg && seg !== ".") parts.push(seg);
    }
    if (parts.includes(null)) continue;
    out.set(parts.join("/"), m[1] || parts.join("/"));
  }
  for (const m of text.matchAll(/\[\[([^\]|#]+?)(?:[|#][^\]]*)?\]\]/g)) {
    const target = m[1].trim().replace(/\.md$/, "") + ".md";
    if (!target.startsWith("/") && !target.split("/").includes("..") && !out.has(target)) out.set(target, m[1].trim());
  }
  return [...out.entries()];
}

async function viewWikiPage(pid, path) {
  const { token, base } = await projectHead(pid, path);
  const r = await api(`projects/${encodeURIComponent(pid)}/wiki/page?path=${encodeURIComponent(path)}`, { token });
  if (r.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r)), el("a", { href: `${base}/w` }, "위키 목록"))); return; }
  const pg = r.data;
  const links = wikiLinks(path, pg.body);
  render(el("section", { class: "card" },
    el("div", { class: "row" }, el("h1", { class: "mono" }, pg.path), pg.generated ? chip("자동 생성", "planned") : chip(`${pg.version}판`, "planned")),
    pg.generated ? null : el("div", { class: "row muted" }, `${pg.updated_by || "—"} · `, when(pg.updated_at),
      pg.source && pg.source.sha ? el("span", { class: "mono" }, ` · 출처 ${pg.source.repo_key || ""}@${pg.source.sha.slice(0, 12)}`) : null),
    el("pre", { class: "wiki" }, pg.body),
    links.length ? el("div", {}, el("h2", {}, "이 페이지가 가리키는 위키 페이지"),
      el("ul", {}, links.map(([target, label]) => el("li", {}, el("a", { href: pageHref(base, target) }, label), " ",
        el("span", { class: "mono muted" }, target))))) : null,
    el("a", { href: `${base}/w` }, "← 위키 목록")));
}

// --- 화면: task 상세 · 주장 트리 · 라디오 결정 UX (M-053 WBS-53.1) --------------------------

function decisionState(d, open) {
  if (open) return chip("열림", "open");
  return chip(d.state, d.appState.startsWith("answered") || d.appState.startsWith("changed") ? "answered" : "planned");
}

function renderPlanSection(pid, tid, plan, principal, planMd, onDone) {
  const openIds = new Set(plan.open_decisions);
  const interactive = openIds.size > 0 && !plan.has_errors && principal.can_answer;
  const inputs = {};

  function decisionBlock(d) {
    const isOpen = openIds.has(d.id);
    if (interactive && isOpen) {
      const openedBox = el("input", { type: "checkbox", "aria-label": `${d.id} 열어 보고 확인함` });
      const radios = d.options.map(([v, label]) => {
        const inp = el("input", {
          // 미리 고르지 않는다 — 사람이 고르거나 '기본값으로 답한다' 를 체크해야 답이 된다 (보지 않은 결정에 답이 나가지 않게).
          type: "radio", name: `dec_${d.id}`, value: v,
          onchange: () => { openedBox.checked = true; appState.dirty = true; },
        });
        return el("label", { class: "option" }, inp, el("span", { class: "opt-value exact" }, reveal(v)),
          el("span", { class: "exact" }, reveal(label)), v === d.default ? chip("기본값", "planned") : null);
      });
      inputs[d.id] = { radios, openedBox, defaultVal: d.default };
      const det = el("details", { class: "decision open", "data-decision": d.id, open: true },
        el("summary", {}, el("span", { class: "row" }, el("strong", {}, `${d.id} [${d.claim_id}]`), decisionState(d, true), el("span", { class: "exact" }, reveal(d.question)))),
        el("div", { class: "claim-body" },
          el("div", { class: "options" }, radios),
          el("label", { class: "muted exact" }, openedBox, "선택지를 확인했어요 — 고르지 않으면 기본값(", reveal(d.default), ")으로 답해요")));
      openedBox.addEventListener("change", () => { appState.dirty = true; });
      return det;
    }
    return el("div", { class: "decision" + (isOpen ? " open" : "") },
      el("div", { class: "row" }, el("strong", {}, `${d.id} [${d.claim_id}]`), decisionState(d, isOpen)),
      el("div", { class: "exact" }, reveal(d.question)),
      el("div", { class: "muted exact" }, reveal(`기본값 ${d.default} · 선택지 ${d.options.map((o) => `${o[0]} (${o[1]})`).join(" · ")}`)));
  }

  const byClaim = new Map();
  const orphanDecisions = [];
  const claimIds = new Set(plan.claims.map((c) => c.id));
  for (const d of plan.decisions) {
    if (claimIds.has(d.claim_id)) {
      if (!byClaim.has(d.claim_id)) byClaim.set(d.claim_id, []);
      byClaim.get(d.claim_id).push(d);
    } else {
      orphanDecisions.push(d);
    }
  }

  const treeNodes = plan.claims.map((c) => {
    const ds = byClaim.get(c.id) || [];
    return el("details", { class: "claim", open: true },
      el("summary", {}, `${c.id} — `, el("span", { class: "exact" }, reveal(c.text))),
      ds.length ? el("div", { class: "claim-body" }, ds.map(decisionBlock))
        : el("div", { class: "claim-body muted" }, "이 주장에 연결된 결정 없음"));
  });
  if (orphanDecisions.length) {
    treeNodes.push(el("details", { class: "claim", open: true },
      el("summary", {}, "연결된 주장이 없는 결정"),
      el("div", { class: "claim-body" }, orphanDecisions.map(decisionBlock))));
  }

  let statusNotice;
  if (!openIds.size) statusNotice = el("p", { class: "muted" }, "열린 결정이 없어요.");
  else if (plan.has_errors) statusNotice = alertBox("warn", "계획에 오류가 있어 지금은 답할 수 없어요 — 작업 중인 에이전트가 계획을 고치면 답할 수 있어요.");
  else if (!principal.can_answer) statusNotice = alertBox("warn", principal.kind === "callsign"
    ? "결정에는 승인된 사람 콜사인만 답할 수 있어요 — 이 콜사인은 아니에요."
    : "결정에 답하려면 허브 계정으로 로그인하거나, 이 프로젝트의 승인된 사람 콜사인 토큰을 이 브라우저에 넣어 주세요.");

  const treeEl = treeNodes.length ? el("div", { class: "tree" }, treeNodes) : null;
  const planRaw = el("details", {}, el("summary", {}, "계획 원문"), el("pre", { class: "wrap exact" }, reveal(planMd || "(없음)")));

  if (!interactive) {
    return el("section", { class: "card" },
      el("h2", {}, "계획 · 결정"),
      plan.lint.filter((i) => i.severity === "error").map((i) => alertBox("bad", `${i.rule} ${i.ref} ${i.message}`)),
      treeEl,
      el("p", { class: "muted" }, `반영된 응답 ${plan.responses}건 · 계획 지문 `, el("span", { class: "mono" }, plan.digest.slice(0, 12))),
      statusNotice, planRaw);
  }

  const comment = el("textarea", { rows: "2" });
  const msg = el("div");
  const button = el("button", { type: "submit" }, "응답 보내기");
  return el("section", { class: "card" },
    el("h2", {}, "계획 · 결정"),
    plan.lint.filter((i) => i.severity === "error").map((i) => alertBox("bad", `${i.rule} ${i.ref} ${i.message}`)),
    el("form", { onsubmit: async (ev) => {
      ev.preventDefault();
      button.disabled = true;
      const values = {}, opened = {};
      const untouched = Object.entries(inputs).filter(([, inp]) => !inp.radios.some((r) => r.checked) && !inp.openedBox.checked).map(([id]) => id);
      if (untouched.length) {
        button.disabled = false;
        appState.dirty = true;
        msg.replaceChildren(alertBox("bad", `아직 답하지 않은 결정이 있어요: ${untouched.join(", ")} — 선택지를 고르거나 '선택지를 확인했어요' 를 체크해요.`));
        return;
      }
      for (const [id, inp] of Object.entries(inputs)) {
        const picked = inp.radios.find((r) => r.checked);
        values[id] = picked ? picked.value : inp.defaultVal;
        opened[id] = inp.openedBox.checked;
      }
      const r = await api(`projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}/responses`, {
        method: "POST", token: storedToken(pid),
        body: { plan_digest: plan.digest, values, opened, comments: comment.value.trim() ? { "-": comment.value } : {} } });
      button.disabled = false;
      if (r.status !== 200) { msg.replaceChildren(alertBox("bad", errorText(r))); return; }
      appState.dirty = false;
      onDone(r.data.duplicate ? "같은 응답이 이미 있어요 — 한 번만 반영돼요." : "응답을 반영했어요.");
    } },
      treeEl,
      el("p", { class: "muted" }, `반영된 응답 ${plan.responses}건 · 계획 지문 `, el("span", { class: "mono" }, plan.digest.slice(0, 12))),
      el("label", { class: "field wide" }, "계획 전체 주석 (선택)", comment),
      el("div", { class: "submitbar" }, el("span", { class: "muted" }, "응답자 ", principal.callsign || "—"), button),
      msg),
    planRaw);
}

function eventRows(events, withTarget) {
  return events.slice().reverse().map((e) => el("tr", {},
    el("td", { class: "t-title" }, el("span", { title: e.op }, OP_LABEL[e.op] ? `${OP_LABEL[e.op]} (${e.op})` : e.op), withTarget ? el("span", { class: "t-id" }, `${e.target_kind} ${e.target_id}`) : null),
    el("td", { class: "t-status nowrap muted" }, when(e.at)),
    el("td", { class: "t-more", "data-label": "누가" }, e.callsign || "—"),
    el("td", { class: "t-more muted", "data-label": `#${e.seq} ·`, title: e.via }, viaLabel(e.via)),
    el("td", { class: "t-more" }, (e.before !== null || e.after !== null)
      ? el("details", {}, el("summary", {}, "바뀐 값"), el("pre", { class: "wrap exact" }, reveal(JSON.stringify({ before: e.before, after: e.after }, null, 1))))
      : "")));
}
const eventHead = (withTarget) => el("thead", {}, el("tr", {},
  [withTarget ? "무엇 · 대상" : "무엇", "시각", "누가", "어디서", ""].map((h) => el("th", { scope: "col" }, h))));

async function viewTask(pid, tid, flash) {
  const token = storedToken(pid);
  const [pr, r] = await Promise.all([
    api(`projects/${encodeURIComponent(pid)}`, { token }),
    api(`projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(tid)}`, { token })]);
  const base = `#/p/${encodeURIComponent(pid)}`;
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: pr.status === 200 ? pr.data.project.display_name : pid, href: base }, { text: tid }]);
  if (r.status !== 200 || pr.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r.status !== 200 ? r : pr)))); return; }
  const principal = pr.data.principal;
  setWho(principal);
  const { task, plan, events } = r.data;
  const f = task.fields || {};
  const list = (xs) => (xs && xs.length ? el("ul", {}, xs.map((x) => el("li", {}, el("span", { class: "exact" }, reveal(typeof x === "string" ? x : JSON.stringify(x)))))) : el("span", { class: "muted" }, "—"));
  render(
    flash ? alertBox("ok", flash) : null,
    el("section", { class: "card" },
      el("h1", { class: "exact" }, reveal(task.title)),
      projectNav(pid, "tasks"),
      el("div", { class: "row" }, chip(task.status), chip(task.priority, "planned"), el("span", { class: "muted" }, `맡은 이 ${task.assignee || "—"}`),
        task.wbs ? el("span", { class: "mono muted" }, task.wbs) : null, el("span", { class: "mono muted" }, `${task.id} · v${task.version}`)),
      task.progress_note ? el("p", {}, el("strong", {}, "지금 하는 일 "), el("span", { class: "exact" }, reveal(task.progress_note)), task.progress_at ? el("span", { class: "muted" }, " · ", when(task.progress_at)) : null) : null,
      task.description ? el("p", { class: "exact" }, reveal(task.description)) : null,
      f.category ? el("p", { class: "muted" }, "분류 ", el("span", { class: "exact" }, reveal([f.category.level_1, f.category.level_2, f.category.level_3].join(" / ")))) : null,
      f.tests?.length ? el("div", {}, el("h2", {}, "테스트 · 최근 실행"), el("ul", {}, f.tests.map((test) => {
        const run = test.runs?.at(-1);
        return el("li", {}, el("span", { class: "exact" }, reveal(test.name)), test.required ? " (필수)" : " (선택)", `: ${run?.status || "미실행"}`, run?.summary ? [" — ", el("span", { class: "exact" }, reveal(run.summary))] : "");
      }))) : null,
      el("h2", {}, "완료 기준"), list(f.done_criteria),
      f.result ? el("div", {}, el("h2", {}, "결과"), el("p", { class: "exact" }, reveal(f.result))) : null,
      f.validation_result ? el("div", {}, el("h2", {}, "검증 결과"), el("p", { class: "exact" }, reveal(f.validation_result))) : null,
      task.commits && task.commits.length ? el("div", {}, el("h2", {}, "커밋"), list(task.commits.map((c) => `${c.sha} ${c.branch || ""} (${c.added_by})`))) : null),
    renderPlanSection(pid, tid, plan, principal, task.plan_md, (m) => viewTask(pid, tid, m)),
    el("section", { class: "card" }, el("h2", {}, "이력"),
      events.length ? el("div", { class: "table-wrap" }, el("table", { class: "stack events" }, eventHead(false), el("tbody", {}, eventRows(events, false))))
        : el("p", { class: "muted" }, "없음")));
}

// --- 화면: 프로젝트 이력 ----------------------------------------------------------

let eventsShown = 50;
async function viewEvents(pid) {
  const token = storedToken(pid);
  const [pr, r] = await Promise.all([
    api(`projects/${encodeURIComponent(pid)}`, { token }),
    api(`projects/${encodeURIComponent(pid)}/events?limit=500`, { token })]);
  const base = `#/p/${encodeURIComponent(pid)}`;
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: pr.status === 200 ? pr.data.project.display_name : pid, href: base }, { text: "이력" }]);
  if (r.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r)))); return; }
  setWho(pr.status === 200 ? pr.data.principal : null);
  // 최근 것부터 50건씩 — 한 화면에 수백 줄을 쌓지 않는다.
  const all = r.data.events;
  const shown = all.slice(Math.max(0, all.length - eventsShown));
  const more = all.length - shown.length;
  render(el("section", { class: "card" }, el("h1", {}, "이력"), projectNav(pid, "events"),
    el("p", { class: "muted" }, `최근 ${shown.length}건 / 불러온 ${all.length}건 — 최신이 위`),
    el("div", { class: "table-wrap" }, el("table", { class: "stack events" }, eventHead(true), el("tbody", {}, eventRows(shown, true)))),
    more ? el("div", { class: "row pagination" }, el("button", { type: "button", class: "ghost", onclick: () => { eventsShown += 50; route({ preserveScroll: true }); } },
      `50건 더 보기 (남은 ${more}건)`)) : null));
}


export {
  viewProjects, viewProject, viewRoadmap, viewWiki, viewKnowledge,
  viewWikiPage, viewTask, viewEvents,
};

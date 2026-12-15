// 허브 화면 (hub_spec §4.6 · §4.7 · hub_orchestration_spec §10).
// 사람은 허브 계정 세션 쿠키로 로그인한다. 에이전트 콜사인 토큰 입력도 하위 호환으로 남긴다.
// 모든 링크 · API 호출은 상대 경로 (R13.4). DOM 은 textContent 로만 만든다 (서버 문자열을 HTML 로 해석하지 않는다).

import { appState, setRoute, api, el, alertBox, render, showRefreshNotice } from "./hub_core.js";
import { viewConfirmations, viewDecisions, viewIdeas, viewGuide, viewDcrs } from "./hub_decide.js";
import { viewHarnesses, viewEnvironments, viewOrchestration, viewCallsign } from "./hub_orch.js";
import {
  viewProjects, viewProject, viewRoadmap, viewWiki, viewKnowledge,
  viewWikiPage, viewTask, viewEvents,
} from "./hub_project.js";

// --- 길 · 자동 갱신 루프 ---------------------------------------------------------

async function route(opts) {
  const keepScroll = opts && opts.preserveScroll;
  const sx = keepScroll ? window.scrollX : 0;
  const sy = keepScroll ? window.scrollY : 0;
  if (!keepScroll) appState.dirty = false;
  const session = await api("session");
  appState.signedInAccount = session.status === 200 && (session.data.principal?.kind === "account" || Boolean(session.data.account));
  const hashUrl = new URL(location.hash.slice(1) || "/", location.href);
  const parts = hashUrl.pathname.replace(/^\/?/, "").replace(/\/$/, "").split("/").map(decodeURIComponent);
  try {
    if (parts[0] === "harnesses") {
      await viewHarnesses(hashUrl.searchParams.get("status") || "pending");
    } else if (parts[0] === "environments") {
      await viewEnvironments();
    } else if (parts[0] === "p" && parts[1]) {
      if (parts[2] === "t" && parts[3]) await viewTask(parts[1], parts[3]);
      else if (parts[2] === "orch") await viewOrchestration(parts[1], hashUrl.searchParams.get("focus"));
      else if (parts[2] === "confirmations") await viewConfirmations(parts[1]);
      else if (parts[2] === "decide") await viewDecisions(parts[1], hashUrl.searchParams.get("focus"));
      else if (parts[2] === "ideas") await viewIdeas(parts[1], parts[3] || "");
      else if (parts[2] === "roadmap") await viewRoadmap(parts[1]);
      else if (parts[2] === "events") await viewEvents(parts[1]);
      else if (parts[2] === "c" && parts[3]) await viewCallsign(parts[1], parts[3]);
      else if (parts[2] === "guide") await viewGuide(parts[1]);
      else if (parts[2] === "w") await viewWiki(parts[1], parts[3] === "q" ? parts[4] : "");
      else if (parts[2] === "k" && parts[3]) await viewKnowledge(parts[1], parts[3]);
      else if (parts[2] === "dcr") await viewDcrs(parts[1], parts[3] || "");
      else if (parts[2] === "wp" && parts[3]) await viewWikiPage(parts[1], parts[3]);
      else await viewProject(parts[1], parts[2] === "s" ? parts[3] : "", hashUrl.searchParams);
    } else {
      await viewProjects();
    }
    if (keepScroll) window.scrollTo(sx, sy);
  } catch (e) {
    render(el("section", { class: "card" }, alertBox("bad", "허브에 연결할 수 없어요: " + e)));
  }
}

window.addEventListener("hashchange", () => route());
setInterval(() => {
  if (document.visibilityState === "hidden") return;
  if (appState.dirty) { showRefreshNotice(); return; }
  route({ preserveScroll: true });
}, 10000);

fetch("../healthz", { credentials: "omit" }).then((r) => r.json()).then((h) => {
  try { if (h.public_url) appState.hubHost = new URL(h.public_url).host; } catch (e) { /* 그대로 */ }
}).catch(() => {}).finally(() => route());

setRoute(route);

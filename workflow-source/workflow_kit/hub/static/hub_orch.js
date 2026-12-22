import {
  appState, route, adminLink,
  storedToken, storedAdminToken, storeAdminToken, api, el, when,
  STATUS_LABEL, statusLabel, viaLabel, chip, alertBox, decisionForm,
  render, setCrumbs, setWho, errorText, glossary, projectNav, projectHead, reveal, live,
} from "./hub_core.js";
import { sessionReqInfo, sessionReqDecide } from "./hub_decide.js";

async function viewHarnesses(status = "pending") {
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: "하네스 제보 관리" }]);
  const token = storedAdminToken();
  // 관리자 권한이 있는 계정으로 로그인했으면 토큰 없이 쿠키 세션으로 연다 (admin 토큰과 같은 권한).
  const accountSession = token ? null : await api("session");
  const viaAccount = accountSession?.status === 200 && accountSession.data.principal.kind === "admin";
  if (!token && !viaAccount) {
    const input = el("input", { type: "password", autocomplete: "off", placeholder: "관리자 토큰", "aria-label": "관리자 토큰" });
    const message = el("div");
    setWho(null); adminLink.textContent = "관리자 로그인";
    render(el("section", { class: "card" }, el("h1", {}, "허브 관리자 로그인"),
      el("p", {}, "허브 관리자 토큰으로 하네스 제보와 사람 담당자 명부를 관리해요. 관리자 권한을 받은 허브 계정으로 로그인했다면 토큰 없이 열려요."),
      el("h2", {}, "관리자 토큰 발급"),
      el("p", { class: "muted" }, "토큰은 허브 서버에서 한 번 발급해요. Python 또는 Go 허브 터미널에서 실행해 주세요."),
      el("pre", {}, "Python: python -m workflow_kit hub admin --db <DB 경로> token issue --role admin --name <이름>\nGo: workflow-hub admin --db <DB 경로> token issue --role admin --name <이름>"),
      el("p", { class: "muted" }, "로그인하면 토큰은 이 브라우저에 저장돼요. 공유 기기에서는 사용 후 관리자 토큰을 지워 주세요."),
      el("form", { class: "row", onsubmit: async (ev) => {
        ev.preventDefault();
        const submitted = input.value.trim();
        const r = await api("session", { token: submitted });
        if (r.status !== 200 || r.data.principal.kind !== "admin") {
          const reason = r.status === 200 ? "이 토큰에는 허브 관리자 권한이 없어요. 콜사인 토큰이나 공용 읽기 토큰이 아니라 관리자 토큰을 넣어 주세요."
            : r.status === 401 || r.status === 403 ? "토큰을 확인할 수 없어요. 허브 관리자 토큰을 다시 확인해 주세요." : errorText(r);
          message.replaceChildren(alertBox("bad", reason)); return;
        }
        if (!storeAdminToken(submitted)) { message.replaceChildren(alertBox("bad", "브라우저 저장소에 토큰을 보관할 수 없어요. 브라우저 저장소 설정을 확인해 주세요.")); return; }
        input.value = ""; appState.dirty = false; route();
      } }, el("label", {}, "관리자 토큰", input), el("button", { type: "submit" }, "관리자 모드로 로그인"), message)));
    return;
  }
  const [session, reportsRes, peopleRes, registryRes, accountsRes] = await Promise.all([
    api("session", { token }), api(`harness-reports?status=${encodeURIComponent(status)}`, { token }),
    api("harness-people", { token }), api("harness-registry", { token }), api("accounts", { token })]);
  if (session.status !== 200 || session.data.principal.kind !== "admin") {
    const invalid = session.status === 401 || session.status === 403 || session.status === 200;
    if (invalid) { try { localStorage.removeItem(`hub:${appState.hubHost}:admin-token`); } catch (e) { /* 저장소 없음 */ } }
    render(el("section", { class: "card" }, alertBox("bad", invalid ? "관리자 토큰이 유효하지 않아요. 새 토큰으로 로그인해 주세요." : `관리자 세션을 확인할 수 없어요. 토큰은 보존했어요. ${errorText(session)}`),
      el("button", { onclick: () => { route(); } }, invalid ? "다시 로그인" : "다시 확인")));
    return;
  }
  setWho(session.data.principal);
  adminLink.textContent = "관리 화면";
  if ([reportsRes, peopleRes, registryRes, accountsRes].some((r) => r.status !== 200)) {
    render(el("section", { class: "card" }, alertBox("bad", errorText([reportsRes, peopleRes, registryRes, accountsRes].find((r) => r.status !== 200))))); return;
  }
  const people = peopleRes.data.people || [];
  const registry = new Map((registryRes.data.harnesses || []).map((h) => [h.harness_id, h]));
  const displayName = el("input", { type: "text", maxlength: "100", placeholder: "사람 담당자 이름", "aria-label": "사람 담당자 이름" });
  const addMessage = el("div");
  const addPerson = el("form", { class: "row", onsubmit: async (ev) => {
    ev.preventDefault();
    const r = await api("harness-people", { method: "POST", token, body: { display_name: displayName.value.trim() } });
    if (r.status !== 200) { addMessage.replaceChildren(alertBox("bad", errorText(r))); return; }
    displayName.value = ""; appState.dirty = false; route();
  } }, el("label", {}, "사람 명부에 등록", displayName), el("button", { type: "submit" }, "사람 추가"), addMessage);
  const cards = (reportsRes.data.reports || []).map((report) => {
    const isPending = report.status === "pending";
    const existing = registry.get(report.harness_id);
    const selectedIds = new Set((existing?.owners || []).map((p) => p.id));
    const ownerSelect = el("select", { multiple: true, size: String(Math.min(6, Math.max(2, people.length))), "aria-label": "하네스 담당자 여러 명 선택", disabled: !isPending },
      people.map((p) => el("option", { value: p.id, selected: selectedIds.has(p.id) }, `${p.display_name} · ${p.id}`)));
    const setup = report.report || {};
    const entryCandidates = setup.entry_file_candidates || [];
    const configCandidates = setup.mcp_config_candidates || [];
    const supportsProfile = (setup.config_formats || []).includes("mcp-http-json-v1")
      && (setup.mcp_transports || []).includes("streamable-http") && entryCandidates.length > 0 && configCandidates.length > 0;
    const entryFile = el("select", { "aria-label": "셋업 진입 파일" },
      entryCandidates.map((path) => el("option", { value: path }, path)));
    const configPath = el("select", { "aria-label": "MCP JSON 설정 파일" },
      configCandidates.map((path) => el("option", { value: path }, path)));
    const setupConfirmed = el("input", { type: "checkbox", "aria-label": "셋업 프로필을 검토하고 활성화", disabled: !isPending });
    const note = el("textarea", { maxlength: "1000", placeholder: "검토 메모 (선택)", "aria-label": "검토 메모", disabled: !isPending });
    const result = el("div");
    const decide = async (decision) => {
      const owner_ids = decision === "approve" ? [...ownerSelect.selectedOptions].map((o) => o.value) : [];
      if (decision === "approve" && (!supportsProfile || !setupConfirmed.checked)) {
        result.replaceChildren(alertBox("bad", "승인하려면 mcp-http-json-v1 호환 정보와 경로를 확인한 뒤 셋업 프로필 활성화를 체크해 주세요.")); return;
      }
      const r = await api(`harness-reports/${encodeURIComponent(report.id)}/decision`, {
        method: "POST", token, body: { decision, note: note.value.trim(), owner_ids,
          setup_profile: decision === "approve" ? { kind: "mcp-http-json-v1", entry_file: entryFile.value, mcp_config_path: configPath.value } : undefined } });
      if (r.status !== 200) { result.replaceChildren(alertBox("bad", errorText(r))); return; }
      appState.dirty = false; route();
    };
    const data = report.report || {};
    return el("article", { class: "card" }, el("h2", { class: "exact" }, reveal(`${data.display_name || report.harness_id} · ${report.harness_id}`)),
      el("p", { class: "muted" }, reveal(`제보 ${report.id} · 프로젝트 ${report.project_id} · ${report.submitted_by} · `), when(report.submitted_at)),
      el("pre", { class: "wrap exact" }, reveal(JSON.stringify(data, null, 2))),
      el("label", {}, "사람 담당자 (복수 선택, 최초 등록에 1명 이상 필수)", ownerSelect),
      !people.length ? alertBox("warn", "먼저 사람 명부에 담당자를 등록해야 승인할 수 있어요.") : null,
      el("h3", {}, "셋업 지원 프로필 · mcp-http-json-v1"),
      supportsProfile ? el("div", { class: "row" },
        el("label", {}, "진입 파일", entryFile), el("label", {}, "MCP JSON 경로", configPath),
        el("label", {}, setupConfirmed, "이 경로와 Streamable HTTP JSON 호환을 확인하고 셋업 지원 활성화"))
        : alertBox("warn", "자동 셋업을 승인할 정보가 모자라요 — 제보한 쪽이 다시 보내야 해요. (필요: mcp_transports 에 streamable-http, config_formats 에 mcp-http-json-v1, 후보 경로 목록 두 개)"),
      isPending ? el("label", {}, "검토 메모", note) : null,
      !isPending ? el("p", { class: "muted" }, `처리 결과: ${report.status === "approved" ? "승인됨" : "거절됨"} · `, reveal(report.reviewed_by || "관리자"), " · ",
        when(report.reviewed_at), report.decision_note ? [" · 메모: ", el("span", { class: "exact" }, reveal(report.decision_note))] : null) : null,
      isPending ? el("div", { class: "row" }, el("button", { disabled: !people.length, onclick: () => decide("approve") }, "담당자를 지정하고 등록 승인"),
        el("button", { class: "danger", onclick: () => decide("reject") }, "거절"), result) : null);
  });
  const statusSelect = el("select", { "aria-label": "제보 상태 필터", onchange: () => { location.hash = `#/harnesses?status=${encodeURIComponent(statusSelect.value)}`; } },
    [["pending", "대기 중"], ["approved", "승인됨"], ["rejected", "거절됨"]].map(([value, label]) => el("option", { value, selected: status === value }, label)));
  render(el("section", { class: "card" }, el("h1", {}, "허브 관리자"),
    adminNav("harnesses"),
    el("h2", {}, "하네스 제보 관리"),
    el("p", {}, "제보를 상태별로 확인하고 대기 중인 제보를 승인하거나 거절할 수 있어요."),
    el("div", { class: "row" }, el("label", {}, "제보 상태", statusSelect), el("span", { class: "muted" }, `조회 ${cards.length}건`)),
    status === "pending" ? el("p", {}, "승인은 사람 명부에 등록된 담당자를 한 명 이상 지정해야 해요.") : null,
    status === "pending" ? addPerson : null,
    token ? el("button", { class: "ghost", onclick: () => { try { localStorage.removeItem(`hub:${appState.hubHost}:admin-token`); } catch (e) { /* 저장소 없음 */ } route(); } }, "관리자 토큰 지우기") : null),
    cards.length ? cards : el("section", { class: "card" }, el("p", { class: "muted" }, `${status === "pending" ? "대기 중인" : status === "approved" ? "승인된" : "거절된"} 제보가 없어요.`)),
    accountAdmins(accountsRes.data.accounts || [], token),
    await callsignCleanup(token));
}

function adminNav(active) {
  return el("nav", { class: "nav-links", "aria-label": "관리자 메뉴" },
    el("a", { href: "#/" }, "프로젝트"),
    el("a", { class: active === "harnesses" ? "on" : "", href: "#/harnesses", "aria-current": active === "harnesses" ? "page" : null }, "하네스 제보 관리"),
    el("a", { class: active === "environments" ? "on" : "", href: "#/environments", "aria-current": active === "environments" ? "page" : null }, "개발 환경"));
}

export async function viewEnvironments(editingId = "") {
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: "개발 환경 관리" }]);
  const token = storedAdminToken();
  const session = await api("session", { token });
  if (session.status !== 200 || session.data.principal?.kind !== "admin") {
    render(el("section", { class: "card" }, el("h1", {}, "개발 환경 관리"),
      alertBox("bad", "허브 관리자 로그인이 필요해요."),
      el("a", { href: "#/harnesses" }, "관리자 로그인으로 이동")));
    return;
  }
  const result = await api("environments", { token });
  if (result.status !== 200) {
    render(el("section", { class: "card" }, el("h1", {}, "개발 환경 관리"), adminNav("environments"), alertBox("bad", errorText(result))));
    return;
  }
  setWho(session.data.principal);
  adminLink.textContent = "관리 화면";
  const environments = result.data.environments || [];
  const cards = environments.map((environment) => {
    const status = environment.approval_status;
    const resultNode = el("div");
    const active = !environment.revoked_at;
    const decide = async (decision) => {
      const response = await api(`environments/${encodeURIComponent(environment.environment_id)}/decision`, {
        method: "POST", token, body: { decision },
      });
      if (response.status !== 200) { resultNode.replaceChildren(alertBox("bad", errorText(response))); return; }
      appState.dirty = false;
      route();
    };
    const update = async (ev) => {
      ev.preventDefault();
      const response = await api(`environments/${encodeURIComponent(environment.environment_id)}/update`, {
        method: "POST", token, body: { name: nameInput.value.trim(), host_label: hostInput.value.trim(),
          client_label: clientInput.value.trim(), expected_version: environment.version },
      });
      if (response.status !== 200) { resultNode.replaceChildren(alertBox("bad", errorText(response))); return; }
      appState.dirty = false;
      await viewEnvironments();
    };
    const remove = async () => {
      if (!window.confirm(`${environment.name} 환경을 삭제할까요? 삭제하면 이 환경의 토큰과 모든 프로젝트 연결이 즉시 폐기되고, 감사 이력을 위해 기록은 보관돼요.`)) return;
      const response = await api(`environments/${encodeURIComponent(environment.environment_id)}/delete`, {
        method: "POST", token, body: { confirm: environment.environment_id, expected_version: environment.version },
      });
      if (response.status !== 200) { resultNode.replaceChildren(alertBox("bad", errorText(response))); return; }
      appState.dirty = false;
      await viewEnvironments();
    };
    const editing = active && editingId === environment.environment_id;
    const nameInput = el("input", { value: environment.name, maxlength: "100", required: true, "aria-label": "환경 이름" });
    const hostInput = el("input", { value: environment.host_label || "", maxlength: "100", "aria-label": "호스트" });
    const clientInput = el("input", { value: environment.client_label || "", maxlength: "100", "aria-label": "클라이언트" });
    return el("article", { class: "card" },
      el("div", { class: "row" }, el("h2", {}, environment.name), chip(status)),
      el("p", { class: "muted mono" }, environment.environment_id),
      editing ? el("form", { class: "decide-form", onsubmit: update },
        el("label", { class: "field" }, "환경 이름", nameInput), el("label", { class: "field" }, "호스트", hostInput),
        el("label", { class: "field" }, "클라이언트", clientInput),
        el("div", { class: "row" }, el("button", { type: "submit" }, "변경 저장"),
          el("button", { type: "button", class: "secondary", onclick: () => viewEnvironments() }, "취소")))
        : el("dl", {},
        el("dt", {}, "호스트"), el("dd", {}, environment.host_label || "—"),
        el("dt", {}, "클라이언트"), el("dd", {}, environment.client_label || "—"),
        el("dt", {}, "등록"), el("dd", {}, when(environment.created_at)),
        el("dt", {}, "마지막 접속"), el("dd", {}, when(environment.last_seen_at) || "없음"),
        el("dt", {}, "활성 연결"), el("dd", {}, `${environment.active_grants}개 프로젝트 콜사인`),
        el("dt", {}, "활성 credential"), el("dd", {}, `${environment.active_credentials}개`),
        environment.reviewed_at ? el("dt", {}, "검토 기록") : null,
        environment.reviewed_at ? el("dd", {}, `${environment.reviewed_by || "관리자"} · ${when(environment.reviewed_at)}`) : null),
      environment.revoked_at ? alertBox("warn", `폐기됨 · ${environment.revoked_at}`) : null,
      !editing && active ? el("div", { class: "row" },
        status === "pending" ? el("button", { onclick: () => decide("approve") }, "개발 환경 승인") : null,
        el("button", { type: "button", class: "secondary", onclick: () => viewEnvironments(environment.environment_id) }, "수정"),
        el("button", { type: "button", class: "danger", onclick: remove }, "삭제")) : null,
      resultNode);
  });
  render(el("section", { class: "card" }, el("h1", {}, "허브 관리자"), adminNav("environments"),
    el("h2", {}, "개발 환경 관리"),
    el("p", { class: "muted" }, "새 환경은 승인 전까지 MCP 인증과 프로젝트 연결이 제한돼요. 검토 후 승인하면 등록 때 발급된 환경 credential을 사용할 수 있어요. 삭제하면 토큰과 연결을 폐기하고 감사 이력은 보관해요.")),
    cards.length ? cards : el("section", { class: "card" }, el("p", { class: "muted" }, "등록된 개발 환경이 없어요.")));
}

// 계정 관리자 권한 — 관리자(토큰 또는 관리자 계정)가 주고 거둔다. 거두면 그 계정의 다음 요청부터 일반 계정이다.
function accountAdmins(accounts, token) {
  const message = el("div");
  const toggle = async (a) => {
    const verb = a.is_admin ? "거둘까요?" : "줄까요?";
    if (!window.confirm(`${a.display_name} (${a.username}) 계정에 허브 관리자 권한을 ${verb}`)) return;
    const r = await api(`accounts/${encodeURIComponent(a.username)}/admin`, { method: "POST", token, body: { admin: !a.is_admin } });
    if (r.status !== 200) { message.replaceChildren(alertBox("bad", errorText(r))); return; }
    appState.dirty = false; route();
  };
  return el("section", { class: "card" }, el("h2", {}, "계정 관리자 권한"),
    el("p", { class: "muted" }, "관리자 계정은 로그인만으로 이 관리 화면을 admin 토큰과 같은 권한으로 열어요. 첫 관리자는 서버에서 `hub admin account admin --username <계정> --grant` 로 정해요."),
    message,
    accounts.length ? el("table", {}, el("thead", {}, el("tr", {}, ...["계정", "표시 이름", "관리자", "가입", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, accounts.map((a) => el("tr", { class: a.active ? "" : "archived" },
        el("td", { class: "mono" }, a.username), el("td", {}, a.display_name), el("td", {}, a.is_admin ? "관리자" : "—"),
        el("td", {}, when(a.created_at)),
        el("td", {}, a.active ? el("button", { class: a.is_admin ? "danger" : "", "data-account-admin": a.username, onclick: () => toggle(a) },
          a.is_admin ? "관리자 거두기" : "관리자 주기") : null)))))
      : el("p", { class: "muted" }, "가입한 계정이 없어요."));
}

// 관리자 콜사인 정리 — 활동이 없는 것만 지워진다 (허브가 판정한다). 활동이 있으면 사유를 보인다.
async function callsignCleanup(token) {
  const list = await api("projects", { token });
  if (list.status !== 200) return el("section", { class: "card" }, el("h2", {}, "콜사인 정리"), alertBox("bad", errorText(list)));
  const blocks = await Promise.all(list.data.projects.map(async (p) => {
    const r = await api(`projects/${encodeURIComponent(p.id)}/callsigns`, { token });
    if (r.status !== 200) return el("div", {}, el("h3", {}, p.display_name), alertBox("bad", errorText(r)));
    const message = el("div");
    const approve = async (id) => {
      const result = await api(`projects/${encodeURIComponent(p.id)}/callsigns/${encodeURIComponent(id)}/approve`, {
        method: "POST", token, body: {} });
      if (result.status !== 200) { message.replaceChildren(alertBox("bad", errorText(result))); return; }
      route();
    };
    const remove = async (id) => {
      if (window.prompt(`콜사인을 지워요. 되돌릴 수 없어요. 확인하려면 ${id} 를 입력해 주세요.`) !== id) return;
      const d = await api(`projects/${encodeURIComponent(p.id)}/callsigns/${encodeURIComponent(id)}/delete`, { method: "POST", token, body: { confirm: id } });
      if (d.status !== 200) { message.replaceChildren(alertBox("bad", errorText(d))); return; }
      route();
    };
    const people = r.data.callsigns.filter((c) => c.kind === "human" && c.human_approved && !c.archived);
    const canTransfer = people.some((c) => c.id !== p.owner_callsign);
    const ownerSelect = el("select", { "aria-label": `${p.display_name} 프로젝트 새 소유자` },
      people.map((c) => el("option", { value: c.id, selected: c.id === p.owner_callsign }, `${c.id}${c.id === p.owner_callsign ? " · 현재 소유자" : ""}`)));
    const transfer = async () => {
      const next = ownerSelect.value;
      if (!next || next === p.owner_callsign) return;
      if (!window.confirm(`${p.display_name} 프로젝트 소유권을 ${p.owner_callsign} 에서 ${next} 로 넘길까요? 기존 소유자는 편집자로 바뀌어요.`)) return;
      const result = await api(`projects/${encodeURIComponent(p.id)}/owner`, {
        method: "POST", token, body: { callsign: next, expected_version: p.version } });
      if (result.status !== 200) { message.replaceChildren(alertBox("bad", errorText(result))); return; }
      route();
    };
    return el("div", {}, el("h3", {}, `${p.display_name} · ${p.id}`),
      el("p", { class: "meta" }, `현재 소유자 ${p.owner_callsign}`),
      el("div", { class: "row" }, el("label", {}, "소유자 지정", ownerSelect),
        el("button", { disabled: !canTransfer, onclick: transfer }, "소유권 이전")),
      !canTransfer ? el("p", { class: "muted" }, "현재 소유자와 다른 승인된 사람 콜사인이 있어야 이전할 수 있어요.") : null, message,
      el("table", {}, el("thead", {}, el("tr", {}, ...["콜사인", "종류", "등록", "마지막 활동", "셋업", ""].map((h) => el("th", {}, h)))),
        el("tbody", {}, r.data.callsigns.map((c) => el("tr", { class: c.archived ? "archived" : "" },
          el("td", {}, c.id, c.archived ? el("span", { class: "muted" }, " (보관)") : null), el("td", {}, `${c.kind} · ${c.role}`),
          el("td", {}, when(c.created_at)), el("td", {}, c.last_seen_at ? when(c.last_seen_at) : "—"),
          el("td", {}, c.setup_complete ? "완료" : "미완료"),
          el("td", {}, c.kind === "human" && !c.human_approved && !c.archived
            ? el("button", { onclick: () => approve(c.id) }, "사람 승인") : null,
          c.role === "owner" ? null : el("button", { class: "danger", "data-delete-callsign": c.id, onclick: () => remove(c.id) }, "삭제")))))));
  }));
  return el("section", { class: "card" }, el("h2", {}, "프로젝트 콜사인 관리"),
    el("p", { class: "muted" }, "시스템 관리자만 모든 프로젝트의 사람 콜사인을 승인하고 소유자를 지정할 수 있어요. 소유자는 활성 상태의 승인된 사람 콜사인만 선택할 수 있어요. 등록·셋업 외 활동이 없는 콜사인만 삭제할 수 있어요."), blocks);
}


const MSG_FIELD = { request_type: "종류", request_id: "요청", dir_alias: "별칭", harness: "하네스", permission_mode: "권한", prompt: "지시",
  host_id: "PC", host: "PC", request: "요청", session: "세션", reason: "사유", task_id: "task", decide_with: "결정 방법", kind: "종류", target: "대상", to_session: "받는 세션" };
// 알려진 값은 한국어로, 원래 값은 괄호 안에 남긴다 (이력의 '만듦 (create)' 과 같은 방식).
const MSG_VALUE = { spawn: "세션 띄우기", stop: "멈춤", default: "기본", acceptEdits: "편집 자동 허용", plan: "계획만 세움", bypassPermissions: "권한 확인 건너뜀",
  hub_approval_decide: "허브에서 승인", agent_confirmation: "에이전트 확인 요청", session_request: "세션 요청" };
const msgValue = (v) => typeof v === "string" && MSG_VALUE[v] ? `${MSG_VALUE[v]} (${v})` : v;
const MSG_TEXT_KEYS = ["title", "text", "question", "summary", "message", "note"];
function messageBody(body) {
  if (typeof body === "string") return el("div", { class: "exact" }, reveal(body));
  if (body === null || typeof body !== "object" || Array.isArray(body)) return el("pre", { class: "wrap exact" }, reveal(JSON.stringify(body)));
  const b = body;
  // 상태 칸은 state · decision 둘 다 보인다 — 모르는 값도 빠뜨리지 않고 드러낸다.
  const chips = [b.state, b.decision].filter((v) => typeof v === "string" && v).map((v) => chip(v, "planned"));
  const isChip = (k, v) => (k === "state" || k === "decision") && typeof v === "string" && v;
  const field = ([k, v]) => el("div", { class: "kv" }, el("span", { class: "muted", title: k }, reveal(MSG_FIELD[k] || k)),
    el("span", { class: "exact" }, reveal(typeof v === "string" ? msgValue(v) : JSON.stringify(v))));
  const texts = [], fields = [];
  for (const entry of Object.entries(b)) {
    const [k, v] = entry;
    if (isChip(k, v)) continue;
    if (MSG_TEXT_KEYS.includes(k) && typeof v === "string" && v) texts.push(el("div", { class: "exact" }, reveal(v)));
    else fields.push(field(entry));
  }
  return el("div", {}, chips.length ? el("div", { class: "row" }, chips) : null, ...texts,
    fields.length ? el("div", { class: "kvs" }, fields) : null);
}

// --- 화면: 오케스트레이션 (M-053 WBS-53.1) -----------------------------------------------

async function viewOrchestration(pid, focus) {
  const { token, base, pr } = await projectHead(pid, "오케스트레이션");
  if (pr.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(pr)))); return; }
  const [r, cr] = await Promise.all([
    api(`projects/${encodeURIComponent(pid)}/orchestration`, { token }),
    api(`projects/${encodeURIComponent(pid)}/callsigns`, { token }),
  ]);
  if (r.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r)))); return; }
  const d = r.data;
  const canManage = d.principal && d.principal.can_manage;
  const orch = d.orchestrator;
  const sc = d.session_counts || {};
  const activeSessions = d.sessions.filter((s) => s.status !== "ended");
  const pendingReqs = d.requests.filter((x) => x.state === "pending_approval");
  const otherReqs = d.requests.filter((x) => x.state !== "pending_approval");

  const leaseCard = (() => {
    const msg = el("div");
    const postLease = async (payload, okText) => {
      const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/lease`, {
        method: "POST", token: storedToken(pid), body: payload });
      if (res.status !== 200) { msg.replaceChildren(alertBox("bad", errorText(res))); return; }
      appState.dirty = false;
      appState.pendingFlash = { kind: "ok", text: okText };
      route();
    };
    const controls = [];
    let haltRow = null;
    if (canManage) {
      if (orch) {
        haltRow = el("div", { class: "row halt-row" }, el("span", { class: "muted" }, orch.halted
          ? "정지 중 — 에이전트에게 새 일을 나누지 않아요."
          : "모든 에이전트의 새 배정을 멈춰요. 돌고 있는 세션은 끝나지 않아요."), el("button", {
          type: "button", class: orch.halted ? "" : "danger",
          onclick: async () => {
            if (!orch.halted && !window.confirm("모든 에이전트에게 새 일을 나누는 것을 멈춰요. 돌고 있는 세션은 그대로예요. 정지할까요?")) return;
            const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/halt`, {
              method: "POST", token: storedToken(pid), body: { on: !orch.halted } });
            if (res.status !== 200) { msg.replaceChildren(alertBox("bad", errorText(res))); return; }
            appState.dirty = false;
            appState.pendingFlash = { kind: "ok", text: res.data.halted ? "오케스트레이션을 정지했어요." : "오케스트레이션 정지를 풀었어요." };
            route();
          },
        }, orch.halted ? "정지 풀기" : "전체 정지"));
      }
      const sel = el("select", { "aria-label": "오케스트레이터 대상 세션" },
        activeSessions.length
          ? activeSessions.map((s) => el("option", { value: s.id }, `${s.callsign} · ${s.id} (${s.harness}/${s.status})`))
          : el("option", { value: "" }, "활성 세션 없음"));
      controls.push(sel,
        el("button", {
          type: "button", class: "ghost", disabled: !activeSessions.length || undefined,
          onclick: () => postLease({ action: orch ? "transfer" : "declare", session: sel.value },
            orch ? `${sel.value} 로 오케스트레이터를 넘겼어요.` : `${sel.value} 를 오케스트레이터로 지정했어요.`),
        }, orch ? "이 세션에 넘기기" : "오케스트레이터 지정"));
      if (orch) {
        controls.push(el("button", { type: "button", class: "ghost", onclick: () => {
          if (!confirm(`${orch.callsign} 의 오케스트레이터 자리를 내려놓아요 — 배정 · 승인 요청을 낼 세션이 없어져요. 계속할까요?`)) return;
          postLease({ action: "release" }, "오케스트레이터를 내려놓았어요 — 지금은 맡은 세션이 없어요.");
        } }, "오케스트레이터 내려놓기"));
      }
    }
    return el("section", { class: "card" },
      el("h2", {}, "오케스트레이터"),
      orch ? el("div", { class: "row" }, "오케스트레이터 ", el("strong", {}, orch.callsign),
        el("span", { class: "mono muted" }, orch.session), "만료 ", when(orch.expires_at))
        : el("p", { class: "muted" }, "지정된 오케스트레이터가 없어요."),
      controls.length ? el("div", { class: "row" }, el("span", { class: "muted" }, "오케스트레이터 세션"), controls) : el("p", { class: "muted" }, "정지 · 오케스트레이터 지정 · 승인은 이 프로젝트의 소유자가 해요 — 허브 계정으로 로그인하거나 승인된 소유자 콜사인 토큰을 써 주세요."),
      haltRow, msg);
  })();

  const reqDecide = (req) => sessionReqDecide(pid, req);
  // 화면 머리(제목 · 탭)는 승인 대기가 있든 없든 맨 위 — 같은 주소에서 탭 자리가 바뀌지 않게 (TASK-2026-11-26-claude-plex-023)
  const headCard = el("section", { class: "card" },
    el("div", { class: "row" }, el("h1", {}, "오케스트레이션"), orch && orch.halted ? chip("정지", "halted") : null),
    projectNav(pid, "orch"), glossary());

  // 승인 카드는 "누가 어느 PC 에서 무엇을" 이 제목이고, 요청 · PC · 세션 ID 는 보조 줄이다 (TASK-2026-11-26-claude-plex-017).
  const reqCard = (req) => {
    const info = sessionReqInfo(req, d);
    const form = decisionForm({ name: req.id, hint: "메모는 결과와 함께 요청한 쪽에 가요.", onDecide: reqDecide(req) });
    return el("div", { class: "decision", "data-request": req.id },
      el("div", { class: "row" }, el("strong", { class: "exact" }, reveal(info.headline)), chip(req.state, req.state)),
      el("div", { class: "exact" }, reveal(info.detailText)),
      info.ids,
      req.decided_by ? el("div", { class: "muted" }, `결정 ${req.decided_by} · `, when(req.decided_at)) : null,
      req.result && Object.keys(req.result).length ? el("div", { class: "mono muted" }, JSON.stringify(req.result)) : null,
      req.state === "pending_approval" && canManage ? form : null);
  };

  const approvalsSection = el("section", { class: "card" },
    el("h2", {}, `세션 승인 대기 (${pendingReqs.length})`),
    pendingReqs.length ? pendingReqs.map(reqCard) : el("p", { class: "muted" }, "승인 대기 중인 요청이 없어요."),
    otherReqs.length ? el("details", { "data-keep": "orch-old" }, el("summary", {}, `이전 요청 기록 (${otherReqs.length})`),
      el("div", {}, otherReqs.map(reqCard))) : null);

  const sessCountsRow = el("div", { class: "row" },
    ...["working", "waiting", "idle", "ended"].map((st) => chip(`${statusLabel(st)} ${sc[st] || 0}`, st)),
    chip(`${statusLabel("unknown")} ${d.unknown_sessions || 0}`, (d.unknown_sessions || 0) > 0 ? "unknown" : "planned"));

  // 살아 있는 세션은 표로, 끝난 세션은 접힌 묶음으로 — 신호가 24시간 끊긴 세션은 허브가 만료해 끝난 쪽으로 간다 (TASK-2026-11-26-claude-plex-019)
  const liveSessions = d.sessions.filter((s) => s.status !== "ended");
  const endedSessions = d.sessions.filter((s) => s.status === "ended")
    .sort((a, b) => String(b.ended_at || "").localeCompare(String(a.ended_at || "")));
  // 좁은 폭에서는 표가 쌓인다(table.stack) — 제목 칸 · 상태 칸 · 나머지는 이름표 붙은 줄 (TASK-2026-11-26-claude-plex-023)
  const sessRows = liveSessions.map((s) => el("tr", {},
    el("td", { class: "t-title" }, el("a", { href: `${base}/c/${encodeURIComponent(s.callsign)}` }, s.callsign), s.orchestrator ? " " : null, s.orchestrator ? chip("오케스트레이터", "approved") : null,
      el("span", { class: "t-id" }, s.id)),
    el("td", { class: "t-more", "data-label": "하네스" }, s.harness || "—", s.kind === "worker" ? " (자동 작업 세션)" : ""),
    el("td", { class: "t-status" }, chip(s.status, s.status)),
    el("td", { class: "t-more muted", "data-label": "전달" }, (s.delivery || []).map(viaLabel).join(", ") || "—"),
    el("td", { class: "t-more", "data-label": "열린 배정" }, String(s.open_assignments || 0)),
    el("td", { class: "t-more mono muted", "data-label": "호스트" }, s.host_id || "로컬/직접"),
    el("td", { class: "t-more muted", "data-label": "마지막 신호" }, when(s.last_signal_at))));

  const endedRows = endedSessions.map((s) => el("tr", {},
    el("td", { class: "t-title" }, el("a", { href: `${base}/c/${encodeURIComponent(s.callsign)}` }, s.callsign), el("span", { class: "t-id" }, s.id)),
    el("td", { class: "t-more", "data-label": "하네스" }, s.harness || "—"),
    el("td", { class: "t-status" }, s.end_reason === "expired" ? chip("신호 끊겨 만료", "unknown") : chip("끝냄", "ended")),
    el("td", { class: "t-more muted", "data-label": "마지막 신호" }, when(s.last_signal_at)),
    el("td", { class: "t-more muted", "data-label": "끝난 때" }, s.ended_at ? when(s.ended_at) : "—")));
  const sessionsSection = el("section", { class: "card" },
    el("h2", {}, `세션 (${liveSessions.length})`), sessCountsRow,
    liveSessions.length ? el("div", { class: "table-wrap" }, el("table", { class: "stack" },
      el("thead", {}, el("tr", {}, ["콜사인 · 세션", "하네스", "상태", "전달", "열린 배정", "호스트", "마지막 신호"].map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, sessRows))) : el("p", { class: "muted" }, "지금 살아 있는 세션이 없어요."),
    el("p", { class: "muted" }, "신호가 15분 끊기면 '신호 끊김', 24시간 끊기면 허브가 만료해 끝난 세션으로 옮겨요 — 콜사인의 맡던 배정은 그대로 유지돼요."),
    endedSessions.length ? el("details", { class: "ended-sessions", "data-keep": "orch-ended" },
      el("summary", {}, `끝난 세션 ${endedSessions.length}`,
        el("span", { class: "muted" }, ` — 끝냄 ${endedSessions.filter((s) => s.end_reason !== "expired").length} · 신호 끊겨 만료 ${endedSessions.filter((s) => s.end_reason === "expired").length}`)),
      el("div", { class: "table-wrap" }, el("table", { class: "stack" },
        el("thead", {}, el("tr", {}, ["콜사인 · 세션", "하네스", "끝난 까닭", "마지막 신호", "끝난 때"].map((h) => el("th", { scope: "col" }, h)))),
        el("tbody", {}, endedRows)))) : null);

  const isConfirmNote = (m) => m.kind === "approval" && m.body && m.body.request_type === "agent_confirmation";
  const closable = d.unacknowledged.filter((m) => !isConfirmNote(m));
  const dupes = d.unacknowledged.length - closable.length;
  const closeAll = canManage && closable.length > 1 ? el("button", { type: "button", class: "ghost", onclick: async () => {
    let ok = 0, bad = null;
    for (const m of closable) {
      const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/messages/${encodeURIComponent(m.id)}/close`, {
        method: "POST", token: storedToken(pid), body: {} });
      if (res.status === 200) ok++; else bad = bad || res;
    }
    appState.pendingFlash = bad ? { kind: "bad", text: `${ok}건 정리, 나머지는 실패 — ${errorText(bad)}` } : { kind: "ok", text: `미확인 메시지 ${ok}건을 정리했어요.` };
    appState.dirty = false;
    route();
  } }, `모두 읽음으로 정리 (${closable.length}건)`) : null;
  const unackSection = d.unacknowledged.length ? el("details", { class: "card", "data-keep": "orch-unack" },
    el("summary", {}, `미확인 메시지 ${d.unacknowledged.length}건`, dupes ? el("span", { class: "muted" }, ` — 이 가운데 ${dupes}건은 확인 요청 알림(확인 요청 화면에서 결정)` ) : null),
    closeAll ? el("div", { class: "row" }, closeAll) : null,
    el("p", { class: "muted" }, "10분 넘게 읽지 않은 메시지예요. 받은 세션이 읽음으로 표시하면(세션이 끝났으면 같은 콜사인의 새 세션이) 사라져요. 소유자는 '읽음으로 정리' 로 지울 수 있고, 배정 · 승인 상태는 바뀌지 않아요."),
    d.unacknowledged.map((m) => el("div", { class: "decision" },
      el("div", { class: "row" }, chip(m.kind, "planned"), el("span", {}, `받는 이 ${m.to_kind === "session" ? "세션" : "콜사인"} ${m.to_id}`),
        m.ref_task ? el("a", { href: `${base}/t/${encodeURIComponent(m.ref_task)}`, title: m.ref_task }, "관련 task") : null,
        el("span", { class: "muted" }, `${viaLabel(m.delivered_via) || "—"} · `, when(m.created_at)), el("span", { class: "mono muted" }, m.id)),
      messageBody(m.body),
      m.kind === "approval" && m.body && m.body.request_type === "agent_confirmation"
        ? el("a", { href: `${base}/confirmations` }, "확인 요청에서 결정")
        : canManage ? el("button", { type: "button", class: "ghost", onclick: async () => {
          const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/messages/${encodeURIComponent(m.id)}/close`, {
            method: "POST", token: storedToken(pid), body: {} });
          appState.pendingFlash = res.status === 200 ? { kind: "ok", text: `${m.id} 를 정리했어요.` } : { kind: "bad", text: errorText(res) };
          appState.dirty = false;
          route();
        } }, "읽음으로 정리") : null))) : null;

  const assignRows = d.assignments.map((a) => el("tr", {},
    el("td", { class: "t-title" }, el("a", { href: `${base}/t/${encodeURIComponent(a.task_id)}` }, a.task_title || a.task_id), el("span", { class: "t-id" }, a.task_id),
      a.progress_note ? el("div", { class: "muted clamp-2" }, a.progress_note) : null),
    el("td", { class: "t-status" }, chip(a.state, a.state), a.message_state === "unacknowledged" ? el("span", {}, " ", chip("unack", "unack")) : null),
    el("td", { class: "t-more", "data-label": "대상" }, a.callsign, el("div", { class: "mono muted" }, a.session_id)),
    el("td", { class: "t-more muted", "data-label": "전달" }, viaLabel(a.delivered_via) || "—", a.delivery_count ? ` (${a.delivery_count}회)` : ""),
    el("td", { class: "t-more muted", "data-label": "사유 · 보고" }, a.return_reason || (a.report && a.report.summary) || when(a.offered_at) || "—")));

  const assignSection = el("section", { class: "card" },
    el("h2", {}, `배정 현황 (${d.assignments.length})`),
    d.assignments.length ? el("div", { class: "table-wrap" }, el("table", { class: "stack" },
      el("thead", {}, el("tr", {}, ["task · 진척", "상태", "대상", "전달", "사유 · 보고"].map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, assignRows))) : el("p", { class: "muted" }, "배정 기록이 없어요."));

  const hostsSection = (() => {
    const inviteBox = el("div");
    const hostMsg = el("div");
    const inviteBtn = canManage ? el("button", {
      type: "button",
      onclick: async () => {
        const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/relays/invite`, {
          method: "POST", token: storedToken(pid), body: {} });
        if (res.status !== 200) { inviteBox.replaceChildren(alertBox("bad", errorText(res))); return; }
        appState.dirty = true;
        inviteBox.replaceChildren(
          alertBox("ok", `1회용 초대 코드(이 화면에서만 보임 · 만료 ${res.data.expires_at ? when(res.data.expires_at).textContent : "—"}): ${res.data.invite}`),
          el("pre", {}, res.data.command));
      },
    }, "중계 초대 코드 발급") : null;
    const hostRows = d.hosts.map((h) => el("tr", {},
      el("td", { class: "t-more mono", "data-label": "호스트" }, h.host_id),
      el("td", { class: "t-title" }, h.name),
      el("td", { class: "t-more", "data-label": "하네스" }, (h.harnesses || []).join(", ") || "—"),
      el("td", { class: "t-more mono muted", "data-label": "허용 목록 지문" }, h.allow_digest ? h.allow_digest.slice(0, 18) : "—"),
      el("td", { class: "t-more muted", "data-label": "마지막 연결" }, when(h.last_seen_at)),
      el("td", { class: "t-status" }, canManage ? el("button", {
        type: "button", class: "ghost danger",
        onclick: async () => {
          if (!confirm(`${h.name} (${h.host_id}) 중계 토큰을 거둬요. 계속할까요?`)) return;
          const res = await api(`projects/${encodeURIComponent(pid)}/orchestration/relays/${encodeURIComponent(h.host_id)}/revoke`, {
            method: "POST", token: storedToken(pid), body: {} });
          if (res.status !== 200) { hostMsg.replaceChildren(alertBox("bad", errorText(res))); return; }
          appState.dirty = false;
          appState.pendingFlash = { kind: "ok", text: `중계 ${h.host_id} 토큰을 거뒀어요.` };
          route();
        },
      }, "거두기") : "—")));
    return el("section", { class: "card" },
      el("div", { class: "row" }, el("h2", {}, `PC 중계 호스트 (${d.hosts.length})`), inviteBtn),
      inviteBox, hostMsg,
      d.hosts.length ? el("div", { class: "table-wrap" }, el("table", { class: "stack" },
        el("thead", {}, el("tr", {}, ["호스트", "이름", "하네스", "허용 목록 지문", "마지막 연결", "동작"].map((h) => el("th", { scope: "col" }, h)))),
        el("tbody", {}, hostRows))) : el("p", { class: "muted" }, "등록된 PC 중계가 없어요."));
  })();

  // 사람이 결정할 것이 먼저 — 메시지는 접어 둔다 (개요의 '중계 승인' 이 ?focus=approvals 로 이 자리로 온다).
  approvalsSection.id = "approvals";
  // 사람이 결정할 일이 먼저 — 승인 대기가 있으면 리스 제어보다 위에 (TASK-2026-11-26-claude-plex-017)
  if (pendingReqs.length) render(headCard, approvalsSection, leaseCard, unackSection, sessionsSection, assignSection, hostsSection,
    callsignSection(pid, d.principal, cr));
  else render(headCard, leaseCard, approvalsSection, unackSection, sessionsSection, assignSection, hostsSection,
    callsignSection(pid, d.principal, cr));
  if (focus === "approvals" && appState.focusedHash !== location.hash) { appState.focusedHash = location.hash; approvalsSection.scrollIntoView({ block: "start" }); }
}


// --- 콜사인 표 · 콜사인 화면 (WBS-37.2) ------------------------------------------------

const canApprove = (principal) => principal.kind === "callsign" && principal.role === "owner"
  && principal.callsign_kind === "human" && principal.human_approved;

function guideChip(c, current) {
  if (c.guide_state === "current") return chip("지침 최신", "done");
  if (c.guide_state === "stale") return el("span", { class: "chip blocked", title: `받은 판 ${c.guide_version_seen} · 허브 ${current}` }, `옛 지침 ${c.guide_version_seen}`);
  return chip("지침 받은 적 없음", "planned");
}

const ROLE_LABEL = { owner: "소유자", editor: "편집자", viewer: "읽기 전용" };
function kindText(c) {
  if (c.kind !== "human") return "에이전트";
  return c.human_approved ? "사람" : "사람 · 승인 전";
}

function approveButton(pid, c) {
  return el("button", { type: "button", class: "ghost", onclick: async () => {
    const r = await api(`projects/${encodeURIComponent(pid)}/callsigns/${encodeURIComponent(c.id)}/approve`, {
      method: "POST", token: storedToken(pid), body: {} });
    appState.dirty = false;
    appState.pendingFlash = r.status === 200 ? { kind: "ok", text: `${c.id} 를 승인했어요 — 이제 결정에 답할 수 있어요.` }
      : { kind: "bad", text: errorText(r) };
    route();
  } }, "승인");
}

function nowDoing(c, base) {
  if (!c.open_tasks.length) return el("span", { class: "muted" }, "맡은 열린 task 없음");
  return el("ul", { class: "doing" }, c.open_tasks.map((t) => el("li", {},
    chip(t.status), " ", el("a", { href: `${base}/t/${encodeURIComponent(t.id)}`, title: t.id }, t.title || t.id),
    t.progress_note ? el("div", { class: "muted clamp-2" }, t.progress_note) : null)));
}

function callsignSection(pid, principal, cr) {
  if (cr.status !== 200) return el("section", { class: "card" }, el("h2", {}, "콜사인"), alertBox("bad", errorText(cr)));
  const base = `#/p/${encodeURIComponent(pid)}`;
  const { callsigns, guide_current: current } = cr.data;
  const rows = callsigns.map((c) => {
    const pairingOutput = el("div", { class: "pairing-output" });
    const issuePairing = async () => {
      const response = await api(`projects/${encodeURIComponent(pid)}/environment-pairing`, {
        method: "POST", token: storedToken(pid), body: { callsign: c.id, ttl_s: 900 },
      });
      if (response.status !== 200) { pairingOutput.replaceChildren(alertBox("bad", errorText(response))); return; }
      const code = response.data.code;
      const copy = async () => {
        try {
          await navigator.clipboard.writeText(code);
          pairingOutput.replaceChildren(alertBox("info", "페어링 코드를 복사했어요."));
        } catch {
          pairingOutput.replaceChildren(alertBox("warn", "자동 복사할 수 없어요. 아래 코드를 직접 복사해 주세요: ", el("code", { class: "exact" }, code)));
        }
      };
      pairingOutput.replaceChildren(alertBox("info", "15분 안에 사용할 일회용 페어링 코드: ",
        el("code", { class: "exact" }, code), " ", el("button", { type: "button", class: "secondary", onclick: copy }, "코드 복사"),
        el("p", { class: "muted" }, "대상 환경에서 workflow-hub-environment pair --hub-id <허브 ID> 를 실행해 연결하세요. 코드는 다시 조회할 수 없어요.")));
    };
    return el("tr", { class: c.archived ? "archived" : "" },
    el("td", { class: "t-title nowrap" }, el("a", { href: `${base}/c/${encodeURIComponent(c.id)}` }, c.id), c.archived ? " " : null, c.archived ? chip("보관", "planned") : null,
      el("span", { class: "t-cat" }, kindText(c), ` · ${ROLE_LABEL[c.role] || c.role}`),
      c.kind === "human" && !c.human_approved && !c.archived && canApprove(principal) ? approveButton(pid, c) : null,
      principal?.can_manage && !c.archived ? el("div", { class: "row" },
        el("button", { type: "button", class: "secondary", onclick: issuePairing }, "환경 연결 코드"), pairingOutput) : null),
    el("td", { class: "t-status" }, guideChip(c, current)),
    el("td", { class: "t-more" }, nowDoing(c, base)),
    el("td", { class: "t-more nowrap", "data-label": "마지막 활동" }, when(c.last_seen_at) || "활동 없음"),
    el("td", { class: "t-more mono", "data-label": "클라이언트" }, c.client_version_seen || "—"));
  });
  return el("section", { class: "card" }, el("h2", {}, "콜사인 — 지금 누가 무엇을"),
    el("p", { class: "muted" }, "허브 지침 판 ", el("span", { class: "mono" }, current),
      principal?.can_manage ? " · 활성 콜사인에 15분짜리 환경 연결 코드를 발급할 수 있어요." : null),
    el("div", { class: "table-wrap" }, el("table", { class: "stack callsigns" }, el("thead", {}, el("tr", {}, ["콜사인", "지침", "지금 하는 일", "마지막 활동", "클라이언트"].map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, rows))));
}

const HANDOFF = [["baseline", "현재 기준선"], ["focus", "주요 작업"], ["in_progress", "진행 중"], ["blocked", "막힘"],
  ["recent_done", "최근 완료"], ["next", "다음에 시작할 곳"], ["risks", "남은 위험"]];

async function viewCallsign(pid, cs) {
  const token = storedToken(pid);
  const [pr, r] = await Promise.all([
    api(`projects/${encodeURIComponent(pid)}`, { token }),
    api(`projects/${encodeURIComponent(pid)}/callsigns/${encodeURIComponent(cs)}`, { token })]);
  const base = `#/p/${encodeURIComponent(pid)}`;
  setCrumbs([{ text: "프로젝트", href: "#/" }, { text: pr.status === 200 ? pr.data.project.display_name : pid, href: base }, { text: cs }]);
  if (r.status !== 200 || pr.status !== 200) { render(el("section", { class: "card" }, alertBox("bad", errorText(r.status !== 200 ? r : pr)))); return; }
  const principal = pr.data.principal;
  setWho(principal);
  const { callsign: c, handoff: h, guide_current: current } = r.data;
  const sections = h.handoff;
  const body = sections ? HANDOFF.map(([key, title]) => {
    const v = sections[key];
    const empty = Array.isArray(v) ? !v.length : !v;
    return el("div", { class: "handoff-part" }, el("h2", {}, title),
      empty ? el("p", { class: "muted" }, "—")
        : Array.isArray(v) ? el("ul", {}, v.map((x) => el("li", {}, x))) : el("p", {}, v));
  }) : [el("p", { class: "muted" }, "아직 올린 인계 기록이 없어요.")];
  render(
    el("section", { class: "card" },
      el("h1", {}, c.id),
      el("div", { class: "row" }, kindText(c), `· ${c.role}`, c.label ? `· ${c.label}` : null, c.host ? `· ${c.host}` : null,
        c.archived ? chip("보관 (읽기 전용)", "planned") : null,
        c.kind === "human" && !c.human_approved && !c.archived && canApprove(principal) ? approveButton(pid, c) : null),
      el("div", { class: "row muted" }, "마지막 활동 ", when(c.last_seen_at) || "없음", "·", guideChip(c, current), "·",
        `클라이언트 ${c.client_version_seen || "—"}`, "·", c.setup_complete ? "셋업 완료" : "셋업 미완료"),
      el("h2", {}, "지금 하는 일"), nowDoing(c, base)),
    el("section", { class: "card" }, el("h2", {}, "handoff"),
      sections ? el("p", { class: "muted" }, `v${h.version} · `, when(h.updated_at)) : null, body));
}


export { viewHarnesses, viewOrchestration, viewCallsign, callsignSection, MSG_VALUE };

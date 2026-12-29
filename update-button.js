// 페이지별 업데이트 버튼. route()가 화면을 그린 뒤 mountUpdateBar()를 부른다.
//   소식(briefing): 매일 자동 + 버튼 / 조직(org): 버튼을 누를 때만
const UPDATE_LABEL = { briefing: "소식 업데이트", org: "조직 정보 업데이트" };
const UPDATE_PAGES = {
  "": ["briefing", "org"], briefings: ["briefing"],
  org: ["org"], metro: ["org"], "gyeonggi-org": ["org"], gyeonggi: ["org"], "gyeonggi-edu": ["org"], "gg-council": ["org"],
};
const updateState = {}; // scope → { busy, msg }

function mountUpdateBar(id) {
  const scopes = UPDATE_PAGES[id] || ["briefing", "org"]; // 대통령실·정부·국회·정당은 소식과 조직이 함께 있음
  const bar = document.createElement("div");
  bar.className = "update-bar";
  for (const scope of scopes) {
    const row = document.createElement("div");
    row.className = "update-row";
    row.innerHTML = `<button class="update-btn" data-scope="${scope}"></button><span class="update-msg" role="status" data-msg="${scope}"></span>`;
    row.firstChild.addEventListener("click", () => runUpdate(scope));
    bar.append(row);
  }
  (view.querySelector(".detail") || view).prepend(bar);
  scopes.forEach(paintUpdate);
}

function idleMessage(scope) {
  if (scope === "briefing") return "";
  const a = window.ORG_AUTO;
  if (!a || !a.checked) return "";
  const failed = (a.sources || []).filter(s => !s.ok).map(s => s.name);
  const hold = (a.sources || []).flatMap(s => s.hold || []);
  return `마지막 확인 ${a.checked} (열린국회정보·위키백과)`
    + (failed.length ? ` · 가져오지 못한 곳: ${failed.join(", ")}` : "")
    + (hold.length ? ` · 출처가 엇갈려 그대로 둔 곳: ${hold.join(", ")}` : "");
}

function paintUpdate(scope) {
  const s = updateState[scope] || {};
  document.querySelectorAll(`[data-scope="${scope}"]`).forEach(b => {
    b.disabled = !!s.busy;
    b.textContent = s.busy ? "업데이트 중…" : `🔄 ${UPDATE_LABEL[scope]}`;
  });
  document.querySelectorAll(`[data-msg="${scope}"]`).forEach(m => { m.textContent = s.msg || idleMessage(scope); });
}

function setUpdate(scope, busy, msg) { updateState[scope] = { busy, msg }; paintUpdate(scope); }
const pause = ms => new Promise(ok => setTimeout(ok, ms));

// 비밀번호 입력창. 취소하면 null
function askPassword() {
  return new Promise(done => {
    const d = document.createElement("dialog");
    d.className = "pw-dialog";
    d.innerHTML = `<form method="dialog"><label>업데이트 비밀번호<input type="password" autocomplete="current-password" required></label>
      <div class="pw-actions"><button type="button">취소</button><button class="update-btn" value="ok">확인</button></div></form>`;
    d.querySelector("[type=button]").addEventListener("click", () => d.close(""));
    d.addEventListener("close", () => { const v = d.querySelector("input").value; d.remove(); done(d.returnValue === "ok" ? v : null); });
    document.body.append(d);
    d.showModal();
  });
}

async function callUpdate(url, init) {
  const r = await fetch(url, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.error || "업데이트 서버에 연결하지 못했습니다."); e.status = r.status; throw e; }
  return data;
}

async function runUpdate(scope) {
  let password = sessionStorage.getItem("updatePassword") || await askPassword();
  if (!password) return;
  setUpdate(scope, true, "업데이트를 요청하는 중입니다.");
  try {
    const { previousRunId } = await callUpdate("/api/update", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scope, password }),
    });
    sessionStorage.setItem("updatePassword", password); // 이 탭을 닫으면 지워짐
    setUpdate(scope, true, "공식 사이트에서 자료를 가져오는 중입니다. 보통 1~3분 걸립니다.");
    const run = await waitForRun(scope, previousRunId);
    if (run.conclusion !== "success") throw new Error("자료를 가져오지 못했습니다. 기존 자료는 그대로 있습니다.");
    setUpdate(scope, true, "자료를 가져왔습니다. 사이트에 반영되면 화면을 새로 고칩니다.");
    await pause(60000); // Vercel 재배포 대기
    location.reload();
  } catch (e) {
    if (e.status === 401) sessionStorage.removeItem("updatePassword");
    setUpdate(scope, false, e.message);
  }
}

async function waitForRun(scope, previousRunId) {
  for (let i = 0; i < 60; i++) {
    await pause(10000);
    const { run } = await callUpdate(`/api/update?scope=${scope}`).catch(() => ({}));
    if (run && run.id !== previousRunId && run.status === "completed") return run;
  }
  throw new Error("시간이 오래 걸리고 있습니다. 몇 분 뒤 새로고침해 주세요.");
}

// 조직 자동 수집 결과(org_auto.js)를 data.js·metro.js 값 위에 덮어쓴다.
// base가 지금 값과 다르면 그 뒤에 사람이 직접 고친 것이므로 건드리지 않는다.
function applyOrgAuto(auto, root) {
  let applied = 0;
  for (const it of (auto && auto.items) || []) {
    let o = root;
    for (const k of it.path.slice(0, -1)) {
      o = o && (typeof k === "object" ? o.find(x => x[k.key] === k.is) : o[k]);
    }
    const last = it.path[it.path.length - 1];
    if (o && JSON.stringify(o[last]) === JSON.stringify(it.base)) { o[last] = it.value; applied++; }
  }
  return applied;
}
if (typeof module !== "undefined") module.exports = { applyOrgAuto };

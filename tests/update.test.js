// 실행: node --test tests/update.test.js
const test = require("node:test"), assert = require("node:assert");
const handler = require("../api/update.js");
const PW = "correct-horse-battery";
let runs, dispatched;
global.fetch = async (url, init) => {
  if (url.endsWith("/dispatches")) { dispatched.push(url); return { ok: true, status: 204 }; }
  const event = new URL(url).searchParams.get("event");
  return { ok: true, json: async () => ({ workflow_runs: runs.filter(r => !event || r.event === event) }) };
};
async function call(method, data = {}) {
  let out; const res = { setHeader() {}, status(c) { return { json(b) { out = { code: c, ...b }; } }; } };
  await handler({ method, body: data, query: data }, res); return out;
}
test.beforeEach(() => { runs = []; dispatched = []; process.env.GH_DISPATCH_TOKEN = "t"; process.env.UPDATE_PASSWORD = PW; });
const run = (status, conclusion, ago) => ({ id: 7, event: "workflow_dispatch", status, conclusion, created_at: new Date(Date.now() - ago).toISOString() });

test("맞는 비밀번호면 해당 워크플로만 실행", async () => {
  assert.equal((await call("POST", { scope: "org", password: PW })).code, 202);
  assert.match(dispatched[0], /org-update\.yml/);
});
test("틀린·빈 비밀번호는 실행 안 함", async () => {
  for (const password of ["x", "", undefined, { a: 1 }]) assert.equal((await call("POST", { scope: "org", password })).code, 401);
  assert.equal(dispatched.length, 0);
});
test("설정 없거나 짧은 비밀번호면 503", async () => {
  process.env.UPDATE_PASSWORD = "short"; assert.equal((await call("POST", { scope: "org", password: "short" })).code, 503);
});
test("알 수 없는 종류 거부", async () => {
  for (const scope of ["evil", "constructor", undefined]) assert.equal((await call("POST", { scope, password: PW })).code, 400);
});
test("진행 중 409, 방금 성공 429, 방금 실패는 재시도 허용", async () => {
  runs = [run("in_progress", null, 1e4)]; assert.equal((await call("POST", { scope: "org", password: PW })).code, 409);
  runs = [run("completed", "success", 1e4)]; assert.equal((await call("POST", { scope: "org", password: PW })).code, 429);
  runs = [run("completed", "failure", 1e4)]; assert.equal((await call("POST", { scope: "org", password: PW })).code, 202);
});
test("오전 8시를 기다리는 예약 실행은 버튼을 막지 않음", async () => {
  runs = [{ ...run("in_progress", null, 36e5), event: "schedule" }];
  assert.equal((await call("POST", { scope: "briefing", password: PW })).code, 202);
});
test("자동 수집값 적용: 사람이 고친 값은 보존", () => {
  const { applyOrgAuto } = require("../update-button.js");
  const root = { G: { pm: "가", ministers: [{ dept: "외교부", name: "나" }, { dept: "법무부", name: "직접수정" }] } };
  const at = (dept, base, value) => ({ path: ["G", "ministers", { key: "dept", is: dept }, "name"], base, value });
  assert.equal(applyOrgAuto({ items: [at("외교부", "나", "다"), at("법무부", "라", "마"), at("없는부", "a", "b")] }, root), 1);
  assert.deepEqual(root.G.ministers.map(m => m.name), ["다", "직접수정"]);
});

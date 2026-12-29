// 업데이트 버튼용 서버 함수 (Vercel).
//   POST {scope, password} → 비밀번호 확인 후 GitHub Actions 워크플로 실행
//   GET  ?scope=...        → 가장 최근 실행 상태
// 필요한 Vercel 환경변수(브라우저에는 절대 노출되지 않음):
//   GH_DISPATCH_TOKEN  이 저장소의 Actions 읽기/쓰기 권한만 가진 GitHub 토큰
//   UPDATE_PASSWORD    업데이트 버튼 비밀번호 (12자 이상)
const crypto = require("crypto");

const REPO = "hy9510-collab/party-briefing";
const WORKFLOWS = { briefing: "daily-update.yml", org: "org-update.yml" };
const COOLDOWN_MS = 5 * 60 * 1000;
const MIN_PASSWORD = 12;

const sha = s => crypto.createHash("sha256").update(String(s)).digest();
const samePassword = (a, b) => crypto.timingSafeEqual(sha(a), sha(b));

function github(path, init = {}) {
  return fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${path}`, {
    ...init,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${process.env.GH_DISPATCH_TOKEN}`,
      "User-Agent": "party-briefing-update",
      "X-GitHub-Api-Version": "2022-11-28",
    },
  });
}

// 버튼(수동)으로 시작한 실행만 본다. 예약 실행은 오전 8시까지 몇 시간씩 대기하므로 함께 세면 그동안 버튼이 막힌다.
async function latestRun(workflow) {
  const r = await github(`${workflow}/runs?branch=main&event=workflow_dispatch&per_page=1`);
  if (!r.ok) throw new Error(`GitHub 상태 조회 실패 (${r.status})`);
  const run = (await r.json()).workflow_runs[0];
  return run ? { id: run.id, status: run.status, conclusion: run.conclusion, createdAt: run.created_at } : null;
}

module.exports = async (req, res) => {
  const send = (code, body) => res.status(code).json(body);
  const post = req.method === "POST";
  if (!post && req.method !== "GET") return send(405, { error: "지원하지 않는 요청입니다." });

  const body = post && req.body && typeof req.body === "object" ? req.body : {};
  const scope = post ? body.scope : (req.query || {}).scope;
  if (!Object.hasOwn(WORKFLOWS, scope)) return send(400, { error: "알 수 없는 업데이트 종류입니다." });
  const workflow = WORKFLOWS[scope];

  const expected = process.env.UPDATE_PASSWORD || "";
  if (!process.env.GH_DISPATCH_TOKEN || expected.length < MIN_PASSWORD) {
    return send(503, { error: "업데이트 버튼 설정이 아직 끝나지 않았습니다. Vercel에 GH_DISPATCH_TOKEN과 12자 이상의 UPDATE_PASSWORD를 등록해 주세요." });
  }

  try {
    if (!post) {
      // 여러 명이 열어 둬도 GitHub 호출이 늘지 않도록 잠깐 캐시
      res.setHeader("Cache-Control", "public, s-maxage=5");
      return send(200, { run: await latestRun(workflow) });
    }
    res.setHeader("Cache-Control", "no-store");
    if (!samePassword(body.password || "", expected)) {
      await new Promise(ok => setTimeout(ok, 1000)); // 무작위 대입 지연
      return send(401, { error: "비밀번호가 맞지 않습니다." });
    }
    const last = await latestRun(workflow);
    if (last && last.status !== "completed") {
      return send(409, { error: "이미 업데이트가 진행 중입니다. 잠시만 기다려 주세요." });
    }
    if (last && last.conclusion === "success" && Date.now() - Date.parse(last.createdAt) < COOLDOWN_MS) {
      return send(429, { error: "방금 업데이트했습니다. 5분 뒤에 다시 눌러 주세요." });
    }
    const r = await github(`${workflow}/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main" }) });
    if (!r.ok) throw new Error(`GitHub 실행 요청 실패 (${r.status})`);
    return send(202, { previousRunId: last ? last.id : null });
  } catch (e) {
    console.error(e);
    return send(502, { error: "GitHub에 연결하지 못했습니다. 토큰이 만료됐는지 확인해 주세요." });
  }
};

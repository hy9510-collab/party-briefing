"""
매일 오전 8시(한국시간) 전에 자료가 올라가도록 실행 시점을 맞추는 스크립트.

GitHub 예약 실행은 몇 시간씩 늦게 시작되곤 한다(2026-12 실측 3~23시간).
그래서 전날 저녁부터 여러 번 예약해 두고, 일찍 시작된 실행이 오전 7시 50분까지
기다렸다가 수집한다. 나머지 실행은 할 일이 없으면 바로 끝난다.

- 수동 실행(workflow_dispatch): 기다리지 않고 바로 수집
- 오늘 아침 자료가 이미 있음: 건너뜀
- 오전 7시 50분이 지났는데 오늘 자료가 없음: 바로 수집
"""
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
COLLECT_AT = (7, 50)                      # 수집 시작 시각. 배포까지 몇 분 걸려 8시 조금 전에 시작
MAX_WAIT = timedelta(hours=5, minutes=30)  # GitHub 작업 1회 한도(6시간)보다 짧게
MD_PATH = os.path.join(os.path.dirname(__file__), "..", "정당정책_오늘내용.md")


def last_collected(md):
    """md 머리말에서 마지막 수집 시각을 읽는다."""
    m = re.search(r"^> 수집 시각: (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", md, re.M)
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    m = re.search(r"\((\d{4}-\d{2}-\d{2}) 기준\)", md)  # 수집 시각 줄이 없던 예전 형식
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=KST)
    return None


def decide(now, collected, manual=False, other_waiting=False):
    """(할 일, 기다릴 초). 할 일은 'run' 또는 'skip'."""
    if manual:
        return "run", 0
    target = now.replace(hour=COLLECT_AT[0], minute=COLLECT_AT[1], second=0, microsecond=0)
    if now >= target:
        return ("skip", 0) if collected and collected >= target else ("run", 0)
    wait = target - now
    if wait > MAX_WAIT or other_waiting:
        return "skip", 0
    return "run", int(wait.total_seconds())


def older_run_waiting():
    """먼저 시작해 기다리고 있는 같은 작업이 있으면 True. 확인에 실패하면 False(중복 실행이 누락보다 낫다)."""
    repo, run_id, token = (os.environ.get(k, "") for k in ("GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_TOKEN"))
    if not (repo and run_id and token):
        return False
    url = f"https://api.github.com/repos/{repo}/actions/workflows/daily-update.yml/runs?status=in_progress&per_page=50"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                               "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            runs = json.load(r).get("workflow_runs", [])
        return any(x["id"] < int(run_id) and x["event"] == "schedule" for x in runs)
    except Exception as e:
        print(f"[WARN] 다른 실행 확인 실패: {e}")
        return False


if __name__ == "__main__":
    now = datetime.now(KST)
    with open(MD_PATH, encoding="utf-8") as f:
        collected = last_collected(f.read())
    manual = os.environ.get("GITHUB_EVENT_NAME") != "schedule"
    action, wait = decide(now, collected, manual, not manual and older_run_waiting())
    print(f"현재 {now:%m-%d %H:%M}, 마지막 수집 {collected}, 판단 {action}, 대기 {wait // 60}분", flush=True)
    time.sleep(wait)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"action={action}\n")

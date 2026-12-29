"""
'조직 정보 업데이트' 버튼을 누르면 실행되는 스크립트 (.github/workflows/org-update.yml).
현직자를 다시 확인해 data.js·metro.js와 달라진 것만 org_auto.js에 적는다. 두 원본 파일은 고치지 않는다.

- 상임위원장: 열린국회정보 공식 API
- 총리·장관, 비서실장, 국회의장단, 정당 지도부, 시·도지사, 교육감, 경기 시장·군수: 위키백과
  (한곳에서 같은 형식으로 읽을 수 있는 공식 명단이 없어 위키백과를 쓴다)
- 자동 확인하지 않는 것: 차관, 약력, 직속위원회, 원내수석부대표, 지방의회 의장단·의석, 슬로건, 인구

장관과 시·도지사는 위키백과의 두 문서가 일치할 때만 바꾼다. 어긋나면 그대로 두고 화면에 알린다(hold).
출처 하나가 실패하면 그 출처의 지난 결과를 유지하고, 화면에 실패한 곳을 표시한다.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta

import requests

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "org_auto.js")
UA = {"User-Agent": "org-info-updater/1.0"}
PARTY = {"더불어민주당": "민", "국민의힘": "국", "조국혁신당": "조국", "진보당": "진", "개혁신당": "개", "무소속": "무",
         "기본소득당": "기본", "사회민주당": "사민", "정의당": "정의", "노동당": "노동"}
PAGES = ["이재명 정부의 국무위원", "대한민국 대통령비서실", "대한민국 국회", "더불어민주당", "국민의힘", "조국혁신당",
         "개혁신당", "이재명 정부", "틀:대한민국의 광역자치단체장", "광역지방자치단체장", "기초지방자치단체장", "대한민국의 교육감"]


# ── 가져오기 ──
def get(url, params):
    for _ in range(5):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=20)
        except requests.ConnectionError as e:
            print(f"  [재시도] {e.__class__.__name__}: {url}")
            time.sleep(2)
            continue
        if r.status_code not in (429, 503):
            r.raise_for_status()
            return r.json()
        wait = r.headers.get("Retry-After", "")
        time.sleep(min(int(wait) if wait.isdigit() else 10, 60) + 1)
    raise RuntimeError(f"5번 시도했지만 응답을 받지 못함: {url}")


def fetch_wiki():
    d = get("https://ko.wikipedia.org/w/api.php", {
        "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "redirects": 1,
        "format": "json", "formatversion": 2, "titles": "|".join(PAGES)})
    return {p["title"]: re.sub(r"(?s)<ref[^>/]*>.*?</ref>|<ref[^>]*/>|<!--.*?-->", "",
                               p["revisions"][0]["slots"]["main"]["content"])
            for p in d["query"]["pages"] if "revisions" in p}


def fetch_committee(name):
    api = "nxrvzonlafugpqjuh"  # 위원회 현황 정보. 인증키가 없으면 한 번에 5건까지라 위원회별로 조회
    d = get(f"https://open.assembly.go.kr/portal/openapi/{api}",
            {"Type": "json", "pIndex": 1, "pSize": 5, "COMMITTEE_NAME": name})
    rows = [r for r in d[api][1]["row"] if r["COMMITTEE_NAME"] == name] if api in d else []
    return rows[0].get("HG_NM") or "" if rows else ""


# ── 위키 문법 읽기 ──
def text(s):
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    return re.sub(r"<[^>]+>|''+", " ", s).strip()


def person(s):
    """이름만 뽑는다. 이름으로 보이지 않으면 None(→ 그 항목은 건드리지 않음)"""
    n = re.split(r"[(\s,]", text(s), maxsplit=1)[0]
    return n if re.fullmatch(r"[가-힣]{2,5}", n) else None


def field(page, *names):
    for n in names:
        m = re.search(rf"(?m)^\s*\|\s*{re.escape(n)}\s*=[ \t]*(.+)$", page)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def section(page, title):
    m = re.search(rf"(?m)^(==+) *{re.escape(title)} *==+\s*$", page)
    if not m:
        raise ValueError(f"'{title}' 항목이 없음")
    end = re.search(rf"(?m)^={{2,{len(m.group(1))}}}[^=]", page[m.end():])
    return page[m.end():m.end() + end.start()] if end else page[m.end():]


def rows(table):
    for line in table.split("\n"):
        if line.startswith("| [["):
            yield [text(c.strip().lstrip("|")) for c in line.split("||")]


# ── 원본과 비교 ──
class Diff:
    def __init__(self, source):
        self.source, self.items, self.seen, self.hold = source, [], 0, []

    def put(self, path, base, value):
        if base != value:
            self.items.append({"source": self.source, "path": path, "base": base, "value": value})

    def leader(self, path, base, name):
        """'이름 (설명)' 형식. 사람이 그대로면 설명을 살려 둔다. 바뀌었으면 True"""
        if not name:
            return False
        self.seen += 1
        if (base or "").split(" ")[0] == name:
            return False
        self.put(path, base, name)
        return True

    def agreed(self, label, a, b):
        """두 문서의 이름이 같을 때만 그 이름. 다르면 보류 목록에 적고 None"""
        if a and b and a != b:
            print(f"[보류] {label}: {a} / {b}")
            self.hold.append(label)
        return a if a == b else None

    def need(self, count):
        if self.seen < count:
            raise ValueError(f"{self.source}: {self.seen}건만 읽힘(최소 {count}건). 문서 형식이 바뀐 것으로 보임")
        return self


def by(key, value):
    return {"key": key, "is": value}


def cabinet(page):
    """국무위원 표 → {직위: (이름, 취임일)}. 한 줄에 두 사람씩 적힌 표도 읽는다"""
    found = {}
    for block in re.split(r"(?m)^!(?=\[\[)", page)[1:]:
        lines = [x for x in block.split("\n|-")[0].split("\n") if x]
        if len(lines) < 2:
            continue
        since = re.search(r"(?m)^\|\s*(\d+)년 (\d+)월 (\d+)일", block)
        since = "{}-{:02}-{:02}".format(*map(int, since.groups())) if since else ""
        post = re.sub(r" *\(.*\)$", "", text(lines[0])).split(" 겸 ")[-1]
        found[post] = (person(lines[1][1:]), since)
    return found


def check_government(d, wiki):
    out, G = Diff("정부"), d["GOVERNMENT"]
    found, other = cabinet(wiki["이재명 정부의 국무위원"]), cabinet(section(wiki["이재명 정부"], "국무위원"))

    def current(post):
        name, since = found.get(post, (None, ""))
        return out.agreed(post, name, other.get(post, (None, ""))[0]), since

    if out.leader(["GOVERNMENT", "pm"], G["pm"], current("국무총리")[0]):
        out.put(["GOVERNMENT", "pmPrev"], G.get("pmPrev"), "")
    for m in G["ministers"]:
        name, since = current(m["dept"] + " 장관")
        at = ["GOVERNMENT", "ministers", by("dept", m["dept"])]
        if out.leader(at + ["name"], m["name"], name):
            out.put(at + ["prev"], m.get("prev"), "")  # 전임자의 약력이 남지 않게
            out.put(at + ["since"], m.get("since"), since)
        vice = [v for v in m.get("vice", []) if v["n"] != name]  # 장관으로 승진한 차관
        out.put(at + ["vice"], m.get("vice", []), vice)
    return out.need(18)


def check_president(d, wiki):
    out, P = Diff("대통령비서실"), d["PRESIDENT"]
    if out.leader(["PRESIDENT", "chief"], P["chief"], person(field(wiki["대한민국 대통령비서실"], "기관장 성명"))):
        out.put(["PRESIDENT", "chiefPrev"], P.get("chiefPrev"), "")
    return out.need(1)


def check_assembly(d, wiki):
    out, A, page = Diff("국회의장단"), d["ASSEMBLY"], wiki["대한민국 국회"]
    out.leader(["ASSEMBLY", "speaker"], A["speaker"], person(field(page, "의장1")))
    vice = re.findall(r"([가-힣]{2,5}) *\(([가-힣]+)\)", text(field(page, "의장2")))
    if len(vice) == 2:
        out.seen += 1
        if any(n not in A["viceSpeakers"] for n, _ in vice):
            out.put(["ASSEMBLY", "viceSpeakers"], A["viceSpeakers"], "·".join(f"{n}({p})" for n, p in vice))
    return out.need(2)


def check_committees(d, _wiki):
    out = Diff("국회 상임위원장")
    for c in d["ASSEMBLY"]["committees"]:
        name = person(fetch_committee(c["name"]))
        if name:
            out.seen += 1
            if name not in c["head"]:
                out.put(["ASSEMBLY", "committees", by("name", c["name"]), "head"], c["head"], f"위원장 {name}")
        time.sleep(0.3)
    return out.need(12)


def check_parties(d, wiki):
    out = Diff("정당 지도부")
    for p in d["PARTIES"]:
        page, at = wiki[p["name"]], ["PARTIES", by("name", p["name"])]
        role = {field(page, f"지도자{i}_직명"): field(page, f"지도자{i}_이름") for i in range(1, 7)}
        role.pop("", None)
        head = person(field(page, "leader", "대표") or role.get("당대표", ""))
        floor = person(field(page, "원내대표") or role.get("원내대표", ""))
        acting = person(field(page, "비상대책위원장"))
        if not head and acting:
            out.seen += 1
            if acting not in p["leader"]:
                out.put(at + ["leader"], p["leader"], f"{acting} (비상대책위원장)")
        else:
            out.leader(at + ["leader"], p["leader"], head)
        out.leader(at + ["floorLeader"], p["floorLeader"], floor)
        for b in d["ASSEMBLY"]["negoBlocs"]:
            if b["party"] == p["name"] and floor and floor not in b["rep"]:
                out.put(["ASSEMBLY", "negoBlocs", by("party", p["name"]), "rep"], b["rep"], f"{floor} (원내대표)")
        sup = [text(x) for x in role.get("최고위원", "").split(", ") if person(x) and person(x) != "공석"]
        if len(sup) >= 2 and any(person(x) not in p["supremes"] for x in sup):
            out.put(at + ["supremes"], p["supremes"], ", ".join(sup))
            out.put(at + ["supremesNote"], p["supremesNote"], "자동 확인")
    return out.need(7)


def check_metro(d, wiki):
    out = Diff("시·도지사")
    found = {re.sub(r"(지사|장)$", "", r[0]): r for r in rows(section(wiki["광역지방자치단체장"], "현직 광역자치단체장"))}
    other = {re.sub(r"(지사|장)$", "", text(a)): person(b) for a, b in re.findall(
        r"(\[\[[^\]]*\]\]) (\[\[[^\]]*\]\]|\'\'공석\'\')", wiki["틀:대한민국의 광역자치단체장"])}
    for m in d["METRO"]:
        r = found.get(m["name"])
        name = out.agreed(m["name"], person(r[3]), other.get(m["name"])) if r and len(r) >= 4 else None
        if not name:
            continue
        at = ["METRO", by("name", m["name"])]
        out.leader(at + ["gov"], m["gov"], name)
        if r[2] in PARTY:
            out.put(at + ["govP"], m["govP"], PARTY[r[2]])
        if m["name"] == "경기도" and out.leader(["GYEONGGI", "gov"], d["GYEONGGI"]["gov"], name):
            out.put(["GYEONGGI", "slogan"], d["GYEONGGI"].get("slogan"), "")
    return out.need(12)


def check_education(d, wiki):
    out = Diff("교육감")
    found = {re.sub(r"교육감$", "", r[0]): r for r in rows(section(wiki["대한민국의 교육감"], "현직 교육감"))}
    for m in d["METRO"]:
        r = found.get(m["name"])
        if not r or len(r) < 3:
            continue
        out.leader(["METRO", by("name", m["name"]), "edu"], m["edu"], person(r[2]))
        if m["name"] == "경기도":
            E = d["GYEONGGI_EDU"]
            if out.leader(["GYEONGGI_EDU", "superintendent"], E["superintendent"], person(r[2])):
                out.put(["GYEONGGI_EDU", "slogan"], E.get("slogan"), "")
    return out.need(15)


def check_cities(d, wiki):
    out = Diff("경기 시장·군수")
    found = {re.sub(r"[장수]$", "", r[0]): r for r in rows(section(wiki["기초지방자치단체장"], "경기도"))}
    for c in d["GYEONGGI"]["cities"]:
        r = found.get(c["name"])
        name = person(r[3]) if r and len(r) >= 4 else None
        if not name:
            continue
        out.seen += 1
        at = ["GYEONGGI", "cities", by("name", c["name"])]
        if name != (c["elect"] or c["mayor"]):
            out.put(at + ["elect"], c["elect"], name)
            term = re.match(r"(\d)선", (r[4] if len(r) > 4 else "").replace("재선", "2선"))
            out.put(at + ["electTerm"], c.get("electTerm"), int(term.group(1)) if term else (0 if name == "공석" else 1))
            out.put(at + ["slogan"], c.get("slogan"), "")
        if r[2] in PARTY:
            out.put(at + ["pElect"], c["pElect"], PARTY[r[2]])
    return out.need(28)


CHECKS = {"국회 상임위원장": check_committees, "정부": check_government, "대통령비서실": check_president,
          "국회의장단": check_assembly, "정당 지도부": check_parties, "시·도지사": check_metro,
          "교육감": check_education, "경기 시장·군수": check_cities}


def load_js(*files):
    code = ("global.window={};" + "".join(f"require({json.dumps(os.path.join(ROOT, f))});" for f in files)
            + "process.stdout.write(JSON.stringify(window))")
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, check=True).stdout.decode("utf-8"))


def collect(data, wiki, previous):
    sources, items = [], []
    for name, check in CHECKS.items():
        try:
            result = check(data, wiki)
            items += result.items
            sources.append({"name": name, "ok": True, "hold": result.hold})
        except Exception as e:
            print(f"[실패] {name}: {e!r}")
            items += [i for i in previous if i["source"] == name]
            sources.append({"name": name, "ok": False})
    return sources, items


def main():
    data = load_js("data.js", "metro.js")
    previous = load_js("org_auto.js")["ORG_AUTO"]["items"]
    try:
        wiki = fetch_wiki()
    except Exception as e:
        print(f"[실패] 위키백과: {e!r}")
        wiki = {}
    sources, items = collect(data, wiki, previous)
    for i in items:
        where = " ".join(p["is"] if isinstance(p, dict) else p for p in i["path"])
        print(f"[변경] {where}: {i['base']!r} → {i['value']!r}")
    if not any(s["ok"] for s in sources):
        sys.exit("모든 출처에서 실패했습니다. 기존 자료를 그대로 둡니다.")
    now = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    body = json.dumps({"checked": now, "sources": sources, "items": items}, ensure_ascii=False, indent=1)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("// 자동 생성 파일: '조직 정보 업데이트' 버튼을 누르면 scraper/update_org.py 가 덮어씁니다. 직접 고치지 마세요.\n"
                f"window.ORG_AUTO = {body};\n")
    print(f"[완료] 출처 {sum(s['ok'] for s in sources)}/{len(sources)}곳 확인, 달라진 항목 {len(items)}건")


if __name__ == "__main__":
    main()

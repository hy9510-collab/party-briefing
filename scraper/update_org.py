"""
'조직 정보 업데이트' 버튼을 누르면 실행되는 스크립트 (.github/workflows/org-update.yml).
현직자를 다시 확인해 data.js·council.js·metro.js와 달라진 것만 org_auto.js에 적는다. 원본 파일은 고치지 않는다.

- 상임위원장: 열린국회정보 공식 API
- 지방의회 의석(시·도의회 16곳, 경기 시·군의회 31곳): 국회도서관 지방의정포털의 현직 의원 수
- 경기 시·군 인구: 행정안전부 주민등록 인구통계(가장 최근 달)
- 시·도의회 의장: 위키백과와 각 의회 홈페이지 대조
- 총리·장관·차관, 비서실장, 국회의장단, 정당 지도부, 시·도지사, 교육감, 경기 시장·군수: 위키백과
  (한곳에서 같은 형식으로 읽을 수 있는 공식 명단이 없어 위키백과를 쓴다)
- 자동 확인하지 않는 것: 약력, 직속위원회, 원내수석부대표, 시·도의회 부의장, 시·군의회 의장단, 의원 명단, 슬로건

교육감 성향은 metro.js의 EDU_LEAN(언론 보도 기준)을 우선하고, 교육감이 바뀐 곳만 위키백과 분류로 채운다.
장관·차관과 시·도지사는 위키백과의 두 문서가 일치할 때만 바꾼다. 어긋나면 그대로 두고 화면에 알린다(hold).
출처 하나가 실패하면 그 출처의 지난 결과를 유지하고, 화면에 실패한 곳을 표시한다.
"""
import csv
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

import requests

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "org_auto.js")
UA = {"User-Agent": "org-info-updater/1.0"}
PARTY = {"더불어민주당": "민", "국민의힘": "국", "조국혁신당": "조국", "진보당": "진", "개혁신당": "개", "무소속": "무",
         "기본소득당": "기본", "사회민주당": "사민", "정의당": "정의", "녹색정의당": "녹정", "노동당": "노동"}
PAGES = ["이재명 정부의 국무위원", "대한민국 대통령비서실", "대한민국 국회", "더불어민주당", "국민의힘", "조국혁신당",
         "개혁신당", "이재명 정부", "틀:대한민국의 광역자치단체장", "광역지방자치단체장", "기초지방자치단체장", "대한민국의 교육감"]
MINISTRIES = ["재정경제부", "기획예산처", "과학기술정보통신부", "교육부", "외교부", "통일부", "법무부", "국방부", "행정안전부",
              "국가보훈부", "문화체육관광부", "농림축산식품부", "산업통상부", "보건복지부", "기후에너지환경부", "고용노동부",
              "성평등가족부", "국토교통부", "해양수산부", "중소벤처기업부"]
VICE_PAGE = {"기획예산처": "대한민국 재정경제부 차관"}  # 기획예산처 차관은 재정경제부 차관 문서 안에 있음
PAGES += [f"대한민국 {m}" for m in MINISTRIES] + [f"대한민국 {m} 차관" for m in MINISTRIES if m not in VICE_PAGE]
PAGES += [f"{n}의회" for n in ["경기도", "서울특별시", "인천광역시", "강원특별자치도", "충청남도", "대전광역시", "충청북도",
                              "세종특별자치시", "부산광역시", "울산광역시", "대구광역시", "경상북도", "경상남도",
                              "전북특별자치도", "제주특별자치도", "전남광주통합특별시"]]
# 지방의정포털의 의회 번호. 응답에 적힌 의회 이름과 다시 맞춰 본다
COUNCIL_ID = {"경기도": "031001", "서울특별시": "002001", "인천광역시": "032001", "강원특별자치도": "033001",
              "충청남도": "041001", "대전광역시": "042001", "충청북도": "043001", "세종특별자치시": "044001",
              "부산광역시": "051001", "울산광역시": "052001", "대구광역시": "053001", "경상북도": "054001",
              "경상남도": "055001", "전북특별자치도": "063001", "제주특별자치도": "064001", "전남광주통합특별시": "065001"}
COUNCIL_ID.update({n: f"031{i:03}" for i, n in enumerate(
    "가평군 고양시 과천시 광명시 광주시 구리시 군포시 김포시 남양주시 동두천시 부천시 성남시 수원시 시흥시 안산시 안성시 "
    "안양시 양주시 양평군 여주시 연천군 오산시 용인시 의왕시 의정부시 이천시 파주시 평택시 포천시 하남시 화성시".split(), 2)})


# ── 가져오기 ──
BLOCKED = set()  # 접속이 막힌 사이트. GitHub 서버의 위치에 따라 국내 정부 사이트가 통째로 막히며, 기다려도 풀리지 않는다


def request(method, url, **kw):
    host = url.split("/")[2]
    for n in range(5):
        if host in BLOCKED:
            raise RuntimeError(f"접속이 막힌 사이트: {host}")
        try:
            r = requests.request(method, url, headers=UA, timeout=(8, 20), **kw)
        except (requests.ConnectionError, requests.Timeout) as e:
            if isinstance(e, requests.ConnectTimeout) and n >= 2:
                BLOCKED.add(host)
            print(f"  [재시도] {e.__class__.__name__}: {url}")
            time.sleep(2)
            continue
        if r.status_code not in (429, 503):
            r.raise_for_status()
            return r
        wait = r.headers.get("Retry-After", "")
        time.sleep(min(int(wait) if wait.isdigit() else 10, 60) + 1)
    raise RuntimeError(f"5번 시도했지만 응답을 받지 못함: {url}")


def get(url, params):
    return request("GET", url, params=params).json()


def fetch_wiki():
    found = {}
    for i in range(0, len(PAGES), 20):  # 한 번에 50개까지 되지만 응답이 커서 나눔
        d = get("https://ko.wikipedia.org/w/api.php", {
            "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "redirects": 1,
            "format": "json", "formatversion": 2, "titles": "|".join(PAGES[i:i + 20])})
        found.update({p["title"]: re.sub(r"(?s)<ref[^>/]*>.*?</ref>|<ref[^>]*/>|<!--.*?-->", "",
                                         p["revisions"][0]["slots"]["main"]["content"])
                      for p in d["query"]["pages"] if "revisions" in p})
    return found


def fetch_committee(name):
    api = "nxrvzonlafugpqjuh"  # 위원회 현황 정보. 인증키가 없으면 한 번에 5건까지라 위원회별로 조회
    d = get(f"https://open.assembly.go.kr/portal/openapi/{api}",
            {"Type": "json", "pIndex": 1, "pSize": 5, "COMMITTEE_NAME": name})
    rows = [r for r in d[api][1]["row"] if r["COMMITTEE_NAME"] == name] if api in d else []
    return rows[0].get("HG_NM") or "" if rows else ""


def fetch_council(council_id):
    return request("POST", "https://clik.nanet.go.kr/potal/search/searchList.do", data=[
        ("collection", "assemblyinfo"), ("searchSelect", "Y"), ("searchGubun", "pi"), ("page", 1), ("pageIndex", 1),
        ("sort", "SORT_RASMBLY_NUMPR/DESC,ASEMBY_NM/ASC"), ("pageSize", 10),
        ("piSearch", f"PQ@@MULTI_RASMBLY_ID@@{council_id}"), ("piSearch", "PQ@@ASEMBY_YN@@Y")]).text  # Y = 현직


def fetch_population(year, month):
    return request("POST", "https://jumin.mois.go.kr/downloadCsv.do?searchYearMonth=month&xlsStats=1", data={
        "sltOrgType": 2, "sltOrgLvl1": "4100000000", "sltOrgLvl2": "A", "gender": "gender", "genderPer": "genderPer",
        "generation": "generation", "sltUndefType": "", "searchYearStart": year, "searchMonthStart": f"{month:02}",
        "searchYearEnd": year, "searchMonthEnd": f"{month:02}", "sltOrderType": 1, "sltOrderValue": "ASC",
        "category": "month"}).content.decode("cp949")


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
    return out.need(18)


def check_vice(d, wiki):
    """부처 문서의 직책 칸과 '○○부 차관' 문서의 재임 중(날짜가 ~로 끝나는 줄) 명단이 일치할 때만 바꾼다"""
    out = Diff("차관")
    for m in d["GOVERNMENT"]["ministers"]:
        dept, before = m["dept"], m.get("vice", [])
        box = wiki[f"대한민국 {dept}"]
        serving = " ".join(text(r) for r in wiki[VICE_PAGE.get(dept, f"대한민국 {dept} 차관")].split("\n|-")
                           if re.search(r"(?m)^\|.*\d[일\d.]* *~ *$", r))
        role = {text(field(box, f"기관장{i} 직책")): person(field(box, f"기관장{i} 성명")) for i in range(2, 6)}
        minister = person(field(box, "기관장 성명"))
        after = []
        for v in before:
            head = v["r"].endswith("본부장")
            name = role.get("본부장" if head else re.sub(r"^(?=\d)", "제", v["r"]))
            out.seen += 1 if name else 0
            listed = v["n"] in serving or (head and name == v["n"])  # 본부장은 차관 문서에 없는 부처가 있음
            if name and name != v["n"] and name in serving and (not listed or v["n"] == minister):
                after.append({"r": v["r"], "n": name, "p": ""})  # 전임자의 약력이 남지 않게
            elif v["n"] == minister:
                continue  # 장관으로 승진했고 후임은 아직 확인되지 않음
            else:
                after.append(v)
                if not listed or (name and name != v["n"] and name in serving):
                    print(f"[보류] {dept} {v['r']}: {v['n']} / {name}")
                    out.hold.append(f"{dept} {v['r']}")
        out.put(["GOVERNMENT", "ministers", by("dept", dept), "vice"], before, after)
    return out.need(22)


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


LEANS = ("진보", "보수", "중도", "중도보수", "중도진보")


def check_education(d, wiki):
    out = Diff("교육감")
    found = {re.sub(r"교육감$", "", r[0]): r for r in rows(section(wiki["대한민국의 교육감"], "현직 교육감"))}
    for m in d["METRO"]:
        r = found.get(m["name"])
        if not r or len(r) < 3:
            continue
        name = person(r[2])
        out.leader(["METRO", by("name", m["name"]), "edu"], m["edu"], name)
        # 성향: 같은 사람이면 언론 보도로 확인해 둔 값을 지키고, 어긋나면 화면에 알린다. 사람이 바뀌면 위키백과 분류를 쓴다
        known, lean = d["EDU_LEAN"].get(m["name"]), r[1]
        if name and name != "공석" and lean in LEANS:
            if not known or known[0] != name:
                out.put(["EDU_LEAN", m["name"]], known, [name, lean, "위키백과"])
            elif known[1] != lean:
                out.hold.append(f"{m['name']} 교육감 성향({known[1]}/{lean})")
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


def seats(page, name):
    """지방의정포털 응답 → {정당 코드: 현직 의원 수}. 합계가 전체 인원과 다르거나 모르는 정당이 있으면 None"""
    if not re.search(rf'"MULTI_RASMBLY_ID":"\d+\^[^#"]*{name}의회#', page):
        raise ValueError(f"{name}의회 자료가 아님")
    total = int(re.search(r'id="totCnt" value="(\d+)"', page).group(1))
    count = [(p, int(n)) for p, n in re.findall(r"PPR\d+\^([^^@\"]+)\^(\d+)",
                                                re.search(r'"PPRTY_CODE":"([^"]*)"', page).group(1))]
    if not total or sum(n for _, n in count) != total or any(p not in PARTY for p, _ in count):
        print(f"[보류] {name}의회 의석: 전체 {total}, {count}")
        return None
    return {PARTY[p]: n for p, n in count}


def check_seats(d, _wiki):
    out = Diff("지방의회 의석")
    targets = [(m["name"], ["METRO", by("name", m["name"]), "council", "seats"], m["council"]["seats"]) for m in d["METRO"]]
    targets += [(c, ["GG_COUNCIL", c, "basic"], v["basic"]) for c, v in d["GG_COUNCIL"].items()]
    pool = ThreadPoolExecutor(4)
    try:
        pages = list(pool.map(lambda t: fetch_council(COUNCIL_ID[t[0]]), targets))
    finally:
        pool.shutdown(cancel_futures=True)  # 하나라도 실패하면 나머지를 기다리지 않음
    for (name, path, base), page in zip(targets, pages):
        now = seats(page, name)
        if now:
            out.seen += 1
            out.put(path, base, now)
        else:
            out.hold.append(f"{name}의회 의석")
    return out.need(40)


def check_chairs(d, wiki):
    """위키백과의 새 의장 이름이 의회 홈페이지 첫 화면에 있고 지금 이름은 없을 때만 바꾼다"""
    out = Diff("시·도의회 의장")
    for m in d["METRO"]:
        c, before = m["council"], m["council"]["chair"]
        name = person(field(wiki.get(c["name"], ""), "의장1"))
        if not name:
            continue
        out.seen += 1
        if name == before[0]:
            continue
        try:
            home = requests.get(c["home"], headers=UA, timeout=15).content.decode("utf-8", "replace")
        except requests.RequestException as e:
            print(f"[보류] {c['name']} 홈페이지: {e.__class__.__name__}")
            home = ""
        if before[0] in home and name not in home:
            continue  # 위키백과가 낡음
        if name in home and before[0] not in home:
            out.put(["METRO", by("name", m["name"]), "council", "chair"], before, [name, ""])
            out.hold.append(f"{c['name']} 부의장")  # 원구성이 바뀌었을 수 있어 사람이 확인해야 함
        else:
            print(f"[보류] {c['name']} 의장: {before[0]} / {name}")
            out.hold.append(f"{c['name']} 의장")
    return out.need(13)


def population(table):
    found = {}
    for r in csv.reader(table.splitlines()):
        m = re.match(r"경기도 (\S+[시군]) +\(", r[0]) if len(r) > 1 else None
        if m and r[1].replace(",", "").isdigit():
            found[m.group(1)] = int(r[1].replace(",", ""))
    return found


def check_population(d, _wiki):
    out, G = Diff("경기 시·군 인구"), d["GYEONGGI"]
    now = datetime.now(timezone(timedelta(hours=9)))
    month = now.year * 12 + now.month - 2  # 지난달. 월초에는 아직 공표되지 않아 한 달 더 앞을 본다
    for k in (month, month - 1):
        found = population(fetch_population(k // 12, k % 12 + 1))
        if len(found) == 31 and all(found.values()):
            break
    for c in G["cities"]:
        if found.get(c["name"]):
            out.seen += 1
            out.put(["GYEONGGI", "cities", by("name", c["name"]), "pop"], c["pop"], found[c["name"]])
    out.put(["GYEONGGI", "popAsof"], G["popAsof"], f"{k // 12}년 {k % 12 + 1}월")
    return out.need(31)


CHECKS = {"시·도의회 의장": check_chairs, "국회 상임위원장": check_committees, "정부": check_government, "차관": check_vice, "대통령비서실": check_president,
          "국회의장단": check_assembly, "정당 지도부": check_parties, "시·도지사": check_metro,
          "교육감": check_education, "경기 시장·군수": check_cities,
          "지방의회 의석": check_seats, "경기 시·군 인구": check_population}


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
    data = load_js("data.js", "council.js", "metro.js")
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
    if os.environ.get("GITHUB_OUTPUT"):  # 실패한 출처가 있으면 워크플로가 다른 서버에서 한 번 더 시도한다
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"failed={sum(not s['ok'] for s in sources)}\n")
    print(f"[완료] 출처 {sum(s['ok'] for s in sources)}/{len(sources)}곳 확인, 달라진 항목 {len(items)}건")


if __name__ == "__main__":
    main()

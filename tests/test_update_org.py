# 실행: python -m unittest tests/test_update_org.py
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))
import update_org as u

CABINET = """{| class="wikitable"
!직위
!이름
|-
![[대한민국 국무총리#x|국무총리]] (부의장)
|[[가나다]]
|[[파일:a.jpg|1px]]
|2026년 7월 1일~
![[대한민국 농림축산식품부 장관|농림축산식품부 장관]]
|[[라마바 (정치인)|라마바]]
|
|유임
|-
![[대한민국 경제부총리|경제부총리]] 겸 [[대한민국 재정경제부 장관|재정경제부 장관]]
|''공석''
|
|
|-
|}"""


class T(unittest.TestCase):
    def test_cabinet(self):
        self.assertEqual(u.cabinet(CABINET), {"국무총리": ("가나다", "2026-07-01"),
                         "농림축산식품부 장관": ("라마바", ""), "재정경제부 장관": ("공석", "")})

    def test_metro_conflict_is_held(self):
        names = ["서울특별시", "부산광역시"] + [f"{c}도" for c in "가나다라마바사아자차카"]
        title = lambda n: n[:-1] + "도지사" if n.endswith("도") else n + "장"
        table = "== 현직 광역자치단체장 ==\n" + "\n|-\n".join(
            f'| [[{title(n)}]] || style="x: {{{{색|a}}}}" | || [[국민의힘]] || [[홍길동 (1960년)|홍길동]] || 재선' for n in names) + "\n== 역대 ==\n| [[서울특별시장]] || a || b || [[옛사람]]"
        box = "<br />\n".join(f"[[{title(n)}]] [[{'김철수' if n == '부산광역시' else '홍길동'}]]" for n in names)
        d = {"METRO": [{"name": n, "gov": "이전", "govP": "국"} for n in names], "GYEONGGI": {"gov": ""}}
        r = u.check_metro(d, {"광역지방자치단체장": table, "틀:대한민국의 광역자치단체장": box})
        self.assertEqual(r.hold, ["부산광역시"])
        self.assertEqual(len(r.items), 12)
        self.assertNotIn("부산광역시", str(r.items))

    def test_failed_source_keeps_previous(self):
        old = [{"source": "정부", "path": ["GOVERNMENT", "pm"], "base": "a", "value": "b"}]
        saved, u.CHECKS = u.CHECKS, {"정부": u.check_government}
        try:
            sources, items = u.collect({}, {}, old)
        finally:
            u.CHECKS = saved
        self.assertEqual((sources, items), ([{"name": "정부", "ok": False}], old))

    def test_vice(self):
        box = "|기관장 성명 = 장관님\n|기관장2 직책 = [[x|제1차관]]\n|기관장2 성명 = [[새사람]]\n|기관장3 직책 = 제2차관\n|기관장3 성명 = 낡은이"
        page = "{|\n|-\n| [[새사람]]\n| 2026년 1월 2일~\n|-\n| 그대로\n| 2025.7.14~ \n|-\n| [[낡은이]]\n| 2020년 1월 1일~2021년 1월 1일\n|}"
        def run(first, second, minister="장관님"):
            wiki = {f"대한민국 {u.MINISTRIES[0]}": box.replace("장관님", minister), f"대한민국 {u.MINISTRIES[0]} 차관": page}
            d = {"GOVERNMENT": {"ministers": [{"dept": u.MINISTRIES[0], "vice": [{"r": "1차관", "n": first, "p": "약력"}, {"r": "2차관", "n": second, "p": "약력"}]}]}}
            saved, u.Diff.need = u.Diff.need, lambda self, _: self
            try:
                return u.check_vice(d, wiki)
            finally:
                u.Diff.need = saved
        r = run("옛사람", "그대로")  # 두 문서가 일치하면 바꾸고, 정보상자만 낡았으면 그대로
        self.assertEqual([v["n"] for v in r.items[0]["value"]], ["새사람", "그대로"])
        self.assertEqual((r.items[0]["value"][0]["p"], r.hold), ("", []))
        r = run("새사람", "모르는이")  # 어느 쪽도 뒷받침하지 않으면 보류
        self.assertEqual((r.items, r.hold), ([], [u.MINISTRIES[0] + " 2차관"]))
        r = run("새사람", "승진자", "승진자")
        self.assertEqual([v["n"] for v in r.items[0]["value"]], ["새사람"])

    def test_education_lean(self):
        names = [f"{c}도" for c in "가나다라마바사아자차카타파하거너"]
        row = lambda n, lean, who: f"| [[{n}교육감]] || {lean} || [[{who}]] || "
        lines = {n: ("진보", "홍길동") for n in names}
        lines["나도"], lines["다도"], lines["라도"] = ("중도", "홍길동"), ("보수", "새사람"), ("", "새사람")
        page = "== 현직 교육감 ==\n" + "\n|-\n".join(row(n, *v) for n, v in lines.items())
        d = {"METRO": [{"name": n, "edu": "홍길동"} for n in names], "EDU_LEAN": {n: ["홍길동", "진보"] for n in names}}
        r = u.check_education(d, {"대한민국의 교육감": page})
        self.assertEqual(r.hold, ["나도 교육감 성향(진보/중도)"])
        self.assertEqual([i["value"] for i in r.items], ["새사람", ["새사람", "보수", "위키백과"], "새사람"])

    def test_seats(self):
        page = '"PPRTY_CODE":"PPR045^더불어민주당^21@PPR095^국민의힘^15@PPR096^진보당^1","MULTI_RASMBLY_ID":"031014^경기도 수원시의회#A^37" id="totCnt" value="{}"'
        self.assertEqual(u.seats(page.format(37), "수원시"), {"민": 21, "국": 15, "진": 1})
        self.assertIsNone(u.seats(page.format(38), "수원시"))
        self.assertIsNone(u.seats(page.format(37).replace("진보당", "새정당"), "수원시"))
        with self.assertRaises(ValueError):
            u.seats(page.format(37), "용인시")

    def test_population(self):
        table = '"행정구역","총인구수"\n"경기도  (4100000000)","13,784,340"\n"경기도 수원시 (4111000000)","1,186,468"\n"경기도 수원시 장안구 (4111100000)","269,675"\n"경기도 양평군 (4183000000)","126,000"'
        self.assertEqual(u.population(table), {"수원시": 1186468, "양평군": 126000})

    def test_blocked_site_is_skipped(self):
        calls = []
        def fake(*a, **k):
            calls.append(a)
            raise u.requests.ConnectTimeout()
        saved, u.requests.request, sleep, u.time.sleep = u.requests.request, fake, u.time.sleep, lambda _: None
        try:
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    u.request("GET", "https://blocked.example/a")
        finally:
            u.requests.request, u.time.sleep = saved, sleep
        self.assertEqual(len(calls), 3)

    def test_person(self):
        self.assertEqual([u.person(x) for x in ("[[이재준 (1965년)|이재준]](수석)", "''공석''", "", "2026")], ["이재준", "공석", None, None])


if __name__ == "__main__":
    unittest.main()

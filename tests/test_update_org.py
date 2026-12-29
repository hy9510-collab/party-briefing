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

    def test_person(self):
        self.assertEqual([u.person(x) for x in ("[[이재준 (1965년)|이재준]](수석)", "''공석''", "", "2026")], ["이재준", "공석", None, None])


if __name__ == "__main__":
    unittest.main()

"""계산·파싱 규칙 테스트 (네트워크 없이 실행).

GitHub Actions가 매번 수집 전에 먼저 실행합니다. 실제 API 대신 tests/fixtures의 응답 예시와
정답을 알고 만든 합성 자료로, 파싱·요약·시차 탐지가 맞게 동작하는지만 확인합니다.
"""
import json
import math
import random
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import analysis  # noqa: E402
import common  # noqa: E402
import dashboard  # noqa: E402
import kosis  # noqa: E402
import macro  # noqa: E402
import readme  # noqa: E402
import rtms  # noqa: E402

CFG = common.settings()


class RtmsParse(unittest.TestCase):
    def test_new_api_tags(self):
        items, total = rtms.parse_response((FIX / "rtms_page.xml").read_bytes())
        self.assertEqual(total, 4)
        rows = [rtms.normalize(i) for i in items]
        self.assertEqual([r["contract"] for r in rows], ["new", "renewal", "new", "untyped"])
        self.assertEqual([r["kind"] for r in rows], ["rent", "rent", "jeonse", "rent"])
        self.assertEqual(rows[0]["deposit"], 10000.0)  # 쉼표 제거
        self.assertAlmostEqual(rows[0]["area"], 59.9)

    def test_legacy_korean_tags(self):
        items, total = rtms.parse_response((FIX / "rtms_legacy.xml").read_bytes())
        r = rtms.normalize(items[0])
        self.assertEqual((total, r["deposit"], r["monthly_rent"], r["contract"]), (1, 20000.0, 80.0, "untyped"))

    def test_gateway_error(self):
        with self.assertRaises(common.ApiError) as cm:
            rtms.parse_response((FIX / "rtms_error.xml").read_bytes())
        self.assertIn("SERVICE_KEY_IS_NOT_REGISTERED_ERROR", str(cm.exception))

    def test_summarize_excludes_renewal_and_jeonse(self):
        items, _ = rtms.parse_response((FIX / "rtms_page.xml").read_bytes())
        s = rtms.summarize([rtms.normalize(i) for i in items], 0.05)
        self.assertEqual((s["n_all"], s["n_rent"], s["n_jeonse"], s["n_rent_renewal"], s["n_rent_untyped"]), (4, 3, 1, 1, 1))
        # 시장 월세 = 신규(150만/59.9㎡) + 구분 없음(100만/40㎡). 중앙값은 둘의 평균
        expected = (150 / 59.9 + 100 / 40) / 2
        self.assertAlmostEqual(s["median_rent_m2"], round(expected, 5), places=5)
        conv = sorted([(150 + 10000 * 0.05 / 12) / 59.9, (100 + 5000 * 0.05 / 12) / 40])
        self.assertAlmostEqual(s["median_conv_rent_m2"], round(sum(conv) / 2, 5), places=5)
        self.assertAlmostEqual(s["share_rent"], 0.75)


class RtmsPlanAndCollect(unittest.TestCase):
    def test_plan_backlog_newest_first(self):
        cfg = dict(CFG["rent"], start_month="2025-09")
        months, due = rtms.plan_months(cfg, {"done": {}}, today=date(2026, 1, 15))
        self.assertEqual(months, ["2025-12", "2025-11", "2025-10", "2025-09"])  # 이번 달(1월)은 빼고 최근 달부터
        self.assertTrue(due)

    def test_plan_refresh_recent_when_due(self):
        cfg = dict(CFG["rent"], start_month="2025-09")
        done = {m: {} for m in ("2025-09", "2025-10", "2025-11", "2025-12")}
        months, _ = rtms.plan_months(cfg, {"done": done, "last_refresh": "2025-12-01"}, today=date(2026, 1, 15))
        self.assertEqual(months, ["2025-12", "2025-11", "2025-10"])
        months, due = rtms.plan_months(cfg, {"done": done, "last_refresh": "2026-01-10"}, today=date(2026, 1, 15))
        self.assertEqual((months, due), ([], False))

    def test_collect_writes_summaries_and_respects_budget(self):
        page = (FIX / "rtms_page.xml").read_bytes()
        calls = []
        orig = rtms.http_get
        rtms.http_get = lambda url, params, **kw: calls.append(params) or page
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            saved = (rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE)
            rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE = tmp / "gu.csv", tmp / "city.csv", tmp / "state.json"
            try:
                cfg = dict(CFG["rent"], start_month="2025-10", max_calls_per_run=70)
                changed = rtms.collect("TESTKEY", cfg, today=date(2026, 1, 15))
                # 한 달 = 25개 구 → 예산 70회로는 두 달(50회)까지만, 셋째 달은 다음 실행으로
                self.assertEqual(changed, ["2025-12", "2025-11"])
                self.assertEqual(len(calls), 50)
                city = common.read_csv(rtms.CITY_FILE)
                self.assertEqual([r["month"] for r in city], ["2025-11", "2025-12"])
                self.assertEqual(city[0]["n_all"], str(4 * 25))
                self.assertEqual(len(common.read_csv(rtms.GU_FILE)), 50)
                state = common.load_json(rtms.STATE_FILE)
                self.assertEqual(sorted(state["done"]), ["2025-11", "2025-12"])
                self.assertNotIn("TESTKEY", rtms.STATE_FILE.read_text() + rtms.CITY_FILE.read_text())
            finally:
                rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE = saved
                rtms.http_get = orig

    def _collect_with_clock(self, cfg, minutes_per_call):
        """가짜 시계로 collect 실행: 호출 한 번마다 minutes_per_call분이 흐릅니다."""
        page = (FIX / "rtms_page.xml").read_bytes()
        clock, calls = {"t": 0.0}, []

        def fake_get(url, params, **kw):
            calls.append(params)
            clock["t"] += minutes_per_call * 60
            return page

        saved = (rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE, rtms.http_get, rtms.time)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE = tmp / "gu.csv", tmp / "city.csv", tmp / "state.json"
            rtms.http_get = fake_get
            rtms.time = types.SimpleNamespace(monotonic=lambda: clock["t"])
            try:
                changed = rtms.collect("TESTKEY", cfg, today=date(2026, 1, 15))
                state = common.load_json(rtms.STATE_FILE, {"done": {}})
            finally:
                rtms.GU_FILE, rtms.CITY_FILE, rtms.STATE_FILE, rtms.http_get, rtms.time = saved
        return changed, calls, state

    def test_collect_stops_before_time_limit(self):
        # 한 달(25개 구)에 25분 → 한도 60분이면 두 달(50분) 뒤, 셋째 달은 75분이 될 것이라 시작하지 않습니다.
        cfg = dict(CFG["rent"], start_month="2025-09", max_calls_per_run=1000, max_minutes_per_run=60)
        changed, calls, state = self._collect_with_clock(cfg, minutes_per_call=1)
        self.assertEqual(changed, ["2025-12", "2025-11"])
        self.assertEqual(len(calls), 50)
        self.assertEqual(sorted(state["done"]), ["2025-11", "2025-12"])

    def test_collect_drops_month_cut_by_time_limit(self):
        # 한도 10분: 첫 달을 시작했지만 10개 구에서 시간이 다 됨 → 그 달은 저장하지 않고 다음 실행에서 처음부터
        cfg = dict(CFG["rent"], start_month="2025-09", max_calls_per_run=1000, max_minutes_per_run=10)
        changed, calls, state = self._collect_with_clock(cfg, minutes_per_call=1)
        self.assertEqual((changed, len(calls), state["done"]), ([], 10, {}))


class KosisAndMacro(unittest.TestCase):
    def test_kosis_picks_total_and_dwelling_units(self):
        rows = json.loads((FIX / "kosis.json").read_text(encoding="utf-8"))
        series, meta = kosis.parse_rows(rows, "호")
        self.assertEqual(series[("서울", "2024-01")], 1000)  # '계'만 사용 (400+600을 또 더하지 않음)
        self.assertEqual(series[("부산", "2024-02")], 500)
        self.assertEqual(series[("전국", "2024-01")], 9000)
        self.assertEqual((meta["item"], meta["unit"]), ("호수", "호"))

    def test_kosis_sums_when_no_total(self):
        rows = [r for r in json.loads((FIX / "kosis.json").read_text(encoding="utf-8")) if r["C2_NM"] != "계"]
        series, meta = kosis.parse_rows(rows, "호")
        self.assertEqual(series[("서울", "2024-01")], 1000)  # 400 + 600
        self.assertEqual(meta["other_dims"]["C2_NM"], "합산")

    def test_region_names(self):
        self.assertEqual([kosis.norm_region(n) for n in ("서울특별시", "강원특별자치도", "전라북도", "경기", "수도권")],
                         ["서울", "강원", "전북", "경기", None])

    def test_ecos(self):
        data = {"StatisticSearch": {"list_total_count": 2, "row": [{"TIME": "202401", "DATA_VALUE": "3.5"}, {"TIME": "202402", "DATA_VALUE": "3.5"}]}}
        self.assertEqual(macro.parse_ecos(data), {"2024-01": 3.5, "2024-02": 3.5})
        with self.assertRaises(common.ApiError):
            macro.parse_ecos({"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})


def synthetic(lag=30, noise=0.002, seed=7):
    """착공 변화율 x와, x를 lag개월 늦게 뒤집어 따라가는 월세 상승률 g를 만듭니다."""
    rng = random.Random(seed)
    months = common.month_range("2011-01", "2026-10")
    x = {}
    level = 0.0
    for m in months:
        level = 0.85 * level + rng.gauss(0, 0.1)
        x[m] = level
    g = {m: -0.3 * x[common.add_months(m, -lag)] + rng.gauss(0, noise)
         for m in months if common.add_months(m, -lag) in x}
    return x, g


class Analysis(unittest.TestCase):
    def test_basics(self):
        s = {"2024-01": 100.0, "2025-01": 110.0}
        self.assertAlmostEqual(analysis.pct_change(s)["2025-01"], 0.10)
        r = analysis.rolling_sum({m: 1.0 for m in common.month_range("2024-01", "2024-12")})
        self.assertEqual(r, {"2024-12": 12.0})
        self.assertAlmostEqual(analysis.pearson([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertIsNone(analysis.pearson([1, 1, 1], [1, 2, 3]))

    def test_ccf_recovers_planted_lag(self):
        x, g = synthetic(lag=30)
        rows = analysis.ccf(x, g, 72, 36)
        best = analysis.best_negative(rows)
        self.assertEqual(best["lag"], 30)
        self.assertLess(best["r"], -0.95)

    def test_perm_test_small_p_for_real_signal(self):
        x, g = synthetic(lag=12)
        p = analysis.perm_test(x, g, 24, 36, 99, seed=1)
        self.assertLessEqual(p, 0.05)

    def test_perm_test_large_p_without_relation(self):
        x, _ = synthetic(lag=12, seed=7)
        _, g_other = synthetic(lag=12, seed=99)  # 다른 난수로 만든, x와 무관한 계열
        p = analysis.perm_test(x, g_other, 24, 36, 99, seed=1)
        self.assertGreater(p, 0.05)

    def test_surrogate_keeps_spectrum(self):
        x, _ = synthetic(lag=12)
        months = analysis.longest_run(x)
        vals = [x[m] for m in months]
        gen = analysis.PhaseSurrogate(vals)
        fake = gen.draw(random.Random(5))
        self.assertAlmostEqual(sum(fake) / len(fake), sum(vals) / len(vals), places=9)
        var = lambda v: sum((a - sum(v) / len(v)) ** 2 for a in v) / len(v)  # noqa: E731
        self.assertAlmostEqual(var(fake), var(vals), places=6)  # 진폭 스펙트럼이 같으면 분산도 같음

    def test_ols(self):
        X = [[1.0, float(i)] for i in range(20)]
        y = [2.0 + 0.5 * i for i in range(20)]
        fit = analysis.ols(X, y)
        self.assertAlmostEqual(fit["beta"][0], 2.0, places=6)
        self.assertAlmostEqual(fit["beta"][1], 0.5, places=6)
        self.assertAlmostEqual(fit["r2"], 1.0, places=6)


class EndToEnd(unittest.TestCase):
    def test_insufficient_without_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = analysis.DATA
            analysis.DATA = Path(tmp)
            try:
                res = analysis.run(CFG)
            finally:
                analysis.DATA = saved
        self.assertEqual(res["status"], "insufficient")
        self.assertIn("부족", res["reason"])

    def test_run_on_synthetic_files(self):
        """착공 12개월 합의 전년비가 24개월 뒤 월세 상승률을 뒤집어 따라가도록 만든 자료로 전체 흐름 확인."""
        rng = random.Random(3)
        months = common.month_range("2011-01", "2026-10")
        starts = {}
        level = 0.0
        for m in months:
            level = 0.9 * level + rng.gauss(0, 0.15)
            starts[m] = 6000 * math.exp(level)
        x = analysis.pct_change(analysis.rolling_sum(starts))
        rent = {}
        for i, m in enumerate(months):
            prev = rent.get(common.add_months(m, -12))
            xm = x.get(common.add_months(m, -24))
            rent[m] = 2.0 if prev is None or xm is None else prev * (1 + 0.03 - 0.2 * xm + rng.gauss(0, 0.002))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            common.write_csv(tmp / "rent" / "seoul_monthly.csv",
                             [{"month": m, "median_conv_rent_m2": v, "share_rent": 0.5, "n_rent": 1000} for m, v in rent.items()],
                             ["month", "median_conv_rent_m2", "share_rent", "n_rent"])
            common.write_csv(tmp / "supply" / "starts_monthly.csv",
                             [{"month": m, "region": "서울", "value": v} for m, v in starts.items()], ["month", "region", "value"])
            saved = analysis.DATA
            analysis.DATA = tmp
            try:
                cfg = json.loads(json.dumps(CFG))
                cfg["analysis"]["permutations"] = 49
                res = analysis.run(cfg)
            finally:
                analysis.DATA = saved
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["best"]["lag"], 24)
        self.assertLess(res["best"]["r"], -0.5)
        self.assertIsNotNone(res["oos"])
        self.assertEqual(res["oos"]["lag"], 24)


class Outputs(unittest.TestCase):
    def test_readme_only_auto_zone_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "README.md"
            p.write_text("앞\n<!-- AUTO:SUMMARY:START -->\n옛 내용\n<!-- AUTO:SUMMARY:END -->\n뒤\n", encoding="utf-8")
            saved = readme.README
            readme.README = p
            try:
                readme.update({"status": "insufficient", "reason": "자료가 아직 부족합니다", "inputs": {}}, {"done": 3, "total": 190})
            finally:
                readme.README = saved
            text = p.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("앞\n") and text.endswith("뒤\n"))
        self.assertIn("3/190개월", text)
        self.assertNotIn("옛 내용", text)

    def test_dashboard_escapes_script_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = dashboard.OUT
            dashboard.OUT = Path(tmp) / "index.html"
            try:
                dashboard.build({"status": "insufficient", "reason": "</script> 테스트", "inputs": {}, "series": {}}, {"done": 0, "total": 1}, 0.05)
                html = dashboard.OUT.read_text(encoding="utf-8")
            finally:
                dashboard.OUT = saved
        self.assertNotIn("</script> 테스트", html)
        self.assertIn("<\\/script> 테스트", html)

    def test_keys_are_unquoted_and_masked(self):
        import os
        os.environ["TEST_KEY_X"] = "ab%2Bcd%3D%3D"
        try:
            self.assertEqual(common.env_key("TEST_KEY_X"), "ab+cd==")
        finally:
            del os.environ["TEST_KEY_X"]
        self.assertEqual(common.mask("url?serviceKey=ab%2Bcd%3D%3D failed", "ab+cd=="), "url?serviceKey=*** failed")


class SeoulValidation(unittest.TestCase):
    def test_partial_scan_removes_rate(self):
        rng = random.Random(42)
        months = [common.add_months("2010-01", i) for i in range(100)]
        rate = {m:rng.random() for m in months}
        x = {m:rng.random() for m in months}
        y = {m:5*rate[m]-2*x[months[i-3]] for i,m in enumerate(months) if i>=3}
        scan = analysis.partial_scan(x,y,rate,6,36)
        self.assertEqual(analysis.best_negative(scan)["lag"],3)
        self.assertAlmostEqual(analysis.best_negative(scan)["r"],-1)
        self.assertEqual(len({r["n"] for r in scan}),1)

    def test_hac_exact_fit(self):
        X = [[1.,float(i)] for i in range(40)]
        f = analysis.hac_fit(X,[3-2*i for i in range(40)])
        self.assertAlmostEqual(f["terms"][1]["coef"],-2)
        self.assertAlmostEqual(f["terms"][1]["hac_se"],0)

if __name__ == "__main__":
    unittest.main()

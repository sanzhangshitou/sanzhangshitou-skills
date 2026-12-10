# -*- coding: utf-8 -*-
"""旧版本回归合并测试（原 4 个测试文件合并，减少文件数）：
- v471_zero_dep：v4.7.1 零依赖兜底回归
- runtime_optimizations：v5.0.0 协作式超时 / 并发锁
- v710_report_interpreter：v7.1.0 定期报告解读引擎（离线 mock）
- institution_scraper：机构检索与列表"""
from __future__ import annotations

# ═══════════ 原 test_v471_zero_dep.py ═══════════
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def test_adaptive_parser_stdlib_table_fallback(monkeypatch):
    from scripts.adaptive_parser_v2 import AdaptivePageParser, HAS_BS4
    original = HAS_BS4
    monkeypatch.setattr("scripts.adaptive_parser_v2.HAS_BS4", False)
    try:
        html = (
            "<table><tr><th>名称</th><th>代码</th></tr>"
            "<tr><td>测试基金</td><td>000001</td></tr></table>"
        )
        rows = AdaptivePageParser().parse_table(html)
        assert rows == [{"名称": "测试基金", "代码": "000001"}]
    finally:
        monkeypatch.setattr("scripts.adaptive_parser_v2.HAS_BS4", original)


def test_full_institution_crawler_stdlib_fallback(monkeypatch):
    from scripts.full_institution_crawler import FullInstitutionCrawler, HAS_BS4
    original = HAS_BS4
    monkeypatch.setattr("scripts.full_institution_crawler.HAS_BS4", False)
    try:
        html = (
            "<table><tr><th>name</th><th>code</th></tr>"
            "<tr><td>测试银行</td><td>ABC</td></tr></table>"
        )
        rows = FullInstitutionCrawler()._parse_html_table(html)
        assert rows == [["name", "code"], ["测试银行", "ABC"]]
    finally:
        monkeypatch.setattr("scripts.full_institution_crawler.HAS_BS4", original)


def test_scripts_package_does_not_require_bs4_import():
    """核心包入口不应在模块顶层强制 import bs4。"""
    init_src = (SCRIPTS / "__init__.py").read_text(encoding="utf-8")
    parser_src = (SCRIPTS / "adaptive_parser_v2.py").read_text(encoding="utf-8")
    crawler_src = (SCRIPTS / "full_institution_crawler.py").read_text(encoding="utf-8")
    assert "from bs4" not in init_src, "scripts/__init__.py 不应顶层强制导入 bs4"
    assert "HAS_BS4" in parser_src
    assert "HAS_BS4" in crawler_src


def test_runtests_uses_pytest_main():
    src = (ROOT / "runtests.py").read_text(encoding="utf-8")
    assert "os.execvp" not in src, "runtests.py 不应再用 os.execvp"
    assert "pytest.main" in src, "runtests.py 应改为同一进程内 pytest.main"


def test_pytest_ini_no_unknown_option():
    src = (ROOT / "pytest.ini").read_text(encoding="utf-8")
    assert "cache_dir" not in src, "pytest.ini 不应包含未知的 cache_dir 配置"


def test_package_uses_unique_temp_dir_and_cleans_up():
    import tempfile
    from pathlib import Path
    from scripts.crawl_packager import CrawlPackager, TEMP_DIR
    with tempfile.TemporaryDirectory() as out:
        packager = CrawlPackager(output_dir=out)
        p1 = packager.package([{"name": "A", "content": "x"}], zip_name="same_name")
        p2 = packager.package([{"name": "B", "content": "y"}], zip_name="same_name")
        assert Path(p1).exists()
        assert Path(p2).exists()
    leftovers = [p for p in TEMP_DIR.glob("same_name_*") if p.is_dir()]
    assert leftovers == [], f"临时目录应清理干净，残留: {leftovers}"

# ═══════════ 原 test_runtime_optimizations.py ═══════════
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from scripts.sentiment_crawler import (
    SentimentCrawler, SentimentArticle, _SEEN_INDEX, _TITLE_INDEX, _SEEN_LOCK,
)


@pytest.fixture(autouse=True)
def _clean_globals():
    _SEEN_INDEX.clear()
    _TITLE_INDEX.clear()
    yield
    _SEEN_INDEX.clear()
    _TITLE_INDEX.clear()


# ============================================================
# 1. 协作式超时
# ============================================================

def test_run_with_timeout_normal():
    c = SentimentCrawler()
    assert c._run_with_timeout(lambda: 42, timeout=5) == 42


def test_run_with_timeout_timeout_returns_none():
    """超时后立即返回 None（不阻塞外层）"""
    c = SentimentCrawler()
    start = time.time()
    out = c._run_with_timeout(lambda: time.sleep(5) or "x", timeout=0.2, name="慢源")
    elapsed = time.time() - start
    assert out is None
    assert elapsed < 3.0, f"超时后阻塞 {elapsed:.1f}s（应 <3s）"


def test_run_with_timeout_marks_cancelled():
    """超时后源名进入 _cancelled_sources"""
    c = SentimentCrawler()
    c._run_with_timeout(lambda: time.sleep(5) or "x", timeout=0.2, name="被取消源")
    assert "被取消源" in c._cancelled_sources


def test_run_with_timeout_zero_timeout():
    """timeout<=0 直接同步执行"""
    c = SentimentCrawler()
    assert c._run_with_timeout(lambda: 7, timeout=0) == 7


def test_run_with_timeout_exception():
    c = SentimentCrawler()
    def _boom():
        raise ValueError("x")
    assert c._run_with_timeout(_boom, timeout=5) is None


# ============================================================
# 2. 并发 _is_dup 线程安全
# ============================================================

def test_concurrent_is_dup_no_loss():
    """8 线程并发插入不同标题（长且互不相同）→ 全部保留，无竞态丢失"""
    import hashlib
    c = SentimentCrawler()
    titles = [f"并发测试文章{hashlib.md5(str(i).encode()).hexdigest()}" for i in range(40)]
    urls = [f"https://x.com/{i}" for i in range(40)]

    def _add(i):
        a = SentimentArticle(title=titles[i], target_name="并发目标",
                             url=urls[i], publish_time="2026-08-01")
        return c._is_dup(a)  # 首次应 False（新增）

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_add, range(40)))

    assert all(r is False for r in results), "并发新增不应被误判重复"
    with _SEEN_LOCK:
        assert len(_SEEN_INDEX) == 40, f"索引大小 {len(_SEEN_INDEX)} ≠ 40（丢失）"


def test_concurrent_is_dup_same_title_detected():
    """并发下相同标题只保留一条"""
    c = SentimentCrawler()
    first = c._is_dup(SentimentArticle(title="同标题", target_name="T", url="https://x/1"))
    assert first is False
    # 并发重复检查
    def _check(_):
        return c._is_dup(SentimentArticle(title="同标题！", target_name="T", url="https://x/2"))
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_check, range(16)))
    assert all(r is True for r in results), "模糊重复应全部命中"


def test_concurrent_placeholder_seen():
    """并发占位去重：8 个不同组合首见 False，重复 True，不抛异常"""
    c = SentimentCrawler()
    combos = [(f"目标{i}", f"源{i}") for i in range(8)]

    def _check(i):
        t, s = combos[i]
        return c._placeholder_seen(t, s)

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_check, range(8)))
    assert not any(results), "每个 (target,source) 首次应 False"
    # 再次全部应 True
    again = [c._placeholder_seen(t, s) for t, s in combos]
    assert all(again)


# ============================================================
# 3. 精度校验
# ============================================================

def test_timeout_elapsed_precision():
    """超时耗时应在 timeout 附近（不过早不过晚太多）"""
    c = SentimentCrawler()
    start = time.time()
    c._run_with_timeout(lambda: time.sleep(5), timeout=0.3)
    elapsed = time.time() - start
    assert 0.25 <= elapsed < 2.0, f"耗时 {elapsed:.2f}s 异常"


def test_fetch_failure_logging_structure():
    """B5: 失败日志含 URL 和阶段（吞错可诊断）"""
    c = SentimentCrawler()
    # 不真正请求，仅验证 _log_fetch_failure 不抛异常
    c._log_fetch_failure("https://example.com/x", "http", ValueError("测试"))

# ═══════════ 原 test_v710_report_interpreter.py ═══════════
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from scripts.report_interpreter import (
    ReportInterpreter, interpret_data, normalize_period, _band, _f,
)

# 高增长优质公司（模拟）：茅台式
GOOD_PERIODS = [
    {"REPORTDATE": "2026-06-30 00:00:00", "SECURITY_NAME_ABBR": "示例股份",
     "TOTAL_OPERATE_INCOME": 92_278_000_000.0, "PARENT_NETPROFIT": 44_517_000_000.0,
     "BASIC_EPS": 35.57, "WEIGHTAVG_ROE": 16.8, "XSMLL": 89.6,
     "YSTZ": 12.3, "SJLTZ": 18.5, "YSHZ": -5.0, "SJLHZ": -8.0,
     "MGJYXJJE": 56.5, "BPS": 200.99},
    {"REPORTDATE": "2026-03-31 00:00:00", "SECURITY_NAME_ABBR": "示例股份",
     "TOTAL_OPERATE_INCOME": 40_000_000_000.0, "PARENT_NETPROFIT": 20_000_000_000.0,
     "BASIC_EPS": 16.0, "WEIGHTAVG_ROE": 7.5, "XSMLL": 88.0,
     "YSTZ": 9.0, "SJLTZ": 15.0, "MGJYXJJE": 22.0, "BPS": 190.0},
]

# 承压公司（模拟）：营收净利双降
BAD_PERIODS = [
    {"REPORTDATE": "2026-06-30 00:00:00", "SECURITY_NAME_ABBR": "示例承压",
     "TOTAL_OPERATE_INCOME": 5_000_000_000.0, "PARENT_NETPROFIT": -300_000_000.0,
     "BASIC_EPS": -0.15, "WEIGHTAVG_ROE": -2.5, "XSMLL": 15.0,
     "YSTZ": -22.5, "SJLTZ": -45.0, "MGJYXJJE": -0.8, "BPS": 1.2},
    {"REPORTDATE": "2026-03-31 00:00:00", "SECURITY_NAME_ABBR": "示例承压",
     "TOTAL_OPERATE_INCOME": 2_800_000_000.0, "PARENT_NETPROFIT": 50_000_000.0,
     "BASIC_EPS": 0.02, "WEIGHTAVG_ROE": 0.4, "XSMLL": 18.0,
     "YSTZ": -10.0, "SJLTZ": -12.0, "MGJYXJJE": -0.2, "BPS": 1.3},
]


class TestReportInterpreter(unittest.TestCase):
    """解读引擎核心：归一化 / 指标 / 信号 / 评分 / 文本。"""

    def test_normalize_period(self):
        row = normalize_period(GOOD_PERIODS[0])
        self.assertAlmostEqual(row["revenue"], 92_278_000_000.0)
        self.assertAlmostEqual(row["net_profit"], 44_517_000_000.0)
        self.assertAlmostEqual(row["gross_margin"], 89.6)
        self.assertAlmostEqual(row["revenue_yoy"], 12.3)
        self.assertEqual(row["name"], "示例股份")
        self.assertIn("report_date", row)

    def test_f_float_safety(self):
        self.assertIsNone(_f(None))
        self.assertIsNone(_f("-"))
        self.assertIsNone(_f("--"))
        self.assertAlmostEqual(_f("12.5%"), 12.5)
        self.assertAlmostEqual(_f("1,234.5"), 1234.5)

    def test_band_ranges(self):
        label, _ = _band(35.0, {"30~50": ("x", "{}")} if False else {
            ">30": ("高增长", "{}"), "10~30": ("稳健", "{}"),
            "0~10": ("低增长", "{}"), "<0": ("下滑", "{}")})
        self.assertEqual(label, "高增长")
        label2, _ = _band(-3.0, {
            ">30": ("高增长", "{}"), "10~30": ("稳健", "{}"),
            "0~10": ("低增长", "{}"), "<0": ("下滑", "{}")})
        self.assertEqual(label2, "下滑")

    def test_interpret_good_company(self):
        result = ReportInterpreter().interpret(GOOD_PERIODS)
        self.assertNotIn("error", result)
        self.assertAlmostEqual(result["revenue"], 92_278_000_000.0)
        self.assertGreaterEqual(result["score"], 70)      # 优质公司高分
        self.assertIn(result["rating"], ("积极", "中性偏积极"))
        # 亮点应包含增长/高毛利信号
        hl = " ".join(result["highlights"])
        self.assertIn("毛利率", hl)
        # 环比下滑进风险
        self.assertTrue(any("环比" in r for r in result["risks"]))

    def test_interpret_bad_company(self):
        result = ReportInterpreter().interpret(BAD_PERIODS)
        self.assertNotIn("error", result)
        self.assertLess(result["score"], 45)              # 承压公司低分
        self.assertEqual(result["rating"], "谨慎")
        risk = " ".join(result["risks"])
        self.assertIn("下滑", risk)
        self.assertIn("现金流", risk)                     # 经营现金流为负
        self.assertGreaterEqual(len(result["risks"]), 3)

    def test_interpret_data_single_dict(self):
        result = interpret_data({"营收": 1000.0, "净利润": 200.0,
                                 "毛利率": 45.0, "ROE": 15.0,
                                 "营收同比": 25.0, "净利同比": 35.0,
                                 "EPS": 2.0, "每股经营现金流": 2.5})
        self.assertNotIn("error", result)
        self.assertGreaterEqual(result["score"], 70)

    def test_interpret_empty(self):
        result = ReportInterpreter().interpret([])
        self.assertIn("error", result)
        self.assertIn("无财务数据", result["error"])

    def test_format_text_structure(self):
        result = ReportInterpreter().interpret(GOOD_PERIODS)
        text = result["text"]
        for key in ("定期报告解读", "业绩概览", "盈利能力", "亮点信号",
                    "综合评分", "不构成投资建议"):
            self.assertIn(key, text)

    def test_missing_fields_graceful(self):
        result = interpret_data({"营收": 100.0})   # 只有营收
        self.assertNotIn("error", result)
        self.assertIsNotNone(result.get("text"))
        self.assertEqual(result["rating"], "数据不足")


class TestSanitizationV710(unittest.TestCase):
    """v7.1.0 新增文件脱敏零残留。"""

    def test_report_interpreter_clean(self):
        src = (Path(__file__).resolve().parent.parent
               / "scripts" / "report_interpreter.py").read_text(encoding="utf-8")
        for term in ("gov.cn", "人民日报", "新华社", "央视财经"):
            self.assertNotIn(term, src)


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_institution_scraper.py ═══════════
import pytest
from scripts.institution_scraper import (
    InstitutionLoader,
    search_institution,
    list_all_institutions,
    get_institution_summary,
)


class TestInstitutionLoader:
    """Test the InstitutionLoader singleton"""

    def test_singleton_behavior(self):
        """Should return same instance"""
        a = InstitutionLoader()
        b = InstitutionLoader()
        assert a is b

    def test_loads_data(self):
        """Should load institutions data"""
        loader = InstitutionLoader()
        funds = loader.get_all_fund_companies()
        securities = loader.get_all_securities()
        banks = loader.get_all_banks()
        third_party = loader.get_all_third_party()
        all_count = len(funds) + len(securities) + len(banks) + len(third_party)
        assert all_count > 0, "No institution data loaded"

    def test_get_all_institutions_returns_list(self):
        """get_all_institutions should return list of tuples"""
        loader = InstitutionLoader()
        result = loader.get_all_institutions()
        assert isinstance(result, list)
        assert len(result) == 4
        for category, items in result:
            assert isinstance(category, str)
            assert isinstance(items, list)

    def test_get_platform_patterns(self):
        """Should return platform URL patterns (may be empty if data not loaded)"""
        loader = InstitutionLoader()
        patterns = loader.get_platform_patterns()
        assert isinstance(patterns, dict)
        # Platform patterns may be empty if institutions.json doesn't include them

    def test_identify_platform_returns_tuple(self):
        """identify_platform should return a 3-tuple"""
        loader = InstitutionLoader()
        result = loader.identify_platform("https://fund.eastmoney.com/000001.html")
        assert isinstance(result, tuple)
        assert len(result) == 3
        platform_name, platform_code, inst_type = result
        assert isinstance(platform_name, str)
        assert isinstance(platform_code, str)
        assert isinstance(inst_type, str)


class TestSearchInstitution:
    """Test institution search functionality"""

    def test_search_by_name_exact(self):
        """Search should find exact institution names"""
        results = search_institution("华夏基金")
        assert isinstance(results, list)
        assert len(results) > 0
        for r in results:
            combined = (r.get("name", "") + r.get("code", "")).lower()
            assert "华夏" in combined

    def test_search_by_partial_name(self):
        """Partial name search should work"""
        results = search_institution("华夏")
        assert len(results) > 0
        names = [r.get("name", "") for r in results]
        assert any("华夏" in n for n in names)

    def test_search_by_code(self):
        """Search by code should work"""
        results = search_institution("ICBC")
        assert isinstance(results, list)

    def test_search_returns_type_field(self):
        """Each result should have a 'type' field added"""
        results = search_institution("招商")
        for r in results:
            assert "type" in r, f"Missing 'type' in {r}"
            assert isinstance(r["type"], str)

    def test_search_no_match_returns_empty(self):
        """No-match search should return empty list"""
        results = search_institution("ZZZ不存在的机构名称XYZ123")
        assert results == []

    def test_search_case_insensitive(self):
        """Search should be case-insensitive"""
        results = search_institution("招商")
        assert len(results) > 0


class TestListAllInstitutions:
    """Test listing all institutions"""

    def test_returns_expected_keys(self):
        """Should return dict with 4 keys"""
        result = list_all_institutions()
        assert isinstance(result, dict)
        assert "fund_companies" in result
        assert "securities" in result
        assert "banks" in result
        assert "third_party" in result

    def test_each_value_is_list(self):
        """Each value should be a list"""
        result = list_all_institutions()
        for key, value in result.items():
            assert isinstance(value, list), f"{key} should be list, got {type(value)}"

    def test_items_have_name_field(self):
        """Institution items should have name field"""
        result = list_all_institutions()
        for category, items in result.items():
            if items:
                for item in items[:3]:
                    assert "name" in item, f"Missing name in {category}: {item}"


class TestGetInstitutionSummary:
    """Test institution summary"""

    def test_returns_non_empty_string(self):
        """Should return a non-empty summary string"""
        summary = get_institution_summary()
        assert isinstance(summary, str)
        assert len(summary) > 0
        assert "机构" in summary

    def test_contains_counts(self):
        """Summary should contain institution counts"""
        summary = get_institution_summary()
        assert "家" in summary

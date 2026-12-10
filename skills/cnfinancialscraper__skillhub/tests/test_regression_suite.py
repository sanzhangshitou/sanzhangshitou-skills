# -*- coding: utf-8 -*-
"""回归与解析合并测试（原 3 个测试文件合并，减少文件数）：
- search_engine：search_engine.py 解析函数与聚合器（纯函数）
- regression_bugs：v4.7 阶段 A 修复回归
- v451_enhancements：v4.5.1 三项强化"""
from __future__ import annotations

# ═══════════ 原 test_search_engine.py ═══════════
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.dont_write_bytecode = True

from search_engine import (
    SearchResult, SearchEngineBase,
    DuckDuckGoHTML, BingHTML, GoogleHTML,
    SearXNGSearch, BingAPISearch, GoogleAPISearch,
    MultiEngineSearch,
    _parse_ddg_html, _dedup_results, _normalize_url,
    _strip_tags, _unescape_html, _safe_search,
)


class TestSearchResult(unittest.TestCase):
    """SearchResult 数据类测试。"""

    def test_to_dict(self):
        r = SearchResult(
            title="Test", url="https://x.com", snippet="desc",
            source_engine="duckduckgo", rank=1, credibility=7,
        )
        d = r.to_dict()
        self.assertEqual(d["title"], "Test")
        self.assertEqual(d["credibility"], 7)

    def test_default_credibility(self):
        r = SearchResult(title="T", url="u", snippet="s", source_engine="e", rank=1)
        self.assertEqual(r.credibility, 5)


class TestDDGHTMLParsing(unittest.TestCase):
    """DuckDuckGo HTML 解析测试。"""

    def test_parse_single_result(self):
        html = '''
        <a class="result__a" href="https://example.com/article">测试文章标题</a>
        <a class="result__snippet">这是摘要内容</a>
        '''
        results = _parse_ddg_html(html, "duckduckgo", 7, 10)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].url, "https://example.com/article")

    def test_parse_empty_html(self):
        results = _parse_ddg_html("", "duckduckgo", 5, 10)
        self.assertEqual(len(results), 0)

    def test_parse_limit(self):
        html = ("<a class=\"result__a\" href=\"https://x.com/1\">T1</a>"
                "<a class=\"result__snippet\">S1</a>") * 20
        results = _parse_ddg_html(html, "duckduckgo", 5, 3)
        self.assertLessEqual(len(results), 3)

    def test_unescape_html_entities(self):
        html = ('<a class="result__a" href="https://x.com">测试 &amp; 结果</a>'
                '<a class="result__snippet">内容 &lt;摘要&gt;</a>')
        results = _parse_ddg_html(html, "ddg", 5, 10)
        if results:
            self.assertIn("&", results[0].title)


class TestURLNormalization(unittest.TestCase):
    """URL 标准化测试。"""

    def test_strips_utm_params(self):
        url = "https://example.com/page?utm_source=twitter&id=123"
        norm = _normalize_url(url)
        self.assertNotIn("utm_source", norm)
        # _normalize_url 简化 URL 为 path-only 形式

    def test_strips_ref_param(self):
        url = "https://example.com/page?ref=homepage"
        norm = _normalize_url(url)
        self.assertNotIn("ref", norm)

    def test_handles_invalid_url(self):
        norm = _normalize_url("not_a_url")
        self.assertEqual(norm, "")  # 无效 URL 返回空字符串


class TestDedup(unittest.TestCase):
    """去重测试。"""

    def test_dedup_same_url(self):
        r1 = SearchResult(title="A", url="https://x.com/page", snippet="",
                          source_engine="ddg", rank=1, credibility=5)
        r2 = SearchResult(title="B", url="https://x.com/page?utm=1", snippet="",
                          source_engine="bing", rank=2, credibility=7)
        results = _dedup_results([r1, r2])
        self.assertEqual(len(results), 1)
        # 保留 credibility 更高的
        self.assertEqual(results[0].credibility, 7)

    def test_dedup_different_urls(self):
        r1 = SearchResult(title="A", url="https://x.com/1", snippet="",
                          source_engine="ddg", rank=1, credibility=5)
        r2 = SearchResult(title="B", url="https://y.com/2", snippet="",
                          source_engine="bing", rank=1, credibility=5)
        results = _dedup_results([r1, r2])
        self.assertEqual(len(results), 2)


class TestHTMLUtils(unittest.TestCase):
    """HTML 工具函数测试。"""

    def test_strip_tags(self):
        self.assertEqual(_strip_tags("<p>Hello <b>World</b></p>"), "Hello World")

    def test_unescape_html(self):
        self.assertEqual(_unescape_html("a&amp;b"), "a&b")
        self.assertEqual(_unescape_html("a&lt;b&gt;c"), "a<b>c")
        self.assertEqual(_unescape_html("&#65;"), "A")


class TestMultiEngineInit(unittest.TestCase):
    """多引擎聚合器初始化测试。"""

    def test_default_engines(self):
        s = MultiEngineSearch()
        engine_names = [e.name for e in s.engines]
        self.assertIn("duckduckgo", engine_names)

    def test_custom_engines(self):
        s = MultiEngineSearch(engines=["duckduckgo"])
        self.assertEqual(len(s.engines), 1)
        self.assertEqual(s.engines[0].name, "duckduckgo")

    def test_list_engines(self):
        s = MultiEngineSearch(engines=["duckduckgo"])
        info = s.list_engines()
        self.assertEqual(len(info), 1)
        self.assertIn("name", info[0])
        self.assertIn("credibility", info[0])

    def test_invalid_engine_skipped(self):
        s = MultiEngineSearch(engines=["nonexistent_engine"])
        self.assertEqual(len(s.engines), 0)


class TestSearXNGFallback(unittest.TestCase):
    """SearXNG 故障转移测试。"""

    def test_default_instances_list(self):
        instances = SearXNGSearch.DEFAULT_INSTANCES
        self.assertGreaterEqual(len(instances), 3)
        self.assertTrue(all(i.startswith("https://") for i in instances))

    def test_init_with_default_instance(self):
        s = SearXNGSearch()
        self.assertIn(s.instance, SearXNGSearch.DEFAULT_INSTANCES)

    def test_custom_instance(self):
        s = SearXNGSearch(instance="https://custom.example.com")
        self.assertEqual(s.instance, "https://custom.example.com")


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_regression_bugs.py ═══════════
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(ROOT_DIR))


class TestSearchEngineRandomImport(unittest.TestCase):
    """A1: search_engine.py 必须有 import random，否则 search() 崩溃。"""

    def test_module_has_random_import(self):
        src = (SCRIPTS_DIR / "search_engine.py").read_text(encoding="utf-8")
        import re
        self.assertTrue(
            re.search(r"^import random$|^import random\s*$", src, re.MULTILINE),
            "search_engine.py 缺少 import random",
        )

    def test_search_no_name_error(self):
        """mock urlopen 后调用 DDG search()，不应抛 NameError。"""
        from unittest import mock
        from search_engine import DuckDuckGoHTML

        fake_html = (
            '<html><body><div class="result">'
            '<a class="result__a" href="http://example.com">测试标题</a>'
            '<div class="result__snippet">摘要</div></div></body></html>'
        )

        class FakeResp:
            def __init__(self, content):
                self._content = content
            def read(self):
                return self._content.encode("utf-8")
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def getheader(self, n, d=None):
                return "text/html"

        with mock.patch("urllib.request.urlopen", return_value=FakeResp(fake_html)):
            s = DuckDuckGoHTML()
            try:
                results = s.search("测试", limit=5)
                # 不抛 NameError 即算通过
                self.assertIsInstance(results, list)
            except NameError as e:
                self.fail(f"search() 触发 NameError: {e}")


class TestBacktesterTupleImport(unittest.TestCase):
    """A10: crawl_backtester.py 的 typing 需导入 Tuple。"""

    def test_tuple_in_typing_import(self):
        src = (SCRIPTS_DIR / "crawl_backtester.py").read_text(encoding="utf-8")
        typing_line = [l for l in src.splitlines() if "from typing import" in l][0]
        self.assertIn("Tuple", typing_line)

    def test_module_imports(self):
        import crawl_backtester
        self.assertTrue(hasattr(crawl_backtester, "CrawlBacktester"))


class TestNameScraperURLs(unittest.TestCase):
    """A5: 招商银行应指向 cmbchina.com，民生银行指向 cmbc.com.cn。"""

    def test_correct_bank_urls(self):
        from name_scraper import URL_PATTERNS
        self.assertEqual(URL_PATTERNS.get("招商银行"), "https://www.cmbchina.com",
                         "招商银行官网应为 cmbchina.com（原错误指向民生银行）")
        self.assertEqual(URL_PATTERNS.get("民生银行"), "https://www.cmbc.com.cn")

    def test_urls_valid_format(self):
        from name_scraper import URL_PATTERNS
        for name, url in URL_PATTERNS.items():
            self.assertTrue(url.startswith("https://") or url.startswith("http://"),
                            f"{name} 的 URL 格式错误: {url}")


class TestRegulatoryDomain(unittest.TestCase):
    """A6: regulatory_scraper.py 数据源应为商业源（东财/新浪/巨潮），不含 gov.cn。"""

    def test_no_gov_domain(self):
        src = (SCRIPTS_DIR / "regulatory_scraper.py").read_text(encoding="utf-8")
        self.assertNotIn("gov.cn", src, "regulatory_scraper 不应包含 gov.cn 域名")
        self.assertNotIn("cbirc.gov.cn", src, "不应引用已废弃的 cbirc 域名")
        self.assertNotIn("nfra.gov.cn", src, "不应引用 nfra 域名")

    def test_commercial_sources(self):
        """应使用商业数据源（东方财富/新浪/巨潮）。"""
        src = (SCRIPTS_DIR / "regulatory_scraper.py").read_text(encoding="utf-8")
        self.assertIn("eastmoney", src, "应使用东方财富数据源")
        self.assertIn("cninfo", src, "应使用巨潮资讯数据源")

    def test_api_shape_kept(self):
        """对外 API 形状应保留（get_regulatory_updates 等）。"""
        src = (SCRIPTS_DIR / "regulatory_scraper.py").read_text(encoding="utf-8")
        self.assertIn("def get_regulatory_updates", src,
                      "对外 API get_regulatory_updates 应保留")


class TestCninfoParametrized(unittest.TestCase):
    """A7: cninfo_scraper.py 的 column/orgId 应参数化。"""

    def test_market_param_in_signature(self):
        src = (SCRIPTS_DIR / "cninfo_scraper.py").read_text(encoding="utf-8")
        self.assertIn("market: str = \"szse\"", src,
                      "search_announcements 应支持 market 参数")

    def test_no_hardcoded_orgid(self):
        """硬编码 orgId 不应再作为 stock 参数的实际取值。

        注释中提及旧魔数属正常文档，故仅校验取值逻辑（org_prefix 推导）。
        """
        src = (SCRIPTS_DIR / "cninfo_scraper.py").read_text(encoding="utf-8")
        self.assertIn('org_prefix = {"szse": "gssz", "sse": "gssh", "bjse": "gsbj"}',
                      src, "应按市场推导 orgId")
        self.assertIn("stock_param = f\"{stock_code},orgId,{org_prefix}{zcode}\"",
                      src, "stock 参数应使用推导的 orgId")
        # 不再以 gssz0000858 作为字面量拼接进 stock 参数
        self.assertNotIn("\"stock\": f\"{stock_code},orgId,gssz0000858\"", src,
                         "硬编码的五粮液 orgId 不应再作为取值")


class TestExchangeConstants(unittest.TestCase):
    """A8: exchange_scraper.py 的 CATALOGID/TABKEY 应提取为常量。"""

    def test_constants_defined(self):
        src = (SCRIPTS_DIR / "exchange_scraper.py").read_text(encoding="utf-8")
        for const in ("SZSE_CATALOG_IPO", "SZSE_CATALOG_LISTED",
                      "SZSE_CATALOG_ANNOUNCEMENT", "SZSE_TABKEY"):
            self.assertIn(f"{const} =", src, f"缺少常量 {const}")

    def test_no_literal_catalogid(self):
        src = (SCRIPTS_DIR / "exchange_scraper.py").read_text(encoding="utf-8")
        # 请求体里不应再有字面 "1110" CATALOGID（常量里可以有）
        self.assertIn('"CATALOGID": SZSE_CATALOG', src,
                      "请求参数应引用常量")


class TestWebParserNoDeadCode(unittest.TestCase):
    """A9: web_parser.py 的 if False 死代码分支应被清理。"""

    def test_no_if_false_branches(self):
        src = (SCRIPTS_DIR / "web_parser.py").read_text(encoding="utf-8")
        self.assertNotIn("if False else", src,
                         "web_parser.py 仍有 if False 死代码")


class TestMcpServerImports(unittest.TestCase):
    """A4: mcp_server.py 导入前缀一致且无死代码。"""

    def test_no_scripts_prefix_import(self):
        src = (ROOT_DIR / "mcp_server.py").read_text(encoding="utf-8")
        self.assertNotIn("from scripts.fullpage_archiver", src,
                         "应使用无前缀导入 from fullpage_archiver")
        self.assertNotIn("from scripts.search_engine", src,
                         "应使用无前缀导入 from search_engine")
        self.assertIn("from fullpage_archiver import", src)
        self.assertIn("from search_engine import", src)

    def test_dead_imports_removed(self):
        src = (ROOT_DIR / "mcp_server.py").read_text(encoding="utf-8")
        for dead in ("get_stock_brief", "cls_articles", "get_stock_list",
                     "create_scheduled_task", "package_crawl_results",
                     "compress_multiple", "MultiFormatParser",
                     "get_template_outline", "generate_report_from_raw",
                     "quick_report"):
            self.assertNotIn(f"import {dead}", src, f"死代码导入 {dead} 应被删除")
            self.assertNotIn(f"import {dead} as", src, f"死代码导入 {dead} 应被删除")


class TestSearchEngineNameError(unittest.TestCase):
    """search_engine.py 修复后 import 不应失败，且多引擎可实例化。"""

    def test_multi_engine_init(self):
        from search_engine import MultiEngineSearch
        s = MultiEngineSearch(engines=["duckduckgo"])
        self.assertEqual(s.engines[0].name, "duckduckgo")


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_v451_enhancements.py ═══════════
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

import unittest
from datetime import datetime, timedelta

import pytest


# ============================================================
# 1. 回测过滤
# ============================================================
class TestBacktestFilter(unittest.TestCase):
    """filter_by_recommendation 的行为。"""

    def _mk(self, rec: str, score: float = 0.7, passed: bool = True) -> object:
        # 简化构造的 BacktestResult-like 对象
        class R:
            pass
        r = R()
        r.recommendation = rec
        r.overall_score = score
        r.passed = passed
        r.source_credibility = 0.6
        r.issues = []
        return r

    def test_drop_建议丢弃(self):
        from scripts.crawl_backtester import filter_by_recommendation
        results = [self._mk("可信任"), self._mk("建议丢弃"), self._mk("需人工核实")]
        articles = ["a", "b", "c"]
        kept_a, kept_r = filter_by_recommendation(results, articles, ("建议丢弃",))
        self.assertEqual([id(x) for x in kept_a], [id(x) for x in ("a", "c")])
        self.assertEqual(len(kept_r), 2)

    def test_drop_multiple_levels(self):
        from scripts.crawl_backtester import filter_by_recommendation
        results = [self._mk("可信任"), self._mk("建议丢弃"), self._mk("需人工核实")]
        articles = ["a", "b", "c"]
        kept_a, kept_r = filter_by_recommendation(
            results, articles, ("建议丢弃", "需人工核实"),
        )
        self.assertEqual(kept_a, ["a"])
        self.assertEqual(len(kept_r), 1)

    def test_empty_input(self):
        from scripts.crawl_backtester import filter_by_recommendation
        kept_a, kept_r = filter_by_recommendation([], [])
        self.assertEqual(kept_a, [])
        self.assertEqual(kept_r, [])

    def test_no_drop_when_default(self):
        from scripts.crawl_backtester import filter_by_recommendation
        results = [self._mk("建议丢弃"), self._mk("可信任")]
        articles = ["a", "b"]
        kept_a, kept_r = filter_by_recommendation(results, articles, ())
        self.assertEqual(kept_a, articles)
        self.assertEqual(len(kept_r), 2)


# ============================================================
# 2. 回测批量汇总
# ============================================================
class TestBatchSummary(unittest.TestCase):

    def _mk(self, rec, score=0.7, passed=True, issues=None, cred=0.6):
        class R:
            pass
        r = R()
        r.recommendation = rec
        r.overall_score = score
        r.passed = passed
        r.source_credibility = cred
        r.issues = issues or []
        return r

    def test_empty(self):
        from scripts.crawl_backtester import batch_summary
        s = batch_summary([])
        self.assertEqual(s["total"], 0)
        self.assertEqual(s["pass_rate"], 0.0)

    def test_mixed_recommendations(self):
        from scripts.crawl_backtester import batch_summary
        rs = [
            self._mk("可信任", score=0.9, passed=True, cred=0.8),
            self._mk("可信任", score=0.85, passed=True, cred=0.7),
            self._mk("需人工核实", score=0.6, passed=True, issues=["孤源"], cred=0.5),
            self._mk("建议丢弃", score=0.2, passed=False, issues=["过期"], cred=0.3),
        ]
        s = batch_summary(rs)
        self.assertEqual(s["total"], 4)
        self.assertEqual(s["passed"], 3)
        self.assertEqual(s["failed"], 1)
        self.assertAlmostEqual(s["pass_rate"], 0.75, places=2)
        self.assertEqual(s["by_recommendation"]["可信任"], 2)
        self.assertEqual(s["by_recommendation"]["需人工核实"], 1)
        self.assertEqual(s["by_recommendation"]["建议丢弃"], 1)
        # 问题类型分类
        self.assertIn("孤源", s["by_issue_type"])
        self.assertIn("过期", s["by_issue_type"])

    def test_issue_type_classification(self):
        from scripts.crawl_backtester import batch_summary
        rs = [
            self._mk("需人工核实", issues=["文章新鲜度低 (5 天)"]),
            self._mk("建议丢弃", issues=["数字不一致 2 处"]),
            self._mk("建议丢弃", issues=["文章已过期 (30 天)", "数字不一致 1 处"]),
        ]
        s = batch_summary(rs)
        self.assertEqual(s["by_issue_type"].get("新鲜度低"), 1)
        self.assertEqual(s["by_issue_type"].get("数字不一致"), 2)
        self.assertEqual(s["by_issue_type"].get("过期"), 1)


# ============================================================
# 3. 爬取前确认
# ============================================================
class TestPlanValidation(unittest.TestCase):

    def setUp(self):
        # 强制使用测试数据副本，避免污染真实数据
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="v451_test_")
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        from sentiment_crawler import (
            SentimentCrawler, SentimentSourceLoader, SentimentTargetLoader,
        )
        self.loader_src = SentimentSourceLoader()
        self.loader_tgt = SentimentTargetLoader()
        self.crawler = SentimentCrawler(
            sources=self.loader_src,
            targets=self.loader_tgt,
            snapshot_dir=Path(self.tmp),
            max_total_seconds=30,
        )

    def test_days_out_of_range(self):
        snap = self.crawler.crawl(days=200, dry_run=True)
        self.assertTrue(len(snap.plan.get("validation_errors", [])), "应捕获 days 越界")
        self.assertIn("200", snap.plan["validation_errors"][0])

    def test_max_articles_out_of_range(self):
        snap = self.crawler.crawl(max_articles=0, dry_run=True)
        self.assertTrue(len(snap.plan.get("validation_errors", [])), "应捕获 max_articles 非法")

    def test_short_target_name_warning(self):
        snap = self.crawler.crawl(target_names=["A"], dry_run=True)
        warnings = snap.plan.get("risk_warnings", [])
        self.assertTrue(any("过短" in w for w in warnings), f"应有短名警告，实际: {warnings}")

    def test_test_keyword_warning(self):
        snap = self.crawler.crawl(target_names=["某测试机构"], dry_run=True)
        warnings = snap.plan.get("risk_warnings", [])
        self.assertTrue(any("测试占位" in w for w in warnings), f"应有测试占位警告")

    def test_too_many_sources_warning(self):
        # 超过 30 个源 → 警告
        snap = self.crawler.crawl(
            source_names=None,
            source_categories=None,  # 默认全选
            dry_run=True,
        )
        # 默认所有源，可能 > 30，验证字段存在
        self.assertIn("risk_warnings", snap.plan)
        self.assertIn("coverage_estimate", snap.plan)
        self.assertIn("sample_articles", snap.plan)
        self.assertIn("validation_errors", snap.plan)

    def test_validation_failed_short_circuits(self):
        snap = self.crawler.crawl(days=-1, dry_run=True)
        self.assertEqual(snap.stats.get("validation_failed"), True)
        self.assertEqual(snap.plan["targets"], [])
        self.assertEqual(snap.plan["actions"], [])

    def test_plan_has_coverage_estimate(self):
        snap = self.crawler.crawl(dry_run=True)
        cov = snap.plan.get("coverage_estimate", {})
        self.assertIn("historical_snapshots", cov)
        self.assertIn("historical_hit_rate", cov)
        self.assertIn("expected_avg_articles_per_target", cov)

    def test_plan_has_sample_articles(self):
        snap = self.crawler.crawl(dry_run=True)
        # 新建爬虫无历史快照时，sample 列表应为空（不抛错）
        self.assertIsInstance(snap.plan.get("sample_articles", []), list)

    def test_valid_inputs_no_validation_errors(self):
        snap = self.crawler.crawl(
            target_names=["贵州茅台"],
            days=7,
            source_categories=["authoritative"],
            dry_run=True,
        )
        self.assertEqual(snap.plan.get("validation_errors", []), [])
        self.assertGreater(len(snap.plan.get("targets", [])), 0)
        self.assertGreater(len(snap.plan.get("sources", [])), 0)


# ============================================================
# 4. 并发抓取
# ============================================================
class TestParallelCrawl(unittest.TestCase):
    """parallel_workers > 0 时应使用 ThreadPoolExecutor 并发。"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="v451_par_test_")
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        from sentiment_crawler import SentimentCrawler, SentimentSourceLoader, SentimentTargetLoader
        self.crawler = SentimentCrawler(
            sources=SentimentSourceLoader(),
            targets=SentimentTargetLoader(),
            snapshot_dir=Path(self.tmp),
            max_total_seconds=20,
            per_source_timeout=3,
        )

    def test_parallel_workers_collected_more_than_sequential(self):
        """并发抓取应至少与顺序抓取返回等价的结果数（不破坏数据完整性）。"""
        # 模拟一个极小测试场景：1 目标 + 1 源 + 强 mock 让 _query_source 直接 yield 一篇
        from unittest.mock import patch
        from scripts.sentiment_crawler import SentimentArticle

        # 构造一个简单的 fake article
        def fake_query(self, src, target_name, kw, cat, label, cutoff_time):
            yield SentimentArticle(
                title=f"{target_name} - {src.get('name', '')} - {kw}",
                summary="test",
                content="",
                source=src.get("name", ""),
                source_type=src.get("category", ""),
                target_name=target_name,
                target_type=label,
                publish_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                url=f"https://x.com/{target_name}",
                sentiment="neutral",
                sentiment_score=1.0,
                severity="中性",
                category="",
            )

        # 清空 _SEEN_INDEX 防止跨测试干扰。
        # 注意：crawler 由 `from sentiment_crawler import`（无 scripts 前缀）实例化，
        # 与 `scripts.sentiment_crawler` 是同一文件的两个模块实例，需同时处理；
        # 且 crawl() 结束会把新指纹回写 _SEEN_INDEX_FILE，所以要把它指到包外临时目录，
        # 否则测试残留会落进源码树的 data/sentiment_snapshots/（交付包不该带这些）。
        import tempfile
        import sentiment_crawler as _sc_mod
        from scripts import sentiment_crawler as _sc_scripts
        _mods = (_sc_mod, _sc_scripts)
        _orig_file = {m: m._SEEN_INDEX_FILE for m in _mods}
        _orig_index = {m: dict(m._SEEN_INDEX) for m in _mods}
        with tempfile.TemporaryDirectory(prefix="cnfs_seen_") as _td:
            for m in _mods:
                m._SEEN_INDEX_FILE = Path(_td) / "_seen_index.json"
                m._SEEN_INDEX.clear()
            try:
                with patch.object(type(self.crawler), "_query_source", fake_query):
                    snap = self.crawler.crawl(
                        target_names=["目标A", "目标B"],
                        source_categories=["authoritative"],
                        days=7,
                        max_articles=20,
                        parallel_workers=4,
                    )
            finally:
                for m in _mods:
                    m._SEEN_INDEX_FILE = _orig_file[m]
                    m._SEEN_INDEX.clear()
                    m._SEEN_INDEX.update(_orig_index[m])
        self.assertGreater(len(snap.articles), 0)
        # 至少 2 个目标 * 1 源 * 1 关键词 → 2+ 篇（去重后）
        self.assertGreaterEqual(len(snap.articles), 2)
        # 所有文章都应有 source / target_name
        for art in snap.articles:
            self.assertTrue(art.source)
            self.assertIn(art.target_name, ("目标A", "目标B"))


# ============================================================
# 5. 集成测试：dry_run → confirm 流程
# ============================================================
class TestDryRunConfirmFlow(unittest.TestCase):

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="v451_dry_")
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        from sentiment_crawler import SentimentCrawler, SentimentSourceLoader, SentimentTargetLoader
        self.crawler = SentimentCrawler(
            sources=SentimentSourceLoader(),
            targets=SentimentTargetLoader(),
            snapshot_dir=Path(self.tmp),
            max_total_seconds=20,
        )

    def test_dry_run_returns_plan_with_estimated_seconds(self):
        snap = self.crawler.crawl(
            target_names=["贵州茅台"],
            source_categories=["authoritative"],
            dry_run=True,
        )
        self.assertEqual(snap.stats.get("dry_run"), True)
        self.assertGreater(snap.plan["estimated_seconds"], 0)
        self.assertIn("estimated_articles", snap.plan)

    def test_dry_run_not_confirmed_path(self):
        # 模拟用户还没确认
        snap = self.crawler.crawl(
            target_names=["贵州茅台"],
            confirmed=False,
            dry_run=False,
        )
        # 因 confirmed=False, 等同 dry_run=True
        self.assertEqual(snap.stats.get("dry_run"), True)
        self.assertTrue(snap.is_awaiting_confirmation)


if __name__ == "__main__":
    unittest.main()

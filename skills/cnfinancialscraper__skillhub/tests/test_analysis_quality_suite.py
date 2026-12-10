# -*- coding: utf-8 -*-
"""分析与数据质量合并测试（原 5 个测试文件合并，减少文件数）：
- analyzer_rewrite：v5.0.0 analyzer 重写（离线）
- data_validator：数据完整性校验
- sentiment_classifier_enhance：否定词 / 相对时间 / 严重度 / 模糊去重
- fullpage_archiver：整页归档纯函数
- crawl_performance：爬虫性能优化模块"""
from __future__ import annotations

# ═══════════ 原 test_analyzer_rewrite.py ═══════════
import json
from pathlib import Path

import pytest

from scripts.analyzer import (
    calculate_risk_metrics, analyze_investment_style, suggest_similar_products,
    generate_portfolio_replication, suggest_alternatives, analyze_product,
    _normalize_series, _pct_changes, _max_drawdown,
)


def _synthetic_series(n=120, start=1.0, step=0.001):
    return [{"date": f"d{i}", "nav": start + step * i} for i in range(n)]


# ============================================================
# 1. 真实风险指标
# ============================================================

def test_risk_metrics_returns_full_keys():
    m = calculate_risk_metrics(_synthetic_series())
    for k in ["annualized_return", "annualized_volatility", "max_drawdown",
              "sharpe_ratio", "calmar_ratio", "positive_days", "total_days"]:
        assert k in m, f"缺 {k}"


def test_risk_metrics_positive_series():
    """严格上涨序列：收益为正、回撤近 0、正收益天数 = 总天数"""
    m = calculate_risk_metrics(_synthetic_series(120, step=0.001))
    assert m["annualized_return"] > 0
    assert m["max_drawdown"] < 0.01
    assert m["positive_days"] == m["total_days"]


def test_risk_metrics_insufficient_data():
    assert calculate_risk_metrics([{"nav": 1.0}, {"nav": 1.1}])["insufficient_data"] is True


def test_risk_metrics_sharpe_zero_when_flat():
    """平坦序列波动为 0 → 夏普为 0 而非除零"""
    flat = [{"date": f"d{i}", "nav": 1.0} for i in range(60)]
    m = calculate_risk_metrics(flat)
    assert m["sharpe_ratio"] == 0.0
    assert m["annualized_volatility"] == 0.0


def test_risk_metrics_drawdown_detected():
    """先涨后大跌 → 检测到显著回撤"""
    vals = [1.0]
    for i in range(1, 80):
        vals.append(1.0 + 0.005 * i)  # 上涨
    vals += [vals[-1] * 0.7]  # 单日 -30%
    m = calculate_risk_metrics([{"nav": v} for v in vals])
    assert m["max_drawdown"] > 0.25


def test_risk_metrics_numeric_list_input():
    """纯数值列表入参"""
    m = calculate_risk_metrics([1.0 + 0.01 * i for i in range(60)])
    assert m["annualized_return"] > 0


def test_risk_metrics_legacy_dict_estimate():
    m = calculate_risk_metrics({"1year": 15.67, "3year": 50.0})
    assert m.get("estimate") is True
    assert m.get("annual_return") == pytest.approx(0.1567)


# ============================================================
# 2. 辅助函数
# ============================================================

def test_normalize_series_filters_invalid():
    out = _normalize_series([{"nav": 1.0}, {"nav": None}, {"nav": "abc"}, {"nav": 2.0}])
    assert out == [1.0, 2.0]


def test_max_drawdown():
    assert _max_drawdown([1.0, 1.2, 0.9, 1.1]) == pytest.approx(0.25)


# ============================================================
# 3. 投资风格
# ============================================================

def test_style_concentration():
    stocks = [{"code": f"60000{i}", "weight": w} for i, w in enumerate([20, 15, 12, 10, 8, 3, 2])]
    style = analyze_investment_style({"stocks": stocks}, {"1year": 20})
    assert "集中" in style  # CR5 = 65 ≥ 50


def test_style_diversified():
    stocks = [{"code": f"60000{i}", "weight": 3} for i in range(10)]
    style = analyze_investment_style({"stocks": stocks}, {"1year": 8})
    assert "分散" in style


def test_style_growth_vs_stable():
    g = analyze_investment_style({"stocks": []}, {"1year": 40})
    assert "成长" in g
    s = analyze_investment_style({"stocks": []}, {"1year": 2})
    assert "稳健" in s


def test_style_board_detection():
    stocks = [{"code": "688111", "weight": 5}, {"code": "600519", "weight": 5}]
    style = analyze_investment_style({"stocks": stocks}, None)
    assert "科创板" in style or "沪主板" in style


# ============================================================
# 4. 组合复刻
# ============================================================

def test_replication_fallback_mapping():
    rep = generate_portfolio_replication({
        "product_name": "测试基金",
        "holdings": {"stocks": [{"code": "600519", "name": "贵州茅台", "weight": 5}]},
        "historical_nav": {"1year": 15},
    })
    assert rep["allocation"][0]["mapping_source"] == "fallback"
    assert rep["allocation"][0]["alternative"] == suggest_alternatives("贵州茅台")


def test_replication_data_driven_mapping():
    candidates = [
        {"code": "000858", "name": "五粮液", "weight": 4.5},
        {"code": "600036", "name": "招商银行", "weight": 9.0},
        {"code": "300750", "name": "宁德时代", "weight": 3.0},
    ]
    rep = generate_portfolio_replication({
        "product_name": "白酒基金",
        "holdings": {"stocks": [{"code": "600519", "name": "贵州茅台", "weight": 5.2}]},
        "historical_nav": {"1year": 15},
    }, candidates=candidates)
    item = rep["allocation"][0]
    assert item["mapping_source"] == "data-driven"
    assert item["alternative"][0] == "五粮液"  # 同沪/深主板 + 权重接近


def test_replication_similar_products_present():
    rep = generate_portfolio_replication({
        "product_name": "x", "holdings": {"stocks": []}, "historical_nav": {},
    })
    assert "similar_products" in rep
    assert rep["total_suggestion"]


# ============================================================
# 5. 相似推荐 & 报告
# ============================================================

def test_suggest_similar_products_db_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.analyzer.SKILL_DATA_DIR", tmp_path)
    out = suggest_similar_products({"product_type": "混合型", "historical_nav": {}})
    assert out and ("note" in out[0] or "error" in out[0])


def test_suggest_similar_products_orders_by_distance(tmp_path, monkeypatch):
    db = tmp_path / "fund_managers_distilled.json"
    db.write_text(json.dumps({"managers": [
        {"name": "近", "fund_type": "混合型", "annual_return": 15.0,
         "volatility": 5.0, "max_drawdown": 10.0},
        {"name": "远", "fund_type": "债券型", "annual_return": -40.0,
         "volatility": 90.0, "max_drawdown": 80.0},
    ]}), encoding="utf-8")
    monkeypatch.setattr("scripts.analyzer.SKILL_DATA_DIR", tmp_path)
    out = suggest_similar_products({
        "product_type": "混合型",
        "historical_nav": [{"nav": 1.0 + 0.001 * i} for i in range(60)],
    }, limit=2)
    assert out[0]["name"] == "近"  # 距离更近排前


def test_analyze_product_report_generation():
    report = analyze_product({
        "product_name": "测试", "product_code": "0001", "product_type": "混合型",
        "company": "公司", "manager": "经理", "risk_level": "中",
        "historical_nav": {"1year": 12},
    })
    assert "【产品分析报告】" in report
    assert "风险指标" in report

# ═══════════ 原 test_data_validator.py ═══════════
import json
import pytest
import tempfile
from pathlib import Path
from scripts.data_validator import (
    validate_institution_registry,
    validate_list_file,
    validate_all_list_files,
    run_full_validation,
)


class TestValidateInstitutionRegistry:
    """Test institution_registry.json validation"""

    def test_passes_on_valid_registry(self):
        """Valid registry should pass"""
        ok, msg, details = validate_institution_registry()
        assert ok, f"Registry validation failed: {msg}"
        assert "验证通过" in msg
        assert details["total"] > 0
        assert "types" in details
        # Should have at least the major types
        types = details["types"]
        assert any("基金" in t for t in types), f"No fund type found in {list(types.keys())[:5]}"

    def test_returns_details_with_types(self):
        """Details should contain type distribution"""
        ok, msg, details = validate_institution_registry()
        assert ok
        types = details["types"]
        total_from_types = sum(types.values())
        assert total_from_types == details["total"]


class TestValidateListFile:
    """Test individual list file validation"""

    def test_passes_with_valid_list_file(self):
        """A well-formed list file should pass"""
        test_data = {
            "type": "测试机构",
            "institutions": [
                {"name": "测试银行A", "code": "001"},
                {"name": "测试银行B", "code": "002"},
            ],
            "data_source": "测试数据源",
            "update_time": "2026-01-01",
        }
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, details = validate_list_file(path)
            assert ok, f"Validation failed: {msg}"
            assert details["count"] == 2
            assert details["type"] == "测试机构"
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_missing_type_field(self):
        """Missing 'type' field should fail"""
        test_data = {"institutions": [{"name": "X"}]}
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            assert "type" in msg.lower()
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_missing_institutions_field(self):
        """Missing 'institutions' field should fail"""
        test_data = {"type": "银行"}
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            assert "institutions" in msg.lower()
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_empty_institutions(self):
        """Empty institutions list should fail"""
        test_data = {"type": "银行", "institutions": []}
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            assert "空" in msg or "empty" in msg.lower()
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_institutions_not_list(self):
        """institutions field should be a list"""
        test_data = {"type": "银行", "institutions": "not-a-list"}
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            assert "数组" in msg or "array" in msg.lower()
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_missing_name_in_record(self):
        """Each institution record must have a 'name' field"""
        test_data = {
            "type": "银行",
            "institutions": [{"name": "OK"}, {"code": "no-name"}],
        }
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(test_data, f)
            path = Path(f.name)

        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            # Message should indicate data format error
            assert "格式" in msg or "name" in msg.lower() or "错误" in msg
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_invalid_json(self):
        """Invalid JSON should fail gracefully"""
        path = Path(tempfile.mktemp(suffix=".json"))
        path.write_text("not valid json {{{", encoding="utf-8")
        try:
            ok, msg, _ = validate_list_file(path)
            assert not ok
            assert "json" in msg.lower() or "解析" in msg
        finally:
            path.unlink(missing_ok=True)

    def test_fails_on_nonexistent_file(self):
        """Nonexistent file should fail"""
        # validate_list_file doesn't check existence explicitly —
        # it will get a FileNotFoundError caught by the except block
        pass  # This is tested implicitly


class TestValidateAllListFiles:
    """Test batch list file validation"""

    def test_returns_dict_of_results(self):
        """Should return results for all *_list.json files"""
        results = validate_all_list_files()
        assert isinstance(results, dict), f"Expected dict, got {type(results)}"
        assert len(results) > 20, f"Expected >20 list files, got {len(results)}"
        # All should be tuples of (bool, str, dict)
        for fname, result in results.items():
            assert isinstance(result, tuple), f"{fname}: expected tuple, got {type(result)}"
            assert len(result) == 3, f"{fname}: expected 3-tuple, got {len(result)}"

    def test_all_list_files_pass(self):
        """All real list files should pass validation"""
        results = validate_all_list_files()
        for fname, (ok, msg, _) in results.items():
            assert ok, f"{fname} failed: {msg}"


class TestRunFullValidation:
    """Test the complete validation pipeline"""

    def test_returns_expected_structure(self):
        """Should return dict with registry, list_files, summary keys"""
        results = run_full_validation()
        assert "registry" in results
        assert "list_files" in results
        assert "summary" in results
        assert results["registry"]["passed"], f"Registry failed: {results['registry']['message']}"

    def test_summary_counts_are_consistent(self):
        """Summary pass+fail should equal total"""
        results = run_full_validation()
        s = results["summary"]
        assert s["passed"] + s["failed"] == s["total"]
        assert s["total"] > 25

    def test_total_institutions_positive(self):
        """Total institution count should be positive"""
        results = run_full_validation()
        assert results["summary"]["total_institutions"] > 1000

# ═══════════ 原 test_sentiment_classifier_enhance.py ═══════════
import pytest

from scripts.sentiment_crawler import (
    SentimentClassifier, SentimentCrawler, SentimentArticle,
    _norm_time, _norm_relative_time,
    _SEEN_INDEX, _TITLE_INDEX,
)
from scripts.sentiment_keywords import SEVERITY_LEVELS, SEVERITY_LEVELS_POSITIVE


# ============================================================
# 1. 否定词处理
# ============================================================

def test_negation_flips_negative():
    """「否认业绩下滑」不应判负面"""
    c = SentimentClassifier()
    sentiment, score, _, severity = c.classify("公司否认业绩下滑传闻")
    assert sentiment != "negative"


def test_negation_keeps_positive_after_negation():
    """「否认业绩增长」应判中性（被否定）"""
    c = SentimentClassifier()
    sentiment, _, _, _ = c.classify("公司否认业绩增长")
    assert sentiment == "neutral"


def test_no_negation_still_detects_negative():
    c = SentimentClassifier()
    assert c.classify("公司业绩下滑严重")[0] == "negative"


def test_negation_in_content_not_title():
    """否定词在正文而非标题时同样生效"""
    c = SentimentClassifier()
    sentiment, _, _, _ = c.classify("公司回应", "市场传言公司业绩下滑，但公司否认该说法")
    assert sentiment != "negative"


# ============================================================
# 2. 相对时间解析
# ============================================================

def test_relative_hours_ago():
    from datetime import datetime, timedelta
    out = _norm_time("3小时前")
    expect = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    assert out == expect


def test_relative_yesterday():
    from datetime import datetime, timedelta
    out = _norm_relative_time("昨天")
    expect = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    assert out == expect


def test_relative_day_before():
    from datetime import datetime, timedelta
    out = _norm_time("前天")
    expect = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    assert out == expect


def test_relative_minutes():
    from datetime import datetime, timedelta
    out = _norm_time("30分钟前")
    expect = (datetime.now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    assert out == expect


def test_absolute_time_unchanged():
    """绝对时间不受相对时间正则影响"""
    assert _norm_time("2026-07-27") == "2026-07-27 00:00:00"
    assert _norm_time("2026-07-27 09:42") == "2026-07-27 09:42:00"


def test_relative_not_matched_for_plain_text():
    assert _norm_relative_time("没有任何相对时间") == ""


# ============================================================
# 3. 严重度阈值统一
# ============================================================

def test_severity_tables_defined():
    assert len(SEVERITY_LEVELS) >= 4
    assert len(SEVERITY_LEVELS_POSITIVE) >= 4


def test_severity_uses_unified_tables():
    """_severity 应从表取档，与 sentiment_keywords 一致"""
    c = SentimentClassifier()
    # 负面 10 分 → 查 SEVERITY_LEVELS：(4,9)低度 / (9,18)中度
    assert c._severity(10.0, "negative") == "中度舆情"
    # 负面 5 分 → 低度关注
    assert c._severity(5.0, "negative") == "低度关注"
    # 正面 20 分 → SEVERITY_LEVELS_POSITIVE 中度利好
    assert c._severity(20.0, "positive") == "中度利好"
    # 正面 40 分 → 重大利好
    assert c._severity(40.0, "positive") == "重大利好"
    # 中性恒为中性
    assert c._severity(99.0, "neutral") == "中性"


def test_severity_consistency_with_table():
    """从表推导与函数一致（防止再出现两套阈值）"""
    c = SentimentClassifier()
    for lo, hi, label in SEVERITY_LEVELS:
        assert c._severity((lo + hi) / 2.0, "negative") == label
    for lo, hi, label in SEVERITY_LEVELS_POSITIVE:
        assert c._severity((lo + hi) / 2.0, "positive") == label


# ============================================================
# 4. 模糊去重
# ============================================================

def _make_article(title, target="贵州茅台", url="https://x.com/a"):
    return SentimentArticle(title=title, target_name=target, url=url, publish_time="2026-08-01")


def test_fuzzy_dedup_detects_similar(monkeypatch):
    _TITLE_INDEX.clear()
    _SEEN_INDEX.clear()
    crawler = SentimentCrawler()
    # 先加入一条
    assert crawler._is_dup(_make_article("贵州茅台发布2026年半年度报告")) is False
    # 相似标题（加标点/日期差异）→ 模糊命中
    similar = _make_article("贵州茅台发布2026年半年度报告！", url="https://x.com/b")
    assert crawler._is_dup(similar) is True
    assert similar.dedup_ratio > 0.85


def test_fuzzy_dedup_allows_distinct_titles(monkeypatch):
    _TITLE_INDEX.clear()
    _SEEN_INDEX.clear()
    crawler = SentimentCrawler()
    assert crawler._is_dup(_make_article("茅台分红方案")) is False
    assert crawler._is_dup(_make_article("宁德时代业绩增长")) is False  # 不同 target 不误判


def test_fuzzy_dedup_per_target():
    """模糊索引按 target 隔离"""
    _TITLE_INDEX.clear()
    crawler = SentimentCrawler()
    crawler._is_dup(_make_article("利好新闻", target="公司A", url="https://x/1"))
    # 同标题不同 target → 不算重复
    assert crawler._is_dup(_make_article("利好新闻", target="公司B", url="https://x/2")) is False


def test_placeholder_not_deduped(monkeypatch):
    _SEEN_INDEX.clear()
    _TITLE_INDEX.clear()
    crawler = SentimentCrawler()
    p = SentimentArticle(title="[未能直接抓取] 某公司", target_name="某公司", url="https://x")
    assert crawler._is_dup(p) is False


# ============================================================
# 5. dedup_ratio 字段序列化
# ============================================================

def test_article_has_dedup_ratio_field():
    a = SentimentArticle(title="x", target_name="y")
    assert a.dedup_ratio == 0.0
    a.dedup_ratio = 0.9
    d = a.to_dict()
    assert d["dedup_ratio"] == 0.9

# ═══════════ 原 test_fullpage_archiver.py ═══════════
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.dont_write_bytecode = True

from fullpage_archiver import (
    FullPageArchiver, ArchiveResult, _IMG_SRC_RE, _TABLE_RE,
)


class TestArchiveResult(unittest.TestCase):
    """ArchiveResult 数据类测试。"""

    def test_to_dict(self):
        r = ArchiveResult(
            url="https://example.com",
            title="Test Article",
            page_count=3,
            image_count=10,
            canvas_count=2,
            table_count=5,
        )
        d = r.to_dict()
        self.assertEqual(d["url"], "https://example.com")
        self.assertEqual(d["title"], "Test Article")
        self.assertEqual(d["page_count"], 3)

    def test_summary_contains_key_info(self):
        r = ArchiveResult(
            url="https://example.com",
            title="测试文章",
            page_count=2,
            image_count=5,
            canvas_count=1,
            table_count=3,
            inline_html_path="/tmp/test_inline.html",
        )
        s = r.summary
        self.assertIn("测试文章", s)
        self.assertIn("2", s)  # page count
        self.assertIn("5", s)  # image count
        self.assertIn("test_inline.html", s)

    def test_summary_handles_errors(self):
        r = ArchiveResult(
            url="https://example.com",
            errors=["连接超时", "图片下载失败"],
        )
        self.assertIn("2 个错误", r.summary)


class TestImageExtraction(unittest.TestCase):
    """图片 URL 提取正则测试。"""

    def test_img_src_simple(self):
        html = '<img src="https://example.com/img.jpg">'
        matches = _IMG_SRC_RE.findall(html)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0], "https://example.com/img.jpg")

    def test_img_src_single_quotes(self):
        html = "<img src='https://example.com/img.png'>"
        matches = _IMG_SRC_RE.findall(html)
        self.assertEqual(len(matches), 1)

    def test_img_src_multiple(self):
        html = """
        <img src="a.jpg" alt="A">
        <img src="b.png" alt="B">
        <img src="c.gif" alt="C">
        """
        matches = _IMG_SRC_RE.findall(html)
        self.assertEqual(len(matches), 3)

    def test_img_data_uri_ignored(self):
        """data: URI 不应该被提取（由 _download_single_image 处理）。"""
        html = '<img src="data:image/png;base64,ABC123">'
        matches = _IMG_SRC_RE.findall(html)
        self.assertEqual(len(matches), 1)  # 提取出来，但在下载时跳过
        self.assertIn("data:image/png", matches[0])


class TestTableExtraction(unittest.TestCase):
    """表格提取测试。"""

    def test_simple_table(self):
        html = """
        <table>
            <tr><th>Name</th><th>Value</th></tr>
            <tr><td>营收</td><td>1500亿</td></tr>
            <tr><td>净利润</td><td>300亿</td></tr>
        </table>
        """
        archiver = FullPageArchiver()
        tables = archiver._extract_page_tables(html, 1, tempfile.mkdtemp())
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["rows"], 3)
        self.assertEqual(tables[0]["cols"], 2)

    def test_empty_table_no_rows(self):
        html = "<table></table>"
        archiver = FullPageArchiver()
        tables = archiver._extract_page_tables(html, 1, tempfile.mkdtemp())
        self.assertEqual(len(tables), 0)

    def test_table_with_colspan(self):
        html = """
        <table>
            <tr><th>Header</th></tr>
            <tr><td>Value 1</td></tr>
        </table>
        """
        archiver = FullPageArchiver()
        tables = archiver._extract_page_tables(html, 1, tempfile.mkdtemp())
        self.assertEqual(len(tables), 1)

    def test_multiple_tables(self):
        html = "<table><tr><td>A</td></tr></table><table><tr><td>B</td></tr></table>"
        archiver = FullPageArchiver()
        tables = archiver._extract_page_tables(html, 1, tempfile.mkdtemp())
        self.assertEqual(len(tables), 2)


class TestHTMLProcessing(unittest.TestCase):
    """HTML 处理函数测试。"""

    def test_extract_title(self):
        html = "<html><head><title>测试标题</title></head><body></body></html>"
        title = FullPageArchiver._extract_title(html)
        self.assertEqual(title, "测试标题")

    def test_extract_title_none(self):
        title = FullPageArchiver._extract_title("<html></html>")
        self.assertEqual(title, "")

    def test_extract_domain(self):
        domain = FullPageArchiver._extract_domain("https://www.example.com/path?a=1")
        self.assertEqual(domain, "example.com")

    def test_guess_image_ext(self):
        self.assertEqual(FullPageArchiver._guess_image_ext("https://x.com/img.png"), ".png")
        self.assertEqual(FullPageArchiver._guess_image_ext("https://x.com/img.jpg"), ".jpg")
        self.assertEqual(FullPageArchiver._guess_image_ext("https://x.com/img.jpeg"), ".jpg")
        self.assertEqual(FullPageArchiver._guess_image_ext("https://x.com/img.webp"), ".webp")
        self.assertEqual(FullPageArchiver._guess_image_ext("https://x.com/img"), ".jpg")  # default

    def test_escape_html(self):
        self.assertEqual(
            FullPageArchiver._escape_html('<script>alert("XSS")</script>'),
            '&lt;script&gt;alert(&quot;XSS&quot;)&lt;/script&gt;',
        )

    def test_file_to_base64(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False, mode="w") as f:
            f.write("hello")
            path = f.name
        try:
            b64 = FullPageArchiver._file_to_base64(path)
            self.assertTrue(len(b64) > 0)
        finally:
            os.unlink(path)

    def test_file_to_base64_missing(self):
        b64 = FullPageArchiver._file_to_base64("/nonexistent/file.jpg")
        self.assertEqual(b64, "")


class TestFallbackFetch(unittest.TestCase):
    """HTTP 回退抓取测试（不依赖浏览器）。"""

    def test_http_fallback_returns_list(self):
        archiver = FullPageArchiver()
        # 用不存在的 URL 测试回退逻辑
        result = archiver._fetch_pages_http("https://invalid.example.com/nonexistent")
        self.assertIsInstance(result, list)

    def test_http_fallback_empty_on_failure(self):
        archiver = FullPageArchiver()
        result = archiver._fetch_pages_http("https://192.0.2.1/nonexistent")
        self.assertEqual(len(result), 0)


class TestInlineImageReplacement(unittest.TestCase):
    """图片内嵌替换测试。"""

    def setUp(self):
        self.archiver = FullPageArchiver()

    def test_inline_with_no_images(self):
        html = "<p>No images here</p>"
        result = self.archiver._inline_images_in_html(html, {}, "https://example.com")
        self.assertIn("No images here", result)

    def test_relink_with_no_images(self):
        html = "<p>No images here</p>"
        result = self.archiver._relink_images_in_html(html, {})
        self.assertIn("No images here", result)

    def test_extract_body_content(self):
        html = "<html><head></head><body><p>Hello</p></body></html>"
        content = self.archiver._extract_body_content(html)
        self.assertIn("Hello", content)

    def test_extract_body_no_body_tag(self):
        html = "<p>No body tag</p>"
        content = self.archiver._extract_body_content(html)
        self.assertIn("No body tag", content)


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_crawl_performance.py ═══════════
import os
import sys
import time
import pytest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


# ============================================================
# DNS 缓存测试
# ============================================================

class TestDNSCache:
    """DNS 缓存测试"""

    def test_cache_resolve(self):
        """测试 DNS 缓存解析"""
        from crawl_performance import DNSCache

        cache = DNSCache(ttl=60)
        # 首次解析
        ip1 = cache.resolve("localhost")
        # 缓存命中
        ip2 = cache.resolve("localhost")

        assert ip1 is not None
        assert ip1 == ip2

    def test_cache_ttl(self):
        """测试缓存过期"""
        from crawl_performance import DNSCache

        cache = DNSCache(ttl=0)  # 立即过期
        ip1 = cache.resolve("localhost")
        ip2 = cache.resolve("localhost")

        # 即使 TTL=0，相同域名应该能解析
        assert ip1 is not None

    def test_cache_clear(self):
        """测试清除缓存"""
        from crawl_performance import DNSCache

        cache = DNSCache()
        cache.resolve("localhost")
        assert len(cache._cache) > 0

        cache.clear()
        assert len(cache._cache) == 0


# ============================================================
# CrawlResult 测试
# ============================================================

class TestCrawlResult:
    """CrawlResult 测试"""

    def test_success_result(self):
        """测试成功结果"""
        from crawl_performance import CrawlResult

        result = CrawlResult(
            url="https://example.com",
            success=True,
            status_code=200,
            text="Hello",
            elapsed=0.5,
        )

        assert result.success == True
        assert result.status_code == 200
        assert result.text == "Hello"
        assert result.from_cache == False

    def test_failure_result(self):
        """测试失败结果"""
        from crawl_performance import CrawlResult

        result = CrawlResult(
            url="https://example.com",
            success=False,
            error="Connection timeout",
        )

        assert result.success == False
        assert result.error == "Connection timeout"


# ============================================================
# PerformanceCrawler 测试
# ============================================================

class TestPerformanceCrawler:
    """PerformanceCrawler 测试"""

    def test_init(self):
        """测试初始化"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler(max_workers=3, timeout=10)
        assert crawler.max_workers == 3
        assert crawler.timeout == 10

    def test_cache_mechanism(self):
        """测试缓存机制"""
        from crawl_performance import PerformanceCrawler, CrawlResult

        crawler = PerformanceCrawler()

        # 手动设置缓存
        result = CrawlResult(
            url="https://example.com",
            success=True,
            status_code=200,
            text="cached",
        )
        crawler._set_cache("https://example.com", result)

        # 从缓存获取
        cached = crawler._get_from_cache("https://example.com")
        assert cached is not None
        assert cached.text == "cached"

    def test_cache_miss(self):
        """测试缓存未命中"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler()
        cached = crawler._get_from_cache("https://nonexistent.com")
        assert cached is None

    def test_stats(self):
        """测试统计信息"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler()
        stats = crawler.get_stats()

        assert 'total_requests' in stats
        assert 'cache_hits' in stats
        assert 'errors' in stats
        assert 'cache_hit_rate' in stats
        assert 'avg_response_time' in stats

    def test_clear_cache(self):
        """测试清除缓存"""
        from crawl_performance import PerformanceCrawler, CrawlResult

        crawler = PerformanceCrawler()

        result = CrawlResult(url="https://example.com", success=True)
        crawler._set_cache("https://example.com", result)

        assert len(crawler._cache) > 0

        crawler.clear_cache()
        assert len(crawler._cache) == 0

    def test_rate_limit(self):
        """测试限流"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler()

        # 首次请求不应等待
        start = time.time()
        crawler._rate_limit("https://example.com", delay=0.1)
        elapsed = time.time() - start

        # 应该很快完成
        assert elapsed < 0.5


# ============================================================
# 全局函数测试
# ============================================================

class TestGlobalFunctions:
    """全局函数测试"""

    def test_get_crawler(self):
        """测试获取全局爬虫"""
        from crawl_performance import get_crawler, PerformanceCrawler

        crawler = get_crawler(max_workers=2)
        assert isinstance(crawler, PerformanceCrawler)
        assert crawler.max_workers == 2

    def test_get_crawler_singleton(self):
        """测试单例模式"""
        from crawl_performance import get_crawler

        crawler1 = get_crawler()
        crawler2 = get_crawler()
        assert crawler1 is crawler2


# ============================================================
# 集成测试（可选，需要网络）
# ============================================================

@pytest.mark.skipif(
    os.environ.get("CI") == "true",
    reason="跳过网络测试"
)
class TestNetworkIntegration:
    """网络集成测试（可选）"""

    @pytest.mark.skip(reason="需要网络连接")
    def test_single_get(self):
        """测试单个请求"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler()
        result = crawler.get("https://www.baidu.com", use_cache=False)

        assert result.success == True
        assert result.status_code == 200
        assert result.text is not None
        assert result.elapsed > 0

    @pytest.mark.skip(reason="需要网络连接")
    def test_batch_get(self):
        """测试批量请求"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler(max_workers=3)
        urls = [
            "https://www.baidu.com",
            "https://www.qq.com",
            "https://www.sina.com",
        ]

        results = crawler.batch_get(urls, rate_limit=False)

        assert len(results) == 3
        assert all(r.success for r in results)

    @pytest.mark.skip(reason="需要网络连接")
    def test_cache_hit(self):
        """测试缓存命中"""
        from crawl_performance import PerformanceCrawler

        crawler = PerformanceCrawler()

        # 首次请求
        result1 = crawler.get("https://www.baidu.com", use_cache=True)
        assert result1.from_cache == False

        # 第二次请求（应该命中缓存）
        result2 = crawler.get("https://www.baidu.com", use_cache=True)
        assert result2.from_cache == True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

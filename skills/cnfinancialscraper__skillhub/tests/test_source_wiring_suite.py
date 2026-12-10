# -*- coding: utf-8 -*-
"""数据源接线合并测试（原 3 个测试文件合并，减少文件数）：
- rss_wiring：v5.0.0 RSS 接线到舆情爬虫（离线 mock）
- akshare_wiring：v5.0.0 akshare 兜底 + requests 限流接线
- eastmoney_new：v4.7 东财两融/大宗/ETF流/龙虎榜/股东增减持"""
from __future__ import annotations

# ═══════════ 原 test_rss_wiring.py ═══════════
import json
from pathlib import Path

import pytest

from scripts.rss_feeds import RssFetcher, _parse_rss_xml, RssItem
from scripts.sentiment_crawler import SentimentCrawler, SentimentSourceLoader


RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>测试财经</title>
  <item><title>贵州茅台发布2026半年报</title><link>https://example.com/1</link>
    <description>业绩增长 30%</description><pubDate>Wed, 01 Aug 2026 10:00:00 GMT</pubDate>
    <guid>guid-1</guid></item>
  <item><title>无关新闻</title><link>https://example.com/2</link>
    <description>天气晴朗</description><pubDate>Wed, 01 Aug 2026 11:00:00 GMT</pubDate>
    <guid>guid-2</guid></item>
</channel></rss>"""

ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>测试Atom</title>
  <entry><title>宁德时代扩产</title><link href="https://example.com/a"/>
    <summary>投资 100 亿</summary><updated>2026-08-01T09:00:00Z</updated>
    <id>atom-1</id></entry>
</feed>"""


# ============================================================
# 1. RSS 解析器
# ============================================================

def test_parse_rss2():
    items = _parse_rss_xml(RSS_XML.encode("utf-8"), source_name="测试")
    assert len(items) == 2
    assert items[0].title == "贵州茅台发布2026半年报"
    assert items[0].link == "https://example.com/1"


def test_parse_atom():
    items = _parse_rss_xml(ATOM_XML.encode("utf-8"), source_name="atom")
    assert len(items) == 1
    assert items[0].title == "宁德时代扩产"
    assert items[0].link == "https://example.com/a"


def test_rss_fetcher_fetch_success(monkeypatch):
    class FakeResp:
        status_code = 200
        content = RSS_XML.encode("utf-8")

    monkeypatch.setattr("scripts.http_utils.http_get", lambda *a, **k: FakeResp())
    fetcher = RssFetcher()
    items = fetcher.fetch({"name": "测试", "url": "https://example.com/rss"})
    assert len(items) == 2
    assert items[0].guid == "guid-1"


def test_rss_fetcher_fetch_none_returns_empty(monkeypatch):
    monkeypatch.setattr("scripts.http_utils.http_get", lambda *a, **k: None)
    fetcher = RssFetcher()
    assert fetcher.fetch({"name": "x", "url": "https://x/rss"}) == []


def test_rss_fetcher_bad_status_returns_empty(monkeypatch):
    class FakeResp:
        status_code = 403
        content = b""

    monkeypatch.setattr("scripts.http_utils.http_get", lambda *a, **k: FakeResp())
    fetcher = RssFetcher(max_retries=0)
    assert fetcher.fetch({"name": "x", "url": "https://x/rss"}) == []


# ============================================================
# 2. SentimentSourceLoader.sources_with_rss
# ============================================================

def test_sources_with_rss():
    loader = SentimentSourceLoader()
    with_rss = loader.sources_with_rss()
    # v6.0.0 商业媒体源（FT中文网/CNBC 等配置了 RSS）
    assert len(with_rss) >= 2, f"非空 RSS 站点过少: {len(with_rss)}"
    # 所有返回项都有非空 rss_feeds
    for s in with_rss:
        assert s.get("rss_feeds")


# ============================================================
# 3. SentimentCrawler._query_source 的 RSS 分支
# ============================================================

def _fake_source(name="东方财富", rss=None):
    return {"name": name, "category": "authoritative",
            "search_urls": [], "rss_feeds": rss or ["https://example.com/rss"],
            "credibility": 10, "language": "zh", "tags": []}


def test_query_source_uses_rss(monkeypatch):
    """配置了 rss_feeds 的源走 RSS 分支产出文章"""
    crawler = SentimentCrawler(use_rss=True)

    class FakeFetcher:
        def fetch(self, feed):
            return [RssItem(title="贵州茅台业绩增长", link="https://example.com/1",
                            description="增 30%", pub_date="2026-08-01")]

    crawler._rss_fetcher = FakeFetcher()
    crawler._time_up = lambda: False

    arts = list(crawler._query_source(
        _fake_source(), "贵州茅台", "贵州茅台", "listed_company", "上市公司",
        cutoff_time=None))
    assert len(arts) == 1
    assert arts[0].title == "贵州茅台业绩增长"


def test_query_source_rss_filters_by_keyword(monkeypatch):
    """RSS 条目不含关键词时被过滤"""
    crawler = SentimentCrawler(use_rss=True)

    class FakeFetcher:
        def fetch(self, feed):
            return [RssItem(title="无关新闻", link="https://example.com/x",
                            description="天气", pub_date="2026-08-01")]

    crawler._rss_fetcher = FakeFetcher()
    crawler._time_up = lambda: False
    arts = list(crawler._query_source(
        _fake_source(), "贵州茅台", "贵州茅台", "listed_company", "上市公司",
        cutoff_time=None))
    assert arts == []


def test_query_source_rss_disabled(monkeypatch):
    """use_rss=False 时不走 RSS 分支"""
    crawler = SentimentCrawler(use_rss=False)
    called = {"n": 0}

    class FakeFetcher:
        def fetch(self, feed):
            called["n"] += 1
            return []

    crawler._rss_fetcher = FakeFetcher()
    crawler._time_up = lambda: False
    list(crawler._query_source(_fake_source(), "贵州茅台", "贵州茅台", "x", "y", None))
    assert called["n"] == 0


def test_query_source_rss_fetch_exception_safe(monkeypatch):
    """RSS 抓取抛异常时跳过不崩"""
    crawler = SentimentCrawler(use_rss=True)

    class BoomFetcher:
        def fetch(self, feed):
            raise RuntimeError("rss down")

    crawler._rss_fetcher = BoomFetcher()
    crawler._time_up = lambda: False
    arts = list(crawler._query_source(_fake_source(), "贵州茅台", "贵州茅台", "x", "y", None))
    assert arts == []


def test_crawl_sentiment_accepts_use_rss():
    from scripts.sentiment_crawler import crawl_sentiment
    # 仅验证签名可传 use_rss 不破坏（dry_run 不发网络）
    snap = crawl_sentiment(targets=["贵州茅台"], dry_run=True, use_rss=True, max_articles=5)
    assert snap is not None
    assert snap.is_plan or not snap.articles

# ═══════════ 原 test_akshare_wiring.py ═══════════
import pytest

from scripts.akshare_fallback import akshare_to_records, fallback_akshare


# ============================================================
# 1. akshare_fallback 公共 helper
# ============================================================

def test_akshare_to_records_none():
    assert akshare_to_records(None) == []


def test_akshare_to_records_list_of_dict():
    assert akshare_to_records([{"a": 1, "b": 2}]) == [{"a": 1, "b": 2}]


def test_akshare_to_records_with_map(monkeypatch):
    class FakeDF:
        def to_dict(self, orient):
            return [{"标题": "A", "链接": "http://x", "其他": "y"}]

    out = akshare_to_records(FakeDF(), {"title": ["标题"], "url": ["链接"]})
    assert out == [{"title": "A", "url": "http://x"}]


def test_akshare_to_records_bad_type():
    assert akshare_to_records("not-a-list") == []


def test_fallback_akshare_no_such_func_returns_empty():
    # akshare 未装或函数不存在 → 返回 [] 不抛
    assert fallback_akshare("__no_such_func__", {}) == []


# ============================================================
# 2. cls_scraper 兜底接线
# ============================================================

def test_cls_get_telegraph_falls_back(monkeypatch):
    """主路径失败时降级到 akshare"""
    from scripts import cls_scraper

    monkeypatch.setattr(cls_scraper, "http_post", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("blocked")))
    fake = [{"title": "降级新闻", "url": "http://x", "publish_time": "2026-08-01"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)

    out = cls_scraper.get_telegraph(limit=5)
    assert out == fake


def test_cls_get_hot_articles_falls_back(monkeypatch):
    from scripts import cls_scraper

    monkeypatch.setattr(cls_scraper, "http_post", lambda *a, **k: None)  # 返回空 → 主路径空
    fake = [{"title": "hot"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)

    # 主路径 resp is None → 直接 return []（不触发 except），只验证 except 分支的降级
    # 通过抛异常验证
    monkeypatch.setattr(cls_scraper, "http_post", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    assert cls_scraper.get_hot_articles(limit=3) == fake


def test_cls_search_articles_falls_back(monkeypatch):
    from scripts import cls_scraper

    monkeypatch.setattr(cls_scraper, "http_post", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    fake = [{"title": "搜到", "url": "http://y"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    assert cls_scraper.search_articles("茅台", limit=3) == fake


def test_cls_fallback_internal_import_error_safe(monkeypatch):
    """fallback_akshare 本身抛异常时，scraper 返回空不崩"""
    from scripts import cls_scraper

    monkeypatch.setattr(cls_scraper, "http_post", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))

    def _boom(*a, **k):
        raise RuntimeError("akshare broken")

    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", _boom)
    assert cls_scraper.get_telegraph(limit=3) == []


# ============================================================
# 3. jisilu 兜底接线
# ============================================================

def test_jisilu_bond_fallback(monkeypatch):
    from scripts.jisilu_scraper import _akshare_bond_fallback

    fake = [{"bond_id": "113050", "bond_nm": "南银转债", "price": 120.5}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    assert _akshare_bond_fallback() == fake


def test_jisilu_bond_fallback_returns_empty_on_error(monkeypatch):
    from scripts.jisilu_scraper import _akshare_bond_fallback

    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    assert _akshare_bond_fallback() == []


def test_jisilu_get_convertible_bonds_falls_back(monkeypatch):
    """resp is None 时降级到 akshare"""
    from scripts import jisilu_scraper

    monkeypatch.setattr(jisilu_scraper, "get_session", lambda headers=None: None)
    monkeypatch.setattr(jisilu_scraper, "http_get", lambda *a, **k: None)
    monkeypatch.setattr(jisilu_scraper, "rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(jisilu_scraper, "http_post", lambda *a, **k: None)
    fake = [{"bond_id": "110000"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    assert jisilu_scraper.get_convertible_bonds() == fake


# ============================================================
# 4. sina / wallstreetcn 兜底接线
# ============================================================

def test_sina_realtime_falls_back(monkeypatch):
    from scripts import sina_scraper

    monkeypatch.setattr(sina_scraper, "fetch_text", lambda *a, **k: "")
    fake = [{"代码": "600519", "名称": "贵州茅台", "最新价": 1800.0, "涨跌幅": 2.3}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    out = sina_scraper.get_realtime_quote(["600519"])
    assert "600519" in out
    assert out["600519"]["name"] == "贵州茅台"


def test_wallstreetcn_live_falls_back(monkeypatch):
    from scripts import wallstreetcn_scraper

    monkeypatch.setattr(wallstreetcn_scraper, "http_get_json", lambda *a, **k: None)
    monkeypatch.setattr(wallstreetcn_scraper, "rate_limit", lambda *a, **k: None)
    fake = [{"title": "快讯", "content_text": "内容", "uri": "http://x"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    out = wallstreetcn_scraper.get_live_news(limit=5)
    assert out["total"] == 1
    assert out["items"][0]["title"] == "快讯"


def test_wallstreetcn_articles_falls_back(monkeypatch):
    from scripts import wallstreetcn_scraper

    monkeypatch.setattr(wallstreetcn_scraper, "http_get_json", lambda *a, **k: None)
    monkeypatch.setattr(wallstreetcn_scraper, "rate_limit", lambda *a, **k: None)
    fake = [{"title": "文章"}]
    monkeypatch.setattr("scripts.akshare_fallback.fallback_akshare", lambda *a, **k: fake)
    out = wallstreetcn_scraper.get_articles(limit=5)
    assert out["total"] == 1


# ============================================================
# 5. requests 限流接线（B4）
# ============================================================

def test_ratelimited_session_calls_rate_limit(monkeypatch):
    from scripts.http_utils import RatelimitedSession

    calls = []
    monkeypatch.setattr("scripts.http_utils.rate_limit", lambda *a, **k: calls.append(k.get("url")))

    class FakeResp:
        def __init__(self): self.ok = True

    class FakeSession:
        def __init__(self): self.last_url = None
        def get(self, url, **kw): self.last_url = url; return FakeResp()

    inner = FakeSession()
    rs = RatelimitedSession(inner)
    rs.get("https://eastmoney.com/api?a=1")
    assert inner.last_url == "https://eastmoney.com/api?a=1"
    assert calls == ["https://eastmoney.com/api?a=1"]


def test_ratelimited_session_proxies_attributes():
    from scripts.http_utils import RatelimitedSession

    class Fake:
        def __init__(self): self.headers = {"UA": "x"}
        def close(self): return "closed"

    rs = RatelimitedSession(Fake())
    assert rs.headers == {"UA": "x"}
    assert rs.close() == "closed"


def test_company_report_session_is_ratelimited():
    from scripts.company_report_scraper import EastMoneyReportAPI
    from scripts.http_utils import RatelimitedSession

    api = EastMoneyReportAPI()
    if api.session is not None:  # requests 可用时
        assert isinstance(api.session, RatelimitedSession)


def test_news_session_is_ratelimited():
    from scripts.news_scraper import EastMoneyNewsAPI
    from scripts.http_utils import RatelimitedSession

    api = EastMoneyNewsAPI()
    if api.session is not None:
        assert isinstance(api.session, RatelimitedSession)


def test_em_json_get_requests_branch_ratelimited(monkeypatch):
    """_em_json_get 的 requests 分支也调用 rate_limit"""
    from scripts import eastmoney_scraper

    rate_calls = []
    monkeypatch.setattr("scripts.http_utils.rate_limit", lambda *a, **k: rate_calls.append(k.get("url", "")))

    class FakeResp:
        text = '{"ok": true}'
        def raise_for_status(self): pass

    monkeypatch.setattr(eastmoney_scraper, "_requests", type("R", (), {"get": lambda *a, **k: FakeResp()})())
    monkeypatch.setattr(eastmoney_scraper, "_HAS_REQUESTS", True)

    out = eastmoney_scraper._em_json_get("https://push2.eastmoney.com/api/1")
    assert out == {"ok": True}
    assert len(rate_calls) == 1

# ═══════════ 原 test_eastmoney_new.py ═══════════
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))


# ==================== 两融 ====================

class TestMarginTrading(unittest.TestCase):

    def _sample(self):
        return [{
            "DATE": "2026-07-31 00:00:00", "MARKET": "1", "SCODE": "600519",
            "SECNAME": "贵州茅台", "RZYE": "18520000000", "RQYE": "130000000",
            "RZRQYE": "18650000000", "RZRQYECZ": "210000000",
            "RZMRE": "560000000", "RZCHE": "380000000", "RZJME": "180000000",
            "RQMCL": "125000", "RQYL": "89000",
        }]

    def test_parse_fields(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get",
                        return_value=self._sample()):
            from eastmoney_scraper import get_margin_trading
            r = get_margin_trading(limit=10)
            self.assertEqual(len(r), 1)
            item = r[0]
            self.assertEqual(item["code"], "600519")
            self.assertEqual(item["name"], "贵州茅台")
            self.assertEqual(item["margin_balance"], 185.2)   # 亿元
            self.assertEqual(item["short_balance"], 1.3)
            self.assertEqual(item["margin_short_total"], 186.5)
            self.assertEqual(item["margin_net_buy"], 1.8)

    def test_empty_on_failure(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=[]):
            from eastmoney_scraper import get_margin_trading
            self.assertEqual(get_margin_trading(), [])

    def test_date_filter(self):
        data = [{"DATE": "2026-07-31 00:00:00", "SCODE": "600519", "SECNAME": "A", "RZYE": "1"},
                {"DATE": "2026-07-01 00:00:00", "SCODE": "000001", "SECNAME": "B", "RZYE": "2"}]
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=data):
            from eastmoney_scraper import get_margin_trading
            r = get_margin_trading(start_date="2026-07-30", end_date="2026-07-31")
            self.assertEqual(len(r), 1)
            self.assertEqual(r[0]["code"], "600519")

    def test_market_filter_passed(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get",
                        return_value=[]) as mocked:
            from eastmoney_scraper import get_margin_trading
            get_margin_trading(market="sh")
            # 校验 filter 包含 MARKET='1'
            args, kwargs = mocked.call_args
            self.assertIn("(MARKET='1')", kwargs.get("filter_str", ""))


# ==================== 大宗交易 ====================

class TestBlockTrades(unittest.TestCase):

    def test_parse_datacenter(self):
        data = [{
            "TRADE_DATE": "2026-07-31 00:00:00", "SECURITY_CODE": "600519",
            "SECURITY_NAME_ABBR": "贵州茅台", "DEAL_PRICE": 1600.0,
            "CLOSE_PRICE": 1650.0, "PREMIUM_RATIO": -0.0303,
            "DEAL_VOLUME": 500000, "DEAL_AMT": 800000000,
            "BUYER_NAME": "机构专用", "SELLER_NAME": "中信证券",
            "CHANGE_RATE": 1.2, "TURNOVER_RATE": 0.5,
        }]
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=data):
            from eastmoney_scraper import get_block_trades
            r = get_block_trades(limit=10)
            self.assertEqual(len(r), 1)
            item = r[0]
            self.assertEqual(item["code"], "600519")
            self.assertEqual(item["price"], 1600.0)
            self.assertEqual(item["discount_pct"], -3.03)
            self.assertEqual(item["volume"], 500000)
            self.assertEqual(item["buyer_branch"], "机构专用")

    def test_empty_on_failure(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=[]):
            from eastmoney_scraper import get_block_trades
            self.assertEqual(get_block_trades(), [])


# ==================== ETF 资金流 ====================

class TestEtfFundFlow(unittest.TestCase):

    def test_parse(self):
        data = {"data": {"diff": [{
            "f12": "510050", "f14": "上证50ETF", "f2": 2.865, "f3": 0.35,
            "f20": 58050000000, "f62": 250000000, "f66": 120000000,
            "f72": 130000000, "f78": -50000000, "f84": -200000000,
            "f124": "2026-07-31",
        }]}}
        with mock.patch("eastmoney_scraper._em_json_get", return_value=data):
            from eastmoney_scraper import get_etf_fund_flow
            r = get_etf_fund_flow(limit=10)
            self.assertEqual(len(r), 1)
            item = r[0]
            self.assertEqual(item["code"], "510050")
            self.assertEqual(item["name"], "上证50ETF")
            self.assertEqual(item["main_net_inflow"], 2.5)
            self.assertEqual(item["super_large_net"], 1.2)

    def test_empty_on_failure(self):
        with mock.patch("eastmoney_scraper._em_json_get", return_value=None):
            from eastmoney_scraper import get_etf_fund_flow
            self.assertEqual(get_etf_fund_flow(), [])


# ==================== 龙虎榜席位 ====================

class TestDragonTigerSeats(unittest.TestCase):

    def test_parse(self):
        data = [{
            "SECURITY_CODE": "000628", "SECURITY_NAME_ABBR": "高新发展",
            "TRADE_DATE": "2026-07-31 00:00:00",
            "BILLBOARD_BUY_AMT": 1580000000, "BILLBOARD_SELL_AMT": 1230000000,
            "BILLBOARD_NET_AMT": 350000000, "CHANGE_RATE": 10.02,
            "CLOSE_PRICE": 35.5, "EXPLANATION": "日涨幅偏离值达7%",
            "BUY_RATIO": 8.5, "SELL_RATIO": 6.2,
            "BUY_SEAT": "机构专用；中信证券深圳分公司",
            "SELL_SEAT": "机构专用",
        }]
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=data):
            from eastmoney_scraper import get_dragon_tiger_seats
            r = get_dragon_tiger_seats("000628")
            self.assertEqual(r["code"], "000628")
            self.assertEqual(r["total_buy"], 15.8)
            self.assertEqual(r["net"], 3.5)
            self.assertIn("机构专用", r["buy_seats"])

    def test_fallback_on_empty(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=[]), \
             mock.patch("eastmoney_scraper.get_dragon_tiger", return_value=[]):
            from eastmoney_scraper import get_dragon_tiger_seats
            r = get_dragon_tiger_seats("000628")
            self.assertIn("warning", r)
            self.assertIn("error", r)


# ==================== 股东增减持 ====================

class TestShareholderChanges(unittest.TestCase):

    def _sample(self):
        return [{
            "CHANGE_DATE": "2026-07-31 00:00:00", "SECURITY_CODE": "600519",
            "SECURITY_NAME": "贵州茅台", "PERSON_NAME": "张三",
            "CHANGE_SHARES": -50000, "CHANGE_RATIO": -0.12,
            "AVERAGE_PRICE": 1650.0, "CHANGE_AMOUNT": -82500000,
            "CHANGE_AFTER_HOLDNUM": 25000000, "CHANGE_REASON": "个人资金需求",
            "POSITION_NAME": "董事",
        }]

    def test_parse_direction(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get",
                        return_value=self._sample()):
            from eastmoney_scraper import get_shareholder_changes
            r = get_shareholder_changes(limit=10)
            self.assertEqual(len(r), 1)
            item = r[0]
            # 负变动 → 减持
            self.assertEqual(item["change_type"], "减持")
            self.assertEqual(item["change_shares"], -50000)
            self.assertEqual(item["person"], "张三")

    def test_change_type_filter(self):
        data = self._sample() + [{
            "CHANGE_DATE": "2026-07-30 00:00:00", "SECURITY_CODE": "000001",
            "SECURITY_NAME": "平安银行", "PERSON_NAME": "李四",
            "CHANGE_SHARES": 100000, "CHANGE_REASON": "增持",
            "POSITION_NAME": "",
        }]
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=data):
            from eastmoney_scraper import get_shareholder_changes
            r = get_shareholder_changes(change_type="增持")
            self.assertEqual(len(r), 1)
            self.assertEqual(r[0]["person"], "李四")

    def test_empty_on_failure(self):
        with mock.patch("eastmoney_scraper._em_datacenter_get", return_value=[]):
            from eastmoney_scraper import get_shareholder_changes
            self.assertEqual(get_shareholder_changes(), [])


# ==================== 安全转换边界 ====================

class TestSafeConvertBoundary(unittest.TestCase):

    def test_safe_float_edge(self):
        from eastmoney_scraper import _safe_float
        self.assertEqual(_safe_float(None), 0.0)
        self.assertEqual(_safe_float("-"), 0.0)
        self.assertEqual(_safe_float("--"), 0.0)
        self.assertEqual(_safe_float(""), 0.0)
        self.assertEqual(_safe_float("1.23"), 1.23)
        self.assertEqual(_safe_float("abc", 9.9), 9.9)

    def test_safe_int_edge(self):
        from eastmoney_scraper import _safe_int
        self.assertEqual(_safe_int("0"), 0)
        self.assertEqual(_safe_int(None), 0)
        self.assertEqual(_safe_int("42"), 42)


if __name__ == "__main__":
    unittest.main()

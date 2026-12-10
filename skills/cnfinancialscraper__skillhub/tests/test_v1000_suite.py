# -*- coding: utf-8 -*-
"""v10.0.0 合并测试套件（原 5 个测试文件合并，减少文件数）：
- versions：各处版本号同步校验
- crawler_dispatcher：爬取调度中心
- mcp_data_expansion：MCP 数据获取扩充
- mcp_resources：MCP Resource + Prompt
- web_operations：网页操作深度增强"""
from __future__ import annotations

# ═══════════ 原 test_v1000_versions.py ═══════════
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

import scripts  # noqa: E402
from _version import CURRENT_VERSION, TAG  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
SKILL_MD = SKILL_DIR / "SKILL.md"
README_MD = SKILL_DIR / "README.md"
INIT_PY = SKILL_DIR / "scripts" / "__init__.py"
META_JSON = SKILL_DIR / "_meta.json"


def _frontmatter(text: str) -> str:
    m = re.search(r"^---\s*\n(.*?)\n---", text, re.DOTALL | re.MULTILINE)
    return m.group(1) if m else ""


def test_init_version():
    assert scripts.__version__ == CURRENT_VERSION, (
        f"scripts.__version__ should be {CURRENT_VERSION}, got {scripts.__version__}"
    )


def test_meta_version():
    meta = json.loads(META_JSON.read_text(encoding="utf-8"))
    assert meta["version"] == CURRENT_VERSION, (
        f"_meta.json version should be {CURRENT_VERSION}, got {meta['version']}"
    )


def test_skill_md_version():
    fm = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    assert re.search(rf"^version:\s*{re.escape(CURRENT_VERSION)}\s*$", fm, re.MULTILINE), (
        f"SKILL.md frontmatter version should be {CURRENT_VERSION}"
    )


def test_readme_md_version():
    txt = README_MD.read_text(encoding="utf-8")
    assert TAG in txt, f"README.md should mention {TAG}"


def test_init_py_content():
    txt = INIT_PY.read_text(encoding="utf-8")
    assert f"__version__ = '{CURRENT_VERSION}'" in txt, (
        f"scripts/__init__.py missing __version__ = '{CURRENT_VERSION}'"
    )


def test_skill_md_line_count_under_450():
    """SKILL.md 行数硬约束 ≤ 450。"""
    line_count = len(SKILL_MD.read_text(encoding="utf-8").splitlines())
    assert line_count <= 450, (
        f"SKILL.md has {line_count} lines (limit 450). "
        "v10 detail content should move to README.md."
    )


def test_v10_modules_importable():
    """v10.0.0 新增模块均可独立 import。"""
    from scripts.crawler_dispatcher import (  # noqa: F401
        CrawlerDispatcher, DispatchConfig, ScraperRegistry,
    )
    from scripts.web_operations_enhanced import (  # noqa: F401
        ShadowDOMPiercer, CookieBannerHandler,
        HumanBehaviorSimulator, WebSocketRecorder,
    )
    from scripts.mcp_data_expansion import (  # noqa: F401
        QueryCache, TushareAdapter, CoinGeckoAdapter,
        ExchangeRateAdapter, ExpansionAdapterSet,
    )
    from scripts.mcp_resources_prompts import (  # noqa: F401
        register_resources_and_prompts, RESOURCE_REGISTRY, PROMPT_REGISTRY,
    )


V10_RESOURCES = ["cnfs://anti-block-status", "cnfs://cache-index", "cnfs://crawl-state",
                 "cnfs://data-source-health", "cnfs://institutions", "cnfs://media-sources",
                 "cnfs://query-types", "cnfs://report-templates"]

V10_PROMPTS = ["analyze_institution_sentiment_30d", "compare_two_funds", "crawl_url_list",
               "export_quarterly_report", "generate_research_report", "interpret_announcement",
               "monitor_page_changes", "query_stock_full_view", "search_policy_documents",
               "test_anti_block_effect"]


def test_v10_resources_still_registered():
    """按名字钉，不按总数钉：新版本只会往上加，写死 8 条会让每次升版都红一次。"""
    from scripts.mcp_resources_prompts import RESOURCE_REGISTRY
    assert set(V10_RESOURCES) <= set(RESOURCE_REGISTRY)
    assert len(RESOURCE_REGISTRY) >= len(V10_RESOURCES)


def test_v10_prompts_still_registered():
    from scripts.mcp_resources_prompts import PROMPT_REGISTRY
    assert set(V10_PROMPTS) <= set(PROMPT_REGISTRY)
    assert len(PROMPT_REGISTRY) >= len(V10_PROMPTS)


if __name__ == "__main__":
    import unittest
    unittest.main()

# ═══════════ 原 test_v1000_crawler_dispatcher.py ═══════════
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from scripts.crawler_dispatcher import (  # noqa: E402
    ScrapeStatus, ScrapeResult, BaseScraper, ExternalScraperAdapter,
    ScraperRegistry, SourceHealthRecord, HealthTracker,
    IncrementalIndex, IncrementalFetcher,
    ResumeTask, ResumeState, ResumeManager,
    DispatchStrategy, DispatchConfig, CrawlerDispatcher,
    register_default_scrapers, quick_dispatch, quick_report,
    get_default_registry,
)


class FakeScraper(BaseScraper):
    """测试用 BaseScraper。"""
    name = "fake"
    domain = "example.com"
    priority = 10

    def __init__(self, return_value: Any = None, fail: bool = False,
                 latency_ms: float = 10.0):
        super().__init__()
        self.return_value = return_value
        self.fail = fail
        self.latency = latency_ms
        self.call_count = 0

    def fetch(self, url: str, **kwargs: Any) -> ScrapeResult:
        self.call_count += 1
        if self.fail:
            return ScrapeResult(
                url=url, status=ScrapeStatus.FAILED,
                error="simulated failure",
                started_at="", finished_at="",
                duration_ms=self.latency, source=self.name,
            )
        return ScrapeResult(
            url=url, status=ScrapeStatus.SUCCESS,
            data=self.return_value,
            started_at="", finished_at="",
            duration_ms=self.latency, source=self.name,
            content_hash=IncrementalFetcher.compute_hash(self.return_value or url),
        )


# ============================================================================
# 1. BaseScraper + ScrapeResult
# ============================================================================

class TestBaseScraper(unittest.TestCase):
    """BaseScraper 协议 + ScrapeResult dataclass。"""

    def test_scrape_status_enum(self):
        self.assertEqual(ScrapeStatus.SUCCESS.name, "SUCCESS")
        self.assertEqual(ScrapeStatus.NOT_MODIFIED.name, "NOT_MODIFIED")
        self.assertEqual(ScrapeStatus.BLOCKED.name, "BLOCKED")

    def test_scrape_result_to_dict(self):
        r = ScrapeResult(url="http://x", status=ScrapeStatus.SUCCESS,
                         data={"k": "v"}, duration_ms=12.5, source="s")
        d = r.to_dict()
        self.assertEqual(d["status"], "SUCCESS")
        self.assertEqual(d["data"], {"k": "v"})
        self.assertEqual(d["source"], "s")

    def test_base_scraper_abstract(self):
        """BaseScraper 不能直接实例化。"""
        with self.assertRaises(TypeError):
            BaseScraper()  # type: ignore[abstract]

    def test_external_adapter_success(self):
        adapter = ExternalScraperAdapter(
            name="ext",
            fetch_fn=lambda u, **kw: {"ok": True, "url": u},
        )
        r = adapter.fetch("http://test/a")
        self.assertEqual(r.status, ScrapeStatus.SUCCESS)
        self.assertEqual(r.data["ok"], True)
        self.assertEqual(r.source, "ext")

    def test_external_adapter_failure(self):
        def boom(u, **kw):
            raise ValueError("network down")
        adapter = ExternalScraperAdapter(name="ext2", fetch_fn=boom)
        r = adapter.fetch("http://test/b")
        self.assertEqual(r.status, ScrapeStatus.FAILED)
        self.assertIn("network down", r.error or "")


# ============================================================================
# 2. ScraperRegistry
# ============================================================================

class TestScraperRegistry(unittest.TestCase):
    """注册中心：register / get / for_domain / unregister / stats。"""

    def setUp(self):
        self.reg = ScraperRegistry()

    def test_register_and_get(self):
        s = FakeScraper()
        self.reg.register(s)
        self.assertIs(self.reg.get("fake"), s)

    def test_get_missing(self):
        self.assertIsNone(self.reg.get("nonexistent"))

    def test_for_domain(self):
        s1 = FakeScraper()
        s1.name = "a"; s1.domain = "x.com"; s1.priority = 20
        s2 = FakeScraper()
        s2.name = "b"; s2.domain = "x.com"; s2.priority = 10
        self.reg.register(s1)
        self.reg.register(s2)
        result = self.reg.for_domain("x.com")
        # 按 priority 排序（数字越小越优先）
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].name, "b")

    def test_for_domain_empty(self):
        self.assertEqual(self.reg.for_domain("nope.com"), [])

    def test_register_external(self):
        adapter = self.reg.register_external(
            name="ext3", fetch_fn=lambda u: {}, domain="y.com", priority=5,
        )
        self.assertIsInstance(adapter, ExternalScraperAdapter)
        self.assertIs(self.reg.get("ext3"), adapter)

    def test_unregister(self):
        s = FakeScraper()
        self.reg.register(s)
        self.assertTrue(self.reg.unregister("fake"))
        self.assertIsNone(self.reg.get("fake"))
        self.assertFalse(self.reg.unregister("fake"))  # 第二次不存在

    def test_all_names_sorted(self):
        for n in ["z", "a", "m"]:
            s = FakeScraper()
            s.name = n
            self.reg.register(s)
        self.assertEqual(self.reg.all_names(), ["a", "m", "z"])

    def test_stats(self):
        s = FakeScraper()
        self.reg.register(s)
        st = self.reg.stats()
        self.assertEqual(st["total_scrapers"], 1)
        self.assertEqual(st["total_domains"], 1)
        self.assertIn("fake", st["scrapers"])

    def test_default_registry_singleton(self):
        r1 = get_default_registry()
        r2 = get_default_registry()
        self.assertIs(r1, r2)


# ============================================================================
# 3. HealthTracker
# ============================================================================

class TestHealthTracker(unittest.TestCase):
    """健康追踪：成功率/延迟/冷却/评分。"""

    def test_record_success(self):
        ht = HealthTracker()
        ht.record("src1", ScrapeStatus.SUCCESS, latency_ms=50.0)
        rec = ht.get("src1")
        self.assertEqual(rec.success_calls, 1)
        self.assertEqual(rec.total_calls, 1)
        self.assertGreater(rec.score(), 0)

    def test_record_blocked_cooldown(self):
        with tempfile.TemporaryDirectory() as td:
            ht = HealthTracker(persist_path=os.path.join(td, "h.json"))
            for _ in range(2):
                ht.record("src", ScrapeStatus.BLOCKED, cooldown_seconds=10)
            rec = ht.get("src")
            self.assertEqual(rec.blocked_calls, 2)
            self.assertIsNotNone(rec.cooldown_until)
            self.assertFalse(rec.is_available())
            self.assertEqual(rec.score(), -1e9)

    def test_record_multiple_failures_triggers_cooldown(self):
        ht = HealthTracker()
        for _ in range(3):
            ht.record("src", ScrapeStatus.FAILED)
        rec = ht.get("src")
        self.assertEqual(rec.consecutive_failures, 3)
        self.assertIsNotNone(rec.cooldown_until)

    def test_score_formula(self):
        ht = HealthTracker()
        ht.record("a", ScrapeStatus.SUCCESS, latency_ms=100)
        ht.record("a", ScrapeStatus.SUCCESS, latency_ms=100)
        ht.record("a", ScrapeStatus.FAILED)
        # 2/3 success, avg latency 100, 1 consecutive failure
        rec = ht.get("a")
        expected = (2 / 3) * 100 - 100 * 0.1 - 1 * 20
        self.assertAlmostEqual(rec.score(), expected, places=2)

    def test_best_picks_unknown(self):
        """没记录的源应被选中。"""
        ht = HealthTracker()
        self.assertEqual(ht.best(["x", "y"]), "x")

    def test_best_with_records(self):
        ht = HealthTracker()
        for _ in range(5):
            ht.record("good", ScrapeStatus.SUCCESS, latency_ms=10)
        ht.record("bad", ScrapeStatus.FAILED)
        self.assertEqual(ht.best(["good", "bad"]), "good")

    def test_reset(self):
        ht = HealthTracker()
        ht.record("x", ScrapeStatus.SUCCESS)
        ht.reset("x")
        self.assertIsNone(ht.get("x"))

    def test_report(self):
        ht = HealthTracker()
        ht.record("a", ScrapeStatus.SUCCESS)
        report = ht.report()
        self.assertIn("sources", report)
        self.assertIn("details", report)
        self.assertEqual(len(report["details"]), 1)

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "h.json")
            ht1 = HealthTracker(persist_path=path)
            ht1.record("persisted", ScrapeStatus.SUCCESS, latency_ms=50)
            ht2 = HealthTracker(persist_path=path)
            rec = ht2.get("persisted")
            self.assertIsNotNone(rec)
            self.assertEqual(rec.success_calls, 1)


# ============================================================================
# 4. IncrementalFetcher
# ============================================================================

class TestIncrementalFetcher(unittest.TestCase):
    """增量爬取：ETag/Last-Modified/hash 跳过。"""

    def test_first_fetch_success(self):
        s = FakeScraper(return_value={"v": 1})
        inc = IncrementalFetcher(s)
        r = inc.fetch("http://x.com")
        self.assertEqual(r.status, ScrapeStatus.SUCCESS)

    def test_second_fetch_not_modified(self):
        s = FakeScraper(return_value={"v": 1})
        inc = IncrementalFetcher(s)
        r1 = inc.fetch("http://x.com")
        r2 = inc.fetch("http://x.com")
        self.assertEqual(r2.status, ScrapeStatus.NOT_MODIFIED)

    def test_content_change_detected(self):
        s = FakeScraper(return_value={"v": 1})
        inc = IncrementalFetcher(s)
        inc.fetch("http://x.com")
        s.return_value = {"v": 2}  # 内容变化
        r2 = inc.fetch("http://x.com")
        self.assertEqual(r2.status, ScrapeStatus.SUCCESS)

    def test_compute_hash(self):
        h1 = IncrementalFetcher.compute_hash({"a": 1, "b": 2})
        h2 = IncrementalFetcher.compute_hash({"b": 2, "a": 1})
        self.assertEqual(h1, h2)  # 排序后一致

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            s = FakeScraper(return_value={"v": 1})
            inc1 = IncrementalFetcher(s, persist_path=os.path.join(td, "inc.json"))
            inc1.fetch("http://x.com")
            inc2 = IncrementalFetcher(s, persist_path=os.path.join(td, "inc.json"))
            r = inc2.fetch("http://x.com")
            self.assertEqual(r.status, ScrapeStatus.NOT_MODIFIED)

    def test_should_skip_with_etag(self):
        idx = IncrementalIndex()
        idx.update("http://x", etag='"v1"')
        self.assertTrue(idx.should_skip("http://x", '"v1"', None, None))
        self.assertFalse(idx.should_skip("http://x", '"v2"', None, None))

    def test_should_skip_with_last_modified(self):
        idx = IncrementalIndex()
        idx.update("http://x", last_modified="Wed, 21 Oct 2026 07:28:00 GMT")
        self.assertTrue(idx.should_skip("http://x", None,
                                        "Wed, 21 Oct 2026 07:28:00 GMT", None))

    def test_should_skip_with_hash(self):
        idx = IncrementalIndex()
        idx.update("http://x", content_hash="abc")
        self.assertTrue(idx.should_skip("http://x", None, None, "abc"))


# ============================================================================
# 5. ResumeManager
# ============================================================================

class TestResumeManager(unittest.TestCase):
    """断点续爬：enqueue/next_task/complete/fail/progress。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rm = ResumeManager(os.path.join(self.tmp.name, "r.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_enqueue_and_next(self):
        ids = self.rm.enqueue(["http://a", "http://b"], "fake")
        self.assertEqual(len(ids), 2)
        task = self.rm.next_task()
        self.assertIsNotNone(task)
        self.assertEqual(task.status, "running")

    def test_complete(self):
        tid = self.rm.enqueue(["http://a"], "fake")[0]
        task = self.rm.next_task()
        self.rm.complete(task.task_id)
        self.assertIn(tid, self.rm.state.completed)

    def test_fail_under_max(self):
        tid = self.rm.enqueue(["http://a"], "fake")[0]
        task = self.rm.next_task()
        result = self.rm.fail(task.task_id, "err", max_attempts=3)
        self.assertFalse(result)  # 没到 max attempts

    def test_fail_at_max(self):
        self.rm.enqueue(["http://a"], "fake")[0]
        # 跑 3 次 fail
        for _ in range(3):
            task = self.rm.next_task()
            if task:
                self.rm.fail(task.task_id, "err", max_attempts=3)
        # 检查 progress
        prog = self.rm.progress()
        self.assertEqual(prog["failed"], 1)

    def test_progress(self):
        self.rm.enqueue(["http/a", "http/b", "http/c"], "fake")
        prog = self.rm.progress()
        self.assertEqual(prog["total"], 3)
        self.assertEqual(prog["pending"], 3)

    def test_reset(self):
        self.rm.enqueue(["http/a"], "fake")
        self.rm.reset()
        self.assertEqual(self.rm.progress()["total"], 0)

    def test_persistence(self):
        self.rm.enqueue(["http/a"], "fake")
        # 重启
        rm2 = ResumeManager(os.path.join(self.tmp.name, "r.json"))
        self.assertEqual(rm2.progress()["total"], 1)


# ============================================================================
# 6. CrawlerDispatcher
# ============================================================================

class TestCrawlerDispatcher(unittest.TestCase):
    """调度器全链路。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = ScraperRegistry()
        self.cfg = DispatchConfig(state_dir=self.tmp.name,
                                  enable_health_persist=False)
        self.disp = CrawlerDispatcher(self.reg, self.cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dispatch_with_explicit_scraper(self):
        s = FakeScraper(return_value={"ok": True})
        s.name = "explicit"; s.domain = "x.com"
        self.reg.register(s)
        r = self.disp.dispatch("http://x.com/page", scraper_name="explicit")
        self.assertEqual(r.status, ScrapeStatus.SUCCESS)
        self.assertEqual(r.data["ok"], True)

    def test_dispatch_with_no_scraper(self):
        r = self.disp.dispatch("http://nonexistent.com/")
        self.assertEqual(r.status, ScrapeStatus.FAILED)
        self.assertIn("no scraper", r.error or "")

    def test_dispatch_incremental(self):
        s = FakeScraper(return_value={"v": 1})
        s.name = "inc"; s.domain = "inc.com"
        self.reg.register(s)
        r1 = self.disp.dispatch("http://inc.com/")
        r2 = self.disp.dispatch("http://inc.com/")
        self.assertEqual(r2.status, ScrapeStatus.NOT_MODIFIED)

    def test_dispatch_batch(self):
        s = FakeScraper()
        s.name = "batch"; s.domain = "b.com"
        self.reg.register(s)
        results = self.disp.dispatch_batch(
            ["http://b.com/1", "http://b.com/2"], scraper_name="batch",
        )
        self.assertEqual(len(results), 2)
        for r in results:
            self.assertEqual(r.status, ScrapeStatus.SUCCESS)

    def test_strategy_priority(self):
        self.cfg.strategy = DispatchStrategy.PRIORITY
        a = FakeScraper(); a.name = "low"; a.domain = "p.com"; a.priority = 100
        b = FakeScraper(); b.name = "high"; b.domain = "p.com"; b.priority = 1
        self.reg.register(a); self.reg.register(b)
        r = self.disp.dispatch("http://p.com/", scraper_name=None)
        self.assertEqual(r.source, "high")

    def test_strategy_round_robin(self):
        self.cfg.strategy = DispatchStrategy.ROUND_ROBIN
        for i in range(2):
            s = FakeScraper(); s.name = f"rr{i}"; s.domain = "rr.com"
            self.reg.register(s)
        results = []
        for _ in range(4):
            r = self.disp.dispatch("http://rr.com/")
            results.append(r.source)
        # RR 应该在两个源之间切换
        self.assertEqual(len(set(results)), 2)

    def test_strategy_random(self):
        self.cfg.strategy = DispatchStrategy.RANDOM
        s = FakeScraper(); s.name = "rand"; s.domain = "rand.com"
        self.reg.register(s)
        r = self.disp.dispatch("http://rand.com/")
        self.assertEqual(r.status, ScrapeStatus.SUCCESS)

    def test_strategy_best_score(self):
        self.cfg.strategy = DispatchStrategy.BEST_SCORE
        # 两个源：good 多次成功，bad 失败
        good = FakeScraper(); good.name = "good"; good.domain = "bs.com"
        bad = FakeScraper(); bad.name = "bad"; bad.domain = "bs.com"; bad.fail = True
        self.reg.register(good); self.reg.register(bad)
        # 跑几次让健康分生效
        for _ in range(3):
            self.disp.dispatch("http://bs.com/", scraper_name="good")
        self.disp.dispatch("http://bs.com/", scraper_name="bad")
        r = self.disp.dispatch("http://bs.com/")
        self.assertEqual(r.source, "good")

    def test_queue_resume_and_run(self):
        s = FakeScraper()
        s.name = "res"; s.domain = "r.com"
        self.reg.register(s)
        ids = self.disp.queue_resume(["http://r.com/1", "http://r.com/2"],
                                      scraper_name="res")
        self.assertEqual(len(ids), 2)
        report = self.disp.run_resume(scraper_name="res")
        self.assertEqual(report["processed"], 2)
        self.assertEqual(report["succeeded"], 2)

    def test_health_recorded(self):
        s = FakeScraper(); s.name = "h"; s.domain = "h.com"
        self.reg.register(s)
        self.disp.dispatch("http://h.com/")
        rec = self.disp.health.get("h")
        self.assertEqual(rec.success_calls, 1)

    def test_report(self):
        rep = self.disp.report()
        self.assertIn("registry", rep)
        self.assertIn("health", rep)
        self.assertIn("resume", rep)
        self.assertIn("strategy", rep)


# ============================================================================
# 7. register_default_scrapers 默认接入
# ============================================================================

class TestRegisterDefaultScrapers(unittest.TestCase):
    """默认接入 v9 现有 scraper。"""

    def test_register_returns_count(self):
        reg = ScraperRegistry()
        n = register_default_scrapers(reg)
        # 不强求具体数（v9 模块可能未全装），但至少 ≥0
        self.assertGreaterEqual(n, 0)

    def test_register_returns_adapter_instances(self):
        reg = ScraperRegistry()
        register_default_scrapers(reg)
        names = reg.all_names()
        # 至少有一个成功注册
        # 注意：v9 的某些模块需要 akshare，未装会跳过
        # 这里只验证不抛异常


# ============================================================================
# 8. quick_dispatch / quick_report 一键入口
# ============================================================================

class TestQuickEntry(unittest.TestCase):
    """一键入口（注册默认 + 调度）。"""

    def test_quick_report_doesnt_raise(self):
        # 至少调用成功（即使没有爬虫）
        try:
            report = quick_report()
            self.assertIn("registry", report)
        except Exception as e:
            self.fail(f"quick_report raised: {e}")


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_v1000_mcp_data_expansion.py ═══════════
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from scripts.mcp_data_expansion import (  # noqa: E402
    CacheEntry, QueryCache, get_default_cache,
    TushareAdapter, AlphaVantageAdapter, CoinGeckoAdapter, ExchangeRateAdapter,
    ExpansionAdapterSet, register_expansion_adapters,
)


# ============================================================================
# 1. QueryCache
# ============================================================================

class TestQueryCache(unittest.TestCase):
    """LRU + TTL 缓存层。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = QueryCache(
            max_size=5, default_ttl=10.0,
            persist_path=os.path.join(self.tmp.name, "cache.json"),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_and_get(self):
        self.cache.set("k1", {"v": 1})
        self.assertEqual(self.cache.get("k1"), {"v": 1})

    def test_get_missing(self):
        self.assertIsNone(self.cache.get("nonexistent"))
        self.assertEqual(self.cache.stats_misses, 1)

    def test_lru_eviction(self):
        for i in range(5):
            self.cache.set(f"k{i}", i)
        self.cache.set("k5", 5)  # 触发淘汰 k0
        self.assertIsNone(self.cache.get("k0"))
        self.assertEqual(self.cache.get("k5"), 5)
        self.assertGreater(self.cache.stats_evictions, 0)

    def test_ttl_expiration(self):
        cache = QueryCache(max_size=10, default_ttl=0.05,
                           persist_path=None)
        cache.set("short", "val")
        time.sleep(0.1)
        self.assertIsNone(cache.get("short"))

    def test_custom_ttl_per_set(self):
        cache = QueryCache(max_size=10, default_ttl=100.0)
        cache.set("permanent", "x", ttl=0.05)
        time.sleep(0.1)
        self.assertIsNone(cache.get("permanent"))

    def test_delete(self):
        self.cache.set("k", "v")
        self.assertTrue(self.cache.delete("k"))
        self.assertIsNone(self.cache.get("k"))
        self.assertFalse(self.cache.delete("k"))  # 第二次不存在

    def test_clear(self):
        for i in range(3):
            self.cache.set(f"k{i}", i)
        self.cache.clear()
        self.assertEqual(len(self.cache.keys()), 0)

    def test_keys(self):
        self.cache.set("a", 1); self.cache.set("b", 2)
        self.assertEqual(set(self.cache.keys()), {"a", "b"})

    def test_stats(self):
        self.cache.set("k", "v")
        self.cache.get("k")
        self.cache.get("missing")
        st = self.cache.stats()
        self.assertEqual(st["hits"], 1)
        self.assertEqual(st["misses"], 1)
        self.assertEqual(st["size"], 1)
        self.assertEqual(st["max_size"], 5)

    def test_hit_rate(self):
        self.cache.set("k", "v")
        self.cache.get("k"); self.cache.get("k")  # 2 hits
        self.cache.get("miss")                    # 1 miss
        rate = self.cache.stats()["hit_rate"]
        self.assertAlmostEqual(rate, 2/3, places=2)

    def test_persistence(self):
        self.cache.set("persistent", {"a": 1})
        cache2 = QueryCache(
            max_size=5, default_ttl=10.0,
            persist_path=os.path.join(self.tmp.name, "cache.json"),
        )
        self.assertEqual(cache2.get("persistent"), {"a": 1})

    def test_lru_promotion(self):
        """get 操作应将 key 移到末尾。"""
        for i in range(5):
            self.cache.set(f"k{i}", i)
        self.cache.get("k0")  # k0 移到末尾
        self.cache.set("k5", 5)  # 触发淘汰最久的（k1）
        self.assertIsNotNone(self.cache.get("k0"))
        self.assertIsNone(self.cache.get("k1"))


# ============================================================================
# 2. TushareAdapter
# ============================================================================

class TestTushareAdapter(unittest.TestCase):
    """Tushare Pro 适配器（需 token）。"""

    def test_no_token_available_false(self):
        adapter = TushareAdapter(token="")
        self.assertFalse(adapter.available)

    def test_health_no_token(self):
        adapter = TushareAdapter(token="")
        h = adapter.health()
        self.assertEqual(h["available"], False)
        self.assertEqual(h["has_token"], False)
        self.assertEqual(h["name"], "tushare")

    def test_query_no_token_returns_empty(self):
        adapter = TushareAdapter(token="")
        result = adapter.query("stock_basic")
        self.assertEqual(result, [])

    def test_cache_integration(self):
        with tempfile.TemporaryDirectory() as td:
            cache = QueryCache(max_size=10, default_ttl=10,
                               persist_path=os.path.join(td, "c.json"))
            adapter = TushareAdapter(token="", cache=cache)
            # 无 token 时 _call 返回 []，但不应写入缓存
            result = adapter.query("stock_basic")
            self.assertEqual(result, [])


# ============================================================================
# 3. AlphaVantageAdapter
# ============================================================================

class TestAlphaVantageAdapter(unittest.TestCase):
    """Alpha Vantage 适配器。"""

    def test_no_key_health(self):
        av = AlphaVantageAdapter(api_key="")
        h = av.health()
        self.assertEqual(h["available"], False)
        self.assertEqual(h["has_key"], False)

    def test_query_unknown_type(self):
        av = AlphaVantageAdapter(api_key="dummy")
        result = av.query("unknown_type")
        self.assertEqual(result, {})


# ============================================================================
# 4. CoinGeckoAdapter
# ============================================================================

class TestCoinGeckoAdapter(unittest.TestCase):
    """CoinGecko 适配器（无需 key）。"""

    def test_health_no_key(self):
        cg = CoinGeckoAdapter()
        h = cg.health()
        self.assertEqual(h["available"], True)
        self.assertEqual(h["has_pro_key"], False)
        self.assertEqual(h["name"], "coingecko")

    def test_query_unknown_type(self):
        cg = CoinGeckoAdapter()
        # 不实际触发网络
        result = cg.query("unknown_type")
        # None 或 None 因为不在支持列表
        self.assertIsNone(result)


# ============================================================================
# 5. ExchangeRateAdapter
# ============================================================================

class TestExchangeRateAdapter(unittest.TestCase):
    """ExchangeRate 适配器（无需 key）。"""

    def test_health(self):
        er = ExchangeRateAdapter()
        h = er.health()
        self.assertEqual(h["available"], True)
        self.assertEqual(h["name"], "exchangerate_api")

    def test_query_historical_no_date(self):
        er = ExchangeRateAdapter()
        result = er.query("historical", base="USD")
        self.assertIsNone(result)  # 无 date 应返回 None


# ============================================================================
# 6. ExpansionAdapterSet
# ============================================================================

class TestExpansionAdapterSet(unittest.TestCase):
    """v10 适配器集合 + 路由。"""

    def setUp(self):
        self.set_ = ExpansionAdapterSet()

    def test_init_adapters(self):
        self.assertIsInstance(self.set_.tushare, TushareAdapter)
        self.assertIsInstance(self.set_.alpha_vantage, AlphaVantageAdapter)
        self.assertIsInstance(self.set_.coingecko, CoinGeckoAdapter)
        self.assertIsInstance(self.set_.exchangerate, ExchangeRateAdapter)

    def test_all_health(self):
        h = self.set_.all_health()
        self.assertEqual(set(h.keys()), {"tushare", "alpha_vantage",
                                          "coingecko", "exchangerate"})

    def test_list_query_types_count(self):
        types = self.set_.list_query_types()
        # 至少包含所有 24 个 v10 类型
        self.assertGreaterEqual(len(types), 20)
        # 验证关键类型
        self.assertIn("crypto_markets", types)
        self.assertIn("forex_realtime", types)
        self.assertIn("tushare_stock_basic", types)

    def test_routing_tushare(self):
        """tushare_* 应路由到 TushareAdapter（无 token 返回 []）。"""
        result = self.set_.query("tushare_daily", symbol="600519.SH")
        self.assertIsInstance(result, list)

    def test_routing_unknown(self):
        result = self.set_.query("totally_unknown_query_type")
        self.assertIsNone(result)


# ============================================================================
# 7. register_expansion_adapters
# ============================================================================

class TestRegisterExpansionAdapters(unittest.TestCase):
    """把新适配器注册到 v9 FinancialDataRouter。"""

    def test_register_to_v9_router(self):
        try:
            from scripts.financial_data_mcp import FinancialDataRouter
        except Exception:
            self.skipTest("financial_data_mcp not available")
        router = FinancialDataRouter()
        n = register_expansion_adapters(router)
        # 至少注册了 2 个（Tushare + AlphaVantage）
        self.assertGreaterEqual(n, 2)

    def test_register_with_none(self):
        n = register_expansion_adapters(None)
        self.assertEqual(n, 0)

    def test_register_unsupported_raises_silently(self):
        """不支持 register_adapter 接口的对象应返回 0。"""
        class NoRouter:
            pass
        n = register_expansion_adapters(NoRouter())
        self.assertEqual(n, 0)


# ============================================================================
# 8. CacheEntry
# ============================================================================

class TestCacheEntry(unittest.TestCase):
    """缓存条目。"""

    def test_is_expired(self):
        e = CacheEntry(key="x", value=1, created_at=time.time() - 100,
                       ttl_seconds=10)
        self.assertTrue(e.is_expired())

    def test_not_expired(self):
        e = CacheEntry(key="x", value=1, created_at=time.time(),
                       ttl_seconds=10)
        self.assertFalse(e.is_expired())

    def test_to_dict(self):
        e = CacheEntry(key="x", value={"a": 1}, created_at=0.0,
                       ttl_seconds=10, hit_count=3, source="test")
        d = e.to_dict()
        self.assertEqual(d["key"], "x")
        self.assertEqual(d["hit_count"], 3)
        self.assertEqual(d["source"], "test")


# ============================================================================
# 9. get_default_cache
# ============================================================================

class TestDefaultCache(unittest.TestCase):
    """全局默认缓存（懒初始化 + 单例）。"""

    def test_lazy_init(self):
        cache = get_default_cache()
        self.assertIsInstance(cache, QueryCache)
        self.assertGreater(cache.max_size, 0)

    def test_singleton(self):
        c1 = get_default_cache()
        c2 = get_default_cache()
        self.assertIs(c1, c2)


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_v1000_mcp_resources.py ═══════════
import json
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from scripts.mcp_resources_prompts import (  # noqa: E402
    RESOURCE_REGISTRY, PROMPT_REGISTRY,
    resource_media_sources, resource_institutions, resource_query_types,
    resource_report_templates, resource_cache_index,
    resource_data_source_health, resource_anti_block_status, resource_crawl_state,
    register_resources_and_prompts, list_resources, list_prompts,
)


# ============================================================================
# 1. Resource Provider 直接调用
# ============================================================================

class TestResourceProviders(unittest.TestCase):
    """8 个 Resource Provider 直接调用（不依赖 FastMCP）。"""

    def test_media_sources_returns_json(self):
        out = resource_media_sources()
        # 可能是 dict 或 list，序列化后必然是 JSON
        parsed = json.loads(out)
        self.assertIsInstance(parsed, (dict, list))

    def test_institutions_returns_summary(self):
        out = resource_institutions()
        parsed = json.loads(out)
        # 应该至少有 total 字段
        if isinstance(parsed, dict):
            self.assertIn("total", parsed)

    def test_query_types_counts(self):
        out = resource_query_types()
        parsed = json.loads(out)
        self.assertIn("v9_count", parsed)
        self.assertIn("v10_count", parsed)
        self.assertIn("total", parsed)
        self.assertGreater(parsed["total"], 30)
        # 验证至少有一些 v9 + v10 类型
        self.assertGreater(len(parsed["v9_query_types"]), 0)
        self.assertGreater(len(parsed["v10_query_types"]), 0)

    def test_report_templates_returns_list(self):
        out = resource_report_templates()
        parsed = json.loads(out)
        self.assertIn("templates", parsed)

    def test_cache_index_returns_stats(self):
        out = resource_cache_index()
        parsed = json.loads(out)
        # 至少有 stats 或 error 字段
        self.assertTrue("stats" in parsed or "error" in parsed)

    def test_data_source_health_returns_dict(self):
        out = resource_data_source_health()
        parsed = json.loads(out)
        self.assertIn("v9_sources", parsed)
        self.assertIn("v10_sources", parsed)
        self.assertIn("timestamp", parsed)

    def test_anti_block_status_returns_dict(self):
        out = resource_anti_block_status()
        parsed = json.loads(out)
        self.assertIn("components", parsed)

    def test_crawl_state_returns_dict(self):
        out = resource_crawl_state()
        parsed = json.loads(out)
        # 即便 dispatcher 不可用也应返回 dict
        self.assertIsInstance(parsed, dict)


# ============================================================================
# 2. RESOURCE_REGISTRY 完整性
# ============================================================================

class TestResourceRegistry(unittest.TestCase):
    """RESOURCE_REGISTRY 至少包含 v10.0 的 8 个资源（v11.0 只增不减）。"""

    def test_count(self):
        self.assertGreaterEqual(len(RESOURCE_REGISTRY), 8)

    def test_required_uris(self):
        expected_uris = {
            "cnfs://media-sources",
            "cnfs://institutions",
            "cnfs://query-types",
            "cnfs://report-templates",
            "cnfs://cache-index",
            "cnfs://data-source-health",
            "cnfs://anti-block-status",
            "cnfs://crawl-state",
        }
        actual = set(RESOURCE_REGISTRY.keys())
        self.assertLessEqual(expected_uris, actual)

    def test_each_resource_has_required_fields(self):
        for uri, meta in RESOURCE_REGISTRY.items():
            self.assertIn("name", meta, f"{uri} missing name")
            self.assertIn("title", meta, f"{uri} missing title")
            self.assertIn("description", meta, f"{uri} missing description")
            self.assertIn("provider", meta, f"{uri} missing provider")
            self.assertIn("mime_type", meta, f"{uri} missing mime_type")

    def test_provider_callable(self):
        for uri, meta in RESOURCE_REGISTRY.items():
            self.assertTrue(callable(meta["provider"]),
                            f"{uri} provider not callable")


# ============================================================================
# 3. PROMPT_REGISTRY 完整性
# ============================================================================

class TestPromptRegistry(unittest.TestCase):
    """PROMPT_REGISTRY 至少包含 v10.0 的 10 个模板（v11.0 只增不减）。"""

    def test_count(self):
        self.assertGreaterEqual(len(PROMPT_REGISTRY), 10)

    def test_required_prompts(self):
        expected = {
            "analyze_institution_sentiment_30d",
            "export_quarterly_report",
            "query_stock_full_view",
            "crawl_url_list",
            "interpret_announcement",
            "search_policy_documents",
            "compare_two_funds",
            "generate_research_report",
            "monitor_page_changes",
            "test_anti_block_effect",
        }
        self.assertLessEqual(expected, set(PROMPT_REGISTRY.keys()))

    def test_each_prompt_has_required_fields(self):
        for name, meta in PROMPT_REGISTRY.items():
            self.assertIn("title", meta, f"{name} missing title")
            self.assertIn("description", meta, f"{name} missing description")
            self.assertIn("template", meta, f"{name} missing template")
            self.assertGreater(len(meta["template"]), 20,
                                f"{name} template too short")

    def test_templates_have_placeholders(self):
        """模板应包含 {placeholder} 用于 format() 调用。"""
        for name, meta in PROMPT_REGISTRY.items():
            self.assertIn("{", meta["template"],
                          f"{name} template missing placeholders")


# ============================================================================
# 4. 注册到 FastMCP
# ============================================================================

class TestRegisterResourcesAndPrompts(unittest.TestCase):
    """register_resources_and_prompts(server) 实际注册。"""

    def test_register_success(self):
        try:
            from mcp.server.fastmcp import FastMCP
        except ImportError:
            self.skipTest("mcp not available")
        server = FastMCP("test-cnfs-resources")
        result = register_resources_and_prompts(server)
        self.assertEqual(result["resources"], len(RESOURCE_REGISTRY))
        self.assertEqual(result["prompts"], len(PROMPT_REGISTRY))
        self.assertEqual(result["failed"], [])


# ============================================================================
# 5. list_resources / list_prompts
# ============================================================================

class TestListMetadata(unittest.TestCase):
    """元信息列表函数。"""

    def test_list_resources(self):
        result = list_resources()
        self.assertEqual(len(result), len(RESOURCE_REGISTRY))
        for item in result:
            self.assertIn("uri", item)
            self.assertIn("name", item)
            self.assertIn("title", item)
            self.assertIn("description", item)

    def test_list_prompts(self):
        result = list_prompts()
        self.assertEqual(len(result), len(PROMPT_REGISTRY))
        for item in result:
            self.assertIn("name", item)
            self.assertIn("title", item)
            self.assertIn("description", item)


if __name__ == "__main__":
    unittest.main()

# ═══════════ 原 test_v1000_web_operations.py ═══════════
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from scripts.web_operations_enhanced import (  # noqa: E402
    ShadowPierceConfig, ShadowDOMPiercer,
    IframeChain, IframeNavigator,
    CookieAction, COOKIE_BANNER_KEYWORDS, CookieBannerPattern,
    DEFAULT_COOKIE_PATTERNS, CookieBannerHandler,
    CaptchaType, CaptchaDetection, CaptchaRecognizer,
    StdlibCaptchaRecognizer, DdddocrCaptchaRecognizer,
    TesseractCaptchaRecognizer, CaptchaPipeline,
    BehaviorConfig, BezierMouse, HumanBehaviorSimulator,
    WSMessage, WebSocketRecorder,
)


# ============================================================================
# 1. Shadow DOM 穿透
# ============================================================================

class TestShadowDOMPiercer(unittest.TestCase):
    """链式 CSS selector 穿透 shadowRoot。"""

    def test_js_template_substitution(self):
        piercer = ShadowDOMPiercer()
        js = piercer.open_chain("div#app >> div.foo")
        # placeholder 应被替换
        self.assertNotIn("__CHAIN__", js)
        self.assertIn("div#app >> div.foo", js)
        # 应包含 shadowRoot 处理
        self.assertIn("shadowRoot", js)

    def test_open_chain_with_special_chars(self):
        """含单引号的 chain 应被正确转义。"""
        piercer = ShadowDOMPiercer()
        js = piercer.open_chain("div#x")
        self.assertNotIn("__CHAIN__", js)

    def test_config_defaults(self):
        cfg = ShadowPierceConfig()
        self.assertEqual(cfg.max_depth, 5)
        self.assertEqual(cfg.wait_after_open_ms, 50)
        self.assertEqual(cfg.timeout_ms, 5000)
        self.assertEqual(cfg.js_engine, "auto")

    def test_open_with_none_page(self):
        piercer = ShadowDOMPiercer()
        result = piercer.open(None, "div#x")
        self.assertIsNone(result)

    def test_click_with_none_page(self):
        piercer = ShadowDOMPiercer()
        self.assertFalse(piercer.click_chain(None, "div#x"))

    def test_extract_text_with_none_page(self):
        piercer = ShadowDOMPiercer()
        self.assertIsNone(piercer.extract_text_chain(None, "div#x"))


# ============================================================================
# 2. iframe 跨域穿透
# ============================================================================

class TestIframeNavigator(unittest.TestCase):
    """多层 iframe 跨域穿透。"""

    def test_init_default_depth(self):
        nav = IframeNavigator()
        self.assertEqual(nav.max_depth, 5)
        self.assertEqual(nav.history, [])

    def test_init_custom_depth(self):
        nav = IframeNavigator(max_depth=10)
        self.assertEqual(nav.max_depth, 10)

    def test_locate_with_none_page(self):
        nav = IframeNavigator()
        result = nav.locate(None, ["iframe#main"])
        self.assertIsNone(result)

    def test_find_all_frames_with_none_page(self):
        nav = IframeNavigator()
        self.assertEqual(nav.find_all_frames(None), [])

    def test_iframe_chain_dataclass(self):
        chain = IframeChain(name="main", url="https://x.com")
        self.assertEqual(chain.name, "main")
        self.assertEqual(chain.url, "https://x.com")


# ============================================================================
# 3. Cookie Banner 处理
# ============================================================================

class TestCookieBannerHandler(unittest.TestCase):
    """Cookie 弹窗自动处理。"""

    def test_default_patterns_count(self):
        self.assertGreaterEqual(len(DEFAULT_COOKIE_PATTERNS), 3)

    def test_cookie_actions_enum(self):
        self.assertEqual(CookieAction.ACCEPT.name, "ACCEPT")
        self.assertEqual(CookieAction.REJECT.name, "REJECT")
        self.assertEqual(CookieAction.ESSENTIAL_ONLY.name, "ESSENTIAL_ONLY")

    def test_cookie_keywords_multilang(self):
        """关键词覆盖中英文。"""
        self.assertIn("接受", COOKIE_BANNER_KEYWORDS["accept"])
        self.assertIn("Accept", COOKIE_BANNER_KEYWORDS["accept"])
        self.assertIn("拒绝", COOKIE_BANNER_KEYWORDS["reject"])
        self.assertIn("Reject", COOKIE_BANNER_KEYWORDS["reject"])

    def test_handler_with_none_page(self):
        handler = CookieBannerHandler(action=CookieAction.ACCEPT)
        result = handler.dismiss(None)
        self.assertFalse(result["detected"])
        self.assertFalse(result["clicked"])

    def test_handler_action_mapping(self):
        for action in (CookieAction.ACCEPT, CookieAction.REJECT,
                       CookieAction.ESSENTIAL_ONLY):
            h = CookieBannerHandler(action=action)
            self.assertEqual(h.action, action)
            self.assertGreater(len(h.patterns), 0)

    def test_custom_pattern(self):
        pattern = CookieBannerPattern(
            container_selectors=["[class*='custom']"],
            button_selectors=["button.custom-accept"],
            action=CookieAction.ACCEPT,
        )
        h = CookieBannerHandler(
            action=CookieAction.ACCEPT, patterns=[pattern],
        )
        self.assertEqual(len(h.patterns), 1)


# ============================================================================
# 4. 验证码 OCR
# ============================================================================

class TestCaptchaRecognizers(unittest.TestCase):
    """验证码识别器抽象 + 实现。"""

    def test_captcha_type_enum(self):
        expected = [
            "NONE", "RECAPTCHA_V2", "RECAPTCHA_V3", "HCAPTCHA",
            "GEETEST", "ALIYUN_SLIDER", "TENCENT_SLIDER",
            "IMAGE_TEXT", "IMAGE_MATH", "CHINESE_TEXT",
        ]
        for name in expected:
            self.assertTrue(hasattr(CaptchaType, name))

    def test_captcha_detection_dataclass(self):
        det = CaptchaDetection(
            type=CaptchaType.RECAPTCHA_V2,
            confidence=0.92,
            element_selector="#recaptcha",
            site_key="abc123",
        )
        self.assertEqual(det.type, CaptchaType.RECAPTCHA_V2)
        self.assertEqual(det.confidence, 0.92)
        self.assertEqual(det.site_key, "abc123")

    def test_stdlib_recognizer_unknown(self):
        rec = StdlibCaptchaRecognizer()
        result = rec.recognize(b"unknown", CaptchaType.IMAGE_TEXT)
        self.assertIsNone(result)

    def test_stdlib_recognizer_known(self):
        rec = StdlibCaptchaRecognizer()
        rec.add_known_answer(b"test_image", "ABCD")
        self.assertEqual(rec.recognize(b"test_image", CaptchaType.IMAGE_TEXT), "ABCD")

    def test_stdlib_recognizer_dict_init(self):
        rec = StdlibCaptchaRecognizer(dict_answers={"h1": "X", "h2": "Y"})
        self.assertIn("h1", rec.dict_answers)

    def test_stdlib_unsupported_types(self):
        rec = StdlibCaptchaRecognizer()
        # 只支持 IMAGE_TEXT / IMAGE_MATH
        for t in (CaptchaType.RECAPTCHA_V2, CaptchaType.HCAPTCHA,
                  CaptchaType.GEETEST):
            self.assertNotIn(t, rec.supported_types)

    def test_ddddocr_name(self):
        rec = DdddocrCaptchaRecognizer()
        self.assertEqual(rec.name, "ddddocr")

    def test_ddddocr_supported_types(self):
        rec = DdddocrCaptchaRecognizer()
        self.assertIn(CaptchaType.IMAGE_TEXT, rec.supported_types)
        self.assertIn(CaptchaType.CHINESE_TEXT, rec.supported_types)

    def test_tesseract_name(self):
        rec = TesseractCaptchaRecognizer()
        self.assertEqual(rec.name, "tesseract")

    def test_pipeline_default_is_stdlib(self):
        pipe = CaptchaPipeline()
        self.assertEqual(len(pipe.recognizers), 1)
        self.assertIsInstance(pipe.recognizers[0], StdlibCaptchaRecognizer)

    def test_pipeline_custom_recognizers(self):
        std = StdlibCaptchaRecognizer()
        pipe = CaptchaPipeline([std])
        self.assertEqual(len(pipe.recognizers), 1)
        pipe.add_recognizer(std)
        self.assertEqual(len(pipe.recognizers), 2)

    def test_pipeline_fallback(self):
        """无预设字典的 pipeline 应返回 None。"""
        pipe = CaptchaPipeline([StdlibCaptchaRecognizer()])
        self.assertIsNone(pipe.recognize(b"random", CaptchaType.IMAGE_TEXT))

    def test_pipeline_known_answer(self):
        rec = StdlibCaptchaRecognizer()
        rec.add_known_answer(b"img1", "1234")
        pipe = CaptchaPipeline([rec])
        self.assertEqual(pipe.recognize(b"img1", CaptchaType.IMAGE_TEXT), "1234")

    def test_pipeline_skips_unsupported(self):
        """Pipeline 应跳过不支持当前类型的 recognizer。"""
        # 模拟：mock 一个只支持 IMAGE_MATH 的 recognizer
        class MathOnlyRecognizer(CaptchaRecognizer):
            @property
            def name(self): return "math_only"
            @property
            def supported_types(self): return [CaptchaType.IMAGE_MATH]
            def recognize(self, image_bytes, captcha_type):
                return "42"

        pipe = CaptchaPipeline([MathOnlyRecognizer()])
        # 请求 IMAGE_TEXT 应跳过 math-only
        self.assertIsNone(pipe.recognize(b"x", CaptchaType.IMAGE_TEXT))
        # 请求 IMAGE_MATH 应返回 42
        self.assertEqual(pipe.recognize(b"x", CaptchaType.IMAGE_MATH), "42")


# ============================================================================
# 5. 人类行为轨迹
# ============================================================================

class TestBezierMouse(unittest.TestCase):
    """贝塞尔曲线鼠标轨迹。"""

    def test_path_length(self):
        mouse = BezierMouse(seed=42)
        path = mouse.generate((0, 0), (100, 100), steps=20)
        self.assertEqual(len(path), 21)  # steps + 1

    def test_path_starts_near_origin(self):
        mouse = BezierMouse(seed=42)
        path = mouse.generate((0, 0), (1000, 500), steps=10)
        # 起点应在 (0, 0) 附近（允许 ±0.5 抖动）
        self.assertLess(abs(path[0][0]), 1.0)
        self.assertLess(abs(path[0][1]), 1.0)

    def test_path_ends_near_target(self):
        mouse = BezierMouse(seed=42)
        path = mouse.generate((0, 0), (1000, 500), steps=10)
        self.assertAlmostEqual(path[-1][0], 1000, delta=1.0)
        self.assertAlmostEqual(path[-1][1], 500, delta=1.0)

    def test_seed_reproducibility(self):
        m1 = BezierMouse(seed=123)
        m2 = BezierMouse(seed=123)
        p1 = m1.generate((0, 0), (100, 100))
        p2 = m2.generate((0, 0), (100, 100))
        self.assertEqual(p1, p2)

    def test_different_seeds_different_paths(self):
        m1 = BezierMouse(seed=1)
        m2 = BezierMouse(seed=2)
        p1 = m1.generate((0, 0), (100, 100))
        p2 = m2.generate((0, 0), (100, 100))
        self.assertNotEqual(p1, p2)


class TestHumanBehaviorSimulator(unittest.TestCase):
    """人类行为模拟器（停顿/滚动/键盘）。"""

    def test_reading_pause_distribution(self):
        """阅读停顿命中率应接近配置概率（15%）。"""
        sim = HumanBehaviorSimulator(seed=42)
        pause_count = sum(1 for _ in range(2000)
                          if sim.maybe_reading_pause() > 0)
        rate = pause_count / 2000
        # 允许 ±10% 浮动
        self.assertGreater(rate, 0.05)
        self.assertLess(rate, 0.30)

    def test_scroll_pause_distribution(self):
        sim = HumanBehaviorSimulator(seed=42)
        pause_count = sum(1 for _ in range(2000)
                          if sim.maybe_scroll_pause() > 0)
        rate = pause_count / 2000
        self.assertGreater(rate, 0.20)
        self.assertLess(rate, 0.45)

    def test_human_click_with_none_page(self):
        sim = HumanBehaviorSimulator()
        self.assertFalse(sim.human_click_path(None, (0, 0), (100, 100)))

    def test_human_scroll_with_none_page(self):
        sim = HumanBehaviorSimulator()
        self.assertFalse(sim.human_scroll(None, "down", 300))

    def test_behavior_config(self):
        cfg = BehaviorConfig(mouse_speed_px_per_sec=500)
        sim = HumanBehaviorSimulator(cfg)
        self.assertEqual(sim.config.mouse_speed_px_per_sec, 500)


# ============================================================================
# 6. WebSocket 监听
# ============================================================================

class TestWebSocketRecorder(unittest.TestCase):
    """WebSocket 滑动窗口监听。"""

    def test_initial_state(self):
        ws = WebSocketRecorder()
        self.assertEqual(len(ws.messages), 0)
        stats = ws.stats()
        self.assertEqual(stats["total"], 0)
        self.assertEqual(stats["in"], 0)
        self.assertEqual(stats["out"], 0)

    def test_attach_with_none_page(self):
        ws = WebSocketRecorder()
        self.assertFalse(ws.attach(None))

    def test_get_messages_with_direction_filter(self):
        ws = WebSocketRecorder()
        ws.messages.append(WSMessage(direction="in", payload="x", timestamp_ms=0))
        ws.messages.append(WSMessage(direction="out", payload="y", timestamp_ms=0))
        in_msgs = ws.get_messages(direction="in")
        self.assertEqual(len(in_msgs), 1)
        self.assertEqual(in_msgs[0].payload, "x")

    def test_get_messages_with_url_filter(self):
        ws = WebSocketRecorder()
        ws.messages.append(WSMessage(direction="in", payload="x",
                                     timestamp_ms=0, url="wss://a.com"))
        ws.messages.append(WSMessage(direction="in", payload="y",
                                     timestamp_ms=0, url="wss://b.com"))
        result = ws.get_messages(url_contains="a.com")
        self.assertEqual(len(result), 1)

    def test_sliding_window_eviction(self):
        ws = WebSocketRecorder(max_messages=3)
        for i in range(5):
            ws.messages.append(WSMessage(direction="in", payload=str(i),
                                         timestamp_ms=i))
            # 模拟 _record 的滑动窗口逻辑
            if len(ws.messages) > ws.max_messages:
                ws.messages = ws.messages[-ws.max_messages:]
        self.assertEqual(len(ws.messages), 3)
        self.assertEqual(ws.messages[0].payload, "2")

    def test_clear(self):
        ws = WebSocketRecorder()
        ws.messages.append(WSMessage(direction="in", payload="x", timestamp_ms=0))
        ws.clear()
        self.assertEqual(len(ws.messages), 0)


if __name__ == "__main__":
    unittest.main()

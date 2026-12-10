# -*- coding: utf-8 -*-
"""v12.1.0 数据获取强化测试（A 章，全离线，不访问网络）。

覆盖 tests/test_v1210_acquisition.py 规格要求的 7 组场景：
  1. 成功结果的 attempts / quality / as_of
  2. 缓存命中与 use_cache=False 绕过
  3. 缓存过期 + 全源失败 → 陈旧兜底；无缓存 → E_SOURCE_EMPTY
  4. 熔断冷却（3 次起 30s 指数退避）与成功恢复
  5. deadline_ms 预算 → E_DEADLINE 且剩余源 skipped
  6. query_many 混合成功/失败/非法项：顺序、summary、by_source
  7. save_health / _load_health 往返（tmp_path）

所有数据源都被替换成 FakeAdapter，SOURCE_PRIORITY 用 monkeypatch 临时注入，
因此不会触发任何真实导入/HTTP 请求。
"""
from __future__ import annotations

import json
import time

import pytest

from scripts import financial_data_mcp as m


# ============================================================
# 测试替身
# ============================================================

class FakeAdapter:
    """离线假适配器：可配置返回值/异常/延迟，并记录调用。"""

    def __init__(self, data=None, error=None, delay=0.0, available=True):
        self._data = data
        self._error = error
        self._delay = delay
        self._available = available
        self.calls = []

    @property
    def available(self):
        return self._available

    def set_data(self, data):
        self._data = data

    def query(self, query_type, params):
        self.calls.append((query_type, dict(params)))
        if self._delay:
            time.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return self._data


QUOTE = "v121_quote"
BROKEN = "v121_broken"


@pytest.fixture()
def router(monkeypatch):
    """带假数据源的 router：QUOTE 走 AKSHARE→EASTMONEY，BROKEN 走 FINNHUB。"""
    monkeypatch.setitem(m.SOURCE_PRIORITY, QUOTE,
                        [m.DataSource.AKSHARE, m.DataSource.EASTMONEY_API])
    monkeypatch.setitem(m.SOURCE_PRIORITY, BROKEN, [m.DataSource.FINNHUB])
    return m.FinancialDataRouter()


def install(router, source, adapter):
    """替换某个源的适配器并重置其健康状态。"""
    router._register_adapter(source, adapter)
    return adapter


def make_quote_router(router, akshare_data=None, eastmoney_data=None,
                      akshare_error=None, eastmoney_error=None,
                      akshare_delay=0.0):
    a = install(router, m.DataSource.AKSHARE,
                FakeAdapter(akshare_data, akshare_error, akshare_delay))
    b = install(router, m.DataSource.EASTMONEY_API,
                FakeAdapter(eastmoney_data, eastmoney_error))
    return a, b


def expire_cache(router, query_type, params, age_sec=9999.0):
    """把缓存条目的写入时刻改老，模拟缓存过期（无需 sleep）。"""
    key = router._make_cache_key(query_type, params)
    cached, _ = router._cache[key]
    router._cache[key] = (cached, time.monotonic() - age_sec)
    return key


# ============================================================
# 1. 成功结果：attempts / quality / as_of
# ============================================================

def test_success_result_attempts_quality_as_of(router):
    make_quote_router(router, akshare_data=[{"code": "600519", "price": 1800.0},
                                            {"code": "600519", "price": 1801.0}])
    result = router.query(QUOTE, code="600519")

    assert result.success is True
    assert result.source == "AKSHARE"
    assert result.error_code == ""
    assert result.fallback_used == []
    # as_of 必须非空（无显式数据时点则回落到 timestamp）
    assert result.as_of
    assert result.as_of == result.timestamp
    # 逐源轨迹里有 ok 记录
    assert result.attempts and result.attempts[0]["source"] == "AKSHARE"
    assert result.attempts[0]["status"] == "ok"
    assert "latency_ms" in result.attempts[0]
    # quality 合理
    assert result.quality["items"] == 2
    assert result.quality["fields"] == 4
    assert result.quality["non_null"] == 4
    assert result.quality["completeness"] == 1.0
    # 实时取到 → fresh、非 stale、非 cache_hit
    assert result.fresh is True
    assert result.stale is False
    assert result.cache_hit is False


def test_quality_counts_nulls_and_empty_values():
    result = m.QueryResult("q", "S", [{"a": 1, "b": None}, {"a": "", "b": "x"}])
    assert result.quality["items"] == 2
    assert result.quality["fields"] == 4
    assert result.quality["non_null"] == 2
    assert result.quality["completeness"] == 0.5
    # None / 不可统计 → 空 dict，而不是报错
    assert m.compute_data_quality(None) == {}
    assert m.QueryResult("q", "S").quality == {}


def test_query_result_positional_compat():
    """既有按位置构造（timestamp 为第 8 个位置参数）仍然可用。"""
    fixed_ts = "2026-01-01T00:00:00"
    result = m.QueryResult("stock_quote", "AKSHARE", {"a": 1}, True, 1.5,
                           "", ["X(unavailable)"], fixed_ts)
    assert result.timestamp == fixed_ts
    assert result.as_of == fixed_ts
    assert result.fresh is True and result.stale is False
    assert result.cache_hit is False and result.error_code == ""
    assert result.attempts == []


def test_ttl_table_matches_spec():
    assert m._ttl_for_query_type("stock_quote") == 5.0
    assert m._ttl_for_query_type("index_quote") == 5.0
    assert m._ttl_for_query_type("etf_realtime") == 5.0
    assert m._ttl_for_query_type("fund_nav") == 60.0
    assert m._ttl_for_query_type("fund_estimate") == 60.0
    assert m._ttl_for_query_type("dragon_tiger") == 300.0
    assert m._ttl_for_query_type("margin_trading") == 300.0
    assert m._ttl_for_query_type("block_trade") == 300.0
    assert m._ttl_for_query_type("macro_cpi") == 3600.0
    assert m._ttl_for_query_type("macro_not_in_table") == 3600.0
    assert m._ttl_for_query_type("news") == 120.0


# ============================================================
# 2. 缓存命中 / 绕过
# ============================================================

def test_cache_hit_then_bypass(router):
    fake_a, fake_b = make_quote_router(router, akshare_data=[{"price": 1}])
    first = router.query(QUOTE, code="600519")
    assert first.success and not first.cache_hit
    assert len(fake_a.calls) == 1

    second = router.query(QUOTE, code="600519")
    assert second.cache_hit is True
    assert second.fresh is True
    assert second.stale is False
    assert second.success is True
    assert second.as_of == first.as_of
    assert len(fake_a.calls) == 1  # 没有重新触碰数据源

    third = router.query(QUOTE, code="600519", use_cache=False)
    assert third.cache_hit is False
    assert len(fake_a.calls) == 2  # use_cache=False 重新查询

    # 不同参数落到不同缓存键
    router.query(QUOTE, code="000001")
    assert len(fake_a.calls) == 3


def test_cache_result_is_isolated_copy(router):
    make_quote_router(router, akshare_data=[{"price": 1}])
    first = router.query(QUOTE, code="600519")
    first.attempts.append({"source": "MUTATED", "status": "x"})
    second = router.query(QUOTE, code="600519")
    assert second.cache_hit is True
    assert all(a.get("source") != "MUTATED" for a in second.attempts)


# ============================================================
# 3. 缓存过期 → 陈旧兜底 / 无缓存失败
# ============================================================

def test_expired_cache_stale_fallback(router):
    fake_a, _ = make_quote_router(router, akshare_data=[{"price": 1}])
    first = router.query(QUOTE, code="600519")
    assert first.success

    expire_cache(router, QUOTE, {"code": "600519"})
    fake_a.set_data(None)  # 实时源现在全失败

    stale = router.query(QUOTE, code="600519")
    assert stale.success is True
    assert stale.stale is True
    assert stale.fresh is False
    assert stale.cache_hit is True
    assert stale.error_code == "E_STALE_FALLBACK"
    assert "秒前缓存" in stale.error
    # 缓存里的数据/质量/as_of 都保留
    assert stale.data == [{"price": 1}]
    assert stale.as_of == first.as_of
    assert stale.quality["items"] == 1
    # 尝试轨迹仍完整
    assert [a["status"] for a in stale.attempts] == ["no_data", "no_data"]


def test_no_cache_failure_is_source_empty(router):
    make_quote_router(router, akshare_data=None, eastmoney_data=None)
    result = router.query(QUOTE, code="600519")
    assert result.success is False
    assert result.source == "none"
    assert result.error_code == "E_SOURCE_EMPTY"
    assert result.stale is False and result.fresh is False
    assert result.error == "All 2 sources exhausted"
    assert [a["status"] for a in result.attempts] == ["no_data", "no_data"]
    # 失败结果不写缓存
    assert router.cache_size == 0


def test_allow_stale_false_returns_failure(router):
    fake_a, _ = make_quote_router(router, akshare_data=[{"price": 1}])
    router.query(QUOTE, code="600519")
    expire_cache(router, QUOTE, {"code": "600519"})
    fake_a.set_data(None)
    result = router.query(QUOTE, code="600519", allow_stale=False)
    assert result.success is False
    assert result.stale is False
    assert result.error_code == "E_SOURCE_EMPTY"


def test_unknown_query_type_error_code(router):
    result = router.query("v121_totally_unknown")
    assert result.success is False
    assert result.error_code == "E_QUERY_UNKNOWN"
    assert result.attempts == []


# ============================================================
# 4. 熔断冷却
# ============================================================

def test_cooldown_formula():
    assert m._cooldown_seconds(0) == 0.0
    assert m._cooldown_seconds(2) == 0.0
    assert m._cooldown_seconds(3) == 30.0
    assert m._cooldown_seconds(4) == 60.0
    assert m._cooldown_seconds(5) == 120.0
    assert m._cooldown_seconds(9) == 600.0
    assert m._cooldown_seconds(20) == 600.0  # 封顶


def test_circuit_breaker_cooldown_and_recovery(router):
    fake_a, fake_b = make_quote_router(router, akshare_data=None, eastmoney_data=None)
    for _ in range(3):
        router.query(QUOTE, code="600519", use_cache=False)

    health = router._health[m.DataSource.AKSHARE]
    assert health.consecutive_failures == 3
    calls_before = (len(fake_a.calls), len(fake_b.calls))

    # 第 4 次：两个源都进入冷却，attempts 明确记录 cooldown
    cooled = router.query(QUOTE, code="600519", use_cache=False)
    assert cooled.success is False
    assert [a["status"] for a in cooled.attempts] == ["cooldown", "cooldown"]
    assert cooled.attempts[0]["source"] == "AKSHARE"
    assert cooled.attempts[0]["cooldown_remaining_sec"] > 0
    assert (len(fake_a.calls), len(fake_b.calls)) == calls_before  # 没有再打源

    # 冷却到期（half-open）→ 允许再尝试；成功一次后计数清零
    health.last_failure = "2020-01-01T00:00:00"
    fake_a.set_data([{"price": 2}])
    recovered = router.query(QUOTE, code="600519", use_cache=False)
    assert recovered.success is True
    assert recovered.source == "AKSHARE"
    assert health.consecutive_failures == 0


def test_errors_also_feed_breaker(router):
    """适配器抛异常同样累计连续失败次数。"""
    make_quote_router(router, akshare_error=RuntimeError("boom"),
                      eastmoney_data=None)
    for _ in range(3):
        router.query(QUOTE, code="1", use_cache=False)
    health = router._health[m.DataSource.AKSHARE]
    assert health.consecutive_failures == 3
    assert health.total_queries == 3
    assert health.total_success == 0
    blocked = router.query(QUOTE, code="1", use_cache=False)
    assert blocked.attempts[0]["status"] == "cooldown"
    assert blocked.error_code == "E_SOURCE_EMPTY"


# ============================================================
# 5. deadline 预算
# ============================================================

def test_deadline_skips_remaining_sources(router):
    slow = install(router, m.DataSource.AKSHARE,
                   FakeAdapter(None, delay=0.05))
    fast = install(router, m.DataSource.EASTMONEY_API, FakeAdapter([{"price": 1}]))

    result = router.query(QUOTE, code="600519", deadline_ms=10, use_cache=False)
    assert result.success is False
    assert result.error_code == "E_DEADLINE"
    # 第一个源尝试后超预算，第二个源不再尝试
    statuses = [a["status"] for a in result.attempts]
    assert statuses[0] == "no_data"
    assert statuses[-1] == "skipped"
    assert result.attempts[-1]["reason"] == "deadline"
    assert len(slow.calls) == 1
    assert len(fast.calls) == 0


def test_deadline_zero_skips_all(router):
    fake_a, fake_b = make_quote_router(router, akshare_data=[{"price": 1}])
    result = router.query(QUOTE, code="600519", deadline_ms=0)
    assert result.success is False
    assert result.error_code == "E_DEADLINE"
    assert [a["status"] for a in result.attempts] == ["skipped", "skipped"]
    assert fake_a.calls == [] and fake_b.calls == []


# ============================================================
# 6. 批量查询 query_many
# ============================================================

def test_query_many_mixed_order_and_summary(router):
    fake_a = install(router, m.DataSource.AKSHARE, FakeAdapter([{"price": 1}]))
    install(router, m.DataSource.EASTMONEY_API, FakeAdapter(None))
    install(router, m.DataSource.FINNHUB, FakeAdapter(None))

    requests = [
        {"query_type": QUOTE, "params": {"code": "600519"}},       # 成功
        "not-a-dict",                                              # 非法
        {"params": {"code": "000001"}},                            # 缺 query_type
        {"query_type": BROKEN, "params": {"symbol": "AAPL"}},      # 全源失败
        {"query_type": QUOTE, "params": {"code": "000002"}},       # 成功
    ]
    out = router.query_many(requests, workers=3)

    results = out["results"]
    assert len(results) == 5
    assert [r.success for r in results] == [True, False, False, False, True]
    # 顺序与请求严格一致
    assert results[0].data == [{"price": 1}]
    assert results[1].error_code == "E_BAD_REQUEST"
    assert results[2].error_code == "E_BAD_REQUEST"
    assert results[3].error_code == "E_SOURCE_EMPTY"
    assert results[4].success is True

    summary = out["summary"]
    assert summary["total"] == 5
    assert summary["ok"] == 2
    assert summary["failed"] == 3
    assert summary["stale"] == 0
    assert summary["cache_hits"] == 0
    assert summary["by_source"] == {"AKSHARE": 2}
    assert summary["elapsed_ms"] >= 0


def test_query_many_cache_hits_counted(router):
    install(router, m.DataSource.AKSHARE, FakeAdapter([{"price": 1}]))
    install(router, m.DataSource.EASTMONEY_API, FakeAdapter(None))
    # 先单查一次把结果放进缓存，再批量查两条相同请求 → 两条都是缓存命中
    router.query(QUOTE, code="600519")
    requests = [{"query_type": QUOTE, "params": {"code": "600519"}},
                {"query_type": QUOTE, "params": {"code": "600519"}}]
    out = router.query_many(requests, workers=2)
    assert out["summary"]["cache_hits"] == 2
    assert out["summary"]["ok"] == 2
    assert out["summary"]["by_source"] == {"AKSHARE": 2}


def test_query_many_module_level(monkeypatch, router):
    install(router, m.DataSource.AKSHARE, FakeAdapter([{"price": 1}]))
    install(router, m.DataSource.EASTMONEY_API, FakeAdapter(None))
    monkeypatch.setattr(m, "_global_router", router)
    out = m.query_financial_data_batch(
        [{"query_type": QUOTE, "params": {"code": "600519"}}], workers=2)
    assert out["summary"]["ok"] == 1
    assert out["results"][0].source == "AKSHARE"


# ============================================================
# 7. 健康快照 save_health / _load_health
# ============================================================

def test_save_load_health_roundtrip(router, tmp_path):
    health = router._health[m.DataSource.AKSHARE]
    health.total_queries = 11
    health.total_success = 9
    health.consecutive_failures = 2
    health.avg_latency_ms = 12.5
    health.last_success = "2026-11-06T10:00:00"
    health.last_failure = "2026-11-06T09:58:00"

    path = tmp_path / "data" / "source_health.json"
    saved = router.save_health(str(path))
    assert saved["ok"] is True
    assert saved["sources"] == len(router._health)
    assert path.exists()

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == m.HEALTH_SCHEMA_VERSION
    entry = payload["sources"]["AKSHARE"]
    assert entry["total_queries"] == 11
    assert entry["success"] == 9
    assert entry["failure"] == 2
    assert entry["consecutive_failures"] == 2
    assert entry["avg_latency"] == 12.5

    restored_router = m.FinancialDataRouter()
    loaded = restored_router._load_health(str(path))
    assert loaded == len(restored_router._health)
    restored = restored_router._health[m.DataSource.AKSHARE]
    assert restored.total_queries == 11
    assert restored.total_success == 9
    assert restored.consecutive_failures == 2
    assert restored.avg_latency_ms == 12.5
    assert restored.last_failure == "2026-11-06T09:58:00"


def test_load_health_accepts_legacy_flat_format(router, tmp_path):
    """兼容没有 version/sources 包装的旧文件。"""
    legacy = {
        "AKSHARE": {"total_queries": 3, "total_success": 2,
                    "consecutive_failures": 1, "avg_latency_ms": 7.0},
        "NOT_A_SOURCE": {"total_queries": 99},
    }
    path = tmp_path / "legacy_health.json"
    path.write_text(json.dumps(legacy), encoding="utf-8")
    loaded = router._load_health(str(path))
    assert loaded == 1
    health = router._health[m.DataSource.AKSHARE]
    assert health.total_queries == 3
    assert health.total_success == 2


def test_load_health_corrupt_or_missing_is_silent(router, tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    assert router._load_health(str(broken)) == 0
    assert router._load_health(str(tmp_path / "does_not_exist.json")) == 0


def test_router_accepts_health_file(router, tmp_path):
    """构造参数 health_file 不再因为缺少 _load_health 而崩（回归保护）。"""
    router._health[m.DataSource.AKSHARE].total_queries = 5
    path = tmp_path / "h.json"
    assert router.save_health(str(path))["ok"] is True
    restored_router = m.FinancialDataRouter(health_file=str(path))
    assert restored_router._health[m.DataSource.AKSHARE].total_queries == 5


# ============================================================
# 8. self_check 既有键不丢 + 新键
# ============================================================

def test_self_check_keeps_old_keys_and_adds_new(monkeypatch):
    monkeypatch.setattr(m, "_global_router", m.FinancialDataRouter())
    report = m.self_check()
    for key in ("version", "total_sources", "active_sources", "source_status",
                "supported_queries", "query_types", "akshare", "yfinance"):
        assert key in report
    assert isinstance(report["cache_size"], int)
    assert report["batch"] is True

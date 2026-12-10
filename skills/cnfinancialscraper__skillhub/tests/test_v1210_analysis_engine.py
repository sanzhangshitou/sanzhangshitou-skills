# -*- coding: utf-8 -*-
"""v12.1.0 测试套件 — 统计严谨性分析引擎（analysis_engine.py）。

全部离线、不访问网络、不落盘；参考时间固定为 2026-11-06T12:00，
保证时间桶、Wilson 区间与趋势结论可复现。

覆盖：
1. 统计原语：wilson_interval / mann_kendall / sen_slope / robust_zscores /
   two_proportion_z_test 的数值与降级行为。
2. analyze_records：30 条 3 源 / 7 天正常路径、8 条小样本、单源、空输入、
   去重 + 时间窗、未知时间、趋势桶不足、异常时点、baseline 对比。
3. render_analysis_markdown：小节齐全、空/失败不抛异常。
4. self_check：全部检查通过。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import analysis_engine as ae  # noqa: E402

# 固定参考时间：2026-11-06 12:00（周五），7 天窗口 = 2026-10-31 00:00 ~ 2026-11-06
NOW = datetime(2026, 11, 6, 12, 0, 0)
SOURCES = ("上海证券报", "中国证券报", "证券时报")
SENTIMENTS = ("positive", "neutral", "negative")

REQUIRED_KEYS = (
    "ok", "error_code", "elapsed_ms", "n_input", "n_used", "n_filtered",
    "days", "as_of", "quality", "distribution", "trend", "anomalies",
    "keywords", "conclusions", "cannot_conclude", "caveats", "methods",
)


def _record(i: int, *, source=None, sentiment=None, publish_time=None,
            title=None, url=None) -> dict:
    """构造一条规范记录；i 控制日期（i%7 天前）、来源与情感轮换。"""
    ts = publish_time if publish_time is not None else (
        datetime(2026, 11, 6, 9, 0, 0) - timedelta(days=i % 7, hours=i % 4))
    if isinstance(ts, datetime):
        ts = ts.strftime("%Y-%m-%d %H:%M:%S")
    return {
        "title": title if title is not None else f"银行板块流动性观察第{i}期，关注净息差",
        "summary": "银行板块流动性边际改善，市场关注净息差与资产质量变化。",
        "source": source if source is not None else SOURCES[i % 3],
        "publish_time": ts,
        "url": url if url is not None else f"https://example.com/news/{i}",
        "sentiment": sentiment if sentiment is not None else SENTIMENTS[i % 3],
        "severity": ("high", "medium", "low")[i % 3],
    }


def _batch(n: int = 30) -> list:
    return [_record(i) for i in range(n)]


# ════════════════ 1. 统计原语 ════════════════

def test_wilson_interval_matches_reference():
    ci = ae.wilson_interval(5, 10)
    assert abs(ci["low"] - 0.2366) < 1e-3
    assert abs(ci["high"] - 0.7634) < 1e-3
    assert abs(ci["point"] - 0.5) < 1e-9


def test_wilson_interval_zero_denominator():
    assert ae.wilson_interval(0, 0) == {"low": 0.0, "high": 0.0, "point": 0.0}
    assert ae.wilson_interval(3, 0) == {"low": 0.0, "high": 0.0, "point": 0.0}
    # 边界：全部失败/全部成功仍应给出 [0,1] 内的区间
    all_fail = ae.wilson_interval(0, 10)
    all_pass = ae.wilson_interval(10, 10)
    assert 0.0 <= all_fail["low"] <= all_fail["high"] <= 1.0
    assert 0.0 <= all_pass["low"] <= all_pass["high"] <= 1.0


def test_mann_kendall_monotonic_rising():
    result = ae.mann_kendall(list(range(1, 11)))
    assert result["n"] == 10
    assert result["s"] == 45
    assert result["p_value"] < 0.05
    assert result["trend"] == "rising"


def test_mann_kendall_shuffled_is_no_trend():
    result = ae.mann_kendall([3, 1, 4, 1, 5, 9, 2, 6, 5, 3])
    assert result["trend"] == "no_trend"
    assert result["p_value"] >= 0.05


def test_mann_kendall_insufficient_data():
    result = ae.mann_kendall([1, 2])
    assert result["n"] == 2
    assert result["trend"] == "insufficient_data"
    assert result["p_value"] == 1.0


def test_sen_slope_perfect_linear():
    fit = ae.sen_slope([(0, 1), (1, 3), (2, 5), (3, 7)])
    assert abs(fit["slope"] - 2.0) < 1e-9
    assert abs(fit["intercept"] - 1.0) < 1e-9


def test_sen_slope_insufficient_points():
    assert ae.sen_slope([])["slope"] == 0.0
    single = ae.sen_slope([(5, 10)])
    assert single["slope"] == 0.0
    assert single["n"] == 1
    flat = ae.sen_slope([(1, 5), (1, 9)])   # 所有 x 相同
    assert flat["slope"] == 0.0


def test_robust_zscores_flags_extreme():
    values = list(range(1, 11)) + [100]
    zs = ae.robust_zscores(values)
    assert len(zs) == len(values)
    assert abs(zs[-1]) > 3.5
    assert abs(zs[5]) < 1e-9          # 6 正好是中位数
    assert ae.robust_zscores([]) == []
    assert ae.robust_zscores([5, 5, 5]) == [0.0, 0.0, 0.0]


def test_two_proportion_z_test_significance():
    big = ae.two_proportion_z_test(80, 100, 20, 100)
    assert big["significant"] is True
    assert big["z"] > 8.0
    assert big["p_value"] < 0.001
    small = ae.two_proportion_z_test(50, 100, 55, 100)
    assert small["significant"] is False
    assert small["p_value"] > 0.05
    empty = ae.two_proportion_z_test(0, 0, 0, 0)
    assert empty["z"] == 0.0
    assert empty["p_value"] == 1.0


# ════════════════ 2. 记录归一化 / analyze_records ════════════════

def test_normalize_record_aliases():
    norm = ae.normalize_record({
        "标题": "某标题", "摘要": "某摘要", "来源": "财联社",
        "时间": "2026年11月5日 9:30", "情感": "正面",
        "严重程度": "高", "link": "https://x.example/1",
    })
    assert norm["title"] == "某标题"
    assert norm["summary"] == "某摘要"
    assert norm["source"] == "财联社"
    assert norm["publish_time"].startswith("2026")
    assert norm["sentiment"] == "positive"
    assert norm["severity"] == "高"
    assert norm["url"] == "https://x.example/1"
    # 缺字段不报错
    empty = ae.normalize_record({})
    assert empty["title"] == ""
    assert empty["sentiment"] == "unknown"
    assert empty["severity"] == "unknown"


def test_analyze_records_full_shape_30_records():
    result = ae.analyze_records(_batch(30), days=7, now=NOW)
    assert set(REQUIRED_KEYS).issubset(result.keys())
    assert result["ok"] is True
    assert result["error_code"] == ""
    assert result["n_input"] == 30
    assert result["n_used"] == 30
    assert result["n_filtered"] == 0
    assert result["days"] == 7
    assert result["as_of"] == "2026-11-06T12:00:00"

    quality = result["quality"]
    assert quality["grade"] in ("A", "B", "C", "D")
    assert 0.0 <= quality["score"] <= 100.0
    assert quality["source_count"] == 3
    assert len(quality["sources"]) == 3
    assert set(quality["completeness"]) >= {"title", "source", "publish_time"}
    assert isinstance(quality["issues"], list)

    distribution = result["distribution"]
    counts = distribution["sentiment"]["counts"]
    assert sum(counts.values()) == 30
    assert set(counts) == {"positive", "neutral", "negative", "unknown"}
    for key in ("positive", "negative"):
        ci = distribution["sentiment"]["ci95"][key]
        assert 0.0 <= ci["low"] <= ci["high"] <= 1.0
    shares = distribution["sentiment"]["shares"]
    # shares 保留 4 位小数，求和误差上限约 2e-4
    assert abs(sum(shares.values()) - 1.0) < 1e-3
    assert sum(distribution["sources"].values()) == 30

    trend = result["trend"]
    assert len(trend["buckets"]) == 7
    assert trend["direction"] in ("rising", "falling", "no_trend",
                                  "insufficient_data")
    assert trend["mann_kendall"]["n"] == 7
    assert "slope" in trend["sens_slope"]

    assert result["conclusions"], "正常样本应至少给出一条结论"
    for item in result["conclusions"]:
        assert set(item) >= {"statement", "confidence", "method", "n",
                            "evidence", "caveats"}
        assert item["confidence"] in ("high", "medium", "low")
        assert isinstance(item["evidence"], list) and item["evidence"]
        assert isinstance(item["caveats"], list)

    assert isinstance(result["keywords"], list)
    assert result["keywords"], "重复出现的中文词应能抽出关键词"
    for item in result["keywords"]:
        assert set(item) >= {"term", "count", "weight"}
        assert 0.0 < item["weight"] <= 1.0
    assert isinstance(result["methods"], list) and result["methods"]
    assert any("Mann-Kendall" in m for m in result["methods"])


def test_analyze_records_small_sample_forces_low_confidence():
    result = ae.analyze_records(_batch(8), days=7, now=NOW)
    assert result["ok"] is True
    assert result["n_used"] == 8
    assert result["conclusions"], "小样本仍应给出标注置信度的结论"
    assert all(c["confidence"] == "low" for c in result["conclusions"])
    joined = " ".join(c["statement"] for c in result["cannot_conclude"])
    assert "比例" in joined or "排名" in joined


def test_analyze_records_single_source_cannot_cross_validate():
    records = [_record(i, source="雪球") for i in range(12)]
    result = ae.analyze_records(records, days=7, now=NOW)
    assert result["quality"]["source_count"] == 1
    joined = " ".join(c["statement"] for c in result["cannot_conclude"])
    assert "跨源" in joined


def test_analyze_records_empty_input():
    result = ae.analyze_records([], days=7, now=NOW)
    assert set(REQUIRED_KEYS).issubset(result.keys())
    assert result["ok"] is False
    assert result["error_code"] == "E_NO_RECORDS"
    assert result["n_used"] == 0
    assert result["quality"]["grade"] == "D"
    assert result["distribution"]["sentiment"]["counts"]["positive"] == 0
    assert result["trend"]["buckets"] == []
    assert result["trend"]["direction"] == "insufficient_data"
    assert result["cannot_conclude"]
    # 渲染不抛异常且给明确提示
    markdown = ae.render_analysis_markdown(result)
    assert "E_NO_RECORDS" in markdown
    assert "## 不能下的结论" in markdown


def test_analyze_records_dedupe_and_time_window():
    duplicate_by_key = _record(2, source="上海证券报", title="重复标题", url="")
    records = [
        _record(0),
        _record(1, url="https://example.com/news/0"),          # 同 URL
        _record(2, source="上海证券报", title="重复标题", url=""),
        dict(duplicate_by_key),                                  # 同 (来源,标题)
        _record(3, publish_time="2026-10-01 09:00:00"),         # 窗口外
        "not-a-dict",                                            # 非法元素
    ]
    result = ae.analyze_records(records, days=7, now=NOW)
    assert result["n_input"] == 6
    quality = result["quality"]
    assert quality["duplicates_removed"] == 2
    assert quality["out_of_window"] == 1
    assert quality["invalid_ignored"] == 1
    assert result["n_used"] == 2
    assert result["n_filtered"] == 4


def test_analyze_records_unknown_time_kept_but_not_bucketed():
    records = _batch(5)
    records[0]["publish_time"] = "not-a-timestamp"
    result = ae.analyze_records(records, days=7, now=NOW)
    assert result["n_used"] == 5
    assert result["quality"]["unknown_time"] == 1
    bucket_total = sum(b["count"] for b in result["trend"]["buckets"])
    assert bucket_total == 4          # 只有能解析的 4 条进桶
    joined = " ".join(c["statement"] for c in result["cannot_conclude"])
    assert "时间" in joined


def test_analyze_records_insufficient_trend_buckets():
    result = ae.analyze_records(_batch(12), days=2, now=NOW)
    assert len(result["trend"]["buckets"]) == 2
    assert result["trend"]["direction"] == "insufficient_data"
    assert any("时间桶" in c for c in result["caveats"])
    joined = " ".join(c["statement"] for c in result["cannot_conclude"])
    assert "趋势" in joined


def test_analyze_records_detects_anomaly_bucket():
    # 7 天计数 = [1,2,3,4,5,6,30]：中位数 4、MAD 2 → 最后一天稳健 z ≈ 8.77
    counts = [1, 2, 3, 4, 5, 6, 30]
    records = []
    for bucket_index, count in enumerate(counts):
        day = datetime(2026, 11, 6) - timedelta(days=6 - bucket_index)
        for k in range(count):
            records.append({
                "title": f"异常样本{bucket_index}-{k}，银行 净息差 流动性",
                "summary": "银行板块流动性观察，市场关注净息差。",
                "source": SOURCES[(bucket_index + k) % 3],
                "publish_time": day.strftime("%Y-%m-%d 09:00:00"),
                "url": f"https://example.com/a/{bucket_index}/{k}",
                "sentiment": SENTIMENTS[(bucket_index + k) % 3],
            })
    result = ae.analyze_records(records, days=7, now=NOW)
    assert result["n_used"] == sum(counts)
    assert [b["count"] for b in result["trend"]["buckets"]] == counts
    assert result["anomalies"], "计数 30 的桶应被判为异常"
    anomaly = result["anomalies"][0]
    assert anomaly["date"] == "2026-11-06"
    assert anomaly["count"] == 30
    assert anomaly["kind"] == "spike"
    assert anomaly["z"] > 3.5
    assert any("异常" in c["statement"] for c in result["conclusions"])


def test_analyze_records_baseline_change():
    result = ae.analyze_records(_batch(30), days=7, now=NOW,
                                baseline={"count": 20})
    change = result["trend"]["change_vs_baseline"]
    assert change is not None
    assert change["previous"] == 20.0
    assert change["current"] == 30
    assert abs(change["delta_pct"] - 50.0) < 1e-6
    plain = ae.analyze_records(_batch(30), days=7, now=NOW)
    assert plain["trend"]["change_vs_baseline"] is None


# ════════════════ 3. Markdown 渲染 ════════════════

def test_render_analysis_markdown_sections():
    result = ae.analyze_records(_batch(30), days=7, now=NOW)
    markdown = ae.render_analysis_markdown(result)
    assert isinstance(markdown, str) and markdown
    assert "数据分析报告 · 统计严谨性" in markdown
    for section in ("## 一句话结论", "## 数据质量", "## 分布", "## 趋势",
                    "## 异常", "## 关键词", "## 能下的结论",
                    "## 不能下的结论", "## 方法与口径"):
        assert section in markdown
    assert "95%" in markdown                 # 分布含置信区间
    assert "Mann-Kendall" in markdown         # 趋势含 MK p 值
    assert "p=" in markdown
    assert result["conclusions"][0]["statement"] in markdown


def test_render_analysis_markdown_tolerates_bad_input():
    for payload in (None, {}, {"ok": False}, {"ok": True, "conclusions": "不是列表"}):
        markdown = ae.render_analysis_markdown(payload)
        assert isinstance(markdown, str)
        assert "数据分析报告" in markdown


# ════════════════ 4. 自检 ════════════════

def test_self_check_ok():
    report = ae.self_check()
    assert set(report.keys()) == {"ok", "checks", "errors"}
    assert report["ok"] is True, report["errors"]
    assert report["errors"] == []
    for name in ("wilson_interval", "mann_kendall", "sen_slope",
                 "robust_zscores", "two_proportion_z_test",
                 "analyze_empty", "analyze_shape"):
        assert report["checks"][name] is True

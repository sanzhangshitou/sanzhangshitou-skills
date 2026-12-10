# -*- coding: utf-8 -*-
"""
v12.0.0 测试套件 — 信息获取一键编排 pipeline_runner

全部离线：抓取层用 ``records=`` / ``fetcher=`` 注入回放，落盘目录一律指到 tmp_path
（源码树里不留任何产物），不联网、不起浏览器。

覆盖：
1. intent 契约表  — 8 个 intent 齐全、字段完整、FETCHERS 一一对应（文档数字由此反查）
2. route          — 关键词打分、显式指定、猜不出时标 low、写错名报错
3. quality_score  — 四项分量、空集给 0 分、单一来源/缺时间戳进 issues
4. answer_ability — 能答/不能答/置信度随样本量与跨源变化
5. gather_info    — dry_run、注入 records、自定义 fetcher、失败错误码、占位条目剔除
6. 交付物         — out_dir 落 JSON+MD，package=True 出 zip 且清单可校验
7. 回执渲染       — 边界/缺口/执行轨迹都渲染出来，不报假成功
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import pipeline_runner as pr  # noqa: E402
import crawl_packager as cp  # noqa: E402

CONTRACT_KEYS = ("id", "label", "ask", "match", "chain", "entry", "input",
                 "output", "not_for", "requires", "seconds_typical")


def _demo_records(n: int = 14, days_ago: int = 2, with_body: bool = True):
    base = time.time() - days_ago * 86400
    srcs = ["财联社", "东方财富", "第一财经"]
    out = []
    for i in range(n):
        rec = {"title": f"贵州茅台负面报道 {i}",
               "url": f"https://ex.com/{i}",
               "source": srcs[i % len(srcs)],
               "publish_time": time.strftime("%Y-%m-%d %H:%M:%S",
                                             time.localtime(base - i * 3600)),
               "sentiment": "negative" if i % 2 else "positive",
               "severity": "medium"}
        if with_body:
            rec["content"] = "媒体报道称渠道库存上升，市场关注批价走弱。"
        out.append(rec)
    return out


def _placeholder(title: str, source: str = "财联社") -> dict:
    return {"title": f"{pr.PLACEHOLDER_PREFIX} {title} 来自 {source}",
            "summary": "由于目标站点反爬或网络异常，未能直接抓取列表页。",
            "content": "", "source": source, "url": "https://www.cls.cn/x",
            "publish_time": "", "sentiment": "neutral"}


# ─── 1) intent 契约表 ───────────────────────────────────────────────────────

def test_intents_contract_complete():
    ids = [i["id"] for i in pr.INTENTS]
    assert len(ids) == len(set(ids)) >= 8
    for item in pr.INTENTS:
        for key in CONTRACT_KEYS:
            assert key in item and item[key], f"{item['id']} 缺字段 {key}"
        assert item["not_for"], f"{item['id']} 没写不能做什么"
        assert item["ask"], f"{item['id']} 没给示例问法"
        assert item["chain"], f"{item['id']} 没给链路"


def test_fetchers_cover_every_intent():
    assert set(pr.FETCHERS) == {i["id"] for i in pr.INTENTS}


def test_pipeline_errors_have_next_step():
    for code, spec in pr.PIPELINE_ERRORS.items():
        assert spec["cause"] and spec["next_step"], code
        assert len(spec["next_step"]) > 10, code


def test_describe_and_list():
    assert len(pr.list_intents()) == len(pr.INTENTS)
    got = pr.describe("sentiment")
    assert got["label"] and got["input"] and got["output"]
    with pytest.raises(pr.PipelineError) as exc:
        pr.describe("nope")
    assert exc.value.code == "E_ROUTE_NOT_FOUND"


def test_plan_for_shape():
    plan = pr.plan_for("sentiment", "贵州茅台")
    assert [p["no"] for p in plan] == list(range(1, len(plan) + 1))
    assert all(p["step"] and p["purpose"] and p["tool"] for p in plan)
    assert plan[0]["status"] == "planned"


# ─── 2) route ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,want", [
    ("贵州茅台最近7天负面舆情", "sentiment"),
    ("https://data.eastmoney.com/x 这个网页抓成结构化数据", "web"),
    ("510300 现在价格", "market"),
    ("用我的登录会话抓这个页面 https://x.com/a", "login_page"),
    ("华夏基金 公司公告", "announcement"),
])
def test_route_by_keyword(text, want):
    assert pr.route(text)["intent"] == want


def test_route_explicit_and_unknown():
    got = pr.route("随便什么", intent="market")
    assert got["intent"] == "market" and got["confidence"] == "explicit"
    with pytest.raises(pr.PipelineError):
        pr.route("随便什么", intent="marketx")


def test_route_low_confidence_fallback():
    got = pr.route("")
    assert got["confidence"] == "low"
    assert got["intent"] == pr.DEFAULT_INTENT
    assert got["note"] and "显式传 intent" in got["note"]


# ─── 3) quality_score ──────────────────────────────────────────────────────

def test_quality_empty_is_zero():
    q = pr.quality_score([])
    assert q["score"] == 0.0 and q["grade"] == "D"
    assert "没有记录" in q["issues"][0]


def test_quality_components_and_grade():
    q = pr.quality_score(_demo_records())
    assert set(q["components"]) == {"volume", "field_fill", "source_spread",
                                    "freshness"}
    assert q["grade"] in ("A", "B")
    assert q["counts"] == {"records": 14, "sources": 3, "unique_urls": 14}
    assert q["fill_rate"]["content"] == 1.0


def test_quality_flags_single_source_and_missing_time():
    single = _demo_records(6)
    for r in single:
        r["source"] = "财联社"
        r["publish_time"] = ""
    q = pr.quality_score(single)
    assert any("单一来源" in i for i in q["issues"])
    assert any("publish_time" in i for i in q["issues"])


def test_quality_freshness_bands():
    recent = pr.quality_score(_demo_records(4, days_ago=1))
    old = pr.quality_score(_demo_records(4, days_ago=90))
    assert recent["freshness"]["status"] == "realtime_like"
    assert old["freshness"]["status"] == "historical"
    assert "历史对照" in old["freshness"]["note"]


def test_quality_unparseable_time_is_unknown():
    recs = _demo_records(4)
    for r in recs:
        r["publish_time"] = "最近"
    q = pr.quality_score(recs)
    assert q["freshness"]["status"] == "unknown"
    assert "无法判断" in q["freshness"]["note"]


# ─── 4) answer_ability ─────────────────────────────────────────────────────

def test_ability_says_what_it_cannot():
    demo = _demo_records()
    aa = pr.answer_ability("sentiment", demo, pr.quality_score(demo))
    assert aa["can_answer"] and aa["cannot_answer"]
    assert all(isinstance(x, str) for x in aa["can_answer"] + aa["cannot_answer"])
    assert "投资建议" in str(aa["cannot_answer"]) or "盘中实时行情" in str(aa["cannot_answer"])
    assert aa["confidence"] == "medium"


def test_ability_single_source_blocks_cross_check():
    recs = _demo_records(12)
    for r in recs:
        r["source"] = "财联社"
    aa = pr.answer_ability("sentiment", recs, pr.quality_score(recs))
    assert any("跨源" in x for x in aa["cannot_answer"])
    assert not any("跨源是否一致" in x for x in aa["can_answer"])


def test_ability_small_sample_blocks_ratios():
    aa = pr.answer_ability("sentiment", _demo_records(3),
                           pr.quality_score(_demo_records(3)))
    assert any("样本不足" in x for x in aa["cannot_answer"])
    assert aa["confidence"] == "low"


def test_ability_no_body_no_keywords():
    recs = _demo_records(12, with_body=False)
    aa = pr.answer_ability("sentiment", recs, pr.quality_score(recs))
    assert not any("关键词" in x for x in aa["can_answer"])


# ─── 5) gather_info ────────────────────────────────────────────────────────

def test_gather_with_injected_records(tmp_path):
    res = pr.gather_info(topic="贵州茅台最近7天负面舆情", records=_demo_records(),
                         days=30, out_dir=str(tmp_path))
    assert res["ok"] and res["intent"] == "sentiment"
    assert res["counts"]["records"] == 14
    assert res["analysis"] and res["evidence"]
    assert res["artifacts"]["json_path"] and not res["artifacts"].get("zip_path")
    saved = json.loads(Path(res["artifacts"]["json_path"]).read_text(encoding="utf-8"))
    assert saved["quality"]["score"] == res["quality"]["score"]


def test_gather_dry_run_makes_no_calls():
    res = pr.gather_info(topic="510300 现在价格", dry_run=True)
    assert res["mode"] == "dry_run" and res["records"] == []
    assert all(p["status"] == "planned" for p in res["plan"])
    assert res["contract"]["typical_seconds"]
    assert "dry_run" in res["next_step"]


def test_gather_custom_fetcher_and_gaps():
    def fetcher(topic, opts):
        return (_demo_records(5),
                [{"kind": "error", "url": "https://a", "code": "E_FETCH_FAILED",
                  "cause": "超时", "next_step": "提高 timeout"},
                 {"kind": "market", "missing": ["510300"]}])
    res = pr.gather_info(topic="华夏基金舆情", fetcher=fetcher)
    assert res["ok"] and res["counts"]["records"] == 5
    kinds = {g.get("kind") for g in res["gaps"]}
    assert {"error", "market_missing"} <= kinds


def test_gather_fetcher_errors_map_to_codes():
    def boom(topic, opts):
        raise pr.PipelineError("E_LOGIN_REQUIRED", profile="x")
    res = pr.gather_info(topic="登录后页面", fetcher=boom)
    assert res["ok"] is False
    assert res["errors"][0]["code"] == "E_LOGIN_REQUIRED"
    assert res["errors"][0]["next_step"]

    def crash(topic, opts):
        raise RuntimeError("socket 断了")
    res2 = pr.gather_info(topic="舆情", fetcher=crash)
    assert res2["errors"][0]["code"] == "E_FETCH_FAILED"
    assert "socket" in res2["errors"][0]["detail"]


def test_gather_all_empty_is_not_success():
    res = pr.gather_info(topic="舆情", fetcher=lambda t, o: ([], []))
    assert res["ok"] is False
    assert res["errors"][0]["code"] == "E_SOURCE_EMPTY"
    assert res["quality"]["score"] == 0.0


def test_gather_time_window_gap_when_analysis_empty():
    recs = _demo_records(6, days_ago=40)
    res = pr.gather_info(topic="舆情", records=recs, days=7, analyze=True)
    assert any(g.get("kind") == "time_window" for g in res["gaps"])
    assert res["analysis"]["total"] == 0


def test_split_placeholders_helper():
    real, blocked = pr._split_placeholders(
        _demo_records(3) + [_placeholder("贵州茅台"), _placeholder("华夏基金")])
    assert len(real) == 3 and len(blocked) == 2
    assert all(b["title"].startswith(pr.PLACEHOLDER_PREFIX) for b in blocked)


def test_fetch_sentiment_drops_placeholders(monkeypatch):
    import sentiment_crawler as sc

    class Snap:
        def to_dict(self):
            return {"snapshot_id": "sn_test",
                    "stats": {"total": 3},
                    "articles": [_placeholder("贵州茅台"), _placeholder("五粮液"),
                                 _demo_records(1)[0]]}

    monkeypatch.setattr(sc, "crawl_sentiment", lambda **kw: Snap())
    arts, meta = pr._fetch_sentiment("贵州茅台", {"days": 7, "limit": 10})
    assert len(arts) == 1
    dropped = next(m for m in meta if m["kind"] == "placeholders_dropped")
    assert dropped["count"] == 2 and dropped["next_step"]
    assert "playwright" in dropped["next_step"]


def test_gather_all_placeholders_reports_blocked(monkeypatch):
    import sentiment_crawler as sc

    class Snap:
        def to_dict(self):
            return {"snapshot_id": "sn_x", "stats": {},
                    "articles": [_placeholder("a"), _placeholder("b")]}

    monkeypatch.setattr(sc, "crawl_sentiment", lambda **kw: Snap())
    res = pr.gather_info(topic="贵州茅台", intent="sentiment")
    assert res["ok"] is False and res["counts"]["records"] == 0
    assert "全是抓取失败占位" in res["next_step"]
    assert "get_anti_block_status" in res["next_step"]


def test_gather_document_intent(tmp_path):
    doc = tmp_path / "招募说明.txt"
    doc.write_text("本基金拟募集资金 20 亿元，投资范围为沪深两市。" * 20,
                   encoding="utf-8")
    res = pr.gather_info(topic=str(doc), intent="document")
    assert res["ok"] and res["counts"]["records"] == 1
    assert res["records"][0]["document"]


def test_gather_login_page_without_url():
    res = pr.gather_info(topic="登录后可见页", intent="login_page")
    assert res["ok"] is False
    assert res["errors"][0]["code"] == "E_TOPIC_EMPTY"


def test_gather_login_page_requires_valid_profile(monkeypatch):
    import login_session as ls
    import http_utils as hu
    monkeypatch.setattr(ls, "check_login",
                        lambda **kw: {"logged_in": False, "verdict": "expired",
                                      "health": {}})
    res = pr.gather_info(topic="https://xueqiu.com/u/1", intent="login_page",
                         profile="xueqiu")
    assert res["ok"] is False
    assert res["errors"][0]["code"] == "E_LOGIN_REQUIRED"
    assert "add_profile" in res["errors"][0]["next_step"]

    monkeypatch.setattr(ls, "check_login",
                        lambda **kw: {"logged_in": True, "verdict": "logged_in",
                                      "health": {"status": "fresh"}})
    monkeypatch.setattr(ls, "apply_to_session", lambda s, h, n="": 0)
    res2 = pr.gather_info(topic="https://xueqiu.com/u/1", intent="login_page",
                          profile="xueqiu")
    assert res2["errors"][0]["code"] == "E_LOGIN_REQUIRED"
    assert "适用于该域" in res2["errors"][0]["detail"]

    monkeypatch.setattr(ls, "apply_to_session", lambda s, h, n="": 2)
    monkeypatch.setattr(hu, "get_session", lambda reuse=False: object())
    monkeypatch.setattr(hu, "http_get",
                        lambda url, **kw: type("R", (), {"text": "<html>我的组合</html>"})())
    res3 = pr.gather_info(topic="https://xueqiu.com/u/1", intent="login_page",
                          profile="xueqiu")
    assert res3["ok"] and res3["records"][0]["content"]
    assert res3["meta"][0]["cookies_injected"] == 2


# ─── 6) 交付物打包 ─────────────────────────────────────────────────────────

def test_gather_package_produces_verifiable_zip(tmp_path):
    res = pr.gather_info(topic="贵州茅台最近7天负面舆情", records=_demo_records(),
                         days=30, out_dir=str(tmp_path), package=True)
    zip_path = res["artifacts"]["zip_path"]
    assert Path(zip_path).is_file()
    assert res["artifacts"]["manifest_sha256"]
    rep = cp.verify_delivery_package(zip_path)
    assert rep["ok"], rep
    assert rep["checked"] == 2
    assert "下载包已生成" in res["next_step"]


def test_gather_package_failure_is_reported(tmp_path, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("磁盘只读")
    monkeypatch.setattr(cp, "build_delivery_package", _boom)
    res = pr.gather_info(topic="舆情", records=_demo_records(3),
                         out_dir=str(tmp_path), package=True)
    assert any(e["code"] == "E_PACKAGE_FAILED" for e in res["errors"])


# ─── 7) 回执渲染与自检 ─────────────────────────────────────────────────────

def test_render_markdown_shows_boundaries_and_trace(tmp_path):
    res = pr.gather_info(topic="贵州茅台最近7天负面舆情", records=_demo_records(),
                         days=30, out_dir=str(tmp_path))
    md = pr.render_pipeline_markdown(res)
    for token in ("# 信息获取回执", "这批数据的边界", "能回答", "不能回答",
                  "不支持场景", "执行轨迹", "进入分析", "下一步"):
        assert token in md, token
    assert "done" in md  # analyze/fuse/export 的真实状态被写回
    assert "['" not in md  # 不渲染裸 list/dict


def test_render_markdown_on_failure():
    res = pr.gather_info(topic="舆情", fetcher=lambda t, o: ([], []))
    md = pr.render_pipeline_markdown(res)
    assert "E_SOURCE_EMPTY" in md and "失败步骤" in md


def test_render_markdown_lists_evidence_with_sources():
    res = pr.gather_info(topic="舆情", records=_demo_records(12), days=30,
                         fuse=True)
    md = pr.render_pipeline_markdown(res)
    if res["evidence"] and res["evidence"].get("top_evidence"):
        assert "跨源共识事件" in md
        seg = md.split("## 跨源共识事件")[1].split("##")[0]
        assert "置信" in seg or "来源" in seg


def test_self_check_ok():
    sc = pr.self_check()
    assert sc["ok"] is True, sc
    assert sc["intents"] == len(pr.INTENTS)
    assert sc["fetchers_cover_intents"] and sc["quality_empty_ok"]


def test_elapsed_and_params_recorded():
    res = pr.gather_info(topic="舆情", records=_demo_records(4), days=30, limit=9)
    assert res["elapsed_seconds"] >= 0
    assert res["params"] == {"days": 30, "limit": 9, "timeout": 45, "profile": ""}


# ═══════════════ CLI 入口（SKILL.md 承诺 python scripts/pipeline_runner.py 可用）═══════════════


def test_cli_self_check(capsys):
    rc = pr.main(["--self-check"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True


def test_cli_route_only(capsys):
    rc = pr.main(["我已经登录了", "用我的会话抓这一页", "--route-only"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["intent"] == "login_page"


def test_cli_dry_run_receipt_does_not_crash(capsys):
    """dry_run 下 counts 是空的——回执渲染曾因此抛 KeyError，属于真崩在用户面前。"""
    rc = pr.main(["工银瑞信基金", "负面舆情", "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "未执行（dry_run）" in out and "执行轨迹" in out and "下一步" in out


def test_cli_json_output_is_parseable(capsys):
    rc = pr.main(["贵州茅台", "--dry-run", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0 and data["mode"] == "dry_run" and data["plan"]


def test_cli_exit_code_nonzero_when_empty(capsys, monkeypatch):
    """抓取全空要回非 0，脚本与定时任务才判得出"这次没拿到东西"。"""
    monkeypatch.setattr(pr, "FETCHERS", {**pr.FETCHERS,
                                         "sentiment": lambda t, o: ([], [])})
    rc = pr.main(["某机构", "--intent", "sentiment"])
    assert rc == 1
    assert "E_SOURCE_EMPTY" in capsys.readouterr().out

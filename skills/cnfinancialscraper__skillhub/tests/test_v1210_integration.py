# -*- coding: utf-8 -*-
"""v12.1.0 集成测试 — 三条升级线在编排层串起来仍然成立。

单模块测试证明"函数自己没问题"，这里只证明它们接进 gather_info 后：
  1. 统计严谨性结论（verdict）真出现在回执里，且不能下的结论也在；
  2. trace 记录了每段真实耗时，不再只有 planned/done；
  3. package + verify 一次跑完，交付包能自证；
  4. 版本与文档数字一致（_version / __init__ / _meta / SKILL.md）。

全程离线：只用注入 records，不联网；产物写 tmp_path。
"""
from __future__ import annotations

import json
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR))
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.dont_write_bytecode = True

import pipeline_runner as pr  # noqa: E402


def _demo(n: int = 12):
    now = datetime.now()
    sources = ["第一财经", "东方财富", "财联社"]
    sentiments = ["negative", "positive", "neutral"]
    return [{
        "title": f"样本事件 {i}",
        "url": f"https://example.com/{i}",
        "source": sources[i % 3],
        "publish_time": (now - timedelta(days=i % 5)).strftime("%Y-%m-%d %H:%M:%S"),
        "content": f"第 {i} 条测试内容，涉及净值与舆情",
        "sentiment": sentiments[i % 3],
    } for i in range(n)]


# ─── 1) 统计严谨性结论接进回执 ─────────────────────────────────────────────

def test_gather_info_emits_verdict_and_trace():
    res = pr.gather_info(records=_demo(12), intent="sentiment", days=30)
    assert res["ok"] is True
    vd = res["verdict"]
    assert isinstance(vd, dict) and vd.get("ok") is True, vd
    assert vd["conclusions"], "12 条样本至少应给出一条能下的结论"
    assert vd["methods"], "应记录统计口径"
    assert [t["step"] for t in res["trace"]], "trace 不能为空"
    steps = {t["step"] for t in res["trace"]}
    assert {"fetch", "analyze"} <= steps
    for item in res["trace"]:
        assert isinstance(item["ms"], (int, float)) and item["ms"] >= 0


def test_render_includes_verdict_section_and_timings():
    md = pr.render_pipeline_markdown(
        pr.gather_info(records=_demo(12), intent="sentiment", days=30))
    assert "统计严谨性结论" in md
    assert "不能下结论" in md
    assert "耗时明细" in md


def test_small_sample_blocks_proportion_conclusions():
    res = pr.gather_info(records=_demo(5), intent="sentiment", days=30)
    vd = res["verdict"]
    joined = "；".join(c.get("statement", "") for c in vd["cannot_conclude"])
    assert "比例" in joined or "排名" in joined
    assert any(c.get("confidence") == "low" for c in vd["conclusions"])


# ─── 2) 打包 + 自验一次跑完 ───────────────────────────────────────────────

def test_package_and_verify_roundtrip(tmp_path):
    out = tmp_path / "out"
    res = pr.gather_info(records=_demo(12), intent="sentiment", days=30,
                         out_dir=str(out), package=True, verify=True)
    art = res["artifacts"]
    assert Path(art["zip_path"]).is_file()
    assert art["package_verify"]["ok"] is True, art["package_verify"]
    with zipfile.ZipFile(art["zip_path"]) as zf:
        assert "manifest.json" in zf.namelist()

    # 被改过的包必须查得出来：替换一个数据文件的内容
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(art["zip_path"]) as src, \
            zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("data/") and item.filename.endswith(".json"):
                data = data.replace(b'"title"', b'"TITLE"')  # 造成字节差异即可
            dst.writestr(item, data)
    import crawl_packager as cp
    assert cp.verify_delivery_package(str(tampered))["ok"] is False


def test_pipeline_self_check_covers_new_lines():
    report = pr.self_check()
    assert report["ok"] is True, report
    assert report.get("trace_present") is True
    assert report.get("verdict_present") is True


# ─── 3) 分析引擎自检 + 版本一致性 ────────────────────────────────────────

def test_analysis_engine_self_check():
    import analysis_engine as ae
    report = ae.self_check()
    assert report["ok"] is True, report


def test_version_consistency():
    src = (SKILL_DIR / "tests" / "_version.py").read_text(encoding="utf-8")
    expected = [ln.split('"')[1] for ln in src.splitlines()
                if ln.startswith("CURRENT_VERSION")][0]
    meta = json.loads((SKILL_DIR / "_meta.json").read_text(encoding="utf-8"))
    import scripts as pkg
    assert meta["version"] == expected
    assert pkg.__version__ == expected
    assert expected in (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


def test_docs_map_trace_dimensions():
    readme = (SKILL_DIR / "README.md").read_text(encoding="utf-8")
    for word in ("Trust", "Reliability", "Adaptability", "Convention", "Effectiveness"):
        assert word in readme, f"README 缺少 TRACE 维度 {word}"

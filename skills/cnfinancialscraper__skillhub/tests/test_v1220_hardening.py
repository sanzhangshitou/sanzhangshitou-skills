# -*- coding: utf-8 -*-
"""v12.2.0 加固回归测试（全离线，不发网络请求、不在技能目录落盘）。

覆盖四条线：
  1. stdio_guard：捕获内容、stdout 不被替换、并发不串、异常还原、跨模块 print；
  2. runtime_audit：八项检查全绿、快检子集、CLI 契约、故意漂移能被抓出来；
  3. 工程修复：clean 默认只读与深度口径、setup_env 严格参数、文档生成器现场反查、
     版本链、历史脚枪（os.system / crawl_utils / 关闭证书校验 / --trusted-host）已清除；
  4. MCP 接线与 evals 覆盖。

注：本机 sys.executable 指向 LibreOffice 的 Python **目录**（不是可执行文件），
用 [sys.executable, ...] 起子进程会得到 WinError 5；因此 CLI 契约全部通过
直接调用各入口的 main() + capsys 验证，不依赖子进程，也更快、更可移植。
"""
from __future__ import annotations

import io
import json
import re
import sys
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))
sys.dont_write_bytecode = True

import generate_skill_doc as gsd  # noqa: E402
import runtime_audit as ra  # noqa: E402
import stdio_guard as sg  # noqa: E402
from _version import CURRENT_VERSION  # noqa: E402


# ════════════ 1. stdio 静默护栏 ════════════

def test_guard_self_check_green():
    report = sg.self_check()
    assert report["ok"] is True, report
    assert report["stdout_object_untouched"] is True
    assert report["captured"] == "line-7"


def test_quiet_call_captures_without_touching_global_stdout():
    buf = io.StringIO()
    before = sys.stdout

    def noisy():
        print("业务日志：打包完成")
        return 42

    assert sg.quiet_call(noisy, quiet_sink=buf) == 42
    assert sys.stdout is before, "全局 sys.stdout 被替换了"
    assert "打包完成" in buf.getvalue()
    # 外部调用方命名空间里注入的 print 名字必须还原
    assert "print" not in globals()


def test_quiet_call_concurrent_does_not_mix_streams():
    def work(i: int):
        buf = io.StringIO()

        def noisy():
            print(f"payload-{i}")
            return i

        value = sg.quiet_call(noisy, quiet_sink=buf)
        return value, buf.getvalue().strip()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(32)))
    assert all(value == i and text == f"payload-{i}"
               for i, (value, text) in enumerate(results)), results[:4]


def test_quiet_call_restores_print_on_exception():
    sentinel = object()
    before = globals().get("print", sentinel)
    buf = io.StringIO()

    def boom():
        print("before-boom")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        sg.quiet_call(boom, quiet_sink=buf)
    assert "before-boom" in buf.getvalue()
    assert globals().get("print", sentinel) is before


def test_quiet_call_captures_extra_module_print():
    """跨模块 print 也能被捕获：证明不再依赖'只改全局 stdout'这种粗放做法。"""

    def template():
        print("downstream-line")

    other_ns = {"__builtins__": __builtins__}
    emit = types.FunctionType(template.__code__, other_ns, "emit")

    def caller():
        emit()
        print("caller-line")
        return "ok"

    buf = io.StringIO()
    assert sg.quiet_call(caller, quiet_sink=buf, extra_modules=[other_ns]) == "ok"
    text = buf.getvalue()
    assert "downstream-line" in text and "caller-line" in text
    assert "print" not in other_ns, "额外模块的 print 注入没有还原"


def test_mcp_server_uses_guard_instead_of_global_swap():
    src = (SKILL_DIR / "mcp_server.py").read_text(encoding="utf-8")
    assert "sys.stdout = sys.stderr" not in src, "仍存在全局 stdout 替换"
    assert "stdio_guard.quiet_call" in src
    assert "quiet_call(func, *args, **kwargs)" in src
    assert "ra.quick_check()" in src, "capability_self_check 未接入离线自审计"


# ════════════ 2. 离线自审计 ════════════

def test_runtime_audit_all_checks_green():
    report = ra.audit()
    assert report["ok"] is True, json.dumps(report["checks"], ensure_ascii=False, indent=2)
    assert report["version"] == CURRENT_VERSION
    assert report["failed"] == []
    assert {c["id"] for c in report["checks"]} >= {
        "version_chain", "doc_counts", "dependency_manifest", "delivery_quota",
        "stdio_purity", "no_residue", "python_runtime", "evals_coverage",
        "targets_seed",
    }


def test_targets_seed_gate_catches_empty_seed(monkeypatch, tmp_path):
    """复现 v12.2 踩过的坑：把自定义目标清空会让全网舆情找不到目标。"""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sentiment_custom_targets.json").write_text(
        '{"custom":[],"listed_company":[]}', encoding="utf-8")
    monkeypatch.setattr(ra, "SKILL_DIR", tmp_path)
    check = ra._check_targets_seed()
    assert check["ok"] is False
    assert "无目标" in check["detail"]


def test_runtime_audit_quick_check_green():
    quick = ra.quick_check()
    assert quick["ok"] is True, json.dumps(quick, ensure_ascii=False, indent=2)
    assert quick["mode"] == "quick"
    assert {c["id"] for c in quick["checks"]} == set(ra.QUICK_CHECKS)


def test_runtime_audit_reports_drift(monkeypatch):
    monkeypatch.setattr(ra, "_check_version", lambda: {
        "id": "version_chain", "ok": False, "detail": "stub drift", "hint": "fix"})
    report = ra.audit()
    assert report["ok"] is False
    assert "version_chain" in report["failed"]
    assert "fix" in report["checks"][0]["hint"]


def test_runtime_audit_markdown_and_cli(capsys):
    md = ra.render_markdown({"version": CURRENT_VERSION, "generated_at": "now",
                             "ok": True, "failed": [],
                             "checks": [{"id": "x", "ok": True, "detail": "d", "hint": ""}],
                             "next_step": "done"})
    assert "| 检查项 | 结果 | 明细 |" in md and "`x`" in md
    assert ra.main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_version_chain_single_truth():
    claims = ra._version_claims()
    assert set(claims.values()) == {CURRENT_VERSION}, claims
    assert claims["SKILL.md:frontmatter"] == CURRENT_VERSION
    assert claims["requirements.txt"] == CURRENT_VERSION
    import scripts as pkg
    assert pkg.__version__ == CURRENT_VERSION


# ════════════ 3. 工程修复 ════════════

def test_clean_default_is_read_only(capsys):
    import clean
    assert clean.main([]) == 0
    out = capsys.readouterr().out
    assert "默认只读体检，未删除任何文件" in out
    assert "交付体检通过" in out


def test_clean_depth_scan_matches_delivery_whitelist(monkeypatch, tmp_path):
    (tmp_path / "data" / "exports").mkdir(parents=True)          # 两级：合法
    (tmp_path / "data" / "a" / "b").mkdir(parents=True)          # 三级：违规
    (tmp_path / "SKILL.md").write_text("---\nname: x\n---\n# x\n", encoding="utf-8")
    import clean
    monkeypatch.setattr(clean, "SKILL_DIR", tmp_path)
    deep = [str(d.relative_to(tmp_path)) for d in clean._scan_deep_dirs()]
    assert any("a" in d and "b" in d for d in deep), deep
    assert not any("exports" in d for d in deep), deep


def test_setup_env_rejects_unknown_args_and_has_check_mode(monkeypatch):
    import setup_env
    assert setup_env.MIN_PYTHON == (3, 9)
    names = {m for m, _ in setup_env.CORE_MODULES}
    assert {"stdio_guard", "runtime_audit", "pipeline_runner", "analysis_engine"} <= names
    monkeypatch.setattr(sys, "argv", ["setup_env.py", "--recomended"])
    with pytest.raises(SystemExit) as exc:
        setup_env.main()
    assert exc.value.code == 2


def test_generate_skill_doc_collects_real_numbers_without_writing():
    stats = gsd.collect_stats()
    assert stats["version"] == CURRENT_VERSION
    assert stats["institution_total"] > 2000, "DATA_DIR 又指到包外了"
    assert len(stats["institutions"]) >= 40
    expected_tools = len(re.findall(r"^@server\.tool\(\)\s*$",
                                    (SKILL_DIR / "mcp_server.py").read_text(encoding="utf-8"), re.M))
    assert len(stats["tools"]) == expected_tools == 115
    assert len(stats["modules"]) == len(list(SCRIPTS_DIR.glob("*.py")))
    assert stats["evals"] >= 14
    doc = gsd.build_document(stats)
    assert CURRENT_VERSION in doc
    assert "2.6.0" not in doc and "无任何测试" not in doc
    assert "17 个" not in doc


def test_generate_skill_doc_cli_print_stats(capsys):
    assert gsd.main(["--print-stats"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["version"] == CURRENT_VERSION
    assert data["tools"] == 115


def test_legacy_footguns_removed():
    src = lambda rel: (SKILL_DIR / rel).read_text(encoding="utf-8")  # noqa: E731
    assert "os.system(" not in src("run_sentiment.py")
    assert "text_clean = text.replace" not in src("run_sentiment.py")
    assert "from crawl_utils" not in src("scripts/batch_institution_crawler.py")
    # 注释里会解释这段历史，因此只断言真实代码路径已清除
    assert "if HAS_CRAWL_UTILS" not in src("scripts/batch_institution_crawler.py")
    assert "HAS_CRAWL_UTILS = " not in src("scripts/batch_institution_crawler.py")
    assert "check_hostname = False" not in src("scripts/batch_institution_crawler.py")
    assert '_PS51 = r"C:' not in src("scripts/voice_interface.py")
    assert 'safe_tmp = tmp.replace' in src("scripts/voice_interface.py")
    assert '"--trusted-host"' not in src("setup_env.py")
    assert "ap.parse_known_args(" not in src("setup_env.py")
    assert "96 个工具" not in src("scripts/pipeline_runner.py")


def test_requirements_and_evals_cover_v1220():
    req = (SKILL_DIR / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("chardet", "PyPDF2", "PyYAML", "Pillow", "brotli", "pytest"):
        assert re.search(rf"^{pkg}\s*[><=]", req, re.M), f"{pkg} 未登记"
    evals = json.loads((SKILL_DIR / "evals" / "evals.json").read_text(encoding="utf-8"))
    assert len(evals["evals"]) >= 14
    text = json.dumps(evals, ensure_ascii=False)
    for key in ("gather_info", "check_login_status", "verify_package", "analyze_records",
                "query_many", "quality", "capability_self_check", "stdio_guard"):
        assert key in text, f"evals 未覆盖 {key}"

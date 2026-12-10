# -*- coding: utf-8 -*-
"""runtime_audit.py — v12.2.0 离线自审计（零 pip 依赖，可在交付包内直接跑）。

一次回答四个以前只能靠人肉 grep 的问题：

1. **版本链断了没有**：`_meta.json` / `scripts.__version__` / `SKILL.md` / `README.md` /
   `requirements.txt` / `tests/_version.py`（开发副本）是否指向同一个版本。
2. **文档数字是不是真的**：MCP 工具/Resource/Prompt、意图数、错误码数、机构家数/大类
   全部反查代码与数据文件；变更日志里 ``A → B`` 的历史跃迁不参与比对。
3. **依赖声明齐不齐**：`requirements.txt` 是否覆盖源码里真实 import 的第三方包
   （含注释形式声明的可选包），是不是还有"装了 full 也 import 不到"的窟窿。
4. **能不能安全发布**：交付配额、登录档案/字节码/二进制残留、stdio 全局替换残留、
   Python 版本、评测用例覆盖。

入口：
    python scripts/runtime_audit.py             # 人读 Markdown 报告，退出码 0/1
    python scripts/runtime_audit.py --json     # 机器读
    from runtime_audit import audit, self_check   # MCP / 测试调用

设计约束：只读、离线、不发请求、不写盘；导入失败一律降级为 `ok=False` 的检查项，
绝不把审计工具本身变成启动故障。
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True  # CLI 反查会 import 本包模块，不能自己制造 .pyc 残留

import argparse
import ast
import importlib
import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent

#: 包名 → import 名（pip 名与模块名不一致的常见情况）
PKG_TO_IMPORT = {
    "beautifulsoup4": "bs4", "python-docx": "docx", "python-pptx": "pptx",
    "pypdf": "pypdf", "pypdf2": "PyPDF2", "pyyaml": "yaml", "pillow": "PIL",
    "curl-cffi": "curl_cffi", "pyttsx3": "pyttsx3", "brotli": "brotli",
    "pytest": "pytest", "chardet": "chardet", "mcp": "mcp",
    "requests": "requests", "lxml": "lxml", "openpyxl": "openpyxl",
    "scrapling": "scrapling", "playwright": "playwright", "akshare": "akshare",
    "yfinance": "yfinance", "schedule": "schedule", "croniter": "croniter",
    "matplotlib": "matplotlib", "tushare": "tushare", "ddddocr": "ddddocr",
    "pytesseract": "pytesseract", "vosk": "vosk", "pyaudio": "pyaudio",
}

#: 已知的项目内模块（不作为第三方依赖统计）
INTERNAL_MODULES = {"scripts", "mcp_server", "clean", "runtests", "setup_env",
                    "run_sentiment", "run_voice", "run_knowledge", "tests",
                    "conftest", "_version", "generate_skill_doc"}

BINARY_EXTS = {".pyc", ".pyo", ".pyd", ".png", ".jpg", ".jpeg", ".gif", ".pdf",
               ".zip", ".docx", ".xlsx", ".pptx", ".exe", ".bin", ".onnx"}


# ─── 通用小工具 ────────────────────────────────────────────────

def _read(rel: str) -> str:
    return (SKILL_DIR / rel).read_text(encoding="utf-8")


def _load_module(name: str):
    """兼容两种导入形态：scripts/ 在 sys.path（MCP/CLI）或包模式（scripts.X）。"""
    try:
        return importlib.import_module(name)
    except ImportError:
        return importlib.import_module("scripts." + name)


def _load_clean():
    spec = importlib.util.spec_from_file_location("_cnfs_clean_audit", SKILL_DIR / "clean.py")
    if spec is None or spec.loader is None:
        raise ImportError("无法加载 clean.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _check(cid: str, ok: bool, detail: str, hint: str = "") -> dict:
    return {"id": cid, "ok": bool(ok), "detail": detail, "hint": hint if not ok else ""}


def _guard(cid: str, fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — 审计项失败不能拖垮整个报告
        return _check(cid, False, f"{type(exc).__name__}: {exc}",
                      "确认对应文件存在且可导入；必要时运行 python setup_env.py --check")


# ─── 1. 版本链 ────────────────────────────────────────────────

def _version_claims() -> dict:
    claims: dict[str, str] = {}
    meta = json.loads(_read("_meta.json"))
    claims["_meta.json"] = str(meta.get("version", ""))
    m = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)", _read("scripts/__init__.py"), re.M)
    claims["scripts/__init__.py"] = m.group(1) if m else ""
    m = re.search(r"^version:\s*(\S+)", _read("SKILL.md"), re.M)
    claims["SKILL.md:frontmatter"] = m.group(1) if m else ""
    skill_h1 = re.search(r"^#\s+cn-financial-scraper\s+v(\S+)", _read("SKILL.md"), re.M)
    claims["SKILL.md:H1"] = skill_h1.group(1) if skill_h1 else ""
    readme_h1 = re.search(r"^#\s+cn-financial-scraper\s+v(\S+)", _read("README.md"), re.M)
    claims["README.md:H1"] = readme_h1.group(1) if readme_h1 else ""
    first = _read("requirements.txt").splitlines()[0]
    m = re.search(r"v(\d+\.\d+\.\d+)", first)
    claims["requirements.txt"] = m.group(1) if m else ""
    dev = SKILL_DIR / "tests" / "_version.py"
    if dev.is_file():  # 交付包内不含 tests/，存在才查
        m = re.search(r"^CURRENT_VERSION\s*=\s*['\"]([^'\"]+)", dev.read_text(encoding="utf-8"), re.M)
        claims["tests/_version.py"] = m.group(1) if m else ""
    return claims


def _check_version() -> dict:
    claims = _version_claims()
    versions = set(claims.values())
    ok = len(versions) == 1 and "" not in versions and re.fullmatch(r"\d+\.\d+\.\d+", next(iter(versions))) is not None
    return _check("version_chain", ok,
                  "；".join(f"{k}={v or '缺失'}" for k, v in claims.items()),
                  "以 tests/_version.py 为唯一真值，逐处同步版本号")


# ─── 2. 文档数字反查 ──────────────────────────────────────────

def _actual_counts() -> dict:
    server = _read("mcp_server.py")
    rp = _load_module("mcp_resources_prompts")
    pr = _load_module("pipeline_runner")
    reg = _load_module("scrapable_registry").ScrapableRegistry()
    return {
        "tools": len(re.findall(r"^@server\.tool\(\)\s*$", server, re.M)),
        "resources": len(rp.RESOURCE_REGISTRY),
        "prompts": len(rp.PROMPT_REGISTRY),
        "intents": len(pr.INTENTS),
        "errors": len(pr.PIPELINE_ERRORS),
        "institutions": reg.total,
        "categories": len({i["type"] for i in reg.institutions}),
        "modules": len(list(SCRIPTS_DIR.glob("*.py"))),
    }


def _doc_lines() -> list:
    lines = []
    for rel in ("SKILL.md", "README.md"):
        for line in _read(rel).splitlines():
            if "→" not in line:  # 历史版本跃迁不拿当前真值去比
                lines.append((rel, line))
    return lines


def _check_doc_counts(actual: dict) -> dict:
    patterns = [
        (r"(\d{2,4})\s*(?:MCP\s*)?工具\s*[+/]\s*(\d{1,3})\s*Resource\s*[+/]\s*(\d{1,3})\s*Prompt",
         ("tools", "resources", "prompts")),
        (r"(\d+)\s*类意图", ("intents",)),
        (r"(\d+)\s*个错误码", ("errors",)),
        (r"(\d{3,5})\s*家[^\n]{0,12}?(\d{2,3})\s*大类", ("institutions", "categories")),
    ]
    bad, seen = [], 0
    for rel, line in _doc_lines():
        for pat, keys in patterns:
            for m in re.finditer(pat, line):
                seen += 1
                got = tuple(int(x) for x in m.groups())
                want = tuple(actual[k] for k in keys)
                if got != want:
                    bad.append(f"{rel}: {got} != {want}")
    return _check("doc_counts", bool(seen) and not bad,
                  f"核对 {seen} 处数字声明；真值 tools={actual['tools']} "
                  f"resources={actual['resources']} prompts={actual['prompts']} "
                  f"intents={actual['intents']} errors={actual['errors']} "
                  f"institutions={actual['institutions']} categories={actual['categories']}"
                  + (f"；不一致：{bad[:3]}" if bad else ""),
                  "按代码真值修正 SKILL.md / README.md 里的数字，勿改测试正则")


# ─── 3. 依赖声明 ──────────────────────────────────────────────

def _declared_imports() -> set:
    """有效行 + 注释行里写明的包名，都算"已声明"（可选依赖允许注释形式）。"""
    out: set[str] = set()
    for raw in _read("requirements.txt").splitlines():
        m = re.match(r"\s*#?\s*([A-Za-z][\w.-]*)\s*(?:[><=!~]|$)", raw)
        if not m:
            continue
        pkg = m.group(1).strip().lower()
        if pkg in {"", "cn", "python", "pip", "install", "mirror"} or pkg.startswith("http"):
            continue
        out.add(PKG_TO_IMPORT.get(pkg, pkg))
    return out


def _imported_third_party() -> set:
    std = set(getattr(sys, "stdlib_module_names", ()))
    local = {p.stem for p in SCRIPTS_DIR.glob("*.py")} | INTERNAL_MODULES
    found: set[str] = set()
    paths = list(SCRIPTS_DIR.glob("*.py")) + [SKILL_DIR / "mcp_server.py", SKILL_DIR / "runtests.py"]
    for path in paths:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    return {n for n in found - std - local if n and not n.startswith("_")}


def _check_dependencies() -> dict:
    declared, imported = _declared_imports(), _imported_third_party()
    missing = sorted(imported - declared)
    return _check("dependency_manifest", not missing,
                  f"源码第三方 import {len(imported)} 个 / requirements 声明 {len(declared)} 个"
                  + (f"；未声明：{missing}" if missing else "；无遗漏"),
                  "在 requirements.txt 补上缺失包（可选重依赖可用注释形式声明）")


# ─── 4~8. 发布与运行时安全 ────────────────────────────────────

def _check_delivery() -> dict:
    clean = _load_clean()
    report = clean.check(verbose=False)
    return _check("delivery_quota", report["ok"],
                  f"白名单 {report['files']}/{clean.FILE_LIMIT} 文件 / "
                  f"{report['bytes']}/{clean.SIZE_LIMIT} 字节；"
                  f"整目录 {report['source_files']} 文件"
                  + (f"；{report['problems']}" if report["problems"] else ""),
                  "运行 python clean.py --check 看明细；清理运行时产物后再发布")


def _check_stdio() -> dict:
    server = _read("mcp_server.py")
    has_global_swap = bool(re.search(r"sys\.stdout\s*=\s*sys\.stderr", server))
    uses_guard = "stdio_guard" in server and "quiet_call" in server
    return _check("stdio_purity", not has_global_swap and uses_guard,
                  f"全局 stdout 替换 {'仍存在' if has_global_swap else '已移除'}；"
                  f"静默护栏 {'已接线' if uses_guard else '未接线'}",
                  "改用 stdio_guard.quiet_call，避免并发工具把 JSON-RPC 帧导向 stderr")


def _check_residue() -> dict:
    junk = [str(p.relative_to(SKILL_DIR)) for p in SKILL_DIR.rglob("*")
            if p.is_file() and (p.suffix.lower() in BINARY_EXTS
                                or p.name in {"__pycache__", ".DS_Store", ".pytest_cache"})]
    login_dir = SKILL_DIR / "data" / "login_profiles"
    leaked = login_dir.is_dir() and any(login_dir.iterdir())
    return _check("no_residue", not junk and not leaked,
                  f"缓存/二进制残留 {len(junk)} 项；登录档案 {'非空' if leaked else '无'}"
                  + (f"：{junk[:3]}" if junk else ""),
                  "运行 python clean.py --full 清理（登录档案含真实 Cookie，绝不进包）")


def _check_runtime() -> dict:
    v = sys.version_info
    ok = v >= (3, 9)
    return _check("python_runtime", ok,
                  f"Python {v.major}.{v.minor}.{v.micro}（最低 3.9：clean.py 使用 Path.is_relative_to）",
                  "升级到 Python 3.9+ 再运行本技能")


def _check_evals() -> dict:
    evals = json.loads(_read("evals/evals.json"))["evals"]
    text = json.dumps(evals, ensure_ascii=False)
    needed = ("gather_info", "check_login_status", "verify_package", "analyze_records",
              "query_many", "quality", "capability_self_check")
    missing = [k for k in needed if k not in text]
    return _check("evals_coverage", len(evals) >= 14 and not missing,
                  f"{len(evals)} 条评测；覆盖缺口：{missing or '无'}",
                  "补全 evals/evals.json，让 v12 编排/登录/交付/分析链路都有可问的题")


def _check_targets_seed() -> dict:
    """目标库种子不能被当成"测试脏数据"清掉。

    `SentimentTargetLoader` 的 `sentiment_targets.json` 各类别 items 目前为空，
    `all_targets()` 实际依赖本文件里的自定义目标。v12.2 曾试着清空样例，
    结果 `crawl(dry_run=True)` 直接报「没有匹配的目标」，三个既有测试同时红。
    """
    data = json.loads(_read("data/sentiment_custom_targets.json"))
    count = sum(len(v) for v in data.values() if isinstance(v, list))
    return _check("targets_seed", count >= 1,
                  f"自定义目标种子 {count} 条（主库 items 为空，清空会让全网舆情无目标）",
                  "恢复 data/sentiment_custom_targets.json 的默认目标，或先给主库补齐 items")


# ─── 汇总 ────────────────────────────────────────────────────

def audit() -> dict:
    """运行全部审计项，返回结构化报告（只读、离线）。"""
    checks = [
        _guard("version_chain", _check_version),
        _guard("doc_counts", lambda: _check_doc_counts(_actual_counts())),
        _guard("dependency_manifest", _check_dependencies),
        _guard("delivery_quota", _check_delivery),
        _guard("stdio_purity", _check_stdio),
        _guard("no_residue", _check_residue),
        _guard("python_runtime", _check_runtime),
        _guard("evals_coverage", _check_evals),
        _guard("targets_seed", _check_targets_seed),
    ]
    failed = [c["id"] for c in checks if not c["ok"]]
    try:
        version = _version_claims()["_meta.json"]
    except Exception:  # noqa: BLE001
        version = "unknown"
    return {
        "ok": not failed,
        "version": version,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "checks": checks,
        "failed": failed,
        "next_step": ("全部通过，可直接发布/联网实跑" if not failed else
                      "按 failed 项的 hint 逐条修复后重跑 python scripts/runtime_audit.py"),
    }


def self_check() -> dict:
    """给调用方用的完整包装。"""
    report = audit()
    return {"ok": report["ok"], "version": report["version"],
            "checks": [{"id": c["id"], "ok": c["ok"]} for c in report["checks"]],
            "failed": report["failed"], "next_step": report["next_step"]}


#: MCP 子进程里只跑这五项：纯源码/JSON 反查，不触碰交付配额与缓存残留
#: （那些由 clean.py --check 负责；测试期间子进程可能临时产生 .pyc）。
QUICK_CHECKS = ("version_chain", "doc_counts", "dependency_manifest",
                "stdio_purity", "python_runtime")


def quick_check() -> dict:
    """MCP `capability_self_check` 使用：稳定、无文件系统副作用的子集。"""
    factory = {
        "version_chain": _check_version,
        "doc_counts": lambda: _check_doc_counts(_actual_counts()),
        "dependency_manifest": _check_dependencies,
        "stdio_purity": _check_stdio,
        "python_runtime": _check_runtime,
    }
    checks = [_guard(cid, factory[cid]) for cid in QUICK_CHECKS]
    failed = [c["id"] for c in checks if not c["ok"]]
    return {"ok": not failed, "mode": "quick", "failed": failed,
            "checks": [{"id": c["id"], "ok": c["ok"], "detail": c["detail"]}
                       for c in checks],
            "next_step": ("一致性检查通过；发布前再跑 python scripts/runtime_audit.py"
                          if not failed else
                          f"自审计未通过：{', '.join(failed)}；运行 python scripts/runtime_audit.py 看明细")}


def render_markdown(report: dict) -> str:
    lines = [f"# 运行时自审计 · cn-financial-scraper v{report['version']}",
             "",
             f"- 时间：{report['generated_at']}",
             f"- 结论：{'✅ 全部通过' if report['ok'] else '❌ 存在不合规项'}",
             f"- 失败项：{', '.join(report['failed']) or '无'}",
             "",
             "| 检查项 | 结果 | 明细 |",
             "|---|---|---|"]
    for c in report["checks"]:
        detail = c["detail"].replace("|", "\\|")
        lines.append(f"| `{c['id']}` | {'✅' if c['ok'] else '❌'} | {detail} |")
        if c["hint"]:
            lines.append(f"| ↳ 处置 | | {c['hint'].replace('|', '\\\\|')} |")
    lines += ["", f"> 下一步：{report['next_step']}"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="cn-financial-scraper 离线自审计")
    ap.add_argument("--json", action="store_true", help="输出 JSON 而非 Markdown")
    args = ap.parse_args(argv)
    report = audit()
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json
          else render_markdown(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn-financial-scraper 环境安装 / 自检脚本（v12.2.0）。

    python setup_env.py                 # 核心层：零 pip 依赖
    python setup_env.py --recommended  # + HTML 解析 / Word / Excel 导出
    python setup_env.py --full         # + requirements.txt 全部
    python setup_env.py --check        # 只自检，不安装、不改环境（CI / 换机器先用这个）

v12.2.0 变更：
  - 最低 Python 从 3.8 修正为 3.9（clean.py 使用 Path.is_relative_to，3.9+ 才有）；
  - 移除 pip 的 --trusted-host（不再为镜像关闭 HTTPS 证书校验）；
  - parse_known_args 改为 parse_args，拼错的参数不再被静默吞掉；
  - 模块自检从 39 个补齐到 v7.3~v12.2 全部核心模块，并自动提示"未纳入清单"的新模块；
  - 版本号从 _meta.json 读取，不再写死在打印语句里。

【环境强制】运行时禁止生成 .pyc，避免污染仓库。
"""

import sys
sys.dont_write_bytecode = True

import os
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

import argparse
import json
import subprocess
from pathlib import Path

PROJECT_DIR = Path(__file__).parent.resolve()
REQUIREMENTS = PROJECT_DIR / "requirements.txt"
SCRIPTS_DIR = PROJECT_DIR / "scripts"
MIN_PYTHON = (3, 9)


def version() -> str:
    try:
        return str(json.loads((PROJECT_DIR / "_meta.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "unknown"


def print_header(text: str):
    print(f"\n{'=' * 60}")
    print(f"  {text}")
    print(f"{'=' * 60}")


def print_step(text: str):
    print(f"\n>>> {text}")


def print_ok(text: str):
    print(f"  ✅ {text}")


def print_warn(text: str):
    print(f"  ⚠️  {text}")


def print_fail(text: str):
    print(f"  ❌ {text}")


# ─── 1. Python 版本检查 ────────────────────────────────────────────────────

def check_python_version() -> bool:
    print_step("检查 Python 版本")
    v = sys.version_info
    print(f"  当前: Python {v.major}.{v.minor}.{v.micro}")
    need = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}+"
    if (v.major, v.minor) < MIN_PYTHON:
        print_fail(f"需要 Python {need}，当前为 {v.major}.{v.minor}")
        return False
    print_ok(f"Python {v.major}.{v.minor} 满足要求（{need}）")
    return True


# ─── 2. 安装依赖 ────────────────────────────────────────────────────────────

TIER_PACKAGES = {
    "core": [],  # 纯标准库，无需 pip 安装
    "recommended": ["beautifulsoup4", "lxml", "python-docx", "openpyxl"],
    "full": None,  # None = 安装 requirements.txt 全部
}

MIRRORS = [
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
]


def install_dependencies(tier: str = "core") -> bool:
    if tier == "core":
        print_step("核心模式 - 零外部依赖")
        print("  cn-financial-scraper 的核心舆情功能使用 Python 标准库")
        print("  无需安装任何 pip 包，可直接使用:")
        print("    python run_sentiment.py")
        print()
        print("  如需增强功能:")
        print("    python setup_env.py --recommended   (HTML解析 + Word/Excel导出)")
        print("    python setup_env.py --full          (全部功能)")
        return True

    if not REQUIREMENTS.exists():
        print_fail(f"未找到 {REQUIREMENTS}")
        return False

    packages = TIER_PACKAGES["recommended"] if tier == "recommended" else None
    print_step("推荐模式 - 安装核心增强包" if packages else "全功能模式 - 安装全部依赖")
    cmd = ([sys.executable, "-m", "pip", "install"] + packages) if packages else \
          [sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)]

    for mirror in MIRRORS:
        # 不再使用 --trusted-host：镜像均为 HTTPS，关闭证书校验会削弱安装链路
        full_cmd = cmd + ["-i", mirror, "--timeout", "30", "--retries", "2"]
        print(f"  执行: pip install {' '.join(packages) if packages else 'requirements.txt'}"
              f" (-i {mirror})")
        try:
            result = subprocess.run(full_cmd, capture_output=True, text=True, timeout=240)
            if result.returncode == 0:
                print_ok(f"依赖安装成功 (镜像: {mirror})")
                return True
            tail = (result.stderr or result.stdout or "").strip()[-400:]
            print_warn(f"镜像 {mirror} 安装失败：{tail or '无错误输出'}，尝试下一个...")
        except subprocess.TimeoutExpired:
            print_warn(f"镜像 {mirror} 超时（240s）")
        except OSError as exc:
            print_warn(f"镜像 {mirror} 异常: {exc}")
    print_fail("所有镜像安装失败；可改用官方源 pip install -r requirements.txt")
    return False


# ─── 3. 模块导入验证 ─────────────────────────────────────────────────────────

CORE_MODULES = [
    # 基础设施 / 核心爬虫
    ("http_utils", "HTTP 基础设施"), ("scraper", "页面爬取器"),
    ("web_parser", "网页解析器"), ("institution_scraper", "机构爬虫"),
    ("scrapable_registry", "机构注册表"), ("news_scraper", "新闻爬虫"),
    ("announcement_scraper", "公告爬虫"), ("research_report_scraper", "券商研报"),
    ("comprehensive_report_scraper", "综合报告"), ("document_parser", "文档解析"),
    ("document_analyzer", "文档分析"), ("report_exporter", "报告导出"),
    ("batch_institution_crawler", "批量爬虫"), ("sina_scraper", "新浪财经"),
    ("cls_scraper", "财联社"), ("jisilu_scraper", "集思录"),
    ("exchange_scraper", "交易所"), ("report_stdlib_fallbacks", "标准库文档生成"),
    # v4.x 报告 / 舆情 / 搜索
    ("enhanced_parser", "增强文件解析"), ("content_compressor", "内容智能压缩"),
    ("crawl_scheduler", "定时爬取调度"), ("crawl_packager", "批量打包与交付"),
    ("report_templates", "报告模板库"), ("financial_writer", "金融写作引擎"),
    ("research_report_generator", "研究报告生成"),
    ("overseas_scraper", "海外金融机构爬取"), ("translate_utils", "金融术语翻译"),
    ("browser_scraper", "浏览器自动化爬虫"),
    ("sentiment_crawler", "全网舆情爬虫"), ("sentiment_exporter", "舆情导出器"),
    ("sentiment_chat", "对话式NLU入口"), ("sentiment_keywords", "舆情关键词库"),
    ("eastmoney_scraper", "东方财富数据爬虫"), ("cninfo_scraper", "巨潮资讯公告爬虫"),
    ("regulatory_scraper", "金融监管机构爬虫"), ("fullpage_archiver", "全页内容归档器"),
    ("search_engine", "多搜索引擎聚合"), ("crawl_backtester", "数据回测工具"),
    ("market_data_scraper", "市场数据爬虫"),
    # v7.3 ~ v8 智能爬取 / 识别 / 汇总 / 语音 / 反爬
    ("crawl_enhancer", "智能多级爬取"), ("web_recognizer", "网页内容识别"),
    ("data_aggregator", "数据分析汇总"), ("voice_interface", "语音交互"),
    ("knowledge_sync", "知识库同步"), ("anti_block_enhanced", "反爬深度增强"),
    ("analysis_enhanced", "数据分析增强"),
    # v9 ~ v10 数据桥接 / 调度 / 网页操作 / MCP 扩展
    ("financial_data_mcp", "多源金融数据桥接"), ("crawler_dispatcher", "爬取调度器"),
    ("web_operations_enhanced", "网页操作增强"), ("mcp_data_expansion", "MCP 数据源扩充"),
    ("mcp_resources_prompts", "Resource/Prompt 注册"), ("crawl_performance", "爬取性能"),
    # v11 ~ v12.2 实时 / 指标 / 融合 / 编排 / 交付 / 登录 / 护栏
    ("realtime_data_hub", "实时数据中枢"), ("indicator_engine", "技术指标引擎"),
    ("evidence_fusion", "多源证据融合"), ("pipeline_runner", "信息获取编排"),
    ("login_session", "登录态档案"), ("analysis_engine", "统计严谨性分析"),
    ("stdio_guard", "stdio 静默护栏"), ("runtime_audit", "离线运行时自审计"),
]

OPTIONAL_PACKAGES = [
    ("scrapling", "动态 JS 渲染"), ("playwright", "浏览器自动化"),
    ("mcp", "MCP Server"), ("akshare", "结构化市场数据"),
    ("yaml", "frontmatter 解析 / 发布闸测试"), ("pytest", "测试运行器"),
]


def check_core_modules() -> bool:
    print_step("验证核心模块导入")
    sys.path.insert(0, str(SCRIPTS_DIR))
    all_ok = True
    for mod, desc in CORE_MODULES:
        try:
            __import__(mod)
            print_ok(f"{desc} ({mod})")
        except SyntaxError as exc:
            print_fail(f"{desc}: SyntaxError {exc}")
            all_ok = False
        except ImportError as exc:
            print_warn(f"{desc}: ImportError - {exc}")
        except Exception as exc:
            print_warn(f"{desc}: {type(exc).__name__} - {exc}")
    # 自动发现：以后新增模块没补清单时给提示，而不是悄悄漏检
    known = {m for m, _ in CORE_MODULES} | {"__init__"}
    unlisted = sorted({p.stem for p in SCRIPTS_DIR.glob("*.py")} - known)
    if unlisted:
        print_warn(f"{len(unlisted)} 个模块未纳入导入自检清单（不影响运行）："
                   f"{', '.join(unlisted[:10])}{' …' if len(unlisted) > 10 else ''}")
    else:
        print_ok(f"{len(CORE_MODULES)} 个核心模块全部在自检清单内")
    return all_ok


def check_optional():
    print_step("可选增强功能")
    for pkg, desc in OPTIONAL_PACKAGES:
        try:
            __import__(pkg.split(".")[0])
            print_ok(f"{pkg} 已安装（{desc}可用）")
        except ImportError:
            print_warn(f"{pkg} 未安装（{desc}不可用，不影响核心功能）")


# ─── 主函数 ────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description="cn-financial-scraper 环境安装 / 自检")
    ap.add_argument("--recommended", action="store_true", help="安装推荐包 (HTML解析+导出)")
    ap.add_argument("--full", action="store_true", help="安装全部依赖")
    ap.add_argument("--check", action="store_true", help="只自检不安装（CI 友好）")
    args = ap.parse_args()

    tier = "full" if args.full else ("recommended" if args.recommended else "core")
    tier_label = {"core": "核心（零依赖）", "recommended": "推荐", "full": "全功能"}[tier]
    mode = "自检" if args.check else "安装"

    print_header(f"cn-financial-scraper 环境向导 v{version()} - {tier_label} / {mode}")
    print(f"\n  版本: {version()}")
    print(f"  模式: {tier_label}{'（--check：不安装任何包）' if args.check else ''}")
    print(f"  目录: {PROJECT_DIR}")

    results = {"Python 版本": check_python_version(),
               "核心模块": check_core_modules()}
    if not args.check:
        results["依赖安装"] = install_dependencies(tier)
    check_optional()

    print_header("验证结果汇总")
    for name, ok in results.items():
        print(f"  {'✅' if ok else '❌'} {name}: {'通过' if ok else '失败'}")

    all_ok = all(results.values())
    print("\n" + "=" * 60)
    if all_ok:
        print("  🎉 所有检查通过！skill 已就绪。")
        print("\n  快速开始:")
        print('    python -c "from scripts import search_institution; print(search_institution(\'华夏基金\'))"')
        print("    python scripts/runtime_audit.py   # 发布前离线自审计")
        print("\n  MCP Server 模式:")
        print("    python mcp_server.py")
    else:
        print("  ⚠️  部分检查失败，请检查上述错误。")
    print("=" * 60)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

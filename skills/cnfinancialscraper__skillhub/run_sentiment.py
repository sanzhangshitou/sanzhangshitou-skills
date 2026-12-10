# -*- coding: utf-8 -*-
"""cn-financial-scraper 一键舆情爬取入口（v12.2.0）。

    python run_sentiment.py                              # 交互式对话
    python run_sentiment.py "贵州茅台最近7天的舆情"        # 命令行
    python run_sentiment.py "XX最近3天负面新闻" --export excel

v12.2.0 变更：改用 argparse 解析参数（旧版用 text.replace("--export","")，
会把用户句子里碰巧出现的字符串也吃掉）；修复环境自检里过时的 Python 3.8 声明；
安装引导从 os.system 拼接命令改为 subprocess 列表形式；非交互 stdin 不再阻塞。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.dont_write_bytecode = True
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def version() -> str:
    try:
        return str(json.loads((SKILL_DIR / "_meta.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "unknown"


def check_env() -> bool:
    issues = []
    if (sys.version_info.major, sys.version_info.minor) < (3, 9):
        issues.append(f"Python 版本过低: {sys.version}，需要 3.9+")
    missing = []
    for mod, desc in [
        ("http_utils", "HTTP 基础"),
        ("scraper", "基础爬虫"),
        ("sentiment_crawler", "舆情爬虫引擎"),
        ("sentiment_chat", "对话入口"),
    ]:
        try:
            __import__(mod)
        except ImportError:
            missing.append(desc)
    if missing:
        issues.append(f"缺少核心模块: {', '.join(missing)}")
        issues.append("请先运行: python setup_env.py")
    if issues:
        print("=" * 50)
        print(" 环境检测发现问题:")
        for item in issues:
            print(f"   {item}")
        print("=" * 50)
        return False
    return True


def show_banner() -> None:
    print()
    print(f"  cn-financial-scraper 中国金融舆情爬虫 v{version()}")
    print("  " + "-" * 46)
    print()


def run_interactive() -> None:
    show_banner()
    print("请输入你想爬取的内容，例如：")
    print('  "贵州茅台最近7天的舆情"')
    print('  "工银瑞信基金最近3天的负面新闻"')
    print('  "哪些媒体可用？"')
    print('  "帮助" 查看完整指南')
    print('  输入 quit 退出')
    print()

    from sentiment_chat import chat_handle

    while True:
        try:
            user_input = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break
        if not user_input:
            continue
        if user_input.lower() in ("quit", "exit", "q", "退出"):
            print("再见！")
            break
        print()
        result = chat_handle(user_input)
        print(result.get("reply", "无法处理该请求"))
        print()


def offer_setup() -> None:
    """环境有问题时提示安装；非交互 stdin 直接返回，不阻塞自动化任务。"""
    if not sys.stdin.isatty():
        print("非交互环境：请手动运行 python setup_env.py 后重试。", file=sys.stderr)
        return
    try:
        ans = input("是否现在运行 setup_env.py 安装依赖? (y/n): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return
    if ans not in ("y", "yes"):
        return
    setup_path = SKILL_DIR / "setup_env.py"
    if not setup_path.is_file():
        print("未找到 setup_env.py")
        return
    subprocess.run([sys.executable, str(setup_path)], check=False)
    print("\n安装完成，请重新运行本脚本。")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="cn-financial-scraper 对话式舆情爬取")
    ap.add_argument("text", nargs="*", help="一句自然语言问法；不填则进入交互模式")
    ap.add_argument("--export", nargs="?", const="all", default="", metavar="FORMAT",
                    help="导出舆情快照：all/excel/word/csv/json（省略格式默认 all）")
    args = ap.parse_args(argv)

    if not check_env():
        offer_setup()
        return 1

    from sentiment_chat import chat_handle

    if args.text:
        text = " ".join(args.text)
        show_banner()
        print(f"正在处理: {text}")
        print()
        result = chat_handle(text)
        print(result.get("reply", "无法处理该请求"))
        if args.export and result.get("output"):
            from sentiment_exporter import export as export_sentiment
            export_sentiment(result["output"], fmt=args.export)
        return 0

    run_interactive()
    return 0


if __name__ == "__main__":
    sys.exit(main())

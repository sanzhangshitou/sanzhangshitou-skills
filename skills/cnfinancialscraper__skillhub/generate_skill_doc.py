#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn-financial-scraper 技能说明文档生成器（v12.2.0，纯标准库手写 OOXML）。

    python generate_skill_doc.py                      # 生成到桌面（或用户主目录）
    python generate_skill_doc.py --out D:\\docs\\x.docx
    python generate_skill_doc.py --print-stats       # 只看统计，不落盘

v12.2.0 重写说明：旧版把 DATA_DIR 写成 ``SCRIPT_DIR.parent / "data"``（指向了
技能目录**外面**，导致机构统计恒为 0），并把版本 2.6.0 / 17 个工具 / 20 个模块 /
"项目无任何测试" 等早已失效的内容写进文档。现在所有数字都从代码与数据文件
现场反查，文档随版本自动更新；输出目录可指定，父目录自动创建。
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True  # 不在技能目录留下 __pycache__（发布闸会判残留）

import argparse
import ast
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

SKILL_DIR = Path(__file__).resolve().parent
DATA_DIR = SKILL_DIR / "data"
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR))

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
WORD_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault><w:rPr><w:rFonts w:ascii="Microsoft YaHei" w:eastAsia="Microsoft YaHei" w:hAnsi="Microsoft YaHei"/><w:sz w:val="21"/></w:rPr></w:rPrDefault>
    <w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="259" w:lineRule="auto"/></w:pPr></w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:styleId="Heading1" w:default="0">
    <w:name w:val="heading 1"/><w:pPr><w:spacing w:before="360" w:after="120"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="36"/><w:color w:val="1F4E79"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2" w:default="0">
    <w:name w:val="heading 2"/><w:pPr><w:spacing w:before="240" w:after="80"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="28"/><w:color w:val="2E75B6"/></w:rPr>
  </w:style>
</w:styles>"""


def p(text, style="Normal"):
    return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:rPr>'
            f'<w:rFonts w:ascii="Microsoft YaHei" w:eastAsia="Microsoft YaHei"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(str(text))}</w:t></w:r></w:p>')


def tr(cells, bold=False):
    b = '<w:b/>' if bold else ''
    cx = ''.join(
        f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr><w:p><w:r><w:rPr>{b}'
        f'<w:rFonts w:ascii="Microsoft YaHei" w:eastAsia="Microsoft YaHei"/></w:rPr>'
        f'<w:t xml:space="preserve">{escape(str(cell))}</w:t></w:r></w:p></w:tc>'
        for cell in cells
    )
    return f'<w:tr>{cx}</w:tr>'


def table(headers, rows):
    out = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/>'
           '<w:tblW w:w="5000" w:type="pct"/></w:tblPr>', tr(headers, bold=True)]
    out.extend(tr(row) for row in rows)
    out.append('</w:tbl>')
    return ''.join(out)


# ─── 现场反查真值 ───────────────────────────────────────────────

def _version() -> str:
    try:
        return str(json.loads((SKILL_DIR / "_meta.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return "unknown"


def _tool_rows() -> list:
    src = (SKILL_DIR / "mcp_server.py").read_text(encoding="utf-8")
    rows = []
    for m in re.finditer(r"^@server\.tool\(\)\s*$", src, re.M):
        tail = src[m.end():m.end() + 1200]
        dm = re.search(r"(?:async\s+)?def\s+(\w+)\(", tail)
        if not dm:
            continue
        qm = re.search(r'"""(.+?)"""', tail[dm.end():], re.S)
        doc = qm.group(1).strip().splitlines()[0][:90] if qm else ""
        rows.append((dm.group(1), _tool_category(dm.group(1)), doc))
    return rows


def _tool_category(name: str) -> str:
    rules = [
        (("list_info_intents", "gather_info", "render_info_receipt", "capability_self_check"), "编排与自检"),
        (("package_", "verify_package", "extract_package", "list_package", "retry_failed"), "交付与下载"),
        (("login", "wait_for_login", "storage_state", "cookie"), "登录态"),
        (("rt_", "indicator_", "series_", "fuse_", "conflict_", "news_deep", "peer_"), "实时·指标·证据"),
        (("query_financial", "analyze_dataset", "get_financial", "get_structured"), "数据查询与分析"),
        (("crawl_", "scrape_", "browser_", "smart_", "batch_", "discover_", "async_", "play_"), "爬取与浏览器"),
        (("search_", "download_", "get_company", "query_broker", "export_", "parse_", "analyze_document",
          "organize_", "compare_", "generate_", "quick_", "compress_", "aggregate_", "recognize_"), "文档·报告·搜索"),
        (("schedule_", "list_scheduled", "cancel_scheduled"), "调度"),
    ]
    for prefixes, label in rules:
        if name.startswith(prefixes):
            return label
    return "机构与其他"


def _module_rows() -> list:
    rows = []
    for path in sorted(SCRIPTS_DIR.glob("*.py")):
        try:
            doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8", errors="replace"))) or ""
        except (SyntaxError, OSError):
            doc = ""
        first = next((l.strip() for l in doc.splitlines() if l.strip()), "")
        rows.append((path.name, first[:90]))
    return rows


def _institution_rows() -> tuple:
    rows, total = [], 0
    for path in sorted(DATA_DIR.glob("*_list.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows.append((path.stem, "读取失败", ""))
            continue
        insts = data.get("institutions", [])
        rows.append((data.get("type_name", data.get("type", path.stem)), len(insts),
                     str(data.get("data_source", ""))[:26]))
        total += len(insts)
    return rows, total


def collect_stats() -> dict:
    inst_rows, inst_total = _institution_rows()
    return {
        "version": _version(),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "tools": _tool_rows(),
        "modules": _module_rows(),
        "institutions": inst_rows,
        "institution_total": inst_total,
        "evals": len(json.loads((SKILL_DIR / "evals" / "evals.json").read_text(encoding="utf-8"))["evals"]),
        "tests": len(list((SKILL_DIR / "tests").glob("test_*.py"))) if (SKILL_DIR / "tests").is_dir() else 0,
        "requirements": len([l for l in (SKILL_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
                             if l.strip() and not l.lstrip().startswith("#")
                             and re.match(r"\s*[A-Za-z]", l)]),
    }


# ─── 文档正文 ───────────────────────────────────────────────────

def build_document(stats: dict | None = None) -> str:
    s = stats or collect_stats()
    body = [
        p("cn-financial-scraper", "Heading1"),
        p("中国大陆金融数据爬取与分析综合工具 — 技能说明文档", "Heading2"),
        p(f"生成时间: {s['generated_at']}  |  版本: v{s['version']}  |  所有数字均由代码现场反查生成"),
        p("─" * 60),
        p("一、技能概览", "Heading1"),
        p("覆盖全量金融机构名单、全网舆情、A股报告/公告/研报、多源行情统一查询、"
          "实时数据中枢、技术指标与证据融合，以及 v12 的信息获取一键编排、"
          "可自证交付包与登录态接管。"),
        p(f"📊 机构名单：{s['institution_total']} 家 / {len(s['institutions'])} 大类"
          f"（data/*_list.json 逐文件现场相加）"),
        p("口径说明：分类名单相加含跨类重复；对外宣称的机构家数以统一注册表去重后的 "
          "ScrapableRegistry().total 为准，文档数字由 runtime_audit 反查。"),
        p(f"🔧 MCP 工具：{len(s['tools'])} 个（mcp_server.py 现场抽取）"),
        p(f"📁 Python 模块：{len(s['modules'])} 个（scripts/ 现场统计）"),
        p(f"🧪 评测用例：{s['evals']} 条；开发副本测试文件：{s['tests']} 个（不进上传包）"),
        p(f"📦 requirements.txt 有效依赖：{s['requirements']} 个"),
        p("二、能力边界与诚实性保证", "Heading1"),
        p("• 反爬占位条目一律剔除并记账，全空报 E_SOURCE_EMPTY，不把假数据判成 B 级成功。"),
        p("• 样本 <10 条时禁止比例/排名结论；趋势与占比给置信区间与检验口径。"),
        p("• 登录探测证据不足返回 unknown + HTTP 诊断，不硬猜『已登录』；Cookie 值永不回显。"),
        p("• 不支持：托管账号密码、破解验证码、付费墙正文、实时 WebSocket 推送、"
          "违反站点条款的批量抓取。"),
        p("三、全量金融机构名单", "Heading1"),
        p(f"统一注册表：data/institution_registry.json；分类名单 {len(s['institutions'])} 个 JSON。"),
        table(["序号", "机构类别", "数量", "数据来源"],
              [(i, name, cnt, src) for i, (name, cnt, src) in enumerate(s["institutions"], 1)]),
        p(f"合计：{s['institution_total']} 家。"),
        p(f"四、MCP 工具清单（{len(s['tools'])} 个）", "Heading1"),
        p("工具名、分类与首行说明由 mcp_server.py 装饰器现场抽取；完整参数见 SKILL.md / README.md。"),
        table(["#", "工具名称", "分类", "说明"],
              [(i, name, cat, doc) for i, (name, cat, doc) in enumerate(s["tools"], 1)]),
        p(f"五、核心模块架构（{len(s['modules'])} 个）", "Heading1"),
        table(["模块文件", "职责（模块 docstring 首行）"], s["modules"]),
        p("六、数据来源与降级架构", "Heading1"),
        p("• 商业财经媒体 + RSS + 搜索引擎 + akshare 兜底；60+ 媒体源清单见 data/sentiment_sources.json。"),
        p("• 六级降级链：Scrapling → Playwright → HTTP，域级限速 + 熔断 + 重试 + 缓存。"),
        p("• 多源行情：akshare → 东方财富 API → 新浪 → yfinance → RSS → 搜索，逐源 attempts 可追溯。"),
        p("• 实时行情强制绕缓存；停牌不是缺失；陈旧数据带 stale=True，不冒充新数据。"),
        p("七、v12 三条主线", "Heading1"),
        p("• 编排：gather_info() 一次跑完 路由→抓取→去占位→质量分→能力边界→回执→交付包。"),
        p("• 交付：manifest.json 逐文件 sha256，verify/list/extract/retry 全链路可自证，解包防 zip-slip。"),
        p("• 登录：用户自备 Cookie 或扫码接管，健康度四档，档案落盘收紧权限，交付前由 clean.py 删除。"),
        p("八、测试与发布闸门", "Heading1"),
        p("• python runtests.py：全部离线测试（开发副本才带 tests/）。"),
        p("• python clean.py：默认只读体检；--check 判定配额；--full 才真删；--zip 打包到目录外并回验。"),
        p("• python scripts/runtime_audit.py：版本链 / 文档数字 / 依赖声明 / 交付配额 / 残留 / 护栏自检。"),
        p("• python mcp_server.py 的 capability_self_check：装完技能先跑，含一致性快检。"),
        p("九、文档导航", "Heading1"),
        p("SKILL.md（触发词与场景入口）· README.md（完整功能与变更日志）· "
          "TROUBLESHOOTING.md（排错）· SECURITY.md（安全边界）"),
        p("─" * 60),
        p(f"自动生成于 {s['generated_at']} · cn-financial-scraper v{s['version']} · 实际功能以代码为准"),
    ]
    return ''.join(body)


def default_output() -> Path:
    """桌面不存在（OneDrive 重定向 / 服务器环境）时退回用户主目录。"""
    desktop = Path.home() / "Desktop"
    base = desktop if desktop.is_dir() else Path.home()
    return base / f"cn-financial-scraper_v{_version()}_技能说明文档.docx"


def generate(out: str | Path | None = None) -> Path:
    target = Path(out) if out else default_output()
    if target.is_dir() or str(target).endswith(("/", "\\")):
        target = target / f"cn-financial-scraper_v{_version()}_技能说明文档.docx"
    target.parent.mkdir(parents=True, exist_ok=True)
    doc_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<w:body>
{build_document()}
<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720"/></w:sectPr>
</w:body>
</w:document>'''
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as docx:
        docx.writestr('[Content_Types].xml', CONTENT_TYPES)
        docx.writestr('_rels/.rels', RELS)
        docx.writestr('word/_rels/document.xml.rels', WORD_RELS)
        docx.writestr('word/document.xml', doc_xml.encode('utf-8'))
        docx.writestr('word/styles.xml', STYLES)
    print(f"✅ 文档已生成：{target}（{target.stat().st_size:,} 字节）")
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成 cn-financial-scraper 技能说明文档")
    ap.add_argument("--out", default="", help="输出 .docx 路径或目录（默认桌面/用户主目录）")
    ap.add_argument("--print-stats", action="store_true", help="只打印现场统计，不生成文件")
    args = ap.parse_args(argv)
    try:
        s = collect_stats()
        if args.print_stats:
            print(json.dumps({k: (len(v) if isinstance(v, list) else v)
                              for k, v in s.items()}, ensure_ascii=False, indent=2))
            return 0
        generate(args.out or None)
        return 0
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"❌ 生成失败：{exc}", file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

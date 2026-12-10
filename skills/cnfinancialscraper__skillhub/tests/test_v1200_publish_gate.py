# -*- coding: utf-8 -*-
"""发布闸：模拟技能市场的解析方式 + 文档数字反查。

为什么需要这一层：市场侧把技能标成「信息不全 · SKILL.md 正文缺失或无法解析」，
本地却一切都是绿的——因为原有测试只按自己的正则读 frontmatter，
从不按"第三方解析器会怎么读"来验，也不校验文档里写死的数字。
本文件把两件事钉住：
  1. 解析形状：naive `split('---')` 能拿到 frontmatter 与完整正文、无 BOM/CRLF、
     体积在常见解析器可接受范围内、name/description 符合规范字段约束。
  2. 数字诚实：SKILL/README 里"MCP N 工具 / X Resource / Y Prompt / Z 类意图 /
     错误码 / 机构家数"必须与代码与数据文件里的真实数量一致，写错就红。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

yaml = pytest.importorskip("yaml", reason="解析 frontmatter 需要 pyyaml")

from _version import CURRENT_VERSION, TAG  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
SKILL_MD = SKILL_DIR / "SKILL.md"
README_MD = SKILL_DIR / "README.md"
MCP_SERVER = SKILL_DIR / "mcp_server.py"

#: 市场侧解析器普遍偏保守；frontmatter 控制在这个量级内（v11 曾达 12 KB 被判定"正文无法解析"）
FM_BYTE_CAP = 6144
#: 规范字段 description 上限（字符）
DESCRIPTION_CHAR_CAP = 1024


def _raw_bytes() -> bytes:
    return SKILL_MD.read_bytes()


def _split_naive(text: str):
    """复刻最常见的实现：`_, frontmatter, body = content.split('---', 2)`。"""
    parts = text.split("---", 2)
    return (parts[1] if len(parts) > 2 else None,
            parts[2] if len(parts) > 2 else None)


def _frontmatter_dict():
    text = SKILL_MD.read_text(encoding="utf-8")
    head = text.splitlines()[0].strip()
    assert head == "---", f"SKILL.md 首行不是 ---（实为 {head!r}）"
    fm_raw, body = _split_naive(text)
    assert fm_raw is not None, "naive split 拿不到 frontmatter：分隔符数量异常"
    return yaml.safe_load(fm_raw), body


# ════════════════ 1. 解析形状 ════════════════

def test_no_bom_and_no_crlf():
    raw = _raw_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "SKILL.md 带 BOM，解析器首行会认不出 ---"
    assert b"\r\n" not in raw, "SKILL.md 是 CRLF 换行，部分解析器按 ^---$ 切分会失败"
    assert raw.endswith(b"\n"), "SKILL.md 缺少结尾换行（内容被截断的典型来源）"


def test_frontmatter_delimiters_are_clean():
    """正文里可以有多条 `---` 分隔线，但 frontmatter 内部一条都不能有。"""
    text = SKILL_MD.read_text(encoding="utf-8")
    lines = text.splitlines()
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    inside = [i + 1 for i, l in enumerate(lines[1:end], start=1) if "---" in l]
    assert not inside, f"frontmatter 内部出现 ---（行 {inside}）会让 split 提前截断"
    assert lines[end] == "---", "frontmatter 结束分隔符必须是裸 ---"


def test_frontmatter_parses_as_yaml():
    fm, body = _frontmatter_dict()
    assert isinstance(fm, dict) and fm, "frontmatter 解析结果不是映射"
    assert body and body.strip(), "frontmatter 之后没有正文"
    for key in ("name", "description", "description_zh", "auto_trigger"):
        assert fm.get(key), f"frontmatter 缺少 {key}"


def test_frontmatter_size_within_cap():
    fm, _ = _frontmatter_dict()
    text = SKILL_MD.read_text(encoding="utf-8")
    end = next(i for i, l in enumerate(text.splitlines())
               if i > 0 and l.strip() == "---")
    size = len("\n".join(text.splitlines()[1:end]).encode("utf-8"))
    assert size <= FM_BYTE_CAP, (
        f"frontmatter {size} B > {FM_BYTE_CAP} B：市场侧可能判定正文无法解析或截断，"
        "把说明性长文挪到正文/README，keywords 只留高价值触发词"
    )


def test_name_field_matches_spec():
    fm, _ = _frontmatter_dict()
    name = str(fm["name"])
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name), f"name 不符合规范：{name!r}"


def test_description_field_matches_spec():
    fm, _ = _frontmatter_dict()
    desc = str(fm["description"])
    assert 80 <= len(desc) <= DESCRIPTION_CHAR_CAP, (
        f"description {len(desc)} 字符，应落在 80..{DESCRIPTION_CHAR_CAP}"
    )
    assert "<" not in desc and ">" not in desc, "description 不允许出现尖括号"
    assert "v12" in desc, "description 应带当前版本标记"


def test_body_starts_with_h1_and_has_key_sections():
    fm, body = _frontmatter_dict()
    first = next((l for l in body.splitlines() if l.strip()), "")
    assert first.startswith("# "), f"正文首行不是 H1：{first!r}"
    assert TAG in first, f"正文 H1 应含 {TAG}"
    for anchor in ("先试哪个", "场景速查", "常见问题", "FAQ"):
        assert anchor in body, f"正文缺少「{anchor}」段（评测要求说清入口与做不了的边界）"


def test_body_mentions_limits_honestly():
    """评测扣分点之一：没说清哪些场景做不了。正文必须存在明确的"做不了"表述。"""
    _, body = _frontmatter_dict()
    assert "做不了" in body or "不支持" in body, "正文没有写清做不了/不支持的场景"


# ════════════════ 2. 文档数字反查 ════════════════

def _actual_counts():
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    import pipeline_runner as pr
    from scripts.mcp_resources_prompts import PROMPT_REGISTRY, RESOURCE_REGISTRY
    from scripts.scrapable_registry import ScrapableRegistry
    tools = len(re.findall(r"^@server\.tool\(\)\s*$",
                           MCP_SERVER.read_text(encoding="utf-8"), re.MULTILINE))
    reg = ScrapableRegistry()
    return {
        "tools": tools,
        "resources": len(RESOURCE_REGISTRY),
        "prompts": len(PROMPT_REGISTRY),
        "intents": len(pr.INTENTS),
        "errors": len(pr.PIPELINE_ERRORS),
        "institutions": reg.total,
        "categories": len({i["type"] for i in reg.institutions}),
    }


@pytest.fixture(scope="module")
def actual():
    return _actual_counts()


def _claims(pattern: str, cap: int = 1):
    """从两份文档里抓所有匹配；返回 (文件名, 捕获组) 列表。找不到即视为闸门失效。

    跳过带 `→` 的行：变更日志里"2270 → 2301 家"这类是历史跃迁记录，
    拿当前真值去对它们会天天红。
    """
    out = []
    for path in (SKILL_MD, README_MD):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "→" in line:
                continue
            for m in re.finditer(pattern, line):
                out.append((path.name, m.groups()))
    assert out, f"文档里找不到 {pattern!r} —— 数字闸门失去锚点，请同步改正则"
    return out


def test_mcp_tool_counts_match_code(actual):
    pat = r"(\d{2,4})\s*(?:MCP\s*)?工具\s*[+/]\s*(\d{1,3})\s*Resource\s*[+/]\s*(\d{1,3})\s*Prompt"
    for where, (t, r, p) in _claims(pat):
        assert (int(t), int(r), int(p)) == (actual["tools"], actual["resources"], actual["prompts"]), (
            f"{where} 声明 {t} 工具/{r} Resource/{p} Prompt，"
            f"实际 {actual['tools']}/{actual['resources']}/{actual['prompts']}"
        )


def test_intent_and_error_code_counts_match_code(actual):
    for where, (n,) in _claims(r"(\d+)\s*类意图"):
        assert int(n) == actual["intents"], f"{where} 写 {n} 类意图，实际 {actual['intents']}"
    for where, (n,) in _claims(r"(\d+)\s*个错误码"):
        assert int(n) == actual["errors"], f"{where} 写 {n} 个错误码，实际 {actual['errors']}"


def test_institution_counts_match_registry(actual):
    pat = r"(\d{3,5})\s*家[^\n]{0,12}?(\d{2,3})\s*大类"
    for where, (n, c) in _claims(pat):
        assert (int(n), int(c)) == (actual["institutions"], actual["categories"]), (
            f"{where} 写 {n} 家/{c} 大类，注册表实际 "
            f"{actual['institutions']} 家/{actual['categories']} 大类"
        )


def test_error_codes_documented_are_real(actual):
    """文档提到的 E_ 码必须在代码里真存在；PIPELINE_ERRORS 的 9 个码必须都被写到。

    不要求"两边完全相等"：交付包/登录线另有各自的 E_ 码，把它们一起算进 PIPELINE_ERRORS
    反而会逼文档少写。方向只有一个——文档不许凭空发明错误码。
    """
    import pipeline_runner as pr
    code_src = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                         for p in list((SKILL_DIR / "scripts").glob("*.py"))
                         + [MCP_SERVER])
    real = set(re.findall(r"\bE_[A-Z][A-Z_]+\b", code_src))
    assert real, "代码里一个 E_ 码都没有，正则或路径需要复核"
    claimed = set()
    for path in (SKILL_MD, README_MD):
        got = set(re.findall(r"\bE_[A-Z][A-Z_]+\b", path.read_text(encoding="utf-8")))
        ghost = sorted(got - real)
        assert not ghost, f"{path.name} 写了代码里不存在的错误码：{ghost}"
        claimed |= got
    unwritten = sorted(set(pr.PIPELINE_ERRORS) - claimed)
    assert not unwritten, f"PIPELINE_ERRORS 里这些码文档没提：{unwritten}"


def test_no_hardcoded_test_case_count_in_docs():
    """用例数会随测试增减，文档里不许写死具体数字（只允许指向 runtests.py）。"""
    for path in (SKILL_MD, README_MD):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "runtests" in line or "全部测试" in line:
                bad = re.findall(r"\d{3,}\s*(?:个|条)", line)
                assert not bad, f"{path.name} 在测试入口行写死了用例数 {bad}"
        txt = path.read_text(encoding="utf-8")
        bad = re.findall(r"[（(]\s*(\d{3,})\+?\s*(?:个)?(?:用例|测试)", txt)
        assert not bad, f"{path.name} 写死了用例数 {bad}，应改为指向 python runtests.py"


# ════════════════ 3. 正文体积与交付布局 ════════════════

#: 市场侧读正文常有 ~32 KB 上限；v11 的 SKILL.md 超过后被判定"正文缺失或被截断"
SKILL_MD_BYTE_CAP = 32 * 1024


def test_skill_md_body_size_within_parse_cap():
    size = SKILL_MD.stat().st_size
    assert size <= SKILL_MD_BYTE_CAP, (
        f"SKILL.md {size} B > {SKILL_MD_BYTE_CAP} B：正文可能被平台截断，"
        "细节应留在 README.md"
    )


def _load_clean():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_clean_gate", SKILL_DIR / "clean.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_delivery_layout_within_platform_quota():
    """上传包必须落在交付配额内（阈值见 clean.py 注释，是自设安全边际）：
    ≤200 文件、解压 ≤10 MB、SKILL.md 在根、零二进制。"""
    clean = _load_clean()
    report = clean.check(verbose=False)
    assert report["skill_md"], "交付白名单缺根级 SKILL.md"
    assert report["files"] <= clean.FILE_LIMIT, (
        f"交付白名单 {report['files']} 个文件 > {clean.FILE_LIMIT}，"
        "包内容有被截断的风险（市场侧会判正文缺失）"
    )
    assert report["bytes"] <= clean.SIZE_LIMIT, f"解压 {report['bytes']} B > {clean.SIZE_LIMIT} B"
    assert report["ok"], f"交付体检未通过：{report['problems']}"


def test_dev_files_excluded_from_delivery():
    clean = _load_clean()
    rels = {str(f).replace("\\", "/") for f in clean.delivery_files()}
    assert not any(r.startswith("tests/") for r in rels), "tests/ 不应进技能上传包"
    assert "runtests.py" not in rels and "pytest.ini" not in rels
    assert "SKILL.md" in rels and "mcp_server.py" in rels


def test_login_profiles_never_ship():
    """登录档案里有真实会话 Cookie：目录必须在运行时白名单里，且绝不出现在交付清单。"""
    clean = _load_clean()
    assert "data/login_profiles" in clean.RUNTIME_DIRS, "clean.py 未把登录档案列为运行时目录"
    rels = [str(f).replace("\\", "/") for f in clean.delivery_files()]
    assert not any("login_profiles" in r for r in rels)


def test_source_tree_has_no_bytecode_or_binary():
    """上传系统拒二进制；源目录残留 .pyc 会把文件数顶过配额。"""
    junk = [p for p in SKILL_DIR.rglob("*")
            if p.is_file() and (p.suffix.lower() in {".pyc", ".pyo", ".pyd"}
                                or p.name in {"__pycache__", ".DS_Store"})]
    assert not junk, f"源目录残留缓存/二进制：{[str(j) for j in junk[:5]]}"
    binaries = [p for p in SKILL_DIR.rglob("*")
                if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".zip", ".pdf", ".docx", ".xlsx"}]
    assert not binaries, f"源目录含二进制：{[str(b) for b in binaries[:5]]}"


#: 整目录自设上限（平台 200；按目录上传时 tests/ 等开发副本也计入，
#: 留 10 个余量避免边界值成为下一次的截断点）
SOURCE_FILE_CAP = 190


def test_whole_source_tree_within_upload_quota():
    """按目录上传时市场数的是整棵源目录，而不是交付白名单：
    曾经交付 149 个却仍报「最多 200 个」，就是被 tests/ 等开发副本顶上去的。"""
    clean = _load_clean()
    count = clean.source_file_count()
    assert count <= SOURCE_FILE_CAP, (
        f"源目录 {count} 个文件 > 自设 {SOURCE_FILE_CAP}（平台上限 200）；"
        "同主题测试请合并进 *_suite.py，运行产物请移出包外"
    )


V12_NEW_TOOLS = ("list_info_intents", "gather_info", "render_info_receipt", "package_delivery",
                 "verify_package", "package_remote_files", "add_login_profile",
                 "list_login_profiles", "update_login_profile", "remove_login_profile",
                 "check_login_status", "export_login_storage_state", "wait_for_login",
                 "capability_self_check")


def test_v12_tools_wired_and_documented():
    """14 个 v12 工具既要真接进 mcp_server.py，也要在 README 工具表里出现。"""
    readme = README_MD.read_text(encoding="utf-8")
    server_src = MCP_SERVER.read_text(encoding="utf-8")
    for name in V12_NEW_TOOLS:
        assert re.search(rf"\n(?:async )?def {name}\(", server_src), f"{name} 未接进 mcp_server.py"
        assert name in readme, f"README 未记录工具 {name}"


def test_meta_json_shape():
    meta = json.loads((SKILL_DIR / "_meta.json").read_text(encoding="utf-8"))
    assert meta["version"] == CURRENT_VERSION
    assert meta.get("slug"), "_meta.json 缺 slug"
    assert meta.get("ownerId"), "_meta.json 缺 ownerId"

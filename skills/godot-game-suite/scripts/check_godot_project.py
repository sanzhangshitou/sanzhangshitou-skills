#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Godot 工程离线自检：不打开编辑器即可核对工程配置、资源引用、脚本规范与设计可追溯性。

设计要点（与同市场 Unity 侧工具同构）：
  * 检查项插件化 —— 每个检查是注册表里的一条，可用 --only / --skip 选子集；
  * 单次遍历 —— 工程只走一遍并缓存索引，文本资产只读一次供多个检查复用；
  * 退出码三分 —— 「项目有问题」「参数有问题」「工具自己有错」互不混淆；
  * 反幻觉 —— 不臆造引擎版本与 API，无法判定的引用归类为待确认而非直接定论。

检查项：
  layout          必需目录与必需文件（建议目录仅告警）
  projectConfig   工程配置的合法性、应用名与主场景是否设置
  gitignore       引擎缓存是否被忽略、签名口令是否明文入库
  importPairing   资源与导入元数据是否配对、是否有孤儿元数据
  sceneRefs       场景/资源/脚本里的 res:// 引用是否指向真实文件
  extResourceIds  场景内外部资源与子资源 id 的定义与引用是否闭合
  autoload        自动加载项是否指向真实存在的脚本或场景
  inputMap        输入动作是否重复定义、代码里引用的动作是否已定义
  gdscript        脚本可解码性、缩进是否混用制表符与空格、括号配平
  traceability    冻结清单的引用覆盖率、编号合法性、重复编号、冻结门禁
  absolutePaths   文本资产是否残留机器绝对路径
  checkLog        解析脚本检查/构建日志里的错误（--check-log）

退出码：
  0 全部通过
  1 发现问题（加 --fail-on-warn 时警告也算）
  2 参数、规格文件或环境问题
  3 脚本内部错误或自检失败

用法：
  python check_godot_project.py <godot-project-dir> [选项]
  python check_godot_project.py --scan-root <dir> [选项]
  python check_godot_project.py --selftest

常用选项：
  --spec spec.json             规格文件（规则可全部下沉到这里）
  --freeze design-freeze.json  设计冻结清单，用于可追溯性检查与阶段门禁
  --json report.json           输出 JSON 报告
  --only a,b / --skip a,b      只跑 / 跳过指定检查项
  --check-log build.log        解析脚本检查或构建日志
  --emit-ref-allowlist f.json  导出未解析的 res:// 引用，便于收敛白名单
  --scan-root <dir>            批量扫描根目录下的所有 Godot 工程
  --no-ignore                  临时绕过规格里的抑制规则
  --baseline / --write-baseline 基线对比：只判新增问题
  --init-spec spec.json        按现有工程结构生成规格文件
  --fail-on-warn               警告也计入失败（适合 CI）
  --version / --list-checks
"""

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import tracemalloc
import traceback
from contextlib import redirect_stdout

SCRIPT_VERSION = "1.0.0"

ERROR = "error"
WARN = "warn"
INFO = "info"

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_INTERNAL = 3

DEFAULT_SPEC = {
    "requiredDirs": ["scenes", "scripts"],
    "recommendedDirs": ["assets", "resources"],
    "requiredFiles": ["project.godot"],
    "requireImportMeta": True,
    "scanAbsolutePaths": True,
    "scanDanglingRefs": True,
    "refAllowlist": [],
    "checkAssetSpec": True,
    "assetManifest": "docs/asset-manifest.json",
    "largeFileScanMB": 4,
    "maxTextReadMB": 256,
    "requireFrozenDesign": False,
    "traceMarker": "@trace",
    "checkLogPath": "",
    "ignore": [],
}

LIST_KEYS = ("requiredDirs", "recommendedDirs", "requiredFiles", "refAllowlist")
BOOL_KEYS = ("requireImportMeta", "scanAbsolutePaths", "scanDanglingRefs",
             "requireFrozenDesign", "checkAssetSpec")
STR_KEYS = ("traceMarker", "checkLogPath", "assetManifest")
INT_KEYS = ("largeFileScanMB", "maxTextReadMB")
SUB_CHECK_NAMES = ("readability",)

CONFIG_FILE = "project.godot"
GITIGNORE_FILE = ".gitignore"
IMPORT_CACHE_DIR = ".godot"

# 会产生导入元数据（同名 .import 文件）的资源类型。
# 注意：.gd / .tscn / .tres / .res 是原生资源，不产生导入元数据，不要列进来。
IMPORTABLE_EXTS = (
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".bmp", ".tga",
    ".wav", ".ogg", ".mp3", ".ttf", ".otf", ".woff", ".woff2",
    ".obj", ".glb", ".gltf", ".fbx",
)
# 需要扫描 res:// 与绝对路径的文本资产
TEXT_SCAN_EXTS = (".gd", ".tscn", ".tres", ".cfg", ".godot", ".json", ".txt", ".md")
# 需要扫描 res:// 引用的文本资产
REF_SCAN_EXTS = (".gd", ".tscn", ".tres")
TRACE_SCAN_EXTS = (".gd", ".tscn", ".tres", ".json", ".txt", ".cfg")

SKIP_DIR_NAMES = {
    IMPORT_CACHE_DIR, ".git", ".svn", ".vs", ".idea", "obj", "bin", "build",
    "Build", "Builds", "dist", "export", "Export", "node_modules", "__pycache__",
}

RES_PREFIX = "res://"
ABS_PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:\\Users\\"),
    re.compile(r"[A-Za-z]:/Users/"),
    re.compile(r"[A-Za-z]:\\\\Users\\\\"),
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
    re.compile(r"/home/[A-Za-z0-9_.-]+/"),
]
RES_QUOTED_RE = re.compile(r"""["'](res://[^"']*)["']""")
SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")
ATTR_RE = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
SCRIPT_ERROR_RES = (
    re.compile(r"\bSCRIPT ERROR\b"),
    re.compile(r"\bParse Error\b"),
    re.compile(r"\bERROR:"),
    re.compile(r"\berror\s*:", re.I),
)
LOG_WARN_RE = re.compile(r"\bWARNING:", re.I)
GODOT_ACTION_RES = (
    re.compile(r'Input\.(?:is_action_pressed|is_action_just_pressed|is_action_just_released|is_action_released)\(\s*"([^"]+)"'),
    re.compile(r'Input\.get_axis\(\s*"([^"]+)"\s*,\s*"([^"]+)"'),
    re.compile(r'Input\.get_axis_negative\(\s*"([^"]+)"'),
    re.compile(r'Input\.action_press\(\s*"([^"]+)"'),
    re.compile(r'Input\.action_release\(\s*"([^"]+)"'),
)
SECRET_RE = re.compile(r"^\s*[A-Za-z0-9_/]*(?:password|passwd|secret|private_key|api_key)\s*=\s*\"?([^\"\r\n]{3,})\"?\s*$", re.I | re.M)
# 大文件处理策略：体积超过规格里的 largeFileScanMB 就走逐行流式扫描；
# 超过 maxTextReadMB 则跳过并明确汇报「本轮未读取」。
EXT_DEF_LINE_RE = re.compile(r"^\[(?:ext|sub)_resource\b([^\]]*)\]$")
RES_USAGE_LINE_RE = re.compile(r'\b(?:Ext|Sub)Resource\(\s*"([^"]+)"\s*\)')
SCENE_RES_EXTS = (".tscn", ".tres")


# ------------------------------------------------------------------ 基础工具

class Report(object):
    def __init__(self):
        self.items = []

    def add(self, level, check, message, path="", hint="", files=None):
        self.items.append({"level": level, "check": check, "message": message,
                           "path": path, "hint": hint,
                           "files": sorted(set(files)) if files else [],
                           "isNew": False})

    def error(self, check, message, path="", hint="", files=None):
        self.add(ERROR, check, message, path, hint, files)

    def warn(self, check, message, path="", hint="", files=None):
        self.add(WARN, check, message, path, hint, files)

    def info(self, check, message, path="", hint="", files=None):
        self.add(INFO, check, message, path, hint, files)

    def errors(self):
        return [i for i in self.items if i["level"] == ERROR]

    def warnings(self):
        return [i for i in self.items if i["level"] == WARN]

    def to_dict(self, project_dir):
        return {
            "projectDir": project_dir,
            "errorCount": len(self.errors()),
            "warningCount": len(self.warnings()),
            "items": self.items,
        }


def read_bytes(path):
    with io.open(path, "rb") as fh:
        return fh.read()


def human_size(num_bytes):
    if num_bytes >= 1024 * 1024:
        return "%.1f MB" % (num_bytes / 1024.0 / 1024.0)
    return "%.0f KB" % (num_bytes / 1024.0)


def open_text_stream(path, errors="replace"):
    """打开文本流：流式读取的唯一入口（便于测试注入「读取失败」）。"""
    return io.open(path, "r", encoding="utf-8-sig", errors=errors)


def iter_text_lines(path, errors="replace"):
    """逐行流式读取文本：内存占用只与最长一行有关，与文件总体积无关。"""
    with open_text_stream(path, errors=errors) as fh:
        for raw in fh:
            yield raw.rstrip("\r\n")


def scan_gdscript_stream(path):
    """逐行流式校验脚本：缩进统计、未闭合字面量、括号配平、编码合法性。

    与整文件读取的结果等效：这几个判定都是行内可完成的
    （注释到行尾、字符串不跨行、括号与换行无关）。
    返回 dict；读取失败或编码非法时返回 {"error"/"decode_error": 原因}。
    """
    tabs = 0
    spaces = 0
    unterminated = False
    unbalanced = False
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    try:
        for line in iter_text_lines(path, errors="strict"):
            if line.strip():
                if line.startswith("\t"):
                    tabs += 1
                elif line.startswith(" "):
                    spaces += 1
            clean, unter = strip_gdscript_noise(line)
            if unter:
                unterminated = True
                continue
            for ch in clean:
                if ch in "([{":
                    stack.append(ch)
                elif ch in ")]}":
                    if not stack or stack.pop() != pairs[ch]:
                        unbalanced = True
                        break
            if unbalanced:
                break
    except UnicodeDecodeError as exc:
        return {"decode_error": str(exc)}
    except OSError as exc:
        return {"error": "读取失败: %s" % exc}
    return {"tabs": tabs, "spaces": spaces, "unterminated": unterminated,
            "unbalanced": unbalanced or bool(stack)}


def try_read_bytes(path):
    """读取文件字节；IO 失败不抛异常，返回 (数据, 异常)。"""
    try:
        return read_bytes(path), None
    except OSError as exc:
        return None, exc


def join_rel(project_dir, rel_path):
    return os.path.join(project_dir, rel_path.replace("/", os.sep))


def rel_of(project_dir, path):
    return os.path.relpath(path, project_dir).replace("\\", "/")


def glob_to_re(pattern):
    """路径通配符转正则：**/ 表示任意层级目录，** 表示任意字符，* 不跨目录。"""
    out = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if pattern[i:i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i:i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
        i += 1
    return re.compile("^" + "".join(out) + "$")


def strip_gdscript_noise(text):
    """去掉注释与字符串字面量。返回 (结果, 是否存在未闭合字面量)。"""
    out = []
    i = 0
    n = len(text)
    unterminated = False
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            closed = False
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    closed = True
                    break
                if text[i] == "\n":
                    break
                i += 1
            if not closed:
                unterminated = True
            continue
        out.append(ch)
        i += 1
    return "".join(out), unterminated


def parse_godot_config(text):
    """轻量解析 project.godot：返回 {section: [(key, value), ...]}，保留重复键。"""
    sections = {}
    cur = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        m = SECTION_RE.match(line)
        if m:
            cur = m.group(1).strip()
            sections.setdefault(cur, [])
            continue
        if "=" in line:
            key, _, val = line.partition("=")
            sections.setdefault(cur, []).append((key.strip(), val.strip()))
    return sections


def cfg_first(sections, section, key):
    for k, v in sections.get(section, []):
        if k == key:
            return v
    return None


def unquote(value):
    if value is None:
        return None
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        return v[1:-1]
    return v


def res_to_rel(res_path):
    """res://a/b.gd → a/b.gd"""
    return res_path[len(RES_PREFIX):] if res_path.startswith(RES_PREFIX) else res_path


# ------------------------------------------------------------------ 图片尺寸探测
#
# 只解析文件头，不解码像素，因此零第三方依赖即可拿到真实尺寸。
# 读不出来的格式**明确返回原因**，由调用方如实汇报「本轮未读取」，绝不猜测。

MIPMAP_FACTOR = 1.33
# 尺寸探测只需要文件头几十字节。设上限，避免为拿尺寸把整个文件读进内存
# （实测一张 80 MB 的贴图会因此产生 80 MB 峰值内存）。
HEADER_PROBE_BYTES = 256 * 1024


def read_header_bytes(path, limit=HEADER_PROBE_BYTES):
    """只读文件头若干字节；IO 失败不抛异常。"""
    try:
        with io.open(path, "rb") as fh:
            return fh.read(limit), None
    except OSError as exc:
        return None, exc


def is_power_of_two(n):
    return isinstance(n, int) and n > 0 and (n & (n - 1)) == 0


def _jpeg_size(raw):
    i = 2
    n = len(raw)
    while i + 9 < n:
        if raw[i] != 0xFF:
            i += 1
            continue
        marker = raw[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = int.from_bytes(raw[i + 2:i + 4], "big")
        if seg_len < 2:
            return None, None, "JPEG 段长度非法"
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h = int.from_bytes(raw[i + 5:i + 7], "big")
            w = int.from_bytes(raw[i + 7:i + 9], "big")
            return w, h, "jpeg"
        i += 2 + seg_len
    return None, None, "JPEG 未找到尺寸信息段"


def _webp_size(raw):
    chunk = raw[12:16]
    if chunk == b"VP8X" and len(raw) >= 30:
        w = int.from_bytes(raw[24:27], "little") + 1
        h = int.from_bytes(raw[27:30], "little") + 1
        return w, h, "webp(VP8X)"
    if chunk == b"VP8L" and len(raw) >= 25:
        bits = int.from_bytes(raw[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, "webp(VP8L)"
    if chunk == b"VP8 " and len(raw) >= 30:
        w = int.from_bytes(raw[26:28], "little") & 0x3FFF
        h = int.from_bytes(raw[28:30], "little") & 0x3FFF
        return w, h, "webp(VP8)"
    return None, None, "WEBP 子类型未知"


def _svg_size(raw):
    head = raw.decode("utf-8", errors="replace")[:4000]
    m = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', head, re.I)
    if m:
        parts = re.split(r"[\s,]+", m.group(1).strip())
        if len(parts) == 4:
            try:
                return int(round(float(parts[2]))), int(round(float(parts[3]))), "svg(viewBox)"
            except ValueError:
                pass
    w = re.search(r"\bwidth\s*=\s*[\"']([\d.]+)", head, re.I)
    h = re.search(r"\bheight\s*=\s*[\"']([\d.]+)", head, re.I)
    if w and h:
        try:
            return int(round(float(w.group(1)))), int(round(float(h.group(1)))), "svg(width/height)"
        except ValueError:
            pass
    return None, None, "SVG 未声明尺寸（既无 viewBox 也无 width/height）"


def probe_image_size(path):
    """读取图片真实尺寸：返回 (宽, 高, 格式说明)；读不出来时返回 (None, None, 原因)。

    只读文件头（默认前 256 KB），不解码像素、不整文件读入。
    """
    raw, exc = read_header_bytes(path)
    if exc is not None:
        return None, None, "读取失败: %s" % exc
    if len(raw) < 16:
        return None, None, "文件过小，不是有效图片"
    ext = os.path.splitext(path)[1].lower()
    try:
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            w = int.from_bytes(raw[16:20], "big")
            h = int.from_bytes(raw[20:24], "big")
            if w and h:
                return w, h, "png"
            return None, None, "PNG 头部尺寸为 0"
        if raw[:3] == b"GIF":
            return int.from_bytes(raw[6:8], "little"), int.from_bytes(raw[8:10], "little"), "gif"
        if raw[:2] == b"BM" and len(raw) >= 26:
            w = abs(int.from_bytes(raw[18:22], "little", signed=True))
            h = abs(int.from_bytes(raw[22:26], "little", signed=True))
            return w, h, "bmp"
        if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            return _webp_size(raw)
        if raw[:2] == b"\xff\xd8":
            return _jpeg_size(raw)
        if ext == ".svg" or raw.lstrip()[:5].lower() in (b"<?xml", b"<svg:"):
            return _svg_size(raw)
    except Exception as exc:  # noqa: BLE001 — 解析失败只报原因，不影响其它检查
        return None, None, "解析失败: %s" % exc
    reason = "不支持的格式（%s），本轮未读取真实尺寸" % (ext or "未知")
    if len(raw) >= HEADER_PROBE_BYTES:
        reason += "；仅检查了前 %d KB 的文件头" % (HEADER_PROBE_BYTES // 1024)
    return None, None, reason


def estimate_texture_mb(width, height, bytes_per_pixel):
    """贴图内存估算：按未压缩字节数再乘多级渐远系数，结果仅为量级参考。"""
    return width * height * bytes_per_pixel * MIPMAP_FACTOR / 1024.0 / 1024.0


# ------------------------------------------------------------------ 索引

class ProjectIndex(object):
    """工程的一次性索引：避免多个检查各自全量遍历。"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.project = ctx.project
        self.files = []
        self.dirs = []
        self.gd_files = []
        self.scene_files = []
        self.resource_files = []
        self.build()

    def build(self):
        for dirpath, dirnames, filenames in os.walk(self.project):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")]
            if dirpath == self.project:
                pass
            for d in dirnames:
                self.dirs.append(rel_of(self.project, os.path.join(dirpath, d)))
            for f in filenames:
                if f.startswith(".") and f not in (GITIGNORE_FILE,):
                    continue
                r = rel_of(self.project, os.path.join(dirpath, f))
                self.files.append(r)
                low = f.lower()
                if low.endswith(".gd"):
                    self.gd_files.append(r)
                elif low.endswith(".tscn") or low.endswith(".scn"):
                    self.scene_files.append(r)
                elif low.endswith(".tres") or low.endswith(".res"):
                    self.resource_files.append(r)
        # 排序：os.walk 顺序不保证稳定，会让同一工程的结论顺序在多次运行间漂移，
        # 破坏「改前改后对照」与「可复现证据」。
        for seq in (self.files, self.dirs, self.gd_files, self.scene_files, self.resource_files):
            seq.sort()

    def exists(self, rel_path):
        return os.path.exists(join_rel(self.project, rel_path))


# ------------------------------------------------------------------ 上下文

class Context(object):
    def __init__(self, project_dir, spec, rep, options=None):
        self.project = project_dir
        self.spec = spec
        self.rep = rep
        self.options = options or {}
        self._index = None
        self._text_scan = None
        self._freeze = None
        self._manifest = None
        self._config = None
        self.config_error = None
        self.ignored = {}
        self._ignore_rules = None
        self.read_failures = {}
        self.ref_allowlist_written = None

    @property
    def index(self):
        if self._index is None:
            self._index = ProjectIndex(self)
        return self._index

    def note_read_failure(self, rel_path, exc):
        self.read_failures.setdefault(rel_path, str(exc))

    def read(self, rel_path, strict=True):
        """读取工程内文件：IO 失败不抛异常，返回 (文本, 错误说明)。

        超过单文件硬上限时直接拒绝读取并说明——绝不为了读一个文件把内存吃光。
        """
        full = join_rel(self.project, rel_path)
        cap = self.max_text_read_bytes()
        try:
            size = os.path.getsize(full)
        except OSError as exc:
            self.note_read_failure(rel_path, "读取失败: %s" % exc)
            return None, "读取失败: %s" % exc
        if size > cap:
            reason = "超过单文件硬上限 %d MB，本轮未读取（%s）" % (
                cap // 1024 // 1024, human_size(size))
            self.note_read_failure(rel_path, reason)
            return None, reason
        raw, exc = try_read_bytes(full)
        if exc is not None:
            reason = "读取失败: %s" % exc
            self.note_read_failure(rel_path, reason)
            return None, reason
        try:
            return raw.decode("utf-8-sig"), None
        except UnicodeDecodeError as e:
            if strict:
                return None, "不是合法 UTF-8（%s）" % e
            return raw.decode("utf-8-sig", errors="replace"), None

    def config(self):
        """解析工程配置；失败时返回空结构并记录原因（由 projectConfig 检查项汇报）。"""
        if self._config is not None or self.config_error is not None:
            return self._config or {}
        text, err = self.read(CONFIG_FILE)
        if text is None:
            self.config_error = err
            return {}
        self._config = parse_godot_config(text)
        return self._config

    def ignore_rules(self):
        if self._ignore_rules is None:
            rules = []
            for rule in self.spec.get("ignore", []):
                rules.append((rule.get("check", "*"), glob_to_re(rule.get("path", ""))))
            rules.sort(key=lambda r: r[0] == "*")
            self._ignore_rules = rules
        return self._ignore_rules

    def is_ignored(self, check, rel_path):
        if not rel_path:
            return False
        for chk, pat in self.ignore_rules():
            if chk != "*" and chk != check:
                continue
            if pat.match(rel_path):
                return True
        return False

    def count_ignored(self, check, count):
        if count:
            self.ignored[check] = self.ignored.get(check, 0) + count

    def skip_if_ignored(self, check, rel_path):
        if self.is_ignored(check, rel_path):
            self.count_ignored(check, 1)
            return True
        return False

    def filter_paths(self, check, paths):
        kept = []
        ignored = 0
        for p in paths:
            if self.is_ignored(check, p):
                ignored += 1
            else:
                kept.append(p)
        self.count_ignored(check, ignored)
        return kept

    def ignored_note(self, check):
        n = self.ignored.get(check, 0)
        return "（另有 %d 条按规格抑制）" % n if n else ""

    def ignored_summary(self):
        if not self.ignored:
            return ""
        parts = ", ".join("%s×%d" % (k, self.ignored[k]) for k in sorted(self.ignored))
        return "已按规格抑制 %d 条结论: %s" % (sum(self.ignored.values()), parts)

    def large_file_scan_bytes(self):
        return int(self.spec.get("largeFileScanMB", 4)) * 1024 * 1024

    def max_text_read_bytes(self):
        return int(self.spec.get("maxTextReadMB", 256)) * 1024 * 1024

    def text_scan(self):
        """扫描候选文本资产：供引用、绝对路径、追溯标记、场景资源 id 四处复用。

        * 小于「流式阈值」的文件一次读入（最快）；
        * 超过阈值的文件改用**逐行流式**扫描——不再跳过，内存只与最长一行有关；
        * 超过「硬上限」的文件跳过，并记入 tooBig 由 run_checks 统一汇报（不静默）。
        """
        if self._text_scan is not None:
            return self._text_scan
        spec = self.spec
        large_bytes = self.large_file_scan_bytes()
        hard_bytes = self.max_text_read_bytes()
        marker = str(spec.get("traceMarker") or "@trace")
        trace_re = re.compile(re.escape(marker) + r"[ \t]+([^\r\n#]+)")
        acc = {"resRefs": {}, "absHits": set(), "traceRefs": {}, "extDefs": {}, "extUsages": {}}
        streamed = []
        too_big = []
        for r in self.index.files:
            ext = os.path.splitext(r)[1].lower()
            wants = {
                "ref": bool(spec.get("scanDanglingRefs", True)) and ext in REF_SCAN_EXTS,
                "abs": bool(spec.get("scanAbsolutePaths", True)) and ext in TEXT_SCAN_EXTS,
                "trace": ext in TRACE_SCAN_EXTS,
                "ids": ext in SCENE_RES_EXTS,
            }
            if not any(wants.values()):
                continue
            full = join_rel(self.project, r)
            try:
                size = os.path.getsize(full)
            except OSError as exc:
                self.note_read_failure(r, "读取失败: %s" % exc)
                continue
            if size > hard_bytes:
                too_big.append((r, size))
                continue
            if size > large_bytes:
                streamed.append((r, size))
                try:
                    self._scan_lines(r, iter_text_lines(full), wants, acc, trace_re)
                except OSError as exc:
                    self.note_read_failure(r, exc)
                continue
            text, _err = self.read(r)
            if text is None:
                continue
            self._scan_lines(r, text.splitlines(), wants, acc, trace_re)
        self._text_scan = dict(acc, streamed=streamed, tooBig=too_big)
        return self._text_scan

    def _scan_lines(self, rel_path, lines, wants, acc, trace_re):
        """逐行收集结果：整文件与流式两条路径共用同一套匹配逻辑，保证结果等效。"""
        for line in lines:
            if wants["ref"]:
                for m in RES_QUOTED_RE.finditer(line):
                    acc["resRefs"].setdefault(m.group(1), []).append(rel_path)
            if wants["abs"] and rel_path not in acc["absHits"]:
                for pat in ABS_PATH_PATTERNS:
                    if pat.search(line):
                        acc["absHits"].add(rel_path)
                        break
            if wants["trace"]:
                for chunk in trace_re.findall(line):
                    for token in re.split(r"[\s,;]+", chunk.strip()):
                        if re.fullmatch(r"[A-Za-z][A-Za-z0-9._\-]*", token):
                            acc["traceRefs"].setdefault(token, []).append(rel_path)
            if wants["ids"]:
                if line.startswith("["):
                    m = EXT_DEF_LINE_RE.match(line)
                    if m:
                        attrs = dict(ATTR_RE.findall(m.group(1)))
                        if attrs.get("id"):
                            acc["extDefs"].setdefault(rel_path, set()).add(attrs["id"])
                for m in RES_USAGE_LINE_RE.finditer(line):
                    acc["extUsages"].setdefault(rel_path, set()).add(m.group(1))


# ------------------------------------------------------------------ 注册表

CHECKS = []


def register(name, summary):
    def deco(fn):
        CHECKS.append({"name": name, "fn": fn, "summary": summary})
        return fn
    return deco


def known_finding_checks():
    return {c["name"] for c in CHECKS} | set(SUB_CHECK_NAMES)


def _unknown_check_message(unknown, names):
    extra = ""
    sub = [x for x in unknown if x in SUB_CHECK_NAMES]
    if sub:
        extra = ("；%s 是脚本自身产生的结论名，不能用于 --only / --skip，"
                 "但可以写进规格的抑制规则里" % ", ".join(sub))
    return "未知检查项: %s（可用: %s）%s" % (", ".join(unknown), ", ".join(names), extra)


def select_checks(only, skip, rep):
    names = [c["name"] for c in CHECKS]
    if only:
        want = [x.strip() for x in only.split(",") if x.strip()]
        unknown = [x for x in want if x not in names]
        if unknown:
            rep.error("cli", _unknown_check_message(unknown, names))
            return None
        return [c for c in CHECKS if c["name"] in want]
    if skip:
        drop = [x.strip() for x in skip.split(",") if x.strip()]
        unknown = [x for x in drop if x not in names]
        if unknown:
            rep.error("cli", _unknown_check_message(unknown, names))
            return None
        return [c for c in CHECKS if c["name"] not in drop]
    return list(CHECKS)


# ------------------------------------------------------------------ 规格与冻结

def load_spec(spec_path, rep):
    if not spec_path:
        return dict(DEFAULT_SPEC)
    if not os.path.isfile(spec_path):
        rep.error("spec", "规格文件不存在: %s" % spec_path)
        return None
    raw, exc = try_read_bytes(spec_path)
    if exc is not None:
        rep.error("spec", "规格文件无法读取: %s" % exc)
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        rep.error("spec", "规格文件不是合法 UTF-8（%s）" % e)
        return None
    try:
        data = json.loads(text)
    except ValueError as exc:
        rep.error("spec", "规格文件不是合法 JSON: %s" % exc)
        return None
    if not isinstance(data, dict):
        rep.error("spec", "规格文件顶层必须是 JSON 对象，实际为 %s" % type(data).__name__)
        return None
    unknown = sorted(set(data) - set(DEFAULT_SPEC))
    if unknown:
        rep.warn("spec", "规格文件包含未识别的键（已忽略）: %s" % ", ".join(unknown))
    spec = dict(DEFAULT_SPEC)
    spec.update(data)
    for key in LIST_KEYS:
        val = spec.get(key)
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            rep.error("spec", "%s 必须是非空字符串数组，实际为 %s" % (key, type(val).__name__))
            return None
    for key in BOOL_KEYS:
        if not isinstance(spec.get(key), bool):
            rep.error("spec", "%s 必须是布尔值，实际为 %s" % (key, type(spec.get(key)).__name__))
            return None
    for key in STR_KEYS:
        if not isinstance(spec.get(key), str):
            rep.error("spec", "%s 必须是字符串，实际为 %s" % (key, type(spec.get(key)).__name__))
            return None
    for key in INT_KEYS:
        val = spec.get(key)
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            rep.error("spec", "%s 必须是大于 0 的整数（单位 MB）" % key)
            return None
    rules = spec.get("ignore")
    if not isinstance(rules, list):
        rep.error("spec", "ignore 必须是数组，实际为 %s" % type(rules).__name__)
        return None
    valid_checks = known_finding_checks() | {"*"}
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            rep.error("spec", "ignore[%d] 必须是对象，实际为 %s" % (i, type(rule).__name__))
            return None
        chk = rule.get("check", "*")
        pat = rule.get("path", "")
        if not isinstance(chk, str) or chk not in valid_checks:
            rep.error("spec", "ignore[%d].check 非法: %s（可用检查项名或 *）" % (i, chk))
            return None
        if not isinstance(pat, str) or not pat.strip():
            rep.error("spec", "ignore[%d].path 必须是非空字符串" % i)
            return None
        if not str(rule.get("reason", "")).strip():
            rep.warn("spec", "ignore[%d] 未写 reason，建议写明抑制理由以便日后清理" % i)
    rep.info("spec", "已加载规格文件: %s" % os.path.basename(spec_path))
    return spec


def resolve_freeze_path(ctx):
    explicit = ctx.options.get("freeze")
    if explicit:
        return explicit if os.path.isabs(explicit) else os.path.abspath(explicit)
    if not ctx.spec.get("requireFrozenDesign"):
        return None
    for cand in ("docs/design-freeze.json", "design-freeze.json"):
        if os.path.isfile(join_rel(ctx.project, cand)):
            return join_rel(ctx.project, cand)
    return join_rel(ctx.project, "docs/design-freeze.json")


def load_freeze(ctx):
    if ctx._freeze is not None:
        return ctx._freeze
    path = resolve_freeze_path(ctx)
    explicit = bool(ctx.options.get("freeze"))
    ctx._freeze = {"path": path, "data": None, "error": None, "explicit": explicit}
    if not path:
        return ctx._freeze
    if not os.path.isfile(path):
        ctx._freeze["error"] = "设计冻结清单不存在: %s" % path
        return ctx._freeze
    raw, exc = try_read_bytes(path)
    if exc is not None:
        ctx._freeze["error"] = "设计冻结清单无法读取: %s" % exc
        return ctx._freeze
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        ctx._freeze["error"] = "设计冻结清单不是合法 UTF-8（%s）" % e
        return ctx._freeze
    try:
        data = json.loads(text)
    except ValueError as exc:
        ctx._freeze["error"] = "设计冻结清单不是合法 JSON: %s" % exc
        return ctx._freeze
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        ctx._freeze["error"] = "设计冻结清单必须是对象且含 items 数组"
        return ctx._freeze
    ctx._freeze["data"] = data
    return ctx._freeze


# ------------------------------------------------------------------ 检查项

def resolve_manifest_path(ctx):
    """资源清单路径：规格里显式设过就按显式路径，否则按默认位置。"""
    explicit = str(ctx.spec.get("assetManifest") or "").strip()
    if explicit and explicit != DEFAULT_SPEC["assetManifest"]:
        return (explicit if os.path.isabs(explicit) else os.path.abspath(explicit)), True
    return join_rel(ctx.project, DEFAULT_SPEC["assetManifest"]), False


def load_asset_manifest(ctx):
    """加载并校验资源清单；任何不合法都记进 error 字段，绝不抛异常。"""
    if ctx._manifest is not None:
        return ctx._manifest
    path, explicit = resolve_manifest_path(ctx)
    ctx._manifest = {"path": path, "data": None, "error": None, "explicit": explicit,
                     "exists": os.path.isfile(path)}
    if not ctx.spec.get("checkAssetSpec", True):
        ctx._manifest["error"] = "skipped"
        return ctx._manifest
    if not os.path.isfile(path):
        ctx._manifest["error"] = "资源清单不存在: %s" % path
        return ctx._manifest
    raw, exc = try_read_bytes(path)
    if exc is not None:
        ctx._manifest["error"] = "资源清单无法读取: %s" % exc
        return ctx._manifest
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        ctx._manifest["error"] = "资源清单不是合法 UTF-8（%s）" % e
        return ctx._manifest
    try:
        data = json.loads(text)
    except ValueError as exc:
        ctx._manifest["error"] = "资源清单不是合法 JSON: %s" % exc
        return ctx._manifest
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        ctx._manifest["error"] = "资源清单必须是对象且含 rules 数组"
        return ctx._manifest
    budget = data.get("budget")
    if budget is not None and not isinstance(budget, dict):
        ctx._manifest["error"] = "资源清单的 budget 必须是对象"
        return ctx._manifest
    if isinstance(budget, dict) and "textureMemoryMB" in budget:
        v = budget["textureMemoryMB"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            ctx._manifest["error"] = "budget.textureMemoryMB 必须是大于 0 的数字（不能是布尔值）"
            return ctx._manifest
    for i, rule in enumerate(data["rules"]):
        if not isinstance(rule, dict):
            ctx._manifest["error"] = "rules[%d] 必须是对象" % i
            return ctx._manifest
        if not isinstance(rule.get("glob"), str) or not rule["glob"].strip():
            ctx._manifest["error"] = "rules[%d].glob 必须是非空字符串" % i
            return ctx._manifest
        if not isinstance(rule.get("name"), str) or not rule["name"].strip():
            ctx._manifest["error"] = "rules[%d].name 必须是非空字符串" % i
            return ctx._manifest
        if "naming" in rule:
            if not isinstance(rule["naming"], str):
                ctx._manifest["error"] = "rules[%d].naming 必须是字符串" % i
                return ctx._manifest
            try:
                re.compile(rule["naming"])
            except re.error as exc:
                ctx._manifest["error"] = "rules[%d].naming 不是合法正则: %s" % (i, exc)
                return ctx._manifest
        for key in ("maxSize", "minSize"):
            if key in rule:
                v = rule[key]
                if not isinstance(v, list) or len(v) != 2 or \
                        not all(isinstance(x, int) and x > 0 for x in v):
                    ctx._manifest["error"] = "rules[%d].%s 必须是两个正整数 [宽, 高]" % (i, key)
                    return ctx._manifest
        for key in ("bytesPerPixel", "minCount", "maxCount"):
            if key in rule:
                v = rule[key]
                if not isinstance(v, int) or isinstance(v, bool):
                    ctx._manifest["error"] = "rules[%d].%s 必须是整数" % (i, key)
                    return ctx._manifest
                if key == "bytesPerPixel" and v <= 0:
                    ctx._manifest["error"] = "rules[%d].bytesPerPixel 必须大于 0" % i
                    return ctx._manifest
                if key in ("minCount", "maxCount") and v < 0:
                    ctx._manifest["error"] = "rules[%d].%s 不能为负数" % (i, key)
                    return ctx._manifest
        if isinstance(rule.get("minCount"), int) and isinstance(rule.get("maxCount"), int) \
                and rule["minCount"] > rule["maxCount"]:
            ctx._manifest["error"] = "rules[%d] 的 minCount 不能大于 maxCount" % i
            return ctx._manifest
        for key in ("powerOfTwo", "required"):
            if key in rule and not isinstance(rule[key], bool):
                ctx._manifest["error"] = "rules[%d].%s 必须是布尔值" % (i, key)
                return ctx._manifest
    ctx._manifest["data"] = data
    return ctx._manifest

@register("layout", "必需目录与必需文件")
def check_layout(ctx):
    rep, spec = ctx.rep, ctx.spec
    for d in ctx.filter_paths("layout", spec["requiredDirs"]):
        if not os.path.isdir(join_rel(ctx.project, d)):
            rep.error("layout", "缺少必需目录: %s" % d, d)
    for d in ctx.filter_paths("layout", spec["recommendedDirs"]):
        if not os.path.isdir(join_rel(ctx.project, d)):
            rep.warn("layout", "缺少建议目录: %s（不阻塞，但按规范应有）" % d, d)
    for f in ctx.filter_paths("layout", spec["requiredFiles"]):
        if not os.path.isfile(join_rel(ctx.project, f)):
            rep.error("layout", "缺少必需文件: %s" % f, f)
    if not [i for i in rep.items if i["check"] == "layout"]:
        rep.info("layout", "必需目录与文件齐全（%d 个必需目录 / %d 个必需文件）%s"
                 % (len(spec["requiredDirs"]), len(spec["requiredFiles"]),
                    ctx.ignored_note("layout")))


@register("projectConfig", "工程配置与主场景")
def check_project_config(ctx):
    rep, spec = ctx.rep, ctx.spec
    if ctx.skip_if_ignored("projectConfig", CONFIG_FILE):
        return
    if not os.path.isfile(join_rel(ctx.project, CONFIG_FILE)):
        rep.error("projectConfig", "找不到工程配置文件，这不是一个 Godot 工程根目录", CONFIG_FILE)
        return
    sections = ctx.config()  # 必须先读，才能拿到「读不到」的真实原因
    if ctx.config_error:
        rep.error("projectConfig", "工程配置%s" % ctx.config_error, CONFIG_FILE)
        return
    if not sections:
        rep.error("projectConfig", "工程配置解析后为空，文件可能损坏", CONFIG_FILE)
        return

    missing = []
    version = cfg_first(sections, "", "config_version")
    if not version:
        missing.append("config_version")
    name = unquote(cfg_first(sections, "application", "config/name"))
    if not name:
        missing.append("application/config/name")
    main_scene = unquote(cfg_first(sections, "application", "run/main_scene"))
    if not main_scene:
        missing.append("application/run/main_scene")
    if missing:
        rep.error("projectConfig", "工程配置缺少必备项: %s" % ", ".join(missing), CONFIG_FILE,
                  hint="主场景没设置时启动就是空的，必须先在编辑器里指定入口场景")
    else:
        rep.info("projectConfig", "工程配置合法（配置版本 %s，应用名 %s，主场景 %s）"
                 % (version, name, main_scene), CONFIG_FILE)
        if not ctx.index.exists(res_to_rel(main_scene)):
            rep.error("projectConfig", "主场景指向的文件不存在: %s" % main_scene, CONFIG_FILE,
                      hint="核对入口场景路径，或先在编辑器里重新指定")
    features = cfg_first(sections, "application", "config/features")
    if features:
        rep.info("projectConfig", "工程声明的引擎特性: %s" % features, CONFIG_FILE)
    else:
        rep.warn("projectConfig", "工程配置没有声明引擎特性，换版本打开时行为可能不一致", CONFIG_FILE)


@register("gitignore", "版本库卫生：缓存与密钥")
def check_gitignore(ctx):
    rep, spec = ctx.rep, ctx.spec
    gi = join_rel(ctx.project, GITIGNORE_FILE)
    if not os.path.isfile(gi):
        rep.warn("gitignore", "缺少版本管理忽略文件，引擎缓存会被提交进仓库", GITIGNORE_FILE,
                 hint="添加忽略规则，至少忽略引擎缓存目录（.godot/）")
    else:
        text, err = ctx.read(GITIGNORE_FILE)
        if text is None:
            rep.error("gitignore", "忽略文件%s" % err, GITIGNORE_FILE)
        else:
            patterns = [l.strip() for l in text.splitlines()]
            ignores_cache = any(
                p.rstrip("/") == IMPORT_CACHE_DIR or p.startswith(IMPORT_CACHE_DIR + "/")
                for p in patterns if p and not p.startswith("#")
            )
            if not ignores_cache:
                rep.error("gitignore", "忽略文件里没有忽略引擎缓存目录（%s/），缓存会被提交"
                          % IMPORT_CACHE_DIR, GITIGNORE_FILE,
                          hint="加入一行 `%s/`；缓存体积大且与机器相关，不该进版本管理" % IMPORT_CACHE_DIR)
            else:
                rep.info("gitignore", "已忽略引擎缓存目录 %s/" % IMPORT_CACHE_DIR, GITIGNORE_FILE)
    # 导出预设里的明文口令
    presets = join_rel(ctx.project, "export_presets.cfg")
    if os.path.isfile(presets):
        text, err = ctx.read("export_presets.cfg")
        if text is None:
            rep.error("gitignore", "导出预设%s" % err, "export_presets.cfg")
        else:
            leaks = []
            for m in SECRET_RE.finditer(text):
                val = m.group(1).strip().strip('"')
                if val and val not in ("", "false", "true"):
                    leaks.append(val)
            if leaks:
                rep.error("gitignore", "导出预设里有 %d 处明文口令/密钥"
                          % len(leaks), "export_presets.cfg",
                          hint="签名口令与私钥不得进版本库；改用环境变量或本地密钥库注入")
            else:
                rep.info("gitignore", "导出预设未发现明文口令", "export_presets.cfg")


@register("importPairing", "资源与导入元数据配对")
def check_import_pairing(ctx):
    rep, spec, idx = ctx.rep, ctx.spec, ctx.index
    if not spec.get("requireImportMeta", True):
        rep.info("importPairing", "按规格设置跳过导入元数据配对检查")
        return
    importables = [r for r in idx.files if os.path.splitext(r)[1].lower() in IMPORTABLE_EXTS]
    meta_paths = set(r for r in idx.files if r.endswith(".import"))
    missing = [r for r in importables if (r + ".import") not in meta_paths]
    missing = ctx.filter_paths("importPairing", missing)
    if missing:
        rep.error("importPairing", "有 %d 个资源缺少导入元数据（前 %d 个: %s）"
                  % (len(missing), min(12, len(missing)), ", ".join(missing[:12])),
                  hint="把资源连同旁边的 .import 文件一起搬运，或在编辑器里重新导入一次")
    else:
        rep.info("importPairing", "%d 个资源与导入元数据配对完整%s"
                 % (len(importables), ctx.ignored_note("importPairing")))
    orphan = sorted(set(r for r in meta_paths if r[:-len(".import")] not in set(idx.files)))
    orphan = ctx.filter_paths("importPairing", orphan)
    if orphan:
        rep.warn("importPairing", "有 %d 个孤儿导入元数据（没有对应资源）: %s"
                 % (len(orphan), ", ".join(orphan[:12])),
                 hint="多半是删了资源没删元数据，可一并删除")


@register("sceneRefs", "res:// 引用是否指向真实文件")
def check_scene_refs(ctx):
    rep, spec = ctx.rep, ctx.spec
    if not spec.get("scanDanglingRefs", True):
        rep.info("sceneRefs", "按规格设置跳过引用检查")
        return
    refs = {}
    for res_path, owners in ctx.text_scan()["resRefs"].items():
        kept = ctx.filter_paths("sceneRefs", owners)
        if kept:
            refs[res_path] = kept
    allow = [glob_to_re(p) for p in spec.get("refAllowlist", [])]
    unresolved = {}
    for res_path, owners in refs.items():
        if any(rx.match(res_path) for rx in allow):
            continue
        if ctx.index.exists(res_to_rel(res_path)):
            continue
        unresolved[res_path] = owners
    if not refs:
        rep.info("sceneRefs", "未发现 res:// 引用（或引用所在文件已被抑制）")
    elif not unresolved:
        rep.info("sceneRefs", "%d 个被引用的资源路径全部存在" % len(refs))
    else:
        involved = sorted({f for v in unresolved.values() for f in v})
        rep.error("sceneRefs", "有 %d 个 res:// 引用指向不存在的文件: %s"
                  % (len(unresolved), ", ".join(sorted(unresolved)[:8])),
                  hint="核对路径拼写与文件是否被移动/删除；确认是动态构造的路径可写入规格 refAllowlist",
                  files=involved)
        if ctx.options.get("emitRefAllowlist"):
            out = ctx.options["emitRefAllowlist"]
            if not os.path.isabs(out):
                out = os.path.abspath(out)
            payload = {
                "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                "projectDir": ctx.project,
                "unresolvedCount": len(unresolved),
                "candidates": [
                    {"resPath": p, "sampleFiles": sorted(set(unresolved[p]))[:5]}
                    for p in sorted(unresolved)
                ],
            }
            try:
                with io.open(out, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
                ctx.ref_allowlist_written = out
            except OSError as exc:
                rep.error("sceneRefs", "引用候选清单写入失败: %s" % exc)
    # 大文件怎么处理（流式 / 超上限未扫描）由 run_checks 的 scanScope 统一汇报，
    # 不再在这里单独报，避免只跑部分检查项时漏报。


@register("extResourceIds", "场景内资源 id 的定义与引用闭合")
def check_ext_resource_ids(ctx):
    rep, idx = ctx.rep, ctx.index
    scan = ctx.text_scan()  # 复用同一次扫描结果，超大场景不再整文件读入
    checked = 0
    undefined_map = {}
    unused_map = {}
    for r in idx.scene_files + idx.resource_files:
        if ctx.skip_if_ignored("extResourceIds", r):
            continue
        checked += 1
        defined = scan["extDefs"].get(r, set())
        used = scan["extUsages"].get(r, set())
        undef = sorted(used - defined)
        if undef:
            undefined_map[r] = undef
        unused = sorted(defined - used)
        if unused:
            unused_map[r] = unused
    if undefined_map:
        files = sorted(undefined_map)
        detail = "; ".join("%s: %s" % (f, ", ".join(undefined_map[f][:4])) for f in files[:5])
        rep.error("extResourceIds", "有 %d 个场景引用了未定义的资源 id: %s"
                  % (len(undefined_map), detail), files=files,
                  hint="场景文件可能被手工改坏或资源被删；用编辑器打开一次通常会自动修复或报出具体节点")
    elif checked:
        rep.info("extResourceIds", "%d 个场景/资源的资源 id 定义与引用闭合" % checked)
    if unused_map:
        total_unused = sum(len(v) for v in unused_map.values())
        rep.warn("extResourceIds", "有 %d 处资源 id 已定义但未被引用（前几个文件: %s）"
                 % (total_unused, ", ".join(sorted(unused_map)[:5])),
                 files=sorted(unused_map), hint="无用引用会拖大包体，可在编辑器里清理")


@register("autoload", "自动加载项路径是否存在")
def check_autoload(ctx):
    rep = ctx.rep
    sections = ctx.config()
    if not sections:
        return
    entries = sections.get("autoload", [])
    if not entries:
        rep.info("autoload", "工程没有自动加载项")
        return
    missing = []
    checked = 0
    for key, raw in entries:
        val = unquote(raw)
        if not val:
            continue
        val = val[1:] if val.startswith("*") else val
        if not val.startswith(RES_PREFIX):
            continue
        checked += 1
        if not ctx.index.exists(res_to_rel(val)):
            missing.append("%s → %s" % (key, val))
    if missing:
        rep.error("autoload", "有 %d 个自动加载项指向不存在的文件: %s"
                  % (len(missing), "; ".join(missing[:6])), CONFIG_FILE,
                  hint="自动加载路径写错会在启动时报错并按顺序中断后续加载；核对路径或先创建对应脚本")
    elif checked:
        rep.info("autoload", "%d 个自动加载项路径均存在" % checked, CONFIG_FILE)


@register("inputMap", "输入动作定义与代码引用一致性")
def check_input_map(ctx):
    rep, idx = ctx.rep, ctx.index
    sections = ctx.config()
    defined = [k for k, _v in sections.get("input", [])]
    duplicates = sorted({k for k in defined if defined.count(k) > 1})
    if duplicates:
        rep.warn("inputMap", "输入动作重复定义（后一条会覆盖前一条）: %s" % ", ".join(duplicates),
                 CONFIG_FILE, hint="同名动作只保留一条，否则改键位时容易改错地方")
    action_set = set(defined)
    used = {}
    for r in idx.gd_files:
        text, _err = ctx.read(r)
        if text is None:
            continue
        for rx in GODOT_ACTION_RES:
            for groups in rx.findall(text):
                names = groups if isinstance(groups, tuple) else (groups,)
                for name in names:
                    if name:
                        used.setdefault(name, []).append(r)
    if used:
        unknown = {a: f for a, f in used.items() if a not in action_set}
        if unknown:
            files = sorted({f for v in unknown.values() for f in v})
            rep.error("inputMap", "代码里引用了未在输入映射中定义的动作: %s"
                      % ", ".join(sorted(unknown)[:8]), files=files,
                      hint="动作名拼错时不会报错，但按键永远没反应；在工程设置里补上定义或改正拼写")
        else:
            rep.info("inputMap", "%d 个被代码引用的动作全部已在输入映射中定义" % len(used))
        unused = sorted(action_set - set(used))
        if unused:
            rep.warn("inputMap", "有 %d 个动作已定义但代码里没有引用: %s"
                     % (len(unused), ", ".join(unused[:10])), CONFIG_FILE,
                     hint="确认是预留给后续功能，否则可从映射中移除")
    if not defined:
        rep.warn("inputMap", "工程没有定义任何输入动作，输入只能靠裸按键判断", CONFIG_FILE,
                 hint="建议在输入映射里定义逻辑动作名，代码只读动作名")
    elif not used:
        rep.info("inputMap", "输入映射共 %d 个动作（代码中未发现动作名引用）" % len(defined))


@register("gdscript", "脚本编码、缩进一致性与括号配平")
def check_gdscript(ctx):
    rep, idx = ctx.rep, ctx.index
    gd_files = ctx.filter_paths("gdscript", idx.gd_files)
    undecodable = []
    mixed_indent = []
    unbalanced = []
    unterminated = []
    too_big = []
    hard = ctx.max_text_read_bytes()
    for r in gd_files:
        full = join_rel(ctx.project, r)
        try:
            size = os.path.getsize(full)
        except OSError as exc:
            ctx.note_read_failure(r, "读取失败: %s" % exc)
            continue
        if size > hard:
            too_big.append("%s（%s）" % (r, human_size(size)))
            continue
        res = scan_gdscript_stream(full)
        if "error" in res:
            ctx.note_read_failure(r, res["error"])
            continue
        if "decode_error" in res:
            undecodable.append(r)
            continue
        if res["tabs"] and res["spaces"]:
            mixed_indent.append("%s（制表符缩进 %d 行 / 空格缩进 %d 行）"
                                % (r, res["tabs"], res["spaces"]))
        if res["unterminated"]:
            unterminated.append(r)
            continue
        if res["unbalanced"]:
            unbalanced.append(r)
    if undecodable:
        rep.error("gdscript", "以下脚本不是合法 UTF-8: %s" % ", ".join(undecodable[:10]),
                  files=undecodable)
    if mixed_indent:
        rep.error("gdscript", "以下脚本混用了制表符与空格缩进（GDScript 会直接解析失败）: %s"
                  % "; ".join(mixed_indent[:6]), files=[x.split("（")[0] for x in mixed_indent],
                  hint="全工程统一用制表符或统一用空格，改完重新跑一次确认报错位置消失")
    if unterminated:
        rep.warn("gdscript", "以下脚本存在未闭合的字符串，括号配平无法判断（先修这个）: %s"
                 % ", ".join(unterminated[:10]), files=unterminated)
    if unbalanced:
        rep.warn("gdscript", "以下脚本括号可能不配平（建议人工确认）: %s" % ", ".join(unbalanced[:10]),
                 files=unbalanced)
    if too_big:
        rep.warn("gdscript", "有 %d 个脚本超过单文件硬上限 %d MB，本轮未做缩进与括号校验: %s"
                 % (len(too_big), hard // 1024 // 1024, "; ".join(too_big[:5])),
                 files=[x.split("（")[0] for x in too_big],
                 hint="调高规格里的 maxTextReadMB 可把脚本纳入校验；在此之前它们处于未校验状态")
    if gd_files:
        rep.info("gdscript", "检查了 %d 个脚本%s"
                 % (len(gd_files) - len(too_big), ctx.ignored_note("gdscript")))


@register("traceability", "设计冻结清单的引用覆盖率")
def check_traceability(ctx):
    rep, spec = ctx.rep, ctx.spec
    freeze = load_freeze(ctx)
    path = freeze["path"]
    if freeze["error"]:
        if spec.get("requireFrozenDesign"):
            rep.error("traceability", freeze["error"],
                      hint="阶段一收尾时必须产出设计冻结清单，阶段二才允许开工")
        elif freeze.get("explicit"):
            rep.warn("traceability", "%s（--freeze 指定的清单不可用，本轮未做可追溯性检查）"
                     % freeze["error"], hint="核对 --freeze 的路径；文件不存在时请先产出设计冻结清单")
        else:
            rep.info("traceability", "未提供设计冻结清单，跳过可追溯性检查（加 --freeze 启用）")
        return
    if path is None:
        rep.info("traceability", "未提供设计冻结清单，跳过可追溯性检查（加 --freeze 启用）")
        return
    data = freeze["data"]
    status = str(data.get("status", "")).strip().lower()
    items = []
    bad_items = 0
    for it in data.get("items", []):
        if not isinstance(it, dict) or not str(it.get("id", "")).strip():
            bad_items += 1
            continue
        items.append({
            "id": str(it["id"]).strip(),
            "name": str(it.get("name", "")).strip(),
            "type": str(it.get("type", "")).strip(),
            "confirmed": bool(it.get("confirmed", False)),
        })
    if bad_items:
        rep.error("traceability", "设计冻结清单有 %d 个条目缺少 id" % bad_items, path)
    id_counts = {}
    for it in items:
        id_counts[it["id"]] = id_counts.get(it["id"], 0) + 1
    dup_ids = sorted([x for x, c in id_counts.items() if c > 1])
    if dup_ids:
        rep.error("traceability", "设计冻结清单存在重复编号: %s（编号一经使用不得复用，重复会让覆盖率统计失真）"
                  % ", ".join(dup_ids[:10]), path=path,
                  hint="给重复的条目分配新编号，或把它们合并成一条")
    if not items:
        rep.error("traceability", "设计冻结清单 items 为空，无法做可追溯性检查", path)
        return
    if status != "frozen":
        if spec.get("requireFrozenDesign"):
            rep.error("traceability", "设计冻结清单状态为 %s，未冻结不允许进入工程阶段"
                      % (status or "空"), path,
                      hint="阶段一确认完成后把 status 改为 frozen，并记录确认日期")
        else:
            rep.warn("traceability", "设计冻结清单状态为 %s，尚未冻结" % (status or "空"), path)

    frozen_ids = {i["id"] for i in items}
    confirmed_ids = {i["id"] for i in items if i["confirmed"]}
    unconfirmed = sorted(frozen_ids - confirmed_ids)
    trace = ctx.text_scan()["traceRefs"]
    referenced = set(trace.keys())

    unknown = sorted(referenced - frozen_ids)
    if unknown:
        shown = ["%s（出现在 %s）" % (u, trace[u][0]) for u in unknown[:8]]
        unknown_files = sorted({f for u in unknown for f in trace[u]})
        rep.error("traceability", "工程引用了不在冻结清单中的需求编号: %s" % "; ".join(shown),
                  hint="要么补齐冻结清单条目，要么修正脚本/资源里写错的编号", files=unknown_files)
    uncovered = sorted(confirmed_ids - referenced)
    if uncovered:
        rep.warn("traceability", "有 %d 个已确认条目在工程中未被任何文件引用（覆盖缺口）: %s"
                 % (len(uncovered), ", ".join(uncovered[:10])),
                 hint="在对应脚本或资源里加一行标记，如 # @trace MECH-001")
    if unconfirmed:
        rep.warn("traceability", "有 %d 个条目尚未确认，不应据此开发: %s"
                 % (len(unconfirmed), ", ".join(unconfirmed[:10])), path)
    total = len(confirmed_ids)
    covered = len(confirmed_ids & referenced)
    ratio = (100.0 * covered / total) if total else 0.0
    rep.info("traceability", "冻结条目 %d 个（已确认 %d），工程引用覆盖率 %d/%d = %.0f%%"
             % (len(items), total, covered, total, ratio), path)


@register("absolutePaths", "文本资产中的机器绝对路径")
def check_absolute_paths(ctx):
    rep, spec = ctx.rep, ctx.spec
    if not spec.get("scanAbsolutePaths", True):
        rep.info("absolutePaths", "按规格设置跳过绝对路径扫描")
        return
    scan = ctx.text_scan()
    hits = ctx.filter_paths("absolutePaths", scan["absHits"])
    if hits:
        rep.warn("absolutePaths", "以下文件疑似含机器绝对路径（换机后会失效）: %s"
                 % ", ".join(sorted(hits)[:10]),
                 hint="改为工程内相对引用；绝对路径在别人机器上一定失效", files=sorted(hits))
    else:
        rep.info("absolutePaths", "未发现机器绝对路径%s" % ctx.ignored_note("absolutePaths"))


@register("checkLog", "脚本检查/构建日志解析")
def check_check_log(ctx):
    rep, spec = ctx.rep, ctx.spec
    log_path = ctx.options.get("checkLog") or spec.get("checkLogPath") or ""
    if not log_path:
        rep.info("checkLog", "未提供日志，跳过（加 --check-log 可校验脚本检查或构建结果）")
        return
    if not os.path.isabs(log_path):
        log_path = os.path.abspath(log_path)
    if not os.path.isfile(log_path):
        rep.error("checkLog", "日志文件不存在: %s" % log_path)
        return
    errors = []
    error_count = 0
    warning_count = 0
    line_no = 0
    try:
        # 逐行流式读取，且只保留少量样本：日志可达上百 MB
        with io.open(log_path, "r", encoding="utf-8-sig", errors="replace") as fh:
            for line in fh:
                line_no += 1
                s = line.strip()
                if not s:
                    continue
                if any(rx.search(s) for rx in SCRIPT_ERROR_RES):
                    error_count += 1
                    if len(errors) < 20:
                        errors.append("第 %d 行: %s" % (line_no, s[:200]))
                    continue
                if LOG_WARN_RE.search(s):
                    warning_count += 1
    except OSError as exc:
        rep.error("checkLog", "日志无法读取: %s" % exc)
        return
    if error_count:
        for e in errors[:10]:
            rep.error("checkLog", e)
        if error_count > 10:
            rep.error("checkLog", "另有 %d 条错误未展开" % (error_count - 10))
    else:
        rep.info("checkLog", "未在日志中发现脚本错误（解析 %s）" % os.path.basename(log_path))
    if warning_count:
        rep.info("checkLog", "日志中有 %d 条警告（未计入失败）" % warning_count)


def emit_read_failures(ctx):
    """读取失败的文件必须显式汇报：「没读到」不等于「没问题」。"""
    if not ctx.read_failures:
        return
    files = sorted(ctx.read_failures)
    detail = "; ".join("%s（%s）" % (f, ctx.read_failures[f]) for f in files[:5])
    ctx.rep.warn(
        "readability",
        "有 %d 个文件无法读取，其内容本轮未被校验（常见原因：被编辑器或其他进程占用）: %s"
        % (len(files), detail),
        hint="关闭占用该文件的程序后重跑；这些文件不在本轮结论里，不等于它们没问题",
        files=files,
    )


def emit_scan_notices(ctx):
    """把「大文件是怎么处理的」如实说出来：流式扫描是提示，超上限跳过是警告——都不静默。"""
    scan = ctx._text_scan
    if scan is None:
        return
    if scan["streamed"]:
        biggest = max(size for _f, size in scan["streamed"])
        ctx.rep.info(
            "scanScope",
            "有 %d 个文本资产超过流式阈值，已按逐行流式方式扫描（结果与整文件读取等效，"
            "内存占用与文件体积无关；最大 %s）: %s"
            % (len(scan["streamed"]), human_size(biggest),
               ", ".join(f for f, _s in scan["streamed"][:5])))
    if scan["tooBig"]:
        files = [f for f, _s in scan["tooBig"]]
        biggest = max(size for _f, size in scan["tooBig"])
        ctx.rep.warn(
            "scanScope",
            "有 %d 个文件超过单文件硬上限 %d MB，本轮未读取其内容（未校验；最大 %s）: %s"
            % (len(files), ctx.max_text_read_bytes() // 1024 // 1024,
               human_size(biggest), ", ".join(files[:5])),
            hint="这些文件里的引用、标记与路径都不会被检查；确认确实是超大资源后，"
                 "可调高规格里的 maxTextReadMB",
            files=files)


def run_checks(ctx, checks):
    for entry in checks:
        entry["fn"](ctx)
    emit_read_failures(ctx)
    emit_scan_notices(ctx)


@register("assetSpec", "资源清单规格与预算核对")
def check_asset_spec(ctx):
    rep, spec = ctx.rep, ctx.spec
    if not spec.get("checkAssetSpec", True):
        rep.info("assetSpec", "按规格设置跳过资源清单核对")
        return
    manifest = load_asset_manifest(ctx)
    if manifest["error"] == "skipped":
        rep.info("assetSpec", "按规格设置跳过资源清单核对")
        return
    if manifest["error"]:
        if not manifest["exists"]:
            if manifest["explicit"]:
                rep.warn("assetSpec", "%s（规格里指定的路径不可用，本轮未做资源规格核对）"
                         % manifest["error"], hint="核对 assetManifest 路径，或先按模板产出一份资源清单")
            else:
                rep.info("assetSpec", "未提供资源清单，跳过规格核对（默认位置 %s）"
                         % DEFAULT_SPEC["assetManifest"])
        else:
            # 文件在、但内容不可用：不能说成「未提供」，否则人会往错方向查
            rep.error("assetSpec", "资源清单存在但无法使用：%s（本轮未做资源规格核对）"
                      % manifest["error"], path=manifest["path"],
                      hint="按模板修正清单字段；在修正前资源规格处于未校验状态")
        return

    data = manifest["data"]
    rules = data["rules"]
    asset_files = [r for r in ctx.index.files
                   if os.path.splitext(r)[1].lower() in IMPORTABLE_EXTS]
    covered = set()
    probed = 0
    sized_rules = 0
    not_counted = 0
    total_mb = 0.0

    for rule in rules:
        rx = glob_to_re(rule["glob"])
        raw_matched = sorted([f for f in asset_files if rx.match(f)])
        matched = ctx.filter_paths("assetSpec", raw_matched)
        # 覆盖判定与数量核对按工程实际文件走；命名与尺寸校验只看未被抑制的文件
        covered.update(raw_matched)
        name = str(rule.get("name")).strip()
        if not raw_matched:
            if rule.get("required"):
                rep.error("assetSpec", "必需资源缺失：规则「%s」（%s）没有匹配到任何文件"
                          % (name, rule["glob"]), hint="确认资源已产出并放在该目录下")
            else:
                rep.warn("assetSpec", "规则「%s」（%s）没有匹配到任何文件" % (name, rule["glob"]))
            continue
        if not matched:
            # 命中文件已被规格整体抑制：数量与规格都不判，抑制条数另有汇报
            continue

        total_raw = len(raw_matched)
        min_c = rule.get("minCount")
        max_c = rule.get("maxCount")
        if isinstance(min_c, int) and total_raw < min_c:
            rep.error("assetSpec", "资源数量不足：规则「%s」要求至少 %d 个，工程内实际 %d 个"
                      % (name, min_c, total_raw), files=raw_matched)
        if isinstance(max_c, int) and total_raw > max_c:
            rep.warn("assetSpec", "资源数量超出上限：规则「%s」最多 %d 个，工程内实际 %d 个"
                     "（可能有未清理的废弃资源）" % (name, max_c, total_raw), files=raw_matched)

        suppressed = "" if total_raw == len(matched) else \
            "（另有 %d 个已被规格抑制，未做规格校验）" % (total_raw - len(matched))
        naming = rule.get("naming")
        if naming:
            nrx = re.compile(naming)
            bad_name = [f for f in matched
                        if not nrx.match(os.path.splitext(os.path.basename(f))[0])]
            if bad_name:
                rep.error("assetSpec", "命名不符合规范：规则「%s」要求匹配 %s，有 %d 个不符合: %s%s"
                          % (name, naming, len(bad_name), ", ".join(bad_name[:6]), suppressed),
                          files=bad_name,
                          hint="统一改名并在工程里重新指派引用，直接改名会丢引用")

        if not any(k in rule for k in ("maxSize", "minSize", "powerOfTwo", "bytesPerPixel")):
            not_counted += total_raw
            continue
        sized_rules += 1

        bpp = int(rule.get("bytesPerPixel", 4))
        max_size = rule.get("maxSize")
        min_size = rule.get("minSize")
        pow2 = bool(rule.get("powerOfTwo", False))
        too_big = []
        too_small = []
        not_pow2 = []
        unreadable = []
        for f in matched:
            w, h, why = probe_image_size(join_rel(ctx.project, f))
            if w is None:
                unreadable.append("%s（%s）" % (f, why))
                continue
            probed += 1
            total_mb += estimate_texture_mb(w, h, bpp)
            if max_size and (w > max_size[0] or h > max_size[1]):
                too_big.append((f, w, h))
            if min_size and (w < min_size[0] or h < min_size[1]):
                too_small.append((f, w, h))
            if pow2 and not (is_power_of_two(w) and is_power_of_two(h)):
                not_pow2.append((f, w, h))

        def fmt(items):
            return ", ".join("%s(%dx%d)" % (p, _w, _h) for p, _w, _h in items[:6])

        if too_big:
            rep.error("assetSpec", "尺寸超出上限：规则「%s」限 %dx%d，以下超出: %s"
                      % (name, max_size[0], max_size[1], fmt(too_big)),
                      files=[p for p, _w, _h in too_big],
                      hint="降尺寸或改由程序化缩放，超大贴图会直接顶爆内存预算")
        if too_small:
            rep.warn("assetSpec", "尺寸低于下限：规则「%s」要求不小于 %dx%d，以下不足: %s"
                     % (name, min_size[0], min_size[1], fmt(too_small)),
                     files=[p for p, _w, _h in too_small])
        if not_pow2:
            rep.warn("assetSpec", "尺寸不是 2 的幂：规则「%s」要求 2 的幂，以下不符合: %s"
                     % (name, fmt(not_pow2)), files=[p for p, _w, _h in not_pow2],
                     hint="非 2 的幂会阻止压缩与多级渐远生成，长期看更占内存")
        if unreadable:
            rep.warn("assetSpec", "规则「%s」有 %d 个资源无法读取真实尺寸，本轮未校验其尺寸与内存: %s"
                     % (name, len(unreadable), "; ".join(unreadable[:5])),
                     hint="该格式暂不支持解析；这些资源不计入内存估算，也不要当成已通过")

    uncovered = sorted(set(asset_files) - covered)
    uncovered = ctx.filter_paths("assetSpec", uncovered)
    if uncovered:
        rep.info("assetSpec", "有 %d 个资源未纳入任何清单规则（未做规格核对）: %s"
                 % (len(uncovered), ", ".join(uncovered[:8])))

    budget = data.get("budget") or {}
    limit = budget.get("textureMemoryMB")
    scope = "口径：仅统计 %d 条声明了尺寸字段的规则命中的 %d 个资源" % (sized_rules, probed)
    if not_counted:
        scope += "，另有 %d 个资源因所属规则未声明尺寸字段未计入" % not_counted
    scope += "；按未压缩字节数 × 多级渐远 %.2f 估算，仅作量级参考" % MIPMAP_FACTOR
    if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
        if total_mb > limit:
            rep.warn("assetSpec", "贴图内存估算 %.1f MB 超出预算 %.1f MB（%s）"
                     % (total_mb, limit, scope),
                     hint="先降尺寸或改压缩格式；需要严格门禁加 --fail-on-warn")
        else:
            rep.info("assetSpec", "贴图内存估算 %.1f MB / 预算 %.1f MB（%s）"
                     % (total_mb, limit, scope))
    else:
        rep.info("assetSpec", "已核对 %d 条规则，贴图内存估算 %.1f MB（清单未声明预算；%s）"
                 % (len(rules), total_mb, scope))


# ------------------------------------------------------------------ 基线

def item_tokens(item):
    files = item.get("files") or []
    if files:
        return ["%s|%s|%s" % (item["check"], item["level"], f) for f in sorted(set(files))]
    msg = re.sub(r"\d+", "#", item.get("message", ""))[:200]
    return ["%s|%s|%s" % (item["check"], item["level"], msg)]


def collect_tokens(rep):
    """只把「要处理的问题」计入基线指纹；info 级是过程说明，不该影响基线统计。"""
    toks = set()
    for it in rep.items:
        if it["level"] == INFO:
            continue
        toks.update(item_tokens(it))
    return toks


def load_baseline(path, rep):
    if not os.path.isfile(path):
        rep.error("baseline", "基线文件不存在: %s" % path)
        return None
    raw, exc = try_read_bytes(path)
    if exc is not None:
        rep.error("baseline", "基线文件无法读取: %s" % exc)
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        rep.error("baseline", "基线文件不是合法 UTF-8（%s）" % e)
        return None
    try:
        data = json.loads(text)
    except ValueError as exc:
        rep.error("baseline", "基线文件不是合法 JSON: %s" % exc)
        return None
    toks = data.get("tokens") if isinstance(data, dict) else data
    if not isinstance(toks, list) or not all(isinstance(t, str) for t in toks):
        rep.error("baseline", "基线文件缺少 tokens 字符串数组")
        return None
    return set(toks)


def apply_baseline(rep, base_tokens):
    cur = collect_tokens(rep)
    new_tokens = cur - base_tokens
    resolved = base_tokens - cur
    for it in rep.items:
        if it["level"] == INFO:
            it["isNew"] = False
            continue
        it["isNew"] = any(t in new_tokens for t in item_tokens(it))
    return {
        "newTokens": len(new_tokens),
        "resolvedTokens": len(resolved),
        "persistedTokens": len(cur & base_tokens),
        "newErrors": len([i for i in rep.items if i["level"] == ERROR and i.get("isNew")]),
        "persistedErrors": len([i for i in rep.items if i["level"] == ERROR and not i.get("isNew")]),
        "newWarnings": len([i for i in rep.items if i["level"] == WARN and i.get("isNew")]),
        "persistedWarnings": len([i for i in rep.items if i["level"] == WARN and not i.get("isNew")]),
    }


def save_baseline(path, rep):
    toks = sorted(collect_tokens(rep))
    payload = {"generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
               "scriptVersion": SCRIPT_VERSION, "tokenCount": len(toks), "tokens": toks}
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
    return len(toks)


# ------------------------------------------------------------------ 呈现

def print_report(project_dir, rep, fail_on_warn=False, title="Godot 工程自检",
                 baseline=None, extra_lines=()):
    print("===== %s =====" % title)
    print("工程目录: %s" % project_dir)
    print()
    icons = {ERROR: "[错误]", WARN: "[警告]", INFO: "[通过]"}
    for level in (ERROR, WARN, INFO):
        for item in [i for i in rep.items if i["level"] == level]:
            suffix = ""
            if baseline is not None and level != INFO:
                suffix = "（新增）" if item.get("isNew") else "（遗留）"
            print("%s %s%s: %s" % (icons[level], item["check"], suffix, item["message"]))
            if item.get("hint"):
                print("      → %s" % item["hint"])
    print()
    if baseline is None:
        print("错误 %d 项 / 警告 %d 项" % (len(rep.errors()), len(rep.warnings())))
        blocked = bool(rep.errors()) or (fail_on_warn and bool(rep.warnings()))
    else:
        print("错误 %d 项（新增 %d / 遗留 %d） / 警告 %d 项（新增 %d / 遗留 %d）"
              % (len(rep.errors()), baseline["newErrors"], baseline["persistedErrors"],
                 len(rep.warnings()), baseline["newWarnings"], baseline["persistedWarnings"]))
        print("基线对比: 新增指纹 %d 个 / 已修复 %d 个 / 历史遗留 %d 个"
              % (baseline["newTokens"], baseline["resolvedTokens"], baseline["persistedTokens"]))
        blocked = baseline["newErrors"] > 0 or (fail_on_warn and baseline["newWarnings"] > 0)
    for line in extra_lines:
        if line:
            print(line)
    print("结论: %s" % ("未通过" if blocked else "通过"))
    return blocked


# ------------------------------------------------------------------ init-spec

def write_init_spec(project_dir):
    sub_dirs = []
    for name in sorted(os.listdir(project_dir)):
        full = os.path.join(project_dir, name)
        if os.path.isdir(full) and name not in SKIP_DIR_NAMES and not name.startswith("."):
            sub_dirs.append(name)
    required = list(sub_dirs) if sub_dirs else ["scenes", "scripts"]
    common = ["assets", "resources", "scenes", "scripts", "addons", "docs"]
    recommended = [d for d in common if d not in required]
    return {
        "requiredDirs": required,
        "recommendedDirs": recommended,
        "requiredFiles": [CONFIG_FILE],
        "requireImportMeta": True,
        "scanAbsolutePaths": True,
        "scanDanglingRefs": True,
        "refAllowlist": [],
        "checkAssetSpec": True,
        "assetManifest": "docs/asset-manifest.json",
        "largeFileScanMB": 4,
        "maxTextReadMB": 256,
        "requireFrozenDesign": False,
        "traceMarker": "@trace",
        "checkLogPath": "",
        "ignore": [],
    }


# ------------------------------------------------------------------ 自检夹具

GOOD_CONFIG = """config_version=5

[application]

config/name="DemoGame"
run/main_scene="res://scenes/main.tscn"
config/features=PackedStringArray("4.3", "Forward Plus")

[autoload]

GameState="*res://scripts/game_state.gd"

[display]

window/size/viewport_width=1280
window/size/viewport_height=720

[input]

move_left={
"deadzone": 0.2,
"events": []
}
move_right={
"deadzone": 0.2,
"events": []
}
jump={
"deadzone": 0.2,
"events": []
}
"""

BROKEN_CONFIG_EXTRA = """
"""

MAIN_SCENE = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/main.gd" id="1_main"]

[node name="Main" type="Node2D"]
script = ExtResource("1_main")
"""

MAIN_GD = """extends Node2D

# @trace MECH-001, SIG-001
const SPEED := 120.0


func _ready() -> void:
\tprint("main ready")


func _physics_process(delta: float) -> void:
\tposition.x += SPEED * delta
"""

GAME_STATE_GD = """extends Node

# @trace NUM-001

var score: int = 0
"""

PLAYER_GD = """extends Node2D

# @trace SCENE-001

func _process(delta: float) -> void:
\tvar dir := Input.get_axis("move_left", "move_right")
\tif Input.is_action_just_pressed("jump"):
\t\tprint(dir, delta)
"""

BALANCE_TRES = """[gd_resource type="Resource" load_steps=2 format=3]

[ext_resource type="Script" path="res://scripts/balance.gd" id="1_bal"]

[resource]
script = ExtResource("1_bal")
value = 10
"""

BALANCE_GD = """extends Resource

# @trace NUM-001

@export var value: int = 10
"""

FOLDER_IGNORE = """.godot/
export_presets.cfg
"""

CLEAN_PRESETS = """[preset.0]

name="Windows Desktop"
platform="Windows Desktop"
runnable=true
export_filter="all_resources"
"""

FREEZE_TEMPLATE = {
    "version": 1,
    "status": "frozen",
    "frozenAt": "2026-09-29",
    "project": "DemoGame",
    "items": [
        {"id": "MECH-001", "type": "mechanic", "name": "核心循环", "confirmed": True},
        {"id": "NUM-001", "type": "numeric", "name": "伤害公式", "confirmed": True},
        {"id": "SCENE-001", "type": "scene", "name": "战斗场景节点树", "confirmed": True},
        {"id": "SIG-001", "type": "signal", "name": "血条刷新信号", "confirmed": True},
    ],
}


ASSET_MANIFEST = {
    "version": 1,
    "budget": {"textureMemoryMB": 64},
    "rules": [
        {"name": "角色贴图", "glob": "assets/*.png", "naming": "^[a-z0-9_]+$",
         "maxSize": [2048, 2048], "bytesPerPixel": 4, "required": True, "minCount": 1},
        {"name": "音效", "glob": "assets/*.wav", "required": True, "minCount": 1},
        {"name": "图标", "glob": "assets/icons/*", "powerOfTwo": True, "maxSize": [256, 256]},
    ],
}


def make_png(width, height):
    """构造只含文件头的 PNG（够尺寸探测使用，无需真实像素数据）。"""
    import struct
    import zlib
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    chunk = struct.pack(">I", 13) + b"IHDR" + ihdr + \
        struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk


def build_fixture(root, broken=False, with_freeze=False, freeze_status="frozen"):
    def w(rel_path, content):
        full = join_rel(root, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with io.open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return full

    def wb(rel_path, data):
        full = join_rel(root, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with io.open(full, "wb") as fh:
            fh.write(data)
        return full

    def add_asset(rel_path, data):
        wb(rel_path, data)
        w(rel_path + ".import", "[remap]\npath=\"res://.godot/imported/%s\"\n"
          % os.path.basename(rel_path))

    for d in ("scenes", "scripts", "assets", "assets/icons", "resources",
              f"{IMPORT_CACHE_DIR}/editor"):
        os.makedirs(join_rel(root, d), exist_ok=True)

    w(CONFIG_FILE, GOOD_CONFIG)
    w(GITIGNORE_FILE, FOLDER_IGNORE)
    w("export_presets.cfg", CLEAN_PRESETS)
    w(f"{IMPORT_CACHE_DIR}/editor/project_metadata.cfg", "[editor]\nrecent_scenes=[]\n")
    w("scenes/main.tscn", MAIN_SCENE)
    add_asset("assets/hero.png", make_png(512, 512))
    add_asset("assets/sfx_jump.wav", b"RIFF0000WAVEfmt ")
    add_asset("assets/icons/icon_play.png", make_png(128, 128))
    w("docs/asset-manifest.json", json.dumps(ASSET_MANIFEST, ensure_ascii=False, indent=2))
    w("resources/balance.tres", BALANCE_TRES)
    w("scripts/main.gd", MAIN_GD)
    w("scripts/game_state.gd", GAME_STATE_GD)
    w("scripts/player.gd", PLAYER_GD)
    w("scripts/balance.gd", BALANCE_GD)

    if with_freeze:
        freeze = json.loads(json.dumps(FREEZE_TEMPLATE))
        freeze["status"] = freeze_status
        if broken:
            freeze["items"].append({"id": "UI-001", "type": "ui",
                                    "name": "主界面信息架构", "confirmed": False})
        w("docs/design-freeze.json", json.dumps(freeze, ensure_ascii=False, indent=2))

    if not broken:
        return

    # 14) 资源规格违规：命名不合规、尺寸超限、不是 2 的幂、格式无法读取、预算超限
    add_asset("assets/BAD_Name.png", make_png(256, 256))
    add_asset("assets/huge.png", make_png(4096, 4096))
    add_asset("assets/icons/odd_icon.png", make_png(96, 96))
    add_asset("assets/icons/unknown.tga", b"\x00\x00\x02\x00" + b"\x00" * 20)
    broken_manifest = json.loads(json.dumps(ASSET_MANIFEST))
    broken_manifest["budget"] = {"textureMemoryMB": 1}
    w("docs/asset-manifest.json", json.dumps(broken_manifest, ensure_ascii=False, indent=2))
    # 1) 主场景未设置
    w(CONFIG_FILE, GOOD_CONFIG.replace('run/main_scene="res://scenes/main.tscn"\n', ""))
    # 2) 忽略文件没忽略缓存
    w(GITIGNORE_FILE, "# nothing ignored yet\n")
    # 3) 导出预设里有明文口令
    w("export_presets.cfg", CLEAN_PRESETS + '\nkeystore/release_password="plainsecret"\n')
    # 4) 资源缺少导入元数据
    w("assets/solo.png", "PNGDATA\n")
    # 5) 孤儿导入元数据
    w("assets/ghost.png.import", "[remap]\npath=\"res://.godot/imported/ghost.png-2.ctex\"\n")
    # 6) res:// 引用指向不存在的文件 + 未定义的资源 id
    w("scenes/main.tscn",
      MAIN_SCENE.replace('[node name="Main" type="Node2D"]',
                         '[ext_resource type="Texture2D" path="res://assets/missing.png" id="2_miss"]\n\n'
                         '[node name="Main" type="Node2D"]\n'
                         'texture = ExtResource("9_nope")'))
    # 7) 自动加载指向不存在的文件
    w(CONFIG_FILE, GOOD_CONFIG.replace('GameState="*res://scripts/game_state.gd"',
                                       'GameState="*res://scripts/nope.gd"'))
    # 8) 代码引用了未定义的动作
    w("scripts/player.gd", PLAYER_GD + '\nfunc _fly() -> void:\n\tInput.is_action_pressed("fly")\n')
    # 9) 缩进混用
    w("scripts/mixed.gd", "extends Node\n\n\nfunc _ready() -> void:\n\tprint(1)\n    print(2)\n")
    # 10) 绝对路径残留
    w("scripts/leak.gd", 'extends Node\n\nvar p := "C:/Users/someone/proj"\n')
    # 11) 括号不配平
    w("scripts/brace.gd", "extends Node\n\nfunc _ready() -> void:\n\tprint(1\n")
    # 12) 引用了不在冻结清单里的编号
    w("scripts/trace_bad.gd", "extends Node\n\n# @trace MECH-999\n\nvar x := 1\n")
    # 13) 输入动作重复定义
    w(CONFIG_FILE, GOOD_CONFIG.replace('jump={\n"deadzone": 0.2,\n"events": []\n}',
                                       'jump={\n"deadzone": 0.2,\n"events": []\n}\njump={\n"deadzone": 0.3,\n"events": []\n}')
      .replace('GameState="*res://scripts/game_state.gd"', 'GameState="*res://scripts/nope.gd"')
      .replace('run/main_scene="res://scenes/main.tscn"\n', ""))


SAMPLE_LOG = (
    "Godot Engine v4.x\n"
    "SCRIPT ERROR: Parse Error: Identifier \"Bar\" not declared in the current scope.\n"
    "          at: GDScript::reload (res://scripts/foo.gd:12)\n"
    "WARNING: Integer division, decimal part will be discarded.\n"
    "ERROR: Cannot open file 'res://scripts/missing.gd'.\n"
)


# ------------------------------------------------------------------ 自检

def _silent(func, *args, **kwargs):
    buf = io.StringIO()
    with redirect_stdout(buf):
        return func(*args, **kwargs)


def _capture(func, *args, **kwargs):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = func(*args, **kwargs)
    return code, buf.getvalue()


def _spec_file(tmp, name, payload):
    path = os.path.join(tmp, name)
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False))
    return path


def selftest():
    tmp = tempfile.mkdtemp(prefix="godot_check_selftest_")
    failures = []

    def expect(cond, msg):
        if not cond:
            failures.append(msg)

    try:
        # 1. 正常工程零误报
        good = os.path.join(tmp, "Good")
        build_fixture(good, with_freeze=True)
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep), list(CHECKS))
        expect(not rep.errors(), "正常工程被误报错误：%s" % rep.errors()[:3])
        expect(not rep.warnings(), "正常工程被误报警告：%s" % rep.warnings()[:3])
        good_freeze = os.path.join(good, "docs/design-freeze.json")
        expect(_silent(main, [good, "--freeze", good_freeze]) == EXIT_OK, "正常工程退出码不是 0")
        expect(_silent(main, [good, "--freeze", good_freeze, "--fail-on-warn"]) == EXIT_OK,
               "正常工程在严格模式下被误判")

        # 2. 异常工程：错误级与警告级都要命中
        bad = os.path.join(tmp, "Bad")
        build_fixture(bad, broken=True, with_freeze=True)
        bad_freeze = os.path.join(bad, "docs/design-freeze.json")
        rep = Report()
        run_checks(Context(bad, dict(DEFAULT_SPEC), rep, {"freeze": bad_freeze}), list(CHECKS))
        err_checks = {i["check"] for i in rep.errors()}
        warn_checks = {i["check"] for i in rep.warnings()}
        need_err = {"projectConfig", "gitignore", "importPairing", "sceneRefs",
                    "extResourceIds", "autoload", "inputMap", "gdscript",
                    "traceability", "assetSpec"}
        need_warn = {"absolutePaths"}
        expect(not (need_err - err_checks), "异常工程未捕获错误级检查: %s" % sorted(need_err - err_checks))
        expect(not (need_warn - warn_checks), "异常工程未捕获警告级检查: %s" % sorted(need_warn - warn_checks))
        expect(_silent(main, [bad, "--freeze", bad_freeze]) == EXIT_FINDINGS, "异常工程退出码不是 1")

        # 2b. 资源清单规格核对
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep),
                   [c for c in CHECKS if c["name"] == "assetSpec"])
        expect(not rep.errors(), "正常工程资源清单被误报错误: %s" % rep.errors())
        expect(not rep.warnings(), "正常工程资源清单被误报警告: %s" % rep.warnings())
        rep = Report()
        run_checks(Context(bad, dict(DEFAULT_SPEC), rep),
                   [c for c in CHECKS if c["name"] == "assetSpec"])
        msgs = " | ".join(i["message"] for i in rep.items)
        expect(any("命名不符合规范" in i["message"] for i in rep.errors()), "命名违规未被检出")
        expect(any("尺寸超出上限" in i["message"] for i in rep.errors()), "尺寸超限未被检出")
        expect(any("不是 2 的幂" in i["message"] for i in rep.warnings()), "非 2 的幂未被检出")
        expect(any("无法读取真实尺寸" in i["message"] for i in rep.warnings()),
               "不可解析格式未被如实标注（可能被当成已通过）")
        expect(any("超出预算" in i["message"] for i in rep.warnings()), "预算超限未被检出")
        expect("4096x4096" in msgs and "96x96" in msgs, "尺寸数值未出现在结论里")

        no_asset = os.path.join(tmp, "NoAsset")
        build_fixture(no_asset)
        os.remove(join_rel(no_asset, "assets/sfx_jump.wav"))
        os.remove(join_rel(no_asset, "assets/sfx_jump.wav.import"))
        rep = Report()
        run_checks(Context(no_asset, dict(DEFAULT_SPEC), rep),
                   [c for c in CHECKS if c["name"] == "assetSpec"])
        expect(any("必需资源缺失" in i["message"] for i in rep.errors()), "必需资源缺失未被检出")

        no_manifest = os.path.join(tmp, "NoManifest")
        build_fixture(no_manifest)
        os.remove(join_rel(no_manifest, "docs/asset-manifest.json"))
        code, out = _capture(main, [no_manifest, "--only", "assetSpec"])
        expect("未提供资源清单" in out, "清单缺失时应明确提示跳过而不是静默")
        expect(code == EXIT_OK, "清单缺失不应判失败，实际 %s" % code)
        code, out = _capture(main, [good, "--only", "assetSpec", "--spec",
                                    _spec_file(tmp, "am.json",
                                               {"assetManifest": "docs/nope.json"})])
        expect("未提供资源清单" not in out, "清单路径写错被报成「未提供」")
        expect("不存在" in out, "清单路径写错时未说明原因")
        expect(_silent(main, [good, "--only", "assetSpec", "--spec",
                              _spec_file(tmp, "am_bad.json", {"assetManifest": 5})]) == EXIT_USAGE,
               "清单路径类型非法未被拦下")

        # 2c. 图片尺寸探测（零依赖，只读文件头）
        probe_dir = os.path.join(tmp, "probe")
        os.makedirs(probe_dir, exist_ok=True)

        def probe(name, data):
            p = os.path.join(probe_dir, name)
            with io.open(p, "wb") as fh:
                fh.write(data)
            return probe_image_size(p)

        expect(probe("a.png", make_png(512, 256))[:2] == (512, 256), "PNG 尺寸解析错误")
        gif = b"GIF89a" + (64).to_bytes(2, "little") + (32).to_bytes(2, "little") + b"\x00" * 10
        expect(probe("a.gif", gif)[:2] == (64, 32), "GIF 尺寸解析错误")
        bmp = b"BM" + b"\x00" * 16 + (300).to_bytes(4, "little", signed=True) + \
            (200).to_bytes(4, "little", signed=True) + b"\x00" * 8
        expect(probe("a.bmp", bmp)[:2] == (300, 200), "BMP 尺寸解析错误")
        jpeg = b"\xff\xd8\xff\xc0" + (11).to_bytes(2, "big") + b"\x08" + \
            (240).to_bytes(2, "big") + (320).to_bytes(2, "big") + b"\x03" + b"\x00" * 8
        expect(probe("a.jpg", jpeg)[:2] == (320, 240), "JPEG 尺寸解析错误")
        webp = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"VP8X" + b"\x00" * 8 + \
            (255).to_bytes(3, "little") + (127).to_bytes(3, "little")
        expect(probe("a.webp", webp)[:2] == (256, 128), "WEBP(VP8X) 尺寸解析错误")
        expect(probe("a.svg", b'<svg viewBox="0 0 48 64"></svg>')[:2] == (48, 64),
               "SVG(viewBox) 尺寸解析错误")
        expect(probe("b.svg", b'<svg width="200" height="100"></svg>')[:2] == (200, 100),
               "SVG(width/height) 尺寸解析错误")
        w_, h_, why = probe("c.tga", b"\x00" * 40)
        expect(w_ is None and "不支持的格式" in why, "不可解析格式未返回原因")
        expect(is_power_of_two(256) and not is_power_of_two(300), "2 的幂判断错误")

        # 2d. 资源规格的边界与资源占用（本轮修复后固化）
        big_head = os.path.join(tmp, "big_header.png")
        with io.open(big_head, "wb") as fh:
            fh.write(make_png(64, 48))
            fh.write(b"\x00" * (HEADER_PROBE_BYTES + 1024))
        head, _ = read_header_bytes(big_head)
        expect(len(head) == HEADER_PROBE_BYTES, "头部读取未按上限截断（大文件会被整读进内存）")
        expect(probe_image_size(big_head)[:2] == (64, 48),
               "只读文件头后仍应能解析出尺寸")

        sup = os.path.join(tmp, "Suppressed")
        build_fixture(sup)
        with io.open(join_rel(sup, "docs/asset-manifest.json"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "rules": [
                {"name": "贴图", "glob": "assets/*.png", "maxSize": [2048, 2048],
                 "minCount": 3}]}, ensure_ascii=False))
        for n in ("a_one.png", "a_two.png", "a_three.png"):
            with io.open(join_rel(sup, "assets/" + n), "wb") as fh:
                fh.write(make_png(64, 64))
        sup_spec = _spec_file(tmp, "sup.json", {"ignore": [
            {"check": "assetSpec", "path": "assets/a_one.png", "reason": "验证用"},
            {"check": "assetSpec", "path": "assets/a_two.png", "reason": "验证用"}]})
        code, out = _capture(main, [sup, "--only", "assetSpec", "--spec", sup_spec])
        expect("数量不足" not in out, "被抑制的文件导致数量误报（应按工程实际文件数判定）")

        bool_budget = os.path.join(tmp, "BoolBudget")
        build_fixture(bool_budget)
        with io.open(join_rel(bool_budget, "docs/asset-manifest.json"), "w",
                     encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "budget": {"textureMemoryMB": True},
                                 "rules": [{"name": "贴图", "glob": "assets/*.png"}]},
                                ensure_ascii=False))
        code, out = _capture(main, [bool_budget, "--only", "assetSpec"])
        expect("必须是大于 0 的数字" in out, "预算字段传布尔值未被拦下")

        paren = os.path.join(tmp, "Paren")
        build_fixture(paren)
        with io.open(join_rel(paren, "docs/asset-manifest.json"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "rules": [
                {"name": "贴图", "glob": "assets/*.png", "maxSize": [1024, 1024]}]},
                ensure_ascii=False))
        with io.open(join_rel(paren, "assets/tile(1).png"), "wb") as fh:
            fh.write(make_png(4096, 4096))
        paren_json = os.path.join(tmp, "paren.json")
        _silent(main, [paren, "--only", "assetSpec", "--json", paren_json])
        pl = json.loads(open(paren_json, encoding="utf-8").read())
        pf = [i for i in pl["items"] if i["check"] == "assetSpec" and i["files"]]
        expect(bool(pf) and all(os.path.isfile(join_rel(paren, f)) for f in pf[0]["files"]),
               "文件名含括号时结论里的文件路径被截断（不是真实路径）")
        expect("仅统计" in _capture(main, [bad, "--only", "assetSpec"])[1],
               "内存估算未写明统计口径")

        # 2e. 超大文本资产：流式扫描 + 超上限明确提醒
        big_proj = os.path.join(tmp, "BigScene")
        build_fixture(big_proj, with_freeze=True)
        huge_rel = "scenes/huge.tscn"
        huge_full = join_rel(big_proj, huge_rel)
        with io.open(huge_full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write('[gd_scene load_steps=2 format=3]\n')
            fh.write('[ext_resource type="Texture2D" path="res://assets/ghost_huge.png" id="9_huge"]\n')
            fh.write('# @trace MECH-001\n')
            fh.write('leak = "C:/Users/someone/big"\n')
            pad = '[node name="Pad" type="Node2D"]\n'
            written = 0
            while written < 5 * 1024 * 1024:
                fh.write(pad)
                written += len(pad)
        huge_size = os.path.getsize(huge_full)
        ctx_big = Context(big_proj, dict(DEFAULT_SPEC), Report())
        tracemalloc.start()
        scan_big = ctx_big.text_scan()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        expect(scan_big["streamed"] and not scan_big["tooBig"],
               "超过流式阈值的文件未被标记为流式扫描")
        expect(peak < 8 * 1024 * 1024,
               "流式扫描峰值内存 %.1f MB（文件 %.1f MB），疑似整文件读入"
               % (peak / 1024.0 / 1024.0, huge_size / 1024.0 / 1024.0))
        expect("res://assets/ghost_huge.png" in scan_big["resRefs"],
               "流式扫描漏掉了超大文件里的 res:// 引用")
        expect(huge_rel in scan_big["absHits"], "流式扫描漏掉了超大文件里的绝对路径")
        expect("MECH-001" in scan_big["traceRefs"], "流式扫描漏掉了超大文件里的追溯标记")
        expect("9_huge" in scan_big["extDefs"].get(huge_rel, set()),
               "超大场景的 ext_resource id 未被流式收集")
        code, out = _capture(main, [big_proj, "--freeze",
                                    os.path.join(big_proj, "docs/design-freeze.json")])
        expect("已按逐行流式方式扫描" in out, "超大文件被扫描时未提示用户")
        expect("res://assets/ghost_huge.png" in out, "超大文件里的悬空引用未被报出")
        low_cap = _spec_file(tmp, "lowcap.json", {"maxTextReadMB": 1})
        code, out = _capture(main, [big_proj, "--spec", low_cap, "--only", "sceneRefs"])
        expect("超过单文件硬上限" in out and "未读取其内容" in out,
               "超过硬上限时未明确提醒用户")
        expect(code == EXIT_OK, "超上限属警告级，不应直接判失败（实际 %s）" % code)
        code, out = _capture(main, [big_proj, "--spec", low_cap, "--only", "sceneRefs",
                                    "--fail-on-warn"])
        expect(code == EXIT_FINDINGS, "严格模式下超上限应判失败")
        code, out = _capture(main, [big_proj, "--spec", low_cap, "--only", "gdscript"])
        expect("超过单文件硬上限" not in out, "硬上限不应波及未超限的脚本检查")

        # 3. 引用检查不误报已存在资源；白名单可收敛
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep), [c for c in CHECKS if c["name"] == "sceneRefs"])
        expect(not rep.errors() and not rep.warnings(),
               "已存在的 res:// 引用被误判: %s" % rep.items)
        allow_spec = load_spec(_spec_file(tmp, "allow.json",
                                          {"refAllowlist": ["res://assets/missing.png"]}), Report())
        rep2 = Report()
        run_checks(Context(bad, allow_spec, rep2), [c for c in CHECKS if c["name"] == "sceneRefs"])
        expect(not rep2.errors(), "白名单未生效，悬空引用仍被报告: %s" % rep2.errors())

        # 4. 缩进混用必须报错误级
        rep = Report()
        run_checks(Context(bad, dict(DEFAULT_SPEC), rep), [c for c in CHECKS if c["name"] == "gdscript"])
        expect(any("混用" in i["message"] for i in rep.errors()),
               "缩进混用未被判为错误级")
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep), [c for c in CHECKS if c["name"] == "gdscript"])
        expect(not rep.errors(), "规范缩进的脚本被误判")

        # 5. 输入动作一致性双向
        rep = Report()
        run_checks(Context(bad, dict(DEFAULT_SPEC), rep), [c for c in CHECKS if c["name"] == "inputMap"])
        expect(any("未在输入映射中定义" in i["message"] for i in rep.errors()),
               "代码引用未定义动作未被检出")
        expect(any("重复定义" in i["message"] for i in rep.warnings()),
               "输入动作重复定义未被检出")

        # 6. 冻结清单门禁与重复编号
        draft = os.path.join(tmp, "Draft")
        build_fixture(draft, with_freeze=True, freeze_status="draft")
        gate = _spec_file(tmp, "gate.json", {"requireFrozenDesign": True})
        expect(_silent(main, [draft, "--spec", gate]) == EXIT_FINDINGS, "未冻结设计未触发门禁")
        no_freeze = os.path.join(tmp, "NoFreeze")
        build_fixture(no_freeze)
        expect(_silent(main, [no_freeze, "--spec", gate]) == EXIT_FINDINGS, "缺少冻结清单未触发门禁")
        dup = os.path.join(tmp, "dup-freeze.json")
        with io.open(dup, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": 1, "status": "frozen", "items": [
                {"id": "MECH-001", "name": "a", "confirmed": True},
                {"id": "MECH-001", "name": "b", "confirmed": False}]}, ensure_ascii=False))
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep, {"freeze": dup}),
                   [c for c in CHECKS if c["name"] == "traceability"])
        expect(any("重复编号" in i["message"] for i in rep.errors()), "重复编号未被检出")
        code, out = _capture(main, [good, "--only", "traceability",
                                    "--freeze", os.path.join(tmp, "nope.json")])
        expect("未提供设计冻结清单" not in out, "--freeze 路径写错被报成「未提供」")
        expect("不存在" in out, "--freeze 路径写错时未说明原因")

        # 7. 读取失败不崩溃、不静默（整文件读取与流式读取两条路径都要覆盖）
        locked_stream = "scripts/player.gd"
        locked_read = CONFIG_FILE
        real_try_read = try_read_bytes
        real_open_stream = open_text_stream

        def fake_try_read(path, _real=real_try_read):
            if str(path).replace("\\", "/").endswith(locked_read):
                return None, PermissionError("simulated lock")
            return _real(path)

        def fake_open_stream(path, errors="replace", _real=real_open_stream):
            if str(path).replace("\\", "/").endswith(locked_stream):
                raise PermissionError("simulated lock")
            return _real(path, errors=errors)

        globals()["open_text_stream"] = fake_open_stream
        try:
            code, out = _capture(main, [good, "--only", "gdscript"])
        finally:
            globals()["open_text_stream"] = real_open_stream
        expect("Traceback" not in out, "流式读取失败导致崩溃")
        expect("无法读取" in out, "流式读取路径的读取失败未被汇报")
        expect(code == EXIT_OK, "读取失败属警告级不应判失败，实际 %s" % code)

        globals()["try_read_bytes"] = fake_try_read
        try:
            code, out = _capture(main, [good, "--only", "projectConfig"])
        finally:
            globals()["try_read_bytes"] = real_try_read
        expect("Traceback" not in out, "整文件读取失败导致崩溃")
        expect("读取失败" in out, "整文件读取路径的读取失败未被汇报")

        # 8. 抑制规则生效且不谎报干净
        ign = _spec_file(tmp, "ignore.json", {"ignore": [
            {"check": "absolutePaths", "path": "scripts/**", "reason": "验证用"}]})
        code, out = _capture(main, [bad, "--spec", ign, "--only", "absolutePaths"])
        expect("按规格抑制" in out, "抑制后未说明被抑制条数（会让人误以为干净）")
        code, out = _capture(main, [bad, "--spec", ign, "--only", "absolutePaths", "--no-ignore"])
        expect("疑似含机器绝对路径" in out, "--no-ignore 未绕过抑制规则")

        # 9. 基线只判新增
        base_path = os.path.join(tmp, "base.json")
        _silent(main, [bad, "--only", "absolutePaths", "--write-baseline", base_path])
        expect(os.path.isfile(base_path), "基线文件未生成")
        code, out = _capture(main, [bad, "--only", "absolutePaths", "--baseline", base_path,
                                    "--fail-on-warn"])
        expect(code == EXIT_OK, "基线内的历史问题在严格模式下仍被判失败（%s）" % code)
        expect("（遗留）" in out, "基线模式未标注遗留项")
        leak2 = join_rel(bad, "scripts/leak2.gd")
        with io.open(leak2, "w", encoding="utf-8") as fh:
            fh.write('extends Node\n\nvar p := "C:/Users/other/x"\n')
        code, out = _capture(main, [bad, "--only", "absolutePaths", "--baseline", base_path,
                                    "--fail-on-warn"])
        expect(code == EXIT_FINDINGS, "新增问题未被识别为新增（%s）" % code)
        expect("（新增）" in out, "基线模式未标注新增项")
        info_base = os.path.join(tmp, "info-base.json")
        _silent(main, [good, "--only", "projectConfig", "--write-baseline", info_base])
        expect(json.loads(open(info_base, encoding="utf-8").read()).get("tokenCount") == 0,
               "info 级结论被计入基线指纹")

        # 10. 冲突参数显式拒绝
        expect(_silent(main, ["--scan-root", tmp, "--baseline", base_path]) == EXIT_USAGE,
               "--baseline 与 --scan-root 同用未被拒绝")
        expect(_silent(main, ["--scan-root", tmp, "--init-spec", os.path.join(tmp, "s.json")]) == EXIT_USAGE,
               "--init-spec 与 --scan-root 同用未被拒绝")

        # 11. 批量模式
        batch = os.path.join(tmp, "Batch")
        build_fixture(os.path.join(batch, "A"), with_freeze=True)
        build_fixture(os.path.join(batch, "B"), broken=True, with_freeze=True)
        os.makedirs(os.path.join(batch, "not-a-project"), exist_ok=True)
        code = _silent(main, ["--scan-root", batch, "--json", os.path.join(tmp, "b.json")])
        expect(code == EXIT_FINDINGS, "批量模式未识别失败工程（%s）" % code)
        expect(len(json.loads(open(os.path.join(tmp, "b.json"), encoding="utf-8").read())["projects"]) == 2,
               "批量模式发现的工程数不正确")

        # 12. 日志解析（流式，尾部错误也要解析出来）
        log_path = os.path.join(tmp, "check.log")
        with io.open(log_path, "w", encoding="utf-8") as fh:
            fh.write(SAMPLE_LOG)
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep, {"checkLog": log_path}),
                   [c for c in CHECKS if c["name"] == "checkLog"])
        expect(any("Parse Error" in i["message"] for i in rep.errors()), "日志里的解析错误未被检出")
        big_log = os.path.join(tmp, "big.log")
        with io.open(big_log, "w", encoding="utf-8") as fh:
            fh.write("noise without markers\n" * 120000)
            fh.write("SCRIPT ERROR: Parse Error: unexpected token\n")
        code, out = _capture(main, [good, "--only", "checkLog", "--check-log", big_log])
        expect("Parse Error" in out, "大日志尾部的错误未被解析（流式读取有误）")
        clean_log = os.path.join(tmp, "clean.log")
        with io.open(clean_log, "w", encoding="utf-8") as fh:
            fh.write("Godot Engine v4.x\nEditor ready.\n")
        rep = Report()
        run_checks(Context(good, dict(DEFAULT_SPEC), rep, {"checkLog": clean_log}),
                   [c for c in CHECKS if c["name"] == "checkLog"])
        expect(not rep.errors(), "干净日志被误报错误")

        # 13. 规格与参数矩阵
        for label, payload in (
            ("字段为 null", {"requiredDirs": None}),
            ("字符串代替数组", {"requiredDirs": "scenes"}),
            ("布尔位传字符串", {"requireImportMeta": "yes"}),
            ("顶层非对象", ["scenes"]),
        ):
            spec_path = _spec_file(tmp, "bad_%d.json" % (abs(hash(label)) % 10 ** 6), payload)
            expect(_silent(main, [good, "--spec", spec_path]) == EXIT_USAGE,
                   "非法规格（%s）退出码不是 2" % label)
        expect(_silent(main, [good, "--spec", os.path.join(tmp, "none.json")]) == EXIT_USAGE,
               "规格缺失退出码不是 2")
        expect(_silent(main, [os.path.join(tmp, "NotExist")]) == EXIT_USAGE, "不存在目录退出码不是 2")
        expect(_silent(main, [tmp]) == EXIT_USAGE, "非 Godot 工程退出码不是 2")
        expect(_silent(main, [good, "--only", "nope"]) == EXIT_USAGE, "未知检查项退出码不是 2")

        # 14. 插件化、版本、JSON、init-spec
        rep = Report()
        expect([c["name"] for c in select_checks("layout,gdscript", None, rep)] == ["layout", "gdscript"],
               "--only 结果不正确")
        rep = Report()
        expect("layout" not in [c["name"] for c in select_checks(None, "layout", rep)],
               "--skip 未生效")
        expect(_silent(main, ["--version"]) == EXIT_OK, "--version 退出码不是 0")
        expect(_silent(main, ["--list-checks"]) == EXIT_OK, "--list-checks 退出码不是 0")
        out_json = os.path.join(tmp, "report.json")
        _silent(main, [bad, "--json", out_json, "--freeze", bad_freeze])
        payload = json.loads(open(out_json, encoding="utf-8").read())
        expect(payload.get("errorCount", 0) > 0, "JSON 报告 errorCount 不正确")
        expect(all("hint" in i for i in payload.get("items", [])), "JSON 报告条目缺少 hint 字段")
        init_path = os.path.join(tmp, "init-spec.json")
        expect(_silent(main, [good, "--init-spec", init_path]) == EXIT_OK, "init-spec 未正常返回")
        data = json.loads(open(init_path, encoding="utf-8").read())
        expect("scenes" in data.get("requiredDirs", []), "init-spec 生成的必需目录不合理")
        expect(_silent(main, [good, "--spec", init_path]) in (EXIT_OK, EXIT_FINDINGS),
               "init-spec 生成的规格无法使用")
    except Exception:
        failures.append("自检过程抛出异常：%s" % traceback.format_exc().strip().splitlines()[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("===== 脚本自检 =====")
    if failures:
        for f in failures:
            print("[失败] " + f)
        print("自检失败: %d 项" % len(failures))
        return EXIT_INTERNAL
    print("[通过] 正常工程零误报（0 错误 / 0 警告），严格模式下同样通过")
    print("[通过] 异常工程 9 类错误级与 1 类警告级缺陷全部命中，退出码 1")
    print("[通过] 图片尺寸零依赖解析：PNG/GIF/BMP/JPEG/WEBP/SVG 尺寸正确，不可解析格式如实返回原因")
    print("[通过] 资源规格的边界与资源占用：头部按上限截断、抑制不误判数量、预算类型被拦、含括号路径为真实路径")
    print("[通过] 超大文本资产按流式扫描（峰值内存与文件体积无关），超硬上限时明确提醒且不被静默跳过")
    print("[通过] 引用检查不误报已存在资源，白名单可收敛噪音")
    print("[通过] 缩进混用判为错误级、规范缩进不误报")
    print("[通过] 输入动作一致性双向检出（未定义引用 / 重复定义）")
    print("[通过] 冻结门禁、重复编号、--freeze 路径写错均正确处置")
    print("[通过] 读取失败不崩溃、不静默，改为警告并说明「本轮未校验」")
    print("[通过] 抑制规则生效、不谎报干净、--no-ignore 可绕过")
    print("[通过] 基线只判新增（历史问题严格模式下不阻塞），info 不计入指纹")
    print("[通过] 冲突参数被显式拒绝；批量模式正确识别 2 个工程")
    print("[通过] 日志流式解析（尾部错误可检出）、干净日志零误报")
    print("[通过] 4 类非法规格与 4 类路径参数问题均返回退出码 2")
    print("[通过] --only/--skip、--version、--list-checks、JSON 报告、init-spec 均正常")
    print("自检通过")
    return EXIT_OK


# ------------------------------------------------------------------ 批量

def find_projects(root, max_depth):
    found = []
    root = os.path.abspath(root)
    base_depth = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, _filenames in os.walk(root):
        depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
        if depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES and not d.startswith(".")]
        if os.path.isfile(os.path.join(dirpath, CONFIG_FILE)):
            found.append(dirpath)
            dirnames[:] = []
    return sorted(found)


def run_batch(args, spec, checks, freeze_path):
    root = os.path.abspath(args.scanRoot)
    if not os.path.isdir(root):
        print("[错误] 批量扫描根目录不存在: %s" % root)
        return EXIT_USAGE
    projects = find_projects(root, args.maxDepth)
    if not projects:
        print("[错误] 在 %s 下（深度 %d 内）没有发现 Godot 工程" % (root, args.maxDepth))
        return EXIT_USAGE
    aggregated = {"scanRoot": root, "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "scriptVersion": SCRIPT_VERSION, "projects": []}
    worst = EXIT_OK
    total_ignored = 0
    print("===== 批量自检 =====")
    print("扫描根目录: %s" % root)
    print("发现 %d 个 Godot 工程" % len(projects))
    print()
    for project in projects:
        rep = Report()
        options = {"freeze": freeze_path, "checkLog": args.checkLog,
                   "emitRefAllowlist": args.emitRefAllowlist}
        ctx = Context(project, spec, rep, options)
        if args.noIgnore:
            ctx._ignore_rules = []
        internal_error = None
        try:
            run_checks(ctx, checks)
        except Exception as exc:  # noqa: BLE001 — 单个工程异常不该中断整批
            internal_error = exc
            rep.error("internal", "本工程检查过程中出现内部异常，该工程结论不完整: %s" % exc)
        blocked = print_report(project, rep, args.failOnWarn, title="工程自检",
                               extra_lines=[ctx.ignored_summary()])
        print()
        payload = rep.to_dict(project)
        payload["ignored"] = ctx.ignored
        payload["internalError"] = str(internal_error) if internal_error else ""
        aggregated["projects"].append(payload)
        total_ignored += sum(ctx.ignored.values())
        if internal_error is not None:
            worst = EXIT_INTERNAL
        elif blocked and worst == EXIT_OK:
            worst = EXIT_FINDINGS
    total_err = sum(p["errorCount"] for p in aggregated["projects"])
    total_warn = sum(p["warningCount"] for p in aggregated["projects"])
    print("汇总: %d 个工程，合计错误 %d 项 / 警告 %d 项 / 已抑制 %d 条，结论: %s"
          % (len(projects), total_err, total_warn, total_ignored,
             "未通过" if worst else "通过"))
    internal_projects = [p["projectDir"] for p in aggregated["projects"] if p.get("internalError")]
    if internal_projects:
        print("其中 %d 个工程出现内部异常（结论不完整）: %s"
              % (len(internal_projects), ", ".join(internal_projects)))
    if args.jsonPath:
        out = os.path.abspath(args.jsonPath)
        try:
            with io.open(out, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(aggregated, ensure_ascii=False, indent=2))
            print("JSON 报告已写入: %s" % out)
        except OSError as exc:
            print("[错误] JSON 报告写入失败: %s" % exc)
            return EXIT_USAGE
    return worst


# ------------------------------------------------------------------ 入口

def main(argv=None):
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("projectDir", nargs="?", help="Godot 工程根目录")
    parser.add_argument("--json", dest="jsonPath", default="")
    parser.add_argument("--spec", dest="specPath", default="")
    parser.add_argument("--freeze", dest="freezePath", default="",
                        help="设计冻结清单路径（可追溯性检查与阶段门禁）")
    parser.add_argument("--only", dest="only", default="")
    parser.add_argument("--skip", dest="skip", default="")
    parser.add_argument("--check-log", dest="checkLog", default="", help="脚本检查/构建日志路径")
    parser.add_argument("--emit-ref-allowlist", dest="emitRefAllowlist", default="",
                        help="把未解析的 res:// 引用导出为候选白名单")
    parser.add_argument("--scan-root", dest="scanRoot", default="")
    parser.add_argument("--max-depth", dest="maxDepth", type=int, default=3)
    parser.add_argument("--no-ignore", dest="noIgnore", action="store_true")
    parser.add_argument("--baseline", dest="baselinePath", default="")
    parser.add_argument("--write-baseline", dest="writeBaselinePath", default="")
    parser.add_argument("--init-spec", dest="initSpec", default="")
    parser.add_argument("--fail-on-warn", dest="failOnWarn", action="store_true")
    parser.add_argument("--list-checks", dest="listChecks", action="store_true")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        print("godot-game-suite check_godot_project.py %s" % SCRIPT_VERSION)
        return EXIT_OK
    if args.listChecks:
        for c in CHECKS:
            print("%-16s %s" % (c["name"], c["summary"]))
        return EXIT_OK
    if args.selftest:
        return selftest()

    try:
        freeze_path = args.freezePath or None

        if args.scanRoot:
            conflicts = [name for name, val in
                         (("--baseline", args.baselinePath),
                          ("--write-baseline", args.writeBaselinePath),
                          ("--init-spec", args.initSpec)) if val]
            if conflicts:
                print("[错误] %s 不能与 --scan-root 同时使用：批量模式下每个工程需要各自的文件，"
                      "请先对单个工程执行，或去掉该参数" % " / ".join(conflicts))
                return EXIT_USAGE
            rep = Report()
            spec = load_spec(args.specPath, rep)
            if spec is None:
                print_report(args.scanRoot, rep, args.failOnWarn)
                return EXIT_USAGE
            checks = select_checks(args.only, args.skip, rep)
            if checks is None:
                print_report(args.scanRoot, rep, args.failOnWarn)
                return EXIT_USAGE
            return run_batch(args, spec, checks, freeze_path)

        if not args.projectDir:
            print("用法: python check_godot_project.py <godot-project-dir> [选项]")
            print("      python check_godot_project.py --scan-root <dir> [选项]")
            print("      python check_godot_project.py --list-checks | --selftest | --version")
            return EXIT_USAGE

        project_dir = os.path.abspath(args.projectDir)
        if not os.path.isdir(project_dir):
            print("[错误] 工程目录不存在: %s" % project_dir)
            return EXIT_USAGE
        if not os.path.isfile(os.path.join(project_dir, CONFIG_FILE)):
            print("[错误] 该目录下没有 %s，看起来不是 Godot 工程根目录: %s"
                  % (CONFIG_FILE, project_dir))
            return EXIT_USAGE

        if args.initSpec:
            data = write_init_spec(project_dir)
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if args.initSpec == "-":
                print(text, end="")
            else:
                out = os.path.abspath(args.initSpec)
                try:
                    with io.open(out, "w", encoding="utf-8") as fh:
                        fh.write(text)
                except OSError as exc:
                    print("[错误] 规格文件写入失败: %s" % exc)
                    return EXIT_USAGE
                print("规格文件已生成: %s" % out)
            print("请人工确认必需目录清单后再使用；建议目录缺失只告警，不影响判定。")
            return EXIT_OK

        rep = Report()
        spec = load_spec(args.specPath, rep)
        if spec is None:
            print_report(project_dir, rep, args.failOnWarn)
            return EXIT_USAGE
        checks = select_checks(args.only, args.skip, rep)
        if checks is None:
            print_report(project_dir, rep, args.failOnWarn)
            return EXIT_USAGE

        t0 = time.time()
        options = {"freeze": freeze_path, "checkLog": args.checkLog,
                   "emitRefAllowlist": args.emitRefAllowlist}
        ctx = Context(project_dir, spec, rep, options)
        if args.noIgnore:
            ctx._ignore_rules = []
        run_checks(ctx, checks)

        baseline_stats = None
        if args.baselinePath:
            base_tokens = load_baseline(os.path.abspath(args.baselinePath), rep)
            if base_tokens is None:
                print_report(project_dir, rep, args.failOnWarn, extra_lines=[ctx.ignored_summary()])
                return EXIT_USAGE
            baseline_stats = apply_baseline(rep, base_tokens)

        blocked = print_report(project_dir, rep, args.failOnWarn, baseline=baseline_stats,
                               extra_lines=[ctx.ignored_summary()])
        print("耗时 %.2f 秒" % (time.time() - t0))

        if args.writeBaselinePath:
            out = os.path.abspath(args.writeBaselinePath)
            try:
                n = save_baseline(out, rep)
                print("基线已写入: %s（%d 个指纹）" % (out, n))
            except OSError as exc:
                print("[错误] 基线写入失败: %s" % exc)
                return EXIT_USAGE
        if ctx.ref_allowlist_written:
            print("引用候选清单已写入: %s" % ctx.ref_allowlist_written)
        if args.jsonPath:
            out_path = os.path.abspath(args.jsonPath)
            payload = rep.to_dict(project_dir)
            payload["scriptVersion"] = SCRIPT_VERSION
            payload["ignored"] = ctx.ignored
            if baseline_stats is not None:
                payload["baseline"] = baseline_stats
            try:
                with io.open(out_path, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
                print("JSON 报告已写入: %s" % out_path)
            except OSError as exc:
                print("[错误] JSON 报告写入失败: %s" % exc)
                return EXIT_USAGE
        return EXIT_FINDINGS if blocked else EXIT_OK
    except KeyboardInterrupt:
        print("[错误] 已中断")
        return EXIT_USAGE
    except Exception as exc:
        print("[错误] 自检脚本内部异常: %s" % exc)
        traceback.print_exc()
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())

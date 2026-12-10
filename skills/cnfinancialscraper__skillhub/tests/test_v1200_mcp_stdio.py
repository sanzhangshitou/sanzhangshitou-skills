# -*- coding: utf-8 -*-
"""v12.0.0 测试套件 — MCP stdio 端到端（子进程真跑）

为什么单开一份：进程内直接调 handler 只能证明函数不抛异常，证明不了
"帧真的发出去了"。stdio 传输下 stdout 是唯一的协议通道——库里一句
`print(\"✅ ZIP 已创建\")` 就会把客户端的 JSON 解析打断，而这种故障在
进程内测试里永远是绿的。所以这里真的起子进程、真的走 stdin/stdout。

覆盖：
1. initialize / tools/list：v12 的 14 个工具都在，且总数不回退
2. stdout 纯净性：整轮调用不产生非 JSON-RPC 帧的脏行
3. capability_self_check：编排/登录/交付三条线离线自检全绿
4. list_info_intents + gather_info(dry_run)：意图目录与计划形状
5. 登录档案全链路：登记 → 列出 → 改 → 删；Cookie 值零外泄
6. package_delivery → verify_package 往返，外加"多塞一个文件"要能查出来

全程离线：登录档案目录经 CNFS_LOGIN_DIR 指向 tmp，产物只落 tmp。
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
SERVER = SKILL_DIR / "mcp_server.py"

V12_TOOLS = {
    "list_info_intents", "gather_info", "render_info_receipt",
    "package_delivery", "verify_package", "package_remote_files",
    "add_login_profile", "list_login_profiles", "update_login_profile",
    "remove_login_profile", "check_login_status", "export_login_storage_state",
    "wait_for_login", "capability_self_check",
}

#: v12.1 新增 5 个（批量取数 / 统计严谨性分析 / 包清单 / 解包 / 失败重下）
V121_TOOLS = {
    "query_financial_batch", "analyze_dataset", "list_package",
    "extract_package", "retry_failed_downloads",
}

# v11 基线 96 + v12 新增 14 + v12.1 新增 5；只增不减
TOOL_BASELINE = 115

SECRET = "SECRET-VALUE-9f3a2b"


def _server_python() -> str:
    """找一个装了 mcp SDK 的解释器；本机默认 python 可能没装。"""
    candidates = [[sys.executable], [shutil.which("py") or "py", "-3.11"],
                  [shutil.which("py") or "py", "-3.12"], ["python3"]]
    for cmd in candidates:
        if not cmd or not cmd[0]:
            continue
        try:
            done = subprocess.run([cmd[0], *cmd[1:], "-c", "import mcp"],
                                  capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return cmd[0]
    return ""


class StdioClient:
    """极简 JSON-RPC over stdio 客户端；脏行单独记账，用来验 stdout 纯净性。"""

    def __init__(self, python: str, work_dir: Path, profile_dir: Path):
        self.env = dict(os.environ,
                        PYTHONDONTWRITEBYTECODE="1",
                        PYTHONIOENCODING="utf-8",
                        CNFS_LOGIN_DIR=str(profile_dir))
        self.proc = subprocess.Popen([python, str(SERVER)], cwd=str(SKILL_DIR),
                                     env=self.env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1)
        self.q: "queue.Queue[str]" = queue.Queue()
        self.lines: list[str] = []
        self.dirty: list[str] = []
        self._n = 0
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()
        self.work_dir = work_dir

    def _pump(self):
        while True:
            raw = self.proc.stdout.readline()
            if not raw:
                self.q.put("")
                return
            line = raw.strip()
            if not line:
                continue
            self.lines.append(line)
            if not line.startswith("{"):
                self.dirty.append(line)
            self.q.put(line)

    def _send(self, payload: dict):
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict | None = None, timeout: int = 120):
        self._n += 1
        msg: dict = {"jsonrpc": "2.0", "id": self._n, "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)
        deadline = time.time() + timeout
        want = self._n
        while time.time() < deadline:
            try:
                line = self.q.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                break
            if line == "":
                raise RuntimeError("MCP 子进程 stdout 已关闭")
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("id") == want:
                return obj
        raise TimeoutError(f"{method} 在 {timeout}s 内没有回帧")

    def notify(self, method: str):
        self._send({"jsonrpc": "2.0", "method": method})

    def call(self, name: str, arguments: dict | None = None, timeout: int = 120) -> dict:
        """tools/call 并把 content 里的 text 拼回来；是 JSON 就顺手 parse。"""
        res = self.request("tools/call", {"name": name,
                                          "arguments": arguments or {}}, timeout)
        if res.get("error"):
            return {"_rpc_error": res["error"]}
        content = (res.get("result") or {}).get("content") or []
        text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        is_error = bool((res.get("result") or {}).get("isError"))
        try:
            return {"text": text, "data": json.loads(text), "is_error": is_error}
        except ValueError:
            return {"text": text, "data": None, "is_error": is_error}

    def close(self):
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    python = _server_python()
    if not python:
        pytest.skip("本机没有装 mcp SDK 的解释器，stdio 端到端用例跳过")
    if not SERVER.exists():
        pytest.skip(f"找不到 {SERVER}")
    work = tmp_path_factory.mktemp("mcp_stdio")
    cli = StdioClient(python, work, work / "profiles")
    try:
        init = cli.request("initialize", {"protocolVersion": "2024-11-05",
                                         "capabilities": {},
                                         "clientInfo": {"name": "pytest",
                                                       "version": "1"}})
        assert init.get("result"), init
        cli.notify("notifications/initialized")
        yield cli
    finally:
        cli.close()


# ============================================================================
# 1. 发现层
# ============================================================================


def test_v12_tools_all_registered(client):
    names = {t["name"] for t in client.request("tools/list")["result"]["tools"]}
    assert V12_TOOLS <= names, f"缺 v12 工具: {sorted(V12_TOOLS - names)}"
    assert V121_TOOLS <= names, f"缺 v12.1 工具: {sorted(V121_TOOLS - names)}"
    assert len(names) >= TOOL_BASELINE, f"工具总数回退: {len(names)} < {TOOL_BASELINE}"


def test_v12_tools_have_docs_and_schema(client):
    tools = {t["name"]: t for t in client.request("tools/list")["result"]["tools"]
             if t["name"] in V12_TOOLS}
    for name, spec in tools.items():
        assert spec.get("description"), f"{name} 没有描述"
        assert "v12.0" in spec["description"], f"{name} 描述没标版本"
        schema = spec.get("inputSchema") or {}
        assert schema.get("type") == "object", f"{name} 入参 schema 形状不对"
        props = schema.get("properties") or {}
        if props:
            # 有入参就必须逐个说明——TRACE 的"怎么触发/该给什么"全靠这段
            assert "Args" in spec["description"], f"{name} 有入参却没写 Args 段"
            for pname, pspec in props.items():
                assert pname in spec["description"], f"{name}.{pname} 未被说明"



def test_v121_tools_have_docs_and_schema(client):
    tools = {t["name"]: t for t in client.request("tools/list")["result"]["tools"]
             if t["name"] in V121_TOOLS}
    for name, spec in tools.items():
        assert spec.get("description"), f"{name} 没有描述"
        assert "v12.1" in spec["description"], f"{name} 描述没标 v12.1"
        schema = spec.get("inputSchema") or {}
        assert schema.get("type") == "object", f"{name} 入参 schema 形状不对"
        props = schema.get("properties") or {}
        if props:
            assert "Args" in spec["description"], f"{name} 有入参却没写 Args 段"
            for pname in props:
                assert pname in spec["description"], f"{name}.{pname} 未被说明"

def test_stdout_stays_protocol_only(client):
    """整轮调用后 stdout 不能有脏行——这是 stdio 传输的硬约束。"""
    client.call("capability_self_check")
    client.call("list_login_profiles")
    assert client.dirty == [], f"stdout 出现非协议帧: {client.dirty[:3]}"


# ============================================================================
# 2. 自检与编排
# ============================================================================


def test_capability_self_check_green_offline(client):
    out = client.call("capability_self_check")
    data = out["data"]
    assert data, out["text"][:300]
    assert data["modules"] == {"pipeline_runner": True, "login_session": True,
                               "crawl_packager": True, "analysis_engine": True,
                               "financial_data_mcp": True}
    assert data["ok"] is True, json.dumps(
        {k: data.get(k) for k in ("pipeline", "login", "delivery", "analysis")},
        ensure_ascii=False)[:800]
    assert data["delivery"]["verify"]["ok"] is True


def test_list_info_intents_catalog_and_route(client):
    data = client.call("list_info_intents")["data"]
    assert data["mode"] == "catalog"
    ids = {i["id"] for i in data["intents"]}
    assert {"sentiment", "announcement", "document", "login_page"} <= ids
    for item in data["intents"]:
        for key in ("label", "ask", "match", "chain", "entry", "input",
                    "output", "not_for", "requires", "seconds_typical"):
            assert key in item, f"{item['id']} 缺契约字段 {key}"
        assert item["not_for"], f"{item['id']} 没写做不了什么"
    routed = client.call("list_info_intents",
                         {"keyword": "我已经登录了，用我的会话抓这一页"})["data"]
    assert routed["route_for_keyword"]["intent"] == "login_page"
    assert routed["route_for_keyword"]["confidence"] in ("high", "medium")


def test_gather_info_dry_run_returns_plan(client):
    data = client.call("gather_info", {"topic": "工银瑞信基金 负面舆情",
                                       "dry_run": True})["data"]
    assert data["mode"] == "dry_run"
    assert data["plan"] and all("step" in s for s in data["plan"])
    assert data["contract"]["not_for"]
    assert data["records"] == []
    assert data["next_step"]


def test_gather_info_with_injected_records_is_offline(client):
    """records_json 走的是"已有数据再分析"，不需要网络也能出质量分与回执。"""
    records = [{"title": f"样本 {i}", "url": f"https://a.com/{i}",
                "source": "财联社",
                "publish_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "content": "渠道库存上升，批价走弱"} for i in range(6)]
    data = client.call("gather_info", {"topic": "贵州茅台", "intent": "sentiment",
                                      "records_json": json.dumps(records)})["data"]
    assert data["counts"]["records"] == 6, data.get("counts")
    assert data["quality"]["grade"] in ("A", "B", "C", "D")
    assert isinstance(data["answer_ability"]["can_answer"], list)
    assert data["answer_ability"]["cannot_answer"], "能力边界必须显式说出来"
    assert data["answer_ability"]["confidence"] in ("low", "medium", "high")

    md = client.call("render_info_receipt",
                     {"result_json": json.dumps(data)})
    assert "信息获取回执" in md["text"], md["text"][:200]


def test_gather_info_unknown_intent_returns_actionable_error(client):
    out = client.call("gather_info", {"topic": "随便看看", "intent": "no_such"})
    data = out["data"]
    assert data and data["ok"] is False
    assert data["code"] == "E_ROUTE_NOT_FOUND"
    assert data["next_step"]


# ============================================================================
# 3. 登录档案：脱敏是红线
# ============================================================================


def test_login_profile_roundtrip_never_leaks_cookie(client, tmp_path):
    added = client.call("add_login_profile", {
        "name": "pytest-site", "domain": "example.com",
        "cookie_text": f"uid=42; token={SECRET}",
        "notes": "测试档案"})["data"]
    assert added["name"] == "pytest-site"
    assert added["cookie_count"] == 2
    assert SECRET not in json.dumps(added, ensure_ascii=False)
    # 认证类 Cookie 名可以出现（用于判断可信度），值不行
    assert "token" in added["auth_cookies"]

    listed = client.call("list_login_profiles")
    assert SECRET not in listed["text"], "列表输出泄漏 Cookie 值"
    assert any(p["name"] == "pytest-site" for p in listed["data"]["profiles"])

    updated = client.call("update_login_profile", {
        "name": "pytest-site", "probe_url": "https://example.com/me",
        "notes": "改过"})["data"]
    assert updated["probe_url"] == "https://example.com/me"
    assert updated["notes"] == "改过"

    removed = client.call("remove_login_profile", {"name": "pytest-site"})["data"]
    assert removed["ok"] is True
    gone = client.call("remove_login_profile", {"name": "pytest-site"})["data"]
    assert gone["code"] == "E_PROFILE_NOT_FOUND" and gone["next_step"]
    assert SECRET not in "".join(client.lines), "Cookie 值出现在协议流里"


def test_add_login_profile_needs_a_cookie_source(client):
    out = client.call("add_login_profile", {"name": "empty-one",
                                            "domain": "example.com"})
    assert "cookie_file" in out["text"] or "cookie_text" in out["text"]


def test_check_login_status_needs_target(client):
    out = client.call("check_login_status")
    assert "name" in out["text"] and "url" in out["text"]


def test_export_storage_state_writes_outside_package(client, tmp_path):
    client.call("add_login_profile", {"name": "export-me", "domain": "example.com",
                                      "cookie_text": f"sid={SECRET}"})
    target = tmp_path / "state.json"
    data = client.call("export_login_storage_state",
                       {"name": "export-me", "out_path": str(target)})["data"]
    assert data["ok"] and Path(data["path"]).is_file()
    assert data["cookie_count"] == 1
    assert SECRET not in json.dumps(data, ensure_ascii=False), "导出回执回显了凭据"
    assert "warning" in data
    client.call("remove_login_profile", {"name": "export-me"})


def test_wait_for_login_degrades_without_playwright(client):
    """没装 Playwright 要给出安装指引，而不是抛异常或假装成功。"""
    out = client.call("wait_for_login", {"name": "no-pw",
                                         "login_url": "https://example.com/login"},
                      timeout=60)
    data = out["data"]
    if data is None:
        pytest.skip(f"返回非 JSON: {out['text'][:200]}")
    assert data.get("ok") is True or data.get("reason") or data.get("next_step")


# ============================================================================
# 4. 交付包自证
# ============================================================================


def test_package_delivery_verify_roundtrip(client, tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.md"
    a.write_text('{"rows":[1,2,3]}', encoding="utf-8")
    b.write_text("# 报告\n\n内容\n", encoding="utf-8")
    built = client.call("package_delivery", {
        "files": f"{a}, {b}", "zip_name": "pytest_delivery",
        "output_dir": str(tmp_path),
        "manifest_json": '{"topic":"贵州茅台","records":3}'})["data"]
    assert built["file_count"] == 2, "只算数据文件；manifest 与 README 另计"
    assert built["zip_size_kb"] > 0 and built["manifest_sha256"]
    zip_path = Path(built["zip_path"])
    assert zip_path.is_file() and str(tmp_path) in str(zip_path)

    verified = client.call("verify_package", {"zip_path": str(zip_path)})["data"]
    assert verified["ok"] is True
    assert verified["checked"] == 2 and verified["extra"] == []

    # 往包里多塞一个文件 → 清单之外的东西必须被发现
    import zipfile
    with zipfile.ZipFile(zip_path, "a") as zf:
        zf.writestr("pytest_delivery/README.md~", "tampered")
    after = client.call("verify_package", {"zip_path": str(zip_path)})["data"]
    assert after["ok"] is False and after["extra"], after


def test_package_delivery_skips_missing_and_reports(client, tmp_path):
    real = tmp_path / "real.txt"
    real.write_text("ok", encoding="utf-8")
    built = client.call("package_delivery", {
        "files": f"{real}, {tmp_path / 'ghost.txt'}",
        "output_dir": str(tmp_path)})["data"]
    assert built["file_count"] == 1
    assert any("ghost" in s for s in built["skipped"])


def test_package_delivery_rejects_empty_and_bad_json(client, tmp_path):
    assert "files" in client.call("package_delivery", {"files": ""})["text"]
    bad = client.call("package_delivery", {"files": "x.txt",
                                          "manifest_json": "{not json"})
    assert "JSON" in bad["text"]


def test_verify_package_missing_file_is_explained(client, tmp_path):
    out = client.call("verify_package", {"zip_path": str(tmp_path / "nope.zip")})["data"]
    assert out["ok"] is False and out["error"] == "E_ZIP_MISSING"
    assert out["next_step"]


def test_v121_analyze_dataset_offline(client):
    records = [{"title": f"样本 {i}", "url": f"https://a.com/{i}",
                "source": "财联社",
                "publish_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "content": "渠道库存上升，批价走弱", "sentiment": "negative"}
               for i in range(12)]
    data = client.call("analyze_dataset", {
        "records_json": json.dumps(records, ensure_ascii=False),
        "days": 0})["data"]
    assert data["ok"] is True and data["n_used"] == 12, data.get("error_code")
    assert data["conclusions"] and data["methods"]
    assert "markdown" in data and "数据质量" in data["markdown"]


def test_v121_package_list_extract_roundtrip(client, tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.md"
    a.write_text('{"rows":[1,2,3]}', encoding="utf-8")
    b.write_text("# 报告\n", encoding="utf-8")
    built = client.call("package_delivery", {
        "files": f"{a}, {b}", "zip_name": "v121_list",
        "output_dir": str(tmp_path)})["data"]

    listed = client.call("list_package", {"zip_path": built["zip_path"]})["data"]
    assert listed["ok"] is True and listed["file_count"] == 2
    assert {r["arcname"].split("/")[-1] for r in listed["files"]} == {"a.json", "b.md"}

    dest = tmp_path / "out"
    ex = client.call("extract_package", {"zip_path": built["zip_path"],
                                        "out_dir": str(dest)})["data"]
    # 交付包整体解出：2 个数据文件 + manifest.json + README.md
    assert ex["ok"] is True and len(ex["extracted"]) == 4, ex
    names = {Path(p).name for p in ex["extracted"]}
    assert {"a.json", "b.md", "manifest.json", "README.md"} <= names
    assert all(Path(p).is_file() for p in ex["extracted"])

    # 多塞一个清单外文件 -> 先验后解必须失败且一个字节都不写
    import zipfile
    with zipfile.ZipFile(built["zip_path"], "a") as zf:
        zf.writestr("data/evil.txt", "tampered")
    dest2 = tmp_path / "out2"
    bad = client.call("extract_package", {"zip_path": built["zip_path"],
                                         "out_dir": str(dest2)})["data"]
    assert bad["ok"] is False and bad["error"] == "E_VERIFY_FAILED", bad
    assert bad["extracted"] == []
    assert not dest2.exists() or not any(dest2.rglob("*"))


def test_v121_query_batch_rejects_empty(client):
    out = client.call("query_financial_batch", {"queries": ""})
    assert "queries" in out["text"]


def test_package_remote_files_validates_urls(client):
    out = client.call("package_remote_files", {"urls": "not-a-url"})
    assert "http" in out["text"]

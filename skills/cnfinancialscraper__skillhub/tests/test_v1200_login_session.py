# -*- coding: utf-8 -*-
"""
v12.0.0 测试套件 — 登录态中枢 login_session

全部离线：档案目录用 set_profile_dir 改道到 tmp_path（源码树里不留任何会话材料），
探测函数用 monkeypatch 替换 http_utils.http_get，不联网、不起浏览器。

覆盖：
1. 四种导入形式  — JSON 数组 / storage_state / Netscape cookies.txt / 裸 Cookie 头
2. 档案生命周期  — 建、查、改、重命名、删；域后缀匹配；注入条数
3. 脱敏          — summary / list_profiles / login_status_report 一律不含 Cookie 值
4. 健康度        — fresh / expiring / expired / session_only
5. 错误码        — 与 pipeline_runner 同口径（code/reason/next_step 三件套）
6. check_login   — 过期短路、已登录、登录墙、网络失败、判不出
7. wait_for_manual_login — 缺 playwright 时的降级返回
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

import login_session as ls  # noqa: E402

SECRET = "sup3r-secret-token-value"


@pytest.fixture(autouse=True)
def isolated_dir(tmp_path, monkeypatch):
    """档案目录改道包外，跑完恢复。"""
    original = ls.PROFILE_DIR
    ls.set_profile_dir(str(tmp_path / "login_profiles"))
    yield
    ls.PROFILE_DIR = original


def _cookies(offset_days: float = 30):
    return [{"name": "session_token", "value": SECRET, "domain": ".eastmoney.com",
             "path": "/", "expires": int(time.time()) + int(offset_days * 86400),
             "httpOnly": True, "secure": True},
            {"name": "userid", "value": "9527", "domain": "eastmoney.com",
             "path": "/", "expires": int(time.time()) + int(offset_days * 86400)}]


# ─── 1) 四种导入形式 ────────────────────────────────────────────────────────

def test_add_profile_from_cookie_header():
    s = ls.add_profile("eastmoney", "quote.eastmoney.com",
                       cookie_text=f"Cookie: ut={SECRET}; uid=9527")
    assert s["kind"] == "cookie_header"
    assert s["cookie_count"] == 2
    assert SECRET not in json.dumps(s, ensure_ascii=False)


def test_add_profile_from_json_array_file(tmp_path):
    path = tmp_path / "ext.json"
    path.write_text(json.dumps(_cookies()), encoding="utf-8")
    s = ls.add_profile("em2", "eastmoney.com", cookie_file=str(path))
    assert s["kind"] == "cookie_json" and s["cookie_count"] == 2
    assert sorted(s["auth_cookies"]) == ["session_token", "userid"]


def test_add_profile_from_storage_state_dict():
    state = {"cookies": _cookies(), "origins": [
        {"origin": "https://eastmoney.com", "localStorage": []}]}
    s = ls.add_profile("em3", "eastmoney.com", cookies=state)
    assert s["kind"] == "storage_state"
    prof = ls.get_profile("em3")
    assert prof.origins and prof.host == "eastmoney.com"


def test_add_profile_from_netscape_txt(tmp_path):
    body = ("# Netscape HTTP Cookie File\n"
            ".eastmoney.com\tTRUE\t/\tTRUE\t1900000000\tut\t{}\n"
            "# comment line\n".format(SECRET))
    path = tmp_path / "cookies.txt"
    path.write_text(body, encoding="utf-8")
    s = ls.add_profile("em4", "eastmoney.com", cookie_file=str(path))
    assert s["kind"] == "cookies_txt"
    assert ls.cookie_header("quote.eastmoney.com", "em4").startswith("ut=")


def test_sniff_unknown_format_raises():
    with pytest.raises(ls.LoginError) as exc:
        ls.add_profile("bad", "x.com", cookie_text="这不是 cookie")
    assert exc.value.code == "E_COOKIE_UNKNOWN_FORMAT"
    assert exc.value.next_step


def test_sniff_bad_json_raises():
    with pytest.raises(ls.LoginError) as exc:
        ls.add_profile("bad2", "x.com", cookie_text='{"cookies": [')
    assert exc.value.code == "E_COOKIE_BAD_JSON"


def test_missing_cookie_sources_and_file():
    with pytest.raises(ls.LoginError) as exc:
        ls.add_profile("none", "x.com")
    assert exc.value.code == "E_PROFILE_NO_COOKIES"
    with pytest.raises(ls.LoginError) as exc2:
        ls.add_profile("nofile", "x.com", cookie_file="Z:/nope/cookies.txt")
    assert exc2.value.code == "E_COOKIE_FILE_MISSING"


def test_no_domain_and_empty_parse():
    with pytest.raises(ls.LoginError) as exc:
        ls.add_profile("d", "")
    assert exc.value.code == "E_PROFILE_NO_DOMAIN"
    with pytest.raises(ls.LoginError) as exc2:
        ls.add_profile("d2", "x.com", cookies=[{"value": "没有名字"}])
    assert exc2.value.code == "E_PROFILE_EMPTY_COOKIES"


# ─── 2) 档案生命周期与域匹配 ────────────────────────────────────────────────

def test_profile_name_sanitized_no_traversal():
    s = ls.add_profile("../../evil/name", "eastmoney.com", cookies=_cookies())
    assert s["name"] == "evil_name"
    prof = ls.get_profile("../../evil/name")
    assert prof.path.parent == ls.PROFILE_DIR
    assert ".." not in prof.path.name


def test_cookies_for_domain_suffix_and_header_shape():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    picked = ls.cookies_for("quote.eastmoney.com")
    assert {c["name"] for c in picked} == {"session_token", "userid"}
    assert ls.cookies_for("other.com") == []
    header = ls.cookie_header("eastmoney.com")
    assert "=" in header and header.count(";") == 1


def test_apply_to_session_injects_jar_and_header():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())

    class FakeJar:
        def __init__(self):
            self.seen = []

        def set_cookie(self, c):
            self.seen.append(c)

    class FakeSession:
        def __init__(self):
            self.cookies = FakeJar()
            self.headers = {}

    sess = FakeSession()
    n = ls.apply_to_session(sess, "https://quote.eastmoney.com/all")
    assert n == 2
    assert len(sess.cookies.seen) == 2
    assert SECRET in sess.headers["Cookie"]


def test_apply_to_session_no_match_returns_zero():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())

    class S:
        cookies = None
        headers = {}

    assert ls.apply_to_session(S(), "xueqiu.com") == 0


def test_update_rename_remove_flow():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    upd = ls.update_profile("eastmoney", notes="扫码来的", probe_url="https://x/")
    assert upd["notes"] == "扫码来的" and upd["probe_url"] == "https://x/"
    with pytest.raises(ls.LoginError) as exc:
        ls.update_profile("eastmoney", cookies=[1])
    assert exc.value.code == "E_PROFILE_FIELD_READONLY"
    renamed = ls.rename_profile("eastmoney", "em-main")
    assert renamed["name"] == "em-main"
    assert ls.get_profile("em-main").notes == "扫码来的"
    assert ls.remove_profile("em-main")["removed"] == "em-main"
    with pytest.raises(ls.LoginError) as exc2:
        ls.get_profile("em-main")
    assert exc2.value.code == "E_PROFILE_NOT_FOUND"


def test_list_profiles_domain_filter():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    ls.add_profile("xueqiu", "xueqiu.com",
                   cookies=[{"name": "xq_a_token", "value": SECRET,
                             "domain": ".xueqiu.com", "path": "/",
                             "expires": int(time.time()) + 86400 * 5}])
    assert len(ls.list_profiles()) == 2
    assert [p["name"] for p in ls.list_profiles("sub.eastmoney.com")] == ["eastmoney"]
    assert SECRET not in json.dumps(ls.list_profiles(), ensure_ascii=False)


# ─── 3) 健康度 ─────────────────────────────────────────────────────────────

def test_health_statuses():
    ls.add_profile("fresh", "a.com", cookies=_cookies(30))
    ls.add_profile("expiring", "b.com", cookies=_cookies(1))
    ls.add_profile("dead", "c.com", cookies=_cookies(-3))
    ls.add_profile("sess", "d.com", cookies=[{"name": "s", "value": "1",
                                             "domain": "d.com", "path": "/"}])
    got = {p["name"]: p["status"] for p in ls.list_profiles()}
    assert got == {"fresh": "fresh", "expiring": "expiring",
                   "dead": "expired", "sess": "session_only"}


def test_login_status_report_buckets():
    ls.add_profile("dead", "c.com", cookies=_cookies(-3))
    rep = ls.login_status_report()
    assert rep["total"] == 1
    assert rep["by_status"]["expired"] == ["dead"]
    assert "重新登录" in rep["next_step"]
    assert SECRET not in json.dumps(rep, ensure_ascii=False)


def test_storage_state_export_shape(tmp_path):
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    ss = ls.storage_state("eastmoney")
    assert set(ss) == {"cookies", "origins"}
    assert all("expires" in c for c in ss["cookies"])
    out = ls.write_storage_state("eastmoney", str(tmp_path / "sub" / "ss.json"))
    assert Path(out).is_file()
    assert json.loads(Path(out).read_text(encoding="utf-8"))["cookies"]


def test_browser_context_kwargs_and_reject():
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    kw = ls.browser_context_kwargs("eastmoney")
    assert kw["storage_state"]["cookies"]

    class Ctx:
        def add_cookies(self, payload):
            raise RuntimeError("domain mismatch")

    with pytest.raises(ls.LoginError) as exc:
        ls.apply_to_browser_context(Ctx(), "eastmoney")
    assert exc.value.code == "E_BROWSER_COOKIE_REJECT"


# ─── 4) check_login ────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, text="", status=200):
        self.text = text
        self.status_code = status
        self.content = text.encode("utf-8")


def test_check_login_expired_short_circuits(monkeypatch):
    ls.add_profile("dead", "c.com", cookies=_cookies(-3))

    def _boom(*a, **k):
        raise AssertionError("过期档案不该发请求")

    import http_utils as hu
    monkeypatch.setattr(hu, "http_get", _boom)
    res = ls.check_login(name="dead")
    assert res["logged_in"] is False and res["verdict"] == "expired"
    assert "wait_for_manual_login" in res["next_step"]


def test_check_login_logged_in(monkeypatch):
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    import http_utils as hu
    seen = {}

    def fake_get(url, **kw):
        seen["url"] = url
        seen["session_headers"] = getattr(kw.get("session"), "headers", {})
        return _Resp("<html>个人中心 退出登录</html>")

    monkeypatch.setattr(hu, "http_get", fake_get)
    res = ls.check_login(name="eastmoney")
    assert res["logged_in"] is True and res["verdict"] == "logged_in"
    assert res["cookies_injected"] == 2
    assert SECRET in seen["session_headers"]["Cookie"]


def test_check_login_wall_and_403(monkeypatch):
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    import http_utils as hu
    monkeypatch.setattr(hu, "http_get",
                        lambda url, **kw: _Resp("<div>请先登录</div>"))
    res = ls.check_login(name="eastmoney")
    assert res["logged_in"] is False and res["verdict"] == "logged_out"
    assert res["evidence"]["login_wall_seen"] is True

    monkeypatch.setattr(hu, "http_get",
                        lambda url, **kw: _Resp("blocked", status=403))
    res2 = ls.check_login(name="eastmoney")
    assert res2["verdict"] == "http_403"
    assert "AntiBlockPipeline" in res2["next_step"]


def test_check_login_unknown_and_unreachable(monkeypatch):
    ls.add_profile("eastmoney", "eastmoney.com", cookies=_cookies())
    import http_utils as hu
    monkeypatch.setattr(hu, "http_get", lambda url, **kw: _Resp("<p>行情</p>"))
    res = ls.check_login(name="eastmoney")
    assert res["logged_in"] is None and res["verdict"] == "unknown"
    assert "success_markers" in res["next_step"]

    monkeypatch.setattr(hu, "http_get", lambda url, **kw: None)
    monkeypatch.setattr(hu, "get_diagnostic",
                        lambda code, url: {"title": "超时", "suggestion": "降低并发"})
    res2 = ls.check_login(name="eastmoney")
    assert res2["verdict"] == "unreachable" and res2["logged_in"] is None
    assert "降低并发" in res2["next_step"]


def test_check_login_without_target_raises():
    with pytest.raises(ls.LoginError) as exc:
        ls.check_login()
    assert exc.value.code == "E_CHECK_NO_TARGET"


# ─── 5) 人工登录降级与自检 ─────────────────────────────────────────────────

def test_wait_for_manual_login_without_playwright(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def _blocked(name, *a, **k):
        if name.startswith("playwright"):
            raise ImportError("no playwright")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    out = ls.wait_for_manual_login("x", "https://xueqiu.com/login")
    assert out["ok"] is False
    assert out["reason"] == "playwright_not_installed"
    assert "pip install playwright" in out["next_step"]


def test_self_check_ok():
    assert ls.self_check()["ok"] is True


def test_to_epoch_accepts_common_shapes():
    assert ls._to_epoch(1900000000) == 1900000000.0
    assert ls._to_epoch(1900000000000) == 1900000000.0
    assert ls._to_epoch("1900000000") == 1900000000.0
    assert ls._to_epoch("2026-10-01 12:00:00")
    assert ls._to_epoch("2026-10-01T12:00:00Z")
    assert ls._to_epoch("不是时间") is None
    assert ls._to_epoch(None) is None

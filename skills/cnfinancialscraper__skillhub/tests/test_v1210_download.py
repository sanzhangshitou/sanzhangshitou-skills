# -*- coding: utf-8 -*-
"""
v12.1.0 测试套件 — 打包下载强化 crawl_packager

全部离线：交付包落 tmp_path（源码树里不留产物），下载一律用注入的 downloader
桩函数回放，不访问网络。

覆盖：
1. 确定性打包     — 同输入两次 build 的 zip sha256 完全一致、条目时间戳固定
2. 内容去重       — 同内容文件只入包一份，manifest.duplicates 有记录
3. 流式写入       — 禁用 Path.read_bytes 后仍能打包（证明没整文件入内存）
4. 单文件上限     — 超限抛 ValueError(E_FILE_TOO_LARGE) 且不留半截包
5. list / extract — 往返、overwrite 语义、先验后解
6. zip-slip       — "../evil.txt" / 绝对路径 / 符号链接一律拒绝且不落盘
7. zip-bomb       — 声明解压总量超限 → E_ZIP_BOMB
8. verify 增强    — 篡改 / 字节数不符 / 多余 / 缺失 / 1.0 旧包兼容
9. package_remote_files — 重试、退避、续跑、并发顺序、expected_sha256
10. retry_failed_downloads — 只重下失败项并合并旧包成功文件
"""
from __future__ import annotations

import hashlib
import json
import sys
import time as _time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import crawl_packager as cp  # noqa: E402


# ─── 小工具 ───────────────────────────────────────────────────────────────

def _write(tmp_path: Path, name: str, body) -> Path:
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(body, bytes):
        p.write_bytes(body)
    else:
        p.write_text(body, encoding="utf-8")
    return p


def _sha(path) -> str:
    h = hashlib.sha256()
    with open(str(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _make_package(tmp_path: Path, name: str = "pk", **kwargs):
    a = _write(tmp_path, "a.json", '{"k": 1}')
    b = _write(tmp_path, "sub/b.md", "# b\n")
    return cp.build_delivery_package([str(a), str(b)], zip_name=name,
                                     output_dir=str(tmp_path / "out"),
                                     manifest_payload={"topic": "华夏基金"},
                                     **kwargs)


def _manifest_of(zip_path) -> dict:
    with zipfile.ZipFile(str(zip_path)) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))


def _rewrite_zip(src, dst, replace=None, drop=(), add=None) -> None:
    """重写一个 zip：替换/删除/追加条目（用于构造被篡改的交付包）。"""
    replace = replace or {}
    add = add or {}
    with zipfile.ZipFile(str(src)) as zin, \
            zipfile.ZipFile(str(dst), "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.filename in drop:
                continue
            data = replace.get(info.filename, zin.read(info.filename))
            zout.writestr(info.filename, data)
        for name, data in add.items():
            zout.writestr(name, data)


# ─── 1) 确定性打包 ────────────────────────────────────────────────────────

def test_build_is_deterministic(tmp_path):
    a = _write(tmp_path, "a.json", '{"k": 1}')
    b = _write(tmp_path, "中文说明.md", "# 摘要\n内容\n")
    out1 = cp.build_delivery_package([str(a), str(b)], zip_name="det",
                                     output_dir=str(tmp_path / "o1"))
    out2 = cp.build_delivery_package([str(a), str(b)], zip_name="det",
                                     output_dir=str(tmp_path / "o2"))
    assert {out1["zip_path"], out2["zip_path"]} == {
        str(tmp_path / "o1" / "det.zip"), str(tmp_path / "o2" / "det.zip")}
    # 两个 zip 字节完全一致（文件 sha256 与服务端算出的 zip_sha256 三方相等）
    assert _sha(out1["zip_path"]) == _sha(out2["zip_path"])
    assert out1["zip_sha256"] == out2["zip_sha256"] == _sha(out1["zip_path"])

    with zipfile.ZipFile(out1["zip_path"]) as zf:
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0)
                   for i in zf.infolist())
        # 写入顺序按 arcname 排序 → 也可断言
        assert zf.namelist() == sorted(zf.namelist())
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert man["capabilities"] == {"deterministic": True, "dedupe": True,
                                   "streaming": True}
    assert man["schema_version"] == cp.DELIVERY_SCHEMA_VERSION


def test_build_nondeterministic_still_works(tmp_path):
    a = _write(tmp_path, "a.txt", "x")
    out = cp.build_delivery_package([str(a)], zip_name="nondet",
                                    output_dir=str(tmp_path / "out"),
                                    deterministic=False, dedupe=False)
    man = _manifest_of(out["zip_path"])
    assert man["capabilities"] == {"deterministic": False, "dedupe": False,
                                   "streaming": True}
    assert cp.verify_delivery_package(out["zip_path"])["ok"] is True


# ─── 2) 内容去重 ──────────────────────────────────────────────────────────

def test_build_dedupes_identical_content(tmp_path):
    a = _write(tmp_path, "one.txt", "同一份内容")
    b = _write(tmp_path, "two.txt", "同一份内容")
    out = cp.build_delivery_package([str(a), str(b)], zip_name="dd",
                                    output_dir=str(tmp_path / "out"))
    assert out["file_count"] == 1
    assert out["total_bytes"] == a.stat().st_size
    assert out["duplicates"] == [{"name": "two.txt",
                                  "kept_as": "data/one.txt"}]
    with zipfile.ZipFile(out["zip_path"]) as zf:
        data_names = [n for n in zf.namelist() if n.startswith("data/")]
    assert data_names == ["data/one.txt"]
    man = _manifest_of(out["zip_path"])
    assert man["file_count"] == 1 and len(man["files"]) == 1
    assert man["duplicates"] == [{"name": "two.txt",
                                  "kept_as": "data/one.txt"}]
    assert cp.verify_delivery_package(out["zip_path"])["ok"] is True

    kept = cp.build_delivery_package([str(a), str(b)], zip_name="dd2",
                                     output_dir=str(tmp_path / "out"),
                                     dedupe=False)
    assert kept["file_count"] == 2 and kept["duplicates"] == []
    assert cp.verify_delivery_package(kept["zip_path"])["ok"] is True


# ─── 3) 流式写入 ──────────────────────────────────────────────────────────

def test_build_never_reads_whole_file(tmp_path, monkeypatch):
    a = _write(tmp_path, "a.bin", b"x" * 4096)
    b = _write(tmp_path, "b.txt", "文本内容")

    def _boom(*args, **kwargs):
        raise AssertionError("build 不应调用 Path.read_bytes（整文件读入内存）")

    monkeypatch.setattr(Path, "read_bytes", _boom)
    out = cp.build_delivery_package([str(a), str(b)], zip_name="stream",
                                    output_dir=str(tmp_path / "out"))
    assert out["file_count"] == 2
    with zipfile.ZipFile(out["zip_path"]) as zf:
        assert zf.read("data/a.bin") == b"x" * 4096
    assert cp.verify_delivery_package(out["zip_path"])["ok"] is True
    assert cp.list_delivery_package(out["zip_path"])["ok"] is True


# ─── 4) 单文件上限 ────────────────────────────────────────────────────────

def test_build_rejects_oversized_file(tmp_path):
    big = _write(tmp_path, "big.bin", b"y" * 2048)
    with pytest.raises(ValueError) as exc:
        cp.build_delivery_package([str(big)], zip_name="big",
                                  output_dir=str(tmp_path / "out"),
                                  max_file_bytes=1024)
    assert "E_FILE_TOO_LARGE" in str(exc.value)
    assert not (tmp_path / "out" / "big.zip").exists(), "不应该留下半截包"


# ─── 5) list / extract ────────────────────────────────────────────────────

def test_list_and_extract_roundtrip(tmp_path):
    out = _make_package(tmp_path, name="pk")
    listing = cp.list_delivery_package(out["zip_path"])
    assert listing["ok"] is True and listing["error"] == ""
    assert listing["schema_version"] == cp.DELIVERY_SCHEMA_VERSION == "1.1"
    assert listing["package_name"] == "pk.zip"
    assert listing["file_count"] == 2
    assert listing["total_bytes"] == out["total_bytes"]
    assert listing["has_readme"] is True
    assert listing["created_at"], "清单里应有可读的打包时间"
    assert {r["arcname"] for r in listing["files"]} == {"data/a.json",
                                                        "data/b.md"}
    assert all(len(r["sha256"]) == 64 for r in listing["files"])

    dest = tmp_path / "extracted"
    res = cp.extract_delivery_package(out["zip_path"], str(dest))
    assert res["ok"] is True and res["error"] == ""
    assert res["verify"]["ok"] is True
    assert len(res["extracted"]) == 4   # 2 个数据文件 + manifest + README
    assert (dest / "data" / "a.json").read_text(encoding="utf-8") == '{"k": 1}'
    assert (dest / "manifest.json").is_file()
    assert (dest / "README.md").is_file()

    again = cp.extract_delivery_package(out["zip_path"], str(dest))
    assert again["ok"] is True and again["extracted"] == []
    assert len(again["skipped"]) == 4

    over = cp.extract_delivery_package(out["zip_path"], str(dest),
                                       overwrite=True)
    assert over["ok"] is True and len(over["extracted"]) == 4


def test_list_and_extract_error_codes(tmp_path):
    assert cp.list_delivery_package(
        str(tmp_path / "none.zip"))["error"] == "E_ZIP_MISSING"
    assert cp.extract_delivery_package(
        str(tmp_path / "none.zip"), str(tmp_path / "ex"))["error"] == "E_ZIP_MISSING"

    plain = tmp_path / "plain.zip"
    with zipfile.ZipFile(str(plain), "w") as zf:
        zf.writestr("readme.txt", "hi")
    assert cp.list_delivery_package(str(plain))["error"] == "E_MANIFEST_MISSING"
    assert cp.extract_delivery_package(
        str(plain), str(tmp_path / "ex2"))["error"] == "E_MANIFEST_MISSING"

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    assert cp.list_delivery_package(str(broken))["error"] == "E_ZIP_UNREADABLE"
    assert cp.extract_delivery_package(
        str(broken), str(tmp_path / "ex3"))["error"] == "E_ZIP_UNREADABLE"


def test_extract_verify_gate_blocks_tampered_package(tmp_path):
    out = _make_package(tmp_path, name="gate")
    tampered = tmp_path / "gate_tampered.zip"
    _rewrite_zip(out["zip_path"], tampered,
                 replace={"data/a.json": b'{"k": 999}'})
    dest = tmp_path / "gate_out"
    res = cp.extract_delivery_package(str(tampered), str(dest))
    assert res["ok"] is False and res["error"] == "E_VERIFY_FAILED"
    assert res["verify"]["ok"] is False
    assert res["extracted"] == []
    assert not dest.exists() or not any(dest.rglob("*")), "校验失败不应写文件"
    # verify=False 时允许解出（调用方自担风险）
    forced = cp.extract_delivery_package(str(tampered), str(dest), verify=False)
    assert forced["ok"] is True and len(forced["extracted"]) == 4


# ─── 6) zip-slip ──────────────────────────────────────────────────────────

def _craft_zip(path: Path, entries, symlink=None) -> None:
    with zipfile.ZipFile(str(path), "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = 0o120777 << 16
            zf.writestr(info, "/etc/passwd")


def test_extract_rejects_dotdot_slip(tmp_path):
    evil = tmp_path / "evil.zip"
    _craft_zip(evil, [("../evil.txt", "pwn"), ("data/ok.txt", "ok")])
    dest = tmp_path / "safe"
    res = cp.extract_delivery_package(str(evil), str(dest), verify=False)
    assert res["ok"] is False and res["error"] == "E_ZIP_SLIP"
    assert "../evil.txt" in res["blocked"]
    assert not (tmp_path / "evil.txt").exists(), "越界文件绝不能落盘"
    assert not dest.exists(), "检测到越界条目应整包拒绝、不建目录"


def test_extract_rejects_absolute_and_symlink_entries(tmp_path):
    abs_zip = tmp_path / "abs.zip"
    _craft_zip(abs_zip, [("C:/Windows/evil.txt", "x"), ("data/ok.txt", "ok")])
    res = cp.extract_delivery_package(str(abs_zip), str(tmp_path / "s1"),
                                      verify=False)
    assert res["error"] == "E_ZIP_SLIP"

    link_zip = tmp_path / "link.zip"
    _craft_zip(link_zip, [("data/ok.txt", "ok")], symlink="data/link")
    res2 = cp.extract_delivery_package(str(link_zip), str(tmp_path / "s2"),
                                       verify=False)
    assert res2["error"] == "E_ZIP_SLIP"
    assert "data/link" in res2["blocked"]


# ─── 7) zip-bomb ──────────────────────────────────────────────────────────

def test_extract_rejects_declared_oversize(tmp_path):
    out = _make_package(tmp_path, name="bomb")
    dest = tmp_path / "bomb_out"
    res = cp.extract_delivery_package(out["zip_path"], str(dest),
                                      max_total_bytes=4)
    assert res["ok"] is False and res["error"] == "E_ZIP_BOMB"
    assert res["extracted"] == []
    assert not (dest / "data").exists()


# ─── 8) verify 增强 ───────────────────────────────────────────────────────

def test_verify_reports_new_fields(tmp_path):
    out = _make_package(tmp_path, name="v1")
    rep = cp.verify_delivery_package(out["zip_path"])
    assert rep["ok"] is True and rep["checked"] == 2
    assert rep["mismatched"] == [] and rep["size_mismatched"] == []
    assert rep["missing"] == [] and rep["extra"] == []
    assert rep["total_bytes_ok"] is True
    assert rep["has_readme"] is True
    assert rep["schema_version"] == cp.DELIVERY_SCHEMA_VERSION


def test_verify_detects_tamper_size_extra_missing(tmp_path):
    out = _make_package(tmp_path, name="v2")

    # 同长度篡改：sha256 不符但字节数一致
    same_len = tmp_path / "same_len.zip"
    _rewrite_zip(out["zip_path"], same_len,
                 replace={"data/a.json": b'{"k": 2}'})
    rep = cp.verify_delivery_package(str(same_len))
    assert rep["ok"] is False
    assert rep["mismatched"] == ["data/a.json"]
    assert rep["size_mismatched"] == []

    # 变长度篡改：sha256 与字节数都不符
    longer = tmp_path / "longer.zip"
    _rewrite_zip(out["zip_path"], longer,
                 replace={"data/a.json": b'{"k": 999}'})
    rep2 = cp.verify_delivery_package(str(longer))
    assert rep2["mismatched"] == ["data/a.json"]
    assert rep2["size_mismatched"] == ["data/a.json"]
    assert rep2["total_bytes_ok"] is False
    assert rep2["ok"] is False

    # 清单外多余
    extra_zip = tmp_path / "extra.zip"
    _rewrite_zip(out["zip_path"], extra_zip, add={"data/偷偷加的.txt": b"x"})
    rep3 = cp.verify_delivery_package(str(extra_zip))
    assert rep3["extra"] == ["data/偷偷加的.txt"] and rep3["ok"] is False

    # 清单有而包里没有
    miss_zip = tmp_path / "miss.zip"
    _rewrite_zip(out["zip_path"], miss_zip, drop=("data/b.md",))
    rep4 = cp.verify_delivery_package(str(miss_zip))
    assert rep4["missing"] == ["data/b.md"] and rep4["ok"] is False
    assert rep4["total_bytes_ok"] is False


def test_verify_accepts_legacy_1_0_package(tmp_path):
    data = b"legacy body"
    manifest = {
        "schema_version": "1.0",
        "package_name": "old.zip",
        "created_at": "2025-01-01 00:00:00",
        "file_count": 1,
        "total_bytes": len(data),
        "files": [{"arcname": "data/old.txt", "name": "old.txt",
                   "sha256": hashlib.sha256(data).hexdigest(),
                   "bytes": len(data)}],
    }
    z = tmp_path / "old.zip"
    with zipfile.ZipFile(str(z), "w") as zf:
        zf.writestr("data/old.txt", data)
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        zf.writestr("README.md", "# old")
    rep = cp.verify_delivery_package(str(z))
    assert rep["ok"] is True and rep["schema_version"] == "1.0"
    listing = cp.list_delivery_package(str(z))
    assert listing["ok"] is True and listing["capabilities"] == {}
    ex = cp.extract_delivery_package(str(z), str(tmp_path / "ex"))
    assert ex["ok"] is True


# ─── 9) package_remote_files 增强 ─────────────────────────────────────────

def test_remote_files_retries_with_backoff(tmp_path, monkeypatch):
    calls = {"n": 0}
    sleeps = []

    def downloader(url, save_dir=".", filename=None, timeout=20,
                   overwrite=False, **kw):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("connection reset")
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("body", encoding="utf-8")
        return str(p)

    monkeypatch.setattr(cp.time, "sleep", lambda sec: sleeps.append(sec))
    res = cp.package_remote_files(["https://x.cn/1.pdf"], zip_name="retry3",
                                  output_dir=str(tmp_path / "out"),
                                  downloader=downloader, retries=2)
    assert res["downloaded"] == 1 and res["failed"] == []
    assert res["retried"] == 2
    assert [round(s, 3) for s in sleeps] == [0.5, 1.0]
    assert res["elapsed_ms"] >= 0


def test_remote_files_records_attempts_and_backoff_cap(tmp_path, monkeypatch):
    sleeps = []

    def downloader(url, save_dir=".", filename=None, timeout=20,
                   overwrite=False, **kw):
        if "dead" in url:
            raise RuntimeError("503 Service Unavailable")
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("ok", encoding="utf-8")
        return str(p)

    monkeypatch.setattr(cp.time, "sleep", lambda sec: sleeps.append(sec))
    res = cp.package_remote_files(
        ["https://x.cn/alive.txt", "https://x.cn/dead.pdf"],
        zip_name="cap", output_dir=str(tmp_path / "out"),
        downloader=downloader, retries=3,
        backoff_base=1.0, backoff_cap=1.5)
    assert res["downloaded"] == 1
    assert [round(s, 3) for s in sleeps] == [1.0, 1.5, 1.5]
    assert res["failed"][0]["attempts"] == 4
    assert res["failed"][0]["retries"] == 3
    assert "503" in res["failed"][0]["reason"]


def test_remote_files_resume_skips_existing(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "1.txt").write_text("已存在", encoding="utf-8")
    calls = []

    def downloader(url, save_dir=".", filename=None, **kw):
        calls.append(url)
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("new", encoding="utf-8")
        return str(p)

    res = cp.package_remote_files(["https://x.cn/1.txt"], zip_name="resume",
                                  output_dir=str(tmp_path / "out"),
                                  work_dir=str(work), downloader=downloader)
    assert calls == [], "已存在的文件不应再下载"
    assert res["skipped_existing"] == 1
    assert res["downloaded"] == 1
    assert (work / "1.txt").read_text(encoding="utf-8") == "已存在"
    with zipfile.ZipFile(res["zip_path"]) as zf:
        assert zf.read("data/1.txt").decode("utf-8") == "已存在"


def test_remote_files_workers_keep_input_order(tmp_path):
    def downloader(url, save_dir=".", filename=None, timeout=20,
                   overwrite=False, **kw):
        idx = int(url.rsplit("/", 1)[-1].split(".")[0])
        _time.sleep(0.02 * (5 - idx))       # 越靠前越慢，打乱完成顺序
        if idx in (2, 4):
            raise RuntimeError("boom")
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("body-%d" % idx, encoding="utf-8")
        return str(p)

    urls = ["https://x.cn/%d.txt" % i for i in range(1, 6)]
    seen = []
    res = cp.package_remote_files(
        urls, zip_name="par", output_dir=str(tmp_path / "out"),
        downloader=downloader, retries=0, workers=3,
        progress_callback=lambda done, total, url: seen.append((done, total)))
    assert res["requested"] == 5 and res["downloaded"] == 3
    # 失败清单顺序 = 输入顺序（并发下不能乱）
    assert [f["url"] for f in res["failed"]] == ["https://x.cn/2.txt",
                                                "https://x.cn/4.txt"]
    man = _manifest_of(res["zip_path"])
    assert [r["name"] for r in man["files"]] == ["1.txt", "3.txt", "5.txt"]
    assert sorted(d for d, _ in seen) == [1, 2, 3, 4, 5]


def test_remote_files_expected_sha256(tmp_path):
    def downloader(url, save_dir=".", filename=None, timeout=20,
                   overwrite=False, **kw):
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("bad", encoding="utf-8")
        return str(p)

    good_sha = hashlib.sha256(b"good").hexdigest()
    res = cp.package_remote_files(
        ["https://x.cn/a.txt", "https://x.cn/b.txt"], zip_name="sha",
        output_dir=str(tmp_path / "out"), downloader=downloader, retries=0,
        expected_sha256={"https://x.cn/a.txt": good_sha})
    assert res["downloaded"] == 1
    assert res["failed"][0]["url"] == "https://x.cn/a.txt"
    assert res["failed"][0]["reason"].startswith("E_SHA256_MISMATCH")

    right = hashlib.sha256(b"bad").hexdigest()
    res2 = cp.package_remote_files(
        ["https://x.cn/c.txt"], zip_name="sha2",
        output_dir=str(tmp_path / "out"), downloader=downloader, retries=0,
        expected_sha256={"https://x.cn/c.txt": right})
    assert res2["downloaded"] == 1 and res2["failed"] == []


# ─── 10) 失败重下 ─────────────────────────────────────────────────────────

def test_retry_failed_downloads_recovers_and_merges(tmp_path):
    def first_downloader(url, save_dir=".", filename=None, timeout=20,
                         overwrite=False, **kw):
        if "dead" in url:
            raise RuntimeError("503 Service Unavailable")
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("body of %s" % url, encoding="utf-8")
        return str(p)

    old = cp.package_remote_files(
        ["https://x.cn/ok1.pdf", "https://x.cn/dead.pdf|失败公告.pdf"],
        zip_name="round1", output_dir=str(tmp_path / "out"),
        downloader=first_downloader, retries=0)
    assert old["downloaded"] == 1
    assert [f["url"] for f in old["failed"]] == ["https://x.cn/dead.pdf"]
    assert cp.verify_delivery_package(old["zip_path"])["ok"] is True

    def second_downloader(url, save_dir=".", filename=None, timeout=20,
                          overwrite=False, **kw):
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("recovered body", encoding="utf-8")
        return str(p)

    work = tmp_path / "retry_work"
    res = cp.retry_failed_downloads(
        previous_zip=old["zip_path"], zip_name="round2",
        output_dir=str(tmp_path / "out"), work_dir=str(work),
        downloader=second_downloader, retries=0)
    assert res["attempted"] == 1
    assert res["recovered"] == 1
    assert res["still_failed"] == 0
    assert res["still_failed_items"] == []
    assert res["retry_of"] == "round1.zip"
    assert cp.verify_delivery_package(res["zip_path"])["ok"] is True
    # 旧包成功文件被解到 work_dir 并带进新包
    assert (work / "data" / "ok1.pdf").is_file()
    man = _manifest_of(res["zip_path"])
    names = {r["name"] for r in man["files"]}
    assert names == {"ok1.pdf", "失败公告.pdf"}
    assert man["payload"]["retry_of"] == "round1.zip"
    assert man["payload"]["source"] == "retry_failed_downloads"


def test_retry_failed_downloads_partial_still_failed(tmp_path):
    def downloader(url, save_dir=".", filename=None, **kw):
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("ok", encoding="utf-8")
        return str(p)

    base = cp.package_remote_files(["https://x.cn/keep.txt"], zip_name="r1",
                                   output_dir=str(tmp_path / "out"),
                                   downloader=downloader, retries=0)

    def flaky(url, save_dir=".", filename=None, **kw):
        if "stilldead" in url:
            raise RuntimeError("timeout")
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        p.write_text("fresh", encoding="utf-8")
        return str(p)

    res = cp.retry_failed_downloads(
        urls=["https://x.cn/good.txt", "https://x.cn/stilldead.pdf"],
        previous_zip=base["zip_path"], zip_name="r2",
        output_dir=str(tmp_path / "out"),
        downloader=flaky, retries=0)
    assert res["attempted"] == 2 and res["recovered"] == 1
    assert res["still_failed"] == 1
    assert res["still_failed_items"][0]["url"] == "https://x.cn/stilldead.pdf"
    assert res["still_failed_items"][0]["attempts"] == 1
    assert cp.verify_delivery_package(res["zip_path"])["ok"] is True
    man = _manifest_of(res["zip_path"])
    assert len(man["failed"]) == 1


def test_retry_failed_downloads_error_shapes(tmp_path):
    missing = cp.retry_failed_downloads(previous_zip=str(tmp_path / "nope.zip"))
    assert missing["ok"] is False and missing["error"] == "E_ZIP_MISSING"

    out = _make_package(tmp_path, name="nofail")
    none = cp.retry_failed_downloads(previous_zip=out["zip_path"],
                                     zip_name="nofail2",
                                     output_dir=str(tmp_path / "out"))
    # 旧包无失败项：用旧成功文件重建新包，0 条尝试
    assert none["attempted"] == 0 and none["recovered"] == 0
    assert none["still_failed"] == 0
    assert cp.verify_delivery_package(none["zip_path"])["ok"] is True

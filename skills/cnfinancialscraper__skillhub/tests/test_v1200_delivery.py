# -*- coding: utf-8 -*-
"""
v12.0.0 测试套件 — 交付打包与清单校验 crawl_packager

全部离线：交付包落在 tmp_path（源码树里不留产物），下载用注入的 downloader 桩函数回放。

覆盖：
1. build_delivery_package — manifest 结构、sha256 正确、同名去重、缺文件跳过、README 摘要
2. verify_delivery_package — 通过 / 内容被改 / 文件缺失 / 清单外多余 / 非交付包 / 坏包
3. package_remote_files   — 单条失败自动重下、失败清单入包、临时目录回收、空清单报错
4. 既有能力不回归         — package()/package_from_files() 仍能出包
"""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import crawl_packager as cp  # noqa: E402


# ─── 1) 构建交付包 ─────────────────────────────────────────────────────────

def _write(tmp_path: Path, name: str, body: str) -> Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


def test_build_manifest_shape_and_hashes(tmp_path):
    a = _write(tmp_path, "回执.json", json.dumps({"records": [1, 2, 3]},
                                                ensure_ascii=False))
    b = _write(tmp_path, "回执 说明.md", "# 回执\n中文内容\n")
    out = cp.build_delivery_package([str(a), str(b)], zip_name="t1",
                                   output_dir=str(tmp_path / "out"),
                                   manifest_payload={"topic": "华夏基金",
                                                     "records": 3})
    assert Path(out["zip_path"]).is_file()
    assert out["file_count"] == 2
    assert out["total_bytes"] == a.stat().st_size + b.stat().st_size
    with zipfile.ZipFile(out["zip_path"]) as zf:
        names = zf.namelist()
        assert "manifest.json" in names and "README.md" in names
        assert set(names) - {"manifest.json", "README.md"} == {"data/回执.json",
                                                              "data/回执 说明.md"}
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert man["schema_version"] == cp.DELIVERY_SCHEMA_VERSION
        assert man["payload"]["topic"] == "华夏基金"
        rec = next(r for r in man["files"] if r["name"] == "回执.json")
        assert rec["sha256"] == hashlib.sha256(a.read_bytes()).hexdigest()
        assert rec["bytes"] == a.stat().st_size
        readme = zf.read("README.md").decode("utf-8")
        assert "文件清单" in readme and "topic：华夏基金" in readme
        assert "校验完整性" in readme


def test_build_dedupes_same_basename(tmp_path):
    x = _write(tmp_path, "报告.txt", "第一个")
    sub = tmp_path / "b"
    sub.mkdir()
    y = sub / "报告.txt"
    y.write_text("第二个", encoding="utf-8")
    out = cp.build_delivery_package([str(x), str(y)], zip_name="t2",
                                   output_dir=str(tmp_path / "out"))
    assert out["file_count"] == 2
    with zipfile.ZipFile(out["zip_path"]) as zf:
        arcs = [n for n in zf.namelist() if n.startswith("data/")]
        assert len(set(arcs)) == 2
        bodies = {zf.read(n).decode("utf-8") for n in arcs}
        assert bodies == {"第一个", "第二个"}


def test_build_skips_missing_and_raises_when_nothing(tmp_path):
    a = _write(tmp_path, "a.txt", "x")
    out = cp.build_delivery_package([str(a), str(tmp_path / "nope.txt")],
                                   zip_name="t3", output_dir=str(tmp_path / "out"))
    assert out["skipped"] == [str(tmp_path / "nope.txt")]
    with pytest.raises(ValueError):
        cp.build_delivery_package([str(tmp_path / "nope2.txt")],
                                  output_dir=str(tmp_path / "out"))
    with pytest.raises(ValueError):
        cp.build_delivery_package([], output_dir=str(tmp_path / "out"))


def test_build_records_failed_list_in_readme(tmp_path):
    a = _write(tmp_path, "a.txt", "x")
    out = cp.build_delivery_package([str(a)], zip_name="t4",
                                   output_dir=str(tmp_path / "out"),
                                   failed=[{"name": "东财", "reason": "超时"},
                                           {"name": "Wind", "reason": "需要登录"}])
    with zipfile.ZipFile(out["zip_path"]) as zf:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        readme = zf.read("README.md").decode("utf-8")
    assert len(man["failed"]) == 2
    assert "本次未取到的部分" in readme and "需要登录" in readme
    assert out["manifest_sha256"] != ""


def test_manifest_never_leaks_absolute_source_paths(tmp_path):
    a = _write(tmp_path, "a.txt", "x")
    out = cp.build_delivery_package([str(a)], zip_name="t5",
                                   output_dir=str(tmp_path / "out"))
    with zipfile.ZipFile(out["zip_path"]) as zf:
        man_text = zf.read("manifest.json").decode("utf-8")
    assert str(tmp_path) not in man_text
    assert a.name in man_text


# ─── 2) 校验 ───────────────────────────────────────────────────────────────

def _mk(tmp_path, name="t", files=None):
    files = files or {"a.json": '{"k": 1}', "b.md": "# b\n"}
    paths = [_write(tmp_path, k, v) for k, v in files.items()]
    return cp.build_delivery_package([str(p) for p in paths], zip_name=name,
                                     output_dir=str(tmp_path / "out"))


def test_verify_ok(tmp_path):
    out = _mk(tmp_path)
    rep = cp.verify_delivery_package(out["zip_path"])
    assert rep["ok"] and rep["checked"] == 2
    assert rep["package_name"] == "t.zip"
    assert not rep["mismatched"] and not rep["missing"] and not rep["extra"]


def test_verify_detects_content_change(tmp_path):
    out = _mk(tmp_path, name="tamper")
    work = tmp_path / "cut"
    work.mkdir()
    with zipfile.ZipFile(out["zip_path"]) as zf:
        zf.extractall(work)
    (work / "data" / "a.json").write_text('{"k": 999}', encoding="utf-8")
    with zipfile.ZipFile(out["zip_path"], "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(work.rglob("*")):
            if f.is_file():
                zf.write(f, str(f.relative_to(work)).replace("\\", "/"))
    rep = cp.verify_delivery_package(out["zip_path"])
    assert rep["ok"] is False
    assert rep["mismatched"] == ["data/a.json"]
    assert rep["checked"] == 2


def test_verify_detects_missing_and_extra(tmp_path):
    out = _mk(tmp_path, name="miss")
    work = tmp_path / "cut2"
    work.mkdir()
    with zipfile.ZipFile(out["zip_path"]) as zf:
        zf.extractall(work)
    (work / "data" / "b.md").unlink()
    extra = work / "data" / "偷偷加的.txt"
    extra.write_text("x", encoding="utf-8")
    with zipfile.ZipFile(out["zip_path"], "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(work.rglob("*")):
            if f.is_file():
                zf.write(f, str(f.relative_to(work)).replace("\\", "/"))
    rep = cp.verify_delivery_package(out["zip_path"])
    assert rep["ok"] is False
    assert rep["missing"] == ["data/b.md"]
    assert rep["extra"] == ["data/偷偷加的.txt"]


def test_verify_rejects_non_delivery_and_bad_zip(tmp_path):
    plain = tmp_path / "plain.zip"
    with zipfile.ZipFile(plain, "w") as zf:
        zf.writestr("readme.txt", "hi")
    rep = cp.verify_delivery_package(str(plain))
    assert rep["error"] == "E_MANIFEST_MISSING" and rep["ok"] is False
    assert "不是交付包" in rep["reason"]

    assert cp.verify_delivery_package(str(tmp_path / "none.zip"))["error"] == "E_ZIP_MISSING"

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip at all")
    rep2 = cp.verify_delivery_package(str(broken))
    assert rep2["error"] == "E_ZIP_UNREADABLE"


# ─── 3) 失败重下 ───────────────────────────────────────────────────────────

def test_package_remote_files_retries_and_reports(tmp_path):
    hits = []

    def downloader(url, save_dir=".", filename=None, timeout=20, overwrite=False,
                   **kw):
        hits.append((url, overwrite))
        p = Path(save_dir) / (filename or url.rsplit("/", 1)[-1])
        if "flaky" in url and not overwrite:
            return None
        if "dead" in url:
            raise RuntimeError("404 Not Found")
        p.write_text(f"body of {url}", encoding="utf-8")
        return str(p)

    res = cp.package_remote_files(
        ["https://x.cn/a.pdf", "https://x.cn/flaky.pdf|临时.pdf",
         "https://x.cn/dead.pdf"],
        zip_name="remote", output_dir=str(tmp_path / "out"),
        downloader=downloader, retries=2)
    assert res["requested"] == 3 and res["downloaded"] == 2
    assert res["retried"] == 3
    assert [f["url"] for f in res["failed"]] == ["https://x.cn/dead.pdf"]
    assert "404" in res["failed"][0]["reason"]
    assert res["failed"][0]["retries"] == 2
    rep = cp.verify_delivery_package(res["zip_path"])
    assert rep["ok"], rep
    with zipfile.ZipFile(res["zip_path"]) as zf:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert man["payload"]["downloaded"] == 2
        assert len(man["failed"]) == 1
    assert any(ov for _, ov in hits)  # 重下时确实带上了 overwrite


def test_package_remote_files_cleans_own_temp(tmp_path):
    def downloader(url, save_dir=".", filename=None, **kw):
        p = Path(save_dir) / (filename or "f.txt")
        p.write_text("x", encoding="utf-8")
        return str(p)

    before = set(Path(cp.TEMP_DIR).glob("dl_*")) if cp.TEMP_DIR.exists() else set()
    res = cp.package_remote_files(["https://x.cn/1.txt"], zip_name="clean",
                                 output_dir=str(tmp_path / "out"),
                                 downloader=downloader)
    after = set(Path(cp.TEMP_DIR).glob("dl_*"))
    assert after == before, "临时下载目录没有被回收"
    assert Path(res["zip_path"]).is_file()


def test_package_remote_files_progress_and_empty(tmp_path):
    seen = []

    def downloader(url, save_dir=".", filename=None, **kw):
        p = Path(save_dir) / (filename or "f.txt")
        p.write_text("x", encoding="utf-8")
        return str(p)

    cp.package_remote_files(["https://x.cn/1.txt", "https://x.cn/2.txt"],
                            zip_name="prog", output_dir=str(tmp_path / "out"),
                            downloader=downloader, retries=0,
                            progress_callback=lambda d, t, u: seen.append((d, t, u)))
    assert [s[:2] for s in seen] == [(1, 2), (2, 2)]

    with pytest.raises(ValueError):
        cp.package_remote_files([], output_dir=str(tmp_path / "out"))


def test_package_remote_files_keeps_work_dir_when_given(tmp_path):
    def downloader(url, save_dir=".", filename=None, **kw):
        p = Path(save_dir) / "keep.txt"
        p.write_text("x", encoding="utf-8")
        return str(p)

    work = tmp_path / "keep_dir"
    res = cp.package_remote_files(["https://x.cn/1.txt"], zip_name="keep",
                                 output_dir=str(tmp_path / "out"),
                                 work_dir=str(work), downloader=downloader,
                                 retries=0)
    assert work.is_dir()
    assert (work / "keep.txt").is_file()
    assert Path(res["zip_path"]).is_file()


# ─── 4) 既有打包能力 ───────────────────────────────────────────────────────

def test_legacy_package_still_works(tmp_path):
    pack = cp.CrawlPackager(output_dir=str(tmp_path))
    zip_path = pack.package([{"name": "华夏基金", "content": "管理规模 1.2 万亿",
                             "category": "机构", "source_url": "https://a"}],
                           zip_name="legacy")
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        assert any(n.endswith("metadata.json") for n in names)
        assert any("机构" in n for n in names)


def test_legacy_package_from_files(tmp_path):
    a = _write(tmp_path, "r1.txt", "1")
    b = _write(tmp_path, "r2.txt", "2")
    zip_path = cp.package_files([str(a), str(b)], zip_name="files",
                               output_dir=str(tmp_path))
    with zipfile.ZipFile(zip_path) as zf:
        assert set(zf.namelist()) == {"r1.txt", "r2.txt"}

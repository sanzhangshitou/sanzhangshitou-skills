# -*- coding: utf-8 -*-
"""stdio_guard.py — MCP stdio 通道的静默调用护栏（v12.2.0，零 pip 依赖）。

背景：v12.0/12.1 的 ``_v12_quiet`` 直接把进程级 ``sys.stdout`` 指向 ``sys.stderr``，
调用结束后再还原。这个做法有两个问题：

1. MCP 走 stdio 传输时，协议帧与工具的业务 ``print`` 共用同一个进程；
   ``asyncio.to_thread`` 下多个工具并发，A 工具替换 ``sys.stdout`` 期间，
   B 工具（乃至 MCP 框架自己）写入的帧会被吞到 stderr，客户端直接断帧。
2. A/B 各自保存的 ``old`` 若发生嵌套，还原顺序错乱会让 stdout 永久指向 stderr。

本模块改为**按模块注入局部 print**：只替换被调用函数所在模块（以及本 skill
已加载模块）的 ``print`` 名字，``sys.stdout`` 对象自始至终不动；注入期间用
进程级可重入锁串行化，避免并发调用互相覆盖；捕获到的内容统一转发 stderr，
便于排障且不污染协议流。

用法::

    from stdio_guard import quiet_call
    result = quiet_call(crawl_packager.build_delivery_package, paths, zip_name="q3")
"""
from __future__ import annotations

import builtins
import io
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Iterable

_LOCK = threading.RLock()
_MISSING = object()
_SCRIPTS_DIR = Path(__file__).resolve().parent
#: 必须持有 builtins 的原始 print：护栏自身模块的 globals 也在注入范围内，
#: 若在这里写裸 print(...) 会解析到被注入的 _quiet_print，造成无限递归。
_BUILTIN_PRINT = builtins.print


def _skill_module_globals() -> list:
    """已加载、且文件位于本 skill scripts/ 目录下的模块的 globals 列表。"""
    out = []
    for mod in list(sys.modules.values()):
        filename = getattr(mod, "__file__", None)
        if not filename:
            continue
        try:
            if Path(filename).resolve().parent != _SCRIPTS_DIR:
                continue
        except (OSError, ValueError):
            continue
        namespace = getattr(mod, "__dict__", None)
        if isinstance(namespace, dict):
            out.append(namespace)
    return out


def _targets(func: Callable, extra_modules: Iterable[Any] | None = None) -> list:
    """收集需要临时替换 print 的命名空间（按 id 去重）。"""
    found: list = []
    seen: set[int] = set()

    def add(namespace: Any) -> None:
        if isinstance(namespace, dict) and id(namespace) not in seen:
            seen.add(id(namespace))
            found.append(namespace)

    add(getattr(func, "__globals__", None))
    for mod in extra_modules or ():
        add(getattr(mod, "__dict__", None) if not isinstance(mod, dict) else mod)
    for namespace in _skill_module_globals():
        add(namespace)
    return found


def quiet_call(func: Callable[..., Any], *args: Any,
               quiet_sink: io.StringIO | None = None,
               extra_modules: Iterable[Any] | None = None,
               **kwargs: Any) -> Any:
    """调用 ``func``，把它（及本 skill 模块）产生的 print 收进 stderr。

    Args:
        func: 要调用的函数（一般是给 CLI 用、成功路径会 print 的模块级函数）。
        quiet_sink: 传入 StringIO 时捕获内容只写入它、不转发 stderr（测试用）。
        extra_modules: 额外需要静默的模块对象/命名空间（可空）。

    Returns: ``func`` 的返回值；异常原样抛出，且 finally 必定还原所有 print。
    """
    stream: Any = quiet_sink if quiet_sink is not None else io.StringIO()

    def _quiet_print(*p_args: Any, **p_kwargs: Any) -> None:
        p_kwargs.pop("file", None)
        _BUILTIN_PRINT(*p_args, file=stream, **p_kwargs)

    with _LOCK:
        namespaces = _targets(func, extra_modules)
        saved = [(ns, ns.get("print", _MISSING)) for ns in namespaces]
        for ns in namespaces:
            ns["print"] = _quiet_print
        try:
            return func(*args, **kwargs)
        finally:
            for ns, old in saved:
                if old is _MISSING:
                    ns.pop("print", None)
                else:
                    ns["print"] = old
            if quiet_sink is None:
                text = stream.getvalue()
                if text.strip():
                    _BUILTIN_PRINT(f"[cnfs:quiet] {text.rstrip()}", file=sys.stderr)


def self_check() -> dict:
    """离线自检：证明静默调用既不漏内容、也不动全局 stdout。"""
    buf = io.StringIO()

    def noisy(value: int) -> int:
        print(f"line-{value}")
        return value

    before = sys.stdout
    value = quiet_call(noisy, 7, quiet_sink=buf)
    captured = buf.getvalue()
    return {
        "ok": value == 7 and "line-7" in captured and sys.stdout is before,
        "stdout_object_untouched": sys.stdout is before,
        "captured": captured.strip(),
        "mode": "module-local print injection (no sys.stdout reassignment)",
    }

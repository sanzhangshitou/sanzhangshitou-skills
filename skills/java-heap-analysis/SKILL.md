---
name: java-heap-analysis
version: 1.0.0
display_name: Java内存分析
display_name_en: Java Heap Analysis
description: Java内存分析 —— 离线解析 JVM 堆转储（.hprof）定位内存增长点与泄漏根因。当用户提供 .hprof 文件、要求排查 Java/JVM 内存上升、内存泄漏、OOM、分析堆转储、对比两份 dump 定位增长点，或提到 hprof / heap dump / jmap / 支配树 / 保留大小 / 直方图差分时使用。内置自研纯标准库 HPROF 解析器，无需 Eclipse MAT、JProfiler 或 jhat，可执行支配树保留大小计算、类直方图差分、静态字段溯源、按持有者聚合大数组、线程缓冲与会话年龄分布等分析。
description_zh: "Java内存分析：离线解析 JVM 堆转储（.hprof），定位内存增长点与泄漏根因。提供 .hprof 文件、排查 Java 内存上升 / 内存泄漏 / OOM、对比两份 dump 找增长点、或提到 hprof、heap dump、jmap、支配树、保留大小、直方图差分时使用。内置自研纯标准库 HPROF 解析器，无需 Eclipse MAT、JProfiler 或 jhat，支持支配树保留大小、类直方图差分、静态字段溯源、大数组持有者聚合、GC Roots 统计、字符串键空间分析，以及 ThreadLocal、Session、线程缓冲的字段级归因，并产出可视化 HTML 报告。"
description_en: "Java Heap Analysis - offline parsing of JVM heap dumps (.hprof) to locate memory growth points and leak root causes. Use when the user provides an .hprof file, investigates Java/JVM memory growth, memory leaks or OOM, compares two dumps to find growth, or mentions hprof, heap dump, jmap, dominator tree, retained size or histogram diff. Ships a self-built pure-standard-library HPROF parser requiring no Eclipse MAT, JProfiler or jhat, supporting dominator-tree retained size, class histogram diffing, static field tracing, large-array owner aggregation, GC Roots statistics, string key-space analysis, and field-level attribution for ThreadLocal, HTTP sessions and thread buffers, with a visual HTML report as output."
agent_created: true
---

# Java内存分析

## 概述

在**没有 Eclipse MAT / JProfiler / jhat** 的环境下，用内置的自研 HPROF 解析器
（纯 Python 标准库 + mmap）直接解析 `.hprof` 文件，定位内存增长点与泄漏根因，
并产出可视化 HTML 报告。

核心能力：支配树保留大小（retained size）、类直方图差分、静态字段溯源、
按持有者聚合大数组、GC Roots 统计、字符串键空间分析、
ThreadLocal / Session / 线程缓冲的字段级归因。

## 何时使用

- 用户提供 `.hprof` 文件并要求"分析内存上升原因""找内存泄漏""为什么 OOM"
- 需要**对比两份 dump** 定位增长点（最有效的方式）
- 需要判断某个容器 / 缓存是否在无限增长
- 需要分析堆内字符串键、大对象归属、谁持有了某个大数组

## 环境准备

**Python**：优先使用托管版本，避免污染用户环境。

```
C:/Users/PC/.workbuddy/binaries/python/versions/3.13.12/python.exe
```

**脚本目录**：`<skill>/scripts/`（即 `~/.workbuddy/skills/java-heap-analysis/scripts/`）。
所有脚本通过 `sys.path.insert(0, dirname(abspath(__file__)))` 引入 `hprof.py` 与 `graph.py`，
**同目录即可独立运行，无第三方依赖**。

**内存约束（重要）**：脚本已用 mmap + `array` 紧凑存储以适配小内存机器。
解析一个 150 MB 的 dump 约需 20–40 秒、峰值内存数百 MB。
**多份 dump 必须依次串行分析，禁止并发跑多个进程**。

## 工作流 A：单份 dump 分析

按顺序执行，每步观察结果再决定下一步：

```bash
PY="C:/Users/PC/.workbuddy/binaries/python/versions/3.13.12/python.exe"
SK="C:/Users/PC/.workbuddy/skills/java-heap-analysis/scripts"

# 1) 全局体检：格式、时间戳、类直方图、最大对象、GC Roots
$PY $SK/scan.py <dump.hprof> > scan.txt

# 2) 支配树 + 顶层保留分支 + 静态字段来源 + 大容器容量
$PY $SK/ident.py <dump.hprof> > ident.txt

# 3) 最大原始数组的内容头部与持有链（找出"谁持有了最大的 byte[]"）
$PY $SK/bigobj.py <dump.hprof> > bigobj.txt
```

`scan.txt` 的 `CLASS HISTOGRAM` 给出最大类；`ident.txt` 的"顶层保留分支"给出按保留大小排序的
GC Roots 分支及**静态字段来源**（如 `【静态字段 com/x/JSONFactory.CACHE_ITEMS】`），
这是定位根因的主入口。

## 工作流 B：双份 dump 对比（定位增长点）—— 首选

这是**最有效的**方式。单份 dump 只能看到"谁大"，对比才能看到"谁在长"。

```bash
# 1) 两份各自生成快照（务必串行）
$PY $SK/snap.py <old.hprof> snap_old.json
$PY $SK/snap.py <new.hprof> snap_new.json

# 2) 差分：总量 + 全类 delta + 类名桶 + GC Roots
$PY $SK/cmp.py snap_old.json snap_new.json > cmp.txt

# 3) 两份各自跑 ident.py，对照顶层保留分支的 Δ
$PY $SK/ident.py <old.hprof> > ident_old.txt
$PY $SK/ident.py <new.hprof> > ident_new.txt
```

**读 cmp.txt 的要点**：

1. 先看 `GLOBAL`：浅堆 Δ、对象 Δ、**类数 Δ**。类数下降或持平 → 基本排除类加载 / Metaspace 泄漏。
2. 看 `PER-CLASS DELTA`：按**字节**增量排序。KB 级（<50 KB）一律视为噪声。
3. 看 `biggest count growth`：实例数暴涨的类。
4. **必须看下降项**：`SoftReference` / `LocaleObjectCache` 等软引用缓存下降 → 期间发生过 GC，
   这类"涨了又跌"是噪声不是泄漏。
5. 看 `CLASS-NAME ROLLUP`：`DYN:reflection-accessor` 波动是 JDK 动态生成、可回收；
   `DYN:lambda` / `jdk-proxy` / 应用类增长才是真问题。

## 判定"泄漏 vs 水位"（关键）

只看实例数会误判。**必须看对象字段做年龄 / 时间分布**，
完整规则见 `references/methodology.md`。

三条硬规则：

1. **实例数涨 ≠ 泄漏**。容器（连接池、线程池、Session 池）会随并发水位涨落，且常不收缩。
2. **大数组变大 ≠ 对象变多**。`byte[]` 实例数可能几乎不变而总字节涨几 MB
   （是某些大数组被撑大）→ 必须走"按持有者聚合大数组"。
3. **判定容器是否为稳态，读它的元素时间戳**。例如 Session：若全部 `isValid=1`、
   超时配置统一、空闲时间最长值**未超过**超时阈值 → 是水位；若有大量远超阈值的 → 是泄漏。

## 关键工具速查

| 脚本 | 用途 |
|---|---|
| `scan.py <dump>` | 全局体检：格式 / 时间戳 / 类直方图 / 最大对象 / GC Roots |
| `snap.py <dump> <out.json>` | 生成轻量快照（供差分） |
| `cmp.py <old.json> <new.json>` | 两份快照差分 |
| `ident.py <dump>` | 支配树保留大小 + 顶层分支 + 静态字段溯源 + 大容器容量 |
| `bigobj.py <dump>` | 最大数组的内容头部 + 持有链（判定 TEXT/BINARY） |
| `byteowner.py <dump> [min]` | 按持有者 `class.field` 聚合 `byte[]`（找大数组归属） |
| `hbowner.py <dump> <class>` | 按持有者聚合任意类的实例 |
| `arr.py <dump> [minlen]` | 大对象数组的持有链（5 层），定位大 Map 的容量与归属 |
| `mapcap.py <dump> <class> [field]` | 某类的实例数与内部 table 容量 |
| `sess.py <dump>` | StandardSession 年龄 / 空闲分布 —— **判定水位 vs 泄漏的决定性工具** |
| `fj2slots.py <dump>` | fastjson2 `CacheItem` 逐槽位 buffer 大小 |
| `tl.py` / `tl2.py <dump>` | ThreadLocal 条目归因 / 陈旧槽位探测 |
| `keyfreq.py` / `keyspace.py` / `keyspace_detail.py` / `keyowner.py` | 堆内字符串键分析四件套 |
| `trace.py` | 最短持有链 |
| `MakeDump.java` | 生成已知内容的小堆转储，用于**修改解析器后的回归验证** |

详细参数与输出解读见 `references/tool-reference.md`。

## 已知根因模式

定位时可优先比对以下已验证的模式，能大幅缩短排查时间。
完整的机制、证据链与修复方案见 `references/case-library.md`：

- **fastjson2 `JSONFactory.CACHE_ITEMS`** — 线程本地缓冲被大响应体单向撑大，只增不减（有上限）
- **HTTP Session 一次性创建** — 会话数 ∝ 请求量，可被打爆；会话表扩容后不收缩
- **Tomcat 处理链 / 连接池水位** — 并发峰值抬高堆基线，非泄漏
- **陈旧 ThreadLocal 槽位** — key 被 GC 但 Entry 未清理
- **Druid `sqlStatMap`** — 无淘汰 LinkedHashMap，以 SQL 文本为 key，慢速泄漏
- **ip2region / fat-jar / MyBatis 静态节点** — 固定开销，非泄漏

## 产出报告

分析完成后，在工作目录产出**可视化 HTML 报告 + `.txt` 明细**，命名如
`heap_diff_report_<日期>.html` / `.txt`。报告须包含：全局对比表、增量归因（含占比）、
逐项根因（证据 + 机制 + 修复）、已排除项、下一步验证命令。

HTML 报告沿用浅色主题（浅底深字）、卡片式布局、表格数字右对齐等宽字体，
样式参考 `references/report-template.md`。

## 修改解析器后

**必须**先用 `MakeDump.java` 生成的已知内容小堆转储做回归验证：

```bash
javac MakeDump.java && java MakeDump   # 生成 test.hprof
$PY scan.py test.hprof                 # 对照已知内容校验
```

## 后续：堆外排查

若连续多份 dump 证明**堆已走平**但进程仍 OOM，转向非堆区域，建议用户执行：

```
jcmd <pid> VM.metaspace
jcmd <pid> VM.native_memory summary.diff
jcmd <pid> VM.native_memory summary | grep -i -E 'thread|code|gc|symbol'
jcmd <pid> Thread.print | grep -c '^"'
jstat -gccapacity <pid>
```

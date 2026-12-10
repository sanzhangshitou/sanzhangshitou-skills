# 工具参考

所有脚本位于 `<skill>/scripts/`，通过 `sys.path.insert(0, dirname(abspath(__file__)))`
引入 `hprof.py` 与 `graph.py`，**同目录即可独立运行**，无第三方依赖，仅用 Python 标准库。

统一前缀（下文以 `$PY` / `$SK` 代替）：

```bash
PY="C:/Users/PC/.workbuddy/binaries/python/versions/3.13.12/python.exe"
SK="C:/Users/PC/.workbuddy/skills/java-heap-analysis/scripts"
```

> 所有脚本**串行**执行；单个 150 MB dump 约 20–40 秒、峰值内存数百 MB。

---

## 基础设施

### `hprof.py` — HPROF 二进制解析器（库，不直接运行）

- 支持 JAVA PROFILE 1.0.2，`id_size=8`
- `Hprof(path).load()` → `parse_objs_compact(t)` → `resolve_names()`
- `class_name(cid)` 返回 JVM 内部形式（`java/lang/String`，斜杠分隔）
- 原始数组：`class_name` 返回 `[byte[]` 等；内部 `cls` 为 `-(hprof 类型 id)`，**byte=-8、char=-5、int=-10**
- `TYPE_SIZE` / `TYPE_NAME` 表

### `graph.py` — 引用图 + 支配树（库）

- `Graph(path).build()`：indexing → pick_field_order → build_layouts → 计数边 → CSR
- `build_reverse(g)`、`dominators(g, roff, redges)`（Lengauer-Tarjan）、`retained_sizes(...)`
- 常用方法：`field(cid, name)`、`read_obj(voff, off)`、`read_int`、`layout_named`、
  `layout_off`、`voff`、`aux`、`node_id`、`idx`
- `pick_field_order` 会自行判定 `self_first` / `base_first` 布局

### `MakeDump.java` — 回归测试堆

```bash
javac MakeDump.java && java MakeDump     # 生成已知内容的 test.hprof
$PY scan.py test.hprof                   # 对照已知内容校验
```

**修改 `hprof.py` / `graph.py` 后必须跑此回归。**

---

## 全局体检

### `scan.py <dump.hprof>`

输出：文件格式、id_size、采集时间戳、记录类型计数、对象/类/UTF8 串数、浅堆合计、
按保留浅堆 TOP40 类直方图、按实例数 TOP25、**最大单体对象 TOP40**、GC Roots、
原始数组类型分解。

**看什么**：`BIGGEST SINGLE OBJECTS` 里的地址是否 1 MB 对齐（G1 humongous）；
类直方图头部哪个类占比异常。

### `ident.py <dump.hprof>`

构建支配树，输出两部分：

1. **顶层保留分支**（≥64 KB）：按保留大小排序，每个分支附带**静态字段来源**
   （`【静态字段 Class.field】`）或 `【GC ROOT 直连】`
2. **大 Map / Collection 及其持有者**：≥300 KB 的容器，附 `cap=`（内部 table 长度）

**这是定位根因的主入口。**

---

## 双 dump 对比

### `snap.py <dump.hprof> <out.json>`

生成快照：per-class `[count, bytes]`、全局总量、`heap_summary`、GC Roots、类名桶 rollup。

### `cmp.py <old.json> <new.json>`

输出：`GLOBAL`、`PER-CLASS DELTA`（按字节 top40 + 最大下降项 + 按实例数增长）、
`CLASS-NAME ROLLUP`、`GC ROOTS`。

类名桶：`APP:com.xaasplus`、`DYN:fastjson2-asm`、`DYN:jdk-proxy`、`DYN:lambda`、
`DYN:mybatis`、`DYN:reflection-accessor`、`JDK`、`spring`、`other`。
（注意：这些是按已知包前缀归的桶，分析新应用时 `APP:` 桶只覆盖 `com/xaasplus`，
其他业务包会落在 `other`。）

---

## 大对象与归属

### `bigobj.py <dump.hprof>`

打印最大原始数组 / 引用数组的**内容头部（HEX 或 TEXT）+ 持有链**，
自动判定 `kind=TEXT/BINARY`。

**用途**：回答"这几 MB 的 byte[] 到底装的是什么、被谁持有"。
实测靠它发现 fastjson2 缓存里装的是直播间聊天消息 JSON 响应体。

### `byteowner.py <dump.hprof> [min_bytes]`

按 BFS 父节点的 `class.field` 聚合 `byte[]`，按总字节排序。默认阈值 8192。

```bash
$PY $SK/byteowner.py dump.hprof 8192
```

**用途**：`byte[]` 涨了但实例数没涨时，用这个定位"哪些大数组变大了"。
实测输出示例：`JSONFactory$CacheItem.bytes 8.17 MB`、`HeapByteBuffer.hb 3.03 MB`、
`NetworkResources.mysqlOutput 0.52 MB`。

### `hbowner.py <dump.hprof> <class/internal/name>`

按 BFS 父节点聚合**任意类**的实例归属。类名用 JVM 内部形式。

```bash
$PY $SK/hbowner.py dump.hprof java/nio/HeapByteBuffer
$PY $SK/hbowner.py dump.hprof java/util/concurrent/ConcurrentHashMap
```

**用途**：某类实例数暴涨时，回答"是谁在创建它们"。
实测靠它确认 +2,343 个 CHM 中 1,922 个来自 `StandardSession.attributes` / `.notes`。

### `arr.py <dump.hprof> [min_len]`

打印长度 ≥ `min_len` 的对象数组及其 5 层持有链。

```bash
$PY $SK/arr.py dump.hprof 32768
```

**用途**：定位大 Map 的容量与归属。实测靠它发现
`StandardManager.sessions` 的 table 从 32,768 扩到 65,536 桶。

### `mapcap.py <dump.hprof> <class> [field]`

打印某类的实例数与内部 table 容量。默认 field 为 `table`。

```bash
$PY $SK/mapcap.py dump.hprof 'com/alibaba/druid/stat/JdbcDataSourceStat$1'
```

---

## 专项归因

### `sess.py <dump.hprof>` ★

读取全部 `StandardSession` 的 `creationTime` / `lastAccessedTime` /
`maxInactiveInterval` / `isValid`，输出空闲时间与会话年龄的分布直方图
（min / p25 / median / p75 / p90 / max + 分桶百分比）。

**这是判定"会话是水位还是泄漏"的决定性工具。**

判读：全部 `isValid=1`、`maxInactiveInterval` 统一、
空闲时间 max 未超阈值、两份 dump 分布形状重合 → 水位。
若"会话年龄 ≡ 空闲时间" → 每会话只访问一次，客户端不复用 JSESSIONID。

字段偏移（self_first 布局）：`isValid`@42(1B)、`maxInactiveInterval`@44(4B)、
`lastAccessedTime`@64、`id`@72、`creationTime`@89。

### `fj2slots.py <dump.hprof>`

列出全部 fastjson2 `JSONFactory$CacheItem` 实例的 `bytes` / `chars` 载荷大小，按大小排序，
输出合计。**用于验证该缓存是否在增长或已冻结。**

> 注意比对**对象 ID**：两份 dump 中 ID 逐一相同 → 同一进程未重启、缓存冻结。

### `tl.py <dump.hprof>` / `tl2.py <dump.hprof>`

- `tl.py`：把 `ThreadLocalMap$Entry` 归因到拥有它的 ThreadLocal
  （通过静态字段溯源 `Class.field`）
- `tl2.py`：打印 Entry 各字段（offset 0 / 8 / 16 / 24 / 32）分别持有什么类的对象，
  统计 `referent == null` 的**陈旧槽位**比例

`ThreadLocalMap$Entry` 布局：`0 = value`、`8 = next`、`24 = queue`、
**`32 = referent`（ThreadLocal）**。

### 字符串键分析四件套

| 脚本 | 用途 |
|---|---|
| `keyfreq.py <dump> [topN]` | 解码全部**可达** String 实例（按 `coder` 选 LATIN1 / UTF-16），输出高频键、最吃内存的键、最长键 |
| `keyspace.py <dump> [topN]` | 数字 / 长 hex 折叠为 `#`、压缩连续空白后归一化成"键空间"聚合 |
| `keyspace_detail.py` | 对 Top 键空间打印完整代表样本 + 持有链 |
| `keyowner.py <dump> <substring>` | 按内容子串反查持有链 |
| `probe5.py` | 容器规模 + 高频键持有者分布 |

> 判断"最吃内存的键"不能只看频次，必须做归一化聚合。

### `trace.py`

最短持有链（从 GC Roots 到目标对象的最短路径）。

---

## 性能与故障

- 若内存不足：**一次只跑一个脚本**，跑完再跑下一个；不要并行。
- 若某脚本报 `IndexError: array index out of range`：
  多半是 BFS 父节点为 0（对象不可达）或为 root，需在使用 `par[v]` 前加保护。
- 若类名显示为 `?` 或 `[?[]`：该原始类型不在 `TYPE_NAME` 表中，检查 `cls` 符号。

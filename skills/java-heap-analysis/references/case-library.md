# 已知根因模式库

以下均为实测验证过的模式。定位新问题时优先比对，可大幅缩短排查时间。
每个条目给出：识别特征、机制、定量判据、修复方案。

---

## 1. fastjson2 `JSONFactory.CACHE_ITEMS`（线程本地缓冲，只增不减）

**识别特征**

- 顶层保留分支出现
  `[Lcom/alibaba/fastjson2/JSONFactory$CacheItem;` 且排位靠前
- 静态字段来源：`com.alibaba.fastjson2.JSONFactory.CACHE_ITEMS`
- 多个 `byte[]` 大小**完全相同**且呈阶梯（如 8 个 708,597 B），地址 1 MB 对齐
- `CacheItem` 实例数恒定（默认 16），变的是每槽 buffer 的**大小**

**机制**（fastjson2 2.0.43，其余版本阈值可能不同）

```java
static final CacheItem[] CACHE_ITEMS = new CacheItem[16];
static final int CACHE_THRESHOLD = 1048576;          // 1 MB

// 取缓冲（JSONWriterUTF8 构造）
int idx = System.identityHashCode(Thread.currentThread()) & (CACHE_ITEMS.length - 1);
byte[] b = BYTES_UPDATER.getAndSet(CACHE_ITEMS[idx], null);
if (b == null) b = new byte[8192];

// 还缓冲（close()）
if (bytes.length > CACHE_THRESHOLD) return;    // 超过 1MB 直接丢弃
BYTES_UPDATER.lazySet(cacheItem, bytes);       // 否则放回槽位 —— 不缩容
```

buffer 按 `old + old/2`（约 1.5×）扩容，实测阶梯：

```
62,217 → 93,321 → 139,977 → 209,961 → 314,937 → 472,401 → 708,597 → (1,062,891 > 1MB 丢弃)
```

**定量判据**

- 单槽上限 = 不超过 `CACHE_THRESHOLD` 的最大阶梯值（本例 **708,597 B**）
- 16 槽理论上限 = 16 × 708,597 ≈ **11.34 MB**
- 因此**不是无界泄漏，是"高水位锁死"**。响应体若超过下一档（>1 MB），
  buffer 会被丢弃、槽位反而重置为 8 KB。
- 实测：7 天 +4.62 MB（3.54 → 8.17 MB），随后 18.5 小时**完全冻结**（对象 ID 逐一相同）
  → 验证"越涨越慢、有上限"的判断。

**修复**

1. **根本**：把撑大它的接口（实测是直播间聊天消息列表，单条响应 315–692 KB）做分页 / 截断。
2. 对明确的大对象序列化绕开线程本地缓冲：改用 `JSON.writeTo(OutputStream, obj)`
   或 `JSONWriter.of(out)`，或用 `JSONWriter.Feature.LargeObject`。
3. 升级 fastjson2（2.0.43 偏旧）。
4. **不要**试图反射清空 `CACHE_ITEMS` —— 治标不治本，会立刻被下一次大响应重新撑大；
   **只有重启才会回落**。

社区同类反馈：alibaba/fastjson2 issue #3535、#3766。

---

## 2. HTTP Session 一次性创建（会话数 ∝ 请求量）

**识别特征**

- `StandardSession` / `StandardSessionFacade` 实例数大幅波动
- 连带 `PropertyChangeSupport`、`Long`（时间戳）、`ConcurrentHashMap` 与
  `ConcurrentHashMap$Node[]` **按 1:1 或 2:1 同步增长**
  （每个 Session 带 `attributes` + `notes` 两个 CHM）
- `StandardManager.sessions`（`ConcurrentHashMap`）**table 扩容后不收缩**

**机制**：客户端不复用 JSESSIONID（或业务走 token 认证却仍触发 `getSession()`），
**每个请求新建一个会话**。于是会话数 ≈ 超时窗口内的请求数。

**决定性证据**：`sess.py` 显示**会话年龄 ≡ 空闲时间** —— 每个会话创建后只被访问一次。

**定量判据**

- CHM 从 32,768 桶扩到 65,536 桶 → 需要元素数曾超过 `0.75 × 32,768 = 24,576`
  （实测某次期间活跃会话冲到 2.5 万+，而 dump 时刻仅 557）
- 稳态验证：全部 `isValid=1`、`maxInactiveInterval` 统一（如 1800 s）、
  空闲时间最长值未超阈值 → **水位，不是泄漏**
- 创建速率 ≈ 元素数 ÷ 超时窗口（实测 ≈50 个/分钟 上午高峰）

**风险**：这是**唯一能真正把堆打爆的路径** —— 请求量放大成会话数，
遇扫站 / 压测会瞬间冲高，且 sessions 表扩容后永久占用（65,536 桶 = 524 KB）。

**修复**

1. 排查无参 `request.getSession()` —— 只要调用就必然创建会话。
2. 开放接口 / 静态资源 / 健康检查显式禁用会话创建
   （Spring Security：`sessionCreationPolicy(STATELESS)`）。
3. 确认 `server.servlet.session.timeout` 合理（默认 30 分钟）。
4. 网关层限流 / 反爬；监控 `tomcat.sessions.active.current` / `.max`。

---

## 3. Tomcat 处理链 / 连接池水位（并发峰值抬高基线，非泄漏）

**识别特征**

- `HeapByteBuffer.hb` 涨，且持有一批**每种数量相同**的 Tomcat 对象：
  `SocketBufferHandler.readBuffer/writeBuffer`、`Http11InputBuffer.byteBuffer`、
  `Http11OutputBuffer.headerBuffer`、`ChunkedOutputFilter.chunkHeader/crlfChunk/...`、
  `OutputBuffer.bb`、`B2CConverter.bb`
- `ByteChunk` / `CharChunk` / `MessageBytes` 同步增长
- MySQL：`NetworkResources.mysqlOutput`（每连接 16 KB `BufferedOutputStream`）数量变化

**判据**：上述每种对象的份数 = **活跃 Tomcat 处理器套数**（实测 30 → 46 套）。
Tomcat `processorCache` 上限 200，连接池也在配置上限内 → **峰值水位，非泄漏**。

**注意**：它会把堆基线从"低峰态"抬到"高峰态"，
两次 dump 采集时刻的负载差异容易被误读成泄漏。
实测同一批对象隔 18 小时后数量完全不变（311 个 HeapByteBuffer），可确认已稳定。

**处置**：一般无需处理。若要降低基线，调小 `processorCache`、`maxThreads`、
连接池 `maxActive` / `minIdle`。

---

## 4. 陈旧 ThreadLocal 槽位

**识别特征**：`ThreadLocal$ThreadLocalMap$Entry` 数量增长，
但 `java/lang/Thread` 实例数**不变**（线程没增多）。

**机制**：`ThreadLocalMap` 只在 set / get / rehash 时惰性清理。
ThreadLocal 被 GC 后，Entry 的 key（`referent`）变 null，
但 Entry 与它的 `value` 仍被线程的 map 强引用，直到下次清理。

**判定**：用 `tl2.py` 读 offset 32 的 `referent`，
统计 `referent == null` 的比例。实测 672/1,894（35%）→ 2,355/3,637（65%），
增量**全部**来自陈旧槽位；可归因条目（Spring `TransactionSynchronizationManager`、
Netty `InternalThreadLocalMap`、Jackson `BufferRecyclers`）两份几乎一致。

**定量**：单体很小（value 多为 `Integer` / `Boolean` / `HashMap`），
实测仅 0.14 MB。属低风险，但长周期会持续累积。

**修复**：自定义 ThreadLocal 必须在 `finally` 中 `remove()`。
重点排查业务自己的 Holder（如 `PartnerThreadLocal`、
`SensitiveDataProcessor.visitedObjects`、`TenantIgnoreHelper`、
`ThreadLocalTenantContextHolder`、`TransactionContext.CONTEXT_HOLDER`）。

---

## 5. Druid `JdbcDataSourceStat.sqlStatMap`（慢速泄漏）

**识别特征**：`DruidDataSource.dataSourceStat → JdbcDataSourceStat.sqlStatMap`
是**无淘汰 `LinkedHashMap`，以完整 SQL 文本为 key**。

**判据**：用 `mapcap.py` 看 table 容量。实测 7 天从 128 桶涨到 256 桶（约 +0.04 MB）
→ **慢速泄漏，长期观察项，不是当期主因**。若 SQL 是字符串拼接（非 `#{}` 占位符），
每个参数组合都是新 key → 理论上无上限。

**修复**：拼接 SQL 改参数化，或 `druid.stat.mergeSql=true`，或关闭 stat filter。

---

## 6. 固定开销（非泄漏，可直接排除）

| 项 | 实测规模 | 说明 |
|---|---|---|
| ip2region 整库 `byte[]` | 8.93 MB（恒定） | `IpService → DbSearcher.dbBinStr` 整库常驻 |
| `MybatisConfiguration` | 3.05 MB，cap 2,048 | 持平 |
| `RedisKeyEnums.lockService`（Lettuce） | 1.86 MB，cap 512 | 持平 |
| `JsonUtils.map` | 0.34 MB，cap 16 | 持平 |
| `MybatisXMLScriptBuilder.CACHE_STRING` | 0.33 MB，cap 8,192 | 持平 |
| MyBatis `StaticTextSqlNode` | 21,409 个 / 167 KB | Mapper XML 缩进被解析成文本节点；`MixedSqlNode` 11,786、`IfSqlNode` 10,247 / 240 KB |
| Spring Boot fat-jar 路径字符串 | 约 2,400 条 / 285 KB | 持有者 `LaunchedClassLoader.parallelLockMap`、`beanDefinitionMap` |
| Kafka `client_id` 键 | 1,115 个 | Kafka 3.7+ 客户端遥测 `MetricKey.tags`（`MetricKey` 恰好 1,114 个） |
| `DirectByteBuffer` | 恒定 119 个 | 直接内存未增长 |
| `ZipContent` 索引数组 | 3 × 153,753 B `[int]` | Spring Boot fat-jar zip 索引 |
| Druid `SymbolTable.entries` | 32,768 桶 | SQL 解析器符号表，固定 |

**判据**：连续两份 dump 中保留大小 / 容量完全不变 → 排除。
注意其中 `LocaleObjectCache$CacheEntry` 会在 50 ↔ 2,024 之间来回跳
（软引用缓存被 GC 后重填），**是噪声不是泄漏**。

---

## 7. 已排除项清单（可直接复用为对照基线）

实测连续四份 dump 均为持平，无需重复排查：

- 类加载泄漏：类数 27,710 → 27,482（净减 228），反射访问器 1,135 → 915
- `JsonUtils.map`、`MybatisXMLScriptBuilder.CACHE_STRING`、
  `RedisKeyEnums.lockService`、`MybatisConfiguration`
- ip2region 8.93 MB
- `DirectByteBuffer` 恒 119 → 直接内存未增长

若堆已走平（实测 85.12 → 85.24 MB）但进程仍 OOM，转向非堆排查：
Metaspace / 线程栈 / Code Cache / G1 Remembered Set。

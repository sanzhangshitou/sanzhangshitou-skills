# 排障

先固定三个事实：`dbcli --schema` 的 `version`、完整命令（脱敏后）、以及 `error.code`。错误输出永远是 JSON，读取 `error.suggestion` 通常已给出下一步。

## 先分清两类 QUERY_DENIED

| 特征 | 来源 | 处理 |
| --- | --- | --- |
| 有 `error.manual_sql` 字段 | CLI 的 guard 拦截，**语句根本没发到数据库** | 按提示的类别决定是否请求用户授权；不要自行加 `--allow-ops` |
| 没有 `manual_sql` | 语句已发出，被数据库拒绝（账号权限不足、库/表只读、SQLite `query_only`） | 换有权限的账号；或确认是否真的需要写 |

SQLite 返回 `SQLITE_READONLY` 也归为 `QUERY_DENIED`，suggestion 会提示放行方式。

## 连接类

### CONN_REFUSED

- 端口写错（注意非默认端口：很多测试库是 5551/3366/6699 之类）。
- 服务未启动，或只监听 `127.0.0.1` 而你在连远程。
- 容器端口未映射。
- 域名解析失败（同样映射为 `CONN_REFUSED`，suggestion 会提示 DNS）。

自检：

```bash
# Windows
Test-NetConnection 127.0.0.1 -Port 3306
# macOS / Linux
nc -zv 127.0.0.1 3306
```

### CONN_TIMEOUT

网络不通、被防火墙丢弃，或 `--timeout` 太小。上限 300 秒。注意区分：连接阶段超时是 `CONN_TIMEOUT`，查询阶段超时是 `QUERY_TIMEOUT`。

### AUTH_FAILED

- MySQL：用户与来源主机不匹配（`user@%` vs `user@localhost`）。
- PostgreSQL：`pg_hba.conf` 的认证方式、`--database` 是否写成了用户名。
- Redis：`requirepass` 或 6+ 的 ACL 用户名；`--user` 默认 `default`，用了自定义 ACL 用户时需显式传。

## SQL 类

### QUERY_SYNTAX

表名/列名拼错、方言不符（如 PostgreSQL 没有 `SHOW TABLES`）、Redis 命令名或参数错误、`WRONGTYPE`（用 GET 读 hash 等）。

### 多语句 / 分号

- 多语句始终拒绝。
- **只读模式下，即使只有一条语句，结尾带 `;` 也会被判定为多语句**。去掉分号重试。
- 写模式下允许结尾一个 `;`。

### WITH / EXPLAIN 误判

`WITH` 与 `EXPLAIN` 会扫描语句体中的关键字。CTE 里出现 `update`、`delete`、`drop` 等词（哪怕只是列名或字符串）会被判为写操作。处理：改名/改写法，或在确认安全后由用户授权对应类别。

### EXPLAIN ANALYZE

只读模式下允许执行，但它**会真实执行**语句（PostgreSQL）或至少消耗执行成本。查看计划请只用 `EXPLAIN`。

### 加锁读

`FOR UPDATE`、`FOR SHARE`、`LOCK IN SHARE MODE` 需要 `--allow-ops dml`，属于写语义。

### SELECT INTO 文件

`SELECT ... INTO OUTFILE/DUMPFILE` 始终拒绝，任何放行都不生效。

## SQLite 类

- **文件不存在**：返回 `INVALID_ARGS`。只读模式不会自动建库；确需建库要 `--allow-ops ddl`（会关闭只读）。
- **database is locked**：映射为 `QUERY_TIMEOUT`（SQLITE_BUSY/LOCKED）。重试或增大 `--timeout`；`busy_timeout` 已按 timeout 设置。
- 路径含空格时用引号；相对路径以当前工作目录为基准。
- `PRAGMA ...` 属于 utility，默认被拒；用 `pragma_table_info()` 等表值函数。

## 结果类

### truncated: true

结果被 `--max-rows` 截断。处理顺序：加 `LIMIT` / 更精确的 `WHERE` → 只取需要的列 → 最后才考虑提高 `--max-rows`（上限 10000）。不要用截断后的结果做全量统计。

### ROW_LIMIT

出现在 `error_codes` 列表中，但截断本身 `ok` 仍为 `true`。判断是否完整，看 `truncated` 字段而不是看 `row_count`。

## Redis 类

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `QUERY_SYNTAX` + WRONGTYPE | 命令与键类型不匹配 | 先 `TYPE key` |
| `QUERY_SYNTAX` + unknown command | 命令名拼错或模块未加载 | 查 `COMMAND INFO` 或用 `INFO modules` |
| `AUTH_FAILED` + NOAUTH | 未提供密码 | 用 `DBCLI_PWD` 或 `--pwd-file` |
| 响应很慢 | `KEYS`、`SMEMBERS` 大集合、`FLUSHALL` | 改 `SCAN`，加 `COUNT`，分批 |
| 返回 `null` | 键不存在（Redis Nil 视为正常结果，不是错误） | 用 `EXISTS` 确认 |

Redis 所有命令默认放行，包括 `DEL`、`FLUSHALL`、`EVAL`、`CONFIG`。执行写/危险命令前必须由用户确认。

## 输出解析

- 默认 JSON 单行输出；需要给人看时加 `--format table`，但不要用它做机器解析。
- `columns` / `rows` 恒为数组，空结果是 `[]`。
- 时间列是 `YYYY-MM-DD HH:MM:SS` 字符串，不带时区。
- 判断成功看 `ok` 与退出码（0 成功 / 1 业务错误 / 2 参数错误），不要只看 stderr —— 错误信息写在 stdout 的 JSON 中。

## 安全

- 不要把密码写进命令行（会留下 shell history 与进程列表）。用 `DBCLI_PWD`、`--pwd-file` 或 `--pwd -`。
- 在日志、报告、对话中引用命令时，把 `--pwd` 值替换为 `***`。
- 生产环境优先使用只读账号；CLI 的关键字分类只是"尽力而为"的第一道防线。

---
name: dbcli
description: 用 dbcli 命令行工具统一访问 MySQL、PostgreSQL、Redis 与 SQLite：执行只读 SQL、查看表结构与索引、查询 Redis 键值，并获得稳定 JSON 输出。当用户要求连接或查询数据库、排查数据库连通性、为 Agent 提供数据库访问能力时使用。触发词：查数据库、连 MySQL、连 PostgreSQL、跑 SQL、查表结构、看 Redis、SQLite 查询、dbcli。
---

# dbcli 数据库查询

单文件 CLI，一套参数访问 MySQL、PostgreSQL、Redis、SQLite，默认输出机器可读 JSON。

**核心约定：SQL 默认只读，Redis 命令默认全部允许。**

## 第一步：确认可用

```bash
dbcli --schema
```

- 返回 JSON，含 `version`、`types`、`args`、`error_codes`、`exit_codes`，是**权威契约**。本文与它冲突时以 `--schema` 为准。
- 命令不存在或退出码非 0：工具未安装。请用户安装（GitHub Release 下载对应平台压缩包解压后加入 PATH，或在源码仓库执行 `go build -o dbcli .`），不要尝试用其他方式拼凑数据库访问。

## 核心模型

1. **SQL 默认只读**：只有 DQL（`SELECT`/`VALUES`/`TABLE`/`SHOW`/`DESCRIBE`/`EXPLAIN`/`WITH`）能执行。其他类别必须用 `--allow-ops` 显式放行，否则**不会连接数据库**，直接返回 `QUERY_DENIED` + `error.manual_sql`。
2. **Redis 不参与分类**：任何非空命令都会执行（含 `SET`、`DEL`、`FLUSHALL`、`EVAL`），`--allow-ops` 对 Redis 无效。
3. **短生命周期**：每次调用是独立进程，没有连接池与会话保持。`USE`、`SET`、开启事务都只对当次调用有效，跨调用无效。

## 调用骨架

```bash
# MySQL
dbcli -t mysql -H 127.0.0.1 -P 3306 -u root -d app -q "select now()"

# PostgreSQL（pgsql / postgres / postgresql 均可）
dbcli -t pgsql -H 127.0.0.1 -P 5432 -u postgres -d app -q "select now()"

# Redis
dbcli -t redis -H 127.0.0.1 -P 6379 --db 0 -q "HGETALL user:1"

# SQLite（host/port/user/pwd 忽略）
dbcli -t sqlite --database ./app.db -q "select * from users limit 10"
```

端口默认值：mysql 3306、pgsql 5432、redis 6379，不传 `--port` 时自动回填。

## 密码传递

优先级：`--pwd` > `DBCLI_PWD` 环境变量 > `--pwd-file` > `--pwd -`（从 stdin 读）。

**不要把密码写在命令行参数里**（会进入 shell history 与进程列表）：

```bash
export DBCLI_PWD='secret'
dbcli -t mysql -H 127.0.0.1 -u root -d app -q "select 1"

# 或
printf '%s' "$DBCLI_PWD" | dbcli -t mysql -H 127.0.0.1 -u root -d app -q "select 1" --pwd -
```

## 读取输出

SQL 成功：

```json
{"ok":true,"type":"mysql","columns":["id","name"],"rows":[[1,"alice"]],"row_count":1,"truncated":false,"elapsed_ms":3}
```

- `rows` 是二维数组，列顺序与 `columns` 一一对应；空结果是 `[]`，不会是 `null`。
- 时间列统一为 `YYYY-MM-DD HH:MM:SS`。
- `truncated: true` 表示结果被 `--max-rows` 截断（默认 1000，上限 10000）。

Redis 成功用 `result` 字段（`HGETALL` 自动转成对象），不套 `columns`/`rows`：

```json
{"ok":true,"type":"redis","result":{"field1":"v1"},"truncated":false,"elapsed_ms":1}
```

错误统一为 `{"ok":false,"error":{"code","message","suggestion","manual_sql?"}}`；退出码 `0` 成功、`1` 业务错误、`2` 参数错误。

## 写操作纪律

- 只有用户**明确要求**写数据、改结构、建库时，才加 `--allow-ops`，并选**最小类别**（`dml`/`ddl`/`dcl`/`tcl`/`utility`）。
- 收到 `QUERY_DENIED` 时**不要自行追加 `--allow-ops` 重试**：把 `error.manual_sql` 原样呈现给用户，说明需要哪个类别，等用户授权。
- `ddl`、`dcl`、`utility`、`all` 属于高风险放行，执行前先展示完整 SQL 与影响面。
- 一次只执行一条语句。**只读模式下语句末尾的 `;` 也会被判定为多语句而拒绝**（写模式下允许末尾一个 `;`）。
- 永远不要用 `--allow-ops all` 图省事。

## 常见任务

| 任务 | 做法 |
| --- | --- |
| 看有哪些库/表 | MySQL `SHOW DATABASES` / `SHOW TABLES`；PostgreSQL 查 `information_schema`；SQLite 查 `sqlite_master` |
| 看表结构 | MySQL `SHOW COLUMNS FROM t` / `DESCRIBE t`；PostgreSQL 查 `information_schema.columns`；SQLite `SELECT * FROM pragma_table_info('t')` |
| 看索引 | MySQL `SHOW INDEX FROM t`；PostgreSQL 查 `pg_indexes`；SQLite `SELECT * FROM pragma_index_list('t')` |
| 抽样数据 | `select * from t limit 20`（不要对大表无 limit 查询） |
| 统计行数 | `select count(*) from t`（大表先评估代价，或加时间范围条件） |
| 看 Redis 键 | 优先 `SCAN 0 MATCH prefix:* COUNT 100`，避免 `KEYS *` |
| 连通性探测 | MySQL/PostgreSQL/SQLite `select 1`；Redis `PING` |

更多示例见 `references/recipes.md`。

## 已知边界（易踩）

- **SQLite 的 `PRAGMA` 属于 utility**：默认只读下 `PRAGMA table_info(t)` 会被拒。改用表值函数 `SELECT * FROM pragma_table_info('t')`，或经用户授权后传 `--allow-ops utility`。
- **`WITH` / `EXPLAIN` 会扫描语句体**：CTE 或子查询里出现 `update`、`delete` 等词（哪怕是列名）会被判为写操作而拒绝。
- **`EXPLAIN ANALYZE` 会真实执行语句**，不是纯计划查看。
- 加锁读（`FOR UPDATE` / `FOR SHARE` / `LOCK IN SHARE MODE`）需要 `--allow-ops dml`。
- 多语句、`SELECT ... INTO OUTFILE/DUMPFILE` 始终拒绝，放行任何类别也不放开。
- Redis 一次一条命令，不支持 pipeline；`--max-rows` 只截断数组型返回值。
- 关键字分类是"尽力而为"，高风险场景仍应使用只读账号。

## 错误处理速查

| code | 处理动作 |
| --- | --- |
| `INVALID_ARGS` | 参数缺失/非法，按 `suggestion` 修正；退出码 2 |
| `CONN_REFUSED` | 检查 host/port、服务是否启动、域名解析 |
| `CONN_TIMEOUT` | 网络可达性；必要时增大 `--timeout`（≤300） |
| `AUTH_FAILED` | 账号密码；Redis 6+ 还需检查 ACL 用户名 |
| `QUERY_SYNTAX` | 改 SQL / Redis 命令，注意表名列名 |
| `QUERY_DENIED` | 未放行的写操作或权限不足；把 `manual_sql` 交用户 |
| `QUERY_TIMEOUT` | 优化查询或增大 `--timeout`；SQLite 也可能是库被占用 |
| `ROW_LIMIT` | 结果被截断，`ok` 仍为 true |
| `INTERNAL` | 未分类错误，重试一次并附上原始输出 |
| 驱动 panic | 已转成 `INTERNAL`，不要重复触发同一语句 |

## 参考文件

- `references/cli-contract.md` —— 完整参数表、`--allow-ops` 七类划分、输出契约、错误码、退出码、两层只读防线。
- `references/recipes.md` —— MySQL / PostgreSQL / SQLite / Redis 的只读查询配方（表结构、索引、会话、统计）。
- `references/troubleshooting.md` —— 按错误码排障与合作方信息（版本、能力探测、连通性自检）。

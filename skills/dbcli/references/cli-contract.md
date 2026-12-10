# dbcli CLI 契约

以 `dbcli --schema` 的输出为最终权威；本文件是便于阅读的摘录。

## 参数

| 参数 | 别名 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `--type` | `-t` | 是 | — | `mysql` / `pgsql` / `redis` / `sqlite`（`postgres`、`postgresql` 是 `pgsql` 别名） |
| `--host` | `-H` | 除 sqlite 外必填 | — | 主机名或 IP |
| `--port` | `-P` | 否 | 按类型：3306 / 5432 / 6379 | 1–65535；sqlite 忽略 |
| `--user` | `-u` | 否 | redis 为 `default` | sqlite 忽略 |
| `--pwd` | — | 否 | — | 不推荐；优先环境变量 / 文件 / stdin |
| `--pwd-file` | — | 否 | — | 从文件读密码，去掉末尾换行 |
| `--database` | `-d` | sqlite 必填 | — | MySQL/PostgreSQL 库名；SQLite 文件路径 |
| `--db` | — | 否 | `0` | Redis 逻辑库编号，须 ≥ 0 |
| `--query` | `-q` | 是 | — | SQL（默认只读）或 Redis 命令 |
| `--sql` | — | 否 | — | `--query` 的别名，两者不可同时出现 |
| `--format` | — | 否 | `json` | `json` / `table` |
| `--max-rows` | — | 否 | `1000` | 1–10000，超出置 `truncated: true` |
| `--timeout` | — | 否 | `30` | 秒，1–300 |
| `--read-only` | — | 否 | `true` | 仅为兼容保留，**无实际作用**；写权限只由 `--allow-ops` 决定 |
| `--allow-ops` | — | 否 | 空（只读） | 逗号分隔：`dql`、`dml`、`ddl`、`dcl`、`tcl`、`utility`、`all` |
| `--help` | `-h` | 否 | — | TTY 输出文本，非 TTY 输出 JSON；可 `--format json/text` 强制 |
| `--schema` | — | 否 | — | 始终输出 JSON 契约 |

密码优先级：`--pwd` > `DBCLI_PWD` > `--pwd-file` > `--pwd -`（stdin）。

## `--allow-ops` 分类

不传时 SQL 严格只读，仅执行 DQL。

| 类别 | 包含的首关键字 |
| --- | --- |
| `dql`（默认放行） | `SELECT`、`VALUES`、`TABLE`、`SHOW`、`DESCRIBE`/`DESC`、`EXPLAIN`、`WITH` |
| `dml` | `INSERT`、`UPDATE`、`DELETE`、`MERGE`、`REPLACE`、`COPY` |
| `ddl` | `CREATE`、`ALTER`、`DROP`、`TRUNCATE`、`RENAME`、`COMMENT`、`ATTACH`、`DETACH`、`REFRESH`、`SECURITY` |
| `dcl` | `GRANT`、`REVOKE` |
| `tcl` | `BEGIN`、`START`、`COMMIT`、`ROLLBACK`、`SAVEPOINT`、`RELEASE`、`LOCK`、`UNLOCK`、`DECLARE`、`SET TRANSACTION` |
| `utility` | `SET`、`USE`、`CALL`/`EXEC`、`EXECUTE`、`DO`、`VACUUM`、`ANALYZE`、`REINDEX`、`PRAGMA`、`PREPARE`、`DEALLOCATE`、`DISCARD`、`LISTEN`/`NOTIFY`/`UNLISTEN`、`LOAD`、`CLUSTER`、`CHECKPOINT`、`KILL`、`FLUSH`、`RESET`、`SHUTDOWN`、`INSTALL`、`UNINSTALL`、`REASSIGN`、`FETCH`、`MOVE`、`CLOSE` |
| `all` | 以上全部，并放行未识别的厂商语句 |

多条可逗号组合（`--allow-ops ddl,dcl`）；重复项自动去重，空项与未知值报 `INVALID_ARGS`。

## 始终生效的硬限制

- 未放行的 SQL **不连接数据库**，直接返回 `QUERY_DENIED` + `error.manual_sql`。
- 多语句始终拒绝；写模式下只允许语句结尾一个 `;`。只读模式下结尾 `;` 也会被拒绝。
- `WITH` / `EXPLAIN` 会扫描语句体，按内部实际操作校验类别（`EXPLAIN` 的 `ANALYZE`/`VERBOSE`/`BUFFERS` 等选项词先跳过）。
- `SELECT ... INTO OUTFILE` / `INTO DUMPFILE` 始终拒绝。
- 加锁读（`FOR UPDATE`、`FOR SHARE`、`LOCK IN SHARE MODE`）需要 `dml`。
- 关键字规则是"尽力而为"，高风险场景应改用只读账号。

## 两层只读

第一层是 `guard` 关键字分类；第二层由驱动在会话上兜底：

| 类型 | 会话级措施 |
| --- | --- |
| MySQL | `SET SESSION TRANSACTION READ ONLY`；`sql_select_limit = maxRows+1`；`MAX_EXECUTION_TIME` |
| PostgreSQL | `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`；`statement_timeout` |
| SQLite | `PRAGMA query_only = ON`；`PRAGMA busy_timeout`；只读模式不创建新文件 |
| Redis | 无会话级只读 |

只要放行任意非 `dql` 类别，会话级只读就关闭；Redis 恒为可写。

## 输出契约

SQL 成功：

```json
{
  "ok": true,
  "type": "mysql",
  "columns": ["id", "name"],
  "rows": [[1, "alice"]],
  "row_count": 1,
  "truncated": false,
  "elapsed_ms": 3
}
```

- `columns` / `rows` 恒为数组，空结果为 `[]`。
- DDL 执行成功时返回空 `columns` 与空 `rows`。
- 时间列格式化为 `2006-01-02 15:04:05`。

Redis 成功：

```json
{
  "ok": true,
  "type": "redis",
  "result": {"field1": "v1", "field2": "v2"},
  "truncated": false,
  "elapsed_ms": 1
}
```

`result` 保留原类型：字符串、整数、数组、嵌套数组；`HGETALL` 转成对象；数组按 `--max-rows` 截断。

错误：

```json
{
  "ok": false,
  "error": {
    "code": "QUERY_DENIED",
    "message": "statement UPDATE (dml) is not allowed (default is read-only; pass --allow-ops dml to allow it)",
    "suggestion": "默认只读，已阻止未放行的操作；确需执行请显式传 --allow-ops <类别>",
    "manual_sql": "UPDATE users SET name = 'x' WHERE id = 1"
  }
}
```

`manual_sql` 仅在 SQL 被拦截时出现，供用户手动执行。

## 错误码与退出码

| code | 含义 |
| --- | --- |
| `INVALID_ARGS` | 参数缺失或非法 |
| `CONN_REFUSED` | 连接被拒 / DNS 解析失败 |
| `CONN_TIMEOUT` | 连接超时 |
| `AUTH_FAILED` | 认证失败 |
| `QUERY_SYNTAX` | SQL 或 Redis 命令语法错误 |
| `QUERY_DENIED` | 操作未放行 / 权限不足 / 只读库 |
| `QUERY_TIMEOUT` | 查询超时（SQLite 的 BUSY/LOCKED 也归此类） |
| `ROW_LIMIT` | 结果被截断（`ok` 仍为 `true`） |
| `INTERNAL` | 未分类错误（含驱动 panic） |

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功（含截断、`--help`、`--schema`） |
| `1` | 业务错误 |
| `2` | 参数错误 |

## 能力探测

```bash
dbcli --schema                 # 严格契约：types / args / error_codes / exit_codes / version
dbcli --help --format json     # 带示例的输出契约
```

`--help` 在 TTY 下输出文本、管道或子进程下输出 JSON。

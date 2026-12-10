# 只读查询配方

所有示例都是 DQL，默认只读模式下可直接执行。查询前先把 `-t/-H/-P/-u/-d` 换成目标库参数。

## 连通性与身份

```bash
# 通用探活
dbcli -t mysql  -H 127.0.0.1 -u root     -d app -q "select 1"
dbcli -t pgsql  -H 127.0.0.1 -u postgres -d app -q "select 1"
dbcli -t sqlite --database ./app.db              -q "select 1"
dbcli -t redis  -H 127.0.0.1                      -q "PING"
```

```sql
-- MySQL
select version(), database(), current_user(), @@hostname, now()
-- PostgreSQL
select version(), current_database(), current_user, now()
-- SQLite
select sqlite_version(), datetime('now')
```

## MySQL

```sql
-- 库与表
SHOW DATABASES
SHOW TABLES
SHOW TABLES FROM other_db

-- 表结构 / 建表语句
DESCRIBE users
SHOW COLUMNS FROM users
SHOW CREATE TABLE users

-- 索引与表状态
SHOW INDEX FROM users
SHOW TABLE STATUS LIKE 'users'

-- 数据抽样与统计
select * from users limit 20
select count(*) from users

-- 会话与配置
SHOW PROCESSLIST
select @@max_connections, @@version_comment
```

## PostgreSQL

PostgreSQL 不支持 `SHOW TABLES`，用系统表：

```sql
-- 数据库列表
select datname from pg_database where not datistemplate order by datname;

-- 当前库的表
select table_schema, table_name
from information_schema.tables
where table_type = 'BASE TABLE'
  and table_schema not in ('pg_catalog', 'information_schema')
order by 1, 2;

-- 表结构
select column_name, data_type, is_nullable, column_default
from information_schema.columns
where table_name = 'users'
order by ordinal_position;

-- 索引与主键
select indexname, indexdef from pg_indexes where tablename = 'users';
select conname, pg_get_constraintdef(oid)
from pg_constraint
where conrelid = 'users'::regclass and contype = 'p';

-- 行数估算（比 count(*) 便宜；需要先 ANALYZE）
select reltuples::bigint as estimate from pg_class where relname = 'users';

-- 表大小
select pg_size_pretty(pg_total_relation_size('users'));

-- 活动会话
select pid, state, wait_event_type, left(query, 120) as query
from pg_stat_activity
where datname = current_database();

-- 执行计划（不要用 ANALYZE，除非确实要真实执行）
explain select * from users where id = 1;
```

## SQLite

```sql
-- 库内对象
select name, type from sqlite_master
where type in ('table', 'index', 'view') and name not like 'sqlite_%'
order by type, name;

-- 表结构（表值函数，属于 SELECT，只读模式可用）
select * from pragma_table_info('users');
select * from pragma_index_list('users');
select * from pragma_index_info('idx_users_name');
select * from pragma_foreign_key_list('users');

-- 抽样
select * from users limit 20;
```

> `PRAGMA table_info(users)` 属于 utility 类别，默认只读下会被 `QUERY_DENIED` 拒绝；请改用上面的 `pragma_table_info()` 表值函数写法。

## Redis

```bash
# 基本信息
dbcli -t redis -H 127.0.0.1 -q "PING"
dbcli -t redis -H 127.0.0.1 -q "DBSIZE"
dbcli -t redis -H 127.0.0.1 -q "INFO memory"

# 遍历键：优先 SCAN，避免 KEYS *
dbcli -t redis -H 127.0.0.1 -q "SCAN 0 MATCH user:* COUNT 100"
dbcli -t redis -H 127.0.0.1 -q "TYPE user:1"
dbcli -t redis -H 127.0.0.1 -q "TTL user:1"
dbcli -t redis -H 127.0.0.1 -q "EXISTS user:1"

# 按类型读取
dbcli -t redis -H 127.0.0.1 -q "GET user:1:name"
dbcli -t redis -H 127.0.0.1 -q "HGETALL user:1"            # 结果自动转成对象
dbcli -t redis -H 127.0.0.1 -q "HKEYS user:1"
dbcli -t redis -H 127.0.0.1 -q "LRANGE queue 0 19"
dbcli -t redis -H 127.0.0.1 -q "SMEMBERS tags"
dbcli -t redis -H 127.0.0.1 -q "ZRANGE rank 0 9 WITHSCORES"
dbcli -t redis -H 127.0.0.1 -q "MEMORY USAGE user:1"
```

- 每次只执行一条命令，不支持 pipeline。
- 命令参数支持单/双引号与反斜杠转义：`-q "SET greet \"hello world\""`。
- `SCAN` 返回 `[游标, [键...]]` 嵌套数组；结果过大时按 `--max-rows` 截断。

## 查询卫生

| 反模式 | 替代 |
| --- | --- |
| 大表 `select *` 无 `limit` | 先 `limit 20` 抽样，再按需加条件 |
| 大表 `count(*)` 反复跑 | PostgreSQL 用 `reltuples` 估算；MySQL 可查 `information_schema.tables.table_rows` |
| `ORDER BY` 无索引列 + 大结果集 | 加 `limit`，或先看执行计划 |
| Redis `KEYS *` | `SCAN 0 MATCH prefix:* COUNT 100` |
| 一次跑多条语句 | 拆成多次调用；多语句会被直接拒绝 |

## 需要写操作时

只有用户明确授权后，才加最小类别（`dml` / `ddl` / `dcl` / `tcl` / `utility`）：

```bash
dbcli -t mysql -H 127.0.0.1 -u root -d app --allow-ops dml \
      -q "update users set name = 'x' where id = 1"

dbcli -t pgsql -H 127.0.0.1 -u postgres -d app --allow-ops ddl \
      -q "create database demo"

dbcli -t redis -H 127.0.0.1 -q "SET lock:job1 1 EX 60"     # Redis 无需放行
```

DDL 成功时返回空 `columns` 与空 `rows`，用退出码与 `ok` 判断结果。

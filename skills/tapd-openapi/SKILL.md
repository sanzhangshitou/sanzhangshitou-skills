---
name: tapd-openapi
display_name: "TAPD"
version: 1.0.7
author: TAPD
level: product
description: Use this skill when you need to query or update TAPD stories, bugs, tasks, comments, iterations, Wiki pages, timesheets, attachments, project document-library files, test cases, test plans, or users with tapd-cli. It distinguishes TAPD project documents from Wiki pages and supports transferring entity attachments into the project document library.
display_name_en: "TAPD"
description_zh: "TAPD 项目管理平台操作（需求、缺陷、任务、迭代、Wiki）"
description_en: "TAPD project management (stories, bugs, tasks, iterations, wiki)"
visibility: "public"
---

# tapd-cli

## 背景

`tapd-cli` 是 TAPD OpenAPI 命令行工具，把 TAPD 平台的常用和高级 OpenAPI 能力封装为统一的终端命令。Agent 通过 `tapd-cli <entity> <subcommand> [key=value ...]` 完成查询、创建、更新与统计，无需手动拼 `curl`。

本 skill 还集成了 TAPD ↔ 企微智能表格的双向增量同步能力，详见 `references/smartsheet-sync.md`。

## 项目文档与 Wiki 判定（必须遵守）

- 用户说“项目文档”“项目文档库”“文档库”时，必须使用 `document`，禁止使用 `wiki`。
- 用户说“把需求/缺陷/任务附件转存到项目文档”时，必须下载附件原文件后执行 `document upload`，保留原文件名和原始内容；禁止创建 Wiki 页面代替。
- 仅当用户明确说“Wiki”“Wiki 页面”或明确要求创建在线可编辑页面时，才使用 `wiki`。
- 执行附件转存前，必须阅读 `references/documents.md` 中的“附件转存到项目文档库”流程。

## 能力边界

该 skill 支持以下 TAPD 实体操作：

| 实体 | 子命令 |
|------|--------|
| `comment` | add / list / count |
| `story` | add / list / update / count / fields / custom-fields / categories / category-count / related-bugs / changes / changes-count / link / get-tcase / add-tcase / copy / link-bug / unlink-bug / all-links / batch-update |
| `bug` | add / list / update / count / fields / custom-fields / changes / changes-count / related-stories / link-tcase / copy / link-bug / unlink-bug / all-links / batch-update |
| `task` | add / list / update / count |
| `iteration` | list |
| `wiki` | add / list / update / count |
| `timesheet` | add / list / update / count |
| `attachment` | list / by-entity / download / upload / upload-image / upload-image-base64 / get-image |
| `document` | list / upload / download |
| `tcase` | add / batch-add / list / update / count / fields / categories / add-category / execute / assign / result / link-plan / remove-from-plan / unlink-story / count-by-category / category-count / custom-fields / story-by-tcase / import-xmind |
| `testplan` | add / list / update / count / details / progress / tcases / bugs / stories / link-story / unlink-story / by-iteration / fields / tcase-relation |
| `user` | info / workspaces |

## 输入约束

- 命令格式固定为 `tapd-cli <entity> <subcommand> [key=value ...]`。
- 所有业务参数使用 `key=value` 格式传入。
- 参数名支持 `-` 和 `_` 两种分隔符，例如 `entry-id` 等价于 `entry_id`。
- 命令行显式传参优先级高于环境变量默认值。
- 使用非快捷命令时，必须先执行 `tapd-cli <entity> <subcommand> --help` 查看参数说明，禁止猜测参数。
- 涉及 Token、密钥、Cookie 等敏感信息时禁止输出明文。

### 环境变量

| 变量 | 必须 | 用途 |
|------|------|------|
| `TAPD_API_ENDPOINT` | 是 | API 端点，如 `https://api.tapd.cn` |
| `TAPD_TOKEN` | 是 | 个人令牌，从 TAPD 个人中心获取 |
| `TAPD_WORKSPACE_IDS` | 建议 | 项目 ID 列表，多个项目用英文逗号分隔，第一个为默认值 |
| `TAPD_NPC_ROLE` | 否 | NPC 登录名，作为默认 author/creator |
| `TAPD_SITE_URL` | 否 | TAPD 前端域名，用于拼接实体链接 |
| `TAPD_COMPANY_ID` | 否 | 公司 ID |
| `TAPD_ENTRY_TYPE` | 否 | 当前实体类型，如 `stories`、`bug`、`tasks` |
| `TAPD_ENTRY_ID` | 否 | 当前实体 ID |
| `TAPD_COMMENT_ID` | 否 | 触发评论 ID，回复时用作 `reply_id` |
| `TAPD_COMMENT_ROOT_ID` | 否 | 根评论 ID，回复时用作 `root_id` |
| `TAPD_COMMENT_LOCATION` | 否 | 评论来源位置标识 |
| `TAPD_USER_NAME` | 否 | 触发操作的用户名 |
| `TAPD_CONTEXT` | 否 | 当前上下文链接或描述 |
| `TAPD_NPC_QUERY` | 否 | NPC 收到的原始用户输入 |
| `TAPD_CLI_LOG` | 否 | 日志模式：`1` / `text` / `json` / `silent`，默认 `silent` |

调用命令前**优先使用系统已注入的环境变量** 作为实体 ID / 项目 ID / 评论 ID 等参数

- 设置下拉/单选/多选类 `custom_field_*` 前，务必先阅读 `references/custom-fields.md`，按候选项文案本身传值，禁止传数字序号或下标。
- 操作项目文档列表、上传或原文件下载前，阅读 `references/documents.md`；文档接口仅支持个人访问令牌。

## 输出格式

- 查询类命令优先保持 `tapd-cli` 原始输出，不要改写字段名。
- 面向用户总结时，应提取关键字段并用简洁列表呈现。
- 创建、更新、上传类命令需要明确说明执行结果、目标实体和关键 ID。
- 命令失败时需要说明失败原因，并在必要时给出下一步可执行命令。
- 生成的本地文件必须上传或转换为用户可访问的结果，因为用户无法直接访问 Agent 本地文件系统。

## 使用示例

完整调用示例：查询项目 `12345678` 下状态为“规划中”的前 20 条需求。

用户需求：查询项目 `12345678` 下状态为“规划中”的前 20 条需求。

调用命令：

```bash
tapd-cli story list workspaceid=12345678 v_status=规划中 limit=20
```

参数说明：

- `story list`：查询需求列表。
- `workspaceid=12345678`：指定 TAPD 项目 ID。
- `v_status=规划中`：只返回状态为“规划中”的需求。
- `limit=20`：最多返回 20 条记录。
- `with_usage=1`：返回调用次数使用情况。开启后响应中会附带 `personal_token_usage` 字段，其中 `limit` 表示允许调用的上限，`remaining` 表示当日剩余可用调用次数。

预期结果：返回符合条件的需求列表，包含需求 ID、标题、状态、负责人等字段。

完整调用示例：创建缺陷。

用户需求：在项目 `12345678` 下创建一个严重级别为 `serious` 的缺陷，并分配给 `user1`。

调用命令：

```bash
tapd-cli bug add workspaceid=12345678 title="登录页崩溃" severity=serious current_owner=user1
```

预期结果：在指定项目下创建缺陷，并返回缺陷 ID、标题、状态、负责人等字段。

完整调用示例：回复当前评论。

用户需求：在当前 TAPD 实体下回复触发 Agent 的评论。

调用命令：

```bash
tapd-cli comment add workspaceid=$TAPD_WORKSPACE_ID entry-type=$TAPD_ENTRY_TYPE entry-id=$TAPD_ENTRY_ID root-id=$TAPD_COMMENT_ROOT_ID reply-id=$TAPD_COMMENT_ID description="已收到，正在处理"
```

预期结果：在当前 TAPD 实体下新增一条评论回复，并返回评论 ID 或执行结果。

### 评论 @ 提醒规范（必须遵守）

当评论内容需要 @ 提醒他人时，`description` 中必须使用以下 HTML 标签格式，禁止只写纯文本 `@昵称`：

```html
<b class="at-who" contenteditable="false" data-userid="{用户昵称}" data-type="user">@{用户昵称(用户真实姓名)}</b>
```

- `data-userid`：被提醒用户的昵称（登录名）。
- 标签内文本：`@昵称(真实姓名)`；无真实姓名时只写 `@昵称`。

示例：提醒 `@zhangsan(张三)`：

```bash
tapd-cli comment add entry-type=$TAPD_ENTRY_TYPE entry-id=$TAPD_ENTRY_ID description='<b class="at-who" contenteditable="false" data-userid="zhangsan" data-type="user">@zhangsan(张三)</b> 请帮忙看下这个问题'
```

提醒 `@lisi`（无真实姓名）：

```bash
tapd-cli comment add entry-type=$TAPD_ENTRY_TYPE entry-id=$TAPD_ENTRY_ID description='<b class="at-who" contenteditable="false" data-userid="lisi" data-type="user">@lisi</b> 请查收'
```

### 快捷命令

| 命令 | 作用 |
|------|------|
| `tapd-cli comment add entry-type=$TAPD_ENTRY_TYPE entry-id=$TAPD_ENTRY_ID description=内容` | 在当前实体发表评论 |
| `tapd-cli comment add entry-type=$TAPD_ENTRY_TYPE entry-id=$TAPD_ENTRY_ID root-id=X reply-id=X description=内容` | 回复评论，两个参数必须同时提供 |
| `tapd-cli comment list` | 列出评论 |
| `tapd-cli story list` | 列出需求 |
| `tapd-cli story add name=标题 priority_label=High owner=用户名` | 创建需求 |
| `tapd-cli story update id=xxx status=developing` | 更新需求状态 |
| `tapd-cli story fields` | 查看需求字段定义 |
| `tapd-cli story changes id=xxx` | 查看需求变更历史 |
| `tapd-cli story batch-update ids=x,y status=developing` | 批量更新需求 |
| `tapd-cli bug list` | 列出缺陷 |
| `tapd-cli bug add title=标题 severity=serious current_owner=用户名` | 创建缺陷 |
| `tapd-cli bug update id=xxx status=closed` | 更新缺陷状态 |
| `tapd-cli task list` | 列出任务 |
| `tapd-cli task add name=标题` | 创建任务 |
| `tapd-cli iteration list` | 列出迭代 |
| `tapd-cli wiki list` | 列出 Wiki 页面 |
| `tapd-cli timesheet list owner=用户名` | 查询工时记录 |
| `tapd-cli attachment upload type=bug entry-id=xxx file=路径` | 上传附件 |
| `tapd-cli document list workspaceid=xxx` | 查询项目文档列表 |
| `tapd-cli document upload workspaceid=xxx file=路径 folder-id=xxx` | 上传文件到项目文档库 |
| `tapd-cli document download workspaceid=xxx id=xxx output=路径` | 下载上传类文档的原文件 |
| `tapd-cli tcase import-xmind file=路径 creator=用户名` | 从 `.xmind` 文件导入测试用例 |
| `tapd-cli testplan progress id=xxx` | 查看测试计划执行进度 |
| `tapd-cli user info` | 查询当前用户信息 |
| `tapd-cli user workspaces` | 列出当前用户有权限的所有项目 |

## 已知限制

- 运行环境需要 Node.js 18+。
- 使用前必须配置有效的 `TAPD_API_ENDPOINT` 和 `TAPD_TOKEN`。
- `workspaceid` 未显式传入时，会使用 `TAPD_WORKSPACE_IDS` 的第一个项目 ID。
- 回复评论时，`root-id` 和 `reply-id` 必须同时提供。
- 上传附件、上传/下载项目文档、导入 XMind 等文件类操作依赖本地文件路径可访问。
- `document download` 仅支持上传类文档；在线文档需要使用 TAPD 在线文档下载链接接口，当前 CLI 未封装。
- `document download` 默认拒绝覆盖已有文件，只有显式传入 `overwrite=1` 才允许覆盖。
- 失败处理最多尝试 2 次，禁止无限重试。

## 安装 CLI

检查是否已安装：

```bash
tapd-cli --help
```

### 一键安装

**macOS / Linux**：

```bash
curl -fsSL https://cnb.cool/tapd.cn/skills/tapd-cli/-/git/raw/main/install.sh | sh
```

**Windows PowerShell**：

```powershell
irm https://cnb.cool/tapd.cn/skills/tapd-cli/-/git/raw/main/install.ps1 | iex
```

脚本会自动识别 OS + 架构，下载最新版到 `~/.local/bin/tapd-cli`（Windows: `%USERPROFILE%\.local\bin\tapd-cli.exe`），并配置 PATH。
所有历史版本见 <https://cnb.cool/tapd.cn/skills/tapd-cli/-/releases>。

## 查看帮助

```bash
tapd-cli --help
tapd-cli <entity> --help
tapd-cli <entity> <subcommand> --help
```

## 执行规则

- 优先使用快捷命令，不满足时再用 `--help` 逐步查找。
- 使用非快捷命令时，必须先 `--help` 获取帮助，禁止猜测参数。
- 用户已明确要求执行 TAPD 操作时，直接执行命令，不要重复询问确认。
- 禁止泄露 Token、密钥等敏感信息。
- 命令失败时最多重试 2 次。

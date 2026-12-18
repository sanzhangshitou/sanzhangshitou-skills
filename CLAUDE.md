# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 这是什么仓库

Claude Code 技能的**集合与备份仓库**，不是应用代码库：没有根级构建、lint、单测。仓库的「产物」就是 `skills/<name>/` 下的每个技能目录，Claude Code 通过读取其中的 `SKILL.md` 决定是否加载该技能。

三处用途：备份本机 `~/.claude/skills`、作为多机同步的分发源、供他人克隆安装。

## 常用命令

### 安装 / 同步（在仓库根目录执行）

```powershell
# 复制到 Claude 技能目录（Windows）
robocopy ".\skills" "$env:USERPROFILE\.claude\skills" /E /NFL /NDL /NJH /NJN

# 反向同步：本机技能目录 -> 仓库（/XJ 跳过源中的 junction）
robocopy "$env:USERPROFILE\.claude\skills" ".\skills" /MIR /XJ /NFL /NDL /NJH /NJN
```

```bash
# macOS / Linux
cp -R ./skills/. ~/.claude/skills/
```

要让 Claude 直接读取仓库而非拷贝，用目录联接（Windows，需管理员权限或开发者模式）：对每个 `skills/<name>` 执行 `New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\<name>" -Target <仓库绝对路径>`。

### 校验技能

```powershell
python -X utf8 skills\skill-creator\scripts\quick_validate.py skills\<name>
```

需要 `pyyaml`。`-X utf8` 不能省：脚本用 `read_text()` 且未指定编码，Windows 下默认 GBK，遇到中文会直接 `UnicodeDecodeError`，根本到不了校验逻辑。

脚本的 frontmatter 正则是 `^---\n(.*?)\n---`，**只认 LF**：CRLF 的 `SKILL.md` 会报 `Invalid frontmatter format`。报错时先确认换行符，不要直接改内容。它也不校验目录名与 `name` 是否一致。

### 测试

仓库层面没有测试套件。个别技能自带测试与 eval 脚本，都不是维护本仓库所必需的：

- `sculta`：完整 Rust 工程，带 `package.json` 与 `tests/`（`npm test`、`npm run test:tear`、`cargo test`），属于上游技能自身，不是本仓库的 CI 内容。
- `skill-creator`：`scripts/` 下的 `run_eval.py` 等用于评测技能，按需手动运行。
- `skill-creator` 的 `agents/` 是 Claude subagent 定义，其余带 `agents/` 的技能目录内只有 `openai.yaml`。

### 换行符核查

```powershell
git ls-files --eol
```

### 换行符核查

```powershell
git ls-files --eol
```

## 架构与约定

### 技能目录的组成

`SKILL.md` 是唯一必需文件；其余都是**按需加载**的附属资源，`SKILL.md` 里用相对路径引用，不要把它们的内容抄进 `SKILL.md`：

| 路径 | 作用 |
| --- | --- |
| `references/` | 细分参考文档，由主文件按场景指引加载（渐进式披露，大技能必备）；`mcp-builder` 用单数 `reference/` |
| `scripts/` | 随技能执行的可执行脚本 |
| `templates/` `assets/` | 模板与静态资源 |
| `agents/` | `skill-creator` 是 Claude subagent 定义（`.md`）；其余目录下的 `openai.yaml` 是 OpenAI Codex 兼容元数据，不是 Claude 配置 |
| `.claude-plugin/` | 仅 `web-access` 有，使其可作 Claude Code 插件安装 |
| `_skillhub_meta.json` `_icon.*` `workbuddy.json` `manifest.yaml` | 技能市场 / 客户端下载副产物，随技能发布，不参与加载 |

### 命名与来源

- 目录名 `__skillhub` 后缀 = 来自 SkillHub 市场；`__zcwl__skillhub` = 同技能的中文精简变体。当前仓库 45 个技能目录中已无此类后缀（反向同步时如本机仍有，用 `/XD` 排除或按需提交）。
- **目录名与 frontmatter `name` 不一定一致**（如 `template` 的 name 是 `template-skill`），`quick_validate.py` 也不校验两者相等。改动前先看 `SKILL.md`，不要凭目录名推断触发名。
- 当前仓库没有同名多版本技能；如后续同步引入同名变体，先确认内容是否真的不同，不要当重复删掉。

### frontmatter 并非统一格式

仓库里存在三种写法，新增技能时用第一种，改旧技能时**保持原格式**：

1. 最小：`name` + `description`
2. 带展示元数据：`display_name` / `display_name_en` / `description_zh` / `description_en` / `version` / `author` / `visibility`
3. 带市场元数据：`slug` / `summary` / `tags` / `tools` / `license`

当前所有 `SKILL.md` 都有 YAML frontmatter，但 `alibabacloud-find-skills`、`game-ui-support`、`godot-game-suite`、`ponytail*` 的 `description` 使用 YAML 折叠块（`>` 开头），简单正则提取会漏掉，需读取完整 frontmatter。

`description` 决定技能是否被触发，改它等于改触发行为：要写具体场景与关键词，不要写成抽象概括。

### 换行与编码

- 全部文本为 UTF-8 无 BOM。
- `.gitattributes` 用 `* text=auto eol=lf`，`.sh`/`.py` 强制 LF；`.bat`/`.cmd`/`.ps1` 保持 CRLF。
- 当前状态：索引（`i/`）中 1281 个文本均为 LF、43 个为二进制、6 个为空文件；工作区仍有 442 个 CRLF 文件和 3 个混合换行文件（`pdfkit-py` / `tapd-openapi` / `web-access` 的 `SKILL.md`），包括 `alibabacloud-sls/scripts/loongcollector/*.sh`。属性只影响入库与检出，不会自动改写已有工作区文件；**不要**为了消除这些 CRLF 而提交无关改动。
- 这些 CRLF 的 `.sh` 在本机 WSL/Linux 下会 `bad interpreter`；只有当你修改它们时才顺手转 LF。
- `.gitignore` **刻意不忽略** `*.class`（`java-heap-analysis` 的 `MakeDump.class` 是测试夹具）和 `memory.md`（历史上自改进类技能的模板文件，现仓库已无此类技能）。

### 许可证边界

仓库自身内容（README、配置、自整理技能）为 MIT。`docx`、`pdf`、`pptx`、`xlsx`、`frontend-design`、`mcp-builder`、`skill-creator` 自带 **Apache-2.0**；`sculta` 为 **GPL-3.0**；`game-development-pro` 为 **MIT**。不因收录而改证。新增第三方技能时保留其原 `LICENSE` 文件，并更新 README 的许可证表。

### 增删技能的连带改动

`README.md` 是仓库索引，与目录内容强绑定。新增、删除、重命名技能后同步更新：技能清单表（含文件数）、总数与体积、大体积技能说明、许可证表。当前共 45 个技能 / 1330 个文件 / 24.4 MB。README 分类共 6 类，新增技能归入对应类别而不是另起一节。

# sanzhangshitou-skills

个人 Claude Code 技能（Skill）集合仓库，用于**备份**与**跨机器同步** `~/.claude/skills` 下的全部技能。

- 远程仓库：<https://github.com/sanzhangshitou/sanzhangshitou-skills>
- 共 **62** 个技能，1743 个文件 / 30.4 MB
- 技能统一放在 `skills/<技能名>/` 下
- 原目录中的 **junction（软链接）已展开为实体文件**，仓库内不保留任何链接，可跨平台、跨机器直接使用

---

## 一、目录结构

```
sanzhangshitou-skills/
├── README.md                # 本文件
├── LICENSE                  # MIT（仓库自身内容）
├── .gitattributes           # 换行符 / 二进制识别
├── .editorconfig            # 编辑器格式约定
├── .gitignore               # 忽略产物与敏感文件
└── skills/                  # 技能根目录，一个目录一个技能
    ├── agent-browser/
    │   └── SKILL.md
    ├── alibabacloud-sls/
    │   ├── SKILL.md
    │   ├── references/      # 参考文档
    │   └── scripts/         # 可执行脚本
    ├── apifox-cli/
    │   └── SKILL.md
    └── ...
```

每个技能都是一个独立目录，至少包含 `SKILL.md`；部分技能还带有：

| 子目录 / 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 技能主文件，含 YAML frontmatter（`name`、`description` 等），Claude 依据它决定是否加载 |
| `references/` | 供 SKILL.md 按需加载的细分参考文档 |
| `scripts/` | 技能附带的 Python / Shell 等脚本 |
| `templates/`、`assets/` | 模板与静态资源 |
| `agents/` | 子代理定义（Claude Code subagent） |
| `_icon.png`、`_meta.json`、`_skillhub_meta.json` | SkillHub 下载技能自带的元数据与图标 |

---

## 二、技能清单

> 说明：带 `__skillhub` 后缀的技能来自 SkillHub 技能市场；`__zcwl__skillhub` 为同一技能的中文精简变体。相同功能可能同时存在多份（官方版与市场版），便于对比与择优。

### 1. 浏览器与联网

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `agent-browser` | 面向 AI Agent 的浏览器自动化 CLI，基于无障碍树快照与 ref 选择器做确定性元素定位 | 1 |
| `agent-browser__skillhub` | 同上，SkillHub 版（含 `references`、`templates`） | 14 |
| `agent-browser__zcwl__skillhub` | agent-browser 中文精简版 | 4 |
| `agent-reach__skillhub` | 14 个平台内容的搜索与读取：Twitter/X、Reddit、YouTube、GitHub、B站、小红书、抖音、微博、公众号、LinkedIn、Instagram、RSS、Exa 等 | 5 |
| `browser-use` | 通过 CDP 直接控制浏览器：自动化、抓取、测试、截图，支持云端浏览器 | 1 |
| `browserskill__skillhub` | 腾讯开源的智能浏览器自动化工具 | 17 |
| `chrome-devtools` | 通过 MCP 使用 Chrome DevTools 调试页面、抓网络请求、分析性能 | 1 |
| `web-access` | 所有联网操作的统一入口（搜索、抓取、登录后操作、动态渲染页面） | 14 |
| `multi-search-engine__skillhub` | 16 个搜索引擎（7 国内直连 + 9 国际）跨引擎检索、去重与交叉验证，零依赖脚本 | 7 |
| `find-skills` | 按需求发现并安装可用技能（官方版） | 1 |
| `find-skills__skillhub` | 六层联合技能发现（内置 / 本地 / SkillHub / 虾评 / GitHub / ClawHub） | 5 |

### 2. 办公文档

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `docx` | Word 文档 / 模板的创建、读取、编辑（含目录、页码、批注、修订、替换） | 61 |
| `workbuddy-docx` | Word 专业写作与美化：研究报告、论文、公文、合同、方案 | 6 |
| `pdf` | PDF 读取、拆分合并、旋转、水印、表单、加密、OCR | 12 |
| `pdfkit-py` | 已有 PDF 的读取 / 提取 / 编辑 / 合并 / 拆分 / 转换 / 签名 | 65 |
| `pptx` | PPT / POTX 演示文稿的创建、解析、编辑、合并拆分 | 58 |
| `xlsx` | Excel / CSV / TSV 的读写、公式、图表、清洗与结构化 | 53 |

### 3. 研发与代码

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `code-review` | 双轴评审：Standards（是否符合仓库规范）与 Spec（是否符合需求），并行子代理出报告 | 2 |
| `dev-god__skillhub` | 高阶全栈编程助手：接手陌生代码库、追根因、重构、前后端联调，推进到可验证交付 | 75 |
| `mcp-builder` | 构建高质量 MCP Server（Python FastMCP / Node TypeScript SDK） | 11 |
| `skill-creator` | 创建、修改、优化技能，跑 eval 与基准测试 | 18 |
| `skill-creator__skillhub` | 技能创作指南（SkillHub 版） | 10 |
| `skill-vetter__skillhub` | 技能安全审查：安装第三方技能前检查红旗、权限范围与可疑模式 | 4 |
| `reverse-engineer-anything` | 逆向原生 / Electron / 固件 / 浏览器目标，并构建 AgentEnv 环境包 | 9 |
| `java-heap-analysis` | 离线解析 `.hprof` 堆转储：支配树、直方图差分、静态字段溯源、泄漏根因定位 | 40 |
| `delivery-no-pseudoblock` | 交付前伪阻断闸门：D1–D12 逐项自检，拦截半途交付与责任转嫁 | 3 |
| `ponytail` | 极简开发模式（lite / full / ultra）：最小完整改动 + 一眼能读完的回复 | 1 |
| `ponytail-review` | 单个变更的质量评审：正确性、安全、负载、测试、性能、冗余 | 1 |
| `ponytail-audit` | 整仓质量审计，按严重度排序 | 1 |
| `ponytail-debt` | 汇总 `shortcut:` 注释，输出技术债台账 | 1 |
| `ponytail-gain` | 展示 ponytail 的基准收益看板 | 1 |
| `ponytail-help` | ponytail 级别、技能与命令速查卡 | 1 |
| `grill-me` | 通过连续追问打磨方案或设计 | 2 |
| `grill-with-docs` | 连续追问打磨方案，同时产出 ADR 与术语表 | 2 |
| `tdd` | 测试驱动开发：红-绿-重构循环、好测试的标准、反模式与测试放置规范 | 4 |
| `improve-codebase-architecture` | 扫描代码库的架构深化机会，生成可视化 HTML 报告，再逐项梳理 | 3 |
| `template` | 新建技能的空白模板 | 1 |

### 4. 接口、测试与项目管理

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `apifox-cli` | 通过 Apifox CLI 管理接口、环境、Schema、Mock、分支等资源并跑自动化测试 | 1 |
| `apifox-cli-checkup` | Apifox CLI 排错与版本确认：命令成功但页面看不到、报告缺失等 | 1 |
| `apifox-import-export` | Apifox 导入导出（OpenAPI / Postman / 原生格式）与导入质量门禁 | 1 |
| `apifox-test-case` | 接口测试用例与数据集的增删改查、步骤、断言、提取变量 | 1 |
| `apifox-test-scenario` | 测试场景建模：复杂步骤编排、条件/循环/脚本/数据库步骤 | 1 |
| `apifox-test-automation` | 自动化测试执行、测试套件、定时任务、Runner 与 CI 回归 | 1 |
| `apifox-branch` | Apifox 分支协作：迭代分支、AI 分支、pick-to、merge-request、保护分支 | 1 |
| `apifox-workflow-api-lifecycle` | 从需求到接口设计、Schema、环境、Mock、测试、文档发布的全流程 | 1 |
| `tapd-cli` | 用 tapd-cli 查询/更新需求、缺陷、任务、评论、迭代、Wiki、工时、附件 | 3 |
| `tapd-openapi` | TAPD OpenAPI 版：额外区分项目文档库与 Wiki，支持附件转文档库 | 13 |

### 5. 云服务与数据服务

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `dbcli` | 数据库查询 CLI：一套参数访问 MySQL / PostgreSQL / Redis / SQLite，SQL 默认只读、JSON 输出，含只读查询配方与排障 | 4 |
| `alibabacloud-find-skills` | 阿里云 Agent Skills 检索：按意图、关键词或类目搜索官方技能市场，查看详情并引导安装 | 9 |
| `alibabacloud-sls` | 阿里云日志服务 SLS：采集、检索分析、索引、告警、可视化、SDK 集成 | 397 |
| `cnfinancialscraper__skillhub` | 中国金融机构数据爬取与分析：2334 家机构名单、舆情、A 股公告研报、实时行情、115 个 MCP 工具 | 190 |
| `tianji-business-search__skillhub` | 天机商查：企业工商、股东、司法风险、融资上市等免费商查 | 6 |

### 6. 设计与游戏

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `frontend-design` | 前端视觉设计方向：排版、色彩与避免模板化默认风格 | 2 |
| `game-ui-support` | 游戏 UI 设计参考包（Unity / Unreal / Godot / Cocos 通用） | 14 |
| `godot-game-suite` | Godot 开发：点子 → 策划案 → 节点场景 / GDScript / 性能优化 | 26 |
| `diagram-builder__skillhub` | 架构图、流程图、时序图、状态机、ER 图（内联 SVG / Mermaid） | 16 |
| `mermaid-diagram__skillhub` | 面向产品与研发的 Mermaid 图表生成 | 5 |
| `game-development-pro` | 游戏开发全引擎覆盖：策划、关卡、叙事、技术美术、音频，及 Blender / Godot / Roblox / Unity / Unreal 专项 | 26 |
| `sculta` | 纯 Rust 无头 3D 建模引擎：声明式建模语言生成水密实体，导出 glb / step / 3mf / stl / obj / svg，附带完整源码与测试 | 460 |

### 7. 记忆与自我改进

| 技能 | 说明 | 文件数 |
| --- | --- | --- |
| `agent-memory__skillhub` | Agent 持久记忆：记住事实、从经验学习、跨会话追踪实体 | 13 |
| `self-improving__skillhub` | 自我反思 + 自我批评 + 自学习 + 自组织记忆 | 17 |
| `self-improving-agent__skillhub` | 捕获错误与用户纠正，持续改进 | 19 |

> `self-improving-100__skillhub` 与 `self-improving__skillhub` 的核心文件逐字节相同（仅图标与发布元数据不同），属于同一技能的重复发布。仓库保留版本更高的 `self-improving__skillhub`，`self-improving-100__skillhub` 在每次同步时都会被排除。

---

## 三、同步到新机器

先克隆仓库，并在仓库根目录执行后续命令：

```bash
git clone https://github.com/sanzhangshitou/sanzhangshitou-skills.git
cd sanzhangshitou-skills
```

### Windows（PowerShell）

```powershell
# 将仓库内技能同步到 Claude 技能目录
robocopy ".\skills" "$env:USERPROFILE\.claude\skills" /E /NFL /NDL /NJH /NJN
```

若希望 Claude 直接读取仓库里的技能（而不是拷贝），可改为建立目录联接（需要管理员权限或开发者模式）：

```powershell
$src = (Join-Path (Get-Location) "skills")
$dst = "$env:USERPROFILE\.claude\skills"
Get-ChildItem $src -Directory | ForEach-Object {
    New-Item -ItemType Junction -Path (Join-Path $dst $_.Name) -Target $_.FullName
}
```

### macOS / Linux

```bash
# 复制
cp -R ./skills/. ~/.claude/skills/
```

```bash
# 或软链接（后续 git pull 即生效）
for d in ./skills/*/; do
  ln -sfn "$(cd "$d" && pwd)" ~/.claude/skills/"$(basename "$d")"
done
```

### 反向同步（本机 → 仓库）

在仓库根目录执行：

```powershell
robocopy "$env:USERPROFILE\.claude\skills" ".\skills" /MIR /XJ /NFL /NDL /NJH /NJN

# 已知存在重复技能时，用 /XD 排除（例如 self-improving-100__skillhub）
robocopy "$env:USERPROFILE\.claude\skills" ".\skills" /MIR /XJ /XD "self-improving-100__skillhub" /NFL /NDL /NJH /NJN
```

> `robocopy /XJ` 会跳过源目录中的 junction。若某些技能在 `~/.claude/skills` 下是软链接，需要先展开为实体文件，再提交到仓库，否则仓库里只会得到一个失效链接。

---

## 四、新增 / 更新技能

1. 在 `skills/` 下新建目录，目录名即技能名（建议 kebab-case，与 `SKILL.md` 中的 `name` 一致）。
2. 编写 `SKILL.md`，frontmatter 至少包含 `name` 与 `description`：

   ```markdown
   ---
   name: my-skill
   description: 一句话说明做什么 + 何时触发（关键词要具体，模型靠它判断是否加载）
   ---

   # My Skill

   正文：使用方式、流程、约束、示例。
   ```

3. 需要拆分的长文档放 `references/`，脚本放 `scripts/`，由 `SKILL.md` 按需引用。
4. 提交前自检：
   - 目录名与 `name` 一致；
   - `description` 能覆盖真实触发场景；
   - 目录内**不含** `.env`、密钥、token、Cookie、个人数据；
   - 不含 `node_modules`、`__pycache__`、`.venv` 等可再生成的产物。

---

## 五、注意事项

- **软链接已展开**：仓库内所有技能都是实体文件，克隆后可直接使用；但从本机反向同步时注意 `robocopy /XJ` 与链接的差异（见上）。
- **敏感信息**：本仓库为公开备份用途，提交前请确认技能内不含凭证与个人隐私数据。
- **同名多版本**（非重复，内容与实现均不同，按需保留）：`agent-browser` / `agent-browser__skillhub` / `agent-browser__zcwl__skillhub`、`find-skills` / `find-skills__skillhub`、`skill-creator` / `skill-creator__skillhub`、`self-improving__skillhub` / `self-improving-agent__skillhub`。
- **大体积技能**：`sculta`（~16.7 MB，460 文件，含 Rust 源码、wasm 与基准资源）、`cnfinancialscraper__skillhub`（~4 MB，190 文件）、`alibabacloud-sls`（~1.7 MB，397 文件）、`dev-god__skillhub`（~1.4 MB）为主要体积来源，克隆时留意网络。
- **嵌套 `.gitignore`**：`skills/sculta/.gitignore` 来自上游仓库，已核对其规则未命中任何现有文件；在该目录增删文件时注意别被它忽略。
- **更新频率**：技能会随本机 `~/.claude/skills` 变化，建议定期执行「反向同步」并提交。

---

## 六、仓库配置

| 文件 | 作用 |
| --- | --- |
| `.gitattributes` | 文本统一按 LF 存储，`.sh` / `.py` 强制 LF（避免 Linux 下 `bad interpreter`），`.bat` / `.ps1` 保持 CRLF；图片、PDF、Office、`.class`、`.hprof` 标记为二进制 |
| `.editorconfig` | UTF-8、LF、行尾空格清理、文件末尾换行；Markdown 关闭行尾空格清理（两个空格是硬换行）；Python 4 空格缩进 |
| `.gitignore` | 忽略操作系统与编辑器产物、Python/Node 缓存、日志、`.env` 与密钥证书、`.hprof` 等大文件 |

### 换行符现状

- **已入库内容**：`git ls-files --eol` 中 `i/crlf` 为 0，1242 个文件全部以 LF 存储。
- **工作区**：仍有 496 个文件是 CRLF（含 `alibabacloud-sls/scripts/loongcollector/*.sh`）。`.gitattributes` 只决定入库与检出时的转换，不会回头改写入库前就已存在的工作区文件；重新检出（`git checkout .`）后才会变为 LF。

因此**不需要手动改写历史文件**，但工作区里的 CRLF `.sh` 在本机 WSL / Linux 下执行仍会报错，可用以下命令一次性规整：

```powershell
# 将 skills 下所有 .sh 转为 LF（PowerShell，注意会改写文件内容）
Get-ChildItem .\skills -Recurse -Filter *.sh | ForEach-Object {
    $t = [IO.File]::ReadAllText($_.FullName) -replace "`r`n", "`n"
    [IO.File]::WriteAllText($_.FullName, $t, [Text.UTF8Encoding]::new($false))
}
```

> 提交前也可用 `git ls-files --eol` 核对每个文件的索引换行符与工作区换行符是否一致。

---

## 七、许可证

仓库自身内容（README、配置文件、自行整理的技能）采用 [MIT License](./LICENSE)。

**第三方技能保留其原始许可证**，不因收录而被改为 MIT：

| 技能 | 许可证 |
| --- | --- |
| `docx`、`pdf`、`pptx`、`xlsx`、`frontend-design`、`mcp-builder`、`skill-creator`、`skill-creator__skillhub` | Apache License 2.0（见各自目录下的 `LICENSE.txt`） |
| 其余来自 SkillHub / GitHub 的技能 | 以各技能目录内的元数据与许可证声明为准 |

如需商用或再分发，请先核对对应目录内的许可证条款。

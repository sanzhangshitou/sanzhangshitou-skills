---
name: godot-game-suite
version: "1.2.0"
display_name: Godot 引擎开发技能包
display_name_en: Godot Engine Development Pack
author: 银橙AI
category: dev
description: >
  Godot 引擎开发技能包：从点子出策划案，再落地节点场景、GDScript 与性能优化。
description_zh: >
  Godot 引擎开发技能包：从点子出策划案，再落地节点场景、GDScript 与性能优化。
description_en: >
  Godot engine development pack: idea to design document, then project layout, nodes, scenes, GDScript and performance.
visibility: public
---

# Godot 引擎开发技能包

> 两阶段一条链：**点子 → 策划案** → **策划案 → 可运行工程雏形**。
> 本包是**路由中心**：先按「二、适用场景」定位，再加载对应 reference，按那份文档的流程与硬约束执行。
> 每份 reference 结构一致：**要看什么 → 怎么做 → 硬约束 → 自检清单**。不要跳过自检清单。

## 一、定位与边界

**做什么**：把口语化的游戏点子推进到「能在 Godot 里跑起来的项目雏形」，交付物是策划案 + 工程结构与工程配置 + 场景与节点树设计 + GDScript 与信号清单 + 性能与导出配置 + 验证证据。

**不做什么**：

| 边界 | 说明 |
|---|---|
| 不代做商务与外包 | 不承诺排期、报价、对接美术外包与发行商 |
| 不替代产品决策 | 只给方案、证据与权衡，拍板权在用户 |
| 不做服务端架构 | 联机后端、账号体系、支付风控不在本包范围（客户端接入点可给） |
| 不生成侵权素材 | 不复制或换色规避受版权保护的角色与 IP，不模仿在世艺术家个人风格 |
| 不虚构技术事实 | Godot 版本、API、导出模板与平台规则不确定时先问或标注来源 |
| 不混用大版本 | Godot 4 与 Godot 3 的写法不混用；结论必须注明适用大版本 |

## 二、适用场景（先定位，再加载）

### A. 阶段一：点子 → 策划方案

| 用户诉求 | 加载 |
|---|---|
| 只有一句点子，要一份能落地的完整策划案 | `references/design-idea-to-gdd.md` |
| 要设计核心循环、玩法节奏、系统清单 | `references/design-gameplay-loop.md` |
| 要写机制细节：状态机、判定、输入、反馈、边界 | `references/design-mechanics.md` |
| 要数值公式、成长曲线、经济与掉率、关卡难度 | `references/design-level-numeric.md` |
| 问「发到哪个平台、有什么硬要求」 | `references/design-platform-spec.md` |

### B. 阶段二：策划方案 → 可运行工程

| 用户诉求 | 加载 |
|---|---|
| 新建工程、定目录结构、工程配置怎么写 | `references/godot-project-layout.md` |
| 场景怎么切分、节点树怎么组织、Autoload 该不该用 | `references/node-scene-system.md` |
| 写 GDScript、类型标注、静态检查、常见坑 | `references/gdscript-guide.md` |
| 问「美术资源规格怎么定、贴图内存够不够、命名与尺寸怎么查」 | `references/asset-spec-and-budget.md` |
| 节点之间怎么通信、信号怎么连、怎么解耦 | `references/signal-and-communication.md` |
| 场景切换、加载态、跨场景传数据、存档 | `references/scene-flow.md` |
| 物理体选型、碰撞层、移动手感、动画与补间 | `references/physics-and-animation.md` |
| 界面布局、适屏、输入映射、多设备 | `references/ui-and-input.md` |
| 掉帧、卡顿、内存涨、绘制调用高 | `references/godot-performance.md` |
| 导出预设、包体、命令行构建、发布前检查 | `references/godot-build-export.md` |

### C. 交付与可追溯

| 用户诉求 | 加载 |
|---|---|
| 问「交付什么形态、放哪、怎么复核」 | `references/delivery-rules.md` |
| 阶段一收尾要冻结设计；或问「代码到底实现了策划案的哪几条」 | `references/design-freeze-and-traceability.md` |

### D. 运行与门禁（流水线 / 提交钩子 / 噪音治理）

| 用户诉求 | 加载 |
|---|---|
| 自检报了一堆第三方插件或生成目录的噪音，想让它长期可用 | `references/check-suppression-and-baseline.md` |
| 老工程一上来就红一片，想只卡新增问题 | `references/check-suppression-and-baseline.md` |
| 要接流水线或提交钩子、要定门禁强度 | 本文件第六节「接进流水线」 |

## 三、核心能力

| 阶段 | 能力 | 覆盖内容 |
|---|---|---|
| 一 | 策划案生成 | 结构化骨架、待确认清单、每章输入输出定义 |
| 一 | 玩法与机制设计 | 核心循环含每环节耗时与流失点、系统清单与详设五要素、边界情况 |
| 一 | 关卡与数值框架 | 成长曲线关键节点、公式含极值验算、经济三件套、掉率期望值、难度波形 |
| 一 | 平台与规格 | 分辨率与安全区、输入方式、包体与商店要求、可行性三档结论 |
| 二 | 工程与节点场景 | 目录与工程配置、场景切分与节点树、Autoload 取舍、数据流方向 |
| 二 | GDScript 与信号 | 类型标注与静态检查、信号清单与解耦、回调与可调用对象 |
| 二 | 场景流与状态 | 切换策略、异步加载与过渡、跨场景数据、存档与清理 |
| 二 | 物理动画与界面 | 物理体选型与碰撞层、动画与补间、Control 布局与输入映射 |
| 二 | 性能与导出 | 监视器与剖析器定位瓶颈、节点与绘制优化、导出预设与包体 |
| 交付 | 可追溯与门禁 | 设计冻结清单、需求编号体系、工程侧引用标记、覆盖率统计、未冻结不许开工 |

## 四、使用方法

1. **判阶段**：用户手上是「点子」还是「已有策划案」，决定从阶段一还是阶段二进入。
2. **先定位再加载**：按「二、适用场景」找到对应 reference，**只加载需要的那几份**，不要一次性吞下整个包。
3. **按流程执行**：每份 reference 的「怎么做」是步骤清单，照步走；「硬约束」违反即返工。
4. **过自检清单**：每份 reference 末尾的自检清单逐条过，没过完不交付。
5. **阶段设确认点（硬门禁）**：策划案未经确认不进入建工程阶段。确认后产出设计冻结清单并置为 frozen；规格文件打开 `requireFrozenDesign` 后，未冻结或缺清单都会被自检脚本拦下。
6. **跑工程自检**：工程建好后用附带脚本离线核对结构、资源引用与设计覆盖率，拿到可复核的 JSON 报告再往下走。
7. **收口交付**：默认落成 Markdown 文件；按 `references/delivery-rules.md` 收口并询问是否需要 PPT。

## 五、五条跨阶段铁律

1. **先定标准再产出**：场景与节点边界、数值红线、目录规范没定，不开始批量写脚本或批量出图。
2. **先取证再下结论**：说「跑得通」「性能够」「能上架」必须附验证方式与实测结果。
3. **锁版本**：所有结论只在「特定 Godot 大版本 + 特定平台」成立，换版本要重新验证。
4. **改完给对照**：任何改动都要能给出「改前 vs 改后」的差异与影响面。
5. **需求要可追溯**：策划案确认项有编号，工程侧用 `@trace 编号` 引用；覆盖率由脚本统计，不靠回忆。

## 六、附带脚本与模板

| 资产 | 用途 | 运行方式 |
|---|---|---|
| `scripts/check_godot_project.py` | 离线校验 Godot 工程：14 项检查，覆盖工程配置、资源引用、脚本规范、资源规格与预算、可追溯与日志解析 | 见下方命令 |
| `templates/project-spec.example.json` | 工程规格样例（必需目录、级别、白名单、门禁开关），规则全部下沉到这里 | 作为 `--spec` 输入 |
| `templates/asset-manifest.example.json` | 资源清单样例（规格规则、命名正则、尺寸与内存预算） | 复制到工程 `docs/asset-manifest.json` |
| `templates/design-freeze.example.json` | 设计冻结清单样例（阶段一交付物） | 复制到工程 `docs/design-freeze.json` |
| `templates/ci-godot-check.yml` | 流水线片段：先自检脚本本身，再跑工程自检并留档报告 | 放进流水线配置目录 |
| `templates/pre-commit-godot-check.sh` | 提交前钩子：只跑「提交即破坏」相关的检查项 | 放进本地钩子目录 |

### 检查项一览

| 检查项 | 检查什么 |
|---|---|
| `layout` | 必需目录与必需文件（建议目录仅告警） |
| `projectConfig` | 工程配置文件的合法性、必备字段与主场景是否设置 |
| `gitignore` | 引擎缓存目录是否被忽略、签名密钥是否明文入库 |
| `importPairing` | 资源与导入元数据是否配对、是否有孤儿元数据 |
| `sceneRefs` | 场景与资源里的资源路径引用是否指向真实存在的文件 |
| `extResourceIds` | 场景内外部资源与子资源 id 的定义与引用是否闭合 |
| `autoload` | 工程配置里的自动加载项是否指向真实存在的脚本或场景 |
| `inputMap` | 输入动作是否有重复定义 |
| `assetSpec` | 资源清单的命名、尺寸、数量与预算核对 |
| `gdscript` | 脚本可解码性、缩进是否混用制表符与空格、括号配平 |
| `traceability` | 冻结清单的引用覆盖率、编号合法性、重复编号、冻结门禁 |
| `absolutePaths` | 文本资产是否残留机器绝对路径 |
| `checkLog` | 解析脚本检查或构建日志里的错误（`--check-log`） |
| `readability` | 有文件被占用而读取失败时告警，明确说明「本轮未被校验」 |
| `scanScope` | 超大文件是怎么处理的：超过流式阈值→提示已流式扫描；超过硬上限→告警并说明未被扫描 |

```bash
# 校验工程（人读输出）
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir>

# 带规格文件与设计冻结清单（推荐：规则与门禁都生效）
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> \
  --spec templates/project-spec.example.json \
  --freeze docs/design-freeze.json \
  --json report.json

# 只跑关心的几项 / 跳过某几项（CI 与提交钩子常用）
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --only gdscript,sceneRefs
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --skip absolutePaths

# 解析脚本检查 / 构建日志
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --check-log Logs/check.log

# 收敛悬空引用噪音：导出未解析引用的候选清单
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --emit-ref-allowlist refs.json

# 资源规格核对：命名、尺寸、数量与贴图内存预算
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --only assetSpec

# 批量扫描一个目录下（默认深度 3）的所有 Godot 工程
python3 skills/godot-game-suite/scripts/check_godot_project.py --scan-root D:/Projects --json batch.json

# 噪音治理与历史欠债治理
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --spec spec.json --no-ignore
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --write-baseline godot-baseline.json
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --baseline godot-baseline.json --fail-on-warn

# 没有规格文件时，按现有工程结构生成一份
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --init-spec spec.json

# CI 场景：把警告也当作失败
python3 skills/godot-game-suite/scripts/check_godot_project.py <godot-project-dir> --fail-on-warn

# 列出全部检查项 / 看版本 / 跑脚本自检
python3 skills/godot-game-suite/scripts/check_godot_project.py --list-checks
python3 skills/godot-game-suite/scripts/check_godot_project.py --version
python3 skills/godot-game-suite/scripts/check_godot_project.py --selftest
```

退出码：`0` 全部通过 / `1` 发现问题（加 `--fail-on-warn` 时警告也算）/ `2` 参数、规格文件或环境问题 / `3` 脚本内部错误或自检失败。

运行时约定：

- **读取失败不当成通过**：文件被其他进程（如 Godot 编辑器）占用而读不到时，单列一条警告并说明「这些文件本轮未被校验」；需要它直接失败就加 `--fail-on-warn`。
- **参数冲突显式拒绝**：`--baseline` / `--write-baseline` / `--init-spec` 不能与 `--scan-root` 同用，会直接返回退出码 2，不会静默忽略。
- **输出顺序稳定**：结论里的文件按路径排序，同一工程多次运行输出一致，可直接用于改前改后对照。
- **超大文件照样查，但会告诉你**：单个 `.tscn` / `.tres` / `.gd` 超过 `largeFileScanMB`（默认 4 MB）时改用逐行流式扫描——**结果与整文件读取等效，内存占用与文件体积无关**，并在 `scanScope` 里说明；超过 `maxTextReadMB`（默认 256 MB）时跳过，并明确告警「本轮未读取、未校验」，需要它直接失败就加 `--fail-on-warn`。这两条都是规格可调的键。

### 接进流水线

1. **只依赖 Python 3**：脚本零第三方依赖，不需要安装 Godot，可以直接跑在任意构建机上。
2. **先自检再校验**：流水线第一步跑 `--selftest`，确认检查器自身没坏，再让它去判定工程。
3. **报告留档**：始终带 `--json`，报告含每条结论的 `hint` 字段，可直接作为整改清单分发。
4. **门禁强度自选**：宽松用默认，严格加 `--fail-on-warn`；历史欠债多的工程先用 `--only` 收敛到关键项，再逐步放开。
5. **可追溯性门禁**：规格文件打开 `requireFrozenDesign` 后，未冻结的设计会让流水线直接失败，把「阶段一确认」变成硬约束。
6. **先治噪音再上量**：不可修的外部问题写进规格 `ignore`（必须给理由、粒度要窄），历史欠债用 `--baseline` 只判新增；两者都要求把「已抑制 / 已修复」的条数打进报告，不允许静默放过。

## 七、硬约束（红线）

- **不臆造 Godot 版本与 API**：以用户已安装版本为准，读工程文件或直接问，不写凭记忆拼的类名与方法签名。
- **不混用大版本**：Godot 4 与 Godot 3 的 API 与工程文件格式不同，同一份交付里不得混写。
- **不手改引擎生成物**：`.godot/` 与导入缓存不手工编辑、不纳入版本管理。
- **不把未验证的代码标为完成**：没在编辑器跑过或脚本自检过的模块一律标「待验证」。
- **不跳过资源配对**：新增资源必须连同导入元数据一起产生或交由编辑器生成，只拷资源不拷元数据会丢导入设置。
- **不糊弄资源规格**：资源尺寸与命名必须按清单核对；读不到真实尺寸的格式要如实标注「本轮未校验」，不得当成已通过。
- **不生成侵权素材**；不模仿在世艺术家个人风格。
- **不改已确认设计**：已确认的数值红线与风格锚点，未经明确要求不得回退。
- **未冻结不开工**：设计冻结清单未置为 frozen，不得进入工程阶段；需求变更必须改清单并递增版本。
- **不静默抑制**：抑制规则必须写理由且粒度要窄；不得通过手工编辑基线绕过门禁。

## 八、自检清单

- [ ] 本阶段加载的 reference 是否与用户诉求匹配（不误加载）
- [ ] 该 reference 的「怎么做」步骤是否全部执行
- [ ] 「硬约束」是否逐条满足
- [ ] 该 reference 末尾的自检清单是否全部通过
- [ ] 数值/公式是否可复算并附极值验算
- [ ] 结论是否标注了适用的 Godot 大版本与平台
- [ ] 节点树、信号清单、场景清单是否落成表格而非口头描述
- [ ] 是否产出了可复核的落盘产物，而非只留在对话里
- [ ] 不确定项是否显式列出并向用户提问
- [ ] 是否已过脚本自检（`--selftest` 通过后再用它判定工程）
- [ ] 工程是否至少跑过一遍结构自检，结论是否附 JSON 报告
- [ ] 冻结清单是否存在且为 frozen，工程引用覆盖率是否与人工核对一致
- [ ] 资源规格是否已按清单核对，内存估算与预算的差距是否清楚
- [ ] 若有抑制规则：是否都写了理由、粒度是否够窄、是否定期用 `--no-ignore` 复核
- [ ] 若用了基线：是否只判新增、每轮修复后是否重跑更新、是否汇报了已修复条数

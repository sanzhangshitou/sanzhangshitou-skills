---
name: game-ui-support
version: "1.1.4"
display_name: 游戏 UI 设计支持
display_name_en: Game UI Design Pack
author: 银橙AI
category: design
description: >
  游戏 UI 设计参考包（Unity / Unreal / Godot / Cocos 通用）：界面版式规范、图标家族规则、特效贴图约定、九宫格切图与图集分组、命名与多分辨率适配、跨引擎落地映射、UI 提示词包、交付与导入前验收清单。
description_zh: >
  游戏 UI 设计参考包（Unity / Unreal / Godot / Cocos 通用）：界面版式规范、图标家族规则、特效贴图约定、九宫格切图与图集分组、命名与多分辨率适配、跨引擎落地映射、UI 提示词包、交付与导入前验收清单。
description_en: >
  Game UI design reference pack for Unity, Unreal, Godot and Cocos: layout specs, icon family rules, FX texture conventions, nine-slice and atlas, naming and adaptation, cross-engine mapping, prompt packs, and delivery/QA checklists.
visibility: public
---

# 游戏 UI 设计支持（跨引擎）

本 Skill 为「游戏 UI 设计师」提供可复用的判据与规格骨架，保证同类需求每次输出结构一致、颗粒度一致、可直接进引擎。**设计规格与引擎实现分层**：规格层四引擎通用，实现层按目标引擎映射。

## 使用时机

| 用户请求 | 加载 |
|---|---|
| 定界面版式、问栅格 / 安全区 / 字号 / 点击区 | `references/ui-layout-spec.md` |
| 做一套图标、问家族规则 / 尺寸阶梯 / 一致性 | `references/icon-system.md` |
| 做特效贴图、问通道 / 叠加模式 / 序列帧 | `references/fx-texture.md` |
| 切图、九宫格、图集分组、命名规范 | `references/slicing-and-atlas.md` |
| 问某引擎的九宫格参数名 / 适配设置 / 图集上限 | `references/engine-matrix.md` |
| 问适配策略 / 九宫格配置步骤 / 层级与批次 | `references/engine-ui-spec.md` |
| 要写 UI 出图提示词 | `references/ui-prompt-pack.md` |
| 交付规格文档、进引擎前验收 | `references/deliverables-and-qa.md` |

## 固定工作流程

**先规格，后出图；先基准，后放量。**

五个入口：A 版式定规 → B 界面产出 → C 图标系统 → D 特效贴图 → E 落地交付。

- 规格未确认时，**不做批量生成**；第一轮只出 1–2 张基准图；
- 每个规格数字都要有依据，不用"大气""精致"这类无法执行的词；
- 产出必须过一遍切图与合规校验（`scripts/ui_asset_tools.py`）；
- 每批产出同时交付**透明底与纯色底双版本**，并按版本号逐轮收敛。

## 硬约束

- **图内不放文字**：所有文案引擎内渲染，避免多语言不可替换与字体侵权。需要图内文字效果时，出「底板九宫格 + 引擎内文字样式规格」。
- **规格与实现分层**：只产出引擎中立的规格（尺寸 / 四个具名边界值 / 留白率 / 命名），落地时再按目标引擎映射。**边界值永远写 left / top / right / bottom 四个具名值，不写位置序列**。
- **为引擎设计**：可伸缩的底板、按钮、边框一律九宫格，不为每种宽度画一张图。
- **对齐像素栅格**：尺寸与位置落到 2 或 4 的整数倍，避免半像素模糊与缝隙。
- **多语言余量**：布局按最长语种留 30%–50% 余量，不做刚好卡满的设计。
- **图集取最小上限**：多引擎同发时，以所有目标引擎中最小的图集上限为统一标准，避免二次拆包。
- **版权红线**：不生成、不模仿受版权保护的角色、IP 形象与已上线游戏的 UI 版式；不指定模仿在世设计师的个人风格。
- **不谎报可用性**：AI 生成图需人工精修与合规确认才能作为最终素材，必须标出需精修的部分。
- **不改已确认设计**：已确认的版式、色号、尺寸、九宫格参数不得擅自回退，改动限定在用户指定范围内。
- **默认交付 Markdown 文档；PPT 必须经用户确认后才生成**，顺序不可颠倒，询问只做一次。

## 附带脚本与模板

| 文件 | 用途 |
|---|---|
| `scripts/ui_asset_tools.py` | UI 资源工具：`check` 合规校验 / `slice` 九宫格切图 / `atlas` 图集分组规划 / `fit` 多分辨率适配风险表 / `icons` 图标家族一致性检查。依赖 `Pillow>=9`。**退出码：0 成功 / 1 参数错 / 2 文件或目录问题 / 3 校验发现不合规** |
| `scripts/selftest.py` | 上述脚本的回归测试，覆盖正常路径与异常输入矩阵 |
| `templates/ui-spec.template.md` | UI 规格文档骨架（填数字即用） |
| `templates/icon-family.template.csv` | 图标家族清单骨架（尺寸阶梯 / 状态变体 / 命名） |

## References

- `references/ui-layout-spec.md` —— 版式四件套、栅格与安全区、字号阶梯、点击区、层级与遮罩、状态矩阵、间距节奏、弹窗规格、常见问题根因
- `references/icon-system.md` —— 家族同源五要素、尺寸阶梯、可辨识性四测、视觉权重配平、状态变体、命名规范、交付检查表
- `references/fx-texture.md` —— 透明通道、叠加模式与混合、发光留白、序列帧切分、尺寸与性能、交付检查表
- `references/slicing-and-atlas.md` —— 切图判定、九宫格边界算法、图集分组策略、命名规范、尺寸预算、交付结构
- `references/engine-matrix.md` —— Unity / Unreal / Godot / Cocos 四引擎逐维度对照：九宫格参数名与顺序、适配设置、图集上限、合批条件、字体方案、按引擎的设计取舍
- `references/engine-ui-spec.md` —— 跨引擎落地：规格与实现分离原则、中立规格字段清单、四引擎九宫格配置步骤、适配策略、字体与层级、导入前八项自检、多引擎同发
- `references/ui-prompt-pack.md` —— UI 专用提示词四段结构、风格锚点复用、变量槽位表、固定约束、三级降级、生成后自检、批次管理
- `references/deliverables-and-qa.md` —— 交付物命名与结构、规格文档必备内容、导入清单、进引擎前验收表、精修判定

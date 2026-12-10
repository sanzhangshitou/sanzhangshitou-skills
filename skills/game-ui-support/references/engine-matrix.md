# 引擎对照速查

横向对比四款主流引擎的 UI 实现差异，用于把**同一套设计规格**映射到目标引擎。纵向的落地步骤见 `references/engine-ui-spec.md`。

## 一、基础对应

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| UI 系统 | UGUI | UMG / Slate | Control 节点 | 2D UI |
| 布局组件 | RectTransform | Canvas Panel Slot | Control (Anchors) | Node + Widget |
| 文字组件 | TextMeshPro | Text Block | Label | Label / RichText |
| 九宫格组件 | Image | Image / Border | NinePatchRect | Sprite |
| 面板容器 | Panel | Canvas Panel | PanelContainer | Layout / Node |

## 二、九宫格参数（跨引擎第一大坑）

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| 类型开关 | Image Type = Sliced | Brush Draw As = Image | 节点即为九宫格 | Type = SLICED |
| 参数名 | Sprite Border | Brush Margin | patch_margin_left 等 | insetLeft 等 |
| 参数顺序 | 左 下 右 上 | 左 上 右 下 | 左 上 右 下 | 左 右 上 下 |
| 字段形态 | 四个数值一行 | 四个数值一组 | 四个独立属性 | 四个独立属性 |
| 单位 | 源图像素 | 源图像素 | 源图像素 | 源图像素 |
| 设置位置 | Sprite 资源 Inspector | Brush 资源或控件内联 | 节点属性 | 图片资源的 SpriteFrame |

**参数顺序是跨引擎最常见的错误来源**：Unity 的 Border 顺序是「左 下 右 上」，Godot 与 Unreal 是「左 上 右 下」，Cocos 是「左 右 上 下」。给 Unity 交规格时必须**单独标注顺序**，否则上下会接反。

**引擎中立做法**：规格表里永远写**四个具名数值**（left / top / right / bottom），不写位置序列。交给谁再按谁的顺序排。

## 三、屏幕适配

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| 设置位置 | Canvas 的 Canvas Scaler | Project Settings 的 DPI Scaling | Project Settings 的 Display / Stretch | Canvas 组件的适配项 |
| 主参数 | Scale With Screen Size | DPI Scale Rule | Content Scale Mode | fitWidth / fitHeight |
| 参考分辨率 | Reference Resolution | Design Screen Size | 由 viewport 与 stretch 决定 | Design Resolution |
| 匹配方式 | Match 连续值 0–1 | 缩放曲线 | Content Scale Aspect 四档 | 二选一离散 |
| 安全区获取 | Screen.safeArea | SafeZone 控件 | DisplayServer 接口 | 系统接口 |

**连续与离散的差别要问清**：Unity 的 `Match` 是 0–1 连续值（0.5 即宽高各让一半），Godot 与 Cocos 是离散档位。设计侧给可伸缩区方案前，必须先确认目标引擎用哪一种 —— 连续值下「刚好卡满」的布局比离散值更危险，因为任何比例都会轻微拉伸。

## 四、图集与纹理

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| 图集方案 | Sprite Atlas | Texture Atlas / Sprite | AtlasTexture | AutoAtlas |
| 尺寸上限 | 2048（移动端） | 受最大纹理尺寸限制 | 2048（默认） | 2048 |
| 尺寸约束 | 2 的幂（推荐） | 2 的幂 | 2 的幂 | 2 的幂 |
| Alpha 处理 | Alpha Is Transparency | 材质混合模式 | 贴图导入设置 | 图集压缩设置 |
| 打包时机 | 构建时 | 打包时 | 导入时 | 构建时 |

**结论**：图集尺寸上限与「2 的幂」约束在四引擎一致，所以设计侧的图集分组方案**可以跨引擎复用**。这是少数完全共通的部分。

## 五、渲染与批次

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| 合批条件 | 同图集 + 同材质 + 层级连续 | 同材质 + 同 Draw As | 同 CanvasItem 材质 + 同纹理 | 同图集 + 同材质 + 顺序连续 |
| UI 相机 | Render Mode 设为 Screen Space | 由 UMG 与 Viewport 管理 | CanvasLayer | 独立 UI Camera |
| 层级控制 | Canvas 的 Sorting Order | ZOrder | CanvasLayer 的 layer | 节点层级与相机顺序 |
| 常见踩点 | 混用图集打断合批 | 控件层级与 ZOrder 冲突 | 材质不同即断批 | 交错节点打断合批 |

**共通规律**：四引擎的合批都要求「同图集 + 连续渲染」。所以设计侧能提供的最大帮助是**按界面分组的资源清单** —— 让程序能一次性建图集、按界面顺序排节点。

## 六、字体

| 维度 | Unity | Unreal (UMG) | Godot 4 | Cocos Creator 3.x |
|---|---|---|---|---|
| 系统字体 | 支持 | 支持 | 支持 | 支持 |
| 位图字体 | 需插件或自建 | 需自建 | BitmapFont | BMFont |
| SDF 字体 | TextMeshPro | 默认 SDF | MSDF 支持 | 需自定义材质 |
| 多语言方案 | TMP 字体资源集 | 字体资源回退链 | 字体回退 | 分语言字体 |

**规律**：SDF 能力越强的引擎，越不该把文字画进图里；SDF 能力越弱的引擎（需要自定义材质），越应该用位图字体固定数字与短语。

## 七、按引擎选择的设计取舍

| 目标引擎 | 设计侧的额外注意 |
|---|---|
| Unity | 规格表标注 Border 的四值顺序（左下右上）；确认 Match 连续值的具体取值 |
| Unreal (UMG) | 确认是 Image 还是 Border 控件；确认 DPI 曲线是否已定制 |
| Godot 4 | 九宫格用独立节点，无法在同节点上切换类型，设计时就要判定哪些是九宫格 |
| Cocos Creator 3.x | 九宫格参数写在图片资源上而非节点上，一个 SpriteFrame 只能有一套 Border |

**最后一条特别重要**：Cocos 的 Border 绑定在 SpriteFrame（图片资源）上，意味着**同一张图在 Cocos 里只能有一套九宫格参数**。如果设计上同一个底板需要两种不同的边界（比如按钮态与面板态），必须输出两张图，不能靠节点配置区分。这是跨引擎设计时最容易返工的一条。

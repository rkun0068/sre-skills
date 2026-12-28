# Spec 字段说明

spec 是一个 JSON 对象。出现未知字段时脚本会报错，因此拼写错误不会被忽略。文字中的换行写成 `\n`。

## 通用字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `title` | 是 | 图的标题 |
| `alt` | 是 | 替代文字，写入 SVG 的 `desc` |
| `subtitle` | 否 | 场景、范围或假设 |
| `layout` | 否 | `grid`（默认）或 `sequence` |
| `notes` | 否 | 字符串列表，显示在图的底部 |
| `gap` | 否 | 相邻节点的最小水平间距，20 到 400，默认 40 |

`color` 的取值：`blue`、`green`、`orange`、`purple`、`red`、`gray`（默认）。`style` 的取值：`solid`（默认）、`dashed`。

## grid 布局

顶层字段：`rows`（必填）、`nodes`（必填）、`edges`、`edge_style`（`straight` 为默认值，或 `elbow`）。

**`rows[]`**：从上到下排列。

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 唯一标识 |
| `label`、`sub` | 否 | 行名和说明，显示在每一行的开头 |
| `band` | 否 | `true` 时画出底色 |
| `color` | 否 | 底色和行名的颜色 |

**`nodes[]`**

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 唯一标识 |
| `row` | 是 | 所在行的 `id` |
| `col` | 是 | 列位置，0 到 100，可以是小数。放在两列中间时用 `0.5` |
| `text` | 是 | 名称 |
| `sub` | 否 | 取值或作用，字号较小 |
| `shape` | 否 | `rect`（默认）、`diamond`、`ellipse`、`text`（无边框） |
| `color`、`style` | 否 | 见通用字段 |

列宽由脚本计算：全图使用同一个列距，使每一行的相邻节点都不重叠。同一行的两个节点列差越小，列距就越大，所以不要使用过小的间隔。同一行内的列差小于 0.25 时，脚本会报错。

**`edges[]`**

| 字段 | 必填 | 说明 |
|---|---|---|
| `from`、`to` | 是 | 节点 `id` |
| `label` | 否 | 关系、条件或事件 |
| `color`、`style` | 否 | 见通用字段 |
| `from_side`、`to_side` | 否 | `top`、`bottom`、`left`、`right`。默认根据相对位置选择 |

两端为同一侧时，箭头从外侧绕行，适合回环和跨行的边。两端为相邻侧时，箭头拐一个直角。

## sequence 布局

顶层字段：`actors`（必填）、`messages`（必填）。

- **`actors[]`**：`id`、`text` 必填；`sub`、`color` 可选。
- **`messages[]`**，按时间顺序排列，有两种形式：
  - 消息：`from`、`to`、`text` 必填；`color`、`style` 可选。`from` 和 `to` 相同时表示内部动作。
  - 注释：`note`、`over`（参与者 `id` 的列表）必填；`color` 可选。注释框会覆盖最外侧两个参与者之间的整个区间。

在 Excalidraw 中，时序图的箭头和生命线不会跟随参与者移动。要调整参与者的顺序或间距，请修改 spec 后重新生成。grid 布局的箭头会跟随节点移动。

## 命令选项

| 选项 | 作用 |
|---|---|
| `-o PREFIX` | 输出路径，不含扩展名。默认与 spec 同名 |
| `--png` | 额外生成 PNG，需要本机有 `rsvg-convert` 或 Chrome/Chromium |
| `--check` | 只检查，不写文件 |
| `--force` | 覆盖手工编辑过的 `.excalidraw` |
| `--format json` | 以 JSON 输出文件列表和检查结果 |

## 检查规则与处理方法

| 规则 | 级别 | 处理 |
|---|---|---|
| `edge-through-node` | error | 移动列，或把两端设为同一侧来绕行 |
| `edge-overlap` | error | 调整列，或修改 `from_side`、`to_side`，使两条线分开 |
| `edge-direction` | error | 修改 `from_side`、`to_side`，使方向与目标一致 |
| `edge-over-label` | error | 不要用 `left` 绕行，改用 `right` |
| `label-over-node`、`label-overlap` | error | 缩短标签、增大 `gap`，或让其中一条边从其他侧进出 |
| `edge-over-edge-label`、`edge-crossings` | warn | 调整列的顺序 |
| `orphan-node` | warn | 连接节点，或把内容移到 `notes` |
| `too-many-nodes`、`too-many-messages` | warn | 拆成总览图和细节图 |
| `too-many-colors` | warn | 只给需要跟踪的对象上色 |
| `long-line` | warn | 用 `\n` 换行，或精简文字 |
| `aspect-ratio` | warn | 减少并列的例子，或拆图 |
| `png-export` | warn | 在浏览器中打开 SVG 查看。提示 stale 时，不要用旧的 PNG 做检查 |

文字宽度是估算值。Excalidraw 中的字体与预览可能略有差异，所以交付前要看一遍图。

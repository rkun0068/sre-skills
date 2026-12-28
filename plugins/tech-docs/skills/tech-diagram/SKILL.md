---
name: tech-diagram
description: >-
  Turns technical knowledge into one explanatory diagram: extracts the question, layers, decisions, and concrete values, picks a layout, builds an editable Excalidraw scene and SVG. TRIGGER when: the user asks to 画图/可视化/图解 a mechanism, flow, or protocol, or wants an Excalidraw diagram. DO NOT TRIGGER when: another format such as Mermaid is requested, plotting numeric data, or designing UI.
---

# 把知识画成图

> 先读 [`../tech-doc-style/SKILL.md`](../tech-doc-style/SKILL.md)：图中的文字、标题、alt text 和配套说明都以它为准。

好的技术图不是把文字装进方框，而是**让读者沿着具体的例子走一遍机制**。难点在画图之前：先想清楚图要回答什么问题，再决定画什么。坐标、间距和配色交给脚本处理。

## 流程

```
- [ ] 1. 用一句话写出这张图要回答的问题
- [ ] 2. 从可靠来源提取事实，填知识表
- [ ] 3. 选择图型
- [ ] 4. 写 spec（JSON）
- [ ] 5. 生成，并处理布局问题
- [ ] 6. 查看渲染结果，逐项自检
- [ ] 7. 交付
```

### 1. 确定问题

写出一句话："看完这张图，READER 能回答 QUESTION。"例如："看完这张图，值班工程师能说出一个包最终由哪个 CPU 处理。"

- 一张图只回答一个问题。有两个问题时，画两张图。
- 从上下文能推断出读者和问题时，直接写出假设并继续。只有不同的答案会得到完全不同的图时，才向用户提问。
- 一句话或一张小表就能讲清楚的内容，不需要画图。直接告诉用户，并给出那句话或那张表。

### 2. 提取知识

先填这张表，再考虑画法：

| 要素 | 要回答的问题 | 例子（RSS 与 RPS） |
|---|---|---|
| 主线 | 什么东西在流动或变化？ | 一个网络包 |
| 层次 | 它依次经过谁的地盘？ | 网卡 → 驱动 → 内核 → 协议栈 |
| 决策点 | 在哪里被选择、转换或拒绝？依据是什么？ | RSS 选队列；RPS 选 CPU |
| 具体取值 | 用哪组真实或示例的值走完全程？ | 流 A、桶 0、队列 0、CPU 4 |
| 对照 | 哪个并列的例子能暴露机制的边界？ | A 和 B 同队列却不同 CPU；D 没有开启 RPS |
| 结论 | 读者最容易误解什么？ | 共用队列不等于共用 CPU |

规则：

- 事实来自代码、官方文档、实际输出，或者用户给出的材料。**不要编造**组件、连线或默认值。
- 无法确认的内容不画成事实。先查证；仍然无法确认时，用虚线并标注"待确认"，并在回复里列出。
- 为了讲解而选的值，在副标题或注释里标明是"示例"。
- 图中不出现真实的密钥、内部主机名或用户数据。

### 3. 选择图型

| 知识的形状 | 图型 | 起点 |
|---|---|---|
| 同一个对象逐层被映射或处理 | 分层泳道 | [assets/layered-flow.json](assets/layered-flow.json) |
| 根据条件走不同的路 | 决策流程 | [assets/decision-flow.json](assets/decision-flow.json) |
| 多个参与者按时间交互 | 时序图 | [assets/sequence.json](assets/sequence.json) |
| 状态转换、方案对比、组成结构、前后变化 | 分层泳道的变体 | [references/patterns.md](references/patterns.md) |

拿不准时读 [references/patterns.md](references/patterns.md)。它说明每种图型怎么映射行、列和颜色，以及常见的错误画法。

### 4. 写 spec

复制最接近的示例再改。字段说明见 [references/spec.md](references/spec.md)。

- **行是层次或阶段，列是并列的例子**（grid 布局）。同一个例子在各行中尽量保持同一列，读者顺着一列往下看就能走完全程。
- **颜色表示身份或归属**，不用来装饰。同一个对象从头到尾用同一种颜色。除灰色外不超过 4 种。颜色不能是唯一的线索，名称也要写出来。
- **节点写"名称 + 具体值"**：`text` 写名称，`sub` 写取值或作用。每行不超过约 12 个汉字或 26 个拉丁字符。
- **箭头表示一种关系**。关系不明显时加 `label`，用动词或条件。虚线表示未启用、可选或异步，时序图中也用于响应；在图里说明含义。
- **标题写主题或结论**，副标题写场景和假设，`notes` 写最容易误解的一两点。
- `alt` 用文字讲清图中的主要路径，让看不到图的读者得到同样的结论。
- 节点超过 25 个时，拆成一张总览图和若干细节图。

### 5. 生成

`SKILL_DIR` 指当前 SKILL.md 所在的目录。运行时换成绝对路径，因为当前目录是用户的工作目录。

```bash
python3 SKILL_DIR/scripts/build_diagram.py DIAGRAM.json --png
```

脚本在 spec 旁边写入 `.excalidraw`、`.svg` 和 `.png`，并报告布局问题：

- 退出码 1：有 error，例如箭头穿过节点、标签重叠。必须修改 spec 后重新生成。
- 退出码 2：spec 无效、拒绝覆盖或读写失败。按错误信息处理后重新运行；`.excalidraw` 和 `.svg` 不会被替换。
- warn：逐条判断。保留时说明理由。

如果提示 `.excalidraw` 在脚本之外被修改过，说明有人手工编辑过这个文件。换一个 `-o` 输出路径。只有用户同意丢弃手工修改时，才使用 `--force`。

### 6. 看图自检

**必须打开渲染后的图来看**，lint 通过不代表图讲清楚了。没有生成 PNG 时，在浏览器中打开 SVG；完全无法查看图像时，在回复中说明没有做过视觉检查。

- [ ] 遮住正文，只看图，能回答第 1 步的问题
- [ ] 任选一个例子，从起点能一路跟到终点，每一步的值前后一致
- [ ] 图中每个节点和每条箭头都能在知识表里找到来源
- [ ] 去掉任何一个节点都会丢失信息；丢不了信息的节点已经删掉
- [ ] 文字没有溢出、重叠或小到看不清
- [ ] 灰度下仍然能区分不同的对象
- [ ] `alt` 和图的内容一致

发现问题时改 spec 并重新生成，不要手工修改输出文件。

### 7. 交付

回复中包含：

- 生成的文件：`.json`（源文件）、`.excalidraw`（可编辑）、`.svg`（用于嵌入文档），以及 `.png`（如果已生成）；
- 图回答的问题、示例取值、事实来源和未确认的内容；
- 使用方法：在 [Excalidraw](https://excalidraw.com) 的菜单中选择 **打开**，或者把 `.excalidraw` 文件拖入画布。

在 Markdown 中嵌入 SVG 时，把 spec 中 `alt` 的内容写进图片语法的方括号。

默认只写本地文件。Excalidraw 的协作房间链接带有编辑权限，用户没有明确要求时，不要修改房间里的内容，也不要把房间链接写进文件。

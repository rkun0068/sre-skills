---
name: kernel-bpftrace-analysis
description: >-
  用 bpftrace 验证 Linux 内核事件和系统调用延迟假设。TRIGGER when: 用户要求 eBPF/bpftrace，或常规指标已定位但缺事件证据。DO NOT TRIGGER when: sar/atop 已足够，或需要故障注入、修改内核行为。
---

# Bpftrace 事件与延迟分析

> 先读 [`../kernel-triage/SKILL.md`](../kernel-triage/SKILL.md)：连接、权限、确认门、停止采集和报告格式统一以它为准。用户只提供离线输出时直接分析，不额外连接生产机。

## 工作流程

1. 先写一个可证伪的问题，例如“目标进程的 read 调用是否在该窗口明显变慢”，并定义指标、单位和采集对象。未缩小问题时先转 `kernel-perf-analysis`。
2. 检查 `timeout 5s bpftrace --version`、`timeout 10s bpftrace --info`；版本、内核能力、权限、BTF/符号和探针可用性分开记录。旧内核不支持某能力时不能直接推定所有 tracing 不可用。
3. 只列需要的探针，例如 `timeout 10s bpftrace -lv 'tracepoint:syscalls:sys_enter_read'`，再检查退出探针。先核实字段，优先稳定 tracepoint，避免猜内核函数签名。
4. 从 [有限追踪示例](references/commands.md) 准备脚本、目标过滤、map 键、聚合方式、最长时间和停止方式；依据公共协议确认后才附加探针。
5. 检查丢事件、map 容量、缺失配对和窗口覆盖，报告分布或计数及其边界。退出后核实本次 tracer 已清理，不删除其他会话的 BPF 对象。

## 设计约束

- 限定事件集合、持续时间和 map 基数；优先 `count()`、`sum()`、`hist()`，避免热路径逐事件 `printf`、字符串/栈作为无界键或宽泛 kprobe 通配符。
- 过滤后的输出少不等于开销低：探针可能仍在全机事件上运行。采集方案需说明事件频率和业务退化时的提前停止条件。
- 0.27 的 `-p` 对多类探针提供 PID 过滤；旧版本语义不同。为可审查性仍在有进程上下文的探针上写明确 PID predicate。异步 IO、调度等事件不能盲用当前 `pid` 当作责任进程，应按事件字段关联。
- 不使用 `--unsafe`、`system()`、信号发送、返回值覆盖或探针注入行为；不因权限/探针缺失自动关闭 lockdown、安装组件或挂载 tracefs。
- CLI 参考是 0.27，不代表目标已安装该版。先查目标版本对应手册，无法验证语法时只交付待验证方案，不声称已运行。

## 来源

- [bpftrace 0.27 CLI](https://bpftrace.org/docs/release_027/cli)
- [bpftrace 0.27 语言](https://bpftrace.org/docs/release_027/language)

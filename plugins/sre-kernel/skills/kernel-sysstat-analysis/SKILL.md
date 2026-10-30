---
name: kernel-sysstat-analysis
description: >-
  用 sysstat 的 sar、iostat、mpstat、pidstat 分析 Linux 资源瓶颈。TRIGGER when: 用户要求 sar 历史分析或 CPU、磁盘、内存、网络指标解读。DO NOT TRIGGER when: 需要系统调用追踪或内核崩溃分析。
---

# Sysstat 资源瓶颈分析

> 先读 [`../kernel-triage/SKILL.md`](../kernel-triage/SKILL.md)：连接、权限、确认门、停止采集和报告格式统一以它为准。用户只提供离线输出时直接分析，不额外连接生产机。

## 工作流程

1. 确认异常窗口、时区、CPU 数、目标设备/网卡/PID，记录 `timeout 5s sar -V`。用户写 systat 且引用 sar 时按 sysstat 理解；BSD systat 是另一工具。
2. 历史问题读已有 sar 文件；当前问题选 [采样与判读](references/commands.md) 中的一组有限采样。先系统、后设备/进程，避免在超大主机直接枚举全部线程。
3. 同时检查使用率、排队和错误，用业务延迟佐证。不同命令采样不同时不能直接作因果对照；需要对照时保留各自时间戳和重叠区间。
4. 系统瓶颈明确后，用 pidstat 定位当前进程，或 `kernel-atop-analysis` 查已有历史进程记录。sar 不记录每个历史 PID，不能凭系统曲线恢复责任进程。
5. 报告窗口、间隔、单位、设备层次、缺失项，并给出下一步能验证假设的最小观测。

## 常见误判

- `iostat` 首份报告通常是开机以来平均；支持时用 `-y` 排除。不要把这条规则误套到所有 sysstat 命令。
- `%util` 高表示设备有请求处理的时间占比，不能独自证明 NVMe/RAID 已达吞吐上限；`await` 包含排队和服务时间，也不是业务请求延迟。
- `%iowait` 是 CPU 记账指标，不是某个进程等待时间或磁盘健康诊断。虚机还需区分 `%steal`。
- `%CPU` 的多核归一化取决于工具及选项；pidstat 的 `-I` 会改变口径。系统 CPU 空闲不排除单核忙或 cgroup 限流。
- `majflt/s` 不等于 swap-in；文件映射也会触发主缺页。空闲内存小不等于压力，需看可用量、回收、PSI 和限额。
- 网卡错误、丢包和 TCP 重传是不同层证据；重传不能单独证明本机物理链路损坏。

## 来源

- [sar](https://man7.org/linux/man-pages/man1/sar.1.html)
- [iostat](https://man7.org/linux/man-pages/man1/iostat.1.html)
- [pidstat](https://man7.org/linux/man-pages/man1/pidstat.1.html)

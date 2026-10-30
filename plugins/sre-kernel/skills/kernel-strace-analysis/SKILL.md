---
name: kernel-strace-analysis
description: >-
  用 strace 定位 Linux 进程的系统调用错误和等待。TRIGGER when: 用户要求 strace，或已缩小到进程的 IO、网络、文件访问或 futex 问题。DO NOT TRIGGER when: 仅需系统资源概览、历史回放或 CPU 火焰图。
---

# Strace 系统调用分析

> 先读 [`../kernel-triage/SKILL.md`](../kernel-triage/SKILL.md)：连接、权限、确认门、停止采集和报告格式统一以它为准。用户只提供离线输出时直接分析，不额外连接生产机。

## 工作流程

1. 明确目标 PID/TID、进程身份和问题：错误返回、调用频率，还是等待耗时。先看低开销的进程状态、pidstat、已有日志；D 状态堆积同时转 `kernel-hang-analysis`。
2. 检查 `timeout 5s strace -V`，核实 UID、PID 命名空间和附加权限。权限拒绝时记录限制，不修改 Yama、SELinux 或容器能力来绕过。
3. 按 [追踪模板](references/commands.md) 准备具体命令、系统调用集合、最长时间、线程范围、输出去向和停止方式，遵循公共协议的追踪确认门。
4. 优先短时汇总，必要时再采集有限明细。只附加已核实的进程，不以运行业务命令来“复现”未知副作用。
5. 按时间、TID、调用及返回值归纳；输出可验证的下一步，例如对照服务端响应、文件权限或锁持有者。结束后核实 tracer 已退出、目标仍正常运行。

## 解读边界

- `-c` 默认汇总系统 CPU 时间；`-c -w`（版本支持时）汇总调用墙钟耗时。`-T` 是单次调用进入到返回的时间，包含等待及追踪扰动，不是纯内核计算耗时。
- 并行线程的耗时可以重叠，不能直接相加当作请求延迟。`unfinished` / `resumed` 按 TID 配对。
- futex 等待、epoll/poll 等待经常是正常空闲；不能单独认定死锁或网络故障。EAGAIN、EINTR、ENOENT 也可能是正常控制流。
- 仅附加一个线程可能漏掉工作线程；`-f -p PID` 扩展到线程并跟随新子进程，会扩大影响。范围变化要体现在采集方案中。
- strace 不解释纯用户态 CPU 热点；没有系统调用输出也不等于进程没有工作。

## 来源

- [strace 官方手册（man7）](https://man7.org/linux/man-pages/man1/strace.1.html)

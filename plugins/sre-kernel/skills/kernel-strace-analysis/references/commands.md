# strace 追踪模板

以下命令是经公共协议确认后的执行模板，1234 替换为核实的 PID。默认 stderr 经连接返回分析端，不使用远端 `-o` 文件。

```bash
# 一个进程的调用计数、错误及系统 CPU 时间；先看本机支持的调用名
# 若需墙钟时间且版本支持，增加 -w
timeout --signal=INT --kill-after=3s 10s strace -c -p 1234 -e trace=read,write,poll,ppoll,epoll_wait,futex
# 缩小到等待类明细；-ttt 便于跨日志对时，-T 显示持续时间
timeout --signal=INT --kill-after=3s 10s strace -ttt -T -p 1234 -e trace=futex,poll,ppoll,epoll_wait
```

按目标替换调用集合，不要默认 `trace=all`：文件路径问题可用 `openat,newfstatat,access`；网络建立问题可用 `connect,getsockopt`。确认架构、libc 和版本支持；例如未覆盖 io_uring 或其他 IO 调用时，不能将空结果解释为没有 IO。

只在需要线程/子进程且已覆盖授权范围时加入 `-f`；不要默认 `-ff`、堆栈采集或原始缓冲区导出。`-s` 只是字符串长度限制，不是脱敏；文件名和网络地址仍可能完整输出。输出中可能有凭据、请求内容、路径，优先汇总并在分析端脱敏。

## 停止与限制

- ptrace 会在系统调用边界暂停目标；即使过滤输出，也不能假定开销很小。高 syscall 速率服务先缩到单进程、短窗口，在业务延迟恶化时提前停止 tracer。
- timeout 向 tracer 发 SIGINT，让其脱离目标；兜底只针对本次采集进程，不向业务 PID 发信号。超时返回 124 可以是预定停止，137 或缺少汇总需要核查清理状态。不要在这个模板后追加启动业务命令。
- 不把 `--seccomp-bpf` 当作附加现有 PID 的通用低开销补救。
- 不使用 `--inject`、`--fault`、修改返回值或信号注入；这些是行为修改，不属于观察性排障。

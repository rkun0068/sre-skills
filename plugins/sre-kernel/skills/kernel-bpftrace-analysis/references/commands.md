# 有限 bpftrace 追踪

以下例子只回答目标进程 read 系统调用的墙钟耗时分布，单位微秒；不是块设备延迟，也不覆盖 io_uring、mmap 缺页和所有读取路径。1234 是待替换 PID。先确认主机 PID 命名空间、两个 tracepoint 的存在及目标身份。

经确认后，直接以内联程序运行，避免把脚本写入生产磁盘：

```bash
timeout --signal=INT --kill-after=3s 20s bpftrace -e '
tracepoint:syscalls:sys_enter_read
/pid == 1234/
{
  @start[tid] = nsecs;
}
tracepoint:syscalls:sys_exit_read
/pid == 1234 && @start[tid]/
{
  @read_us = hist((nsecs - @start[tid]) / 1000);
  delete(@start[tid]);
}
interval:s:10
{
  exit();
}
END
{
  clear(@start);
}'
```

- 按 TID 配对避免线程互相覆盖；返回后删除临时键。END 清掉未完成配对，保留聚合分布由工具退出时打印。
- 10 秒为附加后的采集窗口；20 秒外层上限还覆盖编译/附加，慢主机可能提前超时。报告实际窗口；没有直方图可能是没有完整调用、权限/编译失败或提前停止，不能直接称为零延迟。
- 窗口开始前进入或结束后返回的调用不会进入完整分布，长等待有截断偏差；失败的 read 也在分布内。需要区分成功/失败时先核对退出字段，再用低基数分类，不能悄悄将其当作成功请求分布。
- 临时键上界受目标线程数影响；线程很多时先缩到已确认 TID 或其他更小范围。不要用路径、请求 ID、原始指针等无界维度扩展 map。
- SIGINT 应使 tracer 退出、解除探针；强制停止可能丢失聚合输出，需报告。只清理本次 tracer，不对目标业务进程发信号。

## 选择下一步

| 问题 | 优先观测 | 解释边界 |
|---|---|---|
| 某 syscall 等待时间 | 成对 enter/exit、TID 和直方图 | 墙钟含阻塞/调度，不能证明磁盘慢 |
| 块设备延迟 | 核实 block 事件字段和请求配对生命周期 | merge、requeue、异步完成及设备层次会影响关联 |
| 调度延迟 | wakeup 到 switch-in，使用事件中目标 TID | 当前 pid 可能属于唤醒者；需处理迁核和重复唤醒 |
| 内核函数耗时 | 精确函数签名与 entry/return 配对 | 内联、递归、漏返回、版本变动；不猜测函数 ABI |

后面三类不套用 syscall 模板；按已发现的事件格式设计最小程序，再确认。语法检查、探针枚举和成功附加都不等于已证明业务根因。

# sysstat 采样与判读

以下为目标 Linux 主机命令；每条单独选择执行，不把整页作为采集脚本运行。`LC_ALL=C` 固定字段语言，仍需记录主机时区。PID 1234、日期、设备名均应替换成已核实目标。

```bash
# CPU：区分单核、用户态、内核态、steal
LC_ALL=C timeout 10s mpstat -P ALL 1 5
# IO：跳过开机以来均值；旧版本不支持 -y 时去掉并丢弃首份报告
LC_ALL=C timeout 10s iostat -xz -y 1 5
# 已确认 PID 的 CPU、内存、IO、上下文切换
LC_ALL=C timeout 10s pidstat -u -r -d -w -p 1234 1 5
# 内存/分页，按问题选一项
LC_ALL=C timeout 10s sar -r 1 5
LC_ALL=C timeout 10s sar -B 1 5
LC_ALL=C timeout 10s sar -W 1 5
# 网络接口 / 错误 / TCP
LC_ALL=C timeout 10s sar -n DEV,EDEV,TCP,ETCP 1 5
```

线程定位才加 `pidstat -t`。无权限、进程退出、工具缺失或选项不支持时明确记录，不输出伪造的零值；不要自动安装 sysstat 或启用采集定时器。

## 历史窗口

RHEL 系常见 `/var/log/sa/`，Ubuntu 常见 `/var/log/sysstat/`；实际路径依配置。先用带超时的目录列表核实，再读取明确文件。saDD 可能来自另一个月份，必须检查输出头日期。下面选择一个资源视图，CPU 的 `-u` 可替换为 `-d`、`-r`、`-B` 或 `-n DEV`：

```bash
LC_ALL=C timeout 20s sar -u -f /var/log/sa/sa20261030 -s 10:00:00 -e 10:10:00
```

`sar -t` 使用数据文件创建者的原始本地时间；不用它时核实显示时区，尤其跨主机分析。跨日分文件处理，保留重启标记。没有记录对应 activity、采集间隔长于尖峰或文件缺失都属于证据缺口。不要使用 `-o` 写生产文件。

| 资源 | 联合观察 |
|---|---|
| CPU | 各核 `%usr/%sys/%steal`、运行队列、限流计数、业务吞吐 |
| IO | `r/s,w/s`、吞吐、`await`、`aqu-sz`（旧版 `avgqu-sz`）、`%util`；核对单位与设备层次 |
| 内存 | 可用量、回收、主缺页、swap-in/out、PSI；不只看使用百分比 |
| 网络 | 吞吐、链路容量、错误/丢包增量、TCP 重传与业务失败窗口 |

LVM、分区和物理盘可能重复计数，不能跨层相加。`pidstat -d` 也不能直接证明进程在某个挂载点发起 IO；需要文件/设备关联证据。

# BUG: sleeping function called from invalid context in kvm_xen_set_evtchn_fast (2)

| 项 | 值 |
|---|---|
| syzbot | https://syzkaller.appspot.com/bug?extid=e42793f1299e53beb2ee |
| 子系统 | kvm（`arch/x86/kvm/xen.c`） |
| 首次报告 | 2026-08-11，C 复现程序，只在 PREEMPT_RT 配置上出现 |
| 引入提交 | 77c9b9dea4fb "KVM: x86/xen: Use fast path for Xen timer delivery"（syzbot AI 二分，本地仓库是浅克隆，未能核对） |
| 上游讨论 | 无 [PATCH]；syzbot 的两版 AI 补丁停在 moderation 阶段，没有发出 |
| 状态 | 本地已复现，自己的补丁验证通过，待发送 |

## 根因

这不是竞态，而是锁类型和执行上下文不匹配：

1. Xen vCPU 定时器是 hard hrtimer（`HRTIMER_MODE_ABS_HARD`），回调函数 `xen_timer_callback()` 在 RT 内核上也运行在硬中断里。
2. 回调函数调用 `kvm_xen_set_evtchn_fast()`，后者执行 `read_lock_irqsave(&gpc->lock)`。
3. `gpc->lock` 是 `rwlock_t`，在 PREEMPT_RT 上是会睡眠的锁，在硬中断里拿就会报 `sleeping function called from invalid context`，lockdep 也会报 `Invalid wait context`。

复现程序只需要打开 `/dev/kvm`，创建虚拟机和 vCPU，再用 `KVM_XEN_VCPU_SET_ATTR`（type=TIMER）设置定时器。定时器一到期就会触发。

## 修复

最小修复，只改一行：

```c
rc = IS_ENABLED(CONFIG_PREEMPT_RT) ? -EWOULDBLOCK :
     kvm_xen_set_evtchn_fast(&e, vcpu->kvm);
```

在 RT 内核上，把快速路径的结果直接当作 `-EWOULDBLOCK`，复用原有的慢速分支：`timer_pending++` 并唤醒 vCPU，由 vCPU 在进程上下文里调用 `kvm_xen_inject_timer_irqs()` 投递事件。整个修复没有新增逻辑。`IS_ENABLED()` 是编译期常量，所以非 RT 内核编译出来的代码完全不变。

最早的版本是用 `if (!IS_ENABLED(CONFIG_PREEMPT_RT)) { ... }` 把快速路径包起来，diff 是 +12/−4。它和最小版本行为相同，也测试通过，后来改成了现在的最小版本。

可以直接发送的版本（带提交说明）：[patches/0001-KVM-x86-xen-Don-t-use-the-fast-path-for-timer-delive.patch](patches/0001-KVM-x86-xen-Don-t-use-the-fast-path-for-timer-delive.patch)。

## 复现

测试目录 `$WORKDIR/bugs/kvmxen/`。

- **内核**：master 007722b8211f，使用 syzbot 的 RT 配置 `d16c0eae9c338e3c.config`。关掉了 MODVERSIONS、GENDWARFKSYMS 和 DEBUG_INFO_BTF。
  - 原版在 `build/xenorig`，补丁版在 `build/xenfix`（源码 worktree 是 `src/linux-xenfix`）。
- **嵌套虚拟化**：宿主机的 `kvm_intel nested=Y`。QEMU 必须用 `-cpu host,migratable=no,+invtsc`，否则 RT 内核会报 `kvm: RT requires X86_FEATURE_CONSTANT_TSC`，拒绝加载 KVM，虚拟机里也就没有 `/dev/kvm`。第一轮测试就是因为这个原因无效。

| 内核 | 结果 |
|---|---|
| 原版 | 4 台中有 3 台在复现程序启动后约 1 秒触发，崩溃栈为 `xen_timer_callback → kvm_xen_set_evtchn_fast → rt_read_lock`。vm3 跑了 15 分钟都没触发，原因未查 |
| 补丁（最初版本，`fixed/`） | 4 台 × 15 分钟，没有出现 BUG 或 lockdep 告警，KVM 都正常加载 |
| 补丁（最小版本，`fixmin/`） | 4 台 × 15 分钟，每台约 22,700 次复现，没有出现 BUG 或 lockdep 告警，KVM 都正常加载 |

## 待办

- [ ] 发送补丁：To Sean Christopherson、Paolo Bonzini，Cc David Woodhouse、Paul Durrant、kvm@、linux-rt-devel@、linux-kernel@。收件人请先用 `scripts/get_maintainer.pl` 在完整仓库上再核对一遍。
- [ ] 在完整仓库里核对 `Fixes:` 里的提交号。

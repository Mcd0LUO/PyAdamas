# 61 — R22：「M>1 poll 挂死」根因 = 用例先 join 后读的自身死锁（非运行期缺陷）

> 子代理 pollhang / 分支 p30-pollhang。基线 5c8db9dd。

## 0. 结论

R21 netperf3 记录的「基线运行期 M=3/8 确定性挂死（某 M 在 poll 集反复
`poll(fd=3, POLLOUT)`，无人推进）」**不是 vthread/运行期缺陷，也不需要架构改动**：
引发它的用例（`tests/run/net_mt_stream.py` 第 3 段，原 `/tmp/np3meas/net_mt_small.py` 同款）
把 `join(sender)` 写在 `recv` 到 EOF **之前**。sender 要向 socketpair 写 100KB，
主线程却在 join 上等 sender 结束、没人读对端 → 内核发送缓冲写满后 sender 阻塞在
`VT_WAIT_FD/POLLOUT`，主线程阻塞在 `VT_WAIT_JOIN`，两边互等 = **用例语义死锁**。
任何运行期（含 Go 的 netpoll）都会同样挂住；这不是唤醒丢失。

修复 = 用例把 `join` 移到读到 EOF 之后（本分支已改）。

## 1. 最小复现（错误顺序）

```python
import net

def sender3(fd: int) -> None:
    for i in range(100):
        net.send_all(fd, b"d" * 1000)   # 共 100000 B > socketpair 可缓冲量
    net.close(fd)

a, b = net.socketpair()
h = go sender3(a)
join(h)          # ← BUG：等 sender 结束，但没人读 b
n = 0
while True:
    d = net.recv(b, 65536)
    if len(d) == 0:
        break
    n += len(d)
print("close flush", n)
net.close(b)
```

## 2. 证据链

1. **R20 运行期确定性复现**（从 ea489d02 重建全部 runtime/rt_*.c，-O2，非构建编译器）
   同一份 `.s`：M=2/3/8 各 6/6 挂死，M=1 6/6 通过；`/tmp/np3-base/rt_base.o` 同结果。
2. **事件环**（R20 源码 + `-O2` + 仅诊断打印的临时补丁，最后 12 条事件，t 为相对时间）：

   ```text
   [vt ..717811] finish M2 vt=3                       # 第 2 段 sender 结束
   [vt ..717823] dead M2 vt=3 joinq=0x...              # 有 join 等待者
   [vt ..717826] dead_wake M2 deadvt=3 waiter=0        # 唤醒 root
   [vt ..717829] rq_push M2 line=1271 vt=0 state=2 home=0
   [vt ..717842] rq_pop M0 vt=0 state=2
   [vt ..717848] block_check M0 vt=0 reason=0 woken=1  # 第 2 段 join 返回
   [vt ..717880] spawn M0 vt=5 home=1                  # 第 3 段 sender
   [vt ..717891] join M0 self=0 target=5 finished=0 done=0
   [vt ..717893] block M0 vt=0 reason=0                # root 阻塞在 VT_WAIT_JOIN
   [vt ..718925] wait_fd M1 fd=3 ev=4 pre=0 vt=5       # ev=POLLOUT
   [vt ..718928] block M1 vt=5 reason=5                # sender 阻塞在 VT_WAIT_FD
   （之后无任何事件：调度器空转等一个永远不会就绪的写事件）
   ```

   两个阻塞者分别是 join 等待者与 POLLOUT 等待者，**不存在**「fd 已可写却未推进」：
   对端 fd=4 没有读者，写端不可能可写；也没有任何唤醒被吞（根本没有唤醒方）。
3. **strace**（挂死进程）：`sendto(3, 1000B, MSG_DONTWAIT)` 成功 **94 次**，第 95 次
   `EAGAIN`；此后 M1 每 2ms `poll([{fd=3, events=POLLOUT}], 1, 2)` 全部 timeout，
   M0 每 2ms `futex(FUTEX_WAIT_BITSET, 2ms)`（q_cond 空闲等待），期间**零 recvfrom**。
4. **容量边界**（同错误顺序，R20 运行期）：50KB M=1/3 通过；100KB M=3 挂；200KB
   M=1/M=3 都挂 → 与 M>1 无关，只取决于「待发字节是否超过 AF_UNIX 发送缓冲」。
   `wmem_default=212992`，而 AF_UNIX 按 skb 记账（1000B/条的 skb 开销使实际上限
   约 94 条）。
5. **顺序修正后**（join 移到读到 EOF 之后）：R20 运行期与当前基线 × M=1/2/3/8 ×
   `PYADAMAS_NET_SNDBUF=1/0` 全部通过，输出逐字节等于 expect。
6. 当前基线（R21）上旧用例「20/20 通过」的原因：M>1 每 vthread 发送聚合把 100 条
   1KB 合成少量大 `send`，skb 开销大幅下降，100KB 落进 208KB wmem → sender 不阻塞。
   但把聚合关掉（`PYADAMAS_NET_SNDBUF=0`，文档化的回退路径）后，当前基线 M=1/M=3
   复现 3/3 挂死 —— 印证「挂死跟着用例语义走，不跟运行期版本走」。

## 3. 改动

- `tests/run/net_mt_stream.py`：第 3 段 `join(h)` 移到 recv-EOF 循环之后；头注释从
  「基线运行期既有挂死」更正为本结论（并说明聚合为什么曾掩盖它）。
- `docs/net-lib-design.md` R21 附录、`docs/arch/60-r21-results.md` §3 的错误归因已加更正。

## 4. 运行期负结论

- 无需修复/架构改动：`vt_poll_add`/`vt_poll_ready`/`rq_push`/join 唤醒链路在本例中没有
  丢失唤醒（事件序列完整、fd 从未就绪）。M>1 per-M poll 集归属本身没问题。
- 可选的后续改进（本轮未做）：net 功能门禁增加 `PYADAMAS_NET_SNDBUF=0` 臂，避免
  「聚合把语义死锁掩盖成偶发挂死」这类误判再次发生；以及 opt-in 的「全 vthread 阻塞
  N 毫秒即 dump 各 VT 等待原因」诊断（对合法长等待会有误报，只能 opt-in）。

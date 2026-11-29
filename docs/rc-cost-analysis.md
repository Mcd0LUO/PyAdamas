# RC 成本分析（PoC-1，0.843）

> 目的：在「保留 RC 做优化」与「弃 RC 换 GC」之间做决策前，先量化 RC 记账在真实负载里的占比。
> 方法：`PYADAMAS_BORROW_OPT=1`（已有借用优化，会消除一部分 inc/dec + temp 记账）作为**实测部分去 RC 的下界**；
> 配合 18 个基准的 `instructions:u` 与墙钟对比。数据：2026-11-29，0.842 树，本机（taskset 绑核，ms 为 8 次平均）。

## 1. 微基准：一次堆引用赋值的 RC 成本

`y = x`（`x` 是 list）循环 2M 次 vs `y = x`（`x` 是 int）同循环：

| 程序 | instructions | 差值 |
|---|---|---|
| 堆引用重赋值 | 60 253 239 | — |
| 纯 int 重赋值 | 8 252 056 | — |
| 每轮差 | — | **≈ 26 条指令/次** |

int 版只有 4 条/轮，所以堆版本多出来的 ~26 条基本就是 inc/dec 快路径（约 5–6 条）+ temp push/pop + 零值/永生判断。
内联快路径本身很紧（见 `src/backend/call_rc.cpp` 注释），但**次数多**。

## 2. 18 基准：BORROW_OPT 命中与收益

| 用例 | instructions 变化 | 墙钟变化 | 说明 |
|---|---|---|---|
| obj_dispatch | **−46.3%** | **−44.5%** | 借用命中面最大，RC+temp 占近半 |
| dict_wordfreq | −6.2% | −6.0% | 命中 |
| sort_struct | −3.0% | −1.4% | 命中 |
| queue_sim | ±0.0% | −0.6% | 未命中（慢路径 RC 仍有 4.58M 次） |
| str_build / rec_memo / wordfreq | ±0.0% | ±1% | 未命中 |
| 其余 11 个（binary_trees…spectral_norm） | ±0.0% | 噪声 | 生成代码逐字节不变 |

结论：**18 个基准里只有 3 个能吃到借用优化**；一旦命中，收益可达 −46% 指令，说明 RC 记账在对象密集代码里是**一阶成本**；
但覆盖面窄，日常语料聚合收益只有 −0.1%（历史记录，`docs/experiment-switches.md`）。

## 3. 慢路径 RC 计数（`PYADAMAS_RC_STATS=1`）

| 用例 | inc | dec |
|---|---|---|
| obj_dispatch | 0 | 640 126 |
| queue_sim | 728 000 | 3 848 005 |
| dict_wordfreq | 0 | 744 013 |
| sort_struct | 0 | 1 969 508 |

注意：这只是**落回慢路径**的次数（内联快路径不计），所以真实 RC 操作数远大于此。

## 4. 决策

1. **不弃 RC**：数据不支持「RC 是普遍性大头」——多数基准生成 asm 逐字节相同，RC 只在对象密集负载显著；
   而弃 RC 的代价（`__del__` 语义、GC 从「收环」变成「收全部」、RSS/p99）是全局的。
2. **方向改为「扩大 RC 消除的覆盖」**（Perceus 式）：
   - 现成证据：同一套机制在 obj_dispatch 上能砍 −46% 指令；
   - 下一步需要的是**更多可证明唯一/可借用的场景**：局部变量 last-use、容器字面量临时、`rc==1` 时的原地 append/修改、跨语句的临时所有权；
   - 验收：obj_dispatch 保持 ≥ −40%，且 `bench/daily` 或 `bench/realistic` 聚合 ≥ 2%（现在 −0.1%）。
3. **并发线不受影响**：M:N 仍按 P2（隔离堆/所有权转移）推进；RC 优化与并发是两条正交线。

## 5. 后续候选（按性价比）

| 项 | 内容 | 风险 |
|---|---|---|
| A | 扩展 borrow/uniqueness 到「容器内唯一元素」与 last-use | 中（需要保守的别名判定） |
| B | `rc==1` 原地复用（append/字面量 extand、字符串拼接） | 中 |
| C | deferred RC：函数内临时不进计数，仅在跨函数边界计数 | 高（要改 ABI） |
| D | GIL 自旋锁换 futex/condvar（并发线小改） | 低 |

## 6. 复现

```bash
# 单例：默认 vs 借用
/usr/bin/time -v build/lead/pyadamas build -O2 --rebuild bench/realistic/obj_dispatch.py -o /tmp/a
PYADAMAS_BORROW_OPT=1 build/lead/pyadamas build -O2 --rebuild bench/realistic/obj_dispatch.py -o /tmp/b
perf stat -e instructions:u /tmp/a; perf stat -e instructions:u /tmp/b
```

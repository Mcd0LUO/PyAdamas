# 42 — R7 结果：nbody 余量、前向融合、字符串驻留（2026-12-09）

> 三路并行：① nbody 剩余热点（不变量广播死值过滤 + 跨组装载合并）；② 前向临时值直用（IndexLoad→Cmp / load.global→消费者）；③ str(int) 小整数驻留。
> 结果：nbody **−5.55%**、nqueens **−3.05%**、wordfreq **−29.32%**；fib 的回归已隔离（规则 2 改 opt-in）。其余用例 ±0.0x%。

## 0. 闸门

- full：suite **761/0**、difftest **692/0**、check_size、cache_key 42/42、bench-12x4 **48/48 逐字节**、win64、mn_skeleton。
- 说明：有一次 full 的 `mn_skeleton` 报 `NO_GIL M=8 运行失败/超时`，单跑 3/3 通过（含 str 缓存开/关两侧），重跑 full 通过 → 判定为负载下的 flaky（30s 超时）。

## 1. 指令数（确定性口径，R6 → R7）

| 用例 | R6 | R7 | 变化 | 归因 |
|---|---|---|---|---|
| **nbody** | 67,140,842 | **63,415,758** | **−5.55%** | 不变量广播死值过滤 + 跨组装载合并 |
| **nqueens** | 299,697,843 | **290,542,193** | **−3.05%** | 规则 1：IndexLoad→紧邻 Cmp 留 %rax |
| **wordfreq** | 201,197,402 | **142,214,927** | **−29.32%** | str(int) 小整数驻留 |
| fib | 116,644,998 | 116,669,933 | +0.02% | 规则 2 回归已隔离 |
| sieve | 16,796,616 | 16,820,839 | +0.14% | 规则 2 收益（−5.8%）让位给 fib 修复 |
| 其余 | — | — | +0.02~0.46% | 常数 ~+25K Ir/程序（启动期一次性，见 §4） |

## 2. nbody 剩余（`PYADAMAS_VECT_PRO_CLEAN`，默认开）

1. **不变量广播死值过滤**：角色判定（classify）早于 DCE，原先只对后一遍补收做过滤；现在 DCE 后按同一 needed 集合整表过滤——nbody bb10/bb13 的常量 7 广播（每入口 3 条 + 1 xmm）被删。
2. **跨组不交叠证明后的装载合并**：入口 dj 守卫已证写组 W 与读组 R 整段地址区间不相交 ⇒ 同 list 不同 (coef,inv) 组间的重复 `IndexLoad` 可合并；nbody `b[j*7+6]`×3、`b[i*7+6]`×3 → 各 1。

## 3. 前向临时值直用（`PYADAMAS_FWD_TEMP` 默认开；规则 2 单独 `PYADAMAS_FWD_GLOBAL` 默认关）

- 规则 1（默认开）：`IndexLoad/IndexLoadUnchecked` 结果只被紧邻 `Cmp` 读 → 留 `%rax`，复用既有 Bin→Cmp→Branch 消费路径。静态命中：nqueens 6 / sieve 2 / fannkuch 1。实测 nqueens **−3.05%**。
- 规则 2（默认关）：`LoadGlobal` 只被紧邻下一条读 → 免发 load，vreg 别名到全局内存操作数。实测 sieve **−5.8%**，但 **fib +6.06%**（+1 Ir/调用，机制未定位）→ 隔离为 opt-in（`PYADAMAS_FWD_GLOBAL=1`）。

## 4. 字符串「重」：str(int) 小整数驻留（`PYADAMAS_STR_INT_CACHE` 默认开）

**用户观察**：我们的 str 很重。实测 wordfreq 里字符串/分配/RC 相关约占 60%（`rc_alloc_core` 17.2%、`pa_rc_dec_slow` 12.4%、`pa_str_from_i64` 7.4%、`str_pool_put` 5.9%、`str_alloc_raw` 5.5%…）。

**做法**：`|v| < 1000` 的十进制串驻留表（1999 项，惰性填充、immortal、登记 RC 索引）；`pa_str_from_i64/u64` 命中直接返回共享永生串（零分配、零 RC、零 temp 栈往返）；建表时预算 `chash`，当字典键哈希零成本。顺带修掉 `cp_str_cache` malloc 串 `chash` 未初始化。

**实测**：wordfreq **−29.32%** Ir；dict_wordfreq / str_build ±0.00%（不产生小整数串）；墙钟 0.02–0.03s vs 0.04s。ASan 全量 761/0、普通套件 761/0。语义唯一变化：等值小整数串共享（`str(42) is str(42)` 变 True，值/哈希不变）。

**已知开销**：每个程序启动期多 ~25K Ir（静态串表初始化的一次性成本；小基准上表现为 +0.0x~0.5%）。仍是净赢，后续可把表初始化完全惰性化。

**后续（agent 新 profile）**：剩余成本转为 concat 结果串的 alloc/free + dict 探测（concat 26.5%、try_get 22.8%、set 17.6%）——候选 SSO 专用分配/释放快路径 + concat 内联拷贝 + 哈希融合，估再 −15~20%，但触及 rc_alloc/dec_slow 不变量，风险高一档。

## 5. 四语言基准（R7，loadavg ~7）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| matmul | 2.8 ms | 6.4 | 6.5 | **0.44** |
| mandelbrot | 13.3 ms | 17.1 | 29.6 | **0.78** |
| fasta | 4.3 ms | 5.5 | 4.2 | 1.02 |
| spectral_norm | 14.7 ms | 15.6 | 13.5 | **0.94** |
| nbody | 11.6 ms | 10.4 | 9.8 | 1.12 |
| collatz | 18.4 ms | 25.7 | 12.5 | **0.72** |
| nqueens | 84.9 ms | 64.1 | 75.6 | 1.32 |
| sieve | 10.3 ms | 10.9 | 5.2 | 0.94 |
| wordfreq | 37.6 ms | 27.8 | 30.2 | 1.35 |
| fib | 29.3 ms | 30.9 | 8.7 | 0.95 |
| fannkuch | 8.7 ms | 8.7 | 4.0 | **1.00** |
| binary_trees | 5.2 ms | 4.6 | 3.7 | 1.13 |

（loadavg ~7，绝对时间偏噪声；nbody/spectral 前几轮在安静窗口做到 0.91/0.92，本轮回归 1.12/0.94 是负载影响。）

## 6. 下一步

1. str 剩余大头：concat/SSO 分配快路径（估 −15~20% wordfreq），风险高需 ASan 全量。
2. nbody 剩余 63.4M：守卫 prologue 值缓存（需块内可用值表，估 −2M）、bb6 lowering 下标重算（需改 lowering）。
3. 其它大差距：collatz/nqueens/sieve/wordfreq 仍有 1.3–2×；其中 nqueens 的栈流量属 RA_OPT 容量地盘（历史判 opt-in）。

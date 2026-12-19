# 45 — R8 结果：整数测试融合/幂除、守卫值缓存、SSO 串快路径（2026-12-10）

> 三路并行：① collatz 的 `and+cmp` 零值测试融合与幂除就地算；② nbody 守卫 prologue 块内值缓存；③ SSO 串分配/释放快路径 + 哈希收敛。
> 结果：collatz **−25.82%**、wordfreq **−15.05%**（R7 + R8 累计 −39.9%）、nbody −1.43%。其余用例 ±0.4%。

## 0. 闸门

- full：suite **761/0**、difftest **692/0**、cache_key 42/42、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 761/0**（改 runtime 分配器，按 AGENTS §3 跑）。

## 1. 指令数（R7 → R8）

| 用例 | R7 | R8 | 变化 | 归因 |
|---|---|---|---|---|
| **collatz** | 64,866,430 | **48,117,961** | **−25.82%** | `andq $1`+`cmpq $0` → 一条 `testq`；floor-div/mod 幂除数就地算 |
| **wordfreq** | 142,214,927 | **120,804,990** | **−15.05%** | SSO 串分配/释放快路径（fast-mode gate） |
| **nbody** | 63,415,758 | **62,510,974** | **−1.43%** | 守卫 prologue 块内值缓存 |
| fannkuch | 35,032,566 | 34,827,307 | −0.59% | collatzint 命中 1 处 |
| matmul | 10,602,583 | 10,557,325 | −0.43% | 串/分配器内联漂移（正向） |
| 其余 | — | — | +0.02~0.38% | 启动期固定成本（静态串表 ~25K Ir/程序） |

## 2. 整数热点（`PYADAMAS_INT_TESTFUSE` / `PYADAMAS_INT_INPLACE_DIV`，默认开）

1. **零值测试融合**：`x & M` / `x % 2^k` 的结果只被紧邻 `cmp.eq/ne …,0` + branch 用于零值判定时，三条并成一条 `testq $M, x`。正确性：`testq` 的 ZF == `((x&M)==0)`，与原 `and;cmpq $0` 相同；幂模零值性 == `x&(2^k−1)`（负数/INT64_MIN 成立）；仅 Int、掩码∈[0,0x7fffffff]、use_count==1、Cmp 确认与 Branch 融合。
2. **幂除就地算**：`ops.cpp` 的「目标位置==左操作数寄存器」就地分支扩到 floor-div/mod 的正 2 的幂除数（`sarq $k, n` / `andq $(2^k−1), n`），省 %rax 中转。
3. collatz：每轮 `mov+and+cmp` → `testq`（−10.05M）、`mov+sar+mov` → `sarq` 就地（−6.72M）。collatz Ir 48.12M，低于同源 Go 的 53.23M。

## 3. 守卫 prologue 值缓存（`PYADAMAS_VECT_GUARD_PROV`，默认开）

段内第一次用到某内存操作数时装进 ABI scratch（`%r10/%r11`），后续守卫/基址点复用；容量 2，满则原序列。安全性构造性：段内无调用、无指令写这两个寄存器、无回边、无 StoreSlot/间接写、标签全被首次装载支配。每个使用点指令数只减不增。

实测 nbody −1.42%（−0.9M），低于预估 2M 的原因（负结论）：inv 的 6 次重复装载里 4 次是「装载后立刻 addq/乘」的算术基，放进缓存后仍需 `movq cache→%rax`；用 `leaq off(cache)` 能省但会丢掉 `jo` 溢出检查（破坏保守退出语义，不可接受）。

## 4. 字符串：SSO 分配/释放快路径（runtime-only，默认开）

R7 的小整数驻留只解决 `str(int)`，本轮处理「结果串 ≤7 字节」的分配/释放：

- 仅当 **exact-RC 叶子模式（gc_untracked_leaves && rc_index_off）+ 单 M 堆 + 诊断全关** 时启用；模式在入口序言判好，热路径只读一个全局。
- 命中绕过 `rc_alloc_core` 的 kind/GC/per-M/诊断分派；释放跳过归属统计/`__del__`/unlink/dtor，直接回 str_pool 第 4 档。索引开启/保守 GC/NO_GIL/canary/统计诊断一律回落通用路径，语义逐位相同。
- 顺带把 `pa_heap()`/`rc_page_find()` 固定 `always_inline`（rt_core.c 变长让 GCC 踢掉这两个热小函数的内联，实测曾让 queue_sim +1.9%、binary_trees +2.5% 的漂移）；字符串哈希收敛为 `pa_str_hash_bytes`。
- concat 的「≤8 字节融合拷贝 + chash」作为 opt-in（`PYADAMAS_STR_HASH_FUSE=1`）：wordfreq 额外 −1.36%，但纯拼接负载 log_parse +0.8% → 默认关。

实测 wordfreq **−15.04%**；json_bench −2.62%、a1_cli_calc −1.03%、log_parse −0.49%，其余 ±0.4%。

## 5. 四语言基准（R8 收尾，`--repeat 5`，loadavg 10）

| 用例 | PyAdamas | Go | C++ | pa/最快编译实现 |
|---|---|---|---|---|
| matmul | 3.2 ms | 8.6 | 7.7 | **0.42** |
| fasta | 2.7 ms | 6.3 | 4.7 | **0.57** |
| mandelbrot | 11.2 ms | 17.8 | 14.6 | **0.77** |
| binary_trees | 3.6 ms | 4.9 | 4.2 | **0.85** |
| nbody | 9.6 ms | 11.2 | 8.5 | **0.86** |
| wordfreq | 21.0 ms | 23.8 | 18.2 | **0.88** |
| fib | 17.2 ms | 18.2 | 7.4 | 0.95 |
| spectral_norm | 16.3 ms | 16.9 | 14.2 | 0.96 |
| fannkuch | 11.2 ms | 10.1 | 5.2 | 1.11 |
| nqueens | 99.0 ms | 65.0 | 62.8 | 1.52 |
| collatz | 30.2 ms | 17.0 | 12.4 | 1.78（负载噪声；Ir 48.1M < Go 53.2M） |
| sieve | 17.6 ms | 8.8 | 6.2 | 2.00 |

loadavg 10 下墙钟噪声大（collatz/sieve 明显失真）；确定性的 Ir 口径见 §1。当前反超 Go 的：matmul/fasta/mandelbrot/binary_trees/nbody/wordfreq/fib/spectral。

## 6. 负结论 / 技术债

- **bb6 的 `i*7+k` 重算归因修正**（nbodyguard）：`-O0` 在 bb10，`-O2` 被 LICM/块合并搬到 bb6 preheader，不是 lowering 直接物化；这 12 个值只被内层标量尾消费，而 j trip=4/3/2/1 已被成对体+hi 尾全覆盖 ⇒ 标量尾动态零执行，白算。静态上限 −9.75M（−15%），修法需在向量化成功时下沉/复制 preheader 纯整数下标计算（需 opt 侧 pass），风险高一档。
- collatz 剩余：每轮 3 条 `jmp`（18.2%）只能靠块重排/尾复制消（估 −7.8%），会改全部 12 例布局，留 R9。
- 启动期固定 ~25K Ir（静态串表初始化）在小基准上表现为 +0.0x~0.4%。
- 预算：AsmGen 方法 225→226（collatzint 新增 1 条判据，有理由并同步 12 号文档）。

## 7. 下一步

1. collatz 块重排/尾复制（R9，改布局，需 12 例全量 A/B）。
2. nbody 的 preheader 下标下沉（opt 侧 pass）。
3. str 剩余：dict 探测 40% + concat alloc/free；SSO 快路径已吃掉大头，下一档是 rc_dec_slow 与 dict 内联。

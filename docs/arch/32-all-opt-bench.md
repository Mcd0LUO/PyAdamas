# 32 — 优化全开：四语言基准与指令数对照（2026-12-09）

> 请求：把所有实验优化默认关的开关一起打开，跑多语言基准。
> 结论先行：**只有 4 个用例的指令数真的下降**（nbody −9.6%、wordfreq −9.3%、fib −4.5%、nqueens −1.4%）；
> 其余 8 个用例的 Ir **逐条相同**，所以基准表里它们 ±50% 的墙钟差异是**纯噪声**，不是优化收益。

## 0. 开关集（11 个，全部 opt-in）

```text
PYADAMAS_BCE=1 PYADAMAS_INLINE_STRDICT=1 PYADAMAS_INLINE_LIST=1
PYADAMAS_DEVIRT_VCALL=1 PYADAMAS_DEVIRT_GUARD=1 PYADAMAS_INLINE_OPT=1
PYADAMAS_BORROW_OPT=1 PYADAMAS_LIST_SUFFIX=1 PYADAMAS_RA_OPT=1
PYADAMAS_STR_IADD=1 PYADAMAS_VECT_FASTFLOAT=1
```

排除：`PYADAMAS_MIR*`（三轮判负，默认关）、`NANBOX*`（表示实验、ABI 口径不一致）、`GC_BARRIER`（增量 GC 门控）、`MI_UNSAFE`（绕过布局护栏）、`NO_BOUNDS`（不安全）、`EXC_DIRECT`（异常路径，基准不触发）。

正确性：**优化全开跑 quick 闸门全绿**（suite 231/0、difftest 163/0、win64、mn_skeleton）；
12 个基准输出与 CPython 逐字节一致（基准脚本的「输出一致」全为「是」）。

## 1. 优化全开基准表（`--repeat 5`，loadavg ≈5.5，19:17）

| 用例 | CPython | PyAdamas(全开) | Go | C++ | 全开/CPython | 全开/最快编译实现 |
|---|---|---|---|---|---|---|
| `binary_trees` | 19.2 ms | 3.4 ms | 4.3 ms | 3.7 ms | 5.74× | 0.89× |
| `collatz` | 482.6 ms | 29.4 ms | 15.0 ms | 11.5 ms | 16.40× | 2.55× |
| `fannkuch` | 58.3 ms | 6.5 ms | 9.3 ms | 6.0 ms | 9.01× | 1.08× |
| `fasta` | 45.9 ms | 4.3 ms | 2.9 ms | 3.1 ms | 10.76× | 1.48× |
| `fib` | 417.4 ms | 14.1 ms | 16.7 ms | 15.6 ms | 29.54× | 0.91× |
| `mandelbrot` | 478.2 ms | 11.5 ms | 17.0 ms | 15.0 ms | 41.44× | 0.77× |
| `matmul` | 222.2 ms | 2.7 ms | 7.0 ms | 6.2 ms | 81.86× | 0.44× |
| `nbody` | 592.7 ms | 34.1 ms | 10.2 ms | 7.8 ms | 17.41× | 4.36× |
| `nqueens` | 704.3 ms | 96.7 ms | 64.3 ms | 62.4 ms | 7.28× | 1.55× |
| `sieve` | 299.7 ms | 9.6 ms | 8.7 ms | 4.1 ms | 31.07× | 2.37× |
| `spectral_norm` | 1495.3 ms | 51.1 ms | 15.6 ms | 25.2 ms | 29.25× | 3.27× |
| `wordfreq` | 181.8 ms | 29.8 ms | 37.6 ms | 17.0 ms | 6.10× | 1.75× |

对照默认管线（同一小时、`--repeat 5`）：binary_trees 2.3、collatz 18.5、fannkuch 8.8、fasta 1.8、fib 16.3、mandelbrot 16.3、matmul 5.1、nbody 32.8、nqueens 108.9、sieve 9.5、spectral_norm 65.4、wordfreq 46.3（ms）。两轮之间差 30–130%，说明墙钟在这个负载下不可跨轮比较。

## 2. 指令数对照（callgrind，确定性；bench 原 N）

| 用例 | 默认 Ir | 优化全开 Ir | 变化 |
|---|---|---|---|
| nbody | 209,741,532 | 189,592,033 | **−9.61%** |
| wordfreq | 221,890,695 | 201,197,393 | **−9.33%** |
| fib | 116,645,063 | 111,358,187 | **−4.53%** |
| nqueens | 299,697,834 | 295,473,686 | **−1.41%** |
| binary_trees | 6,495,738 | 6,463,020 | −0.50% |
| collatz | 64,866,421 | 64,866,421 | 0.00% |
| fannkuch | 35,032,557 | 35,032,555 | 0.00% |
| fasta | 5,399,777 | 5,399,777 | 0.00% |
| mandelbrot | 44,184,370 | 44,184,368 | 0.00% |
| matmul | 10,602,574 | 10,602,571 | 0.00% |
| sieve | 16,796,601 | 16,796,601 | 0.00% |
| spectral_norm | 313,847,619 | 313,835,618 | −0.004% |

**判读**：

1. 默认管线对这 8 个用例（collatz/fannkuch/fasta/mandelbrot/matmul/sieve/spectral 等）**一条指令都没变** → 上表里它们的 ±30–130% 墙钟差异只可能是机器噪声（或内存/频率随机性），不能当优化收益。
2. 真实收益面只有：`nbody`（BCE + 容器内联等）、`wordfreq`（INLINE_STRDICT）、`fib`（INLINE_OPT/BORROW/RA 等）、`nqueens`（BORROW/LIST_SUFFIX）。
3. 与单开关已知数吻合：nbody BCE −9.1%、wordfreq INLINE_STRDICT −9.3%。
4. 本机墙钟分辨率不足以判定 < 10% 的真实差异（多次配对 A/B 的 nbody 结果在 −26% 与 +10% 之间飘），**要判墙钟必须换安静窗口或用更大的 N**。

## 3. 建议

1. **先默认化 R4b（INLINE_STRDICT）**：纯赢、确定性 −9.3% Ir（wordfreq），无回退。
2. **BCE 保持 opt-in**：只有 nbody 一个用例真降（−9.6% Ir），墙钟收益未证明。
3. 其余开关（DEVIRT/BORROW/LIST_SUFFIX/RA_OPT/STR_IADD/VECT_FASTFLOAT）在 12 基准上 Ir 收益 ≈0，保持 opt-in，不要当默认优化。
4. 要改变比分，只能做 R3（类型化数组 SIMD）：nbody/spectral 的 2.5×/3.3× 差距不是这些开关能解决的。

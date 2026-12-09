# 34 — R4：R4b 默认化 + nbody 死值判定（2026-12-09）

> 两件落地：① R4b（`PYADAMAS_INLINE_STRDICT`）默认开（wordfreq Ir −9.3%）；
> ② 通用「循环出口死值」判定，让 nbody 的兄弟循环共用临时槽不再阻断向量化（nbody Ir −15.6%）。

## 0. 闸门

- 默认（R4b 开 + nbody 死值开）full：suite **761/0**、difftest **692/0**、check_size、cache_key 35/35、bench-12x4 **48/48 逐字节**、win64、mn_skeleton。
- 回退：`PYADAMAS_INLINE_STRDICT=0` 与 `PYADAMAS_VECT_TEMP_DEAD=0` 分别恢复旧产物（12 用例 Ir / asm hash 验证）。

## 1. R4b 默认化

- `main.cpp` 默认开（未设=开、=0 回退）；registry 改 stable/on；cache_key_test 翻转值 1→0。
- 实测：wordfreq Ir 221,890,726 → **201,197,415（−9.32%）**；dict_wordfreq **−16.01%**；rec_memo(dict[int,int])、未注解 `{}` **±0**（形状收窄后这些程序产物逐字节不变）。
- `=0` 回退：wordfreq Ir 回到 221.89M；golden asm 逐字节。

## 2. nbody 死值判定（通用）

**问题**：R3 修复后 nbody 仍剩 111.99M Ir，其中 `for i in range(5)` 更新循环 31.35M（28%）是标量。
真因不是形状，而是 lowering 的临时槽被兄弟循环共用：`outside_read` 判据看到「循环外还有人读」就硬拒绝向量化。

**修法**（`src/backend/vect_gates.cpp` 新增 `simd_slot_dead_after_loop`）：
从循环出口块做 CFG 可达性「读到写前」判定——所有可达路径在读取该槽前都先写它 → 该槽在循环内是死值，
向量体可以跳过存储（标量尾照常写）。环安全（已访问块不重开）、EH/handler 函数保守返回 false。
开关 `PYADAMAS_VECT_TEMP_DEAD` 默认开；`=0` 切回旧条件（产物与基线逐字节相同，构造性）。

**实测**：nbody Ir **111,990,977 → 94,540,977（−15.58%）**；输出与 CPython 一致；`=0` 恢复 111.99M。
12 用例 Ir 全表对照：只有 nbody 变化（−15.58%），其余 11 个 **+0.00%**。

## 3. 四语言基准（R4 后，`--repeat 5`，loadavg 7–8）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| binary_trees | 2.3 ms | 3.2 | 3.7 | **0.72** |
| fasta | 2.0 ms | 3.2 | 4.2 | **0.63** |
| matmul | 2.8 ms | 6.6 | 7.4 | **0.42** |
| mandelbrot | 21.1 ms | 26.9 | 15.0 | 0.78 |
| fib | 16.5 ms | 17.0 | 12.0 | **0.97** |
| collatz | 18.6 ms | 15.3 | 11.4 | 1.22 |
| sieve | 10.3 ms | 7.3 | 9.1 | 1.41 |
| nqueens | 96.5 ms | 64.3 | 62.5 | 1.50 |
| nbody | 17.0 ms | 10.6 | 7.5 | 1.60 |
| wordfreq | 30.3 ms | 22.0 | 16.9 | 1.38 |
| spectral_norm | 28.8 ms | 15.4 | 12.9 | 1.87 |

注：本轮机器 loadavg 7–8，绝对时间偏噪声（spectral 在 14.9–28.8ms 间漂）；Ir 是确定性的，见 §2。

## 4. 技术债

- `src/backend/vect_planner_loop.cpp` 1236 行 > 1200，登记 `ALLOW_FILES`；拆分需把 A4 planner 状态机整体重划，记为本轮遗留。
- nbody 剩余热点：内层标量尾 32.55M（29%，余数 trip 4/3/2/1，2-lane 覆盖不到 → 需要 masked/尾循环拆分）、守卫+setup 13.0M（11.6%，可做跨外层 LICM）。

## 5. 下一步

1. nbody 尾循环 masked 化（覆盖余数 4/3/2/1）——预计再 −10~15%。
2. 守卫 setup 的跨外层 LICM（同族访问的 len/kind 提到外层一次）——预计 −5~8%。
3. R4b + nbody 变化后的稳定窗口基准（安静机器）与 Go 的最终对照。

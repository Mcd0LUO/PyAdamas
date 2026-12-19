# 33 — R3：浮点 list 的向量化回归修复（2026-12-09）

> R3（类型化数组 + 宽 SIMD）的第一刀不是「加宽」，而是**修一段从 A1 起就死掉的向量路径**。
> 修复后 spectral_norm 从 Go 的 3–4× 落后变成**持平/反超**，nbody 从 2.5–3.3× 落后拉回到接近 Go。

## 0. 根因（实测，非推测）

0.903（A1）把静态 `list[float]` 的运行期 `elem_kind` 从 0 改成 **4**（全 double 裸位），
但通用向量化的入口 kind 守卫一直只认 **0**（`cmpq $0, 24(list); jne 标量尾`）。
后果：**A1 起所有浮点 list 循环的向量体从未执行**，每次到第 4 条守卫就跳回标量尾 —— 静默失去优化。

证据：

1. `PYADAMAS_VECT=1` 与 `=0` 的 nbody Ir：209,741,532 vs 206,741,504 —— 只差 3.0M（守卫本身的开销），向量体一次没跑。
2. callgrind `--dump-instr=yes` 按地址聚合：热区正是标量尾的 87 条指令（每条 3.6M 次 = 4 个内层循环 × 900k），87×3.6M≈313M＝spectral 全部 Ir。
3. gdb 在 `advance_1` 向量体地址下断点 0 命中；守卫处读到的 `elem_kind=4`。

## 1. 修复（37 行，默认开）

`src/backend/vect_planner_loop.cpp`：浮点 list 的 kind 守卫改为 `kind & ~4 == 0`（一次 `andq $-5`），
即接受 0（A1 前旧口径）与 4（A1 后的全 float）；int list 仍只认 0。
与 `backend/index.cpp` 的 float 内联快路径、`inline_containers`、R2b BCE 的 kind 判据同口径。
默认开（这是回归修复不是新能力），`PYADAMAS_VECT_FLOAT_LIST=0` 可回退；回退后 asm 与修复前逐字节相同（17 文件语料 hash 已验证）。

## 2. 实测（构建后的编译器，-O2）

| 用例 | 修复前 Ir | 修复后 Ir | 变化 | 修复前墙钟 | 修复后墙钟 |
|---|---|---|---|---|---|
| nbody | 209,743,236 | **111,992,609** | **−46.6%** | 45.6 ms | **16.7 ms** |
| spectral_norm | 313,849,321 | **94,777,296** | **−69.8%** | 65.2 ms | **14.4 ms** |

（墙钟为同进程 min-of-10；输出与 CPython 逐字节一致。）

四语言基准（`--repeat 5`，本机多租户噪声大，取有代表性的读数）：

| 用例 | 修复前 pa | 修复后 pa | Go | 结论 |
|---|---|---|---|---|
| spectral_norm | 51–65 ms（Go 的 3.3–4.2×） | **14.9 ms** | 15.2–15.9 ms | **持平/反超** |
| nbody | 32.8–46.9 ms（Go 的 2.1–3.8×） | **16.4–16.7 ms**（基准轮 28.5 为噪声） | 10.3–17.4 ms | 接近 Go |

## 3. 闸门

- 默认（修复开）full：suite **761/0**、difftest **692/0**、check_size、cache_key 26/26、bench-12x4 **48/48 逐字节**、win64、mn_skeleton。
- `PYADAMAS_VECT_FLOAT_LIST=0` 回退路径：17 文件语料 asm hash 与修复前完全相同。

## 4. 负结论：AVX-512 8-lane 浮点宽循环（本轮未落）

- 实现并离线验证过一版 8-lane 浮点宽循环（`vect_f64wide.cpp`，保序 addsd 累加，spectral 形状 360k 组位模式 0 差）；
  但集成后**在 spectral/nbody 上不触发**（宽段条件要求 acc 在寄存器、intfast 三段非空等，spectral 的累加器在栈槽），白加 ~500 行；已 revert，方向记录在案。
- AVX2 4-lane 浮点对 nbody 小 trip（4/3/2/1）无收益（最多 ~5%），AVX-512 要求 trip≥8 恒 0 —— 所以「加宽」不是 nbody 的答案。

## 5. 下一步

1. 剩余瓶颈：nbody 的 `for i in range(5)` 更新循环仍标量（约 30.6M Ir，占 112M 的 27%），真因是 lowering 临时槽被兄弟循环共用导致 `outside_read` 拒绝向量化 → 槽活跃性/改名。
2. spectral 的 eval_a 整数分母可做递推强度削减（`d += t; t += 1`），可再削一层；但它已持平 Go，优先级低于 nbody。
3. 把 R4b（INLINE_STRDICT）默认化，配合本轮修复重跑基准。

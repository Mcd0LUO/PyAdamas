# R20 nbody position-update 分析：152 Ir/step 的构成与「常量 trip 展开」负结论（2026-12-10）

> 结论：nbody 的 position-update 循环（`for i in range(5): b[i*7+k] += dt*b[i*7+3+k]`）**已经是
> SSE2 2-lane 向量化循环，152 Ir/step（7.60M，占 nbody 16.6%）**。把它的常量 trip=5 展开成
> 直线标量代码在现有后端是 **+358 Ir/step（总 +39.0%）** 的严重退化：展开会绕过 2-lane 向量化，
> 而逐访问的边界/tag 检查与取址无法被消掉。C++（g++ -O2）的 61 Ir/step 来自「完全展开 +
> 无任何检查 + 每更新 4 条指令」。要拿回 ~3M Ir 需要**新机制**（组件轴 SLP 或直线下标守卫提升），
> 不是再加一个展开开关。本文件归档测量与负结论；同轮落地的正向改动是
> 「奇余元素改单 lane 标量体」（保留向量化，只换尾发射），见
> [r20-vect-tail-scalar.md](r20-vect-tail-scalar.md)：nbody Ir **−8.168%**。

## 0. 口径

- 基线：`8bf87e57`（R19 合并），编译器 `build/lead/pyadamas`（Release -O2）。源码
  `bench/compare/nbody.py`，N=50000。
- Ir：`valgrind --tool=callgrind`（3.26，含 `--dump-instr=yes`；逐指令计数与 `objdump -d`
  按「函数内偏移」join 后按段求和）。基线总 Ir **45,912,954**。
- C++ 对照：`bench/compare/nbody.cpp` 用 `g++ -O2 -g`（与 pa 同优化档）编译后同一口径。
- 代码段用 `# 注释 / .loc` 定位到 IR 块（advance_1 的 bb12→bb14 即 posupd 循环），
  段边界用逐指令计数手工切分；每段之和可对回 callgrind 总计（误差 0）。

## 1. posupd 循环的精确构成：152 Ir/step（7,600,000 总 Ir）

| 段 | Ir/step | 说明 |
|---|---|---|
| preheader（`mov $0, jreg` + `jmp`） | 2 | s14=0 |
| 循环头 `cmp $5` + `jl`（每步执行 2 次） | 4 | |
| 向量守卫前奏 | 23 | IV 范围检查 ×2、list kind（`and $-5`）+ len、data ptr、dt splat ×3、`imul i*56` |
| SSE2 2-lane 向量体 2 轮 × 41 | 82 | 每轮 3 组件 × 12 + 5 条循环控制；每更新 6 Ir |
| 中段判定（`lea/cmp/je/jmp`） | 4 | |
| hi-only 奇尾（2-lane 只存高 lane，1 元素） | 37 | R5 尾快路径 |
| **合计** | **152** | 每元素 30.4 Ir |

- 每元素成本：向量体 20.5（2 元素/轮）、奇尾 37（1 元素）、固定摊销（守卫/头/前奏）33/5=6.6。
- 组成比例：向量体 54%、奇尾 24%、守卫+头+前奏 22%。

## 2. C++（g++ -O2）对照：posupd = 61 Ir/step

- callgrind 源码行归因：3 条 `b[i*7+k] += dt*b[i*7+3+k]` 合计 3.05M = **61 Ir/step**。
- gcc 把 trip=5 **完全展开**：每更新 = `movsd v(%r8)` + `mulsd dt` + `addsd b(%r8)`（内存操作数）
  + `movsd 结果` = **4 条**，15 更新 ×4 = 60：无下标检查、无 tag/len 守卫、无循环控制。
- 差距 91/step 的构成（本仓口径）：守卫与固定摊销 33、奇尾 37 vs C++ 12（+25）、
  向量体每更新 6 vs 4（打包 `movsd+unpcklpd` / 散射 store，+18）。
- 注：R19 文档 §2 记「C++ ~91」；本轮按行归因实测 61（j 循环 549 + posupd 61 + 其它 ≈ 621/step，
  与 C++ 总 32.91M/50000=658 一致）。以本次口径为准。

## 3. 负结论 A：常量 trip=5 展开 = +39.0% Ir（per 任务书 §2a/§2b 的假设）

实验（与 `src/opt/unroll.cpp` 展开等价，且不需要改编译器）：在源码层把 posupd 的
`for i in range(5)` 手工展开成 15 条常量下标语句（i→ConstInt、下标折常量、循环消失、
向量化器不再命中），用同一个 `build/lead/pyadamas build -O2` 生成并 callgrind：

| 版本 | 总 Ir | Δ | posupd 段 |
|---|---|---|---|
| 基线 | 45,912,954 | — | 152/step（7.60M） |
| posupd 手工展开（= IR 展开的直接后果） | **63,813,472** | **+17,900,518（+39.0%）** | **510/step**（15 条更新 × 34 Ir） |

- j 循环段（37.80M）逐字节不变，增量 100% 来自 posupd：每更新 34 Ir = 2 次 get + 1 次 set
  × ~10 条（`movq idx` / `imul` / 溢出检查 / list len `cmp` / `jb` / `pa_list_get` 慢路径 /
  data `movq` / `movsd`），再加 4 条 FP。
- 结论：**posupd 不能再按 R18 的「常量 trip 全展开」处理**。任务书里「pos/vel 各 3 元素无法
  向量化 → 展开成直线代码」的前提不成立：它已被 2-lane 向量化；展开成直线是 3.4× 退化。
- 对照：关整条向量化 `PYADAMAS_VECT=0` → **193,963,752 Ir（+322%）**；关奇尾快路径
  `PYADAMAS_VECT_TAIL_FAST=0` → **70,713,141 Ir（+54.0%）**。即现状的向量化+hi 尾已是
  当前后端能力下的局部最优，不能靠「展开/退标量」兑现收益。

## 4. 4-lane AVX2F 为什么帮不到 posupd（代码事实）

- `src/backend/vect_avx2f.cpp:30-32` 只接受 `coef==1`（连续下标）；posupd 是 `coef==7` 跨步
  → 发射器零字节拒绝，回 SSE2 2-lane。
- 即使补上 gather，4 lane 需要 4 次标量 load + 插入（≈8/操作数）、4 次散射 store：
  4 元素轮 ≈ 84 条 vs 现 2-lane 的 2×41=82 条 —— 无收益（与 R18 §2 的结论一致）。

## 5. 可行方向（R21；都需要新机制，不是开关）

1. **组件轴 SLP（最对症，潜在 −4~5M）**：posupd 的 3 个更新在**偏移轴**上连续（x,y 是 16B 连续，
   z 单独；vel 同理）。按「每元素 2-lane 连续 + 1 标量」向量化：每元素 ≈ 9 条
   （`movupd` 载 x/y + `movupd` 载 vx/vy + `mulpd` + `addpd` + `movupd` 存 + z 标量 4），
   5 元素 ≈ 45 + 一次 hoisted 守卫 ≈ 8-10 ⇒ **估 55~70/step**（估算，未实测），
   潜在 −80~95/step ≈ **−4.0~4.8M（nbody −9~10%）**。需要 IR 级 SLP：识别「同一基址、
   同一 coef、off 连续差 1」的访问组，把 map 循环换轴成 2-lane + 标量余数。
2. **展开 + 守卫提升 + 表头缓存（潜在 −2~3M，风险更高）**：展开后先用一次守卫证 len/tag、
   缓存 data ptr/len，让每访问只剩 `movsd`（估 4~5 条/更新）⇒ 估 90~120/step。需要新增
   「直线下标守卫提升」机制（IR 或后端），且要处理 list 长度可能在展开区内变化（本区域无调用
   即可证不变）。
3. 固定开销侧（另一路）：j 循环 4 份「守卫+preheader」= **192/step（21%）** 才是最大固定开销，
   跨循环守卫复用/提升需要 dominance + 失效分析；j 循环 2 个奇尾 2×89（lane0 是已算过的
   dummy，重算）若能保留上次迭代 lane0 状态，估再省 60~80/step（−3~4M）。
4. 小项（不达目标）：posupd/j 循环里 dt 的 3~4 份重复 `load.slot` 做局部 CSE，省 ~4~8/step（~0.4M）。

## 6. 本轮改动与验证

- 本节记录的「常量 trip 展开」否证本身**无代码改动**（未改 `src/`、开关或缓存键）。
- 同轮另有一处正向改动（奇尾单 lane 标量体，压在 2-lane 向量化之上），实测 nbody
  Ir 45,912,565 → 42,162,570（**−8.168%**），其余 11 基准产物逐字节不变；它的开关、
  缓存键、difftest/suite 证据见 [r20-vect-tail-scalar.md](r20-vect-tail-scalar.md)。
- 所有 Ir 为 callgrind 指令数；§5 的 SLP 收益为估算，已标注。

## 7. 越界

- 未碰 `build/lead`；仅用 `build/lead/pyadamas` 做 ir/asm/build 探针。
- 实验产物在 `/tmp/nbp/`（nbody.pa、nbody_u.pa、cg.*），不入库。

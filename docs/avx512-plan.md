# AVX-512 8-lane 整数向量化 —— 可行性评估与实施计划（0.740 起草）

> 状态：**已实现（0.741）**：8-lane 发射器 `backend/vect_avx512.cpp` + 运行时派发；matmul 指令数相对 AVX2 4-lane **再降 34.5%**（10,314,778 → 6,753,545），输出与 AVX2/SSE2/VECT=0 逐字节一致。
> 本文记录实测环境、现有向量化基线、拟改动点与验收口径。

## 1. 实测环境

- CPU：Intel Xeon Gold 6252（Cascade Lake），`/proc/cpuinfo` 支持
  `avx512f avx512bw avx512cd avx512dq avx512vl`；
- 运行时检测已加进 `runtime/rt_list.c`：构造函数写 `pa_cpu_avx512`（AVX512F+BW，
  `PYADAMAS_AVX512=0` 可强制回退；初值 0 = 保守，绝不执行 EVEX 指令）；
- 现有派发链：`pa_cpu_avx2`（4-lane 整数，0.389）→ SSE2 2-lane（浮点/其余）。

## 2. 现有基线（docs/vectorization-coverage.md，0.479 实测）

| 基准 | 向量化路径 | VECT=0 → VECT=1 指令数 |
|---|---|---|
| matmul | AVX2 4-lane（整数 map/reduction） | 76,381,175 → **10,291,764（−86.5%）** |
| spectral_norm | SSE2 2-lane | 234,860,891 → 94,916,852（−59.6%） |
| sieve | SSE2 2-lane | 33,044,332 → 15,910,760（−51.9%） |
| nbody | SSE2 2-lane | 199,420,323 → 109,319,750（−45.2%） |
| mandelbrot | masked | 69,589,634 → 44,359,636（−36.3%） |

## 3. 为什么先做整数 8-lane

- 4-lane 发射器（`backend/vect_avx2.cpp`，383 行）只覆盖整数 map/reduction；
  8-lane 是同一份 `Avx2Step` 计划的宽度参数化，语义不变（模 2^64 加法/乘法可
  任意分组，逐位一致）；
- 浮点 reduction 必须保序（逐位一致），不能加宽；浮点 map 可以，但当前
  基准里收益面小，放到 integer 之后；
- 寄存器复用：zmm0-15 与 xmm/ymm0-15 是同一物理寄存器，现有分配器不用改；
  scratch 用 `seq1/seq2/hscr` 的 zmm 视图；
- AVX512DQ 提供 8×64 `vpmullq`，乘法不用再合成 pmuludq 序列（指令数再降）；
  AVX512F 提供 `vpsraq` 算术右移（整除/取模可直接移位）。

## 4. 拟改动（预计 1–2 轮）

1. `backend/vect_avx512.cpp`：由 `vect_avx2.cpp` 泛化出 8-lane 发射器：
   - 装载/写出 64 字节：`vmovupd zmm`；coef>1 跨步仍退回 AVX2/SSE2；
   - 广播 `vpbroadcastq %xmm, %zmm`；jvec `[j..j+7]` 用两段 ymm + `vinserti64x4`；
   - Div/Mod 用 `vpsraq`（AVX512F）；Mul 用 `vpmullq`（AVX512DQ，需在检测里加 DQ）；
   - 出口折叠：`vextracti64x4` → `vpaddq` → 现有 4-lane 折半/SSE2 水平求和；
   - 派发：`cmpl $0, pa_cpu_avx512(%rip); je <AVX2 入口>`；8-lane 不足 8 个元素同样跳 AVX2；
2. `opt/vect_planner_loop.cpp`：发射顺序 AVX512 → AVX2 → SSE2；两个 join 标签；
3. `tools/gen`? 不需要：派发字节在 runtime。

## 5. 验收

- `PYADAMAS_AVX512=0 vs 默认` 输出逐字节一致（套件 + difftest + 12 基准）；
- matmul 汇编含 `zmm` 且无 SIGILL（本机支持）；`PYADAMAS_AVX512=0` 走 AVX2 路径；
- `perf stat -e instructions:u`：matmul 期望再降（估计 −20~40%，以实测为准）；
- 非 AVX512 机器：派发读 0 → 不执行任何 EVEX 指令（同 AVX2 的保守初值口径）。

## 6. 落地结果（0.741 实测）

| 项目 | 数值 |
|---|---|
| matmul 指令数（AVX-512 8-lane，默认） | **6,753,545** |
| matmul 指令数（AVX2 4-lane，`PYADAMAS_AVX512=0`） | 10,314,778 |
| 相对 AVX2 再降 | **−34.5%** |
| 相对 VECT=0（76,381,175）累计 | −91.2% |
| 输出一致性 | AVX512 / AVX2 / SSE2 / VECT=0 四种运行 md5 全同 |

实现要点：

- `src/backend/vect_avx512.cpp`：同一份 `VAvx2Ctx` 计划，宽度 8；`vmovupd zmm` 64B 装载/写出、
  `vpbroadcastq` 广播、`vpmuludq` 合成 64 位乘法、`vpsrad/vpshufd/vpsllq/vpsrlq/vporq` 做
  2 的幂除法、`vpaddq` 归约；出口 `vextracti64x4` + `vpaddq` → `vextracti128` + `vpaddq`
  折成 2 lane，复用 SSE2 水平求和（与标量逐位一致）。
- 派发链：`cmpl $0, pa_cpu_avx512` → 0 或不足 8 个元素 → AVX2 4-lane 入口（再判 `pa_cpu_avx2`）
  → SSE2 2-lane。非 AVX-512 机器不执行任何 EVEX 指令。
- 开关：编译期 / 运行期 `PYADAMAS_AVX512=0` 都回退 AVX2。
- 本轮只支持「coef==1 的连续装载/写出 + 无归纳变量 j 物化」子集（即 matmul 形状），
  其余形状自动回退；浮点路径不变（归约必须保序）。
- 闸门：`checkall.sh` 新增 `avx512_vect` 步骤（默认 vs AVX512=0：输出一致 + 指令数更少；
  CPU 无 AVX512 时只校验回退输出一致）。

## 7. 浮点 map 8-lane（0.748 落地）

整数 8-lane 之后补上**纯浮点 map**：`out[i] = xs[i] * a + b` 这类逐元素映射，
8 lane 与 2-lane/标量逐位一致（IEEE 运算逐元素独立；浮点归约仍只在 SSE2 2-lane 保序）。

| 项目 | 数值 |
|---|---|
| `tests/run/avx512f_map.py` 指令数（默认 AVX-512F） | **3,709,103** |
| 同用例（`PYADAMAS_AVX512=0`，SSE2 2-lane） | 4,459,547 |
| 降幅 | **−16.8%** |
| 输出一致性 | 与 2-lane/标量逐字节一致 |

范围：只接受 Load / 浮点 Add/Sub/Mul/Div / MapStore，且无归约、无 Cmp、无跨步、
无重复地址写；其余形状自动回退。派发链仍 `pa_cpu_avx512` → `vzeroupper` → 公共出口。
闸门 `avx512_vect` 已把该用例纳入（输出一致 + 有 AVX512 时指令数更少）。

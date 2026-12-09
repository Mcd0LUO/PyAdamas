# 30 — R2b 默认化评估：`PYADAMAS_BCE` 默认开的收益与风险（2026-12-09）

> 结论先行：**当前实现不值得默认开，建议维持 opt-in（默认关）**。语义面是干净的：flag-on 全闸门
> 全绿（suite 761/0、difftest 692/0、bench-12x4 48/48 逐字节一致）、失败路径与 ASan 全部一致。
> 阻断在性能面，且不是「收益不够大」而是**新命中形状反而变慢**：
> - `matmul`：flag-on 下 R2b 新版本化内层循环，**通用向量化丢失**（asm 里 `vpmuludq`/`vpaddq` 消失）——
>   Ir **10.60M → 58.42M（+451%）**，墙钟 **12.1 → 28.7 ms（约 2×，配对中位 +96%）**；
> - `nqueens`：扩展路径拒掉了 `coeff=−1` 形态（`d2[row-c+n]`），而 ext 开启时**旧 `±1` 版本化被整体绕过**
>   （flag-off 的 IR 有 `ilv.guard`，flag-on 没有）→ Ir **299.70M → 331.24M（+10.53%）**；
> - `nbody` 是唯一稳定收益：Ir **209.74M → 189.94M（−9.44%）**，但**墙钟不缩**（31 轮配对中位 +4.1%；
>   同源放大 N=200000 的 15 轮配对中位 +0.18%）——省掉的是预测良好的边界检查分支，不在关键路径上；
> - 语料面**零变化**：`bench/realistic` 6 例 + `bench/daily` 23 例共 29 例 asm 与 flag-off **逐字节相同**（0 收益、0 风险）。
>
> 即：不满足 `docs/experiment-switches.md` 默认化判据的第 2 条（命中即纯赢）与第 3 条（语料净收益）；
> 第 1 条（语义安全）满足。默认化前必须先修 §8 的 (a)(b) 两处，并按同一判据复评。

## 0. 判据（沿用 `docs/experiment-switches.md` §2 / 27、28 号文档）

1. **语义安全**：全闸门绿、失败路径与 flag-off 逐字节一致；
2. **命中即纯赢**：flag-on 不得让任何形状变慢（命中形状应更快、未命中应零成本）；
3. **语料收益**：日常/真实语料要有越过噪声带的净收益，而不只是单点经典基准。

本评估：1 满足；**2 不满足**（matmul +451% Ir / ×2 墙钟，nqueens +10.5% Ir）；**3 不满足**（语料 asm 全同，净收益 0）。

## 1. 环境与口径

| 项 | 值 |
|---|---|
| 编译器 | 主树预编译 `build/lead/pyadamas` 0.952（基线 `5ccc3910`，P8 已合入）；**本评估未构建编译器** |
| 机器 | Xeon Gold 6252 @ 2.10GHz（实测 CPU MHz 在 1000–2100 间浮动）；cpuset 24-47,72-95（48 可用核） |
| 多租户负载 | 测量期间 1min loadavg **8.3–11.3**（其它代理/租户在跑；墙钟噪声大，见 §4） |
| perf | `perf_event_paranoid=4`、无 CAP_PERFMON → `instructions:u` 不可用；checkall 的 perf/avx512/vect 三闸门 SKIP（环境限制，非回归） |
| Ir | `valgrind --tool=callgrind`（同二进制重复跑 Ir 确定，不受负载影响） |
| 墙钟 | 绑核（CPU 47）+ 交替 A/B + 配对统计；min-of-7 与 31 轮配对中位；同源放大用例（nbody N=200000）单独注明 |
| 产物/输出 | flag-off 与 flag-on 两侧同源同编译器，仅切 `PYADAMAS_BCE`；两侧输出逐字节比对（全部 SAME） |

基线自检：`bench/compare/wordfreq.py` flag-off 实测 **221,890,710 Ir**，与 28 号文档的 221.89M 一致；
`nbody` N=50000 flag-off **209,741,568 Ir**（29 号文档 N=2000 实测 8.72M × 25 ≈ 218M，同量级，差在固定开销/树版本）；
Δ 与 P8 报告的 −9.1%（N=2000）一致（本轮 −9.44%）。

## 2. flag-off 不变性与实现口径（本分支未改代码）

- 本评估分支**只新增本文档 + 索引一行**，未改编译器源码/默认值/CHANGELOG。flag-off 即当前默认，产物与基线逐字节相同（同编译器、同源码）。
- `PYADAMAS_BCE` 的读取在 `src/opt/intloop_bce.cpp:bce_ext_on()`（编译期一次），只放宽既有 `version_bounds_affine` 的三条限制；
  **依赖 `PYADAMAS_LOOP_OPT` bit1**：`LOOP_OPT=0` 时 BCE 完全惰性（实测 matmul asm 逐字节相同）；`-O0/-O1` 不进入该 pass（`-O1` asm 相同），只有 `-O2/-O3` 受影响。
- 缓存键：`PYADAMAS_BCE` 在 `src/driver/build_cache.cpp` 的 presence 列表里（设置时才把名字和值折进 cg 串）；默认 flip 依赖重建编译器的 build-id 兜底（§7.2）。
- 逃生口：`PYADAMAS_BCE=0` 的 asm 与未设置**逐字节相同**（实测 nbody）。

## 3. 指令数（callgrind Ir，-O2，全 N，`PROGRAM TOTALS`）

| 用例 | N | off Ir | on Ir | Δ | 判定 |
|---|---:|---:|---:|---:|---|
| `bench/compare/nbody.py` | 50000 | 209,741,568 | 189,942,111 | **−9.44%** | 唯一稳定收益 |
| `bench/compare/spectral_norm.py` | 600 | 313,847,653 | 313,847,658 | +5（≈0） | asm 相同，噪声 |
| `bench/compare/nqueens.py` | 12 | 299,697,789 | 331,243,251 | **+10.53%** | 旧版本化被绕过 |
| `bench/compare/matmul.py` | 120 | 10,602,564 | 58,424,084 | **+451.04%** | 向量化丢失（硬负） |
| `bench/compare/fannkuch.py` | — | 35,032,539 | 35,820,310 | **+2.25%** | 小幅变慢 |
| `bench/compare/binary_trees.py` | 12 | 6,495,920 | 同 asm | 0 | — |
| `bench/compare/collatz.py` | 50000 | 64,866,436 | 同 asm | 0 | — |
| `bench/compare/fib.py` | 32 | 116,645,078 | 同 asm | 0 | — |
| `bench/compare/mandelbrot.py` | 350 | 44,184,385 | 同 asm | 0 | — |
| `bench/compare/fasta.py` | — | 5,399,860 | 同 asm | 0 | — |
| `bench/compare/sieve.py` | — | 16,796,684 | 同 asm | 0 | — |
| `bench/compare/wordfreq.py` | — | 221,890,710 | 同 asm | 0 | — |

12 个经典基准里 **4/12 产物变化**（nbody、nqueens、matmul、fannkuch），**8/12 asm 逐字节相同**。
asm 相同的用例代码逐字节一致 ⇒ Ir 必然同值（表中「同 asm」不重复跑 on 侧，off 侧数值可复现）。

### 3.1 matmul：克隆挤掉向量化（根因链）

1. `matmul` 内层 `for j in range(N): c[i*N+j] += aik*b[k*N+j]`：**2 个检查型访问**（c 写 + b 读），bound `N` 是运行期值（模块级全局）。
2. 旧路径注释明确用「运行期 bound 时候选数 ≥3」把 matmul 形态挡在外面（`src/opt/intloop_bce.cpp`：
   「运行时 bound 未知，保守要求候选数>=3（matmul 内循环形态）。宁保守跳过」）；**R2b 扩展把该门槛降到 ≥2**，matmul 因此进入版本化。
3. IR 证据：flag-on 的 `run_2` 出现 `bb25 (ilv.guard)` + 克隆块；asm 证据：`xmm/ymm` 行 **50 → 3**，`vpmuludq`/`vpaddq` 各 6 条 **→ 0**。
4. 执行的是**标量克隆**：flag-on Ir 58,424,084 与 `PYADAMAS_VECT=0 PYADAMAS_BCE=1` 的 58,424,087 相等（差 3 条为加载器噪声；同法对照 spectral 两侧也差 5 条）；
   对照 `PYADAMAS_VECT=0`（无 BCE）为 76,528,933（克隆比标量检查循环省 23.7%，但比向量化差 5.5×）。
5. 即：BCE 的守卫/克隆插入后，-O2 通用向量化不再命中该内层循环；克隆本身正确（见 §6 越界回退探针），但性能上是「用 5.5× 的指令数换掉守卫分支」。

### 3.2 nqueens：扩展不接受 `coeff=−1`，同时旧路径被绕过

- `place` 的 `for c in range(n)` 体内 `d2[row-c+n]` 是 `coeff=−1` 仿射：旧路径（flag-off）接受并做版本化；
  扩展路径的 `affine2` 只认 `coeff>=0`，且 ext 开启后**不再走旧 `±1` 分析**（29 号文档原话「旧 coeff=−1 形态在扩展开启时不再版本化（保守）」）。
- IR 证据：flag-off 的 `place` 有 `ilv.guard` 守卫链（30 块），flag-on 没有（11 块）；asm 行数 1922 → 1633。
- 后果：flag-on 下 nqueens **丢掉一个原本存在的优化** → Ir +10.53%。语义正确（输出与 CPython 一致）。

### 3.3 nbody：Ir 收益来自边界检查分支

callgrind `--cache-sim=yes --branch-sim=yes`：

| 指标 | off | on | Δ |
|---|---:|---:|---:|
| Ir | 209,741,603 | 189,942,146 | −9.44% |
| 分支数 Bc | 24,816,979 | 13,567,094 | **−45.3%** |
| 分支错预测 Bcm | 605,242 | 405,119 | −33.1% |
| 数据读 Dr | 102,731,029 | 103,031,191 | +0.3% |
| 数据写 Dw | 30,537,644 | 34,987,718 | **+14.6%** |

即 R2b 省掉的是 1125 万条边界分支（对应约 1980 万条指令；外加克隆带来的额外栈写）；墙钟没有同比例收益（§4），
说明这些指令在 nbody 的 FP 依赖链（sqrt/div）上本来就被乱序执行吸收。

## 4. 墙钟（-O2，交替 A/B，绑核 CPU 47；loadavg 8.3）

31 轮配对（奇数轮 off→on，偶数轮 on→off），`min` 为 31 个样本最小值；
**配对中位**是每轮 on/off 比值的中位数（对多租户负载更稳）：

| 用例 | off min | on min | Δmin | 配对中位 Δ | 备注 |
|---|---:|---:|---:|---:|---|
| nbody | 44.14 ms | 45.75 ms | +3.65% | **+4.12%** | Ir −9.4% 不落地 |
| spectral_norm | 62.23 ms | 60.00 ms | −3.59% | +1.77% | asm 相同（噪声对照） |
| nqueens | 112.13 ms | 109.90 ms | −1.99% | +1.94% | Ir +10.5% |
| collatz | 34.81 ms | 36.59 ms | +5.11% | +0.88% | asm 相同（对照） |
| mandelbrot | 28.71 ms | 30.37 ms | +5.81% | −2.13% | asm 相同（对照） |
| fib | 35.23 ms | 35.62 ms | +1.11% | −1.18% | asm 相同（对照） |
| binary_trees | 11.47 ms | 13.41 ms | +16.86% | +2.58% | asm 相同（对照） |
| **matmul** | 12.14 ms | 28.68 ms | **+136.37%** | **+96.29%** | 向量化丢失，硬负 |
| fannkuch | 20.05 ms | 26.32 ms | +31.27% | +0.17% | Ir +2.25% |

- 严格 min-of-7（首轮）同向：matmul **+116.3%**、nbody −2.6%、其余在 ±7% 内；多轮重复下 matmul 配对中位
  分别为 +114.8%/+99.6%/+96.3%——**约 2× 变慢是唯一稳定的大信号**。
- 噪声带（关键）：五例 asm 逐字节相同的对照（spectral/collatz/mandelbrot/fib/binary_trees）配对中位在
  **−2.13% … +2.58%**；min-of-7 的对照偏差可达 **±6.8%**（首轮）甚至 ±16.9%（min-of-31，binary_trees）——
  **负载 8–11 下 min 不可靠，决策以 Ir + 配对中位为准**。
- 同源放大对照（`nbody` N=200000，15 轮配对）：off min 149.02 ms vs on min 151.33 ms，**配对中位 +0.18%**。
  小 N（50k）的 +4.1% 略超对照噪声带、放大 N 后归零，只判「**无可复现墙钟收益**」，不判「显著变慢」。

## 5. 全闸门（flag-on，`--no-build`，主树 `build/lead/pyadamas`）

quick（`PYADAMAS_BCE=1 bash tools/checkall.sh --no-build --quick`，TOTAL 1:35.74，**结果：全部通过**）：

| 闸门 | 结果 | 备注 |
|---|---|---|
| suite | PASS 231 ran ok / 0 失败 | quick.list 子集；modules/fail/strict 全跑 |
| difftest | PASS 163 用例 / 0 不一致 | -O0 vs -O2（两侧都 flag-on） |
| check_size / binary_size | PASS | intloop_bce.cpp 1315 行仍在 ALLOW_FILES |
| win64_target | PASS | asm 8 + COFF 3 + wine 实跑 12，输出一致 |
| avx512_vect | SKIP | 本机 perf 不可用（环境限制） |
| mn_skeleton | PASS | |

full（`PYADAMAS_BCE=1 bash tools/checkall.sh --no-build --full`，**结果：全部通过**）：

| 闸门 | 结果 | 备注 |
|---|---|---|
| suite | PASS **761 ran ok / 0 失败** | 全量 |
| difftest | PASS **692 用例 / 0 不一致** | 全量 |
| check_size / binary_size | PASS | |
| win64_target | PASS | |
| cache_key | PASS 14.94 s | 脚本会消毒外部 `PYADAMAS_*`，flag-on 外部环境不影响判定 |
| bench-12x4 | PASS **48/48 逐字节一致** | 12 基准 × 4 优化档输出与 CPython 一致 |
| git-status | PASS 0 项变更 | |
| avx512_vect / vect-variants / perf-baseline | SKIP | `perf_event_paranoid=4` 环境限制 |

独立 difftest（任务指定命令）：`PYADAMAS_BCE=1 bash tools/difftest.sh build/lead/pyadamas` → **692/0**。

## 6. 失败路径与语义钉子（flag-on vs flag-off vs CPython）

| 探针/用例 | 覆盖 | 结果 |
|---|---|---|
| `tests/run/bce_affine.py`（flag on/off/CPython） | R2b 语义回归：coeff=7、float kind 合并、非零 IV 初值、守卫失败回退、越界/负下标 | 三者输出逐字节 SAME、rc 0 |
| `44_bounds_elim` `51_bounds_versioning` `420_loop_opt_copy_slot_bce` `43_indexing` `200_float_index_store` `203_bound_argument_inference` `206_list_store_kind` `293_intloop` `245_regressions` | 边界检查/版本化/float 索引/联动用例 | 10 例 off/on 输出 SAME，且与 CPython 一致 |
| matmul 形态越界变体（`b` 少 1 元素 / `c` 少 1 元素，运行期触发越界） | 已版本化循环的守卫失败回退 | off==on，均在 `run` 第 24 行抛 IndexError（与 CPython 语义一致；traceback 帧名差异是既有行为） |
| ASan 抽 2 例（`--asan -O1`：bce_affine、nbody） | UAF/越界 | off/on 均 **0 条 AddressSanitizer 错误**、输出 SAME |
| `PYADAMAS_BCE=0` vs 未设置 | 逃生口 | asm 逐字节相同 |
| `PYADAMAS_LOOP_OPT=0` / `-O1` | 门控依赖 | BCE 惰性（asm 相同） |

## 7. 默认化影响面与风险

### 7.1 产物影响面（-O2，全语料 asm 对比）

| 语料 | 用例数 | asm 变化 | 说明 |
|---|---:|---:|---|
| `bench/compare/*.py`（12 经典基准） | 12 | **4**（nbody/nqueens/matmul/fannkuch） | 其余 8 例逐字节相同 |
| `bench/realistic/*.py` | 6 | **0** | 全部逐字节相同 |
| `bench/daily/*.py` | 23 | **0** | 全部逐字节相同 |
| `tests/run/*.py` | 693 | **10**（681 SAME，2 例 SKIP） | 10 例含 5 个 SIMD/向量化用例 + `293_intloop`、`344_vect`、`04_containers`、`204_list_buf_pool`、`bce_affine`；2 例需 LANG_GAPS 门控未纳入 |

产物体积：nbody **+8,264 B**、nqueens −32 B、matmul +8 B、fannkuch +8 B、spectral/其余 0。
编译时间：同源单模块 `--rebuild` nbody off 96–124 ms vs on 116–122 ms（同量级，无可见影响）。

### 7.2 缓存键：默认切换 = 全量 modcache 一次性失效

- 现状：`PYADAMAS_BCE` 只在环境变量被设置时进 cg 串（`build_cache.cpp` presence 循环）；默认翻转必须重建编译器，
  `toolchain_id()` 的 exe build-id 变化 → **modcache 全部 miss 一次**。
- 本机实测：主树 `build/lead/modcache` **约 450–473 条 / 194 MB**（计数随并发构建变化）；单模块冷编约 **130 ms**（3 次 130/142/128 ms）
  → 全量一次性重编 **≈60 s 单线程**（并行首跑更短）。这是**预期的一次性代价**：新旧产物语义等价（版本化/回退均保守），不会残留错值命中。
- **但** `PYADAMAS_TOOLCHAIN_ID` 覆盖身份时（直接 `return env:<id>`，不含 build-id），默认切换不会自动失效 → 会命中旧默认关的产物。
  当前表现是「静默失去优化」而非错值，但按 28 号文档 §7.1 的同一纪律，默认化时应把**有效模式**显式折进键（如 `|bce:on`）。

### 7.3 默认化改动清单（lead；本评估分支一处未改）

1. `src/opt/intloop_bce.cpp`：`bce_ext_on()` 默认 true、`=0` 逃生口（并更新注释）；
2. `tools/config_registry.def`：`PYADAMAS_BCE` 默认列 `off` → `on`；
3. `src/driver/build_cache.cpp`：把有效模式显式折进 `toolchain_id`（可选，见 §7.2）；
4. `tests/cache_key_test.sh`：`flip_value` 里 `PYADAMAS_BCE) echo 1` 改为 `echo 0`（默认开后翻转侧）；
5. `docs/experiment-switches.md`：BCE 目前只在 `tools/config_registry.def` 登记、未进结账表；默认化时应补一行结论（当前判据下应写「保持 opt-in」）；`docs/index.md` 已加本文索引。

### 7.4 风险（按重要性）

1. **matmul 形态（≥2 个检查型访问的运行期 bound 纯算术内层循环）丢失向量化**：Ir +451%、墙钟 ×2。
   这是默认 ON 的硬阻断——任何会被 -O2 向量化的此类循环都可能从 4-lane 掉到标量克隆；`tests/run` 里 5 个 SIMD/向量化用例的 asm 也发生了变化，说明影响面不止一个基准。
2. **`coeff=−1` 循环丢旧版本化**（nqueens +10.53% Ir）：ext 开启时旧 `±1` 分析不再执行，属于「开关一开就丢已有优化」。
3. **nbody 的 Ir 收益不落地到墙钟**：三种口径（min-of-7、31 轮配对、N=200000 放大）均未测到可复现的墙钟收益。
4. **语料净收益 0**：daily/realistic 29 例 asm 全同；默认化只影响经典基准。
5. modcache 一次性失效 ~60 s / 194 MB（§7.2）。
6. fannkuch +2.25% Ir（小幅，墙钟未分辨）。

## 8. 建议与前置修复（若将来重评）

**建议：维持 opt-in（默认关）**，本轮不默认化。理由即 §0 判据 2、3 两条不满足；语义安全不构成阻断。

若要重新评估默认化，先做两处独立可验证的修复：

(a) **恢复运行期 bound 纯算术循环的候选门槛 ≥3**（即旧路径口径；源码注释本来就写明 ≥3 是为了避开 matmul 形态），
    预计 matmul 退出版本化、恢复 10.60M Ir 与 4-lane 向量化。验证方法：matmul asm 与 flag-off 逐字节相同、Ir 相等，
    同时用 nbody（常量 bound 5、24 候选）确认收益保留。

(b) **ext 分析失败时回退旧分析**（或让 ext 支持 `coeff=−1`），保住 `coeff=−1` 循环的旧版本化，
    预计 nqueens 回到 299.70M Ir（Δ≈0）。

修复后复评的额外门槛：①12 经典基准无一变慢（matmul/fannkuch/nqueens 全中性或更快）；
②日常/真实语料至少出现正向 asm 变化且有 ≥2% 的墙钟证据（当前 0 变化，按 BORROW_OPT 先例不足以默认化）；
③nbody 一类收益需在 ≥100 ms 的真实负载上测到墙钟 ≥2%，而不只是 Ir。

## 9. 未验证与负结论

- **未验证**：`-O3` 下全语料的 asm 影响面（只做了 matmul -O3 A/B：off 19–23 ms vs on 37 ms，同向变慢）；
  Win64 目标 flag-on 的**性能**（checkall win64 闸门已验证可用性/输出一致）；非本机 CPU 的墙钟；
  `bench/daily`/`realistic` 之外的更大真实语料（asm 扫描只覆盖仓库内语料）。
- **perf 不可用**：本机只有 callgrind Ir + cache/branch 模拟，无 `instructions:u` 交叉验证；墙钟受多租户负载 8–11 影响，
  只有 ≥2× 的效应（matmul）能稳定分辨，±3% 内的差异不可判决。
- **负结论**：当前 R2b 实现不满足「命中即纯赢」与「语料收益」两条默认化判据——matmul 新命中形状变慢约 2×（向量化丢失），
  nqueens 因旧版本化被绕过 +10.5% Ir，唯一收益 nbody 仅体现为 Ir −9.4% 且墙钟不缩。**结论：保持 opt-in，先修 §8(a)(b) 再谈默认化。**

## 10. 复现命令

```bash
# 环境：主树 build/lead/pyadamas（0.952，基线 5ccc3910）；不构建编译器
W=/src/luo-proj/pyadamas; BIN=$W/build/lead/pyadamas

# 1) 同源编译 A/B（两侧独立 cache，输出逐字节比对）
for c in nbody spectral_norm nqueens collatz mandelbrot fib binary_trees matmul fannkuch; do
  env -u PYADAMAS_BCE PYADAMAS_CACHE_DIR=/tmp/ab/co $BIN build -O2 --rebuild bench/compare/$c.py -o /tmp/ab/${c}_off
  PYADAMAS_BCE=1      PYADAMAS_CACHE_DIR=/tmp/ab/cn $BIN build -O2 --rebuild bench/compare/$c.py -o /tmp/ab/${c}_on
  diff <(/tmp/ab/${c}_off) <(/tmp/ab/${c}_on) || echo "DIFF $c"
done

# 2) callgrind Ir（同 N；PROGRAM TOTALS 行）
valgrind --tool=callgrind --callgrind-out-file=/tmp/ab/nbody.off.cg -q /tmp/ab/nbody_off >/dev/null
valgrind --tool=callgrind --callgrind-out-file=/tmp/ab/nbody.on.cg  -q /tmp/ab/nbody_on  >/dev/null
grep -m1 '^summary:' /tmp/ab/nbody.off.cg /tmp/ab/nbody.on.cg

# 3) 墙钟 A/B（交替 + 绑核；min-of-7 与 31 轮配对中位）
CPU=$(awk '/Cpus_allowed_list/ {print $2}' /proc/self/status | tr ',' '\n' | head -1 | cut -d- -f1)
for c in nbody matmul; do for rep in $(seq 1 31); do
  if [ $((rep % 2)) -eq 1 ]; then order='off on'; else order='on off'; fi
  for s in $order; do s0=$(date +%s%N); taskset -c $CPU /tmp/ab/${c}_$s >/dev/null; e0=$(date +%s%N); echo "$c $s $(( (e0-s0)/1000 ))"; done
done; done

# 4) 闸门（flag-on；--no-build 跳过编译器构建；SUITE_BUILD_DIR 放 /tmp 不污染仓库）
PYADAMAS_BCE=1 PYADAMAS_BIN=$BIN SUITE_BUILD_DIR=/tmp/gfix PYADAMAS_TEST_JOBS=12 bash tools/checkall.sh --no-build --quick
PYADAMAS_BCE=1 PYADAMAS_BIN=$BIN SUITE_BUILD_DIR=/tmp/gfix PYADAMAS_TEST_JOBS=12 bash tools/checkall.sh --no-build --full
PYADAMAS_BCE=1 bash tools/difftest.sh $BIN

# 5) 失败路径 / ASan
PYADAMAS_BCE=1 $BIN build -O2 bench/compare/nbody.py -o /tmp/ab/nbody_on
/tmp/ab/nbody_on; PYADAMAS_BCE=0 $BIN build -O2 bench/compare/nbody.py -o /tmp/ab/nbody_bce0
PYADAMAS_BCE=1 $BIN build --asan -O1 tests/run/bce_affine.py -o /tmp/ab/smoke
ASAN_OPTIONS=detect_leaks=0 /tmp/ab/smoke

# 6) 影响面扫描：逐用例 asm 对比（12 基准 + realistic + daily + tests/run）
for f in bench/compare/*.py bench/realistic/*.py bench/daily/*.py; do
  env -u PYADAMAS_BCE $BIN asm -O2 $f > /tmp/ab/a.s 2>/dev/null; PYADAMAS_BCE=1 $BIN asm -O2 $f > /tmp/ab/b.s 2>/dev/null
  cmp -s /tmp/ab/a.s /tmp/ab/b.s || echo "DIFF $f"
done
```

## 11. 数据存放

原始数据在 `/tmp/r2beval/`（不随分支提交）：`bin/`（两侧产物）、`cg/`（callgrind 输出，含 cache/branch sim）、
`ab/*.pairs`、`ab2/*.pairs`、`ab3/*.pairs`（墙钟原始样本）、`log/`（quick/full/difftest/asm 扫描日志）、
`scan/`、`tscan/`（asm 影响面扫描）、`probe_guard*.py`、`src/matmul_short*.py`（越界/回退探针）。

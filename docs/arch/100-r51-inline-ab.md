# 100 — R51/perf1：生产 -O2 内联链隔离 A/B（`PYADAMAS_NO_INLINE`；spectral_norm ×3.89、collatz ×1.078，其余 16 例中性）

> 主题：R50 的 `-O0` 口径 A/B 被 ±1% 噪声主导，无法判内联链（`inline#1 → rewrite_direct_calls →
> inline#2`，`src/opt/opt.cpp`）在生产 `-O2` 的真实收益。本报告给「默认开内联链 vs 关」的
> 隔离生产口径 A/B，并给出 `PYADAMAS_INLINE_OPT=1` 参照。
> 结论：**内联链在 benchmarks 上不是普遍杠杆** —— 12 基准里 8 例两侧产物逐字节相同；
> 真收益集中在「热循环里调用小函数」：`spectral_norm` 关内联后 **Ir ×8.25 / 墙钟 ×3.89**、
> `collatz` 墙钟 **×1.078**（Ir 仅 +1.06%）。realistic 6 例中性偏小回退（≤1.5%）。
> 参照 `INLINE_OPT=1` 只有 `fib` 稳定 −7.5%（self_unroll），其余 ±0.5% 噪声。

## 0 口径

- 编译器：私有构建 `/src/luo-proj/.wt/p421-perf1/build/perf1`（worktree `p421-perf1`，
  基 master `6ba6bf5e`；未碰主仓 `build/lead`）。
- 开关：`PYADAMAS_NO_INLINE=1`（默认关）只跳过内联链三段，其余 pass 顺序/判据不变；
  已进 `src/driver/build_cache.cpp` 缓存键 + `tools/config_registry.def` 登记；
  默认（未设）产物逐字节不变。
- 程序：12 classic（`bench/compare`）+ 6 realistic（`bench/realistic`），全部 `-O2 --rebuild`，
  三侧（base/noinline/inlineopt）各自独立 `PYADAMAS_CACHE_DIR`。
- 墙钟：`tools/pin_ab.py`（auto 选空闲核 + taskset 绑核 + ABBA 轮转 + 逐轮配对比值），
  15 轮主窗口（loadavg 10.20→6.21）、31 轮逆序复核窗口（key 例，loadavg 4.67→4.70）；
  机器 2×Xeon Gold 6252 / cpuset 24-47,72-95 / governor=powersave（绝对数不可跨机比，比值配对）。
- Ir：`valgrind --tool=callgrind`；分支/缓存事件 `--branch-sim=yes --cache-sim=yes`。
- 判据：`RATIO NOINLINE/BASE <1` = 关内联更快；噪声带由 A/A 对照（两侧同一二进制）标定。

## 1 默认零差异证据

- 默认 `-O2` asm vs master `build/lead/pyadamas`：12 基准 + tests/run 均匀抽样 20 例，**32/32 逐字节相同**
  （两侧独立 modcache，同一源路径）。
- 12 基准 `build -O2 --rebuild` 可执行文件 md5 vs master 构建：**12/12 逐字节相同**。
- `--merge --plan`（基 `6ba6bf5e`）：改动面 src/ 命中 T0+T1（difftest 全量 + bench-12x4），
  T2/T3/T4 不命中，T5 显式全量。

## 2 A/B 结果（主窗口 15 轮，配对中位；单位 ms，min/med）

| 基准 | 默认 min/med | NO_INLINE min/med | NOI/BASE 配对 med [p25,p75] | 31 轮复核 | Ir Δ | INLINE_OPT/BASE |
|---|---|---|---|---|---|---|
| binary_trees | 3.44/4.87 | 3.43/4.84 | 0.9999 [0.969,1.032] | 1.0030 | **+3.05%** | 1.0037 [0.986,1.019] |
| collatz | 12.87/13.78 | 13.79/14.92 | **1.0779 [1.071,1.087]** | **1.0782** | +1.06% | 1.0037 |
| fannkuch | 5.27/5.51 | 5.33/5.49 | 0.9965（A/A） | — | +0.00% | 1.0045 |
| fasta | 3.27/4.85 | 3.29/4.85 | 1.0052（A/A） | — | +0.00% | 0.9966 |
| fib | 14.48/14.88 | 14.56/14.83 | 0.9978（A/A） | 0.9976 | +0.00% | **0.9244 [0.909,0.950]**（w2 0.9254） |
| mandelbrot | 11.12/11.15 | 10.39/11.18 | 1.0018（A/A） | — | +0.00% | 1.0040 |
| matmul | 4.38/5.02 | 4.82/5.03 | 1.0055 [0.999,1.029] | 1.0007 | −0.00% | 1.0021 |
| nbody | 7.35/7.86 | 7.03/7.83 | 0.9960（A/A） | — | +0.00% | 0.9998 |
| nqueens | 39.42/39.59 | 39.39/39.55 | 0.9985（A/A） | 1.0005 | +0.00% | 0.9997 |
| sieve | 5.36/5.63 | 5.46/5.59 | 0.9960（A/A） | — | +0.00% | 1.0040 |
| spectral_norm | 13.31/13.45 | 52.11/52.21 | **3.8892 [3.877,3.904]** | **3.8971** | **+725.22%** | 0.9959 |
| wordfreq | 13.52/13.72 | 13.59/13.68 | 0.9978（A/A） | 0.9999 | +0.00% | 0.9982 |

（A/A = 该例 noinline 与默认可执行文件逐字节相同，比值即纯噪声参照：0.9965–1.0052。）

| realistic | 默认 min/med | NO_INLINE min/med | NOI/BASE 配对 med [p25,p75] | 31 轮复核 | Ir Δ |
|---|---|---|---|---|---|
| dict_wordfreq | 109.64/111.24 | 108.35/109.65 | 0.9849 [0.975,0.993] | 0.9965 | +0.05% |
| obj_dispatch | 142.30/143.43 | 142.33/142.73 | 0.9959 [0.994,0.997] | 0.9970 | +0.00% |
| queue_sim | 32.92/33.10 | 32.29/32.99 | 0.9975（A/A） | — | +0.00% |
| rec_memo | 236.42/237.25 | 236.55/237.19 | 0.9994（A/A） | — | +0.00% |
| sort_struct | 224.30/224.81 | 224.15/224.60 | 0.9999 [0.998,1.001] | — | +0.00% |
| str_build | 41.79/43.00 | 41.54/42.57 | 0.9911 [0.987,1.007] | 0.9911 | +0.55% |

- 12 classic 合计（med）：默认 140.31ms → 关内联 180.00ms（**+28.3%**）；其中 spectral_norm
  贡献 +38.76ms（97.7%）、collatz +1.14ms；**扣掉 spectral_norm 后 +0.73%**（min 口径 +0.50%）。
- 6 realistic 合计（med）：792.83 → 789.73ms（**−0.39%**，即关内联略快，方向与上表 3 例一致但量级 ≤1.5%）。

## 3 归因（确定性事件计数）

- **spectral_norm**：`PYADAMAS_INLINE_DBG=1` 显示 inline#1 把 `eval_a_1`（19 条）内联 4 次到
  `__pa_main`（另 `mul_ata_2`/`mul_a_3` 各 1 次；共 3/4 函数变化）。关内联后 callgrind：
  `Ir 46,317,719 → 382,221,825（×8.25）`、`Dr 5.76M → 122.57M（×21）`、`Dw 69k → 79.26M（×1144）`、
  `Bc 2.06M → 21.7M`（Bcm 基本不变）；即热循环里每次 `eval_a` 调用都变成「序言 + 栈/内存 +
  RC 帧」，8 倍指令 + 三个数量级的写。墙钟 ×3.89（两窗口配对 3.889/3.897，p25–p75 窄）完全一致。
- **collatz**：inline#1 把 `steps_1`（32 条）内联进 `__pa_main` 的唯一调用点（每程序 5 万次调用）。
  关内联后 `Ir +1.06%（+0.40M）`、`Bc +0.05M`（call/ret）、`Dw +100k`（每调用 2 条）、`Bcm` 不变；
  Ir 级工作几乎不变，但墙钟稳定 **+7.8%**（两窗口 1.0779/1.0782）—— 归因是「每次调用的序言/实参/
  返回周期成本（指令数不敏感）」叠加「热循环代码位移的对齐效应」，二者未单独拆分（本机 perf 不可用）。
- 其余 16 例：inline#1 零命中或只改冷调用，`rewrite_direct_calls`/`inline#2` 在 18 个基准上
  全部 zero-hit（`PYADAMAS_OPT_STATS=1`）；realistic 4 例 IR 有变化但 Ir 差 ≤0.55% → 墙钟 ±1% 噪声。

## 4 结论（给轮末决策）

1. **内联链不是 12 基准的普遍杠杆**：8/12 产物字节相同、A/A 噪声带 ±0.5%；真实收益只出现在
   「热循环里调小函数」的形状（spectral_norm、collatz），但命中时它是当前 -O2 流水线里**单项最大**
   的墙钟杠杆（spectral_norm ×3.89，远超其它 pass 记录）。
2. **继续加深内联的优先级低**：`INLINE_OPT=1` 只有 fib 稳定 −7.5%（self_unroll），其余 17 例 ±0.5%；
   O3 式深化的边际收益不在 benchmarks。
3. **`slot forwarding/unroll` 与内联正交**：nqueens/nbody/sieve/matmul 等热循环根本没有可内联调用，
   内联开关对它们零影响；这些形状的收益只能来自循环内数据流/布局类 pass。是否继续移植按 R50 的
   oracle 数据逐项评估即可，本 A/B 不支持「砍掉内联链」也不支持「把内联当唯一主线」。
4. 内联链在 realistic 上中性偏小回退（≤1.5%，Ir 差 ≤0.55%，疑布局），未发现需要回退的证据。

## 5 闸门与验证

- 私有构建 `build/perf1`（-j8，ccache 冷配置 8.5s）；默认路径 difftest 全量 **744/744**（T5 内）。
- `PYADAMAS_NO_INLINE=1` 路径 difftest 全量 **744/744, 0 不一致**（独立窗口，锁后跑）。
- `bash tools/checkall.sh --merge --full --base 6ba6bf5e`（T5）**全部通过，TOTAL 11:37.20**：
  suite 814/0、difftest 744/0、check_size/binary_size/win64/mn/netbench PASS、selfhost 5 项全 PASS
  （ast 740/740、check 878/878、canonical 410/0、e2e 36/0、io 10/0）、fixedpoint PASS 2:22.82、
  cache_key PASS 53.18s、bench-12x4 48/48、git-status 0 变更、pin-realistic PASS 37.35s。
- **SKIP 口径**：avx512_vect / vect-variants / perf-baseline 因本机 `perf_event_paranoid=4`、
  无 CAP_PERFMON（`perf stat -e instructions:u` 不可用）记 SKIP；不是代码失败。
- `check_config_registry.py` OK（231 条、186 getenv）、`check_pass_order.py` OK（32 注册点）、
  `check_size.sh` OK、`check_docs_links.py` 543 链接 0 失效、`check_doc_numbers.py` OK。

## 6 复现

```bash
WT=/src/luo-proj/.wt/p421-perf1; B=$WT/build/perf1/pyadamas
cmake -S $WT -B $WT/build/perf1 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build $WT/build/perf1 -j8
for b in binary_trees collatz fannkuch fasta fib mandelbrot matmul nbody nqueens sieve spectral_norm wordfreq; do
  PYADAMAS_CACHE_DIR=/tmp/ab-base     $B build -O2 --rebuild -o /tmp/ab/base/$b     $WT/bench/compare/$b.py
  PYADAMAS_NO_INLINE=1 PYADAMAS_CACHE_DIR=/tmp/ab-noi $B build -O2 --rebuild -o /tmp/ab/noi/$b $WT/bench/compare/$b.py; done
python3 tools/pin_ab.py 15 auto BASE=/tmp/ab/base/spectral_norm NOINLINE=/tmp/ab/noi/spectral_norm
PYADAMAS_OPT_STATS=1 PYADAMAS_INLINE_DBG=1 $B asm -O2 bench/compare/spectral_norm.py
```

## 7 负结论清单

- `rewrite_direct_calls`、`inline#2`：18 个基准全 zero-hit（bench 上的可测内联活动全在 inline#1）。
- `INLINE_OPT=1` 对 12+6 基准除 fib 外无 ≥0.5% 的稳定收益。
- 8/12 classic + 2/6 realistic 关内联后产物逐字节相同，不存在「必须靠内联才不退化」的普遍论点。
- dict_wordfreq/obj_dispatch/str_build 关内联反而略快（0.35%/0.3%/0.9%，两窗口同向）：
  内联在本机这些程序上是布局/噪声级小回退，未隔离；不是建议关默认的理由（Ir 差 ≤0.55%）。

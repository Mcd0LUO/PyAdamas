# 61 — R22 墙钟噪声治理：pin-min 口径与 12 基准 / realistic 可信表（2026-12-10）

> 主题：R19–R21 的墙钟表不可信——`run_compare` 是「每种语言分批连跑 N 次取最小」，
> 共享机上一次 ±1.5ms 的抖动作用在 10ms 级用例上就是 15%（R17 的 nbody「1.22×」
> 即由此而来，pin-min 复核为 0.93–0.96），nqueens/spectral 轮间能漂 30%+。本轮把
> **pin-min** 口径固化成脚本（绑空闲核 + 提频 + 多轮 ABBA + 调度污染重测 +
> min/median + loadavg 记录），默认行为不变（`--pin` opt-in），并给出 12 基准 +
> 6 realistic 的 pa/Go、pa/C++ 表。

## 0. 结论（TL;DR）

- 口径已进脚本：`bench/pinbench.py`（共享协议）、`bench/compare/run_compare.py --pin`、
  `bench/realistic/run_realistic.py`（新，默认 pin）。不传 `--pin` 时 `run_compare`
  行为不变。
- 跑了**四次独立 pin-min**：run1（15 轮，loadavg 19→21，首版）、run2（15 轮，16→**38**，
  高压反例，用来验证判读）、run3（15 轮，19→11，带污染重测）、run4（21 轮，**6.7→8.2**，
  安静窗口复核）。**主表 = run3+run4 池化（36 轮，合并时丢弃调度污染样本）**，
  另有 4 次运行的单轮比值做稳定性交叉验证。
- **真实落后 Go >1.10×**（min 与中位同时越线）：12 基准里 `nqueens` 1.21×、
  `fannkuch` 1.18×；realistic 里 `queue_sim` **1.77×**、`str_build` **2.34×**、
  `dict_wordfreq` 1.15×。
- **真实落后 C++ >1.10×**：`fib` **2.30×**（Ir 109.62M 未变，已知）、`fannkuch` 1.68×、
  `nqueens` 1.24×、`sieve` 1.21×。
- 领先的用例（中位数同向且跨轮稳定）：`mandelbrot` 0.66×、`nbody` 0.71×、
  `wordfreq` 0.73×、`spectral_norm` 0.83×、`matmul` 0.88×、`collatz` 0.88×（vs Go）；
  realistic 的 `rec_memo` 0.65×、`sort_struct` 0.81×。
- `binary_trees` 四次运行 pa/Go = 1.39/1.20/0.99/1.22，**幅度不可判定**（3–4ms 短
  用例的启动/分配主导），但可以确定**不是 R21 旧表的 0.50**。
- 旧表里的单点结论 **`binary_trees 0.50`、`matmul 0.28`、`sieve 0.48`、`nqueens 1.42/1.50`
  不可复现**，详见 §7。
- 建议：**以后性能结论只认 pin-min**（min + 该行 median/min ≤1.10 + 跨轮同向）；旧
  `--repeat`/`--merge` 表只用于横向看数量级。

## 1. 旧口径为什么不可信

三个叠加效应，单靠「多跑几次取最小」消不掉：

1. **分批测**：旧 `run_compare` 是 CPython→PyAdamas→Go→C++ 依次测，系统漂移
   （邻居编译、cpufreq 变化）被完整记到某一侧，而不是平均掉；
2. **空闲核降频**：本机 `scaling_governor=powersave`，空闲核常驻 **1.0GHz**；
   短用例（<20ms）前几轮会跑在低频，同一二进制可差 2×（实测 nbody 首轮 19.6ms、
   稳定后 8.5ms）；
3. **不绑核**：10ms 级进程可被迁移到忙核，进程启动开销（~1ms）占比也被放大。

本轮实测的不可复现证据：

- 同一份 `binary_trees` PyAdamas 二进制，四次 pin-min 的 min 在 2.76–4.42ms 之间
  跳，手动单跑 12 次最低 5.23ms、最高 12.6ms；R21 旧表写 2.1ms、R20 旧表 4.6ms——
  旧表单点跨轮差一倍以上；
- `queue_sim`：R21 墙钟 54.26ms，run1（loadavg 24）量到 89.5ms——绝对时间随机器
  负载大幅漂移，所以跨轮/跨机只比同口径下的比值；
- run2（loadavg 24→38）里 `sieve` 四个实现全部被抢核：Pa 55.2ms / Go 23.0ms /
  C++ 25.3ms（run3 分别 6.9 / 6.3 / 5.7ms）——不绑核+不提频时这类污染会直接
  变成「某语言更慢」的假结论。

## 2. pin-min 协议（`bench/pinbench.py`）

固定六件事：

1. **选核**：从 `Cpus_allowed_list` 里按 `/proc/stat` 两帧（0.5s）的忙闲差选最闲核，
   并对「自身忙 + 超线程兄弟忙」打分，同分取较大核号（避开固定用首核的旧脚本）；
   `--pin-cpu` 可显式覆盖；
2. **提频**：每例测量前用 `sched_setaffinity` 在测量核上自旋 200ms，把 cpufreq
   拉到高频；否则空闲核 1.0GHz 会让短用例前几轮天然慢 2×；
3. **交替**：每轮每种语言各跑一次，轮内顺序随机、奇数轮反转（ABBA），系统漂移
   平均到各语言；默认 15 轮、每语言预热 2 次（预热不计入）；
4. **反调度污染**：每次样本同时读 `RUSAGE_CHILDREN` 的 CPU 时间；单线程子进程
   `wall > cpu × 1.15` 说明这一趟被邻居抢了核 → 丢掉重测（每轮最多 2 次，仍不达标
   就保留最干净的一趟并计数）。run3 触发 24 次重测（0.40/样本，loadavg 19→11），
   run4 只触发 12 次（0.14/样本，loadavg 6.7→8.2）——这是高压下仍能拿到可信
   min 的关键；
5. **统计**：`min`（主结论）/`median`/`p10`/`max`/`mean`；`median/min >1.10` 的行
   在 MD 里标「不可信」——看 min 必须连同这一列一起看；
6. **可复核**：JSON 落 `samples`（原始样本）、`cpu_samples`、`sched_retries`、
   核号/频率/governor/起止 loadavg；`--merge` 对多份 pin JSON **池化 samples
   重算**，并在合并时同样丢弃 wall>1.15×cpu 的污染样本。

跨语言比较必须同口径：CPython / PyAdamas / Go / C++ 的 runner 一律
`taskset -c <cpu>` 绑同一个核执行。

## 3. 工具改动

| 文件 | 改动 |
|---|---|
| `bench/pinbench.py` | **新增**：pin-min 协议（选核/提频/ABBA/统计/CPU 时间诊断/污染重测） |
| `bench/compare/run_compare.py` | 新增 `--pin --pin-rounds --pin-cpu --pin-warmup`；JSON 加 `stats/samples/cpu_*/sched_retries/ratios` 与 `pin` 元数据；`--merge` 支持 pin 池化+污染过滤；**不传 `--pin` 时行为不变** |
| `bench/realistic/run_realistic.py` | **新增**：6 个 realistic 用例的 pa/Go runner，默认 pin-min，`--no-pin` 回退旧口径，`--with-cpython` 可选 |
| `bench/README.md` | 新增「墙钟口径：以后只认 pin-min」一节（协议/命令/判读规则） |
| `bench/realistic/README.md` | 跑法改为 runner 优先，手工单跑降级为排查用途 |

不改编译器、不改 runtime、不改构建；纯 Python 基准脚本，**无需 ASan/difftest**。

## 4. 实测：12 基准 pin-min（run3+run4 池化，36 轮，污染样本已丢弃）

`min` 与 `中位` 均为秒级采样换算的毫秒；最后一列是判定（判据见 §6）。

| 用例 | N | PyAdamas min | PyAdamas 中位 | Go min | Go 中位 | C++ min | C++ 中位 | pa/Go | pa/C++ | pa/Go 四次范围 | 判读 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 3.54 ms | 4.03 ms | 3.08 | 3.49 | 3.28 | 3.63 | 1.15× | 1.08× | 0.99–1.39 | **不可判定**（短用例，跨轮 40%） |
| `collatz` | 50000 | 13.77 ms | 14.30 ms | 15.73 | 16.29 | 12.50 | 13.47 | 0.88× | 1.10× | 0.84–0.89 | 领先 Go；vs C++ 噪声内 |
| `fannkuch` | 8 | 6.91 ms | 7.74 ms | 5.84 | 6.51 | 4.10 | 4.69 | 1.18× | 1.68× | 1.06–1.26 | 落后 Go 1.18×；落后 C++ 1.68× |
| `fasta` | 40000 | 3.34 ms | 3.78 ms | 3.10 | 3.77 | 3.44 | 4.01 | 1.08× | 0.97× | 1.01–1.08 | vs Go 噪声内；vs C++ 噪声内 |
| `fib` | 32 | 18.74 ms | 19.52 ms | 17.42 | 18.33 | 8.15 | 8.51 | 1.08× | 2.30× | 1.04–1.08 | vs Go 噪声内；落后 C++ 2.30× |
| `mandelbrot` | 350 | 11.64 ms | 12.79 ms | 17.57 | 19.73 | 15.81 | 17.00 | 0.66× | 0.74× | 0.63–0.66 | 领先 Go；领先 C++ |
| `matmul` | 120 | 4.16 ms | 4.36 ms | 4.72 | 5.42 | 4.28 | 5.39 | 0.88× | 0.97× | 0.79–0.89 | 领先 Go；vs C++ 噪声内 |
| `nbody` | 50000 | 7.42 ms | 8.46 ms | 10.45 | 11.53 | 8.12 | 9.23 | 0.71× | 0.91× | 0.67–0.87 | 领先 Go；vs C++ 噪声内 |
| `nqueens` | 12 | 78.18 ms | 79.08 ms | 64.77 | 65.29 | 63.28 | 64.24 | 1.21× | 1.24× | 1.12–1.21 | 落后 Go 1.21×；落后 C++ 1.24× |
| `sieve` | 500000 | 6.86 ms | 7.26 ms | 6.28 | 6.78 | 5.67 | 6.13 | 1.09× | 1.21× | 1.09–1.13（run2 高压窗口 2.39 为反例） | vs Go 噪声内；落后 C++ 1.21× |
| `spectral_norm` | 600 | 13.13 ms | 13.74 ms | 15.75 | 16.55 | 14.27 | 15.02 | 0.83× | 0.92× | 0.81–0.86 | 领先 Go；vs C++ 噪声内 |
| `wordfreq` | 200000 | 16.29 ms | 16.98 ms | 22.46 | 23.12 | 18.04 | 18.68 | 0.73× | 0.90× | 0.72–0.73 | 领先 Go；vs C++ 噪声内 |

注：run4（21 轮、loadavg 6.7→8.2、CPU 91）与 run3 池化；`n` 为过滤污染样本后
每语言 34–36 个样本。单看 run3（loadavg 19→11）或 run4（安静窗口）结论一致，
差别只在短用例的 1–2 个千分位。run2（loadavg 24→38）是负面对照：不做污染重测时
`sieve` 会被放大成 2.39× 的假落后。

## 5. 实测：realistic 6 例 pin-min（run3，15 轮，loadavg 10→8，CPU 90）

这一轮 median/min 全部 ≤1.03（长跑用例本身就稳）。

| 用例 | PyAdamas min | PyAdamas 中位 | Go min | Go 中位 | pa/Go | 判读 |
|---|---|---|---|---|---|---|
| `dict_wordfreq` | 191.30 ms | 192.06 ms | 166.59 | 167.81 | 1.15× | **真实落后** |
| `obj_dispatch` | 188.28 ms | 189.11 ms | 171.95 | 172.29 | 1.09× | 噪声内（±10%） |
| `queue_sim` | 54.59 ms | 54.88 ms | 30.91 | 31.18 | 1.77× | **真实落后** |
| `rec_memo` | 236.02 ms | 236.76 ms | 365.65 | 367.32 | 0.65× | 领先 |
| `sort_struct` | 275.61 ms | 276.52 ms | 339.74 | 344.41 | 0.81× | 领先 |
| `str_build` | 99.86 ms | 100.30 ms | 42.60 | 43.71 | 2.34× | **真实落后** |

## 6. 判读：哪些落后是真的，哪些是噪声

判据：`min` 与 `中位数` 同时越 1.10×、且跨轮同向，才判真实；只有一侧越线或跨轮
反向按抖动处理；`median/min >1.10` 的行整体降级为「不可信」。

- **真实落后 Go**：`nqueens` 1.21×（四次 1.12/1.21/1.21/1.21，与 R19 pin-min 77.5ms
  一致）、`fannkuch` 1.18×（四次 1.06–1.26，方向稳定）；realistic 的 `queue_sim`
  1.77×、`str_build` 2.34×、`dict_wordfreq` 1.15×。
- **真实落后 C++**：`fib` 2.30×（Ir 109.62M 未变，是纯代码生成差距）、`fannkuch` 1.68×、
  `nqueens` 1.24×、`sieve` 1.21×。
- **噪声内/不可判定**：`binary_trees`（3–4ms 短用例，四次 0.99–1.39 漂 40%，只能判
  「与 Go 同量级」）；`fasta`（3.3ms 级，中位数与 min 不同向）；`collatz`/`sieve`/
  `nbody`/`spectral_norm`/`matmul`/`wordfreq` vs C++ 在 0.90–1.10 之间（按噪声内处理）。
- **稳定领先**：`mandelbrot` 0.66×、`nbody` 0.71×（幅度 0.67–0.87 但方向四次一致）、
  `wordfreq` 0.73×、`spectral_norm` 0.83×、`matmul` 0.88×、`collatz` 0.88×（vs Go）；
  realistic 的 `rec_memo` 0.65×、`sort_struct` 0.81×。

## 7. 与 R20/R21 旧表对照：被推翻的单点

| 用例 | R20 旧表 pa/Go | R21 旧表 pa/Go | 本轮 pin-min pa/Go（四次范围） | 结论 |
|---|---|---|---|---|
| `binary_trees` | 1.05 | **0.50** | 1.15（0.99–1.39） | R21 的 0.50 不可复现；3–4ms 短用例只能判「与 Go 同量级、可能略慢」 |
| `matmul` | 0.63 | **0.28** | 0.88（0.79–0.89） | 0.28 不可复现（R21 把 Go 测成 8.8ms，本轮 4.7ms）；真实领先幅度 0.8–0.9 |
| `sieve` | **0.48** | 1.28 | 1.09（剔除 run2 后 1.09–1.13） | R20 0.48 是噪声；R21 1.28 高估；真实：对 Go 略慢、对 C++ 落后 1.2× |
| `spectral_norm` | 0.87 | 1.50 | 0.83（0.81–0.86） | R21 的 1.50 是噪声（其自注 quiet 13.1ms）；真实领先 |
| `nqueens` | 1.41 | 1.42 | 1.21（1.12–1.21） | 旧表系统性高估；真实落后 1.2×（四次一致） |
| `nbody` | 0.69 | 0.49 | 0.71（0.67–0.87） | 方向一致（领先 Go），R21 的 0.49 夸大 |
| `fannkuch` | 0.50 | 2.48 | 1.18（1.06–1.26） | 旧表两个方向都不可复现；真实：对 Go 落后 ~1.2×、对 C++ 1.7× |
| `fib` | 0.61 | 2.48 | 1.08（1.04–1.08） | 对 Go 噪声内；对 C++ 2.30× 真实（旧表数字全被噪声带偏） |
| `fasta` | 0.89 | 0.51 | 1.08（1.01–1.08） | 旧表不可复现；本轮对 Go 噪声内 |
| `collatz` | 0.45 | 0.50 | 0.88（0.84–0.89） | 方向一致（领先 Go），旧表幅度高估 |
| `wordfreq` | 0.68 | 0.93 | 0.73（0.72–0.73） | 与 R20 同向；R21 的 0.93 偏高 |
| `mandelbrot` | 0.75 | 0.69 | 0.66（0.63–0.66） | 四次一致，领先幅度比旧表更大 |

realistic 旧表（R21）本来就较可信：`queue_sim` 1.76 → 本轮 1.77、`str_build` 2.20 →
2.34、`dict_wordfreq` 1.11 → 1.15、`obj_dispatch` 1.09 → 1.09、`sort_struct` 0.79 →
0.81、`rec_memo` 0.61 → 0.65，全部在 ±10% 内。原因：单次 250–290ms 的长跑本来就不
容易被 ±1.5ms 抖动带偏，**短用例（2–15ms）才是旧表失真的重灾区**。

## 8. 复现

```bash
# 12 基准（每次 15–21 轮；跑两次再用 --merge 池化，合并时丢弃调度污染样本）
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 15 --json /tmp/pin1.json --md /tmp/pin1.md
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 21 --json /tmp/pin2.json --md /tmp/pin2.md
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --merge /tmp/pin1.json /tmp/pin2.json --json /tmp/pin.json --md /tmp/pin-merged.md

# realistic 6 例（默认就是 pin-min）
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/realistic/run_realistic.py \
    --rounds 15 --json /tmp/real.json --md /tmp/real.md
```

判读时看三件事：① `min` 是主结论；② 该行 `median/min ≤1.10`；③ 两次运行的比值
同向（本仓库脚本会把这些都写进 JSON/MD）。

**建议：以后性能结论只认 pin-min 口径**。理由不是「min 更小」，而是它把
「绑核/提频/交替/污染重测/统计/元数据」都固定在脚本里，跨轮、跨代理、跨机器可比；
共享机负载高时请跑两次后池化，并检查每行 median/min。

## 9. 未验证 / 风险

- 本机 loadavg 全天在 6–38 波动（本轮 6.7–25），**绝对时间系统性偏高**；本表可信的
  是同口径比值，跨机绝对值以安静窗口（loadavg <10）为准。
- 短用例（2–5ms：binary_trees/fasta/matmul/sieve）即便 pin-min 仍会被启动开销和
  邻居抢核放大，判「领先/落后」前必须看跨轮范围；真实落后结论目前只建立在 ≥6.9ms
  的用例上。
- `RUSAGE_CHILDREN` 的 CPU 时间对 Go（可能有并行 GC 线程）只作诊断参考；
  单线程的 PyAdamas / C++ / CPython 可靠。
- 部分 CPU 的 `scaling_cur_freq` 不可读（MD/JSON 里显示 None），提频不依赖该读值
  （直接自旋拉频），只是少一条环境记录。
- `--pin` 下 `--repeat` 不生效；不带 `samples` 的旧 JSON 用 `--merge` 仍走旧口径。
- realistic 只有 `.py`/`.go` 实现，**没有 C++ 版本**，所以 pa/C++ 表只覆盖 12 基准。
- 未改 runtime/codegen，因此无 ASan 用例；脚本改动不影响构建产物。

# 127 — R58 T-SPEED：自举二进制编译吞吐剖析 + 单进程 batch（2026-12-12）

> 基线：master `3f728e7c`（R57 已并）；分支 `p427-speedpa`，worktree `/src/luo-proj/.wt/p427-speedpa`。
> 对应战役计划 [124-selfhost-replace-cpp-plan.md](124-selfhost-replace-cpp-plan.md) 的 **T-SPEED 轨**。
> 本轨只改 `tools/` 与 `docs/`：`tools/selfhost_splice.py`（L5 driver 增加 `batch` 模式）+ 新增
> `tools/pa_speed_profile.py`；**不改 C++ / runtime / selfhost 源**。所有数字本树实跑，口径见 §1。
> 共享机 loadavg 随窗口记录（JSON 里有每个结果窗口的 loadavg），绝对值只做同窗口比值。

## 0. 结论（先看这个）

1. **pa_bin 与 C++ -O2 编译同一份 L5 的吞吐差距是 ~9.7×，不是 1.11–1.25×**：同窗口（load≈7）
   pa_bin canonical L5 **52.79 s** vs stage0 `asm -O2` **5.45 s**（9.7×）、vs `asm -O0` **4.25 s**（12.4×）、
   vs `build -O2`（asm+as+link）**10.63 s**（5.0×）；RSS 2.34 GB vs 0.53–0.64 GB。
   （1.11–1.25× 是 doc 122 的 **pa_bin vs pa_bin_o0/stage2** 口径——同源不同编译器构建，不是 pa vs C++。）
2. **内部时间最大单项是「IR 文本重解析」**（canonical 的 `写 .ir 文本 → parse_ir` 往返）：
   L5 自编译 **57.3%**、12 基准 **32.9%**、tests/run 抽样 **23.6%**；其后是 IR 生成 14–31%、
   asm 生成 11–24%、join 7.5–17%、前端 6–15%。**写盘 0.03–0.7%、读源 ≤0.8% —— 输出缓冲/池不是杠杆（负结论）。**
3. 小语料被**进程启动+退出**摊薄：12 基准进程开销 **34%**、tests/run 抽样 19%、L5 仅 2.6–6%；
   无参调用启动地板 **2.52–2.58 ms/进程**（pa_bin 12.5 MB）。
4. **改进（已落地，低风险）**：L5 driver 新增 `batch <src> <out> ...` 单进程多文件模式，逐文件仍走
   完整 canonical 管线。实测 **455 canonical 3.29 s → 1.80 s（1.83×）**，逐文件 asm/.ir **逐字节一致**；
   tests/run 748 例（163 accepted + 585 未支持）**9.22 s → 6.51 s（1.42×）**；12 基准 1.70×。
   混合语料里失败例不污染后续产物（163/163 accepted 输出逐字节一致）。
5. 硬闸门（本树实跑）：canonical **455/455**（IR/asm/as/det 各 455）、stage1 **6/6 ACCEPT**
   （L5 canonical 455/455）、stage2 fixed-point **P1==P2**（3,019,939 行）+ stage2==stage3 + 行为等价 16/16、
   `check_size` PASS。

## 1. 口径与方法（可复现）

`tools/pa_speed_profile.py`（新增）三个子命令：

- `build`：`tools/selfhost_splice.py gen` 拼合 L5 → stage0 构建 `pa_bin` 与插桩版 `pa_bin_prof`。
  插桩 = 对 **`--work` 下生成的 L5 副本**的 `compile_canonical` 做纯文本断点插入（8 个 `perf_counter`；
  锚点 fail-closed，命中数 ≠1 就报错退出），自举源零改动；插桩透明性 = 同输入 asm/.ir 逐字节一致
  （本树 8/8）。`pa_bin` 12,548,168 B / 构建 10.59 s；`pa_bin_prof` 12,560,512 B / 10.16 s。
- `profile`：逐例 `pa_bin canonical`（墙钟）与 `pa_bin_prof … --stats`（各相 us）各 `--reps` 次取最小；
  同一轮里交错跑 stage0 `asm -O0/-O2` 做对照，降低共享机负载漂移。语料：`bench`（bench/compare 12 基准）
  + `run`（tests/run，先扫 accepted 再按 stride 抽 `--run-sample` 例）+ `asm`（canonical 455 例）。
- `batch`：`pa_bin batch <src> <out> …` vs **bash 逐文件循环**（生产构建系统的 spawn 形态）交替顺序
  `--rounds` 轮取最小；再对 accepted 例逐字节校验 asm/.ir（不一致直接非零退出）。

**相位口径**（t0 在 `compile_canonical` 入口）：读源 / 前端（lex+parse）/ IR 生成（lower，含 opt）/
IR 写盘 / IR 重解析（`parse_ir`+`parse_ir_source`）/ asm 生成（analyze+`emit_module` 到 list）/
join（`"\n".join`）/ asm 写盘（fwrite+close）。**进程开销** = 墙钟 − 内部相和（含 fork/exec、
运行期初始化、退出清理；harness 侧还有 1 次 spawn）。

## 2. 数据

### 2.1 相分布（profile，min-of-7；JSON: `results/profile.json`）

窗口 loadavg≈8（1 分钟 6–10 波动）。“进程开销”含 spawn；启动地板 2.58 ms。

| 语料 | 例数 | 墙钟和 ms | 进程开销* | 读源 | 前端 | IR 生成 | IR 写 | **IR 重解析** | asm 生成 | join | asm 写 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 12 基准（7 accepted） | 7 | 72.8 | 24.7 (34%) | 0.8% | 15.2% | 21.8% | 0.5% | **32.9%** | 11.0% | 17.1% | 0.7% |
| tests/run 抽样 | 24 | 621.4 | 116.4 (19%) | 0.3% | 7.5% | 30.9% | 0.2% | **23.6%** | 24.1% | 13.0% | 0.3% |

（百分比 = 该相 / 内部相和；**粗体** = 最大项。C++ 对照见 §2.2。）

12 基准里 canonical **接受 7/12**：collatz / fib / mandelbrot / nbody / sieve / spectral_norm / wordfreq；
其余 5 个被 pa 子集拒绝（binary_trees/fannkuch/fasta/matmul/nqueens，首个错误如 `unsupported: annotation`），
与 R56 文档的接受面一致（记 skip，不掩盖为 fail）。

**与 stage0（C++ -O2）同窗口对照**（各例 min 之和）：12 基准 `asm -O0` 25.5 ms / `asm -O2` 48.6 ms，
pa 墙钟和 72.8 ms → **pa/C++ -O2 = 1.50×**；tests/run 抽样 129.8 / 188.9 ms，pa 621.4 ms → **3.29×**
（抽样里 import/lower 重的例占比高，见 2.1 的 IR 生成 30.9%）。

### 2.2 L5 自编译（代表性大文件；JSON: 见 §6 的命令）

L5 = 1,680,164 B / 44,419 行（sha256 `99406b90…`）；pa 产物 asm 63,027,448 B / 3,019,939 行。
窗口 loadavg≈7；pa 墙钟 **52.79 s**（plain）/ 50.90 s（插桩版），内部相和 **49.56 s**：

| 相 | ms | 占内部时间 |
|---|---|---|
| 读源 | 20.6 | 0.04% |
| 前端（lex+parse） | 2,939 | 5.9% |
| IR 生成（lower） | 7,469 | 15.1% |
| IR 写盘 | 14.0 | 0.03% |
| **IR 重解析（parse_ir+parse_ir_source）** | **28,419** | **57.3%** |
| asm 生成（analyze+emit list） | 6,907 | 13.9% |
| join（`"\n".join`） | 3,740 | 7.5% |
| asm 写盘 | 46.8 | 0.09% |
| 进程启动+退出（墙钟−内部，估） | 1,340–3,230 | 2.6–6.1% |

**C++ 对照（同窗口）**：stage0 `asm -O0` 4.25 s（RSS 639 MB）、`asm -O2` 5.45 s（534 MB）、
`build -O2 --rebuild`（asm+as+link）10.63 s；pa_bin canonical 52.79 s、RSS 2.34 GB。
比值：**pa / C++ -O2 = 9.7×**、/ C++ -O0 = 12.4×、/ C++ build -O2 = 5.0×。

### 2.3 batch A/B（rounds=3，交替顺序，min；窗口 loadavg≈10；JSON: `results/batch.json`）

| 语料 | 例数 | 逐文件 CLI ms | batch 单进程 ms | 每例 ms（CLI→batch） | 加速 | 逐字节校验 |
|---|---|---|---|---|---|---|
| bench（12 基准，7 accepted） | 12 | 92.9 | 54.5 | 7.74 → 4.55 | **1.70×** | 7/7 |
| asm（canonical 455） | 455 | 3,292.8 | 1,802.6 | 7.24 → 3.96 | **1.83×** | 455/455 |
| run（tests/run 全量 748，163 accepted） | 748 | 9,224.1 | 6,508.3 | 12.33 → 8.70 | **1.42×** | 163/163 |

启动地板 2.52 ms/进程；batch 的 `rc` 语义：全接受 = 0，含未支持例 = 1（预期，逐例 stderr 有
`batch: idx=… rc=2 …`），其它异常（如写盘失败）fail-closed 中止 = 2。

## 3. 改进：L5 driver 的单进程 batch 模式

- 实现（`tools/selfhost_splice.py` 的 `DRIVERS["full"]` main）：`pa_bin batch <src> <out> [<src> <out> …]`；
  逐对调用 `compile_canonical(src, out, False)`，每例 `try/except ValueError` 记录并继续，结束时
  `batch: failures=N of M` 且 rc=1。单文件 CLI（`canonical/native/…` 与回退 `--mode=` 路径）行为不变。
- 为什么安全：每例走**同一条** `compile_canonical`，只是省掉进程启动/运行期初始化/退出；产物与逐文件
  调用逐字节相同（455 canonical + 748 tests/run accepted 子集实测 0 差异）。
- 进程内状态复用：`compile_canonical` 的全局量（R57 的 `VREG_POOL`/handler flags 等）在同一进程内
  连续编译间复用；748 例混合语料（585 例失败夹在中间）之后 accepted 输出仍逐字节一致 → 本语料面未观察到
  跨文件污染（大文件连续编译未测，见 §5）。
- 收益面：小文件为主的生产/闸门路径（tests/run、canonical 语料、多模块构建）直接兑现 1.4–1.8×；
  单文件大输入（如编 L5 自己）无收益（本来就 1 进程）。

## 4. 下一步杠杆（建议，未实现）

1. **IR 内存交接（最大单点）**：canonical 现在是 `lower → 写 .ir 文本 → parse_ir`。IR 重解析占内部
   23.6–57.3%（L5 28.4 s）。若把 lower 的结构化 IR 直接在进程内交给 asm（`.ir` 落盘仅作调试/契约），
   自编译预计再省 30–40% 内部时间；代价是打破「IR 文本是唯一交接面」的现有契约，先要 -O2 fixed-point
   判据（M3）覆盖内存交接路径。
2. 把 `batch` 接进 M4 的构建/闸门路径（如 canonical/L5 日常回归 harness），把 1.4–1.8× 直接落袋。
3. `join`（`"\n".join`，占 7.5–17%）+ emit list 构建可改流式写：省 join 的整份拼接，
   但 .ir 契约/确定性不受影响，属后续 micro-opt。
4. 写盘/输出缓冲：0.03–0.7%，**负结论**，不做。

## 5. 风险 / 未验证 / 负结论

- 共享机负载噪声大（本轨窗口 loadavg 2.5→18），绝对值不可跨窗口比较；文中均为同窗口比值 + JSON 记录
  loadavg。`batch` 一轮曾 rc=2，事后定位为 `/tmp` 用户配额写盘失败（EDQUOT）导致 fail-closed 中止，
  非模式缺陷；工具已对非预期 rc 的轮次不计入。
- batch 的进程内状态复用只在 canonical 455 + tests/run 748 上验证；**未测**单进程连续编多个 L5 级大输入、
  RSS 增长与异常路径后的状态泄漏面。
- 插桩工具按 `compile_canonical` 文本锚点匹配：selfhost 源改该函数会让工具 fail-closed 报错（需同步锚点），
  不会静默给错数。
- 未跑 difftest / ASan：改动面只有 `tools/` + `docs/`（无 src/runtime/selfhost 源改动），按 AGENTS §3/§4
  不触发；自举闸门已实跑（§6）。
- 「进程开销 34%」的 12 基准口径含 harness 的 1 次 spawn，换成原生构建系统会略低（bash 循环口径见 batch）。

## 6. 闸门与复现

```bash
# 本树硬闸门（全部 PASS）
python3 tools/prodbin_pipeline.py canonical --work /tmp/paspeed --jobs 8   # 455/455（IR/asm/as/det）
PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas \
    bash tools/selfhost_stage1_frontend.sh --require-stage1               # 6/6 ACCEPT（244.98 s）
PYADAMAS_BIN=/src/luo-proj/pyadamas/build/lead/pyadamas \
    bash tools/checkall.sh --fixedpoint                                   # P1==P2 3,019,939 行（194.62 s）
bash tests/check_size.sh                                                  # PASS

# 吞吐数据（本轨工具；--work 固定绝对路径，源路径进产物）
python3 tools/pa_speed_profile.py all     --work /tmp/paspeed
python3 tools/pa_speed_profile.py build   --work /tmp/paspeed
python3 tools/pa_speed_profile.py profile --work /tmp/paspeed --corpus all --reps 7
python3 tools/pa_speed_profile.py batch   --work /tmp/paspeed --corpus all --rounds 3
#    结果 JSON：/tmp/paspeed/results/{build,profile,batch,canonical}.json
```

## 7. 交付物

- `tools/pa_speed_profile.py`（新增）：build/profile/batch/all；插桩 fail-closed + 透明性校验；JSON 结果。
- `tools/selfhost_splice.py`：L5 driver 增加 `batch` 模式（单文件路径不变）。
- `docs/arch/127-r58-tspeed-batch.md`（本文件）、`docs/index.md`、`tools/README.md` 入口。
- 数据 JSON 不提交（`/tmp/paspeed/results/`）。

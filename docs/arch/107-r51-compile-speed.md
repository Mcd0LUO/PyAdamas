# 106 — R51 编译速度核查：C++ 构建复测、Top TU 与编译器吞吐（2026-12-12）

> 基线 master `6ba6bf5e`（R50 合并后）。私有 worktree `/src/luo-proj/.wt/p421-speed2`、私有构建目录
> `build/speed2`（ccache 默认 ON）/ `build/speed2-cold{,-2}`（`-DPYADAMAS_USE_CCACHE=OFF`），
> **未触碰 `build/lead`**；本轮不改 src/runtime/selfhost，只新增本文档 + `docs/index.md` 一行。
> 机器：Xeon Gold 6252（96 逻辑核；本会话 affinity 24-47,72-95 = 48 线程），g++ 15.2.0、cmake 4.2.3、
> ninja 1.13.2、ccache 4.12.3（共享缓存 5.5/20 GiB、全局命中 92.15%）。多租户共享机，loadavg 逐行注记；
> 单 TU 与「编译器编用户程序」测量一律 `taskset -c 24` 绑核。**GCC 无 `-ftime-trace`**，Top TU 用
> `.ninja_log` 边时长 + `-ftime-report`（与 R38b §28 同口径）。

## 0. 结论摘要（完整对照见 §3）

- **C++ clean 构建：改善。** ccache OFF、Ninja -j16、两次独立冷构建 **81.90 s / 80.71 s**
  （user+sys **1291.1 / 1270.3 CPU·s**，240 个 `pyadamas.dir` C++ TU；窗口 load 3.08→13.83 / 4.41→14.72）。
  同口径（ccache OFF、J16、单构建窗口）R36 基线 **100.78 s / 1581.5 CPU·s / 231 TU / load 7.0→19.4**
  → **墙钟 −19.3%、总 CPU −19.0%**（取两次中位）。TU 数反增 9 个（231→240）而 CPU 下降，方向与
  R38b/R39 的头文件/TU 卫生收益一致。R39 §30.4 的 190–203 s 是「双树并发 + load 30–54」窗口，**不可直接比**。
- **ccache 口径：持平/改善。** 新 build 目录首轮 build **1.30 s**（329 direct hit / 1 miss，唯一 miss =
  生成路径宏 TU，符合 R38b 预期），`ninja -t clean` 后 warm clean **1.06 s**（286 hit / 0 miss）；
  日常 touch 增量全 hit：单 TU 0.59 s、49 个 `src/lower/*.cpp` 0.55 s。对照 R36 warm clean 1.55–1.79 s、
  纯注释改动 0.79 s → 改善；R38b fresh worktree 12.11 s 含 configure/win64 冷段，与本次「共享缓存已热」口径不同。
- **编辑延迟：持平。** ccache OFF 真重编：中位 TU `opt/cse.cpp` **3.69–3.76 s**（TU 3.12–3.18 s，3 轮，
  load 12.4–12.7）vs R36 3.76 s / R39 3.46–3.47 s；热单点隔离单编 main.cpp **9.25 s**（R39 9.18 s）、
  driver/check.cpp **8.83 s**、native_sigs_parse **7.12 s**、native_sigs **3.64 s**（R39 7.5 / 4.0 s，略改善）。
  **当前最热的「改一个文件等多久」是 main.cpp / driver/check.cpp ≈9 s。**
## 1. 口径与环境

| 项 | 值 |
|---|---|
| 源码 | master `6ba6bf5e`，私有 worktree `/src/luo-proj/.wt/p421-speed2` |
| 构建目录 | `build/speed2`（ccache ON=仓库默认）、`build/speed2-cold`/`-cold2`（ccache OFF） |
| clean 构建命令 | `cmake -S . -B <dir> -G Ninja -DCMAKE_BUILD_TYPE=Release [ -DPYADAMAS_USE_CCACHE=OFF ]` + `cmake --build <dir> -j16`（wall 只计 build，configure 另计） |
| CPU·s | `/usr/bin/time -f '%e %U %S'` 的 user+sys（含 rt/win64/链接全部边） |
| TU 规模 | `CMakeFiles/pyadamas.dir` **240 个 C++ TU**（R36 为 231）+ 3 个 rt C 单编 + `rt_win64_full.a` 归档 + 链接，共 347 条边 |
| 单 TU / 用户程序 | `taskset -c 24` 绑单核；用户程序 `pyadamas asm -O2 <f> >/dev/null`，`PYADAMAS_CACHE_DIR` 指向私有 /tmp 目录 |
| 机器 | Xeon Gold 6252，本会话 48 线程（24 物理核 + HT）；多租户，load 见各行 |

## 2. C++ 构建矩阵（同机、同 commit，2026-12-12）

| # | 场景 | wall | user+sys CPU·s | load(1min) | ccache 命中 |
|---|---|---|---|---|---|
| A | clean，新 build 目录，**ccache 默认 ON**（共享缓存已热） | **1.30 s** | 6.81 | 3.18→3.18 | 329 direct hit / 1 miss |
| B | warm clean（`ninja -t clean` 后重建，ccache ON） | **1.06 s** | 5.96 | 3.00→3.00 | 286 hit / 0 miss |
| C | clean 冷构建，**ccache OFF**，第一轮（build/speed2-cold） | **81.90 s** | **1291.1** | 3.08→13.83 | —（OFF） |
| D | clean 冷构建，**ccache OFF**，第二轮（build/speed2-cold2，复现性） | **80.71 s** | **1270.3** | 4.41→14.72 | —（OFF） |
| E | 增量：touch `src/opt/opt.cpp`（ccache OFF，真重编） | **2.29 s**（TU 1.78 + link 0.44） | 2.28 | 9.6 | —（OFF） |
| F | 增量：touch `src/lower/*.cpp` 全部 49 个（ccache OFF） | **17.57 s** | 239.0 | 9.6→11.7 | —（OFF） |
| G | 增量：touch `src/driver/check.cpp` 单热 TU（ccache OFF） | **8.97 s**（TU 8.45 + link 0.44） | 8.97 | 14.7→13.1 | —（OFF） |
| H | 增量：touch `src/opt/cse.cpp` 中位 TU（ccache OFF，3 轮） | **3.69–3.76 s**（TU 3.12–3.18） | ~3.7 | 12.4–12.7 | —（OFF） |
| I | 增量：touch `opt.cpp` / 49 个 lower TU（ccache ON，全 hit） | **0.59 s / 0.55 s** | — | ~3–4 | 1 hit / 49 hit |

读法：A/B 是「新 build 目录/`ninja -t clean`」的缓存路径；C/D 是纯编译成本（两次相差 1.5%，可复现）；
E–H 是开发者真实重编路径。C/D 的 1 分钟 load 末尾值主要被自身 16 线程抬起（起始值才是外部负载）。

## 3. 与历史基线对照（回退 / 持平 / 改善）

| 口径 | 历史基线 | R51 实测 | Δ | 判定 |
|---|---|---|---|---|
| **clean J16，ccache OFF** | R36 §24.1：**100.78 s** / 1581.5 CPU·s / 231 TU / load 7.0→19.4 | **81.90 / 80.71 s** / 1291.1 / 1270.3 CPU·s / 240 TU / load 3.08→13.83、4.41→14.72 | **−19.3% wall，−19.0% CPU** | **改善** |
| warm clean（`ninja -t clean`，ccache ON） | R36 §24.1：1.55–1.79 s（load 6.5/9.4） | **1.06 s**（286 hit/0 miss，load 3.0） | −31%~−41% | 改善（缓存已热） |
| 新 build 目录首轮（ccache ON） | R38b §25.3：fresh worktree 12.11 s（含 configure/win64 冷段，口径不同） | **1.30 s build**（不含 configure 0.87 s；329 hit/1 miss） | 口径不可直接比 | 持平偏快 |
| 中位 TU 增量（touch+重编，ccache OFF） | R36 §24.1：3.76 s wall（TU 3.24/3.02）；R39 §29.3：`opt/cse.cpp` 3.46–3.47 s | **3.69–3.76 s** wall（TU 3.12–3.18，3 轮中位，load 12.4–12.7） | ≈0% vs R36；+7~9% vs R39 窗口 | **持平** |
| 热 TU 单点（隔离单编） | R39 §30.3：main.cpp 9.18 s、native_sigs 8.44→(拆后)parse 7.5 s；R39 §29.3：call_method 4.04 s（拆后） | main.cpp **9.25 s**、driver/check.cpp **8.83 s**、native_sigs_parse **7.12 s**、native_sigs **3.64 s** | main 持平；native_sigs −5~−9% | **持平/略改善** |
| 纯注释/touch 增量（ccache hit） | R36 §24.1：0.79 s（纯注释改动） | 单 TU **0.59 s**、49 TU **0.55 s**（load ~3–4） | −25%~−30% | 改善（命中路径） |
| 编译器编用户程序（同语料 A/B，413 文件/遍） | 52f8b96 编译器本轮实测中位 **4.13 s** | R51 编译器中位 **4.50 s** | **+8.8%** | **轻微回退（§4.4）** |
| 自举 fixedpoint 冷跑（`--no-cache`） | R50：129.6 / 140.7 s；R43：92.5–96 s | **131.27 s**（user 120.68 + sys 11.03，load 4.67 起） | 持平 vs R50；+37~42% vs R43 | **持平** |

读法与保留：

1. **clean 的改善结论用「墙钟 + 总 CPU 同向」双重佐证**：wall −19.3% 与 CPU −19.0% 一致，且 TU 数更多
   （231→240）仍降 CPU，说明不是单次窗口 load 的假象。跨窗口绝对值（R39 的 190–203 s@load 30–54）不参与比较。
2. R36 的历史窗口 load 7.0→19.4 与本轮 3.1/4.4→13.8/14.7 不同；共享机上**只认同向 + 配对**，不认单点绝对差。
3. R39 定下的「clean J16 < 90 s」目标：本轮低载窗口 80.7–81.9 s **首次低于 90 s**，但 R39 自身对照窗口是
   load 30–54 的双树并发（190–203 s），**不声称目标达成**，只记为「低载窗口实测值」，后续在独占 runner 复核。

## 4. 编译器编用户程序吞吐

命令行：`build/speed2-cold/pyadamas asm -O2 <file> > /dev/null`，`taskset -c 24`，`PYADAMAS_CACHE_DIR=/tmp/p421-*`。

### 4.1 12 基准 -O2（5 轮，窗口 load 6.6 起）

| 基准 | min (ms) | med (ms) | | 基准 | min (ms) | med (ms) |
|---|---|---|---|---|---|---|
| fib | 17.3 | 19.0 | | nqueens | 23.5 | 26.3 |
| sieve | 14.2 | 21.1 | | fannkuch | 23.5 | 26.1 |
| collatz | 18.4 | 21.4 | | matmul | 24.2 | 25.7 |
| binary_trees | 21.1 | 21.7 | | spectral_norm | 22.9 | 30.2 |
| wordfreq | 21.0 | 21.2 | | nbody | 37.8 | 40.5 |
| mandelbrot | 22.0 | 22.1 | | fasta | 22.3 | 22.5 |

**12 基准合计：min 268.2 ms，med 297.8 ms/遍。** 历史无同口径 12 基准数字（旧口径是 413 文件语料），
本轮作为新基线记录；4.4 的 A/B 才是跨版本对照。

### 4.2 tests/run 抽 100 例（`ls tests/run/*.py | sed -n '1~7p' | head -100`）

| rep | 1 | 2 | 3 | 4 | 5 | 中位 |
|---|---|---|---|---|---|---|
| 100 例总墙钟 | 1183 ms | 1180 ms | 1168 ms | 1183 ms | 1162 ms | **1180 ms** |

≈ **11.8 ms/例**（窗口 load 5.95→5.34）。

### 4.3 重负载单例 `tests/run/234_re_opt.py`

3 次：86 / 80 / 84 ms（中位 84 ms）。R35 speed1 文档的基线为 1.44 s、优化后 0.15 s → **当前远快于两者**
（该用例历史上是唯一的大函数压力源，已被 speed1 的位集/regalloc 优化消除）。

### 4.4 同语料 A/B：当前编译器 vs `52f8b96`（R35 speed1，吞吐优化后）编译器

方法：`git worktree add --detach /tmp/wt-s1 52f8b96` + Release 构建（g++ 15.2、-O3，与原口径相同），
语料 = 该 commit 的 413 文件（`tests/run/*.py` + `bench/*/*.py`，排除 `run_compare.py`，从 `git show` 物化到
`/tmp/p421-hist`）；A（当前）/B（52f8b96）交替各跑一遍，`taskset -c 24`，各自独立 modcache（先热身一轮）。

| 干净配对轮 | 1 | 2 | 3 | 4 | 5 | 6(反向顺序) | **中位** |
|---|---|---|---|---|---|---|---|
| A 当前 (ms/413 文件) | 4540 | 4422 | 4457 | 4398 | 4633 | 4570 | **4499** |
| B 52f8b96 (ms/413 文件) | 4131 | 4071 | 4112 | 4137 | 4409 | 4165 | **4134** |
| 比值 A/B | 1.099 | 1.086 | 1.084 | 1.063 | 1.051 | 1.097 | **1.088** |

- **结论：当前编译器编译同一语料比 R35 speed1 慢 +8.8%**（中位 4.50 s vs 4.13 s/遍）。
- 另有 2 轮反向测量因外部 load 飙到 20（其它代理的构建）变成 6.6/5.6 s、4.9/7.8 s → **作废**；
  共享机上只看交替配对的比值，不看绝对墙钟。
- **不归因**：52f8b96 之后 C++ 侧落了 R43–R50 的语言/IR/后端特性（with/setjmp/exception handler、
  IR 框架、vthread 等），默认管线的编译工作量变化不是本报告能拆分的。若下轮要做「编译吞吐回归」专项，
  建议用二分/`-ftime-report` 对同 413 语料做阶段归因（前端/opt/emit 各占比），本轮时间盒内未做。
- 绝对数字不可与历史文档 3.04 s/遍 比（那是 load 5.5–8.2 的窗口；本轮 52f8b96 二进制实测 4.13 s/遍）。

## 5. Top TU / 瓶颈分析

### 5.1 clean J16 并发口径（`.ninja_log`，第二棵冷构建；347 条边、240 C++ TU）

| # | TU | 边时长 (s) | 占 TU 总时长 | 隔离单编 (s) |
|---|---|---|---|---|
| 1 | `src/main.cpp` | 12.89 | 1.11% | **9.25** |
| 2 | `src/driver/check.cpp` | 11.65 | 1.00% | **8.83** |
| 3 | `src/driver/build_units.cpp` | 11.28 | 0.97% | — |
| 4 | `src/lower/call.cpp` | 10.61 | 0.92% | 7.03 |
| 5 | `src/driver/build.cpp` | 10.46 | 0.90% | — |
| 6 | `src/typecheck/typecheck.cpp` | 10.25 | 0.88% | 8.84 |
| 7 | `src/driver/build_parallel.cpp` | 9.72 | 0.84% | — |
| 8 | `src/typecheck/stmt.cpp` | 9.76 | 0.84% | — |
| 9 | `src/backend/block.cpp` | 9.40 | 0.81% | — |
| 10 | `src/backend/codegen.cpp` | 9.15 | 0.79% | — |

- TU 总时长 **1140.4 s**（240 TU，中位 4.54 s），clean wall 80.71 s → 并行度 **14.13/16 = 88%**；
  最大的串行非 TU 边是 `rt_win64_full.a` 归档 15.4 s 与 `rt_core.o` 3.6 s。
- `native_sigs` 组：parse 7.79 s（隔离 7.12）、api 3.92 s（隔离 3.64）——R42 §5 记的「parse 6.9 s、
  main 9.2 s」量级不变，**无回退**。
- **Top5 合计仅 4.90%**：clean 是吞吐受限（wall ≈ 总 CPU/16），没有可拆的单点瓶颈。

### 5.2 隔离单 TU（`taskset -c 24`，3 轮中位，ccache OFF，窗口 load 4.6–5.0）

| TU | min (s) | med (s) | 备注 |
|---|---|---|---|
| `src/main.cpp` | 9.25 | 9.26 | 当前单点最热 |
| `src/driver/check.cpp` | 8.83 | 8.89 | 编辑热点（423 行源文件） |
| `src/typecheck/typecheck.cpp` | 8.84 | 8.93 | |
| `src/cimport/native_sigs_parse.cpp` | 7.12 | 7.14 | R39 7.5（−5%） |
| `src/lower/call.cpp` | 7.03 | 7.05 | |
| `src/cimport/native_sigs.cpp` | 3.64 | 3.65 | R39 4.0（−9%） |

### 5.3 `-ftime-report` 相位（同一条编译命令，隔离）

| TU | TOTAL (s) | phase parsing | phase opt and generate | template instantiation |
|---|---|---|---|---|
| `driver/check.cpp` | 9.28 | 2.41 s (26%) | 4.98 s (54%) | **2.36 s (25%)** |
| `main.cpp` | 9.75 | 3.14 s (32%) | 5.09 s (52%) | **2.45 s (25%)** |
| `lower/call.cpp` | 7.34 | 1.65 s (22%) | 5.09 s (69%) | 1.21 s (16%) |

### 5.4 读法

1. **clean 不追 TU 拆分（三轮复现）**：Top5 仅 4.9%，任何单 TU 减半只影响 wall 的 ~0.5%（且新增 TU 首编
   还要付公共头成本）。clean 的杠杆是**减少总编译 CPU**（头文件/模板卫生），不是切 TU。
2. **编辑延迟有真实热点**：main.cpp / driver/check.cpp 单编 ≈9 s，其中 check.cpp 源文件只有 423 行，
   parse+模板实例化合计 51% → 时间几乎全在头链（`driver/build.h` → `ir/ir.h`/`ir/module.h` + `typecheck/builtin_sigs.h`，
   以及 `<filesystem>`/`<map>`/`<algorithm>` 等模板重头）。改 driver 三个 TU（check/build_units/build，
   合计 33.4 s@J16）是当前最慢的编辑路径。

## 6. 建议（未实施，留给 lead 拍板）

1. **driver 头链瘦身（编辑延迟专项，收益明确）**：`driver/check.cpp` 423 行却要 8.83 s；`-ftime-report` 显示
   parse 26% + 模板实例化 25%。把 check.cpp 对 `ir/ir.h`、`typecheck/builtin_sigs.h` 的重依赖收敛为窄声明头
   （前向声明 + 少量类型下沉到 .cpp），并复核 `driver/build_units.cpp`/`build.cpp` 是否共享同一头链。
   参考 R38b §28/R39 §30 的头文件瘦身量级（热 TU −54%、parse/TU 中各 −10~25%），预期这簇单点编辑 −20~30%
   （≈2 s/次）、clean 总 CPU −2~3%；必须逐字节等价（生成 asm）验证。
2. **clean 的最后一个 >10% 杠杆：构建档位 -O3→-O2 拍板**。历史 R15/R16/R19 同窗口配对实测 clean
   **−8.1%~−11.2%（J8）**、编译器自身吞吐中性（−0.3% 级）、生成 asm/基准输出**逐字节相同**；本轮 clean J16
   81.3 s，若 −10% 约 73 s。代价是编译器二进制自身慢一点（不影响用户程序产物），这是多轮记「需拍板」而
   一直未实施的唯一 >10% clean 杠杆。建议下轮在独占 runner（或本机低载窗口）用配对脚本复测后拍板；
   若不接受编译器运行变慢，则 clean 只能继续靠头文件/模板卫生小步走。

## 7. 复现命令

```bash
git -C /src/luo-proj/pyadamas worktree add -b p421-speed2 /src/luo-proj/.wt/p421-speed2 6ba6bf5e
cd /src/luo-proj/.wt/p421-speed2

# A/B: ccache 默认 / 关
cmake -S . -B build/speed2 -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/speed2 -j16                      # A: 新目录首轮（共享缓存已热）
ninja -C build/speed2 -t clean && cmake --build build/speed2 -j16   # B: warm clean

cmake -S . -B build/speed2-cold -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
/usr/bin/time -f '%e %U %S' cmake --build build/speed2-cold -j16    # C/D: clean 冷构建

# 增量：touch + 重编（ccache OFF 口径）；TU 时长看 .ninja_log
touch src/opt/opt.cpp && /usr/bin/time -f '%e %U %S' cmake --build build/speed2-cold -j16
touch src/lower/*.cpp && /usr/bin/time -f '%e %U %S' cmake --build build/speed2-cold -j16

# Top TU：解析 .ninja_log（start/end 列差即边时长）
# 隔离单 TU / 相位：从 compile_commands.json 取命令，taskset -c 24 执行，加 -ftime-report

# 编译器吞吐：12 基准 + 100 例 + 同语料 A/B
taskset -c 24 build/speed2-cold/pyadamas asm -O2 bench/compare/fib.py > /dev/null
git -C /src/luo-proj/pyadamas worktree add --detach /tmp/wt-s1 52f8b96  # 旧编译器 A/B

# 自举 fixedpoint 冷跑
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --no-cache \
  --stage0 build/speed2-cold/pyadamas --rt-o build/speed2-cold/rt.o
```

## 8. 未做 / 风险 / 负结论

- **未做**：-O3→-O2 实测（只引用 R15/R16/R19 历史）；PCH（§22/§24.2 多轮判负，未重开）；编译吞吐回退的阶段归因
  （前端/opt/emit 拆分）；本轮纯测量，不跑套件/difftest（未改代码）。
- **窗口噪声**：共享机 load 在 3–20 之间起伏；cross-window 绝对墙钟不可比，本报告结论只用「同窗口配对」
  （§3 的 R36 对比是唯一跨窗口项，用 wall+CPU 同向佐证并标注 load）或「同窗口交替比值」（§4.4）。
- **R39 <90 s 目标**：本窗口 80.7/81.9 s 低于 90 s，但对照窗口口径不同（load 30–54、双树并发），
  **不声称达成**；建议独占 runner 复核。
- **2 例 lang-gaps 用例**：`tests/run/340_exc_class_value.py`、`341_io_stringio.py` 在当前 HEAD `asm -O2`
  直接编译失败（`build/lead` 二进制同样失败 → **非本轮回归**，属既有缺口/需特定 flag），吞吐统计已排除。
- ccache 共享缓存 5.5/20 GiB、命中 92.15%，无需清理；`build/speed2*` 为私有目录，未触碰 `build/lead`。
- 工时：~40 min（构建矩阵 ~15 min、增量/Top TU/相位 ~12 min、用户程序吞吐 + A/B ~8 min、fixedpoint ~2.5 min、文档 ~3 min）。

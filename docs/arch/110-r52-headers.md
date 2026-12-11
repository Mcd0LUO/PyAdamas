# 110 — R52 编译速度：driver 头链瘦身（-H / -ftime-report 归因 + 最小实施 + A/B）

> 基线：master `dda8de78`（R51 合并后）。私有 worktree `/src/luo-proj/.wt/p422-hdr1`、私有构建目录
> `build/hdr1`（开发用，ccache ON）、`build/mod`（A/B，`-DPYADAMAS_USE_CCACHE=OFF`）；基线对照组为
> 同 commit 的独立 worktree `/src/luo-proj/.wt/p422-hdr1-base` + `build/base`。**未触碰 `build/lead`**。
> 机器：Xeon Gold 6252（本会话 cpuset 24-47,72-95），g++ 15.2.0 / clang++ 21.1.8 / cmake 4.2.3 / ninja 1.13.2；
> 多租户共享机，load 逐行注记；单 TU 与吞吐测量一律 `taskset` 绑核。

## 0. 结论摘要

1. **归因成立**：`driver/check.cpp`（423 行源文件）单编 9.2–9.4 s 的时间不在源码，而在头链 ——
   `driver/build.h`（1974 ms/含 205 头的 `<memory>` 链）、`<filesystem>`（640 ms，经 `bits/fs_path.h`
   拉进 `iomanip → quoted_string → sstream/istream/ostream` 整条链）、`ir/module.h → model/module_info.h`、
   `typecheck/typecheck.h`。check.cpp **从不使用** `Program`/`ModuleUnit`，却为两个声明吃了整个 build.h。
2. **最小瘦身已实施并量化**：新增 2 个轻头（`driver/build_check.h`、`driver/timing.h`），把 check 入口声明、
   构建计时时间戳从重头链里拆出；`build.h` 去掉本头不用的 `<functional>` 与 `typecheck/builtin_sigs.h`；
   `modules.h` 改为前置声明（drop `build.h`+`common/ast.h`）；`check.cpp` 的 `<filesystem>` 收为 util 的一个
   小工具；顺手清掉 5 个拆分 TU 里从未使用的重模板头，并把 4 处 `std::ranges::` 用法换回 `std::` 以去掉 `<ranges>`。
3. **单点编辑收益（实测）**：driver 簇 18 TU + main 隔离单编总 CPU **93.01 → 88.73 s（−4.6%）**；
   热点 `check.cpp` **9.41 → 8.54 s（−9.2%）**、`build_units.cpp` **8.48 → 7.67 s（−9.6%）**、
   `lock_util.cpp` −14.1%、`manifest.cpp` −10.1%（parse 相位合计 −10.0%）；真实增量路径（touch + `ninja -j16`）
   `check.cpp` **9.17 → 8.12 s（−11%）**、`build_unit.cpp` 7.29 → 6.94 s（−5%）。
4. **目标判定**：单点 −20~30% **未达**（可回收的头链成本只有 ~1.2 s，剩余 5.2 s 是本 TU 的模板实例化/代码生成，
   见 §4.1/§7）；**clean CPU −2~3% 不可达** —— driver 簇只占 clean 总 CPU 的 ~7.3%，全簇减 4.6% 只换来
   ≈ −0.33% clean CPU（§4.2 的 4 棵 clean J16 构建噪声 ±2%，无法分辨此量级）。
5. **零回归**：生成代码**逐字节相同** —— 全语料 856 文件 `asm -O2` 的 sha256 **856/856 相同**、12 基准可执行
   文件 **12/12 逐字节相同**；T5 全闸门结果见 §6。吞吐中性（856 文件/遍配对中位 8890 vs 8887 ms，−0.03%）。
6. **替代建议**：clean 的大杠杆已不在 driver 头链（§7）：PCH 历史实测 clean −7.5% 但与 ccache 互斥；
   R51 §6.2 建议的 `-O3→-O2` 在本树**早已是默认**（R19 起 `PYADAMAS_RELEASE_O3=OFF`）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 源码 | 基线 worktree `p422-hdr1-base` @ `dda8de78`；改动 worktree `p422-hdr1`（分支 `p422-hdr1`） |
| 构建目录 | `build/base`（基线）/ `build/mod`（改动）：`cmake -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF` |
| clean 构建 | `ninja -C <dir> -j16`，N=2 轮交替（BASE1→MOD1→`-t clean`→MOD2→BASE2），`/usr/bin/time -f '%e %U %S'` |
| 单 TU | `/usr/bin/c++ -I src -I <build> -O2 -DNDEBUG -std=c++23 -ftime-report -c <tu>`，2×base + 2×mod **ABBA** 交替、`taskset` 绑核、取 min |
| 增量 | `touch src/driver/<tu>.cpp && ninja -C <dir> -j16 pyadamas`（ccache OFF，含链接），2 轮交替 |
| 吞吐 | 同一语料 856 文件（`tests/run/*.py` + `bench/*/*.py`，排除 `run_compare.py`）`asm -O2`，`taskset -c 46`，各自私有 modcache 先热身 1 遍再 3 遍配对 |
| 相位 | GCC 15 `-ftime-report`（parse / lang. deferred / opt and generate / template instantiation）；GCC 无 `-ftime-trace` |

## 2. 头链分析

### 2.1 `-H` 头计数（GCC，直接/传递 include 事件数 / 去重头文件数）

| TU | 改前 | 改后 | 去重头 Δ |
|---|---|---|---|
| `driver/check.cpp` | 440 / 361 | 390 / 321 | **−40（−11.1%）** |
| `driver/build_units.cpp` | 438 / 359 | 402 / 332 | −27（−7.5%） |
| `driver/build.cpp` | 510 / 414 | 476 / 391 | −23（−5.6%） |
| `main.cpp` | 501 / 408 | 492 / 403 | −5（−1.2%） |

`driver/build.h` 自身占 check.cpp 改前 include 事件的 310/440；其直接子头里 `<memory>` 子树 205 个
（libstdc++ 15 的 `bits/unique_ptr.h → ostream → ios` 链）、`<map>` 68、`<functional>` 15（→ `<format>` 转发）。

### 2.2 clang `-ftime-trace`（仅相对归因：GCC 无该选项；check.cpp 改前，clang 21 墙钟 8.89 s）

| # | 头（inclusive parse 时长） | ms | 说明 |
|---|---|---|---|
| 1 | `src/driver/build.h` | 1974 | check.cpp 只需要其中两个函数声明 |
| 2 | `src/ir/module.h` | 649 | 经 build.h；只为 `ModuleInfoPtr` |
| 3 | `src/model/module_info.h` | 648 | typecheck 全链共用 |
| 4 | `<filesystem>` | 640 | check.cpp 只调一次 `is_regular_file` |
| 5 | `src/typecheck/typecheck.h` | 611 | 真正需要（TypeChecker） |
| 6 | `src/typecheck/types.h` | 597 | 同上 |
| 7 | `<bits/fs_path.h>` | 531 | `<filesystem>` 内部（iomanip 链） |
| 8 | `<memory>` | 423 | unique_ptr/ostream 链 |
| 9 | `<iomanip>` | 389 | 由 filesystem 拉入，check.cpp 不用 |
| 10 | `<bits/quoted_string.h>` | 383 | 同上（→ `<sstream>` 382 / `<istream>` 360 / `<ostream>` 336 / `<format>` 325） |

 说明：inclusive 时长含子头，列与列不可相加；`<chrono>` 隔离单编 1.40 s（libstdc++ 15 的 chrono 带 `<sstream>`/
`<format>` 链），而 `driver/build_units.h` 只为 4 个 `time_point` 就 include 了它。

### 2.3 GCC `-ftime-report` 相位（改前，隔离单编，load 4.79）

| TU | TOTAL | parsing | lang. deferred | opt and generate | template inst. |
|---|---|---|---|---|---|
| `driver/check.cpp` | 9.25 | 2.45（27%） | 1.84（20%） | 4.95（53%） | 2.32（25%） |
| `driver/build_units.cpp` | 8.20 | 2.69（33%） | 1.52（19%） | 3.98（49%） | 2.31（28%） |
| `driver/build.cpp` | 7.37 | 3.24（44%） | 1.43（19%） | 2.69（37%） | 2.39（32%） |

读法：parse + deferred（≈模板实例化）合计 50–63%，而源文件只有几百行 → 成本在头链；但 check.cpp 的
`opt and generate`（4.95 s）也来自头链带入的模板实例化产物，因此瘦身的收益一部分会落在 parse、一部分落在 dgen。

### 2.4 可回收的四类链（本报告的处理对象）

1. `check.cpp → build.h`（仅 2 个 extern 函数 + 1 个 `using`，不需要 `Program`/`ModuleUnit`/`ir/ir.h`）；
2. `check.cpp → <filesystem>`（1 处 `is_regular_file`；`util.cpp` 已包含 filesystem，加一个薄封装即可）；
3. `build_units.h → <chrono>`（4 个 `steady_clock::time_point`，被 4 个 driver TU 包含）；
4. `modules.h → build.h + common/ast.h`（lock/manifest/lock_util 只查模块表，只用到 `ModuleUnit` 引用参数与 `StmtPtr` 别名）；
   外加：R39/R42 拆分 TU 时**复制过来但从未使用**的重模板头（`<sstream>`/`<thread>`/`<deque>`/`<ranges>` 等）。

## 3. 实施（不改变任何运行时语义与生成代码）

| # | 文件 | 改动 |
|---|---|---|
| 1 | `src/driver/build_check.h`（新） | `CheckLookup`/`check_hard_errors`/`load_check_lookup` 从 build.h 拆出（`<functional>`+`<string>`+`<vector>`+`typecheck/types.h`），`check.cpp` 改 include 本头；`main.cpp` 显式 include |
| 2 | `src/driver/build.h` | 删 `#include <functional>`（仅 CheckLookup 用）与 `#include "typecheck/builtin_sigs.h"`（本头不用；用到 `builtin_module` 的 build_unit/build_units/check 改为显式 include） |
| 3 | `src/driver/timing.h`（新） | `UnitTimeNs=int64` 纳秒 + `unit_now_ns()`（`clock_gettime(CLOCK_MONOTONIC)`，与 libstdc++ `steady_clock` 同源）/`unit_ns_to_ms()`；`build_units.h` 的 `UnitTiming` 改用之（4 个成员） |
| 4 | `build_units.cpp` / `build_unit.cpp` / `build_parallel.cpp` | 计时点改 `unit_now_ns()`；`build_unit.cpp` 因此不再需要 `<chrono>`；`build_parallel.cpp` 的 `t_as` 改 int64（诊断输出口径不变） |
| 5 | `src/driver/check.cpp` | include `driver/build_check.h`；删 `<filesystem>`，`is_regular_file` 改用 `driver/util.h` 的新薄封装（实现仍在 util.cpp 的 std::filesystem，语义相同） |
| 6 | `src/driver/modules.h` / `.cpp` | 头只前置声明 `struct ModuleUnit; struct Stmt; using StmtPtr=std::unique_ptr<Stmt>;`（与 `common/ast.h` 同名别名同型，可重声明），删 `build.h`/`common/ast.h`；modules.cpp 补显式 include |
| 7 | `build.cpp` / `build_unit.cpp` / `build_parallel.cpp` / `build_cache.cpp` / `main.cpp` | 删除从未使用的重模板头；4 处 `std::ranges::any_of/sort/unique/find` 换成 `<algorithm>` 里的 `std::` 版本 → 去掉 `<ranges>` |

约束遵守：没有改函数逻辑、没有改数据结构、没有改 `-O2` 生成路径；`PYADAMAS_TIMING` 的数值口径不变（同一
CLOCK_MONOTONIC 时钟源），只是载体从 `time_point` 变成 int64。

## 4. 数据

### 4.1 driver 簇隔离单编 A/B（ABBA，4 次编译/TU，min；窗口 load 7–19）

| TU | base (s) | after (s) | Δ | parse base→after | opt+gen base→after |
|---|---|---|---|---|---|
| `driver/check.cpp` | 9.41 | 8.54 | **−9.2%** | 2.39 → 1.87 | 5.21 → 5.26 |
| `driver/build_units.cpp` | 8.48 | 7.67 | **−9.6%** | 2.90 → 2.05 | 4.09 → 4.10 |
| `driver/lock_util.cpp` | 4.39 | 3.77 | **−14.1%** | 1.77 → 1.57 | 1.81 → 1.51 |
| `driver/manifest.cpp` | 5.36 | 4.82 | **−10.1%** | 1.78 → 1.57 | 2.89 → 2.51 |
| `driver/build_unit.cpp` | 7.66 | 7.22 | −5.7% | 3.18 → 2.36 | 3.09 → 3.07 |
| `driver/lock.cpp` | 7.53 | 7.19 | −4.5% | 1.91 → 1.73 | 4.13 → 4.50 |
| `driver/build.cpp` | 8.08 | 7.73 | −4.3% | 3.45 → 3.14 | 3.01 → 3.01 |
| `driver/build_parallel.cpp` | 6.96 | 6.73 | −3.3% | 3.22 → 2.98 | 2.20 → 2.21 |
| `main.cpp` | 9.49 | 9.22 | −2.8% | 3.22 → 3.04 | 5.24 → 5.19 |
| `driver/link_win64.cpp` | 2.96 | 2.94 | −0.7% | — | — |
| `driver/build_cache.cpp` | 6.14 | 6.12 | −0.3% | — | — |
| `driver/build_manifest.cpp` | 3.37 | 3.35 | −0.6% | — | — |
| `driver/modules.cpp` | 5.28 | 5.42 | +2.7%（噪声；显式补 include 与传递包含等价） | — | — |
| `driver/progcache.cpp` | 2.83 | 2.86 | +1.1% | — | — |
| `driver/program_opts.cpp` | 1.70 | 1.72 | +1.2% | — | — |
| `driver/util.cpp` | 2.38 | 2.44 | +2.5%（新增一行 helper） | — | — |
| `driver/link.cpp` / `sha256.cpp` | 0.49 / 0.50 | 0.49 / 0.50 | 0 | — | — |
| **合计（18 driver TU + main）** | **93.01** | **88.73** | **−4.6%（−4.28 CPU·s）** | 36.66 → 32.98（−10.0%） | 39.74 → 39.34（−1.0%） |

读法：收益集中在本报告动过的 5 个 TU（check/build_units/build_unit/build_parallel/build 与
lock_util/manifest/lock）；build_unit/build_parallel/build 的 parse 也降了（3.18→2.36 等），但因为它们
本来就经 `<thread>`/`<filesystem>` 间接包含 `<chrono>`/`<sstream>`/`<format>`，删显式 include 只回收了重复部分。

### 4.2 clean J16（ccache OFF，2 轮交替；`ninja -j16`，wall + user+sys CPU）

| # | 构建 | wall (s) | user+sys (CPU·s) | load (1min) |
|---|---|---|---|---|
| 1 | BASE1 | 83.18 | 1326.2 | 8.16 → 16.09 |
| 2 | MOD1 | 82.66 | 1309.3 | 16.09 → 17.98 |
| 3 | MOD2（clean 后） | 81.37 | 1204.3 | 17.98 → 18.60 |
| 4 | BASE2（clean 后） | 79.79 | 1179.8 | 18.60 → 18.71 |

- **同配对 Δ**：第 1 对 CPU −1.3% / wall −0.6%；第 2 对 CPU +2.1% / wall +2.0%（方向相反）。
- **噪声来源**：每对里第 2 个构建总是 CPU 更低（1326→1309、1204→1180），即页缓存预热顺序效应主导；
  本改动的 clean CPU 量级 = 逐 TU 求和 **−4.3 CPU·s ≈ −0.33%**（分母 1270–1326 CPU·s），落在 ±2% 噪声带内，
  **clean J16 无法分辨**，只能以隔离单编求和为准。
- 结论：**clean CPU 变化 ≈ −0.3%（不可与 0 区分）**，与 §7 的定量解释一致。

### 4.3 真实增量编辑延迟（`touch` + `ninja -j16 pyadamas`，ccache OFF，含链接；2 轮交替）

| 文件 | base | after | Δ |
|---|---|---|---|
| `src/driver/check.cpp` | 9.17 / 9.04 s | **8.12 / 8.05 s** | **−11.5% / −10.9%** |
| `src/driver/build_unit.cpp` | 7.27 / 7.31 s | 6.96 / 6.91 s | −4.3% / −5.5% |

### 4.4 编译器编用户程序吞吐（856 文件/遍，`asm -O2`，taskset -c 46，配对 3 轮）

| rep | base (ms/遍) | after (ms/遍) |
|---|---|---|
| 1 | 8846 | 8973 |
| 2 | 9759（外部负载尖峰） | 8887 |
| 3 | 8890 | 8878 |
| **中位** | **8890** | **8887** |

**−0.03%，中性**（改动不触及编译器运行期逻辑；±1% 为共享机噪声）。

## 5. 零差异证据（生成代码）

- 全语料 **856 文件**（`tests/run/*.py` + `bench/*/*.py`，排除 `run_compare.py`）`asm -O2` 输出 sha256：
  基线编译器 vs 改动编译器 **856/856 逐字节相同**。
- 12 个 classic 基准 `build -O2 --rebuild` 可执行文件：**12/12 逐字节相同**。
- `PYADAMAS_TIMING=1` 输出的字段/语义不变（同一 CLOCK_MONOTONIC 时钟；仅载体类型变化）。

## 6. 闸门（T5：`--merge --full`）

- 环境：`PYADAMAS_BIN=build/mod/pyadamas SUITE_BUILD_DIR=build/mod CHECKALL_SKIP_BUILD=1 bash tools/checkall.sh --merge --full --base dda8de78`（worktree 内，未碰 `build/lead`）。
- **结果：全部通过（GATE_EXIT=0，TOTAL 11:01.00，loadavg 结束 4.09/5.31/7.54）**：

| 门 | 结果 | 判据 |
|---|---|---|
| suite | **PASS 814 ran ok / 0 失败**（53.6s） | 全量套件 |
| difftest（T1 全量） | **PASS 744 用例 / 0 不一致**（28.5s） | -O0 vs -O2 生成产物 |
| check_size / binary_size / win64 / mn | PASS（6.8s / 0.14s / 4.35s / 2.35s） | ≤1200 行、体积、cross-target、M:N 骨架 |
| selfhost-ast / -check / -canonical / -e2e / -io | **740/740、878/878、414/414（ir_ok 414、runtime_ok 83/331 抽样）、36/0、10/0** | T4 自举对拍 |
| fixedpoint（T4-FIXPOINT，强制新鲜） | **PASS 2:23.15：P1==P2（2,709,327 行逐字节）、stage2==stage3、行为等价 43/48（skip 5）** | stage2 不动点 + 行为 |
| cache_key / bench-12x4 / pin-realistic | **PASS（52.8s / 48/48 逐字节 / 37.2s）** | 缓存失效键、12 基准×4 档、realistic 钉核 A/B |
| netbench | **PASS 48.9s**（A/B M=1,4,8×7 + 缩放 10% + 稳定性 ×10） | 网络运行期门禁 |
| git-status | PASS 17 项变更（= 本次改动面） | 工作树无越界改动 |
| avx512_vect / vect-variants / perf-baseline | **SKIP**（本机 `perf_event_paranoid=4`，无 CAP_PERFMON） | 与代码无关，R51/AGENTS 同口径 |

说明：本改动不触及 selfhost/ 输入、runtime/ 与 codegen，canonical 414/414 与 R51 基线一致（旧例零回归）；
fixedpoint 为新鲜跑（T5 强制无缓存），stage1 全链路在 fixedpoint 内完成。

## 7. 结论、目标判定与替代建议

### 7.1 目标判定

| 目标 | 实测 | 判定 |
|---|---|---|
| 单点编辑 −20~30% | check.cpp −10.8%（增量）/ −9.2%（隔离单编），build_units −9.6% | **未达** |
| clean CPU −2~3% | 逐 TU 求和 −4.28 CPU·s ≈ **−0.33%**；clean J16 实测在 ±2% 噪声带内 | **不可达（定量解释见 7.2）** |
| 不改生成代码 | 856/856 asm、12/12 exe 逐字节相同 | **达成** |

### 7.2 为什么 clean CPU 到不了 −2~3%

clean 的总 CPU 是 240 个 TU 的合计（1270–1326 CPU·s），driver 簇（18 TU + main）只占 **93 / ~1280 ≈ 7.3%**。
本报告把整簇压了 4.6%；要有 −2~3% 的总收益，需要整簇 **−27%~−41%**，即还要再砍掉 25–35 CPU·s —— 这要求
“头链可回收成本”达到簇内 30% 量级，而实测头链可回收部分（build.h/chrono/filesystem/重复 include）在簇内只有
≈ 15 CPU·s（本报告已回收 4.3）。**结论：R51 §6.1 的 clean CPU −2~3% 预估计的前提（driver 簇占比）不成立**，
该目标应改记为“编辑延迟专项”，而不是 clean 吞吐。

### 7.3 单点 −20~30% 为什么不可达（剩余 5.2 s 是什么）

`check.cpp` 改后 8.54 s 里 parse 1.87 s、opt+gen 5.26 s。opt+gen 是**本 TU 自身**的模板实例化/代码生成：
`check_build_info` 对 `std::map`/`std::set`/`std::vector` 的密集操作、`ClassInfo` 拍平循环、`std::function` 捕获
等，都在 check.cpp 里实例化一次；clang trace 中 `Total InstantiateFunction 2.24 s / InstantiateClass 2.18 s`。
继续砍头链的边际已很小；要再降只能**按功能拆 TU**（R39 做法）或改数据结构，两者都超出“头链瘦身”范围。

### 7.4 替代建议（给 lead 拍板）

1. **编辑延迟专项：拆 `driver/check.cpp`（推荐）**。按 R39 的纯代码移动法把 `check_build_info`（接口拍平）
   与 `check_load/check_load_file` 拆成 2 个 TU：预计 check 单点 8.5 s → ~4.5–5 s（−40%），clean 中性
   （新 TU 首编 ≈ 拆出节省，R51 §5.4 已验证 Top5 拆 TU 不降 clean）。风险：纯代码移动、需 asm/行为等价验证。
2. **PCH（已知结论，不作为本轮结论）**：`-DPYADAMAS_PCH=ON` 历史实测 clean −7.5%、单 TU −8~−18%，
   但对 ccache 100% uncacheable（[compile-speed.md](../compile-speed.md) §11.4）→ 只建议冷构建/CI 开，本地默认保持 OFF。
3. **clean 的大杠杆已不在“头链”**：本树 `CMakeLists.txt` R19 起 Release 默认 `-O2 -DNDEBUG`（`PYADAMAS_RELEASE_O3`
   默认 OFF；本轮 4 棵构建目录 CMakeCache 均为 `-O2`），R51 §6.2 提的 `-O3→-O2` **已是现状**、不是可用项。
   剩下的是 PCH/ccache 策略与 `src/` 全树的 include 卫生。
4. **全树 unused-include 扫描（供下轮排期，本轮未实施）**：脚本对 239 个 `src/**/*.cpp` 扫“直接 include 重头但
   文件中无对应使用”的事件 = 100 处，按边际成本上限估 ≤28 CPU·s（≈2.2%）；但多数头已被项目头间接带入，
   本轮 driver 经验是 5 个 TU 清 20 个重头只换回 4.3 CPU·s（实际/上限 ≈ 0.16）→ 乐观可落地 ~4–6 CPU·s（≈0.3–0.5%），
   需要逐 TU 验证 + 全量闸门（估 1–2h）。不值得作为 clean 主攻。

### 7.5 负结论清单

- “单点编辑 −20~30%”在本 TU 结构下**无法靠头链瘦身达到**（上限 −12%：check 9.4→8.3 左右）。
- “clean CPU −2~3%”**不成立**（driver 簇占比 7.3%；实测 −0.33% 且不可分辨）。
- 拆 TU 是 clean 的中性操作（R51 已三轮复现），**不要用拆 TU 解释 clean 收益**；它只改善编辑延迟。
- `std::filesystem`/`<chrono>`/`<sstream>` 只要 TU 里还有 `<thread>`/<filesystem> 等使用者，删显式 include
  **不产生收益**（build_unit/build_parallel/build 的实测即如此）—— 后续 include 卫生要按“最终包含树”判，而非按源文件字面。

## 8. 复现

```bash
# 基线 + 改动两棵树
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p422-hdr1-base dda8de78
git -C /src/luo-proj/pyadamas worktree add -b p422-hdr1 /src/luo-proj/.wt/p422-hdr1 dda8de78
cmake -S /src/luo-proj/.wt/p422-hdr1-base -B /src/luo-proj/.wt/p422-hdr1-base/build/base \
      -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
cmake -S /src/luo-proj/.wt/p422-hdr1 -B /src/luo-proj/.wt/p422-hdr1/build/mod \
      -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF

# 单 TU ABBA（base, mod, mod, base；绑核；-ftime-report 取 TOTAL/parse/dgen）
/usr/bin/c++ -I $W/src -I $W/build/{base|mod} -O2 -DNDEBUG -std=c++23 -ftime-report \
    -c $W/src/driver/check.cpp -o /tmp/check.o 2> /tmp/check.rep

# 增量编辑延迟
touch /src/luo-proj/.wt/p422-hdr1/src/driver/check.cpp
/usr/bin/time -f '%e %U %S' ninja -C /src/luo-proj/.wt/p422-hdr1/build/mod -j16 pyadamas

# 零差异：全语料 asm sha256
for f in tests/run/*.py bench/*/*.py; do case $f in *run_compare*) continue;; esac; \
  PYADAMAS_CACHE_DIR=/tmp/mc $C asm -O2 "$f" 2>/dev/null | sha256sum; done > /tmp/asm-<side>.txt
diff /tmp/asm-base.txt /tmp/asm-mod.txt   # 期望无输出

# T5 闸门（私有构建）
PYADAMAS_BIN=$PWD/build/mod/pyadamas SUITE_BUILD_DIR=$PWD/build/mod CHECKALL_SKIP_BUILD=1 \
  bash tools/checkall.sh --merge --full --base dda8de78
```

## 9. 与 R51 的关系

本报告落实 R51 `docs/arch/107-r51-compile-speed.md` §6 建议 ①（driver 头链瘦身），结论是：
**① 的编辑延迟收益真实但只有 −10% 量级（不是 −20~30%），clean 侧 −0.3%（不是 −2~3%）**；
R51 §5.4 的“clean 靠减少总编译 CPU，不靠拆 TU”继续成立；建议 ① 的后续应转为 §7.4-1 的 check.cpp 拆 TU。

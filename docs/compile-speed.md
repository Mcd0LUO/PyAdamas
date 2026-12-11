# pyadamas 编译器自身构建速度优化（测量先行）

分支 `speed`（worktree /tmp/wt-speed，基线 commit 3e94c26 = 0.306）。
主口径：**构建编译器项目本身的墙钟时间**（cmake --build 全量/增量）；
副口径：pyadamas 编译用户程序的吞吐（time pyadamas build bench/realistic/*.py）。

## 0. 测量环境（多租户，所有数字都带负载注记）

- CPU：Intel Xeon Gold 6252 @ 2.10GHz，整机 96 逻辑核；本会话 affinity 被限制在
  24-47,72-95（48 逻辑核 ≈ 24 物理核，超线程）。统一 `-j32`。
- **多租户**：主树另有代理在集成 vthread（持续构建/跑测试），整机 load 在测量窗口内
  3～49 波动。同一配置的重复测量可差 1.8×（dev 全量 46.7s vs 85.6s）。
  因此所有 A/B 采用**交替轮转**（base,exp,base,exp,…）抵消负载漂移，取中位数。
- 工具链：GCC 15.2.0 (Ubuntu 15.2.0-16ubuntu1)，CMake 4.2.3，Ninja 1.13.2，
  GNU ld 2.46（**仅 bfd**；lld/mold/gold 均不存在，uid=1003 无安装权限）。
  ccache 4.12.3 可用。
- 构建结构：89 个 C++ TU（C++23，-Wall -Wextra -Werror …）+ 34 个运行时 C 部件
  （固定 -O2）+ 34 个 ASan 运行时 C 部件（固定 -O1+asan，`ALL` 默认构建）
  + 2 次 ld -r 合并 + 1 次可执行链接。
- 预处理规模（compile_commands 逐 TU `-E` 计行）：**总计 10,535,456 行**，
  中位 125,800 行/TU，最大 driver/build.cpp 145,572 行；~95% 是标准库头文本。
  （docs/development.md 的「10 万行」是单 TU 口径。）
- 相位分析（driver/build.cpp，dev flags，`-ftime-report -fsyntax-only`，10.25s）：
  parsing 66%（其中 **template instantiation 53%**、overload resolution 29%），
  preprocessing 仅 3%，deferred templates 34%。
  → 瓶颈是**每个 TU 重复实例化标准库模板**，不是预处理文本量。
- 头文件包含分析（传递闭包，89 TU）：
  - 项目头：common/token.h/ast.h 80 TU，syntax/parser.h/lexer.h 79，typecheck/typecheck.h 74，
    **typecheck/types.h 74 TU**（全部经 typecheck/typecheck.h 间接包含，无直接包含），
    ir/ops.h/ir_types.h 62，ir/module.h 60，lower/lower.h 41。
  - 标准库头（按覆盖 TU 数）：vector 88、string 86、**format 85**、algorithm 82、
    memory 82、optional 82、unordered_map 81、variant 80、**ranges 74**、
    functional 74、map 63、**expected 61**。
  - 重构方向（未做，太深）：typecheck/types.h 被 74/89 TU 拖着走；
    <format>/<ranges>/<expected> 是 libstdc++ 最重的模板头，
    项目头里「顺手 include」是主要扩散源。

## 1. 基线（原始 CMake，-j32，clean 全量 = ninja -t clean 后构建）

configure 耗时：dev 1.49s，release 1.34s（一次性，可忽略）。

注意：仓库 dev preset 实际是 `-g -Og`、release preset 实际是 `-O3 -DNDEBUG`
（CMake 默认）；按任务口径基线用裸 `-DCMAKE_BUILD_TYPE=Debug`（= -g/-O0）
与 `Release`（= -O3 -DNDEBUG）。

| 配置 | 3 次 clean 全量 (s) | 中位 | 负载窗口 (1min load) |
|---|---|---|---|
| dev (-O0 -g) 第一轮 | 84.95 / 48.57 / 61.80 | **61.80** | 16→36 |
| dev (-O0 -g) 第二轮 | 46.67 / 85.56 / 73.62 | **73.62** | 8→42 |
| dev 交替对照轮（负载平稳） | 48.49 / 51.95 / 48.33 | **48.49** | ~29 |
| release (-O3) 第一轮 | 66.80 / 70.45 / 91.25 | **70.45** | 36→49 |
| release (-O3) 第二轮 | 60.70 / 59.62 / 58.88 | **59.62** | 42→30 |

docs/development.md 标称 idle 机器 dev 全量 ~4.7s；本测量窗口机器从未完全空闲，
绝对值偏大是负载所致，**A/B 结论以交替轮转的相对差为准**。

### Top10 重 TU（.ninja_log，第二轮最后一次构建，负载下绝对值）

| dev (-O0) | s | release (-O3) | s |
|---|---|---|---|
| driver/build.cpp | 45.4 | driver/build.cpp | 35.7 |
| lower/class.cpp | 43.7 | typecheck/expr.cpp | 31.6 |
| lower/lower.cpp | 43.7 | typecheck/builtin_sigs.cpp | 30.8 |
| typecheck/typecheck.cpp | 39.5 | typecheck/typecheck.cpp | 27.0 |
| typecheck/func.cpp | 39.3 | typecheck/func.cpp | 27.0 |
| lower/module/import_native.cpp | 38.8 | lower/call.cpp | 26.9 |
| lower/exc.cpp | 37.4 | typecheck/stmt.cpp | 26.8 |
| main.cpp | 37.2 | lower/exc.cpp | 26.6 |
| lower/module/import_stdlib.cpp | 35.9 | typecheck/stmt_forms.cpp | 26.3 |
| typecheck/expr.cpp | 35.8 | main.cpp | 25.5 |

- 链接：dev 2.95s（-g 调试信息），release 0.29s；rt.o/rt_asan.o 合并 <0.1s。
  **链接不是瓶颈**（即使有 lld/mold，收益上限 dev ~3s / release ~0.3s）。
- ASan 运行时（34 个 C 文件）在构建早期并行完成（dev 8s 内），不在关键路径，
  但消耗 ~170 CPU·s（负载下），加剧多租户争抢。
- 89 个 C++ TU 合计 ~1874 CPU·s（dev，负载下），平均 21s/TU。

### 增量重建（dev，touch 单文件后 cmake --build -j32，×3 中位）

| 改动 | 中位 | 说明 |
|---|---|---|
| src/main.cpp | 10.21s | 单 TU + 链接 |
| src/backend/codegen.cpp | 9.24s | 单 TU + 链接 |
| src/syntax/parser.cpp | 6.27s | 单 TU + 链接 |
| src/typecheck/typecheck.h | 44.02s | 触发 74 个 TU 重编 |

## 2. 逐项 A/B（每次只改一项；交替轮转抗噪）

### 2.1 链接器 lld/mold —— 不可用，记录放弃
系统只有 GNU bfd 2.46；lld/mold/gold 不存在，llvm-21 目录里也只有 lldb。
非 root 无法安装。链接占比小（见上），收益上限有限。**未实施。**

### 2.2 意外发现：CMake 4.2 的 C++23 模块扫描（noscan）
原始构建里每个 TU 被 CMake 自动注入 `-fmodules-ts -fmodule-mapper=…`，
并多出一遍 `-E` 模块依赖扫描（89 个 CXX_SCAN 边，406→226 边）。
项目源码**没有任何 C++ module 声明/import**。
- 墙钟：交替 ×3，scan-ON 48.49/51.95/48.33（中位 48.49）vs
  scan-OFF 48.80/46.84/49.29（中位 48.80）→ **墙钟中性**（扫描不在关键路径）。
- 但：少 89 遍预处理（省 CPU、减轻多租户争抢），且 **ccache 见 -fmodules-ts
  一律拒缓存**——关掉扫描是 ccache 生效的前提。
- 实现：`option(PYADAMAS_MODULE_SCAN … ON)` +
  `set_target_properties(pyadamas PROPERTIES CXX_SCAN_FOR_MODULES OFF)`。
- 结论：**保留（作为 ccache 的使能项），单独看墙钟无收益。**

### 2.3 ccache
- scan-ON 时：89/89 调用 **100% uncacheable**（-fmodules-ts），warm 重建
  49.47s vs 基线 47.75s，纯开销 → 该组合放弃。
- scan-OFF 时（交替 ×3，负载 ~27）：
  - cold 48.51s ≈ 基线（无惩罚）；
  - **warm clean 重建 6.40 / 5.44 / 5.14 → 中位 5.44s**，
    对照 noscan 47.05 / 48.23 / 46.54 → 中位 47.05s。**8.6× 提速**。
  - 命中率：warm 轮 89/89 direct hit（100%）。
  - 剩余 5.4s 主要是 68 个运行时 C 编译（add_custom_command 不继承
    CMAKE_<LANG>_COMPILER_LAUNCHER，绕过了 ccache）+ 链接。
- 适用场景：clean 重建/切分支/CI/worktree 初始化；**真实源码改动的增量无收益**
  （改动 TU 必然 miss）。
- 结论：**正收益，保留**（launcher + 运行时 custom command 接线，见 2.4）。

### 2.4 ccache 接线运行时 custom command（ccache+rt）
add_custom_command 不继承 CMAKE_<LANG>_COMPILER_LAUNCHER，把 \${PYADAMAS_RT_LAUNCHER}
（= CMAKE_C_COMPILER_LAUNCHER，未设置时为空）接到 68 个运行时 C 编译前。
交替 ×3（负载 ~25）：noscan 45.36 / 45.31 / 44.82（中位 45.31）vs
**ccache+rt warm 3.50 / 3.48 / 3.48（中位 3.48s）→ 13×**。
剩余 3.5s ≈ dev 链接（~3s，-g）+ ninja 开销，已到 dev 全量的链接下限。
未设置 launcher 时展开为空，行为零变化。**正收益，保留。**

### 2.5 CMake UNITY_BUILD —— ODR 冲突，记录放弃
`-DCMAKE_UNITY_BUILD=ON`（默认 batch=8，noscan）：编译失败。
典型错误（unity_8_cxx.cxx）：
\`opt/dict_bump.cpp\` 与 \`opt/dict_fuse.cpp\` 在同一个
\`pyadamas::optdetail\` 的**匿名命名空间**里定义了同名 helper
（is_rt / same_slot），合并进一个 TU 后匿名命名空间合一 →
redefinition + -Werror=unused-function。全项目 ~30 个 cpp 有匿名命名空间，
同名 helper 跨文件复用是普遍模式；cimport/cdecl.cpp 等还出现跨文件符号遮蔽。
修复需要给几十个 helper 改名/加命名空间隔离，超出「便宜手段」范围。
**放弃（冲突如实记录）。**

### 2.6 PCH 按配置匹配 -O 重试（PYADAMAS_PCH）
上次失败归因是跨 -O 复用被 GCC 静默拒绝。这次用 CMake
target_precompile_headers：每个 build 目录/配置生成独立 PCH，flags 自动匹配。
PCH 内容 = 46 个高频标准库头（src/common/pch_std.h，不含项目头，避免增量频繁失效）。
验证确实生效：编译命令注入 \`-include …/cmake_pch.hxx\`，-Winvalid-pch 无告警，
dev .gch 137.6MB / release .gch 126.5MB，各自独立。

交替 ×3（负载 ~26-30）：

| 配置 | noscan | noscan+PCH | 结论 |
|---|---|---|---|
| dev 全量 | 44.83/45.06/44.96 → 44.96s | 45.36/45.03/45.38 → 45.36s | 中性 |
| release 全量 | 56.84/54.45/56.20 → 56.20s | 57.09/56.16/55.59 → 56.16s | 中性 |

增量（dev，×3 中位）：

| 改动 | 无 PCH | 有 PCH | 收益 |
|---|---|---|---|
| src/main.cpp | 10.21s | 8.83s | -14% |
| src/typecheck/typecheck.h（74 TU） | 44.02s | 36.09s | -18% |

解释：-ftime-report 显示 53% 时间是模板实例化，PCH 只省声明解析，
实例化仍逐 TU 发生，再扣掉每 TU 加载 130MB+ PCH 的成本 → 全量净收益≈0。
与旧文档「只省 0.34s」一致——**-O 匹配修好了，但 PCH 对本项目全量构建依然不划算**。
**保留为 option（默认 OFF）：增量有 14-18% 收益，代价是每配置 ~130MB 磁盘。** 0.730 复测补充：format 收敛后 PCH 仍是全量 -7.5%、单 TU -8~-18%，但 ccache 对 PCH 编译 100% uncacheable，会抵消日常编辑的 ccache 收益，因此默认继续 OFF（详见 §11.4）。

### 2.7 release 优化级别 -O3 → -O2 → -O1
仓库 release preset 实际是 CMake 默认 **-O3 -DNDEBUG**（任务描述里的 -O2 与仓库
现状不符，此处以实测 -O3 为基线）。三配置轮转 ×3（noscan，负载 ~27-29）：

| flags | 3 次 clean 全量 (s) | 中位 | vs -O3 |
|---|---|---|---|
| -O3 -DNDEBUG | 55.92 / 56.76 / 56.71 | 56.71s | — |
| -O2 -DNDEBUG | 51.25 / 51.01 / 50.44 | 51.01s | **-10.1%** |
| -O1 -DNDEBUG | 38.02 / 38.30 / 39.04 | 38.30s | **-32.5%** |

副口径（编译器自身吞吐）见 §3：**O1/O2/O3 无可测差异**，故取构建收益最大的 -O1。
**正收益，release preset 改为 -O1 -DNDEBUG（已落 CMakePresets.json）。**

## 3. 副口径：pyadamas 编译用户程序的吞吐（编译器二进制自身速度）

担心点：release 降 -O 会让编译器二进制变慢，拖慢用户程序编译。三层测量：

**(a) time pyadamas build（含 gcc 子过程），6 工作负载 ×3 交替**
（bench/realistic 4 个 + tests/run/123_finally_yield.py 281 行 +
自构 big.py：hashlib/statistics/csv --rebuild）：

| 工作负载 | O3 | O2 | O1 | dev -O0 |
|---|---|---|---|---|
| queue_sim/str_build/dict_wordfreq/sort_struct/big123 | ~0.07s | ~0.07s | ~0.07s | ~0.07-0.08s |
| bigmods（3 模块 --rebuild） | 0.247s | 0.246s | 0.248s | 0.514s |

**(b) 重负载 ×10 交替**（bigmods + big2.py：6 模块 --rebuild）：

| 工作负载 | O3 中位 | O2 中位 | O1 中位 |
|---|---|---|---|
| bigmods | 0.253s | 0.244s | 0.252s |
| big2（6 模块） | 0.329s | 0.328s | 0.329s |

**(c) 纯前端隔离测量**：pyadamas check 遍历 tests/run 全部 216 个正例
（无 gcc 子过程，纯编译器二进制速度），×3 交替，负载 ~6：

| 二进制 | 3 轮 (s) | 中位 | vs O3 |
|---|---|---|---|
| release -O3 | 2.77 / 2.74 / 2.68 | 2.74s | — |
| release -O2 | 2.82 / 2.82 / 2.79 | 2.82s | +2.9%（噪声级） |
| release -O1 | 2.82 / 2.70 / 2.73 | 2.73s | **-0.4%（中性）** |
| dev -O0 | 3.47 / 3.48 / 3.48 | 3.48s | +27% |

结论：GCC 对本项目代码 -O1 与 -O3 的产物速度几乎相同（指针追逐型代码，
-O3 的向量化/激进内联收益≈0）；-O0 才明显慢。**降 -O 的吞吐代价实测为零。**
另外：生成程序的性能与编译器自身 -O 无关（rt.o 恒 -O2，codegen 直接发射机器码）；
6 个工作负载在 O3/O2/O1/devO0 四种编译器下产出程序**输出全部一致**
（OUTPUT_IDENTICAL），行为零变化。

## 4. 行为零变化验证（bash tests/run_tests.sh + tools/difftest.sh）

| 构建 | 套件 | difftest |
|---|---|---|
| **release 最终配置（-O1，noscan+ccache）** | **234 ran ok，EXIT=0** | **216 用例 0 不一致，EXIT=0** |
| dev 最终配置（-O0，noscan+ccache） | 232 ran ok，EXIT=1（见下） | 216 用例 0 不一致，EXIT=0 |
| dev 原始配置（scan ON、无 ccache、同 -O0 -g） | 232 ran ok，EXIT=1（同样 2 个失败） | — |

**dev 的 2 个失败是基线固有的，与本次优化无关**：118_suspend_expr.py 与
154_nested_await.py 在**原始配置**的 dev 编译器上以完全相同的方式崩溃
（libstdc++ 下标断言 \`stl_vector.h:1263 … __n < this->size() failed\`，
vector<uint8_t>，疑似 codegen/IR 位图越界的潜在 UB，-O0 布局下被
Ubuntu GCC 15.2 的 libstdc++ 硬化断言抓出；release -O1 全过）。
优化前后 dev 失败集合完全一致 = 行为零变化。另：首轮 difftest 的
27_runtime 不一致为负载性偶发（两配置单独重试均 0 不一致）。

测量事故记录：/tmp 是 12G tmpfs，实验目录堆到 86% 时一次套件运行被
磁盘写满污染（echo: write error）；清理实验目录后重跑，结果以重跑为准。

补充：**仓库真实 dev preset 是 -g -Og**（不是裸 -O0）。用最终选项
（noscan+ccache）+ -Og 构建：**套件 234 ran ok EXIT=0，difftest 216/0 EXIT=0**，
两个 -O0 崩溃用例在 -Og 下正常。即优化后的仓库默认 dev/release 两条预设
都满足「234 + 216/0」；裸 -O0 的 2 个失败为基线固有（原始配置同样失败）。

## 5. 头牌对比：原始配置 vs 最终配置（交替轮转，同负载窗口）

最终配置 = noscan（默认）+ ccache 自动探测（含运行时接线）+ release -O1。
cold 轮每次构建前 ccache -C 清空，保证公平。

负载 ~27-30 平稳窗口，orig 与 final 逐轮交替；dev warm 取同负载带的前一轮 ×3。

| 口径 | 原始配置（scan ON、无 ccache、release -O3） | 最终配置（noscan+ccache、release -O1） | 变化 |
|---|---|---|---|
| dev 全量 **cold** | 49.61 / 46.62 / 48.31 → **48.31s** | 49.01 / 48.62 / 48.22 → **48.62s** | 中性（首次构建无惩罚） |
| dev 全量 **warm** | 无缓存机制，每次 ~48s | 3.44 / 3.47 / 3.47 → **3.47s** | **13.9×** |
| release 全量 **cold** | 58.22 / 58.45 / 58.50 → **58.45s** | 41.10 / 41.29 / 40.94 → **41.10s** | **-29.7%** |
| release 全量 **warm** | 无缓存机制，每次 ~58s | 0.45 / 0.44 / 0.45 → **0.45s** | **130×** |
| dev 增量（真实内容改动） | main.cpp 10.21s / typecheck/typecheck.h 44.02s | 同量级（miss 必然重编） | 不变 |
| configure | 1.3-1.5s | 1.3-1.5s | 不变 |

warm 的下限由链接决定：dev -g 链接 ~3s，release 链接 ~0.3s。

增量（dev 最终配置，touch 单文件）：
- src/main.cpp：首次 10.39s（真实重编+链接）；随后 3.06/3.07s ——
  **touch 不改内容时 ccache 直接命中**，只剩链接。真实内容改动仍会 miss（~10s）。
- src/typecheck/typecheck.h：首次 48.92s（74 TU 重编）；随后 3.70/3.52s（同上，ccache 命中）。
- 对照基线增量：main.cpp 10.21s、typecheck/typecheck.h 44.02s（无 ccache）。

## 6. 推荐配置（已落 speed 分支）

| 手段 | 默认 | 收益（实测） | 代价/风险 |
|---|---|---|---|
| 关 C++23 模块扫描（PYADAMAS_MODULE_SCAN=OFF） | 开（=关扫描） | 墙钟中性；省 89 遍 -E 扫描与 -fmodules-ts 注入；**ccache 的前提** | 项目无 C++ modules，零行为变化；将来要用 import std 时打开 |
| ccache 自动探测（PYADAMAS_USE_CCACHE=ON） | 开 | **warm clean 重建 dev 13×（45→3.5s）**；cold 无惩罚 | 需要 ccache（没有则自动跳过）；真实改动的增量无收益；CI 建议持久化 CCACHE_DIR |
| 运行时 custom command 接 launcher | 随 ccache | warm 重建 5.4→3.5s | 未设 launcher 时展开为空，零变化 |
| release preset -O3→**-O1 -DNDEBUG** | -O1 | **release 全量 -32.5%（56.7→38.3s）** | 三层吞吐测量均中性（§3）；行为验证 234+216/0 通过；保守可选 -O2（-10.1%） |
| PCH（PYADAMAS_PCH） | **关** | 0.730 复测：全量 -7.5%、单 TU -8~-18%；但 PCH 编译对 ccache 100% uncacheable，与 ccache 互斥 | 每配置 ~130MB .gch；本地开发保持关，冷构建/CI 可开（见 §11.4） |

日常开发建议：dev 用仓库 preset（-Og，已验证 234+216/0）；clean 重建/切分支
自动享受 ccache；跑分用 release（-O1，编译器吞吐与 -O3 无实测差异）。

## 7. 未做/放弃的方向（记录）

1. **lld/mold**：系统仅 GNU bfd 2.46，无 lld/mold/gold，非 root 无法安装。
   链接占比小（dev ~3s / release ~0.3s），收益上限有限。未实施。
2. **UNITY_BUILD**：匿名命名空间同名 helper 跨文件冲突（§2.5），放弃。
3. **C++23 std modules（只记录，不做）**：工具链可行性已实测——
   GCC 15 `g++ -std=c++23 -fmodules-ts -c /usr/include/c++/15/bits/std.cc`
   构建 std BMI 15.7s / 30MB；`import std;` 测试程序编译+链接 4.1s，运行正常。
   这是唯一能根治「53% 时间逐 TU 重复实例化标准库模板」的方向，潜在收益最大，
   但集成很深：CMake 4.2 的 CXX_MODULE 实验 API + Ninja dyndep、每配置独立 BMI、
   与 -Werror/现有 46 个 std include 的混用迁移、clangd/IDE 支持、Windows 移植
   （MSVC import std 路径不同）。**0.729 已做完整 spike，判负：全量 clean build 只快 3.3%、单 TU -1~-7%、ccache 失效、C 头在 import 之后触发 GCC ICE；见 §10，不要重复投入。**
4. **重模板头重构（只分析，不做）**：typecheck/types.h 经 typecheck/typecheck.h 被 74/89 TU
   包含；<format>(85 TU)/<ranges>(74)/<expected>(61) 是最重的模板头，
   项目头顺手 include 是扩散源。拆分/前向声明/pimpl 收益可观但改动面大。
5. **rt_asan 可选化**：34 个 ASan 运行时 C 文件默认 ALL 构建，耗 ~170 CPU·s
   （负载下），但 8s 内并行完成、不在关键路径；可选化会改变 --asan 行为，未做。
6. **-j 扫描**：按任务口径固定 -j32，未扫其他并行度。
7. **dev -O0 的 2 个固有崩溃**（118_suspend_expr/154_nested_await）：
   基线即有（§4），属编译器潜在 UB，建议另开 bug 跟踪，不在本轮修。

## 8. 集成建议（给 lead）

- speed 分支改动是**加性 option + preset flags**，与 vthread 集成冲突面小
  （CMakeLists 的 add_executable 附近与 CMakePresets release 段）；cherry-pick 后
  重跑 run_tests.sh + difftest 即可。
- release -O1 是策略性变更：若团队保守，改回 -O2 是一行 preset 的事（-10.1%）。
- CI：装 ccache 并跨 job 持久化 CCACHE_DIR，clean 构建可到 ~3.5s（dev）。
- 测量环境注意：本机 /tmp 是 12G tmpfs 且有空闲目录回收（本次测量中
  build-release 等闲置目录被清掉过一次）；构建目录勿长时间闲置，或放磁盘分区。
- 多租户负载使绝对墙钟波动 ~1.8×；本报告所有结论基于交替轮转的相对差。

## 10. 0.729 `import std;` 可行性 spike（判负归档）

目标：用 C++23 `import std;` 替代逐 TU 的 std 头解析，降低编译时间（§7.3 曾判断「唯一能根治 53% 模板实例化」的方向）。
方法：独立 git worktree 里脚本化改造 **231 个文件**——删掉全部 `<...>` include，新增 `src/common/pa_prelude.h`（C 兼容头全部前置），每个 `.cpp` 首部 `import std;`；-O3、ccache 关、`-j8`、预建 `std.gcm`。实测环境 GCC 15.2.0（libstdc++ `bits/std.cc`）、CMake 4.2.3、Ninja 1.13.2、ccache 4.12.3。

| 指标 | 基线 | `import std;` | 变化 |
|---|---|---|---|
| std.gcm 一次性构建 | — | 5.4 s / 30.9 MB（std.compat 0.4 s / 41 KB） | — |
| 单 TU `src/opt/rc.cpp` (-O3, 单线程) | 3.39 s | 3.21 s | **−5%** |
| 单 TU `src/backend/codegen.cpp` | 11.22 s | 10.41 s | **−7%** |
| 单 TU `src/typecheck/typecheck.cpp` | 13.41 s | 13.26 s | **−1%** |
| 全量 clean build（-j8，ccache 关） | **170.0 s**（286 步） | 164.4 s（283 步） | **−3.3%** |
| ccache 可缓存性（`-fmodules-ts`） | 正常命中 | **Cacheable 0 / 2（0%）** | 失去 ccache |

### 10.1 为什么收益这么小

`-ftime-report`（-O3）实测相位占比：

| TU | phase parsing | lang. deferred | opt and generate | template inst |
|---|---|---|---|---|
| `typecheck.cpp` | 2.21 s（16%） | 1.55 s（11%） | **9.75 s（72%）** | 1.89 s（14%） |
| `rc.cpp` | 1.91 s（54%） | 1.32 s（37%） | 0.30 s（9%） | 1.53 s（43%） |

1. `import std;` 只能动 parsing/deferred；对 `-O3` 的大 TU，**opt+generate 占 72%**，完全不受影响（这也是 0.728 的决定「构建保持 -O3」的代价所在）。
2. GCC 15 读 30.9 MB 的 `std.gcm` + 模块语义处理，每个 TU 约 1.2–1.8 s，把省下的头文件解析（约 1.7 s/TU）大半吃回去；小 TU 甚至更慢（lit 测试：`import std` 最小 TU 0.62 s vs include 0.45–0.49 s）。
3. **用点模板实例化不变**：最小 TU 里 `std::format` 让编译从 0.62 s 涨到 **3.93 s**——这是项目里 92 个 `.cpp` 用 `std::format` 的真实成本，`import std` 省不掉。

### 10.2 踩到的坑（全部实测，供以后重试时对照）

- **C++ 头不能与 import 混用**：`#include <vector>`/`<map>`/`<string>`/`<format>` 放在 `import std;` **之后**报 `redefinition`（模块与头文件重复声明）；放在 import **之前**能编过，但头文件照旧解析——成本照付，等于没有收益，迁移时只能删掉。`<cstdio>`、`<cstdlib>`、`<cstring>`、`<cctype>`、`<cstddef>`、`<cmath>` 放在 import **之后**会触发 GCC ICE（`finish_member_declaration`，cp/semantics.cc:4213）；放在 import **之前**才可行。
- **系统头同理**：`<fcntl.h>`/`<sys/stat.h>` 等放 import 之后同样 ICE；必须全部前置到 prelude（本项目用到的只有 5 个系统头，能收敛）。
- **宏不由命名模块导出**：`INT64_MAX`/`SIZE_MAX`/`EOF`/`stderr`/`errno` 拿不到；`stderr` 也不是 `std::` 名（`std.compat` 才导出全局 C 名）。做法是把 `<cstdint>/<climits>/<cerrno>/<cassert>` 前置（这几个与 import std 兼容）。
- **CMake 4.2 模块扫描与手工 `-fmodules-ts` 打架**：`pyadamas` target 设了 `CXX_SCAN_FOR_MODULES OFF`，但 `pyadamas_sha256_test` 没设，扫描阶段报 `unknown compiled module interface: no such module`；必须全局 `-DCMAKE_CXX_SCAN_FOR_MODULES=OFF` 并自己建 `gcm.cache/`。
- **BMI 是构建产物**：GCC 从**编译器 cwd** 下的 `gcm.cache/` 找模块，std/std.compat 必须按工具链/flags 预建；多 build 目录、CI 缓存、ccache 都要各自处理。
- **头文件失去自包含**：所有 `src/*.h` 不再 include 任何 std 头，依赖 TU 先 `import std;`——clangd/IDE、单文件工具、外部复用全部失效；这是长期维护成本。
- 参考语义：[cppreference Modules (since C++20)](https://en.cppreference.com/w/cpp/language/modules)（import/export、header unit 导出宏、global module fragment 的适用场景）。

### 10.3 结论

**不采用。** 代价是 231 文件改造 + 失去 ccache（现有增量构建的基础）+ IDE/工具链可用性 + GCC 实验特性（ICE）风险，换来全量 **−3.3%**、单 TU **−1~−7%**；对日常 ccache 命中的增量构建没有收益。

如果以后 GCC/Clang 的 std 模块实现成熟（或改用 `-O1` 构建、parsing 占比变大），可用 `bash tools/import_std_probe.sh` 复测——探针会输出 BMI 构建、include/import 对比、format 成本、ccache 可缓存性与头文件混用矩阵。

后续真正的构建速度候选（按已测数据）：
1. **`std::format` 用点收敛**：92 个 `.cpp` 使用；最小 format TU 3.93 s vs 无 format 0.62 s（-O3），是剩余最大单项，但改动面大、要过 603 套件 + difftest。
2. **PCH**（`PYADAMAS_PCH=ON`）：全量中性、增量 −14~−18%，可与 ccache 共存。
3. **继续模块化拆分**（1200 行/头扇出），降低单次改动触发的 TU 数。

## 9. 0.728 落地补充：版本串单 TU 化（本轮决定：构建保持 -O3）

0.306 时代的测量结论仍然有效，但 0.728 之后有两处口径更新：

1. **版本号不再进全部 TU 的编译命令**。`PYADAMAS_VERSION` 改为 `configure_file` 生成
   `pyadamas_version.h`，该头只被 `src/ir/version.cpp` 包含（`extern const char* const kCompilerVersion`
   声明在 `ir/module.h`，`driver/lock.cpp` 改用符号）。改 CHANGELOG 顶格版本只重编 1 个 TU + 重链。

   | 场景 | 0.727 及以前 | 0.728 起 |
   |---|---|---|
   | 版本号更新（0.727→0.728，-j8，含 configure） | >120 s（2:00 时 126/158） | **4.1 s** |
   | 全量重编（编译命令变更，-j8） | — | 140.1 s（159 TU） |
   | checkall 全量构建默认并发 | `-j4`（257 s 记录） | **`-j8`（`BUILD_JOBS` 可覆盖）** |

2. **构建优化级别按本轮决定维持 `Release -O3`**，不用 -O1/-O2 换构建时间；构建速度收益来自版本头、
   并发与 ccache。ccache 上限建议 ≥20 GB（0.728 实测原 5 GB 缓存已 99.7% 满、历史命中率 22.6%）。

仍未做：C++23 `import std;`（§10 已判负）、重模板头重构。（PCH 已复测，结论见 §11.4。）


## 11. 0.730 std::format 用点收敛（pa_format）与 PCH 复测

### 11.1 为什么 std::format 这么贵

最小 TU、`-O3 -c`（本机 GCC 15.2.0）实测：

| TU 内容 | 总时间 | 相位拆解 |
|---|---|---|
| 只 `#include <format>` | 1.09 s | parsing 0.62 + deferred 0.43 |
| + 一次 `std::format("{}", 1)` | **4.55 s** | **opt and generate 3.47 s（76%）**，template inst 仅 0.44 s |
| + 一次 `std::format("{} {}", 1, 2)` | 4.65 s | opt 3.57 s |
| 10 次不同 spec / 参数类型 | 4.65 s | 与 1 次几乎相同 |

结论：不是模板**实例化**慢（0.45 s），而是实例化出来的格式化机器（整型/浮点/charconv、
类型擦除 handler）在 **-O3 优化相位**被反复优化，每个 TU **一次性固定税 ≈3.5 s**；
多写几次 `std::format` 不再显著增加（相同机制复用）。同一 TU 的 -O0/-O2/-O3 时间为
1.88 s / 4.11 s / 4.76 s —— 正是 -O3 放大了这笔税。项目有 92 个 `.cpp`、1167 处调用，
合计约 300+ CPU·秒。

### 11.2 方案与等价性

`src/common/pa_format.{h,cpp}`：调用点收缩成「参数归一化成 `FmtArg` + 调非模板
`pa_format_impl`」；解析与格式化逻辑（以及极少数复杂 spec 的 `std::vformat` 回退）只在
那一个 TU 里实例化一次。支持子集：`{}` / `{:x}` / `{:#x}` / `{:0Nx}` / `{:0No}` /
`{:.Ng}` / `{:.Nf}` / `{:Ne}` / `{{ }}`；未覆盖 spec 走 `std::vformat` 回退（语义等价）。

- 等价性：142 项 `pa_format` vs `std::format` 对拍（INT64_MIN/MAX、hex/octal/zero-pad、
  double 最短表示、`.17g`、NaN/inf、float、string/char/bool、转义）**全部一致**；
- 行为：套件 **603 ran ok / 0 失败**、difftest **546-0**；
- 编译器吞吐不变（hello 冷 0.09 s / 热 0.07 s、nbody 0.11 s、stdlib 重用例 0.11 s，与 0.729 同噪声）。

### 11.3 收益（-j8，ccache 关，全量 clean build）

| 指标 | 0.729 基线 | 0.730 format 收敛 | 0.730 + PCH |
|---|---|---|---|
| 全量 clean build | **170.0 s** | **137.0 s（−19.4%）** | **126.7 s（−25.5%）** |
| 单 TU `backend/codegen.cpp` | 11.22 s | 7.93 s（−29%） | 7.19 s（−9%） |
| 单 TU `typecheck/typecheck.cpp` | 13.41 s | 10.52 s（−22%） | 9.31 s（−12%） |
| 单 TU `ir/module.cpp` | 10.74 s | 7.63 s（−29%） | 7.00 s（−8%） |
| 单 TU `opt/rc.cpp`（原本不用 format） | 3.39 s | 3.37 s（−1%） | 2.77 s（−18%） |

### 11.4 PCH：有用，但与 ccache 互斥（默认仍关）

PCH 把 `src/common/pch_std.h`（45 个高频标准库头）预编译；0.730 复测确实有效：
单 TU 再快 8–18%、全量 clean build 再快 7.5%（126.7 s）。**但** `ccache` 对 PCH 编译
判定 **100% uncacheable**（实测 104/104），而 ccache 是日常编辑的主力缓存：

| 场景（ccache ON） | 无 PCH | 有 PCH |
|---|---|---|
| 注释/空白编辑后重编 1 个 TU | **0.76 s**（ccache 命中） | 7.5 s |
| 注释/空白编辑公共头（136 步） | **6.1 s**（ccache 全命中） | 107 s |

所以：**本地开发保持 PCH=OFF**（ccache + 版本头方案已把日常循环压到亚秒~秒级）；
**冷构建/CI** 可以显式 `-DPYADAMAS_PCH=ON` 拿 7.5%。CMake option 默认 OFF 维持不变。

### 11.5 维护规则

- `src/` 里禁止 `std::format(` 和 `#include <format>`（`tests/check_size.sh` 已加守卫；
  唯一例外是 `src/common/pa_format.cpp`）。新代码用 `pa_format`；遇到未覆盖的 spec 先扩展
  `pa_format_impl` 的快速路径（或确认回退可接受）。

## 12. 0.731 重模板头收敛（头文件 include 卫生）

### 12.1 问题

每个 TU 预处理 12–13 万行，其中 ~95% 是标准库头文本；而几个中心头的传递扇出决定了所有人：

| 中心头 | 传递 TU 数 |
|---|---|
| `common/ast.h` | 143 |
| `typecheck/types.h` / `typecheck/typecheck.h` | 135 |
| `lower/impl.h` | 48 |
| `backend/impl.h` | 34 |

这些头里夹带了能不能用上的重模板头：`<ranges>`（单头预处理 5.4 万行）、`<functional>`（3.9 万）、
`<chrono>`（9.0 万）、`<queue>`（6.4 万）、`<ostream>`（6.7 万）、`<charconv>`、`<variant>`、
`<unordered_map>`（2.9 万）等——于是 135–143 个 TU 都在为它们付解析费。

### 12.2 做法

1. 从 `src/**/*.h` 的**传递 include 图**算每个头/`std` 头的 TU 扇出（`.ninja_deps` 不可直接读，
   用源码 include 图 BFS；脚本留在 /tmp，规则写死在本节）。
2. 对中心头做「正文用量」审计：剥掉 include 行与注释后，按 std 符号特征（`views::`、
   `std::function`、`chrono`、`std::queue`、`to_chars`…）判定头文件正文是否真的需要该头；
   不需要的整行删掉。本轮删了 **8 个头文件里的 21 条 include**。
3. 编译错误驱动的补偿：删完后重新构建，报错缺 `std::upper_bound`/`priority_queue`/`std::chrono`/
   `std::memcpy` 的 TU，在**该 .cpp** 直接补对应 include（而不是把重头加回中央头）。

### 12.3 结果

| 指标 | 0.730 | 0.731 |
|---|---|---|
| 代表 TU 预处理行数：`typecheck.cpp` | 131,951 | **118,708（−10.0%）** |
| 代表 TU 预处理行数：`opt/rc.cpp` | 119,791 | **106,514（−11.1%）** |
| 单 TU `typecheck.cpp` | 10.52 s | **9.90 s（−5.9%）** |
| 单 TU `backend/codegen.cpp` | 7.93 s | **7.62 s（−3.9%）** |
| 单 TU `opt/rc.cpp` | 3.37 s | **3.22 s（−4.2%）** |
| 全量 clean build（-j8，ccache 关） | 137.0 s | **133.0 s（−3.0%）** |

累计（0.729 基线起）：全量 clean build **170.0 → 133.0 s（−21.8%）**，比 import std/PCH 任何单项都实在。

### 12.4 规则（本仓头文件卫生）

- 中心头（`common/ast.h`、`typecheck/types.h`、`typecheck/typecheck.h`、`backend/impl.h`、
  `lower/impl.h`、`syntax/parser.h`、`cimport/pydecl.h`、`backend/live_interval.h`）不允许
  无使用地 include 黑名单重头：`<chrono> <queue> <charconv> <ranges> <functional> <cstring>`
  `<unordered_map> <algorithm> <limits> <optional> <variant> <cmath> <cstdio> <cstdlib>`；
  `tests/check_size.sh` 已加守卫（确有正文使用需求时，先更新守卫清单并在本节说明理由）。
- `.cpp` 缺什么 include 什么；不要再依赖中心头的传递 include。
- 下一步大头：`common/ast.h` 的 `<ostream>`（6.7 万行 × 143 TU）——AST `dump()` 是内联虚函数，
  下一轮把实现移到 `common/ast_dump.cpp`、头里改 `<iosfwd>` 前置声明，预计再省 ~5–8% 解析量。

## 13. 0.732 AST dump 出 .cpp + 头文件卫生第二轮

### 13.1 为什么是 `<ostream>`

`common/ast.h` 被 143 个 TU 传递包含，里面 55 个 AST 节点的 `dump()` 是**内联虚函数**，
需求完整的 `std::ostream`（`os << ...`）。GCC 15 里 `<ostream>` 单头预处理 **6.7 万行**
（它还经 `<format>` 把 formatter 机制一起拖进来），于是 143 个 TU 全都在为 AST 打印付解析费。

### 13.2 做法

1. 用括号配平 + 字符串/注释掩码的脚本，把 `ast.h` 里 **55 个 `dump()` 函数体 + `pad()` 辅助**
   原样搬到新文件 `common/ast_dump.cpp`；头里只留声明，`#include <ostream>` → `<iosfwd>`。
   `ast.h` 986→638 行，新增 `common/ast_dump.cpp` 420 行。
2. 同样把 `ir/types.h` 的 `<ostream>` → `<iosfwd>`（它只声明 `dump_ir(..., std::ostream&)`）。
3. 顺手清掉两个**靠传递 include 才编过**的隐藏依赖：
   - `ir/types.h` 的 `std::formatter<Operand>` 特化（0.730 format 收敛后已无调用方）删除；
   - `ir/ir.cpp` 的 57 处 `std::format_to(out, ...)` 改成 `out += pa_format(...)`（IR dump 文本逐字节不变）。
4. 头文件裁剪后编译错误驱动的 IWYU：83 个源文件补上了真正需要的直接 include；类体片段
   （`backend/emit.h` 等）里不能放 include，`std::to_chars` 依赖改为在包含它的 34 个 .cpp 里补 `<charconv>`。

### 13.3 结果

| 指标 | 0.731 | 0.732 |
|---|---|---|
| 全量 clean build（-j8，ccache 关） | 133.0 s | **122.1 s（−8.2%）** |
| 代表 TU 预处理：`opt/rc.cpp` | 106,166 行 | **90,956（−14.3%）** |
| 代表 TU 预处理：`typecheck.cpp` | 118,360 行 | 115,372（−2.5%） |
| 单 TU `opt/rc.cpp` | 3.22 s | **2.24 s（−30%）** |
| 单 TU `syntax/parser.cpp` | 3.26 s | **2.33 s（−29%）** |
| 单 TU `backend/codegen.cpp` | 7.62 s | 7.06 s（−7.4%） |
| 单 TU `typecheck.cpp` | 9.90 s | 9.39 s（−5.2%） |

累计（0.729 基线起）：全量 clean build **170.0 → 122.1 s（−28.2%）**。行为零变化：
套件 603-0、difftest 546-0（IR dump 文本由 `pa_format` 等价输出保证逐字节不变）。

### 13.4 规则

- 需要完整 `std::ostream` 的实现不要留在被广泛包含的头里：声明用 `<iosfwd>`，实现放 `.cpp`。
- 头文件禁止依赖其它头「顺手」提供的 std include；本仓从 0.730–0.732 已清理两轮，`tests/check_size.sh`
  的中心头守卫继续挡重模板头。
- 类体片段头（`backend/core.h`/`emit.h`/`tag.h`/`regalloc.h`/`vect*.h`）**不能写 include/namespace**；
  它们需要的东西由包含它们的 .cpp 先引入。

## 14. R9 第三轮头文件卫生：lower/impl.h 去掉未使用的 `<algorithm>`

`src/lower/impl.h` 传递扇入 70，正文（645 行，主要是 `Lowerer` 声明 + 内联谓词）没有任何
`std::sort/find/min/max/...` 使用，但 `#include <algorithm>` 让它成为 57 个 lower TU 的
**唯一** `<algorithm>` 提供者。

做法：删掉该 include；唯一靠传递依赖用到算法的是 `src/lower/impl_slots.cpp`
（`std::ranges::sort`），改为在该 .cpp 直接 `#include <algorithm>`。行为零变化
（头文件只影响编译期可见性）。`tests/check_size.sh` 的 `check_heavy` 把 algorithm 加进
`lower/impl.h` 黑名单防回归。

实测（build/lead 的 compile_commands 命令 + `-fsyntax-only`，本机负载 7–8）：

| 指标 | 前 | 后 |
|---|---|---|
| 代表 TU 预处理行数（lower/call、lower/lower、lower/exc、lower/stmt_for） | 103,285–102,926 | 92,927–92,568（**−10,358 行 / −10.0%**） |
| `-fsyntax-only` 交替 4 轮中位（同 4 个 TU） | 1.99 / 2.25 / 1.96 / 1.88 s | 1.93 / 2.20 / 1.89 / 1.87 s（**−0.6% ~ −3.7%**） |
| 218 个 TU `-fsyntax-only`（含 `-Werror` 原 flags） | 全绿 | 全绿 |

复现口径：从 `build/lead/compile_commands.json` 取该 TU 的编译命令，把 `-c/-o` 换成
`-fsyntax-only`（`-E | wc -l` 得预处理行数），`-I` 指向被测工作树；交替测量抵消负载漂移。
估计全量 clean build 收益 <1%（57 TU × 10k 行 ≈ 0.6M 行，只占全量 19M 预处理行的 3%），
属“顺手清账 + 防回归”，不是大杠杆。

剩余更大候选（本轮未做，需 lead 排期）：
1. `src/cimport/native_sigs.h` 的 `<filesystem>`（8 个 TU；每个 TU 少 30,511 行，含
   `<format>`/locale/<chrono>/<sstream> 子树）——需把 path 相关 inline 函数挪进新 .cpp。
2. `src/ir/module.h` 的 `<expected>`/`<functional>`（传递扇入 134；`<expected>` 闭包 17,247 行）——
   把 `encode/decode_module_interface` 两个声明拆到 `ir/module_io.h`。

## 15. R10：PCH 二级方案（std + 高扇入项目头）与 `ir/module.h` 拆分

### 15.1 PCH：结论前置

- 旧的「只预编译 std 头」PCH 在 R9/R10 头文件卫生之后**单 TU 收益不稳定**（重模板头已清，剩下的 std 头本来就不贵）；本轮新增二级方案
 `PYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON`：std 41 头 + 17 个高扇入项目头（`common/pch_project.h`）。
  `PYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON`：std 41 头 + 16 个高扇入项目头（`common/pch_project.h`）。
- 二级方案单 TU `-fsyntax-only` 实测 **−23% ~ −47%**（typecheck/lower/main 类 TU），215/218 TU 中位 **−23.4%**、语法 CPU 总量 **−24.9%**；
  折算全量 clean build：省 **132 CPU·s / 1503s ≈ 8.7%**，但要先串行构建 PCH（`-g -O3` 下 **20–24s**）——
  **净收益取决于 PCH 构建能否被运行时 C 部件的并行编译掩盖**：完全掩盖时 ≈ −6%，零掩盖时 ≈ +4%（净亏）。
  粗算盈亏平衡并行度 J ≈ 132/23.5 ≈ **5.6**；`-j8` 在边界上，`-j16+` 明确净亏。**默认 OFF 不变，建议 lead 实测后再决定是否用于 CI。**
- 与 ccache 仍互斥（PCH 编译 100% uncacheable，见 §11.4），日常编辑继续 OFF。

### 15.2 哪些头进二级 PCH（`src/common/pch_project.h`）

`common/pch_std.h`（41 个 std 头）+ 按 218 TU 传递扇入挑的项目头：
`common/pa_format.h`(207)、`common/type.h`(191)、`common/ast.h`(185)、`common/token.h`(185)、
`typecheck/{types,join,promote,query,tc_state}.h`(111–172)、`cimport/cimport.h`(170)、`model/module_info.h`(160)、
`ir/{rtfn,ops,types,ir,module}.h`(134–155)。
注意：`cimport/cdecl_internal.h` 自带 `struct Tok`（与 `common/token.h` 的 `enum class Tok` 同名不同类），
`src/cimport/cdecl{,_parse,_eval}.cpp` 三个 TU 必须 `SKIP_PRECOMPILE_HEADERS`，已在 CMakeLists 里登记。

### 15.3 测量（-fsyntax-only，代理指标）

口径：取 `build/lead/compile_commands.json` 每个 TU 的原始 `-g -O3` flags，`-c/-o` 换成 `-fsyntax-only`；
PCH 用同一批 flags `-x c++-header` 预建。机器 48 逻辑核，负载 8–20（多租户），交替轮转取中位。

单 TU 串行（3 轮中位，s）：

| TU | 无 PCH | +PCH(std) | +PCH(std+top6) | +PCH(std+项目头) |
|---|---|---|---|---|
| typecheck/call_method | 3.63 | 3.04 (−16.2%) | 2.77 (−23.7%) | **2.15 (−40.7%)** |
| typecheck/builtin_sigs | 2.95 | 2.28 (−22.7%) | 1.53 (−48.1%) | **1.58 (−46.7%)** |
| typecheck/typecheck | 2.78 | 2.78 (+0.2%) | 1.92 (−30.8%) | **1.99 (−28.3%)** |
| lower/method/method | 3.61 | 2.99 (−17.0%) | 2.70 (−25.1%) | **2.02 (−44.0%)** |
| main.cpp | 3.89 | 3.15 (−19.1%) | 2.82 (−27.5%) | **2.13 (−45.4%)** |
| syntax/desugar | 1.27 | 1.22 (−4.2%) | 1.23 (−3.3%) | 1.30 (+2.4%) |

218 TU 全量（14 并发，每 TU 4 变体随机序 ×2 轮）：无 PCH 语法 CPU 528.1s；
`+std` 600.3s（+13.7%，std 头独自预编译在争抢内存的并行口径下反而亏）、`+std+top6` 423.8s（−19.8%）、
`+项目头全集` 396.5s（−24.9%，184/215 TU 更快）。PCH 构建成本（`-g -O3`）：std 20.2s / top 22.4s / 全 23.9s，
`.gch` 142/189/208MB；去掉 `-g` 时构建 15.4s、`.gch` 126MB，且能被 `-g` 的 TU 正常复用（GCC 不校验 `-g`）。

全量 clean build 折算：`build/lead/.ninja_log` 218 个 TU 的 `-g -O3` 完整时长合计 **1520s**；
按逐 TU 语法节省加权 ≈ 132s（8.7%），减 PCH 串行构建 23.5s ⇒ 净收益对并行度敏感（见 15.1）。
**真实全量收益需 lead 用 `-DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON` 实测一次 clean build 定案。**

### 15.4 `ir/module.h` 拆分（`ir/module_io.h`）

- `encode_module_interface` / `decode_module_interface` 及其 `<expected>`/`<functional>` 依赖搬到新头 `src/ir/module_io.h`；
  `ir/module.h` 只剩符号命名 + `<cstdint>/<string>/model/module_info.h`（扇入 134）。四个直接调用方（`driver/check.cpp`、
  `driver/build_unit.cpp`、`driver/build_units.cpp`、`ir/module.cpp`）显式 include 新头；`tests/check_size.sh` 加守卫防回退。
- 218 TU 预处理总行数 **20,977,704 → 20,757,480（−220,224，−1.05%）**；受影响 134 个 TU 每个 **−1,868 行**。
  5 个 TU 因新增 include/注释略有增加（+11~+42 行，计入总量）。
- 时间：218 TU `-fsyntax-only` A/B 总 589.2s → 591.6s（±0.4%，噪声内）；代表 TU −0.6% ~ −4.4%。
  **判定：无速度学收益**（预处理只占语法时间 3–6%，1.05% 行数 ≈ 全量编译 <0.2%），属头文件账目清理 + 架构减熵（R9 §4 的估计行数成立、时间收益不成立）。
  纯可见性拆分，218 TU `-fsyntax-only`（含 `-Werror`）全绿。

### 15.5 复现命令

```bash
# 1) 预处理行数 A/B（base=50714cf4 工作树，exp=被测工作树）
#    从 build/lead/compile_commands.json 取命令，-c/-o 换成 -E，把 -I/源文件指到被测树
g++ <原 flags> -E <tu.cpp> | wc -l

# 2) 单 TU 语法时间（PCH 前后）
g++ <原 flags> -fsyntax-only <tu.cpp>
g++ <原 flags> -include /path/pch_all.h -Winvalid-pch -fsyntax-only <tu.cpp>
#    PCH 预建：g++ <原 flags> -c -x c++-header pch_all.h -o pch_all.h.gch

# 3) CMake 端到端（只构建 PCH 与单 TU 对象，不构建编译器二进制）
cmake -S . -B /tmp/pchbuild -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON -DPYADAMAS_USE_CCACHE=OFF
ninja -C /tmp/pchbuild CMakeFiles/pyadamas.dir/cmake_pch.hxx.gch
ninja -C /tmp/pchbuild CMakeFiles/pyadamas.dir/src/main.cpp.o   # 应无 -Winvalid-pch 告警
grep -c cmake_pch /tmp/nopch-build/build.ninja                    # 默认配置应为 0（产物逐字节不变）
```

## 16. R15：PCH 可选 profile 落地（低并行机 J≤5）+ 单 TU 时间构成复核

### 16.1 决策表（PCH 冷构建加速；J=8 的旧负结论已被 §20.5 推翻）

clean build、ccache 关、build/lead 同口径（R11 实测，见 [48-r11-results.md](arch/48-r11-results.md) §7）：

| 并行度 | 基线（无 PCH） | PCH（std 头 + 高扇入项目头） | 结论 |
|---|---|---|---|
| **J=8** | 147.7 s | 209.6 s（**+42%**） | 不用：PCH 串行构建 + 并行口径内存争抢 |
| **J=5** | 257.5 s | 219.9 s（**−14.6%**） | 用：盈亏平衡并行度 ≈5.6（与 R10 语法 CPU −24.9% 折算一致） |

> **R21 复评（详见 §20.5）**：上表是 `-g -O3` 口径（R11）。R20 之后默认构建改成 `-O2` 无 `-g`，
> 同窗口配对实测 J=8 已是**净赚 −3.3% / −4.9%**（两轮墙钟；223 TU 合计 CPU·s −7.8% / −9.6%），
> 「J=8 +42%、盈亏平衡 ≈5.6」的结论**作废**；`release-pch` 的 jobs 已改为 8。

本节把该结论落成可复现的 profile：`CMakePresets.json` 的 `release-pch`（configure + build preset，
jobs=8）与 `tools/build_pch.sh`。**默认构建不变**：默认配置的 `build.ninja` 里 `cmake_pch` 引用数为
**0**，`release-pch` 配置为 437 处（实测命令见 §16.4）。PCH 编译对 ccache 100% uncacheable，
profile 内显式 `PYADAMAS_USE_CCACHE=OFF`；日常编辑继续默认 OFF + ccache（互斥结论不变，见 §11.4）。

用法：

```bash
bash tools/build_pch.sh                # build/pch，-j min(nproc,8)
bash tools/build_pch.sh -j 4           # 更低并行（J>6 会警告 PCH 通常净亏）
bash tools/build_pch.sh /tmp/build-pch # 指定构建目录
# 等价 preset：
cmake --preset release-pch && cmake --build --preset release-pch
```

### 16.2 单 TU 时间构成：PCH 的天花板在哪

`-ftime-report`，build/lead 的原始 flags（`-g -O3 -DNDEBUG -std=c++23 -Werror`，单 TU `-c -o /tmp`），
本机 48 逻辑核、loadavg 9–20（多租户；低负载读数）：

| TU | TOTAL | 语法（parsing+deferred） | opt+generate | 其中 callgraph functions expansion | symout(-g) |
|---|---|---|---|---|---|
| typecheck/call_method.cpp | 19.8 s | 4.0 s（20%） | 15.0 s（76%） | **11.7 s（60%）** | 1.5 s（7%） |
| syntax/desugar.cpp | 7.0 s | 1.5 s（22%） | 5.5 s（78%） | —（同形态） | — |

语法侧再拆：template instantiation 占语法时间 45–52%（call_method 1.93 s、builtin_sigs 1.69 s、
desugar 0.73 s、lower/method 2.29 s、main 2.50 s；五个热 TU `-fsyntax-only` TOTAL 4.42/3.77/1.56/
4.59/4.83 s）。

**含义**：PCH 只能动「语法 + 头文件」的 20–30%，动不了 76% 的 `-O3` IPA/内联。所以全量 PCH 收益
上限约 20–25%（R10 语法 CPU 口径 −24.9%），再扣 PCH 串行构建（20–24 s）与并行内存争抢 → 只在
J≤5 净赚，J=8 净亏。这也解释了为什么 J=8 的 PCH 没有翻盘空间。

### 16.3 单 TU 拆分是负结论（用 .ninja_log 定量）

build/lead 最近一次构建（220 个有 `.ninja_log` 记录的 C++ TU）：C++ 编译总 CPU **957 s**；
Top10 TU 合计 **17.6%**、Top20 **30.2%**。且 Top TU 的时间 60–76% 在 `-O3` IPA/内联，
把同一个 TU 拆成两个 TU **不会**减少这部分成本（每个新 TU 反而重付 ~1.5–4 s 头文件/语法税）。

结论：**「拆 syntax/desugar.cpp」类改动对 clean build 总 CPU 无正收益**（只对低并行关键路径有
限改善），不作为编译速度手段立项。剩余大杠杆只有构建 -O 级别（§2.7：-O3→-O2 −10.1%、
-O3→-O1 −32.5%，三层编译器吞吐测量均中性）与 PCH profile（§16.1），二者都属构建策略、需 lead 拍板。

### 16.4 复现命令

```bash
# 1) PCH wiring（只配置、不构建；默认应为 0）
cmake -S . -B /tmp/pch-check -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON -DPYADAMAS_USE_CCACHE=OFF
grep -c cmake_pch /tmp/pch-check/build.ninja          # 预期 >0（实测 437）
cmake -S . -B /tmp/nopch-check -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
grep -c cmake_pch /tmp/nopch-check/build.ninja        # 预期 0（默认产物不变）

# 2) 单 TU 时间构成：从 build/lead/compile_commands.json 取该 TU 的命令，-o 换 /tmp
g++ <原 flags> -ftime-report -c src/typecheck/call_method.cpp -o /tmp/cm.o

# 3) 各 TU 编译时间排行（只读 .ninja_log；Top10/20 占比）
python3 tools/tu_time_report.py build/lead --top 20

# 4) 端到端 J=5/J=8 A/B（需要 clean build；建议 loadavg<5 时交替测）
time bash tools/build_pch.sh -j 5
time cmake --build <无 PCH 的 build 目录> -j 5
```


## 17. R16：构建 -O 等级决策表（`release-o2` 编译时间优先 profile）

### 17.1 背景与「默认构建不变」

默认构建（AGENTS.md §2 的 `cmake -S . -B build/lead -G Ninja -DCMAKE_BUILD_TYPE=Release`，
即 `build/lead` 口径）用 **CMake 默认 `-O3 -DNDEBUG`**。`CMakePresets.json` 里既有的 `release`
preset 虽然也是 `-O2`，但 binaryDir 指向 `build/release`——AGENTS.md §7 规定那是 **0.271 对照
oracle、永不重建**，不能当日常构建入口。因此「编译时间优先」需要**独立目录**的显式 profile：
本轮加 `release-o2`（configure + build preset，binaryDir `build/release-o2`）与
`tools/build_fast.sh`（脚本入口，与 preset 等价、同一构建目录）。

**默认构建不变**：只加显式 flags 的可选 profile，未改 `CMakeLists.txt`、未改任何编译命令、
未新增运行时开关（因此不涉及 `config_registry.def`/缓存键）。默认配置仍是 `-O3 -DNDEBUG`、
`cmake_pch` 引用数 0（复现见 §17.7）；`build/lead` 与 `build/release` 两个既有构建不被本 profile 触碰。

### 17.2 测量口径

- 机器：Intel Xeon Gold 6252 @ 2.1GHz，affinity 24-47,72-95（48 逻辑核 = 24 物理核 + HT）；
  GCC 15.2.0、CMake 4.2.3、Ninja 1.13.2。**多租户**：R16 有 12 个并行代理同时构建/测试，
  loadavg 在 5–49 间波动（每轮记录见下）；绝对墙钟不可跨窗口比较，**相对差只用同一窗口**。
- clean build：每轮 `rm -rf` 构建目录 → configure（时间单列，不计入）→ `cmake --build -j N`；
  `-DPYADAMAS_USE_CCACHE=OFF`、PCH 关、C++23 模块扫描关（均默认）。构建目录全部在私有
  worktree 的 `build/meas-*`（不碰 `build/lead` / `build/release`）。
- 副口径：`.ninja_log` 求 **220 个 C++ TU 合计 CPU·s**（`tools/tu_time_report.py` 同源），
  与墙钟一起记录；高竞争窗口下 SMT/内存带宽争抢也会抬高该值，故同样只做同窗口相对比较。
- 编译器吞吐（**不是**生成码运行速度）：三个构建产出的 pyadamas 二进制在**同一窗口交替轮转**、
  `taskset -c 47` 绑单核；口径照 [compile-speed-throughput.md](compile-speed-throughput.md)：逐文件
  `asm -O2`（完整编译流水线，不含 as/ld）+ 全语料 815 文件；另测 12 基准 `build --rebuild`
  （含 as/ld，用户可见口径）与生成程序运行。**硬不变量：生成 asm 逐字节不变**（12/12 基准通过）。

### 17.3 clean build 时间（J=8 / J=5）

**J=8**（每轮 `-j8`；同一轮内按 O3/O2/O1 或反向顺序连续测，loadavg 取轮内窗口）：

| 测量轮 | -O3 | -O2 | -O1 | -O2 vs -O3 | -O1 vs -O3 |
|---|---|---|---|---|---|
| **r3（load 5–12）** | 147.3 s | 135.3 s | 111.9 s | **−8.1%** | **−24.0%** |
| r1（load 10–12） | 152.5 s | 135.4 s | —（污染：load 12→49） | −11.2% | — |
| r2（load 16–21） | 182.0 s | 150.6 s | 115.9 s | −17.2% | −36.3% |

C++ TU 合计 CPU·s（.ninja_log，220 TU）：

| 测量轮 | -O3 | -O2 | -O1 |
|---|---|---|---|
| r3（load 5–12） | 1011.2 | 917.9（−9.2%） | 723.2（−28.5%） |
| r1（load 10–12） | 1044.4 | 917.9（−12.1%） | —（污染） |
| r2（load 16–21） | 1286.9 | 1022.0（−20.6%） | 739.8（−42.5%） |

**取数**：两个较安静窗口给出 **-O2 省 8–12%**（r3：−8.1%/−9.2%；r1：−11.2%/−12.1%，墙钟/C++ CPU
双口径），与 R11 §2.7 的 −10.1% 吻合；r2 高竞争窗口的 −17% 是竞争放大上界。**-O1** 在 r3 为 −24.0%
墙钟 / −28.5% CPU，r2 竞争窗口 −36.3%/−42.5%（O3 受内存争抢被放大），量级 **−25~−32%**，与 R11
−32.5% 同向。r1 的 -O1 因 load 冲到 49 作废，不采用。

**J=5**（每轮 `-j5`，同一窗口连续测；load 单调下降 15→9，后测档位略占便宜）：

| 档位 | 墙钟 | vs -O3 | C++ TU CPU·s | vs -O3 | load 窗口 |
|---|---|---|---|---|---|
| -O3 | 239.2 s | — | 1053.9 | — | 15.2→10.9 |
| -O2 | 202.7 s | **−15.2%** | 876.7 | **−16.8%** | 10.9→8.6 |
| -O1 | 167.1 s | **−30.1%** | 694.3 | −34.1% | 8.6→9.5 |

J=5 的相对收益比 J=8 大（并行度低、单 TU 的 IPA/内联占比高）；受负载递减影响，取保守区间：
**-O2 ≈ −11~−15%、-O1 ≈ −30%**。

### 17.4 编译器吞吐（12 基准 + 全语料，安静窗口 load 5–9，交替轮转）

| 口径 | -O3 | -O2 | -O1 | 说明 |
|---|---|---|---|---|
| 前端批 `check` 12 基准（1 进程，中位） | 15.0 ms | 14.9（−0.3%） | 15.1（+1.2%） | 词法/语法/类型检查 |
| `asm -O2` 12 基准（中位） | 233.4 ms | 232.7（−0.3%） | 233.9（+0.2%） | 完整流水线，不含 as/ld |
| **`asm -O2` 全语料 815 文件（中位）** | **7745.5 ms** | **7723.6（−0.3%）** | **7908.1（+2.1%）** | 最敏感口径 |
| `build --rebuild` 12 基准（中位） | 767.9 ms | 773.4（+0.7%） | 773.9（+0.8%） | 用户可见，含 as/ld |
| 生成程序运行 12 基准（中位） | 353.0 ms | 355.2（+0.6%） | 354.9（+0.5%） | 应恒等 → 噪声本底 ~±0.6% |
| 生成 asm 逐字节相同 | — | 12/12 | 12/12 | 硬不变量 |
| 生成程序输出相同 | — | 12/12 | 12/12 | |

**结论**：`-O2` 版编译器吞吐 **−0.3%**（全口径 <1%，远低于 2% 判据）→ 落 preset；`-O1` 在 815 文件
全语料上 **+2.1%**（12 基准小样本被进程启动/as/ld 稀释，看不出来）→ **超过 2% 判据，不作为编译
时间优先档落地**。这解释了为什么只加 `release-o2` 而不加 `release-o1`。

### 17.5 决策表

| 场景 | 构建档 | clean build 代价（本机实测） | 编译器吞吐 | 推荐 |
|---|---|---|---|---|
| 发版 / 基准 / 唯一交付产物 | **默认 `-O3`**（build/lead） | 1.00× | 基准 | ✅ 默认，不动 |
| CI 冷构建 / 编译时间优先 / 低配机 | `release-o2`（-O2） | J=8 **−8~−12%**、J=5 −15% | −0.3%（中性） | ✅ `bash tools/build_fast.sh` |
| 极端冷构建 | `-O1` | J=8 −24~−36%、J=5 −30% | **+2.1%**（超 2% 判据） | ❌ 不提供（数据在册；如需要须 lead 拍板） |
| 低并行机（J≤5）冷构建 | `release-pch`（PCH，-O2 底） | 见 §16（J=5 −14.6%） | 同 -O2 | ✅ 仅 J≤5；与本节正交，可叠加 |
| 日常编辑 | 默认 `-O3` + ccache/增量 | 增量与 -O 基本无关 | 基准 | ✅ 默认 |

### 17.6 用法

```bash
# 编译时间优先（独立目录 build/release-o2；不动 build/lead 与 oracle build/release）
bash tools/build_fast.sh                # -j min(nproc,8)，ccache 自动探测保留
bash tools/build_fast.sh -j 5           # 低并行机
bash tools/build_fast.sh /tmp/build-o2  # 指定目录
# 等价 preset：
cmake --preset release-o2 && cmake --build --preset release-o2
```

`build_fast.sh` 只设 `CMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG`；runtime C 部件恒 `-O2`、codegen
直接发射机器码，生成程序与默认 -O3 构建**输出逐字节相同**（§17.4）。ccache 与 -O2 兼容（不像 PCH
那样 uncacheable），脚本不强制关；§17.3 的计时是 ccache 关的冷构建口径。

### 17.7 复现

```bash
# 1) 默认构建不变（-O3、无 PCH 引用）
cmake -S . -B /tmp/default-check -G Ninja -DCMAKE_BUILD_TYPE=Release
grep CMAKE_CXX_FLAGS_RELEASE /tmp/default-check/CMakeCache.txt   # -O3 -DNDEBUG
grep -c cmake_pch /tmp/default-check/build.ninja                 # 0

# 2) release-o2 profile（-O2、无 PCH 引用）
cmake --preset release-o2
grep CMAKE_CXX_FLAGS_RELEASE build/release-o2/CMakeCache.txt     # -O2 -DNDEBUG
grep -c cmake_pch build/release-o2/build.ninja                   # 0

# 3) clean build 计时（每档新目录；configure 与 build 分开计时；建议 loadavg<10 时测）
for opt in O3 O2 O1; do
  rm -rf /tmp/m-$opt
  cmake -S . -B /tmp/m-$opt -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_FLAGS_RELEASE="-$opt -DNDEBUG" -DPYADAMAS_USE_CCACHE=OFF
  /usr/bin/time -f "$opt wall=%e user=%U sys=%S" cmake --build /tmp/m-$opt -j 8
done

# 4) 编译器吞吐：三个二进制交替轮转，逐文件 asm -O2 + asm sha256 对照
for opt in O3 O2 O1; do
  for f in tests/run/*.py bench/*/*.py; do
    taskset -c 47 /tmp/m-$opt/pyadamas asm -O2 "$f" >/dev/null 2>&1
  done
done
# 三个编译器的生成 asm/程序输出逐字节相同（本轮 12/12 基准 + 815 文件语料）
```

## 18. R19：默认 Release 是否切 -O2 —— 同窗口对照重测与决策提案

### 18.1 背景与目标

R16（§17）已落"编译时间优先"的可选 profile `release-o2` + `tools/build_fast.sh`，**默认构建仍是 -O3**。
§17 的 J=8 −8.1%/−11.2%、J=5 −15.2% 是**顺序交替**口径：同一轮内先测 -O3 再测 -O2（或反向），
相对差里混入了窗口负载/频率漂移。R19 要求独立重测，把"默认是否切 -O2"推进到可决策状态。

本轮做三件事（**均未改默认**：只改本文档 + `release-o2` preset 说明；默认构建命令与产物逐字节不变）：

1. 独立 worktree/构建目录下的 **-O3 vs -O2 同窗口配对 clean build**（J=8、J=5 各一对），
   同时保留两轮顺序交替原始读数作对照；
2. 复测**编译器自身吞吐**（12 基准 `asm -O2` / `build --rebuild`，交替多轮、绑单核）；
3. 量化编译器构建 **-g** 的成本（编译时间 / 链接 / 体积），回答"是否必需"。

### 18.2 为什么改用「同窗口配对」口径

R19 是 12 代理并行轮，本机 loadavg 全程在 13–95 间波动。顺序口径下两次构建相隔数分钟：

- 负载/频率不同 → 墙钟与 CPU·s 都不可比（本机高负载时基频 2.1GHz，空闲单核可到 3.7GHz+；
  同一份编译的 CPU·s 可差 ~1.7×）；
- 实测顺序两轮（§18.5）的 -O2/−O3 墙钟比是 −39.5% / −26.5%（两次的 load med 分别 20 vs 57、33 vs 48），
  明显被负载放大，**只作方向证据，不作幅度依据**；
- §17 的 J=5 −15.2% 同样是顺序口径且负载单调下降（15→9），后测档位占便宜，幅度偏大。

配对口径：两档 clean build **同时启动**（各自 `cmake --build ... -j N`），先完成者结束后另一档继续跑完。
两者并行度相同、经历基本相同的外部负载，且各自 `%e` 墙钟、`%U+%S` CPU 与 `.ninja_log` 的
C++ TU 合计 CPU·s 可逐一读出。实测配对期间每档恰好占满 8（J=8）或 5（J=5）个物理核
（墙钟×线程数 ≈ user+sys，误差 <1%），即两档在同一频率/同一并行度下的**纯工作量比**。

### 18.3 J=8 配对结果（同窗口；loadavg 1min：med 29.2 / max 39.9）

| 指标 | -O3 | -O2 | Δ |
|---|---|---|---|
| clean build 墙钟（GNU time `%e`） | **240.4 s** | **225.3 s** | **−6.3%** |
| 总 CPU（user+sys） | 1921.1 CPU·s | 1795.5 CPU·s | −6.5% |
| C++ TU 合计 CPU·s（223 TU，`.ninja_log`） | 1600.2 | 1459.6 | **−8.8%** |
| 链接（`.ninja_log`） | 0.51 s | 0.65 s | +0.14 s |
| `pyadamas` 体积 | 11.03 MB | 9.99 MB | −9.5% |

**读法**：-O2 对**编译器 C++ 编译工作量**的净收益是 −8.8%；端到端墙钟只 −6.3%，被 68 个
runtime C 部件（恒 `-O2`，两档完全相同）稀释——C++ TU 占总 CPU 的 83%，83% × 8.8% ≈ 7.3%，
实测 6.3~6.5% 与之一致（差值为尾部/链接噪声）。

### 18.4 J=5 配对结果（同窗口；loadavg 1min：med 18.4 / max 21.3）

| 指标 | -O3 | -O2 | Δ |
|---|---|---|---|
| clean build 墙钟 | 267.1 s | 246.6 s | −7.7% |
| 总 CPU（user+sys） | 1357.9 CPU·s | 1258.3 CPU·s | −7.3% |
| C++ TU 合计 CPU·s（223 TU） | 1192.1 | 1086.1 | −8.9% |
| `pyadamas` 体积 | 11.03 MB | 9.99 MB | −9.5% |

**关键交叉验证**：J=5 与 J=8 的 C++ TU 口径几乎相同（−8.9% vs −8.8%）→ **-O2 的编译工作量收益
与并行度无关**。§17 的 J=5 −15.2% 应视为顺序口径（该轮负载单调下降 15→9）的窗口放大；本轮回测
同窗口下墙钟 6.3~7.7%、C++ 工作量 8.8~8.9%，**不随 J 变化**。J=8 与 J=5 的墙钟差来自尾部/调度差异。

### 18.5 顺序交替原始读数（记录，不作幅度依据）

独立目录、每轮 `rm -rf` 后 clean build、ccache 关。两轮顺序不同以抵消漂移，但负载波动过大：

| 轮 | 顺序 | -O3 墙钟 | load med/max | -O2 墙钟 | load med/max | Δ墙钟 | 备注 |
|---|---|---|---|---|---|---|---|
| r1 | O3→O2 | 369.0 s | 56.9 / 85.1 | 223.3 s | 19.7 / 61.9 | −39.5% | O3 撞上构建风暴，不可用 |
| r2 | O2→O3 | 300.0 s | 47.8 / 95.8 | 220.5 s | 32.8 / 46.8 | −26.5% | 仍不同负载，不可用 |

两轮 -O2 墙钟稳定在 220.5/223.3 s（负载 20/33 下），-O3 随负载在 300–369 s 间大幅波动，
正说明顺序口径在这种多租户窗口不可用；仅能确认方向：**-O2 不慢**。

### 18.6 编译器自身吞吐（12 基准，交替多轮，`taskset -c 47` 绑单核）

| 口径（12 基准**合计**，5 轮中位） | -O3 构建的编译器 | -O2 构建的编译器 | Δ(O2 vs O3) | 说明 |
|---|---|---|---|---|
| `asm -O2`（安静窗口，load<10） | 80.5 ms | 78.9 ms | −2.0% | 完整编译流水线，不含 as/ld |
| `build --rebuild`（同上） | 663 ms | 646 ms | −2.6% | 含 as/ld，用户可见口径 |
| `asm -O2`（并发窗口 load 20–40，交叉验证） | 81.1 ms | 80.4 ms | −0.9% | 与 clean build 并发、交替轮转 |
| 生成 asm 逐字节相同 | — | **12/12** | — | 硬不变量 |
| 生成程序输出逐字节相同 | — | **12/12** | — | |

**结论**：-O2 构建的编译器**没有回退**——`asm -O2` 合计中位 −2.0%、`build --rebuild` −2.6%（方向为略快；
并发窗口交叉验证 −0.9%/−3.8% 同向）。绝对差异落在进程启动/页缓存噪声带（单文件 4–20 ms）内，
与 §17.4 的 −0.3% 同量级；生成 asm 与程序输出 12/12 逐字节相同。→ 满足"吞吐中性（不得回退）"条件。

### 18.7 编译器构建 `-g` 的成本（数据；不改默认）

`build/lead` 的配置带 `-DCMAKE_CXX_FLAGS=-g`（即 `-O3 -DNDEBUG -g`）；AGENTS.md 的默认命令
（`-DCMAKE_BUILD_TYPE=Release`）与 CMake 默认**不带** `-g`。本轮用同窗口配对（两档同时 -j8）测去掉 -g 的收益：

| 指标（同窗口配对，J=8） | 不带 -g（默认 Release） | 带 -g（`build/lead` 现状） | Δ |
|---|---|---|---|
| clean build 墙钟 | 233.6 s | 322.7 s | **+38.1%** |
| 总 CPU（user+sys） | 1881.5 CPU·s | 2570.2 CPU·s | +36.6% |
| C++ TU 合计 CPU·s（223 TU） | 1629.7 | 2391.5 | +46.7% |
| 链接 | 0.77 s | 4.45 s | 5.8×（+3.7 s） |
| `pyadamas` 文件体积 | 11.03 MB | 309.34 MB | **28.0×** |
| 装入段（`size`：text+data+bss） | 9.93 MB | 9.93 MB | ≈0（调试段非 alloc，不进内存） |
| 窗口 loadavg 1min（med / max） | 21.6 / 26.5 | 同左 | — |

（带 -g 的 309,339,072 B 与 `build/lead/pyadamas` 的 309,336,224 B 一致，可交叉验证。）

**结论**：`-g` 只服务"对编译器二进制自身"做 gdb/perf 源码级调试——**用户程序**的调试信息
（DWARF `.loc/.cfi/.lsda`、函数级 traceback）由编译器 codegen 自己发射，与编译器二进制是否 `-g` 无关；
checkall 的 perf stat 也只统计生成程序的指令数。因此 -g 对产品/CI/日常**不是必需**：

- 去掉 -g：clean build 墙钟 **−27.6%**（233.6 vs 322.7 s）、链接 −3.7 s、分发体积 −298 MB（309→11 MB）；
- 代价：失去对编译器二进制自身的调试符号；需要 profile 时显式 `-DCMAKE_CXX_FLAGS=-g` 即可（R20 起改为
  `-DPYADAMAS_BUILD_DEBUGINFO=ON`，见 §19），不必进默认/发版构建。
- 本轮**不改** `build/lead` 的 `-g`（是否去掉、还是保持现状方便 profiling，由 lead 定）。

### 18.8 决策提案（给 lead 拍板；本轮**未落**）

判定条件（任务给定）：-O2 编译器吞吐中性（±1%）**且** clean build 稳定 −8% 以上。

本轮实测：

- **吞吐**：§18.6 —— -O2 构建的编译器无回退（`asm -O2` 合计中位 −2.0%、`build --rebuild` −2.6%，方向略快），
  满足"吞吐中性（不得回退）"；
- **编译时间**：**C++ 编译工作量 −8.8%（J=8）/ −8.9%（J=5），两个并行度独立配对一致，达标**；
  端到端 clean build 墙钟 **−6.3%（J=8）/ −7.7%（J=5）**——按 C++ 编译工作量口径达到 −8%，
  按端到端墙钟口径 J=8 差 1.7 个百分点（差异来自 68 个 runtime C 部件不随 -O2 变化，属结构性稀释）。

→ **判定：条件基本满足（工作量口径 −8.8% 稳定达标；墙钟口径 ~7%）。建议 lead 拍板**：
若接受 ~7% 的冷构建收益即可切（风险≈0：生成码逐字节不变、无运行时开关）；若严格要求墙钟 −8%+，
可等更低负载窗口按 §18.9 复测后再定。

**方案 A（推荐）：默认 Release 切 -O2，保留一键回退**

```cmake
# CMakeLists.txt（提案，本轮未落）
option(PYADAMAS_RELEASE_O3 "Release 用 -O3（默认关：默认 -O2，编译时间优先）" OFF)
if(NOT PYADAMAS_RELEASE_O3 AND CMAKE_BUILD_TYPE STREQUAL "Release")
  set(CMAKE_CXX_FLAGS_RELEASE "-O2 -DNDEBUG")
endif()
```

- **回退**：configure 加 `-DPYADAMAS_RELEASE_O3=ON`（或直接 `-DCMAKE_CXX_FLAGS_RELEASE="-O3 -DNDEBUG"`，
  当前无需改代码即可用）；彻底回退 = revert 单个 commit。
- **影响面**：只改编译器自身构建 flags。生成程序 asm 与输出逐字节不变（§18.6 12/12）、runtime C 与
  codegen 路径完全不变；无运行时开关，**不涉及 `config_registry.def`/缓存键**。
- **代价**：已有构建目录（`build/lead` 等）下次 configure 后全量重编一次；之后每次 clean build 省 ~6.5–7.5%。
- **验收建议（lead）**：用默认（-O2）新构建跑 full 闸门（suite + difftest + 12 基准 asm/输出逐字节），
  并确认编译器吞吐回退 <1%；`build/release` oracle 不动。

**方案 B（保守，零代码）**：CMakeLists 默认不动，只把 CI/冷构建入口文档指向 `release-o2`；
新环境/新 worktree 仍默认 -O3，收益只在显式入口生效。

### 18.9 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b probe /src/luo-proj/.wt/probe 100e3f77

# 1) 同窗口配对 clean build（推荐；两档同时启动，各自独占 J 个核时最稳）
for opt in O3 O2; do
  rm -rf /tmp/m-$opt
  cmake -S . -B /tmp/m-$opt -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_FLAGS_RELEASE="-$opt -DNDEBUG" -DPYADAMAS_USE_CCACHE=OFF
done
/usr/bin/time -f 'O3 %e %U %S' cmake --build /tmp/m-O3 -j 8 &
/usr/bin/time -f 'O2 %e %U %S' cmake --build /tmp/m-O2 -j 8 &
wait
python3 tools/tu_time_report.py /tmp/m-O3 | sed -n '2p'   # 223 TU 合计 CPU·s
python3 tools/tu_time_report.py /tmp/m-O2 | sed -n '2p'

# 2) 顺序交替（R16 §17 口径；只在安静窗口可信，loadavg 建议 <10）
#    同 §17.7 的 for opt in O3 O2 O1 循环，此处略。

# 3) 编译器吞吐：两个二进制交替 5 轮、绑单核；12 基准
for r in 1 2 3 4 5; do
  for opt in O3 O2; do
    for b in binary_trees collatz fannkuch fasta fib mandelbrot matmul nbody nqueens sieve spectral_norm wordfreq; do
      taskset -c 47 /tmp/m-$opt/pyadamas asm -O2 bench/compare/$b.py >/dev/null
      taskset -c 47 /tmp/m-$opt/pyadamas build --rebuild -O2 -o /tmp/p-$b bench/compare/$b.py
    done
  done
done
# 硬不变量：两档生成 asm / 程序输出 sha256 逐字节相同（12/12，本轮已核）

# 4) -g 成本（同窗口配对，与 §18.7 同口径）
for opt in O3 O3g; do
  rm -rf /tmp/g-$opt
  cmake -S . -B /tmp/g-$opt -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_FLAGS_RELEASE="-O3 -DNDEBUG" -DPYADAMAS_USE_CCACHE=OFF \
        $([ $opt = O3g ] && echo -DCMAKE_CXX_FLAGS=-g)
done
/usr/bin/time -f 'no-g %e %U %S' cmake --build /tmp/g-O3 -j 8 &
/usr/bin/time -f '-g   %e %U %S' cmake --build /tmp/g-O3g -j 8 &
wait
stat -c '%n %s' /tmp/g-O3/pyadamas /tmp/g-O3g/pyadamas
```

### 18.10 本轮结论与未做

- **主结论**：同窗口配对下 -O2 的收益是**编译器 C++ 编译工作量 −8.8%（J=8/J=5 一致）**，
  端到端 clean build 墙钟 **−6.3%（J=8）/ −7.7%（J=5）**；编译器吞吐见 §18.6；生成 asm/程序输出 12/12 逐字节不变。
- **对 §17 的修正**：R16 的 J=8 "−8~−12%" 与 J=5 "−15.2%" 来自顺序交替窗口；本轮回测的真实量级是
  **墙钟 ~6.3–7.7%（J=8/J=5）、C++ 编译工作量 −8.8%**。J=5 不会因并行度更低而额外放大（工作量比与 J 无关），
  R16 的 −15.2% 主要是负载递减窗口的放大。
- **-g 结论**：不是必需；去掉可省 clean build 27.6%（233.6 vs 322.7 s）、链接 3.7 s、体积 298 MB（§18.7）。
  **R20 跟进**：已落地「默认无 -g + `-DPYADAMAS_BUILD_DEBUGINFO=ON` opt-in」，同窗口复核数据见 §19。
- 本轮**未做**：不改默认、不改 `build/lead` 的 `-g`、不提供 `-O1` profile（§17 负结论保留）、
  不跑 full 闸门（本轮无代码/默认变更；文档 + preset 显示名不影响任何构建 flags）。
+
## 19. R20：编译器自身调试信息（-g）默认关 + `-DPYADAMAS_BUILD_DEBUGINFO=ON`

### 19.1 背景与决策

R19 §18.7 量化了编译器构建 `-g` 的成本（+38.1% 墙钟、28× 体积、链接 +3.7 s），并留了「是否去掉待定」。
R20 核对实际配置后确认：**默认 Release 本来就不带 -g**——默认 configure 的 `CMAKE_CXX_FLAGS` 为空、
`CMAKE_CXX_FLAGS_RELEASE` 由 R19 设为 `-O2 -DNDEBUG`；带 -g 的只是 `build/lead`（历史 cache 里残留
`-DCMAKE_CXX_FLAGS=-g`），不是仓库默认口径。

因此本轮**不修改默认 flags**，而是把「要不要编译器自身的调试信息」变成显式开关，避免散落的
`-DCMAKE_CXX_FLAGS=-g` 再次混进默认/发版构建：

- 新增 `PYADAMAS_BUILD_DEBUGINFO`（默认 OFF）：`ON` 时向 Release flags 追加 `-g`；
- `OFF` 时确保 Release flags 不含 `-g`（清掉预设/旧缓存残留，保证 ON→OFF 可逆）；
- 默认 configure 的 226 个 C++ TU 编译命令与基线 `8bf87e57` 逐条相同（§19.7）——**默认构建零行为变化**；
- 只影响编译器自身的构建；生成的用户程序 asm/输出逐字节不变（§19.7 实测 12/12）。

为什么可以默认关：`-g` 只服务「用 gdb/perf 调试 `pyadamas` 这个二进制」；**用户程序的 DWARF**
（`.loc/.cfi/.lsda`、函数级 traceback 行号）由编译器 codegen 自己发射，与编译器二进制是否带 -g 无关
（R19 §18.7 已确认；本轮再用「两档生成 asm/输出 12/12 逐字节相同」复核）。

### 19.2 实现（`CMakeLists.txt`）

```cmake
# 默认 Release 不带 -g；需要调试 pyadamas 自身时 -DPYADAMAS_BUILD_DEBUGINFO=ON。
option(PYADAMAS_BUILD_DEBUGINFO "为编译器自身二进制发射调试信息（-g；默认关）" OFF)
if(PYADAMAS_BUILD_DEBUGINFO)
  # 已含 -g（如全局 CMAKE_CXX_FLAGS 带）就不重复追加；只动配置相关 flags。
  if(NOT "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_RELEASE}" MATCHES "(^| )-g([0-9]|gdb[0-9]*)?( |$)")
    set(CMAKE_CXX_FLAGS_RELEASE "${CMAKE_CXX_FLAGS_RELEASE} -g" CACHE STRING ... FORCE)
  endif()
else()
  # 清掉预设/旧缓存带进来的 -g（保证 ON→OFF 切换后不粘在缓存里）。
  ...
endif()
# 一致性提示：全局 flags 或 Release flags 仍含 -g 时打 WARNING（不静默改用户显式 flags）。
```

- 默认（OFF）：`CMAKE_CXX_FLAGS=''`、`CMAKE_CXX_FLAGS_RELEASE='-O2 -DNDEBUG'`；
- 开启：`-DPYADAMAS_BUILD_DEBUGINFO=ON` → `-O2 -DNDEBUG -g`（Debug/RelWithDebInfo 本就带 -g，不受影响）；
- 回退：选项 OFF（默认）；彻底回退 = revert 单个 commit；
- 该开关不是运行期开关，**不进** `config_registry.def`/缓存键；只影响编译器二进制，不影响任何生成程序。

`build/lead` 的 -g 残留（本轮按规则**未碰** `build/lead`）：它的 `CMakeCache.txt` 里有
`CMAKE_CXX_FLAGS=-g`，属历史配置而非仓库默认。要拿到无 -g 的构建速度，重新 configure 时清掉即可：

```bash
cmake -S . -B build/lead -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=
cmake --build build/lead -j8   # flags 变了，首次全量重编（R20 测得 ~4–5 分钟量级）
```

（不清理直接 reconfigure 会命中上面的 WARNING，但不会自动改用户的全局 flag。）

### 19.3 测量口径

- 源码：独立 worktree `/src/luo-proj/.wt/p28-compg` @ `8bf87e57` + 本轮 CMake 改动；构建目录在
  `/tmp/cg-r20/`（**不碰 `build/lead`**）。
- 两档：**A = 默认**（`-DCMAKE_BUILD_TYPE=Release`，即 `-O2 -DNDEBUG`）；
  **B = A + `-DPYADAMAS_BUILD_DEBUGINFO=ON`**（`-O2 -DNDEBUG -g`）。两档除 -g 外完全相同
  （同一 worktree、同窗口配对、ccache/PCH 关）。
- **同窗口配对**：A/B 同时启动 `cmake --build ... -jN`（各占 N 线程）；J=8、J=5 各 2 轮。
  `/usr/bin/time` 取 `%e`（墙钟）、`%U+%S`（CPU）；C++ TU 合计 CPU·s 取 `.ninja_log` 每个
  `CMakeFiles/pyadamas.dir/src/*.o` 边的 start/end（与 `tools/tu_time_report.py` 同口径，223 TU）；
  链接取 `.ninja_log` 里 `pyadamas` 边的耗时；体积 `stat`；调试段 `size -A` 的 `.debug_*` 合计。
- **负载注记**：R20 是 12 代理并行轮。四轮配对窗口 loadavg(1min) 中位分别为 36.9 / 55.5 / 29.2 / 19.5
  （峰 78.9），明显高于 R19 §18.7 的 21.6。配对抵消了同窗口负载，但绝对墙钟/CPU 不能与 §18.7 直接比；
  §19.6 用「单 TU 绑核」口径补一个与负载基本无关的交叉验证。

### 19.4 J=8 结果（2 轮配对）

| 轮 | loadavg med/max | 档 | 墙钟 %e | CPU user+sys | C++ TU 合计 | 链接 | 体积 |
|---|---|---|---|---|---|---|---|
| r1 | 36.9 / 60.7 | A 默认（-O2） | 253.6 s | 1967.0 CPU·s | 1609.9 CPU·s | 2.23 s¹ | 10.00 MB |
| r1 | | B + -g | 390.0 s | 3037.8 CPU·s | 2842.2 CPU·s | —¹ | 283.53 MB |
| r1 | | **Δ** | **+53.8%** | **+54.4%** | **+76.5%** | — | **28.35×** |
| r2 | 55.5 / 78.9 | A 默认（-O2） | 430.8 s | 3114.0 CPU·s | 2882.4 CPU·s | 1.83 s | 10.00 MB |
| r2 | | B + -g | 567.4 s | 4242.5 CPU·s | 4035.5 CPU·s | 7.38 s | 283.53 MB |
| r2 | | **Δ** | **+31.7%** | **+36.2%** | **+40.0%** | **+5.55 s** | **28.35×** |

¹ r1 的 B 档链接耗时未单独留存（构建目录已清理）；r2/J=5 三轮都有完整读数。

**读法**：两轮 Δ 墙钟 +53.8% / +31.7% 的差异主要来自窗口负载——r1 在 load 5 下开跑、g 档后半段撞上
load 60+；r2 全程 load 55–79，两档被同等稀释 → Δ 反而更小。取四轮配对中位（§19.6）更稳。

### 19.5 J=5 结果（2 轮配对）

| 轮 | loadavg med/max | 档 | 墙钟 %e | CPU user+sys | C++ TU 合计 | 链接 | 体积 |
|---|---|---|---|---|---|---|---|
| r1 | 29.2 / 42.3 | A 默认（-O2） | 342.7 s | 1744.4 CPU·s | 1526.2 CPU·s | 0.730 s | 10.00 MB |
| r1 | | B + -g | 488.1 s | 2463.4 CPU·s | 2284.8 CPU·s | 4.377 s | 283.53 MB |
| r1 | | **Δ** | **+42.4%** | **+41.2%** | **+49.7%** | **+3.65 s** | **28.35×** |
| r2 | 19.5 / 32.0 | A 默认（-O2） | 271.6 s | 1382.9 CPU·s | 1207.5 CPU·s | 0.545 s | 10.00 MB |
| r2 | | B + -g | 363.1 s | 1849.4 CPU·s | 1664.2 CPU·s | 5.915 s | 283.53 MB |
| r2 | | **Δ** | **+33.7%** | **+33.7%** | **+37.8%** | **+5.37 s** | **28.35×** |

J=5 r2 是最安静的窗口（load med 19.5，接近 R19 §18.7 的 21.6）：Δ 墙钟 +33.7%、CPU +33.7%、
C++ TU +37.8%、链接 +5.37 s。窗口波动大，**幅度以四轮中位 + 单 TU 隔离口径为准**（§19.6）。

### 19.6 与 R19 §18.7 对照 + 结论

四轮配对的中位（与 R19 §18.7 的 -O3 口径对照）：

| 指标 | R19 §18.7（-O3 档，load med 21.6） | R20（-O2 档，4 轮配对中位；范围） | 一致？ |
|---|---|---|---|
| clean build 墙钟 | +38.1% | **+38.1%**（+31.7% ~ +53.8%） | ✓ |
| 总 CPU | +36.6% | **+38.7%**（+33.7% ~ +54.4%） | ✓（同量级） |
| C++ TU 合计 CPU·s | +46.7% | **+44.9%**（+37.8% ~ +76.5%） | ✓ |
| 链接 | +3.7 s | **+3.6 ~ +5.5 s** | ✓（最低负载轮 +3.65 s） |
| `pyadamas` 体积 | 28.0× | **28.35×**（10,000,752 → 283,531,232 B） | ✓ |
| 装入段（text+data+bss） | ≈0 | **逐字节相同**（8,751,881 / 63,512 / 21,560） | ✓ |

**单 TU 隔离口径（与负载基本无关的交叉验证）**：从 223 个 C++ TU 均匀抽 16 个，取
`compile_commands.json` 里的原始命令、`-o /dev/null`，`taskset -c 24` 绑核，分别不带/带 `-g`
各编译一次，比 `%U+%S`：

| 16 TU 合计 | 无 -g | 加 -g | 比值 |
|---|---|---|---|
| CPU（user+sys） | 65.22 s | 94.81 s | **1.454（+45.4%）** |

单 TU 比值范围 1.04（`syntax/expr_container.cpp`，小 TU）~1.92（`backend/big.cpp`，大 debug 体）。
**+45.4% 与 R19 §18.7 的 C++ TU 口径 +46.7% 几乎相同** → R19 的 -g 数据在本轮独立复现；四轮配对里
的离群值（如 +76.5%）可归因于负载窗口，而不是 -g 本身。

**结论**：

1. `-g` 的代价在本轮被独立复现：墙钟 **+33.7%~+53.8%（中位 +38.1%）**、链接 **+3.6~5.5 s**、
   体积 **28.35×**、调试段 273,529,849 B（占 -g 二进制的 96.5%）；装入段与无 -g 完全相同。
2. 默认构建（无 -g）的产物逻辑不变：生成 asm/程序输出 12/12 逐字节相同，编译器功能/吞吐不受影响（§19.7）。
3. 需要 gdb/perf 调试编译器自身时用 `-DPYADAMAS_BUILD_DEBUGINFO=ON`，不要再用散落的
   `-DCMAKE_CXX_FLAGS=-g`（后者不会被默认口径清理，且会在 configure 时触发 WARNING）。

### 19.7 正确性 / 可用性证据（默认即无 -g 的编译器）

- **默认 flags 与基线逐条相同**：以 `8bf87e57` 的完整树与含本轮改动的 worktree 分别做默认 Release
  configure（ccache 关），226 个 C++ TU 的编译命令在归一化源码/构建目录路径后 **0 差异**。
- **无 -g 编译器功能正常（全套件）**：`tests/run_tests.sh` 全量（790 用例 + 133 条 strict 预期拒绝）
  用无 -g 编译器跑：**790 ran ok / 0 failed**（与 R19 闸门口 790/0 一致）；`pyadamas --version` → 0.952。
- **生成码与 -g 无关**：两档编译器对 12 个基准分别 `asm -O2` 与 `build -O2` 生成程序并运行，
  **asm 12/12 逐字节相同、程序输出 12/12 逐字节相同**。
- **未跑 difftest**：本轮只改编译器自身的构建 flags，未动 codegen/runtime/IR；生成 asm/输出已 12/12
  逐字节相同，difftest（-O0 vs -O2 语义差分）不覆盖构建 flags，无新增风险。lead 的 full 闸门会再覆盖。
- **未跑 ASan**：无 runtime 内存布局/分配器/RC/GC 改动（AGENTS §3 不要求；本轮交付无需 ASan 用例）。

### 19.8 复现命令

```bash
# 0) 独立 worktree（本轮分支；merge 后可换基线）
git -C /src/luo-proj/pyadamas worktree add -b p28-compg /src/luo-proj/.wt/p28-compg 8bf87e57
cd /src/luo-proj/.wt/p28-compg

# 1) 同窗口配对 clean build（J=8 / J=5 各 2 轮；ccache/PCH 关）
for J in 8 5; do
  for r in 1 2; do
    rm -rf /tmp/cg-nog /tmp/cg-g
    cmake -S . -B /tmp/cg-nog -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
    cmake -S . -B /tmp/cg-g   -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF \
          -DPYADAMAS_BUILD_DEBUGINFO=ON
    /usr/bin/time -f "nog J=$J r=$r %e %U %S" -o /tmp/t-nog cmake --build /tmp/cg-nog -j$J &
    /usr/bin/time -f "g   J=$J r=$r %e %U %S" -o /tmp/t-g   cmake --build /tmp/cg-g   -j$J &
    wait; cat /tmp/t-nog /tmp/t-g
  done
done
python3 tools/tu_time_report.py /tmp/cg-nog | sed -n '2p'   # 223 TU 合计 CPU·s
python3 tools/tu_time_report.py /tmp/cg-g   | sed -n '2p'
stat -c '%n %s' /tmp/cg-nog/pyadamas /tmp/cg-g/pyadamas
size -A /tmp/cg-g/pyadamas | awk '$1 ~ /^\.debug/ {s+=$2} END {print "debug bytes:", s}'

# 2) 单 TU 隔离口径（-g 的纯 CPU 代价）
#    取 compile_commands.json 里任一 CMakeFiles/pyadamas.dir/src/*.cpp 命令，
#    把 -o <obj> 换成 -o /dev/null，taskset -c <空闲核> 各跑一次：
#      ... <原命令> -o /dev/null            → %U+%S
#      ... <原命令> -o /dev/null -g         → %U+%S
```

### 19.9 未做 / 风险

- **未碰 `build/lead`**：其 `-g` 残留需 lead 按 §19.2 清理（clean configure 或删目录重配）；本轮未跑
  lead 的 full 闸门（由 lead 跑）。
- 未提供 `PYADAMAS_BUILD_DEBUGINFO` 的 CMake preset（命令行即可；需要时可后续加 `release-debuginfo`）。
- 四轮配对窗口负载偏高（med 19.5–55.5、峰 78.9），绝对墙钟不代表安静机器；**幅度结论以中位 + 单 TU
  隔离口径为准**，R19 §18.7 的 233.6/322.7 s 仍作为低负载参考值。
- 未改 `AGENTS.md` 的默认构建命令（`-DCMAKE_BUILD_TYPE=Release` 现在即无 -g，无需改）。

## 20. R21：-O2 无 -g 口径下的构建构成复核与 PCH 复评（J=8 翻正）

### 20.1 背景与口径

R20 把编译器自身构建定为「默认 Release = `-O2 -DNDEBUG`、无 `-g`」（§18/§19），`build/lead` 也按此口径重建。
本节复核三件事：223 个 C++ TU 的时间现在花在哪；`#include` 展开量 top 头文件；§16「PCH 在 J=8 净亏」
的结论在 `-O2` 无 `-g` 下是否还成立。

测量环境（**多租户**，R21 有 12 个代理并行；绝对墙钟不可跨窗口比较）：

- 源码：独立 worktree `/src/luo-proj/.wt/p29-buildspeed2` @ `ea489d02`（R20 后基线），**不碰 `build/lead`**；
- 构建：私有目录 `/tmp/bs2/*`，GCC 15.2.0 / CMake 4.2.3 / Ninja，`-DCMAKE_BUILD_TYPE=Release`
  （= `-O2 -DNDEBUG`，无 -g）、ccache 关、PCH 除对照外关；J=8；
- 数据源：`.ninja_log`（每条构建边墙钟 → TU 排行/类别合计）、`g++ -ftime-report -fmem-report`
  （单 TU、`taskset` 绑核、wall≈CPU）、`g++ -E` 行标记归属（全部 223 TU 的 include 展开行数）；
- 相对差全部用**同窗口配对**：A/B 两档同时 `cmake --build ... -j8` 启动（口径理由见 §18.2），
  每轮都 `rm -rf` 后重新 configure。

### 20.2 构建构成：C++ TU 87%，runtime 三变体 11%

`/tmp/bs2/base` 单次 clean build：墙钟 **202.1 s**、user+sys **1613.3 CPU·s**（loadavg 窗口 ~14–28）。
`.ninja_log` 去重后（custom command 的绝对/相对路径会各记一条）共 369 条边：

| 类别 | 边数 | CPU·s（ninja 墙钟求和） | 占比 |
|---|---|---|---|
| C++ TU（`src/**.cpp`） | 223 | 1352.8 | **87.3%** |
| rt ASan（`rt_asan_*.o`） | 43 | 65.6 | 4.2% |
| rt debug（`rt_debug_*.o`） | 43 | 65.2 | 4.2% |
| rt normal（`rt_*.o` + 合并） | 44 | 50.4 | 3.3% |
| win64 全运行期归档 | 1 | 11.8 | 0.8% |
| 测试二进制 + 链接 + 其它 | 15 | 3.7 | 0.2% |
| **合计** | **369** | **1549.5** | |

单 TU 时间分布（223 TU）：中位 **4.63 s**、均值 6.07 s、p90 12.98 s、最大 30.22 s；
Top10 只占 **15.9%**、Top20 27.1%、Top50 49.0%。Top10：

| # | TU | 秒 | 占 223 TU |
|---|---|---|---|
| 1 | typecheck/builtin_sigs | 30.22 | 2.2% |
| 2 | driver/modules | 24.10 | 1.8% |
| 3 | main | 23.66 | 1.7% |
| 4 | typecheck/typecheck | 21.98 | 1.6% |
| 5 | typecheck/stmt | 21.02 | 1.6% |
| 6 | typecheck/call_method | 20.50 | 1.5% |
| 7 | driver/build_units | 20.22 | 1.5% |
| 8 | driver/check | 18.53 | 1.4% |
| 9 | typecheck/expr | 17.62 | 1.3% |
| 10 | driver/lock | 17.04 | 1.3% |

**读法**：C++ TU 是绝对主体，但**单 TU 成本分布很平**（Top10 才 16%）——拆 TU 不减每个 TU 的固定成本
（头文件/模板解析 + 优化），§16.3 的负结论在本口径下仍成立。C++ 之外唯一的大块是 runtime 的三个变体
（同一批 42 个 `.c` 编三份，共 11.7%），其中 **ASan/debug 两变体占 8.4%**、且只在 `--asan` /
`PYADAMAS_CANARY` / `PYADAMAS_GUARD` 时才会被链接（本轮未动，见 §20.9 的量化候选）。

### 20.3 单 TU 时间构成：语法/模板升到 41%，opt+gen 降到 54%

`-ftime-report`，13 个最热 TU（§20.2 排名前 13），原始 flags、`-c -o /tmp`、`taskset` 绑单核（load 20–32，
单值只作同表内比例；单位 s）：

| TU | TOTAL | 语法(parsing+deferred) | 其中模板实例化 | opt+generate | 其中 callgraph functions expansion | callgraph ipa |
|---|---|---|---|---|---|---|
| driver/build | 7.61 | 4.38 | 2.20 | 2.68 | 1.99 | 0.51 |
| driver/build_parallel | 7.10 | 4.40 | 2.23 | 2.13 | 1.45 | 0.51 |
| driver/build_units | 8.75 | 4.20 | 2.23 | 3.97 | 2.78 | 0.95 |
| driver/check | 9.75 | 4.12 | 2.20 | 5.09 | 3.69 | 1.15 |
| driver/lock | 7.71 | 3.36 | 1.59 | 3.98 | 3.01 | 0.80 |
| driver/modules | 10.96 | 4.08 | 1.99 | 6.45 | 4.83 | 1.36 |
| main | 10.87 | 5.01 | 2.61 | 5.25 | 3.66 | 1.32 |
| typecheck/builtin_sigs | 12.63 | 3.64 | 1.65 | 8.65 | 6.93 | 1.46 |
| typecheck/call_method | 13.91 | 3.97 | 2.04 | 9.89 | 8.02 | 1.57 |
| typecheck/expr | 6.60 | 2.34 | 1.31 | 4.24 | 3.33 | 0.76 |
| typecheck/stmt | 9.06 | 3.65 | 1.82 | 4.95 | 3.68 | 1.05 |
| typecheck/stmt_try | 6.40 | 3.45 | 1.71 | 2.54 | 1.95 | 0.46 |
| typecheck/typecheck | 9.24 | 3.21 | 1.58 | 5.61 | 3.92 | 1.41 |
| **合计** | **120.59** | **49.81（41.3%）** | 25.16（20.9%） | **65.43（54.3%）** | 49.24（40.8%） | 13.31（11.0%） |

（`integration` 合计 2.71 s / 2.2%。）

与 §16.2（`-g -O3`）对照：当时「语法 20–30% / opt+gen 76%」，现在语法升到 **41.3%**、opt+gen 降到 **54.3%**
（`-g` 的 symout 与 `-O3` 多出来的 IPA 都退场了）。含义：**PCH 能动的比例变大了**（§20.5），
而「拆 TU / 减 include」仍然动不了 opt+gen 的 54%。

内存（`-fmem-report` 末行 GGC）：单 TU **400–650 MB**（13 个 TU），比 `-g` 口径低得多
（R20 §19.6：加 `-g` 单 TU CPU +45.4%，内存同向）。PCH 的 `.gch` 在 `-O2` 无 `-g` 下为 **176 MB**，
J=8 并发使用无内存压力。

### 20.4 `#include` 展开量：std 头 93%，项目头 7%

全 223 个 C++ TU 逐 TU `g++ -E`，用 `# <line> "<file>"` 行标记把每一行输出归到当前头文件并跨 TU 求和：

- 总展开行数 **20,672,410 行**（**92,700 行/TU**）；系统/std 头 **93.0%**、项目头 **7.0%**。
- top 12 头文件（总行数 / 占全部展开 / 包含它的 TU 数）：

| 头文件 | 总行数 | 占比 | TU 数 |
|---|---|---|---|
| `bits/type_traits` | 697,302 | 3.37% | 222 |
| `bits/basic_string.h` | 662,216 | 3.20% | 221 |
| `bits/hashtable.h` | 582,013 | 2.82% | 207 |
| `bits/stl_iterator.h` | 548,025 | 2.65% | 222 |
| `bits/stl_tree.h` | 529,060 | 2.56% | 181 |
| `bits/stl_algo.h` | 465,827 | 2.25% | 114 |
| `tuple` | 450,385 | 2.18% | 222 |
| `bits/shared_ptr_base.h` | 435,085 | 2.10% | 213 |
| `bits/ranges_algo.h` | 418,582 | 2.02% | 104 |
| `bits/atomic_base.h` | 417,777 | 2.02% | 211 |
| `bits/stl_algobase.h` | 379,404 | 1.84% | 222 |
| `bits/stl_bvector.h` | 349,812 | 1.69% | 220 |

- 项目头 top 10（合计只占 7%）：
  `common/type.h` 144,330 行（196 TU）、`typecheck/types.h` 137,266（174）、`ir/rtfn_names.h` 127,200（160）、
  `ir/rtfn.h` 125,280（160）、`common/ast.h` 119,857（187）、`typecheck/join.h` 91,872（174）、
  `ir/types.h` 85,023（157）、`syntax/lexer.h` 49,057（56）、`lower/impl.h` 43,750（70）、`ir/ops.h` 38,499（160）。
- 单 TU 平均展开量最大的 std 头：`bits/stl_algo.h` 4,086 行/TU（114 TU）、`bits/ranges_algo.h` 4,025（104）、
  `type_traits` 3,141（222）、`bits/basic_string.h` 2,996（221）、`bits/stl_tree.h` 2,923（181）。
- 展开量最大的 TU：`driver/build_parallel.cpp` 152,305 行、`driver/build.cpp` 151,760、`driver/build_unit.cpp` 151,695、
  `main.cpp` 146,648、`driver/build_cache.cpp` 134,918。

**读法**：项目头卫生的**账面空间只有 7%**（即使全砍掉也只影响 7% 的展开行数），而预处理阶段本身只占
单 TU 时间 **1.3%**（ftime 的 `preprocessing` 行：0.17 / 12.63 s）——真正贵的是「解析 + 模板实例化」这 41%
（§20.3），它与 `#include` 行数不是线性关系，只有 PCH 能整段消掉。故本轮**不做**「头依赖削减」类改动
（收益上限 <1%，与 §15.4 的实测一致），把预算给 PCH 复评。

### 20.5 PCH 复评：`-O2` 无 `-g` 下 J=8 净赚 −3.3% ~ −4.9%

口径：同窗口配对 clean build、J=8，两档同时 `cmake --build ... -j8`；A = 默认（PCH OFF），
B = `-DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON`；ccache 关；每轮 `rm -rf` 后重新 configure。
两轮窗口 loadavg(1min) 分别约 22–24 / 18–21。

| 轮 | 档 | 墙钟 %e | CPU user+sys | C++ TU 合计 CPU·s | PCH 构建边 | `pyadamas` 体积 |
|---|---|---|---|---|---|---|
| r1 | A 默认 | 223.37 s | 1784.7 | 1588.9 | — | 10,023,488 B |
| r1 | B +PCH | **216.00 s** | 1737.2 | 1464.9 | +17.8 s | 10,019,472 B¹ |
| r1 | **Δ** | **−3.3%** | −2.7% | **−7.8%** | | |
| r2 | A 默认 | 165.42 s | 1321.1 | 1133.0 | — | — |
| r2 | B +PCH | **157.39 s** | 1256.1 | 1024.2 | +14.6 s | — |
| r2 | **Δ** | **−4.9%** | −4.9% | **−9.6%** | | |

¹ 两档 `pyadamas` 体积差 4 KB 来自 configure 写进 `-DPYADAMAS_RT_OBJ=...` 的构建目录路径字符串，不是内容差异；
生成码等价性见 §20.6（12/12 逐字节相同）。

旁证（单 TU 隔离口径，8 个热 TU，完整 `-O2` 编译，min-of-2，绑核；窗口负载高，单值只作方向）：合计 **−14.4%**；
逐 TU：`typecheck/builtin_sigs` **−49.7%**、`driver/modules` −13.9%、`main` −10.6%、`typecheck/stmt` −9.2%、
`typecheck/expr` −7.7%、`ir/module` −3.0%、`typecheck/call_method` +0.1%（负载离群）、
`cimport/cimport` +15.3%（其重头 `cimport.h`/`cdecl_internal.h` 未进 PCH，反而多付 176 MB `.gch` 装载）。

**为什么 J=8 从 R11 的 +42% 翻正**：R11（§16.1）是 `-g -O3` 口径——PCH 构建 20–24 s 串行、`-g` 让单 TU
内存多 45%，J=8 时 8 个 TU 同时吃 208 MB `.gch` + 大 debug 体，内存争抢放大。现在：
(1) 无 `-g`，单 TU GGC 400–650 MB；(2) `-O2` 下 PCH 构建只剩 ~7 CPU·s / 15–18 s 墙钟，且与并行的
runtime C 编译（42 部件 × 3 变体）重叠；(3) 语法占比从 20–30% 升到 41%（§20.3），PCH 省下的绝对时间变大。
**R11「盈亏平衡并行度 ≈5.6」作废**：J=8 实测是净赚。R15 的「单 TU 语法 −23%~−47%」仍成立，只是当年被
PCH 串行成本 + 内存争抢吃掉。

落地（**profile 级，默认构建不变**）：`release-pch` 的并行度 5 → **8**；`tools/build_pch.sh` 默认
`-j min(nproc,8)`，只在 J>8 时提示「未实测」。PCH 仍**不默认开**：项目头一改 `.gch` 整份失效（15–18 s）
且 223 个 TU 全部重编，日常增量与 ccache 互斥（§11.4/§16.1）——只在冷构建/CI 用。

### 20.6 正确性 / 等价性证据

- **PCH 只影响编译器自身的构建**，不影响生成码：A/B 两档编译器对 12 基准 `asm -O2` 输出的 sha256
  **12/12 逐字节相同**；`build --rebuild -O2` 生成程序运行输出 **12/12 逐字节相同**。
- **快速闸门**（`tests/gate/quick.list`，PCH 构建的编译器）：**240 ran ok / 0 failed**（复现见 §20.10）。
- **默认构建零变化（结构保证）**：本轮只改 `docs/compile-speed.md`、`tools/build_pch.sh`、`CMakePresets.json`，
  **未改 `CMakeLists.txt`**；用修改后的树与基线分别默认 configure，227 条编译命令归一化构建/源码路径后**0 差异**。
- 未跑 difftest / ASan：无 codegen/runtime/IR 改动（AGENTS §4/§3）；full 闸门由 lead 跑。

### 20.7 thin-LTO 评估：工具链不支持 + 全量 LTO 不划算（负结论，未改默认）

- **GCC 15.2 不支持 ThinLTO**：`g++ -flto=thin` → `cc1plus: error: unrecognized argument to '-flto=' option: 'thin'`。
  ThinLTO 是 LLVM/Clang 能力；本项目默认工具链是 GCC，换 clang 属另一件事（本轮不评估）。
- 可用的最近方案是 GCC 的 **`-flto=auto`**（并行 fat LTO）。实测（`-O2 -DNDEBUG -flto=auto`，ccache/PCH 关）：

| 指标 | 默认（无 LTO） | `-flto=auto` | Δ |
|---|---|---|---|
| clean build 墙钟（J=8，独立窗口） | 165.4 s（r2） | 141.3 s | 墙钟不可直接比（见下） |
| 总 CPU user+sys（独立窗口） | 1321.1 CPU·s | 2191.9 CPU·s | **+66%** |
| C++ TU 合计 CPU·s（223 TU） | 1133.0 | 617.9（独立）/ 931.4（与默认并发） | **−45%~−47%**（codegen 推迟到链接） |
| 链接边 | 0.5 s | **40.8 s（独立）/ 64.2 s（并发）** | **+40~64 s** |
| `pyadamas` 体积 | 10,023,488 B | 8,385,304 B | **−16.3%** |
| 编译器吞吐 `asm -O2` 12 基准（5 轮中位） | 93.4 ms | 90.2 ms | −3.4%（噪声带内，方向略快） |
| 编译器吞吐 `build --rebuild` 12 基准 | 815.6 ms | 810.5 ms | −0.6%（中性） |

  **关键坑**：`-flto=auto` 在链接期自行起 `lto1-ltrans` 线程，**不遵守 `-j8`**——实测整次构建的平均并发
  **13–15 线程**（CPU/墙钟）。同窗口配对时会把并行的默认构建饿慢：r3 默认 264.1 s vs LTO 214.8 s，
  但默认档被 LTO 抢核——CPU 1948.2 vs 2818.6，**LTO +44.7%**。LTO 的「墙钟更快」是超用核数换的，
  不是同并行度下的收益。

**建议：不采用**。CPU 总量 +44~66%（多租户/CI 成本、链接期内存也更高）、链接 0.5 s → 40 s+（改一行也要重链）、
agent/增量流程变慢；收益只有编译器二进制体积 −16.3% 与噪声带内的自身吞吐（−3.4%/+0.6%），远不值构建代价。
若未来要 LTO，应等 GCC 支持 ThinLTO 或切 clang 后再评，且只对发版构建做，不进日常/CI。

### 20.8 本轮落地

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `docs/compile-speed.md` | 新增 §20（本节）+ §16.1 指向本节复评的注记 | 无 |
| `tools/build_pch.sh` | 默认 J=5→8；J>8 才提示「未实测」；注释数据同步 R21 | 无（脚本不参与默认配置） |
| `CMakePresets.json` | `release-pch` build preset `jobs` 5→8；displayName 更新 | 无（preset 仅显式 `--preset` 时生效） |

回退：revert 单个 commit。

### 20.9 未做 / 风险 / 下一轮候选

- **未改默认构建**：PCH 仍 OFF；若要把它设成 CI 冷构建默认入口，改调用点即可（零代码风险）。
- **runtime 按需变体（量化后的候选）**：ASan + debug 两个变体每次 clean build 都编（65.6 + 65.2 CPU·s = **8.4%**，
  墙钟约 16 s@J=8），但只在 `--asan` / `PYADAMAS_CANARY` / `PYADAMAS_GUARD` 时用到。方案：`rt_asan`/`rt_allocdbg`
  从 `ALL` 降为按需 target，`tests/run_tests.sh` 在 `PYADAMAS_TEST_ASAN=1` 时自动 `cmake --build --target ...`。
  收益明确、逻辑简单，但改的是默认构建图 + 测试脚手架，需 lead 拍板后单独一轮做（还要 full 闸门复验）。
  win64 全运行期归档 11.8 CPU·s（0.8%）同理。
- **PCH 进一步压缩空间**：`.gch` 176 MB 偏大（41 个 std 头 + 17 个项目头），若只挑 top 项目头做 PCH，
  单 TU 收益会降但 `.gch` 装载/构建更便宜；本轮只复评全集方案（R15 已比过子集），未重测。
- **未测 J=5 / J>8 新口径**：按工作量比 PCH 在 J=5 应更大（R11 −14.6%），未重测。
- **未跑 full 闸门**、未碰 `build/lead`（由 lead 按 §20.10 复现并跑闸门）。
- **窗口负载高**：绝对墙钟/CPU 与 §18.7 的安静窗口（233.6 s）不可直接比；本轮结论全部基于同窗口配对与
  单 TU 绑核口径。

### 20.10 复现命令

```bash
# 0) 独立 worktree（本轮分支；不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p29-buildspeed2 /src/luo-proj/.wt/p29-buildspeed2 ea489d02
cd /src/luo-proj/.wt/p29-buildspeed2

# 1) 默认 clean build（基线构成/TU 排行）
rm -rf /tmp/bs2/base && cmake -S . -B /tmp/bs2/base -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
/usr/bin/time -f 'base wall=%e user=%U sys=%S' cmake --build /tmp/bs2/base -j8
python3 tools/tu_time_report.py /tmp/bs2/base --top 20

# 2) 单 TU 时间构成（取 compile_commands 的原始命令，-o 换 /tmp，加 -ftime-report -fmem-report）
taskset -c 24 g++ <原 flags> -c src/typecheck/call_method.cpp -o /tmp/cm.o -ftime-report -fmem-report

# 3) #include 展开量（逐 TU -E，按 `# <line> "<file>"` 行标记归属到当前头文件后跨 TU 求和）

# 4) PCH 同窗口配对（J=8，A/B 同时启动；ccache 关）
for r in 1 2; do
  rm -rf /tmp/bs2/ab-nopch /tmp/bs2/ab-pch
  cmake -S . -B /tmp/bs2/ab-nopch -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
  cmake -S . -B /tmp/bs2/ab-pch   -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF \
        -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON
  /usr/bin/time -f 'nopch %e %U %S' -o /tmp/bs2/ab-nopch.time cmake --build /tmp/bs2/ab-nopch -j8 &
  /usr/bin/time -f 'pch   %e %U %S' -o /tmp/bs2/ab-pch.time   cmake --build /tmp/bs2/ab-pch   -j8 &
  wait; cat /tmp/bs2/ab-nopch.time /tmp/bs2/ab-pch.time
done
# C++ TU 合计 CPU·s：.ninja_log 里 `CMakeFiles/pyadamas.dir/src/*.o` 边求和（与 tools/tu_time_report.py 同源）

# 5) PCH 编译器等价性：两档二进制对 12 基准 asm/程序输出做 sha256 对比（应 12/12 逐字节相同）
# 6) 快速闸门（PCH 编译器）
PYADAMAS_TEST_JOBS=6 PYADAMAS_TEST_LIST=tests/gate/quick.list \
  bash tests/run_tests.sh /tmp/bs2/ab-pch /tmp/bs2/ab-pch/pyadamas

# 7) LTO 探针（负结论；注意链接期会超用核数）
rm -rf /tmp/bs2/lto && cmake -S . -B /tmp/bs2/lto -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DPYADAMAS_USE_CCACHE=OFF -DCMAKE_CXX_FLAGS_RELEASE='-O2 -DNDEBUG -flto=auto' -DCMAKE_EXE_LINKER_FLAGS=-flto=auto
/usr/bin/time -f 'lto wall=%e user=%U sys=%S' cmake --build /tmp/bs2/lto -j8
```

## 21. R22：runtime ASan/debug 变体按需构建（clean build 墙钟 −7%）

### 21.1 背景与决策

R21 §20.9 已量化候选：`runtime/` 的 ASan 版与分配器调试版运行时（同一批 42 个 `.c` 各重编一份、
各再用 `ld -r` 合成一个对象）每次 clean build 都随 `ALL` 构建，但只在 `--asan` / `PYADAMAS_CANARY` /
`PYADAMAS_GUARD` 时才会被链接。R22 把它们改为**按需 target**：

- `pyadamas_rt_asan`（`rt_asan.o`）、`pyadamas_rt_debug`（`rt_allocdbg.o`）不再挂 `ALL`；`pyadamas` 对
  `rt_debug` 的构建依赖一并移除（编译期只把两个路径宏编进二进制，链接期才按文件存在与开关选择，见
  `src/driver/build.cpp`）。
- 新增聚合 target `pyadamas_rt_variants`；`-DPYADAMAS_RT_VARIANTS_ALL=ON` 时重新挂回默认 `all`，
  即 R21 前行为（默认 OFF；回退 = 该选项 OFF 或 revert 单个 commit）。
- 调用入口自动补构建，闸门用法不变：
  * `tests/run_tests.sh`：`PYADAMAS_TEST_ASAN=1` → 补 `pyadamas_rt_asan`；`PYADAMAS_CANARY` /
    `PYADAMAS_GUARD` 非空且 ≠0 → 补 `pyadamas_rt_debug`。构建目录取**编译器二进制所在目录**
    （`dirname $PYADAMAS`）：`checkall.sh` 的套件工作目录（`SUITE_BUILD_DIR`，默认 `build/gfix`）与
    编译器构建目录（`build/lead`）可能不同，而两个对象的绝对路径是 configure 期写进
    `build/lead/pyadamas` 的，补错目录不生效。
  * `tools/checkall.sh --asan`：在构建闸门里对编译器所在目录显式补构建（失败归因到「构建」，
    而不是在套件里刷满链接错误）；`run_tests.sh` 仍保留兜底。
  * ctest：`pyadamas_progcache` 会执行 `build --asan`（需要 `rt_asan.o`），用 fixture
    `pyadamas_rt_asan_build` 在它之前按需构建（target 已最新时 <0.1 s no-op）。
  * `tests/memdebug/run_demo.sh` 同样按需补构建 `rt_allocdbg.o`。
- **编译器二进制不变**：两个路径宏照旧编进 `pyadamas`，只是默认不再产出对应文件；默认构建的
  227 条编译命令与基线归一化后 0 差异，同一源码/构建目录下两版 `CMakeLists.txt` 产出的 `pyadamas`
  **sha256 相同**（§21.4）。

**用户可见变化**：不经脚本、直接 `pyadamas build --asan`（或 `PYADAMAS_CANARY/GUARD`）前要先建一次对象：

```bash
cmake --build build/lead --target pyadamas_rt_asan     # --asan 单用例
cmake --build build/lead --target pyadamas_rt_debug    # PYADAMAS_CANARY / PYADAMAS_GUARD
```

canary/guard 缺对象时 driver 仍给明确 `E4005` 报错；`--asan` 缺对象表现为链接期缺 `rt_asan.o`
（单用例 ASan 的 AGENTS §3 命令因此需要多一行构建）。

### 21.2 测量口径

- 源码：独立 worktree `/src/luo-proj/.wt/p30-buildrt`（本轮分支 `p30-buildrt`）@ `5c8db9dd` + 本轮改动；
  基线为同一提交的独立 worktree `p30-base`。构建目录 `/tmp/rt22/{base,new}`，**不碰 `build/lead`**。
- 口径：`-DCMAKE_BUILD_TYPE=Release`（= `-O2 -DNDEBUG`、无 `-g`）、`-DPYADAMAS_USE_CCACHE=OFF`、J=8；
  **同窗口配对**：两档 `cmake --build ... -j8` 同时启动，每轮 `rm -rf` 后重新 configure，共 2 轮。
- 指标：`/usr/bin/time` 的 `%e`（墙钟）与 `%U+%S`（CPU）；构建构成取 `.ninja_log` 每条边的
  start/end 求和（同一 output 的绝对/相对路径双记录按归一化路径去重，与 §20.2 同口径）。
- 窗口负载：两轮 loadavg(1min) ≈ 10–15（48 逻辑核；R22 有 12 个代理并行），配对抵消负载漂移；
  绝对墙钟不可跨窗口比较。

### 21.3 结果

表 21.1 同窗口配对 clean build（J=8）

| 轮 | 档 | 墙钟 %e (s) | CPU user+sys (s) | `.ninja_log` 总边 CPU·s | 去重边数 |
|---|---|---|---|---|---|
| r1 | A 基线（变体随 all 构建，R21 行为） | 161.70 | 1290.19 | —¹ | —¹ |
| r1 | B 本轮（按需变体） | 150.53 | 1257.71 | —¹ | —¹ |
| r1 | **Δ** | **−11.17（−6.91%）** | −32.48（−2.52%） | | |
| r2 | A 基线 | 188.23 | 1499.00 | 1416.8 | 370 |
| r2 | B 本轮 | 175.07 | 1447.41 | 1351.5 | 284 |
| r2 | **Δ** | **−13.16（−6.99%）** | −51.59（−3.44%） | −65.3（−4.6%） | −86 |

¹ r1 的 `.ninja_log` 被 r2 的 `rm -rf` 覆盖，只留时间读数；构成分析用 r2。

表 21.2 r2 构建构成（`.ninja_log` 去重边 CPU·s；基线口径下两个变体的 `ld -r` 合并边并进「rt normal」）

| 类别 | 基线 | 本轮 | Δ |
|---|---|---|---|
| C++ TU（224 边） | 1287.7 | 1303.2 | +15.5（+1.2%，负载噪声） |
| rt ASan（42 边） | 41.4 | **0（不再构建）** | −41.4 |
| rt debug（42 边） | 41.0 | **0（不再构建）** | −41.0 |
| rt normal + 变体合并边（基线 45 边 / 本轮 43 边） | 28.2 | 27.9 | −0.3 |
| win64 全运行期（2 边） | 15.2 | 17.3 | +2.1（噪声） |
| 测试/链接/其它（15 边） | 3.5 | 3.3 | −0.2 |
| **合计** | **1416.8** | **1351.5** | **−65.3（−4.6%）** |

**读法（与 R21 §20.2 的 8.4% 差异）**：安静窗口下两变体占 clean build 构建图 CPU 的 **5.8%**
（82.4/1416.8），不是 R21 的 8.4%——R21 是 12 代理高负载（loadavg 峰 78.9）下的单次构建，`-g`/ASan
的 C 边内存占用大、超订时被放大。本轮另一次独立基线构建（loadavg ~10、非配对，`.ninja_log`
1046.0 CPU·s）给出 59.7/1046.0 = **5.7%**，与配对口径一致。因此「CPU −8%」是 R21 负载下的上界，
本机真实口径是**构建图 CPU −5.8%**；**墙钟仍稳定 −6.9%~−7.0%（−11~13 s @J=8）**：去掉的
82.4 CPU·s ÷ 8 并行 ≈ 10.3 s，与实测吻合（另有尾部调度收益）。`user+sys` 的 Δ 比构建图 Δ 小，
是两档之间 C++/win64 类目自身 ±1~2% 的负载噪声（r2 C++ +15.5、win64 +2.1 CPU·s），不是删得不够。

### 21.4 正确性 / 闸门证据

- **默认构建产物不变（结构 + 字节）**：
  * 227 条编译命令：本轮树与基线树分别默认 configure，归一化源码/构建目录后 **0 差异**；
  * 默认 `all` 依赖：基线含 `pyadamas_rt_asan` / `pyadamas_rt_debug`，本轮不含，其余逐项相同；
    `PYADAMAS_RT_VARIANTS_ALL=ON` 时只多出聚合目标 `pyadamas_rt_variants`；
  * 同一源码目录/同一构建目录下，分别用基线与本轮 `CMakeLists.txt` 构建，`pyadamas` 的 sha256
    **逐字节相同**（`a390e8bf…f427b9`，10,046,456 B）；
  * 增量二次构建 `ninja: no work to do`；默认构建不再产出 `rt_asan.o` / `rt_allocdbg.o`，
    `rt.o` / `rt_win_min.o` / `rt_win64_full.a` 照旧。
- **全套件（本轮编译器）**：`tests/run_tests.sh` **exit 0、800 ran ok / 0 失败**（含 modulemap/cdecl/cfi
  等专项行；ctest 内的 suite 项同样 Passed，119.98 s）。
- **ASan 一键跑（自动补构建，42 个部件 + combine 从零构建）**：
  `PYADAMAS_TEST_FILTER='51[67]*' PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh /tmp/rt22/new /tmp/rt22/new/pyadamas`
  → stderr `[rt] 按需构建 pyadamas_rt_asan（--asan 模式）…`，日志含 42 条 `Building … rt_asan_*` + 1 条
  combine，2 ran ok / 0 失败，生成 `rt_asan.o`（8,680,216 B）。
- **canary 一键跑（自动补构建）**：`PYADAMAS_TEST_FILTER='520_*' PYADAMAS_CANARY=1 …` →
  `[rt] 按需构建 pyadamas_rt_debug…`，42+1 条构建边，1 ran ok / 0 失败，生成 `rt_allocdbg.o`（6,894,040 B）。
- **`checkall.sh --quick --asan` 全绿**：build PASS（构建闸门里 `[1b]` 自动补建 `rt_asan.o`）、suite PASS
  （242 ran ok / 0 失败）、difftest PASS（173 用例 / 0 不一致）、check_size / binary_size / win64_target /
  mn_skeleton PASS（avx512_vect 因窗口无 AVX-512 计数 SKIP，与改动无关）。
- **ctest**：13 项里新 fixture `pyadamas_rt_asan_build` Passed（0.15 s，在删掉 `rt_asan.o` 后自动补建），
  `pyadamas_progcache` Passed（1.12 s，测到了 fixture 补出的 `rt_asan.o`）。**另有两项
  （`pyadamas_pkg`、`pyadamas_traceback_lines`）在本机失败，且与改动无关**：用基线 worktree 的脚本 +
  基线编译出的 `pyadamas`、以及现有 `build/lead/pyadamas` 复跑，失败完全一致（`traceback_lines` 只输出
  `uncaught …` 无回溯头；pkg 的 `resolve` 段段错误）——属本机/基线的预存在问题；checkall 各闸门不含
  ctest，不影响本轮验收，已随分支报告 lead。
- **未跑 difftest**：本轮只改构建图与测试脚本，未动 codegen/runtime/IR，生成的编译器二进制与基线
  逐字节相同（见上）；difftest 无新增覆盖。
- **未改 runtime 源码**：AGENTS §3「改 runtime 必须全量 ASan」不触发；本轮 ASan/canary 运行是验证
  「脚本能一键补建并跑起来」。lead 要跑的 ASan 用例：
  `PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/lead build/lead/pyadamas`（脚本自动补构建），
  以及 `ctest --test-dir build/lead`（progcache fixture 自动补构建）。

### 21.5 本轮落地

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `CMakeLists.txt` | 两变体 target 去 `ALL`；`pyadamas` 去掉 `rt_debug` 构建依赖；新增
  `PYADAMAS_RT_VARIANTS_ALL`（默认 OFF）；ctest fixture 补建 `rt_asan` | 默认 `all` 少 86 条边；
  编译器产物逐字节不变 |
| `tests/run_tests.sh` | ASan / canary / guard 模式按需补构建（按编译器所在目录，失败 exit 2） | 无 |
| `tools/checkall.sh` | `--asan` 在构建闸门补构建 `pyadamas_rt_asan`；usage 说明 | 无 |
| `tests/memdebug/run_demo.sh` | 按需补构建 `pyadamas_rt_debug` | 无 |
| `docs/compile-speed.md` | 新增 §21（本节） | 无 |

回退：`-DPYADAMAS_RT_VARIANTS_ALL=ON` 恢复 R21 默认构建图；彻底回退 = revert 单个 commit。

### 21.6 未做 / 风险 / 下一轮候选

- **win64 全运行期归档未动**（r2：15.2 CPU·s，约 0.8–1.3%）：`pyadamas_rt_win64` 仍挂 `ALL`。若同样
  按需，`build --target=win64` 在缺归档时会**静默回退 `rt_win_min.o`**（`src/driver/link_win64.cpp` 的
  `exists` 分支）——复杂程序会链接出行为不受支持却「构建成功」的 exe。要做得先让 driver 在缺全运行期
  时明确报错，再给 `check_win64_target.sh` / checkall 的 win64 闸门补构建，属独立一轮；按需化收益
  约 2 s @J=8，低于 C++ TU 类改动。
- **直接 `build --asan`（不走脚本）**：需先手工建 `pyadamas_rt_asan`（§21.1 命令）；建议 lead 在
  AGENTS §3 的单用例 ASan 片段补一行构建命令（本轮未改 AGENTS，避免与其他轮次冲突）。
- **未测 J=5 / J>8**：去掉的 86 条边是独立可并行边，低并行度下相对收益应更大（方向与 §20 PCH 一致，未测）。
- **未跑 full 闸门 / 未碰 `build/lead`**：由 lead 复跑 full + ctest + ASan；本轮自查已覆盖 suite /
  ASan / canary / checkall quick / 配对 clean build。
- 绝对墙钟/CPU 受多租户负载影响，结论以同窗口配对为准（同 §19/§20 口径）。
- **ctest 的两项预存在失败**见 §21.4；与本轮改动无关，但会挡住「ctest 全绿」的说法，需 lead 决定
  是否本轮顺带修/另立一轮。

### 21.7 复现命令

```bash
# 0) 两个独立 worktree（本轮分支 + 同一提交的基线）；不碰 build/lead
git -C /src/luo-proj/pyadamas worktree add -b p30-buildrt /src/luo-proj/.wt/p30-buildrt 5c8db9dd
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p30-base 5c8db9dd

# 1) 同窗口配对 clean build（2 轮；ccache 关、J=8）
for r in 1 2; do
  rm -rf /tmp/rt22/base /tmp/rt22/new
  cmake -S /src/luo-proj/.wt/p30-base    -B /tmp/rt22/base -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
  cmake -S /src/luo-proj/.wt/p30-buildrt -B /tmp/rt22/new  -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
  /usr/bin/time -f 'base wall=%e user=%U sys=%S' -o /tmp/rt22/base.time.$r cmake --build /tmp/rt22/base -j8 &
  /usr/bin/time -f 'new  wall=%e user=%U sys=%S' -o /tmp/rt22/new.time.$r  cmake --build /tmp/rt22/new  -j8 &
  wait; cat /tmp/rt22/base.time.$r /tmp/rt22/new.time.$r
done
# 构建构成：.ninja_log 每条边 end-start 求和，同一 output 的绝对/相对双记录归一化去重后按类目累计（同 §20.2 口径）

# 2) 默认构建图（无变体边）与回退开关
grep -m1 '^build all: phony' /tmp/rt22/new/build.ninja      # 不含 pyadamas_rt_asan/_debug
cmake -S /src/luo-proj/.wt/p30-buildrt -B /tmp/rt22/new -DPYADAMAS_RT_VARIANTS_ALL=ON   # 恢复 R21 行为（all 多出 pyadamas_rt_variants）

# 3) 一键 ASan / canary（自动补构建）
PYADAMAS_TEST_FILTER='51[67]*' PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 \
  bash tests/run_tests.sh /tmp/rt22/new /tmp/rt22/new/pyadamas
PYADAMAS_TEST_FILTER='520_*' PYADAMAS_CANARY=1 PYADAMAS_TEST_JOBS=8 \
  bash tests/run_tests.sh /tmp/rt22/new /tmp/rt22/new/pyadamas

# 4) ctest（含 progcache fixture；先删 rt_asan.o 可验证自动补建）
rm -f /tmp/rt22/new/rt_asan.o && PYADAMAS_TEST_JOBS=16 ctest --test-dir /tmp/rt22/new --output-on-failure
```

## 22. R25：PCH 默认开评估（target_precompile_headers 自动失效）与 unity build 数据

### 22.1 背景与要回答的问题

R21（§20.5）复评：`PYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON` 在 `-O2` 无 `-g` 口径下
J=8 配对 clean build **墙钟 −3.3% / −4.9%**（两轮）、223 TU 合计 CPU·s −7.8% / −9.6%；
但默认仍 OFF，理由两条：项目头一改整份 `.gch` 失效；PCH 编译对 ccache 100% uncacheable、
与 ccache 互斥（§11.4/§16.1）。

R22（§21）把 ASan/debug 两个 runtime 变体从默认构建改成按需 target，默认 clean build 少
86 条独立 C 边（墙钟 −7%）。这改变了 PCH 的成本结构：PCH 是一条串行边，之前可以被那 86 条
独立边掩盖，现在没有了。本轮要回答：

1. CMake `target_precompile_headers` 是 target 属性、按依赖自动失效/重建 —— 是否不存在
   "手工 .gch 陈旧"问题，从而可以默认开 + `-DPYADAMAS_NO_PCH=ON` 回退？
2. 在 R24 构建图上重测 clean J=8 / J=5、增量（改 .cpp / 改头）、ccache 命中率影响。
3. 顺带测 `CMAKE_UNITY_BUILD` 的编译时间/吞吐（只给数据，不改默认）。

**测量环境**：worktree `/src/luo-proj/.wt/p33-compspeed3` @ `98a1d7b5`，私有构建目录
`/tmp/cs3/*`（**不碰 `build/lead`**）；GCC 15.2.0 / CMake 4.2.3 / Ninja 1.13.2，48 逻辑核。
口径：`-DCMAKE_BUILD_TYPE=Release`（= `-O2 -DNDEBUG`、无 `-g`）、`-DPYADAMAS_USE_CCACHE=OFF`、
**同窗口配对**（两档 `cmake --build ... -jN` 同时启动，每轮 `rm -rf` 后重新 configure）。
本轮多代理并行（R25），配对窗口 loadavg(1m) 在 9–64 间波动；绝对墙钟不可跨窗口比较，
所有相对差均来自同窗口配对。

### 22.2 自动失效/重建成立（问题 1 的工程前提）

- `PYADAMAS_PCH=ON` 时 `build.ninja` 里有 445 处 `cmake_pch` 引用（std-only 451 处）；
  `.gch` 边在 `.ninja_deps` 里登记了 **405 个依赖**
  （`ninja -t deps CMakeFiles/pyadamas.dir/cmake_pch.hxx.gch`），并且是 `-MD` depfile。
- 因此改动任何被 `pch_std.h`/`pch_project.h` 传递包含的头，ninja 都会先重建 `.gch`
  再重编依赖它的 TU —— **不存在手工 `.gch` 陈旧风险**，问题 1 的工程前提成立。
- `.gch` 体积：std+project **176.5 MB**、std-only 126.5 MB。

### 22.3 clean build J=8 配对（R25 窗口；loadavg 9→19）

表 22.1 r1：std + 高扇入项目头 PCH

| 档 | 墙钟 %e (s) | CPU user+sys (s) | `.ninja_log` 总 CPU·s | C++ TU 合计 CPU·s | PCH 边 |
|---|---|---|---|---|---|
| A 默认（PCH OFF） | 161.32 | 1399.4 | 1252.8 | 1189.6 | — |
| B std+project PCH | **160.52** | 1273.2 | 1128.4 | 1042.9 | 21.5 s |
| **Δ** | **−0.5%** | −9.0% | −9.9% | **−12.3%** | |

- 两档 `pyadamas` 体积同为 10,107,632 B；对 12 基准 `asm -O2` 的 sha256 **12/12 逐字节相同**
  （PCH 只改构建方式，不改生成码）。
- **为什么墙钟中性**：PCH 边串行（21.5 s），`.ninja_log` 显示它几乎没被别的边掩盖 ——
  PCH 窗口（6.6–28.2 s）内只有 win64 归档（24.6 s）和 3 个 `SKIP_PRECOMPILE_HEADERS`
  的 cdecl TU 能跑，其余 220 个 TU 全部等 PCH（首个普通 TU 28.2 s 才开始）。墙钟 ≈ PCH 边 +
  剩余工作量/8 ⇒ (146.7 CPU·s 节省)/8 = 18.3 s 被 21.5 s 串行边抵消。
- **与 R21 的差异**：R21 的 −3.3%/−4.9% 本轮没有复现。机制上：R22 去掉的 86 条 runtime 变体
  C 边正是过去能在 PCH 窗口里填空的独立工作，现在构建图里只剩 win64 一条长边。
  **R21 的收益依赖的"掩盖条件"已被 R22 移除。**

表 22.2 r2：std-only PCH（loadavg 19→33）

| 档 | 墙钟 %e (s) | CPU (s) | C++ TU CPU·s | PCH 边 |
|---|---|---|---|---|
| A 默认 | 315.74 | 2546.6 | 2386.2 | — |
| B std-only PCH | 334.80 | 2613.3 | 2432.3 | 21.3 s |
| **Δ** | **+6.0%** | +2.6% | +1.9% | |

→ **std-only PCH 明确负收益**：R9/R10/R12 头文件卫生之后单预编译 std 头已无语法收益
（与 §15.1 一致），只剩 PCH 构建成本。不能作为"无害默认"。

### 22.4 clean build J=5 配对（loadavg 28→40）

表 22.3：std + 高扇入项目头 PCH

| 档 | 墙钟 %e (s) | CPU (s) | `.ninja_log` 总 CPU·s | C++ TU CPU·s | PCH 边 |
|---|---|---|---|---|---|
| A 默认 | 437.14 | 2339.1 | 2173.6 | 2094.9 | — |
| B std+project PCH | **431.69** | 2240.0 | 2071.8 | 1960.8 | 31.0 s |
| **Δ** | **−1.2%** | −4.2% | −4.7% | **−6.4%** | |

- TU 节省 134.1 CPU·s ÷ 5 = 26.8 s，PCH 串行边在负载下 **31.0 s** → 仍不赚；
  实测 −5.4 s 来自尾部调度（PCH 相同时长的另一份证据：solo 实测 9.1 s@load 18 / 23.0 s@load 33）。
- 汇总：**J=8 −0.5%、J=5 −1.2%，均判"中性偏负"**；PCH 的墙钟收益对 PCH 边实际时长极其敏感，
  多租户负载下无法稳定为正。

### 22.5 增量（PCH OFF vs std+project PCH；r1 的两个已构建目录，ccache OFF，交替轮转）

| 场景 | 无 PCH | PCH | Δ |
|---|---|---|---|
| `touch src/main.cpp`（1 TU + 链接；2 轮） | 10.44 / 9.41 s | 9.10 / 8.12 s | **≈ −13%** |
| `touch src/backend/impl.h`（非 PCH 头） | 25.51 s | 27.13 s | +6.3%（loadavg 38，方向不明） |
| `touch src/common/token.h`（在 PCH 项目头内；220 TU 重编） | 170.60 s / 3840 CPU·s | 187.86 s / 3756 CPU·s | **+10.1% 墙钟（CPU −2.2%）** |

- 单 .cpp 编辑 PCH 更快（单 TU 语法收益）；**改一个 PCH 项目头 = PCH 重编 + 全量 TU 重编，
  增量 +10%**（220 个 TU 每个都要吃新 PCH）。注意这不是"陈旧"问题（§22.2 会自动重建），
  是"失效粒度"问题。
- std-only PCH 不会因项目头失效，但其 clean/增量收益都已被表 22.2 否定。

### 22.6 unity build（`CMAKE_UNITY_BUILD`；只给数据、不改默认）

- 默认 batch size 8：223 个 TU → 28 个 `Unity/*.cxx`。直接配置构建**失败**：
  - `src/cimport/cdecl_internal.h` 的 `struct Tok` 与 `common/token.h` 的 `enum class Tok`
    同名（平时靠独立 TU 隔离），合并后单批 **284 处 error**（`unity_27_cxx.cxx`）。
  - 本轮已在 `CMakeLists.txt` 用 `SKIP_UNITY_BUILD_INCLUSION` 排除
    `cdecl.cpp/cdecl_parse.cpp/cdecl_eval.cpp`（与 PCH 的 `SKIP_PRECOMPILE_HEADERS` 同一组文件；
    仅 `CMAKE_UNITY_BUILD=ON` 生效，默认构建 0 影响，见 §22.8）。
  - 排除后继续构建，又出现**匿名命名空间辅助函数重名**：`src/opt/dict_fuse.cpp` 的
    `optdetail::{anonymous}::is_rt/same_slot` 与同批其它 TU 重定义
    （`redefinition of ...` + `-Werror=unused-function`，`unity_17_cxx.cxx`）。
- 结论：**当前源码结构不兼容 unity build**（匿名命名空间/file-local 符号未做全局去重），
  要取得时间数据需要一轮"符号去重/改名"工程，本轮未做；未取得可比的墙钟/吞吐数据
  （首轮失败时 108 s 完成 61/85 条边，与完整基线 293.52 s 不可比，仅记录）。
- 副产物数据：非 unity 的 J=8 clean build（u-off，loadavg ~40）墙钟 293.52 s /
  C++ TU 2127.6 CPU·s —— 同一份源码在本轮高负载窗口比 r1 慢 ~1.8×，再次说明绝对墙钟
  不可跨窗口比较。

### 22.7 ccache 交互（本轮实测，关键风险）

- ccache 4.12.3（`direct_mode` 默认开），项目默认自动探测并启用（`PYADAMAS_USE_CCACHE=ON`）。
- **PCH 编译自身不可缓存**：每次 clean build 都重编（`ccache -s` 记 Uncacheable；
  solo 9.1 s@load 18、23.0 s@load 33）。
- **使用 PCH 的 TU 默认也不可缓存**：ccache debug log 给出
  `Detected use of precompiled header ... You have to specify "time_macros" sloppiness when
  using precompiled headers ... Disabling direct mode ... Result: could_not_use_precompiled_header`，
  `ccache -s` 归入 "Could not use precompiled header"（0 命中）。
- 设 `CCACHE_SLOPPINESS=time_macros`（或 `pch_defines,time_macros`）后 TU 恢复可缓存：
  删对象重编命中（**0.05 s/次，与无 PCH 命中相同**；首次 PCH 命中 0.63 s 一次性开销）。
  `src/`+`runtime/` 无 `__DATE__/__TIME__/__TIMESTAMP__`（grep 0 命中），所以当前无实际风险；
  但它需要在用户 ccache 配置或 CMake launcher（`cmake -E env CCACHE_SLOPPINESS=... ccache`）里
  **全局**设置，且一旦将来用到时间宏会静默命中旧产物。
- **净效应**：PCH 默认开会把 "warm ccache clean 重建" 从全命中变成
  (a) 不配 sloppiness：全部 TU 重编（灾难）；(b) 配 sloppiness：多一次不可缓存的 PCH 构建
  （+9~23 s）。与 §2.6 的 "ccache warm clean 重建 13×" 收益直接冲突。

### 22.8 决策：默认保持 OFF（负结论）

问题 1 的工程前提成立（自动失效/重建，无陈旧 `.gch`），但**默认开 PCH 在当前构建图/多租户
窗口下不干净**：

1. clean J=8 墙钟 **−0.5%**（中性），J=5 **−1.2%**；TU CPU −12.3%/−6.4% 被 PCH 串行边
   （21.5/31.0 s）吃掉。R21 的 −3.3/−4.9% 依赖的"其它独立边掩盖 PCH 窗口"条件已被 R22 移除，
   故**不复现**。
2. std-only PCH 明确 +6.0% 墙钟（负收益），不能作为"安全默认"。
3. 改 PCH 项目头（`pch_project.h` 的 16 个高扇入项目头之一）增量 +10.1%。
4. ccache 默认配置下 TU 不可缓存；要工作需全局 sloppiness（有隐患），且 PCH 构建永远不可缓存。

→ **不默认开；不引入 `-DPYADAMAS_NO_PCH`**（没有默认开，回退开关无意义）。PCH 继续留在
显式 profile：`release-pch` / `tools/build_pch.sh`（冷构建/CI、`-j≤8`）。

若未来要翻正，需要以下至少两项（本轮未做）：

- **让 PCH 边与 runtime C 重叠**：现在所有 TU 和 PCH 都是
  `add_dependencies(pyadamas pyadamas_rt)` 的 order-only 依赖，PCH 必须等 `rt.o` 建完
  （实测 PCH 边 6.6 s 才开始）；去掉该 target 级依赖后 PCH 可提前到 t≈0，理论上 J=8
  墙钟 −4~5%。代价：`cmake --build --target pyadamas` 不再顺带构建 `rt.o`
  （仓库脚本无此用法，但属语义变化，需单独评估）。
- **ccache 共存**：launcher 统一注入 `CCACHE_SLOPPINESS=time_macros`（或文档强制）+
  `tests/check_size.sh` 守卫禁 `__DATE__/__TIME__`。
- 或"只在 ccache 关时默认开 PCH"（条件默认，配置面更复杂）。

### 22.9 落地

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `CMakeLists.txt` | unity 实验：3 个 cdecl TU `SKIP_UNITY_BUILD_INCLUSION`（仅 `CMAKE_UNITY_BUILD=ON` 生效） | 无（默认 configure 的 268 条编译命令与基线归一化后逐条相同；`build all` 依赖相同；`cmake_pch` 引用仍为 0） |
| `docs/compile-speed.md` | 新增 §22（本节） | 无 |

回退：revert 单个 commit。PCH 默认值未改，`PYADAMAS_PCH/PYADAMAS_PCH_PROJECT` 语义不变。

### 22.10 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p33-compspeed3 /src/luo-proj/.wt/p33-compspeed3 98a1d7b5

# 1) 同窗口配对 clean build（J=8 / J=5；每轮 rm -rf + 重新 configure，ccache 关）
rm -rf /tmp/cs3/off /tmp/cs3/pch
cmake -S . -B /tmp/cs3/off -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
cmake -S . -B /tmp/cs3/pch -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF \
      -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON
/usr/bin/time -f 'off %e %U %S' -o /tmp/cs3/off.t cmake --build /tmp/cs3/off -j8 &
/usr/bin/time -f 'pch %e %U %S' -o /tmp/cs3/pch.t cmake --build /tmp/cs3/pch -j8 &
wait
# 归因：.ninja_log 里 cmake_pch 边的 start/end 与同期 win64/cdecl 边的重叠（见 §22.3 读法）

# 2) 自动失效验证
ninja -C /tmp/cs3/pch -t deps CMakeFiles/pyadamas.dir/cmake_pch.hxx.gch | head -3   # 405 deps

# 3) 增量：touch 单个 .cpp / 非 PCH 头 / PCH 项目头，分别计时
touch src/main.cpp       && time ninja -C /tmp/cs3/off && time ninja -C /tmp/cs3/pch
touch src/backend/impl.h && time ninja -C /tmp/cs3/off && time ninja -C /tmp/cs3/pch
touch src/common/token.h && time ninja -C /tmp/cs3/off && time ninja -C /tmp/cs3/pch

# 4) ccache 归因（独立小缓存目录，别污染日常缓存）
export CCACHE_DIR=/tmp/cs3/cc-cache
CCACHE_DEBUG=1 CCACHE_DEBUGDIR=/tmp/cs3/ccdbg \
  ninja -C /tmp/cs3/cc-pch CMakeFiles/pyadamas.dir/src/ir/version.cpp.o
grep -E 'precompiled header|sloppiness|could_not_use' /tmp/cs3/ccdbg/**/*.log
CCACHE_SLOPPINESS=time_macros \
  ninja -C /tmp/cs3/cc-pch CMakeFiles/pyadamas.dir/src/ir/version.cpp.o   # 删 .o 后应命中

# 5) unity：默认配置直接构建失败；本分支加了 3 个 cdecl TU 的 SKIP_UNITY_BUILD_INCLUSION
cmake -S . -B /tmp/cs3/unity -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DPYADAMAS_USE_CCACHE=OFF -DCMAKE_UNITY_BUILD=ON
cmake --build /tmp/cs3/unity -j8   # 仍会因 opt/dict_fuse.cpp 匿名命名空间重名失败
```

## 23. R34：`opt/intloop_bce.cpp` 按职责拆 3 TU（组织 + 编译时间复测）

### 23.1 拆分与行为不变性

R33 遗留：`src/opt/intloop_bce.cpp` 2715 行，是 `tests/check_size.sh` 的 `ALLOW_FILES` 里唯一
超限文件（1200 行硬限）。R34 纯搬移拆成 3 个 TU + 1 个内部头，`ALLOW_FILES` 清空（清单只删不加）：

| 文件 | 行数 | 职责 |
|---|---|---|
| `src/opt/intloop_bce.cpp` | 1141 | 配置谓词 / CFG 与循环体白名单分析 / R22 while BCE / R33 双 IV BCE / 版本化入口驱动 |
| `src/opt/intloop_bce_ilv.cpp` | 1175 | bit1 ILV：仿射 IV 版本化 `version_bounds_affine_loop`（含 R2b 扩展） |
| `src/opt/intloop_bce_guard.cpp` | 468 | 守卫特化克隆（`PYADAMAS_GUARD_SPEC` / `_ENTRY`）的分析与发射 |
| `src/opt/intloop_bce_detail.h` | 85 | 跨 TU 内部类型（`IlCfg`/`IlDef`/`Check`/`IlvGuardSpec`）与声明 |

拆分点：`version_bounds_affine_loop` 的「守卫分析」（插入守卫块之前）与「克隆体发射」
（守卫/克隆块插入之后）各自独立成函数搬到 `intloop_bce_guard.cpp`；其余（CFG/仿射匹配/
守卫计算/块改写）原样留在 ILV TU。**没有改判据、顺序或开关默认值**。

行为零变化（逐字节）证据：

- 12 基准（`bench/compare`）+ 6 realistic（`bench/realistic`）：`pyadamas asm -O2` 输出 **18/18 逐字节相同**；
- 抽样 6 个 `build --rebuild -O2` 可执行文件 sha256 相同（binary_trees / fannkuch / nqueens / matmul / wordfreq / fib）；
- 3 组开关分支 ×12 基准 = **36/36 asm 逐字节相同**：`PYADAMAS_BCE=1`（R2b 扩展路径）、
  `PYADAMAS_GUARD_SPEC_ENTRY=1`（第二入口路径）、`PYADAMAS_ILV_GUARD_V2=0`（旧 SLIM 缓存路径）；
- `bash tests/check_size.sh` 通过（`ALLOW_FILES` 已清空）。

### 23.2 编译时间复测（同机、`-j8`、Release -O2 无 -g、ccache 关，每轮 rm -rf + reconfigure）

clean build（交替测；多租户负载见注记）：

| 轮 | 改前 b80de472 | 改后（拆分） | 变化 | 1min 负载（前→后） |
|---|---|---|---|---|
| R1（先 base 后 split） | 137.21 s | **134.49 s** | **−2.0%** | 11.0→11.2 / 11.2→10.6 |
| R2（先 split 后 base） | 146.05 s | 157.33 s | +7.7%（方向相反，噪声） | split 轮 5.0→15.4 爬升 / base 轮 15.4→12.8 回落 |

`.ninja_log` 逐 TU 合计（R1 同窗口冷构建；229 → 231 个 C++ TU）：

| 口径 | 改前 | 改后 | 变化 |
|---|---|---|---|
| C++ TU 合计 | 1017.3 s | 996.6 s | −2.0% |
| 全部构建边合计 | 1101.4 s | 1079.8 s | −2.0% |
| 本 pass（`intloop_bce*`） | 9.69 s（1 TU） | 12.94 s（3 TU：main 4.09 + ilv 5.08 + guard 3.77） | **+33.6%** |

解释：多租户下 clean build 噪声很大——两轮方向相反（R1 −2.0%、R2 +7.7%），且未改动的
229 个 TU 逐 TU 时长中位比值 R1=0.997、R2=1.006（≈1，无系统方向）；R2 的 `.ninja_log`
合计 +8.7% 与 split 轮内负载从 5.0 爬到 15.4 一致。**可归因于本次拆分的成本 =
本 pass +3.24 CPU·s ≈ 全量 C++ 编译的 +0.3%**，墙钟被 3 个新 TU 的并行摊掉。
与 §16.3 的判负结论一致：拆 TU 不是 clean build 提速手段，本轮目标是文件规模回落 +
变更局部性；clean build 判定为**中性**（不声称提速，也不把 +7.7% 当真实回退——
其轮内负载不对等）。

增量（真实内容改动 → ccache miss；同窗口交替）：

| 改动 | 改前 | 改后 | 变化 |
|---|---|---|---|
| 本 pass 单点改动（wall） | 9.39 s（9.35 / 9.39 / 9.50） | main 4.59 s / ilv 5.36 s / guard 4.25 s | **−51% / −43% / −55%** |
| 同上（仅编译 TU，.ninja_log） | 8.95 s | 4.05 / 4.82 / 3.72 s | −55% / −46% / −58% |
| 纯注释/空白改动（ccache 预处理模式命中） | 0.77 / 0.74 s | 0.76 / 0.76 / 0.75 s | 中性（只剩链接） |

ccache warm（`ninja -t clean` 后全命中重建，×2 轮）：改前 **1.51 / 1.51 s**，改后
**1.51 / 1.48 s** —— 由链接（~1.4 s）与 ninja 开销决定，中性（拆出的新 TU 在 warm 轮同样命中）。

### 23.3 结论

- 组织：单文件 2715 → 最大 1175 行（全部 ≤1200 硬限），`ALLOW_FILES` 清空；
- 变更局部性（真实收益）：改本 pass 的单点增量从 ~9.4 s 降到 **4.3–5.4 s（−43%～−55%）**；
- clean build：**中性**（两轮 −2.0% / +7.7%，方向相反；未改 TU 逐 TU 中位比值 ≈1），可归因成本 +0.3% CPU；不声称拆分带来 clean build 提速；
- ccache warm / 生成码 / 编译器吞吐：无变化（asm 18+36 组逐字节相同）。

### 23.4 复现命令

```bash
# 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p42-archsplit /src/luo-proj/.wt/p42-archsplit b80de472
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p42-archsplit-base b80de472

# clean A/B（每轮 rm -rf + configure；ccache 关，-j8）
cmake -S . -B build/m2 -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
/usr/bin/time -f '%e s' cmake --build build/m2 -j8

# asm 逐字节（默认 / PYADAMAS_BCE=1 / PYADAMAS_GUARD_SPEC_ENTRY=1 / PYADAMAS_ILV_GUARD_V2=0 四组）
/tmp/base-pyadamas asm -O2 bench/compare/nqueens.py > a.s
build/archsplit/pyadamas asm -O2 bench/compare/nqueens.py > b.s && cmp a.s b.s

# 增量（真实内容改动；wall 与 .ninja_log 的 TU 时长都记）
printf '\ninline int probe_x() { return 1; }\n' >> src/opt/intloop_bce_ilv.cpp
time cmake --build build/archsplit -j8
```

## 24. R36：构建速度基线复测、PCH/LINK_DEPENDS 复评与 ccache 配置落地

测量环境（**多租户**，所有数字带窗口负载注记；绝对墙钟不可跨窗口比较）：

- 源码：独立 worktree `/src/luo-proj/.wt/p44-speed1` @ `b4afde0f`（R35 合并基线），
  **不碰 `build/lead`**；基线对照树 `/src/luo-proj/.wt/p44-speed1-base` @ `b4afde0f`（detached）；
- 工具链：GCC 15.2.0、CMake 4.2.3、Ninja 1.13.2、ccache 4.12.3；48 逻辑核；
- 构建：私有目录 `build/{solo-base,solo-j16,solo-j32,u-off,u-pch,p-off,p-pch,s1-off,s1-on}`，
  `-DCMAKE_BUILD_TYPE=Release`（= `-O2 -DNDEBUG`、无 `-g`），`-j8`（J 缩放一节除外），
  ccache 按表格「关/开」；冷构建每轮 `rm -rf` 后重新 configure；
- 数据源：`/usr/bin/time -f 'wall=%e user=%U sys=%S'` + `.ninja_log`（每边 start/end，
  同一 output 取最后一次；相对/绝对路径双记录先按 basename 去重）。

### 24.1 基线：clean / warm / 单点增量

clean build（ccache 关，solo，窗口 1min load ≈12）：

| 口径 | 墙钟 | user+sys CPU·s | C++ TU 合计 CPU·s | 备注 |
|---|---|---|---|---|
| clean build J=8 | **137.70 s** | 1137.8 | 1020.6（231 TU） | 中位 4.14 s、p90 7.46 s、Top10 占 21.2% |

Top10 重 TU（秒）：`typecheck/call_method` 15.16、`lower/method` 13.98、
`typecheck/builtin_sigs` 12.64、`lower/module/import` 11.13、`main` 10.90、
`driver/modules` 9.68、`typecheck/call_method_table` 9.47、`typecheck/typecheck` 9.29、
`driver/check` 9.27、`driver/build_units` 9.07。
构建阶段：runtime C（42 边 + `ld -r`）0.04→4.58 s，首个 C++ TU 4.64 s 才开始——
rt 阶段串行占墙钟 **3.3%**（见 §24.3）。

ccache（仓库默认 `PYADAMAS_USE_CCACHE=ON`）：

| 口径 | 墙钟 | 说明 |
|---|---|---|
| clean build ccache ON（冷，同窗口配对） | 429.79 s（OFF 428.02 s，**+0.4%**） | 高负载窗口 load 49–78，276 次 miss：CPU +1.3%（哈希开销），冷构建无实质惩罚 |
| warm clean（`ninja -t clean` 后全命中，tmpfs 缓存） | **1.55 s / 1.79 s** | load 6.5 / 9.4；≈ 137.7 s 的 1/75–1/90，只剩链接 |
| warm clean（磁盘缓存 `hard_link=false` / `true`） | 1.54 s / **1.49 s** | 缓存 21 MB（276 对象、compression=true） |
| 纯注释改动（ccache 命中） | **0.79 s** | 对照 ccache 关：3.61 s（重编 1 TU + 链接） |
| 真实内容改动·中位 TU（`opt/cse.cpp`） | 3.76 s（ccache miss）/ 3.58 s（ccache 关） | TU 本身 3.24 / 3.02 s，链接 ~0.5 s |
| 真实内容改动·热 TU（`typecheck/call_method.cpp`） | **14.18 s** | TU 本身 13.67 s |

**J 缩放**（同源码、ccache 关、各 J 独立新目录；多租户窗口 load 见注记）：

| J | 墙钟 | user+sys CPU·s | C++ TU 合计 CPU·s | 窗口 1min load |
|---|---|---|---|---|
| 8 | 137.70 s | 1137.8 | 1020.6 | ~12 |
| 16 | **100.78 s（−26.8%）** | 1581.5（+39%） | 1448.3 | 7.0→19.4 |
| 32 | **89.22 s（−35.2%）** | 2749.3（+142%） | 2536.8 | 19.4→33.3 |

读法：单 TU 的 `.ninja_log` 时长随 J 明显膨胀（内存带宽/HT 争抢），所以墙钟收益递减、
CPU 成本陡增。共享多租户机建议 J ≤ 本进程可用核数；CI 独占 runner 才用 J=nproc。
（本轮未改任何脚本的默认 J。）

### 24.2 PCH 复评：头文件结构变化后**仍未翻正**（默认继续 OFF）

口径：4 路同窗口（`u-off`/`u-pch`/`p-off`/`p-pch` 同时 `-j8` 启动，ccache 关；窗口 load 4.5→33），
`u-*` = 基线树，`p-*` = LINK_DEPENDS 实验树（§24.3）；PCH = `-DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON`：

| 档 | 墙钟 | user+sys CPU·s | C++ TU 合计 CPU·s | PCH 边（时长@起始） |
|---|---|---|---|---|
| u-off 基线 | 303.13 s | 2562.9 | 2280.7 | — |
| u-pch | 306.74 s（**+1.2%**） | 2441.9（−4.7%） | 2130.1（−6.6%） | 30.05 s @ 9.10 s |
| p-pch | 305.43 s | 2439.9 | 2126.7 | 32.58 s @ 4.26 s |

- TU CPU 仍降 6.6%（与 §20.5 的 −7.8%~−9.6% 同方向），但 **PCH 单条串行边 30 s**
  在 J=8 下吃不掉：静默窗口的 rt 阶段只有 4.5 s，可掩盖的并行窗口就这么大；
  四路窗口里 PCH 档墙钟仍 +1.2%（与 R25 §22.3 的 −0.5% 属同一噪声带）。
- 结论：**默认继续 OFF**（与 §22.8 一致，头文件结构变化未改变判定）；`release-pch` /
  `tools/build_pch.sh` 仍是显式冷构建 profile。PCH + ccache 的互斥结论也不变
  （默认配置下 PCH TU 不可缓存，见 §22.7；不要为它开全局 sloppiness）。

### 24.3 LINK_DEPENDS 解耦 rt 阶段：负结论（未采用）

现状：`add_dependencies(pyadamas pyadamas_rt)` 被 Ninja 展开成
`cmake_object_order_depends_target_pyadamas`（phony `|| pyadamas_rt`），
被 pyadamas 的**全部 231 条编译边** order-only 引用 → clean build 必须先串行编完
42 个 runtime C 部件 + `ld -r`，第一个 C++ TU 才能开始（§24.1：rt 阶段 4.5 s）。

实验：把该 target 级依赖换成 `set_target_properties(pyadamas PROPERTIES LINK_DEPENDS "${PYADAMAS_RT_OBJ}")`
（只让链接边等 rt.o；`--target pyadamas` 语义保留），生成图验证：链接边 `| rt.o`、
编译边不再等 rt。结果（4 路同窗口）：

| 档 | 墙钟 | user+sys CPU·s | 首个 C++ TU 起始 | 尾部 |
|---|---|---|---|---|
| u-off（基线） | **303.13 s** | 2562.9 | 9.03 s | 链接 302.51→303.11 s |
| p-off（LINK_DEPENDS） | **313.17 s（+3.3%）** | 2492.7（−2.7%） | 4.06 s | rt 尾部（`rt_win64_full.a`）301.08→313.14 s |

解耦本身成立（首 TU 提前 ~5 s），但墙钟没有变快反而略负：J=8 的 clean build 是**吞吐受限**
（总 CPU 1137.8 / 8 ≈ 142 s ≈ 静默墙钟 137.7 s），阶段顺序不改变总工作量；而 Ninja 把
低优先级 rt 边排到尾部，win64 归档的尾部串行（~12 s）又加回墙钟。**不采用**（实验代码已
revert，未进本分支）。若未来 PCH 的串行边缩短到 rt 阶段量级，可再评。

### 24.4 ccache 配置与 CI（本轮落地）

- 参数建议（`tools/ccache_setup.sh --apply` 写入）：`max_size=20G`（历史 5 G 曾 99.7% 满）、
  `compression=true`（276 个对象只占 21 MB）、`hard_link=true`（同文件系统命中走硬链接，
  实测 1.49 vs 1.54 s；跨文件系统 ccache 自动回退复制）、`inode_cache=true`（默认）。
- **跨 worktree / CI 路径归一化**：`CCACHE_BASEDIR=<checkout 根>` + `CCACHE_NOHASHDIR=1`。
  单 TU 实测（两个不同 worktree、同一提交）：A 路径填充缓存后，B 路径命中
  `preprocessed_cache_hit`；不加这两个变量则 miss（direct mode 跨路径不命中是预期，
  preprocessed 命中仍有价值）。共享缓存目录现为 5.1 GB / 67614 次缓存调用 / 命中率 7.05%
  （多 agent 多 worktree 并存、路径未归一化 → 大量可避免的 miss）。
- 工具：`tools/ccache_setup.sh`（体检 / `--apply` / `--stats` / `--env [github]`）。
  `--env` 供多 worktree 与 CI 使用，`--env github` 直接给 `actions/cache@v4` 片段。
  现状 `.github/workflows/release.yml` 只有 tag 触发的一次性构建（ubuntu-latest），未接 ccache；
  将来加 test workflow 时按该片段接。
- 日常使用不变：默认构建自动探测 ccache；真实源码改动的增量无收益（miss），
  warm clean/切分支/worktree 初始化才是收益场景。

### 24.5 落地清单 / 回退

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `tools/ccache_setup.sh` | 新增：ccache 配置/体检/CI 环境输出 | 无（脚本不参与构建） |
| `tools/README.md` | 登记新脚本 | 无 |
| `docs/compile-speed.md` | 新增 §24（本节） | 无 |

**未改 `CMakeLists.txt`、未改默认 PCH/J/版本号/CHANGELOG**；回退 = revert 单个 commit。

### 24.6 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p44-speed1 /src/luo-proj/.wt/p44-speed1 b4afde0f
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p44-speed1-base b4afde0f

# 1) 基线 clean build（ccache 关；每轮 rm -rf + configure）
cmake -S . -B build/solo-base -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
/usr/bin/time -f 'wall=%e user=%U sys=%S' cmake --build build/solo-base -j8

# 2) J 缩放：同命令换 -j16 / -j32 与新 build 目录

# 3) ccache：冷构建（填充）→ ninja -t clean → warm 重建
CCACHE_DIR=/tmp/p44s1/ccache cmake -S . -B build/s1-on -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=ON
CCACHE_DIR=/tmp/p44s1/ccache cmake --build build/s1-on -j8          # cold
(cd build/s1-on && ninja -t clean) && CCACHE_DIR=/tmp/p44s1/ccache \
  /usr/bin/time -f 'wall=%e' cmake --build build/s1-on -j8          # warm

# 4) PCH 同窗口四路（A/B 同时启动；ccache 关）
cmake -S . -B build/u-pch -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF \
  -DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON
# u-off / p-off / p-pch 同法；四条 cmake --build -j8 同时 &，等全部结束

# 5) 跨 worktree ccache（路径归一化）单 TU 验证
ccache --print-stats | grep -E '^(direct|preprocessed)_cache_(hit|miss)'
# A 树同一编译命令跑两次（第二次 direct hit）；把命令里的 A 根替换成 B 根后
# 加 CCACHE_BASEDIR=$B CCACHE_NOHASHDIR=1 跑 → preprocessed_cache_hit +1

# 6) ccache 体检 / 配置 / CI 片段
bash tools/ccache_setup.sh
bash tools/ccache_setup.sh --apply
bash tools/ccache_setup.sh --env github
```

### 24.7 未做 / 风险

- PCH 未测 J>8 与「LINK_DEPENDS + PCH 同时开」的干净配对（四路窗口只能给方向）；
  PCH 默认仍 OFF，无默认行为变化。
- `CCACHE_BASEDIR` 只做了单 TU 跨路径验证，未做整次 clean build 的跨 worktree 命中率实测；
  CI 片段未在真实 GitHub runner 上跑过。
- ccache 统计来自本机共享缓存目录（含其他 agent 的构建），只作量级参考。
- `-ftime-report` 热点复核未做：§20.3 的「语法 41.3% / opt+gen 54.3% / 模板实例化 20.9%」是最近一次全量测量，本轮未重跑（未发现低成本缓解候选）。
- 未跑 full/difftest：本轮只改 docs/tools（无 codegen/IR/runtime 改动，AGENTS §3/§4 判定不需要）；
  clean build 与基线逐字节等价性由「未改 CMakeLists/源码」结构性保证。

## 25. R37b：ccache 跨 worktree 共享（BASE_DIR wrapper 落地、direct hit 上限与负结论）

R36（§24.4）只做了**单 TU** 的 `CCACHE_BASEDIR` + `CCACHE_NOHASHDIR` 跨路径验证，
并给出假设：这两个变量能让整轮 clean build 在不同 worktree 之间命中。R37b 复核
（§25.1 诊断）发现：**该假设只对一半 TUs 成立**——跨 worktree 共享可以做到 95.7%
命中，但 **100% direct hit 结构上不可能**，强行做会得到内嵌错误绝对路径的编译器
二进制（缓存误命中）。本轮把安全的部分落地（`tools/ccache_wrapper.sh` + CMake
launcher 默认接线），并给出实测矩阵与治理建议。

测量环境（**多租户**，窗口 1min load 见每行注记；绝对墙钟不可跨窗口比较）：

- 源码：分支 worktree `/src/luo-proj/.wt/p46-ccache2` @ `d7933939`（= `a4d746d0` + 本
  节改动），**不碰 `build/lead`**；同内容对照 worktree `/src/luo-proj/.wt/p46-ccache2-fresh*`
  （`git worktree add` 同提交，路径不同）；不同 HEAD 对照 worktree
  `/src/luo-proj/.wt/p46-ccache2-head2` @ `a1596fda`（与 `a4d746d0` 有 13 个源文件差异）；
- 工具链同 §24：GCC 15.2.0、CMake 4.2.3、Ninja 1.13.2、ccache 4.12.3、48 逻辑核；
- 构建：私有目录 `build/w`（J=8/J=16 复用）、`build/off`（ccache 关）、`build/cold8` /
  `build/cold16`（ccache 开、私有空缓存），`-DCMAKE_BUILD_TYPE=Release`（`-O2 -DNDEBUG`、无 `-g`）；
- 缓存：共享目录 `/srv/dsh-dev/.cache/ccache`（默认；多 agent 共用）或私有目录
  `/tmp/cc2/ccache-*`（冷构建口径）；每次构建用 `CCACHE_STATSLOG` 单独统计本次 hit/miss；
- 数据源：`/usr/bin/time -f 'wall=%e user=%U sys=%S'` + `.ninja_log`；每行附构建时 load1。

### 25.1 命中率低的根因：命中输入里的绝对路径（`-D` 宏值）

起点（共享缓存在 2026-12-11 10:55 的 `ccache -s -v`，含其他 agent 的构建，只作量级参考）：

| 指标 | 数值 | 说明 |
|---|---|---|
| Cacheable calls | 68549 / 69485 | 98.65% |
| Hits | 4769（**6.96%**） | Direct 2999（命中里 62.9%）、Preprocessed 1770（37.1%） |
| Misses | 63780 | 93.04% |
| Uncacheable | 854 | PCH 432、unsupported option 284、编译失败 125、输出缺失 13 |
| 缓存大小 | 5.4 GB / 20 GB | 110242 个文件；`compression=true` 压缩比 3.99× |
| 配置 | `base_dir=`（空）、`hash_dir=true`、`compiler_check=mtime`、`hard_link=false`、`inode_cache=true` | 均为默认，未做路径归一化 |

诊断方法：`CCACHE_DEBUG=1` + `CCACHE_DEBUGDIR`，ccache 会在对象旁生成
`<obj>.<ts>.ccache-input-text`（COMMON / DIRECT MODE / PREPROCESSOR MODE 三段的可 diff
文本，见 ccache CACHE DEBUGGING）。取 4 个代表 TU（`main.cpp`、`typecheck/call_method.cpp`、
`opt/cse.cpp`、`lower/module/import.cpp`）在两个**同内容、不同路径**的 worktree（A 填充、B
查找，均 @ `a4d746d0`，build 目录都不叫同名）对比哈希输入：

- DIRECT MODE 段 A/B 差异**只有 7 行**，全部是编译命令里的 `-D` 宏值：

```text
-DPYADAMAS_MODCACHE_DIR="/<root>/build/<dir>/modcache"
-DPYADAMAS_RT_ASAN_OBJ="/<root>/build/<dir>/rt_asan.o"
-DPYADAMAS_RT_DEBUG_OBJ="/<root>/build/<dir>/rt_allocdbg.o"
-DPYADAMAS_RT_OBJ="/<root>/build/<dir>/rt.o"
-DPYADAMAS_RT_WIN64_FULL_OBJ="/<root>/build/<dir>/rt_win64_full.a"
-DPYADAMAS_RT_WIN64_MIN_OBJ="/<root>/build/<dir>/rt_win_min.o"
-DPYADAMAS_STDLIB_DIR="/<root>/stdlib"
```

  ccache 的 `base_dir` 只重写**路径类参数**（`-I`/`-MF`/`-c`/`-o` …；§25.2 的 wrapper 正是
  靠它把其它行归一化），**不重写 `-D` 宏值内部的绝对路径** → 这 7 行在 A/B 之间永远不同，
  直接模式哈希必然不同。**没有任何 `sloppiness` 组合能安全消除它**：唯一能强行忽略这 7 个
  参数的是 `ignore_options`，但那样会把 A 树编出的、内嵌 A 路径的对象发给 B 树，B 的编译
  器会在运行时去 A 的 build/modcache、A 的 stdlib 找文件——**缓存误命中**，禁止（见 §25.6）。
- 源文件 mtime/ctime/checkout 时间**不在哈希输入里**：A/B 文件 mtime 不同但 DIRECT 段没有
  对应差异（ccache manifest 用内容哈希；mtime 只用于快速判定是否重读文件），所以“不同
  worktree 的 checkout 时间不同”不是 miss 原因。
- PREPROCESSOR MODE 段：`main.cpp` 的预处理结果 A/B **逐字节相同**（这 7 个宏在该 TU 的
  预处理结果里没有展开）→ 预处理模式可命中；`typecheck/call_method.cpp` 有 1 行展开差异
  （`cimport/native_sigs.h:178` 的内联函数把 `PYADAMAS_STDLIB_DIR` 写进预处理结果）→ miss。

用 233 个 C++ TU（pyadamas target）逐 TU 在全量预处理输出里扫「非 `#` 行包含 worktree 绝对路径」：恰好
**12 个 TU** 的预处理结果内嵌绝对路径（其余 221 个不含）：

```text
driver/build.cpp  driver/build_cache.cpp  driver/link_win64.cpp  driver/modules.cpp
driver/util.cpp   lower/method/method.cpp  lower/method/method_cimport.cpp
lower/method/method_value.cpp  lower/module/import.cpp
typecheck/builtin_sigs.cpp  typecheck/call_method.cpp  typecheck/call_method_table.cpp
```

这 12 个 TU 也就是跨 worktree 时**必须 miss** 的集合（fail-closed）；其余 221 个 C++ TU
可以靠预处理模式安全命中。runtime 的 42 个 C TU 编译命令里没有 `-D` 路径宏，路径参数全部
被 `base_dir` 归一化 → 跨 worktree 可 **direct hit**。

**BASE_DIR / NOHASHDIR / SLOPPINESS 组合隔离实验**（每个组合独立空缓存；A 填充 → B 查找；
3 个调用：`main.cpp`（预处理可命中）、`call_method.cpp`（内嵌路径必 miss）、`runtime/rt_core.c`
（direct 可命中））：

| base_dir | NOHASHDIR | A 填充 | B：direct / preprocessed / miss | 结论 |
|---|---|---|---|---|
| 开 | 开 | 3 miss | 1 / 1 / 1 | 当前 wrapper 口径 |
| 开 | 关 | 3 miss | 1 / 1 / 1 | **无 -g 时 hash_dir 不进哈希**，与 NOHASHDIR 无关 |
| 关 | 开 | 3 miss | 0 / 0 / 3 | 缺 BASE_DIR 全部 miss |
| 关 | 关 | 3 miss | 0 / 0 / 3 | 缺 BASE_DIR 全部 miss |

读法：**`CCACHE_BASEDIR` 是跨 worktree 命中的必要且充分条件**；默认构建不带 `-g`，
`CCACHE_NOHASHDIR=1` 在本项目当前 flags 下没有可测差异（保留它作为 -g/PCH 变体与 CI 的
防御性默认；`hash_dir` 只在 debug info/`.gcno` 场景进入哈希）。`sloppiness` 不参与、也
不应参与跨路径命中（见上）。

### 25.2 wrapper 方案与 CMake 接线

`tools/ccache_wrapper.sh`（POSIX sh，~40 行）：给 ccache 补默认环境后 `exec ccache "$@"`，
不做别的：

| 变量 | 默认值 | 作用 |
|---|---|---|
| `CCACHE_BASEDIR` | 脚本所在 `tools/` 的上一级（仓库根）；可用 `PYADAMAS_CCACHE_BASEDIR` 覆盖 | 仓库内绝对路径归一化成 CWD 相对路径 |
| `CCACHE_NOHASHDIR` | `1` | 不把 CWD 并入哈希（默认构建无 -g） |
| `CCACHE_COMPRESS` | `true` | 压缩缓存（§25.5） |
| `CCACHE_COMPILERCHECK` | `content` | 按编译器内容而非 mtime 区分，换工具链/跨机器不误命中 |

用户已显式 export 的 `CCACHE_*` 优先（`: "${VAR:=默认}"` 语义）；仓库根用参数展开从
`$0` 推导（调用方是 CMake，传绝对路径），**不 fork 子进程**（`dirname`/子 shell 在 231 个 TU
上是可测开销）；CMakeLists.txt 的接线：

```cmake
if(PYADAMAS_USE_CCACHE)
  find_program(PYADAMAS_CCACHE_EXECUTABLE ccache)
  if(PYADAMAS_CCACHE_EXECUTABLE)
    set(PYADAMAS_CCACHE_LAUNCHER "${PYADAMAS_CCACHE_EXECUTABLE}")      # 回退：裸 ccache
    set(_pa_ccache_wrapper "${CMAKE_CURRENT_SOURCE_DIR}/tools/ccache_wrapper.sh")
    if(EXISTS "${_pa_ccache_wrapper}")
      set(PYADAMAS_CCACHE_LAUNCHER "${_pa_ccache_wrapper}")           # 默认：wrapper
    endif()
    set(CMAKE_C_COMPILER_LAUNCHER   "${PYADAMAS_CCACHE_LAUNCHER}")
    set(CMAKE_CXX_COMPILER_LAUNCHER "${PYADAMAS_CCACHE_LAUNCHER}")
  endif()
endif()
```

- `-DPYADAMAS_USE_CCACHE=OFF` 行为不变（不设 launcher）；ccache 未安装时自动退回直接编译；
  wrapper 不存在（旧 checkout 不完整）时退回裸 ccache，与 R36 行为一致。
- 运行期 C 的 `add_custom_command` 也走同一个 `CMAKE_C_COMPILER_LAUNCHER`（`PYADAMAS_RT_LAUNCHER`），
  runtime 42 个 C TU 因此同样吃到 BASE_DIR 归一化的 direct 跨 worktree 命中。
- 单元验证（`tools/ccache_wrapper.sh --show-config`，继承环境从 `$0` 推导仓库根）：

```text
(environment) base_dir = /src/luo-proj/.wt/p46-ccache2
(environment) compiler_check = content
(environment) compression = true
(environment) hash_dir = false
```

- 说明：`CCACHE_BASEDIR` 的重写结果是**相对 CWD** 的，所以跨 worktree 复用时 build 目录
  相对仓库根的**深度必须一致**（例如都用 `build/w`；A `build/w` → `B build/w` 的 `../src/x`
  相同）。不同深度只会 miss（安全），不会误命中。
- 现有 build 目录重配（`cmake -S . -B <dir>`）后 launcher/hash 口径变化：缓存键改变，
  下一次 clean build 会全量 miss 填一次新键；之后 warm clean 与 R36 相同（§25.4 实测）。

### 25.3 跨 worktree 实测：fill → 全新 worktree

口径：A 树（`/src/luo-proj/.wt/p46-ccache2`）用 wrapper 做一次 clean build 填充共享缓存
（J=16，`build/w`；本窗口 load1 6→34，墙钟 171.6 s，278 个缓存调用全 miss，压缩后 15 MB）；
然后对**同提交、不同路径**的新 worktree 各做一次 clean build（`git worktree add` 新建，
`build/w` 同深度，`-j16`，构建前只 `cmake` 配置、不计配置时间）：

| 样本 | 墙钟 | user+sys CPU·s | load1（起） | 命中 | direct / preprocessed / miss |
|---|---|---|---|---|---|
| fresh-wt2 | 25.58 s | 409.6 | 22.25 | **95.68%** | 45 / 221 / 12 |
| fresh-wt3 | 26.04 s | 341.3 | 22.53 | **95.68%** | 45 / 221 / 12 |
| fresh-wt4 | 34.72 s | 592.4 | 22.46 | **95.68%** | 45 / 221 / 12 |
| **中位** | **26.04 s** | 409.6 | ~22 | **95.68%** | 266 / 278 |

补充样本（更早、load5≈19–21）：21.94 s，命中明细相同。命中构成
（278 个可缓存调用 + 2 个不可缓存）：

- 45 个 **direct hit** = runtime 42 个 C TU + 3 个 C 测试 TU（C 命令里没有 `-D` 路径宏，
  路径参数被 BASE_DIR 归一化，跨 worktree 直接命中）；
- 221 个 **preprocessed hit** = 233 个 C++ TU 中除 12 个内嵌绝对路径者之外的全部；
- 12 个 miss = §25.1 的 12 个内嵌路径 TU（fail-closed，**必须**重编）。

新 worktree 建好后**同目录第二次** clean build（wt2）：**1.44 s**、278/278 direct hit
——fresh worktree 的收益是一次性的，之后回落到与主树相同的 warm 口径。
补充（同一 checkout、**新 build 目录名**）：`build/lead` 从共享缓存首次构建 **12.62 s /
275（278）=98.92% 命中**（45 direct + 230 preprocessed，3 miss）。说明新 build 目录也能吃到
同树缓存；其中 3 个 miss 是预处理结果里展开了 build 目录路径（`PYADAMAS_RT_OBJ`/
`PYADAMAS_MODCACHE_DIR`）的 TU，跨 build 目录同样 fail-closed。

对照本轮 ccache 关的 clean build：J=16 中位 **98.96 s**、J=8 中位 **139.10 s**。
即新建同内容 worktree 的首次 clean build 相对冷构建：**−73.7%（3.8×）@J16、−81.3%
（5.3×）@J8**。目标「>90% 命中」达成；**目标「<10 s@J16」未达成**，原因可定量归因
（不是 ccache 命中本身慢）：

1. **12 个内嵌路径的热 TU 必须重编**：本轮 J=16 冷构建 `.ninja_log` 里这 12 条边的 wall
   合计 176.9 s（同窗口 load≈19），最慢 `typecheck/call_method.cpp` 30.6 s、
   `typecheck/builtin_sigs.cpp` 28.1 s、`typecheck/call_method_table.cpp` 18.3 s、
   `driver/modules.cpp` 17.7 s、`lower/method/method.cpp` 17.5 s。fresh worktree 即使其余
   全部命中，墙钟也由这几条决定（实测 26–35 s）。
2. **win64 全运行期静态库每次新 build 目录都要重跑**：`tools/build_win64_rt.sh` 用 mingw
   交叉编译 45 个 runtime 对象 + ar（没有接 ccache），本轮冷构建日志里该边 **19.9 s**。
   `ninja -t clean` 不清 `win64_rt/` 中间产物（不是 ninja 输出），所以**同 build 目录**
   warm clean 只要 1.4 s；但新 worktree/新 build 目录必须重跑这 ~20 s。R38b（§26）已把它
   接入 ccache：跨 build 目录/跨 worktree 45/45 direct hit，该边 0.24–0.48 s。
3. preprocessed 命中本身不贵：A 树 `CCACHE_NODIRECT=1` warm clean（278 个全 preprocessed
   命中）**4.60 s / 62 CPU·s**；fresh build 的 350–590 CPU·s 主要来自 12 个重编 TU +
   runtime/win64 边。

→ 要把 fresh worktree 首次 build 压到 <10 s，只能改 build 结构（把 7 个 `-D` 路径宏
局部化到用它们的 12 个 TU，让其余 221 个走 direct；并让 win64 runtime 交叉编译接缓存/
预生成）。这两项都超出「launcher 接线」范围，且第一项本质是把「编译期绝对路径」改成
可跨树复用的形态，交 lead 决策（§25.7）。**本轮不擅自改。**

**fail-closed 验证（不同内容/不同 HEAD 不得误命中）**：

| 场景 | 源内容 sha256 | 结果 | 说明 |
|---|---|---|---|
| 基线 A → 不同 HEAD worktree（`a1596fda`）`backend/block.cpp` | `637d0aa3…` → `b1990659…` 不同 | **preprocessed miss** | 内容不同必须 miss |
| 同上 `syntax/parser.cpp` | `ad92eee4…` 相同、头文件闭包未变 | preprocessed hit | 同内容安全复用 |
| 同上 `runtime/rt_core.c` | `d9a867e3…` 相同 | direct hit | runtime C 跨树 direct |
| B 树改 `typecheck/call_method.cpp`（加真实符号） | 内容改变 | **1 miss**（14.28 s） | 真实改动不走缓存 |
| 恢复该文件后重建 | 内容还原 | **1 direct hit**（0.55 s） | 无残留污染 |

注：`opt/cse.cpp` 源内容在两 HEAD 间相同但 `opt/detail.h` 变了，实测 **preprocessed miss**
——头文件内容参与哈希，也是 fail-closed 的正确行为。

### 25.4 实测矩阵（同机，3 次取中位；多租户窗口 load 随行注记）

| # | 口径 | 3 次 / 中位（s） | user+sys CPU·s（中位） | load1 起 | ccache 明细 |
|---|---|---|---|---|---|
| a1 | A 树 clean **ccache OFF** J=8 | 139.19 / 139.10 / 137.21 → **139.10** | 1076 | 20.2 / 13.1 / 12.7 | 关 |
| a2 | A 树 clean **ccache OFF** J=16 | 90.43 / 104.86 / 98.96 → **98.96** | 1466 | 13.6 / 21.5 / 25.9 | 关 |
| a3 | A 树 clean **ccache ON 冷填充** J=8（私有空缓存） | 153.97（单次） | 1265 | 26.0 | 278 miss |
| a4 | A 树 clean **ccache ON 冷填充** J=16（私有空缓存） | 115.81（单次） | 1802 | 13.9 | 278 miss |
| b1 | A 树 **warm clean** J=16（`ninja -t clean` 后全命中） | 1.46 / 1.42 / 1.42 → **1.42** | 7.3 | 18.6–19.6 | 278/278 direct |
| b2 | A 树 warm clean J=8 | 3.44（page cache 冷）/ **1.52** | 7.9 / 4.4 | 18.6 / 20.2 | 278/278 direct |
| c | fresh worktree 首次 clean build J=16 | 25.58 / 26.04 / 34.72 → **26.04** | 409.6 | 22.2–22.5 | 266/278 命中（45 direct + 221 preprocessed） |
| c2 | 同一 fresh worktree 第二次 clean build J=16 | **1.44** | 7.3 | 22.5 | 278/278 direct |
| d1 | 热 TU（`typecheck/call_method.cpp`）真实内容改动，ccache ON | 14.55 / 14.19 / 14.48 → **14.48** | 14.5 | 18.7–26.9 | 1 miss（重编+链接） |
| d2 | 同上，恢复原内容后重建 | **0.53** | 0.5 | 15.5 | 1/1 direct hit |
| d3 | 同上内容改动，ccache OFF（build/off） | **13.99**（单次） | 14.0 | ~15 | 关（仅对照增量开销） |
| e | 共享缓存全局统计 | 起点 6.96% → 本轮结束 10.43% | — | — | 见 §25.5 |

读法与限制：

- a3/a4 的 cold-fill 与 a1/a2 的 OFF 不在同一批窗口内（load 不同），**不能直接相减**
  得出「开 ccache 冷构建慢多少」。同窗口配对用 38 个 TU 直接对比（含全部 12 个内嵌路径
  TU）：`g++` 直编 24.83 s / 258.4 CPU·s vs ccache 冷 25.13 s / 268.5 CPU·s →
  **+1.2% 墙钟、+3.9% CPU**（含 wrapper 进程、编译器 content 哈希、-E 复核、压缩写缓存），
  与 R36 的「冷构建无实质惩罚」方向一致。
- b1/b2 是「同一 checkout、同一 build 目录」的 warm clean：wrapper 未破坏 R36 的 ~1.5 s 口径
  （J=8 1.52 s、J=16 1.42 s，均 100% direct）。b2 的 3.44 s 是首次构建后 page cache 冷的一次性现象。
- c 的墙钟受 12 个内嵌路径 TU + win64 交叉编译影响（§25.3），load 22–25 的窗口里 26 s 已是
  「ccache 侧全部命中」的下限附近；不要把 26 s 当作缓存效率指标（命中率 95.68% 才是）。
- d3 说明内容改动时 ccache ON/OFF 增量墙钟基本持平（14.48 vs 13.99，+3.5%，含 wrapper 与
  链接），与 R36 的「改动 TU 必然 miss、增量无收益」一致。

### 25.5 共享缓存治理（现状核对与建议）

本轮核对（`ccache -p` / `-s -v` / `--show-compression`，2026-12-11）：

| 配置/指标 | 现状 | 说明 |
|---|---|---|
| `cache_dir` | `/srv/dsh-dev/.cache/ccache` | 多 agent 共用；本轮测试用私有 `/tmp/cc2/ccache-*` 做冷口径 |
| `max_size` | **20 GB**（用户 config） | 结束时用量 5.4 GB（26.8%）、111043 个文件 |
| `compression` | true（默认，未显式改） | 原始 21.4 GB → 5.4 GB，**3.99×** 压缩 |
| `hard_link` | **false（默认，未启用）** | R36 实测命中取回 1.49 vs 1.54 s；`ccache_setup.sh --apply` 才写入 |
| `inode_cache` | true（默认） | — |
| `base_dir` / `hash_dir` / `compiler_check` | 空 / true / mtime（全局默认） | wrapper 在**构建进程环境**里覆盖为 仓库根 / false / content，不改全局 config |
| `sloppiness` | 空（默认） | 本方案不需要、也不应放宽 |
| 自动清理 | `Cleanups: 17` | cap 满时 ccache 自动 LRU 清理；本轮未手工清 |

容量模型：一次**全新 build 目录**的全量填充（278 对象）压缩后 **15 MB / 556 个文件**。
20 GB 理论上可容纳 ~1300 次「不同内容」的全量填充；若每天新增 N 个不同 HEAD/变体 × 15 MB，
约 1300/N 天后才会碰到上限并触发自动 LRU。当前 5.4 GB 主要是**历史上多 worktree、
不同 build 目录、未做路径归一化**的低复用产物，不必因「只用了 27%」而调大上限。

建议（均不改仓库默认值，运维侧执行）：

1. `bash tools/ccache_setup.sh --apply`：写入 `max_size=20G`、`compression=true`、
   `hard_link=true`、`inode_cache=true`（R36 有据）。**不要**开 `sloppiness`。
2. 清理：`ccache --evict-older-than 30d`（4.12 支持按 LRU 淘汰）、`ccache -C` 全清、
   `ccache --cleanup` 手动触发 LRU；日常靠 cap 自动清理即可。
3. 归因：多 agent 共享缓存时 `ccache -s` 是全局限；按构建归因用
   `CCACHE_STATSLOG=/tmp/<name>.log … && ccache --show-log-stats`（本轮数据来源），
   或构建后用 `ccache --show-stats -v` 前后差值。
4. 并发安全：ccache 多进程并发读写同一 `cache_dir` 是安全的（文件锁）；本轮三个 worktree
   交替构建未出现 corruption。不同编译器/机器混用同一缓存时，wrapper 的
   `compiler_check=content` 保证按二进制内容区分，不会拿旧编译器产物。

CI（GitHub Actions）片段（首次必冷，只有 restore 命中才有收益；wrapper 自动 BASE_DIR）：

```yaml
- name: ccache
  uses: actions/cache@v4
  with:
    path: ${{ runner.temp }}/ccache
    key: ccache-${{ runner.os }}-gcc-${{ hashFiles('src/**', 'runtime/**', 'stdlib/**', 'CMakeLists.txt') }}
    restore-keys: ccache-${{ runner.os }}-gcc-
- name: build
  env:
    CCACHE_DIR: ${{ runner.temp }}/ccache
    CCACHE_MAXSIZE: 2G
  run: |
    cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
    cmake --build build -j$(nproc)
```

（`CCACHE_BASEDIR`/`NOHASHDIR`/`COMPRESS`/`COMPILERCHECK` 由默认 launcher 的 wrapper 自动设置，
CI 不需要再手写；若把源码放在与 key 不同的路径，`PYADAMAS_CCACHE_BASEDIR` 可覆盖。）

### 25.6 落地清单 / 回退

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `tools/ccache_wrapper.sh` | 新增：ccache launcher 前置脚本（4 个默认环境变量后 exec） | 仅 ccache ON 路径 |
| `CMakeLists.txt` | `CMAKE_<C,CXX>_COMPILER_LAUNCHER` 优先指向 wrapper，缺失时回退裸 ccache | 缓存键归一化；编译 flags/产物不变 |
| `tools/README.md` | 登记 wrapper | 无 |
| `docs/compile-speed.md` | 新增 §25（本节） | 无 |

**未改**：版本号/CHANGELOG、默认 J、PCH、CI workflow、源码、`build/lead`、ccache 全局 config。
回退：`git revert` 本 commit 即恢复 R36 行为；只想临时关缓存用
`-DPYADAMAS_USE_CCACHE=OFF`，或 `CCACHE_DISABLE=1`（wrapper 会原样传给 ccache）。

### 25.7 未做 / 风险 / 负结论

- **负结论 1：跨 worktree 100% direct hit 不可行。** 7 个 `-D` 宏值内嵌 build 目录/源码根的
  绝对路径，`BASE_DIR` 不重写宏值内部；任何用 `ignore_options`/`sloppiness` 强推的做法都会
  把 A 树产物发给 B 树（编译器的 rt.o/modcache/stdlib 路径指向 A），属于缓存误命中，**禁止**。
  （R38b §26 撤销的是「用现有 launcher 配置做不到」：把宏值本身从编译命令里消除、收敛到
  1 个生成 TU 后，跨 worktree direct 命中 278/278，且生成 TU 仍 fail-closed。）
- **负结论 2：<10 s@J16 的 fresh worktree 目标未达成（实测 26.04 s 中位）。** 瓶颈是被
  fail-closed 的 12 个内嵌路径热 TU（J16 下单条 17–31 s）和未接缓存的 win64 交叉编译
  （~20 s），不是缓存命中路径。改善需要改 build 结构（`-D` 宏局部化 + win64 运行时缓存），
  超出本轮 launcher 接线范围，建议 lead 另立事项；本轮不擅自扩大改动面。
  （R38b 已落地两项：§26 路径宏局部化（12 个内嵌路径 TU → 1 个生成 TU，fresh 默认
  配置 12.11 s、无 win64 边口径 1.28 s）；w64cache（win64 交叉编译边 13–16 s →
  0.24–0.48 s，45/45 direct hit）。两项合并后 fresh worktree 首次构建~18.5 s，剩余为
  12 个热 TU 的冷编译本身。）
- NOHASHDIR 在默认无 `-g` 构建下无可测收益（组合实验 §25.1）；保留它是为了 -g/PCH 变体与
  跨机器 CI 的防御性默认，不宣称它是命中提升的必要条件。
- 全量 cold-fill 与 OFF 的窗口未配对（本机多租户，load 波动大），a3/a4 只作量级参考；
  冷构建开销结论以 38 TU 同窗口配对（+1.2% 墙钟 / +3.9% CPU）为准。
- 未在真实 GitHub runner 跑 CI 片段；跨机器/HTTP 共享缓存、不同 build 目录深度、Windows
  均未实测（机制上不同深度只会 miss，不会误命中）。
- 12 个内嵌路径 TU 清单来自「预处理输出非 `#` 行含 worktree 路径」扫描；未来若新增同类 TU，
  会自然进入 miss 集合，不会误命中。
- 既有 build 目录重配后缓存键变化：第一次 clean build 全量 miss 一次，之后恢复 warm 口径
  （会在 merge 后第一次构建时观察到 ~2 分钟，属预期）。

### 25.8 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p46-ccache2 /src/luo-proj/.wt/p46-ccache2 a4d746d0
git -C /src/luo-proj/.wt/p46-ccache2 worktree add --detach /src/luo-proj/.wt/p46-ccache2-fresh <same-commit>

# 1) 默认 launcher 已指向 wrapper；确认
cmake -S . -B build/w -G Ninja -DCMAKE_BUILD_TYPE=Release
grep -m1 LAUNCHER build/w/build.ninja    # → tools/ccache_wrapper.sh
tools/ccache_wrapper.sh --show-config | grep -E 'base_dir|hash_dir|compression|compiler_check'

# 2) A 树冷填充 → B 树 fresh worktree 首次构建（跨 worktree 命中）
CCACHE_DIR=/srv/dsh-dev/.cache/ccache CCACHE_STATSLOG=/tmp/fill.log cmake --build build/w -j16
cd ../p46-ccache2-fresh && cmake -S . -B build/w -G Ninja -DCMAKE_BUILD_TYPE=Release
CCACHE_STATSLOG=/tmp/fresh.log cmake --build build/w -j16
ccache --show-log-stats     # 266/278 命中：45 direct + 221 preprocessed，12 miss

# 3) warm clean（同 build 目录）与增量
cd build/w && ninja -t clean && time cmake --build . -j16       # ~1.4 s，278/278 direct

# 4) 诊断：抓 hash 输入（对象旁生成 <obj>.<ts>.ccache-input-text）
CCACHE_DEBUG=1 CCACHE_DEBUGLEVEL=2 ... cmake --build build/diag -j1   # 对比 A/B 树的该文件

# 5) 组合实验（每次独立空缓存）：CCACHE_BASEDIR / CCACHE_NOHASHDIR 逐项开关，见 §25.1 表
```

## 26. R38b：构建期路径宏局部化（12 个内嵌路径 TU → 1 个生成 TU）

§25 收尾留了两条负结论：跨 worktree 只能做到 95.68% 命中（12 个 TU 的预处理结果内嵌
绝对路径，必须 fail-closed 重编）、fresh worktree 首次 build 26.04 s 压不到 <10 s。
本轮（R38b）把根因里**可安全消除的那一半**做掉：把 7 个内嵌绝对路径的 `-D` 宏收敛到
1 个 `configure_file` 生成的单点 TU，其余 TU 经稳定头文件调用访问器读取。

结果：跨 worktree **direct 命中 278/278（100%）**，只剩生成 TU 那 1 个必须重编；
fresh worktree 首次 build（无 win64 边口径）**17.26 s / 96.04% → 1.28 s / 99.64%**；
默认配置（含 win64 交叉编译）**20.93 s → 12.11 s**，剩余墙钟几乎全部是 win64 交叉编译
边（12.0 s，属并行事项 w64cache）。同一 checkout 的 warm clean（279/279 direct，1.49 s）
与增量口径不回归。

测量环境同 §25：GCC 15.2.0、CMake 4.2.3、Ninja 1.13.2、ccache 4.12.3、48 逻辑核、
共享缓存 `/srv/dsh-dev/.cache/ccache`、`CCACHE_BASEDIR` wrapper 默认接线。多租户窗口，
每行附构建时 load1；同一行内 A/B 尽量同窗口配对，绝对墙钟不跨窗口比较。私有
worktree `/src/luo-proj/.wt/p47-tupath`（不碰 `build/lead`），基线 = `6f96aac7`，
本轮 = 本 commit；build 目录 `build/base`（基线）、`build/new`（本轮）、fresh worktree
`/src/luo-proj/.wt/p47-fresh-*`（同深度 `build/t` / `build/nw`）。

### 26.1 诊断复现：哪 12 个 TU、哪些宏、用在哪

方法（无构建、不写 build/lead）：读 `build/lead/compile_commands.json` 的 233 个
`pyadamas` C++ TU，命令去掉 `-o/-c` 换成 `-E` 重跑，扫**预处理输出**里非 `#` 行的仓库根
绝对路径。复现结果与 §25.1 完全一致：**恰好 12 个 TU** 内嵌路径（其余 221 个不含），
另 1 个 C 测试 TU（`tests/runtime/list_self_suffix_test.c`，`__FILE__` 展开）不在
`pyadamas` target 内、不进本轮统计。

  * 8 个经 `cimport/native_sigs.h` 的 inline `sigs_dir()`（`PYADAMAS_STDLIB_DIR`）：
    `driver/modules.cpp`、`lower/method/method.cpp`、`lower/method/method_cimport.cpp`、
    `lower/method/method_value.cpp`、`lower/module/import.cpp`、
    `typecheck/builtin_sigs.cpp`、`typecheck/call_method.cpp`、`typecheck/call_method_table.cpp`；
  * 4 个 driver TU：`driver/build.cpp`、`driver/build_cache.cpp`、`driver/util.cpp`、
    `driver/link_win64.cpp`。

宏与使用点（grep 全仓，含 CMake/tools/tests）：

| 宏 | 使用点 | 内嵌内容 |
|---|---|---|
| `PYADAMAS_RT_OBJ` | `driver/build.cpp`（链接生成程序时加 rt.o）、`driver/build_cache.cpp`（工具链指纹） | `<build>/rt.o` |
| `PYADAMAS_RT_ASAN_OBJ` | `driver/build.cpp`（`--asan` 时替代 rt.o） | `<build>/rt_asan.o` |
| `PYADAMAS_RT_DEBUG_OBJ` | `driver/build.cpp`（canary/guard 报错与链接）、`driver/build_cache.cpp`（调试分配器摘要） | `<build>/rt_allocdbg.o` |
| `PYADAMAS_MODCACHE_DIR` | `driver/build_cache.cpp:cache_root()` | `<build>/modcache` |
| `PYADAMAS_STDLIB_DIR` | `driver/util.cpp:stdlib_dir()` 的回退值；`cimport/native_sigs.h:sigs_dir()`（8 个 TU 经头展开） | `<repo>/stdlib` |
| `PYADAMAS_RT_WIN64_MIN/FULL_OBJ` | `driver/link_win64.cpp`（`#if defined` 条件选链接对象） | `<build>/rt_win_min.o` / `rt_win64_full.a` |
| `PYADAMAS_WIN64_CC` | `driver/link_win64.cpp`（交叉 gcc 默认值） | `/usr/bin/x86_64-w64-mingw32-gcc`（系统路径，跨 worktree 相同；顺手一并收敛） |

要点：8 个 TU 里路径只在**头文件的一个 inline 函数**里出现——宏本身不在这 8 个 TU 的
编译命令与其他代码里；4 个 driver TU 里宏又直接出现在函数体。所以「把 12 个 TU 的
`-D` 改掉」不是 12 处改动，而是 1 个头 + 4 个 driver 文件。

### 26.2 方案：绝对路径只进 1 个生成 TU

| 文件 | 改动 |
|---|---|
| `src/common/build_config.h`（新） | 稳定内容、只含声明：`rt_obj_path()` / `rt_asan_obj_path()` / `rt_debug_obj_path()` / `modcache_dir()` / `stdlib_dir()` / `has_win64_rt()` / `rt_win64_min_obj_path()` / `rt_win64_full_obj_path()` / `win64_cross_cc()`，均返回进程内不变的 `const std::string&` |
| `cmake/pyadamas_build_config.cpp.in`（新） | 模板；`configure_file()` 生成 `<build>/pyadamas_build_config.cpp`，8 个路径字符串常量只出现在这里 |
| `CMakeLists.txt` | 删 3 处 `target_compile_definitions`（7 个路径宏 + `WIN64_CC`），改 `configure_file`；生成 TU 加进 `pyadamas` 源列表；`PYADAMAS_STDLIB_DIR` 提升为 CMake 变量；win64 探测结果转成 `PYADAMAS_HAS_WIN64_RT=true/false` |
| `src/cimport/native_sigs.h` | `sigs_dir()` 改调 `build_config::stdlib_dir()`；删「独立自测」的 `#ifndef` 回退定义 |
| `src/driver/util.cpp` | `stdlib_dir()` 回退改调 `build_config::stdlib_dir()` |
| `src/driver/build.cpp` / `build_cache.cpp` | 3+3 处宏展开改调访问器（`file_digest` 取 `.c_str()`） |
| `src/driver/link_win64.cpp` | `#if defined(WIN64_*)` → `has_win64_rt()`；交叉 gcc 回退字面量保留 |
| `src/main.cpp` / `driver/build_parallel.cpp` / `driver/build_unit.cpp` | 只删从未使用的 `#ifndef` fallback 定义（宏已无人读，留着误导） |
| `tools/config_registry.def` | 8 条 `kind=macro` → `kind=stale`（R38b 起不再是 -D 宏；历史名留档） |
| `docs/development.md` | 手工严格构建命令改为先 `cmake` 生成配置 TU（旧命令的 `-D` 已失效） |

**语义等价的三个关键点**：

1. 生成 TU 里的字符串就是原来宏展开的**同一串**（同一 configure 值，逐字符相同）：
   `strings` 检查新二进制仍包含 7 条指向本 build 目录的路径（见 §26.4）。
2. `link_win64` 的 `#if defined` 是**编译期**分支，换成运行时 `has_win64_rt()` 常量后
   行为等价：无 mingw 时路径访问器返回空串、`rt_obj` 保持为空 → 仍报原 E4005；
   `PYADAMAS_WIN64_CC` 未探测到时仍回退字面量 `x86_64-w64-mingw32-gcc`。
3. 调用点全部在 `main` 之后（含 `native_sigs::load` 的运行期路径），静态初始化顺序无依赖；
   访问器返回静态串引用，只多一次函数调用（不在编译热路径上）。

**ccache 视角**：编译命令里已无 build/source 绝对路径，预处理输出与 worktree 路径无关。
跨 worktree 复用时只有生成 TU 的内容不同（内含别的树路径）→ 必须重编一次；
其余 277 个调用 direct 命中。这与 §25.6 的「禁止用 ignore_options 强行 100%」相反：
这里是**从源头消除哈希输入差异**，不是放宽比较；生成 TU 仍然 fail-closed。

保留未动的 4 个 `-D`：`PYADAMAS_AS_EXECUTABLE` / `LD_EXECUTABLE` / `LD_FLAGS` / `LD_TAIL`。
它们是 configure 期探测到的**系统**工具链路径，同机跨 worktree 完全相同，不造成跨
worktree miss；且 `LD_FLAGS` 约 1.2 KB，本轮不动以缩小改动面（见 §26.6）。

> **R42 补记**：上表「`src/cimport/native_sigs.h`：删『独立自测』的 `#ifndef` 回退定义」这一步实际没落地——
> R38b 同日的热 TU 瘦身把 header inline 实现搬进 `native_sigs.cpp` 时原样带上了
> `#ifndef PYADAMAS_STDLIB_DIR → #define "stdlib"` 回退，R39 拆 TU 又搬到 `native_sigs_parse.cpp`；
> 宏已被收进生成 TU ⇒ 回退真的生效，`.pysig` 查找变成 `<cwd>/stdlib/sigs`（R41 发现）。R42 改为
> `pyadamas::stdlib_dir()`（R38b 原计划的 `build_config::stdlib_dir()` 只覆盖编译期路径一层，会丢掉
> `PYADAMAS_STDLIB`/发布布局两种回退）。细节与实测见 [arch/96-r42-stdlibpath.md](arch/96-r42-stdlibpath.md)。

### 26.3 实测（同机同窗口配对，每行注 load1）

| # | 口径 | 基线 `6f96aac7` | 本轮 | 说明 |
|---|---|---|---|---|
| a | fresh worktree 首次 clean build，**默认配置**（有 mingw），J=16 | **20.93 s** / user 259.3 s；266/278 命中（95.68%，45 direct + 221 preprocessed），12 miss；load 9.0 | **12.11 s** / user 70.1 s；278/279 命中（**99.64%**，278/278 **direct**），1 miss = 生成 TU；load 12.1 | 剩余墙钟 = win64 交叉编译边 12.0 s（见 b） |
| b | fresh worktree 首次 clean build，**无 win64 边**（`-DPYADAMAS_WIN64_CC=`，隔离 w64cache 事项） | **17.26 s**；267/278（96.04%），11 miss；最慢 TU 15.1 s（call_method）/13.8 s（method）/12.8 s（builtin_sigs）；load 4.6 | **1.28 s** / user 3.1 s；278/279（**99.64%**，278/278 direct），1 miss = 生成 TU；最慢边 0.56 s（生成 TU）、0.55 s（链接）；load 6.9 | 路径宏局部化单独贡献：**−92.6% 墙钟、miss 12→1** |
| c | 同一 fresh worktree 第二次 clean build（新树 `build/t`，`ninja -t clean` 后） | §25 c2：1.44 s / 278/278 direct | **1.49 s** / **279/279 direct**（100%）；load 10.2 | 不回归 |
| d | 主树 warm clean（`build/new`，`ninja -t clean` 后 J=16） | §25 b1：1.42 s | **1.49 s** / 279/279 direct；load 12.1 | 不回归（PCH/win64 边均同口径） |
| e | 增量：普通 TU 真实改一行（`opt/cse.cpp`，改到预处理输出） | §24 口径中位 3.76 s | 3.80 / 6.28 / 6.07 s（load 9.7–12.5）；只重编 1 TU + 链接 | 同口径本窗口 load 偏高 |
| f | 增量：热 TU（`typecheck/call_method.cpp`）真实改动 | §25 d1：14.48 s | 16.15 / 16.58 s（load 12.4–12.5） | 纯编译，与本改动无关（ccache 必 miss 口径） |
| g | 注释改动（预处理输出不变） | — | 0.79 / 0.80 s（preprocessed hit）；改回后 0.54–1.29 s（direct hit） | ccache 语义未变 |

首次在新 build 目录填充缓存（共享缓存里只有旧键）的统计作对照：263/279 命中
（94.27%：45 direct + 218 preprocessed）、16 miss = 12 个原内嵌路径 TU + 生成 TU +
本轮删 fallback 的 3 个 TU（`main.cpp`/`build_parallel.cpp`/`build_unit.cpp` 内容变了）。
即合并后第一次构建是「旧缓存尽量复用 + 16 个 miss」的一次性口径，之后 warm 回到
279/279 direct。

**归因**：默认 fresh build 12.11 s 里 win64 交叉编译边 12.0 s、其余（生成 TU 0.56 s +
链接 0.62 s + 全部命中开销）约 1.3–1.5 s（b 行实测 1.28 s）。目标「<10 s@J16」的剩余
缺口全部在 win64 边，属并行事项 w64cache；本项已把 ccache 侧做到 100% direct。

### 26.4 逐字节证据

- **12 基准 asm**：`bench/compare/{binary_trees,collatz,fannkuch,fasta,fib,mandelbrot,matmul,nbody,nqueens,sieve,spectral_norm,wordfreq}.py` 用基线/新编译器
  `pyadamas asm` 各生成一份，`cmp` **12/12 逐字节相同**；
- **12 基准可执行文件**：`pyadamas build --rebuild -O2 -o <exe>` 产物 md5 **12/12 相同**；
- **编译器二进制的路径串**：新二进制 `strings` 仍含 7 条路径（`rt.o` / `rt_asan.o` /
  `rt_allocdbg.o` / `rt_win_min.o` / `rt_win64_full.a` / `modcache` / `stdlib`），且都指向
  各自 build 目录（基线二进制同样是这 7 条，只是指向 `build/base`）；
- **行为**：`--version`（0.952）、`check`、`build`、运行 hello/basics 均正常；`--asan`
  构建（链接生成 TU 提供的 `rt_asan.o`）实测通过；
- **full 闸门**（`PYADAMAS_BIN=<本轮>/build/new/pyadamas SUITE_BUILD_DIR=<本轮>/build/suite
  bash tools/checkall.sh --no-build --full`）：**全 PASS**——suite 808 ran ok / 0 失败、
  difftest 738 用例 / 0 不一致、check_size（含 config_registry `--strict`、分层、文档链接、
  结构预算）、bench-12x4 48/48 逐字节一致、cache_key、win64_target（asm 8 例 + `build -c`
  COFF 3 例 + PE32+ 链接 + wine 实跑 12 例）、mn_skeleton；`perf-baseline` / `avx512_vect` /
  `vect-variants` 因本机 perf_event_paranoid=4 / CPU 能力 SKIP（与改动无关）。
- **ctest**（私有 `build/new`，15 项）：14 PASS；`pyadamas_pkg` FAIL 是**既有环境问题**
  （pkg 若干用例 segfault；用基线 `build/base/pyadamas` 跑同一脚本，失败检查项逐行相同
  （37 项），与本改动无关）。

### 26.5 落地清单 / 回退

新增 2 个文件（`src/common/build_config.h`、`cmake/pyadamas_build_config.cpp.in`），
修改 11 个文件（见 §26.2 表）。默认构建的语义、优化档、产物内容不变；唯一可观察差异是
编译器二进制里这些路径字符串从「12 个 TU 各一份、链接期合并」变成「1 个 TU 一份」，
以及 `pyadamas_build_config.cpp` 作为新 TU 出现在 `compile_commands.json` 里。

回退：`git revert` 本 commit 即回到 §25 行为（12 个 TU 重新内嵌路径，跨 worktree
回到 95.68%）。缓存键再次变化 → 第一次构建全量 miss 一次（预期一次性成本）。

### 26.6 未做 / 风险 / 负结论

- **目标 <10 s@J16 单靠本项未达成**：默认配置 fresh build 12.11 s，其中 win64 交叉
  编译边 12.0 s；无 win64 配置下同一改动 1.28 s（已 <10 s）。两条合起来才达标，
  另一半在 w64cache 事项。
- **生成 TU 必然每次新 build 目录重编 1 次**（0.56 s）：这是 fail-closed 的正确代价，
  不做跨树共享（否则 B 树拿到 A 树路径）。
- **4 个系统路径 `-D` 未动**（`AS_EXECUTABLE`/`LD_EXECUTABLE`/`LD_FLAGS`/`LD_TAIL`）：
  同机跨 worktree 相同，不影响本轮目标；若要让缓存跨机器/跨工具链版本复用，可后续
  同法收敛（收益是跨机器命中，风险是 link 命令行拼装点增加间接层）。
- 手工非 CMake 构建路径从「`-D` 传路径」变为「依赖生成的配置 TU」（`docs/development.md`
  已更新）；绕过 CMake 的旧流程会缺符号（链接失败），这是有意的单一入口收敛。
- 本窗口多租户 load 波动大（4.6–12.5），fresh 基线 20.93 s 与 §25 的 26.04 s 不可直接
  相减；结论只用同窗口 A/B（a/b/c/d 行）。
- 未测：跨机器共享缓存（系统路径 `-D` 仍会让不同工具链/路径的机器 miss，安全）、
  Windows 构建机、PCH profile（PCH 与 ccache 互斥的既有结论不变）。
- 基线既有问题（非本轮引入，已用基线二进制复现）：`PYADAMAS_CANARY=1` 链接
  `rt_allocdbg.o` 报 `undefined reference to pa_rc_suffix_itup_fast`；`pyadamas_pkg`
  ctest 用例若干 segfault（失败集合 base/new 逐行相同）。

### 26.7 复现命令

    # 0) 独立 worktree（不碰 build/lead）
    git -C /src/luo-proj/pyadamas worktree add -b p47-tupath /src/luo-proj/.wt/p47-tupath 6f96aac7

    # 1) 基线 / 本轮各建私有目录（同深度 build/*）
    cmake -S . -B build/base -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/base -j16
    cmake -S . -B build/new  -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/new -j16

    # 2) 路径内嵌扫描（复现 12 TU）：对 build/lead/compile_commands.json 每个 TU
    #    去掉 -o/-c 加 -E 重跑，扫非 '#' 行的仓库根绝对路径

    # 3) 跨 worktree：A 树 build/new 填充共享缓存 → 同内容新 worktree 首次 build
    git worktree add --detach /src/luo-proj/.wt/p47-fresh-new <commit>
    cd /src/luo-proj/.wt/p47-fresh-new
    cmake -S . -B build/t -G Ninja -DCMAKE_BUILD_TYPE=Release
    CCACHE_STATSLOG=/tmp/fresh.log cmake --build build/t -j16   # 278/279 direct，1 miss
    ccache --show-log-stats

    # 4) 隔离 win64 边（w64cache 口径）：configure 时不探测 mingw
    cmake -S . -B build/nw -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_WIN64_CC=
    CCACHE_STATSLOG=/tmp/nw.log cmake --build build/nw -j16     # 1.28 s，278/278 direct

## 27. R38b：Win64 全运行期静态库接入 ccache（每个新 build 目录 win64 段 13–16 s → 0.24–0.48 s）

§25.7 负结论 2 指出：fresh worktree / 新 build 目录还剩两个瓶颈——(1) 12 个内嵌 `-D` 路径的热 TU
（fail-closed 必重编）；(2) win64 全运行期交叉编译（45 个 mingw 对象 + `ar`）每次新目录重跑。
本轮只做 (2)：(1) 需要改 build 结构（把 `-D` 路径宏局部化到真正用它们的 TU），仍留待 lead 决策。

### 27.1 现状与缓存输入

- 目标：CMake 自定义命令输出 `<build>/rt_win64_full.a`；`tools/build_win64_rt.sh` 用
  `x86_64-w64-mingw32-gcc -O2 -I runtime -I runtime/win_shim -c` 并行编 44 个 `runtime/*.c`
  + `runtime/win_shim/win_shim.c` = **45 个 COFF 对象**，再用 `x86_64-w64-mingw32-ar rcs` 归档。
  另有 `rt_win_min.o`（单文件 hello-world 级运行期，~0.5 s/新目录，本轮**未**接缓存）。
- 缓存输入天然干净：命令行只有仓库内路径参数（`-I`/`-c`/`-o`），**没有** §25.1 那种内嵌 build
  目录的 `-D` 路径宏 → 正好能被 ccache 的 `CCACHE_BASEDIR` 归一化成跨 worktree/跨 build 目录
  一致的相对路径；源码/头文件内容与 mingw 编译器二进制都在哈希里。
- R37 前该边每次新 build 目录都要 11.8–16.1 s（下表），是 fresh worktree（26 s 中位，§25.3）
  和新 build 目录里最大的单条边之一。

### 27.2 实现（fail-closed 的接线，不改任何编译 flag）

- `tools/build_win64_rt.sh`：新增可选 `LAUNCHER` 环境变量；非空时每次交叉编译实际执行
  `"$LAUNCHER" "$CC" ...`（`run_cc` 同时服务 xargs 子 shell 与 win_shim 那一份）；为空 = 直编，
  与 R37 前完全一致（逐字节，§26.4）。
- `CMakeLists.txt`：win64 自定义命令的 `cmake -E env` 多传 `LAUNCHER=${PYADAMAS_CCACHE_LAUNCHER}`。
  该变量只在 `PYADAMAS_USE_CCACHE=ON`（默认）且 `find_program(ccache)` 成功时存在；否则展开为空。
- 复用 R37b 的 `tools/ccache_wrapper.sh`，缓存键语义与 Linux 构建同一套：
  `CCACHE_BASEDIR=<本 worktree 根>`（路径归一化）、`CCACHE_NOHASHDIR=1`、
  `CCACHE_COMPILERCHECK=content`（mingw 编译器换二进制/升级 → 全部 miss，**不会**拿旧编译器
  产物）、compression。命中时 ccache 原样返回上次生成的 `.o` 字节。
- 正确性链：对象键 = 源码 + 头文件闭包内容 + 完整命令行 + 编译器二进制内容；归档由
  `ar rcs` 从这 45 个对象重做（本机 GNU binutils 默认确定性模式，同对象集 → 同 `.a` 字节）。
  脚本原有「对象比源码/头文件新才跳过」的时间戳逻辑保留，语义不变。

### 27.3 数据

环境同 §24/§25：GCC 15.2.0（本机编译器）、mingw-w64 gcc 13-win32（交叉）、CMake 4.2.3、
Ninja 1.13.2、ccache 4.12.3、48 逻辑核，**多租户**窗口（每行注 load1 起始值；绝对墙钟不可跨
窗口比较）。源码 worktree `/src/luo-proj/.wt/p47-w64cache`（基线 `6f96aac7`、候选 = 本 commit），
fresh worktree 对照 `/src/luo-proj/.wt/w64-{base,pat}{1,2}`（同窗口交替），构建 `-j16`、
`-DCMAKE_BUILD_TYPE=Release`（`-O2 -DNDEBUG`、无 `-g`）。

**(a) win64 段（主指标）**

| # | 场景 | 基线（R37） | 候选（R38b） | load1 |
|---|---|---|---|---|
| a1 | 全新 build 目录 · 只构建 win64 目标（`ninja pyadamas_rt_win64`） | **11.96 s**（冷，无缓存） | **0.30 s**（45/45 direct hit） | ~19 / ~19 |
| a2 | 新 build 目录 · 完整构建里的 `rt_win64_full.a` 边（同 worktree 第 2 个目录） | 13.24 s / 13.19 s | **0.48 s / 0.26 s** | 21 / 14 |
| a3 | 同上但 ccache 已全 warm（再建一个全新 build 目录） | 11.83 s | **0.24 s** | 13.7 / 14.4 |
| a4 | fresh worktree 首次构建里的 win64 边（两组交替） | 16.11 s / 16.02 s | **0.26 s / 0.24 s** | 12.6–15.0 |

**(b) 整口径墙钟（目标口径）**

| # | 口径 | 基线 | 候选 | 变化 | load1 |
|---|---|---|---|---|---|
| b1 | fresh worktree 首次 build（两组交替取中位） | 21.27 / 21.08 → **21.18 s** | 18.66 / 18.38 → **18.52 s** | −2.66 s（−12.6%）；user+sys **308.5 → 173.9 CPU·s（−43.6%）** | 12.6–15.0 |
| b2 | 新 build 目录（同 worktree 第 2 个目录，win64 冷） | **13.28 s** | **8.20 s** | −5.08 s（−38.3%） | 13.4 / 14.3 |
| b3 | 新 build 目录（ccache 已全 warm，再建全新目录） | **11.92 s** | **1.05 s** | −10.87 s（−91.2%，11.3×） | 13.7 / 14.4 |

读法：

- win64 段本身 −97%～−98%（11.8–16.1 s → 0.24–0.48 s）：45 个对象跨 build 目录/跨 worktree
  全部 **direct hit**；命中构成实测（fresh worktree）：基线 45 direct + 221 preprocessed，
  候选 **90 direct**（+45 = win64）+ 221 preprocessed，miss 同为 12（§25.3 的内嵌路径 TU）。
- b3（warm 新目录）11.92 → 1.05 s 是「新 build 目录」最纯的收益：基线里唯一还贵的就是 win64 边。
- b1 只 −2.66 s：fresh worktree 的墙钟已由 12 个内嵌 `-D` 路径热 TU 决定（基线 18.86 s 的
  `call_method.cpp` 降到 16.11 s 主要是 win64 不再抢 CPU）；整口径下限仍是 §25.7 负结论 2 的
  另一半。CPU −43.6%（−134.7 CPU·s）与 45 次交叉编译的量级一致。
- b2 候选 8.20 s 的临界路径也不是 win64（0.26 s），而是 3 个内嵌 build 目录路径的 TU
  （`driver/build.cpp` 7.59 s）——同一类已知缺口，本轮不动。
- 冷构建（首次在全新机器/清空缓存）没有收益，只有 ccache 哈希/预处理开销；量级沿用
  §25.4 同窗口配对（38 TU：墙钟 +1.2%、CPU +3.9%），本轮未重测 win64 专属的冷开销。

### 27.4 逐字节等价与 fail-closed 证据

**产物逐字节**（同一绝对路径 `build/bt`：先在基线完整构建一次，再 `rm -rf` 后用候选重建）：

| 产物 | 基线 md5 | 候选重建 md5 | 结论 |
|---|---|---|---|
| `rt_win64_full.a` | `234fcde4a3f55f95d107f60f75871e43` | 同 | 一致 |
| `win64_rt/*.o`（45 个） | 清单保存 | 逐项同 md5 | 一致 |
| `pyadamas` | `2e5c15943ece45ea137a47991dec6fe9` | 同 | 一致 |
| `rt.o` | `451da61fbbebf7ba8f76b116737afbba` | 同 | 一致 |
| `rt_win_min.o` | `c9d0621ec2fea8c870c4ab4d7a8e8792` | 同 | 一致 |

说明：`pyadamas` 内嵌 build 目录绝对路径（`-DPYADAMAS_RT_OBJ` 等，§25.1），**跨目录不可比**，
所以逐字节对照必须同路径。另：基线三个不同 build 目录（`bt`/`b0`/`b1`）的归档 md5 本来就相同
（无 `-g`、runtime 不用 `__FILE__/__DATE__/__TIME__`），因此候选在任意新目录产出的归档也可以
直接和基线比：`w0`/`w1` 均为 `234fcde4…`。

**fail-closed**（新 build 目录、独立缓存统计）：

| 场景 | ccache | 墙钟 | 归档 md5 |
|---|---|---|---|
| 未改源码，构建 win64 目标 | 全部 direct hit（45/45） | 0.32 s | `234fcde4…` = 基线 |
| 改 `runtime/rt_hash.c`（追加一行真实定义） | **1 miss**（其余 44 hit） | 2.00 s | `e3649acd…` **改变** |
| `git checkout` 还原后重建 | 45/45 direct hit | 0.31 s | `234fcde4…` **回到基线** |

- 内容哈希覆盖源码 + 头文件闭包 + 命令行 + 编译器二进制（`CCACHE_COMPILERCHECK=content`）：
  源码/头文件/flag/编译器任一变化 → miss 重编；还原 → 回到原字节，无残留污染。
- `CCACHE_DISABLE=1` / `-DPYADAMAS_USE_CCACHE=OFF` 时 `LAUNCHER` 为空，走直编，产物不变。
- 共享缓存增量：私有空缓存实测 45 个对象（含 manifest/元数据）压缩后 **7.0 MB**；
  一次填充后重复构建 45/45 direct hit（0.32 s）。

**win64 门禁**（候选编译器，`tools/check_win64_target.sh`，wine 实跑）：
`asm 8 例 + build -c 3 例（COFF）+ 链接 PE32+（全运行期）+ wine 实跑 12 例（输出逐字节一致）` **PASS**。

**full 闸门**：`PYADAMAS_BIN=... SUITE_BUILD_DIR=... bash tools/checkall.sh --no-build --full`
= 全部通过（suite 808 ran ok / difftest 738 例 0 不一致 / bench 48/48 逐字节 / win64_target PASS /
cache_key PASS / mn_skeleton PASS；`avx512_vect`、`vect-variants`、`perf-baseline` 因本机
`perf_event_paranoid=4` 无 CAP_PERFMON 而 SKIP，属环境限制、非回退）。

### 27.5 落地清单 / 回退

| 文件 | 改动 | 默认构建影响 |
|---|---|---|
| `tools/build_win64_rt.sh` | 新增可选 `LAUNCHER`（`run_cc` 包装）；默认空 = 直编 | 仅 ccache ON 路径 |
| `CMakeLists.txt` | win64 自定义命令环境多传 `LAUNCHER=${PYADAMAS_CCACHE_LAUNCHER}` | 缓存键归一化；编译 flags/产物不变 |
| `docs/compile-speed.md` | 新增 §26（本节） | 无 |
| `docs/targets.md` | win64 构建一节补 ccache 说明 | 无 |

**未改**：版本号/CHANGELOG、默认 J、PCH、Linux 构建 flags、源码/runtime、`build/lead`、
ccache 全局 config。回退 = `git revert`；只想临时关缓存：`-DPYADAMAS_USE_CCACHE=OFF`
或 `CCACHE_DISABLE=1`。

### 27.6 未做 / 风险 / 负结论

- **负结论：fresh worktree 整口径仍达不到 <10 s**（b1 18.52 s）。win64 部分已解决，
  剩余下限是 12 个内嵌 `-D` 路径热 TU（§25.7 负结论 2 的另一半），需要把
  `PYADAMAS_STDLIB_DIR`/`PYADAMAS_RT_OBJ`/`PYADAMAS_MODCACHE_DIR` 等宏局部化到真正用它们的
  少数 TU；这改的是 build 结构，本轮不擅自扩大改动面。
- `rt_win_min.o` 未接缓存（~0.5 s/新目录，占比 <5%）；单文件、收益小，保持改动面最小。
- 不同 build 目录深度、或 CI 把源码挂到仓库根之外时，`CCACHE_BASEDIR` 归一化范围可能不匹配
  → 退化为 preprocessed hit 或 miss（**正确性不变**，只是变慢）；可用 `PYADAMAS_CCACHE_BASEDIR`
  覆盖（同 §25.2）。
- 非确定性 `ar` 的宿主上归档会带时间戳（与缓存无关的既有行为；本机 GNU ar 确定性模式已由
  「三个基线目录归档 md5 相同」证明）。
- 共享缓存容量/清理属于运维（§25.5）；win64 每人次新目录约 +7 MB（压缩后），不改变容量结论。
- 未跑 difftest / ASan：本轮只改构建脚本与自定义命令（无 codegen/IR/runtime 语义改动），
  AGENTS §3/§4 判定不需要；full 闸门照跑。
- 冷构建（无任何缓存）收益为 0，开销未单独配对（沿用 §25.4 的 +1.2% 墙钟 / +3.9% CPU 量级）。

### 27.7 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）
git -C /src/luo-proj/pyadamas worktree add -b p47-w64cache /src/luo-proj/.wt/p47-w64cache 6f96aac7

# 1) 基线：新 build 目录里 win64 边的墙钟（无缓存）
cmake -S . -B build/b0 -G Ninja -DCMAKE_BUILD_TYPE=Release
/usr/bin/time -f 'wall=%e' cmake --build build/b0 -j16
awk 'NR>1 && $4 ~ /rt_win64_full[.]a/ {printf "win64 edge %.2fs\n", ($2-$1)/1000}' build/b0/.ninja_log

# 2) 候选：新 build 目录（第二次起命中）；launcher 已由 CMake 传给 win64 脚本
cmake -S . -B build/w1 -G Ninja -DCMAKE_BUILD_TYPE=Release
CCACHE_STATSLOG=/tmp/w1.log /usr/bin/time -f 'wall=%e' cmake --build build/w1 -j16
ccache --show-log-stats        # 323 可缓存调用：320 hit（90 direct）+ 3 miss（内嵌路径 TU）
awk 'NR>1 && $4 ~ /rt_win64_full[.]a/ {printf "win64 edge %.2fs\n", ($2-$1)/1000}' build/w1/.ninja_log

# 3) 只看 win64 目标（全新目录，缓存热）
cmake -S . -B build/w2 -G Ninja -DCMAKE_BUILD_TYPE=Release
/usr/bin/time -f 'wall=%e' ninja -C build/w2 pyadamas_rt_win64 -j16    # 45/45 direct，~0.3 s

# 4) 逐字节：同路径基线/候选各建一次比 md5；win64 门禁
PYADAMAS_BIN=$PWD/build/w1/pyadamas bash tools/check_win64_target.sh

# 5) fail-closed：真实改一行 runtime → miss；git checkout 还原 → 回原字节
```

## 28. R38b：热 TU 关键路径（-ftime-report 相位 + 头文件/inline 瘦身）

### 28.1 口径与基线

- 源码：独立 worktree `/src/luo-proj/.wt/p47-tuhot` @ `6f96aac7`（基线）；对照树
  `/src/luo-proj/.wt/p47-tuhot-base` @ 同 commit（detached）；**不碰 `build/lead`**；
- 工具链：GCC 15.2.0、CMake 4.2.3、Ninja 1.13.2；48 逻辑核；多租户（每项数字带窗口 load 注记）；
- 构建：私有目录 `build/{tuhot-base,c1,c2}`，`-DCMAKE_BUILD_TYPE=Release`（`-O2 -DNDEBUG`、无 `-g`），
  相位/单 TU 实验一律 ccache 关；clean 上限对照见 §29.4；
- 本机 `perf_event_paranoid=4`，全闸门的 instructions 基线只 SKIP 不失败（不是回退）；
  相位数据用 `-ftime-report` / `-ftime-report-details` 手工抓（脚本见 §29.6）。

### 28.2 相位数据（改前 Top TU，`-ftime-report`，单 TU 静载窗口 load≈8–12）

| TU（改前） | wall | parse | lang. deferred | template inst | opt+generate | callgraph functions expansion |
|---|---|---|---|---|---|---|
| typecheck/call_method | 14.5–15.1 | 2.2–2.3 | 1.7 | 2.0–2.1 | 9.9–10.8 | 8.0–8.9 |
| lower/method/method | 19.9 | 4.91 | 3.45 | 4.26 | 11.34 | 8.20 |
| typecheck/builtin_sigs | 12.4 | 2.06 | 1.37 | 1.57 | 8.74 | 7.11 |
| lower/module/import | 10.1 | 2.19 | 1.65 | 1.96 | 6.13 | 4.66 |
| driver/modules | 9.4 | 2.03 | 1.49 | 1.69 | 5.69 | 4.34 |
| typecheck/call_method_table | 8.9 | 2.12 | 1.63 | 1.97 | 5.05 | 3.89 |

读法：`opt and generate` 占 57–75%，其中 **callgraph functions expansion 是单一最大项**；
语法侧 parse+deferred+模板实例化 ≈ 3.7–8.6 s。两个反直觉的实测结论：

1. **拆巨型函数几乎不降编译时间**：把 1080 行的 `method_call` 在同一 TU 内拆成 5 个
   150–450 行的函数（语义逐字不变、`nm` 确认未被内联回去），call_method 的
   `cg_exp` 只从 8.2 s 降到 7.7 s、wall 14.7→13.8 s（−6%）。GCC -O2 的 per-function
   趟成本对函数规模近似线性，不是超线性——「拆函数=大幅降编译时间」的直觉是错的。
2. **真正的大头是 header inline 链**：`cimport/native_sigs.h` 把 pydecl 解析、
   `DeclParser`、`load()`、`class_info()`、`module_info()` 整条链写成 inline。任何调用点
   （哪怕只有 200 行）都会把这条链内联展开并参与 -O2 优化，实测把本应 ~1 s 的 TU
   推到 5–8 s。这是本轮的主攻点。

### 28.3 瘦身清单（全部逐字节等价）

**(a) `cimport/native_sigs.h` 实现下沉（主收益）**：773 → 56 行 header，新增唯一实例化
TU `src/cimport/native_sigs.cpp`（733 行）。下沉的实现：`detail::{valid_module_name, sigs_dir,
sig_rel_path, sig_path, resolve_type, default_symbol, to_literal_value, DeclParser,
rtfn_by_symbol, resolve_rt_symbols}` + 对外 API `{load, declared_class_type, make_func_info,
class_info, class_has_method, module_info, func_rtfn, find_const, is_declared, describe}`。
header 只留数据模型（`SigConst`/`NativeClass`）+ 声明；`thread_local` 缓存与错误路径
（fatal/exit）语义逐字不变。副作用：pydecl/parser/filesystem 等不再经本头传递，
含 `typecheck/annotation.h`、`typecheck/tc_query.h` 的 TU 一并变轻。

同窗口交替 A/B（源码树 base vs new，2 轮中位；只含本项 + 下面 (b)(c)，**不含** §29 的 TU 拆分）：

| TU | 改前 | 改后 | Δ | 备注 |
|---|---|---|---|---|
| typecheck/call_method_table | 9.86 | 2.73 | **−72%** | 7 处 `class_has_method` 调用点 |
| typecheck/builtin_sigs | 12.67 | 8.26 | **−35%** | `module_info()` |
| lower/module/import | 10.30 | 4.12 | **−60%** | `func_rtfn()/find_const()` |
| driver/modules | 9.00 | 5.31 | **−41%** | `is_declared()` |
| lower/method/method | 12.36 | 5.87 | **−52%** | `module_info()` |
| typecheck/annotation（对照） | 6.42 | 6.40 | 0% | 不含 native_sigs 调用点，验证窗口噪声 |

5 个受影响 TU 合计 **54.2 → 26.3 CPU·s（−51%）**。

**(b) `static const std::unordered_set<std::string>` → 编译期字面量表**：
`call_method_table.cpp` 11 处、`call_method.cpp` 2 处成员表改为 `const char* const[]` +
`in_list()` 线性查找（匿名 namespace 内 9 行 helper）。不再为每个 TU 展开 hashtable
模板的构造/初始化，语义（集合成员判定；表内重复项无影响）与生成码零变化。单测：
`call_method_table.cpp` 8.94 → 8.73 s（−2.2%）——本项是小头，主收益是 (a)。

**(c) 无用 include 清理**：`call_method.cpp` 去掉 `<cstdio>`、`<optional>`、
`model/module_info.h`、`cimport/native_sigs.h`（改前已无使用点，`-Werror` 下验证）。

**(d) `typecheck/typecheck.h`**：只加 5 个辅助函数声明（§29），传递扇入 42 → 45，
仍在本轮 `check_structure` 预算 45 内（未放宽任何预算）。

### 28.4 瘦身结论

- 头文件 inline 下沉是**真实、可复现**的单 TU 收益（−35%~−72%，5 TU 合计 −28 CPU·s）；
- 但它解释不了 clean J16 的墙钟：见 §29.4——拆 TU 带来的 4 个新 TU 首编成本与它同量级，
  净变化落在多租户噪声带内。若目标只有 clean，**只保留本节、回滚 §29 的 TU 拆分**
  更划算（预计 −1%~−2% CPU，热 TU 回到 ~14 s，二者不可兼得）。

## 29. R38b：`method_call` 分族拆 TU 与验收

### 29.1 拆分结构与行为不变性

`typecheck/call_method.cpp` 改前是单个 1080 行的 `TypeChecker::method_call`（一个函数），
按接收者 TyKind 族拆成 5 个私有成员函数，其中 4 个各自成为新 TU：

| 文件 | 行数 | 职责 |
|---|---|---|
| `src/typecheck/call_method.cpp` | 192 | 入口：Optional/联合接收者归一化、实参求值、Class 族、数值/Func/Exception/None/兜底、族分发 |
| `src/typecheck/call_method_seq.cpp` | 301 | List / Bytes / Str / Dict / Tuple / Set（容器/序列族） |
| `src/typecheck/call_method_async.cpp` | 276 | Generator / AsyncGenerator / Task / Future / Chan / AsyncEvent / AsyncLock / AsyncQueue / AsyncTimeout / AsyncSemaphore / AsyncTaskGroup |
| `src/typecheck/call_method_native.cpp` | 433 | Random / DateTime / TimeDelta / Path / Deque / Popen / Regex / Match / File |
| `src/cimport/native_sigs.cpp` | 733 | §28.3(a) 的声明式签名加载器唯一实例化 TU（本轮新增，非拆自 call_method） |

- 族间 TyKind 互斥；辅助函数返回 `nullptr` = 「本族不处理」，分发顺序无关；
  原单函数内的局部 lambda（`argc`/`elem`/`check_affix_tuple`）在各族内原样重建，诊断文案逐字不变；
- `CMakeLists.txt` 登记 4 个新 `.cpp`：C++ TU **233 → 237**（构建边 292 → 296）；
  同步 `docs/arch/00-overview.md`（237 cpp / 102313 行、短 cpp 104）——`check_size` 的
  文档数字校验因此保持通过（**未放宽任何预算**）；
- 拆分点处没有改判据、顺序或开关默认值；`typecheck.h` 只加声明。

### 29.2 逐字节证据（产物）

- 12 基准（`bench/compare`）+ 6 realistic（`bench/realistic`）：`pyadamas asm -O2` 输出
  **18/18 逐字节相同**（改前二进制 `/tmp/pyadamas-base` vs 改后 `build/c1/pyadamas`）；
- 抽样 6 个 `build --rebuild -O2` 可执行文件 sha256 相同：
  binary_trees `9861dd27…`、fannkuch `ea6ebd18…`、nqueens `d60b85f5…`、matmul `877da27e…`、
  wordfreq `faac3254…`、fib `d2ecc8f9…`（完整哈希见 §29.6 脚本输出）；
- full 闸门（`PYADAMAS_BIN=… SUITE_BUILD_DIR=… bash tools/checkall.sh --no-build --full`）：
  suite **808 ran ok / 0 失败**、difftest **738 用例 / 0 不一致**、bench-12x4 **48/48 逐字节一致**、
  win64_target / mn_skeleton / cache_key / binary_size / check_size 全部 PASS；
  perf-baseline 与 avx512/vect 指令数比对因 `perf_event_paranoid=4` SKIP（不是回退）。
  注：首次 full 闸门只在 `check_size` 的「文档数字校验」失败（233/102 与新结构不符），
  同步 `docs/arch/00-overview.md` 后重跑通过——属文档同步问题，不是行为差异。

### 29.3 单点增量（同窗口交替实测，ccache 关）

| 口径 | 改前 | 改后 | Δ |
|---|---|---|---|
| 热 TU `typecheck/call_method.cpp` 重编 wall（touch + `cmake --build -j16`） | **13.96 s** | **4.04 s** | **−71%** |
| 同上，TU 本身（`.ninja_log`） | 13.43 s | **3.48 s** | −74%（目标 <10 s ✅） |
| 中位 TU（`opt/cse.cpp`，×2 轮） | 3.47 / 3.46 s | 3.46 / 3.47 s | 0（不回升 ✅） |
| 较热 TU（`lower/match.cpp`，×2 轮） | 5.48 / 5.41 s | 5.37 / 5.42 s | −1%~0（不回升 ✅） |
| 拆出的 `call_method_seq/async/native`（隔离单编） | — | 5.1 / 4.2 / 5.2 s | 均 <10 s |

### 29.4 clean build J16：同窗口配对与判定（**未达成 <90 s**）

两轮「两棵树同时 `rm -rf` + configure + `cmake --build -j16`」配对（同事 agent 也在构建，
load 逐轮注记；绝对墙钟不可跨窗口比较）：

| 轮 | 窗口 load | 改前 wall | 改后 wall | 改前 CPU·s | 改后 CPU·s | 方向 |
|---|---|---|---|---|---|---|
| R1 | 54（另有并发构建） | 265.58 s | 264.14 s | 4088.6 | 4042.8 | −0.5% / −1.1% |
| R2 | 30 | 153.13 s | 156.92 s | 2517.1 | 2571.6 | +2.5% / +2.2% |

两轮方向相反、均在多租户噪声带内；R2 的 233 个共同 TU 逐 TU 中位比值 1.0074（≈1）。
逐 TU 归因（R2 `.ninja_log`，只作量级）：受影响 TU 合计 −50~−63 s（§28.3），但
`call_method` 一个 TU 拆成 5 个后首编成本 +22.7 s（单 TU 静载口径 +9 s），
新增 TU 首编与瘦身收益互相抵消；clean 总 CPU 净变化在噪声内。

**判定：clean J16 100.8 → <90 s 本轮未达成，也不声称有可测提速。** 与 §23（R34）
结论一致：拆 TU 不降 clean 总 CPU，本轮新增 TU 的首编成本恰好与头文件收益同量级。
若要优先 clean：按 §28.4 只保留瘦身、回滚本节的 TU 拆分（预计 −1%~−2% CPU，热 TU 回 ~14 s）。

### 29.5 未验证 / 风险 / 负结论

- **未验证：轻载独占 runner 的 clean J16**。本机两轮配对 load 54/30 且方向相反，
  <90 s 需要 −11% 才成立，当前数据不支持任何 clean 提速声明；建议在独占 CI（`ubuntu-latest`
  或空闲 48 核）用 §29.6 的配对脚本复测。
- 未测编译器自身吞吐：native_sigs 外部符号化只减少内联（调用点在编译器运行期，量级 ~ns），
  但未做 pyadamas 自身「编译用户程序」的 A/B；生成码逐字节相同已保证不影响用户程序。
- 拆分收益对「改哪个文件」敏感：改 `call_method.cpp` 4.0 s、seq/async/native 4~6 s、
  `native_sigs.cpp` ~8 s——目标文件 call_method 已达标，但 native_sigs.cpp 是新的单点。
- 负结论 1：拆巨型函数本身不降编译时间（−6%），不要把它当 clean 手段；
  负结论 2：只增 TU 不降总 CPU（+4 TU 首编 ≈ +9 CPU·s 静载），clean 中性偏负。
- 未跑 ASan/全量 ASan：本轮无 runtime/内存布局/codegen 改动，按 AGENTS §3 不需要。

### 29.6 复现命令

```bash
# 0) 独立 worktree（不碰 build/lead）；对照树 @ 同一 commit
git -C /src/luo-proj/pyadamas worktree add -b p47-tuhot /src/luo-proj/.wt/p47-tuhot 6f96aac7
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p47-tuhot-base 6f96aac7

# 1) 相位数据：取该 TU 的编译命令，加 -ftime-report（-ftime-report-details 看子相位）
python3 - <<'EOF'
import json,shlex,subprocess
cc=json.load(open('build/tuhot-base/compile_commands.json'))
e=[x for x in cc if x['file'].endswith('/typecheck/call_method.cpp')][0]
a=shlex.split(e['command']); out=[]; i=0
while i<len(a):
    if a[i] in ('-o','-c'): i+=2; continue
    if a[i]==e['file']: i+=1; continue
    out.append(a[i]); i+=1
subprocess.run(out+['-ftime-report','-o','/tmp/x.o','-c',e['file']],cwd=e['directory'])
EOF

# 2) 热 TU / 中位 TU 单点增量（两棵树同窗口交替；ccache 关）
touch src/typecheck/call_method.cpp && time cmake --build build/c2 -j16
touch src/opt/cse.cpp && time cmake --build build/c2 -j16

# 3) clean J16 配对（两棵树同时 rm -rf + configure + build；多租户需同窗口）
( cd ../p47-tuhot-base && rm -rf build/c2 && cmake -S . -B build/c2 -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF && \
    /usr/bin/time -f 'base %e %U %S' cmake --build build/c2 -j16 ) &
( cd ../p47-tuhot && rm -rf build/c2 && cmake -S . -B build/c2 -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF && \
    /usr/bin/time -f 'new %e %U %S' cmake --build build/c2 -j16 ) & wait

# 4) 逐字节：18 组 asm + 6 组可执行 sha256
B=/tmp/pyadamas-base; N=$PWD/build/c1/pyadamas
for f in bench/compare/*.py bench/realistic/*.py; do case $f in *run_*) continue;; esac
  $B asm -O2 $f > /tmp/a.s && $N asm -O2 $f > /tmp/b.s && cmp /tmp/a.s /tmp/b.s || echo DIFF $f; done
for b in binary_trees fannkuch nqueens matmul wordfreq fib; do
  $B build --rebuild -O2 -o /tmp/$b.base bench/compare/$b.py
  $N build --rebuild -O2 -o /tmp/$b.new bench/compare/$b.py
  sha256sum /tmp/$b.base /tmp/$b.new; done

# 5) full 闸门（私有构建；不碰 build/lead）
PYADAMAS_BIN=$PWD/build/c1/pyadamas SUITE_BUILD_DIR=/tmp/tuhot-gate \
  bash tools/checkall.sh --no-build --full
```



## 30. R39：`native_sigs.cpp` 单 TU 733 行按功能拆分 + clean J16 复评

### 30.1 口径与基线

- 源码：独立 worktree `/src/luo-proj/.wt/p49-nsplit`（分支 `p49-nsplit`）@ `60eab05f`；
  对照树 `/src/luo-proj/.wt/p49-nsplit-base`（detached，@ 同 commit）；
- 构建：两棵树各自的私有目录 `build/ns`，`-DCMAKE_BUILD_TYPE=Release`（`-O2 -DNDEBUG`）、
  `-DPYADAMAS_USE_CCACHE=OFF`；**不碰 `build/lead`**；GCC 15.2.0 / CMake 4.2.3 /
  Ninja 1.13.2，48 逻辑核；
- 多租户：clean 配对为两棵树**同窗口并发**（各 `-j16`）；热 TU 为两棵树**同窗口交替**；
  窗口 load 在 7–40 波动，逐表注记。

### 30.2 拆分结构（行为逐字节不变）

R38b 把 `native_sigs.h` 的 inline 链下沉成唯一的 733 行 TU `cimport/native_sigs.cpp`
（§28.3a）。R39 按**依赖边界**把它拆成两个 TU + 一个内部模型头：

| 文件 | 行数 | 职责 | 依赖 |
|---|---|---|---|
| `src/cimport/native_sigs_impl.h` | 102 | 内部中间表示 `SigParam/SigFunc/SigClass/ModuleSig` + `load()` 声明 | 只 `native_sigs.h` + 模型头 |
| `src/cimport/native_sigs_parse.cpp` | 512 | 读文件/路径防护、pydecl 解析、`DeclParser`、运行期符号反查、`thread_local` 解析缓存、`load()` | pydecl/syntax/annotation/filesystem（重） |
| `src/cimport/native_sigs.cpp` | 188 | `declared_class_type`（声明类→TyKind）、`make_func_info`、对外接口（`class_info`/`module_info`/…） | 模型头（轻） |

- 拆的是**函数与依赖**，不是语义：解析结果、缓存键、错误文案与退出路径、`thread_local`
  语义逐字不变；`load()` 变成跨 TU 外部符号（不再内联进各个对外函数）；
  `declared_class_type`/`make_func_info` 收进匿名 namespace（原本也只有本 TU 用）；
- C++ TU 数 237 → 238（`CMakeLists.txt` +1 个 .cpp）；`docs/arch/00-overview.md` 的规模
  数字同步（238 cpp / 102252 行 / 105 短 cpp，`tools/check_doc_numbers.py` 通过）；
- 没有新开关、没有改默认值、没有 benchmark 特判。

### 30.3 单点增量（静载隔离 + 热 TU 同窗口配对）

静载单 TU 编译（直接复用 compile_commands 命令，无 ccache，串行 3 轮取中位）：

| TU | 改前 | 改后 | Δ |
|---|---|---|---|
| `cimport/native_sigs.cpp`（单 TU 版） | **8.44 s**（8.39/8.53/8.44） | 拆为下两行 | — |
| `cimport/native_sigs_parse.cpp` | — | **6.92 s**（6.89/6.94/6.92） | −18% vs 8.44 |
| `cimport/native_sigs.cpp`（编译器视图） | — | **3.50 s**（3.50/3.52/3.50） | −59% vs 8.44 |
| `opt/cse.cpp`（中位 TU 对照） | 2.99 s（2.97/3.01） | 2.99 s | 0 |

热 TU（`touch <file>` + `cmake --build build/ns -j16`，两棵树同窗口交替 2 轮；
WALL 含链接，TU 取自 `.ninja_log`）：

| 编辑对象 | 改前 WALL / TU | 改后 WALL / TU | ΔWALL |
|---|---|---|---|
| 编译器视图 / 类型映射（`native_sigs.cpp`） | 8.80/8.83 s，TU 8.28/8.32 | **4.08/3.98 s，TU 3.56/3.47** | **−54%** |
| 解析 / 诊断（`native_sigs_parse.cpp`） | 同上 | 7.59/7.51 s，TU 7.08/6.98 | −14% |
| 中位 TU 对照（`opt/cse.cpp`） | 3.57/3.49 s，TU 3.05/2.98 | 3.52/3.51 s，TU 3.00/3.00 | 0（窗口稳定） |

读法：**编辑延迟取决于改的是哪一半**——改原生类映射/对外接口 −54%（8.8→4.0 s），
改声明文件解析 −14%（8.8→7.5 s）。拆 TU 不会把 parse TU 的 6.9 s 变成 0，它把
「单点 8.8 s」变成两个更小的点（6.9 / 3.5 s）；代价是总首编 CPU 略升
（8.44 → 10.42 s，+23%，= 多 1 个 TU 的公共头解析成本）。

**顺带实测的排名**：静载下真正的 Top TU 是 `main.cpp`（9.18 s，9.41/8.95），
`cimport/native_sigs.cpp` 8.44 s 排第 2，`backend/codegen.cpp` 6.39–6.48 s 排第 3。
R38b §28 的「Top TU」是当时那批 TU 内的排名；下一步若继续追热 TU，应先看
`main.cpp` / driver 头链，而不是 native_sigs。

### 30.4 clean build J16：同窗口配对（2 轮 + 1 轮校准）与判定

每轮两棵树同时 `rm -rf build/ns` + configure + `cmake --build -j16`（ccache 关）；
`/usr/bin/time` 的 user+sys 为 CPU·s。校准轮是**同源码两棵树**，用于证明配对噪声：

| 轮 | load 起始 → 结束 | 改前 WALL | 改后 WALL | 改前 CPU·s | 改后 CPU·s | ΔWALL | ΔCPU |
|---|---|---|---|---|---|---|---|
| 校准（同源码） | 7.3 → 40 | 199.80 | 199.87 | 3235.2 | 3227.2 | +0.04% | −0.25% |
| R1 | 7.3 → 34 | 203.04 | 200.64 | 3134.7 | 3139.6 | −1.18% | +0.16% |
| R2 | 34 → 40 | 191.20 | 189.45 | 3075.1 | 3095.4 | −0.92% | +0.66% |

- 方向：wall 两轮都低 ~1%，CPU 两轮都高 0.2–0.7%（多的正是 parse TU 首编的公共头成本）；
- 幅度：wall −1% 与同源码校准的 0.04% 相比方向一致，但 1.7–2.4 s 的绝对量仍小于
  R34/R38b 观察到的跨窗口 ±2.5% 波动；**不声称 clean 提速**，判定 **clean J16 中性**
  （不是回归，也不是提速）；
- 干净构建里 native_sigs 的边时长（`.ninja_log`，同窗口并发口径）：改前 11.1–11.3 s；
  改后 parse 9.3–11.0 s + api 6.0–8.1 s；287 个共同 TU 的逐 TU 中位比值
  **0.998 / 1.009**（窗口噪声内，无系统性变化）；
- 为什么 clean 不变：clean wall ≈ **全部 TU 的 CPU 总量 / 16**（本轮静载量级
  ≈3100 CPU·s / 16 ≈ 195 s），单个 TU 再慢也不是关键路径；clean 下最大的边是
  `main.cpp` 的 32–52 s，native_sigs 的 11 s 只是并行池里的一格。

### 30.5 取舍矩阵与结论（**保留拆分**；clean 目标降级为「本阶段不追」）

| 口径 | R38b 单 TU（733 行） | R39 拆 2 TU（本分支） | 取舍 |
|---|---|---|---|
| clean J16 wall | 基线 | −0.9%～−1.2%（≈噪声，§30.4） | 不是保留理由，也不是反对理由 |
| clean J16 CPU | 基线 | +0.2%～+0.7%（多 1 TU 公共头） | 代价 <1%，可接受 |
| 编辑原生类映射/接口（热 TU） | 8.8 s | **4.0 s** | **主收益：保留** |
| 编辑解析/诊断（热 TU） | 8.8 s | 7.5 s | 次收益 |
| Top 热 TU | 8.4 s（第 2；main.cpp 9.2 s 第 1） | 6.9 s | 单点下降但未消失 |
| 行为 | — | 18/18 asm + 8/8 可执行 sha256 逐字节相同（§30.6） | 无回退 |

结论：

1. **保留**按依赖边界的 2 TU 拆分：clean 中性（CPU +<1%）、常见编辑（`declared_class_type`/
   对外接口）热 TU **−54%**、解析编辑 −14%，且两个新 TU 都 <10 s；
2. **clean J16 目标降级为「本阶段不追」**：R34（§23）、R38b（§29.4）、R39（本§）三轮一致——
   拆 TU 不降 clean 总 CPU，clean 的杠杆是**减少总编译 CPU**（头文件卫生/去重/减少模板实例化），
   不是把某个 TU 切小；若目标只有 clean，保留 R38b §28 的瘦身、回滚所有 TU 拆分更划算
   （预计 −1%～−2% CPU），但代价是热 TU 回到 8.4 s；
3. 下一步继续追热 TU：先看 `main.cpp`（9.2 s）与 driver 头链。

### 30.6 验证与复现

- 逐字节（改前二进制 = 基线树 clean 构建，改后 = 拆分树 clean 构建）：
  12 基准（`bench/compare`）+ 6 realistic（`bench/realistic`）的 `asm -O2` **18/18 相同**；
  `asm -O0` 抽样 3/3 相同；`build --rebuild -O2` 可执行 sha256 抽样 **8/8 相同**
  （binary_trees `f0dfec58…`、fannkuch `2c5c2844…`、nqueens `4372e2c2…`、matmul `b2a44445…`、
  wordfreq `c035535b…`、fib `53f8c26e…`、collatz `55f61d56…`、sieve `41754e29…`）；
  两次 clean 重建的编译器二进制各自 sha256 相同（base `1ee08aac…`、split `24c13e50…`）；
- full 闸门（`PYADAMAS_BIN=<split 编译器> SUITE_BUILD_DIR=/tmp/nsplit/gate
  bash tools/checkall.sh --no-build --full`）：全部通过：suite **808 ran ok / 0 失败**、difftest **738 用例 / 0 不一致**、check_size、binary_size、win64_target、mn_skeleton、cache_key、bench-12x4 **48/48 逐字节一致**；avx512_vect/vect-variants/perf-baseline 因本机 perf 不可用 SKIP（不是回退）。总耗时 2:34。
- 复现命令：

```bash
git -C /src/luo-proj/pyadamas worktree add -b p49-nsplit /src/luo-proj/.wt/p49-nsplit 60eab05f
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p49-nsplit-base 60eab05f
cd /src/luo-proj/.wt/p49-nsplit-base && cmake -S . -B build/ns -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF && cmake --build build/ns -j16
cd /src/luo-proj/.wt/p49-nsplit && cmake -S . -B build/ns -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF && cmake --build build/ns -j16

# 静载单 TU：取 compile_commands 里该 TU 的命令（去掉 -o/-c/源文件）后
# 加 "-o /tmp/x.o -c <file>" 用 /usr/bin/time 计时，串行 3 轮取中位。
# 热 TU：touch <file> && time cmake --build build/ns -j16（TU 时长看 .ninja_log）。
# clean J16 配对：两棵树各自 rm -rf build/ns → configure → 同窗口并发
#   /usr/bin/time -f '%e %U %S' cmake --build build/ns -j16
```

# 114 — R53 编译速度：check.cpp 按功能拆分（单点 −79%，簇合计 +46.8%，clean 中性）

> 基线 master `9e778380`（R52 合并后）。私有 worktree `/src/luo-proj/.wt/p423-checkcpp`（分支
> `p423-checkcpp`）、私有构建目录 `build/checkcpp`；基线对照组 = 同 commit 独立 worktree
> `/src/luo-proj/.wt/p423-checkcpp-base` + `build/base`。**未触碰 build/lead**。
> 机器：Xeon Gold 6252（本会话 cpuset 24-47,72-95），g++ 15.2.0 / clang++ 21.1.8；
> 多租户共享机（同时有其它轮次代理的构建），load 逐行注记；单 TU 与增量测量一律 `taskset -c 46`。

## 0. 结论摘要

1. **实施**：`driver/check.cpp`（422 行）按 R52 `110-r52-headers.md` §7.4-1 的纯代码移动法拆成 3 个 TU：
   `check.cpp`（入口 `load_check_lookup`/`check_hard_errors`，42 行）、`check_load.cpp`（依赖加载
   `check_preload`/`check_load_file`/`check_load` + 硬错误计数，247 行）、`check_info.cpp`（接口拍平
   `check_build_info`，171 行），共用状态/内部声明放 `driver/check_internal.h`（71 行）。**函数体逐字节不变**
   （`check_load_file` 3937 B、`check_load` 4484 B、入口预扫描块与拆分前逐字符相同；`check_build_info` 主体
   7759 B，去掉被提到调用点的 `auto* sc = tc.module_scope();` 一行后与拆分前逐字符相同，见 §2）。
2. **单点（隔离单编 ABBA，min）**：`check.cpp` **7.60 → 1.60 s（−79%）**；拆出的两个逻辑 TU 分别为
   `check_load.cpp` 5.49 s（−28%）、`check_info.cpp` 4.07 s（−46%）。R52 口径（8.54 s）下 check.cpp 为 −81%。
3. **真实编辑延迟（`touch` + `ninja -j16 pyadamas`，ccache OFF，含链接）**：`check.cpp` **8.36 → 2.08 s（−75%）**；
   `check_load.cpp` 6.13 s、`check_info.cpp` 4.58 s（原 check.cpp 8.36 s → −27%/−45%）。
4. **簇合计反而上升**：3 个 TU 单编合计 **11.16 s vs 7.60 s（+46.8%）** —— 同一头链被 3 个 TU 各解析一次
   （parse 1.65→3.74 s）、模板/内联产物重复实例化（lang. deferred 1.22→1.36、opt+gen 4.72→6.05 s）。
   2-way 变体（入口 + 合并逻辑 TU）实测 1.60+7.40=9.00 s（+18.4%），主逻辑 TU 7.40 s（−3%）。
   **R52 “新 TU 首编 ≈ 拆出节省”对 3-way 不成立**（只对 2-way 近似）。
5. **clean J16（ccache OFF，ABBA 四棵 clean 构建）**：CPU **−0.09%**、wall −0.15%（详见 §4），在 R52 口径 ±2%
   噪声带内、也低于本机 clean 分辨率的 ±0.3%（隔离单编预期 +3.56 CPU·s = +0.30%）→ **clean 中性成立**；但 driver 簇 CPU
   由 88.73 回到约 92.3（+4.0%），即 R52 头链瘦身的 −4.28 CPU·s 大部分被本轮 3-way 拆分抵消。
6. **零差异**：全语料 **856/856 `asm -O2`**（stdout+stderr+rc 三口径 sha256 逐字节相同）、tests/run **745/745 `check`**、
   **745/745 `check --imports`** 输出逐字节相同；`tests/check_imports.sh` 4/4；T5 全闸门全绿（含 difftest 全量、
   bench-12x4 48/48 逐字节、自举全套、stage2 fixed-point）——见 §5/§6。
7. **目标判定**：R52 §7.4-1 的「单点 −40%」**达成且超过预估**（−75~79%）、「clean 中性」**达成**；但它是
   **编辑延迟局部化**而不是“编译更快”：总编译量 +46.8%，改哪个文件才决定收益（入口 2 s / 主逻辑 4.1–5.5 s）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 源码 | 基线 worktree `p423-checkcpp-base` @ `9e778380`；改动 worktree `p423-checkcpp`（分支 `p423-checkcpp`，实现 commit `80043fa6`） |
| 构建目录 | `build/base`（基线）/ `build/checkcpp`（改动）：`cmake -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF` |
| 单 TU | `/usr/bin/c++ -I <W>/src -I <W>/build/<dir> -O2 -DNDEBUG -std=c++23 -ftime-report -c <TU>`，ABBA 交替、`taskset -c 46`、取 min（隔离单编 2 次/TU，窗口 load 5.7–6.4） |
| 增量 | `touch src/driver/<TU> && /usr/bin/time -f '%e %U %S' ninja -C <dir> -j16 pyadamas`（ccache OFF，含链接），ABBA 2 轮、取第 2 轮（窗口 load 5.7→11.8；第 1 轮有一次外部尖峰弃用，见 §3.2） |
| clean | 每棵构建先 `ninja -t clean`，再 `ninja -C <dir> -j16`（默认 all），顺序 B/M/M/B，`/usr/bin/time` 取 wall+user+sys；窗口 load 7.5–18.7 |
| 相位 | GCC 15 `-ftime-report`（parsing / lang. deferred / opt and generate） |
| 零差异 | 两侧编译器从**同一 cwd=基线 worktree**、同一相对源码路径运行，`PYADAMAS_STDLIB_DIR=<基线>/stdlib` 固定、各自私有 `PYADAMAS_CACHE_DIR`（asm 输出内嵌源码绝对路径与路径哈希 quad，跨 worktree 直接比会产生假差异） |

## 2. 拆分设计（纯代码移动）

| 文件 | 行数 | 内容 | 拆分后不再需要的重头链 |
|---|---|---|---|
| `src/driver/check.cpp` | 42 | `load_check_lookup`（建 `CheckCtx`/`canonical_path`/闭包/调 `check_preload`）、`check_hard_errors` | 词法/语法/反糖/类型检查/契约/接口编解码（lexer.h 887 行内联体、typecheck.h→types.h/join.h 等） |
| `src/driver/check_load.cpp` | 247 | `check_preload`、`check_load_file`、`check_load`、`g_check_hard_errors` 定义、`CheckCtx::~CheckCtx` 定义 | —（承载原 check.cpp 的全部重链） |
| `src/driver/check_info.cpp` | 171 | `check_build_info`（接口拍平） | lexer/parser/desugar/module_io/contract/builtin_sigs/typecheck.h（改为 tc_state.h + ir/module.h + pa_format） |
| `src/driver/check_internal.h` | 71 | `CheckCtx`（含 out-of-line 析构，使入口 TU 不必 include typecheck.h）、`extern int g_check_hard_errors`、3 个内部函数声明 | — |

- **唯一跨 TU 状态**是原 `check.cpp` 匿名名字空间里的 `g_check_hard_errors`（依赖侧硬错误计数）：改为
  `pyadamas::check_detail` 命名空间外部链接、定义在 `check_load.cpp`（唯一递增点不变），读取点仍是
  `check_hard_errors()`（check.cpp）。check 模式单线程，普通 int 语义不变。
- 公开接口（`build_check.h` 的 `CheckLookup`/`load_check_lookup`/`check_hard_errors`）、错误文本、诊断顺序均未改。
- 纯移动证据（脚本用花括号配平从 `9e778380:src/driver/check.cpp` 提取函数体，与新文件逐字符比较）：
  `check_load_file` **3937 B identical**、`check_load` **4484 B identical**、`load_check_lookup` 内被搬走的预扫描块
  **identical**、`check_hard_errors` 与闭包尾部 **identical**；`check_build_info` 主体（`auto info=` 起，7759 B）除
  `auto* sc = tc.module_scope();` 一行外 **identical**（该行因结构预算提到调用点，见下条）。均对 `9e778380` 原文校验。
- **结构预算**（`tools/check_structure.py`，`typecheck.h` 传递扇入预算 45 **只降不升**）：初版 `check_info.cpp`
  直接 include typecheck.h 会把扇入顶到 46 → 把 `check_build_info` 入参从 `TypeChecker&` 收窄为 `const Scope*`
  （调用点 `tc->module_scope()` 语义不变，函数体只少这一行），`check_info.cpp` 改 include `tc_state.h`，
  扇入回到 45。副作用：`check_info` 单编 5.22→4.07 s、3 TU 合计 12.24→11.16 s。
- 头链口径（`g++ -H`，`-fsyntax-only`）：`check.cpp` include 事件 390→375、去重头 321→307；`check_load.cpp`
  仍是 390/321；`check_info.cpp` 379/311（初版 include typecheck.h 时 382/314）—— 拆分**没有减少**每个逻辑
  TU 的传递头链，只是把重链集中到 2 个 TU。

## 3. 数据

### 3.1 隔离单编 ABBA（min；窗口 load 5.7–6.4）

| TU | TOTAL (s) | parse | lang. deferred | opt and generate |
|---|---|---|---|---|
| 基线 `driver/check.cpp` | **7.60** | 1.65 | 1.22 | 4.72 |
| 改后 `driver/check.cpp` | **1.60（−79%）** | 1.02 | 0.27 | 0.31 |
| 改后 `driver/check_load.cpp` | 5.49（−28%）* | 1.60 | 0.63 | 3.25 |
| 改后 `driver/check_info.cpp` | 4.07（−46%）* | 1.12 | 0.46 | 2.49 |
| **3 TU 合计** | **11.16（+46.8%）** | 3.74（+2.09） | 1.36（+0.14） | 6.05（+1.33） |

\* 相对基线**整个** check.cpp 7.60 s。相位取自 `-ftime-report`（与 min wall 有 ≤0.03 s 舍入差）。
初版实现（`check_info.cpp` 尚 include typecheck.h）对应值分别为 5.22 s / 合计 12.24（+63%）；收窄入参后为表中值。

读法：`check.cpp` 降到 1.60 s 是因为它只剩入口/上下文创建；同时 3 个 TU 各解析一次同样重的头链
（parse 合计 +2.09 s 占增量一半以上），并各自实例化/优化一份模板与内联产物（deferred+optgen +1.47 s）。
`check_build_info` 的 opt+gen 大头（2.49 s）原先也全在 check.cpp 里，拆分只是把它单独暴露出来。

### 3.2 真实增量编辑延迟（`touch`+`ninja -j16 pyadamas`，ccache OFF，含链接；load 5.7→11.8）

| 文件 | 基线 | 改后 | Δ |
|---|---|---|---|
| `src/driver/check.cpp` | 8.36 / 8.68 s | **2.13 / 2.08 s** | **−75.1%** |
| `src/driver/check_load.cpp` | （原 check.cpp 8.36 s） | 6.13 / 6.31 s | −26.7% |
| `src/driver/check_info.cpp` | （原 check.cpp 8.36 s） | 4.65 / 4.58 s | −45.2% |

第 1 轮（load 4.7 起步，但出现一次外部尖峰，base 22.78 s 弃用）为 base 8.52、check 2.26、load 5.98、
info 4.80/5.34 —— 与第 2 轮一致（±5% 内）。

### 3.3 变体对照：2-way 拆分（仅 probe 编译，未提交）

若只把「入口」拆出去、`check_load`+`check_info` 合并成一个 TU：

| 方案 | TU 构成 | 合计 | 最大 TU |
|---|---|---|---|
| 3-way（本分支） | 1.60 + 5.49 + 4.07 | **11.16（+46.8%）** | 5.49（−28%） |
| 2-way probe | 1.60 + 7.40 | **9.00（+18.4%）** | 7.40（−3%） |

（2-way 的合并 TU 相位：parse 1.63 / deferred 1.19 / opt+gen 4.58 = 7.40 s。）2-way 对 clean 更友好，
但主逻辑编辑延迟几乎没有改善；3-way 牺牲簇 CPU 换「每个功能块都 <5.5 s」。

## 4. clean J16（ccache OFF，ABBA 四棵 clean 构建）

| # | 构建 | wall (s) | user+sys (CPU·s) | load (1min) |
|---|---|---|---|---|
| 1 | BASE1 | 80.07 | 1182.18 | 6.81 → 15.29 |
| 2 | MOD1 | 79.83 | 1178.76 | 15.29 → 17.36 |
| 3 | MOD2 | 79.71 | 1176.60 | 17.36 → 17.96 |
| 4 | BASE2 | 79.70 | 1175.35 | 17.96 → 18.27 |

- 同配对：MOD1/BASE1 wall **−0.30%**、CPU **−0.29%**；MOD2/BASE2 wall **+0.01%**、CPU **+0.11%**；
  平均 wall **−0.15%**、CPU **−0.09%**。
- 定量对照：隔离单编增量 +3.56 CPU·s（7.60→11.16），分母 ≈1180 CPU·s → 预期 **+0.30%**；实测 −0.09%，
  方向与预期相反但在本机 clean 分辨率（同配对噪声 ±0.3%，且存在 BASE1 1182→BASE2 1175 的顺序效应）以下。
- 结论：**clean wall 与 CPU 都在噪声带内（±2%，R52 同口径）→ clean 中性**；真实代价 +3.56 CPU·s
  被 driver 簇只占 clean 总 CPU ~6% 稀释到不可分辨。

## 5. 零差异证据（生成代码 / check 行为）

1. **全语料 asm**：`tests/run/*.py` 745 + `bench/*/*.py` 111（排除 `run_compare.py`）共 **856 文件**，
   两侧编译器 `asm -O2` 的 stdout sha256、stderr sha256、退出码逐文件比较：**856/856 完全一致**。
2. **check 行为**：`tests/run/*.py` 745 文件，`check`（默认）逐文件 rc/stdout/stderr sha256：**745/745 一致**；
   `check --imports`（唯一走 check.cpp import 图加载的路径）：**745/745 一致**。
3. `tests/check_imports.sh`：**4/4 通过**（默认不加载 import 图 / --imports 拒绝并给模块属性消息 /
   `os.path` 子模块链 / 循环 import 终止）。
4. T5 闸门内 bench-12x4：**48/48 产物逐字节相同**；check_size 的 typecheck.h 传递扇入保持 45（结构预算不升）；canonical 417/417（见 §6）。

## 6. 闸门（T5：`--merge --full`）

- 环境：`PYADAMAS_BIN=$PWD/build/checkcpp/pyadamas SUITE_BUILD_DIR=$PWD/build/checkcpp CHECKALL_SKIP_BUILD=1 bash tools/checkall.sh --merge --full --base 9e778380`（worktree 内，未碰 `build/lead`；ccache OFF）。
- **结果：GATE_EXIT=0，TOTAL 10:19.32（全部通过）**：

| 门 | 结果 | 判据 |
|---|---|---|
| suite | **PASS 814 ran ok / 0 失败**（52.11s） | 全量套件 |
| difftest（T1 全量） | **PASS 744 用例 / 0 不一致**（23.50s） | -O0 vs -O2 生成产物 |
| check_size | PASS（7.28s）；结构预算：typecheck.h 传递扇入保持 45、cpp 计数已同步 241/109 | ≤1200 行 + 结构预算 + 文档数字机检 |
| binary_size / win64_target | PASS（0.14s / 4.21s） | 产物体积、cross-target（wine 实跑 12 例逐字节） |
| mn_skeleton | PASS（2.31s） | M:N 骨架 M=3 vs M=1 |
| netbench | PASS（48.32s） | A/B M=1,4,8×7 + 缩放 + 稳定性×10 |
| selfhost-ast | **PASS 740/740**（36.53s） | 自举前端对拍 |
| selfhost-check | **PASS 878/878**（81.69s） | 自举类型检查对拍 |
| selfhost-canonical | **PASS 417/417（ir_ok 417、asm 429,343 行；run-ok 84/333 抽样）**（79.82s） | canonical 逐字节 |
| selfhost-e2e / -io | **PASS 36/0（负例 26/0）**、**PASS 10/0×4 口径**（20.79s / 15.91s） | 端到端 |
| fixedpoint（T4-FIXPOINT，强制新鲜） | **PASS 2:24.95：P1==P2（2,745,549 行逐字节）、stage2==stage3、行为等价 43/48（skip 5）** | stage2 不动点 |
| cache_key / bench-12x4 / pin-realistic | **PASS（53.18s / 48/48 逐字节 / 37.13s）** | 缓存失效键、12 基准×4 档、realistic 钉核 A/B |
| avx512_vect / vect-variants / perf-baseline | **SKIP**（本机 `perf_event_paranoid=4`、无 CAP_PERFMON） | 与代码无关，R51/R52 同口径 |
| git-status | PASS（2 项变更 = 工作树差异） | — |

说明：本轮只动 `src/driver/` 的纯代码移动，没有改 selfhost/ 输入、runtime/ 或 codegen；canonical 417/417 与
R52 基线一致（旧例零回归），fixedpoint 为新鲜跑（T5 强制无缓存）。

## 7. 结论、目标判定与负结论

### 7.1 目标判定

| 目标（R52 §7.4-1） | 实测 | 判定 |
|---|---|---|
| check.cpp 单点 −40%（估 8.5→4.5–5 s） | 隔离单编 **8.54→1.60**（R52 窗口口径 −81%）/ 本窗口 **7.60→1.60（−79%）**；真实增量 **8.36→2.08（−75%）** | **达成（超过预估）** |
| clean 中性 | clean J16 wall −0.15% / CPU −0.09%（±2% 噪声内；同配对分辨率 ±0.3%） | **达成** |
| 行为/生成代码零差异 | asm 856/856、check 745/745、check --imports 745/745、T5 全绿 | **达成** |

### 7.2 负结论与风险

1. **拆 TU 不减少总编译量，这次反而 +46.8%**（7.60→11.16 单编 CPU·s）：3 个 TU 各解析一遍同样的头链
   （parse +2.09 s）、各实例化一份模板/内联产物（+1.47 s）。R52 §7.4-1 的「新 TU 首编 ≈ 拆出节省」
   对 3-way 不成立；2-way 才近似（+18.4%）。**不要用 split TU 解释 clean 收益，这次是 clean 成本。**
2. **「单点 −40%」是编辑延迟局部化，不是编译更快**：收益只对「编辑对应文件」成立。历史改动点主要在
   import 图/unknown 策略（现在在 `check_load.cpp`，5.5 s，−28%）与接口拍平（`check_info.cpp`，4.1 s，−46%）；
   check.cpp 本身只剩入口（改它的场景少）。若目标是 clean 吞吐，应判负、不合并。
3. parse 成本按 TU 数线性放大：同一头链解析 3 次（1.65→3.74 s）。头链越重/拆分越多，clean 代价越大；
   「clean 中性」只在 driver 簇占比小（~6%）时成立，换成 typecheck/lower 簇同法会明显变差。
4. 拆出的 TU 仍各自包含 typecheck.h/lexer.h 等重链（`check_info.cpp` 311 去重头、`check_load.cpp` 321），
   后续若继续按功能细分，边际收益会迅速递减（第 4 刀起 parse 重复成本超过单点收益）。

### 7.3 建议

- 若 lead 的验收只看「check.cpp 单编数字 + clean 中性」：本分支（3-way）满足，且所有功能块编辑延迟 ≤5.5 s。
- 若更在意 clean CPU（本轮实测在噪声内，预期代价 +0.3%）与最小改动面：2-way 变体（+18% 簇 CPU、入口 −79%）是更保守的折中；
  数据见 §3.3，需另做一次纯移动实现（约 20 min）。
- 若 clean 吞吐是硬指标：**不推荐**任何拆 TU 方案（R51 §5.4 结论在 driver 簇同样成立）。

## 8. 复现

```bash
# 两棵树
git -C /src/luo-proj/pyadamas worktree add -b p423-checkcpp /src/luo-proj/.wt/p423-checkcpp 9e778380
git -C /src/luo-proj/pyadamas worktree add --detach /src/luo-proj/.wt/p423-checkcpp-base 9e778380
cmake -S /src/luo-proj/.wt/p423-checkcpp-base -B /src/luo-proj/.wt/p423-checkcpp-base/build/base \
      -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF
cmake -S /src/luo-proj/.wt/p423-checkcpp -B /src/luo-proj/.wt/p423-checkcpp/build/checkcpp \
      -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_USE_CCACHE=OFF

# 隔离单编（ABBA，取 min；相位用 -ftime-report）
taskset -c 46 /usr/bin/c++ -I $W/src -I $W/build/<base|checkcpp> -O2 -DNDEBUG -std=c++23 -ftime-report \
    -c $W/src/driver/check.cpp -o /tmp/check.o

# 真实增量
touch /src/luo-proj/.wt/p423-checkcpp/src/driver/check.cpp
/usr/bin/time -f '%e %U %S' ninja -C /src/luo-proj/.wt/p423-checkcpp/build/checkcpp -j16 pyadamas

# clean J16（ABBA，每棵先 ninja -t clean）
ninja -C <dir> -t clean && /usr/bin/time -f '%e %U %S' ninja -C <dir> -j16

# 零差异：同一 cwd 同一相对路径运行两侧编译器（见 §1 说明）
cd /src/luo-proj/.wt/p423-checkcpp-base
for f in $(ls tests/run/*.py bench/*/*.py | grep -v run_compare); do
  PYADAMAS_STDLIB_DIR=$PWD/stdlib PYADAMAS_CACHE_DIR=/tmp/mc-base $BW/build/base/pyadamas asm -O2 "$f" \
    >/tmp/o 2>/tmp/e; echo "$f $? $(sha256sum </tmp/o) $(sha256sum </tmp/e)"; done > /tmp/asm-base.txt
# 同法换 $MW/build/checkcpp/pyadamas + /tmp/mc-mod → diff 期望无输出

# T5 闸门（私有构建，未碰 build/lead）
PYADAMAS_BIN=$PWD/build/checkcpp/pyadamas SUITE_BUILD_DIR=$PWD/build/checkcpp CHECKALL_SKIP_BUILD=1 \
  bash tools/checkall.sh --merge --full --base 9e778380
```

## 9. 与 R51/R52 的关系

本轮落实 R52 `110-r52-headers.md` §7.4-1（hdr1 建议 ①）。结论：**单点目标（−40%）不仅达成还被大幅超过
（−79%），但 R52 对 clean 的预估「新 TU 首编 ≈ 拆出节省」不成立**（3-way +63% 簇 CPU，clean 侧 +0.33%
被噪声吞掉）。R52 已证明「clean 大杠杆不在头链/拆 TU」；本轮进一步证明「拆 TU 是编辑延迟工具，
其 clean 成本随拆分数线性上升」。

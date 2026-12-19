# 97 — R44 optspike：把 1 个优化 pass 端到端移植成 pa（fold+DCE），量单位工时与验证口径

> 状态：**spike 完成（opt-in，默认关，零回归）**。目标不是本轮完成优化器，而是用最小 pass 测出
> 「移植 + 对齐 + 验证」的单位成本，校准「30 个 pass 全量移植」的工时与并行化估算。
> 基线：master `805113a3`（R42 stage2 fixed-point + **R43 splitall** 全量拆分 + **R43 stage2ci**
> fixed-point 闸门）；worktree `p414-optspike`；数据全部本机实跑（2026-12-11）。

## 0. 结论摘要

| 项 | 结果 |
|---|---|
| 选型 | C++ `opt/fold.cpp` + `opt/opt.cpp` 的 **fold_dce**（-O1/-O2 第一个 pass，也是 `opt_stats --quick` 默认 pass 里命中最高者：changed 41/61 funcs） |
| pa 实现 | 新增 `selfhost/opt_fold.py`（439 行，含注释；有效逻辑 ≈200 行）：IR 文本 → IR 文本 |
| 集成 | `pa_compiler --opt=fold`（默认关；flag 关时零调用、产物不变）；`compile_canonical` 在 lower 之后、asm 解析之前插入 |
| 集成 | `pa_compiler --opt=fold`（默认关；flag 关时零调用、产物不变）；`compile_canonical` 在 lower 之后、asm 解析之前插入；**R43 splitall 后走 manifest 单一拼接来源**：`tools/selfhost_manifest.py` 新增 `opt` 组（`opt_fold.py`，排在 pc 段之前） |
| 零回归（不加 opt） | canonical **335/335 IR 逐字节 + 335/335 asm 逐字节 + 335/335 runtime==CPython**；asm 总行 **359,790**（与 R42 基线一致） |
| 语义等价（加 opt） | canonical 335/335、tests/run accepted 38/38：未优化 vs 优化 stdout+rc 全一致；优化产物 stdout==CPython 335/335（corpus 34/38，4 例为**未优化路径既有**差异） |
| IR 收益 | canonical IR 行 52,583→51,013（**−2.99%**）、IR 指令行 41,416→39,846（**−3.79%**）；fold 67 条 / 常量分支 0 / DCE 1,570 条 / 改动函数 566 |
| ASM 收益 | 359,790→356,000 行（**−1.05%**）；335 例中 333 例减少、2 例持平 |
| tests/run 抽样 | canonical accepted 38/739；IR 指令 −3.98%、ASM −1.57%、A/B 38/38 |
| 实现保真 | pa 的 `--opt` 输出 IR 与独立 Python 参考实现 **335/335 逐字节相同**；pass 二次应用 **0/335** 变化（固定点） |
| 单位工时 | 本 spike 端到端 **≈15–20 分钟**（单代理；选型→全绿；不含文档）；30 pass 全量估算 **75–130 agent-hours ≈ 14–22 轮**（4–5 路并行） |
| 默认策略 | `--opt=fold` / `--opt=none`，默认关 → 不影响 canonical/stage1/stage2/自举链 |
| 默认策略 | `--opt=fold` / `--opt=none`，默认关 → 不影响 canonical/stage1/stage2/自举链；R43 后已复验：canonical 335/335 + `checkall --fixedpoint` PASS（P1==P2 2,028,987 行、stage2==stage3、行为等价 16/16，96.06s） |

## 1. 选型：为什么是 fold_dce

C++ 侧优化器是 `optimize_ir()` 里**硬编码的 32 个调用点 / 23 个变换**（opt.cpp PASS-ORDER 契约，
`tools/check_pass_order.py` 校验），按结构复杂度分四层：

| 层 | 代表 pass | 改什么 | 本 spike 相关性 |
|---|---|---|---|
| A | **fold_dce**（fold.cpp 177 行 + opt.cpp fold_all ≈210 行）、rc_redundant_pairs、rc_immortal_elide | 常量折叠、死指令删除；**不动 CFG**、不新建 vreg/槽 | 最小、可测、可安全文本化 → **选它** |
| B | forward_slot_loads、cse、if_convert、unroll_const、fuse_dict_*、and_chain | 块内/跨块数据流改写 | 文本层可做但开始需要 CFG 信息 |
| C | inline、licm、rotate_loops、version_bounds(_function/_affine)、loop_bound_bce | CFG 手术 / 克隆 / 版本化 | **必须结构化 IR**（块重编号、前驱后继、支配） |
| D | devirt、list_data_ptr、inline_tuple_load、arg_hoist | 模块级分析 + 后端协同（新 Inst 字段） | 还要动 asm 发射器 |

选型旁证（`opt_stats.sh --quick`，用 R42 时刻的 stage0 快照实跑）：默认配置下
`fold_dce changed 41/61`，是默认 pass 里命中最高者；同表 licm 18/30、forward_slot_loads#2 18/30、
if_convert#1 18/30。该命令另有 8 个 0 命中 pass（exc_direct 等，既有 SUSPICIOUS 白名单），
说明「30 个 pass 平均分配工时」是错的：应按真实命中与收益重排优先级。

## 2. 实现

### 2.1 文件与集成点

| 文件 | 改动 |
|---|---|
| `selfhost/opt_fold.py`（新，439 行） | pass 本体：`opt_fold_text(text)`（模块级入口）、`opt_fold_func(insts)`（逐函数）、折叠/DCE/文本辅助 |
| `selfhost/pa_compiler.py`（+12 行） | 模块级 `OPT_CFG[0]` 门控 + `compile_canonical` 在 `lower_module_ir` 之后、`parse_ir` 之前调 `opt_apply`；`main` 解析 `--opt=fold|none`；opt 报告走 stderr |
| `tools/selfhost_manifest.py`（+7 行） | **R43 后唯一拼接来源**：新增 `opt` 组 `["opt_fold.py"]` + `COMPILER_GROUPS` 加 `opt`（顺序 parser→asm→lower→opt→pc）；所有 harness 走 `--emit compiler` 自动展开（首版改的 10 个 cat 入口全部撤销） |
| `tools/selfhost_splice.py`（+1 行） | module-build 的 compiler 拼合单元加入 `group_files("opt")`（L5/stage1/fixed-point 路径同序同文） |
| `tools/bootstrap_fixedpoint2.sh`（+1 行） | amalgam 溯源行的组循环 `parser asm lower pc` → 加 `opt` |
| `tools/selfhost_split_check.py`（+22 行） | R43 拆分迁移审计加「后置改动白名单」：仅 pa_compiler 组登记 R44 门控改动的内容指纹（指纹不符仍 MISMATCH，审计信号不退化） |
| `tools/selfhost_optspike.py`（新，228 行） | 本轮沉淀的验证 harness：**经 manifest `--emit compiler` 构建** → 335 例「零回归 + 收益 + A/B 语义」+ tests/run accepted 子集抽样，18.6s 全跑 |

### 2.2 算法（与 C++ 的对应关系）

C++ `fold_all()` 一轮：① 扫常量定义建立 vreg→常量表（不查支配：vreg 单赋值，常量静态）；
② 常量条件 `branch`→`jump`；③ 折叠 `Bin`（int 安全集 = add/sub/mul/and/or/xor；float 安全集 = add/sub/mul）Apple
与 `Un`（neg/bitnot/not）、`Convert`、`Cmp`；④ `dce_function()`：使用计数 + 纯指令判据，
反复删到不动点。pa 版是它的**最小核心子集**：

- 已移植：int 常量表、`bin.{add,sub,mul,and,or,xor}`、`un.neg`/`un.bitnot`、常量分支、use-count DCE。
- 语义口径：pa 的 int 就是 i64 补码回绕（实测 `2*INT64_MAX+1 == -1`），与 C++ 的 `uint64_t` 算术 +
  `static_cast<int64_t>` 回绕**逐位一致**，所以 int 折叠不需要额外窄化逻辑（C++ 的定宽 u8/u16…
  窄化在 canonical 子集里用不到）。
- 保守省略（**已在代码注释里逐条列明**）：float 折叠（NaN 真值语义）、`un.not`/`Cmp`/`Convert` 折叠
  （C++ 用 `set_const_int` 会保留原 `ty`，需要确认 dump/parse 的类型注解口径）、除法/取模（除零抛异常，
  要复刻 `opt_may_raise`）、DCE 纯白名单收窄（不收 `const.str`/`field.get`/`index.get.unchecked`/
  `ptr.load`/`load.extern`/`const.big`/`convert`）。

### 2.3 文本 IR 层的两个实现要点（后续 pass 会反复踩）

1. **指令删除留空洞**：逐函数把指令行映射到原下标，被删行置 `""`（`opt_fold_func` 返回与输入等长的
   list），函数体重建时按原下标放置 —— 否则「块标签/槽行」会和指令错位（R44 原型第一版就在这里错过）。
2. **`" = "` 不一定是 def**：`index.set %a[%b] = %c`、`field.set %a+8 = %b` 的 `=` 在操作数之后。
   必须只把 `lhs == "_"` 或 `lhs == %N` 的 `" = "` 当 def 分界；第一版按「第一个 `" = "`」切 uses，
   把 `%a/%b` 漏出使用计数 → DCE 删掉仍在用的 load → **29/335 例优化后 SIGSEGV**（修复后 335/335 通过）。
   这是文本层 pass 的典型陷阱：tier B/C 有更多「操作数在 `=` 前」的形态（vcall/list.new/call.direct）。

## 3. 验证口径与数据（本轮新立，模板已沉淀为 tools/selfhost_optspike.py）

固定口径：与 `tools/selfhost_asm_diff.sh --canonical` 同一组简化开关（13 个 `PYADAMAS_*`），
stage0 = R42 构建快照（只读拷贝，不碰 `build/lead`），as+cc 链接用同目录 `rt.o`。

| 口径 | 做法 | 结果 |
|---|---|---|
| A. 零回归 | 不加 `--opt`：pa canonical 的 IR/asm 分别与 stage0 `ir -O0`/`asm -O0` 逐字节比 | canonical **335/335 IR + 335/335 asm**，asm 359,790 行；run-ok 335/335（==CPython） |
| B. 语义等价 | 同一源码分别编未优化/`--opt=fold` 产物，as+cc 链接后在用例目录运行，比 stdout+rc | canonical **335/335**；tests/run accepted **38/38** |
| C. 收益 | IR 总行 / IR 指令行 / asm 行 | canonical：52,583→51,013（−2.99%）/ 41,416→39,846（−3.79%）/ 359,790→356,000（−1.05%）；corpus：−3.22% / −3.98% / −1.57% |
| D. 实现保真 | 独立 Python 参考实现对同一 IR 的输出 vs pa 输出逐字节；pass 幂等 | **335/335 逐字节相同**；二次应用 **0/335** 变化 |
| E. CPython 基准 | 优化产物 stdout vs CPython3 | canonical 335/335；corpus 34/38（4 例为**未优化路径既有**差异：427_join_bool_int 的 bool 打印、45_opt_semantics、del_raise_paths、except_multi_no_parens；base==opt 已验证，与本 pass 无关） |
| F. C++ pass 行为对齐 | C++ 无单 pass 隔离开关（-O1 不跑 fold、-O2 跑全部 32 点），改用规则级对齐 + 上面的 D 替代 | 规则表见 §2.2；差异已逐条列明 |

**收益构成**（canonical 335 例）：fold 67 条（un.neg 54 / bin.add 6 / bin.mul 5 / bin.sub 1 / un.bitnot 1）、
常量分支 0 条、DCE **1,570 条**（const.none 958 —— 语句/循环 RC mark 残值、load.global 488、
const.int 95、len 26、折叠后残值 3）。即：**这个 pass 的收益几乎全部来自「删死指令」，常量折叠只占 4%**。

## 4. 工时量化（本 spike 核心产出）

### 4.1 实测（本代理 wall clock，2026-12-11 17:38→17:53，含文档前）

| 阶段 | 实测 | 说明 |
|---|---|---|
| 选型 / 读 C++ 源 + IR 格式 | ~3 min | fold.cpp 177 行 + opt.cpp fold_all 210 行 + 自举 canonical 链 |
| IR 普查 + Python 原型（定算法/估收益） | ~4 min | 335 例 `ir -O0` dump（52,581 行）+ 160 行原型 |
| pa 移植（`opt_fold.py` 439 行） | ~5 min | 有效逻辑 ≈200 行，与 Python 参考实现同构 |
| 集成（驱动 3 处 + 10 个拼接入口 + 验证 harness 241 行） | ~5 min | 机械但**易漏**：任一入口漏加 → 该 harness 编不出编译器 |
| 集成（驱动 + manifest `opt` 组 + splice/bf2 各 1 行 + harness 228 行） | ~5 min | R43 后收敛为 manifest 单点登记（首版 10 入口改动已撤） |
| 调试 | ~3 min（1 轮） | `index.set/field.set` use-count 陷阱 → 29/335 SIGSEGV；靠 base vs opt IR diff 定位 |
| 验证（335 + 38 + 零回归 + oracle + 幂等） | ~5 min | 模板沉淀后：17.8s/轮全跑 |
| **合计（pass 端到端，不含文档）** | **≈15–20 min** | 单代理、上下文已热、stage0 快照就绪 |

### 4.2 30 pass 全量估算

按 §1 分层 + 本 spike 单位成本外推（复杂度倍数按 C++ 源规模/结构/是否动 CFG/是否动后端估）：

| 层 | 数量（按 23 变换 ≈ 30 调用点分摊） | 单 pass 估时 | 小计 |
|---|---|---|---|
| A（无 CFG） | ~5 | 0.3–0.5 h | 1.5–2.5 h |
| B（块内/跨块数据流） | ~12 | 0.8–1.5 h | 10–18 h |
| C（CFG/克隆/版本化） | ~7 | 2–4 h | 14–28 h |
| D（模块级 + 后端协同） | ~6 | 3–6 h | 18–36 h |
| 框架（结构化 IR 解析/重发射、块/CFG/use-def API、pass 驱动 + stat） | 一次性 | 6–10 h | 6–10 h |
| 集成/回归/性能对照（分散） | — | — | 8–15 h |
| **合计** | | | **≈58–110 agent-hours，中位 ~85（乐观端）/ 130（含性能对齐）** |

**换算轮次**：每轮按 4–5 个 pass agent × 1.5 h 有效产出 ≈ 6–7.5 agent-h/轮，
则 **≈14–22 轮**（框架 1–2 轮 + 移植 10–16 轮 + 集成/性能/回归 3–5 轮）。
=> **lead 的 15–25 轮估算成立**，但落在偏乐观端，需要满足下面 4 个前提；若要求「12 基准与
C++ -O2 同档 + 不回退」再做性能归因，加 5–10 轮（总 20–32）。

**并行化建议**：
1. **框架先行 1–2 轮**（独立 agent）：结构化 IR 读写 + vreg/块/CFG/use-def API + pass 驱动。
   tier C/D 不做这层就上，会把成本转成每个 pass 各自手搓 + 不可定位的文本 bug（本 spike 已踩 1 个）。
2. **tier A/B 4–5 路并行**：每个 pass 一个自包含新文件 `selfhost/opt_<name>.py` + 一次集成点登记，
   写 scope 互不重叠；验证模板共享（`tools/selfhost_optspike.py` 的 A/D 两口径已可直接复用）。
3. **tier C/D 2–3 路并行**：pass 顺序契约（fold→inline→licm→rotate/BCE→RC→后端协同）是串行链，
   并行只发生在同层/无依赖 pass；由集成者维护 pa 侧 pass 顺序表（对应 `tools/check_pass_order.py`）。
4. **先把「selfhost 拼接入口」收敛成单一清单**（10 个入口 × 每 pass +1 行是纯重复成本，且 R43 splitall
   正在重写这些入口）：否则 30 个 pass × 10 入口 = 300 处机械改动，冲突/漏改概率线性上升。
4. **拼接入口已收敛（R43 落地）**：每个 pass 只需在 `tools/selfhost_manifest.py` 登记 1 行（`opt`
   组）+（如需）splice/bf2 各 1 行；首版 10 个 cat 入口的重复成本已消除，这是 30 pass 并行化的关键前提。
5. 每轮固定闸门：335 canonical 零回归 + 38 corpus A/B + 12 基准 IR 计数；性能口径只在 tier C/D 后测。

## 5. pa 语言缺口清单（本 spike 实际撞到/规避的）

| # | 缺口 | 本 spike 的处理 / 对后续 pass 的影响 |
|---|---|---|
| 1 | 无 `global` 语句 | 模块级可变状态用单元素 list（`OPT_CFG[0]`/`OPT_STATS[i]`）；pass 间共享状态沿用此约定 |
| 2 | 无 `os.environ`/getenv | 门控只能 CLI（`--opt=fold`）。多开关矩阵要么扩展 pa 的 sys，要么在 harness 层转 CLI |
| 3 | `dict` 迭代序需复刻 libstdc++ 才能逐字节 | 本 pass 用 list 当稀疏表（vreg 号连续）规避；tier B/C 的 vn→vreg/cse/支配树需要映射时，可复用 `lower_base.py` 的 UMap 复刻，但要接受「与 stage0 逐字节」口径的维护成本 |
| 4 | 排序 | `asm_analysis.py` 已有 std::sort 复刻（`std_sort_ranges`，list[int] 索引）可复用 |
| 5 | 无析构/RAII | 临时容器交 RC/GC；新增类（BasicBlock/CFG 框架）要防 R42 类布局漂移同类 bug |
| 6 | 无正则 | IR 文本解析手写字符扫描；可复用 `asm_parse.py` 的 `parse_vreg/strip_ws/find_sub` |
| 7 | 无 f-string / 无 `re` / 无标准库 | 与现有 selfhost 代码一致：`str()` 拼接 + 手写解析 |
| 8 | int 为 i64 回绕 | **不是缺口而是对齐优势**：与 C++ 折叠的 uint64 算术+符号回绕逐位一致（实测验证） |
| 9 | `tuple` 可作多返回值 | 已验证可用（`tuple[list[str],int,int,int]`） |
| 10 | 异常可用但需 fail-closed | pass 遇未知形态必须 `raise ValueError`（canonical 报错），不得静默跳过 |

## 6. 负结论与风险

1. **fold+DCE 单 pass 不改变 12 基准性能格局**：asm −1.05%（删的多是 mark/死 load，不改变热循环指令），
   预期墙钟 <1% 噪声级。本 spike **不宣称**性能收益；优化器价值集中在 tier C/D（inline/LICM/BCE/去虚拟化）。
2. **文本层 pass 只适用于 tier A/B**：tier C 的块重编号/前驱后继/支配关系用文本编辑无法安全维护，
   结构化 IR 框架是必选项（一次性 6–10 h，按本 spike 全量 100 h 口径约占 10%）。
3. **无法与 C++ 单 pass 隔离对拍**（无开关；-O1 不跑 fold、-O2 全跑）。本轮用「规则级对齐 +
   Python 参考实现 335/335 逐字节 + 幂等」替代；这不等于 C++ 行为完全对齐，集成后仍需逐 pass 复核判据细节。
4. **opt_stats 显示 8 个 pass 在 12 基准 0 命中**（既存状态）：移植优先级应按「基准命中 + 收益」排，
   不能按 C++ pass 数量平摊；估计 tier 分配误差可达 ±30%。
5. **默认关是硬约束**：`--opt` 开启后 canonical 产物不再与 stage0 `-O0` 逐字节，stage2 fixed-point 的
   「P1==P2」口径需要在新产物上重验（优化器必须确定性）；本轮默认关，自举链零影响。
5. **默认关是硬约束**：`--opt` 开启后 canonical 产物不再与 stage0 `-O0` 逐字节，stage2 fixed-point 的
   「P1==P2」口径需要在新产物上重验（优化器必须确定性）；本轮默认关，R43 后已复验 `checkall --fixedpoint`
   PASS（L5 里含 opt_fold、flag 关；P1==P2=1、stage2==stage3=1，asm 行数 2,028,987 因新增源而较 R42 基线增长）。
6. **集成点重复（R43 已解）**：首版 10 个 cat 入口现已撤销，改为 manifest `opt` 组单点登记；
   R44 与 splitall 的 rebase 冲突已按 manifest 解决（见 §9）。
7. **单 pass 之外的成本被本 spike 低估**：pass 交互（顺序依赖、互相暴露形态）、12 基准性能归因、
   回退开关逐字节验证，都发生在「第 5–30 个 pass」阶段，估算已含 8–15 h 余量但仍是最大不确定项。


## 7. 复现命令

```bash
# 0) 建 worktree（基线 master 805113a3 = R43 splitall + stage2ci 合并后）
git -C /src/luo-proj/pyadamas worktree add -b p414-optspike /src/luo-proj/.wt/p414-optspike 805113a3

# 1) 一键验证（经 manifest 构建 + 335 canonical 零回归/收益/A-B + tests/run accepted 抽样；约 18.6s）
python3 tools/selfhost_optspike.py --stage0 build/lead/pyadamas --jobs 8
#    RESULT: PASS → canonical ok=335、A/B 335/335、IR 指令 −3.79%、asm −1.05%、corpus 38/38

# 2) 手动单例（先按 manifest 建编译器）
python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_compiler_src.py
build/lead/pyadamas build -O1 -o /tmp/pa_compiler /tmp/pa_compiler_src.py
/tmp/pa_compiler tests/selfhost/asm_cases/params_add.py /tmp/x.s --mode=canonical --opt=fold
#    stderr: opt=fold folded=1 branch_folded=0 deleted=5 changed_funcs=1
#    优化后 IR 落在 /tmp/x.s.ir；--opt=none（或不给）与现 canonical 逐字节一致

# 3) flag 关的 canonical 零回归（现有 harness，经 manifest 自动包含 opt_fold.py）
bash tools/selfhost_asm_diff.sh build/lead/pyadamas --canonical
#    期望 pass=335 fail=0 ir_ok=335 runtime_ok=335 total_asm_lines=359790

# 4) R43 stage2 fixed-point 闸门（默认路径、不加 --opt；L5 已含 opt_fold.py）
bash tools/checkall.sh --fixedpoint
#    期望 PASS：P1==P2=1（2026-12-11 实测 2,028,987 行逐字节）、stage2==stage3=1、
#    行为等价 16/16；冷跑 96.06s（指纹缓存命中 ~1s）
```

## 8. 与 R43 splitall / stage2ci 的集成（rebase 记录）

R44 首版（基线 72e5bb81）曾改 10 个 harness 的显式 cat 列表；R43 splitall 把拼接顺序收敛到
`tools/selfhost_manifest.py` 单一来源后，已 rebase 到 `805113a3` 并按新架构重做集成：

| 位置 | 改动 |
|---|---|
| `tools/selfhost_manifest.py` | 新增 `opt` 组 `["opt_fold.py"]` + `COMPILER_GROUPS` 加 `opt`（唯一需要改的拼接来源） |
| `tools/selfhost_splice.py` | module-build 的 compiler 拼合单元 `asm+lower+opt+pc`（1 行） |
| `tools/bootstrap_fixedpoint2.sh` | amalgam 溯源组循环加 `opt`（1 行） |
| `selfhost/pa_compiler.py` | 驱动 +12 行；随 splitall 后的 `pc_*` 段一起被 fixed-point 覆盖（L5 自应用已验证） |
| `tools/selfhost_split_check.py` | 加后置改动白名单（pa_compiler 组登记 R44 指纹；其余 5 组仍逐字节 EQUAL） |
| 10 个 cat 入口 | **全部撤销**（以 master 的 manifest 版本为准，无重复登记） |
| `selfhost/README.md` / `tools/README.md` / `docs/index.md` | 拼接顺序/索引同步 +opt 组 |

### 9. rebase 后复验（2026-12-11，stage0 = R42 `build/lead` 只读快照）

| # | 口径 | 结果 |
|---|---|---|
| 1 | `selfhost_asm_diff.sh --canonical`（不加 opt） | **PASS 335/335**，`ir_ok=335`、`runtime_ok=335`、fail=0、`total_asm_lines=359790`（=R42 基线） |
| 2 | `tools/selfhost_optspike.py`（A/B 语义 + 收益） | **PASS（18.6s）**：canonical 335/335 A/B、IR 指令 41,416→39,846（−3.79%）、asm 359,790→356,000（−1.05%）；corpus accepted 38/38 |
| 3 | `checkall --fixedpoint`（默认路径 stage2） | **PASS（96.06s）**：`P1==P2=1`（**2,028,987 行逐字节**）、`stage2==stage3=1`、行为等价 **16/16**、asm_diff=0 |
| 4 | `tools/selfhost_split_check.py` | **OK**：5 组逐字节 EQUAL + pa_compiler 组 EQUAL(含后置改动)；顺序契约/行限/顶层名全过 |
| 5 | stage1 6/6（L0–L5 accepted） | 未单独重跑；fixedpoint 的 L5 自应用（stage1 用 canonical 编译整个含 opt_fold 的 27,759 行 L5）已通过，L0–L4 输入未变 → 由 lead 闸门统一复验 |

**注**：fixed-point 的 asm 行数 2,028,987 与 R42 的 2,006,187 不同属预期（L5 多了 opt_fold.py 及其
引入的行号位移；判据是 P1==P2 与 stage2==stage3，不是与跨轮数字比）。

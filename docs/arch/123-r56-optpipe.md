# 123 — R56 T-OPT：pa -O2 管线框架 + ifconv 移植（M2 第一步）

> 状态：**落地**（opt-in：`--opt=ifconv|pipe` / `--opt-level=2`；默认路径零调用、产物逐字节不变）。
> 基线：R56 首版基于 `676cda66`；**已 rebase 到 master `ce11a9b2`**（R55 cover2/collatz3/fann5 + T-PROD 已并；
> canonical 语料 417→**422**、C++ PASS-ORDER 33→**34** 槽（新增 #28 `parity_fuse` 默认开））。
> 分支 `p426-optpipe`，worktree `/src/luo-proj/.wt/p426-optpipe`。本文件编号 123（122 为 T-PROD
> [-O2 bootstrap 草案](122-selfhost-o2-bootstrap-draft.md)；战役计划见 120）。
> 交付：`selfhost/opt_pipe.py`（可扩展 -O2 管线框架：PIPE 顺序表 + 驱动 + 报告 + fail-closed）、
> `selfhost/opt_ifconv.py`（C++ `src/opt/ifconv.cpp` 的 pa 移植）、`pa_compiler` 的
> `--opt=ifconv|pipe|licm,ifconv` / `--opt-level=1|2` / `--opt-report` / `--opt-strict` 门控、
> `tools/selfhost_optpipe_check.py`（一键验证：零回归 / 双实现 / C++ 差分 oracle / A/B / M2 进度）、本文件。
> 对应战役计划（[124-selfhost-replace-cpp-plan.md](124-selfhost-replace-cpp-plan.md)）的 **T-OPT 轨 / M2 主线**。

## 0. 结论摘要（本机实跑，2026-12-12，stage0 = 本分支私有构建 `build/stage0/pyadamas`）

| 项 | 结果 |
|---|---|
| **零回归（硬判据）** | 不加 `--opt*` 时 pa canonical 的 IR **422/422** + asm **422/422** 与 stage0 `ir/asm -O0` 逐字节；run-ok 422/422（`selfhost_asm_diff.sh --canonical`，R55 后语料 417→422） |
| **C++ ifconv 单 pass oracle**（本轮核心新判据） | `--opt=ifconv` 的 IR == C++ `if_convert_accumulators` 单 pass 输出（`t` 文本 vreg 口径）**413/413 逐字节** |
| **受控链 oracle（licm→ifconv）** | `--opt=licm,ifconv` 的 IR == C++ `licm_function`→`ifconv` **413/413 逐字节**（C++ 相对顺序 licm#7→ifconv#13） |
| 幽灵 vreg 对照组（不截 vreg_ty） | 412/413：唯一差异 `str_cmp_all_ops`（C++ `vreg_ty.size()` 比文本最大 vreg 多 1 → 新 vreg 57→58）= **M2 已知口径风险** |
| 双实现 | plain Python `opt_ifconv_text(输入 IR)` == pa 编译版 `--opt=ifconv` 的 IR **413/413**；`licm,ifconv` 链 **413/413** |
| 幂等 / 结构 | ifconv 二次应用 == 一次 **413/413**；输出 parse + `ir_func_check` 0 违规（dup_def/undef_use/bad_target） |
| 语义 A/B | 被改写用例优化产物 as+cc 运行 stdout+rc == 未优化 **76/76**（changed 例并集；`stdlib_pymod_*` extern 链接跳过 0） |
| 形态/收益 | changed cases **38/413**（licm,ifconv **86/413**）；converted=8、merged=44；changed 例 IR 6710→6650（−0.89%）、asm 46072→45969（−0.22%） |
| **M2 进度** | pa `--opt=pipe` == stage0 `ir -O2` 逐字节 **60/413（14.5%）**；缺口槽 **24** 个（见 §4；含 R55 新增 #28 parity_fuse）；`--opt-level=2 --opt-strict` fail-closed（rc=2）。归因（同 413 口径）：旧 `--opt=all`（5-pass、无首尾 fold）**48/413**；加「尾 fold」后 60/413（+12）；**再并入 ifconv 后仍 60/413**（ifconv 改写的 38 例仍被缺失 pass 阻断，属顺序前置投入；`parity_fuse` 默认开但 canonical 仅 3 funcs/1 例命中） |
| fail-closed | 9/422 canonical 例的 -O0 IR 含 `setjmp` op（IR 文本模型未收录）→ `--opt=*` 一律 exit 2（**既有缺口，非本轮回归**） |
| 硬闸门 | canonical 422/422；stage1 6/6；`checkall --fixedpoint` P1==P2；`check_size` / `selfhost_split_check` 通过 |

## 1. 框架（`selfhost/opt_pipe.py`，263 行）

C++ 的 -O2 pass 顺序硬编码在 `src/opt/opt.cpp` 的 PASS ORDER CONTRACT（PASS-ORDER-BEGIN/END，
`tools/check_pass_order.py` 校验；R55 版 **34 个 opt_stats_run / 6 处重复调度 → 28 个不同变换**，
R54 的 33 槽 + R55 在 #28 新增 `parity_fuse`）。pa 侧把它落成三张平行表（pa 无 dict/tuple 也保持可读）：

| 表 | 内容 |
|---|---|
| `PIPE_CPP[34]` | 槽位 1..34 的 C++ pass 名（与 opt.cpp 注释表一一对应，重复调度各占一槽） |
| `PIPE_PA[34]` | 该槽的 pa pass 名：`""`=M2 缺口；`"~name"`=已被前一槽覆盖（不重复调用）；`name`=直接实现 |
| `PIPE_GATE[34]` | 门控：`default-off`（tailr1/inline_tuple_load）、`loop_opt&1/2/4`；空=无条件 |

驱动语义：

- **一次 parse、按 C++ 槽序跑已实现 pass、一次 emit**；`fold_dce` 不在 PASS-ORDER 表内（C++ 走
  `opt_stats_observe`，首尾各一次），框架表示为 slot 0 + slot 100。
- `opt_pipe_plan(strict)`：返回 pa pass 名序列；`strict=1` 时存在**默认开的未移植槽**即
  `raise ValueError`（`--opt-strict` = 诚实门控：M2 未达成时拒绝假装 -O2）。
- `opt_pipe_run(m, plan, report)`：统一消费「pass 返回 list 的**最后一元素 = changed_funcs**」约定，
  记录 `pass=… changed=… insts=…->…`；`opt_pipe_report()` 汇总 + 打印 M2 缺口槽清单。
- fail-closed：未注册 pass → ValueError；pass 内部未知 IR 形态 → ValueError；`pa_compiler` 捕获后 exit 2，
  **绝不静默跳过**。
- CLI（解析统一在 `opt_pipe.opt_cli_parse`，`pa_compiler.py` 只分派以守 ≤1200 行）：
  `--opt=ifconv`（单 pass oracle 口径）、`--opt=pipe` / `--opt-level=2`（完整已实现子集）、
  `--opt=<a>,<b>`（逗号链，受控链 oracle / 调试）、`--opt-level=1`（C++ `opt_level<2` 直接返回 = 无优化遍）、
  `--opt-report`（每 pass 明细）、`--opt-strict`。
- `--opt=all` **保留 R44-R50 的 5-pass 旧语义**（fold→inline→licm→ilv→bce），旧 harness 判据不漂移；
  新管线走 `--opt=pipe`。

当前 `--opt=pipe` 实际执行 8 个 pass：`fold → inline(#1-3 一体) → licm → ifconv#1 → ifconv#2 → ilv → bce → fold`。

## 2. ifconv 移植（`selfhost/opt_ifconv.py`，394 行）

C++ `opt/ifconv.cpp`（271 行）的逐判据移植：then 块 = 「load acc; acc ± k; store acc」（k=±1）、
else 为空时压平成「C 去 branch，接 load acc + (acc ± cond) + store + jump M」+ 前向尾块合并。
判据逐条对应（注释 1-5）：safe-pure then 块、单前驱、bool 条件、槽累加器（全局跳过）、k=±1、
减法不可交换、EH/生成器整函数跳过；`build_pred_counts` **只数显式 jump/branch 边**（fallthrough 不计，逐位照搬）。

§文本层口径（与 R50 `opt_inline.py` 同约定，见该文件头）：

1. 新 vreg 从「当前文本最大 vreg + 1」分配（C++ `fn.vreg_ty.size()` 的文本口径）；oracle 用 `t` 模式
   把 C++ `vreg_ty/vreg_nonneg` 截到同一口径 → 逐字节可比；真实 -O2 的幽灵 vreg 差异见 §4 风险。
2. `fn.has_handlers / is_generator` 文本不可见：EH 判据退化为「存在 `eh.*` op」；canonical 语料里
   带 handler 的函数会先因 `setjmp` op 不可解析而整体 fail-closed（9 例），故 oracle 413 例上两口径一致。
3. vreg 类型表从每条 def 的 `; typ` 注解重建（`bce_vreg_tys`）；新分配 vreg 记 `int`（C++ `t_int()`）。

## 3. 验证口径（复现命令）

```bash
# 一键（含 C++ 差分 oracle：临时 worktree + 内联 env 门控构建，验证后自动删、不提交 C++）
python3 tools/selfhost_optpipe_check.py --build-oracle --stage0 build/stage0/pyadamas
# 无 oracle 快跑（零回归 / 双实现 / 幂等 / A/B / M2 进度）
python3 tools/selfhost_optpipe_check.py --stage0 build/stage0/pyadamas
# 单点：pa --opt=ifconv 的 IR 与 stage0 ir -O0 的差异 / 报告
build/stage0/pyadamas build -O1 -o /tmp/pa \
  <(python3 tools/selfhost_manifest.py --emit compiler)   # 或先落盘再 build
/tmp/pa tests/selfhost/asm_cases/augassign_subscript_bool_rhs.py /tmp/x.s --mode=canonical \
  --opt=ifconv --opt-report
```

oracle 三模式（`PYADAMAS_IFCONV_ORACLE`，harness 自动注入）：`tn`=ifconv + 文本 vreg 截断；
`tln`=licm→ifconv；`n`=不截断（幽灵 vreg 对照组）。C++ 侧 `-O0` 也走 `optimize_ir`（lower.cpp 强制入口），
所以输入 IR 与 pa canonical 的输入逐字节相同。

## 4. M2 差异清单（当前管线 vs stage0 -O2，canonical 422）

### 4.1 已实现 pass 与 oracle 状态

| C++ 槽 | pa pass | 单 pass oracle | 备注 |
|---|---|---|---|
| fold_dce（首尾） | `opt_fold.py` | 未复核（R48 记录 240/389 与 C++ fold 一致，149 例差在宽松 nv 口径） | **M2 风险项**：全链逐字节前必须复核/修正 |
| #1-#3 inline 链 | `opt_inline.py` | 404/404（R50 受控链 'nt' 口径） | |
| #7 licm | `opt_licm.py` | 398/398（R48 复核）/ 363/363（R46） | |
| #13/#16 ifconv | `opt_ifconv.py`（本轮） | **413/413**（`t` 口径）；licm→ifconv **413/413** | |
| #24 version_bounds_affine | `opt_ilv.py` | 404/404（R49 `licm→ilv` 受控链） | canonical 命中 0 |
| #25 loop_bound_bce（R22 子遍） | `opt_bce.py` | 368/368（R47） | dual_iv/shift 变体未移植 |

### 4.2 未移植槽（按 canonical -O2 命中面排序；`PYADAMAS_OPT_STATS=1 ir -O2` 全 422 例聚合）

| 槽 | C++ pass | changed funcs | cases | 优先级 |
|---|---|---|---|---|
| #30 | rc_immortal_elide | 256 | 182 | 高（RC 语义面，需 runtime 惰性值知识） |
| #27 | rc_redundant_pairs | 237 | 160 | 高 |
| #8 | forward_slot_loads#1 | 90 | 68 | 高 |
| #19 | forward_slot_loads#2 | 219 | 165 | 高（同 pass 第二次调度） |
| #18 | rotate_loops_function#1 | 82 | 51 | 中 |
| #26 | rotate_loops_function#2 | 48 | 37 | 中 |
| #34 | arg_hoist | 52 | 46 | 中 |
| #5 | self_unroll | 34 | 31 | 中（fib 形态） |
| #23 | thread_jump_blocks | 16 | 10 | 低（loop_opt&1） |
| #14 | promote_globals_in_loops | 12 | 12 | 低 |
| #10 | forward_global_loads | 10 | 10 | 低 |
| #20 | cse#1 | 7 | 7 | 低 |
| #9 | unroll_const_loops | 4 | 3 | 低 |
| **#28** | **parity_fuse**（R55 新增，默认开） | **3** | **1** | 低（canonical 仅 collatz 形态；bench collatz Ir −22% 的主要收益面） |
| #12 | fuse_dict_tryget | 2 | 1 | 低 |
| #6/#11/#15/#17/#21/#22/#29/#32/#33 | exc_direct / fuse_dict_bump / fuse_dict_tryget#2 / version_bounds_function / dedup_block_loads / cse#2 / rc_unknown_specialize / list_data_ptr / and_chain | 0 | 0 | canonical 无命中（bench 面另算） |

### 4.3 其它 M2 阻塞项

1. **幽灵 vreg**：C++ `fn.vreg_ty.size()` 可大于文本最大 vreg+1（lower 期 erased mark 的尾部幽灵）。
   本轮 oracle 不截断对照组唯一差异 `str_cmp_all_ops`（新 vreg 57→58）。M2 需要 lower 侧交出每函数
   `vreg_ty` 尺寸（与 `lower_big_pool`/`lower_handler_flags` 同机制）或 IR dump 增补；否则全链在
   含幽灵 vreg 的函数上必然差号。
2. **setjmp / has_handlers**：9/422 canonical 例（`for_iter_*` 3、`legacy_try_*` 2、`tag_*` 4）的 -O0 IR
   含 `setjmp` op，IR 文本模型未收录 → `--opt=*` 整个模块 fail-closed。M2 需要补 op 模型 +
   `has_handlers` 文本口径（否则 ifconv/RC 类 pass 会在 handler 函数上误变换）。
3. **loop_opt 位**：`--opt=pipe` 目前无条件跑 ilv/bce（C++ 默认 `loop_opt=3` 已含 &2）；
   `loop_opt&4` 的两个槽（#21/#22）在 C++ 默认不跑，pa 也未实现 → 默认口径一致，但参数化时要补门控。
4. **R55 rebase 适配**：C++ PASS-ORDER 33→34（#28 `parity_fuse` 默认开、`src/opt/parity_fuse.cpp` 406 行），
   pa 侧无对应 pass → `PIPE_CPP/PIPE_PA/PIPE_GATE` 已补 34 槽、`--opt=pipe` 报告缺口 23→24；
   `selfhost_split_check.py` 的 pa_compiler 组指纹按 rebase 后实跑重算（R55 cover2 的
   `CLASSES.own_fields` + R56 optpipe CLI 改动叠加，`f35ef9619c5e48a5`）。

## 5. 风险 / 未验证

- ifconv 的**真实 -O2 全链**逐字节不可能在本轮达成（24 槽缺口 + fold 口径风险）；本轮判据是**单 pass /
  受控链 oracle**（R46-R50 固化的 tier C 口径），不是 M2 判据。
- `--opt=pipe` 的 `fold` 首尾调用沿用 R44/R45 的宽松 nv 口径（与 C++ `fold_all` 在 149/389 例不同，
  R48 记录）→ 60/413 的 M2 数字里已包含该差异的扣分。
- A/B 只覆盖被 ifconv 改写的 76 例（changed 并集）；其余用例的单 pass 等价性由 oracle IR 逐字节 +
  既有 canonical run-ok 覆盖。
- 本轮未改 C++、未改 runtime；未跑 ASan（无 runtime 改动）。

## 6. 下一步（M2 顺序建议）

1. **fold 口径复核**（基础正确性，影响后续每个 pass 的输入）。
2. **forward_slot_loads**（#8/#19，命中面最大的单一 pass，C++ 891 行；含 slot_copy/wide/xblock/
   global 多个子变换与 env 门控）。
3. **rc_redundant_pairs + rc_immortal_elide**（#27/#29，命中面最大的一类；immortal 判据需要 runtime
   惰性值/immortal 对象知识，可作为 tier D 的「文本不可见信息」试验田）。
4. **rotate_loops #1/#26、arg_hoist、self_unroll**（命中面中等；self_unroll 与 fib 基准直接相关）。
5. **parity_fuse #28**（R55 新增；canonical 命中仅 1 例，但它是 collatz bench Ir −22% 的唯一来源，
   bench 面优先级高于 canonical 命中面）。
6. 幽灵 vreg 口径 + setjmp op 模型两个 M2 基础设施项。

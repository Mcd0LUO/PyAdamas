# 126 — R57 T-OPT：M2 基础设施补齐（setjmp/func.code/幽灵 vreg/has_handlers）+ forward_slot_loads 移植（2026-12-12）

> 状态：**落地**（opt-in：`--opt=forward_slot_loads|forward_global_loads|pipe`；默认路径零调用、产物逐字节不变）。
> 基线：master `93b26608`（R56 战役第一波已并）。分支 `p427-optpipe2`，worktree `/src/luo-proj/.wt/p427-optpipe2`。
> 对应战役计划（[124-selfhost-replace-cpp-plan.md](124-selfhost-replace-cpp-plan.md)）的 **T-OPT 轨 / M2 主线**；
> 上一轮框架与 ifconv 见 [123-r56-optpipe.md](123-r56-optpipe.md)。

## 0. 结论摘要（本机实跑，2026-12-12，stage0 = `/src/luo-proj/pyadamas/build/lead/pyadamas`，canonical 455 例）

| 项 | R56 末 | 本轮（R57） |
|---|---|---|
| `--opt=*` 可解析例数 | 413/422（9 例 setjmp fail-closed） | **455/455（0 fail-closed）** |
| ifconv 单 pass oracle（不截 vreg） | 412/413（幽灵 vreg 差号） | **455/455 逐字节** |
| licm→ifconv 受控链 oracle | — | **455/455** |
| **forward_slot_loads 单 pass oracle（新）** | 未移植 | **455/455 逐字节**；changed **66/455**（changed 例 IR 行 −1.24%） |
| **forward_global_loads 单 pass oracle（新）** | 未移植 | **455/455 逐字节**；changed 10/455 |
| **M2 进度**（pa `--opt=pipe` == stage0 `ir -O2`） | 60/413（14.5%） | **97/455（21.3%）**；M2 缺口槽 24→**21** |
| 零回归（默认路径） | 422/422 | **455/455 IR + 455/455 asm**（run-ok 455） |
| 语义 A/B（优化产物 stdout+rc == 未优化） | 76/76 | **94/94**（链接跳过 2：stdlib_pymod extern） |
| 硬闸门 | — | canonical 455/455；stage1 **6/6 ACCEPT**（L5 canonical 455/455）；fixed-point **P1==P2**（3,017,517 行）；check_size/split/docs 全过 |
| `--opt-level=2 --opt-strict` | fail-closed | fail-closed（rc=2，“缺 C++ 槽”路径不变） |

## 1. M2 基础设施缺口修复（本轮的硬前置）

### 1.1 IR op 模型：setjmp + func.code（`selfhost/ir_model.py`）

- `IR_ALL_OPS` 补 `setjmp`（`%j = setjmp %h`，C++ IrOp::Setjmp；老异常路径 9 例）与
  `func.code`（`%c = func.code fK`，C++ IrOp::FuncCode；R56 covasync 的 `capture_*` 8 例闭包构造）。
  解析/发射/遍历全走既有结构化路径（文本 args 原样保留、vreg 只在 `%` token 上扫描），默认路径不经过 IR 模型，
  canonical 逐字节契约不变。
- 效果：`--opt=*` 从 438/455 可解析 → **455/455**；M2 fail-closed 17→0。

### 1.2 幽灵 vreg 尺寸（lower 进程内交接：`ir_optmeta.py`/`lower_base`/`lower_mod2`/`pa_compiler`）

C++ 优化 pass 用 `fn.vreg_ty.size()` 分配新 vreg；lower 期 erase 指令后**尾部仍留有已分配 vreg**
（文本不可见）。R56 的 ifconv 在 `str_cmp_all_ops` 上差 1 号（57 vs 58）。

- `lower_mod2.lower_module_ir` 在 `dump_ir` 前把每函数 `IrFn.nv` 写进 `VREG_POOL`（与 R39 big 池、
  R50 handler 池同机制）；`lower_vreg_sizes()` 交给 `pa_compiler`，`--opt=*` 前调 `ir_set_opt_meta`
  （定义在新增 `selfhost/ir_optmeta.py`，ir 组第二段，置 `IR_OPT_META_READY`），
  `ir_parse_text` 末尾按函数下标填 `IRFunc.vreg_size`；`ir_func_vreg_count` 返回
  `max(文本最大 vreg+1, vreg_size)`（无 lower 信息时退回文本口径，plain Python 参考实现不变）。
- 证据：ifconv 不截 vreg 的 C++ oracle 从 412/413 → **455/455**（C++ 侧 `PYADAMAS_OPT_ORACLE=i`）。

### 1.3 has_handlers 文本口径缺口（比 setjmp 更细的坑）

C++ `fn.has_handlers` **不等于**“有 setjmp”：for 迭代老路径（`lower/gen_for.cpp`）直接
`call_runtime(HandlerPush)`、**不置** has_handlers，所以 `for_iter_*`/`tag_*` 等函数会被 ifconv/forward
正常优化；而 try/with 的 `push_handler()` 会置位。只看 setjmp 会把 7 例误判成 handler 函数。

- 修复：`lower_handler_flags()`（R50 已有、asm 侧同源）也在 `--opt=*` 前交给 IR 框架
  （`ir_set_opt_meta` → `IRFunc.handler_flag`；判据函数在 `ir_optmeta.py`）；`ir_func_has_handlers` 优先用真实值，
  plain Python 参考实现走文本启发式（`eh.*` → 1；setjmp + `for.iter.*` 块 → 0；`try.*`/`with.*` 块 → 1；
  其它未知命名保守 1）。
- 证据：ifconv 单 pass oracle 455/455（修复前 448/455，恰好 7 例 for 迭代 setjmp 函数）。

## 2. forward_slot_loads 移植（`selfhost/opt_fwd.py`，C++ src/opt/forward.cpp）

C++ 槽 #8/#19 两次调度的 `forward_slot_loads` = 6 个子变换；默认 -O2 打开的 5 个全部逐条移植：

| 子变换 | 说明 | 移植 |
|---|---|---|
| forward_within_blocks | 块内 store.slot→load.slot 转发（只布尔槽、类型一致、值只在块内用） | ✅ |
| forward_wide_slot_loads | 窄口径宽类型转发（堆值、单读点、≤4 条、不跨调用、源单定义） | ✅ |
| forward_cross_block_slot_values | 跨块槽值转发（`PYADAMAS_SLOT_XBLOCK`） | ⏸ **C++ 默认关**，默认产物不含 → 未移植（`--opt-report` 记 `xblock=off`） |
| forward_slot_copies | 槽位拷贝传播（相邻 load.slot+store.slot，块级必须 dataflow 到不动点） | ✅ |
| thread_branches | 分支线程化（跳到 load+branch 块 → 直接按值分支） | ✅ |
| prune_unreachable / drop_dead_slot_stores / dce_function | 不可达块清理 + 死槽写删除 + C++ `inst_is_pure` 口径 DCE | ✅ |

`forward_global_loads`（#10）同文件移植：store.global→load.global 转发，只跨 RC 记账调用
（`pa_rc_inc*`/`pa_rc_temp*`/`pa_rc_mark`），遇用户调用/分配清缓存。

- pass 注册：`IR_PASS_ORDER` 在 licm 之后插入 `forward_slot_loads`/`forward_global_loads`；
  `--opt=forward_slot_loads|forward_global_loads` 单 pass / 逗号链 / `--opt-report` 可用；
  `opt_pipe.PIPE_PA` #8/#10/#19 三槽接上（M2 缺口 24→21）。
- 新 vreg 编号、DCE 纯白名单（`const.str/func.addr/func.code/mov/...`；`bin.shl/shr` 与整数目标
  convert 按 C++ 保守口径不删）、`has_handlers`/`eh` 门禁均按 C++ 逐条对应。

## 3. 验证口径（复现命令）

```bash
# 一键（或复用已构建 oracle：--oracle /tmp/optpipe2/oracle）
python3 tools/selfhost_optpipe_check.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --build-oracle    # C++ 单 pass oracle = 临时 worktree + PYADAMAS_OPT_ORACLE 环境门控；验证后删
# 单点：pa 单 pass 与 C++ 单 pass 差分
build/stage0/pyadamas build -O1 -o /tmp/pa <(python3 tools/selfhost_manifest.py --emit compiler)
PYADAMAS_OPT_ORACLE=f build/lead/pyadamas ir -O0 <case> > /tmp/o.ir   # C++ forward_slot_loads
/tmp/pa <case> /tmp/x.s --mode=canonical --opt=forward_slot_loads && diff /tmp/o.ir /tmp/x.s.ir
```

- oracle 模式（`PYADAMAS_OPT_ORACLE`，harness 自动注入）：`i`=ifconv、`l`=licm、`f`=forward_slot_loads、
  `g`=forward_global_loads、`t`=把 C++ `vreg_ty/vreg_nonneg` 截到文本口径（plain Python 参考实现对照）。
- 双实现：plain Python `opt_ifconv_text/opt_licm_text` 与 pa 编译版对拍（`ti`/`tli` 口径）**455/455**；
  幂等 455/455；`ir_func_check` 0 违规。

## 4. 风险 / 未验证

- `forward_slot_loads` 的 opt-in 面（`PYADAMAS_SLOT_XBLOCK`、`SLOT_COPY=0`/`SLOT_FWD_WIDE=0` 回退开关）
  未接线；本轮口径 = C++ **默认 -O2** 产物（默认关的子变换不移植不调用）。
- `handler_flag`/`vreg_size` 是 lower→IR 的**进程内**交接：plain Python 参考实现只有文本启发式；
  新增用这两个信息的 pass 时，双实现判据要按 `t*` 口径对照（本轮已如此）。
- M2 仍差 21 槽；下一步按命中面：rc_immortal_elide(#30)/rc_redundant_pairs(#27)、rotate_loops(#18/#26)、
  arg_hoist(#34)、self_unroll(#5)、cse(#20)、parity_fuse(#28)；fold 口径复核仍是全链逐字节的前置风险。
- 本轮未改 C++/runtime，未跑 ASan/difftest（只改 selfhost/ 与 tools/，T4 自举闸门覆盖）。

## 5. 下一步（M2 顺序）

1. rc_redundant_pairs / rc_immortal_elide（#27/#30，命中面最大）：immortal/惰性值判据需要 runtime
   常量池知识，可作为「文本不可见信息」第 3 个交接项（与 vreg_size/handler_flags 同机制）。
2. rotate_loops #18/#26（CFG 形状变换；须在 BCE/ILV 之后、RC 之前）。
3. arg_hoist / self_unroll / cse → 每批更新 M2 计数；`--opt=pipe` 全链逐字节是最终判据。
4. 全链逐字节前复核 fold/DCE 口径（R48 已知 149/389 例宽松 nv 差）。


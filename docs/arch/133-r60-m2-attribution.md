# 133 — R60 M2 差归因：70 例逐族根因 + inline 幽灵 vreg 修复（M2 85.7% → 90.2%）

> 基线：master `67e220a6`（R59 末）。worktree 分支 `p60-m2-attr`。本轮只做**归因**与一处
> 最小修复（`selfhost/opt_inline.py` 4 行），不改任何 pass 的变换逻辑；`tools/selfhost_optpipe_check.py`
> 增 `[8] --m2-attr` 归因报告（无 oracle 可复现）。
> 所有数字为本机实跑：stage0 = `/src/luo-proj/pyadamas/build/lead/pyadamas`（C++ 源 07:55 后无改动），
> 语料 `tests/selfhost/asm_cases` 513 例，简化开关 = harness `SIMPLIFY_ENV` 同一组。

## 0. 结论摘要

| 项 | R59 末 | 本轮（含修复） |
|---|---|---|
| M2（pa `--opt=pipe` == stage0 `ir -O2`，分母 = pipe 可解析 489） | **419/489（85.7%）** | **441/489（90.2%）** |
| 70 例逐字节差构成 | 未归因 | **lowering 34 + inline 幽灵编号 22 + thread_jump#23 9 + inline env_slot 5** |
| 24 例 pipe fail-closed | 未细分 | **23 = IR 文本模型缺 gen.* op（非 async/gen 语义）；1 = asm 后端缺 pa_dict_try_get** |
| 修复后剩余差 | — | 48 例 = lowering 34 + thread_jump 9 + env_slot 5（`[8]` 分类实测） |

**一处已验证修复**：`selfhost/opt_inline.py` 把内联后每函数真实 vreg 计数（含「不可见幽灵 vreg」）
回写 `IRFunc.vreg_size`。修复后 **441/489**，22 例编号差全部逐字节消失，其余 419 例零回归。

## 1. 方法：受控链逐槽二分（临时 C++ prefix oracle）

判定每例「第一个与 C++ 分叉的 pass 槽」：

1. C++ 侧：临时 worktree（`67e220a6`）+ 在 `src/opt/opt.cpp` 每个 `opt_stats_run` 前插
   `if (opt_oracle_stop(k)) return;`（`PYADAMAS_OPT_ORACLE_PREFIX=k`），并在首 fold 前加
   `-N` 直返（纯 -O2 lowering，不跑 pass）；另加 `PYADAMAS_OPT_ORACLE_VDBG` 打印每函数
   `vreg_ty.size()`。构建 1 次（ccache ~40s），验证后 worktree 删除、**不提交**。
2. pa 侧：`pa <case> out --mode=canonical --opt=<opt_pipe.opt_pipe_plan() 前缀逗号链>`（29 档）。
3. 对齐：C++ 34 槽 ↔ pa plan 29 步（`PIPE_PA` 的 `~inline`/门控槽折叠；#23 单独一档）。
   逐档比较 IR 文本，取第一个不等的档 = 该例首差 stage。
4. 全量：489 例 × (29 pa + 37 C++ prefix) 进程，24 并发 ≈ 35s（每例 ~20ms，语料小）；
   首差 stage 分布 70 例合计 70（无「收敛回等」）。

## 2. 归因矩阵（修复前 70 例）

| 族 | 例数 | 占比 | 首差 stage / 形态 | 根因 | 修复位置 |
|---|---|---|---|---|---|
| **L-lowering** | **34** | **48.6%** | 首 fold 之前（-O2 lowering 已不同） | C++ lower 的 `opt_level>=1/2` 分支未在 pa lower 复刻 | 见 §3.1 |
| L1 unchecked 标记 | 28 | 40.0% | `index.get` vs `index.get.unchecked` 单点文本差 | `range(len(a))`/下标形态的 bounds/非负提示 | `selfhost/lower_stmt2.py`+`lower_base.py`（对应 C++ `src/lower/stmt_for.cpp:245/656`、`idiom.cpp:157`、`func_ctx.h` patches） |
| L2 str iadd slot | 3 | 4.3% | `slot.addr`+`call.rt pa_str_iadd_slot` vs load/bin.add/rc_temp | `槽 += str` 的 O2 lowering 惯用形 | pa lower 增补同分支 + asm 侧 `pa_str_iadd_slot` 编组 |
| L3 rc elide | 2 | 2.9% | C++ 少 `rc_inc/rc_dec`（list 元素入槽） | lower 期 borrow/归属消除（O2） | pa lower 的 borrow/owned 判定加 opt 口径 |
| L4 builtin reduce | 1 | 1.4% | `pa_list_min_i64`（C++ 还有 88 个幽灵 vreg） | `min()/max(list[int\|bool])` → AVX2 归约调用（`src/lower/aggregate.cpp:249` `opt_level>=2`） | pa 聚合归约 lowering 该分支 |
| **P-inline ghost** | **22** | **31.4%** | 首个「分配新 vreg」的 pass（rotate#1 10 / rotate#2 6 / ifconv#1 3 / unroll 2 / gpromote 1） | 内联产生的不可见 vreg 未计入后续编号基数（详见 §4） | `selfhost/opt_inline.py`（已修，+22） |
| **P-thread_jump** | **9** | **12.9%** | #23 thread_jump_blocks | **该 pass pa 未移植，且 C++ 默认开**（详见 §5） | 新 `selfhost/opt_jump.py` + PIPE_PA[22] |
| **P-inline-envslot** | **5** | **7.1%** | inline#1/2（capture_*） | C++ inline 跳过 `env_slot>=0` 的 callee；pa 文本层看不到 env_slot → 多内联（R58 已登记） | lower→IR 第 3 交接项（`ir_optmeta.py`+`lower_mod2.py`+`opt_inline.py`） |

形态口径（`[8]` 分类）：上述 70 例最终文本的差异形态 = **纯编号差 30**（22 幽灵 + 8 thread 被编号同形掩盖的部分）、
**单点标记差 28**（index.get.unchecked）、**结构差 12**（min/max 归约、str iadd 形、rc 记账、5 capture）。

## 3. 各 pass 首差族的具体证据（修复前）

- **rotate_loops_function#1 10 例 / #2 6 例、ifconv#1 3 例、unroll 2 例、gpromote 1 例**：首差出现在该 pass
  *第一次分配新 vreg* 之时；fix 前 pa 新 vreg 起点恒为「文本最大 vreg+1」，C++ 为「`vreg_ty.size()`」，
  差 1/2/4/5/9/14/18 个（例如 `cls_implicit_list_local`：inline 后 C++ `__pa_main` `vreg_ty.size()=147`，
  文本 max=142；pa 同 stage 文本逐字节相同但计数器=143）。差异纯编号、IR 结构一致。
- **thread_jump_blocks 9 例**：C++ 在 #23 把「branch → 单 jump 中转块」的出边直接指向链尾；
  pa 无该 pass，最终 CFG 出边目标不同（`gcd_sub`/for 家族等）。首差文本仅 branch/jump target 编号，
  后续 pass 不会自发复原。
- **inline 5 例**：`capture_*` 族；pa 内联了 C++ 因 env_slot 跳过的闭包，最终函数体积/调用形态不同
  （结构差，非编号差）。

## 4. 修复：inline 幽灵 vreg 计数回写（+22 例，M2 85.7%→90.2%）

**根因**：C++ `inline_at` 里 `vmap` 按 `callee.vreg_ty.size()`（含 lower 期 erased 尾部幽灵）为被调
全域分配 vreg，其中「被 `reg_subst` 替换掉的 load.slot def」等条目**不出现在 IR 文本**；
上限 `fn.vreg_ty.size()` 因此大于文本 max+1。pa `InlCtx` 已按 `nvcallee` 全域在 `INL_NV` 里计数
（口径一致），但 `opt_pass_inline` 结束后没有把 `INL_NV` 写回 `IRFunc.vreg_size`；
后续 pass 用 `ir_func_vreg_count()=max(文本max+1, vreg_size)` 起号，于是少算幽灵、整体偏移。

**修法**（`selfhost/opt_inline.py`，两处 inline 轮次后各 2 行）：
```python
if INL_NV[fi] > m.funcs[fi].vreg_size:
    m.funcs[fi].vreg_size = INL_NV[fi]
```
**验证**：M2 419→441/489；22 例编号差全部消失；原 419 例无一变差；`--opt=pipe --opt-report`
其余统计不变；`--opt-strict` 仍 fail-closed。默认路径（无 `--opt`）零调用，canonical IR/asm 零回归。

## 5. 重要口径修正：thread_jump_blocks (#23) 是**默认开**的缺口

`src/main.cpp:493` 处 `prog.loop_opt = 3`（bit0=thread_jump, bit1=ILV/BCE）是 -O2 默认。
因此 R59 文档/工具 `pipe_gap` 把 #21/#22/#23 统称「3 个 loop_opt 门控槽（C++ 默认关）」**对 #23 是错的**：
#23 默认开、pa `PIPE_PA[22]=""` 未实现 → 「默认开槽缺口 0」实际为 **1**（thread_jump_blocks）。
`PIPE_GATE` 里 loop_opt&1 的语义本身是对的，只是被当作默认关统计。本轮已在本报告中改口径，
建议下一轮修正 `opt_pipe.opt_pipe_missing()`/工具文案：按 `loop_opt=3` 判断默认开。

## 6. M2 100% 剩余阻塞清单（按收益/成本排序）

| 优先级 | 阻塞 | 例数 | 修复位置 | 修后 M2（489 口径） |
|---|---|---|---|---|
| P0 | thread_jump_blocks #23 移植 | 9 | 新 `selfhost/opt_jump.py`（C++ `src/opt/intloop.cpp:90`，~60 行）+ `IR_PASS_ORDER` + `PIPE_PA[22]` | 450/489（92.0%） |
| P0 | asm 后端 `pa_dict_try_get` 特判 | 1（fail-closed） | `selfhost/asm_emit.py` `gen_call_rt`：按 C++ `src/backend/call_inst.cpp:311-321`（idx=值出口帧槽，%rax=found；含 `_str` 变体） | 451/489（92.2%） |
| P1 | -O2 lowering 同步（L1/L2/L3/L4） | 34 | pa lower 增加「opt-level=2 lowering」口径：`lower_stmt2`/`lower_base`/`lower_expr*`/`lower_mod2` 对应 C++ 各 `opts_.opt_level>=1/2` 分支（unchecked/非负提示、str_iadd_slot、rc elide、list min/max 归约） | 485/489（99.2%） |
| P1 | inline env_slot 交接 | 5 | `ir_optmeta.py` 第三交接项（同 vreg_size/handler_flag 机制）+ `lower_mod2.py` + `opt_inline.py` 的 `can_inline` | 490/490（100%，分母含补回的 dict_read_write） |
| P2 | IR 文本模型补 gen.* op | 23（fail-closed） | `selfhost/ir_model.py` `IR_ALL_OPS` 补 10 个：gen.new/set/state/closing/sent/yield/await/exc/rethrow/done（C++ `src/ir/ops.h:155-166`；asm 侧已支持这些文本 op） | 进分母（513）；需再对 pass 门禁（is_generator/终结指令） | 

预期路径：**P0 两项 → 92.2%**；**+P1 lowering → 99.2%**；**+env_slot → 489 现口径 100%（490/490）**；
再把 23 例 gen/async 纳入分母（P2）后为 **513 全口径**。

## 7. 复现

```bash
# 一键归因（含 M2 计数；无 oracle 也可）：本 worktree 需显式 --stage0
python3 tools/selfhost_optpipe_check.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --no-run --m2-attr --m2-attr-json /tmp/m2.json
# 期望输出：[7] 441/489（90.2%）；[8] L-unchecked 28 / L-str-iadd-slot 3 / L-rc-elide 2 /
#           L-builtin-reduce 1 / P-inline-envslot 5 / P-structural 9 / F-ir-model 23 / F-asm-rt 1
```
逐槽二分（首差 stage）需要临时 C++ prefix oracle：本轮的 `oracle_edits()` 补丁方式（每槽
`PYADAMAS_OPT_ORACLE_PREFIX` early-return + `-N` nofold + `VDBG` 尺寸打印）记录在
worktree 分支 `p60-m2-attr` 的提交说明中；oracle 产物 `/tmp/m2attr/oracle_prefix` 仅本机临时。

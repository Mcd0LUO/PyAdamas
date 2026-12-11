# 98 — R45 irframe：结构化 IR 框架（tier C/D pass 前置）+ opt_fold 迁移（2026-12-11）

> 状态：**框架落地，默认路径零调用、产物不变**。基线 master `850e24d5`（R44：opt_fold 文本层
> fold+DCE opt-in、stage2 fixed-point 已进闸门）。worktree `p415-irframe`。
> 交付：`selfhost/ir_model.py`（1120 行，manifest 新 `ir` 组，顺序 lower → ir → opt → pc）
> + `selfhost/opt_fold.py` 迁移到结构化框架（文本级 → IRInst 级，输出逐字节不变）
> + `tools/selfhost_irframe_check.py`（一键验证，507 行）+ 本文件。

## 0. 结论摘要

| 项 | 结果 |
|---|---|
| 字节保真（核心判据） | canonical **335/335** 份中间 IR：parse → emit **逐字节相同**（plain Python 620–670ms/335 例；编译版 pa_irframe net **0.34s/335 例 ≈1.0ms/例**） |
| pa 自己的中间 IR | pa canonical 产出的 `.ir` == stage0 `ir -O0` **335/335**，且这些 IR parse→emit **335/335** 逐字节 |
| use-def/CFG 自检 | 991 函数：重复定义 **0**、使用未定义 vreg **0**、块目标越界 **0** |
| opt_fold 迁移 | canonical 335/335：plain Python 框架参考实现 == pa `--opt=fold` IR **逐字节**；`--opt=fold` 的 IR/asm 与 R44 基线 **335/335 逐字节相同**（强于「收益量级保持」） |
| 收益（保持 R44） | IR 行 52,581→51,011（−2.99%）、IR 指令行 41,416→39,846（**−3.79%**）；folded=67 / branch=0 / deleted=1,570 / changed_funcs=566 |
| 默认路径 | 不加 `--opt` 时 `ir_model` 零调用；canonical IR/asm 与 stage0 **335/335 逐字节**（新编译器源码下复验） |
| 硬闸门 | stage1 **6/6 ACCEPT**；`checkall --fixedpoint` **PASS**（P1==P2 2,081,278 行逐字节、stage2==stage3、行为等价 16/16，99.06s）；check_size / split_check OK |
| 文件规模 | ir_model.py 1,120 行（≤1200）；opt_fold.py 233 行；check 工具 507 行 |

## 1. 为什么需要（R44 optspike 结论的落地）

`docs/arch/97-r43-r44-results.md` §3：单 pass 工时 15–20 min，但 **tier C/D**（inline/LICM/
BCE/去虚拟化）必须结构化 IR —— 文本层只能做 tier A/B，且 R44 已踩到「`index.set/field.set`
的 `" = "` 不是 def」的 use-count 陷阱（当时 29/335 例优化后 SIGSEGV）。

本框架把 canonical IR 文本（`lower_mod.dump_ir` 的产物）解析成对象模型，pass 只按字段改写，
最后由模型重新发射 —— 文本陷阱从根上消失，且「未改动部分逐字节不变」由 round-trip 判据保证。

## 2. 模型与 API（selfhost/ir_model.py）

数据模型（全部 `ir_` 前缀函数 + `IR*` 类，避让 selfhost 既有命名）：

| 层 | 内容 |
|---|---|
| `IRModule` | `globals: list[IRGlobal]` / `strings: list[IRString]` / `classes: list[IRClass]` / `funcs: list[IRFunc]` / 头部 `; globals: N` 校验 |
| `IRFunc` | index/label/ret/params（slot+type）/slot_tys/blocks |
| `IRBlock` | number/name/insts |
| `IRInst` | dst/dash/op/args/typ/line + 派生 `uses`；`args` 是操作数原文（canonical render 唯一依据），`ir_inst_set` 是改写唯一入口（同步 uses） |
| 解析/发射 | `ir_parse_text` / `ir_emit_text` / `ir_parse_file` / `ir_emit_file` / `ir_roundtrip_text` |
| 遍历/别名 | `ir_func_blocks` / `ir_block_insts` / `ir_inst_op` / `ir_inst_is` / `ir_inst_arg_vregs` / `ir_func_find_block` / `ir_find_func` |
| CFG | `ir_block_succs` / `ir_func_succs` / `ir_func_preds`（branch 双后继、jump 单后继、非终止 fallthrough；块号即列表下标） |
| use-def | `ir_func_use_def`（IRUseDef：uses 计数 + 每 vreg 定义块/位置）/ `ir_func_use_counts` / `ir_func_def_of` / `ir_func_vreg_count` / `ir_func_check`（结构自检） |
| 常量/字符串池 | `ir_string_intern` / `ir_string_text` / `ir_find_string` |
| pass 框架 | `IR_PASS_ORDER`（注册顺序 = 执行顺序）、`ir_pass_registered`、`ir_run_pass`、`ir_run_pipeline`、`ir_stats_text`；pass 返回 `[folded, branch_folded, deleted, changed_funcs]` 增量 |
| 判定表 | `IR_ALL_OPS`（52 个 canonical op，未知 op fail-closed）、`IR_PURE_OPS`（DCE 白名单）、`IR_BIN_INT_OPS`、`IR_UN_INT_OPS` |

新增一个 pass 的固定动作（tier C 起）：
1. `selfhost/opt_<name>.py`：`def opt_pass_<name>(m: IRModule) -> list[int]`；
2. `IR_PASS_ORDER` 追加名字 + `ir_run_pass` 加一行 dispatch；
3. manifest 已有 `opt` 组按需追加文件（或新组），所有 harness 经 `--emit compiler` 自动展开；
4. 验证走 `tools/selfhost_optspike.py`（canonical A/B/C + corpus A/B）+ `tools/selfhost_irframe_check.py`。

## 3. 字节保真的实现要点

- 指令行三段式：前缀只认 `lhs == "_"` 或 `%<digits>`（`index.set %a[%b] = %c` /
  `field.set %a+8 = %b` 的 `=` 在操作数后，**不是** def）；`op` = 字母/数字/点最长前缀；
  其余是 `args` 原文（`list.new{%1, %2}` / `tuple.new{}` 的 `{...}` 整段是 args）。
- 注解重建：`typ` 仅 def 指令、`line>0` 才写 `@N`；`  ; <typ> @<line>` 逐字节对齐 dump_ir。
- 结构行：globals/strings（`"..."` 转义只处理引号/反斜杠/换行/TAB，其余原样，含裸 CR）/
  class（`(N fields, vtable: f... )`，空表 `vtable:)`）/ func header（参数/返回类型可含空格，
  按括号配平切）/ slots（按 ` s<digits>=` 声明边界切，类型可含空格/`tuple[int, int]`）/
  bb 标签。函数/块/全局/字符串号一律按列表下标重编号（pass 增删块后自然连续）。
- **裸 CR**：`str_cr_literal` 用例的字符串常量含裸 `\r`（stage0 `Constant::quote` 只转义
  `" \\ \n \t`），读取必须 `newline=""`（与 `asm_parse_meta.read_ir_text` 同口径），
  否则行结构被折行破坏。这是 335 例里唯一需要特殊 I/O 口径的形态。
- 输入是 pa 自己 `dump_ir` 的文本：canonical 335/335 已证明 == stage0 `ir -O0`，因此
  「parse→emit == 原文」同时覆盖 stage0 中间 IR 与 pa 中间 IR 两种来源。

## 4. 验证口径（全部本机实跑）

一键：`python3 tools/selfhost_irframe_check.py --opt-ab`（默认 stage0 = worktree `build/lead/`，
worktree 下自动回退主仓库同路径；~10s 全跑）。

| # | 口径 | 结果 |
|---|---|---|
| 1 | stage0 `ir -O0` 生成 335 份中间 IR（固定 canonical 对拍同组 13 个简化开关） | 335/335，52,581 行 / 1,598,766 字节 |
| 2 | plain Python exec `ir_model.py`：parse→emit 逐字节 + `ir_func_check` | **335/335 逐字节**；991 函数 dup_def=0 / undef_use=0 / bad_target=0；620–670ms（1.85ms/例） |
| 3 | 编译版 `pa_irframe`（manifest `ir`+`opt` 组 + driver，stage0 -O1 构建）：parse→emit 逐字节 + 计时 | **335/335 逐字节**；墙钟 rt=0.36s、rw(I/O 基线)=0.02–0.03s、**net≈0.34s（1.01ms/例）** |
| 4 | pa canonical 产出的 `.ir` vs stage0 `ir -O0`；pa 中间 IR parse→emit | **335/335** / **335/335** 逐字节 |
| 5 | opt 迁移：plain Python 框架参考实现 vs pa `--opt=fold` 的 IR | **335/335 逐字节**；folded=67 branch=0 deleted=1,570 changed_funcs=566；IR 行 52,581→51,011（−2.99%）、指令行 41,416→39,846（−3.79%） |
| 6 | opt 迁移 A/B（本轮实跑，非工具内）：新 pa `--opt=fold` 的 IR/asm vs R44 基线（master 实现的 335 例产物存盘对拍） | **IR 335/335 + asm 335/335 逐字节相同** |
| 7 | 默认路径零回归（新编译器源码）：canonical IR/asm vs stage0 `ir/asm -O0` | **335/335 + 335/335** 逐字节 |
| 8 | 语义：`tools/selfhost_optspike.py`（A/B/C + tests/run accepted 38 抽样） | **PASS**：canonical 335/335（IR/asm 逐字节 + opt A/B 335/335）、ASM 359,790→356,000（−1.05%）；corpus accepted 38/739，opt A/B **38/38**、ASM −1.57%、CPython 34/38（4 例为 R44 已记录的未优化路径既有差异） |
| 9 | 硬闸门：stage1 6/6、`checkall --fixedpoint` | stage1 **6/6 ACCEPT**（L5_full 28.4s，L5 canonical 335/335 IR+asm 全口径 all_ok）；fixedpoint **PASS**：P1==P2=1（2,081,278 行逐字节）、stage2==stage3、行为等价 16/16，99.06s |
| 10 | canonical 全链对拍（`selfhost_asm_diff.sh --canonical --run-sample 5`） | pass=335 fail=0、ir_ok=335、runtime_ok=67+sampled 268、asm 总行 359,790 |

## 5. 与既有链路的集成点

| 文件 | 改动 |
|---|---|
| `selfhost/ir_model.py`（新） | 结构化 IR 框架 + pass 驱动（1,120 行，≤1200 硬限） |
| `selfhost/opt_fold.py` | R44 文本级 → IRInst 级迁移（语义规则逐条不变；233 行）；`opt_apply` / `opt_report` / `OPT_CFG` 对外契约不变，pa_compiler 零改动 |
| `tools/selfhost_manifest.py` | 新增 `ir` 组 `["ir_model.py"]`；`COMPILER_GROUPS` = parser→asm→lower→**ir**→opt→pc |
| `tools/selfhost_splice.py` | compiler 拼合单元文件列表加 `ir` 组（L5/stage1/fixed-point 同序同文） |
| `tools/bootstrap_fixedpoint2.sh` | [1/8] amalgam 溯源组循环加 `ir`；L5 缓存指纹文件列表补 `ir_model.py` **和** `opt_fold.py`（后者是 R44 遗留缺项：只改 opt_fold 时旧缓存会命中旧 L5） |
| `tools/selfhost_irframe_check.py`（新） | 上述 1–5 口径一键验证；`--no-pa` 快速（~2s）、`--opt-ab` 加迁移口径 |
| `selfhost/pa_compiler.py` | **未改**（`--opt=` 契约不变；默认关时 ir_model 零调用） |

注：`checkall.sh` 对 `selfhost/ir_model.py` 的 T4 映射走 `selfhost/*` 兜底 = T4-ALL + T4-FIXPOINT（保守但正确），无需改 classify。

## 6. 增加一个 tier C pass（LICM）的工时评估（框架能力评估）

框架已消除的通用成本（R44 口径 6–10h 里的大部分）：IR 文本解析/重发射与逐字节保真、
vreg uses/defs、块/函数遍历、块号重编号（emit 按列表下标）、pass 注册/驱动/统计、
一键验证 harness。**tier A/B 单 pass 现在 ≈30–60 min**（R44 的 15–20 min 是文本层；结构化后
少了文本陷阱调试，多了走框架 API 的固定动作）。

LICM（`selfhost/opt_licm.py`）还需要框架目前没提供、但可直接在 pass 内基于 CFG 实现的三块：

| 工作块 | 估时 | 说明 |
|---|---|---|
| 支配树（迭代数据流，基于 ir_func_preds/succs） | 0.5–1h | O(n²) 迭代到不动点即可；LICM 只用「preheader 支配循环」 |
| 自然循环：回边（preds 中 succ==自身块）+ 循环体闭包 + preheader 插入 | 1–1.5h | preheader = 新块 + 改写前驱跳转（branch/jump args 改 bbN）；emit 自动重编号，块内 vreg 编号不变 |
| 不变量/安全性分析 | 1–1.5h | `IR_PURE_OPS` 白名单 + 循环内无 store.slot/store.global（保守：任何 store 即放弃该槽/全局 load）+ 不做别名分析时只 hoist 纯算术/常量/`load.slot/global`（loop 内无写） |
| hoist + 一致性 + 验证 | 0.5–1h | 指令移入 preheader（def 仍单赋值、支配头部）、`ir_func_check`、canonical 335 零回归 + opt A/B + IR 计数 + P1==P2 |
| **首个 tier C pass 小计** | **3.5–6h** | 不含框架（已投入） |

后续 tier C（rotate_loops / loop_bound_bce / version_bounds）复用支配树/自然循环后 **2–4h/个**；
tier D（inline/devirt）还要模块级调用图 + 函数克隆 + 后端协同，**3–6h/个** 量级（沿用 R44 估算）。

**框架能力边界（诚实记录）**：当前只有「整模块 parse→model→emit」与 CFG/use-def，没有支配树、
别名分析、指令级克隆/插入的专用 helper（但 list 操作 + `ir_inst_set` 已够用）；tier C 的块手术
（新建块/改边/克隆块）建议先补 2–3 个 helper（约 1–2h 一次性），可把首个 tier C 压到 2.5–4h。

## 7. 未验证 / 风险

- 本框架只覆盖 canonical IR 的 52 个 op 与 asm_cases 语料形态；**非 canonical 子集**（native 后端
  路径、更多的 stage0 op）未覆盖 —— parse 对未知 op fail-closed（raise ValueError），不会静默。
- `IR_PURE_OPS` 沿用 R44 收窄白名单；tier C/D 扩白名单时仍需逐个证明 RC/异常口径（R44 §2.2 的清单）。
- opt_fold 为保迁移前后逐字节一致，沿用了 R44 的宽松 nv 口径（只数 uses，不数 def → 不 DCE
  「def 号 > 最大使用号」的死指令，241 条）；**框架通用接口 `ir_func_vreg_count` 含 def**，tier C/D
  pass 应用后者（切换只会多删这 241 条死 def，IR 收益略增）。
- 性能：上述 335 例是 335 次进程内调用；框架本身无缓存/增量 API（tier C 的 pass 在单函数内做，
  不必重复 parse 全模块 —— 一次 parse + 多 pass 流水线由 `ir_run_pipeline` 支持）。

## 8. 复现命令

```bash
# 一键：字节保真 + use-def 自检 + 编译版计时 + pa 中间 IR + opt 迁移口径（~10s）
python3 tools/selfhost_irframe_check.py --opt-ab
# 快速（不构建 pa compiler，只做 stage0 IR + plain Python + 编译版 ~2s）
python3 tools/selfhost_irframe_check.py --no-pa
# opt 语义/收益/corpus 抽样（R44 harness，自动经 manifest 拼入 ir 组）
python3 tools/selfhost_optspike.py --stage0 build/lead/pyadamas --jobs 8
# canonical 全链对拍
bash tools/selfhost_asm_diff.sh build/lead/pyadamas --canonical --run-sample 5
# 硬闸门
bash tools/checkall.sh --fixedpoint
```

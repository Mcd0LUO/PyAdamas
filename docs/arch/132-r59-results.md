# 132 — R59 结果：超级并行波 12 轨、M2 85.7%、覆盖 211/748、自举闸门全绿（2026-12-12）

> R59 一次并行 11 个子代理（12 条轨含 B07 修复与 m4-parity 二次修复），按「推理优先、批次末统一验证」跑。

## 0. 总闸门（合并后实测）

| 项 | 结果 |
|---|---|
| canonical | **513/513**（IR+asm 逐字节，551,380 行 asm） |
| corpus accepted | **211/748（28.2%）**；IR 逐字节 201、asm 198（10 例差异集中在 B01 unknown 放宽的已知面） |
| M2（pa -O2 vs stage0 -O2） | **85.7%（419/489）**；默认开槽缺口 **0**；仅 3 个 `loop_opt` 门控槽（C++ 默认关） |
| stage2 fixed-point | **PASS**（P1==P2、stage2==stage3、行为等价 16/16，约 160s） |
| stage1 | **6/6 ACCEPT**（本轮中段实测） |
| T5（--merge --full） | **PASS**（12:37，fixedpoint 169s；在 `213f5266` 树实测） |
| strict 负例 | DANGER 0、行为一致 24/24（保持） |

## 1. T-OPT：M2 74.9% → 85.7%（默认开槽全部补齐）

本轮移植 11 个 pass（新增 12 个 `selfhost/opt_*.py`）：

| 槽 | pass | 文件 |
|---|---|---|
| #6 | exc_direct | opt_exc.py（C++ 默认关门控 → PIPE_GATE default-off） |
| #9 | unroll_const_loops | opt_unroll.py（1198 行） |
| #11/#12/#15 | fuse_dict_bump/tryget ×2 | opt_dict.py（905 行，含 count 融合） |
| #14 | promote_globals_in_loops | opt_gpromote.py（728 行，含 libstdc++ 桶序对拍） |
| #17 | version_bounds_function | opt_vbounds.py（596 行；CFG 克隆） |
| #20 | cse#1 | opt_cse.py（941 行） |
| #27/#28/#29 | rc 两段 + parity_fuse + rc_unknown | opt_parity.py（544 行）/ opt_rc.py 增量 |
| #32/#33/#34 | list_data_ptr/and_chain/arg_hoist | opt_lptr.py/opt_and.py/opt_arg.py |

- 管线注册重建：`IR_PASS_ORDER` 24 pass、`PIPE_PA` 34 槽（3 个 loop_opt 槽留空=C++ 默认关），`--opt-level=2 --opt-strict` 正确 fail-closed。
- **M2 剩余 14.3% 构成**：24 例 `pipe` fail-closed（async/生成器形态未被 ir 文本模型收录）+ 少量文本口径差；不是 pass 缺失。
- 已知缺口：`#31 inline_tuple_load`（C++ opt-in 默认关）、`#4 tailr1`（默认关）、`loop_opt` 三槽（默认关）。

## 2. T-COV：199 → 211

| 轨 | 内容 | 数据 |
|---|---|---|
| cov-gen | B08 生成器最小子集（`lower_gen.py` 652 行：yield 状态机/生成器堆帧/for-gen 迭代、gen.yield 终止指令） | canonical +10 用例 |
| cov-b07 | asyncio 全成员表（run/sleep/Future/Event/Lock/Queue/TaskGroup/timeout/gather/create_task…）+ async 方法（双函数槽/vtable 包装）+ await 放宽到 task/future + Task/Future 方法 | canonical +6 用例，5 例 asm 修复后逐字节 |
| cov-unk | B01 unknown 值域：len(unknown)/未知函数值动态调用/混合字面量 list[unknown]/下标·in/裸容器洞按调用点填 | +11 accepted（IR 201/211） |

## 3. 基础设施 / M4 前置

- **speed-ir**：IR 文本快加载（`pc_irfast.py` 687 行）：L5 解析 35.9s→1.9s（CPython 口径，快照逐字段等价）、源快扫 29.9s→0.02s；batch 接入 prodbin 主路径。
- **m4-parity**：G8 lang_gaps 族建模（`pa_lang_gaps_enable`/method_register 422 次/dataclass repr·eq 合成/`import dataclasses` 全局/ptag 侧信道）；修复 IR 快加载绕过 type_tags 交接的静默问题；修复 lang_gaps 下 `repr(类实例)`/`类实例 ==` → vcall `__repr__`/`__eq__`。
- **B07 canon 修复**：gcrel 两阶段释放（异常上下文槽先释放、RC 槽按 status）、MakeList imm 还原、协程/async 方法堆形参。

## 4. 本轮踩坑与修复（均已在 master）

1. **dataclasses from-import 运行期发射**（m4-parity 初版）导致自举 stage2 链接缺 `pyadamas$dataclasses$v$0$init` → 恢复 stage0 口径「编译期消解、无运行期符号」。
2. **多轨注册表冲突**：11 个 pass 同时改 `ir_model.py`（IR_PASS_ORDER/dispatch）、`opt_pipe.py`（PIPE_PA/GATE）、`manifest.py`；统一重建分发表 + PIPE_PA 34 槽。
3. **1200 行硬限**：新增段 `lower_gen/lower_stmt_z/opt_*`；pc_irfast 必须在 pc_native 前（class Native 跨段）。
4. **pi_irfast 与 type_tags 交接**：快加载默认开后 ptag 侧信道静默失效，已补交接。

## 5. 下一步（R60）

1. **M2 收尾**：24 例 pipe fail-closed（async/gen 的 IR 文本模型）+ 剩余 14.3% 差异归因；`--opt-level=2` 端到端（canonical→-O2 产物）跑通。
2. **M3 就绪**：pa -O2 fixed-point harness 设计（stage0 -O2 编 L5 → P1b；pa -O2 编 L5 → P2b）。
3. **M4**：G8 lazy 差异收尾（lang_gaps 用户面）、编译吞吐（IR 往返已优化，后端 emit 仍 18×）。
4. **覆盖**：B01 unknown 剩余 7 例 IR 差、B07 async 余项（asyncgen/async for/Queue 方法）、B04 模块类余项。

# 129 — M2 剩余缺口：纯推理性施工计划（2026-12-12）

> 用户指令：本轮不跑测试，纯推理。本文由 `selfhost/opt_pipe.py` 的 PIPE_CPP/PIPE_PA 表 + `src/opt/opt.cpp` PASS-ORDER 注释 + C++ 源文件规模推导，**未运行任何闸门/oracle**。

## 1. 缺口分类（34 槽口径）

- **默认开、pa 未实现（M2 真正的缺口，11 槽）**：
  | 槽 | C++ pass | 源文件/LOC | 门控 | pa 现状 |
  |---|---|---|---|---|
  | #6 | exc_direct | `exc_direct.cpp` (~14k) | 默认开 | 无 |
  | #9 | unroll_const_loops | `unroll.cpp` (~35k) | PYADAMAS_UNROLL_CONST 默认开 | 无 |
  | #11 | fuse_dict_bump | `dict_bump.cpp` (~7k) | 默认开 | 无 |
  | #12/#15 | fuse_dict_tryget ×2 | `dict_fuse.cpp` (~20k) | 默认开 | 无 |
  | #14 | promote_globals_in_loops | `global_promote.cpp` (~19k) | 默认开 | 无 |
  | #17 | version_bounds_function | `intloop_bce_guard.cpp` (~34k) | 默认开 | 无（ilv 只是 affine 变体） |
  | #28 | parity_fuse | `parity_fuse.cpp` (~18k) | 默认开（R55） | 无（C++ 侧 R55 已加） |
  | #29 | rc_unknown_specialize | `rc.cpp` 片段 | 默认开 | 无（rc.cpp 另 3 段已移植） |
  | #32 | list_data_ptr | `loop_ptr.cpp` (~28k) | PYADAMAS_LIST_PTR 默认开 | 无 |
  | #33 | and_chain | `and_chain.cpp` (~17k) | PYADAMAS_AND_FUSE 默认开 | 无 |
  | #34 | arg_hoist | `arg_hoist.cpp` (~15k) | PYADAMAS_ARG_HOIST 默认开 | 无 |

- **门控默认关，不影响默认 -O2 逐字节（7 槽，可暂缓）**：#4 tailr1（default-off）、#20 cse#1/#21 dedup_block_loads/#22 cse#2（loop_opt&4）、#23 thread_jump_blocks（loop_opt&1）、#31 inline_tuple_load（default-off）。
- 已覆盖：inline（#1-3）、licm、forward_*、ifconv、rotate_*、rc_redundant_pairs、rc_immortal_elide、ilv、bce、fold 首尾。

## 2. 每槽 pa 实现草图（推理）

### 批 A：小体量、独立、高确定性（先做）
1. **#6 exc_direct**：内联后 call→exc.raise 直接化 + `ExcEnter/ExcLeave` 版图判定。pa 难点：C++ 用 `fn.blocks` 布局下标判保护区；文本 IR 需按块序推断（已有 `has_handlers` 侧通道），预计 150–250 行。
2. **#29 rc_unknown_specialize**：`dec_unknown` → `dec` 当槽类型已知为堆类型。pa 已有类型文本 + rc 两遍框架（`opt_rc.py`），增量约 80–150 行；与 #30 共用数据流，合并进 opt_rc.py。
3. **#28 parity_fuse**：奇偶菱形融合（collatz 收益）。纯块内指令 + 一条 jump 目标，无 CFG 改；文本 IR 可做，局部奇偶格即可（C++ 17.6k 行压缩后约 250–350 行）。命中面小（canonical 3 函数/1 例）但零风险。

### 批 B：字典融合（#11/#12/#15）
- `d[k]=d.get(k,def)+delta` 与 `contains+get` 双查找融合；依赖**同一堆槽**判据与 load.slot 形态（#15 要 #14 先跑）。pa 侧需 `opt_dict.py`（~300 行），并依赖 `slot` 类型文本；难点：`d.get` 调用形态识别 + 默认值常量。

### 批 C：循环/全局（#9/#14/#17）
- **#9 unroll_const_loops**：常量 trip ≤8 全展开 + 归纳变量代换。pa 需先有 `while` 结构识别（BCE 已有 iv 识别），展开后指令复制 + 常量折叠交给 fold；预计 300–450 行，风险中（vreg 编号/块号一致性）。
- **#14 promote_globals_in_loops**：模块私有标量 global→slot 寄存器化，入口 `load.global` 提升。pa 侧已有 `forward_global_loads` 基础；需模块级扫描（`hoist_globals` 已有），预计 200–350 行。
- **#17 version_bounds_function**：入口边界检查 + unchecked 副本；`intloop_bce_guard.cpp` 三种形态（R22/dual-iv/shift）pa 已有 bce 部分，缺口是版本化克隆；预计 300–500 行，风险高（CFG 克隆/vreg 复制）。

### 批 D：晚序 pass（#32/#33/#34，必须在最后）
- **#32 list_data_ptr**：热循环 list 下标共享 data 指针缓存槽；需后端 callee-saved 槽分配配合（pa asm 已有槽分配），预计 250–400 行。
- **#33 and_chain**：短路 and 链急切求值融合（nqueens −45.9% 墙钟）；判据简单（cmp.eq 链/纯不抛/链长≤6/单前驱），预计 200–300 行。
- **#34 arg_hoist**：调用实参纯计算上提；纯块内重排、只搬不抛，预计 150–250 行。

## 3. 依赖与顺序（推理结论）

```
inline → exc_direct(#6) → licm → fwd_slot → unroll_const(#9) → fwd_global
  → dict_bump(#11) → dict_tryget(#12) → ifconv → promote_globals(#14)
  → dict_tryget2(#15) → ifconv2 → version_bounds(#17) → rotate_old → fwd_slot2
  → cse/loop (gated) → ilv → bce → rotate_relaxed → rc_pairs(#27)
  → parity_fuse(#28) → rc_unknown(#29) → rc_immortal(#30)
  → list_data_ptr(#32) → and_chain(#33) → arg_hoist(#34) → fold_tail
```

关键约束（来自 C++ 注释）：exc_direct 必须早于 LICM/ifconv（用布局判保护区）；unroll 必须在 fwd_slot 之后、内层优化之前；promote_globals 在 ifconv 后（单块循环体）；version_bounds 在 BCE/ILV 之后、rotate 之前；parity_fuse 与 list_data_ptr/and_chain 都在所有 CFG 变换之后；arg_hoist 最后。

## 4. 对 M2 剩余 25.1% 差异的归因假设（待验证，非事实）

| 假设 | 对应缺口 | 理由 |
|---|---|---|
| H1 最大 | #9 unroll_const + #14 promote_globals | canonical 语料大量 `for range` 小常量循环与模块级循环；C++ -O2 会展开/提全局，pa 不展开 → IR 千差万别 |
| H2 次大 | #32 list_data_ptr + #33 and_chain | 热点循环 list 下标共享指针与 and 链把 pa 的多条 load+branch 留了下来 |
| H3 中 | #11/#12/#15 dict 融合 | dict 计数/查找用例（词频等） |
| H4 小 | #28 parity_fuse/#6 exc_direct/#29 rc_unknown | 命中面原本就小（C++ 统计 3 函数/1 例等） |
| H5 | #17 version_bounds | 仅「循环内不变量检查型下标」形态，语料占比未知 |

## 5. 施工顺序建议（batch，不再每改一 pass 跑闸门）

1. **Batch A**（#6/#28/#29）：预计 2 个代理 × 1 轮；风险低、可独立 oracle。
2. **Batch B**（#11/#12/#15）：1 个代理；依赖 A 后形态稳定。
3. **Batch C**（#9/#14/#17）：2 个代理（unroll 与 promote 可并行，version_bounds 独立）；风险中高，需 oracle。
4. **Batch D**（#32/#33/#34）：3 个代理并行（互为晚序但不互相改 CFG，除 #32 需在 #33 前）。
5. 每批结束**只跑一次**批量验证（canonical + M2 逐字节计数），不跑单改动闸门；交付前统一 T5。

## 6. 纯推理无法确定、必须等 oracle 的点
- 各 pass 在 canonical 470 例上的实际 changed 数（决定 M2 百分比贡献）
- 文本 IR 下 CFG 克隆（#17）与块号/vreg 编号的一致性风险
- #32 list_data_ptr 对 asm 槽分配/callee-saved 的后端交互
- 幽灵 vreg 交接对 #9/#32 的影响量

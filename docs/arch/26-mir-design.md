# 26 — MIR 层 + live-interval 寄存器分配（P-A 原型设计）

> 状态：**原型已实现，默认关**（`PYADAMAS_MIR=1`）。默认路径仍走旧 AsmGen，
> 目标 asm 逐字节不变。实现：`src/backend/mir.h` / `mir.cpp`（纯 MIR 层）与
> `mir_emit.cpp`（发射接线）。背景与路线见 [24-beating-go.md](24-beating-go.md)
> （R1）与 [25-architecture-evolution.md](25-architecture-evolution.md)（A2/A3/A4）。
## 1. 目标与边界

**目标**：给「算术/比较/mov/load/store.slot/call.rt/branch/return」子集内的函数
加机器级中间表示（MIR）与 live-interval 线性扫描 RA，用跨块/跨调用分配替代
「块内临时寄存器 + 整函数 6 槽常驻」的两段式近似，减少栈往返。

**第一版不做**：不做 SSA（IR 已论证；vreg 天生单定义，MIR 直接复用 IR vreg 编号）；
不做调度/peephole；不重写指令语义（子集外指令降级 Fallback 交给旧发射器）；
不动 GC/RC/异常协议（含 tag 侧信道、handler、EH 区、生成器整体回退）；
不追求 `PYADAMAS_MIR=1` 的 asm 与旧路径逐字节相同，只要求行为正确。
## 2. MIR 数据模型

```
Function = [Block…]；Block = [Inst…]（顺序同 IR 块内指令序）
Inst     = { op, dst, a, b, slot, target, target2, imm/fimm, sub, uses, line }
```

- **值**：MIR 值编号 = IR vreg 编号（非生成器函数 vreg 单定义；转换期多定义直接
  判不支持）。位置类别由 IR 类型决定：`Gpr`（Int/Bool，可进 callee-saved GPR 池）、
  `Fpr`（Float，可进 xmm3–7）、`Mem`（堆/unknown/其它，永远留在原 vreg 栈槽，
  保持 RC/GC 可见性）。
- **槽**：复用 IR 槽号；`slot_ty` 是宽度/浮点判定的唯一来源。
- **CFG**：由终止指令给出（Jump.target / Branch.target,target2 / Return）；
  活跃性在构造期从终止指令推，无独立边表。
- **操作码**：原生 22 个（Const*/Mov/FMov/整型 bin 8/浮点 bin 4/Cmp/FCmp/
  Neg/BitNot/Not/LoadSlot/StoreSlot/Branch/Jump/Return）+ `Fallback`。
## 3. IR → MIR 转换规则

逐块逐指令：能原生表达的转 MIR，其余转 `Fallback`（保留 IR 指令指针与全局
序号）。原生判定只看**静态类型 + 操作码**，不看 RA 结果：

| IR | MIR | 条件 |
|---|---|---|
| const.int / const.float / const.none | ConstInt/ConstFloat/ConstNone | dst 类别匹配 |
| mov | Mov / FMov | dst 浮点用 FMov |
| bin(int) | Add/Sub/Mul/BitAnd/BitOr/BitXor/Shl/Shr | dst/a/b 都 Gpr；div/mod/floordiv/pow 回退 |
| bin(float) | FAdd/FSub/FMul/FDiv | 三值都 Fpr；floordiv/mod/pow 回退 |
| un | Neg/BitNot/Not | 都 Gpr；Pos/浮点取负回退 |
| cmp | Cmp / FCmp | 整型或浮点操作数 |
| load.slot / store.slot | LoadSlot / StoreSlot | 总是原生（宽度/浮点按 slot_ty） |
| branch / jump / return | Branch / Jump / Return | branch 条件必须 Gpr |
| 其它（call.* / index.* / 容器 / convert / global …） | Fallback | — |

整函数回退（旧路径）的形态：生成器、`has_handlers`、非空 `eh_regions`、EH/Gen
标记指令、vreg 多定义、tag 侧信道（`tag_.tags_enabled`/n_tag_words≠0/直调 ptag）。
回退原因进 `Function.reason`，`PYADAMAS_MIR_DEBUG=1` 打印；均为永久回退点。
## 4. Live interval 构造

1. **块级活跃性**：值位图 `use[b]`/`def[b]`，逆序迭代到不动点：
   `live_in[b] = use[b] ∪ (live_out[b] − def[b])`，`live_out[b] = ∪ live_in[succ]`。
2. **区间包络**（按块序全局指令序号 0..n_pos）：
   `start = min(def_pos, min{first_pos(b) | v ∈ live_in[b]})`；
   `end = max(def_pos+1, max{use_pos+1}, max{块末尾 | v ∈ live_out[b]})`。
   向前扩展专门处理「循环体定义、循环头使用」的回边 —— 只用 `[def, last_use]`
   会把循环区间切碎，寄存器被回收后静默错值。
3. **跨 fallback 标记**：区间内部（不含定义点）出现 Fallback 即
   `crosses_fallback`；浮点区间跨 fallback 强制留内存（SysV xmm 全是
   caller-saved，没有 callee-saved xmm 可用）。

## 5. 线性扫描 RA

- **池**：GPR = `target_abi().callee_pool[0..n)`（SysV 6 个：rbx/r12–r15/rbp），
  全部 callee-saved，**跨调用天然安全**，无需调用点保存/恢复；序言按 RA 用到的
  前缀长度 `n_gpr` push，尾声同长 pop。FPR = xmm3–xmm7（xmm0–2 留作原生 scratch）。
- **扫描**：区间按 (start,end) 排序；活跃表记录每个寄存器当前区间的 end，
  `end <= start` 即释放；无空闲寄存器时本区间留内存（v1 只溢出新来者，不驱逐）。
- **跨调用/跨块**：GPR 池是 callee-saved，无需额外处理；FPR 跨 fallback 强制
  留内存。Fallback 前把**该指令的操作数**从寄存器物化回各自 vreg 栈槽，调用后
  把 dst 从栈槽装回寄存器（其余 callee-saved 值原样保留）。
- **spill 槽**：复用 `assign_vreg_slots()` 已算好的 vreg 栈槽（含帧偏移、RcMark
  独占槽等既有规则），不新开栈槽。
- **立即数折叠**：int32 内的 `const.int` 不占寄存器、不发射定义，原生使用点直接用
  `$imm`（`imulq` 立即数经 `%rcx` 中转）；Fallback 使用点在调用旧发射器前物化回栈槽。
## 6. 与 AsmGen 的接线

```
generate_asm(..., bool mir) → AsmGen::set_mir
emit_function:
  if (prepare_mir(f)) {        // 支持子集 && 无 tag/EH/生成器侧信道
      n_saved_regs_ = plan.alloc.n_gpr;   // 序言/尾声沿用旧代码
      跳过 assign_slot_regs / assign_global_vreg_regs / assign_block_temp_regs
  } else { 旧分配器 }
  ...旧序言（帧布局/形参落位/帧记录/GC 根）完全复用...
  if (mir_plan_) emit_mir_body(); else 旧 gen_block 循环
  ...旧尾声/CFI/dbg/scanmask 完全复用...
```

原则：**MIR 只替换函数体内的指令发射**；帧布局、序言/尾声、形参落位、GC 帧
记录、.cfi、调试行、递归守卫全部沿用旧路径，降低 ABI 风险。Fallback 调用旧
`gen_inst`，是语义零重复的迁移接缝。
`PYADAMAS_MIR_DEBUG=1` 打印接受/回退原因与 RA 统计；`PYADAMAS_MIR_SELFTEST=1`
编译前跑 verifier 自检（合法必须通过、三类非法必须被拒）。
## 7. Verifier 不变量（`verify_mir`）

1. 值域：每条指令 dst/a/b 与 `uses` 都在 `vreg_ty` 范围内（-1 表示无）；
2. 单定义：每个 MIR 值至多一条定义，每个被 use 的值恰好一条定义；
3. 控制流：Jump.target / Branch.target,target2 是合法块号；
4. 槽位：LoadSlot/StoreSlot 槽号在 `slot_ty` 范围内；
5. Fallback：ir_pos 有对应的原始 IR 指令；
6. RA：池下标在范围内；一个值不能同时在 GPR/XMM；同一物理寄存器上的区间两两
   不重叠；浮点区间 `crosses_fallback` 时不得分配 xmm。

失败 = `build_plan` 返回 false（该函数回退旧路径），绝不静默发射。
## 8. 分阶段迁移与回退点

| 阶段 | 内容 | 退出条件 |
|---|---|---|
| **P-A（本原型）** | MIR 骨架 + 包络区间 + 线性扫描 + verifier + 支持子集接线 | 默认 asm 逐字节；MIR=1 行为正确；子集函数 IR 指令下降 |
| P-A2 | 带洞精确区间（live_interval.h）替代包络 | 区间重叠数下降、指令再降 |
| P-A3 | spill 代价模型（按使用次数/循环深度驱逐） | 溢出数下降、基准不退 |
| P-A4 | Fallback 子集逐类转原生（convert/global/index/容器快路径） | fallback 比例下降 |
| P-B | MIR 上做指令选择/peephole，与 R2 容器内联对接 | 基准收益 |

**回退点**：运行期 `PYADAMAS_MIR` 不设/为 0 → 旧路径（默认）；单函数
`prepare_mir` 失败 → 该函数整段旧路径；阶段实现判负可删对应代码而不动骨架。
## 9. 已知限制与风险（第一版）

1. **未在本机构建验证**（子代理不构建），正确性靠 lead 闸门；
2. Fallback 依赖旧发射器读 vreg 栈槽：寄存器值在 fallback 前已物化，且清空
   `alias_`/`const_val_`/`global_imm_`/`dst_loc_`/`block_stores_` 走保守路径；
   旧代码若有「跳过写 dst 栈槽」的融合路径，仍需实测覆盖；
3. 走 MIR 的函数**跳过通用向量化**（`try_vect_loop` 在旧 `gen_block` 里），
   P-A2 应把「可向量化循环」加入排除条件；
4. 不含 tag 侧信道/handler/EH/生成器（永远回退旧路径）；
5. 不驱逐已分配区间，寄存器压力大的函数可能不如旧「6 槽常驻」；
6. `.p2align` 循环头对齐、块内临时寄存器池、slot 提升在本路径不启用。
## 10. 验收命令

```bash
# 1) 默认路径 asm 逐字节不变
PYADAMAS_MODCACHE_DIR=/tmp/mc-a bash tools/checkall.sh --quick
# 2) verifier 自检（合法通过 + 3 类非法被拒）
PYADAMAS_MIR_SELFTEST=1 build/lead/pyadamas asm bench/compare/fib.py >/dev/null
# 3) MIR 开启：行为正确性
PYADAMAS_MIR=1 build/lead/pyadamas build -O2 -o /tmp/t_nbody bench/compare/nbody.py && /tmp/t_nbody
PYADAMAS_MIR=1 bash tests/run_tests.sh build/lead build/lead/pyadamas
# 4) 指令数对比（Ir 口径）
PYADAMAS_MIR=0 build/lead/pyadamas asm bench/compare/spectral_norm.py | wc -l
PYADAMAS_MIR=1 build/lead/pyadamas asm bench/compare/spectral_norm.py | wc -l
# 5) 回退原因/RA 统计
PYADAMAS_MIR=1 PYADAMAS_MIR_DEBUG=1 build/lead/pyadamas asm tests/run/fib.py >/dev/null
```

MIR 与模块缓存键联动：A/B 时两侧用独立 `PYADAMAS_MODCACHE_DIR`。

## 11. P10 块级混合发射（`PYADAMAS_MIR_BLOCK=1`，默认关）

MIR 默认路径（逐指令 Fallback）在「函数里 fallback 落在循环中或密度>5%」时整函数
回退。P10 把它改成**按块回退**：含任意 Fallback 指令的基本块整块交给旧发射器
（`gen_block`，去掉终止指令后单独发终止指令），其 live-in 值在块入口从 RA 寄存器
物化回 vreg 栈槽、live-out 值在终止指令前装回 RA 寄存器；纯原生块继续走 MIR。
实现见 `src/backend/mir_emit.cpp`（`emit_mir_old_block` / `mir_transfer_live`）。

门槛：保留 P-A2 的向量化保护，且本轮取更保守的口径——**有回边的函数仍整段回退**
（通用/掩码向量化都挂在循环上，逐循环证明「不会被向量化」需要复刻两套 matcher，
漏判就是静默性能回退）。所以混合只用于无回边函数（分支/递归/直线代码）；
nbody/spectral 全部函数仍走旧路径，`MIR=1` 与 `MIR=1+BLOCK=1` 的 asm 都应与默认
逐字节相同。混合块的旧发射不做向量化（`skip_vect_one_block_`），但保留旧路径的
块内融合（含终止指令的 `Cmp; Branch` 对用 `gen_cmp_branch` 单独发，避免分支密集
函数丢融合）。

静态统计（口径：`build/lead/pyadamas ir` dump + 复刻 `ir_to_mir` 的指令分类，
tests/run 693 个 + bench/compare 13 个文件共 4126 个函数；non-dynamic）：P-A2 已接
186 个函数，混合口径新增 **50** 个（全部是 gate-A 的「密度>5%」失败者；均为无回边
函数），覆盖 209 块 / 93 个 MIR 原生块 / 1098 条 IR 指令；bench 里新增 fib.fib_1、
binary_trees.check_4 两个小函数。spectral.eval_a 是单块函数（唯一块含 fallback），
按块回退无法覆盖，仍整段回退——需要指令级 run 回退或把 convert/floordiv 转原生（P-A4）。

已知限制/风险：（1）混合块不走旧路径的槽提升/块内临时寄存器池（MIR 路径本就不
分配它们），旧块密集的函数可能有动态回退；（2）旧块若默认路径本可向量化会被抢掉
——已用「有回边整段回退」规避；（3）`MIR=1` 仍逐字节不变（默认关），`BLOCK=1` 的
suite/difftest/bench 需独立跑（见下）。

```bash
# 默认路径 & MIR=1 回归：应与 P-A2 完全一致
PYADAMAS_MODCACHE_DIR=/tmp/mc-a bash tools/checkall.sh --quick
PYADAMAS_MIR=1 PYADAMAS_MODCACHE_DIR=/tmp/mc-b build/lead/pyadamas asm bench/compare/nbody.py | sha256sum
# 混合模式：suite + difftest + nbody/spectral asm 不变
PYADAMAS_MIR=1 PYADAMAS_MIR_BLOCK=1 bash tests/run_tests.sh build/lead build/lead/pyadamas
PYADAMAS_MIR=1 PYADAMAS_MIR_BLOCK=1 PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh build/lead/pyadamas
PYADAMAS_MIR=1 PYADAMAS_MIR_BLOCK=1 PYADAMAS_MIR_DEBUG=1 build/lead/pyadamas asm tests/run/fib.py >/dev/null 2>/tmp/mir.log
# 统计：grep 'mode=hybrid' / 'skip .*hybrid' / 'mode=mirstrict' 三类函数数
```

新增开关参与模块缓存键（`src/driver/build_cache.cpp`），见 `tools/config_registry.def`。

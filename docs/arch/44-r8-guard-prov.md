# 43 — R8：向量循环入口「守卫 + setup」段的值缓存（nbodyguard）

> 子代理 nbodyguard 的 R8 报告。lead 是唯一构建者：本文的收益是**静态模型**，
> 未经编译/实测（本子代理不构建编译器，只做单 TU `-fsyntax-only`）；括号里的
> 行号口径为 `pyadamas asm -O2 bench/compare/nbody.py` 产物的静态指令数。

## 0. 背景（R7 遗留，见 41-r7-nbody-rest.md §5）

nbody 的 `advance` 内层 j 循环入口守卫 + setup 是一段**每个 i 重发一次**的
直线段：静态约 60 条 × 20 万次进入 ≈ 12M Ir（占 R7 后 63.4M 的 ~19%）。
其中同一个入口可读操作数被反复从栈槽装进 `%rax/%rcx`：

| 值 | 装载次数/入口 | 用点 |
|---|---|---|
| list 对象指针（`32(%rsp)`） | 5 | kind 守卫、2 个仿射守卫、2 个基址 setup |
| inv 来源（`480(%rsp)`，= i*7） | 6 | 非负/上界守卫、3 个不相交守卫端点、基址 setup |

## 1. 改动（`PYADAMAS_VECT_GUARD_PROV`，默认开；`=0` 逐字节回退）

**块内线性可用值表**（`backend/vect_planner.h` 的 `VGuardProv` + `prov_reg`）：

* 段内第一次用到某个**内存操作数**时把它装进段内专用 scratch
  （ABI `scratch[2..3]`：SysV/Win64 都是 `%r10/%r11`），按 `MOperand::text`
  记账；后续使用点直接拿该寄存器当操作数（测试/比较/寻址/基址 setup）。
* 安全性是构造性的，不靠支配树：
  1. 池寄存器不在槽分配池（callee-saved）、不在跨块 vreg 提升池（`%r8/%r9`）、
     不在块内临时池（`%r8/%r9`）、不在基址寄存器池（rax/rcx/rdx/rdi/rsi 之外）；
  2. 该段内所有发射器只写 `%rax/%rcx/%rdx` 与基址寄存器，**没有任何指令写
     `%r10/%r11`**，段内也没有调用（否则 caller-saved 会被破坏）；
  3. 段内无回边，所有分支目标都在首次装载之后；
  4. 段内没有 `StoreSlot`/间接写，被缓存的内存值不会被改写；
  5. 缓存只在守卫 + setup 段内查询；向量体/标量尾/kinit 之后不再查。
* 容量 2；满了以后的新值走原装载序列（`prov_reg` 返回 false）。判据只有
  「操作数是不是内存操作数」+ 容量，**没有基准名/循环形状/字面量特判**。

接缝：`vect_affine_guard / vect_affine_disjoint / vect_affine_base /
vect_affine_inv_eq` 各加一个 `VGuardProv*` 形参（默认 nullptr，其余调用点不变）；
kind 守卫从 `try_loop` 搬到 `VectPlanner::emit_kind_guards` 以让出 loop.cpp 行数，
发射序列不变。

## 2. nbody 静态收益模型（j 入口 20 万次进入）

| 位置 | 省 | 说明 |
|---|---|---|
| kind 守卫后的 4 个 obj 装载 | 4 | 首次装载改落 `%r10` 后，2 个仿射守卫 + 2 个基址 setup 直接用 |
| 非负守卫 testq | 1 | `testq %r11,%r11` 替代 `movq 480(%rsp),%rax; testq` |
| 不相交守卫的纯源端点 | 1 | `off==0` 的端点直接用缓存寄存器比较 |
| 基址 setup 的 obj/inv 装载 | 2 | `movq 16(%r10),reg` + `leaq (reg,%r11,8),reg` |
| 基址 setup（无 inv 组）的 obj 装载 | 1 | `movq 16(%r10),reg` |
| **合计** | **9/入口** | ≈ **1.8M Ir（−2.8%）** |

bb13 更新循环（5 万次进入）：obj 装 3 次 → 1 次，另 `cmpq $33,0(obj)` 用缓存，
约 −3/入口 ≈ 0.15M。**静态模型合计 ≈ −1.95M（nbody 63.4M → ≈61.4M，−3.1%）**。

其余 11 个基准：向量循环入口同样形状（list 对象 + inv 各被多次装载）的只有
spectral_norm 的两个（各 10 次进入）⇒ 影响 ≤ 数百条 Ir，口径 ±0。无向量循环的
用例零命中（缓存不发射任何新指令）。

## 3. 未验证 / 风险

* **未构建、未实测**：build/suite/difftest/bench-12 由 lead 复核。本子代理只做了
  3 个改动 TU 的 `g++ -std=c++23 -fsyntax-only` 通过 + `tools/check_config_registry.py`。
* 寄存器安全性依赖「段内没有指令写 `%r10/%r11`」：已核对守卫/基址/广播/计数器/
  `emit_int_fast_guards` 的发射点（只用 rax/rcx/rdx 与 gpr_pool）。若 lead 后续在
  段内加入使用 `%r10/%r11` 的发射序列，必须让 `make_prov()` 失效。
* `=0` 回退路径：每个使用点都保留原装载序列（缓存关闭时 `prov_load` 等价于
  原来的 `movq`），构造性逐字节回退。
* 这一步只覆盖「重复装载」；R7 §5 提到的 `coef*j` 重算 CSE 与 bb6 的 `i*7+k`
  物化没有做（见 §4）。

## 4. 负结论 / 下一步（bb6 的 i*7+k）

* **R7 §5 的归因需要修正**：`i*7+k` 的 12 条 `bin.add` 在 `-O0` lowering 产物里
  位于内层体块（bb10），`-O2` 的 post-opt IR 里位于外层体块（bb6，preheader）
  ⇒ 是**某项 O2 优化把定义搬到了前置块**（LICM 及其后续块合并），不是 lowering
  直接物化。asm 证据一致：bb6 里 12 × `movq %29_home,%rax; addq $k,%rax;
  movq %rax,slot` = 36 条 + `i*7` 3 条，静态 × 25 万次 = 9.75M。
* 这 12 个值只被**内层循环的标量尾**消费；nbody 的 j trip 是 4/3/2/1，成对路径 +
  hi 尾已经覆盖全部元素，标量尾实际零执行 ⇒ 动态上纯属白算。
* 修法（需要 lead 决策，属 IR/lowering 侧，风险高一档）：在向量化成功时把只被
  「折叠进寻址的下标」使用的 preheader 纯整数计算下沉/复制进标量尾路径。
  `try_vect_loop` 拿到的是已发射完前驱块的后端状态，不能改 IR ⇒ 需要 opt 侧
  pass（或者 lowering 在发现内层循环可向量化前不 hoist 这些下标计算）。
  静态上限 ≈ −9.75M（−15%），但落到实现前先要解决「非向量化循环会被重复计算」
  的判据问题。
* 另一个低风险备选：**块内 home 值复用**（同一块内对跨块 vreg 的 home 装载只装
  一次进 scratch，后续 `leaq` 直用）—— 静态 ≈ −12/bb6 迭代 = −3.0M，但需要改
  指令选择/dst 落位，属下一轮。

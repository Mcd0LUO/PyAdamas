# 102 — R48 tier C 第三个 pass 预研：ILV（version_bounds_affine）判定可行（nqueens −24%~−31%，命中面窄：1/739 + 1/12）

> 状态：**预研结论 + 可复现 harness，未实现 pass**（按 R48 任务允许「只交付预研报告+框架评估」）。
> 基线 master `e3104c36`（R47 已并：canonical 387/387、stage1 6/6、stage2 fixed-point）。
> worktree `/src/luo-proj/.wt/p418-ilv1`，分支 `p418-ilv1`。
> 交付：本文件 + `tools/selfhost_ilv_presstudy.py`（一键复现 §2/§3 全部数字）。
> 未改任何 selfhost/编译器源码 ⇒ 默认路径产物不变，canonical/stage1/fixedpoint/check_size 无需重跑（沿用基线结论）。

## 0. 结论摘要

**判定：可行（进实现轮），不再是 BCE 式判负。** 但必须带三个限定：

1. **ILV 单独在 canonical -O0 IR 上命中 0/387**（与 R47 表的 0/368 一致）——ILV 的判据要求
   off/容器基址「循环外单定义且支配头」，canonical -O0 IR 里这些 `load.slot` 都在循环体内。
   **必须把 LICM 作为前置**：pa `opt_licm` 输出与 C++ LICM 单 pass **逐字节相同**（本轮 398/398 复核），
   LICM 把不变偏移/基址提出后 ILV 才命中。
2. **命中面窄**：LICM→ILV 增量 = canonical 387 **0**、bench 12 **1（nqueens）**、tests/run 739 **1
   （`295_intloop_thread.py`，nqueens 形态回归用例，微秒级无收益）**。实际收益只落在 nqueens。
3. **收益可观**（canonical -O0 简化开关口径，A/B min-of-N，见 §3）：**nqueens(N=12) −24%~−31%**
   （两次独立测量：min 0.2154→0.1589 / 0.2161→0.1492；中位 0.2162→0.1645）；LICM→BCE 链上
   0.2029→0.1490（−26.6%），BCE 不抵消 ILV 收益。单 pass、单基准、~2.5–4h 工时——是当前 tier C
   候选中「收益/工时」最好的一个，也是后续 inline 所需「守卫+克隆+块手术」机器的地基。

| 口径（2026-12-11 本机实跑） | ILV 单独 | LICM | LICM→ILV | LICM→BCE | LICM→ILV→BCE |
|---|---|---|---|---|---|
| canonical 387 changed（IR 逐字节） | **0** | 75 | 75 | 75 | 75 |
| bench 12 changed | **0** | 10 | 10 | 10 | 10 |
| 增量（相对前一列） | — | — | **+1（nqueens）** | +1（fannkuch，已知 BCE） | — |
| tests/run 739 changed | 0 | 332 | 332 | — | — |
| tests/run 739 l→li 增量 | — | — | **+1（295_intloop_thread）** | — | — |

## 1. 为什么不能沿用 R47「ILV 0/368」判负

R47 的 0/368 是 **ILV 单独**作用于 canonical -O0 IR 的结果（`version_bounds_affine` 的 R2b 扩展路径
默认关，旧路径要求：循环体含 shape_inert 直接调用、**所有检查型存储都是候选**、运行时 bound 时候选数
≥3，且 affine 的 off 必须循环外单定义支配头）。canonical -O0 IR 里 nqueens 的 `row/n/cols/d1/d2`
读都在循环体内 ⇒ off 不合法、3 条检查型 store 全非候选 ⇒ 整循环拒绝。C++ 侧 `opt_stats` 的
nqueens 命中发生在 **LICM/槽转发/旋转之后**的循环形态上；本轮用受控链 oracle 证明：不是 ILV 不可移植，
而是**单独跑没有前置**。把 LICM 放进链后，nqueens 的循环变为：
`idx = ±IV + (preheader 里的 row/n 不变 vreg)`，3 load + 3 store 全部成为候选。

## 2. 方法：受控 pass 链单 pass oracle（可复现）

`tools/selfhost_ilv_presstudy.py`（本轮新增，316 行）：
- 临时 `git worktree`（`--detach HEAD`）+ 内联补丁，验证后自动删除、**不提交 C++ 改动**：
  `opt.cpp` 在 `optimize_ir` 开头按 `PYADAMAS_ILV_ORACLE=<mode>` 只跑选中链并提前 return
  （`l`=licm、`i`=version_bounds_affine、`b`=loop_bound_bce+dual_iv_bce）；`lower.cpp` 让 -O0
  也进 `optimize_ir`。锚点替换 + 唯一性断言，源码漂移会显式 FAIL。
- 输入 IR = 本补丁的 -O0 IR == pa canonical IR（R47 已证逐字节相同）⇒ oracle 输出即 pa 端
  `--opt` 链的逐字节参照。链 `li` = LICM→ILV 与 C++ 固定顺序一致（LICM 在前、ILV 早于 loop_bound_bce）。
- **前置链自检**：pa 纯 Python `opt_licm_text(-O0 IR)` == oracle `l` 输出 **398/398 逐字节**
  （387 canonical + 12 bench − 1 skip；skip = `binary_trees.py`，见 §5 既有缺口）。
  ⇒ `li` 可直接作为实现轮 pa「LICM→ILV」的 oracle。
- 命令：`python3 tools/selfhost_ilv_presstudy.py --build-oracle [--corpus]`（构建 ~1–2min + 扫描几十秒）。

## 3. 命中形态与收益（nqueens / 295_intloop_thread）

- 命中循环：`place_1` 的 `for c in range(n)`（9 块、含自递归形状不变直接调用；只 index.set
  类型化 `list[int]`，不改 len ⇒ shape_inert）。LICM 后 6 个候选（cols/d1/d2 的 3 读 + 3 写，
  `idx = ±c + off`）全部翻 unchecked。
- 变换规模（单函数）：IR 294 → 463 行（+57%）、asm 1703 → 2216 行（+30%）、块 28 → 57
  （1 个 `ilv.guard` 计算块 + **19 个 `ilv.chk` 检查块** + 9 个克隆块）；二进制 +40B。
  守卫每进循环一次 ~27+2×19 条指令，n=12 轮摊销；每轮省 6 条检查型访问（每条原为
  len 载入 + 无符号比较 + 条件跳 + 数据指针 + call/ret 级开销）。
- A/B（canonical 简化开关、min-of-N、stdout+rc 先验一致）：

| 用例 | 链 | min-of-9（秒） | med | min-of-7（秒） | med |
|---|---|---|---|---|---|
| nqueens N=12 | l → li | 0.2154 → **0.1589（−26.2%）** | 0.2162→0.1645（−23.9%） | 0.2161 → **0.1492（−31.0%）** | 0.2173→0.1615（−25.7%） |
| nqueens N=12 | lb → lib | 0.2029 → **0.1490（−26.6%）** | 0.2182→0.1633（−25.2%） | — | — |
| 295_intloop_thread | l → li | 0.0028 → 0.0021（微秒级，噪声） | 0.0030→0.0027 | — | — |

## 4. 框架评估：可复用面 vs 新增面（工时依据）

**可复用（现成且逐字节等价已验）**
- LICM 段：`licm_cfg/licm_dom/licm_find_loops/licm_vreg_tys/licm_terminator`、preheader 插入 +
  目标重定向（`licm_hoist_loop/licm_retarget`）≈ 200 行；
- BCE 段：`bce_shape_inert`（== C++ `shape_inert_functions`）、`bce_loop_op_safe`（== C++
  `il_loop_op_safe`）、`bce_ty_*` ≈ 120 行；
- ir_model：IRInst/IRBlock/IRFunc、`ir_inst_set/ir_vregs_in/ir_func_vreg_count`、块名/类型注解/
  无行号新指令（`; int` 不带 `@N`）都已具备；新 op 面已收：`index.get.unchecked`/
  `index.set.unchecked`（R47）、`len/field.get/cmp.ge/cmp.le`（IR_ALL_OPS 已有）。

**需新增（按 C++ `intloop_bce_ilv.cpp` 旧守卫路径逐条移植）**
- 头块形状/IV/副本槽链/bound 分类/仿射分析/候选+门槛（所有检查型 store 必须候选、≥3 候选、
  shape_inert 调用）：~250 行；
- 守卫发射（默认 V2：len/kind0 检查、零偏移便宜化、回绕检查；检查块链）：~120 行；
- 克隆与块手术（**vmap 新 vreg 分配顺序必须完全复制 C++**：vmap 先于守卫常量；args 重映射、
  块号 bump、目标平移、前驱改指、插入位置）：~120 行；
- 注册/门控/统计/manifest/固定点指纹/白名单：~60 行 + 5 处既有文件小改。

⇒ `selfhost/opt_ilv.py` 估 **700–900 行**（≤1200 硬限），实现+逐字节对拍+全口径验证 **2.5–4h**
（R46 LICM 3.5–4h/736 行含框架；本轮框架、shape_inert/op_safe 已就绪，但守卫/克隆是新增机器）。

**建议门控语义**：`--opt=ilv` = **LICM→ILV**（把前置写进契约，正好可与 oracle `li` 逐字节对拍；
单 pass ILV 永远 0 命中，不单独暴露）；`--opt=all` = fold → licm → **ilv** → bce（与 C++ 固定顺序一致）。

**oracle 的 fold 缺口（实现轮必须绕开）**：C++ `fold_all`（本轮临时抽出单 pass）与 pa
`opt_fold` 在 **240/389 例逐字节相同、149 例不同**（差异 = pa 沿用 R44/R45 的宽松 nv 口径：只数 uses
不数 def，高位死指令不 DCE，例如 `ann_alias_dict.py` 的 `%7 = const.int 0`；这是已记录的有意保守，不是 bug）。
因此 **不能**拿 [fold→licm→ilv] 全链做 C++ oracle；验证分工 = `--opt=ilv` 用 [licm→ilv] oracle 逐字节、
fold 用 R44/R45 既有口径、`--opt=all` 用 plain-Python 双实现 + A/B（R47 已固化的组合）。

## 5. 风险 / 未验证 / 顺带发现

- **逐字节风险集中在新 vreg 分配顺序与检查去重键**：guard 的 vreg 号依赖 vmap 分配（clone 先、
  守卫常量后）、候选去重键含 off/off2 vreg 号；实现轮第一道闸门 = `--opt=ilv` vs oracle `li`
  在 387 canonical + nqueens + 295 上逐字节。
- `Block::cold`、`vreg_nonneg` 不在 IR 文本：IR 逐字节对拍不受影响；canonical 口径
  `PYADAMAS_NO_RA=1` 下 cold 只影响 regalloc 权重 ⇒ pa `--opt` 的 asm 不与 stage0 优化 asm 对拍
  （tier C 口径本就只对 IR + A/B 运行），但实现轮应记录 pa asm 与 oracle 运行等价。
- **顺带发现（既有缺口，非本轮引入）**：`binary_trees.py` 的 -O0 canonical IR 含 `mov`（devirt 路径），
  `IR_ALL_OPS` 未登记 `mov` ⇒ pa `--opt=*` 在该 bench 用例 fail-closed；不影响 canonical 387
  （无 mov），但实现轮若要对 bench 全面 A/B 需先补 `mov` 的 parse/emit（优先级低）。
- 收益外推限制：A/B 在 **canonical -O0 简化开关**口径（tier C/selfhost canonical 链）测得，
  不代表生产 `-O2` 路径；nqueens 单点收益不能外推到 benchmark 总和。
- 若实现轮逐字节成本超预算：**备选先做 slot forwarding**（C++ `forward_slot_loads` 的 pa 移植）——
  LICM 后已有 75/387 形态变化、转发面更宽、无克隆/守卫机器，估 1.5–2h；inline 仍是最大性能杠杆
  （R47），ILV 的守卫+克隆+块手术是它的前置机器，二者有协同。

## 6. 验收口径（本轮分支）

本分支只新增 `docs/arch/102-r48-ilv-presearch.md` + `tools/selfhost_ilv_presstudy.py`（+ docs/index 一行），
**未改 selfhost/编译器/runtime 源码**：默认路径零调用/产物不变（无需重跑 canonical 387）；
L5 拼接源未动 ⇒ stage1 6/6 与 stage2 fixed-point 沿用基线 `e3104c36` 结论（本分支复核见下）；
selfhost 文件规模未变 ⇒ check_size 不受影响。

本分支实跑闸门（2026-12-11，`PYADAMAS_BIN=主仓 build/lead` + `CHECKALL_SKIP_BUILD=1`）：
- `checkall.sh --merge --base e3104c36`：**T0 全 PASS**（suite 242/0、quick difftest 173/0、check_size、
binary_size、win64_target、mn_skeleton；avx512_vect SKIP=perf 不可用；TOTAL 1:14）。
- `checkall.sh --fixedpoint`（冷跑 165s）：**PASS — P1==P2=1（2,297,302 行逐字节）、stage2==stage3=1、
行为等价 16/16**。
- `tools/selfhost_ilv_presstudy.py --build-oracle` 本分支 HEAD 实测：临时 worktree 自动建/删、
扫描 + 前置链 398/398 + nqueens A/B（min 0.2021→0.1486，−26.5%；med 0.2161→0.1632，−24.5%）均通过。

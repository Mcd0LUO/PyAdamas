# 142 — R62 P0：M2 99.3% → 100%（borrow_opt 移植 + inline handler 门禁）（2026-12-12）

> 轨：`r62-m2-borrow`（worktree `/src/luo-proj/.wt/r62-m2-borrow`，基线 master `fb3a9daf`）。
> 目标：M2（pa `--opt=pipe` IR == stage0 `ir -O2` 逐字节）剩余 4 例清零。

## 0. 结论（实测）

| 项 | R61 末（fb3a9daf） | **R62 本轨末** |
|---|---|---|
| **M2**（pa `--opt=pipe` == stage0 `ir -O2` 逐字节） | 568/572（99.3%） | **572/572（100.0%）** |
| M2 归因（[8]）：L-rc-elide | 4 例 | **0 例**（EQUAL 572） |
| pipe fail-closed | 0 | **0** |
| `--opt-level=2 --opt-strict` | rc=0 | **rc=0** |
| canonical（IR+asm 逐字节） | 572/572 | **572/572**（674,736 行 asm） |
| corpus（tests/run 748 文件） | accepted 315 / IR 279 / asm 275 | **315 / 279 / 275（不变）** |
| stage2 fixed-point | PASS | **PASS**（P1==P2 4,921,827 行逐字节、stage2==stage3、行为等价 16/16） |
| `checkall --merge` | PASS | **全绿**（T0 + T4-AST/CHECK/CANON/E2E/IO + T4-FIXPOINT） |

4 例 = 3 例 borrow_opt rc-elide（`builtin_for_zip` / `for_list_str_build` /
`for_list_str_sum`）+ 1 例 `exc_scope_matrix`（inline pass 层既有差，**不是** borrow）。

## 1. 归因方法（先钉死「只差什么」）

master 上 4 例的 [8] 归因都是 `L-rc-elide`，但 `exc_scope_matrix` 的差其实是 inline：
stage0 对 `with_raise`/`with_suppress` 只发 `call.direct`（不内联），pa 把 `f7`
（`with_suppress`）整段内联进 `__pa_main`（slots 多出 `s7=Ctx s8=int`、vreg 号多 30 余）。

关键取证（**单 pass oracle 手法**）：C++ stage0 支持 `PYADAMAS_BORROW_OPT=0` 关掉
borrow 遍。对 4 例实测：

```
PYADAMAS_BORROW_OPT=0 build/r62/pyadamas ir -O2 tests/selfhost/asm_cases/<case>.py
  == pa --opt=pipe 的 .ir          # 4 例全部逐字节相同（含 exc_scope_matrix）
```

=> ① borrow-on 与 borrow-off 的差 = 本遍必须在 pa 侧复刻的全部改动；② 其余 lower
refinements 与 30 个 pass 在 pa 侧已对齐（否则 borrow-off 也对不上）。

## 2. borrow_opt 移植（新增 `selfhost/lower_borrow.py`，852 行）

逐条对齐 `src/lower/borrow.cpp`（1127 行）+ `borrow_classify.cpp`（295 行）：

- **判定**：候选槽 s 是已知堆类型（非 unknown/非形参/不取址/非 slot_unknown）；
  每条 `store.slot s` 必须精确匹配 retain 形状
  `[rc_inc(v); old=load.slot s; store.slot s,v; rc_dec(old)]`（`v` 经 Mov 溯源到
  `index.get(.unchecked)`，容器溯源到同一个根），或匹配出口清零形状
  `[load.slot s; rc_dec; (const 0)*; store.slot s,0]`；出口 release 形状逐条匹配；
  候选值的全部消费点过 `use_ok` 白名单（纯运算/len/index 容器/分支/return/存别处/
  Pure·Sync rt/容器字面量）；出现 RcDec/RcTemp*/SlotAddr/未知消费 → 整槽跳过。
- **根**：本移植只开 **PARAM 根**（形参容器槽、函数体内从不写、不取址；实参由调用方
  持有引用贯穿调用）。FRESHLOCAL/PRIVATE_GLOBAL/GLOBAL 根未移植（需要支配集/SCC/
  入口私有全局分析）→ 候选直接跳过（fail-closed）。
- **函数级 gate**：生成器/协程、空块、has_handlers 整函数跳过；`call.rt` 只保留
  `borrow_classify.cpp` 的 **Pure ∪ Sync 名单（463 项，由 C++ case 名 → `rtfn_names.h`
  IR 文本名机械生成）**，名单外（Dispatch/ListMut/Susp/Bad）整函数跳过；
  `index.set`/`field.set`/`gen.*`/extern/ptr 整函数跳过（C++ 对前几类还有候选级证明，
  本移植按整函数拒绝处理 —— 比 C++ 更保守，不会多删引用）。
- **改写**：删 store 形状的 `i-2/i-1/i+1` 三条与出口 `[load; dec]` 两条（保留清零
  store），块号/位置降序应用；槽标 `slot_owned=false`（IR dump 不可见）。
- **内联收益传播**：`opt_inline.py` 的 owned 判据从 IR 形状反推（`load.slot` 的 dst 被
  `rc_dec` 消费），删掉出口 load/dec 后借槽自然不再是 owned → 内联入口不再为它发
  清零 store（正是 `for_list_str_sum` 里多出来的 `const.int 0; store.slot`）。
- **接线**：`lower_mod2.lower_module_ir` 的 `lower_opt_level()>=2` 后置精化段、
  `str_iadd_refine_fn` 之后（与 stage0 `finalize_borrow_slots` 同位置）；canonical(-O0)
  路径零调用 ⇒ 产物逐字节不变。

## 3. exc_scope_matrix：inline can_inline 补 has_handlers 门禁

C++ `can_inline = simple_closure && !has_handlers && 无装饰器 && 无 varargs/kwargs`
（src/lower/lower.cpp:715）；pa `inl_can_inline` 只查了 eh.* op / 合成包装 / gen.* /
闭包形态，**漏了 setjmp 系 handler**：`try`/`with` 走 `pa_handler_push` + `setjmp` 的
函数（`has_handlers=1`）在 C++ 不内联，pa 却内联。修法：

```python
# selfhost/opt_inline.py  inl_can_inline()
if ir_func_has_handlers(f) == 1:   # lower 交接的真实 has_handlers（-1 时退文本启发式）
    return 0
```

该门禁对 `with_raise`/`with_suppress` 生效后 `exc_scope_matrix` 逐字节 EQUAL；
管线其余 571 例无变化（见 §0 M2 全量）。

## 4. 全量验证命令与结果

```bash
# M2 全量（572 例）：pa --opt=pipe vs stage0 ir -O2
python3 tools/selfhost_optpipe_check.py --stage0 $PWD/build/r62/pyadamas \
    --no-run --jobs 8 --m2-attr
#   [2] 零回归 IR 572/572、asm 572/572；[3] fail-closed 0；[7] M2 572/572（100.0%）；
#   [8] EQUAL 572。注：[3] 的 3 个结构告警（str_cmp_all_ops + 2 个 async func-check）
#   与本轨基线逐字相同（无 oracle 时的既有口径差，非回归）。

bash tools/selfhost_asm_diff.sh build/r62/pyadamas --canonical
#   pass=572 fail=0 ir_ok=572 runtime_ok=572 total_asm_lines=674736
bash tools/selfhost_asm_diff.sh build/r62/pyadamas --corpus tests/run
#   files=748 accepted=315 ir_identical=279 asm_identical=275 rejected=431
bash tools/bootstrap_fixedpoint2.sh --stage0 $PWD/build/r62/pyadamas --fixedpoint
#   P1==P2 4,921,827 行逐字节；stage2==stage3；行为等价 16/16 -> RESULT: OK
PYADAMAS_BIN=$PWD/build/r62/pyadamas bash tools/checkall.sh --merge --no-build
#   全绿（suite 242 / difftest 173 / ast 743 / check 881 / canon 572 / e2e 36+26 neg
#   / io 10+10+10+3+10 / fixedpoint PASS）
bash tools/selfhost_split_check.py --quiet   # OK（lower 组新增段 + 指纹已登记）
```

附加自查（非闸门判据）：stage1（stage0 -O2 编 L5 拼合件）以 `--opt-level=2` 自应用
→ rc=0 passes=30（asm 4,460,331 行 / 91,480,276B）；as+cc 得 stage2b，对
`rec_fact`/`for_list_str_sum`/`builtin_for_zip` 三例的 canonical 产物行为（stdout+rc）
与 stage1 产物相同 ⇒ borrow 未破坏「pa -O2 管线自举出可用编译器」的语义链
（M3 full -O2 链的 A1==A2 / P2b==P3b 跨实现判据仍归 R62 T5）。

## 5. 负结论 / 边界（明确未达成项）

1. **borrow 只移植了 PARAM 根**。FRESHLOCAL/PRIVATE_GLOBAL/GLOBAL 根、ListMut 接收者
   证明、Dispatch 根受限证明、入口私有全局候选均未移植（全部 fail-closed 跳过）。
   证据：572 例 M2 语料里 C++ borrow 只在 3 例生效且全是 PARAM 根；其余形状若要开，
   需按 borrow.cpp 的 dominance/SCC/私有全局三块补齐（约 300–400 行 + 各自 oracle）。
2. **-O2 管线的产物面（M4）**：本轨只承诺 IR 逐字节；pa `-O2` asm 与 stage0 `-O2` asm
   的对拍不受本轨影响（R61 M4 33.6% 基线不变），但 borrow 删除的 RC 序列会让 M4 的
   受控口径继续按 IR 口径受益，待 M4 轨重测。
3. **M2@L5（编译器源作语料，R61 33.2%）未重测**；borrow 会改变 pa `-O2` 管线输出，
   若 R62 继续推进 M3 full -O2 链，需在 T5 里重跑 `A1==A2 / P2b==P3b` 判据（本轨已
   用 canonical fixed-point 验证自举源可被自身编译且 P1==P2）。
4. **has_handlers 整函数跳过**比 C++ 更保守（C++ 对含 handler 的函数仍做候选级借用）；
   当前语料 0 例因此丢 borrow（3 例目标函数均无 handler）。
5. 未移植 `list_suffix_refine` / `str_join_own_refine`（R61 负结论不变：572 语料 0 命中）。

## 6. 改动文件

| 文件 | 改动 |
|---|---|
| `selfhost/lower_borrow.py` | **新增**（borrow 遍移植 + Pure/Sync rt 名单 + FAIL-closed 边界） |
| `selfhost/lower_mod2.py` | -O2 后置精化段追加 `borrow_readonly_slots_fn` 调用（+12 行） |
| `selfhost/opt_inline.py` | `inl_can_inline` 补 `ir_func_has_handlers` 门禁（+2 行） |
| `tools/selfhost_manifest.py` | lower 组追加 `lower_borrow.py`（拼接顺序唯一来源） |
| `tools/selfhost_split_check.py` | lower 组拆分段列表 + 后置改动指纹（`be1bd99bee6fcc67`） |
| `docs/arch/142-r62-m2-borrow.md` | 本文档 |

## 7. 复现（worktree）

```bash
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r62-m2-borrow -b r62-m2-borrow fb3a9daf
cd /src/luo-proj/.wt/r62-m2-borrow
cmake -S . -B build/r62 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r62 -j8
# 之后按 §4 的命令逐项跑（M2 harness 会自行构建 pa_compiler）
```

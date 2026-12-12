# 159 — R69 M4 子轨：向量化族预算评估 + 归约模板 A 最小子集落地（M4 98.4%→99.0%）

> 基线 master `4b21ec88`（R68 末：M4 563/572、M2 100%、canonical 572/572）。worktree 分支 `r69-vec`。
> 口径：`python3 tools/selfhost_o2_asm_match.py --stage0 build/r69v/pyadamas`（contract env +
> `PYADAMAS_STDLIB`；pa = `selfhost_manifest.py --emit compiler` 经 stage0 `build -O1`，572 例
> `tests/selfhost/asm_cases`；pa `<src> <out.s> --mode=canonical --opt-level=2` vs stage0 `asm -O2`
> stdout 逐字节）。-O0 零回归 = `tools/selfhost_asm_diff.sh build/r69v/pyadamas --canonical`。
> 所有数字为本机实跑。

## 0. 结论

| 指标 | R68 末（基线 `4b21ec88` 实测） | 本轨 tip |
|---|---|---|
| **M4**（pa -O2 asm == stage0 -O2 asm） | 563/572（98.4%，失配 9） | **566/572（99.0%，失配 6，+3）** |
| 其中向量化族失配 | 8 | **5** |
| canonical -O0（IR+asm 逐字节 + 运行等价） | 572/572，674,961 行 | **572/572，674,961 行（零回归）** |
| `selfhost_split_check.py` | OK | **OK**（asm 组 18 片，后置改动 sha `eb1a15957fea6171`） |
| `tests/check_size.sh` | 通过 | **通过**（`asm_o2_vec.py` 325 行；`asm_func.py` 1199 行） |

- **预算评估结论**：整族移植（`src/backend/vect*.cpp` 7,255 行/24 文件）不可能在 60–75 min 轨内落地；
  连「无内存访问的 int 归约」最小子集也需要 planner 判据/计划面约 2,300 行 C++（≈2,300–2,500 行
  Python，按 layout 881→969、pin 299→292 的 1.0–1.1× 移植比校准）——超出单轨时间盒。
- 但**发射侧**存在一个可以单点复刻的模板：8 例失配的向量块里，`global_stmt` / `while_nested` /
  `for_list_nested` 三例共 8 个块（1+5+2）逐行同构，是同一个 88/87 行模板 A（int 归约
  `acc += invariant`，无内存访问，SSE2 2-lane + AVX2 4-lane + AVX-512 8-lane 三段），差异只有
  j/acc 寄存器、n 操作数形态、不变量来源（imm/slot-load）与 9 个 fresh label 基号。
  本轨按「严格 IR 结构子集判据 + 逐字节模板发射」落地 **`selfhost/asm_o2_vec.py`（325 行）**，
  **M4 563→566（+3，零新增失配）**。
- 剩余 6 例：5 例向量化族（剩余模板 B–F，见 §5）+ `calls_div_args`（nn 元数据，R68 已归因）。
  **全族移植的上界 = 570/572（99.65%）**：`for_zip` 除 VECT 外还叠一个 -O2 RA caller-saved 差，
  `calls_div_args` 是另一族 → M4 100% 需要 3 个独立族。

## 1. 预算评估（先做的实验与判断）

### 1.1 归因实验：VECT 是不是唯一差距

| 实验 | 结果 | 结论 |
|---|---|---|
| stage0 关 `PYADAMAS_VECT=0` 后，产物与 pa 现状逐字节相同的例数 | **570/572** | 7/8 向量化例的**唯一**首差族就是 VECT |
| 例外 2 例 | `calls_div_args`（nn 元数据，非向量化）、`for_zip`（VECT + RA caller-saved） | 见 §1.3 |
| stage0 默认 vs `VECT=0` 产物不同的例数 | **8**（恰为 8 例失配） | 全语料向量化命中面只有这 8 例 |

### 1.2 逐例形态（8 例，56 个由 stage0 发射的向量块全部逐字节抽出统计）

| 用例 | 命中函数（块数） | 需发射行数 | 子路径 | 主体形态 / 首差判据 |
|---|---|---|---|---|
| `global_stmt` | `reset_then_sum_1`(1) | 88 | SSE2+AVX2+AVX512 | int 归约 `acc += 1`（无内存访问）= **模板 A** |
| `while_nested` | `__pa_main`(4，`count_pairs(4)` 内联后外层常量循环展开 4 份)+`count_pairs_1`(1) | 440 | 同上 | **模板 A ×5**（4 份 `cmpq $4`，1 份 reg n） |
| `for_list_nested` | `__pa_main`(1)+`grid_sum_1`(1) | 174 | 同上 | **模板 A**（不变量来自外层元素栈槽 `movq 152(%rsp),%xmm0`） |
| `list_nested_len` | `__pa_main`(1) | 110 | SSE2+AVX2+AVX512 | 原地 map `l[j]=l[j]*2` + kind/len/affine 守卫（18 条守卫跳转）= 模板 B |
| `for_range_expr` | `run_1`(1，仅 `s += j//2` 那个循环) | 64 | SSE2+AVX2 | jvec 物化 + pow2 除法移位合成（`s += i%3` 那个循环 stage0 本身不向量化）= 模板 C |
| `for_enumerate` | `__pa_main`(1)+`count_sum_1`(1) | 172 | SSE2+AVX2 | enumerate 序列 kind/len 守卫 + jvec + int mul（pmuludq 重建）= 模板 D |
| `augassign_subscript_nested` | `main_1`(1) | 55 | SSE2-only | 2 基址跨步 scatter `r[i+j] += al[i]*bl[j]`，12 条守卫跳转 = 模板 E |
| `for_zip` | `__pa_main`(1)+`dot_1`(1) | 383 | SSE2+AVX2+AVX512 | 两 list dot + 判等别名守卫（21 条守卫跳转）= 模板 F；另叠 RA 差（§1.3） |

合计：8 例需要逐字节复刻的向量块共 **1,486 行**（含标签/注释），其中模板 A 占 702 行（8/8 块中的 8 块）。

### 1.3 `for_zip` 的 VECT 之外差异（为什么全族移植也不够）

stage0 关 VECT 后与 pa 仍差两处（-O2 RA caller-saved 变量池族，R61 §4.5 未做清单同源）：

```
-	movq %rax, %r9          # stage0：装载值留在 caller-saved 池 %r9
+	movq %rax, 200(%rsp)    # pa：直接落栈
-	cmpq %r14, %r9
+	cmpq %r14, 200(%rsp)
```

即 `for_zip` 需要 VECT + RA 两族同时到位才会翻绿。

### 1.4 可行性判断（为什么先判「整族不可行」，再判「模板 A 可行」）

- 整族面：`src/backend/vect*.cpp + src/opt/vect*` 共 7,255 行 / 24 文件（planner 判据、alias/affine、
  intfast、slp、stride、masked、SSE2 body、AVX2、AVX512 发射器），且必须与 stage0 的**拒收条件**
  逐条 parity（全语料只有 8 例命中，误命中=新增失配）→ 3–4 轨。
- 最小子集（仅无内存访问 int 归约）仍要移植：循环形状门（`vect_gates.cpp` 210 行）、槽/归约/临时槽
  分析（`vect_planner_loop.cpp` 178–315）、classify/角色（`vect_planner_pred.cpp` ~200 行）、寄存器
  计划与临时分配（700–910 + `vect_jvec.cpp` 90 行）、SSE2 body 发射（`vect_planner_body.cpp` 93–427）、
  AVX2/AVX512 归约发射（~350+220 行）≈ **2,300 行 C++** → 6–10h（一完整轨）。
- **但模板 A 的发射是单形状**：8 个块逐行同构（§2.1 证据），因此可以只实现「严格子集判据 + 该模板
  的逐字节发射」而跳过整个 planner——本轨按此路线落地（325 行 Python，~40 min 内收敛）。

## 2. 模板 A 的字节级同构（可行性证据）

### 2.1 三个用例 8 个块只差参数

`global_stmt` / `while_nested` / `for_list_nested` 的 8 个块 diff 后差异仅：

| 变化点 | 观测值 |
|---|---|
| j 寄存器 | `%rbx` / `%r12` / `%r13` |
| acc 寄存器 | `%r12` / `%r13` |
| n 操作数 | reg `%r14`/`%rbp`、imm `$4`/`$3`、mem `120(%rsp)` |
| 不变量来源 | const：`movq $1, %rax; movq %rax, %xmm0`（3 行）；稳定槽装载：`movq 160(%rsp), %xmm0`（1 行） |
| 9 个 fresh label 基号 | 连续 9 个（分配序 tail/vec/4e/8/exit512/exit/4/4u/fold） |
| 退出跳转目标 | 体块 `jump` 目标的块标签（`.LfN_b<cond>`） |

### 2.2 发射形态（模板 A = 88 行，缺省 -O2 门控）

1. 入口守卫：`leaq 1(j),%rax / cmpq n,%rax / jge tail / testq j,j / js tail`；
2. setup：不变量广播（imm 两条 + `movlhps` 或槽装载一条 + `movlhps`）+ `movq <acc>,%xmm7`；
3. AVX-512 8-lane：`pa_cpu_avx512` 派发 → `j+7<n` 守卫 → `vpaddq` 8-lane 循环 → 3 级水平折叠 →
   `vzeroupper` → `jmp exit512`；
4. AVX2 4-lane：`pa_cpu_avx2` 派发 → `j+3<n` 守卫 → unroll4（3 个附加累加器 `ymm2-4`，主循环 + 单 4-lane
   循环 + fold）→ `vzeroupper` → `jmp exit`；
5. SSE2 2-lane 循环 + 公共出口：`movhlps/paddq/movq` 水平求和写回 acc home → `jmp .LfN_b<cond>`；
6. `.Lvecttail_<n>:` 标签后**照常发射原标量体**（尾部剩余元素由标量循环处理——j 已被向量循环推进，
   经 cond 回体块时入口守卫失败即走标量）。

## 3. 实现（本轨交付）

### 3.1 新增段 `selfhost/asm_o2_vec.py`（325 行，≤1200）

`o2_vec_try(st, m, f, b, bi) -> int`：块首尝试；命中发向量前奏 + 尾部标签后返回 1（其后照常发标量体），
否则**一个字节不发**返回 0。判据是 stage0 `vect.cpp -> try_loop` 接受条件的**严格子集**（任何未建模的
条件都保守拒收）：

- 函数级：仅 `ASM_OPT2==1`（--opt-level=2；-O0/-O1 零调用）、非生成器（含 wrapper）、module tags 关、
  非 handler 函数、函数内无零开销 EH 标记；
- 体块恰 7 条：`load.slot(acc) / bin.add(acc, expr) / store.slot(acc) / load.slot(j) / bin.add(j, 1) /
  store.slot(j) / jump(cond)`；cond 块恰 3 条：`load.slot(j) / cmp.lt(j, n) / branch(body, end)`；
- `acc`/`j` 槽类型 int、互异、不取地址；j home 必须是寄存器（stage0 `j_stack=false` 形态）；
- `expr`：唯一 `const.int` 定义（imm32 内）或唯一 `load.slot` 定义（该槽在 cond/body 内无 store、不取地址）；
- `step`：唯一 `const.int 1` 定义；`n`：唯一定义、定义块在循环外、若为槽装载则循环内无写；
- `n` 来源寄存器不得落在循环 scratch 池（stage0 `simd_scratch_safe`：%rax/%rcx/%rdx/%rsi/%rdi、xmm0-7）。

### 3.2 发射

逐字节复刻 §2.2 模板；9 个 `fresh_label` 按 stage0 分配序 tail/vec/4e/8/exit512/exit/4/4u/fold，
保证与 stage0 的编号一致（pa 的 label 计数器在块首与 stage0 同源）。

### 3.3 接线（最小面）

- `selfhost/asm_func.py`：`emit_block` 块首 1 行分派（`if ASM_OPT2[0] == 1: o2_vec_try(...)`）；
  块内首个 `set_loc` 因此落在 `.Lvecttail_<n>:` 之后（与 stage0 `.LdbgN`/`.loc` 位置一致）。
- `tools/selfhost_manifest.py`：asm 组插 `asm_o2_vec.py`（`asm_o2_append.py` 之后、`asm_emit_alu.py` 之前）。
- `tools/selfhost_split_check.py`：asm 拆分列表同步 + 后置改动说明；重建 sha **`eb1a15957fea6171`**（18 片）。
- `asm_func.py` 行数 1199（≤1200）、`asm_o2_vec.py` 325（≤1200）。

## 4. 实测数字

| 项 | 数值 |
|---|---|
| M4（pa -O2 asm == stage0 -O2 asm） | **566/572（99.0%）**，失配 6 = `augassign_subscript_nested` / `for_enumerate` / `for_range_expr` / `for_zip` / `list_nested_len`（5 例向量化）+ `calls_div_args` |
| 相对基线翻绿/回退 | **+3 翻绿 / 0 回退**（`global_stmt` / `while_nested` / `for_list_nested`） |
| -O0 canonical（IR+asm 逐字节 + 运行等价） | pass=572 fail=0 skip=0 ir_ok=572 runtime_ok=572 **total_asm_lines=674,961**（与基线同值） |
| pa -O2 产物 GNU as --64 可汇编 | 572/572（含新发射的向量块） |
| `selfhost_split_check.py` | OK（6 组 EQUAL；asm 组 18 片、`asm_func.py` 1199 行） |
| `tests/check_size.sh` | 通过 |
| 自举 stage2 fixed-point | **PASS（3:55）**：P1==P2（**5,400,712 行逐字节**）、stage2==stage3、行为等价 16/16（本轨改动是 L5 输入，闸门实跑覆盖；pa 自身类型检查通过） |

归因验证：新增的 3 例正是实验 §1.1 预测的「模板 A 独占」集合；其余 5 例的失配内容不变（仍是整段
向量块缺失 + 后续差异），未出现新的首差族。

## 5. 剩余 5 例的预算（R70）

| 用例 | 需要的 stage0 能力（本轨未做） | Python 估行/估时 | 风险 |
|---|---|---|---|
| `list_nested_len` | 原地 map：list 下标 load/store 的 2/4/8-lane 发射 + kind 守卫（`cmpq $0,24(%obj)`）+ len 守卫 + affine 边界守卫 | ~400–600 / 3–5h | 中：守卫序列多处 operand 形态 |
| `for_range_expr` | jvec 物化（`leaq/incq/vpinsrq`）+ pow2 除法的保序移位合成（`psrad/pshufd/psllq/psrlq/por`） | ~250–400 / 2–3h | 中：jvec 生命周期/scratch 分配 |
| `for_enumerate` | 迭代序列 kind/len 守卫 + jvec + int mul（`pmuludq` 奇偶 lane 重建） | ~500–700 / 4–6h | 中高：依赖 for_range_expr 的 jvec/intfast |
| `augassign_subscript_nested` | 2 基址跨步 scatter（`r[i+j] += al[i]*bl[j]`）+ 跨组不交叠/别名守卫 + SSE2-only 散射写 | ~600–800 / 4–6h | 高：stride/affine/alias 整族 |
| `for_zip` | 两 list dot（AVX512/AVX2/SSE2 发射）+ 判等别名守卫；**另需** RA caller-saved 变量池族（§1.3） | ~500–700 / 4–6h + RA 族 | 高：VECT 单族不足 |

合计：剩余向量化 5 例约 **8–12h ≈ 2–3 个 R70 轨**；即使全族移植完成，M4 上界 = **570/572（99.65%）**，
`for_zip` 还需 RA caller-saved 族、`calls_div_args` 还需 nn 元数据（R68 已归因）→ M4 100% 需 3 族都到位。

建议（R70）：
1. **不建议**把整族向量化排进常规轮（+5~7 例 = +0.9~1.2pp、2–3 轨，ROI 最低）；若排，按模板 B→C→D→E 顺序
   分轨、每轨独立 M4 全量回归（572 例对拍 ~1.5s 级，误命中可立刻暴露）。
2. 若 M4 100% 是硬指标，先做便宜的两例：`calls_div_args`（nn 元数据，1 例，估 1–2h）+ `for_zip` 的 RA
   caller-saved 族（1 例；与 R61 §4.5 未做清单同源）——它们不依赖向量化；再决定是否投入剩余 5 例。
3. 模板 A 的实现可直接作为后续模板的骨架（`o2_vec_try` 判据/发射分离、label 分配序、-O2 门控都已被本轨
   验证与 stage0 逐字节一致）。

## 6. 风险与边界

1. **判据是严格子集**：未建模的 stage0 接受条件一律拒收（只可能少翻绿，不会误发）。语料实测 566/572、
   零新增失配；后续新增模板时同样以「全量 572 例对拍 0 新增失配」为准入。
2. **-O0 零调用**：分派在 `ASM_OPT2==1` 门内，canonical -O0 572/572 与 674,961 行逐字节不变（实测）。
3. **自举闸门**：新段已过 split 契约/行限/sha 登记；本轨改动是 L5 输入，`--fixedpoint` 实跑 **PASS**
   （P1==P2 逐字节、stage2==stage3、行为等价 16/16），轮末 T5 会再统一覆盖。
4. **语义**：发射与 stage0 -O2 逐字节相同（含守卫/尾部/水平求和），-O2 语义沿用 stage0 现状；本轨不改变
   任何 -O0 契约与 runtime。

## 7. 复现

```
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r69-vec -b r69-vec 4b21ec88
cd /src/luo-proj/.wt/r69-vec
cmake -S . -B build/r69v -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r69v -j8

# M4（563 -> 566）
python3 tools/selfhost_o2_asm_match.py --stage0 build/r69v/pyadamas --work /tmp/r69v-m4 --require 566
python3 tools/selfhost_o2_asm_match.py --stage0 build/r69v/pyadamas --work /tmp/r69v-m4 --list   # 6 例
python3 tools/selfhost_o2_asm_match.py --stage0 build/r69v/pyadamas --work /tmp/r69v-m4 --as     # 可汇编 572/572

# -O0 零回归 / 拆分契约 / 文件规模
bash tools/selfhost_asm_diff.sh build/r69v/pyadamas --canonical   # pass=572 fail=0，674,961 行
python3 tools/selfhost_split_check.py                             # 6 组 EQUAL，asm 组 sha eb1a15957fea6171
bash tests/check_size.sh                                          # 通过
PYADAMAS_BIN=$PWD/build/r69v/pyadamas bash tools/checkall.sh --fixedpoint
```

## 8. 交付物

- `selfhost/asm_o2_vec.py`（新增段，325 行）：模板 A 判据 + 逐字节发射（SSE2 2-lane / AVX2 4-lane unroll4 /
  AVX-512 8-lane，9 label 分配序与 stage0 一致）。
- `selfhost/asm_func.py`：`emit_block` 块首 1 行分派（-O0 零调用；行数 1199 保持 ≤1200）。
- `tools/selfhost_manifest.py` / `tools/selfhost_split_check.py`：asm 组插入与 sha 同步。
- 本文件；`docs/index.md` 一条入口。

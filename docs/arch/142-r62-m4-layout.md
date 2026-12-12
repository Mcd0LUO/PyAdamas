# 142 — R62 M4 子轨：布局 pass（layout）+ 形参入口寄存器直通（param pin）移植（2026-12-12）

> 基线 master `fb3a9daf`（R61 末）。worktree 分支 `r62-m4-layout`。本轨只做 stage0 后端在
> opt_level>=2 下的**块发射顺序**与**形参入口寄存器**两项发射形态，不改 C++、不改 runtime、
> 不改 lower/opt pass。所有数字为本机实跑；stage0 = 本树 `build/r62/pyadamas`（clean，无实验
> 补丁）；pa = `tools/selfhost_manifest.py --emit compiler` 拼接源经 stage0 `build -O1` 构建。
> 语料 `tests/selfhost/asm_cases` 572 例；参考 env = 135 号文档的 contract env
> （canonical -O0 简化开关）+ `PYADAMAS_STDLIB`。asm 逐字节 = pa `<abs src> <out.s>`
> `--mode=canonical --opt-level=2` 的 .s 与 stage0 `asm -O2 <abs src>` 的 stdout 相同。

## 0. 结论摘要

| 指标（572 例 canonical，contract env） | R61 末（`fb3a9daf` 实测） | +layout | +layout+pin |
|---|---|---|---|
| pa --opt-level=2 产出 asm | 572/572 | 572/572 | 572/572 |
| pa -O2 IR == stage0 -O2 IR | 568/572 | 568/572 | 568/572（M2 剩余 4 例外轨） |
| **pa -O2 asm == stage0 -O2 asm（默认口径）** | **198/572（34.6%）** | **273/572（47.7%）** | **301/572（52.6%）** |
| 其中 IR 逐字节的 568 例上 asm 逐字节 | 198/568（34.9%） | 273/568（48.1%） | **301/568（53.0%）** |
| pa -O2 asm 可被 GNU as 独立汇编 | 572/572 | 572/572 | 572/572 |
| canonical -O0（IR+asm 逐字节） | 572/572，674,736 行 | 572/572，674,736 行 | **572/572，674,736 行（零回归）** |

- **layout pass 兑现 +75 例（198→273，47.7%）**，零回归：块发射顺序与 stage0 在 568/572 例逐函数
  完全一致（4 例例外全部有独立原因，见 §3.2），`.p2align` 位置 571/572 一致。
- **layout 单独到不了 50%**：R61 归因里的「布局 157 例」是**逐例多标记**计数；实测 layout 只单独
  决定 152 例的块序，其中仅 75 例的剩余差也只有 layout（全部翻绿），其余 77 例同时被 devirt/
  下标内联/浮点提升/RA 等其它族阻塞。要过 50% 必须再落一族的移植。
- 因此本轨在同属 R61 M4「未做清单」（§4.5）里的**形参入口寄存器直通（R36 param pin）**上一并移植：
  实测单族可解释 28 例（stage0 `PYADAMAS_ARG_HOIST=0` 关掉后与 pa 现状逐字节相同），**+28 例零回归**，
  默认口径拉到 **301/572（52.6%）**，超过 50% 目标（286+）。
- `-O0` 路径零调用（两项都 gate 在 ASM_OPT2 / 入口判定），canonical 逐字节与行数都不变；split 段
  行限/顺序契约/指纹同步后 `selfhost_split_check.py` 全 EQUAL。
- 剩余 271 例的分族（逐例首个差一标记）：虚调用 devirt **80**、下标内联 **78**、其它混合 **76**
  （其中单开关可解释：int 就地除 2、向量化 3）、浮点槽提升 **22**、RA/cfi **11**、caller-saved 池 **4**。
  这些留给后续轨（与 R61 M4 的下游清单一致）。

## 1. 方法与口径

- 逐例对拍：新增 `tools/selfhost_o2_asm_match.py`（本轨交付）：对 572 例分别跑 stage0 `asm -O2`
  （参考产物缓存在 `--work/ref`）与 pa `--mode=canonical --opt-level=2`，比较 .s 字节；16 路并行，
  单轮 **~1.4s**（参考产物热态）。`--require N` 可作轨验收阈值（低于退出 1）。
- 归因实验（不提交、只用环境开关）：在 clean stage0 上逐个关 opt 门控，看「关掉后 stage0 产物
  == pa 现状」的例数，界定 pa 缺哪一族、该族单独能翻多少例（R61 140 号文档同一方法论）：
  `PYADAMAS_BLOCK_LAYOUT/LAYOUT_IRPREF/ALIGN_COND/ALIGN_LOOPBODY/ALIGN_HOTLOOP/ALIGN_TAIL/`
  `GUARD_CHAIN/ENTRY_PEEL/ARG_HOIST/...=0|1`。
- 布局移植的正确性另有两条结构性校验（与字节口径独立）：**块标签发射顺序**逐函数比较、
  **`.p2align` 指令+其后标签**序列逐例比较（§3.2），它们能在其它族先差的情况下验证 layout 本身。
- `-O0` 零回归：`bash tools/selfhost_asm_diff.sh build/r62/pyadamas --canonical`（IR+asm 逐字节
+ 运行等价 572/572）。

## 2. 已做（本轨交付，全部 -O0 零调用）

### 2.1 新增段 `selfhost/asm_o2_layout.py`（965 行）：stage0 `backend/layout.cpp` 逐位复刻

1. **CFG**（`build_succ`）：jump/branch 目标边（in-range、非自环）、非终止指令块的隐式 u+1 边、
   入口可达性 `live`（不可达块 = 守卫第二入口副本，之后摘边不参与支配/深度/匹配）。
2. **支配集**（Cooper-Harvey-Kennedy 位集不动点；32 位字实现，避免 64 位移位边界）与
   **自然循环深度**（回边 u→v 且 v 支配 u：循环体 = {v} ∪「不经过 v 可达 u 的前驱」，逐块 +1）。
3. **分支概率**（回边 0.9 / 进更深循环 0.85 / 离开循环 0.15 / 其它 0.6）与**路径概率**
   （入口沿前向边 BFS 传播，覆盖不到的块用前驱最大值补齐，最多 n 轮不动点）。
4. **静态频率** `100^min(depth,3) × p × 100`（p 截到 (0,1]，int64 截断，下限 1）。
5. **对齐提示**：`backedge_src`（自然回边源块）与 `hot_loop_body`（最热 depth==1 自然循环头，
   循环体 >=6 块 / >=30 指令 / 含调用族 → 发射 `.p2align 4`）。`hot_loop_header`（64B 对齐）只被
   guard-chain 融合（本语料 0/572 命中）与 tail 对齐（需要 IR 文本不可见的 `slot_data_cache`，
   本语料 0/572）使用 → 不发射（见 §5 负结论）。
6. **fall-through 候选排序**：IR 序先验（源块 u 的 IR 下一块优先）→ 频率降序 → 分支概率降序 →
   块号升序；随后**隐式 fall-through 硬约束**（必须紧邻 b+1，冲突即回退 IR 序）。
7. **Kuhn 最大权二分匹配**（源块频率降序增广；权 = 源块频率，命中即省 1 条 jmp）→ **破环**
   （优先把环上源块改配到空闲目标、否则断最冷源块；最多 10 轮）→ **链拼接**（入口链最前、
   其余按链上最大频率降序/最小块号升序；不可达块最后按 IR 序追加）→ 最终自检（完整排列/入口
   最前/隐式边相邻/恒等则回退）。
8. **发射接线**（`lay_emit_func_blocks`）：按计划顺序发射块；`layout_next[b]` 改写落点省跳判据
   （`asm_o2a.next_block_is`，即 R61 的「jmp 目标就是下一块→省 jmp / 反向条件跳」在重排后继续成立）；
   对齐链 = `.p2align 4`（hot_loop_body；上一发射块顺序落入且是回边源时不发）优先于 `.p2align 5`
   （ALIGN_COND **过滤前**的廉价循环头数组；重排时仅在「上一发射块不顺序落入」时发）；末尾块
   兜底尾声改用「最后发射的块」判据。

### 2.2 新增段 `selfhost/asm_o2_pin.py`（292 行）：stage0 `backend/param_pin.cpp` 逐位复刻

1. **判据**：int/bool 形参且 ABI 位置在整型实参寄存器；**破坏点分析**（per-inst clobber 白名单：
   调用族/取模/幂/移位（用 %cl）/非浮点字段写（借 %rcx）/`not unknown`/非标量 cmp 等）；**必须性
   分析**（入口到各块沿途无破坏点的 AND-over-preds 不动点，最多 2000 轮）；**只读性**（无 store.slot/
   slot.addr）；每个 load.slot 的 dst vreg 单定义，且其**全部使用同块、在块内第一个破坏点之前**。
2. **发射**：命中的槽不落实参（值留在 %rdi…%r9）、不参与命名槽提升（`analyze_func` 频次路径）、
   `load.slot` 单次使用直接别名到实参寄存器（否则搬一次真 mov）；命中的实参寄存器从块内临时池
   （%r8/%r9）与无调用函数的跨块借用池里摘掉（R37 事故口径）。
3. **门控**：仅 `--opt-level=2`；生成器/有 handler/有 EH 区/type-tags 关闭直通（`pin_entry` 空）。

### 2.3 接线（最小面）

- `asm_parse_meta.py`：`Func` 新增 layout 字段（order/next/hot_body/backedge/raw_lh）与 `pin_entry`。
- `asm_analysis.py`：`analyze_func` 在命名槽提升前调 `o2_pin_analyze`；直通槽跳过提升。
- `asm_func.py`：`emit_func` 入口调 `o2_layout_plan`、块发射改调 `lay_emit_func_blocks`、序言跳过直通槽。
- `asm_emit_alu.py`：`gen_load_slot` 走 `pin_load_slot`。
- `asm_o2a.py`：`next_block_is` 改查 `f.layout_next`。
- `asm_o2.py`：跨块 vreg 提升的块内池过滤直通实参寄存器。
- `tools/selfhost_manifest.py`：asm 组插入两段（asm_o2.py 之后、asm_emit_alu.py 之前）；
  `tools/selfhost_split_check.py`：asm 拆分段列表 + 后置改动指纹 **1f4ee3db8c49226c**（全 EQUAL）。

## 3. 测量与归因

### 3.1 归因实验：布局相关门控在本语料的命中面（clean stage0，contract env）

| 门控 | 关掉后改变 stage0 产物的例数 | 说明 |
|---|---|---|
| `PYADAMAS_BLOCK_LAYOUT=0` | **152/572** | 布局重排的总命中面（R61 记的 157 是旧基线标数） |
| `PYADAMAS_LAYOUT_IRPREF=0` | 66 | IR 序先验在 fall-through 匹配里的权重（必须逐位复刻） |
| `PYADAMAS_ALIGN_COND=0` | 61 | 未重排时循环头 `.p2align 5` 的过滤（重排时用原始数组） |
| `PYADAMAS_ALIGN_LOOPBODY=0` | 6 | `.p2align 4` 热顶层循环对齐 |
| `PYADAMAS_ALIGN_HOTLOOP=0` | 2 | 经 `backedge_src` 抑制 `.p2align 4`（无 guard-chain 命中） |
| `PYADAMAS_ALIGN_TAIL=0` | **0** | 本语料无 `slot_data_cache` 函数 → tail 对齐不发射 |
| `PYADAMAS_GUARD_CHAIN=0` | **0** | 本语料无守卫链融合 → 64B 热循环对齐不发射 |
| `PYADAMAS_ENTRY_PEEL=0` | 3 | 入口剥离（`class_exception_flat`/`rec_fib`/`unary_neg`） |

布局逐阶段兑现：152 个被重排的例里 **75 例**的剩余差也只有布局（全部翻绿）；其余 77 例同时被
其它族阻塞（逐例首个差一标记：其它混合 19 / devirt 17 / 下标内联 16 / RA·cfi 7 / 浮点提升 6 /
idx-set 2）。

### 3.2 结构性校验（独立于「其它族先差」）

- **块发射顺序**：从 ref/pa 两侧 asm 抽 `.Lf<fi>_b<bi>:` 的出现序列逐函数比较：
  **568/572 完全一致**。4 例例外：`class_exception_flat`/`rec_fib`/`unary_neg` = stage0 命中入口剥离、
  布局按 `!peel.ok` 条件被跳过（pa 未移植 peel，仍在这些例上重排）；`exc_scope_matrix` = M2 IR 本身
  不同（块数 34 vs 27）。
- **对齐指令**：`.p2align` + 其后块标签的序列逐例比较：**571/572 一致**（仅 IR 不同的
  `exc_scope_matrix` 不同）。即 `.p2align 4`（6 例）/原始循环头 `.p2align 5`（61 例）的形状都被钉住。

### 3.3 形参直通（param pin）的单独量化

- 归因实验（clean stage0）：`PYADAMAS_ARG_HOIST=0` 时 stage0 产物与 pa 现状**逐字节相同的例数 = 298**
  （= 273 + 25；后续实测翻绿 28 例，含 3 例与布局/其它族的组合边界）。
- 实现后：布局-only **273** → 布局+pin **301**（+28），**零回归**（见 §3.4）。
- 残余单开关可解释例：`PYADAMAS_INT_INPLACE_DIV=0` 2 例、`PYADAMAS_VECT=0` 3 例；其余族的门控
  （FIELD_LOAD_DIRECT/LEN_DIRECT/LOAD_BIN_MEM/APPEND_*/TUPLE…）关掉后都不再改变「pa 是否相等」
  → 剩下的 271 例不是单开关能解决的，需要 devirt/下标内联/浮点提升/RA 整族移植。

### 3.4 零回归与语义抽查

| 项 | 数值 |
|---|---|
| `-O0` canonical（IR+asm 逐字节 + 运行等价） | **572/572，asm 674,736 行**（与 R61 末完全相同） |
| 相对 R61 基线（198 例）的翻绿/回退 | **+103 翻绿 / 0 回退**（layout 75 + pin 28） |
| pa -O2 asm 独立汇编（GNU as --64） | 572/572 |
| pa -O2 产物运行等价抽查（572 例逐例 as+cc+运行 vs CPython） | **542/572 等价**；26 例人工链接缺
  pymod 模块对象（本抽查 harness 限制）、4 例为**基线就存在的 -O2 语义差**（基线/本轨产物逐字节
  相同、输出相同：`dict_read_write`/`nested_def_recursive`/`rec_fact`/`rec_fib`）→ **本轨零语义回归** |
| `bash tools/checkall.sh --merge`（T0 + T4 全组，含 FIXPOINT） | **全绿**（TOTAL 6:41；suite 242/0、
  ast 743/743、check 881/881、canonical 572/572/674,736 行、e2e 36/36+26/26、io 10/10、
  **fixedpoint P1==P2（4,926,959 行逐字节）、stage2==stage3、行为等价 16/16**） |

## 4. 分族剩余（271 例，逐例首个差一标记；交给后续轨）

| 族 | 例数 | 代表 | 备注 |
|---|---|---|---|
| 虚调用 devirt（INLINE_OPT P2 守卫直调/叶子内联） | 80 | `async_method_await`、`big_class` | 独立轨 |
| 下标内联快路径（IDX_FAST/IDX_BIN_MEM/idx-set 守卫） | 78 | `ann_alias_list`、`augassign_subscript` | 独立轨 |
| 其它混合（首差落在非单族形态） | 76 | `capture_*`、`augassign_subscript_nested` | 可见子族：向量化 3、int 就地除 2、idx-set 快路径若干 |
| 浮点槽提升（xmm8-15/调用点 spill-reload） | 22 | `boolval_float_and`、`fp_*` | 独立小轨（R61 §4.4） |
| RA/cfi（callee-saved 选择与序言差） | 11 | `builtin_minmax`、`param_reassign_swap` | caller-saved/槽提升余项 |
| caller-saved 变量池（RA_CALLER） | 4 | `async_with_stmt`、`cls_vcall_order` | 独立轨 |

另：4 例 IR 本身不同（`builtin_for_zip`/`exc_scope_matrix`/`for_list_str_build`/`for_list_str_sum`，
M2 borrow_opt + 1 例 pass 层差）是 M4 分母上限（568）的既定剩余。

## 5. 负结论 / 未做

1. **布局 pass 单独到不了 50%**：198→273（47.7%）。「布局 157 例」是逐例多标记口径，布局单独决定
   块序的只有 152 例，其中 75 例翻绿；**构成本轨目标 286 的 +13 缺口来自其它族**。要过 50% 必须
   再落一族（本轨选择 R61 M4 未做清单里的 param pin，+28）。
2. **不做 tail 对齐**（`PYADAMAS_ALIGN_TAIL` 默认 5）：只对含 `list_data_cache` 槽的函数生效，
   而该标志是 opt/loop_ptr.cpp 的进程内后端提示、IR 文本不可见（pa `opt_lptr.py` 注释同口径）；
   实测本语料 **0/572** 命中，故不移植。若未来语料命中（list-data 指针提升的函数），需要
   「上一发射块以 jump 落到尾块 → 补 jmp 跳板 + `.p2align 5`」的发射形态，并要求 opt 流水线回传
   每函数 `slot_data_cache` 位图。
3. **不做 64B 热循环头对齐**：它只在 guard-chain 融合发生时才发（`PYADAMAS_GUARD_CHAIN=0` 对本语料
   产物 0 变化），且需要 guard-chain 融合本身（另一族）。
4. **不做 `PYADAMAS_INNERLOOP_PAD`**（opt-in 默认关，fail-closed）。
5. **入口剥离（ENTRY_PEEL）未移植**：3 例（`class_exception_flat`/`rec_fib`/`unary_neg`）stage0 会
   跳过布局并改发 4 条快速返回；pa 在这些例上仍按布局重排，块序因此不同（但它们在别的族上已不可
   逐字节，不影响本轮计数）。属 R61 §4.5 未做清单。
6. **-O2 运行等价不是本轨判据**：本轨只按 M4 口径核对「与 stage0 -O2 逐字节」+ 可汇编 + 一次
   全语料运行抽查（542/572，且与基线同集合、无新增语义回归，见 §3.4）。**不能**把 301/572 的
   逐字节率当成「-O2 产物已可用」——剩余 271 例仍差 devirt/下标内联/浮点/RA 等族；R60 135 号
   文档的 B4 结论不变。
7. 未跑 difftest/ASan/T5（T5 由 lead 轮末统一跑；本轨只改 pa 的 -O2 发射与 -O2 前置分析，
   `-O0` 契约与 runtime 不变）。`--merge` 全绿含 T4-FIXPOINT（本轨源码改动是 L5 输入，闸门
   自动追加 fixed-point：首跑暴露 **pa 自身类型检查器拒绝新代码**——`o2_pin_analyze` 里形参变量
   `p` 与 `for p in preds[b]`（int）同函数重名，pa typecheck 报 `coerce int -> Param @line`；
   把循环变量改名 `q` 后 stage1 可自编译、fixed-point 全绿。这条经验对后续补 -O2 发射代码的轨同样
   适用：**新代码必须过 pa 自己的类型检查**，同名变量不能跨类型复用）。

## 6. 复现

    git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r62-m4-layout -b r62-m4-layout fb3a9daf
    cd /src/luo-proj/.wt/r62-m4-layout
    cmake -S . -B build/r62 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r62 -j8

    # M4 口径（pa 由工具内部用 manifest 源经 stage0 构建；参考产物缓存后单轮 ~1.4s）
    python3 tools/selfhost_o2_asm_match.py --stage0 build/r62/pyadamas --work /tmp/r62-m4 --require 301
    #   → "M4 口径：pa -O2 asm == stage0 -O2 asm  301/572（52.6%）"
    python3 tools/selfhost_o2_asm_match.py --work /tmp/r62-m4 --list      # 271 个失配例名
    python3 tools/selfhost_o2_asm_match.py --work /tmp/r62-m4 --diff while_if.py

    # -O0 零回归（IR+asm 逐字节 + 运行等价）
    bash tools/selfhost_asm_diff.sh build/r62/pyadamas --canonical      # pass=572 fail=0

    # 归因（clean stage0 逐个门控）
    #   env <contract env> PYADAMAS_BLOCK_LAYOUT=0 build/r62/pyadamas asm -O2 <case> vs 默认产物
    #   stage0 各门控默认开：BLOCK_LAYOUT/LAYOUT_IRPREF/ALIGN_HOTLOOP/ALIGN_LOOPBODY/ALIGN_COND/
    #   ALIGN_TAIL(=5)/GUARD_CHAIN/ENTRY_PEEL/ARG_HOIST/INT_INPLACE_DIV/VECT

    # 自举拆分段契约/指纹
    python3 tools/selfhost_split_check.py       # 6 组 EQUAL；asm 组后置改动指纹 1f4ee3db8c49226c

## 7. 交付物

- `selfhost/asm_o2_layout.py`（新增段，965 行）：layout.cpp 逐位复刻（CFG/支配/循环深度/概率/频率/
  对齐提示/IR 序先验/Kuhn 匹配/破环/链拼接）+ 发射顺序与对齐链接线（`lay_emit_func_blocks`）。
- `selfhost/asm_o2_pin.py`（新增段，292 行）：param_pin.cpp 逐位复刻（clobber 白名单/必须性不动点/
  只读性/load 使用面判据）+ 直通 load 发射助手。
- 接线：`selfhost/asm_parse_meta.py`（Func 字段）、`selfhost/asm_analysis.py`（pin 前置分析 + 提升
  排除）、`selfhost/asm_func.py`（布局计划/块发射/序言落位）、`selfhost/asm_emit_alu.py`
  （load.slot 直通）、`selfhost/asm_o2a.py`（落点省跳查 layout_next）、`selfhost/asm_o2.py`（块内池过滤）。
- `tools/selfhost_o2_asm_match.py`（新增）：M4 口径逐例对拍工具（缓存参考产物；--list/--diff/--as/
  --require/--json）。
- `tools/selfhost_manifest.py`：asm 组插入 `asm_o2_layout.py`/`asm_o2_pin.py`；
  `tools/selfhost_split_check.py`：asm 组拆分段列表 + 后置改动指纹 **1f4ee3db8c49226c**。
- `tools/README.md` 一条工具入口；`docs/index.md` 一条本文件入口。
- 本文件。

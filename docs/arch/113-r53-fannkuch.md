# R53 fannkuch 前缀移位：单 IV 左移复制循环的版本化 BCE

> 分支：`p423-fann3`（基线 master `9e778380`）。私有构建 `build/fann3`（Release，生成码 -O2）。
> 计时口径：`bench/pinbench.py` pin-min（绑同一空闲核、15 轮 ABBA、warmup=2、取 min/median/p10）。
> 指令数口径：valgrind callgrind 3.26（`--tool=callgrind`），单次运行 `bench/compare/fannkuch.py`（N=8）。
> 对照编译器：基线 master 的 `build/lead/pyadamas`（拷贝到 `/tmp/pya_base_bin`，先用 fannkuch asm
> 与基线 asm 逐字节核对一致）。

## 0 结论

1. **落地**：新增 `PYADAMAS_SHIFT_BCE`（**默认开**；`=0` 时本 pass 不进入、产物回到不含本 pass
   的形态）——识别 `while j < i: a[j] = a[j+1]; j += 1`（fannkuch 的排列前缀移位，也是 C++ 侧
   被 g++ 变成 `memmove` 的同一处），入口守卫 `i < len(a)` + 基址 `elem_kind==0` 通过后走
   **unchecked 克隆循环**（data 指针由既有 `list_data_ptr` pass 外提），守卫失败走原检查循环。
   实现：`src/opt/intloop_bce_shift.cpp`（524 行；从 `intloop_bce.cpp` 拆出以守 1200 行硬限）。
2. **fannkuch（callgrind）**：全程序 Ir **16,549,283 → 15,937,759（−611,524，−3.70%）**；
   `while j < i` / `perm[j] = perm[j+1]` / `j += 1` 三行合计 **1,933,420 → 1,176,558
   （−39.1%）**；克隆循环热路径从 ~20–22 条/元素降到 **10 条/轮**。
3. **fannkuch（pin 15 轮 A/B，同一编译器只切 flag，三个窗口）**：
   min **−2.4% / −4.5% / −9.1%**、median **−4.6% / −3.2% / −7.2%**；
   pa/C++ **1.343→1.311、1.352→1.278、1.363→1.239**（三个窗口 C++ 各自 4.173/4.183/4.160 ms）。
   **目标 ≤1.27：C 窗口严格达标（1.239）；B 窗口 1.278（距目标 +0.008 ≈ 0.6%，在窗口
   噪声内）；A 窗口 1.311 未达** → 综合判「接近但未稳定达标」。跨窗口合计约
   **−4%（Ir 口径 −3.7%）**，少样本 min 的窗口波动见 §4.2。
4. **无回退**：12 基准 asm 只有 fannkuch 变化（其余 11/11 逐字节相同）；realistic 6 例 asm 全同；
   12 基准 + realistic pin A/B 在噪声带内（§4.3/§4.4），全语料 asm 变化清单见 §5。
5. **附带修复（正确性）**：实现 kind 守卫时发现 **R33 双 IV BCE 的守卫链目标块号 off-by-one**
   （n_checks>1 时第 1 条检查直接跳到 pre，`elem_kind==0` 守卫块从不可达 → 从未执行；
   unchecked 写 `imm==1` 是 kind0 纯 mov 快路径，运行期非 kind0 基址会静默错值）。
   已修（§2.2），并新增槽级 kind0 静态证明使 fannkuch 的热路径无需运行期 kind 守卫
   （fannkuch 内层指令数与修前相同，只少了一条不可达死块）。
6. **负结论（runtime-call memmove 变体）**：把该循环改写成一次 `pa_list_shift`（内部
   `memmove`）调用**不采用**——本形态的移位长度分布是 {1: 20160, 2: 13440, 3: 5040,
   4: 1344, 5: 280, 6: 48, 7: 7}（40,319 次移位、69,273 个元素）：一半以上的移位只有
   1–2 个元素，一次调用（实参搬运 + 调用 + helper 序言 + glibc memmove 小尺寸分派
   ≈ 19–25 Ir）比「守卫一次 + 每轮 10 条内联指令」更贵；g++ 之所以吃 memmove 是因为
   它的调用点本身没有边界/kind 检查，pa 的检查成本才是大头。

## 1. 形态与判据

```python
while j < i:            # 头块 h: %iv = load.slot J; %bd = <循环不变量>; cmp.lt %iv,%bd; branch B,X
    a[j] = a[j + 1]     # 体块 B（单块、jmp h）: %idx = load.slot J + 1
    j += 1              #                        %v   = index.get a[%idx]
                        #                        index.set a[load.slot J] = %v
                        #                        store.slot J, %idx
```

不变量：进入体块时 j ∈ [0, i)，读出下标 j+1 ∈ [1, i]，写入下标 j ∈ [0, i−1]。
**入口守卫**（短路检查链，失败边回原检查循环 h）：

1. `i < len(a)`（i 是循环不变量、体外单定义且支配头块）；
2. `a` 的运行期 `elem_kind == 0`（纯标量表：unchecked 读不做 kind/tag/RC 处理，
   unchecked 写只翻 `imm=1` 的 kind0 纯 mov 存储）——**有静态证明时省略**（§2.1）。

通过时整个循环里两处下标都落在 `[0, len)`，克隆体把 `IndexLoad/IndexStore` 翻成
`IndexLoadUnchecked/IndexStoreUnchecked`；后续 `list_data_ptr`（pass #30，默认开）
再把同一基址槽的 data 指针提到 `shift.pre`，每轮访问就是 `mov (data,idx,8)`。

**语义护栏（fail-closed，全部先于任何 IR 发射）**：

- 循环恰为「头 + 单块体」两块的天然循环（唯一回边、体块单前驱 = 头块、头块恰两个前驱）；
- IV 槽：int、非取址、循环内恰一处 store = `load.slot J + 1`，且体外唯一 store 是常量 0；
- 上界：单定义、int、定义在循环外且支配头块；
- 基址槽：静态 list、非取址、循环内无 store（形状不变）；体块指令全过
  `il_loop_op_safe` 白名单（可能改容器长度的调用必须 shape_inert）；
- 循环内 vreg 逃逸检查（克隆换新 vreg，任何被循环外读取/多定义的 vreg 放弃）；
- 寄存器压力门控（循环内整型槽 + 新增 data 缓存槽 + 1 余量 ≤ callee-saved 池，R33 同口径）。
- 异常时机与基线逐位一致：守卫失败 → 原检查循环（负下标回绕 / 越界 IndexError /
  部分写入后抛异常全部照旧）；守卫通过但 `i<=0` 时快循环一次也不执行，语义不变。

## 2. 实现

| 项 | 值 |
|---|---|
| 文件 | `src/opt/intloop_bce_shift.cpp`（`shift_bce_on/_once/function`，524 行；`intloop_bce.cpp` 1142 行） |
| 挂载点 | opt pass #24 `loop_bound_bce` 的同一 `opt_stats_run` lambda（R22 while-BCE → R33 dual-IV BCE → **R53 shift BCE**），在旋转 #25 之前——**不新增 pass 注册点**，pass 顺序契约/文档 pass 计数不变 |
| 开关 | `PYADAMAS_SHIFT_BCE`（默认开；`=0` pass 不进入；已进 `build_cache.cpp` 缓存键） |
| 诊断 | `PYADAMAS_SHIFT_DBG`（命中决策）、`PYADAMAS_KIND0_DBG`（kind0 证明逐槽判定） |
| 注册 | `tools/config_registry.def` 三条（SHIFT_BCE / SHIFT_DBG / KIND0_DBG） |

### 2.1 槽级「运行期 elem_kind 恒 0」静态证明（`il_kind0_slots`）

kind 守卫本身有成本（每个循环入口一次 list 载入 + field.get + cmp + 分支；fannkuch 的移位
平均只有 1.7 个元素，入口开销占比高）。新增 `src/opt/intloop_bce_guard.cpp` 的
`il_kind0_slots`（~150 行，R33/R53 共用，默认总是启用）做保守证明，思路与后端 R27
`compute_trusted_append_slots` 同源：

- 槽静态类型 list[T]、T 映射 kind0（非堆、非 float/unknown/optional）、槽未取址；
- 每次 `StoreSlot` 都是「创建即 kind0」——值唯一 def 为 `MakeList`（空 args、imm==0）或
  `ListNew(_, 0)`，且创建结果的非 RC 记账消费为零；或出口 `ConstInt 0` 清零；
- 每次 `LoadSlot` 的每个消费都在 kind0 保持白名单：index.get/set 基址位（写值静态非堆）、
  `len`、as **src** 的 `copy_range`、`append`（heap 实参常量 0 且值静态非堆）、
  rc_inc/dec/temp 记账；`copy_range` 的**目标位**要求源槽已证（固定点 ≤8 轮）。

证明成立 → R33/R53 都不发射运行期 kind 守卫。fannkuch 的 `perm`（单次 `list.new{}`）与
`temp`（循环内 `list.new{}` + copy_range 目标，源 perm 已证）两槽均通过；`tests/run/dual_iv_bce.py`
的 list 形参没有创建点 → 证明失败 → 保留运行期 kind 守卫（正确性路径继续被覆盖）。

### 2.2 附带修复：R33 守卫链 off-by-one（kind 守卫此前从未执行）

R33（`81f53fd7`）的检查链块编号：`guard=bb(nb)`、第 k 条检查在 `bb(chk_base+k)`、
`pre=bb(chk_base+n_checks)`。原代码给「下一条检查」填的是 `chk_base+k+2`（应为 `+k+1`）：
n_checks>1 时第 1 条检查直接跳到 pre，第二条（kind）**不可达**——基线 IR/asm 里
`dv.chk` 的 kind 块确实无任何引用（R33 的注释/测试都以为它在跑）。
unchecked `IndexStoreUnchecked imm==1` 是 kind0 纯 mov 快路径（不读 kind 元数据、
不释放旧值），运行期基址若不是 kind0（unknown 别名可让静态 list[T] 槽装混合表）
会写坏引用计数/静默错值。R53 的 shift 克隆复用同一套守卫链代码，因此一并修正，
并以 §2.1 的静态证明保证 fannkuch 这类可证场景**不付运行期代价**（修前修后热路径指令数相同）。
单测 `tests/run/dual_iv_bce.py`（159 行，含 kind!=0/越界/零迭代覆盖）修后与 CPython 逐字节一致。

## 3. 代码变化（asm 反汇编对照）

fannkuch 命中；其余基准/realistic 逐字节不变（§5）。同一构建：

```asm
; baseline：每元素 ~20–22 Ir（检查型；读、写各一次 len 装载 + 越界比较 + elem_kind 检查）
.Lf1_b28:
    movq %rbp, %rax / addq $1, %rax     ; j+1
    movq 112(%rsp), %rdi / movq 0(%rdi), %rcx / cmpq %rcx, %rsi / jb .Lidxfast_49
    call pa_list_get                    ; 慢路径（kind 非 0）
.Lidxfast_49:
    movq 16(%rdi), %rdx / movq (%rdx,%rsi,8), %rax   ; a[j+1]
    ...                                 ; 写侧：len 比较 + cmpq $0,24(%rdi) kind 检查 + 直写
```

```asm
; R53 clone：入口守卫一次，之后每轮 10 条
.Lf1_b41:
    cmpq 456(%rsp), %r15                 ; j < i
    jge  .Lf1_b29
    jmp  .Lf1_b42
.Lf1_b42:
    movq %r15, %rax / addq $1, %rax / movq %rax, %r9
    movq (%r12,%r9,8), %r8               ; a[j+1]（%r12 = list_data_ptr 外提的 data）
    movq %r8, (%r12,%r15,8)              ; a[j] = a[j+1]
    movq %r9, %r15                       ; j = j+1
    jmp  .Lf1_b41
```

## 4. 测量

### 4.1 callgrind（单次运行，Ir）

| 指标 | baseline | +R53 | 变化 |
|---|---|---|---|
| 全程序 Ir | 16,549,283 | **15,937,759** | **−3.70%** |
| 主函数 `fannkuch_1` | 12,823,511 | 12,211,905 | −4.77% |
| 行 52 `while j < i` | 340,141 | 691,647 | +351,506（守卫 + 克隆循环控制） |
| 行 53 `perm[j] = perm[j+1]` | 1,524,006 | 346,365 | **−1,177,641** |
| 行 54 `j += 1` | 69,273 | 138,546 | +69,273（克隆体 IV store 计入本行） |
| 三行合计 | 1,933,420 | 1,176,558 | **−39.1%** |
| `pa_list_new` / `copy_range` / `rc_dec_slow` | 3.47M（21%） | 同左（未动） | — |

### 4.2 fannkuch pin-min A/B（15 轮，同一编译器，`PYADAMAS_SHIFT_BCE=0` vs 默认）

| 窗口 | loadavg(起) | off min | on min | Δmin | Δmedian | off/cpp | on/cpp |
|---|---|---|---|---|---|---|---|
| A | 8.6 | 5.605 | 5.472 | −2.4% | −4.6% | 1.343 | 1.311 |
| B（12 基准同批） | 7.99 | 5.656 | 5.404 | −4.5% | −3.2% | 1.352 | **1.278** |
| C | 6.89 | 5.671 | 5.155 | −9.1% | −7.2% | 1.363 | **1.239** |

判定口径：每窗口 off/on 各自 median/min ≤1.10（A 1.083/1.059、B 1.037/1.051、C 1.074/1.096）；
共享机负载 7–16 时仍观察到窗口间 min 摆动（C 的 off 样本整体偏慢），因此**结论取跨窗口
方向一致 + median 一致**：约 **−4%～−6% 墙钟**，Ir 口径 −3.70%（确定性）。
目标 ≤1.27：C 严格达标（1.239）；B 为 1.278（差 0.008 ≈ 0.6%，在窗口噪声内）；A 未达
（1.311）——**判「接近但未稳定达标」**，不作「稳定 ≤1.27」结论。

### 4.3 12 基准 pin A/B（两窗口，`=0` vs 默认；只列 per-case min 与 pa/C++）

| 基准 | off ms | on ms | Δmin | off/cpp | on/cpp |
|---|---|---|---|---|---|
| binary_trees | 3.536 | 4.072 | +15.1%⚠ | 0.927 | 0.946 |
| collatz | 13.652 | 13.716 | +0.5% | 1.044 | 1.075 |
| **fannkuch** | **5.656** | **5.404** | **−4.5%** | **1.352** | **1.278** |
| fasta | 3.520 | 3.525 | +0.2% | 0.838 | 0.880 |
| fib | 13.402 | 13.663 | +2.0% | 1.672 | 1.801 |
| mandelbrot | 10.873 | 11.073 | +1.9% | 0.699 | 0.734 |
| matmul | 4.222 | 4.078 | −3.4% | 0.872 | 0.791 |
| nbody | 7.562 | 7.672 | +1.5% | 0.924 | 0.903 |
| nqueens | 39.021 | 39.330 | +0.8% | 0.613 | 0.615 |
| sieve | 4.807 | 5.456 | +13.5%⚠ | 0.908 | 0.974 |
| spectral_norm | 13.495 | 13.446 | −0.4% | 0.943 | 0.922 |
| wordfreq | 13.293 | 13.055 | −1.8% | 0.732 | 0.736 |

⚠ = 该行 median/min>1.10（binary_trees 1.33/1.19、sieve 1.22/1.06），pin-min 口径判「不可信行」；
且这两例（以及其余 11 例）的 `asm -O2` 与基线**逐字节相同**（§5）——机器负载窗口噪声，
不是本改动引入的回退（A/A 对照噪声带按 R52 口径 ±0.6%，本窗口负载 7–9）。

注：A/B 两窗口的编译器含 shift pass；与最终构建的差异只有 R33 修复/kind0 证明（对 11 个
无命中基准 asm 逐字节相同、fannkuch 热路径相同）。fannkuch 最终构建复测 = §4.2 窗口 C。

### 4.4 realistic pin A/B（pa vs Go，15 轮；pa min ms）

| 用例 | off | on | Δ |
|---|---|---|---|
| dict_wordfreq | 111.39 | 112.86 | +1.3% |
| obj_dispatch | 144.22 | 143.94 | −0.2% |
| queue_sim | 32.34 | 32.99 | +2.0% |
| rec_memo | 237.58 | 237.06 | −0.2% |
| sort_struct | 224.60 | 226.15 | +0.7% |
| str_build | 43.93 | 43.73 | −0.5% |

全部落在 ±2% 噪声带；realistic 6 例 asm 与基线逐字节相同（§5）⇒ 无回退。

## 5. asm 变化清单（`asm -O2`，本分支 vs 基线 master）

实测（`asm -O2`，**765 个文件逐字节比较**：`bench/compare/*.py` 12 + `bench/realistic/*.py` 6 +
`tests/run/*.py` 全量；对照编译器 = 基线 master 的 `build/lead/pyadamas`，已用 fannkuch asm
与基线 asm 核对一致）：

| 文件 | 变化原因 |
|---|---|
| `bench/compare/fannkuch.py` | shift BCE 命中（唯一基准命中） |
| `tests/run/dual_iv_bce.py` | R33 kind 守卫修复生效（原先守卫块不可达）；该用例语义不变 |
| **其余 763/765** | **逐字节相同**（含 realistic 6/6、其余 11/11 基准、全部其它 tests/run 用例） |

`PYADAMAS_SHIFT_BCE=0` 时相对「本分支不含 shift pass 的构建」逐字节回退；相对基线 master
的 fannkuch asm 仍有差异，来源是 §2.2 的 R33 正确性修复（无条件生效，不受该 flag 控制，
差异仅栈槽编号/死块删除，运行期热路径相同）。

## 6. 闸门

`CHECKALL_SKIP_BUILD=1 PYADAMAS_BIN=build/fann3/pyadamas bash tools/checkall.sh --merge --full --base 9e778380`
（私有构建；T5 全量；2026-12-12 实跑，负载 loadavg 7–14）：

| 项 | 结果 |
|---|---|
| 测试套件 | **PASS** 814 ran ok / 0 失败（75.6s） |
| difftest（全量） | **PASS** 744 用例 / 0 不一致（35.3s） |
| check_size / binary_size / win64 / mn_skeleton | PASS（7.4 / 0.1 / 4.2 / 2.3s）；avx512_vect SKIP（本机 perf 不可用） |
| netbench（T5） | PASS（A/B M=1,4,8 ×7 + 缩放 + 稳定性 120/120；48.6s） |
| T4 自举 AST / CHECK | PASS 740/740、878/878 |
| T4 自举 canonical | **PASS 417/417**（IR/asm 逐字节；429,343 行 asm） |
| T4 自举 e2e / io | PASS 36+26 / 10+10+10+3+10 |
| T4-FIXPOINT（T5 强制新鲜 + 全量等价） | **PASS**（168.8s；P1==P2 2,745,549 行逐字节、stage2==stage3、行为等价 43/48 diff=0） |
| cache_key | PASS（55.9s；翻转 codegen 开关必 miss / 回退字节一致） |
| bench-12x4 | **PASS 48/48 逐字节一致** |
| git-status | PASS；perf-baseline SKIP（本机 perf 不可用，非代码回退） |
| T5-PIN realistic | PASS（37.4s，pin-min pa vs Go） |
| **TOTAL** | **11:10.83，结果：全部通过（EXIT 0）** |

**定向 ASan**（未改 `runtime/`，只补一处 unchecked 写路径证据）：`build --asan -O1` 的
fannkuch（默认 / `PYADAMAS_SHIFT_BCE=0`）与 `tests/run/dual_iv_bce.py` 均 rc=0、无 ASan 报告。

过程记录：

- `intloop_bce.cpp` 加 shift pass 后 1638 行触发 `tests/check_size.sh` 1200 行硬限 →
  纯搬移拆出 `intloop_bce_shift.cpp`（拆前后 -O2 asm 逐字节相同）后通过；
- 新增 `PYADAMAS_SHIFT_BCE/_DBG/KIND0_DBG` 同步登记 `tools/config_registry.def`（`--strict` 绿）；
- 新增 1 个 .cpp → `docs/arch/00-overview.md` 的 cpp 计数/行数同步（240 cpp / 103775 行）。

## 7. 局部 list 逃逸/栈化预研（`temp = []` 场景）

**现状成本**（callgrind，fannkuch 每轮 20,160 次 `temp = []`）：

| 项 | Ir/轮 | 合计 | 占比 |
|---|---|---|---|
| `pa_list_new`（cap0 → 内联 8 槽池分配） | 55 | 1,109,142 | 6.7% |
| `pa_list_copy_range`（含 memcpy 12） | 64 | 1,290,240 | 7.8% |
| `pa_rc_dec_slow`（列表释放/回池） | 53 | 1,068,442 | 6.5% |
| `pa_list_inline8_alloc_fast` | 21 | 423,422 | 2.6% |
| **合计** | **~193** | **~3.9M** | **~23%** |

R43 的源码级诊断变体（`temp` 循环外预分配 + 原地覆写，去掉分配/拷贝/释放 churn）
实测墙钟 **−5.5%**（算法段 −10%）；与本次「Shift BCE −3.7% Ir → −4~−6% 墙钟」的换算一致。

**可行性**：技术上成立且是「大特性」，不是 hack：

1. **逃逸分析**：证明 list 槽不逃逸——不返回、不存入其它容器/全局、不作为实参传给
   未知调用（只进 shape_inert/白名单调用）、不取址；fannkuch 的 `temp` 完全匹配
   （只在 append/下标/拷贝/长度里用，函数返回前销毁）。
2. **栈对象表示**：IR 新增「栈 list 槽」标记；后端在帧内分配 `PyAdamasList` 头 +
   8 槽内联 buffer（或寄存器化），`list.new` 站点变成「重置 len=0 / elem_kind 常量」，
   所有访问走 `list_data_ptr` 已有的裸指针路径（kind0 无需 RC/kind 检查）；函数出口不再 dec。
3. **异常展开**：kind0 纯标量表无元素析构，栈对象不参与 RC/GC 根表；越界照旧抛
   IndexError（栈对象随帧消失）——比堆对象更简单。
4. 与既有分析的接口：`src/lower/borrow.cpp` 的所有权/借用分类已给「槽级 owned/
   non-escaping」候选，`src/opt/rc.cpp`/`list_suffix` 的处理可作为数据流模板。

**收益预判**：理论上限去掉 ~3.9M Ir（23%）→ 按「Ir：墙钟 ≈ 1:1~1.5」换算墙钟约
−15%~−20%；保守取「churn 去掉 + copy 内联 8 元素」≈ −8%~−12%，fannkuch pa/C++
可由 1.24–1.36 落到 **1.10–1.25**。

**工时/风险**：分析 pass 400–700 行 + 后端栈对象/RC 豁免 200–400 行 +
测试（-O0/-O2 difftest、ASan 全量、自举 fixed-point）≈ **2–4 人日**。
风险：异常路径的栈对象生命周期、循环内 `list.new` 重置、与
`list_data_ptr`/RC 消除 pass 的交互、以及「静态 list 类型但运行期 kind≠0」的
fail-closed 退回。**结论：可行、收益最大，但应作为独立轮次的大特性。**

**更便宜的替代（0.5–1 人日，建议下一轮先做）**：`temp = []` + copy_range 融合成
一次运行时调用 `pa_list_from_slice(src, lo, hi, heap)`（分配头 + 内联 buffer + 拷贝
一次完成），去掉一次 `list_new` 调用/一次 grow 判定；预估 193→~110 Ir/轮
（**−1.7M Ir，−10%**，墙钟约 −6%~−8%），不需要逃逸分析，只需 runtime 新函数 +
一个 lowering/opt peephole + ASan 门禁。

## 8. 下一步建议

1. 本轮：R53 shift BCE 已交付（默认开；≈ −4% 墙钟，跨窗口 pa/C++ 1.24–1.31）。
   **单项不足以稳定到 1.27**，维持 R43 的「算法级/语义级豁免」判断。
2. 下一轮优先做 §7 的「fresh list + slice copy」融合（通用、低风险、−6%~−8% 墙钟），
   再评估栈化大特性。
3. 顺带观察：`count[i] += 1`（887k Ir = 5.4%）与 `perm[i] = first`（443k）是 fannkuch
   剩余最大的单点检查型访问；若做「守卫事实沿支配边传播」的通用 BCE（本 pass 的
   guard 已证 `i<len(perm)`，可沿支配边把后续访问翻 unchecked），单项可再 −1.5~−2.5%，
   属于 BCE 家族的自然扩展。

## 9. 复现

```bash
# 构建（私有目录）
cmake -S . -B build/fann3 -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/fann3 -j24

# fannkuch pin A/B（同一编译器，只切 flag）
PYADAMAS_SHIFT_BCE=0 build/fann3/pyadamas build --rebuild -O2 -o /tmp/fk_off bench/compare/fannkuch.py
build/fann3/pyadamas build --rebuild -O2 -o /tmp/fk_on bench/compare/fannkuch.py
python3 bench/compare/run_compare.py fannkuch --pin --pin-rounds 15

# 指令数
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out /tmp/fk_on
callgrind_annotate --auto=yes /tmp/cg.out | sed -n '/fannkuch.py/,$p'

# 闸门
CHECKALL_SKIP_BUILD=1 PYADAMAS_BIN=$PWD/build/fann3/pyadamas \\
  bash tools/checkall.sh --merge --full --base 9e778380
```

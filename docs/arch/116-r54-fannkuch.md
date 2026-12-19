# R54 fannkuch 残差：fresh-list prologue + copy_range 融合（pa_list_slice_reuse），附带条件读值复用

> 分支：`p424-fann4`（基线 master `821b4887`）。私有构建 `build/fann4`（Release，生成码 -O2）。
> 计时口径：`bench/pinbench.py` pin-min（绑同一空闲核、ABBA 交替、warmup=3、报 min/median），
> 以及 `bench/compare/run_compare.py --pin --pin-rounds 15`（三语言同轮交替）。
> 指令数口径：valgrind callgrind 3.26（`--tool=callgrind`），单次运行 `bench/compare/fannkuch.py`（N=8）。
> 对照：同一编译器只切 `PYADAMAS_FRESH_SLICE`（融合）/ 未改的基线 master `build/lead/pyadamas`。

## 0. 结论

1. **落地（默认开）**：`PYADAMAS_FRESH_SLICE`（默认开；`=0` 时降级器不融合、产物逐字节回退 R32 形态）。
   识别「外层循环里 `dst = []` 的 fresh prologue 与紧随其后的 while 形态 copy_range 同块相邻」，
   把 prologue（`list.new{}` + `rc_temp/rc_temp_take` 簿记对 + 旧值 load/store/dec）连同 copy_range
   一起改写成两次运行时调用：`pa_list_slice_reuse_ok`（判定旧表可原地复用）+ `pa_list_slice_reuse`
   （复用旧表的 data 缓冲一次 memcpy）。可复用时**不再分配/释放任何 list**，等价于 R43 诊断变体里
   「temp 循环外预分配 + 原地覆写」的语义，但完全由运行期 `rc==1` 兜底（无需逃逸分析）。
2. **附带：条件读值复用**（降级器，无独立开关）：`while xs[K] <cmp> C: x = xs[K]`（K 整型常量）
   时条件块已经把 `xs[K]` 算出来，循环体第一条语句原样重读同一个下标 → 直接复用该 vreg。
   fannkuch 的 `while temp[0] != 0: m = temp[0]` 命中，每轮省一次 bounds 检查 + 装载。
3. **fannkuch（callgrind）**：全程序 Ir **15,937,740 → 13,331,325（−2,606,415，−16.35%）**。
   分配 churn（list_new+inline8+copy_range+rc_dec_slow+memcpy 合计 3,472,035）→ **1,616,883
   （−53.4%）**；`temp[0]` 的第二次读 944,424 → 104,936（−88.9%）。
4. **fannkuch（pin A/B，同一编译器只切 flag，三个窗口）**：墙钟 min −7.5% / median −4.5% / −4.6%，
   CPU 时间 min −7.7% / median −5.2% / −5.0%；pa/C++ **1.30→1.24~1.26**（窗口内 min/median 1.239~1.268）。
   **目标 ≤1.2 未达到（负结论）**：Ir −16.4% 只换来墙钟 −5~8%（换算比 ≈1:3），
   瓶颈不在指令数（见 §5 分析：fannkuch 的 flip 循环是分支误预测主导；C++ 侧 Ir 仅 7.27M、墙钟 3.9–4.4ms）。
5. **无回退**：全语料 `asm -O2` **761 文件逐字节比较**（`bench/compare/*` 12 + `bench/realistic/*` 6 +
   `tests/run/*` + `tests/strict/*`）**仅 `bench/compare/fannkuch.py` 变化**，其余 760/761 逐字节相同；
   `PYADAMAS_FRESH_SLICE=0` 时也只有 fannkuch 变（来源是附带的条件读值复用，见 §3）。
6. **闸门**：`checkall --merge --full`（T5）全绿；`runtime/` 有改动 → 追加**全量 ASan 套件**（独立跑，见 §6）。

## 1. 形态与判据

### 1.1 fresh-list prologue 融合（`PYADAMAS_FRESH_SLICE`）

fannkuch 每轮（20,160 次）的形态（降级后 IR，fannkuch_1 的 bb7/bb8）：

```python
while True:
    ...
    if k != 0:
        temp = []                      # fresh prologue
        i = 0
        while i < n:                   # R32 while 形态 copy_range 惯用法
            temp.append(perm[i])
            i += 1
```

```ir
; prologue（assign_to 的 owned list 槽赋值）
%46 = list.new{}                 ; MakeList（空 args）
_   = call.rt pa_rc_temp(%46)    ; 所有权簿记对（净零）
_   = call.rt pa_rc_temp_take(%46)
%47 = load.slot s13
store.slot s13, %46
_   = call.rt pa_rc_dec(%47)
; 紧接着 while 头块 + copyrange.fast 块
%51 = load.slot s1; %52 = load.slot s0; %53 = cmp.lt %51, %52
branch %53, bb8, bb9
bb8: %54 = load.slot s13; %55 = load.slot s6
     _ = call.rt pa_list_copy_range(%54, %55, %51, %52, %56)   ; 每轮 3 次运行时调用
```

融合后的 IR（`freshslice.reuse` / `freshslice.alloc` 两块）：

```ir
%54 = load.slot s13                     ; 旧表
%53 = load.slot s6                      ; src
%56 = call.rt pa_list_slice_reuse_ok(%54, %53, %51, %52, %55)   ; 纯判定
branch %56, freshslice.reuse, freshslice.alloc
freshslice.reuse:
  %57 = call.rt pa_list_slice_reuse(%54, %53, %51, %52, %55)    ; 就地 memcpy，无分配
  store.slot s13, %57 ; store.slot s1, %52 ; jump end
freshslice.alloc:                     ; = 原 prologue + 原条件分支 + copy_range（冷路径）
  list.new{} / rc_temp / rc_temp_take / load / store / rc_dec
  cmp.lt %51, %52 ; branch ... ; copy_range ... ; store.slot s1, %52 ; jump end
```

**运行期判定（`pa_list_slice_reuse_ok`，i5 → i64）**：

- `old != NULL`、`old != src`、**`old->rc == 1`**（全程序只有目标槽持有旧表 —— 调用点马上用同一
  指针覆盖该槽，旧内容没有其它观察者）；
- `old->elem_kind == 0` 且 `old->heap_bits == NULL`（元素全是非堆标量：覆写 len/data 不涉及任何
  引用释放/RC 记账；堆元素或混合种类一律拒绝）；
- `heap == 0 && src->elem_kind == 0`（memcpy 语义合法；unknown 别名可能让静态 list[int] 槽装
  混合表，必须按运行期 kind 收紧）；
- `0 <= lo <= hi <= src->len`（区间合法；非法走 alloc 块，异常时机与批量版逐位一致）；
- `hi - lo <= old->cap`（容量够才复用，否则走 alloc 块）。

**为什么可观测性没问题**：旧表 `rc==1` ⇒ 唯一引用就在目标槽；调用点随后用返回值覆盖该槽
（复用路径返回旧表本身）。元素是 kind 0 非堆标量（无 `__del__`、无出边），就地改写内容
等价于「新建表 → 拷贝 → 释放旧表」这一基线序列的净效果；旧表对象身份不泄漏（唯一引用被覆盖），
所以复用不可观测。GC 侧：kind 0 列表无出边（untracked 模式不进 GC 链；tracked 模式下也只改
标量元素，标记线程不会把机器字当指针）。

**异常安全**：复用路径不分配、不抛异常（判定已保证区间合法）。alloc 块与原 R32 形态逐条一致
（prologue → 条件 → copy_range），越界 IndexError 的抛出点、部分写入进度、槽状态全部不变。
**所有权**：复用路径槽仍持有同一个引用（无 inc/dec）；alloc 路径「新表接管 + 旧表 dec」与基线
逐位一致；函数出口按 `slot_owned` 释放一次。

### 1.2 条件读值复用（降级器，无独立开关）

```python
while temp[0] != 0:      # 条件块：%69 = index.get temp[0]（含 bounds 检查 + 装载）
    m = temp[0]          # 基线：再读一次同一个下标（再来一遍 bounds 检查 + 装载）
```

判据（全部 fail-closed）：条件恰为 `Compare`、单个 `Eq/Ne`、左侧是 `Subscript`、base 是 `Name`、
下标是**整型常量**、两侧静态类型 int/bool、右侧是 int/bool 常量；循环体第一条语句是单目标
`Assign`，其值是与条件**结构相同**的下标读（同 base 名 + 同整型常量下标）。命中时条件块自己发
`index.get`，把 vreg 挂到 `FuncCtx::pending_cond_elem`，循环体第一条语句的赋值直接复用该 vreg；
`stmt()` 返回后立刻清空。下标读是纯操作、中间没有会改 base 的代码，值等价。

## 2. 实现

| 项 | 值 |
|---|---|
| 降级器（融合） | `src/lower/stmt.cpp` 的 `lower_copy_range_while_idiom`（fresh prologue 匹配 + 双块融合，~180 行）；`FreshPrologue`/`find_fresh_list_prologue`/`fresh_slice_enabled` |
| 降级器（条件读值） | 同文件 `lower_while` + `Assign` 分派分支 + `same_simple_elem_read`；`src/lower/func_ctx.h` 两个字段 |
| 运行期 | `runtime/rt_list.c`：`pa_list_slice_reuse_ok` / `pa_list_slice_reuse`（`list_slice_reuse_ok_raw` 单一判据）；`runtime/rt_internal.h` 声明 |
| IR/RtFn | `src/ir/rtfn.def` + `rtfn.h` 两个新条目（i5），`rtfn_names.h` 由 `tools/gen_rtfn.py` 生成 |
| 后端 | `src/backend/call_rt.cpp`：两条并入 `ListCopyRange` 的 i5 编组 |
| 分析对齐 | `src/lower/borrow_classify.cpp`（ok=Pure / reuse=ListMut）、`src/opt/shape_inert.cpp`（reuse=容器修改）、`src/opt/intloop_bce_guard.cpp`（R53 kind0 证明：reuse 结果视为 kind0 创建、两入口的容器实参位不改种类 —— **否则 temp/perm 的 kind0 证明失效，dual-IV/shift BCE 会各退一条运行期 kind 守卫，实测 +726k Ir**） |
| 开关 | `PYADAMAS_FRESH_SLICE`（默认开；`=0` 不融合）；已进 `src/driver/build_cache.cpp` 缓存键与 `tools/config_registry.def` |

## 3. 代码变化（asm 对照）

fannkuch 热路径（`freshslice.reuse` 块，每轮 1 次判定 + 1 次复用 + 1 次条件跳转）：

```asm
# %56 = call.rt pa_list_slice_reuse_ok(...)
movq 456(%rsp), %rdi / movq 440(%rsp), %rsi / movq 448(%rsp), %rdx
movq 256(%rsp), %rcx / movq $0, %r8
call pa_list_slice_reuse_ok
cmpq $0, 464(%rsp)
je .Lf1_b9                       ; 冷：alloc 块
call pa_list_slice_reuse         ; 热：memcpy(old->data, src->data+lo, 8*8) + old->len = 8
movq %rax, 168(%rsp)             ; store.slot temp
```

```asm
; 基线每轮：3 次调用（list.new / copy_range / rc_dec）+ 旧值 load/store/dec
; list_new 55 Ir（含 inline8 分配 21）+ copy_range 64（含 memcpy 12）+ rc_dec_slow 53 = 172 Ir/轮
; R54：reuse_ok 31 + reuse 37 + memcpy 12 = 80 Ir/轮 + 跳转/装载 glue（≈96/轮）
```

## 4. 测量

### 4.1 callgrind（单次运行，Ir）

| 指标 | baseline | +R54 | 变化 |
|---|---|---|---|
| 全程序 Ir | 15,937,740 | **13,331,325** | **−2,606,415（−16.35%）** |
| `fannkuch_1` | 12,211,905 | 11,416,879 | −795,026（−6.51%） |
| 分配 churn 合计 | 3,472,035 | 1,616,883 | **−1,855,152（−53.4%）** |
| `pa_list_slice_reuse_ok` | — | 624,939（20,160 次，31.0/次） | — |
| `pa_list_slice_reuse` | — | 745,883（20,159 次，37.0/次） | — |
| `pa_list_new` / `pa_list_inline8_alloc_fast` | 685,512 / 423,422 | 1,675 / 0（仅首轮 + 入口两个表） | −1,107,259 |
| `pa_list_copy_range` / `pa_rc_dec_slow` | 1,048,320 / 1,068,720 | 约 0 / 0 | −2,117,040 |
| `memcpy`（avx2） | 246,061 | 246,061 | 0（copy_range 的 memcpy 平移到 reuse） |
| 行 `temp = []`（含 3 次调用） | 2,540,458 | 368 | −2,540,090 |
| 行 `temp.append(perm[i])`（含 churn 调用） | 1,431,360 | 2,076,472 | +645,112（原来是 3 次调用，现在是 reuse 家族的 2 次 + glue） |
| 行 `while temp[0] != 0` + `m = temp[0]` | 1,146,024 + 944,424 | 1,271,120 + 104,936 | **−714,392**（条件读值复用） |
| 行 `while i < m`（dual-IV BCE 内层） | 1,819,846 | 1,819,846 | 0（kind0 证明恢复后无守卫） |
| 行 `while j < i`（shift BCE） | 691,647 | 691,647 | 0（同上） |

> 修复过程记录：首版把 R53 的 kind0 静态证明打破（`temp`/`perm` 的新消费者未登记），
> dual-IV/shift BCE 各退一条入口 kind 守卫，实测 `while i < m` +524,680、`while j < i` +201,595；
> 在 `il_kind0_slots` 登记两条新 RtFn 后恢复（上表 Ir 为修复后数字）。

### 4.2 fannkuch pin A/B（同一编译器，`PYADAMAS_FRESH_SLICE=0` vs 默认）

| 窗口 | 负载(起) | 轮数 | 口径 | off | on | Δ |
|---|---|---|---|---|---|---|
| W1（3-lang ABBA） | 8.9 | 21 | wall median | 5.990 | 5.618 | **−6.2%** |
| W1 | | | cpu median | 5.645 | 5.264 | −6.7% |
| W2（2-lang ABBA） | 7.4 | 41 | wall min / median | 4.741 / 5.490 | 4.386 / 5.243 | **−7.5% / −4.5%** |
| W2 | | | cpu min / median | 4.383 / 5.126 | 4.046 / 4.858 | −7.7% / −5.2% |
| W3（3-lang ABBA） | 7.1 | 41 | wall min / median | 5.227 / 5.756 | 4.813 / 5.492 | **−7.9% / −4.6%** |
| W3 | | | cpu min / median | 4.835 / 5.402 | 4.463 / 5.134 | −7.7% / −5.0% |

### 4.3 pa/C++ 比值（同窗口三语言 pin）

| 窗口 | pa off | pa on | C++ | off/cpp | **on/cpp** |
|---|---|---|---|---|---|
| W3 wall min | 5.227 | 4.813 | 3.878 | 1.348 | **1.241** |
| W3 wall median | 5.756 | 5.492 | 4.434 | 1.298 | **1.239** |
| W3 cpu min | 4.835 | 4.463 | 3.520 | 1.373 | 1.268 |
| W3 cpu median | 5.402 | 5.134 | 4.078 | 1.325 | 1.259 |
| W1 wall median | — | 5.618 | 4.496 | — | 1.250 |
| `run_compare --pin --pin-rounds 15` | — | 5.272 | 4.185 | — | 1.260（median 1.229）|

**判定（负）**：目标「pa/C++ ≤1.2 稳定」**未达到**，三窗口落在 **1.24–1.26**（基线 1.30–1.35）。
原因（§5）：Ir 口径 −16.35% 只兑现 −5~8% 墙钟（≈1:3），该基准墙钟由 flip 循环的数据依赖分支
（`while temp[0] != 0` / 变长内层循环）的误预测主导，指令数不是瓶颈。

## 5. 负结论与瓶颈分析

1. **Ir→墙钟换算比 ≈1:3**：本轮新增的 −1.86M churn Ir 与 −0.71M 条件读值 Ir 都是「池化分配/释放」
   与「一次 bounds 检查」这类 L1 热、可与其它 uop 重叠的工作；而基线 fannkuch 的 Ir 是 15.94M、
   C++ 只有 7.27M，墙钟却只差 25%：说明两者共享一个 ≈4ms 的非指令数瓶颈。逐翻转的
   `while temp[0] != 0`（104,936 次）与变长内层循环出口（104,936 次）是典型不可预测分支，
   每次误预测 ≈15–20 周期，两次/翻转 ≈2M 周期 ≈1ms。
2. **R43 诊断变体与本轮口径一致**：R43 的「temp 循环外预分配 + 原地覆写」变体（去掉全部
   分配/拷贝/释放 churn，−24% Ir）实测墙钟 −5.5%；本轮用完全通用的运行期复用拿到同一量级
   的 churn 消失，墙钟 −5~8% —— 结论稳定。
3. **想稳定到 1.2 需要结构性优化**（要素级 BCE + 可选/预测友好布局），不是再做 churn 类 Ir 优化：
   - `temp[0]` 的两次读已复用一次；剩余 `while temp[0] != 0` 的每次读仍付 len 检查 + data 装载
     （~11 Ir），C++ 是 3–4 条。若能把「temp 非空」证明传播到该循环（例如 copy_range 后
     `n>0` 事实沿支配边传播，做成通用 BCE 事实传播），省 ~8 Ir/翻转 ≈0.8M Ir，但按 1:3 兑换仅
     ~1% 墙钟，仍不足以到 1.2。
   - 真正的墙钟杠杆是分支：把 `while temp[0] != 0` 的循环改成「先算 flips 再统一记账」或
     数据依赖分支的软件预取/展开，属于跨轮次的结构性研究。
4. **建议**：本轮按「Ir 大幅改善 + 无回退 + 默认开」交付；`pa/C++ ≤1.2` 目标留给下一轮的
   分支/BCE 方向（fannkuch 已从 1.28→1.24~1.26，12 基准里仍是最差的一个）。

## 6. 闸门与无回退

| 项 | 结果 |
|---|---|
| `checkall --merge --full`（T5，私有构建 `CHECKALL_SKIP_BUILD=1 PYADAMAS_BIN=build/fann4/pyadamas --base 821b4887`） | 见 §6.1 |
| 全量 ASan 套件（`runtime/` 有改动，独立跑） | 见 §6.1 |
| 全语料 asm 逐字节对比（761 文件：12 基准 + realistic 6 + tests/run + tests/strict） | **仅 `bench/compare/fannkuch.py` 变化**（760/761 相同） |
| `PYADAMAS_FRESH_SLICE=0` vs 基线 | 仅 fannkuch 仍变（来源=条件读值复用，非本 flag）；其余 760/761 逐字节相同 |
| fannkuch 运行等价 | `-O2` 产物输出 `-104936\n22`（与 CPython/基线一致；on/off 两形态均验） |
| 12 基准 + realistic 无回退 | asm 逐字节相同 ⇒ 代码生成零变化（fannkuch 除外，其墙钟方向为改善） |

### 6.1 实跑记录

T5（2026-12-12 本地私有构建，loadavg 6–11）：

| 项 | 结果 |
|---|---|
| 测试套件 | **PASS** 814 ran ok / 0 失败（61.9s） |
| difftest（全量） | **PASS** 744 用例 / 0 不一致（26.9s） |
| check_size / binary_size / win64 / mn_skeleton | PASS；avx512_vect SKIP（本机 perf 不可用） |
| netbench（T5） | PASS（A/B M=1,4,8 ×7 + 缩放 + 稳定性 120/120；52.9s） |
| T4 自举 AST / CHECK | PASS 740/740、878/878 |
| T4 自举 canonical | **PASS 417/417**（ir_ok=417、429,343 行 asm；104.0s） |
| T4 自举 e2e / io | PASS 36+26 / 10+10+10+3+10 |
| T4-FIXPOINT | **PASS**（148.7s；P1==P2 2,745,549 行逐字节、stage2==stage3、行为等价 43/48） |
| cache_key | PASS（54.6s） |
| bench-12x4 | PASS 48/48 逐字节一致 |
| T5-PIN realistic | PASS（37.2s） |
| **TOTAL** | **11:51.72，结果：全部通过（EXIT 0）** |

全量 ASan 套件（`runtime/` 改动，独立跑；`PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8`）：**EXIT 0**（969 行日志，含 module/例外/CFI/GC 组，无 ASan 报告）。

> 注：T5 跑在提交前的构建上；提交前仅删掉了一处调试期 `fprintf`（只在 panic 路径触发，
> 语义中性）。最终构建重建后复跑了 fannkuch（on/off 输出一致）与测试套件 + difftest（744/0）。

## 7. 逃逸/栈化预研更新

R53 §7 的估算是「栈化整表（逃逸分析 + 栈对象表示）≈ −8~12% 墙钟」。本轮把「fresh list + 整段拷贝」
的分配/释放 churn 完全去掉后，**该估算的增量收益大幅缩水**：

- temp 的分配/释放从 20,160 次降到 1 次（首轮 alloc），池化分配/释放已不在热路径；
- 栈化还能省下的只有：复用路径的两次运行时调用 + 分支（reuse_ok 31 + reuse 37 + 跳转/装载 glue
  ≈ 96 Ir/轮 ≈ 1.9M Ir，实测墙钟占比约 1.5~2%（按 1:3 换算）），再加上不复用时的内存搬运
  （memcpy 12 Ir/轮，栈化也省不掉）；
- 所以栈化（2–4 人日）当前预估增量约 **−1.5~2.5% 墙钟**，ROI 明显低于 R53 的估算；
  **建议不做**，除非后续有别的基准需要通用栈化。
- 若只为 fannkuch 再挤 1~2%，更便宜的方向是「把 reuse_ok + reuse 合成单次调用」
  （把判定结果编码进返回值，IR 侧多一次指针判空分支）≈ 0.5 人日；本轮未做，因为收益已低于
  噪声，且会引入「指针值当整数比较」的 IR 类型约定。

## 8. 复现

```bash
# 构建（私有目录）
cmake -S . -B build/fann4 -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/fann4 -j16

# fannkuch pin A/B（同一编译器只切 flag；也可用 bench/pinbench.measure_case 做 ABBA）
PYADAMAS_FRESH_SLICE=0 build/fann4/pyadamas build --rebuild -O2 -o /tmp/fk_off bench/compare/fannkuch.py
build/fann4/pyadamas build --rebuild -O2 -o /tmp/fk_on  bench/compare/fannkuch.py
python3 - <<'EOF'
import sys; sys.path.insert(0,'bench'); import pinbench
cpu = pinbench.pick_cpu('')
r = pinbench.measure_case('fkAB', {'off':['/tmp/fk_off'], 'on':['/tmp/fk_on']}, cpu, rounds=41, warmup=3)
print(r['stats']); print(r['cpu_stats'])
EOF

# 三语言（pa/C++ 口径）
PYADAMAS_BIN=$PWD/build/fann4/pyadamas python3 bench/compare/run_compare.py --pin --pin-rounds 15 fannkuch

# 指令数
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out /tmp/fk_on
callgrind_annotate --auto=yes /tmp/cg.out | sed -n '/fannkuch.py/,$p'

# 闸门（T5）+ 全量 ASan（runtime 改动）
CHECKALL_SKIP_BUILD=1 PYADAMAS_BIN=$PWD/build/fann4/pyadamas bash tools/checkall.sh --merge --full --base 821b4887
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/fann4 build/fann4/pyadamas
```

## 9. 未验证 / 风险

- **`rc==1` 复用是有语义前提的**：依赖「RC 计数正确 + 目标槽是唯一持有者」。若将来某 pass 出错
  删掉应保留的 inc（使 rc 假性为 1），生成码会静默错值。按项目约定这类错误由 difftest（-O0 vs -O2）+
  全量 ASan 兜底；本轮两者均绿。
- **tag/nanbox 模式**：`PYADAMAS_TYPE_TAGS`/`PYADAMAS_NANBOX` 下 list 元素表示未变（kind0 标量），
  融合逻辑不依赖 tag；但本轮**未在 tag 模式下专门跑** fannkuch。
- **生成器/协程**：融合要求 `!fn.is_generator` 且 prologue 在循环体内；生成器路径不命中（fail-closed）。
- **内联**：若命中融合的函数被内联进调用方，本融合已把 prologue 删除、槽 s 只通过普通
  load/store 使用（未取地址），内联的重映射照旧；本轮 corpus 里没有命中融合的被内联函数，未专门覆盖。
- **`PYADAMAS_FRESH_SLICE=0` 不是完全回退**：条件读值复用是本轮另一处无独立开关的降级器优化，
  关 flag 后 fannkuch 的 asm 仍与基线不同（但语义等价，difftest/套件覆盖）。
- **条件读值复用**只匹配 `Compare(单 op Eq/Ne)(Subscript(Name, 整型常量), int/bool 常量)` 的窄形态；
  未匹配形态不受影响。

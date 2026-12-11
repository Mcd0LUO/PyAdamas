# R55 fannkuch 残差：fresh-slice 融合单调用化（`pa_list_slice_reuse_do`）

> 分支：`p425-fann5`（基线 master `90c217d5`）。私有构建 `build/fann5`（Release，生成码 -O2）。
> 计时口径：`bench/pinbench.py` pin-min（绑同一空闲核、ABBA 交替、warmup=3、报 min/median），
> 以及 `bench/compare/run_compare.py --pin --pin-rounds 15`（三语言同轮交替）。
> 指令数口径：valgrind callgrind 3.26；分支口径：cachegrind `--branch-sim=yes --cache-sim=no`。
> 对照：同一棵源树里只换编译器（新 `build/fann5/pyadamas` vs 基线 `build/lead/pyadamas`），
> 同一 `rt.o` 链接的差分变体用于归因（§4）。

## 0. 结论

1. **落地（默认开，沿用 `PYADAMAS_FRESH_SLICE` 开关）**：R54 的
   `pa_list_slice_reuse_ok` + `pa_list_slice_reuse` 两个运行时入口合并成**单次调用**
   `pa_list_slice_reuse_do(old, src, lo, hi, heap)`：判定 + 就地 memcpy + 写 len 全在一次
   调用内完成，可复用返回旧表指针（非 0），不可复用返回 0 走原分配块（异常时机与 R54 alloc
   块逐位一致）。复用路径**不再写回目标槽**（槽里本来就指向同一张表），并消除旧表 vreg
   跨调用的活跃区间 —— 带写回版本实测会让热 flip 循环多出寄存器溢出（callgrind 中
   caller 反而 +343k Ir，净收益只剩 0.75%），去掉写回后净收益恢复到 −5.29% Ir。
2. **fannkuch callgrind**：全程序 Ir **13,331,401 → 12,625,831（−705,570，−5.29%）**。
   其中 reuse 家族运行时调用 **1,612,730 → 1,169,231（−443,499，−27.5%）**
   （31+49 = 80 Ir/轮 → 58 Ir/轮，20,160 轮）；caller `fannkuch_1` **11,416,879 →
   11,154,808（−262,071）**。
3. **分支数据（cachegrind 分支模拟）**：分支 **2,139,771 → 2,079,294（−60,477，−2.83%）**；
   误预测 **185,789 → 185,787（不变）**、误预测率 8.7→8.9%。**本轮收益全部来自指令数/调用数，
   不是误预测** —— 与 R54 的「flip 分支主导」假设并不矛盾：那两处误预测本轮一条都没动（见 §4.3）。
4. **pin A/B（同一编译器，两窗口 31/41 轮）**：墙钟 min **−2.9% / −4.3%**、median **−2.8% / −3.2%**；
   CPU 时间 min **−2.0% / −4.8%**、median **−2.8% / −3.3%**（明细见 §3.3）。
5. **pa/C++：约 1.22 → 1.20**。同窗口三实现 ABBA（基线 pa / 新 pa / g++ -O2 交替 41 轮）：
   1.235–1.256 → **1.198–1.212（相对 −3.0~−3.5%）**；`run_compare --pin --pin-rounds 15`
   两窗口 1.18 / 1.21（该口径本机抖动 ±0.05，单窗口不可作判据，见 §3.4）。
   **目标 ≤1.15 未达成（负结论）**：剩余墙钟由 flip 内层（`while i < m`）
   与 `while temp[0] != 0` 的数据依赖分支主导，C++ 侧同两处也有 57.0k + 17.2k 误预测，
   而 pa 是 81.7k + 19.8k（cachegrind 逐行），且这两处的循环结构由算法本身决定、无可静态化
   的 trip count；继续压 Ir 的兑换比仍 ≈1:3（见 §5）。
6. **无回退**：全语料 `asm -O2` **792 文件逐字节比较**（12 基准 + realistic 6 + tests/run +
   tests/strict）**仅 `bench/compare/fannkuch.py` 变化**，其余 791/792 逐字节相同；
   `PYADAMAS_FRESH_SLICE=0` 时 fannkuch 产物与基线**逐字节相同**（融合关闭路径未改）。
7. **闸门**：`checkall --merge --full`（T5）+ 全量 ASan（`runtime/` 有改动）结果见 §6。

## 1. 形态与判据

R54 的融合（fannkuch `bb7`，外层循环每轮）在 IR 里是两次运行时调用：

```ir
; R54(基线) —— prologue 已删
%54 = load.slot s13                        ; old = temp（上一轮的表）
%53 = load.slot s6                         ; src = perm
%56 = call.rt pa_list_slice_reuse_ok(%54, %53, %51, %52, %55)   ; 纯判定
branch %56, freshslice.reuse, freshslice.alloc
freshslice.reuse:
  %57 = call.rt pa_list_slice_reuse(%54, %53, %51, %52, %55)    ; 再查契约 + memcpy
  store.slot s13, %57                      ; 写回槽（写的是 %54 本身）
  store.slot s1, %52                       ; i = n
  jump end
freshslice.alloc:  原 prologue（list.new + rc_temp/take + load/store/dec）+ 条件 + copy_range
```

R55 合并成一次调用，且复用分支不再写槽：

```ir
%54 = load.slot s13                        ; old = temp
%53 = load.slot s6                         ; src = perm
%56 = call.rt pa_list_slice_reuse_do(%54, %53, %51, %52, %55)   ; 判定 + memcpy + 返回旧表/0
branch %56, freshslice.reuse, freshslice.alloc
freshslice.reuse:
  store.slot s1, %52                       ; i = n（temp 槽不动：仍是同一张表）
  jump end
freshslice.alloc:  与 R54 逐条一致
```

生成的热路径（`-O2`）：

```asm
; R54：两次调用 + 两次 5 实参搬用 + 两次返回值落栈
movq 168(%rsp), %rax ; movq %rax, 456(%rsp)     ; old
movq 112(%rsp), %rax ; movq %rax, 440(%rsp)     ; src
movq 456(%rsp), %rdi ; movq 440(%rsp), %rsi ; movq 448(%rsp), %rdx
movq 256(%rsp), %rcx ; movq $0, %r8
call pa_list_slice_reuse_ok
cmpq $0, 464(%rsp) ; je .Lf1_b9
movq 456(%rsp), %rdi ; ...（同样 5 条实参搬用）...
call pa_list_slice_reuse
movq %rax, 168(%rsp) ; movq 256(%rsp), %r13     ; store slot + i=n
; R55：一次调用 + 一条分支 + 一条 store
movq 168(%rsp), %rdi ; movq 112(%rsp), %rsi ; movq 448(%rsp), %rdx
movq 256(%rsp), %rcx ; movq $0, %r8
call pa_list_slice_reuse_do
movq %rax, 464(%rsp) ; cmpq $0, 464(%rsp) ; je .Lf1_b9
movq 256(%rsp), %r13                            ; i = n
```

运行期 `pa_list_slice_reuse_do`（`runtime/rt_list.c`）：

```c
int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap) {
    if (!list_slice_reuse_ok_raw(old, src, lo, hi, heap)) return 0;
    int64_t n = hi - lo;
    if (n > 0) memcpy(old->data, src->data + lo, (size_t)n * sizeof(int64_t));
    old->len = n;
    return (int64_t)(uintptr_t)old;   /* 非 0 = 已复用（返回值仅供分支用） */
}
```

判据与 R54 完全同源（`list_slice_reuse_ok_raw` 一行未改）：`old` 非空、`old != src`、
`((PyAdamasRc*)old - 1)->rc == 1`（唯一持有者）、`old->elem_kind == 0`、
`old->heap_bits == NULL`、`heap == 0`、`src->elem_kind == 0`、`0 <= lo <= hi <= src->len`、
`hi - lo <= old->cap`。任一不满足返回 0，生成码走 alloc 块（与 R54 逐位一致）。

## 2. 实现

| 项 | 值 |
|---|---|
| 降级器 | `src/lower/stmt.cpp` 的 `lower_copy_range_while_idiom` 融合发射段（复用分支改为只写循环变量终值，删掉强制写槽） |
| 运行期 | `runtime/rt_list.c`：`pa_list_slice_reuse_do`（合并 R54 的 `pa_list_slice_reuse_ok` + `pa_list_slice_reuse`）；`runtime/rt_internal.h` 声明 |
| IR/RtFn | `src/ir/rtfn.def`（单条 i5）、`src/ir/rtfn.h` 枚举注释、`src/ir/rtfn_names.h` 由 `tools/gen_rtfn.py` 重生成 |
| 后端 | `src/backend/call_rt.cpp`：并入 `ListCopyRange` 的 i5 编组 |
| 分析对齐 | `src/lower/borrow_classify.cpp`（ListMut）、`src/opt/shape_inert.cpp`（容器修改）、`src/opt/intloop_bce_guard.cpp`（kind0：结果恒为 kind0 表、两容器实参位不改种类） |
| 开关 | `PYADAMAS_FRESH_SLICE`（默认开；`=0` 时融合不发射，产物逐字节回退 R32 形态）；`tools/config_registry.def` 说明同步 |

## 3. 测量

### 3.1 callgrind（Ir，单次运行 N=8）

| 指标 | 基线 `90c217d5` | +R55 | 变化 |
|---|---|---|---|
| 全程序 Ir | 13,331,401 | **12,625,831** | **−705,570（−5.29%）** |
| `fannkuch_1` | 11,416,879 | 11,154,808 | −262,071（−2.30%） |
| `pa_list_slice_reuse_ok` | 624,939（20,160 次，31.0/次） | — | 删除 |
| `pa_list_slice_reuse` | 987,791（20,159 次，49.0/次） | — | 删除 |
| `pa_list_slice_reuse_do` | — | 1,169,231（20,160 次，58.0/次） | 净 −443,499（−27.5%） |
| 其余全部（其余运行时 + libc 启动等） | 301,792 | 301,792 | 0（逐项恒等） |

> 注：58.0 Ir/次里 ~30 条是 `memcpy` 小尺寸分支 + 判定链；R54 的 80 Ir/次是「一次判定 +
> 一次二次调用 + 重复契约检查」。合并后调用点不再为第二次调用重搬 5 个实参、不复用返回值，
> 且复用分支不写槽。

### 3.2 分支（cachegrind --branch-sim=yes）

| 指标 | 基线 | +R55 | 变化 |
|---|---|---|---|
| 分支总数 | 2,139,771 | 2,079,294 | −60,477（−2.83%） |
| 条件分支 | 2,118,302 | 2,057,825 | −60,477 |
| 误预测 | 185,789 | 185,787 | **0（不变）** |
| 误预测率 | 8.7% | 8.9% | — |

### 3.3 pin A/B（同一编译器产物，ABBA，warmup=3）

| 窗口 | 轮数 | 负载 | 口径 | 基线 | +R55 | Δ |
|---|---|---|---|---|---|---|
| W4 | 31 | 4.5 | wall min / median | 5.152 / 5.427 ms | 5.004 / 5.277 ms | **−2.9% / −2.8%** |
| W4 | | | cpu min / median | 4.756 / 5.057 ms | 4.662 / 4.914 ms | −2.0% / −2.8% |
| W5 | 41 | 4.5 | wall min / median | 5.149 / 5.396 ms | 4.928 / 5.224 ms | **−4.3% / −3.2%** |
| W5 | | | cpu min / median | 4.807 / 5.038 ms | 4.577 / 4.874 ms | **−4.8% / −3.3%** |

> 另有两个「带写回」中间版本窗口（W1 31 轮、W2 41 轮）：wall min −0.8%/−0.7%、median
> −2.7%/−1.8%、cpu min −0.4%/−1.1%、median −3.7%/−1.7% —— 保留用于说明「删写回」这一步
> 本身值 ~2% 墙钟（写回版净 Ir 只 −0.75%，见 §0.1）。

### 3.4 pa/C++（三语言同轮 pin）

| 窗口 | 基线（master 90c217d5） | +R55 | Δ |
|---|---|---|---|
| 同窗口三实现 ABBA（41 轮，同一 pin 核，g++ -O2 产物）wall min | 1.235 | **1.198** | −3.0% |
| 同窗口三实现 ABBA wall median | 1.256 | **1.212** | −3.5% |
| 同窗口三实现 ABBA cpu min | 1.269 | **1.226** | −3.4% |
| 同窗口三实现 ABBA cpu median | 1.279 | **1.236** | −3.4% |
| `run_compare --pin --pin-rounds 15`（两个窗口） | 1.22 | 1.18 / 1.21 | — |

> **口径说明**：`run_compare` 的 pa/C++ 点估计在本机（多代理并行、loadavg 4.5–13、cpuset 24 核）
> 抖动 ±0.05 以上（同一编译器两个窗口可到 1.07 / 1.26），单窗口不宜单独作判据；上表的同窗口
> 三实现 ABBA（基线 pa、新 pa、g++ 三者交替测）才是本轮的可靠结论：**相对改善 −3.0~−3.5%，
> 落在 1.20 左右**（初始基线窗口 1.22）。无论取哪个口径，**都未达 ≤1.15**。

复现（同一命令、同一 pin 核）：

```bash
PYADAMAS_BIN=$PWD/build/fann5/pyadamas python3 bench/compare/run_compare.py --pin --pin-rounds 15 fannkuch
```

## 4. 诊断实验（数据支撑，失败方向也记录）

### 4.1 逐行误预测对照（cachegrind，pa vs g++ -O2 -g 同算法）

| 行 | pa 分支 / 误预测 | C++ 分支 / 误预测 | 结论 |
|---|---|---|---|
| `if k != 0` | 40,320 / **20,159** | 40,320 / 6 | 模型相关：pa 的额外偏向分支污染全局历史 |
| `while temp[0] != 0` | 250,192 / 19,841 | 104,936 / 17,168 | 条件读含 bounds 分支（2 分支/次）；误预测同量级 |
| `while i < m`（flip 内层） | 431,722 / **81,658** | 326,786 / 57,035 | 主要误预测源；trip count 数据依赖，双方都躲不掉 |
| `if count[i] < i` | 138,560 / **30,572** | 69,280 / 8,826 | pa 每次 2 分支（含 count[i] bounds） |
| `while j < i`（前缀移位） | 149,911 / **28,966** | 0 / 0 | g++ 侧 N=8 常量 + 向量化后零分支 |
| 合计（全程序，含 libc 启动） | 2,139,771 / 185,789 | 1,067,257 / 96,307 | pa 分支数 ≈2×、误预测 ≈1.9× |
| 其中 fannkuch 函数内 | 1,740,216 / 181,291 | 590,444 / 83,052 | 2.95× / 2.18× |

> 结论：pa 的分支数接近 C++ 的 2 倍，来自 ①逐次 list 读写的 bounds 分支（C++ 的
> `std::vector` 在 N=8 常量内联后全部消除）、②`if k != 0` / `if count[i] < i` 这类相关分支在
> cachegrind 的全局历史模型下命中率差（C++ 侧几乎全对）。真实硬件（TAGE）上这类污染更轻，
> 所以本轮不追这个方向；**可安全追的只有「去掉一条分支的整段工作」**，见 4.2。

### 4.2 变体 A（判负）：`while j < i: a[j]=a[j+1]` 改 memmove

手工把 hot 移位循环替换成 `memmove(perm->data, perm->data+1, 8*i)`（诊断变体，非通用 pass）：

| 变体 | wall min | median | cpu min | median |
|---|---|---|---|---|
| 基线（同链接重建） | 5.184 | 5.456 | 4.832 | 5.100 |
| memmove 变体 | 5.312 | 5.514 | 4.956 | 5.149 |

**−2.5% 回退**：平均 trip count 3.4 的循环换成 glibc memmove 的 PLT/IFUNC + 尺寸分支，
比原来 150k 分支（其中 29k 误预测）更贵。**该方向不做**。

### 4.3 变体 B（上限估计）：fresh-slice 整段换成一次裸 memcpy

手工把 reuse_ok + reuse 换成 `memcpy(temp->data, perm->data, 8*n)`（跳过全部判定、假设 temp 已分配）：

| 变体 | wall min | median | cpu min | median |
|---|---|---|---|---|
| 基线（同链接重建） | 5.126 | 5.522 | 4.772 | 5.178 |
| 单 memcpy（上限） | 4.957 | 5.309 | 4.594 | 4.945 |

**−3.3% / −3.9%** —— 这就是「单调用化」的上限。真实实现保留判定链后拿到 −2.8~−4.0%，
与上限的差值 ≈ 判定链的 15~20 Ir/轮。

## 5. 负结论与残余瓶颈

1. **目标 `pa/C++ ≤1.15` 未达成（1.18）**。本轮把 R54 留下的最后一次「纯 overhead」清掉后，
   fannkuch 的 Ir 已从 R53 基线 15.94M 降到 12.63M（−20.8%，其中 R54 −16.35% + 本轮 −5.29%），
   但 pa/C++ 只从 R53 的 1.30~1.34 / R54 的 1.22 降到 1.18（R53→本轮墙钟约 −9~12%）。
   Ir→墙钟兑换比 ≈1:2.8，与 R54 观察一致：剩下的 Ir 是池化分配/调用/边界检查这类可与其它
   uop 重叠的工作。
2. **剩余最大两项都在算法的数据依赖上**：
   - `while i < m`（flip 内层，1.82M Ir / 15.4%、81.7k 误预测 / 44%）：trip count = m/2、
     m = temp[0] 由排列决定，无条件可静态化；其入口守卫 `m < len(temp)` 每 flip 一次（~7 Ir
     ≈ 735k Ir），要省掉必须证明「temp 元素恒 < len」——这需要把「temp 是 perm 的拷贝、perm 是
     0..n-1 的排列」这类值域事实传播进来，属于跨轮次的结构性分析（不是本轮的 BCE 事实传播）。
   - `while temp[0] != 0` 条件（1.27M Ir / 10.1%、19.8k 误预测）：已有 R54 的条件读值复用；
     剩余是每次 1 条 bounds 分支 + len/data 两次装载（~10 Ir/次 × 125,096 次）。理论上可把
     「列表长度在循环内不变」做成通用 LICM/BCE 事实，但按 1:2.8 兑换 ≈ −1% 墙钟，仍不够。
3. **方向判断**：fannkuch 与 C++ 的差距中，「分支数 2×」占大头但它依赖 bounds 分支的逐次
   消除（需要值域/长度事实传播）或 N=8 常量传播（本基准的 `N=8` 没能传进 `fannkuch(n)` 的形参）。
   建议下一轮若继续这个基准，优先做「list 长度不变量 + 循环内下标范围事实」的通用 BCE 传播，
   而不是再做 churn/调用类 Ir 优化（这类空间已基本用尽：分配 churn 3.47M→0，reuse 家族只剩
   1.17M Ir 且其中 ~30 条/次是 memcpy）。

## 6. 闸门与无回退

| 项 | 结果 |
|---|---|
| `checkall --merge --full`（T5） | **全绿，TOTAL 13:07.41**（817 套件 / 747 difftest / canonical 417/417 / fixedpoint P1==P2 / bench-12x4 48/48 / pin-realistic PASS，明细见 6.1） |
| 全量 ASan 套件（`runtime/` 改动，独立跑） | **EXIT 0**（817 ran ok / 0 失败，无 ASan/LSan 报告） |
| 全语料 asm 逐字节（792 文件：12 基准 + realistic 6 + tests/run + tests/strict） | **仅 `bench/compare/fannkuch.py` 变化（791/792 相同）** |
| `PYADAMAS_FRESH_SLICE=0` vs 基线 | **逐字节相同**（融合关闭时降级路径未改） |
| fannkuch 运行等价 | `-O2` 产物 `-104936\n22`，与 CPython/基线一致 |
| 12 基准 + realistic 无回退 | asm 逐字节相同 ⇒ 代码生成零变化（fannkuch 除外，方向为改善） |

### 6.1 实跑记录

T5（2026-12-12 本地私有构建，loadavg 4.5–13 多代理并行）：

| 项 | 结果 |
|---|---|
| 测试套件 | **PASS** 817 ran ok / 0 失败（52.2s） |
| difftest（全量） | **PASS** 747 用例 / 0 不一致（23.4s） |
| check_size / binary_size / win64 / mn_skeleton | PASS；avx512_vect SKIP（本机 perf 不可用） |
| netbench（T5） | PASS（A/B M=1,4,8 ×7 + 缩放 ×10 + 稳定性 119/120，2:52.9） |
| T4 自举 AST / CHECK | PASS 743/743、881/881 |
| T4 自举 canonical | **PASS 417/417**（ir_ok=417、429,343 行 asm） |
| T4 自举 e2e / io | PASS 36+26 / 10+10+10+3+10 |
| T4-FIXPOINT | **PASS**（2:28.6；P1==P2 2,745,549 行逐字节、stage2==stage3、行为等价 43/48） |
| cache_key | PASS（54.6s） |
| bench-12x4 | PASS 48/48 逐字节一致 |
| T5-PIN realistic | PASS（37.3s） |
| **TOTAL** | **13:07.41，结果：全部通过（EXIT 0）** |

全量 ASan 套件（`runtime/` 改动，独立跑；`PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16`）：**EXIT 0** —— 817 ran ok / 0 失败，日志 1,012 行无任何 `AddressSanitizer`/`LeakSanitizer` 报告。

## 7. 复现

```bash
# 构建（私有目录）
cmake -S . -B build/fann5 -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/fann5 -j16

# fannkuch pin A/B（同一编译器 vs 基线产物）
build/fann5/pyadamas build --rebuild -O2 -o /tmp/fk_new bench/compare/fannkuch.py
/src/luo-proj/pyadamas/build/lead/pyadamas build --rebuild -O2 -o /tmp/fk_lead bench/compare/fannkuch.py
python3 - <<'EOF'
import sys; sys.path.insert(0,'bench'); import pinbench
cpu = pinbench.pick_cpu('')
r = pinbench.measure_case('fkAB', {'lead':['/tmp/fk_lead'], 'new':['/tmp/fk_new']}, cpu, rounds=41, warmup=3)
print(r['stats']); print(r['cpu_stats'])
EOF

# 三语言（pa/C++ 口径）
PYADAMAS_BIN=$PWD/build/fann5/pyadamas python3 bench/compare/run_compare.py --pin --pin-rounds 15 fannkuch

# 指令数 / 分支
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out /tmp/fk_new
valgrind --tool=cachegrind --branch-sim=yes --cache-sim=no --cachegrind-out-file=/tmp/cgb.out /tmp/fk_new

# 闸门（T5，跳过重复构建）+ 全量 ASan（runtime 改动）
CHECKALL_SKIP_BUILD=1 PYADAMAS_BIN=$PWD/build/fann5/pyadamas bash tools/checkall.sh --merge --full --base 90c217d5
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/fann5 build/fann5/pyadamas
```

## 8. 未验证 / 风险

- **复用路径不写槽**依赖「融合点之后、分支之前没有任何指令改写过目标槽」——这是
  `find_fresh_list_prologue` 的既有 fail-closed 判据（prologue 之后本块不得再读写该槽），
  本轮未放松。写回被删掉后，若将来有 pass 在 prologue 与融合点之间插入该槽的写，
  复用路径会读到错误对象；建议后续把「槽未被改写」检查扩展成整个融合块的 must-not-write。
- **`rc == 1` 复用语义前提未变**（唯一持有者 + kind0 非堆标量）；若将来某个 pass 删掉应保留
  的 inc 使 rc 假性为 1，会静默错值。按项目约定由 difftest（-O0 vs -O2）+ 全量 ASan 兜底，
  本轮两者见 §6。
- **异常时机**：复用失败时走 alloc 块（与 R54/基线逐条一致），复用成功路径不抛异常；
  非法区间（`lo < 0` / `hi > src->len`）返回 0 → alloc 块抛 IndexError，时机与基线一致。
- **tag/nanbox 模式**：未在 `PYADAMAS_TYPE_TAGS`/`PYADAMAS_NANBOX` 下专门跑 fannkuch；
  融合只依赖 kind0 标量表示，两种模式下 list 元素表示未变。

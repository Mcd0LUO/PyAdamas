# B2：唯一持有者 list 的后缀原地收缩（0.849）

> 目标形态（`bench/realistic/queue_sim.py` 的队列前进）：
> `rest = []; for k in range(head, n): rest.append(pending[k]); pending = rest`。
> 每轮重建会分配一个新表、逐元素 inc 后缀、再把旧表逐元素 dec + 销毁。
> 唯一持有者已知时，可以原地把后缀搬到头部、只 dec 被丢弃的前缀。

## 1. 降级后的真实形状（跨块，实测）

```text
bb14:  %m = list.new{}                 ; rest = []
       call.rt pa_rc_temp(%m); call.rt pa_rc_temp_take(%m)
       %old = load.slot d
       store.slot d, %m
       call.rt pa_rc_dec_unknown(%old)
       %lo = load.slot ..
       %hi = load.slot ..
       %dr = load.slot d
       %sr = load.slot s
       call.rt pa_list_copy_range(%dr, %sr, %lo, %hi, ...)
       %c = cmp.lt %lo, %hi
       branch %c, bb15, bb16
bb15:  ...（copyrange.kfinal，计算 k = hi-1 的残余块）
bb16:  %a = load.slot d
       call.rt pa_rc_inc(%a)
       %b = load.slot s
       store.slot s, %a
       call.rt pa_rc_dec(%b)
       jump bb13
```

## 2. 改写

块 `bb14` 截断到 copy_range 之前（保留 rest 的构造/旧值释放；lo/hi 的 load 保留），追加：

```text
%rv = call.rt pa_list_self_suffix(%sr, %lo, %hi)   ; 返回同一个 list
jump <bb16 的 jump 目标>
```

`bb16`/`bb15` 变成不可达（保留原指令不影响语义，后续 DCE 清理；因此不需要删块/改跳转编号）。
注意不能把 list 指针经 `SlotAddr` 传入：槽可能驻留寄存器，地址会失效（0.849 第一版实测
ASan global-buffer-overflow）——改成**传 list 值、返回同一个 list**。

## 3. 运行时 `pa_list_self_suffix(list*, lo, hi)`

- 区间合法（`0 <= lo <= hi <= len`）：dec `[0,lo)` 与 `[hi,len)` 的元素；后缀 `memmove` 到头部；
  `len = hi-lo`；后缀元素**零 RC 操作**（引用本来就在这个 list 上，只换位置）；
- 区间非法：**清空**整个 list（与原 `copy_range` 在非法区间直接返回、随后把空表赋回的结果一致，
  不是夹紧）；
- `heap_bits`（kind 2 的逐元素位图）直接丢弃回池：收缩后位图下标不再对应，销毁时走全局索引保守路径；
- 容量/缓冲不归还：对象被复用，`data` 缓冲保持（后续 append 免扩容）。

## 4. 编译期安全条件（fail-closed，命中才改）

- 窗口里 `d`（rest）是新分配空 list 的槽：`store.slot d, %m`，`%m` 是空 `MakeList`，后面紧接旧值
  `LoadSlot d + RcDec/RcDecUnknown`；`d` 不取址、除本窗口/`T` 块/出口清零外无其它读写；
- `s`（pending）是 owned 本地 list 槽：全函数恰好两条实写（新分配 + `T` 块的自赋值），不取址；
  所有 `LoadSlot(s)` 的消费者都在只读白名单（`IndexLoad/Len/Mov/ListAppend/ListExtend/ListContains/
  `ListCount/ListGet/ListSum*/ListCopyRange/RcInc/RcDec`）；
- copy_range 之后控制流（跳过 `cmp`）为 `Jump` 或两目标汇聚到同一 `T`；`T` 必须是
  `load d; rc_inc; load s; store s; rc_dec; jump T2`；
- 改写后直接跳 `T2`，从而跳过整段重建。

## 5. 实测（2026-11-29，绑核，instructions:u）

| 用例 | 默认 | `PYADAMAS_LIST_SUFFIX=1` | 变化 |
|---|---|---|---|
| queue_sim | 1 367 255 131 | **1 348 855 645** | **−1.35%**（墙钟 182→171ms） |
| 40 个其它基准 | — | — | ±0.01~1.4%（RtFn 枚举位移导致的代码布局噪声，无输出差异） |
| 44 案合计（O2 档） | 11 850 833 000 | 11 832 618 908 | −0.15% |

`-O3`（含 B2）44 案：**11 851 110 029 → 10 194 068 252（−13.98% 指令）**、墙钟 2154→1952ms；
相对 0.848 的 O3（10 212 042 156）再 −0.18%。输出 41/41 与 CPython 逐字节一致。

## 6. 验证

- 新用例 `tests/run/list_suffix_rebuild.py`（`# pyadamas: list-suffix` 门控编译）：部分出队/全部出队/
  空区间/重建后继续 append/多函数重复重建，默认与 O3 档均 `ran ok`；
- 默认闸门 `checkall --quick`：suite **620 ran ok**、difftest **563-0**、win64/avx512/mn 全 PASS；
- `PYADAMAS_TEST_OPT=3` 整套：**620 ran ok / 0 失败**；
- 全量 ASan（`PYADAMAS_LIST_SUFFIX=1`）：**620 ran ok / 0 reports**；queue_sim 单例 ASan 干净；
- 44 基准 env-on vs off：**0 输出差异**。

## 7. 限制

- 只认「新建空表 + copy_range + 立即自赋值」这一种形状；`pending = pending[head:]`、`del pending[:k]`
  等其它等价写法不在此遍覆盖范围（可后续复用 runtime 函数单独接）。
- 依赖 `s` 是唯一持有者；有任何别名（另一个槽/全局/容器/用户调用持有）就跳过。

## 8. R14：删 prologue + -O2 默认开（2026-12-10）

R13 的基线复核发现 **§5 的收益被 prologue 抵消**：改写只截断到 copy_range 之前，
`%m = list.new{}` 的 alloc/load/store/dec 仍然每轮执行（callgrind：queue_sim 1.531B Ir，
其中 ~277M 就是这笔空表分配 + 出口销毁）。所以「−1.35%」基本是噪声级。

R14 改动：
1. **prologue 连带删除**（`list_suffix.cpp`）。降级期形状是 6 条：
   `MakeList, rc_temp(%m), rc_temp_take(%m), load d, store d, rc_dec_unknown(old)`
   （temp push/take 是表达式临时栈的成对操作，删掉净作用为零）。fail-closed 条件：
   - 这 6 条位置连续（MakeList 紧邻、store 前一条是 load d）；
   - `%m` 的全部使用都在窗口内（= temp 调用数 + store 一次）、`%old` 只被末尾 dec 用；
   - `d` 在全函数只有两类写：本 prologue、出口 `store d, 0`；
   - `d` 在循环内没有其它读取（只允许 prologue 的旧值读、copy_range 的 dst 实参读 ——
     两者分别随 prologue 删除 / copy_range 截断消失；T 块改写后不可达不算）；
   - 出口清理含 `load.slot d → rc_dec`（删 prologue 后 d 恒为 slot 初值 0，dec(0) 无副作用）。
   任一不满足就保留原 prologue（不改变旧行为）。
2. **门控默认化**：`PYADAMAS_LIST_SUFFIX` 从「-O3 默认开」改为「**-O2 起默认开**」，
   `=0` 回退；manifest 行 `listsuffix` + `src/driver/build_cache.cpp` 缓存键早已登记。

实测（callgrind Ir，本机，-O2，私有构建 /tmp）：
- queue_sim：1,531,736,368 → **1,020,240,618（−33.4%）**；墙钟 min-of-7 三组
  214/403/409ms → 141/253/260ms（**1.5–1.6×**，Go 同机 48–72ms）；
- 12 基准（sieve/collatz/nqueens/nbody/spectral_norm/fib/matmul/binary_trees/fannkuch/
  fasta/mandelbrot/wordfreq）O2 全部 ±25 Ir（≤0.0002%）；realistic 另外 5 例 ±100 Ir；
- 语义：`tests/run/list_suffix_rebuild.py`（既有）与临时 alias/空区间/多轮用例默认档、
  O3 档、`=0` 档输出一致；queue_sim 二进制 valgrind memcheck 0 errors / 0 definitely lost。
- 未验证：全量闸门/difftest/ASan 由 lead 在合并后跑（见 R14 交付说明）。

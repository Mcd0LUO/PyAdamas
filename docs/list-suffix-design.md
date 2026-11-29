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

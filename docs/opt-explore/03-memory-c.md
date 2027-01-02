# 03 · C 内存效率与分配器

> 只读探索；未改源码，新增脚本在 `scripts/03/`。基准为 BRIEF 单次最小耗时；微实验不与其混算。

## 0. 汇总卡片

- **一句话根因**：C3/C6 的主要额外成本是对象布局、GC/RC 元数据、容器容量与插入顺序元数据，以及运行时函数调用；C1 还把 512MiB 大对象分配、复制和释放放进计时，C5/C4 则已主要是裸整数和缓存访问。
- **最大单点收益（估算）**：C6 `1578.2→1050–1300ms`（容量提示+整数专用快路径/延迟顺序，M）；若进一步做紧凑 Swiss 表与内联 set/get，L 级上限约 `500–750ms`。C3 第一阶段 `2095.2→1650–1900ms`（M），结构内联 SoA/紧凑类布局的乐观上限约 `900–1200ms`（L）。
- **可借鉴现代模式（≤4）**：① mimalloc/jemalloc 线程本地 size-class/arena；② Swift ARC 借用迭代与 BRC 偏置计数；③ Hashbrown/SwissTable 控制字节与分组探测；④ CPython list 容量增长和已知上界 reserve。
- **建议优先级**：P0 为 C3 只读循环 RC 消除、C6 reserve/整数映射、C1 大对象 profiling；P1 为 C3 紧凑/leaf 布局与 C5 reserve、C6 延迟 order；P2 为批量延迟释放、Swiss 表、统一分配器、immortal/NaN-box/指针压缩。

## 1. 结论摘要

1. C 类均值 48.0；C1/C3/C6 分别约为 C++ 的 2.44/2.84/4.34 倍，C5 仅 1.31 倍（未达 2 倍，未定论），C4 为 0.91 倍。
2. C3 三字段 payload 40B、RC 头 32B、池步长 **80B**；C++ 结构体 24B。1200 万对象加 list 槽约 **1.06GiB**（估算）。
3. C3 新建对象 append 通常不额外 RC，但只读遍历每元素有 inc/dec；C5 是裸 `int64`，无逐元素 RC。
4. C6 最终 entries/order/index 容量约 4.19M/4.19M/8.39M，约 **176MiB**；插入还维护链表、order、版本和 runtime 调用，C++/Go 均预分配。
5. C1 每次 `src+b""` 新建复制 512MiB 并释放旧目标；C++/Go 计时前准备固定 buffer。缺页、decommit 与分配器元数据仍需验证。

## 2. 现状与证据

### 2.1 基准代码与计时边界

- C1：`../../../ultra-bench/pya/main.py:586-607`；C++/Go 固定目标缓冲分别在 `cpp/cases_c.cpp:9-21`、`go/cases_c.go:7-22`。
- C3：`main.py:610-633`；C++ `cpp/cases_c.cpp:27-43` 计时前分配、测后 delete，Go `go/cases_c.go:25-43`。
- C4：`main.py:636-669`；C++/Go 为 `cpp/cases_c.cpp:47-70`、`go/cases_c.go:51-76`。PyAdamas `550.0ms` 快于 `603.9/618.7ms`。
- C5：`main.py:672-684`；C++/Go 为 `cpp/cases_c.cpp:74-84`、`go/cases_c.go:79-93`。
- C6：`main.py:687-703`；C++ `cpp/cases_c.cpp:86-103` 与 Go `go/cases_c.go:95-111` 均在计时前预留容量。

### 2.2 对象、list、dict、bytes 布局

- `dynamic_values=True` 强制保留动态字典槽：`src/lower/mod2.py:977-981`；三字段对象 payload 40B：`src/backend/func.py:216-220`。RC 头 32B、immortal 位 `0x80000000`：`runtime/rt_api_layout.h:206-224`；64 块/slab、16B 对齐使步长为 80B：`bootstrap/runtime_selfhost_core_finish.c:1220-1248`。
- list 头 48B、8 槽内联：`runtime/rt_api_layout.h:34-50`；精确倍增：`runtime/selfhost/list_mod.py:181-213`。C5/C3 最终容量分别为 33,554,432/16,777,216，数据约 256/128MiB（估算）。
- C6 entry 为 32B（hash/key/val+prev/next），dict 约 120B：`runtime/rt_api_layout.h:85-127`；index 低 24 位存 entry+1、高 8 位存 tag。无删除时 index 约 2/3 负载扩容，entries/order 倍增：`runtime/selfhost/dict_mod.py:1062-1104`；插入同时写链表和 order：`dict_mod.py:1107-1124,1159-1179`。`_reserve()` 可预留容量：`dict_mod.py:776-799`，但普通插入循环未自动使用。
- bytes 拼接按 `al+bl` 分配并 memcpy，空 `b""` 仍产生分配/发布：`runtime/selfhost/bytes_mod.py:67-76,442-454`。

### 2.3 RC、GC 与生成汇编

单线程默认非原子 RC，原子模式仅在 `pa_rc_atomic_enabled` 开启时使用：`runtime/rt_api_memory.h:144-195`。RC 归零后进入 GC 移除、析构、池回收或 free；批量 list 释放见 `pa_rc_dec_heap_batch()`（`rt_api_memory.h:290-299`），但 C3 析构在测时后。

`scripts/03/c_layout_probe.s` 显示：C3 分配参数为 `$40`，字段写 `+8/+16/+24`，append 走快路径；遍历每元素有 inc/dec（约 1308–1346），静态约 45–55 条指令且含栈搬运，**非 perf 退休数**。C5 无逐元素 RC；C6 set/get 为外部调用（约 1910–1969）。`__slots__` 探针当前仍为 40B，反映默认动态槽 ABI，不排除未来静态类压缩。

### 2.4 已运行的小实验

`scripts/03/alloc_dict_probe.c`（`gcc -O2`，写位置用 `volatile` 防消除）输出：

```text
malloc/free 64B: 114.38/164.57/114.61 ns；TLS 缓存: 1.37 ns
dict 3M 插入/查询: 213.32/148.80ms；icap=8388608 ecap=4194304 bytes=184549376
```

它预分配最终容量，含 32B entry、4B index/order 和链表，但无 RC/GC/selfhost/删除语义，不是 PyAdamas 基准，只能证明原生表与缓存量级。`c_layout_probe.py` 经 `asm -O2` 生成约 0.44s，未跑完整基准。

## 3. 根因（按影响排序）

1. **C3 元数据与遍历 RC（方向高置信，占比待采样）**：80B 步长、动态槽、GC 链扩大工作集；成对 RC 与栈搬运增加指令/缓存压力。按每元素约 25–40 条相关指令粗估为数百毫秒量级（**估算**）。对象在测时内存活，free 在测后，释放慢不是当前测时主因。
2. **C6 扩容、顺序元数据和 runtime 调用（高置信）**：无 reserve 导致多次 rehash/复制；链表、order、版本和外部 set/get 同时存在。最终约 176MiB，C++/Go 则在计时前 reserve 且不维护同等顺序快照。
3. **C1 测时边界和大对象分配（中置信）**：512MiB 读写有固定带宽成本，重复 malloc/free、缺页、页表和 decommit 可能显著；若 memcpy 已近带宽，分配器收益有限，需 ETW/分配统计证实。
4. **C5 扩容和代码生成（中高置信，但不足 2 倍）**：约 256MiB 数据和一轮数量级复制；倍增不劣于 CPython 的约 1.125 倍公式。未知上界、条件 append 和异常会限制 reserve。
5. **C4 非内存瓶颈**：随机访问由 cache miss 主导且已达 100 分，不应为统一改造破坏。
6. **低优先机制**：immortal/小整数缓存对新建对象和裸 i64 无明显收益；指针压缩/NaN-box 不缩小 i64 字段与 8B 槽，且影响 ABI/GC（`docs/design/static-boundary.md:1-12,142-152`）。

## 4. 可借鉴的现代模式

1. **线程本地 size-class、arena/segment 与延迟回收**（mimalloc、jemalloc；<https://github.com/microsoft/mimalloc>、<https://jemalloc.net/>）。  
   小对象使用每线程 free list、页/segment 和批量释放，减少锁与系统调用。落点是 C3 的 class slab、C1 大对象之外的运行时对象，以及真实循环内 churn；但 C3 测时内不 free，收益主要在分配/复用和析构阶段。需验证 GC 根、RSS、线程退出、跨 M 迁移和 Windows 调试/统计。

2. **借用迭代、RC 偏置与批量释放**（Swift ARC、BRC；<https://docs.swift.org/swift-book/documentation/the-swift-programming-language/automatic-reference-counting/>、<https://iacomaweb.web.engr.illinois.edu/iacoma-papers/Deposited_Choi_Jiho_Disseration.pdf>）。  
   对证明只读、不修改容器且不逃逸的循环消除临时 retain/release；独占对象可走 owner 线程非原子计数，跨线程共享再原子化。注意 BRC 是偏置计数研究/Swift 相关方向，V8 主要是分代 tracing GC（<https://chromium.googlesource.com/v8/v8/+/refs/heads/main/src/heap/heap.h>），不能写成“V8 式偏置 RC”。落点为 `for_cls.py`、`borrow.py`、`ownership.py`、`opt/rc.py`、`rt_api_memory.h`。

3. **SwissTable/Hashbrown 控制字节与分组探测**（Hashbrown；<https://github.com/rust-lang/hashbrown>）。  
   用 1B control byte、SIMD 分组匹配和独立控制区改善探测局部性；无顺序需求时可省略 entry 内 prev/next 与 order 写入。落点是整数专用 `dict[int,int]` 布局、`dict_mod.py` 和 AOT 内联 set/get。删除、tombstone、迭代顺序、快照、动态键 hash/eq 和异常必须保留慢路径。

4. **已知上界 reserve 与几何增长**（CPython list；<https://github.com/python/cpython/blob/main/Objects/listobject.c>）。  
   循环次数可证明时先分配容量但保持 `len=0`，避免重复 realloc；精确倍增的累计复制已经较优，CPython 的较小增长因子不必然更快。落点是 `container_inference.py`、`o2_append.py`、`list_mod.py` 的 reserve/容量发射，以及 C6 的 `_reserve()` 自动调用。

## 5. 落地方案

| 方案 | 文件/函数与难度 | 风险/语义约束 | 预期收益（估算） | 依赖/前置 |
|---|---|---|---|---|
| C3 只读迭代借用、减少临时 RC 和栈溢出 | `src/lower/for_cls.py`、`borrow.py`、`ir/ownership.py`、`opt/rc.py`、`o2_ra*.py`；M | 循环不得增删 list、修改元素所有权、触发 GC/异常/逃逸；原子/统计/诊断模式保留旧路径 | `2095→1650–1900ms`，约 1.1–1.27 倍；需 A/B 实测 | 先加 RC 计数、GC 次数和 perf 指标；覆盖生成器、嵌套循环、异常、闭包、可变元素 |
| C6 已知上界 reserve | `dict_mod.py:_reserve`、`container_inference.py`、dict 字面量/插入循环发射；S–M | 条件插入、提前 break、超量 append、异常和动态容量必须保守回退；容量只是上限，不能提前改 len | `1578→1350–1500ms` 左右（仅减少复制/rehash，保守）；若与整数快路径合并可到 `1050–1300ms` | 精确 trip count 或可证明的上界；容量内存峰值测试 |
| C6 整数专用映射、延迟 order/链表 | 新 AOT dict 类型/shape、`dict_mod.py`、`o2_dict.py`、`builtin2*`；M–L | 只有无删除、无 `keys/items/iter`、无顺序快照、无自定义 hash/eq 和未知逃逸时可省略；否则物化 order/链表并回退 | 合并 reserve 后 `1050–1300ms`；紧凑布局+内联调用的乐观区间 `500–750ms`（L，置信中低） | shape/escape 分析、dict ABI 版本、完整顺序与删除测试、性能采样确认调用占比 |
| C3 封闭类紧凑布局/leaf GC/省略全字段清零 | `mod2.py:977-981`、`func.py:216-226`、`rt_rc.c`、GC 标记路径；M–L | 默认动态 dict 槽是跨模块 ABI 与属性兼容设计，不能全局删；需证明无 heap 字段、弱引用、`__del__`、环引用、动态属性和逃逸 | 内存约从 1.06GiB 降至约 0.9GiB 量级（**估算**）；时间可能再降数个百分点到 10–20%，单靠它未必达到 C++ | 类形状/字段所有权/逃逸证明、模块 ABI 与 pickle/FFI/子类回归；独立开关和回退 |
| C3 monomorphic 内联结构数组/SoA | `o2_layout.py`、容器标量化、`func.py`、list 数据布局、后端寻址；L | 必须维持对象身份、别名、方法、可变字段、异常、动态属性、list 重分配和 GC 扫描；不能只按 benchmark 字面量硬编码 | 乐观 `2095→900–1200ms`，置信低；达到 C++ `738ms` 还需减少对象语义和调用边界 | 先完成前述借用/布局/容量优化，并用真实业务 workload 验证类型单一性 |
| C5 精确循环 reserve | `container_inference.py`、`o2_append.py`、`list_mod.py`；S–M | 条件追加、提前退出、追加次数可能超过静态上界时回退；只预分配不改变长度语义 | `245.9→205–230ms`；不足 2 倍差距，不承诺稳定低于 188ms | 上界证明、峰值 RSS 和异常路径测试 |
| C1 大对象分配/保留或可写缓冲评估 | bytes 分配/释放路径、Windows 堆或 runtime 大对象缓存；M | 无界缓存会抬高 RSS；bytes 不可变，不能用普通原地 append 替代复制。若要 `bytearray` 零拷贝/预分配语义，应作为语言/标准库能力单独设计 | 仅当分配/缺页占主导时 `781→430–560ms`（估算）；若 memcpy 已近带宽，改善可能仅 10–20% | ETW/PerfView、分配大小与次数、RSS/page fault、大对象复用命中率；基准口径单列 |
| 批量延迟释放/arena | `rt_rc.c`、`rt_gc.c`、`list_mod.py` 批量 dec；M | 延迟 free 提高峰值内存，影响 finalizer、弱引用、异常和线程退出；C3 free 不在计时内，不应优先 | 对循环内释放、析构递归和 GC 压力可能有效；对当前 C3 测时收益低，不做数量级承诺 | 明确安全点、GC 阶段、内存上限和析构顺序测试 |

## 6. 验证与度量

- 用现有 `build/win/pyadamas.exe` 只编译几十行探针；不重建编译器、不跑全套 ultra-bench。本次 `asm` 约 0.44s，原生 C 探针总耗时约 0.65s（未绑核、单次）。
- 正式 A/B 建议同一机器、固定 P 核、每用例至少 5 次取中位数并记录最小值；同时采集进程 RSS/Peak Working Set、page fault、malloc/free 次数、realloc/rehash 次数、GC 次数、RC 慢速路径次数。
- C3 增加分配器统计或 ETW 以区分对象分配、list 扩容、遍历 RC、字段访问和测后释放；C6 记录 reserve 前后 index/entry 容量、rehash 次数、order 写入量和 set/get 采样；C1 记录 512MiB 块的分配/释放时间、缺页、decommit 与 memcpy 带宽。
- 回归重点：C3 的 append/遍历中修改、嵌套循环、异常、生成器、闭包、子类、动态属性、弱引用、析构和跨模块 ABI；C5 的条件 append、异常和超量增长；C6 的删除/墓碑、rehash、`keys/items/values`、插入顺序、更新、混合键类型、快照和迭代中修改；C1 的空 bytes、重复拼接、大对象内存和异常。
- 每个布局、GC、reserve、dict 顺序和 hash 表改动独立开关；失败时可单独关闭。本轮未运行 `tests/run`、gate 或完整基准。

## 7. 优先级建议

- **P0（最小可行第一步）**：
  1. C3 只读迭代 RC 借用/临时引用消除，先加计数与性能采样；
  2. C6 已知上界自动 reserve，以及无顺序需求整数映射的形状分析；
  3. C1 用 ETW/分配统计确认大对象缺页和释放成本，避免盲目换分配器。
- **P1**：C5 精确上界 reserve；C3 封闭类紧凑布局/leaf GC 与全字段初始化优化；C6 order 延迟物化或专用紧凑 entry。
- **P2**：C3 内联 SoA/结构数组、C6 Swiss 式分组表与内联调用、统一 size-class/arena、批量延迟释放。immortal、小整数缓存、指针压缩和 NaN-box 对当前 C 类标量热路径优先级低；C4 保持现有预分配裸整数布局，不做高风险改写。

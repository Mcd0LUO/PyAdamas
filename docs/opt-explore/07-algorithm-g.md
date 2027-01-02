# 07 · G 算法与数据结构

> 只读探索，未改 `src/`、`runtime/`、`stdlib/` 或 `ultra-bench`。快照 `da93b959d7ce05b89c5ad725d8686164a5d3dce9`，`pyadamas dev`。官方耗时来自给定结果；本机实验只验证形态。

## 0. 汇总卡片

- **一句话根因**：G13/G7 的扁平 `buffer_i32` 热下标仍调用带 magic、负索引、越界和宽度分支的运行时函数；G3 大键/大值落入通用 dict 探测且 `pop` 每次分配接收槽；G1 随机整数走 heapsort，缺少整数专用排序。G5 已不是比较器回调或逐次 `_sift` 函数调用问题。
- **最大单点收益（估算）**：G13 `7901.5ms→` 先做 buffer 直访/宽度修复，粗估 **2–4×（约 2.0–4.0s，M）**；若采样确认调用占比极高并完成 u8/位棋盘，乐观可到 **0.5–1.2s（M/L）**，位棋盘理论目标 **150–400ms（L）**。G7 `1686.0→770–1200ms` 为保守区间（M），直访+u8 且边遍历主导时乐观 `250–450ms`。G3 `1536.8→510–900ms`（L）；G1 `994→250–500ms`（M）；G5 `502.4→335–420ms`（M/L）。
- **现代模式（≤4）**：① 单态类型数组/CSR/环形队列（Go、Rust 容器与 AOT 特化）；② 整数 LSD radix、pdq/Powersort/driftsort；③ SwissTable 分组探测与 SoA 键值表（Abseil、hashbrown）；④ 位棋盘+SWAR 生命游戏（经典 bit-parallel Life）。
- **建议优先级**：**P0** G7/G13 buffer 下标展开、u8 宽度 ABI；G7 作为最小验证。**P1** G3 整数专用 map 与 `pop` 分配消除；G1/G2 radix；G5 heap 跨模块内联。**P2** G13 位棋盘、可变度 CSR/预取、字典全语义优化。

## 1. 结论摘要

1. G13 已是一维 `buffer_i32`，不是 `list[list]`；但 67,108,864 格每格约 9 次读、1 次写，生成汇编可见 10 次 `pa_buffer_*` 调用，约 **117.7ns/格**，C++ 为 **5.77ns/格**，差距 20.42×。
2. G7 是固定度 8 的显式扁平邻接、`visited` 和 head/tail 队列；没有 `pop(0)` 或 deque 退化。2400 万条边约 **70.3ns/边**，C++ 为 174.4ms。当前 `visited` 用 4 字节而 C++ 用 1 字节；`buffer_u8` 类型已注册但运行时宽度尚未完整。
3. G3 平均约 **136.6ns/字典操作**；所有键超过 65535，旧整数 C 快路径关闭，插入/查询进入 Python 层哈希探测，`pop` 还每次 `malloc/free(8)`。原始整数键通常不重新装箱，但哈希、entry/index 寻址、扩容和删除分配仍在。
4. G1 是 `list[int].sort()` 内建排序；默认满足条件时走 C heapsort，否则走自托管 Timsort。G2 把三元组压成一个 i64，只有 **1.21×**，按红线不判为强根因。
5. G5 的 max heap 下沉已在 `heappush_max/heappop_max` 内联比较，没有逐次 Python 比较回调；主要是跨模块函数、append/pop、容量/RC 与堆移动。

## 2. 现状与证据

| 用例 | 数据结构与计时区 | 官方/C++ | 证据 |
|---|---|---:|---|
| G1 | 400 万有符号 32 位值；仅 `a.sort()` 计时。 | 994.0/482.0ms，2.06× | `../ultra-bench/pya/main.py:1282-1300`；`runtime/selfhost/sort_mod.py:825-950`；`bootstrap/runtime_selfhost_core_finish.c:2839-2900,3199-3210` |
| G2 | `list[int]` 编码三元组，无 tuple 分配；仅排序计时。 | 196.2/162.2ms，1.21× | `../ultra-bench/pya/main.py:1303-1327`；`cpp/cases_g.cpp:22-54` |
| G3 | `dict[int,int]`，500 万插入/查询、125 万删除。 | 1536.8/416.4ms，3.69× | `../ultra-bench/pya/main.py:1330-1351`；`runtime/selfhost/dict_mod.py:504-575,1244-1284,1887-1898` |
| G5 | 纯自托管 max heap；200 万 push/pop。 | 502.4/183.2ms，2.74× | `../ultra-bench/pya/main.py:1354-1375`；`stdlib/heapq.py:99-133`；`cpp/cases_g.cpp:79-98` |
| G7 | `buffer_i32` 邻接/队列、`visited`；head/tail。 | 1686.0/174.4ms，9.67× | `../ultra-bench/pya/main.py:1378-1416`；`cpp/cases_g.cpp:100-133`；`go/cases_g.go:134-169` |
| G13 | 一维 `buffer_i32` 网格；`xm/xp/ym/yp` 边界表；64 代。 | 7901.5/387.0ms，20.42× | `../ultra-bench/pya/main.py:1419-1479`；`cpp/cases_g.cpp:136-177` |

buffer 下标在 lower 固定为运行时调用：`src/lower/expr_gen.py:240-247` 生成 `pa_buffer_get_i64`，`src/lower/call_b.py:722-730` 生成 set。运行时每次检查 magic、负索引、越界和宽度：`runtime/selfhost/buffer_mod.py:150-186`。O2 索引/BCE/ILV 主要面向 list 或 `index.get`：`src/backend/o2_idx_tail.py:60-120`、`src/opt/bce.py:26`、`src/opt/ilv.py:1-6`；`call.rt` 不进普通调用边，LTO 准入还排除非纯函数模块（`src/driver/lto.py:114-136`）。

G7 队列语义可由循环确认：`u=queue[head]; head+=1`，发现未访问节点后 `queue[tail]=v; tail+=1`；没有 `pop(0)`。固定度 8 的 `u*8+k` 邻接已是 CSR 的定长特例；只有可变度数才需要显式 `offset`。

宽度缺口需先补：`buffer_u8` 等已在 `src/typecheck/helpers.py:26-36`、`src/typecheck/main.py:455-465` 注册，但 `runtime/rt_api_memory.h:17-20` 仍定义 kind 0=8 字节、1=4 字节、2=f32；`buffer_mod.py:18-21,106-119,160-186` 没有 1/2 字节分配和读写分支，`src/lower/call_b.py:712-717` 也只映射 i32/f32。因此不能只改 benchmark 类型。

**本机实验**（规模不同于官方，仅验证热点；命令和样本）：

```powershell
& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' run -O2 `
  'docs\opt-explore\scripts\07\g_current_timing.py'
# G13_SCALED_MS 33.007...；128x128x8 代，3 次平均
# G7_SCALED_MS 78.003...；30 万节点、度 8，访问 299891 节点

& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' asm -O2 `
  -o 'docs\opt-explore\scripts\07\g13_asm_probe.asm' `
  'docs\opt-explore\scripts\07\g13_asm_probe.py'
```

`g13_asm_probe.asm:1453-1643` 可见 9 次网格 get 和一次 set；`xm/xp` 则是 list 直访与边界分支。既有独立原语实验还显示 200 万次 float buffer 读+写为 262.8→54.2ms（4.85×，min3），见 `docs/opt-explore/10-inline-devirt-lto.md:60-71`；该倍数不能直接等于 G7/G13 端到端收益。

## 3. 根因

1. **类型化连续数组的热访问未单态化（估算为 G13/G7 首要成本）。** 每个索引都有调用、参数寄存器、长度/magic/越界和宽度分支；G13 每格 10 次访问，G7 每边至少一次邻接读和 visited 读，发现节点时还有 visited/queue 写。数量级可从官方耗时与访问次数推断，但没有硬件采样，不能给出精确占比。G13 另受 i32 网格宽度影响：C++ 两个网格约 2MB，PyAdamas 约 8MB；仍主要在 L2/L3，但带宽、缓存和符号扩展成本高于 u8。
2. **G3 通用字典路径和删除分配（实测倍数 3.69×，分配贡献为代码推断）。** 大键使 `pa_dict_get` 的小整数 C 快路径失败；插入走 `_dict_set_slow`，查询走 `_hash_key/_lookup/_lookup_place`，删除走 `dict_take` 和每次 `malloc/free` 的值槽。即时整数的常见哈希分支是直接 mix64，`key_kind==0` 时相等也可直接比较（`dict_mod.py:353-392,408-431,454-478,481-575`），所以不应把问题描述成“每次比较都装箱”；真实成本是 Python 层控制流、两段表寻址、扩容/版本检查和删除分配。
3. **整数排序算法与代码生成形态（G1 有 2.06× 差距；G2 仅噪声级）。** C 快路径对随机整数使用 heapsort，比较和移动都是 O(n log n)；自托管 Timsort 还保留类型分派。G2 已编码为单个整数，记录对象分配不是主因。G5 则是较小的跨模块/容器 ABI 成本，不是堆算法的比较器设计错误。

## 4. 可借鉴的现代模式

1. **单态化扁平数组、CSR 与环形/head 队列。** 代表：Go 的 `[]int32`、Rust 单态化泛型与 CSR 图。机制是按元素宽度生成 data 指针、连续访问、循环不变量外提和一次边界检查；可变度图用 `offset+edges`，队列用 head/tail 或模 2 的幂环形缓冲。URL：<https://go.dev/doc/effective_go#arrays>、<https://en.wikipedia.org/wiki/Circular_buffer>。落点：补 u8/i16 等宽度 kind 和 `pa_buffer_get/set_*`，在 BCE/ILV/O2 尾优化中为静态 `buffer` 生成直接 load/store；G7 先做，G13 复用。
2. **整数 radix 与现代自适应排序。** 代表：LSD radix、pdqsort、Rust driftsort/CPython Powersort。随机 32 位键可两趟 16-bit 计数排序；比较排序仍用于 key、对象、部分有序和稳定语义。URL：<https://www.cs.princeton.edu/courses/archive/spring07/cos226/lectures/11RadixSort.pdf>、<https://github.com/orlp/pdqsort>、<https://power-sort.github.io/>。落点：为 `list[int]` 增加原生/IR 级 radix 内核和临时缓冲，G1/G2 共用；`sort_mod.py` 保留通用回退。
3. **SwissTable/hashbrown 与 SoA 整数词典。** 代表：Abseil SwissTable、Rust hashbrown。机制是分组元数据、SIMD 标签过滤、键值分离存储、更低探测成本和 tombstone 回收；固定 `dict[int,int]` 可进一步消除 RC/自定义 hash/eq 分支和 pop 接收槽分配。URL：<https://abseil.io/about/design/swisstables>、<https://github.com/rust-lang/hashbrown>。落点：先扩展整数 C 快路径或新增 `IntIntMap`，通用 dict 语义不变；`pa_dict_pop` 的 malloc/free 可改为栈/调用方槽或专用无分配删除路径。
4. **位棋盘、SWAR 与行级 SoA。** 代表：经典 bit-parallel Game of Life。机制是每行打包为 u64，用移位、XOR、进位/加法和位计数一次处理 64 个格子，边界用 mask/padding 或行旋转；连续网格和预取提高缓存命中。URL：<https://www.cs.hiroshima-u.ac.jp/cs/_media/life-candar-final.pdf>、<https://en.wikipedia.org/wiki/AoS_and_SoA>。落点：G13 算法变体可使用 `buffer_u64`/`ptr[u64]` 和相邻三行窗口；若暂不改算法，至少先完成 u8 宽度、直接访存和行偏移 LICM。

## 5. 落地方案

| 方案 · 文件/函数 | 难度与风险 | 预期（估算）和前置 |
|---|---|---|
| **P0 buffer 热下标展开**：`expr_gen.py:240-247`、`call_b.py:712-730`、`bce.py`、`ilv.py`、`o2_idx_tail.py`、`buffer_mod.py`、`rt_api_memory.h`。按静态宽度生成 `data+i*w`，循环外做 magic/长度/宽度检查，失败保留现有 panic 与负索引语义；补 `u8/i16/u64` 分配步长和读写。 | **M**。必须保留异常顺序、f32 位模式、负索引、RC 生命周期和 ABI；冷路径不得删除。 | 端到端不能直接乘 4.85。G7 保守 **770–1200ms**，G13 粗估 **2–4×（约 2.0–4.0s）**；需真实规模 min/median 验证。最小第一步选 G7：索引模式简单、无二维邻居展开。 |
| **P0 G7 u8 visited 与 CSR 变体**：benchmark lane、`buffer_u8` 运行时、可选 `offset/adj`。保持 N、度 8、LCG 图和计时边界；队列继续用 head/tail，不引入 deque。 | **M**。图生成排除在计时外；若改 CSR，要保证同图、同边数和 checksum。 | 乐观 **250–450ms** 仅在采样证明 buffer 调用和宽度是主导时成立；否则停在保守区间。验收 visited 节点数、queue tail、`sum^cnt*31` 与原结果一致。 |
| **P1 G3 整数专用表/删除优化**：`dict_mod.py` 的 `pa_dict_set/get/pop`、`call2.py`、`builtin3.py` 及可能的新 map 类型。先放开大键/大值的安全快路径，再做键值 SoA、分组标签、删除槽回收；`pop` 复用调用方提供的 8 字节槽。 | **L**。插入顺序、默认值、迭代、扩容、tombstone、并发版本、自定义 hash/eq、大整数和 RC 都要覆盖；通用 dict 不能被窄化。 | **1.7–3×，约 510–900ms**；接近 C++ 416ms 需删除和扩容路径也优化。回归随机键、负键、重复更新、半删、pop 默认值、扩容和迭代中删除。 |
| **P1 G1/G2 radix 或现代排序**：原生整数排序内核、`src/backend/sort.py`、`runtime/selfhost/sort_mod.py`；处理有符号偏移、32/64 位边界、临时内存和稳定相等元素。G2 的编码值在 u32 范围内。 | **M**。稳定排序、`key=`、反向、比较器、字符串/对象和排序期间 mutation 必须保留原语义；不可对所有 list 强行 radix。 | G1 估 **250–500ms**；G2 只期待 **120–180ms**，当前差距 1.21×，若无实测提升不宣布成功。校验 FNV 与排序后顺序。 |
| **P1 G5 heap 特化**：扩大 `heapq` 单态/跨模块内联或增加原生 `heappush_max/heappop_max`；评估 branchless 比较、父节点索引优化和 append/pop 容量路径。Floyd heapify 只有在计时包含批量构造且 benchmark 允许换构造算法时才考虑。 | **M/L**。必须保持 max-heap、重复值、负数、异常和 `len` 语义。 | 沿用既有 **335–420ms** 估算；当前 2.74× 已达断言线，但收益依赖调用占比，先 profile 或小实验。 |
| **P2 G13 位棋盘/预取与可变度 CSR**：`buffer_u64` 行存储、`ptr[u64]` 内核、padding 或边界掩码；G7 若度数不均再做 CSR。 | **L**。位运算的进位/计数、wrap、存活统计和 checksum 容易错；benchmark 算法变更需确认公平性。 | 位棋盘理论目标 **150–400ms**，但属于算法级重构；只有标量直访和 u8 验证后仍有显著差距才推进。 |

## 6. 验证与度量

- 正确性：G1/G2 比较排序结果和 FNV checksum；G3 最终 `sum`、`len` 与 `131` 异或值；G5 校验和与堆顺序；G7 `sum^cnt*31`、访问节点数；G13 存活总数和逐代 checksum。
- 容器 ABI：负索引、越界、u8/i16/u64 步长、f32/f64 位模式、RC 释放、缓冲区重分配、指针类型拒绝和旧 C ABI 调用。
- 字典：小/大/负键、重复插入、删除后重插、tombstone 扩容、`get/pop` 默认值、插入顺序、迭代器和自定义 hash/eq。
- 性能：真实 ultra 规模、绑核、warmup、至少 15 轮 min/median；报告命令、CPU、编译器版本、样本数和是否含生成/校验。差异 <2× 只写“噪声内/未定论”；估算必须保留“估算”。
- 现有测试至少覆盖 `tests/run`、`tests/modules`、buffer/dict/list/sort/heapq 相关用例；新增宽度类型的编译期和运行时负例。

## 7. 优先级建议

- **P0**：① G7/G13 共用的静态 buffer 直访与边界外提；② 补齐 `u8/i16/u64` 宽度 ABI，先让 G7 visited 能真实缩容；③ G7 端到端消融和 checksum 回归。**最小可行第一步是 G7**：图结构简单、队列无 O(n²) 争议，且能同时验证宽度、BCE/ILV、data 指针和越界回退。
- **P1**：① G3 整数专用表/删除槽；② G1 radix 或整数排序内核；③ G5 heap 跨模块特化。G2 跟随 G1，不单独投入大改。
- **P2**：G13 位棋盘/SWAR、行级预取、可变度 CSR、字典 SwissTable 化与完整迭代器语义优化；这些项目收益上限高，但改动面、语义风险或 benchmark 公平性成本也更高。

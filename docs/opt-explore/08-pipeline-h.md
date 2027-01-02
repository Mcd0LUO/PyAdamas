# 08 · H 综合管线 + 基准写法公平性审查

## 0. 汇总卡片

- 根因：**H2 主要是每词一次 `bytes` 切片、临时 RC 与字典哈希/探测；H3 主要是换行扫描叠加数字解析和边界检查。JSON 转义、4096 项排序、逐行 `readline` 均非主因。**
- 最大收益（估算，未跑新实验）：**H2 1930.1→约 700–1100ms，L**；仅消除切片复制的保守目标约 **1300–1700ms，M–L**。H3 1111.0→约 **550–850ms，M–L**。
- 现代模式：借用字节视图/范围哈希（`memoryview`）、线程本地 arena/对象池（mimalloc、bumpalo）、词表驻留/前缀哈希（SwissTable）、无 DOM 流式解析与批量 I/O。
- 优先级：P0 先验 H2 字典融合和 H3 扫描热点；P1 补 `bytearray`/`memoryview`、流式 JSON、块缓冲；P2 泛型 heap、radix、SIMD/BLAS。

## 1. 结论摘要

1. H1 为 87.1ms、C++ 114.6ms，已得 100 分；其标量循环、编码排序键和固定字符数组没有明显可改的容器热点。
2. H2 是 200 万词、约 13.0MB 语料；普通内部切片复制约 1100 万字节，字典查找/哈希贯穿全程。`in` 后再取值不一定是三次哈希，O2 的 `dict_tryget`/`dict_bump` 可能已融合，必须看 IR/asm。
3. H3 是 250 万行、约 88.6MB JSONL；计时区没有 `readline()` 和 `json.loads()`，只有换行扫描、定长偏移、数字解析和 16 桶聚合。输出仅 16 个对象，无实际转义成本。
4. `buffer`、`buffer_i32`、`buffer_u8` 等连续定宽存储已存在；真正缺口是 `bytearray`/`memoryview`、多分隔符查找、bytes/tuple 泛型堆、流式 JSON、部分排序与数值原语。
5. 39 个用例多数已是当前约束下的合理写法。换 BLAS、SoA、heap 或 JSON DOM 会改变算法、分配轮廓或基准意图，需按同题公平性确认。

## 2. 现状与证据

数字来自 `../../ultra-bench/build/ultra-result.md` 与 `BRIEF.md:22-66`。下文 `pya:行` 指 `../../ultra-bench/pya/main.py:行`，`cpp:行`、`go:行` 同理；`src/`、`runtime/`、`docs/` 相对 PyAdamas 根。

### H2 成本

语料在计时前生成（`pya:1566-1593`），计时为 `pya:1599-1622`。词长均值约 5.5，词身约 1100 万字节；分隔符 200 万，其中约 8.7 万换行。不同词最多 4096。

| 阶段 | 数量级估算 | 依据 |
|---|---|---|
| 跳分隔符、找词尾 | 约 1300 万次分支；粗估 1–3 成 | `pya:1602-1609`；无 profile，占比为操作数猜测 |
| token 切片/复制/RC | 200 万对象、约 1100 万字节；约 1–4 成，小对象池可能降低 | `pya:1610`；`runtime/selfhost/bytes_mod.py:457-492` 分配边界结构并复制，`_output` 调 `pa_rc_temp`（`:67-70`） |
| 哈希、探测、计数 | 200 万次查找、约 1100 万字节哈希输入；约 3–6 成，区间重叠 | `pya:1611-1614`；字符串字典快路径见 `runtime/rt_api_containers.h:202-212`、`runtime/selfhost/dict_mod.py:1500-1537` |
| 排序键/排序 | 4096 键，约 14–15 字节/键；预计低个位数百分比 | `pya:1616-1621`；C++/Go 也全排序（`cpp:139-144`、`go:148-166`） |
| Top10 哈希 | 10 词，可忽略 | `pya:1624-1636` |

`dict_bump`/`dict_tryget` 的设计见 `src/opt/dict.py:1-6,801-846`，O2 顺序见 `src/opt/registry.py:20-24`，字符串字典调用替换见 `src/backend/emit.py:663-684`。因此不能断言 `pya:1611-1614` 仍是三次独立哈希；但每次新建 bytes 的复制、RC 和哈希重建仍在。

### H3 成本

输入在 `pya:1640-1657` 生成，计时为 `pya:1666-1703`。每行约 35.4 字节、总计约 88.6MB；换行扫描约 8860 万次，数字位约 3110 万个，另有每行业务字段的固定偏移跳过。

| 阶段 | 数量级估算 | 依据 |
|---|---|---|
| 换行扫描 | 约 8860 万次字节比较；与数字解析合计约 5–7 成 | `pya:1671-1673` |
| id/cat/val 解析 | 约 3110 万数字字符；约 2–4 成 | `pya:1674-1688`，`i+6`、cat 后 `p+=9`、val 前 `p+=8` |
| 聚合写入 | 250 万行×3 次；通常短于扫描 | `pya:1689-1692`；int 槽为机器字，总和未超 i64 |
| JSON 输出 | 16 对象、约 0.5KB；可忽略 | `pya:1694-1702`；类别和数字均无需转义 |

H3 无 I/O。真实文件版的 F3 用 `os.read(1MB)` 与 `find`（`pya:1233-1248`），不是逐行 `readline`。`json.loads` 需静态 sample，`json.parse` 返回 unknown DOM（`docs/reference/language.md:724-725`、`src/lower/json_calls.py:61-69`）；逐行 DOM 解析会增加 dict、键字符串和装箱，是否劣于手写需缩小样本实测。

### 39 用例清单

标签：**写**＝基准 lane 可改；**缺**＝语言/标准库/运行时能力缺位；**后**＝主要靠后端、数值或 IO 栈，lane 通常无法直接解决；**算**＝改算法、内存布局或基准意图需确认公平性；**持**＝当前无需改。

- **A**：A1 `40-60` 持/后；A2 `63-74` 后（无 SIMD/批量浮点）；A3 `77-105` 后；A5 `108-140` 算+缺（`buffer` 已有，`linalg.matmul` 存在但换 BLAS 改变同题算法）；A7 `167-225` 后/缺（无复数/FFT 内核）；A8 `228-251` **写**：`buffer_u8` 已注册（`src/typecheck/helpers.py:27-31`、`src/typecheck/main.py:457-464`），可替代 i32 筛法。
- **B**：B1 `256-280` 缺（无 `bytearray`）；B2 `283-317` **写**并验证字典融合；B4 `342-381` 持/写（CSV 整表 DOM 不适合，可试逗号 `find`）；B5 `419-518` 缺+写（手写 JSON，缺流式 SAX）；B8 `521-563` 后/写（UTF-8 校验与解码成本）；B10 `566-581` 后（数字格式化/解析）。
- **C**：C1 `586-607` 算（刻意测复制；`pya:598` 的“零拷贝”注释只适用于全长/后缀视图）；C3 `621-633` 算+缺（对象 RC vs SoA）；C4 `636-669` 持；C5 `672-685` 持；C6 `687-703` 持。
- **D**：D1 `719-750`、D4 `760-772`、D5 `783-797`、D6 `807-829`、D9 `844-880` 均为并发/调度/channel 后瓶颈；D6 已 100 分。
- **E**：E1 `911-941`、E2 `972-1010`、E3 `1058-1086`、E4 `1141-1172` 主要是网络栈、拷贝和调度。E4 可试验链式缓冲，因为 `self.buf + b` 可能复制剩余数据（`pya:1097-1121`）。
- **F**：F1 `1177-1198` 算/后；F2 `1201-1222` 持（1MB 读块）；F3 `1225-1252` **写+缺**：`rem+b` 复制、无 `bytearray`/`readinto`/链式 buffer；F4 `1255-1277` 后（随机 IO/批处理）。
- **G**：G1 `1282-1300` 后/缺（未见整数 radix 实现，通用排序见 `src/backend/sort.py`）；G2 `1303-1327` 持（编码 int 键）；G3 `1330-1351` 持；G5 `1354-1375` 缺（heapq 仅核心 `list[int]`，`stdlib/heapq.py:1-21`）；G7 `1378-1416` 写/边界（i32 环形数组优于 `deque`，后者不支持 float 且迭代物化，见 `docs/reference/compatibility.md:59`、`src/lower/for_cls.py:74-79`）；G13 `1419-1479` 后。
- **H**：H1 `1484-1563` 持；H2 `1566-1637` **写+缺**；H3 `1640-1705` **写+库边界**。

## 3. 根因

1. **H2 物化键与范围查找缺位。** 内部 token 不是后缀，不能走 `bytes_mod.py:466-472` 的零拷贝分支；命中时临时键仍有分配、RC 和哈希。可新增 `(ptr,len,hash)` 查找/自增，只在 miss 时复制键。若复制/RC/哈希合计占 3–6 成，理论上先有 1.3–1.8 倍空间；前缀驻留和专用探测进一步乐观到约 2–3 倍，但均未实测。
2. **H3 扫描与数字解析未合并。** 换行扫描和数字解析重复访问同一批字节，且每层都有边界检查。`bytes.find` 可把换行查找交给原生代码，但数字解析仍需优化；固定 schema 的原生 JSONL 抽取才可能接近 C++ 310ms 量级。
3. **通用缓冲与集合能力限制相邻管线。** `bytearray`/`memoryview` 无独立对象模型（`docs/reference/compatibility.md:79`）；`bytes` 迭代会物化 list（`docs/reference/language.md:210`）；dict 的 `keys/values/items` 返回新 list（`docs/reference/language.md:530`）；heapq 不支持 bytes/泛型 tuple 键；JSON 无增量 SAX。`bytes.find` 只匹配单字节串，没有多分隔符 `find_first_of`/字符集查找；regex 已有原生 ABI（`docs/reference/language.md:739`），但 match 对象和回溯成本不适合 H2/H3 的固定结构扫描，只宜作为 B4/B8 的 A/B 项。H2/H3 本体受影响小于 F3、G5、B5，但这些是同一类运行时债务。
4. **排序和输出不是当前主矛盾。** H2 仅 4096 个键，H3 仅 16 个桶；heap、radix、`json.dumps` 在此规模下更可能增加调用和格式差异。

## 4. 可借鉴模式

- **借用视图/范围哈希**：CPython `memoryview`（<https://docs.python.org/3/library/stdtypes.html#memoryview>）。落点是 `bytes_view` 或仅用于字典调用的 `(data,len,hash)`；命中不复制，miss 才复制并保留键。
- **arena/对象池与非原子 RC**：bumpalo（<https://docs.rs/bumpalo/latest/bumpalo/>）、mimalloc（<https://github.com/microsoft/mimalloc>）。PyAdamas 已有字符串池、list inline pool、per-M heap 和线程本地 RC（`runtime/rt_rc.c:82-104,153-167,341-344`）；单线程基准默认非原子计数（`:34-36,398-402`），应复用而非另建。
- **词表驻留/开放寻址**：SwissTable（<https://abseil.io/about/design/swisstables>）、F14（<https://github.com/facebookincubator/F14>）。适合固定 4096 词、200 万次重复查找；可由编译器识别“切片仅用于 dict 操作”并生成范围键或词 ID 路径。
- **流式解析/批量 IO**：CPython JSON 是整文档模型（<https://docs.python.org/3/library/json.html>）；liburing（<https://github.com/axboe/liburing>）面向批量异步 IO。H3 无 IO，批量读只对 F3/F4/E 类有直接意义；JSONL 更需要无 DOM 字段抽取或增量解析。
- **top-k 堆（条件性）**：CPython heapq（<https://docs.python.org/3/library/heapq.html>）。当前 H2 词表太小，只有扩到数十万/百万键或多个聚合桶时，泛型 heap/top-k 才值得优先。

## 5. 落地方案

1. **H2 字典 A/B 与 IR 验证 · M。** 用 100k/500k 词探针比较当前分支、`get`+赋值、`setdefault` 和显式 bump；检查 `dict_bump`/`try_get`。只写 `docs/opt-explore/scripts/08/`，不改正文源码。若融合未命中，再改 `src/opt/dict.py` 与 `src/lower/call2.py`；预期收益不确定，差异小于 1.5 倍记噪声。
2. **H2 范围键/词 ID · L。** 增加 `pa_dict_bump_bytes_range` 一类 ABI 或编译期切片-字典融合，涉及 `src/shared/runtime_abi.py:149-156`、`runtime/rt_api_containers.h:202-212`、`runtime/selfhost/dict_mod.py:1445-1537`、`src/lower/expr_gen.py`、`src/opt/dict.py`。必须保证 miss 时复制、命中时不保留临时指针、异常和扩容不悬挂。保守目标 1930→1300–1700ms；叠加驻留/前缀哈希的乐观估算 700–1100ms。
3. **H3 换行/数字解析 · M–L。** 先比较 `find(b"\n")` 与手写循环；再评估固定 schema 原生聚合函数或单遍扫描。落点为 bytes 方法 lowering、`runtime/selfhost/str_methods_mod.py` 或新 JSONL 运行时函数。通用输入仍须处理引号、转义、空白、嵌套、溢出和缺字段。保守 1111→800–1000ms，专门化后估算 550–800ms。
4. **`bytearray`/`memoryview`/链式块缓冲 · L（P1）。** 先支持 bytes 借用视图和可增长 bytearray，再改 F3/E4 拼接；风险是父对象生命周期、可变别名、GC 与 FFI 指针有效期。主要收益在流式文件/网络，H3 内存聚合收益较小。
5. **流式 JSON 与紧凑输出 · M–L（P1）。** 增加逐行字段抽取或 SAX 式回调；`json.dumps` 当前不支持自定义 separators（`docs/reference/compatibility.md:69`），H3 的 16 行输出不应优先改造。
6. **跨类原语 · P2。** 泛型 heap、u8 筛法、整数 radix、SIMD/BLAS；其中 BLAS/SoA/radix 会改变算法、内存布局或基准意图，需先确认是否允许。

## 6. 验证与度量

- 正确性：H2 保持哈希、词数和 top10；覆盖空串、全空白、单 token、换行/空格混合、重复词、扩容和键释放。H3 覆盖 16 类边界、长整数、缺字段和未来转义/引号。
- 性能：仅用现有 `build/win/pyadamas.exe build -O2` 编译几十行探针；建议 20 万/100 万规模，warmup 后至少 5 次取 min，记录命令、CPU 绑定和版本。完整基准由现有 runner 复跑。
- 编译证据：用 `asm`/IR 确认 H2 命中路径是否还有 `pa_bytes_slice`、`str_alloc_raw`、`pa_rc_temp`；H3 对比 `find`、数字解析和 list 自增的实际指令。
- 回归：运行 dict、bytes、JSON、heapq、file/net 相关测试；任何视图或范围键必须覆盖 GC、异常、线程共享、扩容和 FFI 调用期间的存活。
- 本报告未做 phase profiling；所有阶段占比和目标区间均为操作数估算，需以探针和 min 轮数据替换。

## 7. 优先级建议

- **P0**：H2/H3 分段计时与 IR/asm；验证字典融合、切片复制和换行扫描，确定最小可回退改动。
- **P1**：H2 范围键/仅 miss 复制；H3 原生或单遍解析；随后补 `memoryview`/`bytearray`/链式缓冲和流式 JSON。
- **P2**：泛型 heap、u8 筛法、radix、数值向量化/BLAS。
- 最小第一步是 **H2 缩小 A/B + 生成汇编检查**，而不是立即改语言对象模型。

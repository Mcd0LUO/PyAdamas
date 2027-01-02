# 17 · 标准库与自举运行时实现质量（“C 加速器”缺失）

> 快照 `da93b959`，含工作树未提交改动；只读源码，未编译/跑基准；性能数引自 BRIEF §1.1，目标值均为**估算**。

## 0. 汇总卡片

- 根因：csv/heapq/bisect/数字转换等热点仍是“带静态类型的 PyAdamas 源码+独立函数/模块边界”，缺 CPython 式 `_csv/_heapq/_bisect` 原生单元；每次调用仍付下标/RC/临时值/跨函数成本，O2 内联阈值与 Win64 关闭的 LTO 无法把小函数融成热循环。
- 最大单点收益（未实测，估算）：**csv `B4 1599.5ms→约 300–550ms（2.9–5.3×），难度 M**；C++184.4/Go225.0 为参照，非承诺。
- 现代模式（4）：① CPython 纯 Py+C 加速器双实现；② Go/Rust 汇编与查表原语（pdqsort、两位十进制表、栈缓冲 fmt）；③ lower intrinsic/`@native`/`.cpya` 胶水+LTO/`always_inline`；④ Hashbrown 批量容器与零分配迭代（AOT 等价为类型特化快速路径和融合 API）。
- 优先级：P0 csv 字节解析、十进制两位除法表、调用画像；P1 heap/bisect 原生叶、dict 融合、str 字节内核、json 画像后 C 化；P2 sort key、迭代协议、lru/Counter/re/hashlib。

## 1. 结论摘要

1. 已有 C 加速只覆盖外部库：`stdlib/zlib.cpya:5-7`、`_curlc.cpya:5-9` 用 `cmodule+link("*.c")+@extern` 接 zlib/libcurl，另有 `gzip/curl/shutil/tempfile_glue.c`；csv/heapq/bisect 无 glue 或 `_*` 加速文件（stdlib 枚举为 52 个 .py、5 个 .cpya、4 个 C）。
2. json/re/sha256/数字转换的 C 符号，实现仍在 selfhost：`json_mod.py:1873`、`re_mod.py:1968`、`sha256_mod.py:166`、`str_numconv_mod.py:660,172`；`runtime/*.c` 仅 15 个（GC/RC/线程/网络/异常），`rt_json_*.h`、`rt_re_match.h` 是声明/结构，非完整引擎。
3. 类型特化真实存在，不能说“全是解释执行”：heapq/bisect 钉 `list[int]`（`heapq.py:14-21`、`bisect.py:12-26`），sort 有 mode 分派（`sort_mod.py:341-361`），dict 有标量/数值/字符串 get 与 update 变体（`dict_mod.py:1244-1488,1772-1800`）。但函数间仍是普通调用，key 回调/混合类型/未知值/异常保留通用路径。
4. 跨模块优化受限：内联阈值 48 指令/12 块/24 站点/256 增长（`inline.py:5-8`），并有 unknown 返回、float、unknown 槽位守卫（`inline.py:122-130`）；O3 仅在 inline 后插 escape（`pipe.py:106-107,187-189`），且两负载 O3 escape 零命中、O2 32 槽中 14 个零变化（`generalization-dependencies.md:89-94,199-202`）。Win64 不支持 LTO；Linux LTO 仅单 import、纯 int、单基本块叶函数（`lto.md:13-15,32-50`），上述库均不满足。
5. 部分差距是语义/写法：csv 主动物化 `list[list[str]]`（`csv.py:139-152`），DictReader 双哈希查找（`csv.py:322-326,375-384`）；itertools 无迭代协议、全部 eager 成 list 且 tuple 打包（`itertools.py:16-18,87-93,165-186`）。与 Go 流式实现并非同构基准。

## 2. 现状与证据

### 2.1 编译形态

`runtime/selfhost/` 近 130 文件（含 `*_finish`），核心如 dict_mod 1839 行、json_mod 2000、re_mod 2207、str_methods 1813、numconv 720、sort 871；`bootstrap/runtime_selfhost_modules.py` 为清单，生成 C 如 `core_finish.c`（约120KB）。随运行时归档链接；**未做链接 map 核验，不能断言每个符号都保留**，但用户直接调用的 `pa_dict_*/pa_str_*/pa_json_*` 必在引用链。stdlib 是按 import 编译的模块缓存（`generalization-dependencies.md:230-232`），未引用模块不进镜像（链接提取层面同样未逐符号验证）。`rt_net.c` 1526 行是原生网络层；E4 441.5ms 对 C++439.8ms，网络 IO 非本分区主要矛盾。

### 2.2 能力核查

| 能力 | 形态与证据 |
|---|---|
| heapq | 纯 Py+int 特化；`heappush/pop/heapify` 调 `_siftdown/up`（`heapq.py:24-68`）；key 路径手写归并+并行 list（201-271） |
| csv | 逐字符状态机，无 C 加速；字段 append、每分隔符 join/建 row（`csv.py:69-136`）；writer 再嵌套字符扫描（171-240） |
| json | lower 按静态类型生成 `pa_json_*`，动态走 `*_any`（`json_calls.py:93-103,162-196`）；实现为 selfhost（`json_mod.py:1873` 等） |
| sort | 低级指针 Timsort、GC pin、多比较模式（`sort_mod.py:60-66,109-132,341-361,474-523`） |
| str 方法 | 原始字节/码点循环+`pa_str_method` 分发；join 有快路径（`str_methods_mod.py:369-386,656-810,913-988,1733-1740`）；`pa_str_char_at` 1667-1686 |
| 数字转换 | 非小整数逐位 `//10`+写字节，长度另扫，浮点多次 malloc（`numconv:138-231,490-611,660-723`）；小整数/短串有缓存（178-181） |
| ord/chr | 已下沉；ASCII 256 静态表、码点原子缓存（`call_gen.py:901-922`；`core_str_finish.c:258-286`） |
| collections | 无 `collections.py`；deque 经 `.pysig` 绑 `pa_deque_*`（`sigs/collections.pysig:1-43`），Counter 等为编译器原生构造器（`natcls.py:14,27,632`），deque 逻辑在 `deque_mod.py` |
| itertools | 状态机在 `itertools_mod.py`，扩展 eager 返回 list；starmap 仅 0–8 参特化（`itertools.py:108-142`） |
| functools | reduce 走 ABI 垫片（`functools_mod.py:13-53`）；lru_cache 是编译器合成装饰器、泛型签名（`class_desugar.py:234-252`、`pymod_a.py:388-394`）；`cache` 不缓存（`stdlib/functools.py:50-51`） |
| re/hashlib/bisect | re 为 2207 行 selfhost（`re_mod.py:1968`），C 侧仅 Match 结构（`rt_re_match.h:13-24`）；sha256 同理（`sha256_mod.py:166`）；bisect 纯 Py、key 回调在循环内（`bisect.py:12-27,53-71`） |

### 2.3 热点观察

- **csv**：`len(text)` 已外提（`csv.py:77`），但每字符仍求 `len(escapechar/quotechar)` 并走转义/引号/换行/分隔分支（80-130）；ASCII 单字符命中静态表，**不产生每字符 malloc**，成本在 list 增长、字段 join、RC 与分支。DictReader 每行建 dict，且 `k in row` 后 `row[k]` 双哈希（322-326、375-384）。
- **heap/bisect**：比较已整数化，但 `_sift*` 是独立函数，循环内重复下标与 `n` 判定；key 回调动态调用。是否被内联受 48 指令等阈值限制，**未出汇编不能断言**；跨模块用户→heapq 的调用确定无法被当前 LTO 改写。
- **数字转换**：`pa_str_from_i64` 逐位除法（187-197），没有两位表/`//100`；`pa_str_to_f64` 等有多次 malloc（747-766）。
- **dict**：探测/墓碑/扩容在 `dict_core.py:58-119`，get/update 已有类型专用入口；通用 `update` 仍是逐键 ABI 循环（`dict_mod.py:1772`）。P39 实测下标是“内联守卫+慢路径调用”，静态 call 数会高估实际开销（`generalization-dependencies.md:50-58,115-125`）。

## 3. 根因（估算占比）

1. **缺 C 加速层、热循环抽象过高（估 50–70% 为容器/字符串/分支）**：对照 CPython `_csv/_heapq/_bisect` 的 C 缓冲区与循环；csv 每字段 append+join、heap 跨函数调用。
2. **字段/行/字典级分配与 RC 流量**：P39 在 str_build 见 36 次 cleanup、27 次 `rc_dec_slow`、17 次 temp（`generalization-dependencies.md:126-136`）。
3. **跨模块内联/LTO 缺位**：阈值、ABI 守卫、O3 零命中与 Win64/窄子集 LTO 共同封死“全程序小函数融合”。
4. **算法与迭代模型缺口**：eager 物化、tuple 打包、key 回调、Counter 无批量更新；H2/H3/F3/B2 的中间 list/dict 可能与算法同量级（**需 profile**）。
5. 浮点/区间事实丢失是次级因素（除法修正，`generalization-dependencies.md:59-72,140-158`），不宜排在 csv/分配之前。

## 4. 可借鉴模式

- **CPython 双实现**：Python 保语义/错误，C 只做热路径。来源：`_csv` <https://github.com/python/cpython/blob/main/Modules/_csv.c>、`_heapq` <https://github.com/python/cpython/blob/main/Modules/_heapqmodule.c>、`_bisect` <https://github.com/python/cpython/blob/main/Modules/_bisectmodule.c>、`_json` <https://github.com/python/cpython/blob/main/Modules/_json.c>、`_sre` 目录 <https://github.com/python/cpython/tree/main/Modules/_sre>。落点：复用 `.cpya`+`link(glue.c)`；窄契约只接已特化 `list[int]/str`，不匹配回退 Py。
- **Go/Rust 原语下沉**：Go pdqsort（<https://github.com/golang/go/blob/master/src/slices/sort.go>）、strconv 十进制表（<https://github.com/golang/go/blob/master/src/strconv/itoa.go>）；Rust 栈缓冲 fmt（<https://github.com/rust-lang/rust/blob/master/library/core/src/fmt/num.rs>）。落点：两位/分块十进制；sort 先做整数 key 缓存与比较内联，再评估 pdq。AOT 无运行时重编译，特化只能来自静态类型/PGO/离线反馈；PGO 现仅 SysV 布局提示且与 LTO 互斥。
- **intrinsic 与 AOT 内联**：json 的 lower 描述符、deque 的 `@native`、`pymodimp` 分派已是先例；C 壳对 RC/字符串分配用 `static inline always_inline`（`core_finish.c:771,2403`、`rt_gc_internal.h:88`）。LLVM 属性见 <https://llvm.org/docs/LangRef.html#function-attributes>。跨模块 LTO 须等摘要失效、循环导入、可变绑定与多模块约束放开（`generalization-dependencies.md:221-240`），不能为 csv 临时放宽。
- **Hashbrown/紧凑 dict 批量原语**：<https://github.com/rust-lang/hashbrown>、CPython dict <https://github.com/python/cpython/blob/main/Objects/dictobject.c>。落点：`fromkeys` 预分配、`setdefault` 查找+写入合一、`update` 批量转换、Counter 更新融合；保留 RC、扩容写屏障、插入失败与异常顺序。

## 5. 落地方案（目标为未实测估算）

| 方案·落点 | 难度 | 收益估算（用例 当前→目标） | 约束 |
|---|---|---|---|
| csv 解析 C 化：新增 `csv_glue.c`/`csv.cpya`（或 `rt_csv.c`），字段 C 缓冲，返回现有 `list[list[str]]`，`csv.py:_parse` 作回退；DictReader 双查改一次 get-or | M；DictReader 另 S | B4 1599.5→约 300–550ms（2.9–5.3×） | 引号/转义/CRLF/空行/异常/Unicode 对齐；半构建行与临时串不得泄漏；eager 语义不变 |
| 十进制分块：`numconv` 两位表+`//100`，合并长度与写缓冲；负数/bigint/缓存路径不动 | S–M | B10 1170.7→约 700–950ms（1.2–1.7×，乐观<2×） | 溢出/前导零/异常；nanbox 解包与小串缓存顺序；浮点另做且受严格语义约束 |
| 调用画像：`asm` 统计 call/`pa_list_*`/RC 站点，O2 vs O3；只度量不改默认 | S | 决定后续 C 化或内联/原生属性，避免盲改 | 遵循 ablate 与 3% 回归规则（`generalization-dependencies.md:212-219`） |
| heap/bisect 原生叶：`pa_heap_*`、`pa_bisect_*`，int/float 分开；key 仍走回调通用路径 | M | G5 502.4→约 260–380ms（1.3–1.9×）；G1 994→约 700–850ms（1.2–1.4×） | 空堆/负索引/`IndexError`；key 函数类型钉扎；不静默恢复 float 误当 int（`heapq.py:14-21`） |
| dict 融合：`fromkeys` 预分配、`setdefault` 合一、`update` 批量转换、Counter 复用 | M | G3 1536.8→约 800–1100ms（1.4–1.9×）；B2/H2 待 profile 拆分 | RC 顺序、tombstone/resize、子类/未知键、迭代中修改限制 |
| str 字节内核：split/replace/find 的 C/SIMD 或 `memchr` 路径，ASCII 快、Unicode 回退 | M | B2/F3/H2 字符串部分约 1.3–2×，端到端不承诺 | 负索引、maxsplit、空分隔符、surrogate；输出 list 与临时串生命周期 |
| json：先画像 `unknown/*_any`；若占主导再做 C 解析/编码（可复用 `rt_json_*.h`），否则优化 RC/拼接 | M–L | B5 2179.0→约 500–900ms（2.4–4.4×，强估算） | 严格错误/重复键/整数范围/浮点格式/转义/排序键；sample 仅类型不求值（`json_calls.py:193-196`） |
| P2：sort key 缓存/pdq、itertools 迭代协议、lru 键特化、Counter/re/hashlib | M–L | 无可靠单项 ms（G2 196.2 已近 C++；d6 非 ultra），按真实 profile 排期 | 稳定性、比较异常、生成器帧/取消/RC、关键字与不可哈希键、正则捕获、哈希正确性 |

**O3/LTO 能否先缓解**：不能作为主方案。O3 仅多 escape，且现有负载零命中；Win64 忽略 LTO，Linux 窄子集不含含循环/字符串/异常/回调的库。短期现实组合是“无异常叶函数模块内拆分/`static inline` + 稳定原语走 C ABI”；跨模块 LTO 待摘要与模块不变量放开（`lto.md:22-24,51-59`、`generalization-dependencies.md:223-240`）。

## 6. 验证与度量

本轮按约束未编译。建议在 `docs/opt-explore/scripts/17/` 放 heap/bisect、csv、数字往返三个几十行程序，warmup 后多轮取 min，分别 `-O2`/`-O3`；命令：

`$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'; & 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 -o 17-x.exe 17-x.py`

用 `asm` 统计 `pa_heapq_*`、`pa_csv_*`、`pa_str_*` 的 call 与 RC/list 站点。回归优先 `tests/run/stdlib_audit_*` 及 heap/csv/numconv；验收要求语义零 diff、min 轮可复现，≥2× 才宣称数量级，1.5–2× 标趋势；记录体积/编译耗时/内存，每项独立可回退。

## 7. 优先级建议

- **P0 最小第一步**：先做调用画像与 csv 字节解析/DictReader 双查；并行两位十进制表。若画像证明分配/调用占比不高，立即转向融合分配，不盲目 C 化。
- **P1**：heap/bisect、dict 批量 API、str 内核；json 须先确认动态路径占比。
- **P2**：sort/itertools/lru/Counter/re/hashlib 与跨模块 LTO 扩展；G2 等已接近 C++ 的项不优先。

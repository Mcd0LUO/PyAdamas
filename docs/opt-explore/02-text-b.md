# 02 · B 文本处理

> 只读探索；除本报告与 `scripts/02/` 下的探测脚本、汇编文本外，未修改 PyAdamas 源码。
>
> - 基准快照：`build/ultra-result.md`，生成于 2027-01-02 00:26（Windows 11、32 逻辑核、P 核 4）。
> - 编译器/运行时：`build/win/pyadamas.exe`，文件时间 2027-01-01 23:05；相关 `runtime-selfhost-win64` 目标同为 23:05 左右。
> - 源码修订：`HEAD=da93b959`。工作树另有 116 项未提交改动，其中包括 `bootstrap/runtime_selfhost_core_str_finish.c`、`runtime/selfhost/*` 等；以下行号对应本次读取的磁盘工作树，不代表已提交基线。
> - 最近相关提交均已在当前历史中：`531f4b43`（`Fuse str(int) + str into pa_i64_concat_str`）、`95becc9c`（`speed up flat str.join`）、`6f1a35fa`（`str bump` 与 typed dict 快路径）。

## 1. 汇总卡片

| 用例 | 当前 ms / 分数 | C++ / Go ms | 首波工程目标（估算） | 深度专项目标（估算） | 第一瓶颈 | 难度 |
|---|---:|---:|---:|---:|---|---|
| B1 `str_build` | **591.5 / 26.4** | 155.9 / 278.2 | 300–400 | **170–260** | `bytes(list)` 后又把 bytes 物化成 int list；逐字节 FNV 走通用下标/迭代路径 | M |
| B2 `wordfreq` | **2651.6 / 9.1** | 458.4 / 240.6 | 1300–1800 | **550–900**；理论 C++/Go 对标约 250–460 | 每次循环的 lookup + update 两个运行时调用、bytes 键探测/RC/值写回；当前分支未命中 `pa_dict_bump` | H |
| B4 `csv_sum` | **1599.5 / 11.5** | 184.4 / 225.2 | 400–650 | **200–320** | 多次逐字节扫描、重复 `pa_bytes_at`、边界检查和手写数字解析；不是 `csv`/`int(str)` 路径 | M |
| B5 `json_parse` | **2179.0 / 6.8** | 148.2 / 245.4 | 650–900 | **250–400**；通用 DOM JSON 再深一层也难低于 C 流式解析量级 | 手写递归对象方法调用、逐字节下标、字符串/数字扫描；且没有利用“只聚合、不建 DOM”的形状 | H |
| B8 `utf8_scan` | **2182.2 / 7.6** | 166.3 / 224.4 | 350–600 | **180–280** | 192 MB 输入上的逐字节比较、下标调用、分支和 UTF-8 长度判断；无 SIMD/查表批处理 | M |
| B10 `num_roundtrip` | **1170.7 / 8.6** | 101.0 / 227.0 | 350–550 | **160–260** | `str(int)`、`encode()`、bytes 迭代 FNV、`int(str)` 多阶段分配与扫描；10 万级整数不命中小字符串缓存 | M |

**分类得分估计：**

- 现状：B 类几何均值 **10.3**。
- 若首波只做“字节扫描/字典计数/数字转换”的局部 C 辅助函数与 IR 融合，按表中保守区间的中值估算，几何均值约 **30–45**。
- 若 B2 的一次性更新、B4/B8 的批处理扫描、B5 的流式聚合解析均落地，乐观工程区间约 **55–70**。
- 只有在运行时对象模型、RC、字典哈希表和解析器都进一步接近 C++/Go 专用实现时，才可能稳定逼近各用例的 100 分；当前证据不足以承诺全部分类达到 80 分以上。

以上时间是**基于源码路径、本地单次微基准和 C++/Go 结果的工程估算，不是新的完整基准结果**。完整用例仍需在固定 CPU、绑核、多轮取 min/median 后验证。

## 2. 基准口径与一个容易误判的前提

`ultra-bench/pya/main.py` 的计时边界决定了哪些分配应计入：

- B1：`t0` 位于 `digs=[0]*60` 之后、60 万轮循环之前；`bytes(digs)`、FNV 扫描和结果校验都在计时内。
- B2：4096 个键和 LCG 状态在计时外构造；计时内是 1000 万次查找、计数更新。
- B4：CSV 文本构造在计时外；计时内是 500 万行的解析与汇总。
- B5：`build_json()` 构造 JSON、`JsonAgg(buf)` 构造都在 `t0` 前；计时内主要是 `parse()`。因此 B5 报告不应把 JSON 字符串构造、`join`、f-string 计入 2179 ms。
- B8：192 MB 输入在计时外分配；计时内是 UTF-8 校验、码点求和与异常计数。
- B10：300 万次循环中的整数生成、`str()`、`encode()`、字节扫描、`int()` 和校验均在计时内。

另外，B4 虽然叫 `csv_sum`，但**当前被测代码没有调用 `csv` 模块，也没有调用 `int(str)`**。它是固定列格式的手写字节扫描：

```python
# D:\code\py\ultra-bench\pya\main.py:360-377
while p < n:
    ...
    while p < n and buf[p] != 10:
        ...
    # 数字解析
    val = val * 10 + (b[p] - 48)
```

因此“CSV 库加速”或“`int()` 数字转换加速”对 B4 直接收益有限；B4 的主要机会是**扫描器、边界检查和数字解析的整体特化**。

B5 同理：被测 `JsonAgg` 是手写解析器，**没有走 `json.loads`，也没有使用 C 或 stdlib JSON 解析器**。通用 `json` 模块中的 `pa_json_parse`（`runtime/selfhost/json_mod.py:1873`）会构造动态 dict/list/str；即使把它优化，也不等于 B5 的最优形态。B5 只需要聚合 `s`、`a`、`b`、`tag`，可以不建立 JSON DOM。

## 3. 六个用例实际使用的类型和 API

| 用例 | 输入与核心操作 | 实际热点形态 |
|---|---|---|
| B1 | `bytes`、`list[int]`、`bytes(list)`、`for c in bytes`、`len`、FNV 乘法和掩码 | 每轮先把 60 个整数复制成 bytes，再把 bytes 复制成迭代用的 int list；两个 60 字节顺序复制加逐字节运算 |
| B2 | `dict[bytes,int]`、`bytes` 键、`in`、下标读取、赋值、LCG 取模 | 4096 个 3–8 字节键；每次循环至少有一次 lookup/try-get 和一次 set/update，旧值/新值走整数与 RC 路径 |
| B4 | 大 `bytes`、随机下标、`len`、`while`、逐字节比较和 `c-48` | 换行、逗号、标签、数字多段扫描；每个 `buf[p]` 在当前 O2 生成代码中是独立运行时调用，而不是稳定的直接内存加载 |
| B5 | `bytes`、`JsonAgg` 方法、递归 `parse_value`、`skip_ws`、`parse_string`、数字解析、属性读写 | 每个 JSON 字段和嵌套值都有类方法调用、对象属性访问、下标和分支；解析期不产生完整 JSON 对象树，但有聚合器状态读写 |
| B8 | 192 MB `bytes`、随机下标、`len`、长度分支、码点累加、非法字节计数 | 对 ASCII、2/3/4 字节 UTF-8 分别做分支；边界条件、负索引语义和逐字节运行时访问共同形成开销 |
| B10 | `int`、`str(int)`、`str.encode()`、`for c in bytes`、`int(str)`、`len`、FNV | 数字格式化、UTF-8 编码、字节迭代、十进制解析四段串行；数值范围约 100000–100099，不命中 ±999 字符串缓存 |

B 类没有直接使用 `ord()`；字节下标本身得到 0–255 的整数。B10 的 `s.encode()` 后再 `for c in raw` 还会产生一次 bytes 到迭代列表的转换。

## 4. 运行时现状：对象、哈希、字典、数字和 UTF-8

### 4.1 字符串/bytes 表示：有长度、哈希和 SSO，但不是完整 PEP 393 可变宽 Unicode 模型

`runtime/rt_api_layout.h:10-26` 定义了 str/bytes 共享的四词头：

```c
typedef struct {
    int64_t pub;    // str: code points; bytes: byte length
    int64_t len;    // UTF-8 bytes / byte length
    int64_t chash;  // 0 means not computed
    const char* data;
} PyAdamasStr;
```

- bytes 的 `pub == len`，可直接按字节访问。
- str 同时维护码点数和 UTF-8 字节长度；非 ASCII 下标、切片、`encode()` 等可能需要边界扫描、复制或缓存的 Unicode boundary index。
- 布局注释明确哈希独立于可选 Unicode 索引，即使 SSO 也如此。
- 有 `PYADAMAS_STR_INLINE_MAX=15`、`STR_SSO_OBJ_SIZE` 和字符串池/SSO 快速释放逻辑（`runtime/rt_api_layout.h:20`、`bootstrap/runtime_selfhost_core_finish.c:873-948`、`runtime/rt_rc.c:82-101`）。但 SSO 快路径还要求非 GC 阶段、RC 索引关闭、无诊断/统计等条件；B1/B8/B10 的长 bytes 或编码结果通常仍走普通分配。B2 的 3–8 字节键可能进入短串池，但这不能消除哈希读取、探测、RC 和字典更新调用。
- 当前模型更接近“UTF-8 字节存储 + 码点长度/索引”，**不是 PEP 393 的 ASCII/1-byte/2-byte/4-byte 紧凑字符 kind 模型**。对纯 bytes 基准影响较小；对 B5 这类 UTF-8 JSON 字符串解析，切片和码点操作仍可能有额外成本。

### 4.2 bytes 迭代与下标：都有明确运行时边界

`src/lower/for_cls.py:74-83` 对 `for c in bytes` 生成 `pa_bytes_to_list`：

```python
sym_x = "pa_bytes_to_list"
```

`runtime/selfhost/range_sb_mod.py:125-137` 的实现是：

```python
out = rt.pa_list_new(n, 0)
src = s.data
dst = out.data
while i < lim:
    dst[i] = src[i]
    i += 1
```

即先分配长度为 `n` 的 int 槽数组，再逐字节复制。这里的 int 是 PyAdamas 自身的 tagged/整数槽表示；0–255 小整数通常不需要每次 malloc，但**仍然有整块列表分配、8 字节/项写入、后续列表加载和长度维护**，并不是直接遍历原始 `uint8_t`。

普通 bytes 下标走 `pa_bytes_at`。本次 O2 汇编中，代表性的 `while i < n: c = b[i]` 循环保留了每轮：

```text
call pa_bytes_at
```

而 `for c in b` 循环保留：

```text
call pa_bytes_to_list
```

随后是对生成 list 的下标读取。`for_cls.py:144-188` 只在部分满足“迭代器是 list、循环体可证明等”的形态下把列表下标改成 `index.get.unchecked`；B4/B8 这种随机下标和多段扫描不会因此变成原始 data 指针直读。

### 4.3 字典：哈希可缓存，但 bytes 计数仍有多次 ABI 调用和通用探测

B2 键类型为 `dict[bytes,int]`。字符串/bytes 哈希实现位于 `runtime/selfhost/dict_mod.py:183-211`：

```python
def mix64(x): ...
def _str_hash_bytes(data_a, n):
    h = 1469598103934665603
    while i < n:
        h = (h ^ _rd8(data_a + i)) * 1099511628211
        i += 1
    return h if h != 0 else 1

def _dict_str_hash(s):
    h = _rd64(s + 16)
    if h != 0:
        return h
    return _str_hash_miss(s)
```

因此 B2 对同一个 bytes 对象反复查表时，**FNV 哈希本体只在首次计算，之后主要是读 `chash`**。把 B2 的主要成本写成“每次都重新 FNV”并不准确。更准确的成本是：

1. 每次 lookup/set 仍跨越运行时 ABI；
2. 通用字典路径要处理 key kind、哈希槽、相等函数、版本号、tombstone、插入顺序和 RC；
3. 探测使用 32 位 index 槽中的 8 位 tag，命中 tag 后再比较完整 hash、长度和字节内容；
4. B2 的显式 `if key in counts: counts[key] = counts[key] + 1` 至少形成 membership+get 融合后的 `pa_dict_try_get`，以及一次 `pa_dict_set`；当前生成汇编中能看到这两个调用，**没有** `pa_dict_bump`。

`src/opt/dict.py:801-846` 有 `dict_bump` 与 `dict_tryget` 两个 pass，`pa_dict_bump` 的 C 实现也在 `bootstrap/runtime_selfhost_core_finish.c:2689` 起提供文本键缓存哈希、指针相等和整数计数更新。但它的主要 IR 模式是：

- `d[k] = d.get(k, default) + delta`；或
- `d[k] += 1` 这类可恢复为 `get_or + add + set` 的增广赋值。

B2 源码是带分支的 `if in / get / set`，本次编译产物没有把它变成一次 `pa_dict_bump`。另外，`src/backend/o2_append.py` 的 `emit_str_bump` 有更窄的 `dict[str,int]`、身份驻留键等条件；B2 是 `dict[bytes,int]`，不能只靠这个 str 专用汇编快路径覆盖。

字典还维护插入顺序链表、order snapshot 和独立 entries/index（见 `runtime/rt_api_layout.h:85-104`）。B2 只有前 4096 个键是新插入，之后主要是更新；插入顺序元数据对稳态更新影响有限，但会增加通用 `pa_dict_set` 的分支和写回成本。

### 4.4 整数转字符串/字符串转整数：已有长度阶梯、小整数缓存和常量除法，但没有十进制块表

`runtime/selfhost/str_numconv_mod.py:116-203`：

- 先按位数选择长度；
- 正数循环使用 `q = u // 10`、余数写数字；
- 负数走通用 64 位除法辅助；
- 个位数有 `pa_char_str` 快路径；
- 缓存范围由 `PA_INT_STR_CACHE_N=1000` 控制，即约 `[-999,999]`，可由 `PYADAMAS_STR_INT_CACHE=0` 关闭（`bootstrap/runtime_selfhost_core_str_finish.c:190-231`）。

B10 的值约为 100000–100099，**不命中整数转字符串缓存**。当前正数除以常量 10 通常会被原生编译器转成乘法/移位序列，不应简单描述成“每条数字都硬件 `div`”；但仍是逐位写、逐位结束判断，且格式化后还要编码和扫描。

`pa_str_to_i64`（`str_numconv_mod.py:660-722`）支持空白、符号、`0x/0o/0b`、下划线、溢出检查和逐位累加；十进制热路径是 `acc = acc * 10 + digit`。它没有使用 2 位/4 位十进制块查表，也没有像浮点那样的 Ryu/Grisu 算法（Ryu/Grisu 本身主要解决浮点最短表示，不应误用作普通 i64 十进制转换方案）。

### 4.5 UTF-8：没有 SIMD 校验或批量长度分类

B8 直接手写 UTF-8 合法性和码点长度判断，输入为有效但混合 ASCII/2–4 字节的固定模式。当前没有发现面向该路径的 SIMD UTF-8 validation、查表分类或批量码点求和。

通用 `bytes.decode` 位于 `runtime/selfhost/str_codec_mod.py`，但 B8 没有调用 `decode()`；它需要的是**校验 + 累加**，不是生成 Python str。即使后续优化 `decode()`，也不能自动消除 B8 的逐字节分支。

### 4.6 JSON/CSV：被测路径是手写扫描，通用 JSON 也是自托管递归解析

B5 的 `JsonAgg.parse_value`、`parse_string`、`skip_ws` 等位于 `ultra-bench/pya/main.py:384-518`。每个对象字段、字符串、数字和嵌套值都会经历方法调用、`self` 属性访问、边界判断和字符串/数字扫描。

通用 JSON 入口 `pa_json_parse` 位于 `runtime/selfhost/json_mod.py:1873`，动态值递归在 `_jp_value`、`_jp_dyn_object`、`_jp_dyn_array`、`_jp_dyn_value`（约 1560–1872 行）。它面向完整 Python 对象图，会创建 dict/list/str。B5 不构造对象图，因此更适合：

- 固定 schema 的无 DOM 流式 C 解析器；或
- 能识别 `s/a/b/tag` 字段并只做聚合的专用生成内核。

B4 同理。其输入是无引号、无转义的固定 CSV；当前没有 csv 模块的引号/换行/转义状态机需求。专用扫描器必须保留“带引号 CSV、异常格式、CRLF、空字段”等通用回退，但热路径可以假定固定语法并在失败时回到通用实现。

### 4.7 最近三项优化在 B 类计时区的实际覆盖面

- `Fuse str(int)+str`：当前 ABI 中有 `pa_i64_concat_str`（`runtime/rt_api_text.h:128-129`），但 B4 的格式化发生在计时结束后，B5 的 f-string 构造也在计时前，B10 是独立 `str(v)` 而非字符串拼接。因此它不是这六个计时内核的直接热点。
- `flat str.join`：B1 不做 `join`；B5 的 `join` 在 `build_json()` 中且位于计时外。B 类六个计时用例没有直接的 `str.join` 热点。
- `str bump` / typed dict：`dict[str,int]` 身份键和 `d[k]=d.get(k,0)+delta` 形态有更直接的融合；B2 是 bytes 键、分支式 count 更新，当前汇编仍是 `pa_dict_try_get + pa_dict_set`。

这不是说这些优化无效，而是说它们对本次 B 分区的端到端分数覆盖有限；不应把 B2/B4/B5/B8/B10 的差距归因到“最近 commit 没生效”。

## 5. 本地定向探测

脚本已保存：

- `docs/opt-explore/scripts/02/02-bytes-int.py`
- `docs/opt-explore/scripts/02/02-dict-bytes.py`
- 对应的 `02-bytes-int.s`、`02-dict-bytes.s` 汇编文本。

命令：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'
$d='D:\code\py\PyAdamas\docs\opt-explore\scripts\02'

& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 `
  -o "$d\02-bytes-int.exe" "$d\02-bytes-int.py"
& "$d\02-bytes-int.exe"

& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 `
  -o "$d\02-dict-bytes.exe" "$d\02-dict-bytes.py"
& "$d\02-dict-bytes.exe"
```

单次、未绑核、未多轮的输出：

```text
bytes_for 4292384384 184.658
bytes_index 4292384384 202.201
int_format 1531376003 40.582
int_parse 1843612032 63.184
roundtrip_encode_bytes 3522156453 184.164
dict_bytes 4078 4078 1010.059
```

解释边界：

1. 16 MB 字节扫描中，`for c in b` 约 185 ms、下标循环约 202 ms；两者同量级，`for` 略快，但都约为 **80–90 MB/s**，与 B8 官方结果约 88 MB/s 一致。该差异不足以单独证明迭代器设计更优，只能说明两种通用字节访问都未达到 C++ 顺序扫描的吞吐。
2. 30 万次整数格式化约 41 ms、解析约 63 ms；包含编码和字节 FNV 的往返约 184 ms。单次结果受负载和计时分辨率影响，不能外推为 B10 的精确分段占比，但能确认“格式化、编码/扫描、解析”是可分离的多个成本。
3. 200 万次 B2 形态字典更新约 1010 ms（约 505 ns/次），与官方 1000 万次 2651.6 ms（约 265 ns/次）存在明显差异。它是单次、不同键分布和机器状态下的探测，**不能作为 2 倍结论**；只用于确认当前生成代码包含 try-get/set 两个调用，且没有 `pa_dict_bump`。
4. 汇编中可直接看到：
   - bytes 迭代：`call pa_bytes_to_list`；
   - bytes 随机下标：`call pa_bytes_at`；
   - 编码：`call pa_str_encode`；
   - 整数格式化/解析：`call pa_str_from_i64`、`call pa_str_to_i64`；
   - bytes 字典更新：`call pa_dict_try_get` 与 `call pa_dict_set`。

## 6. 现代模式与 PyAdamas 对应关系

### 6.1 字节顺序扫描：直接 `uint8_t` 游标、融合转换和 SIMD 分类

CPython 的 bytes 迭代不需要把整个 bytes 转成 Python int list；小整数可由 tagged/缓存表示，循环状态只需指针和索引。PyAdamas 当前的 `pa_bytes_to_list` 是额外的整块复制。

可落地形态：

- 对可证明只读、无逃逸、长度不变的 bytes `for` 循环生成“数据指针 + 长度 + 游标”的直接遍历；
- 对 B1 这类 `bytes(list)` 后立即扫描的模式，做 list→bytes→扫描的融合，避免生成中间 bytes 后再生成 int list；
- 对 B4/B8 的随机下标和边界检查，在循环可证明 `i<n`、`i+1<n` 且 bytes 不可变时生成 unchecked data access，异常路径保留现有 `pa_bytes_at`；
- B8 的 UTF-8 合法性和长度分类可使用 simdutf 一类 SIMD/查表方法；ASCII 连续段批量处理，多字节边界和非法序列走标量慢路径。

B10 的 FNV 也可以与 `encode()`、数字格式化组合成一个 C 辅助内核，但必须保留编码错误、Unicode 边界和溢出语义。

### 6.2 字典计数：文本键一次探测、一次更新/插入，并用分组 tag 降低探测成本

现有字典已经有 8 位 hash tag、开放寻址、缓存 hash 和文本键长度比较；不需要照搬完整 SwissTable 才能拿到第一波收益。更直接的是：

- 为 bytes/text 键提供与 `pa_dict_bump` 同等级的“查找—更新—插入—RC”一体函数；
- 扩展 IR 融合，使 B2 的 `if key in d: d[k]=d[k]+1 else: d[k]=1` 分支也能转成 count helper，而不是要求源码改成 `+=` 或 `get(...,0)`；
- 对稳态更新省略新键插入、顺序链表和不必要的 value RC 写回；对 `int` 值和已 tagged 的小整数使用快速所有权路径；
- 若未来键表显著增大或哈希冲突上升，再评估 Abseil SwissTable/Hermes 式 16 字节分组控制字与 SIMD 比较。B2 只有 4096 个短键，线性探测本身未必是首要瓶颈，**不能把 SIMD 哈希表当作第一收益承诺**。

### 6.3 整数十进制：块查表、快速除法和编码扫描融合

当前正数除法在原生代码生成中已是常量除法优化；进一步空间在于：

- 2/4 位十进制块查表，减少循环次数和依赖链；
- `str(int)` 后立即 `encode()` 或 FNV 时复用同一块输出缓冲，避免 `PyAdamasStr`、bytes、int list 三次内存阶段；
- `int(str)` 对纯十进制、无下划线/符号/前缀的热路径使用固定宽度快速解析，保留通用 `int()` 的空格、符号、base、下划线、溢出和错误消息慢路径；
- 小整数缓存继续用于实际高频范围；B10 的 10 万级数值可考虑按基准分布做容量/分档评估，但不能无边界扩大缓存。

Ryu/Grisu 对 B10 不是直接方案；它们解决浮点格式化。

### 6.4 CSV/JSON：固定语法的无 DOM 流式内核 + 通用语法回退

B4 可增加专用 CSV 聚合 C 函数：

- 一次或两遍扫描同时完成换行、逗号、数字和标签定位；
- 对无引号、无转义、列数固定的输入使用 SIMD 换行/逗号查找或严格查表；
- 数字解析直接写入 `i64` 累加器，不创建字符串；
- 检测到引号、转义、CRLF 差异、列数错误、非法数字或超宽整数时回退现有通用解析/异常路径。

B5 更适合 schema-specialized streaming parser：

- 不构造 dict/list 树，只维护 `s/a/b/tag` 聚合状态；
- 字符串解析时只在需要字段匹配和校验时复制/比较，数字直接累加；
- 对对象边界、字段名、数组结束使用可预测的状态机和批量字符分类；
- 保留完整 JSON 错误位置、重复键、转义、Unicode、深度限制和异常语义；
- 通用 `json.loads` 仍可保留 DOM 实现，但不把它作为 B5 的唯一加速手段。

simdjson 的 on-demand/流式思想可参考，但必须注意其“懒解析 DOM”仍可能保留文档内存和字段访问成本；对 B5 这种纯聚合，C 生成式扫描或专用状态机可能更合适。

### 6.5 字符串表示、驻留和编码

- 对 `dict[bytes,int]` 的重复键，已有 hash 缓存和指针相等快路径；若键来自解析器或切片，可增加短 bytes 驻留/实习（interning）或内容哈希缓存，但必须处理可变性、生命周期、重复键和 RC。
- B5 字段名固定，可在编译期把字段名解析成枚举/字段 ID，避免每次 `parse_string` 后进行完整 bytes 比较；这属于静态 schema 特化。
- 对 ASCII bytes，编码/解码可走 memcpy 或 SIMD；对非 ASCII，保留 UTF-8 校验和码点索引。
- 不建议为了 B 类六个用例直接重写为 PEP 393 多宽度字符串。当前主要瓶颈是字节扫描、容器调用和解析状态机；全量改字符串表示会影响 RC、切片、索引、hash、FFI 和所有 stdlib，风险远高于局部 C 内核。

## 7. 落地顺序与验收

### P0：低语义风险、可独立回退

1. **bytes 顺序扫描快速路径与融合。**
   - 直接 data 游标、去边界检查、`pa_bytes_to_list` 消除；
   - 覆盖 B1/B8/B10 的纯顺序循环；
   - 异常、负索引、切片、bytes 可变性和迭代器失效语义保留在慢路径。
2. **文本键计数一体函数和 IR 分支融合。**
   - 让 B2 形态的 `if in/get/set` 也能形成 count bump；
   - bytes 键使用缓存 hash、长度快速判断、memcmp 和插入/更新合一；
   - 回归键相等、不同对象同值、`None`/自定义 `__eq__`、嵌套字典、默认工厂、删除后复用槽位和 RC。
3. **B10 数字格式化/编码/扫描局部融合。**
   - 先做输出缓冲复用和 FNV 合并；
   - 再评估十进制块查表；
   - 不改变溢出、负号、前导零、下划线、base 和错误类型。

### P1：固定语法扫描器与解析器特化

4. **B4 CSV 专用聚合内核。**
   - 固定列数和无引号热路径；
   - 通用 CSV 语义失败时回退；
   - 校验 500 万行之外的 CRLF、引号、逗号、空字段、非法数字、超范围和异常消息。
5. **B5 无 DOM 聚合解析器或字段 ID 化。**
   - 可先做字段名编译期映射、字符串扫描与数字解析融合；
   - 若仍然受递归方法调用限制，再做 C 流式实现；
   - 重点回归转义、Unicode、嵌套对象/数组、重复键、深度限制、错误位置和部分写入后的异常状态。
6. **B8 UTF-8 批量分类与码点归约。**
   - 先做查表/ASCII 运行段，再考虑 SIMD；
   - 非法字节按 Python 语义继续计数并在最后抛错，不能只返回校验布尔值。

### P2：体系性优化

7. 用调用边/热点 profile 决定是否扩大 `dict_bump`、bytes 迭代、CSV/JSON 辅助函数的内联和克隆。当前 PGO 主要用于入口基本块布局，尚未形成调用边驱动的内联决策；B5 的大方法和递归也仍可能落在现有内联门槛外。
8. 评估字典分组探测、字符串驻留和 PEP 393 风格表示。这些改动影响面大，应在 P0/P1 获得真实端到端数据后再做，不应先以“现代数据结构”为名重写核心对象模型。

### 建议的测量和正确性门槛

- 每个方案至少在同一机器、绑核、固定输入、warmup 后取多轮 min/median；报告 CPU 频率、并发度、编译选项、链接器和是否启用 PGO/LTO。
- 微基准只用于判断调用形态和方向，不能替代完整 ultra-bench。
- 正确性优先复用 `tests/run`、`tests/modules`，并为 B1/B2/B4/B5/B8/B10 增加边界和异常用例：
  - 空 bytes、单字节、负索引、越界、非法 UTF-8、截断多字节序列；
  - 相等但不同对象的 bytes 键、哈希碰撞、删除/插入交替、默认工厂和自定义相等；
  - CSV 引号/转义/CRLF/空字段/非法数字；
  - JSON 转义、重复键、嵌套深度、数字溢出、错误位置；
  - 负整数、零、前导零、下划线、不同 base 和超大整数。
- 若完整基准未达到预设收益或源码大小/编译时间/回归率超阈值，应保留环境开关并回退；不要通过修改输入、减少迭代次数或硬编码答案制造分数提升。

## 8. 结论

B 类的首要共性不是“Python 字符串不够现代”，而是**大量短循环被拆成 bytes 物化、边界检查、运行时 ABI、字典探测/RC 和逐位数字处理**。B2 还额外受到“当前分支式计数没有命中已有 bump 融合”的影响；B4/B5 的实际实现是手写扫描器，因此 CSV/JSON 库替换和 `int(str)` 优化都不是直接对症的第一方案。

最值得先做的是三个可独立验证的局部内核：**直接字节遍历/融合扫描、bytes 字典一次计数、整数格式化到编码哈希的缓冲复用**。它们预计能把 B1/B2/B10 从当前数百至数千毫秒量级推进到首波目标区间；B4/B8 再由固定语法的批量扫描和 UTF-8 分类获得更大收益，B5 则需要无 DOM 流式聚合或字段特化，难度和正确性风险最高。

## 9. 参考的现代模式

- PEP 393：Flexible String Representation — <https://peps.python.org/pep-0393/>
- Abseil SwissTable 设计：<https://abseil.io/about/design/swisstable>
- simdutf：SIMD UTF-8 验证与转换 — <https://github.com/simdutf/simdutf>
- simdjson：解析器架构与性能思路 — <https://simdjson.org/>
- Lemire 等的整数十进制格式化相关工作：<https://lemire.me/blog/2022/11/23/formatting-integers-in-c/>
- Ryu 浮点格式化：<https://github.com/ulfjack/ryu>（注意：不直接适用于本报告的 i64 十进制转换）

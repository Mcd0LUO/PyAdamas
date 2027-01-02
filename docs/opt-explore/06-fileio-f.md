# 06 · F 文件 I/O

## 0. 汇总卡片

- 一句话根因：F3 把流式聚合退化成逐行切片、逐行 `count` 和跨块拼接；F2 每次 `os.read` 都临时 `malloc` 后再复制成 bytes；F4 是带独立 `lseek` 的 4KiB 随机读，已接近上限。
- 最大收益：F3 `1924.1→约1100–1300ms`（S，区间计数外推，需正式复测）；继续做原生计数/行扫描与复用缓冲，估算可向 `550–900ms` 靠拢（M–L），目标 Go `541.1ms`、C++ `838.3ms`。F2 `556.2→约250–400ms` 是有条件估算（M），目标 C++ `130.6ms`、Go `134.2ms`。F4 `369.8→330–370ms`（P2/M）。
- 现代模式：大块缓冲与 `readinto`（CPython/Go）；复用行视图和 SIMD 字节计数（Go Scanner/bytealg、CPython fastsearch）；`mmap`+`memoryview`；独立偏移异步 I/O、`readv/writev`（io_uring/IOCP），后两者暂非顺序 F2/F3 首选。
- 优先级：P0 做 F3 去切片改写和 F2 profile；P1 做直读 bytes、原生 count/行扫描、二进制 `read/readline` 块缓冲；P2 补 `bytearray/memoryview/mmap`、F4 偏移读和批量异步 I/O。

## 1. 结论摘要

1. F3 不是 `for line in f`、`readline` 或逐字节循环。正式代码在 `D:/code/py/ultra-bench/pya/main.py:1225` 用 1MiB `os.read` 块、`find(b"\n")`、`data[pos:nl]`、`len(line)` 和 `line.count(b"x")`；512MiB 约 416 万行，产生约 416 万次区间复制。
2. F2 确实是 1MiB 循环读，但 `runtime/selfhost/os_mod.py:366` 先 `malloc`、`read`，再由 `str_new_bytes` 复制并释放临时块。F1 写路径直接传 bytes 指针（`runtime/selfhost/os_mod.py:383`），所以 F1 已得 99.0 分。
3. 64MiB 探针中，F3 不切行的区间计数比切行快 `1.54x`，整块聚合约 `1.73x`，均未达到 2 倍严格断言线；`split` 约 `1.14x`。方向明确，但绝对收益只能估算。
4. 普通文件默认 4096 字节缓冲，而二进制 `readline` 仍逐字节 `fgetc` 并倍增 `realloc`（`runtime/selfhost/file_mod.py:818`）；这不是当前 F2/F3 路径，却会影响通用文本文件 API。`bytearray`、`memoryview` 尚无独立对象模型，`readinto` 也未实现（`docs/reference/compatibility.md:79`、`stdlib/io.py:1`）。

## 2. 现状与证据

### 基准与调用形态

`docs/opt-explore/BRIEF.md:52` 记录：F1 `205.2ms`（99.0）、F2 `556.2ms`（23.5）、F3 `1924.1ms`（28.1）、F4 `369.8ms`（89.3）；F 类几何均分 49.2，权重 5%。若 F2/F3 均到最快语言的 100 分、F1/F4 不变，F 类约 97.0，总分贡献约由 2.46 升至 4.85 个百分点；因权重低，这是通用路径收益而非总分最大来源。

F2 见 `D:/code/py/ultra-bench/pya/main.py:1201`，每 4096 字节采样一个字节；F3 见 `:1225`，不做 strip、decode 或 encode。F4 见 `:1255`，每轮 `lseek` 后读 4KiB。对照：C++ F2/F3/F4 在 `D:/code/py/ultra-bench/cpp/cases_f.cpp:25,47,65`；Go 在 `D:/code/py/ultra-bench/go/cases_f.go:37,68,94`，Go F3 使用 1MiB `bufio.Scanner`，`Scanner.Bytes()` 不分配且底层缓冲复用。

字节切片中，`runtime/selfhost/bytes_mod.py:462` 只让完整切片或到末尾的步长 1 切片走 suffix view；`data[pos:nl]` 是内部区间，必然 `memcpy`。`data[pos:]` 可能是视图，但下一轮 `rem+b` 仍会拼接。`bytes.count` 的 op16 在 `bytes_mod.py:807` 循环调用 `_find_bytes`；单字节最终调用 `memchr`（`:162`）。`split` 每个 token 还经 `_push_bytes` 新建 bytes（`:197`）。

文件实现方面：普通文件在 `file_mod.py:586` 设置 4096 字节全缓冲；二进制 `read(n)` 按 4096 分块、倍增 `realloc`，再 `str_new_bytes` 复制（`:718`）。F2/F4 用的是无 stdio 缓冲的 `os.read/lseek`，因此这些 stdio 问题不直接解释当前 F2/F3 成绩，但会影响 `open(...,"rb")` 的常规用户代码。

### 小实验

脚本与 exe 在 `docs/opt-explore/scripts/06/`：`read_block.py`、`line_scan.py`。用现有 `data_512m.bin`、`lines_512m.txt` 处理前 64MiB；64MiB 测试交替执行 3 轮，下表为最小值。计时器含打开文件，未绑 P 核，不能替代正式 benchmark。

| 实验 | ms | 校验 |
|---|---:|---|
| 64KiB 读、不采样 / 每4096采样 | 54.764 / 49.487 | total=67108864；FNV=`7331106349681566501` |
| 1MiB 读、不采样 / 采样 | 106.458 / 110.418 | 同上 |
| F3 切行+逐行 count | 445.475 | lines=520223, chars=66588544, xs=1560669 |
| F3 区间 count | 288.626 | 同上 |
| F3 `split(b"\n")` | 391.755 | 同上 |
| F3 块级统计 | 257.204 | 同上 |
| `readline` 4MiB 冷/热 | 1132.493 / 336.372 | lines=32514, xs=97542 |

64KiB 与 1MiB 相差约 1.9–2.2 倍，但采样组和原始组、缓存状态和文件系统路径交织，未形成稳定的 ≥2 倍结论；不能据此断言 64KiB 是最优块。F3 三种算法校验一致，区间计数和块统计的相对收益分别约 1.54、1.73 倍。4MiB `readline` 热数据明显慢，但它与 64MiB 块扫描不是同路径、同规模的严格对照，只作为标准库风险证据。

### 语言边界

`docs/reference/language.md:1336` 说明 `buffer(n)` 是 8 字节元素，`buffer_i32` 是 4 字节元素；均不支持切片、迭代和 `in`，也不能伪装成 `ptr[int]`。它们可作为 C FFI 可写内存，但不能直接提供逐字节 `find/count` 或行视图。`docs/design/net.md:286` 还提醒：bytes 有独立 RC 生命周期，零拷贝必须处理 owner、视图、释放顺序和悬挂指针。

## 3. 根因

1. **F3 每行对象化和重复查找。** 约 416 万次内部切片复制、拼接临时对象、`len` 和 `count` 调用；单字节 count 还会按每个匹配及尾部探测进入 `memchr`。原生 count/行扫描下沉后，预计能进一步压缩函数边界和 Python 层循环，但该收益尚无 512MiB 实测。
2. **F2 的复制与读取路径尚未分离。** 确定存在临时块 malloc、内核读入、bytes 复制和 free；但 512MiB 数据量下，单纯两次用户态复制未必足以解释约 425ms 差距。需用 ETW/CPU 采样确认 IO 等待、页缓存、CRT 锁、分配器和 RC/GC 占比，不能把“块太大”当已证实原因。
3. **文本/二进制文件 API 仍按小缓冲和逐字符实现。** `readline` 的 `fgetc`、倍增 realloc 和 `read` 的 4KiB 中间复制会影响所有按行处理的真实程序；F3 虽绕过该路径，却暴露了“没有高效流式行迭代器”的通用缺口。
4. **缺少字节缓冲、视图和映射原语。** 没有 `bytearray/memoryview/mmap`，就难以实现 `readinto`、复用缓冲、零拷贝 token、大文件随机视图；`buffer_i32` 只适合数值 FFI，不能完整替代字节数组。F4 则主要是 40k 次寻址读，当前 89.3 分，紧急度低。

## 4. 可借鉴模式

- **大块缓冲 + `readinto`：** CPython 文档要求 `readinto(b)` 写入预分配可写 bytes-like 对象；Go `bufio` 也以固定缓冲服务读取。来源：<https://docs.python.org/3/library/io.html>。PyAdamas 可先做“直接读入 bytes 容量”，再补 `os.readinto`/文件 `readinto`；中长期需要 `bytearray` 或专用 `buffer_u8`。
- **复用行视图与原生计数：** Go `Scanner.Bytes()` 明确不分配且底层数组会被下次 Scan 覆盖（<https://go.dev/pkg/bufio/#Scanner.Bytes>）；Go `bytes.Count` 可走 `bytealg` 优化（<https://pkg.go.dev/bytes#Count>、<https://go.dev/src/bytes/bytes.go>），CPython `fastsearch` 对单字节使用 `memchr`/快速搜索（<https://github.com/python/cpython/blob/main/Objects/stringlib/fastsearch.h>）。映射为区间 count、块级换行/字节统计、尾区 `memmove` 和可选行视图。
- **mmap + memoryview：** CPython mmap 对象同时像 bytearray 和文件，支持下标、切片和 seek（<https://docs.python.org/3/library/mmap.html>）。大文件顺序/随机访问可减少一次 read 复制，但聚合扫描仍需原生 count；保存行时必须持有 owner，否则视图会延长整个映射生命周期。
- **异步批量 I/O 与 scatter-gather：** `io_uring` 支持共享环、注册缓冲和批量请求（<https://man7.org/linux/man-pages/man7/io_uring.7.html>）；Windows 用 `FILE_FLAG_OVERLAPPED`、独立 `OVERLAPPED` 和 IOCP（<https://learn.microsoft.com/en-us/windows/win32/fileio/synchronous-and-asynchronous-i-o>、<https://learn.microsoft.com/en-us/windows/win32/fileio/i-o-completion-ports>）；`readv/writev` 合并多缓冲（<https://manpages.debian.org/unstable/manpages-dev/readv.2.en.html>）。这些更适合 F4 并发随机读、协议头/载荷分散写；单流 F2/F3 先靠大块和缓冲复用。

## 5. 落地方案

| 方案 | 位置 | 难度/风险 | 预期与依赖 |
|---|---|---|---|
| A. F3 区间计数 | 基准 `pya/main.py:1237`；或编译器融合仅用于 `len/count` 的切片 | S；须保持空行、CRLF、无尾换行、跨块和 EOF 语义 | 64MiB 比值外推约 `1924→1250ms`，保守区间 1.1–1.3s；正式 512MiB 复测为准 |
| B. F2 直读/归因 | `runtime/selfhost/os_mod.py:366`、`rt_abi.cpya`、C runtime | S–M；短读、错误、NUL、对象发布前写和 RC 安全 | 若复制/分配主导，粗估 `556→250–400ms`；IO 等待主导时收益可能有限。目标 130–134ms 还需 IO/缓冲优化 |
| C. 原生字节扫描 | `bytes_mod.py:153,807`、新增 `pa_bytes_count_range`/`memrchr`/文件统计 C 接口 | M；多字节、重叠、负索引、空 needle、架构回退和 GC pin | 估算 F3 可进一步到 0.6–1.0s；若要到 Go 541ms 量级，还需复用缓冲和尾区处理 |
| D. 重写文件 read/readline | `file_mod.py:586,718,818`；缓冲所有权与 `seek/close/truncate` 失效 | M；文本编码、`readline(size)`、CRLF、短读和异常路径 | 主要改善通用文件 API，不直接解决 F2/F3 的 `os.read` 路径 |
| E. bytearray/memoryview/mmap | 类型系统、lowering、runtime 对象、`buffer_mod.py`、`io.py`、新 `mmap.py` | L；owner、GC、关闭后访问、截断、并发写和平台适配 | 支撑 readinto、零拷贝行视图和大文件随机访问；F3 只聚合时 C 方案可能更省 |
| F. F4 偏移/异步读 | `os_mod.py`、`rt_abi.cpya`、Windows/POSIX 适配 | M–L；偏移、取消、完成顺序、并发度和错误聚合 | 先做 `pread`/带偏移 `ReadFile`，预计 `330–370ms`；批量异步仅在独立随机请求并发时评估 |

最小可行第一步是 A：它不需要改 runtime ABI，可用现有 exe 编译几十行探针验证。若基准代码不能改，可把“切片仅被 `len/count` 使用”作为 AOT 优化机会，但应先证明 lowering 中切片对象可安全消除，避免改变逃逸和异常语义。

## 6. 验证与度量

F3 必须保持 `lines=520223`、`chars=66588544`、`xs=1560669`（64MiB 输入）以及最终 checksum；F2 采样 FNV 应为 `7331106349681566501`。边界用例覆盖空文件、无尾换行、连续换行、CRLF、跨块换行、超长行、短读、EOF、错误 fd、非法长度和负索引。

正式性能沿用 warmup 1、timed 5、P 核 CPU4、min 口径；记录 F1–F4 中位数、方差、系统调用数、读字节数、页缓存命中、IO 等待、`malloc/free`、memcpy、RC/GC 暂停。每次只合入一个可回退优化；F1/F4 作为无回归哨兵。`memoryview/mmap` 还需测试关闭、截断、映射写入、视图越界和 owner 生命周期。

## 7. 优先级

1. **P0：** F3 区间计数/字符数公式；同步完成 F2 轻量 profile，避免把未证实的块大小或复制开销当成主因。
2. **P1：** 直读 bytes 容量、原生单字节 count 与块级扫描、1MiB 流式缓冲和尾区移动；重写二进制 `read/readline` 的逐块复制和 `fgetc`。
3. **P2：** `bytearray/memoryview`、`mmap`、F4 `pread`/重叠偏移读。`io_uring/IOCP/readv` 只在并发随机 I/O、分散写或多段记录场景引入，当前单流顺序基准不是首要方案。

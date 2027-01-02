# 13 · 向量化与 SIMD 后端

## 0. 汇总卡片

- 根因：连续 `buffer` 下标仍走运行时调用，边界、负索引、别名和重分配事实不足；现有用户 SIMD 主要匹配定宽 `list`，Win64 关闭 AVX2/AVX-512 循环模板，仅保留相邻 float SSE2 双通道和 C 层列表 AVX2。
- 最大收益（估算非实测）：A5 9133ms→直访+AXPY 约 1500–3500ms（2.6–6.1×，M/L）；AVX2/尾块/调度完成后乐观约 600–1200ms（L），不承诺达到 C++ 138.4ms。
- 现代模式：LLVM VPlan/运行时版本化；target clone/CPU 分派；Highway 与 C runtime 内核；位棋盘/SWAR/simdjson 式字节分类。
- 优先级：P0 buffer 直访与 float AXPY、G13 连续邻域或内核、浮点合约；P1 Win64 AVX2 安全帧、UTF-8/行扫描、FFT；P2 位棋盘/AVX512、CRC/拷贝。

## 1. 结论摘要

1. 不是没有 SIMD，而是形态窄：SysV 有 SSE2/AVX2/AVX-512 整数模板、相邻 float SSE2、掩码批处理；C runtime 有 AVX2 整数 sum/min/max。Win64 用户循环模板大多显式退出。
2. A5 探针的内层仍是 2 次 `pa_buffer_get_f64`、1 次 `pa_buffer_set_f64` 和标量乘加；因此首要问题是调用与边界，其次才是 lane 数。
3. G13 有跨行、间接索引、环回和 8 邻域，通用向量化条件差；先做行内连续/边界分离或专用 i32 内核，位棋盘是更大但更高收益的重写。
4. `c[j]+=aik*b[j]` 可逐元素打包，但 FMA 单舍入、跨 lane 求和和浮点重结合默认禁止；float sum 仍保持 Neumaier 顺序。
5. E2 是网络 I/O，C1 主要是 memcpy/分配，F3 已用 memchr；这三项不应承诺数量级 SIMD 收益。

## 2. 现状与证据

数字来自 `docs/opt-explore/BRIEF.md:22-66`。本轮未跑基准，只编译了 `scripts/13/matmul_probe.pya`：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'
& 'build\win\pyadamas.exe' asm -O2 -o 'scripts\13\matmul_probe.s' `
  'scripts\13\matmul_probe.pya'
```

输出 `opt=pipe passes=32 changed_funcs=17`。A5 内层在 `scripts/13/matmul_probe.s:621-649` 依次为 get c、get b、`mulsd`、`addsd`、set c；float list 累加在 `:947-959` 仍为 `pa_list_get` 加标量 `addsd`。

| 形态 | 类型/算子/条件 | 位置 |
|---|---|---|
| 不变量累加、归纳变量 | i64 add；SSE2 2、AVX2 4、AVX512 8 lane；SysV、O2、非生成器/异常、线性 RA、无 tagged 等 | `src/backend/o2_vec.py:78-183`；选择 `o2_vec2.py:1015-1127`、`:976-1013` |
| B/C/D/E/F 列表模板 | i64 列表映射、乘加、pow2 除法、枚举、连续双源/广播因子；尾块标量；乘法有 64 位拆分 | B `o2_vec.py:457-717`；C `:236-419`；D `:759-911`；E/F `o2_vec2.py:102-330,331-723` |
| 连续 int sum/xor（P30） | `list[int]` 原始 i64；sum/xor；AVX512F+BW/AVX2/SSE2；SysV、单入口、无 float 槽/tag/副作用 | `o2_vec3.py:81-183,206-332,358-417`；`o2_vec2.py:987-988` |
| 相邻 float 更新（P33） | `list[float]` 相邻两位置、固定步长、因子/别名/顺序满足；Win64 可走 SSE2，仅 XMM0–2 临时 | `func.py:879-882`；`o2_fpwin.py:159-222,299-421,423-560`；`o2_idx_tail.py:120-197,337-421` |
| 分支掩码批处理（P34） | 计数、比较、掩码；AVX512/AVX2/SSE；Win64、生成器、异常、vararg 等退出 | `o2a.py:540-659,705-845,887-950`；`o2_vec2.py:984` |
| bytes/文本 | 单字节 `memchr`、多字节 `memmem`、拷贝/拼接；没有通用 UTF-8 SIMD 验证器 | `runtime/selfhost/bytes_mod.py:142-169,442-454` |
| C 列表归约 | AVX2 `_mm256_*` 整数 sum/min/max，运行时探测；float sum 为顺序 Neumaier | `bootstrap/runtime_selfhost_reductions.c:17-51,53-162,183-206`；`runtime/selfhost/reductions.py:11-28` |

`emit_alu.py:783-794` 普通 float 二元仍是 `movsd/addsd/mulsd`。`nn.py` 是数值窄化/下标辅助；`sort.py:20-59` 是标量排序；`data.py:6-48,97-100` 是复用提示与乘法拆分；`mod.py:1-32` 是模块/字符串数据发射，均无新的通用 packed 循环。

**Win64 档位**：默认 x86-64 基线 SSE2；汇编驱动不统一加 AVX 特性（`src/driver/win.py:175-188`）。SysV 模板在 Win64 显式关闭：`o2_vec2.py:977-979`、`o2_vec3.py:84-86`、`o2a.py:568-575`。默认 `rt_win64_full.a` 仍编译 `runtime_selfhost_reductions.c`，构造函数用 `__builtin_cpu_supports` 设 `pa_cpu_avx2/avx512`，并有 `PYADAMAS_AVX2/AVX512=0` 开关；最小 `rt_win_min.o` 则把两标志固定为 0（`runtime/win_min/rt_win_min.c:128-131`）。因此“C runtime 有 AVX2”不等于“用户 buffer 循环已 AVX2”。P30/P32 仅 SysV、LTO 仅 SysV 见 `docs/design/roadmap.md:36-48`、`docs/design/lto.md:11-15`。

**容器边界**：`list[int]` 模板要求非 tagged、无对象元素、无异常/生成器等（`o2_vec2.py:959-974`、`o2_vec3.py:91-104`）；float 同样只认 `list[float]`。`PaBuffer` 有 `data/len/elem_kind`（`runtime/selfhost/rt_abi.cpya:34-38`），但读写走 `pa_buffer_get/set_*`，下标经 `coerce_index_i64`：`src/lower/expr_gen.py:242-247`、`src/lower/call_b.py:726-730`。`buffer_i32` 是 4 字节；`bytes` 只读且不可原地写。

## 3. 用例判断与根因

- **A5 matmul，9133ms / C++138.4**：i-k-j 内层是连续 f64 AXPY `c[row+j]+=aik*b[row_k+j]`，`aik` 对 j 广播。当前三参数运行时调用、栈中转、外层偏移和未证明的别名/边界阻止匹配；现有 E/F 模板也不直接接受“外层循环不变的 `a[row_i+k]` 因子”。补 data 指针、长度/非负、重叠区间、无重分配和新 AXPY 形状后，先拿调用消除与 SSE2/AVX2 收益。估算 1500–3500ms，完整优化乐观 600–1200ms；难度 M/L。
- **G13 GoL，7901ms / C++387.0**：每行 9 次 i32 读取、`xm/xp/ym/yp` 间接查、环回和条件写入。内部行可做三个连续指针+左右偏移，首尾行列单独处理；当前 buffer 调用和索引表使通用 gather 不划算。估算直访/行内核 1500–3000ms；位棋盘/SWAR 或通用 8 邻域 C 内核有机会到 300–800ms，但属算法重写，难度 L。必须保留旧 grid、交换时机、计数和环回语义。
- **A8 sieve，2258ms / C++290.5**：内层步长为 `i` 且仅质数分支写；AVX2 无高效 scatter，AVX512 scatter 需额外特性与 Win 分派。先做 i32 buffer 直访、边界提升和分支外移；存储改为 u8 属于类型/标准库能力扩展。估算约 1100–1700ms（1.3–2.1×），难度 M/L，不承诺 8 lane 线性加速。
- **A7 FFT，6185ms / C++385.5**：`re/im` 是两个连续数组，butterfly 可做双复数/SoA 打包；但 `wr/wi` 沿 k 递推、half 变化且有边界。先消除 buffer 调用，再做 butterfly 模板或 C 内核；估算 1200–2500ms，难度 L。默认不重排浮点运算，FMA 需显式合约。
- **B8 UTF-8，2182ms / C++166.3**：变长首字节、续字节、错误计数和码点拼接是分支密集型；适合 SIMD 字节分类+掩码，码点重建/错误尾走标量。应做专用 C runtime 扫描内核，估算 400–800ms，难度 M/L。
- **E2 tcp_stream，726.4ms / C++529.7**：64MiB 发送主要受 socket/内核/系统调用影响；SIMD 预计无显著收益。方向是聚合发送、`sendmsg`/scatter-gather、发送缓冲和调用批量，难度 M。
- **F3 line_scan，1924.1ms / C++838.3**：单字节 find 已走 `memchr`；成本还包括 `rem+b` 拷贝、切片、逐行循环和 `count`。合并 newline/count/长度的扫描内核或减少拼接更现实，估算 900–1400ms（1.4–2.1×），难度 M/L。
- **C1 mem_copy，781.2ms / C++320.6**：`src+b""` 最终调用 `memcpy`（`bytes_mod.py:442-454`），复制/分配和页错误可能主导。普通用户 SIMD 不是关键；超大顺序拷贝可评估非时间性 store/分配器，估算 500–700ms（约 1.1–1.6×，需实测），难度 M。

数量级均为静态推断，不是计时结论；A8/F3/C1 未达到可断言的 2× 前不应写死收益。

## 4. 现代模式

1. **VPlan/运行时版本化**：LLVM 先处理 induction、trip count、别名、边界、归约和尾块；不能证明时生成 overlap/bounds 检查及 scalar/vector 版本。映射到 `src/ir`、`opt/bce.py`、`opt/ilv.py`、`backend/o2_idx.py` 和 vec 模板。来源：`https://llvm.org/docs/Vectorizers.html`。
2. **目标克隆与 CPU 分派**：GCC `target_clones`/`target` 与 `__builtin_cpu_supports` 是 AOT 多版本；现有 C 内核已用该模式。Highway 适合 C/C++ runtime kernel，但不能直接替代 Python 汇编后端的边界/ABI 证明。来源：`https://gcc.gnu.org/onlinedocs/gcc/Common-Function-Attributes.html#index-target_005fclones-function-attribute`、`https://github.com/google/highway`。
3. **位棋盘/SWAR/结构解析**：GoL 可用行移位、位并行计数和 `vpternlog`；UTF-8/JSON 可用 SIMD 分类掩码。向量 popcount 还需 AVX512BITALG，不能只看 F/BW。来源：`https://github.com/simdjson/simdjson`、`https://www.intel.com/content/www/us/en/docs/intrinsics-guide/index.html#text=_mm256_ternarylogic_epi32`。
4. **SLP、复数交织和显式 SIMD**：SLP 适合 FFT 等基本块同构指令；Go 长期不做通用自动向量化，2026 年实验性 SIMD 是显式语言能力而非自动 vectorizer；C++ `std::simd` 也不解决动态下标、别名和 GC。来源：`https://go.dev/blog/experiment-simd`、`https://en.cppreference.com/w/cpp/experimental/simd`。

## 5. 落地方案

1. **buffer 直访+AXPY（P0，M/L）**：在 `expr_gen.py`/`call_b.py` 保留慢路径，在 `o2_idx.py` 形成宽度、data 指针、长度、非负/负索引规范化、别名和重分配事实；扩展 `o2_fpwin.py`/E 模板或新增 AXPY matcher，由 `func.py:846,879` 接入。只允许无重分配、无异常/生成器、步长 1、尾块安全的循环。list 仍要求未 tagged 且无引用写屏障；buffer 元素无 GC 引用但对象存活和 data 稳定需保证。默认保持 `round(c+round(a*b))`，不启用 FMA。预期 A5 如上。
2. **G13 连续邻域/内核（P0，M/L）**：内部行用三指针和左右偏移，边界分离；若 IR 形状过窄，新增通用 `rt_buffer_stencil` C 内核并在 `rt_abi.cpya`/lower 接线。禁止按 benchmark 名硬编码；识别通用 i32 邻域/步进模式。保持旧数组只读、新数组写入、计数宽度、环回和交换顺序。
3. **浮点合约（P0，M）**：增加 strict/contract/fast 元数据或开关；strict 禁 FMA 和重结合，contract 仅允许逐元素 FMA，fast 才允许归约/NaN 简化。`pa_list_sum_f64` 的 Neumaier 顺序和 FFT/Mandelbrot 结果必须有 golden test；默认行为不变。
4. **Win64 AVX2 安全启用（P1，L）**：改 `win64.py`、帧/调度和 vec 发射，保存 XMM6–15 及 YMM 上半，补 unwind、GC/异常边和调用破坏；运行时复用 CPU 标志与禁用开关。未完成前 Win64 只交付 SSE2 双 lane。
5. **UTF-8/行扫描（P1，M/L）**：在 `bytes_mod.py` 或新 `rt_text_simd.c` 做一次扫描并返回分类、码点、错误位置；F3 合并 newline、长度和指定字节计数，但保留跨 chunk 残留。必须覆盖 overlong、surrogate、截断、非法首字节和末尾不完整序列。
6. **FFT/strided sieve（P1，L）**：FFT 做 SoA 连续访问、复数 butterfly 或 C 基础块；twiddle 递推保持标量。A8 评估字节存储、AVX512 scatter 和掩码，不把稀疏步长写当成连续 AVX。
7. **P2**：G13 位棋盘/`vpternlog`/popcnt；CRC32/CRC32C 与 FNV 区分（FNV 是链式依赖，不能跨迭代并行）；C1 评估 memcpy/非时间性 store/分配与零拷贝；E2 走 `sendmsg`、聚合发送和 socket 批量路径。

## 6. 验证与度量

- 汇编：A5/G13/A7/A8/B8/F3 最小等价程序执行 `asm -O2`，统计 buffer 调用、`addpd/mulpd/v*` 和尾块；未命中必须仍生成标量路径。
- 语义：长度 0/1/2/3/4/5/8/15/16/31/32/63/64/65；负索引、越界、别名、重叠、UTF-8 跨块、F3 无换行/残留、G13 环回和首末行列。
- 浮点：A2/A3/A5/A7 与 `sum`/`math.fsum` 逐位或现有容差对比；FMA/重结合只在显式合约下开启。
- 平台：SysV/Win64、`PYADAMAS_AVX2=0`、`PYADAMAS_AVX512=0`、最小 runtime、异常/GC/生成器/vararg/递归。
- 性能：按 BRIEF warmup+多轮 min，单变量归因；先用探针计数，再跑单用例和相关 runtime/backend 测试，不重建整套基准。E2/C1/F3 若无 ≥2× 实测，不写成 SIMD 收益。

## 7. 优先级

- P0：buffer 直访与 A5 AXPY/SSE2；G13 行内邻域或通用内核；浮点语义开关和金标准。
- P1：Win64 AVX2 帧/异常/降级；UTF-8 与 F3 合并扫描；A7 复数 butterfly、A8 直访和 stride 评估。
- P2：G13 位棋盘/向量 popcount；CRC/拷贝/网络聚合；VPlan 式别名版本化、缓存分块、软件流水线和 SLP/interleave。

最小可行第一步：让类型明确的 `buffer[float]` 内层连续读写获得 data 指针、边界/别名检查和 SSE2 双通道，同时用 A5 计时与 A2/A3/A7 浮点回归守住语义；它可独立回退，也为 Win64 AVX2 和后续通用向量化提供基础。

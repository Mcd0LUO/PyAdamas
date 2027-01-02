# 01 · A 数值计算（A1/A2/A3/A5/A7/A8）

> 只读探索。汇编来自 `build/win/pyadamas.exe`（2027-01-01 23:05）；`o2_fpwin.py`、`o2_idx_tail.py` 等工作树改动未重建，行号或有偏差。脚本在 `scripts/01/`。

## 0. 汇总卡片

- **一句话根因**：A5/A7/A8 的 `buffer` 下标 lowering 后是 `pa_buffer_get/set_*` 自托管调用，每次做 magic、负下标、长度、`elem_kind` 检查与 ABI 切换，跨调用浮点值还被 spill；BCE/VB/ILV 因“含非纯 `call.rt`、buffer 不在 list/tuple 白名单”无法消除。
- **最大单点收益（估算，待 15 轮复测）**：A5 `9133→约 1.0–2.0s`（直访+强度削减，M），后续 FMA/向量化/分块可到约 `0.2–0.4s`（L）；A7 `6185→1.5–2.5s`、A8 `2258→0.7–1.2s`。
- **可借鉴模式（4）**：Go BCE/LLVM 循环版本化+运行时别名检查；归纳变量强度削减/指针增量（LLVM LSR）；GEMM 分块打包+FMA（BLIS）；有界循环 SLP/VPlan 与**受控**浮点归约（默认不重结合，fast-math 仅显式 opt-in）。
- **优先级**：P0＝buffer 原始指针访存、守卫外提、浮点 phi 驻留/展开；P1＝`bytearray`/u8 窄存储、A3 Win64 掩码批处理或标量 ILP、A2 归约；P2＝FFT 向量化、GEMM 分块、Win64 LTO/PGO、sieve 位压缩。

## 1. 结论摘要

1. A1 基本持平（269.9/263.6ms，+2.4%，噪声内）；无 buffer/数学函数调用，不投 P0。
2. A5 差距最大（C++138.4、Go262.6、Py9133.0ms）。真实汇编 `ultra_main.s:10134-10145`：j 循环每轮 2 次 get+1 次 set，`aik` 在 `232(%rsp)`，下标 `row_i+j` 每轮重算。
3. A7 同构：约 4610 万蝶形×8 次访问（约 3.7 亿次调用，反推）；A8 为 i32 数组、约 0.9–1.0 亿次标记写（估算）+4000 万次扫描，而 C++/Go 是 1 字节数组；Py 无 `bytearray`，`buffer_u8` 也无真实窄 kind。
4. A2 sqrt 正路径已内联（`sqrtsd`+可预测负分支），但累加器走栈槽、无运行时 trip 展开；同机 g++ `-O2` 已出 SSE2 `sqrtpd/divpd/addpd` 双路。A3 掩码批处理在 Win64 硬关闭（`o2a.py:568-570`）。
5. O2 已跑 32 个 pass，但 BCE/VB/ILV 结构上够不到 buffer：类型白名单只有 list/tuple，且把非纯 `call.rt` 判为循环不安全。是 lowering 形状问题，不是 pass 没开。

## 2. 现状与证据

数字见 `ultra-bench/build/ultra-result.md:40-45`（warmup1+timed5、绑 P 核 CPU4、min）：

| 用例 | Go | C++ | Py | Py 分 |
|---|---:|---:|---:|---:|
| A1 | 246.3 | 263.6 | 269.9 | 91.3 |
| A2 | 195.3 | 102.2 | 797.1 | 12.8 |
| A3 | 335.6 | 340.7 | 759.5 | 44.2 |
| A5 | 262.6 | 138.4 | 9133.0 | 1.5 |
| A7 | 390.3 | 385.5 | 6185.3 | 6.2 |
| A8 | 267.9 | 290.5 | 2258.3 | 11.9 |

**公平性**：规模算法一致；C++ 仅 `-O2 -std=c++17`（`run_ultra.py:150`），无 native/fast-math；Go 默认构建；Py 为 `--target=win64 -O2`（`:157`）。不对等写法：A8 的 C++/Go 用 `uint8/[]byte`（`cpp/cases_a.cpp:167`、`go/cases_a.go:177`），Py 用 `buffer_i32`（`pya/main.py:230`）；A5/A7 的 `buffer()` 为 f64，与 `double/float64` 同宽。

**buffer 语义**：`pa_buffer_new` 分配 RC 头+`calloc`（`runtime/selfhost/buffer_mod.py:106-119`）；每次访问先 `_buf_check_idx`：magic、负下标转加、越界 panic（`:150-157`），再按 `elem_kind` 分支（`:160-215`）；i32 宽 4、其余宽 8（`:18-21`）。lowering 固定生成 `pa_buffer_get/set_f64/i64`（`lower/expr_gen.py:240-247`、`lower/call_b.py:722-730`）；标量访问无 RC 操作，成本是 ABI、字段加载、分支、溢出。

**小实验**（`scripts/01/`，`build/asm -O2`；并发负载、未绑核，仅证形态与相对分解，不与基准 min 比较）：A5 n=128 为 185.7ms（`a5_matmul.s:710-758`）；A8 n=200 万 212.0ms，标记写前 `xmm4` 经栈溢出（`ultra_main.s:11933-11942`）；A2 n=1000 万 256.7ms，其中纯加法 20.9ms、除法 154.9ms、sqrt 158.7ms（`a2d/a2b/a2c`）；同参数 C++ 4000 万约 537ms 且 `-S` 见向量指令。A3 n=64 5.57ms、A7 n=65536 146.5ms，仅作形态佐证。

**已知限制**：P30 SIMD 仅连续 int list sum/xor，P33 为双通道浮点更新+Mandelbrot 掩码批处理，且 P30/P32 LTO 为 SysV-only（`docs/design/roadmap.md:31-35`）；P41 默认禁止 fast-math 与浮点重结合（`:104-105`）。

## 3. 根因（按影响）

1. **每元素一次带检查运行时调用（A5/A7/A8 主因，占比为估算）**：A5 每 j 迭代 3 调用，9133ms/2.621 亿≈**34.8ns/迭代**；A7 每蝶形 8 访问、约 134ns/蝶形。调用内含多次比较、`data/len` 字段加载，负下标使偏移不能直接用。
2. **BCE/VB/ILV 对该 IR 无效**：BCE 仅认 list/tuple（`src/opt/bce.py:37-46`），纯 `call.rt` 白名单只有 sqrt/fabs/RC（`:15-18`），非纯调用循环不做形状无关证明（`:141-154`）；VB 遇非纯 `call.rt` 或 `index.set` 直接放弃（`src/opt/vbounds.py:48-66`）；ILV 依赖 loops/calls/shape（`src/opt/registry.py:62-67`）。`pipe.py:35-36` 的门控是静态串，`opt_pipe_plan` 实际会执行这些 pass（`pipe.py:73-93`），但执行≠命中。list 数据指针缓存（`src/opt/lptr.py:1-5`）也基于 list 的 `index.*`，不覆盖 buffer。
3. **浮点 ILP/寄存器/展开（A2/A3）**：累加器栈槽 store-forward 串行（`a2_sqrt.s:527-533`）；运行时 trip 与冷 sqrt 块使展开保守，而 C++ 有双路向量和独立链。A3 是双退出条件不规则循环，Win64 掩码批处理直接返回 0（`o2a.py:568-570`）。
4. **窄类型/字节容器缺位（A8）**：类型层记录 `bwidth`（`typecheck/main.py:457-464`），但构造 kind 仅 i32=1/f32=2/其余=0（`lower/call_b.py:715`），运行时仅 4/8 字节（`buffer_mod.py:18-21`）；`buffer_u8/i16` 等实际按 8 字节分配读写。`bytearray` 有名字和类型推断（`typecheck/helpers.py:106`、`lower/infer.py:347`），lowering 却报 `unsupported: call to unknown function bytearray`（出口 `lower/builtin2.py:797,833`）。A8 因此为 160MB vs C++ 40MB，扫描带宽与写放大吃亏。
5. **A1 无显著空间**，+2.4% 属噪声内（红线 1.5× 才断言）。

## 4. 可借鉴现代模式

- **循环版本化+运行时别名检查（Go BCE；LLVM RTC/LoopAccess）**：仿射下标检查外提，无法证明时版本化；多 buffer 用运行时 data 指针比较处理别名。来源：`https://go101.org/optimizations/5-bce.html`、`https://llvm.org/docs/TransformMetadata.html`。
- **强度削减/指针增量+展开（LLVM LSR）**：`row_i+j`、`row_k+j` 变 `pc+=8`、`pb+=8`，`aik` 只加载一次；来源 `https://llvm.org/docs/LoopStrengthReduce.html`。
- **GEMM 分块/打包/FMA 微内核（BLIS）**：A5 现有 i-k-j 已让 j 维 c/b 连续，n=640 单矩阵 3.2MB，分块是更大规模或向量化后的第二步；`https://github.com/flame/blis`。
- **SLP/VPlan 与受控浮点归约（LLVM；IEEE/CPython 语义）**：A5/A7 直线路径适合向量化，但多累加器会改结合顺序，默认不可开；仅可函数级/离线 PGO 驱动 opt-in，并做截断哈希边界回归。`https://llvm.org/docs/Vectorizers.html`、`https://llvm.org/docs/LangRef.html#fast-math-flags`、`https://docs.python.org/3/tutorial/floatingpoint.html`。

## 5. 落地方案

1. **buffer 直访+守卫外提（P0，M）**：新增带宽度的下标 IR 或在后端识别 `pa_buffer_*`，循环前一次性取 `data/len`（可复用 `pa_buffer_data` 字段但需可提升），对可证 `0≤idx<len` 的仿射内层直访，负下标/越界/别名失败走原慢路径。改 `lower/expr_gen.py:240-247`、`lower/call_b.py:712-730`、`typecheck/main.py:455-465`、`opt/bce.py`、`vbounds.py`、`ilv.py`、后端及 `buffer_mod.py`。风险：负下标、IndexError 时机、写后读与别名、RC/GC 销毁顺序、异常临时值；慢路径语义须不变。预期（估算）：A5 到 1.0–2.0s、A7 1.5–2.5s、A8 0.9–1.4s，均未计向量/FMA。
2. **浮点 phi 驻留+不改顺序的展开（P0/P1，M）**：先归因 `o2_ra*` 与工作树 `o2_fpwin.py` 的 xmm 溢出，展开 2–4 路独立链而不重排累加结合。A2 估算到约 300–450ms；显式多累加器/向量归约才可进一步到约 120–200ms（语义开关）。A3 评估 Win64 掩码批处理门控（`o2a.py:568-570`）或标量双路/不变量外提，目标约 350–500ms。
3. **bytearray/窄整数（P1，S–M）**：kind 增加 u8/i8/u16/i16 或独立 bytearray 容器，按宽度分配与窄存取，补齐构造和下标写；A8 内存 160→40MB，配合方案 1 估算约 0.5–0.9s。风险：bytes 别名/切片/迭代/转换与生命周期，对照容器边界文档与字节测试。位压缩筛法属算法变更，需单列评审，不得冒充语言补齐。
4. **A5 指针归纳+FMA/SLP（P1–P2，L）**：连续指针与定长展开后加 FMA（显式 contraction 开关）；分块/打包待规模证据。长期可能接近 C++ 的 138–200ms 区间（估算）。
5. **A7/A8 后续（P2，M）**：蝶形固定 4 读 4 写可做交织向量；位反转做强度削减/预计算；Win64 LTO/PGO 扩展（当前 SysV-only）需先证明内联 `buffer_mod` 收益。

## 6. 验证与度量

功能：`scripts/01/` 与官方 A 用例输出/校验和一致，重点回归负下标、越界、bytearray 切片迭代、异常时机、RC 顺序。性能：固定 P 核、≥15 轮交错，报 median/min/CPU/启动；本次并发负载单次值不做倍数结论。每开关独立可回退，保留 O0–O3 与 `--opt=none` 对照；沿用 `roadmap.md:136-141` 的收益与噪声门槛。复现：
`$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'; & 'D:\code\py\PyAdamas\build\win\pyadamas.exe' asm -O2 -o a5.s a5_matmul.py`；运行 `.\a5_matmul.exe 128`（另见 `a2_sqrt/a8_sieve/a3_mandel/a7_fft` 及参数）。

## 7. 优先级

- **P0**：① 仅覆盖“定长、连续、非负仿射、无回调”内层的 buffer 快路径与循环级守卫，慢路径原样；② 浮点 spill 归因与不改结合顺序的独立链展开。**最小第一步＝①的 f64/i32 版本，用 A5、A8 各做 15 轮对照。**
- **P1**：③ bytearray/u8-u16；④ A3 Win64 批处理或标量 ILP；⑤ A5 指针归纳与展开。
- **P2**：⑥ FFT 向量化/位反转；⑦ 分块打包与可选 FMA/多累加器（显式精度开关）；⑧ Win64 LTO/PGO、sieve 位压缩。

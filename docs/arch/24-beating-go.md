# 24 — 如何彻底甩开 Go：性能差距归因与路线（讨论稿，2026-12-09）

> 结论先行：**静态/动态指令数已经能解释大部分差距，且差距集中在三件事上**——
> ① 算术临时值全落栈（寄存器分配只覆盖部分形状）；② 容器访问是运行期调用（`pa_list_get/set` 不内联）；
> ③ 字符串/字典没有内联快路径。三件事做完，`nbody`/`spectral_norm` 可到 Go 的 0.7–1.0×，
> 再叠上**类型化数组上的 SIMD**（Go 基本不自动向量化），就是「彻底甩开」而不是打平。
> 本文只讨论，不改代码；数据口径见每节。

## 0. 当前比分（0.951 稳态墙钟，min-of-5）

| 用例 | PyAdamas | Go | pa/go | 判断 |
|---|---|---|---|---|
| binary_trees | 2.3 ms | 3.5 ms | **0.66** | 赢 |
| fasta | 2.3 ms | 5.1 ms | **0.45** | 赢 |
| matmul | 2.8 ms | 7.1 ms | **0.39** | 赢（SIMD） |
| sieve | 8.1 ms | 8.9 ms | **0.91** | 略赢 |
| fib | 14.7 ms | 16.7 ms | **0.88** | 赢/平 |
| fannkuch | 8.1 ms | 8.0 ms | 1.01 | 平 |
| mandelbrot | 19.0 ms | 17.3 ms | 1.10 | 略输 |
| nqueens | 84.8 ms | 63.9 ms | 1.33 | 输 |
| wordfreq | 31.0 ms | 21.9 ms | 1.42 | 输 |
| collatz | 30.2 ms | 15.2 ms | 1.99 | 输 |
| spectral_norm | 39.0 ms | 15.3 ms | 2.55 | 输 |
| nbody | 33.2 ms | 10.1 ms | 3.29 | 输 |

（0.951 表来自 `bench/compare/RESULTS-0.951.md`，5 轮取最小；本机多租户，绝对值有 ±10–20% 漂移。
今天现场重跑（repeat=3）时另两个子代理在跑基准，绝对值和个别用例不可比，故墙钟主表用 0.951，**Ir 表用同机同时刻**。）

## 1. 指令数口径（同 N、同算法，callgrind 动态 Ir）

把 N 缩小到 callgrind 可接受（nbody 2000 / spectral 80 / nqueens 9 / collatz 2000 / fib 24 / wordfreq 20000），
三种语言各自编译后跑 `valgrind --tool=callgrind`，取 PROGRAM TOTALS：

| 用例 | PyAdamas Ir | Go Ir | C++ Ir | pa/Go | pa/C++ |
|---|---|---|---|---|---|
| nbody | 8,719,259 | 3,648,184 | 3,106,418 | **2.39×** | 2.81× |
| spectral_norm | 5,951,780 | 2,846,159 | 3,089,144 | **2.09×** | 1.93× |
| wordfreq | 22,980,900 | 15,550,950 | 9,424,429 | **1.48×** | 2.44× |
| nqueens | 2,831,469 | 2,332,297 | 2,987,335 | 1.21× | 0.95× |
| collatz | 2,069,300 | 2,054,627 | 682,411 | **1.01×** | 3.03× |
| fib | 2,811,390 | 2,890,831 | 1,487,095 | **0.97×** | 1.89× |

两个非常重要的读数：

1. **collatz / fib 的指令数已经和 Go 持平**（甚至略少）——它们的墙钟差距（0.951 表里 collatz 2.0×、fib 0.88×）
   不是「多做了指令」，而是**同样的指令跑得更慢（IPC 低）**：临时值在栈上，store→load 转发延迟拖住依赖链；间接调用与分支预测也更差。
2. **nbody / spectral_norm 是真·多做了一倍指令**（2.1–2.4×）：每个算术结果都 `mov` 进栈再读回来；
   每个元素访问还有边界检查与 `list[float]` 的 kind 守卫（见下方勘误：列表访问本身早已内联）。

> **勘误（2026-12-09 晚，R2 实测）**：`pa_list_get/set` 自 0.287–0.303 起已**默认内联**，动态调用数为 0；
> asm 里静态出现的 `call pa_list_*` 是越界/kind 不匹配的**慢路径边**，不能当热调用证据。
> 容器侧真正的剩余开销是：① 每次访问 3 条边界比较（nbody `NO_BOUNDS=1` 上界 **−19.6%**）；
> ② `list[float]` set 的 kind 守卫（约 7%）；③ RC/tag 往返。nbody/spectral 的指令差主要来自
> **槽位 spill**（下一节）和上述边界/守卫，而不是容器调用。

## 2. 逐例归因（都有代码/asm 证据）

### 2.1 nbody / spectral_norm：容器调用 + 槽位 spill

`spectral_norm` 编译后 asm 的静态调用统计（`asm -O2`，`build/lead`）——这些是**慢路径边**，不是热调用：

```text
12 call pa_list_set    8 call pa_list_get    5 call pa_rc_inc_slow   16 call pa_rc_dec_slow
```

`eval_a` 的函数体是「每个 IR 临时值一条 store、下一条再 load」：

```asm
movq %rbx, %rax
addq %r12, %rax
movq %rax, 56(%rsp)      # %5 = i+j        → 栈
movq 56(%rsp), %rax
addq $1, %rax
movq %rax, 40(%rsp)      # %10 = %5+1      → 栈
movq 56(%rsp), %rax
imulq 40(%rsp), %rax
movq %rax, 48(%rsp)      # %11 = %5*%10    → 栈
movq 48(%rsp), %rax
sarq $1, %rax
movq %rax, 40(%rsp)      # %13 = %11//2    → 栈
...
```

同样的算式在 Go 里是 4–5 条寄存器指令。`eval_a` 在 `spectral_norm` 内层被调用 128k 次（N=80 时），
`eval_a` 的槽位往返 + 调用本身就是 spectral 的主要指令差来源。

**边界检查的独立上界**（`PYADAMAS_NO_BOUNDS=1` 强制无检查）：nbody Ir 8.72M → 7.01M（**−19.6%**），
spectral 5.95M → 5.56M（−6.5%）。容器侧剩余的独立大头是边界检查；「槽位往返 + tag/kind 守卫」仍在第一层。

### 2.2 为什么寄存器分配没兜住（现状的限制）

`docs/regalloc.md` 的实测结论：全局 RA 已落地（R1–R4），但**只覆盖两类值**：

1. 整函数常驻：按频次挑 ≤6 个槽进 callee-saved 池（`rbx`/`r12`–`r15`/`rbp`）；浮点 8 个（`xmm8`–`xmm15`）；
2. 块内借用：**整块没有调用**时，才把 `r8`–`r11` 借给块内临时 vreg；块结束全部归还。

→ 块里一旦有调用（例如 `eval_a` 里的 `call` 或任何 `call.rt`），临时值全部落栈；
`eval_a` 的块本身无调用，但**跨块变量**和**跨调用的值**依然走栈。`docs/regalloc.md` 在 2026-11 下了
「RA 不再作为性能方向」的结论——本文的数据建议**推翻这个结论的一半**：
不是要更大的池，而是要 **live interval 级分配（含跨块/跨调用）+ 更聪明的 spill 代价模型**。

### 2.3 wordfreq：字符串/字典没有快路径

热点是 `w = "w" + str(x % 1000)`、`if w in counts`、两次 `counts[w]` 读写。
Go 用 `map[string]int`（哈希缓存在 string header 上、开放寻址），pyadamas 走运行期 dict 调用 +
每次重新哈希字符串。Ir 1.48×、墙钟 1.42×，是「缺内联 + 缺 string hash 缓存」的典型。

### 2.4 nqueens / collatz / fib：IPC 与调用开销

- nqueens：递归 + 3 个 `list` 参数 + 每层 3 次下标读写。访问已是内联快路径 + 边界检查（int kind0）；剩余是递归调用与槽位往返。Ir 1.21×，墙钟 1.33×。
- collatz：Ir 1.01×，墙钟 0.951 表 2.0×（今天现场 1.2×，噪声）。纯整数循环，差距在栈往返依赖链与 `%`/`//` 的指令选择。
- fib：Ir 0.97×（和 Go 持平；Go 每次调用有栈增长检查，pyadamas 有递归/栈溢出检查，两者相抵），
  但 C++ 只有 1.49M（无 RC、寄存器分配充分）。这是「代码质量」差距，不是算法差距。

### 2.5 已经赢的：不要动

matmul / mandelbrot / sieve 靠**通用向量化**赢（0.39×/1.10×/0.91×），binary_trees / fasta 靠分配与 IO 实现赢。
这些说明通用管线是对的；差距是「标量热循环的代码质量」和「容器内联」。

## 3. 路线图（按 ROI 排序，R1 是总开关）

| 编号 | 动作 | 预期收益 | 成本 | 依赖 |
|---|---|---|---|---|
| **R1** | **MIR 层 + live-interval 贪心 RA**：IR→MIR（virtual reg / machine op / slot），线性扫描或 LLVM `RegAllocGreedy` 式贪心，跨块+跨调用；块内 vreg 不再落栈；peephole 收尾 | nbody/spectral Ir **−20~30%**、IPC +10–20%；collatz/nqueens **−5~15%** | 3–5 人周 | 无 |
| **R2b** | **循环边界消除 + float kind 守卫合并**（原 R2「容器调用内联」已在 0.287–0.303 默认落地）：任意系数仿射下标（`i*7`）+ `list[float]` kind4 守卫；带版本化回退 | nbody Ir **−20%+**（NO_BOUNDS 上界 −19.6%）、spectral −6.5%+；nqueens −5~10% | 2–3 人周 | R1（或先独立做） |
| **R3** | **类型化数组上的 SIMD**：R2 之后 `list[float]` 是连续 f64，nbody/spectral 的点积/力累加可向量化 4–8 宽 | nbody/spectral **1.5–3×**（Go 基本不自动向量化 → 这是「甩开」而不是「追平」的关键） | 2–4 人周 | R2 |
| **R4** | **字符串/字典快路径**：string 头缓存 hash；dict 内联探测（开放寻址/小表线性）；`str + str`/`str(int)` 快路径；str 常量折叠 | wordfreq **−20~30%** | 2 人周 | 无 |
| **R5** | **内联与专化**：cost model（LLVM `InlineCost` 思路）+ 小函数（eval_a/steps 类）在 -O2 就内联；跨函数常量传播/参数专化 | 标量循环 −5~15% | 2 人周 | R1（MIR 后内联更安全） |
| **R6** | **RC 削减**：借用/所有权分析已有基础（`borrow-loop-design.md`），把循环内「确知不逃逸」的 inc/dec 消掉；配合逃逸分析做栈分配 | nbody/binary_trees −5~15% | 3 人周 | 无（独立） |
| **R7** | **devirt/直接调用**：`PYADAMAS_DEVIRT_VCALL` 已有骨架（默认关）；等 R1 后把「静态类特化」补上 | 方法密集程序 −2~8% | 1 人周 | R1 |
| **R8** | 编译/链接吞吐（`as` 进程、直接对象发射） | 编译时间（非运行时） | 2–4 人周 | 可选 |

**顺序判断**：R1 是总开关（R2 的收益依赖 R1 的寄存器质量，R3 依赖 R2 的类型化数组，R5 依赖 R1）；
R2+R4 可以并行；R6 独立；R3 是「彻底甩开」的临门一脚。

### 3.1 目标形态（做完 R1–R3 的预期比分）

| 用例 | 现在 pa/Go | 做完 R1 | +R2 | +R3 |
|---|---|---|---|---|
| nbody | 3.29× | 2.4× | 1.5× | **0.6–0.9×** |
| spectral_norm | 2.55× | 2.0× | 1.3× | **0.5–0.8×** |
| nqueens | 1.33× | 1.2× | **1.0–1.1×** | — |
| collatz | 1.99×（噪声大） | **1.1–1.3×** | 1.0× | — |
| wordfreq | 1.42× | — | — | +R4 → **0.9–1.1×** |
| fib | 0.88× | **0.7–0.8×** | — | — |

结论：**R1+R2 打平，R3 才是甩开**；R4 补 wordfreq。R3 的可行性依赖「容器内联后 IR 能看见数组基址+线性下标」——
现在的 `pa_list_get` 是 call，向量化器根本看不见；这是 R2 必须和 R3 一起设计的原因。

## 4. 护栏（避免又走回「靶子优化」）

1. 每步用 **callgrind Ir + 墙钟 min-of-5 双口径**；Ir 降而墙钟不降（如 P2 的 codegen 实验）按协议回退。
2. 默认路径 asm 逐字节门禁（`/tmp` 语料 hash）不能破；新能力默认关或只在 -O2 以上开。
3. 向量化/R2 必须对**类型化**容器生效，不做基准形状特化（0.480 已删掉 SIMD 模板，这条是纪律）。
4. 每步同时跑 difftest + bench-12x4（48 组输出逐字节），防止优化改变数值语义。
5. R1 的 MIR 必须带 verifier（LLVM `MachineVerifier` 思路），每次 RA/peephole 后校验。

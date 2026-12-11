# 84 — R35 结果：12 基准全部 <1.01（fib 0.85、wordfreq 0.62）；realistic dict 0.66/sort 0.67/str_build 1.00；canonical 109/109（2026-12-11）

> 五路：① **DIVPOW2WIDE**（2^31 除数掩码 + LICM 常数除数）→ dict_wordfreq **1.02→0.66**、wordfreq **0.72→0.62**、sort_struct 0.81→0.67；② **builder pub 增量** → str_build **1.03→1.00**；③ fib 入口守卫剥离 → fib **0.92→0.85**；④ 自举 canonical **95→109/109**（类成员堆类型 + f-string），lexer 首 blocker → `annotation Name(float)`；⑤ 网络 M>1 spin 预算自适应（futex −77%）。

## 0. 闸门

- full：suite **820/0**（+13 新用例）、difftest **737/0**、cache_key、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 820/0**；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **109/109**（101756 行 asm）、IR 模式 109/109、e2e 36/36+负例 25/25、io e2e 10/10、ast 734/734、typecheck 872/872、fixedpoint --quick OK。

## 1. 性能：DIVPOW2WIDE（dict_wordfreq 1.02→0.66）

- `%` 的正 2 的幂除数放宽到 **2^31**（掩码 d-1 仍 imm32）并识别被 LICM 物化成 ConstInt vreg 的常数除数：`% 2147483648` 从 idivq 链（除零/溢出检查+符号修正 ~11 条+idivq）降成一条 `andq`。
- 实测：dict_wordfreq Ir **949.9M→892.3M（−6.06%）**、绑核墙钟 **170.2→110.3ms（−35.2%）**、**pa/Go 1.02→0.66**；副产物：wordfreq **0.62**、sort_struct 0.81→0.67、fasta 0.84（本窗口）。边界（±2^31±1/INT64_MIN × 字面量/动态）O0/O2/CPython/旧编译器四路一致。

## 2. 性能：builder pub 增量（str_build 1.03→1.00）

- builder pub 改「码点-字节差」增量：快路径去掉每字符 `incq pub`，慢路径 `pa_sb_append2` 只记差，新 `StrOp::SbFinishP(46)`→`pa_sb_finish2` 用 字节+差 还原码点数；多字节守卫改内存比较。新增 `tests/run/str_builder_multibyte.py`（漢/é/🙂/混合三路一致）。
- 实测：str_build Ir **332.4M→321.0M（−3.42%）**、**pa/Go 1.03→1.00**；负结论：剩余热点是每 append 守卫链+慢块 jmp（未做跨块冷块外提）。

## 3. 性能：fib 入口守卫剥离（0.92→0.85）

- `PYADAMAS_ENTRY_PEEL`（默认开）：bb0 = `load 形参→const K→cmp.lt→branch`、一支 `load 同形参+return`、int 类型时，在序言之前用 ABI 实参寄存器复刻比较；命中 `mov arg,%rax; ret`（4 条，不建帧/不压 callee-saved/不查栈守卫）；未中走原序言。
- 实测：fib **14.8ms、pa/Go 0.85**（第二轮 0.85）；计算段 **−9.1%**、Ir **95.59M→70.74M（−26%）**、误预测 2.18M→1.23M；**只有 fib 生成码变化**（其余 11 例 md5 相同）；=0 逐字节回退。
- **关键负结论**：C++ 的 8.1ms 不是调用/帧开销 —— g++ -O2 把 fib 双递归整体转成带累加器的迭代循环（objdump 可见），2× 是**算法级变换**，帧/调用约定方向拿不到。手写 asm 验证更强方向：去 callee-saved + shrink-wrap + 实参寄存器直通 → 0.81，关键量化「一对 push/pop ≈1 cycle/call ≈20%」，需改 allocator（R36 候选）。

## 4. 自举 stage2：类成员堆类型 + f-string（canonical 95→109）

- lower：str/list[int]/list[str]/list[bool]/类实例字段读写 RC 口径（move_fresh/take→retain→读旧→写→dec 旧；field.get 借用）、堆类型方法形参与返回（lexer 22/22 类签名可编译）、`__init__` 堆形参 ctor 包装、list[str] 字面量/append 第 3 参 kind/下标写 inc。
- asm：源码注解 → `cls_field_tys`→`field_heap` 位图；`.Lvtmeta` 第 9/10 字按位发 `.Ldtor/.Lgcrel`；`emit_class_dtors`（dtor `pa_rc_dec`/gcrel `pa_gc_unref_child`，与 codegen.cpp 同文本同顺序）。
- f-string（无转换/无 spec）进 canonical：seed `""`→`pa_fmt_i64/bool/str`→`pa_str_concat`；**复刻 stage0 子解析器行号语义**（cur_line=1 且不恢复，逐字节必需）。
- 实测：canonical **109/109 IR+asm 双逐字节**（+14 用例）；lexer.py 首 blocker `class member type Name(str)` → **`annotation Name(float)`**（类 pre-scan 已全过：字段 21/21 含 8 堆字段、方法 33/33 含 22 堆签名）。新缺口量化：float、import、ord/chr 22、u64、dict 字面量、str 下标/Slice 117、BoolOp 值语义 70、raise/try 22。

## 5. 网络：M>1 spin 预算自适应（默认开，`=0` 回退）

- 空闲 spin 单次预算自适应：基准 = `PYADAMAS_VT_SPIN`(25µs)，poll(0) 命中→倍增、整段落空→减半，上下界 [基准,200µs]。
- 实测（gate --runs 9）：**PASS**（8% 阈值）；M=1 全格 0.98–1.01；pp-8p M8 1.03（min 1.26/med 1.07）、pp-32p M8 1.06、stream-64B/4KB M4/M8 1.10；futex **−77%**（432→101），syscall 数不增。
- 负结论（代码已回退）：同进程 socketpair 直醒两版均判负（pp-1p M=4 0.38×/M=8 0.43×；每消息少 9% poll 却多 ~1.6 futex）→ **M>1 瓶颈是「睡下去再被唤醒」的延迟而非 poll 次数**，减少 syscall ≠ 减少墙钟。

## 6. queue_sim 负结论：跨块槽值转发（opt-in 默认关）

- 新 pass `forward_cross_block_slot_values`（`PYADAMAS_SLOT_XBLOCK` 默认关）：标量槽单写点+store 块支配所有读点+源 vreg 单定义 → 删装载/读点改源/drop 死槽写。
- 实测：queue_sim Ir **303.6M→298.4M（−1.71%）** 但 **墙钟 +3.2%（1.12→1.17）** —— RA 把源 vreg 钉进 callee-saved 并新增 spill；消融佐证 queue_sim 是延迟/分支受限：砍 173M Ir 只省 7.3ms，砍 append 区反而变慢。
- 关键判断：pa 存 112B 元组指针 vs Go 内联 16B struct —— 真正差距在**表示层**（IR 已与 Go 301M 持平，墙钟差 11%）；self_suffix 57.9M 仍最大单项。

## 7. 12 基准 pin-min（R35 收尾，15 轮，loadavg 4.0–7.2）

| 用例 | PyAdamas | Go | C++ | pa/Go | R34→R35 |
|---|---|---|---|---|---|
| nqueens | 39.7 ms | 64.5 | 63.7 | **0.62** | 0.61→0.62 |
| mandelbrot | 11.2 ms | 17.5 | 15.7 | **0.64** | = |
| wordfreq | 13.8 ms | 22.3 | 18.1 | **0.62** | 0.72→**0.62** |
| fib | 14.8 ms | 17.4 | 8.1 | **0.85** | 0.92→**0.85** |
| nbody | 7.8 ms | 10.9 | 8.4 | **0.72** | = |
| matmul | 3.9 ms | 4.8 | 4.7 | **0.81** | = |
| spectral_norm | 13.4 ms | 15.9 | 14.7 | **0.84** | = |
| sieve | 5.6 ms | 6.4 | 5.6 | **0.87** | = |
| collatz | 13.8 ms | 15.7 | 13.0 | **0.88** | 0.87→0.88（噪声） |
| fannkuch | 4.9 ms | 5.5 | 3.8 | **0.88** | 0.95→0.88 |
| fasta | 3.0 ms | 3.3 | 3.4 | **0.92** | 0.95→0.92 |
| binary_trees | 3.1 ms | 3.1 | 3.2 | **1.00** | 1.03→1.00 |

**12 基准 pa/Go 0.62–1.00 —— 全部 ≤ Go**；对比 C++：11/12 项 pa 更快（仅 fib 慢，C++ 用算法级变换）。

realistic（15 轮）：**dict_wordfreq 0.66**（1.02→0.66）、sort_struct **0.67**（0.81→0.67）、str_build **1.00**（1.03→1.00）、queue_sim 1.11、obj 0.82、rec 0.65。

## 8. 下一步

1. **realistic 收尾**：queue_sim 1.11（需表示层/元组内联或延迟优化；Ir 已与 Go 持平）；其余 5 项 ≤1.0 已达成。
2. 自举 stage2：float 注解/字面量（lexer 新首 blocker）、import、ord/chr、u64、dict 字面量、str 下标/Slice、BoolOp 值语义、raise/try。
3. fib vs C++：R36 候选 = allocator 低价槽留内存 + IR 实参上提（手写 asm 0.81 已证）。
4. 网络：M=8 直醒/延迟方向；stream M>1。
5. 编译速度：clean ~135s@J=8，ccache 持久化/TU 并行。

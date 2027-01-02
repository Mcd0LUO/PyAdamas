# 14 · 寄存器分配、指令调度、调用约定与代码质量

> 快照 `D:\code\py\PyAdamas`（HEAD `da93b959`，含未提交改动）；只读探索，未改 `src/`；结论基于 2027-01-02 磁盘内容与现有 `build\win\pyadamas.exe`（2027-01-01）。

## 汇总卡片

- **根因**：循环携带值/phi 与跨调用中间值走“块级槽线性扫描（终点最远驱逐）+ 仅单定义 vreg 按深度加权”两套分配；无区间分裂、phi 合并/回边寄存器传递。Win64 仅 1 个易失 XMM 且跨 `call.rt` 溢出；G13/B8 数组与字节访问仍是逐次运行时调用。
- **最大收益（估算，未做补丁 A/B）**：G13 `7901.5ms→约 2600–4000ms`（M-L，依赖下标内联+基址/边界提升与槽驻留联动；纯 RA 约 `1.1–2×`）；B8 `2182.2ms→约 1100–1600ms`（M）；A2 `797.1ms→约 600–720ms`（S-M，置信中低）。
- **现代模式 Top4**：① 代价驱动的活跃区间分裂（LLVM RAGreedy）；② 复制合并/phi 寄存器化+重物质化；③ 循环压力感知的 callee-saved 分配与栈槽着色；④ PGO 块布局+循环对齐。Go `ABIInternal`、循环 list scheduling 列次级。
- **优先级**：P0 循环 phi/槽驻留与回边写回消除；Win64 持久 XMM/溢出掩码；热点对齐+PGO 接入基准。P1 下标快速路径（跨分区）、槽代价模型/phi 合并、循环调度。P2 叶子 TCO、shrink-wrapping、Go 寄存器 ABI。

## 1. 现状与实测

**分配器是两套并存，且不覆盖循环 phi。** 命名槽用块级 use/def 位集+线性扫描，耗尽时驱逐“终点最远”区间，**无使用次数/循环深度代价**（`o2_ra2.py:133-215,227-371`）；堆/取址/handler hazard/运行时写回槽不候选（`o2_ra2.py:105-130`）。SSA 临时值权重为 `10^min(depth,4)`、循环不变 cmp 操作数另加权，但只收 `cross_block=1` 且 **`def_count==1`** 的值（`o2.py:605-649`）；权重序先占 `rbx,r12-r15,rbp`（`parse_meta.py:94`、`o2.py:672-687`），无调用叶子可借 `r8/r9`，标量循环预留 `xmm3-5`（`o2.py:688-762`）。块内按 last-use 复用（`o2.py:811-831`）；CFG 活跃位集允许不重叠跨块 vreg 共享保存寄存器（`o2_ra.py:148-318`）；`r11` 调用者池默认关（`o2_ra.py:6-8`）。溢出槽按活跃区间堆式着色复用（`machine.py:175-233`），帧再压缩（`machine.py:268-289`）。复制合并仅平凡 phi 简化（`ir/phi_simplify.py`）与“单定义 load 槽别名到 GPR”（`o2_ra2.py:430-507`），**无回边 phi 合并**。

**栈帧与调用约定。** SysV 参数 `rdi,rsi,rdx,rcx,r8,r9`+`xmm0-7`；Win64 `rcx,rdx,r8,r9`+`xmm0-3` 且调用方留 32B shadow（`abi.py:14-23`、`machine_abi.py:36-48`）。序言只 push 实际用到的保存寄存器（A2 仅 `rbx/r12`）；帧含槽、vreg 溢出、tag/GC 字、出参，Win64 大帧有逐页 probe（`machine_frame.py:3-38,93-103,161-211`、`function_body.py:69-84`）。普通调用无 TCO，仅闭包 shim/模块 init 用 `jmp`（`asm.py:717-734`、`mod.py:404-438`）；叶子自递归仅压缩出参/帧（`o2_ra.py:122-143`），仍有递归守卫。GC 根与异常 `longjmp` 要求堆指针寄存器/槽位图一致（`docs/design/gc.md:42,55,68`）。

**浮点 ABI 偏保守。** SysV 持久 XMM 为 `xmm8-15`；Win64 仅 `xmm4`（注释：避免序言保存非易失 XMM），跨 `call.rt` 按 `fp_masks` 溢出/重载（`o2_fpslot.py:5-14,136-144,279-329`、`func.py:423-429`）；`xmm6/7` 虽在机器校验白名单（`machine.py:292-299`）但无分配/保存支持，vthread 切换却保存 `xmm6-15`（`docs/design/vthread.md:83`）。`o2_fpwin.py` 是 list[float] 二车道 SIMD 窗口，不是 ABI 分配。

**调度、对齐、PGO、选择。** 调度器是 24 条窗口的局部 list scheduling，延迟仅 mul=3/load=4/其余=1，且 **`depth==0` 才运行**，显式排除循环块、store.slot、异常、生成器（`machine_schedule.py:32-76,175-190,292-338`）。循环头默认 `.p2align 5`（`function_body.py:56-63`），布局器另给回边 32B/热体 16B，且热体需 ≥6 块、≥30 指令或含调用（`o2_layout.py:362-409`）；PGO 仅 `PYADAMAS_PGO_*` 显式开启、带 CFG 哈希（`pgo.py:1-9,40-63`），默认布局仍是静态概率（回边 0.9）。选择侧有 `test` 融合、常量除法魔术、仿射 LEA、`setcc`（`nn.py:792-856`、`emit_alu.py:204,351-429`、`func.py:900`），**全后端无 `cmov` 发射**；`ir/ifconv.py` 只到 IR 分支消除。设计文档自陈“直接出汇编、自行维护栈帧与 RA”（`docs/design/architecture.md:103-108`）。

**汇编实验（`scripts/14/`，几十行裁剪样本，仅静态计数、未计时/重建）。** 复现：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'
& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' asm -O2 `
  'D:\code\py\PyAdamas\docs\opt-explore\scripts\14\hotloops.py' `
  > hotloops.asm
python count_loops.py hotloops.asm   # 另见 hello.asm/count_asm.py/loops.txt
```

| 循环 | 计数区域 | 汇编/IR | 栈 mov | 调用 | 证据 |
|---|---|---:|---:|---:|---|
| A1 混合 | 各分支回边区 | 29–50 / 21–27 | 1 | 循环体 0 | 少值无调用，与 91.3 分吻合 |
| A2 求和 | 回边区 | 21 / 13 | 4（含 movsd） | 快路径 0；sqrt 慢路径 1 | `s` 每轮 load+store，`0.5` 栈常量：`hotloops.asm:1004-1032` |
| B8 UTF-8 | 全分支聚合（含冷出口，偏上界） | 208 / 116 | 100 | 13 `pa_bytes_at` | 下标自带负索引/越界/异常；`runtime/selfhost/math_mod.py:549-557` |
| str 扫描 | 内层 | 31 / 11 | 6 | 1 `pa_str_char_at` | `str_methods_mod.py:1667` 附近 |
| G13 生命游戏 | 内层头到出口的直线段（不含回边/RC 块） | **110** | **58** | 约 9–10 buffer get/set | 对象指针每访问重载（`128/168(%rsp)`）；`hotloops.asm:1953-2186`；`buffer_mod.py:160-179` |

最简累加 `i/s` 每轮也有 2 load+2 store（`hello.asm:437-458`）：循环 phi 为多定义，进不了 vreg 权重分配，回边值经栈槽传递。基准（BRIEF 1.1）：G13 `7901.5 vs 387.0ms`（20.4×）、B8 `2182.2 vs 166.3`（13.1×）、A2 `797.1 vs 102.2`（7.8×）；A5/A7 疑似同类逐元素访问放大但本轮未反汇编。

## 2. 根因（时间占比为未测量估算）

1. **循环携带值/多值中间结果栈化**：循环有调用或同时存活的基址/下标/累加器超过 6 个保存寄存器时，`r8-r11` 被调用清空，phi 又无合并，形成每轮大量栈读写；G13 约 58/110 条为栈 mov。保守估占热路径指令 30–60%（静态口径）。
2. **逐元素运行时访问（跨分区，高置信）**：`pa_buffer_*`/`pa_bytes_at`/`pa_str_char_at` 含调用、负索引、边界、类型宽度分派；边界被证明也未把已知 i32 buffer 降为缩放寻址。这是 B8/G13 数量级差距的重要来源，单靠 RA 不能解决。
3. **溢出代价/分裂/合并缺失**：槽 RA 只看终点、不看使用与深度；vreg 权重只覆盖单定义；长区间不分裂，循环内外不区分，回边移动链无法消除。
4. **Win64 浮点保守 ABI**：单一易失 XMM + 调用溢出掩码，使 A2 累加器与常量栈化；SysV 的 8 XMM 与更多整数参数更宽松。
5. **调度/对齐/PGO 热点覆盖不足（中置信）**：循环块被调度器整体排除；条件块与回边分离时循环头可能无对齐（`hello.asm:394-419`）；PGO 默认关。估单点影响 0–10%，需计数器验证。
6. **TCO/cmov 收益面窄（低-中）**：主基准多为非递归数值循环；B8 多字节分类等复杂分支也不适合无条件化。

## 3. 可借现代模式

1. **代价驱动的区间分裂**（LLVM RAGreedy）：`spillCost≈Σ(use×循环深度)/区间长度`，循环外分裂、循环内只留携带值。<https://llvm.org/docs/CodeGenerator.html#register-allocation>
2. **复制合并/phi 寄存器化+重物质化**：扩展 `ra2_slot_alias` 到回边 phi，或让循环 phi 固定 callee-saved；常量/基址优先内存操作数或重算（`o2_ra.py:54-60`）。堆指针必须同步 GC 根/位图。
3. **循环压力感知分配+栈槽着色+shrink-wrapping**：跨调用存活的循环值优先保存寄存器；复用溢出槽（已有区间着色），错误/冷路径外移并延迟保存。<https://llvm.org/docs/CodeGenerator.html>
4. **PGO 布局与循环对齐**：离线 profile 驱动块放置/对齐；可加实验性全块对齐开关（LLVM `-align-all-blocks`）。<https://llvm.org/docs/PGO.html>、<https://llvm.org/docs/CommandGuide/llc.html>
5. 次级：**Go `ABIInternal`** 更多寄存器传参（9 整数/15 浮点）<https://go.dev/doc/asm#x86>、<https://go.googlesource.com/proposal/+/master/design/40724-register-calling.md>；**list scheduling/宏融合** <https://www.agner.org/optimize/>；叶子 TCO、`cmov` 终选。外部 C/runtime/vthread/GC 面大，不建议基准期动 ABI。

## 4. 落地（文件、风险、估算）

- **P0-A 循环 phi/携带值寄存器化（S–M，GC 风险高）**：先只放开 int/bool/float、无取址/异常/generator 的循环 phi；改 `o2_ra2.py` 代价与 `o2.py` 多定义候选、`machine_compact` 栈 home、回边 mov 发射。保留 `PYADAMAS_RA_*` 回退；过 micro/case、GC/异常/vthread 测试与帧断言。纯 RA 对 G13/B8 估 **10–25%**（G13 约 `6000–7100ms`、B8 约 `1700–1950ms`），A1 已较优、可能中性。
- **P0-B Win64 持久 XMM（M）**：`abi.py`/`o2_fpslot.py`/`win64.py`（`.seh_savexmm`）/`machine_frame.py`/`func.py:423-429`/`machine.py:292-299` 成套改；调用点仅对真正跨调用的 XMM 溢出。先做“无调用纯浮点循环”最小试点。A2 估 **5–15%**（约 `680–755ms`）；若瓶颈是 div/sqrt 延迟或转换则更低，需 perf 证实。
- **P0-C 对齐+PGO（S，低风险）**：修 `function_body.py:59-62` 循环头判定，让 `o2_layout.py:387-409` 接受 PGO 计数；基准脚本显式采集回放，先加可关对齐开关。估 **0–10%**。
- **P1-A 下标/字节/字符串快路径（M–L，跨分区）**：在 lower/`o2_idx(_tail).py` 把可证边界的已知 i32 buffer/bytes 降为缩放寻址+循环外检查，`pa_*` 仅留负索引/越界/类型冷路径；对象重赋值（G13 `grid=nxt`）与别名需每轮取基址。G13 静态指令或可由 110 降至约 15–30/迭代，时间给 **2–4× 宽区间（约 `2000–4000ms`，估算）**；B8 或向 C++ 靠拢（约 `300–700ms`，估算），但多字节分支仍限制上限。
- **P1-B 代价 RA/合并/循环调度（M–L）**：指令级区间与循环代价、phi 合并；在“无 store/调用”的纯算术内层放开 `machine_schedule` 深度限制（保留不增活跃数条件）；打通 `ifconv→cmov`。必须独立开关+全量回归，防帧变大或浮点/RC/异常顺序变化。
- **P2**：叶子自递归 TCO（`func.py/emit.py`，严格无 handler/GC 帧）；shrink-wrapping/冷块外移；Go 式内部寄存器 ABI 需评估 runtime、C 接口、GC、异常与 vthread，长期再做。

**验证**：前后对比 `scripts/14` 汇编的循环指令/栈 mov/call/对齐/帧大小/保存 XMM；跑 micro、case、GC/异常/generator/vthread 与 `machine_frame.py` 断言；计时按 BRIEF（warmup1、timed5、绑核、min），≥2× 才下强结论，只跑 A2/B8/G13/A5/A7/B1 子集，不跑全套。**未完成**：无 perf 周期/缓存实测、未对原 benchmark 逐行反汇编、未改码做 A/B；所有 ms 目标均为静态指令数推断，非承诺。

## 5. 建议顺序

先做**无调用纯浮点循环的一个 Win64 XMM + 循环对齐开关**（成本最低、可立即用 `asm` 验证），随后 P0-A 的标量 phi 驻留；P1-A 与索引/BCE/LICM 协同推进才可能真正吃掉 G13/B8 的数量级差距。

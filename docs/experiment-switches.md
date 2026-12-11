# 实验开关结账表（0.481 起；表内最新条目 0.711）

> 2026-11-24 收尾（[archive/round-0.471-0.518.md](archive/round-0.471-0.518.md) §8.2–8.3；该计划已从 next-round-plan.md 整体归档）。
> 每个开关只允许三种结论：**默认开** / **保持 opt-in**（写清理由与触发条件）/ **删代码**。
> 本表是唯一清单：新开关必须在这里登记，结账后不许留「挂着当待办」的条目。
>
> 口径：「默认」列是**不设任何环境变量**时的行为（`TYPE_TAGS` 的按需自动开是唯一例外，已在行内注明）；
> 「证据」列的数字都必须能用本页 §2 的命令复现。各条的落地/结账版本集中列在表后。

## 1. 结账表

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_BLOCK_LAYOUT` | **开** | `src/backend/layout.cpp`（`block_layout_on()`）+ `src/backend/block.cpp`（发射顺序/对齐）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R11，待 lead 闸门）** | 基本块发射顺序重排：按支配关系求自然循环深度，静态频率 = 100^min(深度,3) × 前向边分支概率；把「每块至多一个 fall-through 后继/前驱」建成最大权二分匹配（Kuhn 增广），破环优先改配代替断边，再拼成链（入口链最前、其余按最热降序）。热点后继成为发射顺序下一块后，无条件 jmp 整条不发、双跳分支只发一条条件跳。静态预测（对生成 asm 的 callgrind 逐指令计数 + 新布局模拟）：collatz 48,117,920 → 38,017,948（**−21.0%**，每轮 3 条 jmp 剩 1 条）、fannkuch −2.06%、wordfreq −0.38%、nqueens −0.34%、nbody −0.27%，其余 ≤0.1% 或 ±0；12 例全部不劣化。**风险**：热循环头若成为 fall-through 落点会失去 32B 对齐（R10 nqueens 反例：热循环头去对齐墙钟 −11%），collatz 内层头 b3 属此情形，墙钟需 lead A/B；`=0` 产物逐字节回退 IR 原序。 |
| `PYADAMAS_ALIGN_LOOPBODY` | **开**（`=0` 逐字节回退） | `src/backend/layout.cpp`（`align_loopbody_on()`，函数内 static 读一次；`compute_block_layout_plan` 填 `hot_loop_body`）+ `src/backend/block.cpp`（`emit_function` 的 `.p2align 4`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R36，待 lead 闸门）** | 每个函数**最热的那一层顶层自然循环的循环头**（支配分析求出的自然回边目标，深度==1）对齐到 16B；只对齐一个函数一处，且仅当循环体「大且含调用」（体块数 ≥6、指令数 ≥30、含 call 类指令）—— 小纯算术热循环对任何代码位移都极敏感（collatz 无过滤时 **+21.5%**，加过滤后中性）。判据纯 CFG/静态频率/结构，无程序名特判。**实测（pin-min 配对中位，绑核 41，同轮交替；on/off = 本项开/关）**：queue_sim **0.972**（−2.8%，41 轮另测 −3.3%）、obj_dispatch **0.986**、其余 16 例 ±0.8% 内（collatz 0.9997、str_build 1.0004、nqueens 0.9993、fib 0.9995）；18 例输出逐字节一致、`=0` 时 queue_sim asm 与改动前 **byte-identical**（`cmp` 验证）。**根因探针**：同一份 queue_sim asm 手工在 for 体入口（旋转后的循环头）加 `.p2align 4`，body 起点从 0x507b 落到 0x5080（64B 边界），31 轮配对中位墙钟 **0.950–0.955**、Ir 不变；而只移 1B 中性、对齐 while 体/头/尾块均中性或 **+15~21%**（两份对齐叠层实测 +15%）。风险：地址效应本质是布局彩票，其它程序可能落在坏槽；本表数据只覆盖 12+6 基准，需 lead 全闸门复测。`docs/arch/85-r36-qsim12.md` |
| `PYADAMAS_INNERLOOP_PAD` | **关**（opt-in；未设/非法值 = 不填充、逐字节回退） | `src/backend/layout.cpp`（`innerloop_pad_delta()`，函数内 static 读一次；`compute_block_layout_plan` 填 `innerloop_pad_before`）+ `src/backend/block.cpp`（发射 `.space δ,0x90`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **保持 opt-in（R42/qsim18）** | depth≥2 热自然循环的**死区 padding**：按「深度降序、静态频率降序、块号升序」取最热的一个 depth≥2 自然循环，在其「最靠前的发射块、且上一块以无条件跳转/返回结束」的死点插 δ 字节 0x90（填充不在执行路径上、零指令成本），只改变该循环及其后代码的绝对地址；δ 由 `tools/innerloop_pad.py` 两遍地址反馈选择。**背景（queue_sim）**：simulate 内层 while（depth=2）整体平移 0..63B 的族实测墙钟 **0.988–1.316**（两独立窗口 64 点 r=0.9990），Ir/Bc/Bcm 逐点不变；自然对齐判负（内层头 32B 对齐 **+25.4%**、16B 中性、回边 32B **+21.8%**），故不做对齐默认开关。**可复现正面 δ**：35–38 稳定 −1.0~1.3%（两窗口 + 31 轮复核 p75<1.0）；工具在 queue_sim 选 δ=36（复核 0.9877，p25–p75 0.9843–0.9919）→ **pa/Go 1.0565→1.0469（<1.05 达成，余量薄）**。**判据实验**：R40 E1+RA 五开关单独墙钟中性（1.054），在 E1 产物上重选 δ=37 后 **1.017–1.021（两窗口）**。默认关：18/18 可执行文件逐字节回退（默认 vs 非法值），默认 vs δ=16 的 asm 差异只有 12/18 例共 14 行 `.space`（0 删除/0 其他）。`docs/arch/95-r42-qsim18.md` |
| `PYADAMAS_ITUP_LOAD` | **关（opt-in）** | `src/opt/itup_load.cpp`（`itup_load_on()`，IR 遍 #29，排在 `list_data_ptr` 之前）+ `src/backend/call.cpp`（`gen_index_unchecked_load_itup`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **保持 opt-in（R39；数据已达默认开门槛，按时间盒先 opt-in）** | 内联元组元素定偏移读：本函数内可证内联的元组（`tuple.new` ≤8 元素 / 本地「只 append 内联元组」的 list 槽读出）的 unchecked 常量下标读打 `Inst::inline_tuple_base`，后端按 `base+48+8*idx` 直接寻址，省掉 `+16` 取 data 指针一级。**实测（queue_sim -O2）**：callgrind Ir 303,630,989 → **297,026,999（−6,603,990，−2.18%）**；配对 pin（`tools/pin_ab.py`，3 窗 31/61/41 轮、ABBA、A/A 1.0033/1.0011/0.9987）：**NEW/BASE 配对中位 0.9905 / 0.9882 / 0.9920（−1.0~1.2%，p75 均 <1.0）**；`jcc_audit --profile` 两版热 taken 越界均 0（非布局彩票）；18 例基准里**只有 queue_sim asm 变化**（其余逐字节相同），默认下 queue_sim asm 与基线 byte-identical；开启时全量 difftest **738/0**、输出 1742000。`=1` 开、未设/`=0` 逐字节回退；翻默认只需改 `itup_load_on()` 判据 + 本行 default 列。`docs/arch/91-r39-qsim-e12.md` |
| `PYADAMAS_ARG_HOIST` | **开**（`=0` 逐字节回退） | `src/opt/arg_hoist.cpp`（`arg_hoist_on()`，IR 遍 #31，排在 `fold_stats` 之后）+ `src/backend/param_pin.cpp`（`param_pin_on()`，发射期判定）+ `src/backend/regalloc_temp.cpp`（直通寄存器从临时池摘除）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R37，待 lead 闸门）** | 两个机制同一开关：①IR 遍把「第二个调用实参的纯计算链」上提到块内第一个调用之前（只搬不抛、输入只读 int/bool 形参槽的链）；②后端把「全部读取都在任何破坏实参寄存器的指令之前」的 int/bool 形参槽直通到入口 ABI 实参寄存器——不落实参、不提升 callee-saved、load.slot 直读寄存器，省掉 fib 每调用的 push/pop + 落位 mov。**R37 修 R36 的 27 例 difftest 误编译（三类根因）**：①块内临时池把 %r8/%r9 借给临时值，覆盖了落在第 5/6 个实参寄存器里的形参（194_vcall_abi 数值错）→ 直通寄存器从 `block_temp_pool_` 与无调用函数跨块正则池摘除；②`slot_entry_reg_` 在生成器分支不重置，生成器 resume 函数读到上一个函数的 pin（24_async `invalid temporary stack mark`）→ 判定对全部函数调用（生成器内部立即清空）；③块内「第一个破坏点」按 load 处计算，load 被上提到块首后使用点在破坏点之后也放行（127_bound_method O2 垃圾值）→ 按整块位置计算；另补全破坏点判据：移位（%cl）、非浮点字段写（scratch_field=%rcx）、`not unknown`（pa_truth_unknown 调用）。**验收**：difftest 738/0、套件 808/0、定向 ASan 93/0（async/gen/closure/exception 类）；`=0` 时 12 基准 asm 与基线 `a4d746d0` 逐字节相同；默认开只改 fib（29 行）/spectral_norm（13 行）asm。fib pin-min 同窗口 A/B（25 轮交替、绑核 95、loadavg 21.7）：13.712 → 14.309 ms（**−4.2%**）、pa/Go **0.816**（<0.80 未达，差每调用 1 条指令）。判据与实测见 `docs/arch/85-r36-fib.md` §6。 |
| `PYADAMAS_RA_OPT` | **关** | `src/main.cpp`（`prog.ra_opt`；manifest 行 `raopt`） | **保持 opt-in** | 0.475 两窗各 15 轮：realistic 合计 −0.2%（逐例 \|Δ\|<0.7%，obj_dispatch +0.2%）、classic 合计 +1.8%（**反号**）。asm 真正变化的只有 3 例：nqueens **+8.5%**（p25 +7.0%，回退方向）、fasta +4.8%（p25 +20.9%）、dict_wordfreq −0.7%；其余 15 例 asm 逐字节相同。0.470 的入口私有全局提升之后 obj_dispatch 上收益已归零。**触发条件**：出现「同块跨调用、活跃区间长」的新热循环，或 call graph 分析落地后重测；`docs/ra-opt-design.md` §6 |
| ~~`PYADAMAS_RA_SPLIT`~~ | **已删除** | `src/main.cpp`：设了非 0 值直接 `error` 退出（rc=2） | **删代码（已完成）** | `docs/regalloc.md` §已否决：三轮实现均 +27~28%。已按清单删除 `assign_slot_regs_split`、`slot_loc_/slot_reload_in_/slot_spill_out_` 及其在 `block.cpp` 的 5 处使用、`spill_placement.{cpp,h}`、`Program.rc_split` 与 manifest 行 `rcsplit`。**验收**：默认路径 12 基准 asm 逐字节不变（删前/删后 `cmp` 全同）；只剩一条 rc=2 报错文案，防止 A/B 脚本误以为在跑另一条分配路径 |
| `PYADAMAS_RA_GRAPH` | **已删除** | `src/main.cpp`：残留一条报错（rc=2） | **删代码（已完成）** | 图着色分配器整段删除（0.3xx）。只剩报错文案，防止 A/B 脚本误以为在跑另一条分配路径；无死代码。`docs/regalloc.md` |
| `PYADAMAS_LOOP_OPT` | **3**（默认开：bit0 跳转线程化 + bit1 仿射 BCE） | `src/main.cpp`；`1`→3、`0`→0、数字掩码 4–7 开发期 A/B | **默认开（现状）** | bit0 纯 CFG 等价变换（nqueens −2.9%，其余中性；含单块直线循环体的函数由 pass 内部跳过，避免破坏向量化）；bit1 仿射 BCE。**bit2（同块 load 去重）实测负收益**，只能显式掩码开。`docs/intloop-design.md` §2 |
| `PYADAMAS_LOOP_ROTATE` | **开** | `src/opt/loop.cpp`（`rotate_relaxed_on()`，函数内 static 读一次）+ `src/opt/opt.cpp`（#23 `rotate_loops_relaxed_function`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R12，待 lead 闸门）** | 循环旋转泛化：旧形状只认「头块 branch 直接指向回边块」（单块循环体 while）；新版只要求头块 branch 后继不是头块自己，把唯一回边块 B→头块的 jmp 换成 B→latch（克隆头块），条件求值次数不变。**必须排在 BCE/ILV 之后**（pass #23）：旋转改变自然循环回边位置，先旋转会让 BCE 匹配不到（nqueens 实测 BCE 收益 −31M Ir 全丢、净 +12.9%）。callgrind Ir：nqueens 241.90M→**232.64M（−3.83%，−9.26M；动态 jmp 11.00M→1.74M）**、fannkuch 33.32M→**32.15M（−3.50%，−1.16M）**，其余 10 例 ±0.001% 内；5 个向量化基准向量指令数不变。`=0` 时 #23 直接跳过，12 例 asm 与改动前逐字节相同。风险：头块含 RC cleanup 等副作用指令的循环也会克隆 latch（求值次数不变，difftest 696/0、suite 765/0+IR verify 覆盖）；热循环头成为 latch 落点涉及对齐/DSB，nqueens 墙钟配对实测中位 −4.5%、fannkuch −2.7%，需 lead 多轮 A/B。 |
| `PYADAMAS_BORROW_OPT` | **关** | `src/main.cpp`（`prog.borrow_opt`；manifest 行 `borrowopt`） | **保持 opt-in** | 命中即纯赢、不命中 asm 逐字节不变：12 基准里 obj_dispatch 300.59→202.24 ms（**−32.7%**，指令数 −43.2%）、dict_wordfreq −6.5%、sort_struct −2.6%，其余 15 例产物不变。**但日常语料没有可测收益**：`bench/daily` 23 例（其中 5 例命中借用）BURST=20 × 15 轮聚合 **−0.1%**（全在 ±1% 噪声带内；`bench/daily` 的命中用例都 <30ms）。命中 5 例：a5_todo_cli / b1_log_parse / b2_normalize / b3_template / b5_re_extract。**缺的证据**：①一个 ≥100ms、借用能命中的真实语料用例，测得 ≥2% 且 p25 同向；②或 3 倍长的日常语料集上聚合越过 ±1% 噪声带。在此之前默认化 = 用所有权正确性风险换一个量不出来的收益。`docs/borrow-loop-design.md` §8/§9 |
| `PYADAMAS_STR_IADD` | **关** | `src/lower/str_iadd.cpp`（编译期门控，默认关） | **保持 opt-in** | `s = s + t` 唯一所有者原地追加：合成累积循环 −86.1% 指令 / 15→7ms；bench/daily 命中案 b1 −1.07%、c1 −0.49%、c3 −0.30%、b2 −0.21%，44 案合计 −0.01%（噪声）。命中即纯赢、flag-off 零影响。`docs/str-iadd-design.md` |
| `PYADAMAS_INLINE_STRDICT` | **开** | `src/main.cpp`（`prog.inline_strdict`，未设=开、`=0`=关，任何 -O 档）→ `src/backend/call_inst.cpp` 按调用点静态形状换调用符号 → `runtime/rt_dict.c` 的 `pa_dict_*_str` 专用入口；缓存键含该名字（设置时） | **默认开（R4b 起，2026-12）** | `dict[str, 标量]`/`set[str]` 快路径：DictGet/DictSet/DictContains/DictTryGet/GetOr/GetOpt/Bump 的调用目标换成专用入口，把「`chash` 命中 → 开放寻址探测 → 字符串内容比较」做成不经过 `dict_hash_value` / `dict_key_eq` / `pa_str_eq` 三层分派的直线路径；**R4b 形状收窄**：只有调用点静态类型是 `dict[str,int/float/bool]` 或 `set[str]` 才换符号（int 键/未注解 `{}`/堆值域保持通用入口），未命中/类 key（`hash_slot`/`eq_slot` ≥ 0）/增量标记期在 prologue 之前**尾调**回原入口。实测（callgrind Ir，flag off→on，`docs/arch/31-p10-results.md` §2）：wordfreq 221.89M → **201.20M（−9.3%）**、dict_wordfreq 1,441.68M → **1,210.82M（−16.0%）**、rec_memo（dict[int,int]）1,816.38M → 1,816.38M（**±0，回落税归零**）；flag-on 全闸门 suite **761/0**、difftest **692/0**、cache_key 26/26、bench-12x4 48/48 逐字节一致。`=0` 的 asm 与默认化前逐字节一致（回退）；默认切换改变 exe build-id → modcache 一次性全 miss（本机 458 条/≈60 s）。fast 入口的探测/相等判定与 `dict_lookup`/`dict_key_eq` 同构（len≤7 逐字节、len==8 整字、更长退回 `pa_str_eq`）。语义钉子：`tests/run/inline_dict_smoke.py` |
| `PYADAMAS_LIST_SUFFIX` | **开**（`-O2` 起默认开；`=0` 回退；manifest 行 `listsuffix`） | `src/main.cpp`（`prog.list_suffix`）→ `src/lower/list_suffix.cpp` | **默认开（R14，-O2 起）** | 唯一持有者 list 的后缀原地收缩（`rest=[]; copy_range(rest,src,lo,hi); src=rest` 形状）。R14 把 prologue（每轮新建空 list 的 alloc/free）一并删掉后收益兑现：**queue_sim callgrind Ir 1,531,736,368 → 1,020,240,618（−33.4%）**、墙钟 min-of-7 三组 214/403/409ms → 141/253/260ms（**1.5–1.6×**）；12 基准 O2 全部 ±25 Ir（≤0.0002%）、realistic 另外 5 例 ±100 Ir，仅 queue_sim 命中。prologue 删除 fail-closed 条件：temp push/take 成对、`%m`/`%old` 单用、`d` 全函数只有本 prologue+出口 store0、出口有 `load d → rc_dec`。`docs/list-suffix-design.md` |
| `PYADAMAS_FWD_TEMP` | **开** | `src/backend/fuse.cpp`（`temp_fwd_on()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R7；规则②于 R10 起默认开）** | 单次使用的取值指令结果免落临时槽：①`IndexLoad`→紧邻 `Cmp` 留在 `%rax`（nqueens `if cols[c]==0` 三个 `index.get`）；②`load.global`→紧邻消费者整条不发、别名到全局操作数（sieve `flags.append(1)` 每轮 2 条）。判据纯 IR 结构（相邻 + `use_count==1` + `!cross_block_` + 类型白名单），值的存活窗口内零条指令。`=0` 产物逐字节回到旧行为。**R10 实测（callgrind Ir，本机，12 基准 -O2）**：规则②的独立开关 `PYADAMAS_FWD_GLOBAL` 由 opt-in 改为**默认开**（=0 回退）——历史上 fib +6.06% 的负结论已定位为无关的 `.LfN`/`.p2align` 布局假象（见 `PYADAMAS_FN_ALIGN` 行），修复后 fib ±0.00%；sieve 13,066,203 → **12,066,203（−7.65%）**、wordfreq −0.33%、spectral_norm −0.004%，其余 ±0。`=0` 时 12 基准 asm 逐字节回到旧行为。`docs/fwd-temp-design.md` |
| `PYADAMAS_FN_ALIGN` | **开** | `src/backend/block.cpp`（`fn_align_on()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R10）** | 函数入口标签 `.LfN` 是所有直接调用/入口引用（`entry_ref`）的目标，旧实现排在 `.p2align 5` **之前** → 每次 call 先执行对齐填充的 nop 串才落到函数体。R10 把 `.p2align` 移到标签前（标签与函数体入口同址）。**实测（callgrind Ir，12 基准 -O2，只开本项 vs 基线）**：fib 116,665,227 → **109,616,063（−6.04%）**（fib(32) ≈ 7.05M 次自调用，每次省 1 条 11 字节 data16 nop）、binary_trees −0.50%、nqueens −0.31%，其余 ±0。`=0` 时 12 基准 asm 与改动前逐字节相同。此修复同时解除了 `FWD_GLOBAL` 的 fib 回归（对齐填充不再随代码尺寸改变被执行）。 |
| `PYADAMAS_FIELD_TY` | **开**（`=0` 逐字节回退） | `src/typecheck/fieldtype.cpp`（`field_ty_enabled()`，函数内 static 读一次）+ `src/typecheck/{func,stmt,classdef,infer,typecheck}.cpp`；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R31，待 lead 闸门）** | 隐式字段单态定型：`self.x = v` 补出来的字段在**所有写点都是本类方法内 self 写、值类型已知且完全相同、类无基类/子类/动态属性/装饰器**时把字段定型，否则 fail-closed 保持 unknown（含宽限轮：`self.n = self.n + 1` 的「读自己字段」写点允许借 hint 定型一次，下一轮 bad 仍在就永久放弃）。跨轮 replay 收敛（787 文件实测 max 3 轮，8 轮上限后丢弃全部 hints），hints 的 ClassInfo 指针按 AST ClassDef 身份重映射。**实测（callgrind Ir，binary_trees -O2）**：4,854,426 → **4,186,244（−13.76%）**——字段读从 unknown 变 `Node | None` 后，`__init__` 不再发射保守 GC 帧记录、`pa_rc_dec_unknown` 换 `pa_rc_dec`/`pa_gc_unref_child`、只有标量字段的类连 dtor/gcrel 都不发；12 基准 asm 只有 binary_trees 变化（555 行 diff），其余 11 例与 7 个 realistic 例逐字节相同；墙钟被进程启动（≈2.5–3.5ms）主导，pin 方向一致但噪声内（min-of-60 on/off ≈ 1.03）。**负结论**：本项**不能**关 rc_index —— 类对象创建（`pa_class_new`/ClassNew）在 `ir_module_needs_unknown_index` 里是硬依赖，字段全部显式标注的对照版本仍不发射 `pa_disable_unknown_index`；字段定型的收益来自 unknown RC/帧记录路径而非索引维护。 |
| `PYADAMAS_EXIT_DEC_ELIDE` | **开**（`=0` 逐字节回退） | `src/lower/impl_slots.cpp`（`exit_dec_elide_on()`，函数内 static 读一次）+ `src/lower/borrow.cpp`（出口释放形态识别）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R33 修复后）** | 程序退出时的全局根释放改发 `pa_rc_dec_exit`：类实例必在 GC 堆链上，紧随的 `pa_gc_shutdown` 整链 release+free，不再逐个 RC 级联；有 `__del__` 的类由运行期退回 `pa_rc_dec`（退出时序不变），str/list/dict 仍走 `pa_rc_dec`。R27 曾因 obj_dispatch 热循环 Ir 1.13G→2.73G 回滚默认；R33 定位为 `borrow.cpp` 的 `is_global_exit_load` 只认 `RcDec`，换成 `RcDecExit` 后入口私有全局借用候选整类失效（每轮退回 inc/dec + load.global），修法是出口释放两种形态都认。**实测（callgrind Ir，binary_trees -O2）**：4,011,096 → **3,312,321（−17.42%）**；obj_dispatch 恢复到基线（+33 Ir）；其余 11 基准 + 4 realistic 例 ±50 Ir。墙钟进程内同核 pin-min（ABBA 31–41 轮、无 taskset wrapper、load 5.4–13.5 三窗口）：**0.9156 / 0.9196 / 0.9149**（≈−8.3%），pa/Go 1.10–1.12 → 1.01–1.03。`=0` 时 12 基准产物与基线编译器逐字节相同。证据 `docs/arch/79-r33-exit-dec-elide.md` |
| `PYADAMAS_VECT_IMMSTORE` | **开** | `src/backend/vect_planner_body.cpp`（`vect_immstore_on()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R10）** | 向量循环里「跨步/散射写**编译期整型常量**且能放进 imm32」的形状：每 lane 的标量 store 改发 `movq $imm, m64` 一条，替代「广播值 `movsd` + `movhlps` 抽高 lane + `movsd`」（每 2 lane 3→2 条）。判据只有「写出值是 IR 常量 + 落在 imm32 + 形状本来就逐 lane store」，无循环形状/基准特判；数值写（寄存器值）与连续写（单条 movupd）不受影响。**实测（callgrind Ir）**：sieve 12,066,207 → **11,549,246（−4.28%，−516,961）**，其余 11 基准 ±0（布局噪声 <0.01%）。`=0` 时 asm 与改动前逐字节相同。 |
| `PYADAMAS_APPEND_IMM` | **开** | `src/backend/inline_containers.cpp`（`append_imm_on()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R10）** | append 值为**编译期整型常量**（能放进 imm32）时，内联快路径用一条 `movq $imm, m64` 直接写元素，省掉「`movq $imm, %rsi` + `movq %rsi, (data,len,8)`」的寄存器中转（热路径每轮 −1 条）；慢路径（扩容/种类升级）在 `call pa_list_append` 前补装 `%rsi` 实参，语义不变。判据只有「值是 IR 常量 + imm32」，无循环/基准特判。**实测（callgrind Ir，默认全开 vs 仅缺本项）**：sieve 11,549,246 → **11,049,262（−4.33%，−499,984）**（append 循环 14→13 条/轮）、matmul −14,390（−0.14%），其余 10 例 ±0。`=0` 时 12 基准 asm 与改动前逐字节相同。 |
| `PYADAMAS_APPEND_FILL` | **开** | `src/lower/stmt.cpp`（`append_fill_enabled()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R11，待 lead 闸门）** | append 填充惯用法：`while i < N: xs.append(v); i = i + 1`（v 是常量/循环不变量，xs 静态元素非堆或全 float）识别后整段换成一次 `pa_list_fill`（一次扩容 + AVX2 批量写 + len 一次性更新）。判据全在 AST/静态类型（循环体恰好一条 append + 一条 i 自增、v/N 是纯表达式且不引用 i、i/N 都是 int、元素种类 0/4、不在 try/with 内、i 非 cell/env），无程序名/形状特判。sieve 的 flags.append(1) 循环静态 13 条/轮 × 500K 轮 → 一次调用 + 批量写，静态预测 sieve Ir −6.6M（−60%）；`=0` 时降级器不识别该惯用法，产物与基线逐字节一致。**本轮子代理不构建：收益与闸门由 lead 实测** |
| `PYADAMAS_AVX2_SCATTER` | **开** | `src/backend/vect_avx2.cpp`（`vect_avx2_scatter_on()`）+ `src/backend/vect_planner_loop.cpp`（planner 门控）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R12，待 lead 闸门）** | 不变量步长（`while q < n: xs[q] = v; q += p`）的 4-lane 跨步散射写：写值是 imm32 编译期常量时，lane 0..3 的地址 q / q+p / q+2p / q+3p 各发一条 `movq $imm, m64`（J1 复用成全下标 J3=q+3p，另算三个负基址 base-24p / base-16p / base-8p），每轮 4 条 store + 1 lea + cmp + jl = **7 条 / 4 元素（1.75 条/元素）**，2-lane 是 6 条 / 2 元素（3.0 条/元素）。本段全是标量 store 与 GPR 算术，**无 VEX 指令**，因此不做 `pa_cpu_avx2` 运行时派发。判据只有 IR 结构（stride 形状 + imm32 写值 + 至少 3 个空闲 scratch 寄存器；否则零字节回退 2-lane），无基准名/形状特判。**实测（callgrind Ir，本机；base = 145d12cc）**：sieve 主函数 4,120,550 → **2,832,921（−31.3%）**（与下一行叠加后 2,707,921）；单独归因 −1,287,629。其它 11 基准 ±0.01% 噪声内（loader 抖动 ≤50 Ir）。`=0` 时 planner 把步长循环整段留给 SSE2；**两个 R12 开关都 =0 时 sieve 的 as 与同路径基线构建逐字节相同**（实测 diff 为空）。`tests/run/vect_stride_scatter.py`（n%4 边界、小 n、imm32 边界值、非 imm 回退、p 取多种值）语义钉子 |
| `PYADAMAS_AVX2_CMPFUSE` | **开** | `src/backend/vect_avx2.cpp`（`vect_avx2_cmpfuse_on()`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R12，待 lead 闸门）** | 4-lane Eq 谓词归约融合：`acc += (a[i] == c)` 的 0/1 结果只被归约加法一个使用点使用、且 Cmp 步骤与 Red 步骤相邻时，用 `vpcmpeqq` 的全 1/0 掩码直接 `vpsubq` 从累加器减掉（每 4 元素省 `vpsrlq $63` + `vpaddq` 两条）。模 2^64 上减法与先转 0/1 再加法同群，逐 lane 值与出口水平求和逐位一致。判据只有 IR 使用关系；Ne/非相邻/多使用者不融合。**实测（callgrind Ir）**：sieve 主函数 4,120,550 → **3,995,550（−125,000 = 500000/4 × 1 条）**。`=0` 恢复 `vpcmpeqq + vpsrlq + vpaddq`。`tests/run/vect_stride_scatter.py` 含 n%4 边界与「比较结果被两个累加器使用」的不融合回归 |
| `PYADAMAS_AVX2_RED_UNROLL` | **开** | `src/backend/vect_avx2.cpp`（`vect_avx2_red_unroll_on()`）+ `src/backend/vect_planner.h`/`vect_planner_loop.cpp`（`VAvx2Ctx::xmm_pool` 传空闲 xmm 池）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R13，待 lead 闸门）** | 4-lane **整数归约循环**的两项通用优化：①**装载折叠**——已融合的 Eq 谓词归约，比较侧来自「紧邻 Cmp、单使用点、coef==1」的 4-lane 装载时折进 `vpcmpeqq` 的 rm 内存操作数（VEX 内存源不要求对齐），每 4 元素省 1 条 `vmovupd`；另加「该寄存器在本段步骤里无其它读点」守卫（装载 CSE 会让多个 vreg 共用一次装载，如 `if xs[i]==1: k+=1` 与 `s+=xs[i]`）。②**多累加器展开**——无归纳变量算术、所有 Load/MapStore 的 coef==1 且空闲 xmm 池够 (U-1)×归约数 个额外累加器时，体展开 U=4（否则 2）组、每组独立累加器；额外累加器初始全 0，出口先 `vpaddq` 并回 IACC 再走原折回序列（模 2^64 加法交换群 → 逐位一致）。判据只有 IR 结构 + 寄存器可用性，无基准名/形状特判；**=0 时两项都不做，产物与 R12 逐字节相同**（12 基准实测 diff 为空）。**实测（callgrind Ir，本机 -O2，隔离本开关）**：sieve 3,235,744 → **2,735,807（−15.45%，−499,937）**（扫描归约循环 7 条/4 元素 → 12 条/16 元素；sieve 的 n=500000 是 16 的倍数，装载折叠在此例不贡献，只有在 n%16 余数段生效）；本开关 + SCATTER_UNROLL 同时开：**2,349,477（−27.39%）**。其它 11 基准 asm 逐字节不变。回归钉子：`tests/run/vect_stride_scatter.py`（新增 n%16 边界、非零初始累加器、双归约用例）。 |
| `PYADAMAS_AVX2_SCATTER_UNROLL` | **开** | `src/backend/vect_avx2.cpp`（`vect_avx2_scatter_unroll_on()`）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R13，待 lead 闸门）** | 4-lane 跨步散射循环（`while q<n: xs[q]=v; q+=p`，写值 imm32）的**4 组展开**：每轮 16 个元素 = 16 条 `movq $imm,m64` + 3 条组间下标 lea（JT = J3+4p/+8p/+12p，4p 放 %rax）+ 1 条推进 lea（J3 += 16p）+ cmp + jl = **22 条/16 元素（1.375 条/元素）**，原 4-lane 循环是 28 条/16 元素（1.75）；循环条件用预计算上界 `lim = n-12p`（省掉每轮 `lea J3+3p`）。需要 5 个空闲 GPR scratch（3 个负基址 + JT + lim），不够时**原 4-lane 循环原样发射**（字节不变）；展开段退出后仍由原 4-lane 循环吃 4~15 个元素余数。判据只有 IR 结构（stride 形状 + imm32 写值 + scratch 数），无基准名/形状特判。**实测（callgrind Ir，本机 -O2，隔离本开关）**：sieve 3,235,744 → **2,849,424（−11.94%，−386,320）**；本开关 + RED_UNROLL 同时开 **2,349,477（−27.39%）**。其它 11 基准 asm 逐字节不变；`=0` 时与 R12 逐字节相同。回归钉子：`tests/run/vect_stride_scatter.py`（新增 n%16 大 n 边界、多 p 用例）。 |
| `PYADAMAS_VECT_SQRTPD` | **开** | `src/backend/vect_planner_body.cpp`（`vect_sqrtpd_on()`，匿名命名空间 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R17，待 lead 闸门）** | 2-lane 向量体里的 `math.sqrt`：旧序列是「`sqrtsd` 低 lane + `sqrtsd` 高 lane + `movlhps` 拼回」三条，改为一条 `sqrtpd`（SSE2 既有指令，两 lane 各取 IEEE 正确舍入平方根，与 `sqrtsd` 逐位一致）。负数/NaN 的 ValueError 语义不受影响：前面的 `comisd` 守卫仍在，失败跳标量尾。**实测（callgrind Ir，本机 -O2）**：nbody 61,911,765 → **61,311,765（−0.97%，−600,000）**；其余 11 基准 asm 逐字节不变（12 例里只有 nbody 命中 2-lane 浮点 sqrt 循环）。`=0` 时 asm 与改动前逐字节相同。 |
| `PYADAMAS_VECT_SQRTNONNEG` | **开** | `src/backend/vect_planner_body.cpp`（`vect_sqrt_nonneg_on()`，匿名命名空间 static 读一次）、证明在 `src/backend/vect_planner.cpp`（`Loop::compute_nonneg()`，`vect_planner_loop.cpp` 发射前调用）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R19，待 lead 闸门）** | 2-lane 向量体里 `math.sqrt` 的负数/NaN 守卫（`xorpd + comisd + jb + movapd + movhlps + comisd + jb` 7 条）在输入已静态证明「不 < 0」时整段省掉。证明只用两条 IEEE 恒等式（单趟前向、`resolve_src` 归一）：①`x*x`（同值相乘）的符号位恒 0（±0→+0、负数→正、±inf→+inf、NaN→NaN）；②`a+b` 且两侧都不 < 0 → 和也不 < 0（NaN 参与→NaN）。判据只有「本指令是 2-lane 向量体里的 sqrt + 体块内非负证明」，无基准名/循环形状特判。语义：标量路径对非负输入不会抛 ValueError，`sqrtpd` 与 `sqrtsd` 对非负/NaN 输入逐位一致。**实测（callgrind Ir，本机 -O2）**：nbody 48,013,001 → **45,912,995（−4.375%，−2,100,006）**，命中 advance 的 3 个热 j 循环体 + hi-only 尾与 energy（共 20 处守卫）；其余 11 基准产物**逐字节相同**（12 例里只有 nbody 命中）。`=0` 时 nbody asm 与 lead 基线 `100e3f77` 逐字节相同。证据：suite 788/0、difftest 718/0、bench-12x4 48/48 逐字节（R19 子代理私有构建 `build/p27`）。 |
| `PYADAMAS_VECT_TAIL_SCALAR` | **开** | `src/backend/vect_planner_body.cpp`（`vect_tail_scalar_on()`，匿名命名空间 static 读一次）+ `src/backend/vect_planner_loop.cpp`（`tf_odd` 分派）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R20，待 lead 闸门）** | 2-lane 向量循环的奇余 1 个元素不再用 hi-only 2-lane 体（lane0 是上一次已处理的元素、白算一遍再 `movhlps` 抽高 lane 写回），改为**单 lane 标量体**：入口守卫已证 kind/len/仿射界内，按原始 IR 顺序发 `movsd` 装载 / 标量算术 / `movsd` 写回。判据只有体块角色/类型：`Load`(float)、`Bin`(float Add/Sub/Mul/Div，或已证非负的 `CallRt MathSqrt`)、`MapStore`(float)、`AccStore`(float)、`Skip`；出现归约/int 值/Cmp/Convert/不变量步长一律回退 hi-only 尾（产物与改动前逐字节相同）。**实测（callgrind Ir，本机 -O2）**：nbody 45,912,565 → **42,162,570（−8.168%，−3,749,995）**：两个 j 循环奇尾 89→60 Ir（−29×2/step）+ position-update 奇尾 37→20 Ir（−17/step）；其余 11 基准 asm 与可执行文件**逐字节不变**（12 例里只有 nbody 命中）。`=0` 时 nbody asm 与 lead 基线逐字节相同。证据：difftest **720/0**、suite **791/0**（新增钉子 `tests/run/vect_tail_scalar.py`）、定向对拍新 -O2 == 新 -O0 == 基线 -O2 浮点逐位一致、墙钟绑核交替 min-of-30 8.71→8.50 ms（−2.3%，负载高噪声大，以 Ir 为准）。详见 [arch/r20-vect-tail-scalar.md](arch/r20-vect-tail-scalar.md) |
| `PYADAMAS_APPEND_FILL_HEAP` | **开** | `src/lower/stmt.cpp`（`append_fill_heap_enabled()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R12，待 lead 闸门）** | R11 append 填充的堆元素泛化：判据从「静态元素非堆或全 float」放宽到「静态元素确定是堆 **且** 填充值不分配对象（Constant/Name）」。list[str]/对象列表/bytes 列表的 `while i < N: xs.append(常量或名字); i = i + 1` 也换成一次 `pa_list_fill` —— 运行时一次扩容 + 引用一次加 n（批量 `h->rc += n`，统计/已死/近永生阈值退逐次）+ AVX2 批量写 + **len 最后发布**（GC 只能看到旧 len，「长度已加、元素未写」不可见；发布前插入屏障标灰一次）。**判据**：Optional/None 元素拒绝（逐元素 append 的 prep 会把容器降级 kind2，批量不复制）、unknown 值拒绝（同 prep 缺口）、每轮新建对象的表达式拒绝（`a+b` 拼接会把 n 个元素变成同一对象，`is` 语义不同）。`=0` 时判据退回 R11、生成码与 R11 逐字节一致。**本轮子代理私有构建实测，收益/闸门由 lead 复跑** |
| `PYADAMAS_IDX_FAST` | **开** | `src/backend/fuse.cpp`（`idx_fast_on()`，函数内 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R9，待 lead 实测）** | BCE 后的 `IndexLoadUnchecked`/`IndexStoreUnchecked(kind0)` 是**无调用**直线序列，旧实现仍把 base/index 搬进 ABI 实参寄存器：①按操作数当前位置直接寻址（index 已在寄存器就不搬）；②value 是立即数/寄存器时直接写内存；③元素只被紧邻 `Cmp` 读时整条装载不发、别名到元素内存操作数（Cmp 直接读内存）。nqueens 热循环静态预测 −8~12% Ir（三个 unchecked get + 六个 kind0 set）。`=0` 产物逐字节回到旧行为。**本轮未构建/未实测**（子代理不构建，lead 统一跑闸门）；先验 `=0` asm 相同性、再 callgrind Ir、再 12 基准墙钟 + difftest。 |
| `PYADAMAS_IDX_MEMCMP` | **关** | `src/backend/fuse.cpp`（`idx_memcmp_on()`，函数内 static 读一次）+ `src/backend/block.cpp`（融合分支次序）；缓存键 `src/driver/build_cache.cpp` 已登记 | **保持 opt-in（R25 负结论）** | R9 引入的「unchecked 元素只被紧邻 Cmp 读 → 整条装载不发、Cmp 直接读元素内存」在 `block.cpp` 的融合分支链里排在 FWD_TEMP(1) **之后**，而后者判据是它的超集（同样接受 `IndexLoadUnchecked`）⇒ 该分支自 R9 起不可达（nqueens 热循环三个 `index.get.unchecked` 仍发 `mov`+`cmp`）。R25 把次序对调并加开关：`=1` 时 nqueens 三个检查点各少一条 `mov`，**Ir 184,209,699 → 169,524,948（−7.97%）**，分支/误预测与基线差 −2/−7（噪声级；Bc 31,625,100 / Bcm 5,838,577），输出仍 14200，12 基准里只有 nqueens 产物变化。**墙钟负结论**（绑核 ABBA 40 轮 min，两个独立安静窗口一致）：基线 75.82/75.96 ms、`=1` **85.42/85.75 ms（+12.7%）**；用成功路径 9B 填充把热循环尾块（add/cmp/jl）恢复到与原产物**完全相同**的地址后仍 77.92 ms（+2.8%），把尾块对齐到 64B（`add` 落 0x5b40）后 78.24 ms（+3.2%）——收益被「尾块前移 9B 使回边 `jl` 落到 32B 边界」的码址效应 + 内存比较本身代价吃光。符合 R18（守卫链融合 Ir −8.7%/墙钟 +14%）同一模式：**nqueens 热循环的任何指令数削减都必须同时控制尾块/回边地址**。默认关时 12 基准 asm 与基线逐字节相同（已核）。 |
| `PYADAMAS_ALIGN_COND` | **开** | `src/backend/block.cpp`（`align_cond_on()`，匿名命名空间 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R10，待 lead 闸门）** | 循环头 32B 对齐（`emit_function` 的 `.p2align 5`）只给「以条件分支结尾」的候选块：旧判据「回边目标即循环头」会把循环体内被后向跳转命中的 continue/收敛块也标成循环头，而它们常是上一块条件分支的 fall-through 落点 —— 对齐填充因此落在执行路径上、每轮白跑。nqueens 的 ilv.for.incr 实测每轮 **3 条 nop**，7,188,128 轮 × 3 = **21.6M 指令（全程序 7.9% Ir）**。判据纯 IR 结构（块终止指令 + 前驱 fall-through 关系），不看程序名。callgrind 实测（asm 级 A/B：同一份 asm 输出、去/不去填充、同 as+cc 链接、其余布局不变）：nqueens Ir 273,695,653 → **252,131,274（−7.88%）**，墙钟 97.8→95.3 ms（**+2.6%**，31 轮交替绑核，min 同向 +2.4%）；其余 11 例：fannkuch −0.18%，另 10 例 **±0.00% Ir**（其中 fasta/matmul/nbody/sieve/spectral_norm/wordfreq 六例只是删掉从不执行的填充：asm 有变、动态指令数不变；binary_trees/collatz/fib/mandelbrot 四例 asm 逐字节不变），12 例输出全对。**反例已隔离**：把以 Branch 结尾的热循环头（bb23）对齐也去掉时 nqueens 墙钟 **−11%**（uop cache 命中变差，Ir 少了也没用），所以必须保留条件分支结尾块。`=0` 产物逐字节回到旧行为。 |
| `PYADAMAS_INT_TESTFUSE` | **开** | `src/backend/fuse.cpp`（`int_testfuse_on()`，匿名命名空间 static 读一次）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R8，待 lead 实测）** | `x & M` / `x % 2^k` 的结果只被紧邻的 `cmp.eq/ne ..., 0` + branch 用于零值判定时，整组三条并成一条 `testq $M, x`（`and` 的 ZF 与 `cmpq $0` 等价；幂模零值性 == `x & (2^k-1)`）。collatz `if n % 2 == 0` 每轮省 2 条（静态命中 collatz 2 / fannkuch 1 / 其余 0）。预测 collatz Ir −10.05M（−15.49%）；`=0` 产物逐字节回退。**本轮未构建/未实测**；先验 `=0` asm 相同性、再 callgrind Ir、再 12 基准墙钟。`docs/arch/43-r8-testfuse.md` |
| `PYADAMAS_INT_INPLACE_DIV` | **开** | `src/backend/ops.cpp`（`int_inplace_div_on()`，匿名命名空间 static 读一次）；缓存键同上 | **默认开（R8，待 lead 实测）** | 2 的幂除数/取模在「目标位置 == 左操作数寄存器」时就地算：`n = n // 2` 由 `mov+sar+mov` 三条变 `sarq $1, n` 一条，`n = n % 2^k` 变 `andq $(2^k-1), n`（与 `gen_div_const` 幂快路径逐条对应，只省 %rax 中转）。静态命中 collatz 2 / 其余 0。预测 collatz Ir −6.72M（−10.35%）；非幂/负除数/非常量除数逐字回退，`=0` 产物逐字节回退。`docs/arch/43-r8-testfuse.md` |
| `PYADAMAS_VECT` | **开** | `src/main.cpp`；`PYADAMAS_VECT=0` 显式关；manifest 行 `vect` | **默认开（现状）** | 5/12 基准命中：matmul −86.5%、spectral_norm −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%（masked）；其余 7 个 0 标记，已判负归档（`docs/vectorization-coverage.md` §10） |
| `PYADAMAS_VECT_FASTFLOAT` | **关**（opt-in；manifest 行 `vectff`，参与缓存失效） | `src/main.cpp`（`prog.vect_fastfloat`）→ 后端 `src/backend/impl.h` 消费 | **保持 opt-in** | 浮点归约用 packed 累加（`addpd`），**不保序**：与标量逐位结果可能差最后几位。热循环 `fsum` 28ms → 23ms（−18% vs 保序 2-lane；−45% vs 标量）；内存受限场景只快 ~3%——那一段是建表主导，不能当带宽证据。**需要与 `-O0` 逐位一致时不要开**（difftest 会红）；默认路径生成代码逐字节不变 |
| `PYADAMAS_TYPE_TAGS` | **按需自动开**（不设环境变量时，源码出现 `isinstance` 就开；`=1` 强制开、`=0` 强制关） | `src/main.cpp`（`prog.type_tags`；manifest 行 `typetags`）+ `driver/program_opts.cpp` 的 `program_wants_type_tags()`；`LANG_GAPS=1` 会强制打开 | **默认开（按需）** | 0.528 起默认开。这是**语义**开关不是性能开关：unknown 值追加 NONE/BOOL/精确堆子类，解锁 `isinstance`/`repr`/`pprint`（`docs/numeric-types-design.md` §2）。关着时 `isinstance(x, int/bool/bytes)` 对动态值是**静默错值**（只有 str/list/dict/float 有探针）；全量强制开又给每个 unknown 值多一个 tag 字（`src/main.cpp` 注释记 12 基准 matmul +660%、spectral_norm +148%），所以折中成「按需开 + 显式逃生口」 |
| `PYADAMAS_NANBOX` / `PYADAMAS_NANBOX_INT_TAG` / `PYADAMAS_NANBOX_IMM` / `PYADAMAS_NANBOX_TAGS` / `PYADAMAS_NANBOX_CHECK` | 全 **关**（默认表示 = legacy） | `src/main.cpp`、`src/lower/lower.cpp`（`nanbox_mode_enabled`/`nanbox_int_tag_enabled`/`nanbox_imm_enabled`）、`runtime/rt_any.c`（`pa_gc_init` 路段读一次）；缓存键含 `nb`/`nbi`（`driver/build_cache.cpp`） | **保持 opt-in（实验收口）** | 0.914–0.949：M4 NaN-boxing 基础设施 + int-tag 实验表示。**全量对齐**：默认 640/7、nanbox 默认 640/7（产物与默认逐字节相同）、int-tag 640/7。**性能（int-tag vs legacy，taskset min-of-11）**：u3_unknown_arith +44.5%、u5_dict_multiuse +77.1%、queue_sim +37.4%、u1_hetero_list −11.1%，其余 ±3% 内 —— 净负。**结论：不默认化**；float-raw 前置（容器重解释的元素编码语义）未解决。详见 `docs/nan-boxing-design.md` §8 |
| `PYADAMAS_GC_INCR_MARK` | **关** | 运行时 `runtime/rt_core.c`（`pa_gc_init` 读一次缓存） | **保持 opt-in** | GC 阶段1（0.330 原型，0.700 验收）：major 走分片标记 + Yuasa 删除屏障 + 门控插入屏障；「标记期不释放对象」不变量已验证。**门控默认关**；开启后吞吐代价 **−32%~−52%**（0.700 实测，`docs/concurrent-cycle-gc-design.md` §8.2），0.702 缓冲式写屏障把 cycles 的增量开销从 +52% 降到 +24%；后台标记线程（阶段 2）在增量之上再 +24%（gcbench 0.170s → 0.210s，§9.2）。**触发**：当前不建议启用，重启顺序见 §9.5 |
| `PYADAMAS_GC_BARRIER` | **关**（编译期门控） | `src/lower/impl_rc.h`（编译期读一次；运行期还要 `gc_incr_state==1` 才生效） | **保持 opt-in** | 增量标记的插入写屏障**代码生成**门控（lowering 只在 `store_field` 这类字段写入处发 `pa_gc_write_barrier`）；默认关时生成 asm 逐字节不变。**必须与 `GC_INCR_MARK` 配对**：只开运行期增量标记、不带这个编译期开关时，字段写入的屏障不发射 → 新值漏标 → **静默 UAF**。容器写入的屏障是 runtime 侧另一套（`pa_gc_insert_barrier`），0.699 补齐了 `pa_list_insert` / `pa_deque_append*` 的缺口（此前 `BARRIER=1` 编译 + `INCR_MARK=1` 运行是静默错误）。`PYADAMAS_GC_BARRIER=1 PYADAMAS_GC_INCR_MARK=1` 全量套件 602/0（0.702 记录） |
| `PYADAMAS_GC_THREAD` | **关** | 运行时 `runtime/rt_core.c`（`pa_gc_init`；`=1` 且同时 `GC_INCR_MARK=1` 才生效） | **保持 opt-in（当前不建议启用）** | 阶段2 后台标记线程（0.705–0.711）：14/14 → 20/20 稳定，但**比同步标记慢约 24%**（gcbench 墙钟 0.170s → 0.210s；churn 67→60、cycles 68→57 变快，after-drop 25→74ms 吃掉收益）。归因已收敛：保守扫描 + 跨核 cache miss，**不是**原子操作/false sharing（`docs/concurrent-cycle-gc-design.md` §9；「标记位外移」「头部快路径」均已判负）。重启顺序见 §9.5 |
| `PYADAMAS_GC_STRATEGY` | **`rc+gen`**（行为同未设：分代 + RC，同步标记；`rc` 纯 RC 不做环收集、`off` 关 GC） | 运行时 `runtime/rt_core.c`（`pa_gc_init` 读一次；只设置既有开关，不改默认路径） | **保留（可调组合）** | 0.876：把既有 GC 开关收敛成一个可组合策略串：`rc`（纯 RC，等价 `GC_DISABLE`）、`rc+gen`（默认）、`rc+gen+incr`（+增量标记）、`rc+gen+incr+thread`（+后台标记线程）、`off`。未知值按 `rc+gen` 处理。与旧开关的优先级：显式 `GC_INCR_MARK`/`GC_THREAD`/`GC_DISABLE` 仍覆盖策略。**验证**：`tests/gc_strategy.sh`（ctest `pyadamas_gc_strategy`）逐策略跑环+分配负载，输出一致；`PYADAMAS_GC_STATS` 首行带 `strategy=` 便于归因 |
| `PYADAMAS_GC_THRESHOLD_MB` | **未设**（young=2MiB、major=8MiB） | 运行时 `runtime/rt_core.c`（`pa_gc_init`） | **保留（诊断/调参）** | 0.876：按 MB 覆盖 young 阈值（major 恒为 4x）。用于按工作集大小调「分代回收频率」；`tests/gc_strategy.sh` 覆盖 `=1` 时结果仍正确 |
| `PYADAMAS_HEAP_PER_M` | **M>1 时开**（单线程程序保持单实例） | 运行时 `runtime/rt_core.c`（`pa_heap()`，首次分配时读一次） | **M>1 强制开**（M=1 默认单实例） | 0.881：每 M 一份 GC 记账（young/old/阈值/增量状态），按 TLS `pa_cur_m` 索引 `g_heaps[16]`；默认 0 = 单实例（行为同 0.880）。**验证**：隔离语料 `mn_isolate_stress` M=1/3/8 输出逐字节一致；`mn_stress` M=1/8 一致。**注意**：RC 堆链/字符串池/RC 索引页表仍是全局共享，本开关只验证「GC 记账状态可分离」；（0.882：RC 堆链/GC work buf 已一起下沉；页表/leaf 表按 M 分离实测**错值**——跨 M 引用经共享模块全局时查不到对象；0.884 已落地跨 M 释放路由；0.885 起 M>1 默认开、单线程关，=0/=1 可强制）。**0.888 起页表也按 M**（共享对象表让 channel/句柄跨 M 可见）；池仍共享。**R18：GIL 已彻底删除**，M>1 强制 per-M 堆（`PYADAMAS_HEAP_PER_M=0` 与 `PYADAMAS_VT_M>1` 组合直接报错退出），M=1 默认单实例不变 |
| ~~`PYADAMAS_VT_NO_GIL`~~ | **已删除（R18）** | 运行时 `runtime/rt_vthread.c`：不再读取 | **删代码（已完成）** | M>1 一律无 GIL 并发（per-M 堆强制），M=1 保持单线程零锁；该环境变量与 `PYADAMAS_VT_SPIN_GIL` 已从运行时删除，registry 记 `stale` 留档。0.889–0.903 的历史证据见 `docs/mn-concurrency-design.md` 与 `docs/net-lib-design.md` R17 附录 |
| ~~`PYADAMAS_SIMD`~~ | **已删除（0.480）** | `src/main.cpp`：残留报错（rc=2） | **删代码（已完成）** | 特化模板对当前 IR 全部失配（12 基准 asm 零 `SIMD` 标记、指令数与关掉向量化逐位相同）→ 1304 → 149 行，默认产物逐字节不变。`docs/simd-vectorization-design.md` 顶部 |

| `PYADAMAS_COPY_RANGE_WHILE` | **开** | `src/lower/stmt.cpp`（`copy_range_while_enabled()`，函数内 static 读一次）+ `lower_while` 入口；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R32，待 lead 闸门）** | while 形态切片拷贝惯用法：`while i < N: dst.append(src[i]); i += 1`（循环体恰好两条语句、N 是不含 i 的纯表达式、两侧静态元素类型相同、i 是普通局部）识别后整段换成一次 `pa_list_copy_range` —— 与既有 for 形态（`for k in range(lo,hi): dst.append(src[k])`）共用同一运行时入口：快路径一次扩容 + memcpy + 批量 retain，慢路径逐元素 `pa_list_get + prep + append`（越界/异常时机与原循环逐位一致）。护栏：元素类型相同（int→float 这类元素级转换必须拒绝）、unknown/Optional/None 拒绝、不在 try/with 内、i 不是 global/cell/env/推导式槽。**R32 实测（callgrind Ir，-O2，fannkuch）**：26,826,743 → **24,730,040（−7.82%）**（temp 拷贝循环每轮 ~171 Ir → 一次调用 ~64，20,160 轮）；18 个基准/realistic 只 fannkuch 的 asm 变化，其余 17 例逐字节相同；`=0` 时 fannkuch asm 与基线逐字节一致。 |
| `PYADAMAS_DUAL_IV_BCE` | **开** | `src/opt/intloop_bce.cpp`（`dual_iv_bce_on()`，函数内 static 读一次；由 pass #24 `loop_bound_bce` 的调用点在同一处调起，不新增 pass 序号）+ `src/opt/opt.cpp`；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R33，待 lead 闸门）** | 双 IV 对消循环的检查型下标**版本化**：`while i < m: a[i]=a[m]...; i+=1; m-=1`（i 初值 0、m 从入口值 m0 每轮 -1，进体块时 i<m）⇒ 入口守卫 `m0 < len(base)`（+ 存储基址 elem_kind==0）通过后走 unchecked 克隆循环；失败走原检查循环（负下标/越界/异常时机/部分状态不变）。克隆里只翻候选访问的 op，元素类型必须静态已知非堆、写值 hk0/hk4，否则整段放弃；vreg 逃逸/非白名单调用/多回边/多入口都在 pass 内 fail-closed。**克隆体内标量临时槽转发**（单块内 store 后只读 load，循环块外无该槽读写才做）+ 守卫「每检查块内取值+Cmp+Branch」（cmp/jcc 融合、bool 不物化）。寄存器压力门控：循环内整型槽 + 新增 data 缓存槽 + 1 余量 > callee-saved 池则放弃（R32「多占一个 callee-saved 反而 Ir +1.2%」的教训；list 对象指针不提升，data 指针由既有 LIST_PTR 接管）。**R33 实测（callgrind Ir，-O2，fannkuch N=8）**：全程序 24,621,485 → **18,442,536（−25.1%）**、fannkuch_1 19,002,579 → **12,823,510（−32.5%）**、swap 循环体每轮 ~39 → **~10 条**；墙钟 pin-min A/B（两编译器产物交替）：v3 安静窗口 15 轮 6.220 → **5.503 ms（−11.5%）**；v5 同窗口 25 轮 wall 6.164 → **5.723 ms（−7.2%）/ CPU min −7.4%**。同窗口 pa/Go：v3 安静窗口 **1.009**（15 轮口径 1.00；R32 基线口径 1.05），v5 同窗口 wall 1.0015 / CPU 1.008（高负载窗口另测 wall 0.87 / CPU 0.85；最终 pin 由 lead 安静窗口复测，按 Ir 再降 6.5% 推算 0.97–1.00）。18 个基准/realistic 只有 fannkuch 生成码变化，其余 17 例逐字节相同；`=0` 全部逐字节回退。语义钉子 `tests/run/dual_iv_bce.py`；闸门 suite 807/0、difftest 737/0。`docs/arch/79-r33-dual-iv-bce.md`。**R53 修正**：守卫链目标块号 off-by-one（n_checks>1 时 kind 守卫不可达、从未执行）已修，并新增槽级 kind0 静态证明 \(`il_kind0_slots`，R33/R53 共用\) 以免可证场景付运行期代价；见 `docs/arch/113-r53-fannkuch.md` §2.2 |
| `PYADAMAS_LEN_CMP` | **开** | `src/backend/fuse.cpp`（`len_cmp_on()`，函数内 static 读一次）+ `src/backend/block.cpp`（融合分支次序）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R26，待 lead 闸门）** | `len(x)` 的结果只被紧邻 `Cmp` 读（典型：`for s in shapes:` 每轮重算的循环上界）时，整条 `Len` 不发：vreg 别名到长度自己的内存操作数 `(%base)`，`Cmp` 直接 `cmpq (%base), reg`（原来「基址装机 → 读 +0 → 落 vreg 槽」3 条 + cmp → 1 条 cmp）。判据纯 IR 结构：`Len`、结果 `use_count==1` 且不跨块、确定 int/bool、基址静态类型非 unknown（unknown 走 `pa_any_len` 原路径）、基址当前是寄存器、消费者是紧邻 Cmp。**R26 实测（callgrind Ir，本机）**：obj_dispatch 1,515,347,996 → **1,129,428,001（−25.47%）**（三项合计；内层循环头 3 条归零），12 基准里 11 例 asm 逐字节相同。`=0` 产物逐字节回到旧行为（已核对 wordfreq/obj_dispatch/dict_wordfreq/sort_struct）。 |
| `PYADAMAS_STG_FWD` | **开** | `src/backend/fuse.cpp`（`stg_fwd_on()`、`can_fuse_def_store_global_use`）+ `src/backend/block.cpp`（融合链）+ `src/backend/ops.cpp`（`StoreGlobal` 源已是 %rax 时不再自搬）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R26，待 lead 闸门）** | 形态「`v = <取值>; store.global g, v; <至多两条零发射取值>; vcall v`」（热循环里 `for s in shapes: total += s.area()`，接收者就是刚存进模块级全局的那个值）：生产者把值留在 `%rax`、不落 vreg 栈槽，紧随的 `store.global` 直接从 `%rax` 写全局，窗口末尾 vcall 的接收者装载也从 `%rax` 取（原来 spill + 两次 reload 共 3 条栈往返 → 0）。放行条件：`use_count==2` 且第二读者是 VCall 接收者、单定义、窗口内指令保证零发射、vreg 栈槽**不被 GC 保守扫描**（类型化堆指针/整数/浮点本就不扫，见 `build_frame_scan_info`）、窗口内无分配点且值在窗口结束前已发布进全局根。`=0` 逐字节回退。 |
| `PYADAMAS_VCALL_ADD_INPLACE` | **开** | `src/backend/vcall_inline.cpp`（`inplace_add_ok()`，`try_fuse_guarded_vcall_add` 内）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R26，待 lead 闸门）** | 守卫虚调用累加融合 `total += s.area()`：目标变量槽已提升到寄存器时，add 可交换 ⇒ 直接 `addq %rax, 槽寄存器` 原地加（省掉一条 `mov %rax, 槽`/轮）。`=0` 逐字节回退。 |

| `PYADAMAS_IDX_BIN_MEM` | **开** | `src/backend/gen_block.cpp`（`idx_bin_mem_on()`，文件内 static 读一次）+ `src/backend/call.cpp` 的 unchecked 下标发射路径（复用 `kIdxMemCmpPending` 早退）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R31，待 lead 闸门）** | 相邻两条 unchecked 下标（同一基址、常量下标，典型是元组字段对 `item[0] + item[1]`）的结果都只被紧随的整数 Bin 读 → 两条元素装载都不发：第一条只发「基址 → data 指针」取址，两条都别名到各自元素的内存操作数，Bin 直接 `movq m0,%rax; opq m1,%rax`（原 6 条「两条装载 + 结果落 vreg 槽 + 搬回 + 加」→ 2 条），并去掉 store→load 转发依赖链。判据只看 IR 结构（相邻 + 同基址 + 常量下标 + 各自单次使用 + Bin 是整数非定宽 + 交换律换序规则），无程序/名字/常量特判。**实测（callgrind Ir，queue_sim -O2）**：356,609,218 → **336,797,062（−5.56%）**；叠加同轮 runtime self_suffix 前缀释放收缩后 **328,286,784（−7.94%）**，self_suffix 91.16M→82.68M。**墙钟（taskset 绑核、base/new/Go 同窗交替 31 轮 min）**：42.50 → **35.24** ms，Go 30.75 ms，**pa/Go 1.382 → 1.146**。12 基准 + realistic 其余 17 例 asm 逐字节不变；difftest 735/0、suite 805/0、全量 ASan 805/0。`=0` 产物逐字节回退（实测 queue_sim asm == 基线）。 |
| `PYADAMAS_LOAD_BIN_MEM` | **开** | `src/backend/gen_block.cpp`（`load_bin_mem_on()` + `gen_block` 内局部 lambda 判据）+ `src/backend/call.cpp` 的 raw 装载发射；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R33，待 lead 闸门）** | 单次使用的 unchecked 下标装载直接作为紧随整数 Bin 的内存操作数（`orq (base,idx,8),%rax`），元素装载整条不发。判据纯 IR 结构（单次使用 + 不跨块 + 相邻窗口只允许「发射 0 条」指令/同组装载 + raw 基址在寄存器且索引为寄存器/立即数）。配套 `AFFINE_PTR` + `AND_FUSE` 把 nqueens 内层从 21 条/轮降到 10 条/轮；18 例基准只有 nqueens/sort_struct 的 asm 变化；`=0` 逐字节回退。`docs/arch/79-r33-affine-ptr.md` |
| `PYADAMAS_AFFINE_PTR` | **开** | `src/opt/affine_ptr.cpp`（挂在 `list_data_ptr` 同一 opt_stats 注册点内）+ `src/backend/call.cpp`/`index.cpp` 的 raw 常量位移；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R33，待 lead 闸门）** | 循环内 `data[iv ± C]` 的 list data 缓存槽升级为「派生指针」：coef=+1 前置算一次 `P=data+C*8`、访问 `P[iv]`；coef=-1 前置按入口 iv 求值、iv 写块里每轮 `P-=K*8`、访问 `P[0]`。fail-closed（循环内该槽无重载、全部 raw 访问同式、iv 循环内唯一写且写块支配唯一回边）。nqueens 内层每轮省 5~7 条下标算术；18 例基准只有 nqueens 的 asm 变化；`=0` 逐字节回退（含后端常量位移）。`docs/arch/79-r33-affine-ptr.md` |
| `PYADAMAS_AND_FUSE` | **开**（R32 为 opt-in） | `src/opt/and_chain.cpp`、`src/opt/opt.cpp` #30；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R33）** | R32 的 opt-in 实现有语义 bug：合并后新分支的真边仍指向已清空的测试块，真分支体不可达被 `prune_blocks` 删掉（`if a==0 and b==0: return 7` 输出 3）。本轮修 `term.target=c.body`，并让 OR 与装载交错以命中 `LOAD_BIN_MEM`。nqueens 墙钟 min 73.2→39.6 ms、pin 1.138→0.612、Bcm 5.84M→1.84M（−68.5%）；Ir +12.2%（91.7% 失败迭代上急切装载的代价，见 `docs/arch/79` §4）。`=0` 逐字节回退。 |
同一注册表里还有（不在本次清单，登记备查）：`PYADAMAS_INLINE_OPT`（**R52 起 -O2 默认开**，内联/devirt 深化；`=0` 关）、`PYADAMAS_SELF_UNROLL_LAYERS`（**R53 起默认 2 = 双层展开；`=1` 逐字节回单层**，见文末 R53 节）、`PYADAMAS_INLINE_LIST`（默认关，R2 实验：`call.rt pa_list_get/pa_list_set` 的内联下标快路径 + `list[float]` 写入 kind 守卫合并；门控关逐字节不变；2026-12 原型，证据见 P8 报告）、`PYADAMAS_LANG_GAPS`（默认关，0.555 起项目代码出现 `dataclass` 时按需自动开；`=1`/`=0` 强制——P4 语言缺口）、`PYADAMAS_EXC_DIRECT`（默认关，0.682/0.684 方案 A：同帧 `raise` 直接跳 landing pad，excbench 224–228ms → 36–38ms、值 raise 235 → 51ms；默认路径 asm 逐字节不变）、`PYADAMAS_AVX2`（默认开，通用向量化的 4-lane 路径）、`PYADAMAS_SPLIT_MAXREG`（已随 RA_SPLIT 删除、设了即报错）。

落地/结账版本（0.800 起的证据在 `CHANGELOG.md`；更早的 0.450–0.799 条目见 `docs/archive/changelog-0.450-0.799.md`）：`RA_OPT` 0.475（0.481 结账）、`BORROW_OPT` 0.474（0.481）、`LOOP_OPT` 0.481、`VECT` 0.384 起默认开（0.479 定论 5/12）、`VECT_FASTFLOAT` 0.522、`TYPE_TAGS` 0.528（0.658 修正文档口径）、`GC_INCR_MARK` 0.330（0.700 验收、0.702 降开销）、`GC_BARRIER` 0.330/0.699、`GC_THREAD` 0.705–0.711、`SIMD` 0.480 删、`RA_SPLIT` 0.496 删、`RA_GRAPH` 0.3xx 删（归档见 `docs/archive/changelog-0.200-0.449.md`）。

## 2. 复现

```bash
# 开关 A/B（同一编译器、两侧独立 modcache + --rebuild、打乱顺序 + 奇偶轮交换、BURST 连跑、15 轮中位/p25、绑核）
bash tools/flagbench.sh <ENV_NAME> realistic 15     # realistic / classic / all / 显式文件列表
BURST=20 bash tools/flagbench.sh PYADAMAS_BORROW_OPT bench/daily/*.py 15

# 12 基准指令数（默认管线）
bash tools/checkall.sh --perf --jobs 8

# 向量化覆盖率（VECT=0 vs 默认）
for c in matmul nbody sieve spectral_norm mandelbrot; do
  PYADAMAS_VECT=0 build/lead/pyadamas build -O2 --rebuild -o /tmp/v0 bench/compare/$c.py
  build/lead/pyadamas build -O2 --rebuild -o /tmp/v1 bench/compare/$c.py
  perf stat -e instructions:u /tmp/v0 2>&1 | grep instructions
  perf stat -e instructions:u /tmp/v1 2>&1 | grep instructions
done
```

> `tools/flagbench.sh` 是 0.481 新加的一次性 A/B 工具（从 0.474/0.475 的临时脚本收编）：
> 只切一个环境变量、两侧独立 `PYADAMAS_CACHE_DIR` + `--rebuild`、每轮打乱顺序 + 奇偶轮交换 A/B 先后、
> BURST 连跑取平均、报中位数与 p25；`PYADAMAS_BIN` 默认 `build/lead/pyadamas`（可用它换构建目录）。它不碰 `build/release`（0.271 oracle）。

## P1-A 虚调用去虚拟化（0.530 候选，**未合并**）

分支 `.wt/p1`（`44a5bea`），实测结论：**收益为零，且有健全性问题，已弃用**。

- 现状核实：`src/opt/devirt.cpp` 处理的是「经函数变量的间接调用」，不是 vtable 的 VCall；
  真正的 VCall 只在接收者静态类是**终态类**（`sealed_classes_`）时才降成直调。
- 做法：新增 `devirt_vcall.cpp`，按**槽号**扫所有类的 vtable，条目唯一就改直调。
- 实测：-O0 下确实变直调；1e7 次单态调用微基准 **0.07s → 0.07s**（-O1/-O2 本来就被内联）；
  12 基准 IR 里 **0 个 VCall**，perf 全 0 变化。
- **健全性问题（弃用原因）**：槽号是**每个类自己的布局**，不是全局方法 id。按槽号跨类匹配，
  会在「两个不相干类在同一槽号放不同方法」时改错目标——合并后 `370_textwrap`、
  `390_configparser_core` 立刻出现 OUTPUT DIFF（`'MiXeD'` 被 lower 成 `'mixed'`、
  textwrap 结果变成 `'[one two]\n[three]'`），`git reset` 回 0.529 后恢复。

若还要做，正确判据必须是「接收者静态类型已知 + 该类 vtable 该槽的目标 == 全类唯一实现 +
本模块无子类/无 import」，而不是只看槽号。

## P2-B union 形参单态化（延后，已测差距）

- 现状：union 形参每次调用有 `pa_is_named_class`（现已改 cid）+ `AnyFromF64` 装箱 +
  `any_to_f64` 解盒 + `rc_inc/dec_unknown`；
- 实测（-O2，1e6 次）：union 形参 **50 ns/次**（0.05 s）vs 形参是具体 float **~1 ns/次**（0.00 s）；
  CPython 3.14 同机 0.28 s；
- `int | float` 这类纯标量联合在类型层就归并成 `float`，IR 里形参直接是 `float`，**没有**这个问题；
- 真做单态化需要「克隆函数体 + 用替换后的形参类型**重跑一遍类型检查**」（降级取类型只认
  `tc_.expr_types_`），跨轮工作量；先做了 0.531 的 cid（1.46×），剩余收益待评估。

## 附：0.835 `--full` 性能基线差异（待查）

`bash tools/checkall.sh --full --jobs 8`（2026-11-29，0.835 树）功能闸门全绿，perf-baseline FAIL：

| 基准 | 基线 instr | 当前 instr | 变化 | 状态 |
|---|---|---|---|---|
| binary_trees | 4784775 | 6669503 | +39.4% | FAIL |
| fasta | 5264740 | 7153513 | +35.9% | FAIL |
| sieve | 15630651 | 18549836 | +18.7% | FAIL |
| fannkuch | 31608891 | 33837167 | +7.1% | FAIL |
| fib | 130639065 | 104362007 | −20.1% | OK |
| matmul | 10011531 | 8662733 | −13.5% | OK |

基线口径：2026-11-24（HEAD 44ca045）、绑核 + MALLOC_ARENA_MAX=1、20 轮取最小 `instructions:u`。
本轮功能输出 36/36 与 CPython 一致，因此差异不是语义问题；**未改写基线**，按 bisect 处理。

### 基线刷新记录（0.836）

- 2026-11-29T09:38（HEAD 038d7a1）：先 `--perf` 复现 0.835 记录的漂移（binary_trees 6659500 /
  fannkuch 33837168 / fasta 7153514 / sieve 18549836 instructions，三次量测一致），
  再 `--write-baseline` 重写 `tools/perf_baseline.txt`，随后 `--perf` **warn=0 fail=0**。
- 旧基线（2026-11-24 HEAD 44ca045）与当前树的差异是 0.7xx 起累积的 codegen/opt 变更，
  本轮只把基线更新到当前可复现状态；性能回归定位仍需 A/B。

### 更正（0.837）：0.835/0.836 的“性能漂移”是构建状态问题

- 现象：`--full`/`--perf` 测得 binary_trees 6 676 387（较旧基线 +39.4%），且可复现；
- 定位：同一份源码在不同增量构建状态下会得到 4.78M / 6.67M 两种 instruction 计数；
- 处置：删除 `build/lead/rt_*.o` 与 `rt.o` 重编后稳定 4 775 838（−28.5% vs 0.836 基线），
  `git checkout -- tools/perf_baseline.txt` 恢复旧基线，`--perf` → warn=0 fail=0；
- 结论：**不是代码回归**；上轮 A/B 的 +115% 结论作废，需在干净构建上重做。
- 操作建议：怀疑运行期被增量构建污染时，先清理 `build/<dir>/rt_*.o` 再跑 `--perf`。

### 0.839 干净构建 A/B 复核（0.770 → 0.838）

`PYADAMAS_BIN=build/lead/pyadamas tools/abbench.sh 990159a classic 5`（独立 worktree 干净构建、交替 5 轮、绑核、中位数）：

| 基准 | 0.770 | 0.838 | 变化 |
|---|---|---|---|
| 总计 | 282.29ms | 282.76ms | **+0.2%** |
| binary_trees | 8.50 | 8.84 | +4.0% |
| nbody | 21.54 | 22.42 | +4.1% |
| matmul | 8.84 | 9.07 | +2.5% |
| fasta | 8.46 | 8.30 | −1.9% |
| fannkuch | 13.20 | 12.67 | −4.0% |

结论：无真实回归；0.835/0.836 的 +39% 指令数漂移由 0.788 `rt_diag` TLS 大表引起，0.838 已修。

| `PYADAMAS_VT_ISOLATE` | **关** | `src/typecheck/expr.cpp`（go）/`src/typecheck/builtin.cpp`（make_chan），env 直读 | **保持 opt-in（P2 隔离模式）** | 编译期边界检查：`go` 实参只允许标量/channel/vthread 句柄、`make_chan` 元素只允许 int/float/bool，堆值报「P2 隔离模式只允许标量…」；`check` 即报、不改生成代码、不设时产物逐字节不变。正例 `tests/run/vt_isolate_ok.py`（5/45）、负例 2 条；unknown 实参在运行期由 `pa_vt_spawn` 兜底（闭包 cell 里是堆值就抛 RuntimeError，channel/vthread 句柄除外）。`docs/mn-concurrency-design.md` §P2 第 10 步 |

## 运行时大页提示（R14，`PYADAMAS_HUGEPAGE`，默认开）

| 开关 | 默认 | 实现 | 结论 | 证据 |
|---|---|---|---|---|
| `PYADAMAS_HUGEPAGE` | **开**（Linux；非 Linux 为 no-op） | 运行时 `runtime/rt_list.c`（`list_data_huge_hint`，首次调用读一次 env） | **默认开（R14，待 lead 闸门）** | 大块（≥2 MiB）列表 data 缓冲在 malloc/realloc 后 `madvise(MADV_HUGEPAGE)`。动机是缺页 + dTLB：40 MB flags 是 1 万页 4 KiB，L2 TLB（~1.5K 项）全 miss，且逐个 4 KiB 缺页；2 MiB 页把两者一起消掉。**pyadamas 产物实测**（私有 build/dev 构建，`taskset -c 24`，开/关交错 min-of-N，loadavg 33–43）：N=5M 180.70 vs 204.45 ms（**−11.6%**）、N=50M 2784.58 vs 3056.49 ms（**−8.9%**）、N=500k 8.08 vs 8.13 ms（−0.6%，12 基准口径，噪声内）；缺页数 N=50M 98323→1743（−98%）、maxrss 392504→392056 KB（页表节省略大于 2 MiB 取整）、输出逐字节一致（开/关、CPython）。C 同算法微基准同向复现（5M −11.4%、50M −12.2%）。复测（loadavg 5.6，min-of-9/3）：5M −5.3%、50M −10.7%，方向一致。`=0` 关闭；任何平台/内核拒绝都静默跳过。**风险**：2 MiB 粒度（2–4 MiB 分配可多驻留 ≤2 MiB，实测净减）；改的是运行时对象 → 需 lead 跑 ASan 全量 + 首次构建 modcache 全 miss（~60 s）。ASan 单例（`build --asan` + `hugepage_list.py`）已自测绿（0 报错、输出一致），全量 771 待 lead。 |

### R24：2 MiB 对齐分配（同一开关 `PYADAMAS_HUGEPAGE`，默认开）

R14 的实现只在 `malloc` 返回块的内区间做 `madvise`。但 glibc 给 4 MiB 块的地址几乎不可能 2 MiB 对齐，THP 无法整 PMD 生效——这就是 R14 在 N=500k（4 MiB flags）只测到 −0.6% 的原因。R24 改为：≥2 MiB 的列表大块用 `aligned_alloc(2 MiB, 向上取整到 2 MiB)` + `madvise(MADV_HUGEPAGE)`（`runtime/rt_list.c` 的 `list_buf_alloc_big`），PMD 边界与对齐点重合、整块由 2 MiB 页覆盖；对齐块的 realloc 非法，`list_buf_grow` 的大块路径改为「新分配 + 拷贝 + 归还旧块」（`list_buf_wants_huge` / `list_buf_is_huge_aligned` 判据，huge 关时走原 realloc 快路径）。

- C 微基准（4 MiB、500k 元素填 1）：minflt **1044 → 70**（cpu-min 5.65 → 2.36 ms）；`aligned_alloc` 但不 madvise 仍 1045（madvise-mode THP 必须有提示）。
- pyadamas 产物（sieve N=500k，私有 build，taskset 绑核，wait4 CPU 时间 + minflt）：旧 rt.o cpu-min 6.61 ms / minflt 1216 → 新 rt.o **4.68 ms / 240（−29%）**；`PYADAMAS_HUGEPAGE=0` 时 6.52 ms / 1215（= 基线，回退口径一致）。负载窗口 loadavg≈28 的交错 A/B：wall-min 13.29 → 10.54 ms（**−21%**）、cpu 12.38 → 9.83 ms；hp=0 14.06 ms。
- 语义：对齐块仍由 `free()` 归还（不引入 mmap 所有权标记），GC 清扫 / 缓冲池 / `pa_gc_defer_free` 路径全部沿用 `free`；分配失败回退 `malloc`。非 Linux / `=0` / 分配失败时分配行为与基线一致。`sieve` 输出 41538 与开/关、CPython 逐字节一致。
- 风险/待验证：≥2 MiB 的请求按 2 MiB 向上取整（4.1 MiB→6 MiB 多驻留 ≤2 MiB）；ASan 下 `aligned_alloc`+`madvise` 需 lead 跑 ASan 全量（建议用例：`tests/run` 中含大列表的用例 + sieve/append_fill 系列）。

**负结论（同轮）**：跨步散射内层循环的软件预取（`prefetchw`，按 `q + D*p` 提前 D 个元素，C 微基准）不可靠——N=5M 一次交错实测 92.6→54.9 ms（−41%），复测 81.5→74.4 ms（D=16，−9%），但 N=50M 同样改法 1793→2023/2282 ms（**+13%~+27%**，D=4/8/16 全负）；THP 打开后 50M 仍负。前置条件：大步长跨页下预取目标离使用点太远（D·p·8 B 可达数百 KB），预取自身的 RFO 挤占 MSHR 且换不回 L1 命中。故本轮不实现编译器侧预取（要做需按 p 量级 + 工作集大小做运行期分支，风险高于收益）。

## -O3 预设（0.847）

`-O3` = `-O2` + 下列「实测非负」的 opt-in 门控默认打开（`-O0/-O1/-O2` 行为不变）：

| 门控 | 默认（`-O3`） | 说明 |
|---|---|---|
| `inline_opt` | 开 | 内联/devirt 深化（**R52 起 `-O2` 也默认开**；`PYADAMAS_INLINE_OPT=0` 关） |
| `borrow_opt` | 开 | 只读借用槽细化（`PYADAMAS_BORROW_OPT=0` 关） |
| `str_iadd` | 开 | `s = s + t` 唯一所有者原地追加（`PYADAMAS_STR_IADD=0` 关） |
| `list_suffix` | 开 | 唯一持有者 list 的后缀原地收缩（`PYADAMAS_LIST_SUFFIX=0` 关；0.849） |

**不进 `-O3` 的门控与理由（显式环境变量仍可开）**：

- `RA_OPT`：0.847 实测混合（nqueens 全开 299.19M vs 关 296.21M，+1.0% 变差；b1 仅 −0.1% 变好），
  44 案合计中性 → 保持 opt-in（`PYADAMAS_RA_OPT=1`）。
- `LOOP_OPT` bit2（同块 load 去重）：向量化基准灾难性负收益（0.847 实测 matmul 6.77M → 85.8M 指令、
  nbody +88%、sieve +130%、spectral_norm +174%）→ `-O3` 只开推荐子集 3；A/B 用 `PYADAMAS_LOOP_OPT=7`。
- `VECT_FASTFLOAT`、`TYPE_TAGS`/`LANG_GAPS`、`fast_math`：改变浮点顺序或语言语义，不属于「优化档位」。
- 运行期 GC 开关（`GC_INCR_MARK`/`GC_THREAD`/`GC_BARRIER` 等）：不是编译期预设，按运行环境单独设。

**实测（2026-11-29，绑核，44 案 = realistic 6 + compare 12 + daily 26，instructions:u）**：

| 指标 | `-O2` | `-O3` | 变化 |
|---|---|---|---|
| 44 案指令合计 | 11 851 110 029 | **10 194 068 252** | **−13.98%** |
| 44 案墙钟合计 | 2 154ms | **1 952ms** | **−9.4%** |
| 输出（vs CPython） | 41/41 | 41/41 | 逐字节一致 |

命中样例：obj_dispatch **−46.34%** 指令 / 341→197ms、dict_wordfreq −6.23%、sort_struct −3.00%、
rec_memo −1.65%、b1_log_parse −1.35%、d6_rec_memo −1.08%、nqueens −0.86%；
小幅回退：fib +1.72% 指令（墙钟 34→27ms 反而更好，单例噪声）、a4 +0.31%、c3 +0.15%。
- 归因补测（0.848）：O3 的 3 个小回退（fib +1.72%、a4 +0.31%、c3 +0.15%）全部来自
  `inline_opt`；但 `inline_opt` 整体是**净收益**——44 案全量 A/B（O3 vs O3+`PYADAMAS_INLINE_OPT=0`）：
  10 213 258 828 → 10 243 468 017 指令（关掉后 +0.30%），rec_memo −1.67%、nqueens −0.87%、
  c3 −1.64%、b3 −0.79%、b1 −0.59% 都是它带来的；因此 O3 保留 `inline_opt`，不为 fib 单例砍掉。

**回归**：`tests/opt_levels.sh` 已扩到 `-O0/-O1/-O2/-O3`（含 `str_iadd_accum.py`）；
`PYADAMAS_TEST_OPT=3` 可把整套 619 用例按 `-O3` 编译跑（0.847 全绿）；
`checkall --full` 的 bench 闸门改为 12 基准 × 4 档（0.847 顺带修了它原来 `-"$o"` 实际全按
`-O2` 编的 bug）。

## R35（realistic 收尾：`dict_wordfreq` / `str_build`，2026-12-11）

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_DIVPOW2WIDE` | **开** | `src/backend/div_const.cpp`（`gen_div_const` 的除数识别 + 范围检查）、`src/backend/ops.cpp`（就地 and/sar 路径）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R35）** | 正 2 的幂除数放宽到 **2^31**（掩码 `d-1 <= INT32_MAX` 仍是 imm32，//=% 的闭式对全部 int64 成立），并把「被 LICM 物化成寄存器 ConstInt vreg 的常数除数」也识别进来 —— `x % 2147483648` 原来因为除数超 imm32 退化成 idivq 链（含除零/溢出检查 + 符号修正共 ~11 条、idivq ~25 周期）。实测 dict_wordfreq：**Ir 949.90M→892.31M（−6.06%）**、callgrind 里 `idiv` 从生成代码消失（剩 3 处都是运行期函数）、一样本 taskset 绑核 min-of-9 墙钟 **170.2→110.3 ms（−35.2%）**；pin-min 7 轮 pyadamas/Go **1.02→0.66**。`=0` 时 2^31 与 vreg 常数都回退 idivq，产物与 R34 逐字节相同。正确性：12 个边界值（±2^31±1、INT64_MIN/MAX 经 `-2^63` 构造）× %/ // × 字面量/动态除数，-O0/-O2/CPython/旧编译器四路一致。 |
| `PYADAMAS_SB_PUBDELTA` | **开** | `src/backend/inline_containers.cpp`（SbAppend 快路径/慢路径符号）、`src/lower/list_suffix.cpp`（join 改写发 `SbFinishP`=46；`src/ir/ops.h`）、运行期 `runtime/rt_list.c`（`pa_sb_append2`/`pa_sb_finish2`）+ `runtime/rt_str.c`（op 46 分派）；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R35）** | builder 的 `pub`（码点数）不再由快路径每字符 `incq pub` 累加：慢路径 `pa_sb_append2` 只累计 (码点−字节) 差（单字节元素恒 0），收尾 `pa_sb_finish2` 用 字节数+差 一次还原码点数；顺带把「多字节元素 → 慢路径」的检查从 mov+cmp 改成 `cmpq $1, 8(%rsi)`（每 append 省 1 条）。全 ASCII 负载（两个 benchmark 的全部元素）快路径每 append 少 1 条 incq。实测 str_build：**Ir 332.37M→321.02M（−3.42%）**、pin-min 7 轮 pyadamas/Go **1.03→0.98**；多字节回归 `tests/run/str_builder_multibyte.py`（漢/é/🙂/混合/空表，op46 路径）。`=0` 时 lower 仍发 op45、快路径仍 incq pub、慢路径仍 `pa_sb_append`/`pa_sb_finish`，产物与 R34 逐字节相同。 |

## 运行时 RC 快路径总开关（R39，`PYADAMAS_RC_FASTPATH`，默认开）

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_RC_FASTPATH` | **开** | 运行时 `runtime/rt_core.c`（`pa_rc_stats_init` 读一次 env；运行期环境变量，无缓存键/不改产物） | **默认开（R39 子代理 bt2，待 lead 闸门）** | 三项运行期快路径总开关（`=0` 全部回退原语义）：①**同页 put 缓存**——`rc_link → rc_index_put` 的页位图定位（pa_heap/per-M 解析 + 页表哈希 + 开放寻址探测）在连续小对象分配里 98% 重复同一页；缓存 {页基址, 表项, 页表代号}，命中只做位设置。失效三件套：rehash 递增代号（整表失效）、页摘墓碑时清缓存（防同页复用写进墓碑的索引假阴性）、仅单堆 + 非原子 RC 模式启用（M>1 并发回落通用路径）；②**GC 记账计数器去原子**——`rc_link`/`rc_unlink` 的 `gc_tracked_count`/`gc_conservative_count` 在单线程单堆模式用普通读写（M>1/per-M 保持原子；lock add 约 20 cycle/次）；③**退出 release 段跳过**——`pa_gc_shutdown` 在「堆里从未出现过非永生 untracked/leaf 对象」时（粘性标志；永生静态字面量不计）跳过逐对象 release：sweep 相位下全 tracked 出边的 `gc_phase_dec` 只查 MARK 位即返回，是纯空转；链上对象仍由 fast-exit 循环释放。**实测（callgrind Ir）**：binary_trees 3,305,677 → **2,822,878（−14.6%）**；N=14 放大 pin 配对中位 **0.944**（41 轮，p25 0.926/p75 0.973；load 7–19）。其余 11 基准 Ir ±100 内，fannkuch +0.12%、wordfreq +0.27%（均 <0.3%）。**验收**：全量 ASan 套件 808/0（两轮：改动前/含回退开关版）、difftest 738/0、`PYADAMAS_RC_INDEX_SELFTEST=2` PASS、`detect_leaks=1` 下 binary_trees/dict_wordfreq/obj_dispatch 无泄漏。**=0 回退**：三项全关，语义回到改动前；Ir 比原始基线 +2.4%（rt_core.c 改动引起的 TU 内联/布局漂移，非行为差异）。 |
## R51 生产 -O2 内联链 A/B 逃生门（`PYADAMAS_NO_INLINE`，默认关）

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_NO_INLINE` | **关**（未设/非 `"1"` = 不跳过；默认产物逐字节不变） | `src/opt/opt.cpp`（`no_inline_chain_on()`，函数内 static 读一次；`optimize_ir()` 里包住 `inline#1 → rewrite_direct_calls → inline#2` 三段，其余 pass 顺序/判据不变）；缓存键 `src/driver/build_cache.cpp` 已登记 | **保持 opt-in（R51 生产性能 A/B 逃生门）** | 生产 `-O2` 口径下隔离测量内联链的真实收益（R50 的 `-O0` 口径 A/B 被噪声主导，不能判生产收益）。**默认零差异证据**：默认 `-O2` 的 asm 与 master `6ba6bf5e` 逐字节相同（12 基准 + tests/run 均匀抽样 20 例 = 32/32，两侧独立 modcache）；12 基准可执行文件 md5 与 master 构建逐字节相同。**A/B（`tools/pin_ab.py` 15 轮 ABBA 绑核，三候选同轮配对；基线 `-O2`、候选 `-O2+NO_INLINE`、参照 `-O2+PYADAMAS_INLINE_OPT=1`；主窗口 loadavg 10.2→6.2，31 轮逆序复核窗口 loadavg 4.6）**：12 基准里 8 例两侧可执行文件**逐字节相同**（fannkuch/fasta/fib/mandelbrot/nbody/nqueens/sieve/wordfreq，A/A 对照比值 0.9985–1.0052 = 噪声带）；**spectral_norm 关内联后 Ir ×8.25（46,317,719→382,221,825）、墙钟 ×3.89（13.3→52.2ms，配对中位 3.889/3.886 两窗口一致；Dr ×21、Dw ×1144 —— `eval_a` 4 处内联消失后每次调用都走栈/内存与 RC 帧）**；collatz 墙钟 ×1.078（Ir 仅 +1.06%、Bcm 不变，call/ret 周期成本与代码布局尚未拆分，两窗口 1.0779/1.0782 稳定复现）；其余 10 例 ±0.6% 内。realistic 6 例：inline#1 只改 4 例 IR（dict_wordfreq/obj_dispatch/sort_struct/str_build），Ir 差 ≤0.55%、墙钟两窗口符号不一致（±1% 噪声）→ 内联链对 realistic 中性。参照 `INLINE_OPT=1`：只有 fib 稳定 **−7.5%**（self_unroll；两窗口 0.9244/0.9254），其余 ±0.5%。**负结论**：内联链不是 12 基准的普遍杠杆 —— 8/12 产物字节相同、`rewrite_direct_calls`/`inline#2` 在 18 个基准上全部 zero-hit，真实收益集中在「热循环里调小函数」的 spectral_norm（+ collatz 的调用链）；继续深化内联（`INLINE_OPT`）除 fib 外无墙钟收益。

## R52（INLINE_OPT 进 -O2 默认 + fib 专项，2026-12-12）

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_INLINE_OPT` | **开（-O2 起）** | `src/main.cpp`（未设 env 时取 `opt_level >= 2`；`=0` 显式关）；缓存键 `src/driver/build_cache.cpp` 已登记，换编译器由 exe build-id 分桶 | **R52 起 -O2 默认开（已落地）** | R51 生产 A/B：12+6 基准只有 fib 稳定 −7.5%（self_unroll P3），其余 17 例 ±0.5% 噪声。R52 15 轮 pin ABBA（旧语义 `=0` vs 新默认，同一编译器二进制）：12 基准仅 fib PAIRED **0.9229 [0.9144,0.9332]**，其余 16 例 0.9945–1.0034（p25–p75 覆盖 1.0；产物相同的 10 例即 A/A 噪声带 ±0.6%）；realistic 6 例 0.9977–1.0019；18 例产物 15 例逐字节相同。等价性：新默认/显式 `=0` 产物与 master `INLINE_OPT=1`/默认 18/18 逐字节相同。详见 `docs/arch/109-r52-inlineopt.md` |
| `PYADAMAS_SELF_UNROLL_LAYERS` | **1（R52 时；R53 起默认 2，见下节）** | `src/opt/opt.cpp`（`self_unroll_layers()` static 读一次）+ `src/opt/inline.cpp`（layer≥2 的放宽界）；缓存键已登记 | **R52 opt-in 实验（R53 已默认化）** | `=2` 对已单层展开的纯标量自递归函数再展开一层（界 ≤96 条 / ≤12 块 / ≤4 点 / 384 增长）：12+6 基准里**只有 fib** 生成码变化（其余 17 例 md5 逐字节相同），fib 调用数 3.52M→~1.0M、墙钟 13.70→10.76ms（**−20.8%**，配对 0.7922 [0.7825,0.8057]）、fib pa/C++ **1.68→1.32**；opt-in 路径 difftest 全量 744/0。默认是否改 2 待 lead 拍板（栈深度语义偏差随层数加深）。详见 `docs/arch/109-r52-inlineopt.md` §5 |

## R53（SELF_UNROLL_LAYERS 默认 2：fib pa/C++ 1.32，2026-12-12）

| 开关 | 默认 | 读取位置 | 结论 | 证据 / 理由 |
|---|---|---|---|---|
| `PYADAMAS_SELF_UNROLL_LAYERS` | **2（R53 起默认双层；显式 `=1` 回单层，产物逐字节回退）** | `src/opt/opt.cpp`（`self_unroll_layers()` static 读一次；layer=2 只对 layer=1 已命中的纯标量自递归函数再展开一层）+ `src/opt/inline.cpp`（layer≥2 放宽界）；缓存键已登记，换编译器由 exe build-id 分桶 | **R53 默认化落地** | 安全专测：层 2 只扩已命中集合（789 文件扫描 13 个函数、无新类别）；1e6 深递归两层都抛**可捕获** RecursionError，捕获后连跑 50 次不崩，未捕获 rc/stdout/stderr 逐字节相同；全量套件 **814 ran ok ×层1/层2 各一次**、新默认再 814/0，difftest **744/0**；RecursionError 触发深度 layer2/layer1 = **×0.765–×1.556**（既有 CPython 偏差内；唯一净回退形状 −23.5%，只对 ≥6 万深度可见）。性能：12+6 基准产物 17/18 逐字节相同，fib 15 轮 pin PAIRED **0.7978 [0.7373,0.9233]**（−20.2%）、**fib pa/C++ 1.3180 [1.3146,1.3311] = 1.32**；T5 全绿 TOTAL 11:46（canonical 417/417、fixedpoint P1==P2、bench-12x4 48/48）。风险：深递归触发深度可观测变化（逃生门 `=1`）、被展开函数码体积 +55% 量级（语料仅 fib 命中）；顺带发现既有 RC 链式析构 SIGSEGV（≥5–7 万层嵌套容器，与层无关，另立轨）。详见 `docs/arch/112-r53-unroll.md` |
| `PYADAMAS_SHIFT_BCE` | **开** | `src/opt/intloop_bce_shift.cpp`（`shift_bce_on()`，函数内 static 读一次；由 pass #24 `loop_bound_bce` 的调用点在同一处调起，不新增 pass 序号）+ `src/opt/opt.cpp`；缓存键 `src/driver/build_cache.cpp` 已登记 | **默认开（R53，待 lead 闸门/复核）** | 单 IV 左移复制循环 `while j<i: a[j]=a[j+1]; j+=1`（fannkuch 排列前缀移位，C++ 侧 g++ 变 memmove 的同一处）→ 入口守卫 `i < len(a)` 通过后走 unchecked 克隆循环（基址 elem_kind==0 由槽级静态证明 `il_kind0_slots` 保证时省掉运行期 kind 守卫），失败回原检查循环（负下标/越界/异常时机/部分状态不变）。**实测（-O2，fannkuch N=8）**：callgrind Ir 16,549,283 → **15,937,759（−3.70%）**、移位三行 1,933,420 → 1,176,558（−39.1%）、克隆循环每轮 10 条；pin 15 轮 A/B 三窗口 min **−2.4/−4.5/−9.1%**（median −4.6/−3.2/−7.2%）、pa/C++ **1.34→1.31/1.28/1.24**；765 个语料文件 `asm -O2` 仅 2 例变化（fannkuch + dual_iv 测试，后者来自同批 R33 修复），realistic 全同。`docs/arch/113-r53-fannkuch.md` |


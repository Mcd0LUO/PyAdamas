# 90 — R38 结果：canonical 291/291（+80）、构建提速落地（路径宏/win64/热 TU）、queue_sim 1.07、验证分层立项（2026-12-11）

> 八路：① 自举 **G8/G15/G21/G1/G2/G3** 全进 canonical → **211→291/291 逐字节**；② **构建提速三件套**：路径宏局部化（fresh worktree 20.9→12.1s）、win64 交叉编译接 ccache（13–16s→0.24–0.48s）、热 TU 瘦身（call_method 13.96→4.04s）；③ **queue_sim 布局归因**：JCC erratum 模型 R²=0.97，但 queue_sim 热分支已干净，布局方向判负（<1.05 不可达）；④ 验证分层（`checkall --merge`）立项。

## 0. 闸门

- full：suite **808/0**、difftest **738/0**、bench-12x4 48/48、win64（wine 12 例）、mn_skeleton、cache_key、check_size 全绿。
- **net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **291/291**（304,581 行 asm）、e2e 36/36+负例 25/25、io e2e 10/10、ast 734/734、typecheck 872/872。
- ASan 未跑：本轮无 runtime 改动（按 AGENTS §3 不需要）。

## 1. 自举：canonical 211→291/291（+80 例逐字节）

**G21 隐式字段（+12）**：`__init__` 里 `self.x = v` 自动加字段 —— prescan 收集写点推断类型，复刻 stage0 R31 定型布局（显式字段→可定型名字字典序→首写序；`o.x = v` 外部写放弃定型）；canonical 223/223。
**G8 文件 I/O（+24）**：`open(path[,mode], encoding=/errors=/newline=…)`、read/readline/write/flush/close、file 槽 owned/借用、`sys.stdin`、`sys.exit(str/None)`；顺带补堆形参重绑定（入口 retain/出口 release）与 list 切片；canonical 235/235；io e2e canonical 10/10。
**G1/G2/G3 值面 + for 迭代（+27）**：list[类]/tuple[类]/dict[str,类] 读写/for-in（list/str/bytes/dict 四类迭代）、循环水位 mark 通用化、`slot.addr` IR 指令；canonical 238/238；定向矩阵 31/31。
**G15 raise/try（+17）**：复刻 `lower_try_zero_cost`（eh.begin/end/landing.pad 块序、RC 水位与 RcCleanup、异常分发链、`except as e`、finally 内联两份、raise 固定/动态/裸）、asm 侧 EH 计划 `.gcc_except_table`/LSDA/`DW.ref.pa_personality`；canonical 291/291。

**stage1 层首错推进**：
- L0 lexer：`open`(G8) → `statement Raise`(G15) → **`call to unknown function cast_i64`**（下一堵墙）
- L1/L2/L3：`.ftext`(G21) → `for iterable type list[ArgRec]`(G16) → **`implicit field Node.exc_types = []`（空 list 隐式字段类型洞，需使用点回填）**
- G 清单：**19/20 支持**；接受数仍 0/4。

## 2. 构建提速三件套（双轨交付）

**a. 路径宏局部化（tupath）**：7 个内嵌绝对路径 `-D` 宏（RT_OBJ/MODCACHE_DIR/STDLIB_DIR/WIN64_*）收敛到 1 个 `configure_file` 生成 TU + 稳定头访问器；其余 TU 预处理输出跨 worktree 相同。
- fresh worktree 首次 clean：**20.93s → 12.11s**，命中 **278/279 direct**（此前 95.7%）；**隔离 win64 边口径 17.26s → 1.28s（−92.6%）**；warm clean 1.49s；12 基准 asm/md5 逐字节同。
**b. win64 交叉编译 ccache（w64cache）**：45 个 mingw TU 走 ccache wrapper；每新 build 目录 win64 段 **13–16s → 0.24–0.48s（45/45 direct）**；fresh worktree 总墙钟 −12.6%；归档/对象 md5 逐字节同、改一行源码 44 hit+1 miss（fail-closed）。
**c. 热 TU 瘦身（tuhot）**：`native_sigs.h` 773→56 行（inline 链下沉到唯一 .cpp）、`call_method.cpp` 1080 行单函数按接收者族拆 5 函数（3 个新 TU）、13 处 `static unordered_set` 改字面量表。
- 热 TU `call_method` 单点重编 **13.96s → 4.04s（目标 <10s 达成）**；5 个受影响 Top TU CPU **54.2→26.3s（−51%）**；C++ TU 233→237；18/18 asm + 6/6 可执行 sha256 逐字节同。
- **负结论**：clean J16 **100.8s → <90s 未达成**（两轮配对方向相反：−0.5%/+2.5%，噪声带）；头文件瘦身省 ~28 CPU·s 被 4 个新 TU 首编成本部分抵消。**若 clean 优先：只保留瘦身、回滚 TU 拆分**（二者不可兼得）。

## 3. queue_sim 布局归因（负结论）

- 新增 `tools/jcc_audit.py`（热条件分支 32B/64B 越界审计 + padding δ 搜索）与 `tools/pin_ab.py`（已编译二进制配对 A/B）。
- 64 偏移族测量：墙钟 1.00→1.30；「热条件分支跨 32B 边界」0/1 特征 NNLS **R²=0.9707**（加 macro-fused cmp+jcc 对 → 0.9821）→ 布局彩票被定量解释为 Intel JCC erratum。
- **但 queue_sim 基线热 taken 越界分支 = 0**，61 个合法偏移内最好仅 0.989 → **1.07–1.09 → <1.05 不可达**；全局 `-mbranches-within-32B-boundaries` +3.3%（在热循环给冷 jcc 补填充）判负。
- 旁证机会：18 例中 **10 例**基线有热 taken 越界（obj_dispatch 21.7M、dict_wordfreq 4.8M、rec_memo 4.7M、sort_struct 4.8M）→ 下一轮可做地址反馈 δ 管线（每模块多一次 as）收割；queue_sim 的真正剩余差距在 E1/E2（Ir 已与 Go 持平、D refs 2.2×）。

## 4. 验证分层（`checkall --merge`）立项

- 现状每轮 full+net+全套自举+pin ≈10 min；改为「改动面 → tier 并集」：T0 quick（~60s）、T1 codegen（+difftest/bench/win64）、T2 runtime（+ASan）、T3 net、T4 selfhost（按文件映射单 harness）、T5 full（轮末/发版）。
- 目标：日常合并 ≤60–90s，full 只保留给轮末；未知路径保守升级 T1，不允许静默跳过。

## 5. 12 基准 pin-min（R38 收尾，15 轮，loadavg 4.0–9.0）

| 用例 | PyAdamas | Go | pa/Go |
|---|---|---|---|
| nqueens | 39.6 ms | 64.7 | **0.61** |
| wordfreq | 13.8 ms | 22.2 | **0.62** |
| mandelbrot | 11.3 ms | 17.5 | **0.64** |
| nbody | 7.7 ms | 10.8 | **0.71** |
| matmul | 3.9 ms | 4.9 | **0.79** |
| spectral_norm | 13.4 ms | 15.9 | **0.84** |
| collatz | 13.7 ms | 15.8 | **0.87** |
| sieve | 5.5 ms | 6.3 | **0.87** |
| fib | 14.7 ms | 16.9 | **0.87** |
| fasta | 3.0 ms | 3.3 | **0.92** |
| fannkuch | 5.5 ms | 5.8 | **0.95** |
| binary_trees | 3.1 ms | 3.1 | **1.02** |

realistic（15 轮）：dict 0.66、sort 0.66、rec 0.65、obj 0.81、str_build 1.00、**queue_sim 1.07**（1.09→1.07）。

## 6. 下一步（R39）

1. **stage1-frontend 收尾**：L0 `cast_i64` 内建 + L1/L2/L3 空 list 隐式字段类型洞（或对 selfhost 源码显式注解）→ 目标 L0 层被接受并跑出 tokens 739/739。
2. 验证分层 `--merge` 落地（进行中）；轮末/发版才跑 full。
3. 地址反馈 δ 管线收割 10 个基准的 JCC 热越界（sort_struct/obj_dispatch/dict/rec_memo），queue_sim 转向 E1/E2 通用化。
4. `native_sigs.cpp` 成为新 733 行单 TU（8.5s）：后续按功能再拆或下沉声明。

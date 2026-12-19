# 86 — R36 结果：canonical 153/153、stage1 探针 20 项缺口清单、queue_sim 1.09、fib 0.82、12 基准全部 ≤0.98（2026-12-11）

> 六路：① 自举 **float 全链 + import/ord/chr/str 下标切片/BoolOp 值语义** → canonical **127→153/153 IR+asm 逐字节**；② **stage1 探针**：分层矩阵 + 20 项精确缺口（G1–G20）；③ 热循环体 16B 对齐 → queue_sim **1.11→1.09**；④ fib 实参上提/形参直通（Ir −5%）但 **27 例 difftest 误编译 → 默认回滚 opt-in**；⑤ net M>1 spin 预读（每消息 syscall −30%）；⑥ 编译速度基线 + ccache 脚本。

## 0. 闸门

- full：suite **808/0**、difftest **738/0**、cache_key、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 808/0**；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **153/153**（141005 行 asm）、IR 模式 153/153、e2e 36/36+负例 25/25、io e2e 10/10（canonical 10/10）、ast 734/734、typecheck 872/872。

## 1. 自举：float 全链（127/127）

- lower：const.float 的 to_chars 文本（CPython repr 最短位数 + 定长/科学短者优先、2 位指数）、int→float coerce、真除 `/`、float cmp/print/return、赋值/实参/返回 coerce、AugAssign 双 convert 口径、float 真值 branch、list[float]（字面量/append 堆标记 4/for-in-list）、abs/round/str(float)、f-string pa_fmt_f64。
- asm：float `// % **`（divsd+floor / fmod 符号修正 / pow 序列）、float→int 范围检查（cvttsd2siq 哨兵 + 慢路径）、float 真值 branch、带 float 形参/返回的闭包 shim 慢路径、子正规数 const.float 位模式。
- 实测：canonical **+18 例 = 127/127**（116877 行 asm）；corpus tests/run accepted 15→19。

## 2. 自举：import/ord/chr/slice/BoolOp（153/153）

- `import sys`（零指令占位）+ `sys.argv`（借用）/`sys.stdout·stderr`（file 常量）/`sys.exit`/`file.write`；`ord`/`chr`；str 下标（`pa_str_char_at`+fresh）/切片（缺省 INT64_MIN 哨兵 + `pa_str_slice`）/str 真值；BoolOp **值语义**（2 个 borrow 槽：判真槽+结果槽，str/float join）。
- 帧记录 owned 槽改由「出口 load→pa_rc_dec 释放序列」识别（BoolOp borrow 槽不算 owned）；`while` 循环水位 mark。
- 实测：canonical **+26 例 = 153/153**；io e2e canonical 从「必须 fail-closed」升级为「接受必须逐字节+运行等价」→ **10/10**（ord_chr 被接受）；lexer.py 首 blocker `Import sys` → **`call to unknown function bytes`**（utf8_char 的 WTF-8 代理路径）。

## 3. stage1 探针（20 项缺口精确清单）

- `tools/selfhost_stage1_probe.sh`：分层拼合 L0(lexer)/L1(parser)/L2(+desugar)/L3(全前端+driver) → stage0 基线对拍（**tokens 739/739、ast 734/734 逐字节**）；pa_compiler canonical/native 逐层尝试 + 55 例最小 repro 矩阵 + census。
- 结论：pa_compiler canonical **0/4 层接受**；L0 首错 `Import sys`，L1/L2/L3 首错 **`list element type Node`**（类签名 pre-scan 先于语句）→ **fused frontend 首墙不是 import**。native 0/4（类未建模），非路线。
- **距 stage1 还差 20 项（G1–G20）**：G1 list[类] 118、G2 tuple 45、G3 dict[str,类] 4（pre-scan 三墙）；G4 import、G5 sys API、G6 ord/chr 116、G7 bytes 14、G8 file 8、G9 u64 14、G10 big 27、G11 dict 237、G12 str 比较 **872（最大）**、G13 方法/format/fstring spec 28、G14 list pop/insert 6、G15 raise/try 68、G16 for 堆 list 44、G17 空 list 注解定型 50、G18 BoolOp 堆值、G19 str 下标/切片 146、G20 属性 AugAssign 38。
- 关键结论：**runtime 函数已齐**（pa_big_*/pa_dict_*/pa_eh_*/pa_file_*/pa_sys_*/pa_bytes_*/pa_str_eq/cmp/slice/fmt_* 等），只缺 lower+asm+用例；前端不需要 lambda/生成器/嵌套 def/默认参数/继承/类装饰器/isinstance；另发现 lexer/parser 有 4 个顶层重名（Lexer/read_source/utf8_char/main），拼接需确定性改名（探针已解决并验证 100%）。

## 4. 性能：热循环体对齐（queue_sim 1.11→1.09）

- `PYADAMAS_ALIGN_LOOPBODY`（默认开）：每函数取最热顶层自然循环头 `.p2align 4`；要求体≥6 块、指令≥30、含 call；回边源在前则放弃。
- 实测：queue_sim Ir 不变、墙钟 **34.40→33.03ms**、**pa/Go 1.113→1.080**；obj_dispatch −1.4%；其余 16 例中性。
- **关键负结论**：queue_sim 已不是 Ir 受限——手写 asm 砍 −14.6% Ir 只换布局噪声内墙钟；主导因素是热循环入口地址效应（BTB/DSB/取指）；继续压 Ir 预计 0 收益，下一步是 JCC-erratum 感知分支对齐/热路径重排。

## 5. 性能：fib 实参上提/形参直通（误编译 → 默认回滚）

- 新 pass `opt/arg_hoist.cpp`（调用实参纯计算上提到块内第一个调用前）+ `backend/param_pin.cpp`（只读 int/bool 形参留在入口 ABI 寄存器、禁提升）+ peephole。
- 测得：fib Ir 70.74M→67.22M（−4.98%）、墙钟 −3.3~5.3%、官方 pin 0.84（窗口漂移）。
- **正确性事故**：合并后全量 difftest 27 例不一致（127_bound_method O2 输出垃圾值、24_async `invalid temporary stack mark`、194_vcall_abi 数值错）→ 二分确认由 ARG_HOIST 引入（关闭即 738/0）→ **默认回滚为 opt-in**，文档记录疑似判据缺口（槽被闭包/取址捕获后经调用被改写、混合 ABI 形参）。代码保留待修判据后再翻默认。

## 6. 网络：M>1 spin 预读（每消息 syscall −30%）

- `PYADAMAS_NET_SPINREAD`（默认开）：wait-first 等待者挂起前登记 per-fd token，spin 期间调度器直接 `MSG_DONTWAIT recv` 进等待者读缓冲（一次成功 recv 兼作就绪探测，省 poll）。仅 M>1、读缓冲空/未 EOF、cap==8KB、poll_n≤2。
- 实测：pp-8p M=8 poll 24494→159（−99.4%）、每消息 syscall **3.02→2.12（−30%）**；门禁 PASS（M=1 0.99–1.01）；pp-8p 墙钟基本中性（再次印证「瓶颈是睡→醒延迟」）。负结论：poll_n>2 逐 fd 预读反退（0.92–0.94×）→ 阈值门控。

## 7. 编译速度基线（docs/compile-speed.md §24）

- clean build **137.7s@J=8**（1137.8 CPU·s、231 TU、中位 4.14s）；J16 **100.8s（−26.8%）**、J32 **89.2s（−35.2%，CPU +142%）**；warm clean 1.55–1.79s；纯注释改动 0.79s；真实单点增量中位 3.76s、热 TU 14.18s。
- **PCH 复评仍负**（+1.2%）；LINK_DEPENDS 解耦 +3.3% 不采用；ccache 配置脚本 `tools/ccache_setup.sh`（BASEDIR+NOHASHDIR 使跨 worktree 命中；共享缓存命中率仅 7.05% 待治理）。

## 8. 12 基准 pin-min（R36 收尾，15 轮，loadavg 4.8–8.8）

| 用例 | PyAdamas | Go | pa/Go | R35→R36 |
|---|---|---|---|---|
| mandelbrot | 10.7 ms | 17.3 | **0.62** | = |
| wordfreq | 13.6 ms | 22.2 | **0.61** | = |
| nqueens | 39.8 ms | 65.1 | **0.61** | = |
| nbody | 7.9 ms | 11.0 | **0.72** | = |
| fasta | 2.6 ms | 3.4 | **0.75** | 0.92→0.75 |
| matmul | 3.9 ms | 4.8 | **0.80** | = |
| fib | 14.6 ms | 17.8 | **0.82** | 0.85→0.82 |
| spectral_norm | 13.5 ms | 16.0 | **0.84** | = |
| collatz | 13.8 ms | 15.7 | **0.87** | = |
| sieve | 5.6 ms | 6.5 | **0.87** | = |
| fannkuch | 5.5 ms | 6.2 | **0.90** | 0.88→0.90（噪声） |
| binary_trees | 2.6 ms | 2.6 | **0.98** | 1.00→0.98 |

**12 基准 pa/Go 0.61–0.98（全部 ≤ Go）**；realistic：dict 0.66、sort 0.67、str_build 1.00、**queue_sim 1.09**、obj 0.81、rec 0.64。

## 9. 下一步（路线 A 执行中）

1. **L1 批次 3**（按 stage1 探针 G1–G20 顺序）：bytes（lexer 新 blocker）、u64/big、tuple、dict[str,类]（pre-scan 三墙）、str 比较（872 最大）、raise/try、dict 字面量/元素读写、list pop/insert、属性 AugAssign。
2. **拼接改名**：lexer/parser 4 个顶层重名 → 确定性改名进 harness（probe1 已验证方案）。
3. stage1-frontend 里程碑：G1–G3（pre-scan 三墙）+ G4–G6 清掉后，pa_compiler canonical 应能接受 L0/L1 层 → 跑 tokens/ast 对拍。
4. 性能：queue_sim 布局/前端系统方向（JCC-erratum 对齐/热路径重排）；ARG_HOIST 判据修复后复评；realistic str_build/queue_sim 收尾。
5. 网络：stream M>1（执行/争用主导）、fanin。

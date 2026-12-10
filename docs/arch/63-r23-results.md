# 63 — R23 结果：自举 16/16、nqueens 1.16、fib Ir 反超、str_build 2.04（2026-12-10）

> 五路：① 自举 14→**16/16**（str.count 区间 + elif 窄化 + 函数签名 join + setdefault 外壳）；② nqueens/fib：调用实参 lea 直入 + GUARD_SPEC 默认开（fib Ir −12.9% 反超 Go、nqueens pin 1.21→1.16）；③ str_build 1:1 join 快路径（Ir −18.1%、pin 2.35→2.04）；④ queue_sim 内联整型元组 marked 快路径（Ir −7.5%，墙钟不动）；⑤ fannkuch kind0 list untracked（Ir −16.9%，**因升级路径 RC bug 默认关**）。

## 0. 闸门

- full：suite **803/0**、difftest **733/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 803/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 119/120 = 0.83% < 1.5%）。

## 1. 自举 14/16 → 16/16（tools build 全绿）

- `str.count(sub[,start[,end]])`（typecheck 放行 + 降级 + runtime case 16，CPython ADJUST_INDICES 语义，400 例随机对拍 0 差异）。
- `PYADAMAS_ELIF_NARROW`（默认开）：elif 链在「前面所有条件为假」环境检查/窄化，else 重放全部假值窄化 → 修掉 `if x is None: ... elif x.foo()` 形态。
- `PYADAMAS_FN_SIG_ALIAS`（默认开）：`fs=[f,g]; fs[i](x)` 的 join 只保留一个未定型签名 → join 登记结构等价候选（weak_ptr 防环），单态回填按同一实参证据同步回填候选函数体。
- `dict.setdefault(k,default)` 缺省值作为容器外壳证据填 dict 键/值类型（元素 unknown）。
- 实测：tools build **16/16**、tools check 16/16、stdlib 53/53、tests/run 733/734；18 基准 asm 与基线逐字节相同。

## 2. nqueens/fib：调用实参 lea 直入 + GUARD_SPEC 默认开

- `PYADAMAS_CALL_LEA`（默认开）：整数 Bin 结果只被紧邻直接调用实参消费且落整型实参寄存器时，`gen_bin_int` 对 add/sub±imm 直发 `leaq`，`gen_call_direct` 跳过「值已在位」的 mov；`fib(n-1)`：mov+sub+mov 3 条 → 1 条。
- `PYADAMAS_GUARD_SPEC` 默认翻面（R16/R17 opt-in）：R19 热循环 64B 对齐后墙钟不再回退，pin 复核后默认开。
- 实测：fib Ir **109.62M → 95.52M（−12.86%）**，**pa/Go Ir 0.93（首次反超）**；墙钟 1.08（分支误预测主导，Ir 收益兑不成墙钟）。
- nqueens Ir **194.31M → 184.21M（−5.20%）**；pin **79.02→74.87ms（−5.3%）**，**pa/Go 1.207→1.144**。
- 负结论：跨块提升 vreg 的通用 LEA_BIN 使 nqueens Ir 再降 4.1%，但 pin 墙钟 **+10%**（地址/DSB 效应），放弃。

## 3. str_build：1:1 join 快路径（Ir −18.1%，pin 2.35→2.04）

- join 元素全为 `len==1` str 时跳过「先求和再填充」两遍，按元素数一次分配一遍填充；中途 `len!=1` 释放半成品回退通用路径。
- `pa_list_append` 内联 8 槽写满后直接跳 32 槽（8→32→64）；`pa_rc_dec_heap_slice_fast` 连续 4 个「空/永生」整组跳过。
- 实测：str_build Ir **785.89M → 643.35M（−18.14%）**，pin 墙钟 101.5→87.0ms（−14%），**pa/Go 2.19→2.04**（ABBA 口径 1.85）。其余 realistic −1.4%~+0.6%。

## 4. queue_sim：内联整型元组 marked 快路径（Ir −7.5%，墙钟不动）

- `marked` 空闲 bit 0x40=ITUPLE 标「干净内联整型元组」；释放快路径一次 16 位 kind/marked 比较命中即整块挂回专用 freelist，跳过 size/elem_kind/heap_bits/data 四项检查；分配侧从专用池弹块只重写 rc/len/元素。
- 实测：queue_sim Ir **437.97M → 405.24M（−7.48%）**（slice_fast 78.65→62.97M）；**墙钟 −0.6~0.9%（未达目标）**：queue_sim 是误预测瓶颈（3.59M mispredicts ≈25% while 迭代），省下的 Ir 落在气泡里。
- 风险：str_build/dict_wordfreq 墙钟 +1% 但 Ir 仅 +0.2%（疑 rt.o 变大导致地址位移），已记录待安静窗口复测。

## 5. fannkuch：kind0/4 list untracked（**默认关，发现 bug**）

- 实现：elem_kind 0/4 的 list 走 `rc_alloc_untracked`（省 rc_link/unlink 90/83 Ir 与新生代登记），升级到 kind2 的 4 个写入点补 `pa_rc_track`。
- 实测 fannkuch Ir **32,156,170 → 26,724,978（−16.9%）**，pin 墙钟 −9.6%。
- **bug**：`itertools_zip_longest_fill`（`[None]*n` 后写元组，kind0→2 升级）在 -O0/-O2 都报 `refcount decrement on a freed object`（退出清理时 list_destroy 对已释放元组再 dec），difftest 4 例不一致。**默认关**（`PYADAMAS_LIST_KIND0_UNTRACKED=1` 可复现），修好升级路径 RC 交互后再翻默认；fannkuch 的 −16.9% 暂不计入。

## 6. 12 基准 pin-min（R23 收尾，15 轮，loadavg 3.5）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| mandelbrot | 11.4 ms | 17.5 | 15.7 | **0.65** |
| wordfreq | 16.6 ms | 22.2 | 18.2 | **0.75** |
| nbody | 8.2 ms | 10.8 | 8.8 | **0.76** |
| matmul | 4.0 ms | 4.7 | 4.6 | **0.84** |
| spectral_norm | 13.5 ms | 15.9 | 14.7 | **0.85** |
| collatz | 13.9 ms | 15.8 | 12.9 | **0.88** |
| fasta | 3.4 ms | 3.3 | 3.4 | 1.03 |
| fib | 19.0 ms | 17.6 | 8.1 | 1.08 |
| sieve | 6.7 ms | 6.1 | 5.5 | 1.10 |
| nqueens | 75.0 ms | 64.7 | 63.8 | **1.16** |
| binary_trees | 3.7 ms | 3.1 | 3.3 | 1.19 |
| fannkuch | 7.4 ms | 5.4 | 4.2 | 1.37 |

realistic（9 轮）：str_build **2.04**、queue_sim **1.64**、dict_wordfreq 1.15、obj_dispatch 1.10、sort_struct 0.81、rec_memo 0.65。

## 7. 12 基准 Ir（R22 → R23）

| 用例 | R22 | R23 | 变化 |
|---|---|---|---|
| fib | 109,620,211 | **95,521,899** | **−12.86%**（CALL_LEA） |
| nqueens | 194,312,621 | **184,209,461** | **−5.20%**（GUARD_SPEC 默认开 + CALL_LEA） |
| 其余 10 例 | — | — | ±0（asm 逐字节相同） |

realistic：str_build **643.35M（−18.1%）**、queue_sim **405.24M（−7.5%）**、fannkuch 32.16M（优化默认关）。

## 8. 新发现的既有缺陷（预存在，非本轮）

- **静默错值**：未标注形参先收 None 再单态成 int 时 `p is None` 被降级成常量 false → 三路 if/elif/else 恒走 else（基线 build/lead 同样错）→ 下轮立项修。
- `statistics.median(list[unknown])` 命中既有 float 读回缺陷；re 模块「未参与组 group() 返回 ""」缺陷。

## 9. 下一步

1. 修 kind0→2 升级路径 RC 交互，恢复 fannkuch −16.9%（difftest 现有 4 例可当回归）。
2. 修「p is None 常量 false」静默错值（正确性优先）。
3. 真实落后项：fannkuch 1.37、binary_trees 1.19、nqueens 1.16、sieve 1.10、fib 1.08（Ir 反超但误预测主导）。
4. str_build 2.04 / queue_sim 1.64：编译器侧 RC 消除（slot immortal 数据流）与 builder 融合。

# 66 — R25 结果：fasta 1.01、dict_wordfreq 1.04、queue_sim 归因更正（2026-12-10）

> 五路：① `ord(s[i])` 索引融合 + RC mark 消除（fasta Ir **−33.6%**，pin 1.01 反超）；② dict str 快入口形状快照/探测收紧（dict_wordfreq Ir −10.4%，pin 1.04）；③ nqueens：修 R9 遗留「mem-cmp 融合分支不可达」次序 bug（opt-in，默认零变化）+ 码址负结论；④ queue_sim：**更正 R23 误预测归因**（Go 误预测更多却更快；差距在 Ir+IPC），三方向判负 + 下轮目标；⑤ PCH 默认开评估（负结论）+ unity build 不兼容。

## 0. 闸门

- full：suite **804/0**、difftest **734/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 804/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. fasta：`ord(s[i])` 融合 + RC mark 消除（Ir −33.6%，pin 1.01）

- `PYADAMAS_ORD_INDEX`（默认开）：`ord(s[i])` 原先是 IndexLoad(str) + CallRt pa_ord（先造 1 码点 str 再解码）；IR 结构判据（静态基址 str、结果单次使用且紧邻 pa_ord）通过后 ASCII 快路径直接返回字节，负下标/越界/非 ASCII 走慢路径**原序**。
- `PYADAMAS_RC_MARK_ELIDE`（默认开）：R24 删掉 immortal 值的 rc_temp 后，mark/cleanup 常是空操作 → 同块配对整对删除（区间内有 RcTemp*/TempTake 即放弃；踩坑：本块使用计数会误删被另一块 handler cleanup 使用的 mark → 改全函数计数，326/536_contextlib 回归钉）。
- 实测：fasta Ir **5,005,703 → 3,325,703（−33.56%）**，Bc −24.6%；pin 同轮 A/B **0.83~0.86**，官方 pin 表 **pa/Go 1.06→1.01**（反超 Go）。其余 17 基准 asm/Ir 逐字节不变。

## 2. dict：str 快入口形状快照 / 探测收紧（dict_wordfreq Ir −10.4%，pin 1.04）

- 形状快照 `d->flags`：原每次现场判 5 个形状字段（占 `pa_dict_bump_str` Ir 15%）→ 一次 `testb`。
- str 快探测：命中先比指针身份再比长度/内容；不读 entry hash（8 位标签把误命中压到 1/256）；chash 懒算内联并写回；小表 reindex 32→64（16 键表探测 2.0→1.2）。
- 实测：dict_wordfreq **1,079.31M → 967.20M（−10.39%）**（bump_str 368.3→262.7M，76.7→54.7 Ir/次）；classic wordfreq **−3.98%**；**pin dict_wordfreq 1.15→1.04**（173.0 vs Go 166.8ms）。
- **obj_dispatch 负结论**：1.515G Ir 全在 main 内联代码（仅 100 次分配），22 Ir/迭代 = vcall 守卫 6 + 冗余 vreg spill 3（`mov %rax,232(%rsp)` 紧接两次 reload）+ 循环头搬运 2 + 其余 11 → 改善必须动 `src/backend`（存槽-取槽转发 peephole / 单态内联缓存，估 −25~30% Ir）。

## 3. nqueens：R9 遗留 bug 修复（opt-in）+ 热循环定量

- **R9 起的 latent bug**：`can_fuse_index_load_cmp_mem` 排在 FWD_TEMP(1) 之后，而后者判据是其超集 ⇒ mem-cmp 融合分支自 R9 起**不可达**。对调次序后 nqueens 三个检查点各少一条 mov。
- opt-in（`PYADAMAS_IDX_MEMCMP`）实测 nqueens Ir **184.21M → 169.52M（−7.97%）**；但 pin 墙钟 **+12.7%**（热尾块/回边从 0x5b22 前移到 0x5b19，回边 jl 正落 32B 边界；手工恢复同地址后仍 +2.8%）→ **默认关**，默认产物与基线逐字节相同。
- 定量（184.21M，place_ng 842k 次/10.1M 迭代）：条件+数组读 48.2%（三检查 5/8/9 条，首检查 91.6% 迭代即失败）、for 开销 13.3%、6 条存储路径 8.4%、ILV 守卫 7.8%、prologue/epilogue 10.7%。
- **与 Go 的差距不在 Ir**（Go 191.2M 却快 15%）：Go 把 3 个 slice data 指针常驻 callee-saved，pa 每次访问重载「基址槽→data 指针」两级依赖链；热循环横跨 4 个 64B 行、失败分支跳 200+ 字节。
- 结论：**nqueens 任何 Ir 削减必须先控制热循环尾块/回边地址**；下轮两个方向：① data 指针提升进 callee-saved（预估 −15~20% Ir，需布局配套）；② 热循环尾块 64B 对齐作为布局规则再 A/B。

## 4. queue_sim：误预测归因更正（R23 结论作废）

- 基线：Ir 409.46M、Branches 68.56M、Mispredicts **3.63M(5.3%)**；pin pa/Go **1.68**。
- **关键反证**：同机 Go 版 **301.1M Ir / 52.8M 分支 / 5.67M 误预测(10.8%)**——误预测比 pa 多 56% 却快 1.68× → **R23「queue_sim 是误预测瓶颈」归因不成立**，差距是 **Ir(+36%) + IPC**。
- 三方向判负：① 热块下沉（then 块移出热循环）asm 级 −2.2% 墙钟但频率模型无法判定方向（真实 taken 数几乎持平），回退；② 按 3 残类拆分外层循环 → 手写等价源码 **+211%**（体复制破坏内联/RA）；③ 内层 slot 直通 −1%（噪声）但纯 Ir −13.2M（−3.2%）值得做。
- 下轮证据清单：① `t%3` 判定的 2 个 10B `movabs` 循环不变量提到循环外（−10.4M Ir，−2.5%）；② ITUPLE 释放快路径 39 Ir/元组收紧；③ ITUPLE `rc_index` 不撤销（1.74M 次）；④ `pa_list_self_suffix` 入口固定成本（59.6 Ir/次）。

## 5. 编译速度：PCH 默认开评估（负结论）

- `target_precompile_headers` 自动失效**成立**（405 条 ninja 依赖，改头自动重建），但 clean J=8 仅 **−0.5%**（C++ TU CPU −12.3% 被 PCH 串行窗口吃掉）：**R22 移除的 86 条独立 C 边正是过去掩盖 PCH 窗口的工作** → R21 的 −3.3/−4.9% 不复现。
- std-only PCH：**+6.0%**（纯亏）。J=5 −1.2%（负载敏感）。增量：touch 单 .cpp −13%、touch PCH 项目头 **+10.1%**。
- **ccache 与 PCH 不兼容**：用 PCH 的 TU 默认 uncacheable（`could_not_use_precompiled_header`），需 `CCACHE_SLOPPINESS=time_macros` 才恢复；默认开会显著伤害 warm-cache 重建 → **不默认开、不引入回退开关**。
- unity build：默认配置 284 error（cdecl `struct Tok` vs `common/token.h` `enum class Tok`），排除 cdecl 后仍有匿名命名空间重定义 → **源码结构暂不兼容**（只加了条件性 `SKIP_UNITY_BUILD_INCLUSION`，默认零变化）。

## 6. 12 基准 pin-min（R25 收尾，15 轮，loadavg 3.9）

| 用例 | PyAdamas | Go | C++ | pa/Go | R24→R25 |
|---|---|---|---|---|---|
| mandelbrot | 11.5 ms | 17.6 | 15.7 | **0.65** | = |
| wordfreq | 16.1 ms | 22.1 | 18.1 | **0.73** | 0.74（Ir −4.0%） |
| nbody | 8.2 ms | 10.9 | 8.8 | **0.75** | = |
| spectral_norm | 13.5 ms | 16.1 | 14.3 | **0.84** | = |
| matmul | 4.2 ms | 5.0 | 4.9 | **0.84** | = |
| collatz | 13.7 ms | 15.9 | 13.0 | **0.86** | = |
| sieve | 5.8 ms | 6.5 | 5.8 | **0.90** | = |
| fasta | 3.4 ms | 3.3 | 3.5 | **1.01** | 1.06 → **1.01** |
| fib | 19.0 ms | 17.5 | 8.1 | 1.09 | = |
| fannkuch | 6.4 ms | 5.7 | 3.7 | 1.11 | = |
| binary_trees | 3.4 ms | 3.0 | 3.0 | 1.13 | = |
| nqueens | 75.9 ms | 64.8 | 63.8 | 1.17 | = |

realistic（11 轮）：**dict_wordfreq 1.04**（1.15→1.04）、obj_dispatch 1.09、queue_sim 1.70、str_build 1.88、sort_struct 0.81、rec_memo 0.65。

## 7. Ir 变化（R24 → R25）

| 用例 | R24 | R25 | 变化 |
|---|---|---|---|
| fasta | 5,004,068 | **3,325,703** | **−33.56%**（ord 融合 + RC mark 消除） |
| wordfreq | 79.60M | **76.54M** | **−3.98%**（dict 快入口） |
| dict_wordfreq | 1,099.5M | **967.2M** | **−10.39%**（dict 快入口） |
| nqueens | 184.21M | 184.21M（默认）/ **169.52M**（opt-in） | opt-in −7.97% 但不默认 |
| 其余 | — | — | ±0（asm 逐字节） |

## 8. 下一步

1. **queue_sim 1.70**：按 §4 证据清单做（t%3 不变量外提 −2.5%、ITUPLE 释放/索引 −4%、self_suffix 入口）。
2. **nqueens 1.17**：data 指针提升进 callee-saved（−15~20% Ir）+ 热循环尾块/回边地址稳定化后 A/B。
3. **obj_dispatch 1.09**：backend 存槽-取槽转发 peephole + 单态内联缓存（估 −25~30% Ir）。
4. str_build 1.88 剩余：join/append 运行时 RC（需跨函数所有权/借用融合）。

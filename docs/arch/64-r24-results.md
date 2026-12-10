# 64 — R24 结果：正确性 P0 修复、binary_trees 1.10、sieve 0.91、fannkuch 1.09、str_build 1.87（2026-12-10）

> 五路：① **正确性 P0**：未标注形参 `p is None` 被单态折成常量 false（静默错值，基线也错）→ 修；② kind0→2 升级 RC 修复（借用表过度释放根因）→ fannkuch Ir −17.3%、默认开；③ 小类实例 slab 池 → binary_trees Ir −21%；④ 列表大块 2MiB 对齐 + THP → sieve 墙钟 −17%；⑤ immortal 槽 RC 消除 → str_build Ir −11.8%。

## 0. 闸门

- full：suite **804/0**、difftest **734/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 804/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. 正确性 P0：未标注形参的 None 观测事实（静默错值修复）

- 复现：未标注形参先传 None 再单态成 int 时 `p is None` 被降级成常量 false → 三路 if/elif/else 恒走 else。新用例基线 **11 行错值**。
- 修法：`Param.none_ev` 记录 None 观测证据（显式 None / Optional / 含 None 的联合实参 / 用到 None 默认值）；有证据时已单态的数值形参退回 unknown 并 `sig_dirty` 重查；函数值合流 `sig_aliases` 镜像证据；容器元素版同一坑（保外壳、元素退 unknown）；`ty_num_none_ambiguous()` 供 typecheck 与 lower 的 `is None` 折叠共用一份判据。
- 实测：新用例与 CPython **逐字节一致**（-O0..-O3 同结果）；suite 804/0、difftest 734/0；12 基准 asm/IR 与基线逐字节相同（零产物变化）。
- 残留限制：动态通道 None/0 同形（unknown 变量口径），彻底解决需 None 独立表示（nanbox 分期）。

## 2. kind0→2 升级 RC 修复（fannkuch Ir −17.3%，默认开）

- **根因**（对象级证据）：zip_longest 的**借用表**（kind0 `pa_list_new(0,0)`，不 retain 子表）被 `append(child, heap=2)` 探针命中而升级为 kind2，随后按 owning 销毁 → 对已释放子表再 dec。tracked 模式靠索引摘除掩盖了过度释放；untracked 池化释放不摘索引 → 陈旧登记使探针 TRUE。
- 修法：① `import_native_iter.cpp` pack_seqs 的 `ListAppend heap=2→0`（kind==heap 跳过升级，cpy 打包表同口径）；② untracked 释放路径配对撤销 `rc_index`（dec_slow 快/通用尾、heap_slice_fast 批量、gc_phase_dec；批量热循环 index-on 交回 dec_slow 避免寄存器回归）；③ `pa_rc_track` 先摘旧索引再 rc_link。
- 实测：fannkuch Ir **32.42M → 26.82M（−17.26%）**；12 基准其余 ±0.07%；pin 8.60→8.03ms（−6.6%）；R23 的 4 例 difftest 转 0 不一致。

## 3. 小类实例 slab 池（binary_trees Ir −21%）

- glibc malloc/free 一对占 binary_trees Ir 23%；实例分配点形状固定（kind=INSTANCE、payload 8B 倍数、dtor/release 在类元数据）。按 payload 8..128B/8B 分 16 档 freelist，空时一次 malloc 取 64 块；stride 16B 对齐保 rc_index 页位图槽前提；归还点 dec_slow 尾 + gc_free_body；ASan/分配器调试版编译期关闭。
- 实测：binary_trees Ir **6.075M → 4.799M（−21.01%）**，malloc/free 族退出 hot 榜；pin A/B **0.925（−7.5%）**，pa/Go 1.152→1.065。其余基准 ≤0.002%。

## 4. 列表大块 2MiB 对齐 + THP（sieve 墙钟 −17%）

- 根因：R14 只对 malloc 块「内区间」madvise，而 malloc 块几乎不可能 2MiB 对齐 → THP 不生效（4MiB 缓冲 minflt 仍 1044）。
- 修法：≥2MiB 列表大块 `aligned_alloc(2MiB, 向上取整)` + `MADV_HUGEPAGE`；对齐块不可 realloc → grow 改「新分配+拷贝+归还」；huge 关时仍走原 realloc；分配失败回退 malloc+内区间 hint。
- 实测：sieve minflt **1216→240**、wait4 CPU-min **6.61→4.68ms（−29%）**；pin pa/Go **1.06→0.89**；12 基准 asm 逐字节相同。

## 5. immortal 槽 RC 消除（str_build Ir −11.8%，pin 1.87）

- runtime：星平面（≥0x10000）单码点串也永久驻留（开放寻址哈希、惰性扩容）→ `str[i]` 结果全码点空间恒 immortal。
- 新 opt pass `rc_immortal_elide`（默认开 `PYADAMAS_RC_IMMORTAL`）：must 数据流证明 vreg/槽恒为 immortal 或 NULL 后删 inc/dec/temp；静态源=单字节 ASCII 字面量/0 常量/Mov/str 绑定 IndexLoad；槽=`ir_is_heap` 序言恒清零 + StoreSlot must 交集；带 setjmp/LP/生成器整函数跳过。
- 实测：str_build Ir **645.07M → 569.30M（−11.75%）**（transform_2 235.69→164.54M，−30.2%）；fasta **−4.58%**；其余 12 基准 Δ≈0；pin str_build **87.2→79.4ms**，**pa/Go 2.02→1.87**。
- 踩坑并修：`DictTryGet` 由运行时经 slot 指针直写帧槽 → 初版误当「恒 0」导致 7 例 RC 错；现任何带槽号 idx 的 CallRt 一律清惰性。

## 6. 12 基准 pin-min（R24 收尾，15 轮，loadavg 3.8）

| 用例 | PyAdamas | Go | C++ | pa/Go | R23→R24 |
|---|---|---|---|---|---|
| mandelbrot | 11.5 ms | 17.6 | 15.8 | **0.65** | = |
| wordfreq | 16.6 ms | 22.3 | 18.2 | **0.74** | = |
| nbody | 8.2 ms | 10.9 | 8.8 | **0.76** | = |
| spectral_norm | 13.6 ms | 16.0 | 14.9 | **0.85** | = |
| collatz | 13.8 ms | 16.0 | 13.0 | **0.86** | = |
| matmul | 4.1 ms | 4.8 | 4.8 | **0.86** | 0.84 |
| sieve | 5.9 ms | 6.4 | 5.8 | **0.91** | 1.10 → **0.91** |
| fasta | 3.4 ms | 3.2 | 2.7 | 1.06 | 1.03 |
| fib | 19.1 ms | 17.5 | 8.1 | 1.09 | 1.08 |
| fannkuch | 6.3 ms | 5.8 | 4.2 | **1.09** | 1.37 → **1.09** |
| binary_trees | 3.4 ms | 3.1 | 3.2 | **1.10** | 1.19 → **1.10** |
| nqueens | 75.9 ms | 64.8 | 63.5 | 1.17 | 1.16 |

realistic（11 轮）：**str_build 1.87**（2.04→1.87）、queue_sim 1.70、dict_wordfreq 1.15、obj_dispatch 1.09、sort_struct 0.81、rec_memo 0.65。

## 7. Ir 变化（R23 → R24）

| 用例 | R23 | R24 | 变化 |
|---|---|---|---|
| binary_trees | 6,074,914 | **4,799,000** | **−21.0%**（实例 slab 池） |
| fannkuch | 32,156,179 | **26,824,772** | **−17.3%**（kind0→2 修复） |
| fasta | 5,282,219 | **5,004,068** | **−4.6%**（immortal RC 消除） |
| str_build | 645.07M | **569.30M** | **−11.8%**（immortal RC 消除） |
| 其余 | — | — | ±0.07% |

## 8. 下一步

1. 12 基准唯一 >1.1 的：nqueens **1.17**（Ir 184.2M；布局/守卫/递归固定开销）。
2. 1.06~1.10 收尾：fib（Ir 已反超 Go 但误预测主导）、fasta、binary_trees、fannkuch、sieve。
3. realistic：queue_sim 1.70（误预测/模拟自身）、dict_wordfreq 1.15、obj_dispatch 1.09。
4. 动态通道 None/0 同形（None 独立表示，nanbox 分期）。
5. ITUPLE 元组的索引登记不撤销（既有口径，queue_sim 1.7M 次释放可再省）。

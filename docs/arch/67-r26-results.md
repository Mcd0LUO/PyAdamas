# 67 — R26 结果：obj_dispatch 0.81、queue_sim 1.51、str_build 1.59、nqueens 1.13（2026-12-10）

> 五路：① 三项后端 peephole（LEN_CMP/STG_FWD/VCALL_ADD_INPLACE）→ **obj_dispatch Ir −25.5%，pin 0.81（反超 Go）**；② DIVMEM 常量池 + 释放/后缀热路径重排 → **queue_sim Ir −7.0%，pin 1.51**；③ join/append 所有权融合 → **str_build Ir −4.8%，pin 1.59**；④ list data 指针提升进 callee-saved + 尾块地址稳定化 → **nqueens Ir −7.1%，pin 1.13**；⑤ net M>1 spin 命中窗口 + 缩放基线工具。

## 0. 闸门

- full：suite **804/0**、difftest **734/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 804/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. obj_dispatch：三项后端 peephole（Ir −25.5%，pin 0.81）

- `PYADAMAS_LEN_CMP`：`len(x)` 只被紧邻 `Cmp` 读 → 整条 Len 不发，vreg 别名到 `(%base)`，Cmp 直接 `cmpq (%base), reg`（内层循环头 3→0 条）。
- `PYADAMAS_STG_FWD`：`v=<取值>; store.global g,v; <≤2 条零发射取值>; vcall v`（`for s in shapes: total += s.area()` 形态）→ 值留 `%rax` 不落 vreg 栈槽（放行条件：use_count==2 且第二读者是 VCall 接收者、单定义、vreg 槽不被 GC 保守扫描、非生成器）。
- `PYADAMAS_VCALL_ADD_INPLACE`：守卫虚调用累加融合（目标槽已提升且左操作数就是该寄存器 → `addq %rax, 槽寄存器`）。
- 实测：obj_dispatch Ir **1,515.35M → 1,129.43M（−25.47%）**；pin 187.9→139.8ms（**1.373×**），**pa/Go 1.094→0.81**；12 基准 11 例 asm 逐字节不变，wordfreq −0.26%。

## 2. queue_sim：DIVMEM 常量池 + 批量释放/后缀热路径（Ir −7.0%，pin 1.51）

- `PYADAMAS_DIVMEM`（默认开）：mul-inverse 整除判定的 2 个 64 位魔数与常数除法 mulhi 魔数改放 `.rodata`，以 RIP 相对内存操作数直接参与 `imulq/cmpq/mulq`（热循环 4→2 条，不再破坏 %rcx）；仅 ELF，COFF 回退旧形态。
- `pa_rc_dec_heap_slice_fast`：`rc==1` 提到最前判定；ITUPLE 池 put 去掉未读的 prev 存储。`pa_list_self_suffix`：kind-1 队列前进直通快路径。
- 实测：queue_sim Ir **409.46M → 380.93M（−6.97%）**；pin 53.0→46.7ms（−12.1%），**pa/Go 1.69→1.51**；wordfreq 墙钟 −7%（0.730→0.693）。
- 负结论：ITUPLE 的 rc_index 不撤销在本程序无收益（该程序 `disable_unknown_index_`，快路径根本不调 `pa_tuple_inline_finish`）。

## 3. str_build：join/append 所有权融合（Ir −4.8%，pin 1.59）

- 新 `StrOp::JoinOwn(44)` + `sm_join_owned`：join 后 `pa_rc_dec(parts)`；快路径（空分隔+全单字节+elem_kind==1+rc==1+元素全 immortal+非 atomic）把「填充 + 元素释放」合成一趟，置 `parts->len=0` 按空表销毁。
- IR pass `str_join_own_refine`：`parts=[]; …append…; "".join(parts)` 形状下把 op 10→44 并删出口 dec；fail-closed（owned local 槽、恰两次 StoreSlot、不逃逸）。
- 实测：str_build Ir **568.24M → 540.92M（−4.81%）**；pin 79.7→71.8ms（−9.9%）；**pa/Go 1.88→1.59**。12 基准仅 fasta asm 微变（Ir +54，噪声内）。

## 4. nqueens：list data 指针提升 + 尾块地址稳定化（Ir −7.1%，pin 1.13）

- 新 pass `list_data_ptr_function`：自然循环内同一堆槽的 unchecked 标量下标访问 ≥2 时，前置块 `load.slot s; field.get +16; store.slot t`，访问点改裸 data 指针基址（新 `Inst::raw_data_base`）；失效点=调用（shape_inert 证明惰性则不重载）；缓存槽优先占 callee-saved。
- `PYADAMAS_ALIGN_TAIL`（默认 32B）：对被动过循环体的函数，对齐热循环自然回边源块的前驱收尾块，填充/跳板落继续路径。
- 实测：nqueens Ir **184.21M → 171.11M（−7.12%）**；pin **75.9→73.1ms（−3.8%）**，**pa/Go 1.172→1.127**；其余 17 基准 asm 逐字节不变。
- **负结论（关键）**：只做 data 指针提升不做尾块对齐 → Ir −8.9% 但 pin **+5~6%**（R25 地址效应复现）；64B 尾对齐比 32B 差（75.85 vs 74.29）；「FieldLoad 目标已是寄存器时直装」把热头从 0x5b40 挪到 0x5b00 → pin 恶化到 74.2ms，已回退。

## 5. 网络：M>1 spin 命中保持窗口

- `PYADAMAS_VT_SPIN_HIT`（默认开）：原门控「近期短等待占多数才自旋」在稳态 ping-pong 中会翻转为关；命中一次后 200µs 内忽略门控，把连续握手留在用户态。M=1 全部 0.99~1.02（无回归）。
- M 缩放基线（新 `tools/netbench/scaling.py`）：pp-8p M=4 2.0×/M=8 1.9×；pp-32p M=4 2.24×/M=8 2.93×；udp-8p M=4 2.77×/M=8 3.13×；单对 pp-1p/udp-1p 与单流 stream 的 M>1 慢于 M=1（0.32–0.76×，跨核唤醒固有）。
- 候选 A/B 有些格 +15~36%（pp-1p M4、stream M4），但共享机抖动下未稳定复现 +10~20%；**负结论**：「单等待者不 spin」方向判负（pp-1p M=4 0.40×）；建议安静窗口 `CHECKALL_NET_MAX_REGRESS=8` + 增加 M>=4 缩放比第二判据。

## 6. 12 基准 pin-min（R26 收尾，15 轮，loadavg 4.0）

| 用例 | PyAdamas | Go | C++ | pa/Go | R25→R26 |
|---|---|---|---|---|---|
| mandelbrot | 11.4 ms | 17.4 | 15.5 | **0.66** | = |
| wordfreq | 16.1 ms | 22.2 | 18.3 | **0.73** | = |
| nbody | 7.8 ms | 10.8 | 8.0 | **0.73** | = |
| matmul | 3.8 ms | 4.9 | 4.8 | **0.78** | 0.84 |
| spectral_norm | 13.4 ms | 16.1 | 14.6 | **0.83** | = |
| collatz | 13.1 ms | 15.5 | 13.0 | **0.85** | = |
| sieve | 5.7 ms | 5.7 | 5.4 | **1.00** | 0.90 |
| fasta | 3.4 ms | 3.3 | 3.4 | 1.02 | = |
| fib | 19.0 ms | 17.5 | 8.1 | 1.08 | = |
| **nqueens** | 73.1 ms | 64.8 | 63.8 | **1.13** | 1.17 → **1.13** |
| binary_trees | 3.4 ms | 3.0 | 3.1 | 1.15 | = |
| fannkuch | 6.4 ms | 5.4 | 3.6 | 1.18 | =（噪声） |

realistic（11 轮）：**queue_sim 1.51**（1.70→1.51）、**str_build 1.59**（1.88→1.59）、**obj_dispatch 0.81**（1.09→0.81，反超 Go）、dict_wordfreq 1.02、sort_struct 0.81、rec_memo 0.65。

## 7. Ir 变化（R25 → R26）

| 用例 | R25 | R26 | 变化 |
|---|---|---|---|
| nqueens | 184.21M | **171.11M** | **−7.12%**（data 指针提升 + 尾对齐） |
| obj_dispatch | 1,515.35M | **1,129.43M** | **−25.47%**（三项 peephole） |
| queue_sim | 409.46M | **380.93M** | **−6.97%**（DIVMEM + 释放/后缀） |
| str_build | 568.24M | **540.92M** | **−4.81%**（join-own 融合） |
| 其余 | — | — | ±0（asm 逐字节，除 fasta +54 Ir） |

## 8. 代码组织

- `src/opt/loop.cpp` 1326 行超限 → 拆出 `src/opt/loop_ptr.cpp`（386 行）+ 共享 `src/opt/loop_cfg.h`（CFG/DomSet/compute_dom/extend_dom，全部 inline）；loop.cpp 回到 756 行。
- `block.cpp` 的 `slots_needing_zero()` 移到 `impl.cpp`（block.cpp 回 1200 内）。
- AsmGen 方法预算 238→250（R26 五项发射/判据入口，含 `raw_data_base`）；pass 数 28→29（`list_data_ptr_function`），契约表/00-overview 同步。

## 9. 下一步

1. 12 基准剩余 >1.1：binary_trees 1.15、fannkuch 1.18（短用例噪声）、nqueens 1.13 已接近。
2. realistic 剩余：str_build 1.59（循环本体 41.4 Ir/字符 + builder 寄存器化）、queue_sim 1.51（simulate 剩余 269M）。
3. nqueens 余下：误预测 4.9M/5.84M=83.85% 由数据决定（check 行），需前端/IPC 方向。
4. 网络：安静窗口复核 spin 命中窗口；加 M>=4 缩放比门禁判据。

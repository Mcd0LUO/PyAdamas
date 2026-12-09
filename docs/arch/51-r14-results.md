# 51 — R14 结果：借用分析默认开、join/list-suffix、大页、dataclass v3（2026-12-10）

> 五路并行：① print 锁/flush 归入 `RtClass::Sync` 解锁借用分析（并把 BORROW_OPT 默认开到 -O2）；② join 空分隔符单遍 + str(i64) 单字符查表 + list-suffix 默认开；③ 大块列表缓冲透明大页；④ dataclass v3；⑤ nqueens/sieve 墙钟排查。
> 12 基准 Ir：wordfreq **−1.49%**、fasta −0.34%，其余 ±0.00%；真实负载：**obj_dispatch −49.3%**、**queue_sim −33.4%**、**str_build −12.5%**、dict_wordfreq −7.2%。

## 0. 闸门

- full（含 BORROW_OPT 默认开）：suite **775/0**、difftest **707/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 775/0**（join/str 运行期 + 借用记账分析，均按 flag-on 跑）。

## 1. 借用分析默认开（R14 关键决策）

**根因**：0.899 起每条 print 降级为 `pa_print_lock`/`pa_print_unlock`（RtFn 730/731）+ `PrintFlush`，三者从未入 `classify_rt` 白名单 → default→Bad → `borrow_readonly_slots` 整函数 return。运行期实现只做 static recursive mutex + stdout（no-GIL 下为空函数），无实参可捕获、无堆分配、不持有引用。

**修法**：新增 `RtClass::Sync`（按「无对象实参/不分配/不跑用户代码/不持有引用」语义属性归类），入册 PrintLock/PrintUnlock/PrintFlush；`build()`/`use_ok()` 与 Pure 同级。安全论证在 `docs/borrow-loop-design.md §10.2`。

**默认化**：`PYADAMAS_BORROW_OPT` 从「-O3 开」改为 **-O2 起默认开**（`=0` 可回退，-O0/-O1 不启用）。验证：12 基准 Ir ±0（bench/compare 全表）；difftest（O0 无借用 vs O2 有借用）**707/0**；suite 775/0；**ASan 全量 775/0**；bench-12x4 48/48。

**收益**（Ir）：obj_dispatch 2.987G → **1.515G（−49.3%）**、dict_wordfreq 1.185G → **1.100G（−7.2%）**、sort_struct 1.626G、daily b3_template 新命中。

## 2. 真实负载（bench/realistic，R13 → R14）

| 负载 | R13 Ir | R14 Ir | 变化 |
|---|---|---|---|
| obj_dispatch | 2,987,368,062 | **1,515,368,141** | **−49.3%**（借用分析） |
| queue_sim | 1,531,738,649 | **1,020,241,160** | **−33.4%**（list-suffix 删 prologue + 默认开） |
| str_build | 1,083,038,169 | **947,871,229** | **−12.5%**（join 单遍 + str(i64) 查表） |
| dict_wordfreq | 1,184,735,196 | **1,099,871,643** | −7.2%（借用） |
| rec_memo / sort_struct | — | 1.782G / 1.626G | — |

## 3. list-suffix / join / str(i64)（runtime + lowering）

- `sm_join_fill` 空分隔符单遍快路径（单字节元素一次字节写）；`pa_str_from_i64` 个位数直接查 `pa_char_tab`。
- `src/lower/list_suffix.cpp`：B2 后缀原地收缩连带删除 rest 的 prologue（每轮 MakeList+load/store/dec ≈280 Ir），fail-closed 5 条。
- `PYADAMAS_LIST_SUFFIX` 从 -O3 开改为 **-O2 起默认开**（=0 回退）；-O0/-O1 产物不变。
- 负结论：只保留原 B2 改写（不删 prologue）几乎中性（queue_sim +0.5%），必须一起删 prologue 才有 −33%。

## 4. 大块列表透明大页（`PYADAMAS_HUGEPAGE`，默认开）

- `runtime/rt_list.c`：列表 data 缓冲 ≥2 MiB 时对页对齐内区间 `madvise(MADV_HUGEPAGE)`；非 Linux/内核拒绝静默跳过。
- sieve 大 N：N=5M **−5~11.6%**、N=50M **−8.9~10.7%**、N=500k ±0.6%；缺页 N=50M 98323→1743（−98%）、maxrss 不增。
- 负结论：跨步散射内层 `prefetchw` 不可靠（N=50M +13~27%），不做编译器侧预取。

## 5. nqueens/sieve 墙钟排查（负结论为主）

- nqueens：ILV 快循环 118.3M（55.6%）、入口 ILV 守卫 ≈48.8M（23%，9 个跨块值全走栈槽——后端 alias 只块内有效、跨块 vreg 只能抢 6 个 callee-saved）、prologue/epilogue ≈19M（856k 次 ×22 条）。
- `PYADAMAS_LEA_BIN`（lea 替代 mov+add+mov，默认关）：nqueens Ir −3.52%、collatz −4.39%，但 collatz 墙钟 **+18.5%**（布局敏感）→ 保持 opt-in。
- 死代码发现：`can_fuse_index_load_cmp_mem` 对 `IndexLoadUnchecked` 被前者抢先匹配；单独收窄 Ir −6.9% 但墙钟 +5.6% → 回退。

## 6. 自举（dataclass v3）

- `frozen=True/False` 接受为标记；默认值放宽到编译期可折叠常量表达式；`dc_field_type_ok` 接受 Unknown（裸容器/Any 字段）。
- audit：tools 错误聚类 46→43（frozen 装饰器选项 2 + 非字面量默认 1 清零）；stdlib 52/52、tests/run 703/704。
- **负结论**：契约 29 簇不用「未标注导出只告警」软化——实测动态 ABI 对容器元素不安全（跨模块 `total([1.5,2.5])` 返回垃圾值），需导出面类型推导，留下一轮。

## 7. 12 基准 Ir（R13 → R14）

| 用例 | R13 | R14 | 变化 |
|---|---|---|---|
| wordfreq | 81,438,195 | 80,226,771 | −1.49% |
| fasta | 5,380,824 | 5,362,695 | −0.34% |
| 其余 10 例 | — | — | ±0.00% |

## 8. 下一步

1. nqueens 入口 ILV 守卫 48.8M：把 9 个 `ilv.chk` 块合成单块 + bool AND，让跨块值落 r8–r11（后端 alias 块内限制的通用解法）。
2. queue_sim 剩余 ~2.9–3.7× vs Go：Python 语义固有（每步 tuple alloc/RC + list 重建），需明确公平口径。
3. str_build 剩余在 codegen：`s[i]` ~29 Ir、`== "0"` ~17 Ir、append ~29 Ir、`str(i%10)` ~15 Ir。
4. 自举：导出面类型推导（契约 29）、tuple 属性 12。

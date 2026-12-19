# 58 — R19 结果：nqueens 守卫链默认开、nbody sqrt 守卫削减、内联元组池修复、自举 9/16（2026-12-10）

> 五路：① nqueens 热循环 64B 对齐 + GUARD_CHAIN 默认开；② nbody sqrt 非负证明省守卫；③ 内联元组 RC size 不变量修复（queue_sim/sort_struct）；④ 自举：`__future__`/startswith(tuple)/decode/非字面量默认/read_text 文本模式；⑤ 编译速度：默认 Release 切 -O2（可回退）。
> Ir：nqueens **−8.3%**、nbody −4.4%、queue_sim **−22.7%**（墙钟 −26.3%）、sort_struct **−34.0%**（墙钟 −20.9%，反超 Go）；tools build **6/16 → 9/16**。

## 0. 闸门

- full（-O2 编译器构建）：suite **790/0**、difftest **720/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 790/0**（1 次并行态 `27_runtime` 时序 flake，单跑通过）。
- net 门禁 PASS（A/B ≤15%、稳定性 120/120）。

## 1. nqueens：热循环 64B 对齐 + GUARD_CHAIN 默认开

- R18 的守卫链融合把 Ir 降 8.7% 但墙钟 +14.6%——诊断确认由代码地址/DSB 决定：GC=0 热循环 @0x4c4（mod64=4）；GC=1 被挪到 0x40d（mod64=13，与前导块共享 32B 行）。
- `PYADAMAS_ALIGN_HOTLOOP`（默认开）：用支配分析求真自然循环头/latch，在**真的发生融合**的函数里把热循环头对齐到 64B；若上一块顺序落入则补 1 条 `jmp` 跳板跨过填充（填充不进执行路径）；fall-through 本身是自然回边则放弃对齐。
- 实测（pin-min）：基线 79.6→**77.5ms（−2.6%）**；GUARD_CHAIN=1 未对齐时 91.0ms。Ir 194.31M（−8.3%）。
- 默认翻面依据：ALIGN_HOTLOOP 只对融合函数生效，其余 11 个 12 基准产物逐字节不变；`=0` 逐字节回退。负结论：无条件对所有循环头对齐对 collatz 是 −25% 墙钟（地址效应不可盲赌）。

## 2. nbody：sqrt 非负证明（`PYADAMAS_VECT_SQRTNONNEG`，默认开）

- 2-lane 向量体里 `math.sqrt` 的负数/NaN 守卫 7 条，只为保标量 ValueError 语义。新增体块内非负证明（`x*x` 符号位恒 0；`a+b` 两非负和也非负），命中即整段省守卫；非负/NaN 输入下 `sqrtpd`/`sqrtsd` 逐位一致。
- 实测：nbody Ir **48,013,001 → 45,913,019（−4.37%）**；逐指令：vec 体 102→95/2 pair、odd 尾 96→89，20 处守卫消失。剩余构成：成对体已 55.8 Ir/pair vs C++ 53（+5%），差距全在守卫/尾/posupd 固定开销。
- 负结论：coef==7 gather 改 4-lane 无收益；IV 常量折 dj 不安全（标量回退重入）；AccStore 常驻累加器寄存器不够。

## 3. 内联元组 RC size 不变量修复（无开关）

- **根因**：`gen_tuple_inline` 手写 RC 头时 `h->size` 写 0.695 之前的块总长 **176**；运行时 `rc_alloc_core` 对同种 8 槽内联块记 payload=**112**。`pa_rc_dec_slow` 的小元组快释放判据是 `size==112→挂回 list_inline_pool`，于是内联路元组永不回池、每次 `list_destroy+free`，约一半小元组每次 malloc+free。
- 修 `inline_containers.cpp` 176→112（含理由注释）+ 3 处过期注释；新钉子 `tuple_inline_pool.py`。
- 实测：**queue_sim Ir 1,022,658,659 → 791,046,622（−22.65%，malloc 870,093→6 次）**，墙钟 121.3→89.5ms（−26.3%）；**sort_struct Ir 1,624,088,536 → 1,071,375,378（−34.03%）**，墙钟 353.7→279.7ms（−20.9%），**pa/Go 1.00→0.79 反超**。
- realistic vs Go：sort_struct **0.79**、rec_memo 0.61、obj_dispatch 1.09、dict_wordfreq 1.11、queue_sim 2.79（原 3.79）、str_build 2.20。

## 4. 自举：tools build 6/16 → 9/16

- `__future__` no-op 模块；`str/bytes.startswith/endswith(tuple)`（typecheck 校验元组元素 + 新 StrOp 42/43 + 运行期 sm_affix_any，空元组 False、空串恒真）；`str.decode()` 降级补齐；非字面量默认值（模块级容器全局名，调用点 LoadGlobal 填充）；`Path.read_text` 完整文本模式（UTF-8 严格校验、errors=strict/replace/ignore 运行期生效、CRLF/CR→\n），顺带修 `rt_file.c` 二次 append 越界写与尾 CR 丢换行两个既有 bug。
- 实测：tools build **9/16**（+check_docs_links、check_pass_order、check_doc_numbers）；tools check 16/16；stdlib 53/53；suite 789/0、ASan 789/0、difftest 719/0。
- 剩余 7 个工具缺口：`json.dump ensure_ascii`（audit_dict_writes）、`dataclasses.asdict`（gen/check_config_registry，一石二鸟）、嵌套 dict 推断（rebench）、`str.count(sub,start,end)`（check_str_ops）、`in` on unknown（tu_time_report）。

## 5. 编译速度：默认 Release 切 -O2（`-DPYADAMAS_RELEASE_O3=ON` 回退）

- 实测（同窗口配对，ccache/PCH 关）：clean build J=8 墙钟 **−6.3%**、C++ TU CPU **−8.8%**；J=5 墙钟 −7.7%、CPU −8.9%；编译器吞吐中性（12 基准 `asm -O2` 中位 −2.0%、`build --rebuild` −2.6%；生成 asm/输出 12/12 逐字节相同）。
- `-g` 数据：去掉后编译墙钟 **−27.6%**、体积 309MB→11MB、链接 −3.7s（用户程序 DWARF 由 codegen 发，`-g` 只服务编译器自身调试；是否去掉待定）。
- 落地：`CMakeLists.txt` 默认 `CMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG`（仅当用户未显式改过时），`-DPYADAMAS_RELEASE_O3=ON` 回 R3 行为；默认构建产物（生成的 asm）不变。

## 6. 12 基准 Ir（R18 → R19）

| 用例 | R18 | R19 | 变化 |
|---|---|---|---|
| nqueens | 211,990,267 | **194,310,291** | **−8.31%**（守卫链默认开 + 热循环对齐） |
| nbody | 48,014,798 | **45,914,733** | **−4.37%**（sqrt 非负证明） |
| spectral_norm | 46,392,741 | 46,394,568 | +0.00% |
| 其余 9 例 | — | — | ±0.00% |

## 7. 四语言基准（R19 收尾，`--repeat 7`，loadavg 5.7）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| matmul | 2.4 ms | 7.8 | 6.6 | **0.31** |
| binary_trees | 2.2 ms | 3.6 | 3.7 | **0.61** |
| fasta | 2.0 ms | 5.1 | 4.1 | **0.39** |
| mandelbrot | 15.9 ms | 17.3 | 13.9 | **0.92** |
| nbody | 11.0 ms | 13.4 | 8.0 | **0.82** |
| sieve | 11.4 ms | 11.7 | 10.2 | **0.97** |
| wordfreq | 15.4 ms | 21.7 | 16.7 | **0.71** |
| spectral_norm | 13.2 ms | 24.5 | 25.9 | **0.54** |
| fannkuch | 6.5 ms | 11.8 | 5.4 | **0.55** |
| nqueens | 76.2 ms | 63.7 | 61.9 | 1.20 |
| fib | 24.2 ms | 17.1 | 7.0 | 1.42（Ir 未变；该轮噪声） |
| collatz | 23.9 ms | 16.1 | 11.4 | 1.48（Ir 37.97M；该轮噪声） |

## 8. 下一步

1. queue_sim 2.79×：791M 中 simulate 自身 70.9%、`pa_rc_dec_heap_batch` 9.0%、`pa_list_self_suffix` 7.0%。
2. nbody：position-update 循环 150 vs C++ ~91 Ir/step（−3M 潜在）+ posupd 常量 trip=5 展开。
3. 自举：`dataclasses.asdict`（一石二鸟）与 json 动态路径。
4. 编译速度：是否去掉 `-g`（数据已备：−27.6% 墙钟）。

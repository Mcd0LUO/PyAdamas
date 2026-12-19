# 31 — P10 结果：R2b 收口、R4b 落地、MIR 第三次判负（2026-12-09）

> 三路并行：R2b 默认化评估（附回归修复）、R4b 形状收窄+尾调用、MIR 块级混合发射。
> 前两项**正向落地**；MIR 第三次判负（块级混合会产生**错值**），已回退。

## 0. 闸门（master 合并后）

- full：suite **761/0**、difftest **692/0**、cache_key 26/26、bench-12x4 48/48、check_size、win64、mn_skeleton。
- ASan 全量套件（`PYADAMAS_TEST_ASAN=1`）：**761/0**，并因此发现并修复一个 ASan 构建下的真实错值 bug（见 §2 末）。
- 警告：full 里 `mn_skeleton` 偶发假红（`net_vthread` 20s 超时，单跑/重跑通过），与本轮改动无关。
- flag-on 独立验证：`PYADAMAS_BCE=1` suite/difftest 全绿；`PYADAMAS_INLINE_STRDICT=1` suite/difftest 全绿 + ASan 抽例；`PYADAMAS_MIR=1` suite 全绿、nbody/spectral asm 与默认逐字节相同。

## 1. R2b：评估结论 + 两个回归修复（lead 直接改）

评估报告：[30-bce-default.md](30-bce-default.md)。原实现在两个基准上**反向回归**：

| 用例 | 修前 flag-on Ir | 修后 | 默认 |
|---|---|---|---|
| nbody(N=2000) | 7.93M（−9.1%） | **7.93M（−9.1%）** | 8.72M |
| matmul | 58.4M（**+451%**） | **10.60M（±0）** | 10.60M |
| nqueens | 331M（**+10.5%**） | **299.7M（±0）** | 299.7M |

根因与修法（`src/opt/intloop_bce.cpp`）：
1. 运行期 bound 纯算术循环候选门槛被放宽到 ≥2 → matmul 内层被克隆、挤掉默认向量化（xmm 行 50→3）；恢复 **≥3**。
2. ext 开启后旧 `±1` 分析不再执行 → nqueens 丢掉原有版本化；**ext 失败回退旧分析**。
3. 扩展仅服务「存在 |coeff|>1」的形态（nbody 的 `i*7`）；纯 ±1 交给旧路径。

结论：**仍维持 opt-in**。修后 flag-on 语义全绿、无回归，但 nbody 的 −9.1% Ir 在墙钟上不落地（+0.18%，N=200000 配对），不满足「命中即纯赢」。

## 2. R4b：形状收窄 + 回落尾调用（正向，可默认化候选）

- 形状收窄：只对 `dict[str,int/float/bool]` 与 `set[str]` 换 `_str` 符号；int 键/未注解 `{}`/堆值域保持通用入口。
- 回落尾调用化：守卫提到 prologue 前，命中守卫直接尾 `jmp` 回通用入口；快速命中路径指令数与第一版逐条一致。

实测（callgrind Ir，flag off→on，本轮集成树）：

| 用例 | off | on | Δ |
|---|---|---|---|
| wordfreq | 221.89M | **201.20M** | **−9.3%** |
| dict_wordfreq | 1,441.68M | **1,210.82M** | **−16.0%** |
| rec_memo(dict[int,int]) | 1,816.38M | 1,816.38M | **±0（税归零）** |

墙钟：wordfreq flag-on −0.7%（min-of-9，噪声内）；语义：flag-on suite/difftest 全绿、新用例 off/on/CPython 逐字节一致。
**结论：R4b 已满足「命中即纯赢」**，建议下一轮做默认化（需同时改 main 三态 gating、toolchain_id、registry 默认、cache_key 翻转，并接受 modcache 一次性失效 ≈60s）。

**ASan 套件抓到的 bug（P6 ① 遗留）**：`--asan` 运行时用 `-mstackrealign` 编译，GCC 栈重对齐 prologue 会占用 `%r10` 保存原栈指针，而绑定方法值跳板 `pa_dyn_boundm_tramp` 依赖「入口处 r10 = 闭包」→ ASan 构建下取到垃圾环境（`missing closure environment` 或跳非可执行地址）。修法：跳板改 `__attribute__((naked))`，在**任何 prologue 之前** `movq %r10, %r9; jmp pa_dyn_boundm_body`，C 体用第 6 实参收 env。修后 ASan 全量套件 761/0、`dynattr_method_value` 输出与 CPython 一致；非 ASan 路径不变。

## 3. MIR：第三次判负，块级混合会错值 → 已回退

- 块级混合（`PYADAMAS_MIR_BLOCK`）本意是让含 fallback 的块退回旧发射器、原生块留 MIR。实测：`PYADAMAS_MIR=1 PYADAMAS_MIR_BLOCK=1` 下 suite **3 个用例输出错值**（`511_stdlib2`、`90_functools_final`、`decorator_l2`），difftest 1 个不一致。根因是 MIR 寄存器状态与旧发射器状态在块边界互相污染（非输入输出可见的小偏差，是真实错值）。
- 该 merge 已 `git revert`（`a3d88ff7`），默认与 `PYADAMAS_MIR=1` 路径恢复为「全部门槛回退、asm 与默认逐字节相同」。
- **MIR 三轮结论**：P-A 首版 Ir +44%/+79%；P-A2 门槛把所有热函数挡回（零覆盖）；块级混合零收益且错值。真正的瓶颈是**后端收益丢失**（向量化、热槽提升），不是「缺一个 MIR 层」。
- 建议：把 MIR 实现（约 2000 行 + 3 个开关 + 字段预算占用）**删除**，只保留 [26-mir-design.md](26-mir-design.md) 作为设计记录；需要复活可从 git 历史取。是否删除留待拍板。

## 4. 重跑四语言基准（本轮收尾）

同一 12 用例 × 4 语言（`bench/compare/run_compare.py`），本机 loadavg 5–6，跑了两轮：

| 用例 | PyAdamas/Go | PyAdamas/最快编译实现 | 备注 |
|---|---|---|---|
| matmul | 0.47–0.51 | 0.51–0.68 | 向量化赢 |
| mandelbrot | 0.69–0.40 | 0.75–0.88 | 向量化赢 |
| binary_trees | 0.56–0.99 | 0.62–0.99 | 平/赢 |
| fasta | 0.40–0.87 | 0.63–1.10 | 噪声大 |
| fannkuch | 0.74–1.18 | 1.18–1.66 | 噪声大 |
| collatz | 1.03–1.62 | 1.59–1.63 | 输 |
| sieve | 1.54–0.89 | 1.99–1.09 | 噪声大 |
| wordfreq | 1.22–1.91 | 1.46–1.91 | 输 |
| fib | 1.37–4.21 | 1.54–4.21 | 输 |
| nqueens | 1.50–1.23 | 1.50–1.55 | 输 |
| nbody | 2.13–3.76 | 2.35–3.76 | 输 |
| spectral_norm | 4.21–3.13 | 4.21–3.13 | 输 |

口径与结论：

1. **默认路径本轮没有改动**（所有新能力默认关；spectral_norm 的 callgrind Ir 实测 5,951,722 = P6 时的 5,951,717，逐条相同）→ 基准**不应**有系统性变化。
2. 两轮之间同一用例的比值能差 1.5–2×（nbody 2.35 vs 3.76、fib 1.54 vs 4.21），本机多租户负载下墙钟不可跨轮比较；0.951 的表是安静窗口跑的，不能直接对。
3. 第三轮（loadavg 5.1–5.8，repeat 5，与上面两轮同口径）：`binary_trees` 0.73×、`fasta` 0.59×、`matmul` 0.95×、`fib` 16.3ms vs Go 16.7ms（≈1.0）、`collatz` 1.93×、`nqueens` 1.49×、`sieve` 1.51×、`nbody` 2.53×、`spectral_norm` 3.70×、`wordfreq` 45.5ms（该轮噪声偏大）。
4. 结构结论不变：**matmul/mandelbrot/binary_trees/fasta 已赢**；**nbody/spectral 仍是最慢的两例（2–4× Go）**，与 24 号文档的归因一致（槽位/向量化/边界，而不是容器调用）。
5. 要拿到「优化落地后的比分」，需要先把 R4b（wordfreq）默认化、并做 R3（类型化数组 SIMD，nbody/spectral）——本轮都是 opt-in，不进默认比分。

## 5. 下一步（建议优先级）

1. **R4b 默认化**（已验证纯赢，收益确定）。
2. **R2b 再评估**：nbody 的 Ir −9.1% 未落到墙钟，先查是「克隆后寄存器压力」还是「分支/前端」；不成立就保持 opt-in。
3. **重跑四语言基准**（24 号文档的 12 用例 × 4 语言），确认现阶段对 Go 的位置。
4. 决定 MIR 去留。

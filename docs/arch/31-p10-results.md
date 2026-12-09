# 31 — P10 结果：R2b 收口、R4b 落地、MIR 第三次判负（2026-12-09）

> 三路并行：R2b 默认化评估（附回归修复）、R4b 形状收窄+尾调用、MIR 块级混合发射。
> 前两项**正向落地**；MIR 第三次判负（块级混合会产生**错值**），已回退。

## 0. 闸门（master 合并后）

- full：suite **761/0**、difftest **692/0**、cache_key 26/26、bench-12x4 48/48、check_size、win64、mn_skeleton。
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

墙钟：wordfreq flag-on −0.7%（min-of-9，噪声内）；语义：flag-on suite/difftest 全绿、ASan 抽例 0 错、新用例 off/on/CPython 逐字节一致。
**结论：R4b 已满足「命中即纯赢」**，建议下一轮做默认化（需同时改 main 三态 gating、toolchain_id、registry 默认、cache_key 翻转，并接受 modcache 一次性失效 ≈60s）。

## 3. MIR：第三次判负，块级混合会错值 → 已回退

- 块级混合（`PYADAMAS_MIR_BLOCK`）本意是让含 fallback 的块退回旧发射器、原生块留 MIR。实测：`PYADAMAS_MIR=1 PYADAMAS_MIR_BLOCK=1` 下 suite **3 个用例输出错值**（`511_stdlib2`、`90_functools_final`、`decorator_l2`），difftest 1 个不一致。根因是 MIR 寄存器状态与旧发射器状态在块边界互相污染（非输入输出可见的小偏差，是真实错值）。
- 该 merge 已 `git revert`（`a3d88ff7`），默认与 `PYADAMAS_MIR=1` 路径恢复为「全部门槛回退、asm 与默认逐字节相同」。
- **MIR 三轮结论**：P-A 首版 Ir +44%/+79%；P-A2 门槛把所有热函数挡回（零覆盖）；块级混合零收益且错值。真正的瓶颈是**后端收益丢失**（向量化、热槽提升），不是「缺一个 MIR 层」。
- 建议：把 MIR 实现（约 2000 行 + 3 个开关 + 字段预算占用）**删除**，只保留 [26-mir-design.md](26-mir-design.md) 作为设计记录；需要复活可从 git 历史取。是否删除留待拍板。

## 4. 下一步（建议优先级）

1. **R4b 默认化**（已验证纯赢，收益确定）。
2. **R2b 再评估**：nbody 的 Ir −9.1% 未落到墙钟，先查是「克隆后寄存器压力」还是「分支/前端」；不成立就保持 opt-in。
3. **重跑四语言基准**（24 号文档的 12 用例 × 4 语言），确认现阶段对 Go 的位置。
4. 决定 MIR 去留。

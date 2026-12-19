# 141 — R61 结果：M2 99.3%、M3-VERIFIED、覆盖 315/748（42.1%）、M4 -O2 asm 33.6%（2026-12-12）

> R61 一轮 9 个并行子代理（M2/M3/M4/覆盖/质量债），全部基于 `a38d6614`，lead 合并后终验。

## 0. 总闸门（合并后实测，master `425d6daf`）

| 项 | R60 末 | **R61 末** |
|---|---|---|
| **M2**（pa `--opt=pipe` IR == stage0 `ir -O2` 逐字节） | 89.5%（512/572） | **99.3%（568/572）**；pipe fail-closed 0、`--opt-strict` rc=0 |
| **corpus accepted** | 264/748（35.3%） | **315/748（42.1%）**；IR 逐字节 279、asm 275（36 例 IR 差，多为新接受例的已知类型洞/rc 记账债） |
| **canonical** | 572/572 | **572/572**（IR+asm 逐字节，674,736 行 asm） |
| **M3**（-O2 fixed-point） | harness safe 链 | **M3-VERIFIED**（full -O2 链 A1==A2 4,564,020 行、P2b==P3b、行为等价、G0–G11 PASS） |
| **M4**（pa -O2 asm vs stage0 -O2 asm） | 0/512 | **192/572（33.6%）**；受控口径（关范围外形态）**427/572（74.7%）** |
| stage2 fixed-point | PASS | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| T5（--merge --full，5 lane 并行） | PASS（10:40） | **PASS**（并行 lane，canonical 23s / fixedpoint 3:18 / suite 24s） |

## 1. T-OPT：M2 89.5% → 99.3%

| 轨 | 内容 | 结果 |
|---|---|---|
| r61-m2-lower | lowering 的 -O2 档位（`LOWER_CFG`/`--lower-opt`；for 元素装载 unchecked 33、str-iadd 后置精化 5、min/max AVX2 归约 1；`--opt=pipe` 隐含 -O2 lowering） | M2 512→551（89.5%→96.3%），零回归；纯 lowering 对拍 530→569/572 |
| p61-m2-envslot | 闭包形态第四/五参交接（`ENV_SLOT_POOL`/`CELL_FLAG_POOL`→`closure_flag`）+ inline/rewrite 判据用 `simple_closure`；LICM `is_generator` 门禁（gen/async 10 例）；fwd 终止判据复用 `bce_terminator`；float 负零文本 | 与 m2-lower 合并后 **568/572（99.3%）**；P-structural/envslot 清零 |

- 剩余 4 例：borrow_opt rc-elide 3（`builtin_for_zip`/`for_list_str_build`/`for_list_str_sum`，需移植 `src/lower/borrow.cpp` ~1100 行）+ `exc_scope_matrix`（pass 层既有差，非 lowering）。

## 2. M3-VERIFIED（B1 打通）

- 根因：L5 拼合 driver（`tools/selfhost_splice.py` 文本模板）不解析 `--opt-level`，生产 P1b 无 -O2 入口（rc=2）。修复：full driver 增加 `--opt-level=1|2`/`--opt-report`/`--opt-strict`（委托 `opt_cli_parse`；未知参数仍 rc=2、`--emit-level=o2` 仍 rc=3 fail-closed）。
- 修复后 full -O2 链（30 pass）：A1==A2（94,048,153B / 4,564,020 行逐字节）、P2b==P3b、全量双发射确定性、行为等价 6/6+6/6；safe 控制链（27 pass）同绿；R57 契约 13/13。
- 负结论：G10 跨实现二进制预期 FAIL（+55.4%，M4 门）；M2@L5 仅 33.2%（canonical 抽样 91.7% 不可外推到编译器源自身）。

## 3. M4 后端 -O2 第一批（RA/前向）

- 新增自举段 `asm_o2.py`/`asm_o2a.py`（入口别名/序言清零消除/块布局省跳/-O2 相邻融合/global_imm_/跨块 vreg 提升/块内临时寄存器），`-O0` 路径零调用、产物逐字节不变。
- 默认口径：pa -O2 asm == stage0 -O2 asm **0→192/572（33.6%）**，IR 逐字节的 512 例上 192/512（37.5%）；受控 in-scope 口径 427/572（74.7%）。
- 剩余大头（范围外）：devirt 103 例、下标内联 71 例、layout pass 157 例（块序重排）、caller-saved 池、浮点槽提升、向量化 8 例；`-O2` asm 全部可被 `as --64` 汇编。

## 4. T-COV：264 → 315（+51）

| 轨 | 内容 | accepted 增量 |
|---|---|---|
| r61-cov-b04 | B04 模块表族：native 实参绑定两遍序、os 成员余项（listdir/walk/fdopen/getenv/makedirs）、operator.index/length_hint/setitem/delitem 特化、pymod 函数作值、path-like 协议（新增 lower_native2.py） | +10（全 IR+asm 逐字节） |
| p61-cov-b14 | B14 方法面：str partition/rsplit/splitlines/translate、bytes 方法全套、list/tuple index/count/remove/sort(reverse=)、int/float is_integer/hex/as_integer_ratio、生成器 close、dict.get 单参、dict.setdefault | +13 |
| p61-b01 | B01 unknown 根轨：局部空容器/裸容器形参类型洞使用点回填（多轮收敛）、unknown 字段（object/Any、None join）与释放（新增 lower_infer2.py） | +16 |
| r61-cov-b15 | B15 容器面：空 list 洞按 append 证据回填、元素写入种类（pa_list_prep/store_list_elem 口径）、bytes 下标/切片/拼接、tuple 切片、裸 list 形参洞调用点证据 | +23（13 例全逐字节） |
| r61-qdebt | 质量债归因（22 例 accepted IR 差分族/证据/Top5）；新增 `selfhost_corpus_gaps.py --qdebt` 只读报告 | 0（分析轨） |

## 5. 文档

| 文档 | 内容 |
|---|---|
| `docs/arch/137-r61-m3-driver.md` | M3 B1 根因/修复/G0–G11 数据 |
| `docs/arch/138-r61-qdebt-attribution.md` | 22 例 IR 差归因（推断类型 14/rc 记账 6/lowering 1/文本 1）+ Top5 |
| `docs/arch/139-r61-unknown-attribution.md` | B01 unknown 类型洞归因与已做/未做 |
| `docs/arch/140-r61-m4-ra.md` | M4 RA/前向测量、已做形态、剩余阻塞、复现 |
| `AGENTS.md` | 闸门速度更新（micro 1.5s / smoke ~15s / merge 40-60s / T5 3-5min） |

## 6. 下一步（R62）

1. **M2 收尾 4 例**：borrow_opt 移植（`borrow.cpp` 1100 行：def/use、root 溯源、exit-release 形状）+ exc_scope_matrix（pass 层）→ M2 100%。
2. **M4 关键路径**：layout pass（块序重排 157 例）+ devirt（103）+ 下标内联（71）+ caller-saved 池 → 默认口径 ≥50%。
3. **覆盖**：按分诊 Top10 继续（B04/B14/B15 已退出 Top，B02 注解/B18 运算转换/B01 残洞）。
4. **质量债**：按 138 Top5 清零（pa_dyn_check 正确性优先 → rc 记账 → retain_elem）→ IR 逐字节率。
5. 闸门已快（micro 1.5s / merge 40-60s / T5 parallel ~4min），保持高频小步合并。

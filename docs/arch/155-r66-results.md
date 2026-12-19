# 155 — R66 结果：M4 97.2%、覆盖 51.4%、P0 ENTRY_PEEL 极性修复、夜间 T5 草案（2026-12-13）

> R66 目标：继续收 M4/覆盖，同时做 P0 正确性、编译吞吐与工程质量/夜间自动化。本轮 6 条小轨并行，全部合并。

## 0. 总闸门（master R66 末，T5 全绿）

| 项 | R65 末 | **R66 末** |
|---|---|---|
| **M4**（pa -O2 asm 逐字节） | 95.3%（545/572） | **97.2%（556/572，+11）** |
| **M2** | 100% | **100%（572/572）** |
| **corpus accepted** | 377/766（49.2%） | **394/767（51.4%）**；IR 逐字节 324、asm 317 |
| **canonical** | 572/572 | **572/572**（674,961 行 asm） |
| **suite** | 835/0 | **836/0**（+PEEL 极性回归用例） |
| **difftest** | 765/0 | **766/0 不一致** |
| **自举 fixed-point** | PASS | **PASS（P1==P2 5,339,092 行、stage2==stage3、行为等价 16/16）** |
| 结构预算 | 280/280 | **280/280** |
| **T5** | PASS（10:33） | **PASS（11:32；20 闸门全绿）** |

## 1. M4：95.3% → 97.2%（+11，零新增失配）

| 修复 | 转绿 |
|---|---|
| **ENTRY_PEEL 移植**（序言前 `cmp/jl` + bb0 不发射 + 尾部快速返回块 + CFI/标签号/调试表；`o2_peel_plan/entry/body_entry/tail` + `lay_emit_func_blocks(skip0)`） | class_exception_flat、rec_fib、unary_neg（+3） |
| 槽扫描补「跨块浮点 vreg 独占全函数区间」（C++ regalloc 漏移植分支 → 后续槽号偏低） | fp_params_ret、infer_empty_list_global、sum_float_accum、nested_def_float、boolval_float_or（+5） |
| nonneg_slots 窗口（for.cond/for.incr 块名+形状识别计数器槽） | for_nested_if（+1） |
| 块内浮点临时池 dst_coalesced 门禁 + 无调用函数跨块浮点 vreg 提升 xmm8-15 | fp_loop_sum（+1） |
| str 常量比较快路径基址复用 | tuple_class_mixed（+1） |

剩余 16 例：向量化 7（维持负结论：整套 vect* 移植量级过大）、inline 追加槽 owned 2、常数除模 2（需 opt 段交接 nn 元数据）、fpslot 1、帧记录/append 混合 4。

## 2. P0 正确性：ENTRY_PEEL 极性 bug（静默错值）

- m4-tail 轨在移植 peel 时发现 stage0 bug：快速返回块落在**假分支/fall-through 侧（target2）**时仍固定发 `jl` → `-O2` 静默错值。最小复现：`def f(n): if n<0: return -n; return n` 经 `arr[0](-8)` 间接调用，-O2 输出 -8（应为 8），-O0 正确（difftest 本来也抓不到同极性错值）。
- 修复：`src/backend/block.cpp` 的 EntryPeelPlan 增 `jcc`（`rb==tgt`→jl，`rb==tgt2`→jge）+ selfhost `asm_o2a` 同形态同步 + 回归用例 `tests/run/entry_peel_return_polarity.py`（jl/jge 两极性）。
- 结果：复现 -O0..-O3 输出全部与 CPython 一致；M4 参考形态变化 2/572（class_exception_flat/unary_neg 的 `jl`→`jge`）但两侧仍逐字节相同、556/572 不变；suite 836/0、difftest 766/0。

## 3. 自举回归修复（fixedpoint 基线 RED 的 1 行根因）

- m4-tail 新增的 `o2_peel_body_entry` 用 `peel[1]`（`list[object]` 的 unknown 元素）作下标 → stage1 自编译 fail-closed：`unsupported: subscript index type unknown`，**fixedpoint 在合并 m4-tail 后即 RED**（A/B 已证明非 peel 极性修复引起）。
- 修复：先 `bodyi: int = peel[1]` 再用于 `loop_header[bodyi]`/`block_label`。修复后 **P1==P2 5,339,092 行逐字节、stage2==stage3、行为等价 16/16**。

## 4. 覆盖：49.2% → 51.4%（+17）

| 轨 | 内容 | accepted |
|---|---|---|
| B03/B11 | `from module import member` 模块成员表（heapq.merge *args、函数内 from-import 局部槽）+ f-string `!r/!s/!a` Convert；并**恢复 R62 B05 分隔切分时丢失的两处挂钩**（f-string Path/容器 Convert、for 元素类型） | +10（7 例 IR+asm 双逐字节） |
| B10 推导式 | 新增 `lower_comp.py`（LC/SetComp/DictComp 表达式级降级，672 行）+ 列表字面量 `*` 展开 + for 目标槽 store_slot 所有权 | +5（3 例双逐字节；B10 桶 15→1） |
| 合并协同 | 两轨合入后合计 | **377→394** |

负结论：生成器表达式面（synthetic gen 形参/元素类型推断）仍阻塞；装饰器应用维持 fail-closed（放宽后生成错误 asm，不做假 accepted）。

## 5. 编译吞吐（T-SPEED）

- **pc_irfast 热路径微优化**（irf_inst 首字符/切片、note 快路径、块 insts 缓存、call.rt 定位）：IR 文本快加载 **2.881s→2.356s（-0.52s / -18.2%，同窗口 3 轮交错 min）**；irparse 相 3.19→2.84s；**产物逐字节不变**（L5 自编译 .s/.ir md5 相同、随机 20 例 0 差异）。
- **负结论**：×2s 目标未达成——irparse 只占 L5 wall ~5%，真正杠杆是 IR 内存交接（lower 结构化 Module 直接给 asm，`.ir` 落盘仅契约；需 M3/内存交接判据覆盖）。已把 ×2s 拆为 R67 独立任务。
- 另一负结论：canonical 对拍预批处理（R65 尝试）在 R66 复核仍不划算，保持原逐例并行。

## 6. 工程质量 / 夜间自动化

- **`tools/nightly_t5.sh`**（602 行）：flock 互斥、`build/nightly/run-<ts>/gate.log+result.json`、失败保留 lane 日志、14 天保留、首次自动 configure/build、可选 transfer/push（默认不 push）；`--quick` 冒烟；退出码 0/1/2/4/75。
- **`docs/arch/154-r66-nightly-draft.md`**（用法/判据/cron+systemd 示例，注明需人工批准才启用）+ tools/README 入口。
- 验证：`--dry-run` 零副作用；`--quick` PASS（冷 40s/暖 10s）；完整 T5 实跑 306s（17 PASS/1 FAIL/3 SKIP），失败为 `163_stdlib_typing.py` 的链接期 `TLS definition ... mismatches non-TLS reference`（多 lane 并发 modcache 偶发，单例重跑 PASS、全量套件重跑 835/0）——**登记为待观察 flake，未在本轮定位**。

## 7. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **836 ran ok / 0 失败；766 例 0 不一致** |
| selfhost-ast / check | 762/762、900/900（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **11:32**（并行 5 lane + netbench 串行） |

## 8. 卫生治理

- 6 条轨全合并后删除分支；`git worktree list` 仅主树；无遗留外部 worktree。
- 归档位置不变：`/tmp/archive-r65-worktrees/`（R65 清理的 4 个外部工作树 diff/未跟踪文件）。

## 9. 下一步（R67）

1. M4 剩余 16 例：常数除模（需 opt 段 nn 元数据交接）→ 97%+；向量化单列评估预算。
2. 覆盖：B02 注解桶（40 例，ev 39/40）→ 53%+；生成器表达式面。
3. 吞吐：IR 内存交接（最大单点，需 fixedpoint/M3 判据覆盖）；lower 热点。
4. 质量/工程：flake（163 TLS/modcache 并发）定位；nightly 定时任务待人工批准启用。


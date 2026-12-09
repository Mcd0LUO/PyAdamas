# 17 — P2-A 结果（2026-12-09）

> 范围：Lowerer 拆分 Phase 1、`native_sigs` 收口、codegen 分配实验（判负回退）、诊断码收尾、并行设计（文档）。
> 全部对应分支已合入 master；官方 full 闸门全绿。

## 0. 结果总表

| 面 | commit | 结果 |
|---|---|---|
| `native_sigs` 收口 | `6baaa830` | 注解解析抽到 `typecheck/annotation.h`；`typecheck.h` 传递扇入 **45 → 39/213**；cimport 不再 include typecheck.h；asm 逐字节不变 |
| Lowerer Phase 1 | `a2e09cf3` | 字段按域分组成 5 个 state struct（`lower/lower_state.h`）；Lowerer 字段 **39 → 21**、`impl.h` **681 → 642** 行；201 处访问点纯改名；asm 逐字节不变；拆分计划见 [15-lowerer-split-plan.md](15-lowerer-split-plan.md) |
| 诊断码收尾 | `97e4ed98` | 78 个发射点补齐 E4001–E4006/E5001；新增 `report_error/report_file_error/report_internal_error`；`docs/error-codes.md`；默认 stderr 逐字节不变 |
| 并行设计 | `737b28ab` | [16-parallel-design.md](16-parallel-design.md)：`needs_dict` 最小不动点方案（S0–S3）、函数级 codegen 判负；spike 给出收益上限（重载 64 模块 −27%，小项目 ≈0） |
| codegen 分配实验 | `ece94207` → 回退 `e8cf006d` | callgrind **−6.6% Ir**（403_decimal 249.5M→232.9M），但墙钟中位数在噪声内（344_vect 反而略慢）；按「Ir 降而墙钟不降 ⇒ 停」回退，不保留复杂度 |

## 1. 最终数字

- master：`737b28ab`；`build/lead` 已重建。
- `typecheck.h` 传递扇入 **39/213**（P0 前 184 → P0 118 → P1-B 94 → P1-C 45 → P2 39）。
- Lowerer：方法 291（口径含注释伪方法，实际未增删）、字段 21、`impl.h` 642 行。
- full 闸门 TOTAL **2:06.05**：suite 741/0、difftest 678/0、bench-12x4 48/48、cache_key 25/25、win64、mn_skeleton；perf/avx512 显式 SKIP。

## 2. 结论与后续

- **import emit 并行**：`needs_dict` 是跨模块共享可变状态，锁无解；必须走「每模块独立需求集 + 一次全局单调合并（最小不动点）」。代价是**顺序敏感程序产物会变**（更正确），与「默认 asm 逐字节不变」只能取其一。建议先做 S0 审计（0.5 人日，默认关诊断）验证「lower 写 ⊆ front 已置位」。
- **函数级 codegen 并行判负**：被 `fresh_label` 全模块计数、EH lsda 序号、`dbg_entries` 顺序、输出追加序四处耦合；收益上限单模块千函数 ≈56ms（13%），不值得。模块级 codegen 并行（无全局 label 问题）才是下一步。
- **Lowerer**：Phase 1 只收敛字段（不降扇入/编译时间）；Phase 2 抽协作对象（类/异常/生成器/RC/容器/调用）按 `15` 的顺序做，触发条件=并行冲突或加语义需改 >5 个 lower 文件。
- **codegen**：剩余大头是 `Inst::text_into`（注释路径 9.1M Ir，generate_asm 7%）；若要再做，先解决 MItem 文本 arena 的语义成本。

## 3. 复现

```bash
# 扇入
python3 /tmp/incgraph.py | grep typecheck/typecheck.h
# codegen A/B（若重做）
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out build/lead/pyadamas asm -O2 tests/run/403_decimal.py
# 全闸门
bash tools/checkall.sh --no-build --full --jobs 8
```

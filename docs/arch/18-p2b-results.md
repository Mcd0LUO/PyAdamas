# 18 — P2-B 结果（2026-12-09）

> 范围：模块级 codegen 并行、S0 `needs_dict` 审计、Lowerer Phase 2（ClassLowerer）。全部合入 master，full 闸门全绿。

## 0. 结果总表

| 面 | commit | 结果 |
|---|---|---|
| 模块级 codegen 并行 | `7ea62e7e` | `PYADAMAS_JOBS_CODEGEN=1`（默认 0）：lower 主线程按 `p.order` 串行，已 lower 完成模块的 codegen+as 进 worker。heavy32 **516 → 343ms（−33%）**、import-heavy32i **506 → 365ms（−28%）**、flat128 273 → 263ms（−4%）；JOBS=1/8/8C 产物 `cmp` 相同 |
| S0 `needs_dict` 审计 | `9559d0fb` | `dict_audit.h` + `tools/audit_dict_writes.py`；对 740 用例套件：1618 事件、1073 个 ClassInfo 对象、**208 个 lower 写全部有更早 front 写，0 违例 → PASS** |
| Lowerer Phase 2 | `200ec25c` | 抽出 `ClassLowerer`（15 方法，`class_lower.{h,cpp}`，原 class.cpp+class_misc.cpp 合并）；Lowerer 方法 **291 → 275**、`impl.h` **642 → 629**、lower/impl.h 扇入 **71 → 70**；asm 逐字节不变 |
| 预算/文档收口 | `406e203e` | 结构预算收紧：`typecheck.h` 130→45、`lower/impl.h` 80→70、Lowerer 方法 300→280、字段 39→21；文档数字同步 212 cpp / 97828 行 |

## 1. 最终数字

- master：`406e203e`；full 闸门 TOTAL **2:08.50**（suite 741/0、difftest 678/0、bench-12x4 48/48、cache_key 25/25、win64、mn_skeleton）。
- `typecheck.h` 扇入 **39/212（18%）**；`lower/impl.h` **70**；Lowerer 275 方法 / 21 字段。
- 多模块并行：JOBS=8 已把 flat128 从 1289ms 压到 273ms；`JOBS_CODEGEN` 在重模块上再省 28–33%。

## 2. S0 结论与边界

- **PASS 的含义**：在现有 740 用例语料上，`lower` 的 208 个 `needs_dict` 写事件全部能在同对象上找到更早的 front 写。因此「front 串行 + lower 只读」的 S1 简化为**语料内成立**。
- **不覆盖**：套件与 stdlib 里 `__getattr__`/`__getattribute__` 命中数为 0；设计文档 §2 的「`__getattr__` 类缺属性读 → 仅 lower 写」这条路径没有测试覆盖。在补该语义用例之前，不能把 S0 的 PASS 当成全局保证。
- 审计开关默认关、零产物影响、不进缓存键；文件模式日志可跨进程累积。

## 3. 下一步

1. **S1**（1–2 人日）：front 串行 + lower 冻结只读 + lower/codegen 并行；前置 = 先补 2–3 个 `__getattr__`/`__getattribute__` 用例把 S0 的覆盖面补上。
2. **`JOBS_CODEGEN` 默认化评估**：当前默认关；要在 heavy/真实项目上多轮 A/B、并确认失败路径（诊断顺序、内存峰值 `jobs*2` 份 IR）后再谈默认开。
3. **Lowerer Phase 3**：异常/生成器协作对象（按 [15-lowerer-split-plan.md](15-lowerer-split-plan.md)）。

## 4. 复现

```bash
# codegen 并行（heavy 多模块）
PYADAMAS_JOBS=8 PYADAMAS_JOBS_CODEGEN=1 build/lead/pyadamas build --rebuild -O2 main.py -o out
# S0 审计
rm -f /tmp/dict.log; PYADAMAS_AUDIT_DICT_WRITES=/tmp/dict.log bash tests/run_tests.sh build/lead build/lead/pyadamas
python3 tools/audit_dict_writes.py /tmp/dict.log
```

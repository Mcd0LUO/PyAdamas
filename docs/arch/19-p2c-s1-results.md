# 19 — P2-C / S1 结果与动态属性发现（2026-12-09）

> 结论先行：S1 实现了、正确性也验证了，但**比现有 `JOBS_CODEGEN` 慢 18–20%**，不合并（已回退）。
> 新测试同时暴露一个更重要的正确性问题：`__getattr__`/`__getattribute__` 运行期派发缺失，动态属性读**静默返回 0**（CPython 是 42）。按 AGENTS.md 的优先级（静默错值 > 性能），这应是下一轮 P0。

## 0. 最终状态

- master：`fbefb44e`；full 闸门 TOTAL **2:05.92**（suite **744/0**、difftest 678/0、bench-12x4 48/48、cache_key 25/25）。
- 合入的只有动态属性用例（6 文件 121 行）；S1 代码以 `7e8841dc` 留档，已从 master 回退（`fbefb44e`）。

## 1. S1 实测（front 串行 + 冻结 + lower/codegen 并行，`PYADAMAS_JOBS_EMIT=2`）

| 模式 | heavy32i（32 模块 × 100 函数，全 import） | heavy32（同形状，自包含） |
|---|---|---|
| JOBS=8 | 519 ms | 540 ms |
| JOBS=8 + `JOBS_CODEGEN=1` | **381 ms** | **387 ms** |
| JOBS=8 + `JOBS_EMIT=2`（S1） | 465 ms | 437 ms |

- 正确性全过：默认 asm 逐字节；`JOBS=1 / 8 / 8+EMIT=2` 产物 `cmp` 相同；`xmod_getattr` 触发 `fallback to serial front/emit` 且运行输出正确。
- 回退机制有效：冻结期检测到「lower 写但旧值 false」或 front 阶段 imported 记录真实写，就丢弃状态、重新解析并整程序串行重降。
- **判负原因**：S1 把 front 全部串行后一次性 lower，丢掉了 `JOBS_CODEGEN` 里「模块 i 的 codegen 与模块 i+1 的 lower 重叠」的流水收益；lower 并行的净收益不足以抵消。320 行复杂度换 −18% 性能，不划算。
- 留档价值：证明了「冻结 + 检测 lower-only 写 + 回退串行」可行，可作为 S2（全局合并）的回退骨架。

## 2. 动态属性发现（重要）

- 新用例：`tests/modules/xmod_getattr`、`xmod_getattribute`、`xmod_setattr`（60 个 modules 用例，套件 744）。
- `PYADAMAS_AUDIT_DICT_WRITES` 审计：`xmod_getattr` **3 个 lower 写 / 0 front 写**（site `lower:expr:attr-read-fallback`，imported flat 记录）、`xmod_getattribute` **2/0**；`xmod_setattr` PASS。
- 运行期没有 `__getattr__`/`__getattribute__` 派发（全仓仅 `typecheck/expr_attr.cpp` 提及；`pa_attr_get` 只查动态 dict）。`__getattr__` 返回 42 时 pya 输出 **0**，check/build 均 rc=0 → **静默错值**。
- 因此三个用例都以「返回 0」写期望值以保持套件绿（文件头注释记录了真实语义与修复后仍应绿）；审计缺口已固化复现。
- 影响：P2-B 的 S0「lower ⊆ front」只在无动态属性语料成立；S2 全局合并必须回答 imported flat 记录上的 lower-only 写。

## 3. 下一步建议（按优先级）

1. **P0 正确性**：实现 `__getattr__`/`__getattribute__` 的派发（前端识别 + lower/运行期调用；缺失时 CPython 语义），把 `xmod_getattr`/`xmod_getattribute` 改为真实期望值（42）。
2. **S2（可选）**：全局需求合并 + 两轮 front；若 P0 先修好，S2 的语义面会清楚很多。
3. **并行默认化**：`JOBS_CODEGEN` 已是更优模式，评估默认开启前先做真实项目 A/B 与失败路径检查。

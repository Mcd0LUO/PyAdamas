# 136 — R60 结果：M2 89.5%、覆盖 264/748（35.3%）、canonical 572/572、自举 T5 全绿（2026-12-12）

> R60 一轮 15 个并行子代理（12 轨 + 3 补位），推理优先、批次末统一闸门。

## 0. 总闸门（合并后实测，master `e1319ae1`）

| 项 | R59 末 | **R60 末** |
|---|---|---|
| canonical | 513/513 | **572/572**（IR+asm 逐字节，674,736 行 asm） |
| corpus accepted | 211/748 | **264/748（35.3%）**；IR 逐字节 242、asm 238（22 例已知 IR 差，多为本轮新特性面） |
| M2（pa -O2 vs stage0 -O2） | 85.7% | **89.5%（512/572）**；**pipe fail-closed 0**；默认开槽缺口 0、`--opt-strict` rc=0 |
| stage2 fixed-point | PASS | **PASS**（148s，P1==P2、stage2==stage3、行为等价 16/16） |
| T5（--merge --full） | PASS | **PASS**（10:40） |
| stage1 | 6/6 | **6/6**（中段验证；L5 canonical 572/572 接受） |

## 1. T-OPT（M2 收尾）

| 轨 | 内容 | 结果 |
|---|---|---|
| m2-attr | M2 70 例逐族归因（受控链逐槽二分 35 档）+ inline 幽灵 vreg 修复 | 85.7%→90.2%；归因表：lowering 34 / inline 编号 22（已修）/ thread_jump 9 / env_slot 5 |
| m2-jump | thread_jump_blocks(#23) 移植（**口径修正：#23 是 C++ -O2 默认开**，loop_opt=3） | M2 92.4%；单 pass oracle 513/513；pipe_gap 3→0 |
| m2-dictasm | asm 侧 pa_dict_try_get 特判（idx 帧槽写回） | pipe fail-closed 1→0；M2 92.2% |
| ir-ops | gen.* 11 op IR 文本模型 + inline/pass 门禁对齐（has_handlers ∥ is_generator） | 解析 513/513、fail-closed 24→1；M2 86.3%（同基线） |
| m3-harness | M3 -O2 fixed-point harness（G0–G11 判据，1027 行） | safe 链全绿（A1==A2、P2b==P3b、行为等价）；full 链阻塞 B1/B2（-O2 driver 入口 + dict_try_get asm，后者已由 m2-dictasm 修） |

- M2 剩余 60 例（89.5%→100%）构成：lowering 34（C++ lower 的 opt_level≥1 分支：unchecked 标记 28 / str-iadd-slot 3 / rc-elide 2 / builtin 归约 1）+ env_slot 5 + 其余文本口径差；见 `docs/arch/133-r60-m2-attribution.md`。

## 2. T-COV：211 → 264（+53）

| 轨 | 内容 | accepted 增量 |
|---|---|---|
| cov-eq | 容器/dunder 相等（list/dict/tuple/set/range 元素链描述符）+ `%` 格式化 + str.format 最小建模（新增 lower_op_eq.py） | +3 全逐字节 |
| cov-mod2 | collections 容器族（Counter/defaultdict/OrderedDict/most_common）+ deque 全方法 + itertools 原生族（chain/islice/product/permutations/zip_longest/accumulate）+ re.Match Optional 真值（新增 lower_itertools.py） | +13 |
| cov-set | set/frozenset（构造/add/union/比较/in/字面量）+ dict 方法余项（update/fromkeys/popitem/keys 视图）+ set 排序比较（新增 lower_set.py 1001 行） | 大幅（canonical 559→572） |
| cov-loop | 元组目标解包（for k,v in items()）+ enumerate/zip 快路径（dict/set 守卫、3+ 参 zip）+ range 对象/动态步长 + reversed/物化 | +5 |
| cov-gen2 | 生成器扩展：生成器体 while/for、方法生成器、yield from 序列、`x=yield v`/next/send（新增 lower_gen2.py） | +6 全逐字节 |
| cov-async3 | 协程跨挂起 spill（dominance/liveness/帧槽）+ await 任意表达式位置 + asyncio 原语 Event/Lock/Queue/Semaphore 方法表 + 协程 while/for-range/raise/try/with | +1（canonical +5） |
| cov-class | 字段默认值（带标注字面量）/类属性/类变量同名/类泛型下标/`__slots__` | +1 |
| cov-b13b | B13 余项：dict((k,v) 对可迭代)/bool()/hex()/oct()/bin()/reversed/any/all/zip 星号/for-zip | +若干 |
| cov-exc2 | 异常余项：EXC_TYPE_NAMES 全表（+37）/isinstance 异常类目标 pa_is_exc/内建异常值构造 | +2 |

## 3. 性能（T-SPEED）

- **emit 相优化**：L5 自编译墙钟 40.54s → **32.05s（1.27×）**；emit 相 17.25s → 8.5–9.5s（−45~51%，其中 liveness 8.05→0.27s）；canonical 513 例 asm/.ir 全量逐字节不变。
- **-O2 端到端审计**（perf-o2）：pa `--opt-level=2` 产 asm 512/513；M2 IR 90.6% 但 **asm 与 stage0 -O2 0/512**；性能 pa -O2 仅 1.11×（stage0 -O2 3.07×）→ 结论：**M2 的 IR 口径尚未兑现为产物/性能**，后端 -O2 支持（RA/向量化/fwd/inline 后端）是 M4 最大项；B1–B9 清单见 `docs/arch/135-r60-pa-o2-e2e.md`。

## 4. 语料分诊（R61 路线图）

- `docs/arch/134-r60-corpus-triage.md`：535 例拒绝按 27 族分桶（前 5 占 46%：B02 注解 66 / B04 模块表 56 / B18 运算转换 46 / B14 方法面 39 / B15 容器面 39），依赖 DAG + R61 Top10（B04→B14→B01 unknown 根轨→B18→B15→B22→B12→B06→B10→B08）。

## 5. 下一步（R61）

1. **M2 补 lower -O2 分支**（34 例：unchecked 标记/str-iadd-slot/rc-elide/builtin 归约），目标 M2 ≥95%。
2. **M3 打通**：-O2 driver 入口（B1）+ full 链（B2 已修）+ safe 链转全绿。
3. **M4 最大项**：后端 -O2 支持（RA/向量化/fwd/inline_opt/循环优化后端）—— perf-o2 已列 B4。
4. **覆盖**：B04 模块表扩批、B14 方法面、B01 unknown 根轨（分诊 Top10）。
5. **质量债**：264 accepted 中 22 例 IR 不逐字节（多为本轮新特性面），清零。

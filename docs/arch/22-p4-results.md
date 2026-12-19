# 22 — P4 结果（2026-12-09）：动态属性补全、S2 两轮 front、并行默认化评估

> 三路并行：P0 收尾（实例 dict 优先 / 方法调用派发 / unknown hook）、S2 两轮 front + mode3 并行、并行默认化评估。全部合入 master，默认路径 asm 逐字节不变，full 闸门全绿。

## 0. 最终状态

- master `63a294c5`；full 闸门 TOTAL **2:07.90**（suite **749/0**、difftest 682/0、cache_key 26/26、bench-12x4 48/48）。
- 默认路径 asm 语料逐字节不变。

## 1. 动态属性补全（P0 收尾）

- 运行期：`pa_dyn_attr_get/_f`（实例 dict 优先 → `__getattr__`）、`pa_dyn_get_attr` hook（`__getattribute__` → dict → MRO 字段 → `__getattr__`，dunder 槽按类 id 缓存）。
- lower/typecheck：`__getattribute__` 覆盖所有读；有 dict 槽时走新入口；`obj.m()` 缺方法时按「取属性→间接调用」，`Callable` 注解按签名绑参。
- 新用例（与 CPython 3.14 逐字节一致）：`dynattr_dict_priority` 7/42/99、`dynattr_method_call` 42/42/7、`dynattr_unknown_receiver` 5/42/47、`modules/xmod_dynattr_call`；`dynattr_*` 进 quick 清单。
- 未覆盖（已知边界）：内建 `getattr()/hasattr()` 对 `__getattr__` 类仍走旧 dict 路径；unknown 接收者的「缺方法调用」仍走 `pa_dyn_resolve_site`。

## 2. S2 两轮 front + mode3 并行

- mode3 重写：第一轮 front+lower 探测（收集 front∪lower 需求，串行、诊断缓冲）→ 全局合并 → 第二轮 front（重解析，权威诊断/类型/接口）→ lower/codegen/as 按模块并行；无需求走快路径（第一轮结果直接复用）。
- 修复 lead 复现的 mode3 段错误：无需求快路径在第一轮 lower 后释放了 IR，并行 codegen 解空 optional → SIGSEGV；改为快路径保留 IR + codegen worker 生命周期断言（报 E5001 而非 UB）。
- `tests/mode3_parallel.sh` **PASS**：3 个 xmod 用例默认 vs mode3 一致；跨模块 setattr（串行 panic → mode3 1/5/9）；open 导入类 lower-only 写（串行 panic → mode3 3/0/7/1，定义模块布局含 dict 槽，asm 与串行不同=允许差异）；tests/modules 60 个全量行为一致。
- 性能：heavy32i `JOBS=8` 519ms → mode3 **451ms**（front 两轮探测有开销，收益来自 lower/codegen 并行）；mode3 仍不读模块缓存（全程序需求并集无法用单模块 manifest 表达）。

## 3. 并行默认化评估

- 报告：[21-parallel-default.md](21-parallel-default.md)。10 语料 × 4 模式 × 9 rep：
  - 建议**并行默认开**（`JOBS=min(8,nproc)`）：多模块 −25%~−73%，单文件零损失，产物逐字节相同；
  - 并行时默认调度选 **`JOBS_CODEGEN`**：heavy 再 −32~33%、flat128 −4~5%、真实小项目不亏，RSS +8MB；
  - `JOBS_EMIT=2` 保持 opt-in：相对 codegen 仅快 1.5–4%，RSS +15%，失败重做 2.3×，且模式位进 `toolchain_id` 会一次性全量失效缓存。
- 正确性：10 语料 + 60 个 modules 程序，四模式 ELF 两两 `cmp` 全同；front 错误 stderr 逐字节相同；注入 `as` 失败四模式均干净 join（并行多报 in-flight 批次错误，属预期）。

## 4. build 规模拆分

- `build_parallel.cpp` 1375 → **1081**；单模块三段（parse/assemble/try_cache + lower/codegen/emit/finish/build_unit）移入新 `driver/build_unit.cpp` **368** 行；纯移动，asm 逐字节不变。

## 5. 文档数字

- `typecheck.h` 扇入 **41/214**；214 cpp / 99348 行；≤300 行 105 个。

## 6. 下一步

1. **落地并行默认**：`JOBS=min(8,nproc)` + `JOBS_CODEGEN=1` 作为默认（需改默认值、更新 registry/文档/闸门，并按 AGENTS 跑一次 full）。
2. P0 剩余边界：内建 `getattr()/hasattr()` 钩子、unknown 接收者方法调用派发。
3. mode3 若要实用化：降低两轮探测开销（AST 预扫描）或明确只作为语义正确性模式。

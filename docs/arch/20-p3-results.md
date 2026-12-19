# 20 — P3 结果（2026-12-09）：P0 动态属性、S1 重做、S2 合并、build.cpp 拆分

> 本轮三路并行：P0 正确性（`__getattr__`/`__getattribute__` 派发）、S1 重做（front/lower 重叠流水）、S2（`needs_dict` 全局合并）。全部合入 master，默认路径产物不变，full 闸门全绿。

## 0. 最终状态

- master `713b4668`；full 闸门 TOTAL **2:07.35**（suite **745/0**、difftest 679/0、cache_key **26/26**、bench-12x4 48/48、win64、mn_skeleton）。
- 默认路径 asm 语料逐字节不变（P0 只改有 dunder 的类；S1/S2 都是默认关的模式）。

## 1. P0：`__getattr__` / `__getattribute__` 派发（修静默错值）

- `ClassInfo` 记录经 MRO 解析的 `getattr_slot/getattribute_slot`（定义模块槽坐标）与 float 返回位；前端 `dynattr_dunder()` 统一签名判定（`(self, name: str)`、普通方法、非装饰、无 *args/**kwargs）。
- lower：`__getattribute__` 覆盖所有实例属性读；静态缺失且有 `__getattr__` 时 VCall 槽而不是降级 `pa_attr_get`。
- 用例（与 CPython 3.14 逐字节一致）：`xmod_getattr` 7/42/47/84、`xmod_getattribute` 42/42/45、`dynattr_local` 7/42/47/9/9/18；`tests/fail/dynattr_no_getattr.py` 仍报 E2001。
- **模块接口格式 20 → 21**（所有 .pya 缓存一次性失效，属预期）。
- 未实现：实例 dict 优先于 `__getattr__`（CPython 语义）、方法调用点派发、unknown 接收者的运行期 hook。

## 2. S1 重做：front 与 lower/codegen 重叠（`PYADAMAS_JOBS_EMIT=2`）

- 主线程按 p.order 串行 front；每个模块 front 完立刻投 lower，lower 完立刻投 codegen/as（在飞 `2*jobs` 有界）；front 对 imported flat 记录的写改延迟写，检测到真实置位就整程序回退串行；冻结/检测/回退骨架沿用。
- 同机对比（min-of-3）：

| 语料 | `JOBS=8` | `+JOBS_CODEGEN=1` | `+JOBS_EMIT=2`（S1） |
|---|---|---|---|
| flat128 | 280 ms | 282 ms | **249 ms（−12%）** |
| heavy32 | 532 ms | 388 ms | 379 ms |
| heavy32i | 517 ms | 393 ms | 390–399 ms（持平/噪声） |

- 结论：**不再是负收益**——之前 465ms 是 barrier 丢流水导致的实现问题；重叠后小模块 −12%，重模块与 codegen 模式持平。默认关，默认/模式 1 路径零变化。

## 3. S2：`needs_dict` 全局确定性合并（`PYADAMAS_JOBS_EMIT=3`）

- 10 个写点收敛到 `dict_demand::mark()`：默认立即置位；mode3 下导入类 flat 记录额外记 `(定义模块, 导出名)` 需求，所有 front 后一次全局合并（回传定义模块本地 `ClassInfo` + 接口重编码），lower/codegen 只读。
- **修 §2c**：跨模块 `setattr` 的最小复现从「运行期 panic `setattr() on an object without dynamic attributes`」变为 `5/5` 正确输出。
- 当前限制：mode3 未并行化（≈串行）、强制忽略模块缓存（cache 相关测试在 mode3 下预期失败）、lower-only 写（`xmod_getattr` 一类）仍需两轮 front 才能合并。

## 4. build.cpp 拆分（文件规模闸门）

- `build.cpp` 1565 → **508 行**；并行调度与单模块三段（`assemble_object/try_cache/build_unit_lower/codegen/emit/finish/build_unit` + 4 个并行入口）移到 `driver/build_parallel.cpp` **1132 行**，纯移动，asm 逐字节不变。

## 5. 闸门与文档

- suite 745/0、difftest 679/0、cache_key 26/26（新增 `JOBS_EMIT` 显式翻转值 0→3）、bench-12x4 48/48。
- docs：`16-parallel-design.md`、`19-p2c-s1-results.md` 已同步；本轮结论入本文与 `docs/index.md`。

## 6. 下一步

1. P0 收尾：实例 dict 优先于 `__getattr__`、方法调用点派发（CPython 语义完整性）。
2. S2 两轮 front（把 lower-only 写也合并）+ 并行化 mode3。
3. `JOBS_EMIT=2` / `JOBS_CODEGEN` 的默认化评估（真实项目多轮 A/B + 失败路径/内存峰值）。

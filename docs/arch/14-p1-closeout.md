# 14 — P0/P1 收尾（2026-12-09）

> 范围：P0（性能/架构快赢）→ P1-A（结构债）→ P1-B（类型内核 / 并行 / LICM / 缓存键）→ P1-C（扇入 / 诊断码 / while True）。
> 全部合入 master；本文只做结账：最终数字、交付清单、**明确不再做**的项、经验。
> 过程记录见 [00-overview.md](00-overview.md) 与 P0/P1 各轮报告（11/12/13）。

## 0. 结论

- master `28f351f0`，工作区干净；`build/lead` 已重建。
- 官方 full 闸门**全绿**：`checkall --no-build --full` TOTAL **2:07.20**（suite 741/0、difftest 678/0、bench-12x4 **48/48**、cache_key 25/25、win64、mn_skeleton；perf/avx512 因本机无 perf 显式 SKIP）。
- P1 的原始目标全部达成或明确结案：反向依赖清零、类型内核下沉、编译期热点、缓存键、诊断、pass 契约、结构预算。

## 1. 最终数字

| 指标 | 起点 | 现在 |
|---|---|---|
| `typecheck.h` 传递扇入 | 184/211（87%） | **45/213（21%）**（P0 118 → P1-B 94 → P1-C 45） |
| `typecheck → driver` / `typecheck → ir` 直接 include | 14 / 25 | **0 / 0** |
| `ir/module.h` / `ir/types.h` 扇入 | 156 / 161 | **130 / 147** |
| 全缓存命中 build（310MB 二进制） | 191 ms | **14 ms**（toolchain_id 读 ELF build-id） |
| flat128 `--rebuild` | 1237 ms | **254 ms**（JOBS=8；JOBS=1 不变） |
| 234_re_opt `ir -O2` | 131 ms | **35 ms**（LICM 批量，compute_dom 64 次 → 1 次） |
| 编译期开关治理 | 静态清单 23 项 | 91 条注册表 + **25 个 codegen 开关翻转必 miss** 的行为闸门 |

## 2. 交付清单（按面）

- **依赖/分层**：`TcQuery` 窄接口（lower 54 个 TU 解耦）、`model/module_info.h`、`typecheck/builtin_sigs.h`、`cimport/native_sigs.h` 去 ir 传递依赖、`vect_planner*` 搬回 backend。
- **类型内核**：`common/type.h`（TyKind/Type/工厂/traits）+ 逐 kind 对账；`StructPtr` heap 误分类修复。
- **编译期**：toolchain_id 读 build-id；opt 两处 early-out + LICM 批量化；`call.cpp` 拆分；`build_units.cpp` 拆出。
- **并行**：`PYADAMAS_JOBS`（as 并行，默认 1）、`PYADAMAS_JOBS_EMIT`（只并行自包含模块）、thread_local/atomic 前置改造。
- **治理**：配置注册表 + `--strict`、`cache_key_test.sh`（进 full）、pass 顺序契约、结构预算、文档数字、StrOp 位置 ABI、`--json-diagnostics`。
- **前端**：`while True` 里 break 作用域修复（fannkuch 四档全绿）。

## 3. 明确结案（P1 不再做）

1. **`native_sigs.h` 再拆**：lower 侧扇入下限约 39–44（再省 6–10 个 TU），但它内联构造 `TypeChecker` 解析 `.pysig`；拆它要改 cimport 的接口边界，收益/风险不匹配。
2. **带 import 模块的 emit 并行**：`lower`/`typecheck` 会写导入类 `ClassInfo::needs_dict`，兄弟模块读它并影响生成代码——这是**可见顺序语义**，不是锁能解决的；要做需把它改成每模块独立或 DAG 确定性不动点，属设计级。
3. **`TypeChecker` pimpl / 进一步拆接口**：45/213 已到「改 TypeChecker 不重编后端」的目标，继续拆只省 typecheck 内部 TU。
4. **诊断 code 全量补齐**：276 处主要错误族已填（E2001–E2004/E3001/E4001/E4002），剩余 driver/manifest 低频诊断按需增量。

## 4. 经验（写下来给下一轮）

- **代理不构建、lead 统一验收**是对的：本轮验收抓到 build-id 解析偏移、`StructPtr` heap 误分类（5 个 cimport 用例崩）、`call.cpp` 1202 行、diag 测试相对路径、3 个缓存键缺口。
- **跨 worktree 比 asm 必须路径归一**：asm 里嵌了 `.ascii/.Ldbfile/.file` 的绝对源码路径，不归一会把「同一份代码」比成全变。
- **代理误写主树**发生过 3 次（均自行回滚、主树复核干净）；下轮 prompt 应先 `pwd` 断言再写。
- **toolchain 格式变化**（`exe:` → `bid:`）是一次性全缓存失效，属预期；`cache_key_test` 已把「翻转开关必 miss」钉住。

## 5. 下一步

P2 候选（按 ROI）：Lowerer 协作对象拆分（30k 行，触发条件=并行冲突频率）、函数级并行/增量、`native_sigs` 拆分、import 并行设计、诊断码增量。

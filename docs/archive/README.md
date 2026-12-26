# 文档归档

这里放已经从当前文档轮转出去的旧内容。当前文档只保留「现在是什么 / 下一步做什么」；历史细节按版本归档，避免主线越读越长。

## 归档规则

- 当前文档（`README.md`、`docs/*.md`）只写当前状态、当前契约、下一步。
- 完成并被新版本覆盖的逐版本记录，移到本目录，文件名带版本区间。
- 归档文件不再修改；需要更正历史事实时在文件头加注。
- 当前文档必须链接到对应归档，避免历史丢失。

## 索引

| 文件 | 内容 | 来源 |
|---|---|---|
| [changelog-0.800-0.952.md](changelog-0.800-0.952.md) | 0.800–0.952 的变更记录 | 原 `CHANGELOG.md`（2026-12-26 轮转） |
| [changelog-0.450-0.799.md](changelog-0.450-0.799.md) | 0.450–0.799 的变更记录 | 原 `CHANGELOG.md` |
| [changelog-0.200-0.449.md](changelog-0.200-0.449.md) | 0.200–0.449 的变更记录 | 原 `CHANGELOG.md` |
| [changelog-0.100-0.199.md](changelog-0.100-0.199.md) | 0.100–0.199 的变更记录 | 原 `CHANGELOG.md` |
| [changelog-0.41-0.99.md](changelog-0.41-0.99.md) | 0.41–0.99 的变更记录 | 原 `CHANGELOG.md` |
| [changelog-0.40.md](changelog-0.40.md) | 0.40 及更早的变更记录 | 原 `docs/changelog-archive.md` |
| [roadmap-0.6-0.38.md](roadmap-0.6-0.38.md) | 0.6–0.38 的路线图逐版本记录 | 原 `docs/roadmap.md` |
| [index-status-0.470.md](index-status-0.470.md) | docs/index.md 的 0.470 状态快照（验证表 + 0.158–0.242 里程碑） | 原 `docs/index.md` §当前状态 |
| [roadmap-through-0.470.md](roadmap-through-0.470.md) | 阶段表与 0.6–0.470 逐版本「已完成」记录、0.470 当前状态、当时口径的下一步与待决策 | 原 `docs/roadmap.md` |
| [round-0.471-0.518.md](round-0.471-0.518.md) | 0.471–0.518 轮次的 P0/P1/P2/P3 计划、逐项结账与并行分工 | 原 `docs/next-round-plan.md` |
| [runtime-setjmp-era.md](runtime-setjmp-era.md) | 0.287 前的 setjmp/handler 记录异常口径（已被表驱动异常取代） | 原 `docs/runtime.md` §异常 |
| [runtime-0.271-0.300-addendum.md](runtime-0.271-0.300-addendum.md) | 0.271–0.300 的运行时改动补记 | 原 `docs/runtime.md` 文末 |
| [codegen-0.271-0.300-addendum.md](codegen-0.271-0.300-addendum.md) | 0.271–0.300 的新增快路径与融合补记 | 原 `docs/codegen.md` 文末 |
| [compat-perf-0.480.md](compat-perf-0.480.md) | 0.470/0.480 口径的性能对比大表（墙钟倍数、内置对比、range 说明） | 原 `docs/compatibility.md` §四 |
| [testing-status-0.470.md](testing-status-0.470.md) | 0.470 口径的并行度扫描、12 基准指令数基线、闸门总耗时快照 | 原 `docs/testing.md` |
| [testing-cpp.md](testing-cpp.md) | C++ 编译器时期的 `tools/checkall.sh` 全闸门说明（旧选项、并行度、路径与测试数） | 原 `docs/testing.md`（2026-12-18 归档） |
| [development-cpp.md](development-cpp.md) | C++ 编译器时期的构建、测试、调试、代码风格与扩展 checklist | 原 `docs/development.md`（2026-12-18 归档） |
| [architecture-cpp.md](architecture-cpp.md) | C++ 编译器时期的阶段流水线、类型穿过边界的契约、数据所有权与调用链 | 原 `docs/architecture.md`（2026-12-18 归档） |
| [targets-0.738-0.842.md](targets-0.738-0.842.md) | 0.738–0.842 的 Win64 移植逐版本记录（当前目标状态见 [targets.md](../targets.md)） | 原 `docs/targets.md`（2026-12-19 归档） |
| [win-port-context-cpp.md](win-port-context-cpp.md) | C++ 编译器时期的 Win64 移植公共上下文（已失效的路径与 ABI 说明） | 原根目录 `WIN_PORT_CONTEXT.md`（2026-12-19 归档） |
| [big-landing.md](big-landing.md) | 0.356 时期 BigInt 候选（big2）落地与未完成项记录 | 原 `docs/big-landing.md` |
| [cffi-design.md](cffi-design.md) | C FFI 先验：免写直调 + dlopen 的审计/设计/薄原型 | 原 `docs/cffi-design.md` |
| [cpybridge-design.md](cpybridge-design.md) | cpybridge：CPython 接入先验设计（薄原型 + 实测） | 原 `docs/cpybridge-design.md` |
| [contract-migration.md](contract-migration.md) | 0.870 契约迁移清单快照与扫描进度 | 原 `docs/contract-migration.md` |
| [daily-corpus.md](daily-corpus.md) | 日常级脚本语料对拍与性能报告 | 原 `docs/daily-corpus.md` |
| [decorator-modeling-design.md](decorator-modeling-design.md) | 装饰器建模（contextmanager/singledispatch/coroutine）设计与结论 | 原 `docs/decorator-modeling-design.md` |
| [exc-frame-cleanup.md](exc-frame-cleanup.md) | 被跳过帧的 RC 槽释放（Z2 设计稿） | 原 `docs/exc-frame-cleanup.md` |
| [exc-path-performance.md](exc-path-performance.md) | 异常抛出路径性能现状（2026-11-27） | 原 `docs/exc-path-performance.md` |
| [exc-semantics.md](exc-semantics.md) | 异常语义清单（Z2/Z3 改造前历史快照） | 原 `docs/exc-semantics.md` |
| [iteration-roadmap.md](iteration-roadmap.md) | 下一阶段迭代路线图（BigInt/引用泄漏/日常语料） | 原 `docs/iteration-roadmap.md` |
| [mem-rc-header.md](mem-rc-header.md) | RC 头 64 字节构成与压缩评估（未实现） | 原 `docs/mem-rc-header.md` |
| [nan-boxing-design.md](nan-boxing-design.md) | NaN-boxing 设计与可行性量测（M4） | 原 `docs/nan-boxing-design.md` |
| [nightly-2026-11-25.md](nightly-2026-11-25.md) | 0.499–0.514 夜间轮汇总 | 原 `docs/nightly-2026-11-25.md` |
| [nightly-roadmap.md](nightly-roadmap.md) | 2026-11-23 夜间迭代路线图 | 原 `docs/nightly-roadmap.md` |
| [nightly-summary.md](nightly-summary.md) | 2026-11-22/23 夜间迭代与语义审计总结 | 原 `docs/nightly-summary.md` |
| [next-round-plan.md](next-round-plan.md) | 0.951 起的当前轮路线图与逐轮记录（历史快照） | 原 `docs/next-round-plan.md` |
| [optimization-roadmap.md](optimization-roadmap.md) | 性能优化自主迭代 Roadmap | 原 `docs/optimization-roadmap.md` |
| [overnight-plan.md](overnight-plan.md) | 今晚自主迭代计划（0.333–0.341） | 原 `docs/overnight-plan.md` |
| [package-management-design.md](package-management-design.md) | 包管理设计先验：依赖图、锁、MVS、缓存与六阶段路线 | 原 `docs/package-management-design.md` |
| [r44-corpus-gaps.md](r44-corpus-gaps.md) | R44 自举 canonical 缺口分桶、掩蔽分析与路线图 | 原 `docs/r44-corpus-gaps.md` |
| [roadmap.md](roadmap.md) | 旧路线图（0.951 快照） | 原 `docs/roadmap.md` |
| [self-hosting.md](self-hosting.md) | 自举路线：缺口审计、分阶段计划与 fixed-point 验收口径 | 原 `docs/self-hosting.md` |
| [selfhost-train.md](selfhost-train.md) | 自举验证队列说明（同机多 worktree） | 原 `docs/selfhost-train.md` |
| [stdlib-batch1.md](stdlib-batch1.md) | 标准库拓宽第一批（decimal/fractions 评估等） | 原 `docs/stdlib-batch1.md` |
| [stdlib-batch2.md](stdlib-batch2.md) | 标准库拓宽第二批（libcurl 等） | 原 `docs/stdlib-batch2.md` |
| [stdlib-batch3.md](stdlib-batch3.md) | 标准库自举第三批（urllib.parse/secrets/calendar 等） | 原 `docs/stdlib-batch3.md` |
| [stdlib-batch4.md](stdlib-batch4.md) | 标准库自举第四批（tarfile） | 原 `docs/stdlib-batch4.md` |
| [stdlib-batch6.md](stdlib-batch6.md) | 标准库自举第六批（statistics） | 原 `docs/stdlib-batch6.md` |
| [stdlib-batch7.md](stdlib-batch7.md) | 标准库自举第七批（configparser 重做） | 原 `docs/stdlib-batch7.md` |
| [stdlib-gaps.md](stdlib-gaps.md) | 标准库覆盖缺口评估（任务 L） | 原 `docs/stdlib-gaps.md` |
| [stdlib-round2.md](stdlib-round2.md) | 标准库第二轮优化（stdlib-opt2） | 原 `docs/stdlib-round2.md` |
| [str-codepoints.md](str-codepoints.md) | 字符串码点语义设计（UTF-8 字节存储 + nchars 缓存） | 原 `docs/str-codepoints.md` |
| [testing-round-records.md](testing-round-records.md) | 测试与闸门逐轮实测记录（Win64 旧基线、P28–P37、标准库长尾批次、宿主升级、CI 复测、P0 清理、表驱动测试、性能与冷自编核算） | 原 `docs/testing.md`（2026-12-26 归档） |
| [dynamic-values-r144.md](dynamic-values-r144.md) | R144 动态值矩阵历史审计（当前实现见 [dynamic-representation.md](../dynamic-representation.md)） | 原 `docs/dynamic-values.md`（2026-12-26 归档） |

# B 组 · 架构设计与演进性评审（pyadamas 0.952 开发中）

> 评审对象：`/src/luo-proj/pyadamas`，HEAD `6f975ff8`（比 lead 说的 `5307291d` 晚一个提交：修 isinstance 对内建异常类名目标）。
> 评审期间工作区有**另一路在途改动**（`git diff --stat`：runtime/rt_internal.h、runtime/rt_list.c、src/backend/call_rt.cpp、src/ir/rtfn.def、src/ir/rtfn.h、src/ir/rtfn_names.h，共 6 文件 +28 行，正在加 RtFn `MinMaxByKeys`）。
> 本报告不基于这些改动下结论。注意：`bash tests/check_size.sh` 当前在 `--check-groups` 处判红（`def=i5 call_rt=i4`），这是该在途改动造成的；HEAD 上 `MinMaxByKeys` 尚不存在，不是基线缺陷。
> 口径：`[实测]` = 本次在本机实跑/静态计数（命令在 §1）；`[记录]` = 仓库文档既有实测，本轮未复测；`[估算]` = 外推，不可当结论引用。

## 0. TL;DR

### 0.1 评分卡（1–5，分越低越该动）

| 维度 | 分 | 一句话依据 |
|---|---|---|
| 分层（真实依赖 DAG） | 3 | 主流水线（syntax→typecheck→lower→opt→backend）是真的；但有 7 对目录级双向边，其中 typecheck↔ir / typecheck↔driver / opt↔backend 是成规模的模型放错层；`tools/check_layers.sh` 只查 7 条禁止边，全部反向边不在检查内 `[实测]`。 |
| 内聚（目录/类一句话说清） | 3 | lower 30,409 行/80 文件 = 6 个语义域（own/eh/flow/obj/rt/containers/expr/stmt）挂在 1 个 `Lowerer`（292 个方法）上；driver 5,398 行里 1.9k 行是只服务 `resolve` 的 pya.lock 子系统，build/缓存/链接/CLI 混在 4 个文件里 `[实测]`。 |
| 可扩展（加指令/内建/pass） | 4 | `rtfn.def`（774 条）+ `gen_rtfn.py` 三个一致性检查是「单一真相 + 生成器校验」的范本；加 IrOp 有 `-Werror=switch` 兜底；加 pass 是 3–4 处机械改动；加 type 最贵。 |
| 构建与增量 | 3 | 改 `typecheck/typecheck.h` 波及 **184/211** 个 TU（87%），只因为 `ir/module.h:15` 一行 include；多模块构建串行（`driver/build.cpp:856-885`）；clean build 0.732 记录 122.1s，TU 数已从 159→211 `[记录+实测]`。 |
| 可测试性 | 4 | 677 个 tests/run 用例、difftest、12 项 ctest、1.5 分钟 quick 闸门；但无结构化诊断（`--json` 对诊断是空操作）、无结构指标闸门（modularization 第 5 步未做）。 |
| 配置面 | 2 | 全仓 256 个 `PYADAMAS_*` 唯一名（src 91、runtime 129），其中 src 里 64 个是 getenv 直读，`docs/experiment-switches.md` 只登记 33 个；缓存键的 codegen 开关是手工白名单（23 个），与 64 个读取点之间没有自动对账。 |
| 文档一致性 | 2 | `docs/architecture.md:63` 写「严格单向，没有环」、`:77` 写「任何阶段都不 include 它们」，与 14 条 typecheck→driver 等实际边矛盾；`docs/modularization.md:7` 基线（124 cpp/49 h/73.9k 行）与现状（211/84/96,091 行）差 30%。 |
| 错误与诊断 | 3 | 四类错误模型里三类同构 `{line,col,msg}`，`report()` 统一格式 `driver/util.cpp:82`；跨模块错误能落到各自 `u.path/u.source`（好）；但无 error code / severity / JSON，IDE/CI 只能解析 stderr。 |
| 缓存正确性 | 4 | 模块缓存 = 内容寻址 + manifest 逐字段校验 + 原子写 + flock 淘汰；整程序缓存键由真实链接输入推导（`build.cpp:940-950`）。扣分项：目录键不含编译器版本（靠 manifest 兜底）、codegen 开关清单手工维护。 |

加权（分层 .20/内聚 .15/扩展 .15/构建 .15/测试 .10/配置 .10/文档 .05/错误 .05/缓存 .05）≈ **3.1/5**。
判断：**工程纪律（闸门、差分、逐字节可比、判负归档）明显强于架构抽象**。这套代码能优雅地再长 2×，但需要先把「模型放错层」和「配置面」两笔债还掉，否则每次加语义都会先改共享头、再全量重编、再手工补缓存键。

### 0.2 三条最高杠杆建议

**L1 · 模型归位、反向依赖清零（P0，2–4 人日）**
做什么：① `ir/module.h`/`ir/types.h` 改 include `typecheck/types.h`（不再拖 `typecheck.h`）；② `builtin_module`/`reject_message` 声明从 `driver/build.h` 搬到 `typecheck/builtin_sigs.h`；③ `devirt_module` 调用从 lower 移到 driver，删 `lower/class*.cpp` 的死 include；④ `opt/vect_planner*`（2,863 行）移到 `backend/`；⑤ `check_layers.sh` 扩成 9×9 白名单 + 冻结违规数。
收益：`typecheck.h` 传递扇入 184→118（模拟实测，`[实测]`）；清掉 4 个成规模目录环后 architecture.md 的「单向」重新为真；`check_layers` 从 7 条抽查变成全量可执行契约。
成本：纯移动/改声明/改 include，无行为变更；风险：低（验收 = 全量 asm 逐字节 + 套件 + 每步 ninja 重编 TU 数）。

**L2 · 配置面收敛为单一注册表 + 缓存键覆盖测试（P1，2–3 人日）**
做什么：把编译器侧 `PYADAMAS_*` 收敛成一张 `.def`（名字/类别/默认/是否影响 codegen/文档锚点），用生成器产出现有清单和 `toolchain_id` 的 codegen 键集合；新增测试：对每个「影响 codegen」的开关翻转一次，断言编译命令里的 toolchain 指纹变化/缓存不复用。
收益：消灭「新实验开关忘了进缓存键 = 静默用错二进制」这一类正确性洞（0.951 审计已修过一次，但机制仍是手工白名单）；`docs/experiment-switches.md` 覆盖率可从 33/64 提到可校验的 100%。
成本：中低；风险：中（要动 `main.cpp` 的 `setup_program` 370 行分派），可用「注册表先只读、旧代码保留」的并行期过渡。

**L3 · 架构约束闸门化（P0 起持续，1–2 人日一次性）**
做什么：`check_layers.sh` 白名单化并入 `check_size.sh`；把 `tools/opt_stats.sh` 的「0 命中 SUSPICIOUS」+ 头文件扇入/类规模预算放进**周期**闸门（周/发版，不进 quick）；加一条「文档数字校验」：architecture/modularization 里标 `[实测]` 的数字必须附可复现命令或脚本。
收益：防 `promote_globals_in_loops` 式「pass 自写入以来从未生效」（docs/optimization-roadmap.md:235-246 的真实教训）复发；防 1200 行上限贴边后的再次膨胀；把「文档说错」从人肉评审变成红灯。
成本：低；风险：低（只加脚本，不动编译器）。

## 1. 量化现状

复现命令（均在仓库根）：
`find src -name '*.cpp' | wc -l`、`wc -l src/*/*.cpp src/*/*.h src/main.cpp`、`grep -rn '#include "' src | ...`（自写 40 行 include 图脚本，等价 /tmp/incgraph.py）、`grep -rhoE 'PYADAMAS_[A-Z0-9_]+' src | sort -u | wc -l`、`grep -rn opt_stats_run src/opt/opt.cpp`。

### 1.1 规模与负荷（`[实测]`）

| 目录 | 行数 | 文件 | 占比 | 备注 |
|---|---|---|---|---|
| lower | 30,409 | 80 | 31.7% | 最大单文件 `call.cpp` 1,199 行（上限 1,200）；292 个 `Lowerer::` 方法 |
| typecheck | 16,880 | 41 | 17.6% | `types.h` 1,123 行（次级共享模型） |
| backend | 16,330 | 62 | 17.0% | 209 个 `AsmGen::` 方法；协作对象已抽出 Frame/Emitter/TagLower/RegAlloc |
| opt | 9,421 | 29 | 9.8% | 其中 vect_planner* 2,863 行实际是后端 pass |
| driver | 5,398 | 26 | 5.6% | build.cpp 977 / lock.cpp 894 / modules.cpp 498 / manifest.cpp 481 |
| ir | 5,363 | 16 | 5.6% | `module.h` 112 行却是 156 TU 的传递依赖 |
| syntax | 5,277 | 17 | 5.5% | — |
| cimport | 3,826 | 11 | 4.0% | 与 typecheck 双向依赖 |
| common | 2,209 | 12 | 2.3% | `pa_format.h` 201 TU 传递扇入 |
| main.cpp | 978 | 1 | 1.0% | 19 个项目头（覆盖全部阶段） |
| **合计** | **96,091** | **295（211 cpp / 84 h）** | — | 9 个目录 + 根 `main.cpp` |

对照 `docs/modularization.md:7` 的 0.581 基线（124 cpp / 49 h / 73,900 行）：8 个月增长 **+70% cpp、+30% 行数**。
`tests/check_size.sh`：文件上限 1,200 全绿（最大 1,199）；函数 >300 行**仅警告**，实测 28 条（`opt/vect_planner_loop.cpp:30` 1,134 行、`typecheck/builtin.cpp:11` 737 行、`lower/borrow.cpp:95` struct BorrowPass 737 行、`lower/impl.h:46` class Lowerer 631 行）。

### 1.2 真实 include 图：跨目录边与反向边（`[实测]`，次数 = include 行数）

主要正向边：lower→common 65、typecheck→common 36、backend→common 29、driver→common 18、syntax→common 17、driver→ir 12、backend→ir 9、driver→syntax 9、ir→common 8、lower→ir 7、driver→typecheck 7、cimport→common 7。

**反向/成环边（决策相关）**：

| 边 | 次数 | 具体用法（`path:line`） | 定性 |
|---|---|---|---|
| typecheck→ir | 25 | 25 个 typecheck .cpp 全为 `#include "ir/module.h"`（取 `ModuleInfo`/`ImportedClass`/`StructInfo`，即跨模块接口模型） | 模型放错层：接口模型被前端依赖 |
| ir→typecheck | 2 | `ir/module.h:15`、`ir/types.h:12` include `typecheck/typecheck.h`（取 `TypePtr/ClassInfoPtr/FuncInfoPtr`） | 模型放错层；与上一条构成目录环 |
| typecheck→driver | 14 | 14 个 .cpp `#include "driver/build.h"`，实际只用 `builtin_module()`/`reject_message()` 的**声明**（定义在 `typecheck/builtin_sigs.cpp:34,737`） | 纯声明放错文件（最便宜的一笔债） |
| opt→backend / backend→opt | 10 / 2 | `opt/vect_planner*.cpp` 5 处 include `backend/impl.h`；`backend/impl.h:40,45` include `opt/vect_planner.h`、`opt/vect_rules.h` | 向量化器是后端 pass，却住在 opt 目录 → 目录环 |
| lower→opt | 3 | `lower/lower.cpp:5,817` 真调用 `devirt_module()`；`lower/class.cpp:6`、`lower/class_misc.cpp:6` 是**未使用 include** | 1 条真职责倒置 + 2 条死 include |
| ir→driver | 2 | `ir/deps_json.h:11` include `driver/build.h`（取 `Program`）、`ir/deps_json.cpp:9` include `driver/modules.h` | `deps --json` 是驱动数据平面，放 ir 目录 |
| common→ir | 2 | `common/block_bitset.h:19`、`common/tag_defs.h:19` include `ir/types.h` | 底层依赖中层：common→ir→typecheck→common/ast.h 成链 |
| cimport→typecheck | 1 | `cimport/native_sigs.h:54` include `typecheck/typecheck.h`（取 `TypeChecker::parse_annotation_for_decl`） | 服务属 typecheck，文件位置错 |
| driver→backend/lower | 2 / 2 | driver 是流水线所有者 | 合法 |
| lower→typecheck | 1 | `lower/lower.h` 取 `TypeChecker&` | 合法（架构文档明确 lower 同时依赖 AST 与类型） |

`tools/check_layers.sh:23-29` 只检查 7 条禁止边：syntax→{typecheck,lower}、typecheck→{lower,backend}、lower→{backend,driver}、opt→driver。**它检查的边目前全部为 0，所以通过**；上表 7 对双向目录边没有一条在检查范围内。`tests/check_size.sh` 调用它，因此 `check_size` 通过不能证明分层正确。

### 1.3 头文件传递扇入 = 改动放大系数（`[实测]`，全仓 211 个 .cpp）

| 头 | 传递扇入 | 直接扇入 | 说明 |
|---|---|---|---|
| `common/pa_format.h` | 201 | 139 | 薄封装，扇入高但便宜 |
| `common/ast.h` | 197 | 18 | 经 `typecheck/types.h`、`ir/module.h` 扩散 |
| `common/token.h` | 197 | — | 语法/类型/降级全链 |
| `syntax/parser.h` / `lexer.h` | 193 | 15 / 8 | 同上 |
| `cimport/cimport.h` | 185 | — | 经 `typecheck.h:24` 进入几乎所有 TU |
| `typecheck/typecheck.h` | **184** | 42 | 改它 = 87% TU 重编；只因 `ir/module.h:15` 一行 |
| `typecheck/types.h` | 184 | — | 共享类型模型 |
| `ir/types.h` / `ir/ir.h` / `ir/module.h` | 161 / 159 / 156 | 6 / 15 / 43 | IR 模型，扇入大且内容重 |
| `lower/impl.h` | 71 | 72 | lower 80 个文件里 72 个直接 include |
| `backend/impl.h` / `core.h` | 43 | 43 | AsmGen 类体（拆分后遗症：声明扇入不变） |

**关键实验（模拟 cut）**：把 `ir/module.h:15`、`ir/types.h:12` 的 include 从 `typecheck/typecheck.h` 换成 `typecheck/types.h`，`typecheck.h` 传递扇入 **184→118**（-66 TU，-36%），`typecheck/types.h` 维持 184。即：**编辑 `TypeChecker` 类不再重编整个 backend/opt**。代价是 2 行（`[实测]` 静态模拟，非 ninja 实测）。
按 0.306 时代 74 TU/44.02s（`docs/compile-speed.md:§1`）线性外推，184 TU 一次重编 ≈100–120s `[估算]`；换 include 后 ≈65–75s `[估算]`。

### 1.4 Pass / RtFn / 配置面 / 闸门

| 项 | 值 | 证据 |
|---|---|---|
| pass 注册点 | 24 个 `opt_stats_run`，19 个不同变换，6 处重复调度（inline×2、forward_slot_loads×2、fuse_dict_tryget×2、if_convert×2、cse×2、fold×2 未注册） | `src/opt/opt.cpp:249-373` |
| pass 顺序 | 硬编码在单函数，依赖用注释写（如 `:275-282` exc_direct 依赖内联之后/块布局不变；`:302-316` ifconv#2 依赖 promote 把 global 变 slot） | `src/opt/opt.cpp` |
| 0 命中告警 | **已存在**：`tools/opt_stats.sh:11,130-155`（SUSPICIOUS + exit 1 + 5 个门控白名单） | 只是不在 quick 闸门 |
| RtFn | `rtfn.def` **774** 条（`grep -c '^RTFN('`）；`rtfn_names.h` 由 `tools/gen_rtfn.py` 生成，check_size 里有一致性/运行时符号/参数编组 3 个检查 | `src/ir/rtfn.def`、`tests/check_size.sh` |
| IrOp | 77 个枚举值；115 个文件引用 `IrOp::` | `src/ir/ops.h`、grep |
| `PYADAMAS_*` 唯一名 | 全仓 **256**（src 91 / runtime 129 / tools 32 / tests 45 / docs 164，去重后）；getenv 读取点全仓 240（src 108 / runtime 71） | grep 计数 |
| 其中 src 内 getenv 直读唯一名 | **64**；`docs/experiment-switches.md` 登记 **33** 个（51.6%） | grep + `grep -oE` |
| CLI | `parse_options` 22 个长选项 + `--help/--version` + 模式 11 个（tokens/ast/check/types/ir/asm/build/run/deps/cdecl/resolve） | `src/main.cpp:797-876,941-978` |
| 测试 | `tests/run` **677**；`tests/gate/quick.list` 130 行；ctest 12 项；0.951 记录 quick 1:26.69、全量套件 658-0/68.96s、difftest 595-0 | 本轮计数 + `docs/next-round-plan.md:§0` `[记录]` |
| 构建 | 211 个 C++ TU（0.306 时 89、0.728 时 159）；clean build 0.732 记录 122.1s | `docs/compile-speed.md:§11-13` `[记录]` |

**对 lead 口述数字的更正（可复现）**：我复现不出「src 234 / runtime 376 / tools 58 / 全仓 668」这组数。用 `grep -rhoE 'PYADAMAS_[A-Z0-9_]+' <dir> | sort -u | wc -l` 得唯一名 91/129/32，用 `grep -roE`（不去重）得出现次数 328/887/127；全仓 getenv **调用点**只有 240。结论方向不变（配置面远大于文档面），但**建议报告里不要引用 668**，改用「256 个唯一名、64 个编译器侧 getenv 开关」。

### 1.5 缓存键（正确性相关，`[实测]` 读码）

- 模块缓存目录键：`name + module_version + fnv1a64(source)`（`driver/build_cache.cpp:150-170`）。**不含编译器版本**。
- 缓存命中校验：manifest 逐字段比对 source_hash / target / module_version / **toolchain_id** / opt / fast_math / zero_cost_exc / ra_opt / vect / vect_fastfloat / avx2 / loop_opt / inline_opt / borrow_opt / str_iadd / list_suffix / type_tags / dynamic_big / lang_gaps + 依赖模块的 interface_hash（`driver/build.cpp:397-454`）。
- `toolchain_id` = `/proc/self/exe` 内容哈希 + `rt.o` 哈希 + `kModuleFormatVersion/kModuleAbiVersion` + nanbox 标志 + **手工 codegen 开关列表 23 个**（`driver/build_cache.cpp:100-143`，0.951 审计补的）。
- 整程序缓存键：每个 `.o`（含 runtime）内容摘要 + target + toolchain + gc/asan/cc flags + cimport 链接参数（`driver/build.cpp:940-950`，`driver/progcache.cpp:118`）。**这个设计是对的**：从真实链接输入推导，不从命令行选项猜。
- `--rebuild`：tools/tests/bench 共 **78** 处使用；`tools/abbench.sh:71` 注释写「modcache 的键不含编译器版本，必须 --rebuild」。该注释**已过时**：manifest 的 toolchain 校验含 exe 内容哈希（0.586 引入），换编译器必然 miss，`--rebuild` 现在是「测量隔离」而非正确性必需。

## 2. 评估框架：为什么用这些维度

评审对象不是单点代码质量，而是「给定 96k 行/211 TU/24 pass/774 RtFn，还能不能优雅长大」。因此用可量化的**变化放大系数**与**契约可执行性**：

1. **分层**：判据 = 依赖能否用一条规则描述、该规则是否被机器检查。指标：反向跨目录边数、双向边对数、`check_layers` 覆盖率、头文件传递扇入（= 改一行触发的 TU 数）。分层不是审美，是「改动成本的反向传播半径」。
2. **内聚**：判据 = 一个目录/类能否用一句话说清、状态与行为是否围绕同一概念。指标：目录语义域数、单类方法数、最大文件与 1200 上限的距离。
3. **可扩展**：判据 = 加一个 IrOp / RtFn / pass / builtin / 类型时，需要触达的文件数与「编译器能否在漏改时报错」。指标：rtfn.def 生成器、`-Werror=switch`、pass 注册点数。
4. **构建与增量**：判据 = 干净构建时间、单头改动重编 TU、多模块并行度、缓存键正确性。指标：传递扇入、TU 数、driver 里有无线程。
5. **可测试性**：判据 = 静默错值能否被差分抓、错误能否被机器消费、结构债能否被闸门抓住。指标：用例数、difftest、结构指标、诊断格式。
6. **配置面**：判据 = 状态空间是否可测、每个开关是否有登记/默认/缓存键/测试。指标：唯一名数、文档覆盖率、手工缓存键清单长度。2^k 个组合不可测，所以必须分层冻结，而不是「都留着、靠纪律」。
7. **文档一致性**：判据 = 文档断言是否对应可执行检查。没有检查的断言 = 不可信；`architecture.md` 的「严格单向」被 14 条边证伪就是例子。

演进性总判据：把规模翻倍到 ~20 万行/400 TU/40 pass 时，上述各项成本是线性还是超线性。当前**超线性项有三处**：共享模型头的扇入（每次语义改动全量重编）、lower/typecheck 单类聚合（并行 agent 冲突）、手工配置清单（新增开关必漏）。

## 3. 逐项分析（12 项）

### 3.1 文档分层与真实分层：7 对双向边、4 处成规模

- 症状：`docs/architecture.md:3`「七个阶段串成一条单向流水线」、`:63`「严格单向，没有环」、`:77`「任何阶段都不 include 它们（main/driver），也不互相跨层调用」。
- 证据：typecheck→driver 14、typecheck→ir 25、lower→opt 3、opt→backend 10、backend→opt 2、ir→driver 2、common→ir 2、cimport→typecheck 1（见 §1.2 表）。
- 根因：**不是有人不懂分层，而是 4 个共享概念被放进了消费它的层**：① 类型模型（`Type`）在 typecheck，IR 和 common 都要用；② 跨模块接口模型（`ModuleInfo`）在 ir，typecheck 要用；③ builtin 模块表声明在 driver 的 `build.h` 里，定义却在 typecheck；④ 向量化器在 opt 目录，实现却在 backend 的 AsmGen 语义里。
- 方案（最小改动版，按性价比排序）：
  1. `ir/module.h:15`、`ir/types.h:12` → `typecheck/types.h`（0.5 人日，无行为变更）；
  2. `builtin_module`/`reject_message` 声明搬到 `typecheck/builtin_sigs.h`，`driver/build.h` 反向 include 它（0.5–1 人日）；
  3. lower 的 `devirt_module` 调用移到 `driver/build.cpp`（lower_module 之后、optimize_ir 之前），删 2 个死 include（0.5 人日）；
  4. `git mv src/opt/vect_planner* src/backend/` + include 改名（1–1.5 人日，2,863 行纯移动）；
  5. `common/block_bitset.h`/`tag_defs.h` 用前向声明或薄别名头，去掉 common→ir（0.5 人日）。
- 成本/风险：合计 ~2–4 人日；纯移动，验收 = 全量 asm 逐字节 + 套件 + 每步 ninja 重编 TU 数。
- 验收方法：`check_layers.sh` 改成「9 目录 × 9 目录白名单 + 期望边数」；任何未登记边或数量增长即红。

### 3.2 typecheck.h 一行 include = 87% TU 重编（最大单点杠杆）

- 症状：改 `TypeChecker` 类（765 行的 `typecheck/typecheck.h`）要重编 184/211 个 TU。
- 证据：`ir/module.h:15`、`ir/types.h:12` 直接 include `typecheck/typecheck.h`，而 `ir/module.h` 被 156 TU 传递包含；`driver/build.h:14`、`cimport/native_sigs.h:54` 也各带一条。
- 根因：`ModuleInfo` 只需要 `TypePtr/ClassInfoPtr/FuncInfoPtr`（都在 `typecheck/types.h`），却 include 了带整个 `TypeChecker` 类的头；`ir/types.h` 同理。`Type` 模型与 `TypeChecker` 实现没有拆开。
- 方案：先做 2 行 include 切换（184→118，模拟实测）；再进一步若需要：把 `Type/ClassInfo/FuncInfo` 工厂与数据定义从 `typecheck/types.h`（1,123 行）移到 `common/types.h` 或新 `model/types.h`，`typecheck.h` 只留 checker（代价：一次全仓 include 改名 + 184 TU 重编一次；收益：ir/common 不再依赖 typecheck 目录）。
- 成本/风险：第一步 0.5 人日/低；第二步 2–3 人日/中（纯移动，asm 应逐字节不变）。
- 验收：`bash -c 'echo // >> src/typecheck/typecheck.h'` 后 `ninja -n` 数重编 TU，期望 ≤118（第一步）、≤42（第二步）。
- 跨组：A 组（抽象与契约）会关心 `Type` 模型的单一真相，建议合并立项。

### 3.3 lower 30.4k：一句「AST→IR 翻译」已经装不下

- 症状：lower 占 31.7% 源码，80 文件挂在 1 个 `Lowerer`（292 个方法）上；`impl.h` 679 行，72 个文件直接 include。
- 证据（按语义域分桶，`[实测]` 行数）：core/expr 9,477、rt（builtin+module+cinterop）5,548、obj（class/MI/method）4,821、stmt 3,300、containers 2,662、flow（gen/async/vthread）2,610、eh 1,646、own（borrow）1,233、共享头/上下文 1,428。
- 判断：这已经**不是「一个 pass」**，而是 6 个语义域共享一张 IR 构造 API。它之所以还能工作，是因为状态基本无全局、协作对象（`FuncCtx`、`BorrowPass`）已抽出、差异验证（asm 逐字节）极强。
- 方案（按域抽协作对象，不是按行切文件）：
  1. `ImportCtx`：module_aliases_/extern_globals_/imported_classes_/native_aliases_/pending_*（约 5 个字段 + 4 个文件）；
  2. `ClassLower`：classes_/class_ids_/class_attr_globals_/sealed_classes_/fn_owner_class_ + class*/method*/mi_thunk（约 4,821 行）；
  3. `ClosureAnalysis`：func_parent_/func_children_/func_roots_/closure_meta_ + 捕获分析；
  4. `BorrowPass` 已是独立 struct（`lower/borrow.cpp:95`），只需正式化接口。
- 成本/风险：6–10 人日 `[估算]`；风险中高（碰 30k 行里最核心的构造路径，只能靠 asm 逐字节 + difftest + 套件兜底）。
- **重要判断**：这一步的收益**不在编译时间**。`docs/modularization.md:§5.1` 已经用 AsmGen 实测证明「单类声明拆头不改变重编译代价」；Lowerer 的方法体本来就在 .cpp，改一行的增量已经是 1 TU。真正收益是：① 并行 agent 的合并冲突半径（80 文件改一个类）；② 新增语义（如新的 async 形态）时不用在 292 个方法里找位置；③ 评审可读性。因此它**排在 P2，触发条件是「并行开发冲突成为实际痛点」**，而不是「为了优雅」现在就做。
- 跨组：C 组（编译复杂度）会关心 lower 各段的渐进复杂度，建议合并看。

### 3.4 driver / main：四个子系统挤在 5.4k 行里

- 现状（`[实测]`）：build.cpp 977（pipeline+cache 使用）、build_cache.cpp 410（缓存/GC/flock）、lock.cpp 894 + lock_util 236 + sha256 132 + manifest.cpp 481 + build_manifest.cpp 205（**pya.lock 包管理子系统，共 1,948 行 = driver 36%**）、modules.cpp 498（模块表）、link.cpp 84 + link_win64 80、progcache.cpp 165、check.cpp 406。
- 证据：`driver/lock.h` 的外部消费者**只有 main.cpp**（`resolve` 模式）；build/run 主路径不读 lock。`build_cache.cpp` 顶部仍 include 全部前端/后端头（`common/ast.h`、`backend/codegen.h`、`lower/lower.h`、`typecheck/typecheck.h` 等），但文件里只有缓存函数——这是 `docs/refactor-plan.md:§1` 拆分做了一半的残留（缓存子系统搬出来了，但 include 没清）。
- 判断：包管理 1.9k 行是**有意的 P0-b 预付**（AGENTS.md §0 明确包管理放最后），本身隔离、有 ctest 覆盖；问题不是它存在，而是它让 driver 目录的「一句话职责」失效，并且 `build_cache.cpp` 的死 include 把「driver 依赖全阶段」的错误印象固化。
- 方案：① 删 `build_cache.cpp` 未使用的阶段 include（0.2 人日，编译时间小幅受益）；② `driver/pkg/` 子目录收纳 lock/manifest/build_manifest/sha256（纯移动）；③ main.cpp 的 11 个 `cmd_*` 按模式拆到 `driver/cli/`，main 只留 Options+dispatch（1–2 人日；main.cpp 是 25.5s 的重 TU，且 include 19 个项目头，拆完改 CLI 只重编 1 个小 TU）；④ `--locked/--manifest` 与 build 的关系在 architecture.md 里写清（当前文档完全没提包/锁）。
- 成本/风险：合计 2–3 人日；风险低（CLI 行为有 677 用例兜底）。

### 3.5 multi-module 构建是串行的；增量靠缓存不靠并行

- 证据：`driver/build.cpp:856-885` 的 `prepare_program` 是按 `p.order` 的 `for` 循环，逐个 `try_cache`/`build_unit`；driver 里没有任何 thread/fork/async（grep 仅命中文件名 `threading.py`）。每个模块内部通过 `cc` 汇编，链接一次。
- 影响：多模块编译墙钟 ≈ 模块数 × 单模块时间；6 模块 0.33s、3 模块 0.25s（`docs/compile-speed-throughput.md:§0` `[记录]`）。当前绝对值很小，**不是瓶颈**。
- 判断：现在做并行模块编译 ROI 低（0.07–0.33s 的基准规模）；触发条件 = 「真实用户程序模块数 ≥20」或「单模块 ≥200ms」。届时按依赖波次并行（imports 先完成，再并行兄弟模块），要处理 modcache 并发写（flock 已有基础）。
- 方案：P2 候选，3–5 人日 `[估算]`；不要现在做。

### 3.6 缓存：设计对，键的身份定义可以更硬

- 好的部分（保留）：内容寻址 + manifest 逐字段校验 + 原子写 + flock 淘汰（`build_cache.cpp` 注释与实现完整）；整程序缓存键从真实链接输入推导（`build.cpp:940-950`）——这两条比多数小语言编译器都硬。
- 问题 1：模块缓存**目录键不含编译器版本**（`set_cache_paths` 只用 module_version + source hash）。正确性由 manifest 的 `toolchain_id`（含 `/proc/self/exe` 哈希）兜底，所以**不是正确性洞**；代价是：每次重编编译器都让整棵 modcache 判失效（保守，但把「增量开发循环」的缓存收益吃掉了），且旧目录只能靠 GC 回收。`tools/abbench.sh:71` 的注释仍按旧语义写，会误导后来者。
  方案（1 人日）：目录键加 `toolchain_id` 的短哈希（类比 Go 的 `hashSalt`，`.ref_proj/go/src/cmd/go/internal/cache/hash.go:46-56`）；不同编译器版本各自有目录，天然消除陈旧目录复用与误读风险。
- 问题 2：`toolchain_id` 的 codegen 开关是**手工 23 项白名单**，而 src 里有 64 个 getenv 开关。0.951 审计已修一次「NO_BOUNDS 不进键写脏缓存」，但机制仍是「记得加」。候选漏项（`[实测]` 读取点，需要 owner 确认语义）：`PYADAMAS_MI_UNSAFE`（`typecheck/mi_guard.cpp:54` 直接放行 MI 检查）、`PYADAMAS_FORCE_UNKNOWN_INDEX`（`driver/build.cpp:756` 改 lowering）、`PYADAMAS_CDECL_CPP`（`cimport/cdecl.cpp:59` 影响 cpya 预处理）、`PYADAMAS_ALIGN_CHECK`（后端插 ud2，只影响自检）。
  方案：L2 注册表 + 生成 `toolchain_id` 的 codegen 集合 + 「翻转每个 codegen 开关，断言两次 build 的 manifest toolchain 不同」测试。**不要**靠 code review 守。
- 验收：现有 `tests/progcache.sh`、`ctest pyadamas_progcache` 保持绿；新增开关覆盖测试失败信息要能指出漏登记的开关名。

### 3.7 pass 管理：硬编码顺序是**对的**，缺的是「顺序契约」与「周期体检」

- 事实：24 个注册点、19 个变换、6 处重复（`opt.cpp:249-373`）；顺序依赖已用注释写清（exc_direct 必须在内联后、LICM 前；fuse_dict_tryget#2 依赖 promote_globals_in_loops；ifconv#2 同理）。
- 历史教训：`docs/optimization-roadmap.md:217-221,235-246` 明确记录「pass 的判据依赖另一个 pass 的产物，调度顺序就是隐式契约」，且真的发生过 `promote_globals_in_loops` 自写入以来从未生效（0.420 才修）。
- 关键判断：**不要做 pass registry + 声明式依赖求解**。理由：① 19 个变换的顺序是语义调优结果（哪些先跑能多命中），不是依赖图能自动推出的；② 本项目没有 LLVM 式 analysis manager / preserved-analyses 框架，注册表只能退化成「带名字的数组」，收益接近 0；③ codon 的 `PassManager`（`.ref_proj/codon/codon/cir/transform/pass.h`）和 LLVM 的 `PassManager`（`.ref_proj/llvm-project/llvm/include/llvm/IR/PassManager.h:157-190`）解决的是「上百 pass + analysis 失效」问题，规模不匹配。
- 真正该做的（低成本）：
  1. 注册点统一格式：`opt_stats_run("<name>", ..., /*deps=*/"...")` 或至少统一注释模板「依赖 X 已做 Y、必须早于 Z」——现在已有 90% 注释，补齐即可；
  2. 把 `tools/opt_stats.sh`（已有 SUSPICIOUS + exit 1，`:11,130-155`）放进**周期闸门**（周/发版跑 `--quick` 即可，12 基准约几十秒），并在 `docs/experiment-switches.md` 记基线，任何 pass 0 命中且不在白名单 → 红；
  3. pass 数量预算：`-O2` 注册点 ≤24、`-O3` 新增门控 ≤4（当前 -O3: inline_opt/borrow_opt/str_iadd/list_suffix），新增一条必须删一条或给出理由——防「pass 只加不减」；
  4. 单 pass 有效性门：新 pass 合入时必须在 `bench/compare` + `bench/realistic` 上给出 opt_stats 命中率与指令数收益（现有 flagbench 流程已能做）。
- 成本：1–2 人日；风险低。
- 跨组：C 组（编译复杂度）会算 pass 的渐进成本，顺序契约是他们评估 pass 组合爆炸的输入。

### 3.8 配置面：64 个编译器开关、33 个登记、23 个进缓存键

- 事实（见 §1.4）：src 91 个唯一名 / 64 个 getenv 直读 / 33 个在 experiment-switches 登记 / 23 个在 toolchain 键；runtime 另有 129 个名字（GC/分配器/线程诊断）。
- 分类（建议的三层，`[判断]`）：
  | 层 | 例子 | 契约 | 测试矩阵 |
  |---|---|---|---|
  | L1 稳定契约 | `-O0..-O3`、`--target`、`--fast-math`、`--asan/--ubsan`、`--zero-cost-exc` | 文档 + 语义测试 + 缓存键 | 全矩阵 |
  | L2 实验开关 | `PYADAMAS_VECT`、`BORROW_OPT`、`STR_IADD`、`LIST_SUFFIX`、`NanBox*`、`GC_*` | **必须**登记 experiment-switches + 进缓存键/运行期键 + A/B 证据 + 删除期限 | 逐开关 A/B，不进套件 |
  | L3 诊断 | `*_DBG`、`*_STATS`、`*_CHECK`、`*_VERIFY`、`*_TIMING`、`ALIGN_CHECK` | 只影响 stderr/自检，禁止改变产物；不进缓存键 | 不测 |
- 风险 1（静默行为分叉）：L2/L3 边界靠命名约定，没人检查。`PYADAMAS_ALIGN_CHECK` 会插 `ud2`——虽然只是自检，但它确实改变生成代码；如果哪天有人把它放进产品构建脚本，就是「默认路径悄悄变了」。建议 L3 开关统一加 `PA_DEBUG_ENV` 前缀校验：debug 构建才允许读，release 构建读到就 warn。
- 风险 2（启发式开关的确定性）：`driver/program_opts.cpp:15-19` 的 `type_tags` 按 `source.find("isinstance")` 自动开——**注释或字符串里出现 isinstance 就会改变表示层**，进而改变 asm/性能。0.951 已经把 `lang_gaps` 的 dataclass 判据从文本搜索改成 AST（`:38-60` 记录了「同一份代码只改注释，汇编就不同」的实测），但 type_tags 还是旧写法。建议同样改 AST（在 Call/Name 节点里找 isinstance），并保留「显式 =1/ =0」逃生口；文本搜索只作最后的保守回退。
- 风险 3：`docs/experiment-switches.md:1` 头部写「表内最新条目 0.711」，而表里已有 0.914–0.951 的条目——文档自身漂移。
- 方案（L2）：单一注册表（`.def`）+ 生成器（仿 `rtfn.def`/`gen_rtfn.py` 的成功模式）：每行 `{name, layer, default, affects_codegen, cache_key, doc_anchor}`；生成 `docs/experiment-switches.md` 的表格主体 + `toolchain_id` 的 codegen 列表 + `check_size` 的「登记覆盖率」检查（L2 必须 100% 登记；L3 禁止 affects_codegen）。
- 成本：3–5 人日；风险中（要动 `main.cpp:399-579` 的 370 行 setup）。验收：① 注册表与 grep 出的 getenv 名双向差集为空；② 开关翻转 → manifest toolchain 必变（测试）；③ 文档表 100% 由生成器产出。

### 3.9 错误与诊断：格式统一了，语义没结构

- 事实：四类错误模型（LexError/ParseError 异常、`TypeChecker::Diag{line,col,msg}` 收集、`LowerError{line,col,msg}` 收集、运行期 `pa_panic*` exit(1)）——架构文档 `docs/architecture.md:107-127` 的「三类错误三种形态」是刻意的（词法/语法首错即停，检查收集全报）。
- 好的部分（保留）：`report()` 统一成 `path:line:col: error: msg` + 源码片段（`driver/util.cpp:82`）；跨模块错误在各自模块的 `u.path/u.source` 上报告（`driver/build.cpp:495,748-751`）——**跨模块定位是对的**。
- 问题：① 诊断无 error code / severity / 稳定 JSON；`--json` 对诊断是空操作（`main.cpp:321` 注释「deps 只有 JSON 一种输出；--json 是显式别名」），即 `--json` 只服务 `deps`。② `pya-lsp`（独立仓库）只能解析 stderr 文本，格式一改就断——这是一个没有写下来的跨仓库契约。③ `report()` 是全局 stderr 直写，测试断言只能 grep 文本。
- 方案（1–2 人日，P1）：给 `Diag`/`LowerError` 加可选 `code`（如 `E1001`，先只在新诊断上填）；`report()` 增加 `--json-diagnostics` 模式逐行输出 `{file,line,col,severity,code,message}`；`--json` 语义收敛为「所有可机读输出」。风险低（纯输出层），验收：新增 3 个用例断言 JSON 可解析且字段稳定；difftest 不受影响（输出走 stderr）。
- 跨组：A 组（抽象与契约）会从「错误对象的契约」角度评审，建议合并。

### 3.10 测试与闸门：强，但在奖励「不动」而非「变好」

- 事实：677 个 tests/run、`tests/gate/quick.list` 130 行、ctest 12 项、difftest `-O0` vs `-O2`、check_size（1200 行 + rtfn 三校验 + 分层 7 条 + 文档链接 + `std::format` 禁令 + 重模板头禁令）、checkall quick 1.5 分钟 `[记录]`。
- 判断：**asm 逐字节闸门是对的**，不应改。它是「纯重构零行为变化」的可证明判据，modularization 每次拆分都靠它；问题不在它存在，而在于：① 结构指标缺位（modularization 第 5 步「单类方法 ≤60 / 字段 ≤40 / 头扇入 ≤15」未做，`docs/modularization.md:45-46`）；② `checkall --full` 的 perf 基线在本机 `perf_event_paranoid=4` 下是假红/假绿（`docs/next-round-plan.md:§0` 已记录 12/12 MISSING 判红、avx512 静默跳过仍记 PASS）——这是闸门可信度问题，比任何架构债都更该先修；③ 测试与实现耦合：677 个 run 用例是端到端，几乎没有单元测试（唯一 `src/opt/vect_rules_test.cpp` 40 条 static_assert）——可以接受（编译器的端到端价值更高），但「pass 内部判据」这类容易静默错的地方缺白盒测试。
- 方案：① 先修 perf 闸门（`next-round-plan §2.2` 已在排期，SKIP 必须显式）；② 结构指标以「只降不升」的预算入 check_size：先记录当前值（Lowerer 292 方法 → 预算 300；lower/impl.h 72 扇入 → 预算 75；类 ≥60 方法的新增必须拆），而不是一刀切 60；③ 新增 `src/opt/*_test.cpp` 式 static_assert 真值表，优先给 ifconv 判据、BCE 判据、vect 判据（vect 已有）。
- 成本：2–3 人日；风险低。

### 3.11 文档漂移：5 处「可执行断言 vs 实际」

| 文档 | 断言 | 实际 |
|---|---|---|
| `docs/architecture.md:63` | 严格单向无环 | 7 对双向目录边（§1.2） |
| `docs/architecture.md:77` | 任何阶段都不 include main/driver | typecheck 14 处 include driver/build.h |
| `docs/modularization.md:7` | 124 cpp/49 h/73,900 行 | 211/84/96,091（2026-12-08） |
| `src/opt/opt.h:9` | loop_opt 默认 0 全关 | `src/main.cpp:497` 默认 3（且 0.951 已修 `=0` 被静默忽略的 bug） |
| `docs/experiment-switches.md:1` | 表内最新条目 0.711 | 表里已有 0.914–0.951 |

- 方案：文档里的数字必须附可复现命令（仓库已有这条纪律，AGENTS.md §7）；再加一条脚本 `tools/check_doc_numbers.py`，对标注 `[实测]` 的关键数字做 grep 校验（行数、TU 数、pass 数、env 数）。成本 1 人日，收益是「文档可被信任」——这是 96k 行项目的隐性基础设施。

### 3.12 可扩展性触点 + 参考实现可借鉴的原则

| 扩展 | 触点 | 编译器能否兜底 | 评价 |
|---|---|---|---|
| 加 RtFn | `rtfn.def` 1 行 + runtime 1 函数 | 是：`gen_rtfn.py` 查 enum/符号/参数编组，check_size 强制 | **范本**，744 条零漂移 |
| 加 IrOp | `ops.h` enum + lower 发射 + backend 2–3 个 switch + opt（可能） | 是：`-Werror=switch` 在无 default 的 switch 上报错 | 好 |
| 加 pass | 新 .cpp + `opt.h` 声明 + `opt.cpp` 1 个注册点 + opt_stats | 部分：0 命中由 opt_stats 抓，但不在默认闸门 | 中 |
| 加 builtin | `builtin_sigs.cpp` 表 + lower/builtin 分派 + runtime | 否：漏 lower 分派是运行期/静默错，靠测试 | 中（这是 lower 30k 行的主要增长来源） |
| 加类型 | `typecheck/types.h` + 大量 switch（`TyKind` 消费点遍布 typecheck/lower/opt/backend） | 部分（enum switch） | 最贵；但加类型频率低 |

参考实现只读结论（原则，不是建议照搬）：
1. **Go build cache**（`.ref_proj/go/src/cmd/go/internal/cache/hash.go:46-56`、`cmd/go/internal/work/buildid.go:146`）：action ID = 所有输入的内容哈希 + **工具自身 ID**（`go tool -V=full` 的输出），并用 `hashSalt`（go 版本）保证不同版本不互用缓存。借鉴：我们的目录键应显式包含编译器身份，而不是靠 manifest 事后否决；`toolID` 用「问工具自己」而不是硬编码列表。
2. **LLVM PassManager**（`.ref_proj/llvm-project/llvm/include/llvm/IR/PassManager.h:157-190`）：pass 显式列出 pipeline，并返回 `PreservedAnalyses` 让 analysis 失效。借鉴：本项目没有 analysis 框架，所以**不需要**这套；但「每个 pass 显式声明它依赖/保留什么」这条纪律值得保留在注册注释里。
3. **Codon**（`.ref_proj/codon/codon/cir/transform/pass.h`）：`Pass` 有 `getKey/shouldRun/shouldRepeat`，`PassGroup` 支持重复跑。借鉴：我们的 `fold`/`inline`/`ifconv` 手工跑两遍，可以保留（规模小），但要写清「为什么是两遍、第二遍依赖谁」——现在是注释，建议进 opt.cpp 顶部的一张顺序表。

## 4. 目标状态与迁移序列

### 4.1 三个候选目标架构

| 方案 | 改什么 | 不改什么 | 人月 | 风险 | 何时选它 |
|---|---|---|---|---|---|
| **A 保守修补** | 只做 L1 的 include/声明/目录移动 + 文档修正 + check_layers 白名单；pass/配置/诊断不动 | 所有类结构、目录划分、缓存键 | 0.1–0.2 | 低 | 团队 ≤2 人、近期目标全是语言特性（0.96 前不想停）；但「每次加语义全量重编」的成本会继续单调上升 |
| **B 中间层收敛（推荐）** | A + 抽 `model/` 共享契约层（Type/ModuleInfo/ProgramOptions 的声明归位）+ 配置注册表 + 诊断 JSON + driver 拆 cli/pkg + 结构指标闸门 | 不改 pass 调度方式、不拆 Lowerer/TypeChecker 类、不做并行构建 | 0.6–0.9 `[估算]` | 中 | 0.952–0.96 之间插入 2–3 个架构小轮；有并行 agent（合并冲突真实存在）；P0-b 包管理/LSP 要动 driver 与诊断 |
| **C 大重构** | B + Lowerer 拆 4–5 个协作对象（30k 行）+ TypeChecker 拆分析器 + pass 注册表 + 并行模块构建 + 目录按阶段重排 | 仍不改 IR 结构（非 SSA 已判负）、不改缓存/运行期设计 | 2.5–3.5 `[估算]` | 高（碰 lower/typecheck 核心，asm 逐字节只能证明「没改行为」，证明不了「重构正确」；需要更强语义测试） | 团队 ≥3 人持续投入、语言特性进入平台期、或单次全量重编 >3 分钟/并行冲突每周 ≥2 次 |

**推荐 B，理由**：ROI 最高的 4 笔债（模型放错层、共享头扇入、配置清单、诊断可机读）都在 B 的范围内，且全是「纯移动 + 加校验」的低风险动作；C 里最贵的两项（Lowerer 类拆分、并行构建）当前收益无法用数字证明（前者只省冲突不省编译时间，后者绝对值 0.07–0.33s），应等触发条件。

### 4.2 迁移序列（P0 → P1 → P2，写清解锁关系）

**P0（0.952 内，2–4 人日，与语言特性并行不冲突）**
1. P0-1 include 归位（§3.2 第一步）：`ir/module.h`、`ir/types.h` → `typecheck/types.h`。解锁：改 `typecheck.h` 的重编面从 87% 降到 56%。
2. P0-2 声明归位（§3.1-2）：`builtin_module`/`reject_message` → `typecheck/builtin_sigs.h`。解锁：typecheck→driver 归零，check_layers 才能把 driver 列入「禁止被 typecheck include」。
3. P0-3 lower 的 devirt 调用上移 + 删死 include（§3.1-3）。解锁：lower→opt 归零。
4. P0-4 `opt/vect_planner*` → `backend/`（§3.1-4）。解锁：opt↔backend 双向边归零。
5. P0-5 `check_layers.sh` 全对全白名单 + 冻结违规数（§3.1 验收）。**必须放在 P0-1..4 之后**，否则白名单里全是待修项、失去红灯意义。
6. P0-6 文档修正 5 处（§3.11）。与代码改动同 PR，避免再次漂移。
验收：全量 asm 逐字节（现有流程）；套件 677+；difftest 绿；每一步记录 `ninja -n` 的重编 TU 数（P0-1 期望 184→118）；`check_layers.sh` 显示 0 未登记边。

**P1（0.953–0.955，6–10 人日）**
1. P1-1 `model/` 层：`ModuleInfo/ImportedClass/StructInfo` 出 ir/module.h，`ProgramOptions` 出 Program，声明 `TypePtr` 前向。依赖 P0-2/P0-5（否则 gate 会红）。解锁：typecheck→ir 从 25 降到 0；`ir/module.h` 不再拖 typecheck。
2. P1-2 配置注册表 + 生成器 + 缓存键覆盖测试（L2）。依赖 P1-1（`ProgramOptions` 归位后才有单一入口）。解锁：新增实验开关的流程从「记得改 5 个地方」变成「改 1 个 .def + 跑测试」。
3. P1-3 诊断 JSON（§3.9）。独立，可与 P1-2 并行。解锁：pya-lsp / CI 的稳定契约。
4. P1-4 opt_stats 周期闸门 + pass 注册注释规范（§3.7）。独立。解锁：pass 增删有体检。
5. P1-5 driver 拆 cli/pkg + build_cache.cpp include 清理（§3.4）。依赖 P0-2（driver/build.h 瘦身）。解锁：main.cpp 不再是全阶段重 TU；包管理代码可整体冻结/演进。
验收：same as P0 + 结构预算（Lowerer 292/预算 300、lower/impl.h 扇入 72/预算 75、类 ≥60 方法白名单）；`check_doc_numbers.py` 绿。

**P2（按触发条件，不排日期）**
1. P2-1 Lowerer 协作对象抽取（§3.3）：触发 = 并行 agent 每周 ≥2 次在 lower 冲突，或加新语义需要改 >5 个 lower 文件；量级 6–10 人日。依赖 P1-1/P1-5（共享模型与 driver 稳定后再动 30k 行）。
2. P2-2 并行模块构建（§3.5）：触发 = 真实程序模块数 ≥20 或单模块 ≥200ms；量级 3–5 人日。依赖 P1-2（缓存键稳定，避免并发写脏）。
3. P2-3 `Type` 模型迁到 `common/types.h`（§3.2 第二步）：触发 = 需要让 ir/工具在没有 typecheck 的情况下独立工作（如 pya-lsp 复用 IR）；量级 2–3 人日。
4. P2-4 typecheck.h Pimpl/前向声明（进一步降扇入）：触发 = 仍然频繁改 `TypeChecker` 类；量级 2–3 人日。
**明确不做**（沿用判负 + 本文判断）：SSA / 槽位 SSA（`docs/ir.md:13-25`，vreg 已天然 SSA：202 vreg/0 多重定义）；pass 依赖求解器/analysis 框架；Lowerer 按文件行数切分（不改变耦合，只改路径）；模块缓存默认跨编译器版本复用（安全优先）；并行构建提前做。

## 5. 保留清单：这些设计是对的，不要动

1. **7 阶段流水线 + 每阶段的输入/输出/失败方式**（`docs/architecture.md:19-31`）：主路径的单向性是真实的，stage 边界（lexer→parser→desugar→typecheck→lower→opt→codegen）没有反向调用；坏的是共享模型的位置，不是阶段划分。
2. **ClassInfo 单一布局真相**（architecture.md:45-52）：字段顺序/槽位/vtable 只有一份，lower 只读不算——这是多继承/布局类 bug 没有失控的原因。
3. **IR 自带类型、非 SSA 的 vreg+slot 设计**（`docs/ir.md:13-25`）：revert 的教训已写清（0.202 vreg/0 多重定义），**不要再提 SSA 化**。
4. **`rtfn.def` 单一来源 + 生成器 + 三重校验**（774 条，`tests/check_size.sh`）：这是全仓最好的扩展点设计，新增 RtFn 的成本是 1 行 + 1 个 C 函数。配置面/诊断都应该抄这个模式。
5. **模块缓存的内容寻址 + manifest 校验 + 原子写 + flock 淘汰**（`driver/build_cache.cpp:150-410`）：设计完整、注释解释了每一条安全性质（包括「缓存命中条目很旧却正被使用」的并发场景）。
6. **整程序缓存键从真实链接输入推导**（`driver/build.cpp:940-950`）：不从选项名单猜，避免「漏一项 = 静默用错二进制」。
7. **AsmGen 协作对象抽取（Frame/Emitter/TagLower/RegAlloc/VectPlanner）**：已完成且验证充分（`docs/modularization.md:§6`），**不要再重排**；它把「改函数体 = 1 TU」从 54s 降到 7.9s，是有真实收益的。
8. **词法/语法抛异常、类型/降级收集错误的非对称错误模型**（architecture.md:107-116）：有理由（首错即停 vs 一轮报完），不要为了「统一」抹平。
9. **判负归档与显式报错的已删开关**：`PYADAMAS_RA_SPLIT/RA_GRAPH/SPLIT_MAXREG` 设了直接 rc=2 报错（`src/main.cpp:428-449`），防止 A/B 脚本拿到假数据——这个模式应该推广到所有已删实验。
10. **1200 行硬上限 + check_size 的工程检查组合**（文件行数 + rtfn 一致性 + 文档链接 + format/重模板头禁令）：是 96k 行没有腐烂成 5k 行巨兽的唯一原因；只建议**增加**结构指标，不建议放宽。
11. **quick 闸门 1.5 分钟 + difftest 差分 + `--rebuild` 的 A/B 纪律**：日常迭代速度的基础；`tools/abbench.sh` 的「独立 worktree + 交替轮转 + 打乱顺序」方法论是全仓最值得抄的工程实践。
12. **无文件级可变全局状态**（modularization §1：1 个 static）：这让并行 agent 与多实例编译器（pya-lsp）能共存；任何重构都不要引入全局注册表式可变状态。

## 6. 开放问题（需要 lead/owner 拍板，≤5）

1. **0.952–0.96 的排序**：P0 只有 2–4 人日、可以与语言特性并行；但 P1 的 6–10 人日要不要在 0.96 前占一个“架构小轮”，还是全部推迟到 1.0 后？（我的建议：P0 立刻做，P1 拆成两个半轮插在 feature 之间，因为每拖一轮，新增的 lower/builtin 代码都会扩大 P2-1 的成本。）
2. **模块缓存是否要支持「同一份源码跨编译器版本复用」**：现状是 manifest 用 exe 哈希保守失效（正确但每次重编编译器冷缓存）。P0 加上目录键 salt 后，要不要顺便接受「旧编译器缓存可被新编译器显式复用」？（我的建议：不。安全优先，salt 只解决目录卫生；跨版本复用需要 ABI/语义兼容证明，收益不抵风险。）
3. **配置面原则**：是否拍板「稳定契约走 CLI/-O 档，`PYADAMAS_*` 只允许实验与诊断」？并冻结新增「会改变 codegen 的环境变量」——以后这类开关必须走 opt 档/CLI/注册表？（不拍板的话，L2 的 64→收敛没有制度支撑。）
4. **文档数字是否入闸**：`tools/check_doc_numbers.py` 会要求每个 `[实测]` 数字附命令，维护成本约 0.5 人日/轮。接受还是维持「人工纪律」？
5. **P0-b 包管理排期**：driver 里 1.9k 行 pya.lock 子系统当前只服务 `resolve`。在 P0-b 排期前，是否冻结其扩展（只修 bug 不加功能），避免架构轮与包管理轮互相踩？（我的建议：冻结，P1-5 先把它移进 `driver/pkg/` 隔离。）

---

*附：本报告所有 `[实测]` 数字的复现命令集中在 §1；评审未运行全量构建/测试套件（遵守只评审纪律），涉及编译时间的数字均标 `[记录]`/`[估算]`。*

> **预算备注（2026-12-09）**：AsmGen 字段预算 59→60 —— R4 stringdict 需要 `inline_strdict_` 一个开关字段（与既有 `inline_opt_` 同形）；这是「有理由放宽」而非隐性增长，其他字段未动。
> **预算备注（2026-12-09 R7）**：AsmGen 方法预算 223→225 —— 新增两条前向融合判据 `can_fuse_index_load_cmp` / `can_fuse_load_global_direct`（各一方法）；字段预算不变（60）。
> **预算备注（2026-12-09 R8，collatzint）**：AsmGen 方法预算 225→226 —— 新增零值测试融合判据 `mask_zero_test`（一条方法，见 `docs/arch/43-r8-testfuse.md`）；字段预算不变（60，融合状态全部是 `gen_block` 的局部变量，不进类成员）。

> **预算备注（2026-12-10 R9）**：AsmGen 方法 226→228、字段 60→62 —— R9 的下标 unchecked 快路径新增两条判据与两个开关字段（`PYADAMAS_IDX_FAST`），有理由放宽并在此记录。
> **预算备注（2026-12-10 R11，collatz2）**：AsmGen 方法 228→229、字段 62→63 —— 基本块发射顺序重排（`PYADAMAS_BLOCK_LAYOUT`，backend/layout.cpp）需要一个「发射顺序下一块」查询（`layout_next_is`，替换 4 处 `cur_block_ + 1` 判据）与一个 `layout_next_` 状态字段；算法本体在自由函数 `compute_block_layout`（新 TU，不占 AsmGen 方法预算）。字段/方法各 +1，有理由放宽并在此记录。
> **预算备注（2026-12-10 R18，avx2double）**：AsmGen 方法 233→234 —— 通用向量化的 AVX2 4-lane 浮点发射器 `vect_avx2f_emit`（`PYADAMAS_AVX2F`，默认开）单独成一条方法，与既有 `vect_avx2_emit`/`vect_avx512_emit`/`vect_avx512f_emit` 的「一个宽度/类型组合一条发射方法」组织方式一致；分析/分配结果仍走 VAvx2Ctx（只读上下文，不占字段预算）。字段预算不变（64）。

> **预算备注（2026-12-10 R15）**：AsmGen 方法 229→233、字段 63→64 —— R15 的 str 内联四条判据（str(int) 直取表/字符串常量比较/str 下标一次范围检查/内联副本非负标记）与一个开关字段，有理由放宽并在此记录。

> **预算备注（2026-12-10 R18）**：AsmGen 方法 234→236 —— R18 守卫链融合（`guard_fuse.cpp` 的计划/发射两方法），有理由放宽并在此记录。
> **预算备注（2026-12-10 R25，fib2）**：AsmGen 方法 236→237 —— `ord(s[i])` 融合判据 `try_fuse_ord_index`（一条方法，backend/inline_containers.cpp；IndexLoad(str) 的单次使用者是紧邻 pa_ord 时合并成一次字符装载）。融合本体在方法内，未新增字段（开关/状态都不进类成员）。有理由放宽并在此记录。

> **预算备注（2026-12-10 R25）**：AsmGen 方法 237→238 —— R25 `ord(s[i])` 索引融合（`try_fuse_ord_index` 相关发射入口）。

> **预算备注（2026-12-10 R26）**：AsmGen 方法 238→248 —— R26 三项后端 peephole（`LEN_CMP`/`STG_FWD`/`VCALL_ADD_INPLACE`，各含判据/发射助手）+ `DIVMEM` 常量池发射 + `join-own` 所有权融合的发射入口。下一轮应做一次「判据助手移出类体」的整理（预算只降不升）。

> **预算备注（2026-12-10 R26 追加）**：AsmGen 方法 248→250 —— `raw_data_base` 数据指针直通发射入口（nqdata）。

> **预算备注（2026-12-10 R27）**：AsmGen 字段 64→67 —— R27 新增 `raw_data_base` 数据指针直通标记、自递归栈守卫冷块标签/地址、槽转发的 trusted-append 判据缓存。
> **预算备注（2026-12-10 R27 追加）**：AsmGen 方法 250→255 —— R27 槽转发三段/ASCII 下标/str(int) 范围/append kind/自递归冷守卫发射入口。
> **预算备注（2026-12-11 R35）**：AsmGen 方法 255→256 —— `emit_class_dtors`（类堆字段 dtor/gcrel 发射，与 codegen.cpp 同文本）。
> **预算备注（2026-12-11 R36）**：AsmGen 方法 256→257、字段 67→68 —— R36 形参入口 ABI 寄存器直通判定（param_pin，`PYADAMAS_ARG_HOIST`）。
> **预算备注（2026-12-11 R39）**：AsmGen 方法 257→258 —— R39 E2 内联元组定偏移读（`gen_index_unchecked_load_itup`，opt/itup_load + backend/call.cpp）。

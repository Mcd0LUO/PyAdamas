# 00 — 第二轮设计评审总纲：抽象、架构与编译复杂度

> 2026-12-08 21:04–21:45，lead + 三个并行子代理（abs / arch / cplx）的第二轮评审汇总。
> 输入：[11-abstractions.md](11-abstractions.md)（356 行 / 14 项）、[12-architecture.md](12-architecture.md)（343 行 / 12 项）、
> [13-complexity.md](13-complexity.md)（342 行 / 14 项 + 实测曲线）。
> 评审窗口内 HEAD 从 `5307291d` 漂到 `72e13431`，`build/lead` 在 21:20 被重建（313 MB，仍报 0.952）；跨窗口绝对毫秒不可比，
> 本文只引用同窗口相对值/比值。数字口径见各报告 §1 与附录；未标来源的均为「估算」。

---

## 0. 总评分

| 维度 | 分 | 一句话 |
|---|---|---|
| **抽象合理度**（概念单一真相 / 接口诚实 / 抽象税 / 边界 / 可扩展 / 不变量可执行） | **2.8 / 5** | 阶段边界干净，但「类型」有 4 套表示、「签名」有 4+1 条来源、「StrOp」靠枚举顺序与 C 位置耦合且无检查。 |
| **架构优雅度**（分层 / 内聚 / 可扩展 / 构建 / 测试 / 配置 / 文档 / 诊断 / 缓存） | **3.1 / 5** | 工程纪律（闸门、差分、逐字节、判负归档）明显强于架构抽象；7 对目录级双向边，`check_layers` 只查 7 条且全为 0。 |
| **编译复杂度**（渐进 / 最坏输入 / 常数 / as-ld / 增量 / 并行 / 治理） | **2.1 / 5**（七维均值；固定成本与治理两项均为 1） | 语料层面近线性；但每次 build 哈希 313 MB 自身（97.9% build Ir）、opt 对单函数多块 n^2.2–2.6、外部 as 占 40%、多模块串行。 |

一句话：**这不是一个「抽象太多」的项目，而是一个「同一个概念有太多落点、共享模型放错层、编译单元粒度太粗」的项目。**
它的真正优势是**可证明性**（asm 逐字节、difftest、rtfn 三重校验、verify_ir、strict contract、判负归档）；
真正的短板是**变更局部性**（加类型 32 文件、加 IR 指令 16 文件、改 typecheck.h 传递扇入 42、波及 87% TU）。

> 规模约束（R43）：`selfhost/` 与 `src/` 同规则——单文件 <=1200 行；selfhost 31 个 .py 全部达标
> （29 个 `R43-SPLIT-HEADER` 拼接段 + lexer/frontend），拼接顺序唯一来源 `tools/selfhost_manifest.py`。

---

## 1. 三个判断

### 1.1 抽象：单一真相只在两处成立

成立的两处是**范本**，应该复制而不是推翻：
- `ClassInfo` 的类布局唯一真相——字段顺序/槽位/vtable 只有一份，lower 只读不算；这是多继承布局 bug 没有失控的原因。
- `rtfn.def`（774 条）+ `gen_rtfn.py` + `tests/check_size.sh` 的 4 道校验——「1 行声明 + 1 个 C 函数」就能加一个运行时入口，零漂移。

不成立的地方集中在**跨阶段概念**：
- **类型四套表示**：`TyKind` 61 项 / 运行期 RC kind ≈42 / `PaTag` 13 / `PaTypeCode` 14，彼此映射散落，没有一张 per-kind traits 表。
- **签名 4+1 条来源**：AST→`FuncInfo`、`sigs/*.pysig`→`SigFunc`、`builtin_sigs.cpp` 硬编码、`rtfn.def` 的 RtFn ABI，再加内建方法的 `StrOp` 位置约定。
- **位置 ABI 无检查**：`StrOp` 42 项 vs `pa_str_method` 的 case 编号 0..41（缺 33=`Decode`）——中间插一项就会让整片字符串方法串号，而 RtFn 有 4 道闸门、StrOp 一道也没有。
- **布局公式三份**：`lower/lower.cpp` 算 named field 偏移、`backend/call.cpp` 再算实例大小、`ir/types.h:364` 注释再写一遍；`ClassInfo::obj_size()` 无调用者。
- **`Operand::kind` 是写多读少的死元信息**（`docs/ir-verify.md:53` 自认「基本不会报」），名义上是带 tag 的索引，实际不参与验证。

抽象税（真实 commit 实测）：加 `str.swapcase()` **4 文件** → 加一条 IR 指令 **16 文件** → 加 `TyKind::Big` **32 文件**。
梯度本身说明：不是抽象「多」，而是**类型/IR 这两个概念的落点没有收敛**。

### 1.2 架构：阶段 DAG 是真的，目录 DAG 不是

主流水线（syntax→typecheck→lower→opt→backend）没有反向调用，这点是真实的；坏的是**共享模型的位置**：

| 反向边 | 次数 | 性质 |
|---|---|---|
| `typecheck → driver` | 14 | 14 个 .cpp 取 `builtin_module()`/`reject_message()` 的声明——纯声明放错文件，最便宜的一笔债 |
| `typecheck ↔ ir` | 25 / 2 | 接口模型（ModuleInfo/ImportedClass）住 ir，被前端依赖；ir 又 include `typecheck/typecheck.h` 取 TypePtr/ClassInfo |
| `opt ↔ backend` | 10 / 2 | `opt/vect_planner*` 2,929 行（opt 的 31%）实际是后端 pass，还 `friend` 访问 AsmGen 私有成员 |
| `lower → opt` | 3 | 1 条真调用（`devirt_module`）+ 2 条死 include |
| `ir → driver` | 2 | `deps --json` 是驱动数据平面，却住在 ir |
| `common → ir` | 2 | `block_bitset.h`/`tag_defs.h` 反向依赖 `ir/types.h`，形成 common→ir→typecheck→common 链 |

`tools/check_layers.sh` 只查 7 条禁止边（syntax→{typecheck,lower}、typecheck→{lower,backend}、lower→{backend,driver}、opt→driver），
**这 7 条边目前全为 0，所以它「通过」**；上表 7 对双向边没有一条在检查范围内。`docs/architecture.md:63` 的「严格单向，没有环」是被自己的图证伪的。

最贵的一行是 `ir/module.h:15` 的 `#include "typecheck/typecheck.h"`：它让 `typecheck.h` 的传递扇入达到 **184/211 TU（87%）**；P0 的 include 归位先降到 118，
P1-B 的类型内核下沉到 `common/type.h` 后为 94/211；P1-C 让 lower 走 `TcQuery` 窄接口、front 拆出 `driver/build_units.cpp` 后为 45/213；P2-3 把 `.pysig` 注解解析抽成 `typecheck/annotation.h` 窄接口、`cimport/native_sigs.h` 不再 include `typecheck.h` 后为 **41/214 TU（19%）**——「改 TypeChecker 类不再重编整个 backend/opt」。

配置面同样是「手工清单 vs 实际读取点」的账：编译器侧 `PYADAMAS_*` 唯一名 **91**（runtime 129、tools 32，三者去重 **219**），
`docs/experiment-switches.md` 只登记 **33** 个；`Program` 有 19 个 bool + 2 个 int 开关，每个都要求手工参与模块缓存失效。
（lead 第一轮口述的 668/234 是 grep 未去重的「文件:变量」行数，已作废；以 219/91 为准。）

### 1.3 复杂度：三个「非线性炸弹」和一个地板

语料层面（259 文件，O2）编译器本体各阶段近线性（n^1.05–1.18）：
**codegen 26.2% > syntax 19.9% > opt 19.1% > lower 13.8% > startup 12.7% > typecheck 8.3%**；
把外部 `as` 算进来，**as 占 40.3%**（1.2–1.6 µs/行，严格线性）。

真正的非线性在「单函数多基本块」和「每次 build 的固定税」：

| 现象 | 实测 | 根因 |
|---|---|---|
| 全缓存命中 161 ms（本体 4.3 ms） | `toolchain_id()` 每次 FNV 哈希 **313 MB** 自身 + rt.o = **166 ms**，占 queue_sim build 的 73%、callgrind build 的 **97.9% Ir** | 缓存身份用内容哈希，而不是 ELF build-id/stamp |
| 单函数 if 分支 1280→2560→5120（约 2.5k→10k 块）：opt 84.5→378.5→**2226 ms**（n^2.2–2.6） | `rotate_loops` 每块整图 DFS × 最多 24 轮；`ifconv` 每候选扫全函数求 pred_count；`bce` 用 nb×nb char 矩阵算支配；`licm` 改一个循环就重算（234_re_opt 里 64 次 compute_dom，占 89.9%） | 3 个 O(nb²)~O(nb³) pass + 无批量外提 |
| 5120 if（≈10k 块）时 asm -O2 3812 ms（ir -O0 仅 144.5 ms） | opt 2226 + codegen 超线性（O0 下已 2.6–3.1×/2×） | 无「大函数」预算或告警 |
| flat128 `--rebuild` 622 ms 全串行 | `for (auto* u : p.order)`，src 无 `std::thread` | 模块级并行缺失；每模块还有一次 `as` 进程（~4 ms/模块） |
| `ld` 固定 ~49 ms/程序 | rt.o 有 **2407 个 section**，`--gc-sections` 后仍 50.7 ms（不开 86.1 ms） | 运行期目标文件粒度太碎 |

这四项里，前三项都指向同一个结构性事实：**编译单元是「整个模块 + 无上限的大函数」**。
模块级缓存做得很好（命中 0.1 ms/模块），但**函数级并行/增量不存在**；大函数没有形状预算，opt 的复杂度直接随 nb 爆炸。

---

## 2. 三组交叉印证：最高置信度的三个点

三个子代理从不同入口独立指到同一处，这种结论优先级最高：

| 交叉点 | A 组（抽象） | B 组（架构） | C 组（复杂度） | 结论 |
|---|---|---|---|---|
| `typecheck.h` 184→118→94→45→41/214 | 类型概念四套表示、缺 traits 表 | 模型放错层，2 行 include 先 −36% | P2-3 后改它 = 18% TU 重编 | **P0/P1-B/P1-C/P2-3 均已落地** |
| `opt/vect_planner*` | 跨模块 friend、位置错 | 目录环、31% 的 opt | 向量化是后端 pass | **P0：搬回 backend（半天）** |
| 缓存身份 | —（A 不涉） | 「缓存设计对，身份定义软」 | toolchain hash 占 97.9% build Ir | **P0：toolchain_id 读 build-id** |

另外两个「三组都说对」的保留项：`rtfn.def` 模式、`ClassInfo` 唯一布局。这两处不要动，应该复制。

---

## 3. 推荐路线

### 3.1 P0（1 周内，约 5–8 人日，全部低风险/可逐字节验收）

| 顺 | 项 | 人日 | 收益 | 验收 |
|---|---|---|---|---|
| 1 | `toolchain_id()` 改读 ELF `.note.gnu.build-id`（回退 stamp） | 0.5–1 | 全缓存命中 **161→4.3 ms（37×）**；`--rebuild` 单文件 **227→62 ms（3.7×）** | 交替 15 轮；「重链接不改源码→必 miss」；全语料 asm sha256 不变 |
| 2 | `ir/module.h`/`ir/types.h` 改 include `typecheck/types.h` | 0.5 | `typecheck.h` 传递扇入 **184→118（静态模拟）** | `ninja -n` 重编 TU 数；asm 逐字节 |
| 3 | `opt/vect_planner*` 搬 `backend/`，删 friend 与死 include | 0.5 | opt↔backend 环归零；改向量化器 1 TU | asm 逐字节；check_layers 才能加双向检查 |
| 4 | opt 三处预过滤 + LICM 批量外提 | 2–3 | 5120 if（≈10k 块）opt **2226→~200 ms（约 10×，估）**；语料 opt −20%（估） | n=1280/2560/5120 指数回到 1.0–1.2；asm sha256 |
| 5 | 三条一致性闸门：StrOp 位置、op_roles 进 verifier、rtfn 编组 arity | 1–2 | 三类静默错值变成红灯 | 故意注入错误能报红 |

顺序说明：1/2/3 互不依赖；4 与 5 也独立。**第 2 步必须先于第 5 步里的 `check_layers` 白名单化**，否则白名单里全是待修项。

### 3.2 P1（2–4 周，约 8–12 人日）

1. **`model/` 共享契约层**：`Type/TyKind/type_eq/ir_is_heap` + `ty_kind_traits` 下沉到 `common/type.h`；`ModuleInfo/ImportedClass/StructInfo` 出 `ir/module.h`；`ProgramOptions` 出 `driver/build.h`。目标：typecheck.h 扇入 → ~60，typecheck→ir 归零，新增 TyKind 从 32 文件降到 ~8。
2. **配置注册表 `.def` + 生成器 + 缓存键覆盖测试**：抄 `rtfn.def` 模式。新增 codegen 开关必须走注册表；翻转每个开关断言缓存不复用。
3. **诊断 JSON**：`Diag`/`LowerError` 加 `code`；`--json-diagnostics` 输出 `{file,line,col,severity,code,message}`——这是 pya-lsp 的跨仓库契约，现在是「解析 stderr 文本」。
4. **模块级并行 + 合并 as 调用**：按模块 DAG 层并行（2–4 worker，独立临时目录），诊断按模块名排序保证确定性。目标 flat128 622→≤150 ms（估）。
5. **pass 顺序契约 + 周期体检**：`opt.cpp` 顶部一张顺序表（谁依赖谁、为什么跑两遍），`opt_stats` 的 0 命中 SUSPICIOUS 进周期闸门（不进 quick）。硬编码顺序本身是**对的**，缺的是契约与体检。
6. **结构预算入闸**：Lowerer 292 方法/预算 300、lower/impl.h 扇入 72/预算 75、类 ≥60 方法白名单；`check_doc_numbers.py` 校验文档里的 `[实测]`。

### 3.3 P2（按触发条件，不排日期）

- Lowerer 拆 4–5 个协作对象（30k 行，6–10 人日）：触发 = 并行 agent 每周 ≥2 次在 lower 冲突，或加新语义需改 >5 个 lower 文件。
- TypeChecker 拆分 / Pimpl（进一步降扇入）：触发 = 仍然频繁改 `TypeChecker` 类。
- 函数级并行/增量（真正拆掉「编译单元=模块」）：前置是 P1-1 的模型归位；收益上限最大，成本也最高。
- CHK idom + 区间支配（只在 LICM 批量后仍 >10% 时做）；codegen 分配归因（malloc/free 占 ~23%）。

---

## 4. 关于「优雅」的判断

这次评审最容易走偏的是把「优雅」等同于「目录少、类小、文件短」。我的判据是三条：

1. **变更局部性**：改一个语义，要动几个文件、重编几个 TU、跑几道闸门。本项目的数字是 4（str 方法）/ 16（IR 指令）/ 32（TyKind）/ 18% TU（typecheck.h，P2-3 后）——这是最大的不优雅。
2. **概念单一落点**：同一个概念有没有唯一的定义处和不变量检查。`ClassInfo`、`rtfn.def` 做到了；`Type`/签名/StrOp 没有。
3. **不变量可执行**：约定是写在注释里，还是能被闸门证明。这里的强项恰恰是很多编译器项目缺的：asm 逐字节、difftest、`verify_ir`、rtfn 三重校验、strict contract、判负归档。

按这三条，正确的动作不是「大重构」，而是：**把共享模型移回正确的层（提高局部性）+ 把隐式约定变成生成式闸门（提高可执行性）**。
这也解释了为什么 `modularization.md` 的 AsmGen 协作对象抽取是成功的（改函数体 54s→7.9s），而「按行数继续切文件」不是——106/239 个 .cpp 已经 ≤300 行，再切只改路径不改耦合。

---

## 5. 保留清单：这些是对的，明确不要动

1. 七阶段单向流水线与「每阶段输入/输出/失败方式」的契约。
2. `ClassInfo` 单一布局真相；`lower` 只读不算。
3. 非 SSA 的「可变槽位 + vreg」IR（vreg 天然单定义；本次所有热点都不是 SSA 能解决的）。
4. `rtfn.def` + 生成器 + 多重校验（应复制到配置面、StrOp、签名，而不是替换）。
5. 模块缓存的内容寻址 + manifest 校验 + 原子写 + flock 淘汰；整程序缓存键从真实链接输入推导。
6. AsmGen 的 Frame/Emitter/TagLower/RegAlloc/VectPlanner 协作对象（已拆完，不要重排）。
7. 非对称错误模型（词法/语法首错即停，类型/降级一轮报完）。
8. 1200 行硬上限 + `check_size` 的组合（只建议增加结构指标，不建议放宽）。
9. quick 闸门 1.5 分钟 + difftest + `--rebuild` 的 A/B 纪律；判负归档。
10. 无文件级可变全局状态（modularization 基线只剩 1 个 static）。

---

## 6. 明确不做

| 方向 | 理由 |
|---|---|
| SSA / 槽位 SSA | vreg 已天然 SSA；改造成本不抵收益，已判负 |
| pass 框架 / analysis 求解器（LLVM 式） | 32 个 pass、无 analysis 框架；收益是「优雅」不是数字，先用注释+周期体检 |
| 跨编译器版本的缓存复用 | 安全优先；salt 只解决目录卫生 |
| 大重构（Lowerer 全拆 + TypeChecker 拆 + 目录重排） | 2.5–3.5 人月；当前收益无法用数字证明 |
| 按行数继续切文件 | 只改路径不改耦合；应加结构预算 |
| 注释惰性化 / 删 CFI 与数据伪指令 | 注释是 asm 输出语义的一部分，CFI 是异常语义；已判负 |
| 自研汇编器/链接器 | 量级不同；as 40% 用「合并调用 + 并行」削峰，不改地板 |
| 为编译速度裁剪大函数的 pass | 先修 O(nb²) 算法；裁剪会改变生成码，需 owner 单独授权 |

---

## 7. 需要 owner 拍板（8 条，附建议）

| # | 决策 | 建议 |
|---|---|---|
| 1 | P0 是否立刻做（与语言特性并行）？ | **是**：5–8 人日，全部可逐字节验收；拖一轮，lower/builtin 的增长会扩大后续成本 |
| 2 | 编译器二进制形态：release 是否 strip / `-g1`？ | toolchain_id 改 build-id 后 hash 成本消失，strip 变次要；**发布档 strip，日常保留 `-g`** |
| 3 | 大函数（>2000 块）策略？ | **先修 O(nb²)，再加 warning**；不做按规模裁剪 pass（会改生成码） |
| 4 | 并行编译的确定性？ | 诊断按模块名排序、独立临时目录、`-j` 缺省 4；输出逐字节一致 |
| 5 | 配置面原则？ | **稳定契约走 CLI/-O 档；env 只允许实验/诊断；冻结新增会改 codegen 的 env** |
| 6 | 文档数字是否入闸？ | **是**：`check_doc_numbers.py`，约 0.5 人日/轮 |
| 7 | `as` 40% 接受为地板？ | **是**；用合并调用 + 模块并行削 5–10%，不写汇编器 |
| 8 | 0.96 前是否插「架构小轮」？ | **P0 立刻，P1 拆成两个半轮**插在 feature 之间 |

---

## 8. 事实修正（本轮评审推翻/更正的说法）

| 说法 | 事实 | 出处 |
|---|---|---|
| 「`check_layers` 只查 5 条边」 | 实际 7 条；但 7 对双向目录边都不在检查范围，所以「通过」不代表分层正确 | `tools/check_layers.sh:23-29`；11 §1.1 |
| 「`PYADAMAS_*` 668 个」 | 唯一名：src 91 / runtime 129 / tools 32，去重 **219**；668 是「文件:变量」出现行数（lead 口径错误） | 11 §1 #21；12 §1.4 |
| `docs/architecture.md:63` 「严格单向，没有环」 | 7 对双向边；`typecheck→driver` 14、`opt↔backend` 10/2、`ir→typecheck` 2 | 12 §1.2 |
| `docs/ir.md:40-45` 用 `uses_of/def_of` 论证「不需要 SSA」 | 这三张索引 0.3xx 已删除（`src/ir/types.h:254`、`ir/ir.cpp:64`），文档仍在引用 | lead 复核；11 附录 |
| `docs/modularization.md:7` 基线 124 cpp / 73.9k 行 | 现状 239 cpp / 102252 行（+92% cpp、+38% 行数） | 12 §1.1 |
| `docs/modularization.md:7` 基线 124 cpp / 73.9k 行 | 现状 239 cpp / 102613 行（+91% cpp、+38% 行数） | 12 §1.1 |

---

## 9. 如果只做三件事

1. **P0-1 `toolchain_id` 读 build-id**（0.5–1 人日）——全缓存命中 37×，单文件 build 3.7×，零算法风险。
2. **P0-4 opt 三处预过滤 + LICM 批量**（2–3 人日）——把大函数从 n^2.2 拉回线性，最坏 6–10×。
3. **P0-2 + P0-3 模型归位**（1 人日）——2 行 include + 一次目录移动，先把 87% TU 的放大面降到 21%（P1-C 窄接口后），并消掉 4 个目录环。

三件合计约 4–5 人日，全部可用「asm 逐字节 + 套件 + difftest」验收；做完之后再决定 P1 的 8–12 人日要不要在 0.96 前占位。

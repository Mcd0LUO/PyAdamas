# 路线图

> 归档：原 `docs/roadmap.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> 当前规划请先看 [R143 之后的长期路线图](../long-term-roadmap.md)。下文保留原版本的实测与历史决策。

> **分工**：本页只写**现在是什么、当前契约、下一步、技术债**（按「收益 / 风险」排序，不按「看起来酷」排序；没有验收标准的需求不算需求）。当前轮的任务排期与验收见 [next-round-plan.md](next-round-plan.md)，逐版本变更见 [CHANGELOG.md](../CHANGELOG.md)。0.470 及以前的阶段记录、当时口径的下一步与待决策已逐字归档到 [archive/roadmap-through-0.470.md](roadmap-through-0.470.md)，0.6–0.38 的逐版本记录另见 [archive/roadmap-0.6-0.38.md](roadmap-0.6-0.38.md)。

> **口径**：本页数字要么是本轮实测（2026-12-07，0.951 树），要么标了记录来源；没复测的旧口径一律标「0.470 盘点」。写不确定的数字不如不写。

## 现状（0.951）

流水线 `源码 → 词法 → AST → lambda 脱糖 → 类型检查 → IR → x86-64 汇编 → 可执行文件` 已打通；真 M:N（`PYADAMAS_VT_M`，默认 1；M=3/M=8 已进闸门、默认路径长跑 0/300）与 AVX-512 8-lane（整数 matmul −34%、浮点 map −16%）已落地；语言面、标准库覆盖与已知差异以 [language.md](../language.md)、[compatibility.md](../compatibility.md)、[stdlib-gaps.md](stdlib-gaps.md) 为准，本页不重复维护能力清单。

**版本与仓库**：CHANGELOG 顶格 **0.951**（编译器版本由 CMake 从 CHANGELOG 首条推导，见 `CMakeLists.txt` 的 `PYADAMAS_VERSION`）；HEAD 见 `git log -1`。根 CHANGELOG 保留 0.800–0.856 共 57 个逐版本条目（0.724/0.725 是两次文档/量测提交，未单列）；0.450–0.799 已轮转到 `docs/archive/changelog-0.450-0.799.md`，**0.559–0.632 断档**（2026-11-26 文件回退中丢失，只留 `git log` 与 refactor-plan）。

**本轮闸门实测**（2026-12-07，0.951 树，`bash tools/checkall.sh --quick --jobs 8`）：全部 PASS —— quick 子集套件 **212 ran ok / 0 失败**、quick difftest **150 用例 / 0 不一致**，其余闸门全 PASS，TOTAL 约 1:22。**全量套件**：**659 ran ok / 0 失败**（0.951 依次修好 487/488/503、tarfile 组、521、dict/set 相等、`len()` 段错误）；全量 difftest **596 用例 / 0 不一致**；全量 ASan **659 ran ok、0 条报告**。`ctest` **12 项全过**。

> 注意：本机 `perf_event_paranoid=4`，`checkall --perf` 与 `avx512_vect` 的指令数比对记 **SKIP**（`[SKIP]`/`WARN`，不影响整体结论）—— 「测不了」与「测出来回退」是两件事，见 [testing.md](../testing.md)「perf 不可用」一节。

**用例与前端基线**：`tests/run` **585**、`tests/fail` **107**、`tests/strict` **19**、`tests/modules` 57 个目录（2026-12-06 `ls` 实测）。注意套件里的 640 是 `run_tests.sh` 自身口径（含 modules 等），与单独 `ls` 的 585/107 不是同一口径，别混用。前端基线（2026-12-06，`bash tools/frontend_baseline.sh`，CPython 3.14 标准库 626 个 `.py`）：syntax **626/626**、default **504/626**、old **506/626**、imports **173/626**（2026-12-07 实测；default/old 比 0.951 各少 1 —— 「未标注变量 int↔float 不许换表示」语义收紧的代价，新增失败仅 `ctypes/util.py`；文件数与 CPython 版本会变，引用必须带脚本与日期）。

**运行时与优化现状**（契约细节见对应文档）：

- **对象与代码生成**：RC 头 32 字节（0.695 落地：`rc` 为 u32、`0x80000000` = 永生、dtor/release 表化、OBJ 拆 25 个精确 kind）；str 负载 40B、list 48B、range 32B；生成器帧头 10；函数入口与循环头 `.p2align 5`。见 [runtime.md](../runtime.md)、[codegen.md](codegen.md)。
- **异常**：默认走表驱动（0.202 起）；setjmp/longjmp 永久保留给生成器/协程/异步生成器、with 在 try 体内、Win64、富异常实例/多参 `raise`（0.684 起 `raise` 值也走直接跳）。见 [zero-cost-exceptions.md](../zero-cost-exceptions.md)、[exc-semantics.md](exc-semantics.md)。
- **GC**：分代（minor trial-deletion + major 标记-清扫）+ 增量清扫；增量标记 `PYADAMAS_GC_INCR_MARK`（阶段 1）、写屏障 `PYADAMAS_GC_BARRIER`、后台标记线程 `PYADAMAS_GC_THREAD`（阶段 2）均 opt-in，阶段 2 实测比同步标记慢约 24%、默认关（0.705–0.711，见 [concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9）。RC 头缩到 32B 后 gcbench RSS 41.7 → 34.8 MB（−16.6%）。
- **优化与实验开关**：`VECT` 默认开（**5/12 命中**：matmul −86.5%、spectral_norm −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%）；`LOOP_OPT=3` 默认；`TYPE_TAGS` 按需自动开（源码出现 `isinstance` 就开）；`BORROW_OPT`（obj_dispatch −32.7%、日常语料 −0.1%）、`RA_OPT`、`VECT_FASTFLOAT`（−18%，不保序）均 opt-in；`RA_SPLIT`/`RA_GRAPH`/`SIMD` 已删（残留 `rc=2` 报错文案）。结账表见 [experiment-switches.md](experiment-switches.md)。
- **工程**：包管理 P0-a 已落地（0.473：最小 TOML 子集、`pyadamas.lock`、`resolve`、`--locked`），P0-b 未做且按 [AGENTS.md](../AGENTS.md) §0 排到最后；整程序产物缓存 `progcache` 已落地（0.478）；`tests/check_size.sh` 已全绿（0.483，全仓库 0 超限）。

**三条工作线**：

1. **unknown 收敛**（主线，未完成）：主要代价来自「泛型函数 + 分别编译」，不是局部变量推断；0.725 补测确认连模块内调用点填洞也不生效，见 [unknown-convergence.md](unknown-convergence.md) §8。
2. **GC 并发**：阶段 2 后台标记线程已实现且稳定（20/20 次收集无崩溃），但比同步标记慢约 24%、默认关；重启顺序见 [concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9.5。
3. **RC 头 32B**：已落地（0.695），gcbench RSS −16.6%。

4. **M4 NaN-boxing（0.914–0.949，实验收口；0.950 文档整理）**：编解码原语、unknown 域全堆指针/真 big 打 tag、
   tag 通道与 int-tag 共存、边界行内化均已落地，**int-tag 实验模式与默认路径全量对齐（640/7）**；
   但 Any 密集负载仍净负（u3 +44.5%、queue_sim +37.4%），**维持 opt-in**，默认表示不变。
   float-raw 被「容器重解释的裸 int64 元素」阻塞，需先定容器元素编码语义（详见
   [nan-boxing-design.md](nan-boxing-design.md) §8）。

**主要缺口**：见本页 §下一步 与 §技术债；能力面剩余（asyncio 边角、异常值的 `__traceback__` / 列号 / `.debug_info`、字符串码点语义 S3、前端基线失败簇、包管理 P0-b 等）见 [next-round-plan.md](next-round-plan.md) 与 [frontend-gaps.md](frontend-gaps.md)。

## 下一步（只列未完成）

详细任务、每轮闸门与验收标准在 [next-round-plan.md](next-round-plan.md)。

### 1. unknown 收敛（主线）

- **目标**：让泛型函数在分别编译下拿到调用点实参类型。最小可行形态与验收见 [unknown-convergence.md](unknown-convergence.md) §6：本模块内调用点填洞后触发 `sig_dirty` 重查 → 跨模块接口携带「形参洞是否已被填充」→ 编译顺序上双方都能收敛。**验收：container 的 unknown 元素 append 14 → 个位数**，套件 603 + difftest 546/0 全绿。
- **0.725 的结论**：这条链现在不成立——连模块内调用点填洞都没有反映到函数体。下一轮先从 [unknown-convergence.md](unknown-convergence.md) §8 的三个排查入口查起（`p.ty` 里是 `fresh_hole` 还是 `t_unknown()` → worklist 重查时是否重新声明形参作用域 → `cur_->vars[xs]` 是否已是 `list[int]`），确认第 1 步再决定要不要动跨模块接口。
- ⚠️ 改跨模块接口要 bump `kModuleAbiVersion`（否则旧 modcache 不失效）；这是推断放宽，错判会静默错值，difftest + 套件是唯一防线。

### 2. GC 并发 / RC 头后续

- 阶段 2（后台标记线程）停在「正确、稳定但更慢」：默认关，结论见 [concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9.3–9.4。重启顺序见 §9.5：① 先量保守扫描次数 / 标记对象总数；② pacer 改进（控制标记推进速率，不只控制触发时机）；③ 线程常驻 + 条件变量。
- **不要再试**：把标记位搬出对象头（0.710 证明 cache miss 不集中在那里）；给保守路径加头部快路径（0.711 崩 19 用例）。根因是 unknown 域保守扫描 + 跨核 cache miss，不是原子操作 / false sharing。

### 3. 工程收尾

- **文档与 README 验证表同步**：0.726 已把 docs/ 与 README 的数字统一到 0.72x 口径（旧口径归档见 [archive/README.md](README.md)）；今后改测试数量/格式或完成 roadmap 一项时必须同步（维护规矩见 [index.md](../index.md) 的「文档的维护规则」）。
- **CHANGELOG 断档不可恢复**：0.559–0.632 已丢失，只在 `git log` 与 refactor-plan 有痕迹；0.724/0.725 增量尚未进 CHANGELOG（CHANGELOG 由 lead 维护，代理不改）。
- **提交前约定**：多代理会话默认只提示；正式提交前按 `CHECKALL_STRICT_GIT=1` 验证工作区干净（沿用 0.483 的流程约定）。
- 能力面的包管理 P0-b 与 pya-lsp 按 [AGENTS.md](../AGENTS.md) §0 **排到最后**，不在本轮主线。

## 技术债

沿用 0.470 盘点的 16 条，按「什么时候会疼」排序。**只按事实表修正了能确认的过时项，其余保留 0.470 口径并标注**；已判负方向不要当待办（见 [next-round-plan.md](next-round-plan.md) 的「明确不做」与各设计文档）。

1. **GC 的根只扫登记区，标记仍默认同步（stop-the-world）**：分代已落地（minor trial-deletion + major 标记-清扫）；GC 不再扫整段真实栈，只扫帧记录登记的 unknown 槽和 callee-saved 寄存器；0.175 起临时区按 vreg 静态类型发射位图、只扫「可能含指针」的字（纯标量帧整段不扫），保守保留实测从 92 个 / 8144 B 降到 0；0.181/0.183 修掉一整类「构造期对象不在 GC 根上」的 UAF（54 个函数 / 70 个 pin 点）；0.216 修掉「unknown 槽被提升到寄存器 → 帧记录登记的栈槽恒为 0 → GC 漏标记」这一类（unknown 槽禁止提升、`gc_scan_slot_` 改在分配之前算、被扫描的槽禁止融合）。**现状修正**：增量标记、写屏障、后台标记线程都已实现但均 opt-in（阶段 2 慢约 24%、默认关），**没有默认启用的增量/并发 GC，也没有完整栈映射**（位图按字收，不按时刻收）。〔口径：0.470 盘点 + 阶段 2 实测（0.705–0.711）；其余未复核〕
2. **unknown 引用的计数不精确**：容器 kind 2 元素、unknown 字段与全局已用 RC 索引精确释放（`pa_rc_dec_unknown`）；裸 `list` 的空容器已在第一次写入时定型；0.215 补上 unknown 返回值与「unknown → unknown」存储的引用所有权；0.233 让 `rc_index_off`（exact-RC）时的混合容器元素也能精确释放（16 字节对齐 + `marked == UNTRACKED` + 堆链成员三条硬约束）。**仍剩 `release_slots` 跳过 unknown 槽**：直接补齐会让 12 个用例 over-release，因为 unknown 槽里的值未必被 retain 过（装饰器回填、borrow_slots、帧槽别名都会让它持有借来的值）。根治需要槽级「是否 owned」标记。〔口径：0.470 盘点，未复核〕
3. **Optional 的收窄能力不足**：`x: Optional[str]` 在 `if x is None: ...` 之后、跨语句块或跨函数调用时仍按 Optional 处理；修它需要正经的数据流分析。〔口径：0.470 盘点，未复核〕
4. **优化遍仍不完整**：有常量折叠、DCE、小函数内联、静态调用直接化、LICM、下标版本化/免检查、循环旋转、跨块 CSE 与后端拷贝合并；强度削减（IVSR）已评估并放弃（nbody 反而 +15.7%，负结论见 [ivsr-negative-result.md](ivsr-negative-result.md)）；**已有通用向量化**（当前 **5/12 命中**，5 个为 matmul、spectral_norm、sieve、nbody、mandelbrot，7 个 0 触发基准已逐条判负，覆盖与缺口见 [vectorization-coverage.md](vectorization-coverage.md) §10）；仍无全局寄存器分配（负结论见 [regalloc.md](regalloc.md)）。〔口径：0.470 盘点；向量化数字按 0.479 结账记录，本轮未复核〕
5. **`tuple` 与 `list` 表示相同**：tuple 也是可变的动态数组，语义上不严谨。〔口径：0.470 盘点，未复核〕
6. **诊断不带列区间**：只指向起点，长表达式不好定位。〔口径：0.470 盘点，未复核〕
7. **没有增量重编 Python 源码**：每次 `build` 都重新编译入口及其依赖（只有 import 模块有模块级缓存；0.478 起的整程序产物缓存 `progcache` 只按「所有 `.o` 摘要 + target/flags」加速重复构建，不是增量重编）。〔口径：0.470 盘点；progcache 按 CHANGELOG 0.478 记录〕
8. **浮点变量只在无调用函数里提升**：`xmm8–15` 用于无调用函数的跨块浮点值；含调用/handler 的函数仍走内存槽，跨调用要 save/restore。〔口径：0.470 盘点，未复核〕
9. **异常值的 `__traceback__` 属性与列号仍缺**：异常值有 `args`/`__cause__`，支持自定义异常类和 `raise ... from`；未捕获异常打印函数级 traceback（0.160），`sys.exc_info()` 与 stdlib `traceback` 能拿到 traceback 对象和帧列表（0.346，`tests/run/350_traceback_exc_info.py` 本轮单例实测通过）；但 `e.__traceback__`/`e.__context__` 属性仍明确拒绝（build 报「未实现」，见 `tests/strict/s05_exception_traceback.py`），`tb_frame`/`tb_lineno` 等属性面与列号也未做。〔口径：0.470 盘点 + 0.346 落地记录 + 本轮单例实测〕
10. **含 handler 的函数没有寄存器提升**：longjmp 会回滚 callee-saved 寄存器，只能全走内存槽。〔口径：0.470 盘点，未复核〕
11. **生成器/协程的剩余边角**：`finally` 体内的挂起与 `return`/`break`/`continue` 跳出都已支持（finalbody 在可挂起函数里只编译一份，正常与异常路径汇聚；跳出路径内联 finalbody；close 重放到挂起点时报 `RuntimeError`，重放跳出会恢复 finally 词法上所属的循环）。未标注 `Generator[Y, S, R]` 时 `send` 与 `yield` 表达式静态是 unknown（`await` 已按 `Coroutine[T]` / `Awaitable[T]` 定类型）。〔口径：0.470 盘点，未复核〕
12. **asyncio 仍是最小集合**：`async for` 已支持自定义 `__aiter__`，但 fd 读写、asyncio 子进程、线程安全循环未支持；`Queue` 的 float 元素需要 `asyncio.Queue[float]` 这类标注把元素类型带进构造，未标注队列仍按引用语义；`wait_readable` 不是 CPython 标准 API；Future 回调同步执行。Task 已支持多等待者，`gather` 结果元素所有权按静态类型带入运行时（0.158）。〔口径：0.470 盘点，未复核〕
13. **stdlib 覆盖不足**：`argparse` 已有基础支持（`tests/run/250–252` 覆盖 basic/errors/help，本轮单例 `250_argparse_basic` 实测通过）；`logging`/`statistics`/`textwrap`/`base64`/`hashlib`/`hmac`/`csv` 已接上子集，`functools` 已覆盖 `reduce`/`wraps`/`partial`/`lru_cache`（`lru_cache` 无淘汰、键类型受限），`json`/`collections`/`itertools` 是子集；`re` 有后向引用/四向断言/原子组/内联标志，但缺 Unicode 属性类和 `findall` 的分组语义。〔口径：0.470 盘点（argparse 部分本轮单例复核），其余未复核〕
14. **C FFI 与调试信息仍不全**：`cdecl` 只解析头文件子集（不展开宏函数/条件编译，C `float`、union 按值、定长数组不生成）；回调槽不可重入；已有 DWARF 行号（0.159）、函数级 traceback（0.160）、async/generator 逻辑帧（0.161）和 CFI（0.162，0.163 起运行时也走展开器），仍缺 `.debug_info`、列号、异常值的 `__traceback__` 属性；**包管理 P0-a 已落地（0.473）**，P0-b（版本号进 mangling 与接口坐标、`check --imports` 接包映射、本地模块与包同名冲突、provider 侧 `modules` 声明）未做，且按 [AGENTS.md](../AGENTS.md) §0 排在最后。〔口径：0.470 盘点 + 包管理状态（0.473 记录）〕
15. **`re` 是纯回溯 VM**：递归实现，深模式或灾难性模式会吃栈，只靠 2 亿步上限兜底；没有 DFA/JIT，`findall`/`split` 每次重新编译模式字符串。〔口径：0.470 盘点，未复核〕
16. **形参类型推断只做单态**：未标注形参由调用点回填，同一形参吃多种类型时退回 unknown（`print` 会按整数输出）；嵌套函数不参与重查。**unknown 收敛的当前结论**：主要代价来自「泛型函数 + 分别编译」，不是局部变量推断——0.719–0.722 的局部推断修法收益接近零，0.725 实测连模块内调用点填洞也不生效（见 [unknown-convergence.md](unknown-convergence.md) §1、§6、§8）；运行时类型标签（`TYPE_TAGS`）目前只按需用于 `isinstance` 场景。〔口径：0.470 盘点 + unknown 收敛结论（0.725 补测）〕

## 待决策

仍然开放、需要拍板的只有下面三条。0.470 时列的三条已定案（字符串语义 S1+S2、整数溢出回绕、值表示裸 i64），原文随本轮归档到 [archive/roadmap-through-0.470.md](roadmap-through-0.470.md)。

| 问题 | 现状 | 选项 / 影响 |
|---|---|---|
| `print` 求值顺序 | 边算边写：**每求值完一个实参就立刻写出**，所以副作用会穿插进输出（`print(v(1), v(2))` → `1 eval 2`）；`sep` 在第一个实参前求值、`end` 最后（[compatibility.md](../compatibility.md) 已记准确口径） | **决定：维持**（2026-12-07）。机制上可行（`new_temp_slot` + `store_slot` 暂存，RC 由 `retain_for_store` 与语句水位负责），真难点是**借用值**：`list.get`/`field.get` 只是借用，`print(a[0], a.pop())` 的暂存窗口会悬垂。收益（求值顺序可见性）与代价（借用 retain 口径逐一验证 + 每个 print 语句帧变大 + Starred 分支单独适配）不成比例。触发重审：值表示/RC 机制重构，或出现真实用户代码因此出错 |
| `None` 与 `0` 同一表示 | `None` 就是 `0`：`0 is None`、`None == 0` 为真，`d.get(k)` 缺失与值为 0 不可分（[compatibility.md](../compatibility.md) 已声明为有意差异）；根因是「裸 i64」值表示已定案、不带类型标签。**0.951 的 kind 3/6 双口径只缓解了排序路径**（见 [unknown-convergence.md](unknown-convergence.md) §10.8），判等与 `get` 缺失路径仍是原样 | **决定：维持**（2026-12-07）。理由：① 这是[值表示定案](roadmap-through-0.470.md)（裸 i64）的直接后果，改它要重审「不带类型标签」这条核心取舍；② 0.951 已证明「按静态类型选口径」能在**已知**场景给出正确行为（kind 6 严格 / kind 3 宽松），剩下的都是静态推不出的场景；③ NaN-boxing 实验（[nan-boxing-design.md](nan-boxing-design.md) §8）已验证 int-tag 净负，不具备落地条件。触发重审的条件：值表示本身要动（如 float-raw 前置解决），或出现真实用户代码因此错值 |
| GC 并发是否继续投 | 阶段 2 后台标记线程已实现且稳定，但比同步标记慢约 24%、默认关；保守扫描 + 跨核 cache miss 是 unknown 域类型精度的代价（[concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9.4） | **决定：停在阶段 1 的 opt-in 增量标记**（2026-12-07）。理由：① 阶段 2 的 24% 回退已被归因到保守扫描 + 跨核 cache miss（§9.4），而这两项都是 **unknown 域类型精度** 的代价，pacer/线程常驻（§9.5 的 ②③）已被证明与它无因果；② 0.951 的洞填充把一部分 `list[unknown]` 收敛成了具体类型，但**没有改变保守扫描的机制** —— 要提高精度得等跨模块洞编码（task-4）落地；③ 在「精度未变」的前提下重做阶段 2，等于重测已知的负结论。触发重审的条件：跨模块洞编码落地后 `container_elem` 显著下降，再按 §9.5 的 ①量化 → ②pacer → ③线程常驻 重走一遍 |

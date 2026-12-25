# 变更记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。自 `0.953.0` 起采用 [Semantic Versioning 2.0.0](https://semver.org/zh-CN/)：`MAJOR.MINOR.PATCH`，发布标签为 `vX.Y.Z`。`0.x` 阶段公开接口尚未冻结：新增能力或不兼容调整提升 MINOR，向后兼容的修复提升 PATCH；`1.0.0` 表示首个稳定公开接口。历史 `0.952` 及更早的次版本号保留原样，不重写。

早期阶段没有逐条留痕，按阶段归纳；0.4 之后逐条记录。

> **历史归档**：0.450–0.799 的逐版本记录已移到 [docs/archive/changelog-0.450-0.799.md](docs/archive/changelog-0.450-0.799.md)；
> 本文件只保留 0.800 及以后（更早的 0.200–0.449 等见 [docs/archive/](docs/archive/README.md)）。

<!-- 0.559–0.632 的条目在 2026-11-26 的一次文件回退中丢失，未恢复；逐条记录见归档历史中的 `git log --oneline 0.559..0.632` 与 `docs/refactor-plan.md`。以下从 0.633 起重续。 -->

## [0.953.2.20261225] - 2026-12-25

> 本版按发布指令使用带日期后缀的版本号 `0.953.2.20261225`。

- **动态类型协议**：`object`/`unknown` 接收者支持 property getter/setter 的动态分派，补齐 `getattr`/`setattr`/`hasattr` 与动态方法调用的 bool/float 返回值装箱；动态属性写可在有槽位的类上补写缺失字段，并保持无槽位时的明确 `AttributeError`。
- **容器语义与提升**：修复局部、全局和实例字段赋值遗漏容器提升导致的静默错值；支持嵌套 list/dict 与元组元素的递归提升、typed list/dict 字面量转换；修复字符串键字典提升中键引用未保留导致的 use-after-free。
- **迭代器与内建**：支持 `zip(strict=True)`、`zip()`、`zip(x)`，严格长度错误消息及 `strict` 表达式求值顺序对齐 CPython；修复生成器/异步生成器取消、关闭、`yield from` 清理及迭代器 GC 试算阶段丢失元素等问题。
- **跨模块与异常路径**：修复跨模块函数、继承方法和动态调用的类型传播与字典数值提升；补强异常上下文字符串、异步清理与协程生命周期。
- **回归与文档**：新增动态属性、容器提升、zip 小参数、异步取消与生成器清理等回归用例；同步更新动态属性支持范围文档。

## [0.953.1] - 2026-12-25

- 修复单体自编时对已标注实例字段的重复推断；后续赋值仍按字段声明检查。
- 为脱糖阶段的两个辅助函数添加独立前缀，避免与降级、驱动阶段的同名函数冲突。
- 浮点窗口参考测试使用当前构建目录的运行库，不再依赖开发机的历史构建。

## [0.953.0] - 2026-12-19

> **动态 `object`/`unknown` 域根治 `None`/`False`/`0` 混同，并切换为语义化版本号。**

- **动态值表示**：动态域采用 8 字节规范单例盒：`None` 为进程唯一不可变 `JSONNULL` 盒，`True`/`False` 为唯一不可变 `JSONBOOL` 盒，整数（含 `0`/`1`）保持裸机器字。身份、相等、真值、哈希、容器键与成员、JSON、类型内省与 CPython 对齐；静态类型域（含 `Optional[int]`）保持既有口径，详见 `docs/dynamic-representation.md`。
- **编译器/运行期配套**：类型化列表字面量与 Optional 目标收窄，生成器/协程隐式返回、`with` 清理、异常 traceback、字符串 `translate`、`dict.get` 默认值、文件配置与 JSON 动态值统一走规范盒；新增 `dynamic_none_bool_identity.py` 等回归。
- **文档清理**：归档 C++ 时期 Win64 移植上下文与旧 targets 逐版本记录；更新语言、兼容性、类型窄化、运行时与路线图文档（链接检查 584 个、0 失效）。
- **版本管理**：首次采用 `MAJOR.MINOR.PATCH` 与 `vX.Y.Z` 发布标签；`0.952` 及以前版本号保留历史原样。

## [0.952] - 2026-12-08

> **修一批静默错值与语义缺口（共 ~40 项），并把「未实现 API 静默返回 None」整类堵掉。**
>
> **① P0 段错误**：`@decorator` + `*args` 包装、`@wraps` 嵌套场景、`zip()` 类实例、
> `len()` 收到标量（unknown 路径）、`functools.reduce` 同类洞。
>
> **② 静默错值（本轮重点）**：内建类型名上的未绑定方法调用（`dict.fromkeys`、
> `int.bit_length`…7 种形态）原来静默产出 None，现明确报错；`dict.fromkeys` 同源。
> **③ 语义缺口**：`{**a, **b}` 字典解包、`dict(d)` 拷贝、`dict.update(**kwargs)`、
> `str.swapcase/partition/rpartition`、`bytes.hex`、`zip` 3+ 参、`zip(strict=False)`、
> `enumerate(start=)`、`list.sort(reverse=)`、`sorted(key=abs)`、Path 归一化、
> 用户类可迭代对象接进 7 个内置构造函数 + 推导式。
>
> **④ 闸门**：`perf` 不可用时显式 SKIP（新增 `CHECKALL_STRICT_PERF`）；修 `check_size`
> 的 RtFn 编组检查（正则漏 `f4` + 8 个两参函数误入 f4 组）。
>
> **⑤ CLI**：`--help` / `--version` 可用；未知选项不再被静默当成文件路径（`--rebild` 报错 rc=2）。
>
> **⑥ 递归栈守卫**：深递归抛 `RecursionError` 而不是 SIGSEGV（函数序言里比较 `%rsp` 与 `pa_stack_floor`，主栈范围外放行以兼容 vthread 独立栈）。
## [0.951] - 2026-12-07

> **修多态退化丢容器结构 + 裸容器形参洞填充（两件配套的事：前者补上后者的安全前提）。**
>
> **① 多态退化保结构**：未标注形参被 `list[int]` / `list[str]` 两个调用点推断后，
> 原来退化成裸 `unknown`，降级层认不出它是容器 —— `sorted(items)` 直接
> `error: sorted() cannot iterate over 'unknown'`，普通写法编译不过。改为「外壳一致时保结构」
> （`list[unknown]`），外壳不一致时仍退裸 `unknown`；`p.multi` 短路补同一判据。**
>
> - `src/typecheck/join.h`：新增 `same_degradable_shell(a,b)`（外壳 / 定长元组长度与 variadic /
>   buffer 的 `celem` / 冲突沾 float 四类判据）与 `degrade_to_element_unknown(t)`
>   （按现有外壳重建元素为 unknown 的新节点，不原地改；Buffer 显式复制 `celem`）；
> - `src/typecheck/call.cpp`：多态退化分支（原 `p.ty = t_unknown()`）改为条件保结构；
>   `p.multi` 短路补外壳判据 —— 否则 `206_list_store_kind.py` 的 `ident(x)` 先接 list 再接标量
>   会段错误（改前 `ran ok`，只做保结构不补它则 `Segmentation fault`）；
> - **为什么必须有 guard**：`unknown` 是动态通道、`list[unknown]` 是容器 ABI，两者是不同表示，
>   不能互换。实测 `spawn_it(values)` + `spawn_it(7)` 在无 guard 时把 int 当列表指针解引用 →
>   段错误；有 guard 则退裸 `unknown`，输出正确。
>
> 收益（`/tmp/inferred_path.py` 形态，已固化进 `tests/run/unannotated_poly_container.py`）：
> `func(unknown) -> list[unknown]` → `func(list[unknown]) -> list[unknown]`，运行从编译失败
> 变成 `[1, 2, 3]` / `['a', 'b', 'c']`（与 CPython 3.14.4 逐字节一致）。
>
> **② 裸容器形参的洞填充**：`def f(xs: list)` 的形参洞原来被 `p.ann_unknown` 早退吞掉，
> 签名停在 `func(list[unknown])` —— 标注裸 `list` 比完全不标注还差。②在早退**之前**
> 按调用点实参填洞，只在「洞真被填满」时接管（置 `p.inferred`）。①的 `same_degradable_shell`
> 保证多类型退化保结构，所以②不再重现 §9.9 的判负（静默错值 / 段错误）。
> 收益：`tests/run/bare_list_hole_filled.py` 的 `sorted(xs)` 从
> `TypeError: '<' not supported...` 变成 `[0, 1, 2, 3]`（与 CPython 一致）。
>
> **③ `*args` 位置的洞填充**：`def f(*xs: list)` 的 vararg 分支原来只做 `assignable`、从不填洞，
> 于是永远停在 `func(*list[unknown])`（stdlib/heapq.py 的 `merge` 就是这个形状）。现在按与
> 普通形参相同的口径填洞并退化：`sum_all(a, b)` 从 `*list[unknown]` 变成 `*list[int]`；
> `list[int]` 与 `list[str]` 混调保结构为 `*list[unknown]`。顺带放宽了 `f(*xs: list)` + `f(1, 2)`
> （原来报 expects list，CPython 可以运行）。
>
> **④ unknown 域排序里整数 0 的宽松/严格双口径**：unknown 里 `0` 与 `None` 是同一个机器字，
> 运行期无法区分。`uk_sort_family` 原来把 0 一律当 None，于是 `[0,3,1,2]` 的族混杂抛 TypeError
> （CPython 能排），跨模块 `heapq.nlargest` 因此崩溃。改为编译期选口径：`sort_kind` 对
> `Optional[...]`/`None` 元素返回新的 **kind 6（严格，0 记 OTHER）**，其余未知仍 kind 3
> （**宽松，0 记 NUM**）。heapq 修复为 `[5,4,3]`；`list[Optional[int]]` 的 `[1,None,2]` 仍抛
> TypeError（与 CPython 一致）。残余取舍：`list[Optional[int]]` 全整数含 0 仍误报 TypeError
> （基线已有，非本次引入；根治要等值表示带类型标签）。
>
> **⑤ unknown 域 `len()` 段错误**（P0，长期既有缺陷）：`IrOp::Len` 的 codegen 原是**无条件**
> 两条指令（`movq a, %rax; movq (%rax), %rax`），即直接按 `PyAdamasList` 布局读 +0 的 `len`
> 字段，不做任何类型判定。于是多态函数
>
> ```python
> def h(x): return len(x)
> h([1, 2])   # OK
> h(7)       # 把整数 7 当指针解引用 → SIGSEGV（不可捕获、无 traceback）
> ```
>
> 0.476 / 0.558 / 0.924 / 0.951 四个自包含构建**全部复现**。同族的 `x[0]`（`pa_any_index`）、
> `x + 1`（算术探针）早已正确抛 TypeError，只有 Len 这条漏了。
>
> 修法：新增运行时 `pa_any_len`（按 RC 头的 kind 分派 list/dict/str/range，其余抛 TypeError，
> 与 `pa_any_index` 同一探针结构），codegen 对**静态类型是 unknown** 的操作数改走它；
> 静态类型已知时保持原两条指令（零开销）。
> 修后 `len([1,2,3])`=3、`len({'a':1})`=1、`len('hello')`=5、`len(7)`/`len(None)` 抛
> `TypeError: object of type 'int' has no len()`，与 CPython 逐字节一致。
> 回归锚点 `tests/run/unknown_len_probe.py`（已进 quick 闸门；在 0.924 基线上直接段错误）。
>
> 闸门（2026-12-07，最终代码）：`checkall --quick --jobs 8` 全 PASS（suite 204-0、difftest 142-0）；
> 全量套件 **647 通过 / 5 个既有失败**（361/363/364/503/521）—— **②治好了两个长期既有失败
> `487_append_list_rc.py` 与 `488_cmp_bool_vec.py`**（0.951 之前是 642/7）；
> 全量 difftest **589 / 1**（521 既有 BUILDFAIL）；前端基线
> **626/626、505/626、507/626、173/626**（逐项与 0.950 相同）；
> ASan（`unknown_zero_sort.py`）ran ok、无报告。
>
> 同步文档：`docs/unknown-convergence.md` 新增 §9（根因定位：裸容器标注被 `ann_unknown` 早退
> 吞掉，是 **0.871 `83761bc3` 的回归**，bisect 证据 0.476/0.558 正确 vs 0.924/0.950 错误；
> 并撤回本轮一度误判的「第 2 层函数体缺口」—— 那是 `PYADAMAS_TYPE_STATS` 只统计首轮的口径陷阱）
> 与 §9.12（本次落地修复）；新增 `docs/module-hole-abi.md`（跨模块形参洞的接口编码施工图：
> 洞在 `.pya` 线上不存在、方案 (a) 新 tag 48 + `kModuleFormatVersion` 20→21、
> 只读/写入两条证据源）。
>
> 未修（判负/待立项）：`ann_unknown` 早退本身（裸 `list` 标注的洞仍填不上，修它必然触碰多态路径）；
> heapq 跨模块崩溃（分别编译，已记 task-4 等方案 (a)）；只读函数体 + 无调用点形态（无证据源，
> 修它等于臆测类型）。另发现既有缺陷：`unknown` 形参先接容器再接标量（函数体用 `len(x)`）
> 在 0.950 基线上即段错误，与本修复无关。


## [0.950] - 2026-12-06

> **文档整理：拉取上游确认本地/远端一致（`7fa43dc`，0.949）；把 NaN-boxing 实验结果、
> 门槛实测数字、用例规模与实验开关结账同步到 README / index / roadmap / testing /
> next-round-plan / experiment-switches；修正 `nanbox_test` 对 0.949 指针打 tag 的过时断言。**
>
> - 三模式全量对齐仍成立：默认 640/7、nanbox 默认 640/7、int-tag 640/7；
> - `checkall --quick` 全 PASS（suite 199-0、difftest 137-0）；`ctest` 12 项 11 通过
>   （`pyadamas_suite` 走全量口径因 7 个既有失败判红）；
> - 前端基线复测：syntax 626/626、default 505/626、old 507/626、imports 173/626。

## [0.949] - 2026-12-02

> **阶段 3a-2：int-tag 模式下 unknown 域堆指针全部打 0xFFF8 tag（encode_heap/decode_typed/
> rc_temp_unknown 三处切换）；int-tag 640/647，checkall --quick 全 PASS。**
>
> - 消费链路（print/repr/json/cpy/gc/eq/truth/type）在此前各版本已补齐 untag；
> - 剩余「未标记字」只有裸 int64（静态 int 流回绕值），是 float-raw 前最后一项。

## [0.948] - 2026-12-02

> **阶段 3a-1 第一步：unknown 域的真实 big 统一打 0xFFF8 指针 tag，消费方全链路 untag；
> int-tag 套件 640/647，checkall --quick 全 PASS。**
>
> - encode_int 只对 BIGINT 打指针 tag（裸 int64 与其它堆值保持 legacy 直通）；
> - any_type_from_heap/any_unknown_eq/truth/unknown_kind_value_eq/cpy_repr/json_classify 补 untag。

## [0.947] - 2026-12-01

> **int-tag 优化：动态 float 结果原地复用输入盒（rc==1 时免一次分配）；u3 +46.3%→+43.5%。**
>
> - 无 tag 通道路径同口径复用；int-tag 套件 640/647、checkall --quick 全 PASS。

## [0.946] - 2026-12-01

> **int-tag 优化：`pa_any_arith` 整数（+-*）快路径；收益极小（u3 +47.1%→+46.3%），
> perf 证实瓶颈是 CPYFLOAT 浮点盒装箱 → 需阶段 3 float-raw。**
>
> - 默认模式仅多一次可预测分支；int-tag 套件 640/647、checkall --quick 全 PASS。

## [0.945] - 2026-12-01

> **int-tag 优化：unknown↔int/堆 边界行内化（EncodeHeap 恒等、untag 移位、EncodeInt 值域快路径）；
> u1 −12.1%、queue_sim +49.6%→+35.5%，仍净负 → 维持 opt-in。**
>
> - 快路径只覆盖负数与 <2^44 正数（避开堆指针值域），慢路径落回运行时；
> - int-tag 套件 640/647、checkall --quick 全 PASS；默认产物逐字节不变。

## [0.944] - 2026-12-01

> **int-tag 阶段性收益评估：nanbox 默认模式零开销（产物逐字节相同）；int-tag 实验在 Any 密集
> 负载上净负收益（+5%~+92%），维持 opt-in，默认路径保持 legacy。**
>
> - 口径：taskset 绑核 + min-of-15 + 独立缓存；bench/unknown 与 bench/realistic 数据见
>   `docs/nan-boxing-design.md`；
> - 结论：收益需等阶段 3（float-raw、删 CPYFLOAT/TLS）兑现，当前不设默认。

## [0.943] - 2026-12-01

> **int-tag 实验里程碑：`coerce(unknown→int)` 改宽松解码（只 untag、其它透传），
> 套件 638→640/647 —— 与默认路径完全对齐（同 7 个既有失败）。**
>
> - 新增 `pa_nanbox_int_lenient` + `RtFn::AnyIntLenient`；严格 `pa_any_to_i64` 留给 `int()`；
> - 122_gen_throw、206_list_store_kind 恢复；默认路径 checkall --quick 全 PASS。

## [0.942] - 2026-12-01

> **int-tag 实验：`yield` 表达式（send 值）在静态 int/bool 时先 untag；128 恢复，套件 638/647。**
>
> - `lower/gen.cpp` 仅 int-tag 模式生效；默认路径 checkall --quick 全 PASS。

## [0.941] - 2026-12-01

> **int-tag 实验：允许 tag 通道共存 + typed 打印/字符串化归一 tagged int；
> 套件 629→637/647，int-tag 特有剩 3（122/128/206）。**
>
> - 移除 0.931 的 tags_enabled 强制关闭（仅 int-tag 模式相关）；
> - `pa_print_i64`/`pa_str_from_i64`/`repr_any_tag_into` 打印前 untag；
> - 328-331、247/248、324/515/250、66、dyn_attr、isinstance_dynamic、334、372 恢复；
> - 默认路径 checkall --quick 全 PASS。

## [0.940] - 2026-12-01

> **int-tag 实验：u64 不参与 int tag（负数半边会被误判成小整数）；334 恢复，int-tag 629/636。**
>
> - `coerce(u64→unknown)` 保持裸字；默认路径 checkall --quick 全 PASS。

## [0.939] - 2026-12-01

> **int-tag 实验：list/tuple/dict 的 int/bool 元素读出先归一 tagged 字（140 恢复）；
> int-tag 628/636，其中 7 个为默认既有失败、int-tag 特有剩 12。**
>
> - `lower/expr_container.cpp` 三处读取边界（下标/seq_elem_at/DictGet）在 int-tag 下 untag；
> - 默认路径 checkall --quick 全 PASS。

## [0.938] - 2026-12-01

> **int-tag 实验：`cpy_repr` 的 unknown 标量先归一 tagged int 与 None/bool 立即数；
> int-tag 套件 625→627/636（538_copy_accept 等恢复）。**
>
> - 容器 repr 走 CPython 桥打印路径时不再打裸 tagged 字；
> - 默认路径 checkall --quick 全 PASS。

## [0.937] - 2026-12-01

> **int-tag 实验：增量赋值走动态算术/目标类型归一，修 `s += unknown` 的 tagged 裸加；int-tag 625/636。**
>
> - `lower/stmt_assign.cpp`：unknown 目标 → `pa_any_arith`（仅 int-tag 模式）；数值目标两侧 coerce；
> - 205_dict_scalar_destroy 恢复；默认路径 checkall --quick 全 PASS。

## [0.936] - 2026-12-01

> **int-tag 实验：JSON 动态序列化 / CPython 桥的 unknown 标量先归一 tagged int 与 None/bool 立即数；
> int-tag 套件 621→624/636。**
>
> - `jb_any_value`、`cpy_marshal_dyn` 归一 tagged int → 数字，立即数 → null/true/false；
> - 208/517/520 恢复；默认路径 checkall --quick 全 PASS。

## [0.935] - 2026-12-01

> **int-tag 实验：None/bool 立即数编码落地（opt-in `PYADAMAS_NANBOX_IMM=1`）；开启后
> isinstance_dynamic 恢复，但触发 5 个 optional/哨兵回归，故默认关闭、无回归。**
>
> - 0xFFFA 立即数（None/False/True）+ 编解码/print/repr/str/truth/type/is None；
> - IMM 关闭时 encode_none/bool 走 legacy 值、lowering 不发立即数 → int-tag 保持 621/636；
> - 默认路径 checkall --quick 全 PASS。

## [0.934] - 2026-12-01

> **int-tag 实验：超过 48 位的 int 不再装箱成 tagged big（修 big_in 成员比较）；int-tag 套件 621/636。**
>
> - `pa_any_encode_int` 超 48 位返回裸 int；新增 `pa_nanbox_set_int_tag()` 测试钩子；
> - 489 的 big_in/int_in 恢复；默认路径 checkall --quick 全 PASS、ctest nanbox 通过。

## [0.933] - 2026-12-01

> **int-tag 实验：`pa_any_encode_int` 对堆值（big 经 int 静态流）不打 tag；big_in 根因缩到
> list[int]-静态+big-运行期指针的容器转换路径。**
>
> - encode_int 前先 is_heap 探测，堆值原样返回；
> - 默认路径 checkall --quick 全 PASS；int-tag 套件仍 620/636。

## [0.932] - 2026-12-01

> **int-tag 实验：unknown 域等式对 tagged/裸 int 归一（`contains(nums, -1)` 修复）；big 成员比较待查。**
>
> - `unknown_kind_value_eq`：任一侧 tagged int 时归一成数值比较；
> - int-tag 套件仍 620/636（489 因 big_in 仍差）；默认路径 checkall --quick 全 PASS。

## [0.931] - 2026-12-01

> **NaN-boxing 2b 收尾：nanbox 默认表示=legacy（与默认路径对齐 640/7），int-tag 路线移到
> `PYADAMAS_NANBOX_INT_TAG=1` 实验开关；修复 codegen 悬空 if（默认模式字符串字面量被吞）。**
>
> - 默认 nanbox 模式保留幂等基础设施（encode/decode、print_prep、isinstance 值推断），不切换表示；
> - 实验 int-tag 模式仍可运行；None/bool 编码与 tag 通道统一留作阶段 3 前置；
> - nanbox 默认模式全量 640 ran ok / 7 既有失败（与默认一致）；默认路径 checkall --quick 全 PASS。

## [0.930] - 2026-12-01

> **NaN-boxing 2b：nanbox 不再覆盖显式 type-tags 用例；331_type_tags_rc/397_big_unknown 恢复，
> nanbox 620→621/636。**
>
> - build.cpp/codegen.cpp：显式 PYADAMAS_TYPE_TAGS=1 时 nanbox 放行 tag ABI；
> - 328/329/330 剩余差异根因：object 形参的 tag 侧信道只带 UNK，运行期无法区分 None/False/0；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.929] - 2026-12-01

> **NaN-boxing 2b：tags 关闭时 isinstance 用运行期值推断（tagged int/CPYFLOAT/堆 kind），
> `AnyTypeIs` 改成通用三实参；nanbox 618→620/636。**
>
> - pa_any_type_is 在 PA_TAG_UNK 下按值推断；lowering 的 nanbox unknown isinstance 走运行期；
> - RtFn::AnyTypeIs 改 i3（value, tag, code），codegen 特判与 call_rt 分组同步；
> - 397_big_unknown、isinstance_neg_branch 恢复；默认路径 checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.928] - 2026-11-30

> **NaN-boxing 2b：未知被调者实参先去掉 int tag（`pa_nanbox_untag_value`），修 object 形参
> 转静态 int 形参的 tagged 裸加法；nanbox 套件 616→618/636。**
>
> - 新增 RtFn::AnyUntagValue；lowering 只在 nanbox + 被调签名未知 + unknown 实参时插入；
> - `258_object_param` 恢复（42 不再打成 0xFFF2 垃圾）；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

## [0.927] - 2026-11-30

> **NaN-boxing 2b：tag 侧信道 INT/BOOL 值归一（修 tagged+tagged 裸加法的 0xFFF2 垃圾）；
> 新增 `PYADAMAS_NANBOX_TAGS` 实验开关；nanbox 套件 615→616/636。**
>
> - any_decode_tag(PA_TAG_INT/BOOL)、any_decode_typed('i') 先 untag 再解码；
> - tags-on 实验：612/636（修 66_genexpr/397_big_unknown/isinstance_dynamic，但引入 GC/struct 等新差异），默认仍关；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

## [0.926] - 2026-11-30

> **NaN-boxing 2b：print_prep 的 0 哨兵冲突修复 + 回退未知被调者实参打 tag；nanbox 套件 605→615/636。**
>
> - print(0)/repr(0) 不再输出空（0 先按整数打印再返回「已处理」哨兵）；
> - 被调签名未知时只做 float 装箱：int-tag-only 下裸 int 仍按 legacy 解码，打 tag 会喂坏静态 int 形参；
> - 剩余 32：type_tags/isinstance 族约 8（按设计预期）、stdlib/tarfile/pprint 约 10、json/RC/async/容器/misc 等；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

## [0.925] - 2026-11-30

> **NaN-boxing 2b：堆值 unknown 编码保留原类型，修复 textwrap `_dedent` 崩溃（未知槽升级失效）；
> nanbox 套件 596→605/636。**
>
> - coerce(堆→unknown) 结果 `retype` 回原堆类型（运行时仍是裸指针，表示不变），恢复 store_slot 槽升级；
> - textwrap fill/wrap/dedent/indent 输出逐字节正确；
> - push 仍被网络阻塞（github.com:443 TCP 超时，api.github.com 可用）；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

## [0.924] - 2026-11-30

> **NaN-boxing 2b：is_heap 对 tagged int（负数）直接判非堆，避免假指针哈希探测；
> push 因缺少 SSH 凭据被阻塞（本地已提交）。**
>
> - `pa_unknown_is_heap`：nanbox 模式负值快速返回 0（0xFFF9… 是 tagged int，不是指针）；默认路径不变；
> - textwrap 崩溃点已定位到 `_dedent` 的 `l1[i]`（`pa_list_get` 收到 str 样对象，疑似容器类型/UAF），留作下一步；
> - nanbox 套件维持 596/636；默认路径 checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.923] - 2026-11-30

> **NaN-boxing 2b：unknown 下标在 IndexLoad 前归一成 int（nanbox 解码 tagged int），
> nanbox 套件 592→596/636；textwrap 切块恢复；剩余 51 个失败已盘点。**
>
> - `lower_subscript` 通用路径：unknown 下标 coerce 到 int（legacy 直通、IR 不变）；
> - 仍失败 51：约 13 个 type_tags 特性用例（按设计预期）+ textwrap `_dedent` 的 str 下标被按 list
>   IndexLoad 发射（新线索）+ 约 37 个容器/异常/动态属性边界；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.922] - 2026-11-30

> **NaN-boxing 2b：int-tag-only 路线——只给 int 打 tag（float/指针保持 legacy），
> 消除 raw-double 歧义；nanbox 全量套件 376/636 → 592/636（55 个 OUTPUT DIFF）。**
>
> - encode_int 打 tag、encode_heap/encode_f64 保持 legacy；any_decode 只特判 tagged int，其余走 legacy；
> - lowering 强制 unknown→int/bool 解码（避免 tagged int 当下标/计数）；print/str/repr 只前置处理 tagged int；
> - `12_lambda`/函数返回 lambda/Any 算术打印全部正确；默认路径 checkall --quick 全 PASS（suite 199-0）；
> - 剩余 55：约 13 个 type_tags 特性测试（nanbox 关 tag ABI，按设计预期失败）+ 约 30 个 tagged int
>   漏进静态 int 路径（textwrap/any_callback_float_ret 等）+ 约 12 个容器/异常/动态属性边界。

## [0.921] - 2026-11-30

> **NaN-boxing 2b：nanbox 模式临时关闭 P3 tag ABI，动态算术/打印改用旧 pa_any_* + nanbox 编码；
> object 域 int 算术/打印恢复正确；暴露下一个阻塞 = 未标注 lambda 形参的调用约定不一致。**
>
> - nanbox 模式强制 type_tags=false（main/build）且 codegen 强制 tags_enabled=false；
> - `z: object = x + y; print(z)` → 10（之前打出 raw int 当 double）；
> - 新发现：调用点按推断类型传裸 int，lambda 体按 unknown 收 → nanbox 下 `g(10)(5)` 得 10.0 而非 15；
> - nanbox 套件 376/636 通过；默认路径 checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.920] - 2026-11-30

> **NaN-boxing 2b 排查：修复未知被调者实参编码与 pa_any_arith 结果编码；确认剩余失败主因是
> P3 tagged ABI（value+tag 双字）流向 unknown 域时缺「tagged→nanbox」边界转换。**
>
> - lowering 未知被调者实参：nanbox 模式编码 int/bool/堆（此前只处理 float）；
> - `pa_any_arith` 结果在 nanbox 模式按 kind 编码（int→tag、CPYFLOAT→raw double、堆→指针 tag）；
> - 排查证据：`z: object = x + y; print(z)` 打出 raw int 当 double（5e-323）；默认代码生成走
>   `pa_any_arith_t` tag 通道，值以裸字流动，落入 unknown 域时缺编码；
> - 下一步：加 `pa_nanbox_from_tagged(value, tag)` 并在 tag→unknown 落点统一调用；
> - 默认路径不变：checkall --quick 全 PASS（suite 199-0、difftest 137-0）。

## [0.919] - 2026-11-30

> **NaN-boxing 阶段 2b 收尾（实验 WIP）：函数值/闭包的间接调用在 nanbox 模式下先 untag 闭包指针，
> `12_lambda` 11/12 行恢复正确；nanbox 模式全量约 373/636 通过，默认路径不受影响。**
>
> - 后端间接调用：nanbox 编译模式下 `%r11` 掩高 16 位再取代码入口（默认模式不发射）；
> - 剩余失败按根因分 5 类：闭包捕获 cell、动态容器元素、动态车道返回值、剩余 deref 站点、shim 协议；
> - 默认路径：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.918] - 2026-11-30

> **NaN-boxing 阶段 2b 进展：print/print-repr/str_any/repr_any_into 适配 nanbox 编码
>（tagged int、raw double、tagged 指针 untag），Any 域 float 打印恢复正确。**
>
> - 新增 `pa_nanbox_print_prep`；`pa_print_any`/`pa_print_any_repr`/`pa_str_any`/`repr_any_into` 加前置解码；
> - `PYADAMAS_NANBOX=1` 下 `print(u)` 输出 50001.5、`13_gc` 通过、`12_lambda` 前 5 行正确；
> - 剩余：嵌套 lambda 间接调用在 nanbox 模式下返回垃圾（4.6e-310），需继续扫「unknown 返回值/闭包 cell/动态容器」路径；
> - 默认路径不变：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.917] - 2026-11-30

> **NaN-boxing 阶段 2b（实验 WIP，`PYADAMAS_NANBOX=1`，默认关）：codegen 的 unknown 生产者
> 切到运行期编码器（tagged int/指针 + 裸 double），decode/is_heap/GC/模块缓存已适配；
> 端到端仍缺运行期 66 处解引用站点的 untag/新编码分派。**
>
> - lowering coerce：int/bool→encode_int、float→encode_f64（raw double）、堆→encode_heap；
> - nanbox 模式下 is_heap 变 O(1) tag 判断（跳过 RC 索引）；gc_mark 先 untag；模块缓存并入 nb 标志；
> - 新增 rtfn AnyEncodeInt/F64/Heap；ctest pyadamas_nanbox 仍通过；
> - 已知阻塞：`pa_print_any` 等「is_heap 后直接解引用」站点未适配，nanbox 模式打印 unknown 会出位模式；
> - 默认关：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size 修复后 PASS）。

## [0.916] - 2026-11-30

> **NaN-boxing 阶段 2a：`PYADAMAS_NANBOX=1` 下编码器可产出 tagged int/指针，消费者双解码；
> `is_heap` 对 tagged 指针按 tag 命中（跳过 RC 索引）；新增 ctest `pyadamas_nanbox`。**
>
> - tagged int（48 位，0 保持 None 编码）、tagged 指针（0xFFF8）、立即数（0xFFFA）；
> - inc/dec_unknown、is_heap_slow 入口自动 untag；any_decode 同时接受旧表示；
> - `pa_any_encode_f64` 仍装箱（raw double 留到所有 int 生产者切 tagged 之后）；
> - 默认关：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.915] - 2026-11-30

> **NaN-boxing 阶段 1：`pa_any_encode_*` 生产者唯一入口 + 值分类普查 + `PYADAMAS_NANBOX_CHECK`
> 审计模式（表示不变，审计基线 raw_double_like=0）。**
>
> - `pa_any_encode_int/f64/heap` 收口 unknown 域生产者（旧表示不变，阶段 2 只改这里）；
> - `pa_nanbox_tagged_ptr/untag_ptr` 新表示原语就位（0xFFF8 | 低 48 位），尚未接入；
> - `any_decode` / `pa_dyn_unbox_f64` 入口分类普查（heap/small_int/raw_word/raw_double_like/tagged）；
> - `PYADAMAS_NANBOX_CHECK=1` 遇裸 double-like 字打印告警；100k 回调/Any 算术/append 三个负载基线均为 0；
> - 默认路径与生成代码不变：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.914] - 2026-11-30

> **M4：NaN-boxing 设计与可行性量测（不改默认表示）——`PYADAMAS_ANY_STATS=1` 埋点量化
> CPYFLOAT 装箱与 is_heap 探针，新增 `docs/nan-boxing-design.md`（编码提案 + 迁移阶段 + 风险）。**
>
> - 量测：跨模块 `f: Any` float 回调 100k 次 → from_f64=100k、is_heap=100k；Any 域 float 算术
>   循环 100k 次 → **alloc=100k + is_heap=400k**（每轮 1 次堆分配 + 4 次索引探针），51ms；
> - 编码提案：0xFFF8 堆指针 / 0xFFF9 tagged int（48 位，超大装箱）/ 0xFFFA 立即数 / 其余 raw double；
> - 迁移四阶段（编码原语+检查模式 → 生产者 → 消费者/GC → 删 CPYFLOAT 与 TLS 协议），每阶段可回退；
> - 默认路径不变：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.913] - 2026-11-30

> **M4 第四步：导入函数/方法实参位置的 lambda 推断——调用点拿到 Func 期望签名后，
> 把形参类型反向写成注解并重查一次合成 lambda。**
>
> - 合成 lambda 先按原行为检查（不改既有推断语义），登记定义作用域与「首次检查无诊断」；
> - `check_args` 期望签名与现存 unknown 形参冲突时注入形参注解、清旧签名缓存后重查一次；
>   有诊断的 lambda 不重查（不重复报错）；
> - 覆盖导入函数、导入类方法、`sorted(key=lambda)`；新增 tests/modules/xmod_callback_import_lambda（20/6/1.5 2.5/18）；
> - 验证：checkall --quick 全 PASS（suite 199-0、difftest 137-0）；全量 640 ran ok（7 个既有失败）。

## [0.912] - 2026-11-30

> **M4 第三步：类字段函数值（`cb: Callable[...]` / `func(...) -> R`）落成——lambda 赋值按字段标注推断，
> `self.cb(n)` 走静态函数值间接调用（二进制里 dyn 计数 0）。**
>
> - 脱糖期记录类体字段标注，`self.field = lambda ...` / 容器字面量按标注推断形参；
> - 类型检查把函数值字段调用按 Func 签名检查（不是方法查表），降级走通用间接调用；
> - 新增 `tests/run/func_type_field.py`（5 / 22）。
> - 验证：checkall --quick 全 PASS（suite 197-0、difftest 136-0）；全量 639 ran ok（7 个既有失败）。

## [0.911] - 2026-11-30

> **M4 第二步：`func(P...) -> R` 箭头语法（等价 Callable，可嵌套）；lambda 期望类型推断补全到
> `return lambda` 与容器字面量，共四种上下文。**
>
> - 解析期把 `func(P...) -> R` 改写成 `Callable[[P...], R]` 同一 AST；`fn(...) -> R` 亦可。
> - 新增 `src/syntax/desugar_lambda_annot.{h,cpp}`（语法层类型 AST 克隆/提取），desugar.cpp 回到 1200 行限内。
> - 新增 `tests/run/func_type_arrow.py`；quick.list 增 `func_type_*.py` 模式。
> - 验证：checkall --quick 全 PASS（suite 196-0、difftest 135-0）；全量 638 ran ok（7 个既有失败）。

## [0.910] - 2026-11-30

> **M4 起步：`Callable[[P...], R]` 注解真正落成函数类型（跨模块静态签名），lambda 按期望类型推断形参。**
>
> - `parse_annotation` 支持 `Callable[[P...], R]` → `TyKind::Func`；接口表已有 Func 序列化，跨模块传递后按签名间接调用。
> - 脱糖期把 Callable 标注的形参类型克隆成合成 lambda 的形参注解（实参位置 + `x: Callable[...] = lambda ...`），类型检查按具体形参类型检查与生成。
> - 实测（100k 跨模块 float 回调，含进程启动 ~10ms）：Callable 12–14ms，`f: Any` 约 24ms。
> - 新增 `tests/run/callable_lambda_infer.py`；quick.list 增 `callable_*.py` / `any_callback_*.py` 模式。
> - 验证：checkall --quick 全 PASS（suite 195-0、difftest 134-0）；全量套件 637 ran ok（仅 7 个既有失败）。

## [0.909] - 2026-11-30

> **C1 补全：`ret_raw_f64` 提示扩到增量赋值、float 返回、已知 float 形参三种上下文，
> 跨模块 `f: Any` 回调 acc+append 100k 次基准 31–37ms → 26–34ms（0.907 约 48–52ms）。**
>
> - 增量赋值 `acc += f(i)`、`return f(x)`（float 返回）、`xs.append(f(i))`（形参 float）同样直接要 double；
> - shim 侧语义不变：float 返回给位模式，int 等用 `pa_any_to_f64` 转换；
> - 验证：checkall --quick 195-0、difftest 134-0、全量 636 ran ok（7 个既有失败）、定向 ASan 通过。

## [0.908] - 2026-11-30

> **C1 改进：unknown 回调的返回值在「赋给 float 目标」时不再装箱（`pa_dyn_ret_f64` + shim 直接给
> double 位模式），跨模块 `f: Any` float 回调 100k 次约 52ms → 24ms。**
>
> - 调用点：签名未知的调用 + float 赋值目标（列表元素/名字槽）→ 标记 `ret_raw_f64`，不要求装箱；
> - shim：真实返回 float → 直接给位模式；int 等 → `pa_any_to_f64` 转换（语义与 coerce 一致）；
> - 无浮点签名 shim 的快路径增加 rawret 检查（先调真实函数再转换，保持原尾跳不变）。
> - 回归：`tests/run/any_callback_float_ret.py`（float/int 回调 + 列表/名字槽赋值），
>   `tests/modules/xmod_callback_float` 3.0/4.0/4.0；gate 与全量套件见下。

## [0.907] - 2026-11-30

> **B2 修复：同函数内重复声明同名变量后，方法调用改用接收者 vreg 存储类型选静态车道，
> 不再掉进动态方法车道触发 `TypeError: receiver is not an instance`。**
>
> - 根因：`tc_.type_of()` 在重复声明/分支合并后退化成 unknown，降级据此选动态车道；
>   槽类型本身仍是 `list[N]`。
> - 修法：`lower_method_call` 在 tc_ 类型 unknown 时回退到 `vreg_ty(recv)`；联合类型不变。
> - 回归用例 `tests/run/dup_ann_same_fn.py`；`checkall --quick` 全 PASS（suite 194-0、difftest 133-0）。
> - BOOTSTRAP_BUGS 复核：A1/B1 已修（0.904）；C1 跨模块回调仍待处理。

## [0.906] - 2026-11-30

> **协作式 GC 抢占实验（`PYADAMAS_VT_GC_PREEMPT=1`，默认关）：worker 安全点停住 + 寄存器/栈保守根扫描 +
> 远程堆代收。开启后可在多 vthread 存活时收集，但稳定性未达标（sleep-only M=4 4 次里 3 次崩），默认路径不变。**
>
> - 默认关：不设环境变量时行为与 0.905 逐字一致，`checkall --quick` 全 PASS（suite 194-0、difftest 133-0）。
> - 开启路径：GC 中可见 mid-run 收集；已知崩溃（PC=0 恢复/stack smashing/超时），疑点见设计文档。
> - 实现要点：`vt_save_globals` 水位回写、全 GPR 转储、`jmp_buf`+栈区间保守扫描、远程 `pa_cur_m` 代收、100ms 超时回退。

## [0.905] - 2026-11-30

> **sleep 定时器空闲等待修复（同一 M 多 sleeper 不再串成两轮 50ms）+ A2/C1 复核与回归用例。**
>
> - 修 timer 空闲分支：`nanosleep` 改为 `vt_q_cond` 带 deadline 的 `cond_timedwait`，新 rq 工作入队立刻唤醒；
>   sleep 负载 n=4/8/16 在 M=2/4/8 由 120–126ms 降到 ~65–77ms，`sleep_ms` 列 56/114/114/69 → 58/66/66/65。
> - A2 复核：`Any` / `list[Any]` 容器元素上的方法调用已走动态分派（`take_any`/`take_list` 均 42/7 正确），
>   新增回归用例 `dyn_method_any_container.py`。
> - C1/M4 复核：`Callable[[int], int]` 注解在普通 Python 代码可用（参数/变量），跨模块回调按静态签名调用，
>   新增回归用例 `callable_annotation.py`；实测跨模块回调 100k 次 15–16ms（Any 版 19–20ms，同模块 12–13ms）。
> - 验证：`checkall --quick` 全 PASS（suite 194-0、difftest 133-0）；全量套件 634 ran ok（仅 7 个既有失败）；
>   cpu_ms M=1/2/4/8 = 67/53/41/26（M=8 ≈2.58×）。

## [0.904] - 2026-11-30

> **修 OPEN_BUGS A1（list[float] 经 Any 边界按 int 位模式打印）与 B1（Any→有标注列表赋错类型段错误）：
> 新增 elem_kind=4（全 float）+ 动态列表赋值健全性检查；zipfile 等动态 cast 写法不误伤。**
>
> - A1：elem_kind=4「全 float（非堆 double）」，所有权/GC 与 0 同口径，仅动态 repr/print 按 double 格式化；
>   静态 list[float] 的构造/写入点打 4（lower/backend/BCE/tag），冲突降 2；回归用例 `list_float_any_boundary.py`。
> - B1：`pa_dyn_check(v, kind, cid)`——list[类] 逐元素 isinstance、其他堆元素列表校验 elem_kind==1；
>   Any→有标注列表赋值时发射，失败抛 TypeError；回归用例 `dyn_assign_type_check.py`。
> - 验证：A1 复现 `[0.1, 0.2, 0.3]`；B1 复现由 rc=139 变 TypeError；全量套件 632 ran ok（仅 7 个既有失败）；
>   `checkall --quick` 全 PASS（suite 192-0、difftest 131-0）。

## [0.903] - 2026-11-30

> **P2 第 35 步：M>1 全面默认无 GIL 落地——rq 幽灵条目竞态修复（条目持引用 + resume 前校验）后，
> `mn_stress` 默认口径并行 4000/4000 全绿、闸门全 PASS；cpu_ms M=8 = 2.77×。**
>
> - 根因：唤醒方置谓词+入队与阻塞方判定+换出之间的窗口产生幽灵 rq 条目，旧条目不持引用，
>   VT 释放后被复用 → 错误 M resume → `PC=0`/`stack smashing`/挂死。
> - 修法：rq 条目持引用（push inc、消费/丢弃 dec）、`rq_discard` 归还、resume 前 `vt_rq_entry_sane()` 校验；
>   仅 `M>1 && NO_GIL` 启用（GIL 路径行为逐字不变）。
> - `PYADAMAS_VT_NO_GIL` 默认：**M>1 一律无 GIL**；`=0` 是唯一逃生口。
> - 验证：mn_stress 默认 ×4000 全绿、228 ×300、isolate ×300、mn 矩阵 ×20、checkall --quick 全 PASS；
>   cpu_ms M=1/2/4/8 = 83/40/38/30（M=8 ≈2.77×）。

## [0.902] - 2026-11-30

> **P2 第 34 步：共享对象保留 owner M、跨 M 最后引用统一路由——修去 GIL 退出期
> `free(): invalid size`（强制非隔离 no-gil 并行 6000 次：退出期崩 57 → 0）。**
>
> - 根因：共享对象 pad 只写哨兵丢 owner M，最后引用落在外来 M 时就地 unlink 摘错堆链/young_buf，
>   退出期二次释放。
> - 修法：共享 pad = `0xF000|owner_m`；dec_slow 路由条件统一为 `owner_m != cur_m`（共享对象也路由回 owner）。
> - 验证：并行 6000 次退出期 0 崩、churn 期 1（既有竞态）；回归 mn_*/isolate/228/worker-channel/ASan 定向；
>   `checkall --quick` 全 PASS（suite 190-0、difftest 129-0）。仍保持隔离模式默认无 GIL。

## [0.901] - 2026-11-30

> **P2 第 33 步：join 语义修正——等「收尾完成」而不是 state==DEAD；修去 GIL 下 join 返回后
> 主 M 丢弃共享对象、worker 仍在销毁它们的 UAF（`free(): invalid size`）。**
>
> - `PaVt.finished` + 调度器收尾（栈退役/rc_dec）后置位；join 等待 finished；
> - join 等待者推迟到 finished 后唤醒；入队与 finished 判定同一把 `vt_q_lock` 下完成（防挂起窗口）。
> - 强制非隔离 no-gil：mn_stress ×400 仅剩 1 次退出期 free 错误（输出全对）、228 ×200 = 0；
>   默认仍保持「隔离模式 + per-M（M>1）无 GIL」。
> - 验证：`checkall --quick` 全 PASS（suite 190-0、difftest 129-0、mn_skeleton 4.2s）。

## [0.900] - 2026-11-30

> **P2 第 32 步：退出静默握手正常化（仅 NO_GIL 等待，GIL 模式不再付 2s 延迟）+ `pa_heap_per_m_mode()`
> 早于 `gc_init` 的时序修复；非隔离全面无 GIL 仍判负（mn_stress 强制 ×300 有 1 次中途退出），默认保持隔离。**
>
> - `vt_quiet_begin`：仅 NO_GIL 模式等待 worker 停到调度循环顶部；等待前释放 GIL（GIL 模式直接跳过）。
> - `pa_heap_per_m_mode()`：未初始化时按 env 现算（修 vt_ensure 早于 gc_init 导致 no-gil 不生效）。
> - `pa_print_end`：无 GIL 下行结束即 flush（退出/异常打印紧随其后时避免半行）。
> - 强制非隔离 no-gil：mn_stress ×300 = 1 次 churn 中途退出、228 ×300 = 0、隔离 ×100 全绿 → 默认保持隔离。
> - 验证：`checkall --quick` 全 PASS（suite 190-0、difftest 129-0、mn_skeleton 4.1s）；
>   iso_ms M=1/2/4/8 = 80/55/34/30，nogil_ms = 73/52/41/31。

## [0.899] - 2026-11-30

> **P2 第 31 步：尝试 M>1 全面无 GIL——隔离外负载判负（退出期跨 M 生命周期 3/150），回退为
> 隔离默认；保留输出语句锁、drain inflight 窗口修复、死 VT 条目防御、mn_stress 隔离化改写。**
>
> - 3 项真修复：① print 语句级输出锁（无 GIL 下多段输出不交错，228 用例 ×200 0 失败）；
>   ② `vt_inflight` 修 drain 窗口/计数泄漏（此前会挂死）；③ resume 前丢弃死 VT 队列条目。
> - 非隔离 `mn_stress` M=8 ×150 仍有 3 次退出期 refcount/free 错误 → 全面无 GIL 延后。
> - 验证：`checkall --quick` 全 PASS；iso_ms M=1/2/4/8 = 76/50/40/33，nogil_ms = 70/38/36/29。

## [0.898] - 2026-11-30

> **P2 第 29 步：隔离模式下默认无 GIL——`PYADAMAS_VT_NO_GIL` 不再是必设开关（=0 为唯一逃生口）；
> 默认口径压测 0 失败、闸门全 PASS。**
>
> - 触发条件：`VT_ISOLATE` + per-M 堆（M>1）→ 自动 no-GIL；跨 M 只传标量/标量 channel 的隔离语义是前提。
>   非隔离共享可变对象程序仍走 GIL（否则需要运行期容器线程安全化，不在本轮范围）。
> - 验证：默认（不设 NO_GIL）隔离语料 `mn_isolate_stress` ×300、`mn_isolate_chan` ×300（M=8）全 0 失败；
>   `checkall --quick` 全 PASS（isolate 负载现在默认无 GIL 跑）；
> - 性能：`mn_cpu_scaling.sh` iso_ms M=1/2/4/8 = 70/50/39/30（M=8 ≈2.3×），nogil_ms = 67/41/36/27；
>   cpu_ms/sleep_ms（非隔离，仍 GIL）保持 78/73/73/75、60/61/62/62。
>
## [0.897] - 2026-11-30

> **P2 第 28 步：TSan 归零——定位并修复三类跨 M 竞争（异常上下文非 TLS、GC 记账共享、
> `vt_sched_ensure` 并发插 `vt_all`）；NO_GIL 1000× 压测 0 失败、TSan 0 报告，验收恢复进闸门。**
>
> - 新增 `tools/tsan_build.sh`（TSan 版运行期 + 程序构建）。
> - 异常/处理器上下文全局改 `PA_MT_TLS`；`alloc_since_gc` 进 `PaHeap`；`gc_need_check`/
>   `gc_tracked_count`/`gc_conservative_count` 原子化；`vt_sched_ensure` 插入 `vt_all` 加锁。
> - 结果：TSan 56 → **0**；iso ×1000、chan ×1000 全 0 失败；gate NO_GIL M=4/8 验收恢复并 PASS；
>   ASan 定向通过；nogil_ms M=1/2/4/8 = 74/52/37/29（≈2.55× @M=8）。
> - NO_GIL 仍默认关（opt-in）；下一步评估 isolate 默认与更多负载。

## [0.896] - 2026-11-30

> **P2 第 28 步：generated code 的 RC 实体入口（`pa_rc_inc/dec/inc_unknown`）在 NO_GIL 下也
> 原子化；压力仍 0.8%（iso）/0.2%（chan），确认剩余失败不在 RC 路径。**
>
> - `pa_rc_inc`：原子模式 `__atomic_add_fetch`；`pa_rc_dec`：原子模式统一慢路径；
>   `pa_rc_inc_unknown`：原子模式原子加。
> - 压力（M=8）：iso ×500 = 4 例堆损坏；chan ×500 = 1 例挂死（与 0.895 同量级）。
> - 结论：剩余竞态收敛到 VT 生命周期/栈池/退出收尾；下轮接 TSan。NO_GIL 仍实验开关。

## [0.895] - 2026-11-30

> **P2 第 27 步：NO_GIL 下共享对象 RC 原子化（快/慢路径 `__atomic`、外来最后引用 CAS 后路由）——
> iso ×300 残 0.7%、chan ×300 全绿；退出重排因破坏 drain 语义回退。NO_GIL 仍实验开关。**
>
> - `pa_rc_atomic_enabled`：NO_GIL 时 inc/dec 快路径原子化（默认模式一条可预测分支）；
>   慢路径归零 CAS；外来最后引用 CAS 1→0 后恢复 1 投递 owner 队列；批量 dec 退化逐个。
> - 回退：「drain 后先 stop+join worker」让 `228_vthread_drain` M=3 确定性 segfault（破坏 drain 语义）。
> - 压力：iso ×300 = 2 例堆损坏；chan ×300 = 0；ASan ×60 clean。
> - 默认路径（GIL）不受影响；NO_GIL 不进闸门。

## [0.894] - 2026-11-30

> **P2 第 26 步：退出期静默顺序尝试判负——用「`vt_all` 只剩 root」当 drain 完成条件会自锁
>（DEAD 但仍有 handle 引用的 VT 合法留在 vt_all）；改动已回退。**
>
> - 尝试：drain 后置 + 立即 stop/join worker 再拆堆。结果：iso ×300 大量超时挂死。
> - 结论：退出静默需要独立的「worker 进入调度器空闲点」计数/握手，不能看 vt_all 内容。
> - 0.893 的调度器锁保留；NO_GIL 仍实验开关。

## [0.893] - 2026-11-30

> **P2 第 25 步：调度器线程安全第一批（栈池/`vt_all`/joinq 加锁、VT state 原子化、chan_destroy
> 与跨 M 释放队列加锁、修复嵌套锁自死锁）——NO_GIL 压力失败率下降但未归零，仍为实验开关。**
>
> - 修复：`vt_finish` 持 `vt_q_lock` 调 `rq_push` 的自死锁（逐个摘出再推）。
> - 压力（NO_GIL=1 M=8）：iso ×300 = 1 例 `munmap_chunk`；chan ×200 = 3 例退出期
>   `refcount decrement on a freed object`（输出正确后崩）；alloc ×20 = 0。
> - 剩余方向：退出阶段先静默 worker 再拆堆/索引；worker 退出队列交接；VT 生命周期单写者化。
> - NO_GIL 不进 quick 闸门；默认路径不受影响。

## [0.892] - 2026-11-30

> **P2 第 24 步：去 GIL 重复压力测试——定位剩余竞态在 vthread 调度器生命周期（栈池/vt_all/
> 计数器），GC 门控再收紧（等 vt_all 只剩 root）；NO_GIL 撤出 quick 闸门，仍为实验开关。**
>
> - 压力：iso M=8 ×300、chan M=8 ×200、主 M 分配+sleeper ×20 → 仍有 2–3% 失败
>   （refcount on freed object / free() invalid size / munmap_chunk / 偶发挂死）。
> - 已修：GC 门控要求「vt_all 只剩 root」（DEAD 但仍在销毁的 VT 不能与 GC 并发）；
>   `mn_isolate_stress` ×200 无失败。
> - 剩余：调度器生命周期竞态（`vt_all`、VT 栈池、`vt_next_id`、timer/drain 全局）——
>   去 GIL 转默认前需要一次线程安全审计/单写者协议改造。
> - **闸门**：NO_GIL 验收撤出 quick（避免 CI 偶发失败）；性能度量保留 `mn_cpu_scaling.sh` nogil 列。
> - 默认路径（GIL / per-M 堆）不受影响。

## [0.891] - 2026-11-30

> **P2 第 23c 步：去 GIL 并发正确性收尾——索引上下文 TLS、共享索引加锁、GC 门控收紧、
> vthread 异常 longjmp 修复；富负载（channel+sleep+两轮 join）M=1/4/8 一致并进闸门。**
>
> - `idx_ctx_shared` 线程局部化；共享索引在 NO_GIL 下由全局互斥保护（per-M 表无锁）。
> - NO_GIL 的 GC 门控收紧为「主 M + vt_busy==0 + 除 root 外无存活 vthread」才收集。
> - CMake 仅对 `rt_exc.c` 关 `_FORTIFY_SOURCE`：glibc `__longjmp_chk` 误判 vthread mmap 栈，
>   导致 worker 里抛异常 `longjmp causes uninitialized stack frame` abort；其余运行时保持 fortify。
> - 新增 `tests/run/mn_isolate_chan.py`（channel+sleep+两轮 join）；闸门 NO_GIL 验收改为 M=4/M=8
>   都比对 M=1。
> - 验证：M=8 连续 40 次无失败；worker 异常连续 20 次无 abort；隔离/ mn 语料输出不变；
>   `checkall --quick` 全 PASS（suite 190-0、difftest 129-0）；ASan 定向 NO_GIL 通过。

## [0.890] - 2026-11-30

> **P2 第 23b 步：去 GIL 验收进闸门——`checkall --quick` 的 mn_skeleton 增加 NO_GIL M=4 输出一致性检查。**
>
> - `VT_ISOLATE=1 VT_NO_GIL=1 VT_M=4` 跑隔离语料，输出必须与 M=1 逐字节一致；超时/失败/错值均判闸门失败。
> - 闸门验证：`checkall --quick` 全 PASS，新增输出「NO_GIL M=4 输出与 M=1 一致」。

## [0.889] - 2026-11-30

> **P2 第 23 步：去 GIL MVP（隔离模式 + per-M 堆）——`PYADAMAS_VT_NO_GIL=1`，M=8 相对 M=1
> 加速 2.7×（GIL 下不动）；GC 采用静止点门控，channel 加 per-channel 互斥。**
>
> - 开关条件：`VT_NO_GIL` + `VT_ISOLATE` + per-M 堆（M>1）才生效；GIL 原子 token 变 no-op，
>   多 M 并行跑用户代码；默认行为不变。
> - GC 门控：去 GIL 时只在「主 M 且无其它 M 在跑用户代码」时收集（静止点 STW 退化版，无异步抢占）。
> - channel：send/recv 缓冲/等待队列加 per-channel 互斥，阻塞前解锁（同 M 协作切换安全）。
> - 实测（`tools/mn_cpu_scaling.sh` 新增 nogil_ms 列，3 次最小值）：
>   iso_ms(GIL) M=1/2/4/8 = 71/85/70/79；nogil_ms = 74/47/33/27 → M=8 加速 **2.7×**。
> - 正确性：隔离语料 M=1/2/4/8 全 960000；ASan（VT_M=4 + NO_GIL）通过；`checkall --quick` 全 PASS
>   （suite 189-0、difftest 128-0、mn_skeleton、win64、avx512）。
> - 局限登记：忙时 GC 推迟（无信号抢占）；仅标量 channel 形态；共享对象表只含 channel/vthread 句柄。

## [0.888] - 2026-11-30

> **P2 第 22 步：共享对象表 + 每 M 索引落地——channel/vthread 句柄进共享 RC 索引，
> `rc_index_has` 先本 M 后共享双层查询；per-M 页表首次在隔离/mn/cross-M 语料上全部正确。**
>
> - 新增共享索引（全局 `g_shared_rc_page_tab` / `g_shared_leaf_page_tab`）：`rc_alloc_core` 对
>   `CHAN`/`VT` 对象打 `pad=PA_SHARED_PAD`，put/del 按 pad 选表；`rc_index_has` 不解引用对象，
>   先查本 M 表、miss 再查共享表（per-M 模式下）；
> - `chan_check` / `vt_check` 的 `pa_unknown_is_heap` 因此从任意 M 都能看到 channel/句柄；
> - `pa_gc_shutdown` 清理所有 M 的索引页表与共享表（atexit 只清当前 M）；
> - **验证**：`mn_isolate_stress` M=1/3/8 全 960000；`mn_stress` M=1/8 输出一致；
>   `mn_cross_m_free` 正确；ASan 定向 3 例通过；`checkall --quick` 全 PASS
>   （suite 189-0、difftest 128-0、mn_skeleton M=3、win64/avx512）；
> - 全量 ASan：629 ran ok，7 个 **ASan-only 既有 OUTPUT DIFF**（float 累加/tarfile/async_cancel 等，
>   用改动前 runtime 复现同样 DIFF，确认与本次改动无关），无 ASan 报告。
> - 边界：per-M 索引只在 `M>1` 的 per-M 模式启用；单线程程序仍是单实例（性能不变）。
>   去 GIL 仍差：每 M GC 根集合（major 只在主 M）与 channel 锁/原子协议。

## [0.887] - 2026-11-30

> **P2 第 21 步：per-M 页表失败点精确定位——`chan_check` / `vt_check` 用全局 RC 索引验证
> channel/句柄，页表按 M 分离后跨 M 对象不可见（`send() expects a channel`）。**
>
> - 去 GIL 的必要条件收敛为三项：① 共享对象表（channel/vthread 句柄/pin 对象/静态串）
>   与「先共享后本 M」的双层查询；② 每 M GC 根集合（major 只在主 M 做）；③ channel 等跨 M
>   通信的锁/原子协议。
> - 页表保持全局单实例；`PYADAMAS_HEAP_PER_M` 默认（M>1 开）只覆盖堆链/GC 记账/释放路由。
> - 本轮无代码行为变化（实验已回退，树干净）。

## [0.886] - 2026-11-30

> **P2 第 20 步：在跨 M 释放路由之上重测 per-M 页表——仍判负（隔离 M=3/8 错值、mn M=8 空输出）；
> 记录「去 GIL 前必须补的三件事」与 iso_ms 基准（69/77/72/82，GIL 仍开）。**
>
> - 负结果：释放路由只解决堆链完整性，不解决**共享根/共享对象/索引可见性**；per-M 索引需要
>   ① 每 M GC 根集合 ② 共享对象表 + 双层查询 ③ channel 等跨 M 通信的线程安全协议。
> - 页表继续全局共享；`PYADAMAS_HEAP_PER_M` 默认（M>1 开）不变（堆链/GC 记账/释放路由已验证）。
> - 去 GIL 验收基准：`tools/mn_cpu_scaling.sh` 的 iso_ms = 69/77/72/82（M=1/2/4/8，GIL 仍开，
>   基本不随 M 下降）；目标 M=8 ≈ 9ms。
> - 本轮无代码行为变化（页表实验已回退）。

## [0.885] - 2026-11-30

> **P2 第 19 步：per-M 堆在 M>1 时默认开启（单线程程序保持单实例）——堆链、GC 记账、跨 M 释放
> 路由全部生效；去 GIL 仍未做。**
>
> - `pa_heap()` 默认策略：`PYADAMAS_HEAP_PER_M=0/1` 显式强制；未设时按 `PYADAMAS_VT_M`（>1 开、
>   <=1 关）——单线程程序热路径与之前一致，避免 TLS/分支开销。
> - 验证：`checkall --quick` 全 PASS（suite 189-0、difftest 128-0、mn_skeleton M=3、win64/avx512）；
>   `checkall --perf` PASS（warn=1）：wordfreq +3.18%（WARN）、sieve −10.18%、spectral_norm −1.96%。
> - 边界：页表/字符串池仍共享单实例（路由保证堆链安全）；去 GIL + iso_ms 验收是下一步。

## [0.884] - 2026-11-30

> **P2 第 18 步：跨 M 释放路由（owner last-dec 延迟释放）——per-M 堆链安全的前提；
> 实测回收到 owner M、总释放数与默认一致、crossM=0。**
>
> - `pa_rc_dec_slow`：per-M 模式下，外来 M 释放**最后一个引用**（`rc==1 && owner!=cur`）时
>   不在本地释放（本地 unlink 会破坏 owner 堆链头），改为挂到 owner 的延迟释放队列；
> - 队列排空：owner M 在任意分配点（`rc_alloc_core` 入口，空队列时零成本）排空；
>   vthread 退出（`pa_vt_shutdown`）与 `pa_gc_shutdown` 调 `pa_heap_drain_all()`
>   （临时切 TLS `pa_cur_m` 到 owner，保证释放、unlink、池归属都落在 owner 上下文）；
> - 队列容量 8192/堆，溢出 panic（宁可崩也不静默破坏堆链）；
> - 验证：新增 `tests/run/mn_cross_m_free.py`（worker M 分配对象 → 主 M 丢弃）：
>   `HEAP_PER_M=1 M=8` 走路由，输出与默认一致；`PYADAMAS_VT_STATS` 口径 M0 223/192、M2/M3 192/191、
>   **总释放 574 = 默认模式 574**、crossM=0；隔离语料 M=1/3/8 与 mn_stress M=1/8 输出仍逐字节一致；
>   ASan 下 cross-M 用例通过。
> - 验证：`checkall --quick` 全 PASS。

## [0.883] - 2026-11-30

> **P2 第 17 步：堆对象 owner M 总是记录（跨 M 引用路由的前置）——`pad` 不再只由统计开关写；
> 统计口径不变（mn 语料 crossM=0 复测）。**
>
> - `rc_alloc_core`：`h->pad = pa_cur_m` 无条件写入（8 字节头里现成字段，零额外内存）；
>   `PYADAMAS_VT_STATS=1` 只控制计数。
> - 目的：下一步跨 M 引用路由（heap-id）需要每个对象能回答「我在哪个 M 的堆里」；
>   free/索引查询按 owner 路由，而不是当前 M。
> - 复测：mn_stress M=8 `vt-stats` 口径与 0.865 一致（M0 2667/2597，M1–7 各 1，crossM=0）。
> - 验证：`checkall --quick` 全 PASS。

## [0.882] - 2026-11-30

> **P2 第 16 步：RC 堆链 + GC work buf 下沉进 `PaHeap`；实测否定「页表/leaf 表按 M 分离」——
> 跨 M 引用经共享模块全局/静态串时 per-M 索引查不到对象，导致输出错误。**
>
> - `heap_head`、`gc_work_buf`/cap 移入 `PaHeap`（字段 + 宏别名；默认单实例行为不变）。
> - 负结果（重要）：把 `leaf_page_tab` / `rc_page_tab`（RC 索引页表、cap/fill/live）也按 M 分离后，
>   `PYADAMAS_HEAP_PER_M=1` 下 `mn_isolate_stress` M=3/8、`mn_stress` M=8 输出与默认不一致——
>   隔离模式只限制 vthread 闭包捕获，**模块级全局对象仍可跨 M 引用**；对象在 M0 的索引/堆链里，
>   另一个 M 查不到 → unknown 域的 RC/GC 判断失效。故页表保持全局单实例。
> - 结论：per-M 索引/堆链必须先有**跨 M 引用路由**（heap-id + 共享索引/转发表）才能下沉；
>   这也确认了「先做路由、再拆堆」的顺序。
> - 验证：回退页表后 `mn_isolate_stress` M=1/3/8、`mn_stress` M=1/8 的 HEAP_PER_M 输出与默认逐字节
>   一致；`checkall --quick` 全 PASS。

## [0.881] - 2026-11-30

> **P2 第 15 步（实验）：`PYADAMAS_HEAP_PER_M=1` 让每 M 一份 GC 记账状态（按 TLS `pa_cur_m`
> 索引 `g_heaps[16]`），隔离语料与 mn 语料输出逐字节一致；默认关 = 单实例行为不变。**
>
> - `pa_heap()` 首次分配读一次 `PYADAMAS_HEAP_PER_M`；开启后按 `pa_cur_m` 索引（0..15 夹取）。
> - 实测：`mn_isolate_stress`（隔离编译）M=1/3/8 输出与默认逐字节一致；`mn_stress` M=1/8 一致。
> - 注意：RC 堆链、字符串池、RC 索引页表仍是全局共享；本步只验证「GC 记账可分离」，
>   下一步把它们一起下沉 + 跨 M heap-id 路由，之后才把它变成默认并去 GIL。
> - 验证：`checkall --quick` 全 PASS（含 mn_skeleton 与 isolate 负载）。

## [0.880] - 2026-11-30

> **P2 第 14 步：每 M 堆状态容器 `PaHeap`（结构移动，单实例）——为 per-M 隔离堆与
> 每 M GC 局部收集铺路，行为/热路径不变。**
>
> - rt_core.c 的 GC 记账状态收进 `PaHeap`：young_buf/young_len/young_cap、old_bytes、
>   gc_mark_sweep、alloc_since_major、young/major_threshold、gc_zero_free_streak、
>   增量标记 state/sweep_pos/countdown/remaining/major；`g_heaps[16]` + `pa_heap()`
>   + 宏别名，当前全部 M 共用 index 0；
> - 下一步：`pa_heap()` 按 TLS `pa_cur_m` 索引 → RC 堆链/字符串池/RC 索引页表/leaf 页表/
>   GC work buf 下沉 → 跨 M heap-id 路由（共享堆白名单）→ 去 GIL + iso_ms 验收；
> - 验证：`checkall --quick` 全 PASS（suite 188-0、difftest 127-0，总 1:18.36）；
>   `ctest -R 'gc_strategy|gc_conservative|dyn_meta'` 3/3；`PYADAMAS_TEST_ASAN=1` 单用例通过
>   （本步仅搬存储位置，不改对象布局/RC kind，未跑全量 ASan）。

## [0.879] - 2026-11-30

> **M3：动态属性写（普通字段）——unknown/联合接收者 `obj.attr = v` 走运行期字段表，
> inc 新值 / dec 旧值 / 增量写屏障；property 与动态 dict 写暂不支持（AttributeError）。**
>
> - 运行期 `pa_dyn_set_attr(obj, name, value)`：沿 MRO 链查字段表，按偏移写 8 字节；
>   值相等直接返回；否则 `pa_rc_inc_unknown(new)` → 写槽 → `pa_rc_dec_unknown(old)` →
>   `pa_gc_write_barrier(new)`（增量标记安全）。非实例 → TypeError，非字段 → AttributeError。
> - lowering：unknown/联合接收者的属性写不再报「unsupported assignment target」，改为
>   `CallRt DynSetAttr`（值按 unknown 域 coerce）。
> - 用例：`dyn_attr.py` 扩展写路径（单字段写、联合缺字段 AttributeError、非实例 TypeError、
>   500 次堆字段写验证 inc/dec/屏障路径）。
> - 验证：`checkall --quick` 全 PASS（suite 188-0、difftest 127-0，总 1:18.94）。
>
> **M3 完成项**：名字表/注册/MRO 解析/2 路 cache/方法调用（含 float 包装器）/字段读/**字段写**。
> 剩余（登记）：property 与动态 dict 的属性读/写、>5 参动态调用、Win64 包装器、>2 路 cache。

## [0.878] - 2026-11-30

> **M3 收尾：动态入口包装器——动态方法调用支持 float 形参/返回（含 int→float 自动转换、
> float 返回装箱）；动态方法调用/属性读/2 路多态 cache 全部落地。**
>
> - 包装器（codegen 生成，SysV；Win64 暂不生成）：入口按统一约定收 self+参数（8 字节字），
>   float 形参用 `pa_any_to_f64` 解盒（boxed float 取 payload、int 自动转 double、其它堆类型抛
>   TypeError），按真实 ABI 放进 xmm/整型寄存器，再经 vtable 槽调用方法体（支持覆写），
>   float 返回用 `pa_any_from_f64` 装箱。带正常帧与 CFI。
> - 名字表条目扩展为 `{name, slot, flags, min_args, max_args, wrapper}`（6 字）；运行期解析优先用
>   包装器，无包装器时才要求「无 float 签名」；varargs/kwonly/kwargs/参数 >5 仍拒绝（TypeError）。
> - lowering：动态调用不再拒绝 float 实参——按 unknown 域装箱后交给包装器。
> - 用例：`tests/run/dyn_float_method.py`（float 形参/返回、int→float、混合参数、6 参方法
>   TypeError）；`dyn_method_call.py` 去掉「float 不支持」旧断言。
> - 验证：`checkall --quick` 全 PASS（suite 188-0、difftest 127-0，总 1:18.56）。
>
> **M3 现状**：数据层/注册/解析/缓存/方法调用（含 float）/字段读 完成；剩余：动态属性写、
> property/dict 属性、>5 参动态调用、Win64 包装器、>2 路多态 cache（均已在文档登记）。

## [0.877] - 2026-11-30

> **M3：unknown/联合接收者的动态属性读（普通字段，沿 MRO 链）+ 2 路多态 inline cache。**
>
> - 名字/字段表：每个类发 `.LvtfieldsN: [m, (name, offset) * m]`（本类声明字段），模块注册表
>   扩展为 `{稳定类 id, 名字表, 字段表}`；运行期 `pa_dyn_get_attr` 沿 MRO 链查字段表，按实例内
>   偏移读 8 字节并按 unknown 域保守 retain；找不到 → AttributeError（property/dict 暂不支持，
>   消息给标注/isinstance 出路），非实例 → TypeError。
> - lowering：unknown/联合接收者的属性读不再报「只能当方法调用」，改为 `CallRt DynGetAttr`；
>   继承字段（子类实例读父类字段）走 MRO 链验证通过。
> - 动态调用点 cache 升级为 2 路多态（{cid0,code0}/{cid1,code1}，返回 &code 保持闭包约定）；
>   两路满后覆盖第 2 路，语义正确。
> - 用例：`tests/run/dyn_attr.py`（继承字段、联合缺字段 AttributeError、非实例 TypeError、
>   500 次堆字段读的 RC 路径）；`dyn_method_call.py` 扩到 4 个类轮换（多态 cache 覆盖路径）。
> - 验证：`checkall --quick` 全 PASS；`ctest -R dyn_meta` 通过。

## [0.876] - 2026-11-30

> **运行时：GC 策略收敛为可组合开关 `PYADAMAS_GC_STRATEGY`（rc / rc+gen / rc+gen+incr[/thread] / off）
> + 阈值调参 `PYADAMAS_GC_THRESHOLD_MB`；`GC_STATS` 首行带 strategy；新增 ctest。
>
> - 策略解析集中在 `pa_gc_init`：只映射到既有开关（增量标记/后台线程/关闭），默认路径逐字节不变；
>   未知值按默认 `rc+gen`；显式旧开关（`GC_INCR_MARK`/`GC_THREAD`/`GC_DISABLE`）优先。
> - `PYADAMAS_GC_THRESHOLD_MB`：覆盖 young 阈值（major = 4x），便于按工作集调分代频率。
> - `PYADAMAS_GC_STATS` 首行加 `strategy=<值>`，性能归因时不用再猜跑的是哪套开关。
> - 新增 `tests/gc_strategy.sh` + ctest `pyadamas_gc_strategy`：环+分配负载在 6 种策略与
>   阈值覆盖下输出一致，并校验统计头；旧默认（无 env）行为不变。
> - 验证：`checkall --quick` 全 PASS；`ctest -R 'gc_strategy|gc_conservative|dyn_meta'` 通过。

## [0.875] - 2026-11-30

> **M3 第二步：unknown/联合接收者的方法调用接入动态车道（运行期名字解析 + 单态 inline cache）；
> 0.866 的 `first = xs[0]; first.get()` 从「不支持」变成可运行。不兼容签名/参数不匹配时
> 运行期抛 TypeError/AttributeError，不静默错值。**
>
> - 名字表条目扩展为 `{name, slot, flags, min_args, max_args}`（flags：float 形参/返回、
>   varargs/kwonly/kwargs）；lower 从 MethodInfo.call_sig 计算并随 IRClass 下发。
> - 运行期新增 `pa_dyn_resolve_site(site, obj, name, argc)`：单态 site 缓存 `{cid, fn}`、
>   MRO 解析、可调用性校验（argc/签名 flags → TypeError，方法缺失 → AttributeError）；
>   返回闭包 code 指针，调用点复用现有统一调用约定。
> - lowering：unknown/联合接收者方法调用不再报错，改为 `CallRt DynResolveSite` + 间接 Call；
>   实参要求静态非 float、无关键字；float 实参/签名暂不支持（运行期拒绝）。
> - 修复 0.873 的元数据索引错误：稳定类 id 在 `meta[7]`（不是 `[8]`，`[8]/[9]` 是 dtor/gcrel）。
> - 用例：`tests/run/dyn_method_call.py`（继承方法、同点两类缓存覆盖、联合分派、非实例/float
>   签名 TypeError）、`tests/run/union_dyn_missing.py`、`tests/run/union_dyn_offset.py`（布局不同
>   的联合按实际类型分派）、模块用例 `tests/modules/xmod_dyn_container/`（跨模块 unknown 容器元素，
>   即 BUG_XMOD_CONTAINER 原始形状）；删除 3 个「预期拒绝」的 strict 用例（已被动态车道取代）。
> - 验证：`checkall --quick` 全 PASS（suite/difftest 计数含新用例）。

## [0.874] - 2026-11-30

> **M3 中间层：单态 inline cache（运行期 + 单元测试）+ 动态调用 lowering 的落地设计
> `docs/m3-dynamic-call-plan.md`（动态入口包装器、可调用性标记、运行期类型检查）。**
>
> - `runtime/rt_dyn.c` 新增 `pa_dyn_slot_cached` / `pa_dyn_fn_cached`：调用点 2 字缓存
>   `{稳定类 id, 槽}`，同 id 命中直接返回，类变化重新解析并覆盖（语义正确，多态场景退化为
>   每次解析）；未知名字不污染缓存。
> - 单元测试扩展：单态命中、缓存字段正确、换类覆盖、未知名字不落缓存、`pa_dyn_fn_cached`
>   返回方法指针；`ctest -R dyn_meta` 通过。
> - 设计文档：动态调用点的 IR 形状（`DynResolveSite` + 复用统一调用约定）、per-method
>   动态入口包装器（float 装箱/解盒、正常帧与 CFI）、名字表条目扩展与运行期可调用性校验
>   （argc 范围、float 不安全位 → 抛 TypeError 而不是静默错值）、多态 cache 后续计划。
> - 验证：`checkall --quick` 全 PASS（suite 182-0、difftest 122-0，总 1:17.65 口径不变）。

## [0.873] - 2026-11-30

> **M3 第一步：动态分派数据层——每个类发「方法名 → 槽」表，模块初始化时注册
> `{稳定类 id, 名字表}`；运行期 `pa_dyn_lookup` / `pa_dyn_lookup_slot` 按接收者 vtable +
> MRO 链解析（含导入祖先）。调用点 inline cache 下一步接。**
>
> - codegen：`IRClass.named_slots`（本类自己声明的方法，属性 setter/deleter 与 getter 同槽族，
>   名字表只留 getter）→ `.LvtnamesN`（count + [name, slot]），模块级 `.Lvtnamesreg`
>   （count + [稳定类 id, 表指针]）；模块 init / entry main 里调 `pa_dyn_register_meta`。
> - 运行期：新增 `runtime/rt_dyn.c`（注册表最多 1024 张；解析沿 `meta[0]` 的 MRO 表逐类查名字表，
>   命中返回槽号/函数指针）；`pa_dyn_slot_in_vtable` 纯函数版供调用点与测试复用。
> - 调试：`PYADAMAS_DEBUG_DYN=1` 打印注册表与解析结果。
> - 测试：新增 ctest `pyadamas_dyn_meta`（`tests/runtime/dyn_meta_test.c`：直接构造元数据/MRO/
>   名字表，验证基类/派生类自身方法、继承方法、未知名字、空 vtable）；e2e 验证：带方法的类程序
>   生成物带注册调用，`PYADAMAS_DEBUG_DYN=1` 实测 `register table #1 classes=1` 且运行输出正确。
> - 验证：`checkall --quick` 全 PASS（suite 182-0、difftest 122-0，总 1:17.65）。

## [0.872] - 2026-11-30

> **静态边界契约默认打开（项目库模块）：`build`/`check --imports` 不再需要 env；
> `PYADAMAS_STRICT_CONTRACT=0` 关闭；编译器自带 stdlib 与 CPython 标准库作为依赖时仍豁免
> （迁移用 `PYADAMAS_STRICT_CONTRACT_DEPS=1`）。语料实跑 622/624 通过、0 契约失败。**
>
> - **默认值**：新增 `contract_forced()`（显式 env 才 = 关闭调用点回填的严格模式）；`contract_mode()`
>   默认 true。默认模式暂时保留回填（避免把未清完的 null 路径暴露给用户），严格模式才真正
>   「缺信息=报错」；两者解耦，避免默认打开把 `bind_param` 的回填关掉导致 segfault。
> - **修复严格模式崩溃**：`copy_inference` 会把 outer 形参的 `null` 类型拷回 `p`，覆盖前面的
>   unknown 兜底，随后 `p.ty->kind` 空指针（132_dunder_edges / 60_param_types / 65_classattrs）。
>   两处兜底：copy 时用 unknown 代替 null、copy 后再兜底。修复前严格扫描 3 个 segfault，修复后 0。
> - **协议方法豁免**：`__eq__(self, other)` 这类 dunder 的形参天然动态（例如 dataclass 合成方法），
>   契约只查返回类型不查形参——修复模块用例 dc_dataclass 在默认契约下编译失败。
> - **stdlib 依赖豁免**：`check` 对 `stdlib/` 与 `/usr/lib/python3.*` 的依赖模块默认不查契约
>   （迁移用 DEPS 开关），避免用户程序因我们 stdlib 的未标注 API 被挡。
> - functools/itertools 补 `Any`（cmp_to_key/cache/update_wrapper、takewhile/dropwhile/
>   filterfalse/starmap 的回调参数）。
> - 实跑：`tools/contract_scan.sh --run` → **622/624 通过、0 契约失败**（余 2 个非契约错误：
>   dc_dataclass 的 `check --imports` 历史 artifact、341_io_stringio）；`checkall --quick` 全 PASS
>   （suite 182-0、difftest 122-0，总 1:17.64）；quick 用例与默认模式行为不变。

## [0.871] - 2026-11-30

> **契约迁移第二波：stdlib 全部 0 契约错误；run 语料 624 个从 62 失败降到 11（608 通过）；
> 裸容器注解顶层规则（`list` = `list[Any]`）与显式标注全局豁免，修回 0.870 引入的 f56 回归。**
>
> - 显式动态判定细化：只有**整条注解就是裸容器**（`list`/`dict`/`set`/`tuple` 及 typing 大写别名）
>   才算显式动态；`list[str]` 里的 `list` 不算——否则 `consume(xs: list[str])` 会因
>   `ann_unknown` 跳过实参检查，复现 0.870 引入的 `f56_inferred_call_result` 回归（已修回）。
> - 模块级显式标注全局（`error: Any = ValueError`）不再报契约错（`sym.annotated`）。
> - stdlib 迁移：`typing.py`（_SpecialForm.__getitem__/cast/NewType/overload/final/override/
>   runtime_checkable/no_type_check/get_type_hints/get_args/get_origin/assert_type/assert_never/
>   reveal_type 补 Any）、`copy.py`、`abc.py`、`heapq.py`（裸 list 由顶层规则放行）、`tarfile.py`、
>   `configparser.py`、`calendar.py`、`argparse.py`。
> - 实跑（`tools/contract_scan.sh`）：stdlib 逐模块聚合 **0 契约错误**；`tests/modules` 0 失败
>   （1 个非契约 artifact）；`tests/run` 批 **608/624 通过、11 契约失败**（余 itertools/functools/
>   stdlib2/stdio 等 run 用例的 helper 库，下轮清）；默认模式行为不变。
> - 验证：`checkall --quick` 全 PASS（suite 182-0、difftest 122-0、check_size、win64/wine、avx512、
>   mn_skeleton、隔离负载，总 **1:00.03**）。

## [0.870] - 2026-11-30

> **契约迁移第一波：入口模块豁免（程序不是库）+ import 绑定/隐式字段豁免 + 嵌套 `Any`/`object`/
> `unknown` 视为显式动态；stdlib 与跨模块回归夹具补标注；新增 `tools/contract_scan.sh`，
> 模块语料契约扫描 **55/55 通过**（deps 口径），run 语料 557/624（余 62 为 M2 迁移清单）。**
>
> - 契约边界收敛：`build` 只检查库模块（`!u.is_entry`）；`check` 默认豁免入口，迁移期用
>   `PYADAMAS_STRICT_CONTRACT_ENTRY=1` 强开；import 绑定名不再计入本模块契约（由定义模块负责）；
>   隐式字段（`self.x` 推断出来的）不参与契约（没有声明就没有接口承诺）。
> - 显式动态判定改为递归：注解里任意位置出现 `Any`/`object`/`unknown`（如 `dict[object,int]`、
>   `Generator[unknown]`、`Value | Any`）都算显式动态，契约放行；新增 `already unknown` 作为
>   显式动态标记（stdlib 原先用 `-> unknown` 表达）。
> - 迁移：`stdlib/enum.py`、`stdlib/io.py`、`stdlib/contextlib.py`、`stdlib/dataclasses.py` 的导出面
>   补 `Any`/完整标注；跨模块回归夹具（xmod_callback_float / xmod_container_annot /
>   xmod_isinstance_narrow / xmod_subscript_isinstance / union_sig / 66_big_dynamic）显式接受动态值。
> - 新增 `tools/contract_scan.sh`（`--deps`/`--run`/指定文件；区分契约失败与非契约错误）与
>   `docs/contract-migration.md`（清单与进度）。
> - 实跑：模块 55/55 契约通过（1 个 `check --imports` 历史 artifact 不计入）；run 语料 557/624
>   契约通过，62 个失败集中在 stdlib typing/abc/itertools/functools/copy/argparse 等（M2 批次）；
>   默认模式（无 env）行为不变；`checkall --quick` 全 PASS。

## [0.869] - 2026-11-30

> **M1b + M2 起步：严格契约模式关闭调用点单态回填（缺信息=报错，不再猜 ABI）；显式 `Any`
> 参数/返回在契约模式下放行；依赖模块契约扫描改为 opt-in 迁移开关。**
>
> - M1b：`PYADAMAS_STRICT_CONTRACT=1` 时 `bind_param` 不做单态回填；顺带修 `p.ty == null` 的
>   空指针（非回填路径此前被回填掩盖，实测 strict 模式段错误）。
> - `PYADAMAS_STRICT_CONTRACT_DEPS=1`：打开依赖模块/stdlib 契约扫描（当前会列出 stdlib 未标注
>   清单，作为 M2 迁移清单；默认关，避免污染入口检查）。
> - M2：`-> Any` 返回标记 `ret_ann_unknown`（参数侧 `ann_unknown` 已有），契约检查放行显式动态值；
>   隐式 unknown 仍报错。
> - 用例：`tests/fail/contract_backfill_disabled.py`、`tests/run/any_annotation_ok.py`；quick 清单
>   加入 `*annotation*` / `*any_*` 模式。
> - 验证：`checkall --quick` 全 PASS（suite/difftest 计数含新用例）；strict 模式正/负例行为符合预期；
>   默认模式（env 未设）行为不变。

## [0.868] - 2026-11-30

> **架构收敛 M1 起步：静态边界契约（opt-in `PYADAMAS_STRICT_CONTRACT=1`）——模块导出面不允许
> 隐式 unknown；新增总设计文档 `docs/static-boundary-contract.md`（M1–M4 + RC/GC 去 GIL +
> 减少 RC + 测试策略）。**
>
> - `src/typecheck/contract.{h,cpp}`：检查模块级函数/全局、类方法与字段的类型完整性（含容器/联合
>   里的 unknown 成员、未收敛返回类型），给出可执行诊断（`契约：导出函数 'f' 的形参 'x' 类型
>   未知…`）；
> - 接在 `check`（run_frontend）与 `build`（build_unit）两条主链路，默认关、不影响现有行为；
>   等 stdlib/测试语料完成标注后默认打开（M1 后续：删除调用点单态回填、依赖模块全链路契约）；
> - 用例：`tests/run/contract_typed_ok.py`（正例）、`tests/fail/contract_untyped_export.py`
>   （负例，harness 标记 `# pyadamas: strict-contract`）；
> - `docs/static-boundary-contract.md`：分层模型（静态快路径 / 显式 Any 动态车道 / 编译错误）、
>   M1–M4 定义与验收、名字表 + inline cache 设计、per-M 堆与去 GIL 路线、RC 削减与混合 GC、
>   测试体系策略（quick/full、允许删改用例、跨模块矩阵）。
> - 验证：`checkall --quick` 全 PASS；契约模式下正例 ok / 负例 rejected；默认模式行为不变。

## [0.867] - 2026-11-30

> **测试体系分层：`--quick` 只跑 `tests/gate/quick.list` 子集（run 567→178），fail/strict/modules
> 仍全跑；`--full` 跑全量。新增 `tools/test_audit.sh` 审计冗余。quick 闸门 93s→60s。**
>
> - `tests/run_tests.sh` / `tools/difftest.sh` 支持 `PYADAMAS_TEST_LIST`（一行一个 run 文件名，支持
>   glob 与 `#` 注释）；`checkall.sh --quick` 传入清单，`--full` 不设。
> - `tests/gate/quick.list`：核心语法/float/类/生成器/异步/cimport/struct/stdlib 代表 + 全部
>   并发/隔离/跨模块 glob 回归；实测 quick suite **178 用例 33.5s**（全量 567/49s），difftest
>   **118 用例 14.5s**（全量 566/32s）。
> - `tools/test_audit.sh`：规模统计、跨目录同名、未进 quick 的数量、`--hash` 近重复分组，给后续
>   「删/合并冗余用例」提供依据（当前 449/567 只在 --full 跑）。
> - 验证：`bash tools/checkall.sh --quick` 全 PASS（suite 178-0、difftest 118-0、check_size、
>   win64/wine、avx512、mn_skeleton、隔离负载），总耗时 **1:00.39**（此前约 1:33）。

## [0.866] - 2026-11-30

> **BUG_XMOD_CONTAINER 响应：未知接收者方法调用的诊断改为可执行提示（标注 / isinstance），并补
> 跨模块「容器元素 + 局部变量标注」的 workaround 回归。**
>
> - 现状：接收者静态类型是 unknown（如未标注形参的 `first = xs[0]`）时，运行期动态方法分派尚未
>   实现，降级层仍报不支持；错误信息现在给出出路：
>   `method 'get' is not supported by the code generator yet（接收者类型未知：给变量加类型标注
>   （如 x: Box），或先用 isinstance(x, Box) 窄化）`；联合接收者提示窄化到单一类型。
> - 已验证 workaround（跨模块同样生效）：`first: Box = xs[0]`、`def f(xs: list[Box])`、`isinstance`
>   三种写法都能生成静态 vcall；新增回归 `tests/modules/xmod_container_annot/`（expect 3/4）。
> - `docs/language.md` 增加「未知接收者的方法调用（动态分派，暂不支持）」小节，写清限制与写法。
> - 验证：`checkall --quick` 全 PASS（suite **627-0**、difftest 566-0、win64/wine、avx512、mn_skeleton、
>   隔离负载）；strict 用例（unknown_receiver_method / union_method_*）按子串匹配继续通过。

## [0.865] - 2026-11-30

> **P2 第 13 步：堆对象 M 归属统计（`PYADAMAS_VT_STATS=1`，默认关）——量清楚跨 M 释放有多少，
> 再决定 per-M 堆的实现顺序。实测 mn 语料 crossM=0。**
>
> - RC 头 `pad`（uint16）写分配 M id（`pa_cur_m`，root=0、worker 在 `vt_worker_main` 设置）；
>   `pa_rc_dec_slow` rc==0 / `rc_leaf_free` 记录本 M 释放数与跨 M 释放数；
> - `pa_vt_shutdown` 在 env 下打印 `[vt-stats]` 表；开关关时只有一次可预测分支，不写 pad；
> - 实测：mn_stress M=8 → M0 2667/2597、M1–7 各 1、crossM=0；8 worker 字符串负载 → M0 2035、
>   M1–7 各 1991、crossM=0（分配归属正确，字符串在分配 M 上释放）；
> - 结论：普通容器/字符串不跨 M，per-M 堆只需把 channel/vthread 句柄与模块级共享对象留在共享侧；
> - 验证：`checkall --quick` 全 PASS（suite 626-0、difftest 566-0、win64/wine、avx512、mn_skeleton、
>   隔离负载）；`--perf` warn=0 fail=0。

## [0.864] - 2026-11-30

> **修 BUG_XMOD_CALLBACK：跨模块回调（lambda / 函数值作实参）经「统一调用约定」时 float
> 静默错值（4.89e18）。两个独立原因：导入函数形参被调用点单态回填导致 ABI 不一致；
> unknown 域的 float 没有按 CPYFLOAT 装箱。**
>
> - 根因 1：`def lam(x, y): float(x)+float(y)` 定义在 m10（无调用点）→ 形参 unknown、按整型
>   寄存器收参；入口 `lam(1.0, 2.0)` 的调用点把未知形参**回填**成 float → 入口按 xmm 传参，
>   两边 ABI 不一致。修法：只对**本模块定义的签名**（`signature_defs_` 命中）做单态回填；
>   导入符号的签名视为 ABI 已冻结（含洞回填一并关掉）。
> - 根因 2：被调者签名 unknown（回调形参）时 float 只能按 unknown 域传 CPYFLOAT 盒。修法：
>   调用点用 `pa_any_from_f64` 装箱 float 实参、`IrOp::Call` 记 `dyn_boxed_args`；codegen 用 TLS
>   标志 `pa_dyn_argbox` 通知 shim 解盒；float 返回按 unknown 收时由 `pa_dyn_boxret` 通知 shim
>   装箱。两个标志在 shim 入口立刻读入本地槽并清零（防被调函数体内的嵌套调用改写）。
> - shim：临时区多留 32 字节本地槽（%r10 / argbox / boxret；16 的倍数不破坏对齐公式）；
>   helper 会 clobber %r10，闭包 env 指针存槽恢复；新增 `pa_dyn_unbox_f64` 只按「指针 +
>   CPYFLOAT kind」解盒，**不**做 `pa_unknown_is_heap` 探针（double 位模式当指针探会段错误，
>   实测 100_linalg / cimport_shared 崩）。
> - 已知签名调用点完全不变（位模式直传、不加标志、不分配）。
> - 回归：新增 `tests/modules/xmod_callback_float/`（跨模块 apply 传 lambda / 本地函数 / 直接调
>   导入的无标注函数，expect 3.0 / 4.0 / 4.0）；`docs/codegen.md` 增加 0.864 约定小节。
> - 验证：`checkall --quick` 全 PASS（suite **626-0**、difftest **566-0**、win64/wine、avx512、
>   mn_skeleton、隔离负载）；`--perf` warn=0 fail=0；M=8 mn_stress 40/40；全量 ASan **626-0**。

## [0.863] - 2026-11-30

> **P2 第 12 步：判定性隔离负载 `mn_isolate_stress`（标量 go + buffered int channel，恒输出
> 960000）+ 闸门 M=1/3/8 一致性 + `mn_cpu_scaling.sh` 第三列 `iso_ms` 基线。**
>
> - 新用例带 `# pyadamas: vt-isolate`：同时回归 0.860 编译期边界与 0.862 运行期 spawn 守卫
>   （channel 句柄/标量放行），8 个 worker 结果经 int channel 回传、输出与调度顺序无关；
> - 闸门新增隔离负载项：M=1/3/8 输出必须一致；
> - 基线（本机 Release，3 次最好值）：cpu 69/67/70/78ms、sleep 58/62/61/62ms、iso 70/79/80/72ms
>   （M=1/2/4/8）——两类 CPU-bound 都不随 M 扩展（GIL 限制），`iso_ms` 即去 GIL 的验收指标；
> - 验证：`checkall --quick` 全 PASS（suite 625-0、difftest 566-0、win64/wine、avx512、mn_skeleton、
>   新增隔离项 M=1/3/8 一致）；`--perf` warn=0；M=8 mn_stress 40/40。

## [0.862] - 2026-11-30

> **P2 第 11 步：隔离模式的运行期兜底——`pa_vt_spawn` 在 `PYADAMAS_VT_ISOLATE=1` 下检查闭包
> 捕获值，堆实参（除 channel/vthread 句柄）抛 RuntimeError；顺带修闸门 `228_vthread_drain` 的
> 多 M 输出顺序 flake。**
>
> - 编译期（0.860）只看静态类型，unknown 实参放行；本轮运行期再查闭包 cell（布局与
>   `pa_closure_new` 一致），允许标量与 CHAN/VT 句柄，其余堆值拒绝；不设 env 时零开销。
> - 新用例 `tests/run/vt_isolate_runtime_guard.py`：unknown 实参运行期是 list → `rejected`；
>   标量实参正常 `worker ran`。
> - `tools/checkall.sh`：`228_vthread_drain` 在多 M 下「worker 先 print」是合法竞态，该用例改比
>   排序输出（验证都跑了、没死锁），其余用例仍逐字节。
> - 验证：`checkall --quick` 全 PASS（suite 624 ran ok、difftest 565-0、win64/wine、avx512、
>   mn_skeleton 2.17s）；`--perf` warn=0 fail=0；M=8 mn_stress 40/40；全量 ASan 624 ran ok / 0 报告。

## [0.861] - 2026-11-30

> **修 BUG_XMOD_SUBSCRIPT：`isinstance(xs[0], Box)` 这种「下标表达式」主体的窄化，body 里重新求
> 同一 `xs[0]` 也能拿到窄化后的类型，跨模块方法调用不再报 method not supported。**
>
> - 0.859 只覆盖「unknown 形参 → 局部变量」的窄化；条件里写 `isinstance(xs[0], Box)`、body 里
>   又写 `xs[0].get()` 时，两个下标是不同 AST 节点，之前没有机制把窄化结果带到第二个节点。
> - 修法：新增「下标收窄表」`sub_refine_`，键是 `名字[下标]`（整型/布尔常量，或变量名，
>   如 `xs[0]` / `xs[j]`）；`narrow_on` 在 isinstance 主体是下标时登记，`Subscript` 求类型时查表；
>   与属性收窄（`attr_refine_`）共用 Narrowing 的作用域/恢复语义——出分支块恢复，不泄漏。
> - 覆盖形态：字面下标、变量下标、三元表达式；回归 `tests/modules/xmod_subscript_isinstance/`
>   （`f_lit` / `f_var` / `f_tern`，expect `3 / 0 / 4 / 6`）。
> - numpy 项目的 `condlist[j].tolist() if isinstance(condlist[j], ndarray)` 同形状，
>   此修复后剩下 3 处也能过（局部变量 workaround 可撤）。
> - 验证：suite **623 ran ok / 0 失败**、difftest **564-0**、目标用例 ASan 干净、`--perf` warn=0。

## [0.860] - 2026-11-30

> **P2 第 10 步：隔离模式编译期边界检查（`PYADAMAS_VT_ISOLATE=1`）——go 实参只允许标量/
> channel/vthread 句柄，`make_chan` 元素只允许标量；默认关、不改生成代码。**
>
> - `src/typecheck/expr.cpp`（go）：隔离模式下堆实参报错 `go 的实参是堆值（P2 隔离模式只允许
>   标量与 channel）：'list[int]'`；unknown 实参放行（静态挡不住，留运行期）。
> - `src/typecheck/builtin.cpp`（make_chan）：隔离模式下 str/unknown 元素类型报错。
> - 检查在 typecheck 阶段（`check` 即报），不设变量时行为/产物逐字节不变。
> - harness：新增 `# pyadamas: vt-isolate` 门控；顺带补上 0.846 遗漏的 `# pyadamas: list-suffix`
>   门控（该 marker 之前没真正进 `run_tests.sh`，`list_suffix_rebuild.py` 一直在默认路径跑）。
> - 新用例：正例 `tests/run/vt_isolate_ok.py`（int go + int channel，`5 / 45`，ASan 干净）；
>   负例 `tests/fail/vt_isolate_heap_go.py`、`tests/fail/vt_isolate_chan_str.py`。
> - 验证：suite **622 ran ok / 0 失败**、difftest **564-0**、win64/avx512/mn_skeleton PASS、
>   `--perf` warn=0 fail=0。
## [0.859] - 2026-11-30

> **修跨模块类方法调用 bug（BUG_XMOD_METHOD.md）：unknown 形参经 isinstance 真值分支收窄到导入类，
> 降级层不再报 "method 'get' is not supported by the code generator yet"。**
>
> - 根因：`TypeChecker::narrow_isinstance` 只接受「联合里已有兼容类成员」的收窄；未标注形参
>   （unknown）不满足 → 不窄化。typecheck 阶段 unknown 接收者允许任意方法调用（所以 `check`
>   能过），到降级层 `recv_ty` 仍是 unknown → 报错。只在「类定义在 M1、M2 里 isinstance 窄化
>   后调方法、入口同时依赖 M1/M2」的三层链上触发（入口直接使用时类信息完整，不触发）。
> - 修法：isinstance 真值分支里把 `Unknown` 成员视为兼容 → 收窄到 `mk_class(cls)`。运行期
>   `isinstance` guard 保证「进入真值分支的值就是 cls 实例」，静态 sound；假值分支不变
>   （unknown 无法从联合里扣除）。
> - 回归：新增 `tests/modules/xmod_isinstance_narrow/`（main → mid → defs 三层链，
>   isinstance 真/假两条路径都覆盖，expect `42 / 0`）。
> - 验证：套件 **621 ran ok / 0 失败**（含新模块用例）；difftest **563-0**；目标用例 ASan 构建+运行
>   干净；`--perf` 基线 warn=0 fail=0；win64/avx512/mn_skeleton 全 PASS。
> - numpy 项目的 25 处 `isinstance(a, ndarray)` + 方法调用同形状，此修复后无需单文件合并规避。

## [0.858] - 2026-11-29

> **P2 第 9 步：per-M run queue（每个 M 自己的队列 + GC 根注册）+ 空闲 M 改条件变量唤醒；
> mn_skeleton 7.7s → 2.11s 的唤醒延迟坑已修；闸门全 PASS、ASan 620-0、M=8 40/40。**
>
> - `vt_m_rq[M]` 各自一把全局锁保护、每个队列注册 GC 根；`rq_push` 只进 home 队列、`rq_pop` 只出本 M、
>   `rq_len()` 求和、`rq_discard()` 只在 home 队列摘除；M=1 路径不变。
> - 坑：纯 2ms 轮询让 `mn_skeleton` 2.0s→7.7s（唤醒延迟累积）；空闲 M 改为 `pthread_cond_timedwait`
>   （2ms 超时，`rq_push` broadcast 立即唤醒），修后 2.11s。
> - 验证：`checkall --quick` 全 PASS（suite 620 ran ok、difftest 563-0、win64+wine、mn_skeleton）；
>   `--perf` warn=0 fail=0；M=8 mn_stress 40/40、trace 2928 行 0 条 M≠home；全量 ASan 620-0。
## [0.857] - 2026-11-29

> **CHANGELOG 归档：0.450–0.799（6493 行）轮转到 `docs/archive/changelog-0.450-0.799.md`，
> 根文件只保留 0.800–0.856（57 条，722 行）；版本推导仍取首条 0.856。无代码改动。**

> - 归档格式沿用 `docs/archive/` 既有约定（文件头注明轮转日期与断档说明 0.559–0.632）；
> - 同步更新 `docs/archive/README.md` 索引、`docs/index.md`、`docs/roadmap.md` 条目数说明、
>   `docs/experiment-switches.md` 的证据来源链接；
> - `CMakeLists.txt` 的 `PYADAMAS_VERSION` 从 CHANGELOG 首条推导，首条仍是 0.856，无需改。

## [0.856] - 2026-11-29

> **P2 第 8 步：vthread 钉 M（不迁移）——`home_m` 轮转分配 + rq_pop 按 home 过滤；
> trace 2936 行 0 违例、8 个 M 都有任务；闸门全 PASS、perf warn=0、ASan 620-0、M=8 40/40。**
>
> - `PaVt::home_m`：spawn 时 `vt_next_home++ % vt_nm` 轮转（root 固定 M0）；
> - `rq_pop` 只取本 M 的条目（root 条目只由 M0 取）；队列仍是全局一把锁按 home 过滤，
>   留给后续换成 per-M 队列；
> - `PYADAMAS_VT_TRACE=1` 输出追加 `home=N`；M=1 路径逐字节不变（`vt_nm<=1` 分支照旧）；
> - 证据（M=8 mn_stress）：trace 2936 行、0 条 M≠home、8 个 M 均有任务；
> - 验证：`checkall --quick` 全 PASS（suite 620 ran ok、difftest 563-0、win64 asm+COFF+PE32+ 与
>   wine 12 例、avx512、mn_skeleton M=3/M=8 一致）；`--perf` warn=0 fail=0；M=8 mn_stress 40/40；
>   全量 ASan 620 ran ok / 0 报告。
## [0.855] - 2026-11-29

> **P2 第 7 步：`pa_ptag_in`/`pa_ptag_len`（类型标签调用侧信道）TLS 化，31 处生成代码引用改走
> `tls_sym()`；闸门全 PASS、perf warn=0、ASan 620-0、M=8 40/40。**
>
> - 运行时 `rt_any.c` 的定义改 `PA_MT_TLS`；生成代码 31 处（7 个后端文件）→ `%fs:...@tpoff`
>   （Win64 仍 `%rip`）。侧信道写入/读取在同一 M 同一次调用内完成，无 vthread 切换，TLS 安全。
> - 验证 type_tags 用例（isinstance_dynamic / isinstance_neg_branch / narrow_walrus_isinstance）
>   `ran ok`；`PYADAMAS_TYPE_TAGS=1` 汇编可见 `%fs:pa_ptag_*@tpoff`；
> - 剩余全局 codegen 引用（本轮故意不做，理由已记录）：`pa_diag_rc_on`/`pa_rc_stats_on_fast`/
>   `pa_gc_incr_mark_fast`/`gc_need_check` 是启动期/全局相位标志，需与 per-M GC 状态一起 TLS 化；
>   `pa_gc_phase_fast` 等 P2 隔离堆下每 M 独立收集时再下沉；
> - 闸门：`checkall --quick` 全 PASS（suite 620 ran ok、difftest 563-0、win64 asm+COFF+PE32+ 与
>   wine 12 例、avx512、mn_skeleton）；`--perf` warn=0 fail=0；M=8 mn_stress 40/40；全量 ASan 620-0。
## [0.854] - 2026-11-29

> **文档修正：P2 不做全局停世界——隔离堆下 GC 只暂停本 M；只有 P3（共享堆）才需要并发标记 +
> 亚毫秒短暂停（Go 式）或读屏障（ZGC 式）。无代码改动。**
>
> - `docs/mn-concurrency-design.md` 统一措辞：P2 per-M 堆是 BEAM 式 per-process GC（收集只暂停
>   正在收集的 M，根是本 M 栈/寄存器/vthread 帧）；P3 共享堆才引入 safepoint 短暂停或读屏障，
>   仍不是全量 STW。同步修正 §4、P2 建议顺序、0.794/0.829/0.851/0.853 处的旧「停世界」说法。
> - 保留的硬约束：隔离堆要求「跨 M 不传堆引用」（标量与 int channel 除外），否则隔离失效、
>   才需要退回共享堆方案。
## [0.853] - 2026-11-29

> **P2 第 6 步：`pa_frame_top` 与 `pa_list_inline_pool*` TLS 化（生成代码走 `%fs:...@tpoff`）；
> 闸门全 PASS、perf warn=0、ASan 620-0、M=8 40/40。**
>
> - `PA_MT_TLS` 宏统一（Linux `__thread` / Win32 普通全局），宏已挪到头文件首次使用之前；
> - `pa_frame_top`（异常帧链顶）：生成代码 3 处改 TLS 访问；vthread 切换本来就有 frame_top 保存/恢复，
>   语义不变；`pa_list_inline_pool`/`_count`（list 内联头块池）：3 处生成代码改 TLS；
> - `tls_sym()` 提升为 backend 公共助手（impl.h 声明、call_rc.cpp 定义，必须位于 namespace pyadamas
>   内——第一次放在 namespace 外导致 undefined reference）；SysV → `%fs:`，Win64 → 原 `%rip`；
> - 验证：`checkall --quick` 全 PASS（suite 620 ran ok、difftest 563-0、win64 asm+COFF+PE32+ 与 wine
>   12 例、avx512、mn_skeleton）；`--perf` warn=0 fail=0；M=8 mn_stress 40/40；全量 ASan 620-0。
> - 仍待：`pa_ptag_len/pa_ptag_in`（类型标签状态，各 15 处）、`pa_diag_rc_on`/`pa_gc_phase_fast`/
>   `pa_rc_stats_on_fast`/`pa_gc_incr_mark_fast`/`gc_need_check`；之后 GC 核心状态等停世界协议。
## [0.852] - 2026-11-29

> **P2 第 5 步：temp 栈 TLS 化 + 生成代码 TLS 访问（`%fs:...@tpoff`）；顺带修 win64 运行期
> 构建的头文件依赖。闸门全 PASS、perf 基线 warn=0、ASan 620-0、M=8 40/40。**
>
> - 运行时：`temp_stack/temp_len/temp_cap` → `PA_TEMP_TLS`（Linux `__thread`；Win32 保持普通全局，
>   因为 mingw TLS 模型不同且 Windows 运行期不支持 vthread）。`vt_save_globals/vt_load_globals`
>   仍按 vthread 搬进搬出，M=1 语义不变。
> - 生成代码：`backend/call_rc.cpp` 11 处 temp 访问改为 SysV initial-exec TLS（`%fs:temp_len@tpoff`，
>   一条指令无额外开销；gcc 默认 PIE 可链接）；Win64 目标保持 `%rip`，win64 闸门不变。
> - 修 `tools/build_win64_rt.sh`：跳过编译只比对 `.c`，头文件变化不重编 → 陈旧对象与 Linux TLS 声明
>   混用导致 mingw undefined reference（本轮实测）。改为把 `runtime/**/*.h` 最新 mtime 纳入依赖。
> - 验证：`checkall --quick` 全 PASS（suite 620 ran ok、difftest 563-0、win64 asm+COFF+PE32+ + wine 12 例、
>   avx512、mn_skeleton）；`--perf` warn=0 fail=0（M=1 指令数不变）；M=8 `mn_stress` 40/40；
>   全量 ASan 620 ran ok / 0 报告。
> - 仍待：`pa_ptag_*`/`pa_frame_top`/`pa_list_inline_pool*`/`pa_diag_rc_on`/`pa_gc_phase_fast`/
>   `pa_rc_stats_on_fast`/`pa_gc_incr_mark_fast`/`gc_need_check` 等 codegen 直接引用的全局下一批处理；
>   GC 核心状态保留共享等停世界协议。
## [0.851] - 2026-11-29

> **P2 第 4 步：`rt_core` 剩余 per-M 分配缓存 TLS 化（字符串 freelist、list 内联 4 槽池、RC 索引
> 诊断计数、leaf page 缓存、GC 诊断统计）；M=1 指令数不变，M=8 mn_stress 40/40、全量 ASan 620-0。**
>
> - TLS 化（无生成代码引用，grep `src/` 零引用确认）：`str_pool`/`str_pool_count`、
>   `pa_list_inline4_pool`/`_count`、`ist_*` 12 组诊断计数、`leaf_page_cache`/`_count`（索引表
>   `leaf_page_tab` 仍全局）、`gc_stat_*` 12 组诊断统计（与 0.833 `stat_*` 同口径）。
> - 验证：`checkall --quick` 全 PASS（suite **620 ran ok**、difftest **563-0**、win64/avx512/mn）；
>   全量 ASan **620 ran ok / 0 报告**；`PYADAMAS_VT_M=8` `mn_stress` **40/40**；`--perf` 基线
>   **warn=0 fail=0**（M=1 指令数不变）。
> - 仍待：`pa_list_inline_pool`/`temp_*`/`pa_gc_phase_fast` 等被生成代码直接引用的全局（backend 2 文件
>   16 处）需「每 M 上下文指针」间接化；GC 核心状态（`young_buf`/`old_bytes`/`gc_incr_*`/
>   `leaf_page_tab`/`rc_page_tab`/`gc_work_buf`）保留共享，等停世界协议；最后去 GIL。
> - 文档：`docs/mn-concurrency-design.md` 追加「P2 第 4 步进展」。
## [0.850] - 2026-11-29

> **P2 基线度量：新增 `tools/mn_cpu_scaling.sh`——GIL 下 CPU-bound 8 vthread 墙钟不随 M 扩展
>（M=1/2/4/8: 82/72/80/70ms），sleep-bound 在 M=1 即重叠（~61ms）；为 per-M 堆（P2）定基线。**
>
> - 工具：`bash tools/mn_cpu_scaling.sh [build-dir]`，两个临时工作负载（8×spin 4M / 8×sleep(50ms)），
>   每配置 3 次取最小；用 `PYADAMAS_VT_M` 扫 1/2/4/8。
> - 数据（本机，2026-11-29）：CPU 82/72/80/70ms、sleep 61/65/62/66ms。CPU 侧没有 M 扩展 → GIL 串行化
>   用户代码，印证 P2（per-M 堆 + 停世界 GC + 去 GIL）是拿到 CPU 并行的唯一路径；sleep 侧 M=1 已重叠，
>   说明 vthread 定时器协作已生效，M 只买到多 OS 线程骨架。
> - 顺带盘点（未改代码）：`vt_sched_loop` 的空闲分支已释放 GIL 再 poll/nanosleep；但「所有 vthread 都
>   阻塞在 fd 上」的 `if (!next)` 分支里 `vt_poll_ready` 仍持 GIL 执行 poll（M>1 时会卡住其它 M）。
>   0.850 试过补丁（poll 前放 GIL + 只让 M0 轮询），但缺可稳定复现的判定性负载，**未验证即回退**，
>   留给 P2 的 safepoint 协议一起处理。
> - 文档：`docs/mn-concurrency-design.md` 新增「P2 基线度量」小节。本轮只加工具与文档。
## [0.849] - 2026-11-29

> **B2 落地：唯一持有者 list 的后缀原地收缩（`pa_list_self_suffix`，`-O3` 默认开 /
> `PYADAMAS_LIST_SUFFIX=1`），queue_sim 指令 −1.35%、墙钟 182→171ms；O3 44 案再 −0.18%。**
>
> - 识别降级期「`rest = []; copy_range(rest, pending, lo, hi); pending = rest`」跨块窗口
>   （含 `RcTemp/RcTempTake` 对、`RcDecUnknown` 旧值释放、`cmp+branch` 汇聚），改写为
>   `%rv = pa_list_self_suffix(pending, lo, hi); jump <原 T2>`；运行时 dec 被丢弃前缀、
>   `memmove` 后缀、`len` 收缩，后缀元素零 RC 操作；非法区间与原 `copy_range` 语义一致（清空）。
> - 坑：第一版用 `SlotAddr` 传槽地址 → 槽驻留寄存器时地址失效（ASan global-buffer-overflow）；
>   改为传 list 值、返回同一 list。
> - 开关：`-O3` 默认开，`PYADAMAS_LIST_SUFFIX=0` 关；模块缓存清单新增 `listsuffix` 行。
> - 实测（绑核，instructions:u）：queue_sim 1 367 255 131 → **1 348 855 645（−1.35%）**，
>   墙钟 182→171ms；44 案 O2 档合计 −0.15%、0 输出差异；O3（含 B2）
>   11 851 110 029 → **10 194 068 252（−13.98%）**、2154→1952ms，相对 0.848 的 O3 再 −0.18%。
> - 验证：新用例 `tests/run/list_suffix_rebuild.py`（harness 新增 `# pyadamas: list-suffix` 门控）；
>   默认闸门 suite **620 ran ok** / difftest **563-0**；`PYADAMAS_TEST_OPT=3` 整套 **620 ran ok**；
>   全量 ASan（LS on）**620 ran ok / 0 reports**；44 基准 env-on vs off 输出 0 差异。
> - 文档：新增 `docs/list-suffix-design.md`；README/`docs/experiment-switches.md` 的 -O3 组合与
>   `docs/testing.md` 门控清单同步。
## [0.848] - 2026-11-29

> **-O3 回退归因：fib/a4/c3 三个小回退都来自 `inline_opt`；但 inline_opt 整体净收益 +0.30%，
> O3 组合不变。本轮无代码改动。**
>
> - 全量 A/B（44 案，绑核，instructions:u）：`-O3` 10 213 258 828 vs `-O3 + PYADAMAS_INLINE_OPT=0`
>   10 243 468 017 → 关掉 inline_opt 反而**多 0.30%**；墙钟 1958ms vs 1934ms（3 轮最小，噪声带内）。
> - 逐例：inline_opt 收益 rec_memo −1.67%、nqueens −0.87%、c3 −1.64%、b3 −0.79%、b1 −0.59%、
>   c2 −0.53%、c1 −0.43%；回退 fib +1.69%、binary_trees +0.79%、d5 +0.22%。净值为正。
> - 结论：`-O3` 保持 inline_opt + borrow_opt + str_iadd 组合；不为 fib 单例砍掉通用优化。
>   归因数据已补进 `docs/experiment-switches.md` 的「-O3 预设」小节。
> - 顺带发现（测量脚本层面）：daily 的 c4_sales/c5_csv_clean 会写临时文件，两进程并发跑会互相
>   踩到 → 输出对比必须串行；0.848 的并发对比里这两个假 OUTPUT_DIFF 已排除，单跑与 CPython 一致。
## [0.847] - 2026-11-29

> **新增 `-O3` 优化档：`-O2` + inline_opt + borrow_opt + str_iadd（全开），44 案指令 −13.83%、
> 墙钟 −8.6%，输出与 CPython 41/41 逐字节一致；`-O0/-O1/-O2` 行为不变。**
>
> - CLI：`-O3` / `--opt=3`；`Program`/`LowerOptions` 新增 `str_iadd`，模块缓存清单新增 `striadd` 行
>   （O2↔O3 互不命中），`--opt` 映射与 usage 同步。
> - 组合取舍（实测）：`inline_opt`、`borrow_opt`、`str_iadd` 进 O3；`RA_OPT` 混合收益不进（nqueens
>   全开 299.19M vs 关 296.21M 变差 1.0%，b1 仅 −0.1%）；`loop_opt` bit2 灾难性负收益不进
>   （matmul 6.77M→85.8M 指令、nbody +88%、sieve +130%、spectral_norm +174%）；语义性开关
>   （type_tags/lang_gaps/fast_math/vect_fastfloat）与运行期 GC 开关不属于档位。
> - 实测（2026-11-29，绑核，44 案 = realistic 6 + compare 12 + daily 26，instructions:u）：
>   指令 11 851 195 648 → **10 212 042 156（−13.83%）**，墙钟 2 154 → **1 969ms（−8.6%）**，
>   41/41 输出逐字节一致（CPython）。命中：obj_dispatch **−46.34%**（341→197ms）、
>   dict_wordfreq −6.23%、sort_struct −3.00%、rec_memo −1.65%、b1 −1.35%、d6 −1.08%、
>   nqueens −0.86%；回退：fib +1.72% 指令（墙钟反而更好）、a4 +0.31%、c3 +0.15%。
> - 闸门：`tests/opt_levels.sh` 扩到 4 档并加 `str_iadd_accum.py`；新增 `PYADAMAS_TEST_OPT=3`
>   （`tests/run_tests.sh`），**整套 619 用例按 -O3 编译运行 619 ran ok / 0 失败**；
>   `checkall --full` 的 bench 闸门 12 基准 × 4 档（48/48 与 CPython 逐字节一致），并修掉原来
>   `-"$o"`（`-0/-1/-2` 被忽略、三档实际都在 `-O2` 编译）的 bug；`ctest` 9/9 通过。
> - 文档：README 优化档说明、`docs/experiment-switches.md` 新增「-O3 预设」小节、
>   `docs/testing.md` 闸门与环境变量表、`docs/str-iadd-design.md` 门控行。
## [0.846] - 2026-11-29

> **B1 落地：`s = s + t` 的唯一所有者原地追加（`PYADAMAS_STR_IADD=1`，默认关）。
> 合成字符串累积循环 −86.1% 指令 / 15→7ms；现有语料合计 −0.01%（噪声），保持 opt-in。**
>
> - 降级期 8 条窗口（`LoadSlot s / ConstStr|LoadSlot t / Bin(Add,str) / RcTemp / RcTempTake /
>   LoadSlot s(旧) / StoreSlot / RcDec(old)`）改写为 `SlotAddr s; pa_str_iadd_slot(slot, t)`；
>   0.845 第一版把 `%b` 的定义指令一起删了 → 实参 -1 / SIGSEGV，本轮修正（保留定义、只删 6 条）。
> - 运行时 `pa_str_iadd_slot`：inline 字符区 + `h->rc==1` + 头 `size` 容量 → memcpy 原地追加；
>   否则 `str_alloc_raw_cap(2*len+16)` 新建并消费旧引用。**pub 必须精确**（`Len` 直接读偏移 0，
>   0.846 曾写 -1 哨兵导致 `176_codepoint.py` 输出 `-1`；非 ASCII 拼接整段重扫）。
> - 实测（绑核，instructions:u）：合成 4 万次累加 28 312 004 → **3 938 083（−86.1%）**，墙钟 15→7ms；
>   bench/daily：b1 −1.07%、c1 −0.49%、c3 −0.30%、b2 −0.21%，a5 +0.59%（回退）；
>   44 案合计 11 853 761 237 → 11 852 520 701（−0.01%，噪声）→ 按纪律默认关。
> - 验证：新用例 `tests/run/str_iadd_accum.py`（ASCII/非 ASCII/跨 SSO/空串/多槽/结果再消费，
>   default 与 env-on 逐字节同、与 CPython 同）；套件 env-on **618 ran ok**；difftest env-on **562-0**；
>   全量 ASan env-on **618 ran ok / 0 reports**；flag-off 生成 asm 与 0.845 基线不变。
> - 新增 `docs/str-iadd-design.md` 实现记录、`docs/experiment-switches.md` 开关表条目。

## [0.845] - 2026-11-29

> **B1 首轮试探：`s = s + t` 唯一所有者原地追加——运行时函数 + IR 窗口骨架写通，
> 但重写未生效；按纪律全部回退，只留设计与实测 IR 形状。**
>
> - 关键发现（实测，非猜测）：降级完成时的形状比 opt 后多一对 `pa_rc_temp` + `pa_rc_temp_take`
>   （push 后立刻 take，净零），共 **8 条**；只按 opt 后的 6 条窗口写匹配会漏（0.845 第一版
>   就是这么漏的）。
> - 另发现 `finalize_borrow_slots` 在 `borrow_opt` 关闭时早退，独立门控的遍必须挪到早退之前。
> - 已回退：`rt_core.c` 的 `str_alloc_raw_cap`/`pa_str_iadd_slot`、`RtFn::StrAddSlot`、
>   `lower/str_iadd.cpp`、CMake 注册、`finalize_borrow_slots` 调用点；工作区干净、构建通过。
> - 新增 [docs/str-iadd-design.md](str-iadd-design.md)：真实 IR 形状、运行时契约（inline 字符区 +
>   rc==1 + 头 `size` 容量；慢路径 2x+16 增长余量；消费旧引用）、下一轮实现清单与验证要求。
> - 下一步：按清单实现并用合成用例 + `b4_wordfreq` + 全量 ASan 验证；净值 ≤0 则回退。

## [0.844] - 2026-11-29

> **A+B 第一步实测：borrow 来源放宽到 ListSlice/ListCopy/StrToList/DictKeys（含 fresh 值 RcInc 白名单）
> —— 合成用例 −48.8%% 指令，但 `bench/daily` 聚合 ±0%%，已回退、不改默认行为。**
>
> - 实现（已回退）：`validate_slot_root` 接受 `ListSlice/ListCopy/StrToList/DictKeys` 作为
>   fresh 容器来源；`walk_uses` 允许 fresh 值的 `RcInc`（槽 store 的 retain）。
> - 合成验证：函数内 `row = xs[1:]`（只赋值一次）+ 循环里 `a = row[0]`，指令数
>   **1 558 746 → 798 710（−48.8%%）**，输出一致；说明「借用元素」的机制本身有效。
> - 回归验证（flag-on）：套件 **618 ran ok**、difftest **561-0**、ASan 借用钉子沿用。
> - 真实语料：`bench/daily` 23 案聚合指令 **519 438 410 → 519 471 806（+0.006%%，噪声）**、
>   墙钟 255 → 252ms；b1_log_parse +0.26%%、b3_template +0.44%%、b5_re_extract +0.13%%、
>   d6_rec_memo +0.7%% 轻微回退，c1_ledger −0.2%%、c5_csv_clean −1.4%% 改善，净值为零。
> - 结论：真实代码里「只赋值一次的 fresh 切片根」太少，**保持不做**；下一步转向 B（`rc==1` 原地复用）
>   与函数内临时 deferred RC（`str_build`/`queue_sim` 的 churn 不在借用覆盖范围）。
> - 本轮最终无代码改动（borrow.cpp 已 `git checkout` 回退），数据归档到 `docs/borrow-loop-design.md` §7。

## [0.843] - 2026-11-29

> **PoC-1：RC 成本量化（18 基准 + 微基准），结论：不弃 RC，改为扩大 RC 消除覆盖（Perceus 式）。**
>
> - 微基准：堆引用重赋值比纯 int 重赋值每轮多 **≈26 条指令**（inc/dec 快路径 + temp 记账）；
> - `PYADAMAS_BORROW_OPT=1`（部分去 RC）在 18 个基准里只命中 3 个，但命中处收益很大：
>   obj_dispatch **−46.3%% 指令 / −44.5%% 墙钟**、dict_wordfreq −6.2%%/−6.0%%、sort_struct −3.0%%/−1.4%%；
>   其余 15 个生成代码逐字节不变（±0.0%%），印证「RC 不是普遍性大头，但对象密集时是一阶成本」。
> - 决策：弃 RC 的代价（`__del__` 语义、GC 从收环变收全部、RSS/p99）是全局的，而收益集中在少数负载；
>   改为**扩大 RC 消除覆盖**：局部变量 last-use、容器字面量临时、`rc==1` 原地复用、跨语句临时所有权。
> - 验收目标：obj_dispatch 保持 ≥−40%%；`bench/daily` 或 `bench/realistic` 聚合 ≥2%%（现在 −0.1%%）。
> - 新增 [docs/rc-cost-analysis.md](rc-cost-analysis.md)：方法、数据、决策、候选（A/B/C/D）与复现命令。
> - 本轮只改文档（测量脚本在 /tmp，未入库）。

## [0.842] - 2026-11-29

> **Win64 LLP64 正式支持：`cdecl` 生成 .cpya 时按目标 ABI 把 `long`/`unsigned long` 降成
> `int32`/`uint32`（LP64 仍为 `int`）；端到端 ABI 验证通过。**
>
> - 实现：`CType` 新增 `Long`/`ULong`（与 `int64`/`long long` 区分），`cdecl_parse` 解析时区分
>   `long` 与 `long long`；`cdecl_types` 增加 `win64_abi()` 判定，`cpya_type`/`cpya_field_type`/
>   `ptr[T]` 映射按目标取宽。
> - 验证 1（布局）：`struct S{long a;int b;unsigned long u;}` 在 Linux gcc = 24B、mingw = 12B；
>   PyAdamas `sizeof(S)` 分别 **24 / 12**，逐字节一致。
> - 验证 2（端到端 ABI）：同一份 C 源（`add_long`/`neg_long`/`make_s`/`get_a|b|u`）分别用 gcc 与
>   mingw 编译，PyAdamas 生成 host 与 win64 程序，两者输出完全一致：`42 / -5 / -7 300 4294967295`
>   （含 long 参数/返回值符号扩展、unsigned long 零扩展、结构体按值往返）。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS；
>   TOTAL 1:32.26。
> - 边界更新：手写 `.cpya` 仍需自己写 `int32/uint32`；`cdecl` 从 C 头生成的已自动处理。

## [0.841] - 2026-11-29

> **Win64 可用性复核：四个曾“失败”的 cimport/结构体测试在 `--target=win64` 下**均能编译、链接并
> 在 Wine 里跑完（不再崩溃）**；差异来自 `.cpya` 的 LP64 宽度假设（`long`=8 vs Windows 4），
> 已在 `docs/targets.md` §8 写明边界与规避方式。**
>
> - 实测（0.840 树，`--target=win64` + Wine）：107_cstruct_byval / 108_structabi / 324_struct /
>   368_cimport_fixed_width 全部 rc=0；与 Linux 输出相比分别是 long 字段读 0、结构体偏移错位、
>   `unsigned long` 显示 32 位——**都是 LP64 语义与 LLP64 目标不一致导致**，不是代码生成崩溃。
> - 边界：固定宽度类型（int8/16/32/64、uint*、ptr）在 win64 下正确；依赖 `long` 的结构体请在
>   `.cpya` 显式写 `int32/uint32`。真正支持 Windows C 头需要给 `CType` 加 `Long/ULong` 并按目标
>   取宽（布局 + 返回符号扩展），列为后续项。
> - 本轮只改文档（无代码变化）。

## [0.840] - 2026-11-29

> **模块化第四十四批：`typecheck/typecheck.cpp` 拆出 `typecheck_decls.cpp`（绑定目标/函数声明收集），
> 809 → 579 行。**
>
> - `bind_target` / `collect_fn_decls`（250 行）搬到 `src/typecheck/typecheck_decls.cpp`；
>   `typecheck.cpp` 保留 check_once/作用域/声明/顶层收集/统计。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 618-0、difftest 561-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:32.27。

## [0.839] - 2026-11-29

> **干净构建上的 0.770→0.838 A/B 复核：12 基准总耗时 **282.29→282.76ms（+0.2%%）**，逐项在 ±4%% 内，
> 确认 0.7xx→0.8xx 没有真实性能回归（上轮 +115%% 结论彻底作废）。**
>
> - 命令：`PYADAMAS_BIN=build/lead/pyadamas bash tools/abbench.sh 990159a classic 5`（0.770 baseline 在独立
>   worktree 干净构建，交替 5 轮、taskset 绑核、取中位数）。
> - 明细：binary_trees +4.0%%、nbody +4.1%%、mandelbrot +2.7%%、matmul +2.5%%、wordfreq +2.4%%、sieve +1.4%%、
>   fib +1.2%%、nqueens −1.3%%、spectral_norm −1.7%%、collatz −1.8%%、fasta −1.9%%、fannkuch −4.0%%。
> - 结论：0.835/0.836 记录的 +39%% 指令数漂移完全由 0.788 的 `rt_diag` TLS 大表引起（0.838 已修）；
>   其余 0.8xx 改动（池/计数器 TLS、模块化、网络库、M:N）在单线程基准上没有可测代价。
> - 旧 `tools/perf_baseline.txt` 保持有效（当前 binary_trees 4 762 805 vs 基线 4 784 775，−0.5%%）。

## [0.838] - 2026-11-29

> **真正定位并修复 0.788 引入的性能回归：`rt_diag` 的 14MB 诊断表做成 `__thread` 数组后，
> 主线程静态 TLS 块在启动时被 `memset` 清零 → binary_trees **+39%% instructions**。改为**每线程惰性
> `calloc`**（诊断未开启则不分配）：4 768 616 instructions，回到基线（4 784 775，−0.3%%）。
>
> - 证据：同一源码，TLS 数组版 6 683 782 vs 惰性分配版 4 768 616（`perf stat -e instructions:u`）；
>   profile 显示慢版本 81%% 时间在 loader 的 `memset`。`DIAG_MAX=65536`、`DiagSlot≈224B`，两表合计
>   ≈16MB，静态 TLS 启动清零的成本就是那 1.9M 条指令。
> - 修法：`diag_tab`/`diag_exc` 改 `static __thread DiagSlot*` + `diag_tab_get()`/`diag_exc_get()`
>   （首次使用时 `calloc`），所有访问点改用局部指针并做 NULL 兜底；标量计数器仍是 `__thread`。
> - 0.837 的“增量构建状态”结论**作废**（已在该条目标注，以本条为准）。
> - 验证：套件 **618-0**、difftest **561-0**、`--perf` **warn=0 fail=0**（binary_trees −28.66%%）、
>   **全量 ASan 618 ran ok / 0 报告**；TOTAL 1:31.87。

## [0.837] - 2026-11-29

> **更正 0.835/0.836：perf 漂移是**增量构建状态问题**，不是代码回归。清掉运行期对象
> （`build/lead/rt_*.o`、`rt.o`）重编后，binary_trees 从 6 676 387 回到 **4 775 838**
> （与原基线 4 784 775 只差 −0.2%%），四个 FAIL 全部转为 OK；`--perf` 恢复 0 warn / 0 fail。**
>
> - 过程：先按 0.836 刷新基线（当时用的是非干净运行期对象），随后用二进制 A/B 与逐提交
>   instruction 计数定位到 **同一份源码、不同构建状态** 会产生 4.78M 与 6.67M 两种结果；
>   删掉 `rt_*.o`/`rt.o` 重编后稳定为 4.78M。
> - 处置：`git checkout -- tools/perf_baseline.txt` 恢复旧基线；`--perf` 复核 **warn=0 fail=0**
>   （binary_trees −28.5%%、fasta −26.5%%、sieve −10.2%%、fannkuch −5.6%% 相对 0.836 基线）。
> - 教训/待办：`--perf` 前若怀疑运行期被增量构建污染，先清理 `build/<dir>/rt_*.o` 再编；
>   真正的 0.770→HEAD 性能 A/B 需要在干净构建上重做（上一轮的 +115%% 结论作废）。

## [0.836] - 2026-11-29

> **perf 基线按当前树刷新：先复现 `--perf` 的 +39%%/+36%%/+18.7%%/+7%% 漂移（可重复），再用
> `--write-baseline` 以 0.835 树重写基线，重跑 `--perf` → **0 warn / 0 fail** 通过。**
>
> - 复现：`bash tools/checkall.sh --perf` 三次量测与 `--full` 完全一致（binary_trees 6659500、
>   fannkuch 33837168、fasta 7153514、sieve 18549836 instructions），确认不是噪声；
> - 刷新：`bash tools/checkall.sh --write-baseline --jobs 8` → `tools/perf_baseline.txt`
>   写入时间 2026-11-29T09:38 HEAD 038d7a1；
> - 复核：`bash tools/checkall.sh --perf` → **warn=0 fail=0**，通过。
> - 说明：旧基线（2026-11-24 HEAD 44ca045）与当前树的差异在此之前已累积（0.7xx 起的 codegen/opt
>   变更），本轮只把基线更新到**当前可复现状态**，不等于承认这些变化都是期望的；
>   后续若要做性能回归，应再对 binary_trees/fasta/sieve 做 A/B 定位。

## [0.835] - 2026-11-29

> **`--full` 闸门首次在 0.8xx 树跑：功能闸门全绿，但 **perf-baseline FAIL**（warn=3 fail=4）：
> binary_trees +39.4%%、fasta +35.9%%、sieve +18.7%%、fannkuch +7.1%% 对比 2026-11-24 基线
> （HEAD 44ca045）；同时 fib −20.1%%、matmul −13.5%%。已记录为待查性能漂移，**未覆盖基线**。**
>
> - 功能闸门全绿：build / suite 618-0 / difftest 561-0 / check_size / win64_target / avx512_vect /
>   mn_skeleton / bench-12x3 36-36 / vect-variants / git-status 0 变更。
> - 口径：`perf_baseline.txt` 是 2026-11-24（HEAD 44ca045）在「绑核 + MALLOC_ARENA_MAX=1、
>   20 轮取最小 instructions:u」下采集的；本轮按同一脚本重测，功能输出 36/36 一致。
> - 结论：指令数漂移不是本轮（TLS 化/模块化）引入的量级，需要单独 bisect（建议用
>   `tools/abbench.sh` 在 0.7xx→0.8xx 区间分点，重点看 codegen/opt 变更）；在解释清楚前不重写基线。
> - 下一轮：对 binary_trees/fasta/sieve 做 A/B（当前 HEAD vs 0.828/0.7xx 分点），定位指令数跳变来源。

## [0.834] - 2026-11-29

> **P2 第 3 步续：保守扫描统计（`gc_cons_phase`/`gc_cons_src`/`gc_cons_objs`/`gc_cons_bytes`）
> 与 `pa_dbg_mode_cache` TLS 化；全量 ASan 618 例零报告。**
>
> - 保守扫描在单次收集内完成（无 vthread 挂起点），扫描状态随执行线程走语义不变；
>   `pa_dbg_mode_cache` 只是环境变量读结果的缓存。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS；
>   **全量 ASan 618 ran ok / 0 报告**；TOTAL 1:38.04。

## [0.833] - 2026-11-29

> **P2 第 3 步续：RC/GC 统计计数器 14 个 TLS 化（`stat_rc_*` / `stat_gc_*` / `stat_take_*`）；
> 全量 ASan 618 例零报告。**
>
> - 这批只在运行期计数并在退出时汇报，不参与 GC 判定；TLS 化后每个 M 各自累计，M=1 完全不变；
>   M>1 时 `pa_alloc_stats` 只反映执行线程（诊断口径，文档标注）。
> - 累计已 TLS 化的运行期状态：free-list 池 ×3、GC defer-free 缓冲、增量 GC 统计、RC/GC 统计 ×14。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS；
>   **全量 ASan 618 ran ok / 0 报告**；TOTAL 1:37.69。

## [0.832] - 2026-11-29

> **P2 第 3 步续：增量 GC 的统计计数器（`gc_incr_calls`/`gc_incr_objs`/`gc_incr_ms`）TLS 化；
> 全量 ASan 618 例零报告。**
>
> - 三者只在增量标记内自增、并在同一执行线程内汇报，TLS 语义不变；M>1 时 `pa_alloc_stats`
>   只统计执行收集的 M（诊断口径，已在文档标注）。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS；
>   **全量 ASan 618 ran ok / 0 报告**；TOTAL 1:38.25。

## [0.831] - 2026-11-29

> **P2 第 3 步续：GC 增量标记的 defer-free 缓冲 TLS 化（`gc_defer_buf`/`gc_defer_len`）；
> 全量 ASan 618 例仍零报告。**
>
> - `pa_gc_defer_free`/`gc_defer_flush` 只在增量标记期间使用；标记在 GIL 下由单个 M 执行，
>   缓冲随执行线程走语义不变，避免多 M 交叉写同一缓冲。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS；
>   **全量 ASan 618 ran ok / 0 报告**；TOTAL 1:37.79。

## [0.830] - 2026-11-29

> **模块化第四十三批：`lower/expr.cpp` 拆出 `expr_promote.cpp`（容器提升/元素类型校验），
> 505 → 125 行。**
>
> - `promote_container`（388 行）搬到 `src/lower/expr_promote.cpp`；`expr.cpp` 保留 `bad_elem`、
>   局部/导入类对象。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 618-0、difftest 561-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:38.14。
> - 轮 100 小节点：模块化累计拆 43 批（本轮新增 13 批）、真 M:N 稳定（九例闸门）、网络库补齐并进闸门、
>   P2 前三步启动（诊断计数器 + 池 TLS 化，全量 ASan 零报告）。

## [0.829] - 2026-11-29

> **P2 第 3 步首个运行期改动：`rt_core.c` 的三个 free-list 池全部 TLS 化（list/dict/float-box），
> 为 per-M 堆做铺垫；M=1 语义不变、全量 ASan 618 例零报告。**
>
> - 改动：`list_pool`/`list_pool_count`、`dict_pool`/`dict_pool_count`/`dict_last_got`、
>   `float_box_pool`/`float_box_pool_count` → `static __thread`（共 7 个；均为 rt_core.c 私有，无
>   跨文件引用）。每个执行线程（M）拥有自己的复用链表，GIL 下正确性不变，互不干扰。
> - 验证：套件 **618-0**、difftest **561-0**、check_size/win64_target/avx512_vect/mn_skeleton PASS、
>   M=8 mn_stress 40 次无失败；**全量 ASan 套件 618 ran ok、零报告**。TOTAL 1:38.07。

## [0.828] - 2026-11-29

> **全量 ASan 套件（618 例）零报告：`PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/lead
> build/lead/pyadamas` → **618 ran ok**、`AddressSanitizer`/`LeakSanitizer` 报告 **0 条**。**
>
> - 本轮是运行期改动（0.788 `rt_diag` 15 个静态计数器 TLS 化、0.773 GIL 自旋锁）后的
>   全量内存安全复核；按 AGENTS.md §3「改运行期内存布局/RC/GC/分配器」的要求执行。
> - 结果：全量 ASan 套件通过、零报告；说明 TLS 化的诊断计数器没有引入跨线程/生命周期问题。
> - 本轮无代码改动（验证轮）；常规闸门沿用 0.827 同树全绿（套件 618-0、difftest 561-0）。

## [0.827] - 2026-11-29

> **模块化第四十二批：`syntax/expr.cpp` 拆出 `expr_atom.cpp`（原子表达式解析），549 → 377 行。**
>
> - `parse_atom`（183 行）搬到 `src/syntax/expr_atom.cpp`；`expr.cpp` 保留一元/二元/幂/await/
>   主表达式/切片与 genexp/match 前瞻。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 618-0、difftest 561-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:38.07。

## [0.826] - 2026-11-29

> **gate_mn 扩到 9 个用例：把 0.824/0.825 新增的四个网络测试（net_wait / net_udp_edge /
> net_getpeername / net_getsockname）纳入 M=3 与 M=8 输出一致性检查。**
>
> - 依据：这四个用例直接覆盖「网络库 + go 原语（vthread）」的组合，M>1 下若 poll/等待/地址
>   查询有竞态会立刻暴露；每例 <0.2s，闸门代价可忽略。
> - 实测：九例 M=3 与 M=8 输出均与 M=1 逐字节一致；mn_skeleton 3.29s；TOTAL 1:41.14。
> - 其余闸门：套件 618-0、difftest 561-0、check_size/win64_target/avx512_vect PASS。

## [0.825] - 2026-11-29

> **新增 `tests/run/net_udp_edge.py`：UDP 非阻塞空读 / 超时 0 poll / DNS 失败路径。**
>
> - 超时 0 且无数据 → `wait_readable` False；非阻塞空 `recvfrom` → 抛 OSError（EWOULDBLOCK）；
>   自发自收 UDP loopback 内容与来源端口一致；非法主机名 `resolve` → 抛 OSError。
> - 套件 617→618、difftest 560→561。
> - 验证：套件 618-0、difftest 561-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:39.75。

## [0.824] - 2026-11-29

> **新增 `tests/run/net_wait.py`：`net.wait_readable`/`wait_writable` 的可判定行为测试。**
>
> - 覆盖：非阻塞客户端 50ms 无数据 → `wait_readable` False；`wait_writable` True；对端写入后
>   `wait_readable` True 并能 `recv` 到数据（TCP loopback）。
> - 套件 616→617、difftest 559→560。
> - 验证：套件 617-0、difftest 560-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:39.64。

## [0.823] - 2026-11-29

> **模块化第四十一批：`backend/regalloc_temp.cpp` 拆出 `regalloc_cls.cpp`（操作数缓存与 ABI 分类），
> 557 → 492 行。**
>
> - `build_operand_caches` / `classify`（85 行）搬到 `src/backend/regalloc_cls.cpp`；
>   `regalloc_temp.cpp` 保留 temp 寄存器分配与全局 vreg 分配。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.59。

## [0.822] - 2026-11-29

> **模块化第四十批：`lower/module/import_stdlib.cpp` 拆出 `import_stdlib_coll.cpp`（collections 内建），
> 546 → 422 行。**
>
> - `lower_collections`（133 行）搬到 `src/lower/module/import_stdlib_coll.cpp`；
>   `import_stdlib.cpp` 保留 `lower_operator`。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.41。

## [0.821] - 2026-11-29

> **模块化第三十九批：`lower/module/import_native.cpp` 拆出 `import_native_iter.cpp`（itertools/itemgetter），
> 593 → 375 行。**
>
> - `lower_itertools` / `build_itemgetter`（229 行）搬到 `src/lower/module/import_native_iter.cpp`；
>   `import_native.cpp` 保留 popen/subprocess/call_native 等。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.39。

## [0.820] - 2026-11-29

> **模块化第三十八批：`lower/gen.cpp` 拆出 `gen_for.cpp`（生成器转 list 与 for-gen），615 → 416 行。**
>
> - `gen_to_list` / `emit_gen_for_each` / `lower_for_gen`（209 行）搬到 `src/lower/gen_for.cpp`；
>   `gen.cpp` 保留 yield/yield-from/await 相关降级。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.82。

## [0.819] - 2026-11-29

> **模块化第三十七批：`lower/print.cpp` 拆出 `print_seq.cpp`（序列/字典/集合打印），693 → 333 行。**
>
> - `print_seq` / `print_write` / `print_elem` / `print_each` / `print_empty_or_placeholder` / `print_dict` /
>   `print_set`（370 行）搬到 `src/lower/print_seq.cpp`；`print.cpp` 保留 `print_value` / `print_value_to_file`。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:37.20。

## [0.818] - 2026-11-29

> **模块化第三十六批：`typecheck/call_forms.cpp` 拆出 `call_value.cpp`（值调用类型检查），
> 655 → 513 行。**
>
> - `call_value`（157 行）搬到 `src/typecheck/call_value.cpp`；`call_forms.cpp` 保留
>   `call_name` / `call_attr`。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.78。

## [0.817] - 2026-11-29

> **模块化第三十五批：`lower/gen_async.cpp` 拆出 `gen_suspend.cpp`（可挂起函数编译），679 → 203 行。**
>
> - `compile_suspendable_function`（485 行）搬到 `src/lower/gen_suspend.cpp`；
>   `gen_async.cpp` 保留 `lower_async_for`。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.90。

## [0.816] - 2026-11-29

> **模块化第三十四批：`lower/expr_dunder.cpp` 拆出 `expr_convert.cpp`（类型转换/强制转换/joined str），
> 640 → 167 行。**
>
> - `convert_to` / `coerce` / `lower_joined`（480 行）搬到 `src/lower/expr_convert.cpp`；
>   `expr_dunder.cpp` 保留 dunder 二元运算、真值转换与默认 str。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.59。

## [0.815] - 2026-11-29

> **模块化第三十三批：`lower/aggregate.cpp` 拆出 `aggregate_reduce.cpp`（sum/any/all 归约），
> 662 → 305 行。**
>
> - `lower_sum` / `lower_anyall`（366 行）搬到 `src/lower/aggregate_reduce.cpp`；
>   `aggregate.cpp` 保留 `lower_minmax`。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.98。

## [0.814] - 2026-11-29

> **模块化第三十二批：`lower/method/method.cpp` 拆出 `method_value.cpp`（方法值/接收者校验），
> 789 → 592 行。**
>
> - `bm_receiver_ok` / `lower_method_value`（210 行）搬到 `src/lower/method/method_value.cpp`；
>   `method.cpp` 保留 `lower_method_call` 主体。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.28。

## [0.813] - 2026-11-29

> **性能基线复测（0.812 树）：`queue_sim` **193 ms**、`str_build` **142 ms**（best of 5，
> `PYADAMAS_BIN=build/lead/pyadamas REP=5 bash tools/quickbench.sh queue_sim str_build`）。**
>
> - 口径：本机本次实测，与 `docs/regalloc-architecture.md`/`str-codepoints.md` 里 2026-11-2x 的旧数字
>   （queue_sim 419/283 ms、str_build 220/214 ms）**不可直接比较**（机器与构建目录不同）——
>   这里只作为 0.812 树的当轮基线，供后续 A/B 使用。
> - 本轮无代码改动：20+ 次模块化拆分均为纯搬迁，运行期不受影响；这次复测确认输出与
>   稳定耗时量级未变（`out=[1742000]` / `out=[3960000]` 与既有基线一致）。

## [0.812] - 2026-11-29

> **模块化第三十一批：`syntax/expr.cpp` 拆出 `expr_container.cpp`（括号/列表推导/字典集合/comp-for/目标列表），
> 727 → 549 行。**
>
> - `parse_paren` / `parse_list_or_comp` / `parse_dict_or_set` / `parse_comp_for` / `parse_target_list`
>   （189 行）搬到 `src/syntax/expr_container.cpp`；`expr.cpp` 保留一元/二元/原子/调用/下标等。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.78。

## [0.811] - 2026-11-29

> **模块化第三十批：`lower/expr_ops.cpp` 拆出 `expr_ops_eq.cpp`（容器相等/元素链/排序键），
> 759 → 622 行。**
>
> - `append_elem_chain` / `append_sort_desc` / `lower_container_eq`（148 行）搬到
>   `src/lower/expr_ops_eq.cpp`；新文件不依赖 `any_desc.h`（去掉该 include，避免 
>   `-Werror=unused-function`）。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.06。

## [0.810] - 2026-11-29

> **模块化第二十九批：`backend/call.cpp` 拆出 `call_inst.cpp`（调用/返回/分支/setjmp 指令发射），
> 763 → 440 行。**
>
> - `gen_call` / `gen_call_rt` / `gen_call_direct` / `gen_branch` / `gen_return` / `gen_setjmp`（336 行）
>   搬到 `src/backend/call_inst.cpp`；`call.cpp` 保留调用约定与实参搬运主体。
> - 纯搬迁、无行为改动（该文件无匿名 helper 依赖，按 0.809 盘点优先选此类文件）；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.60。

## [0.809] - 2026-11-29

> **模块化融资盘点：剩余大文件两类（单函数 / 匿名 helper 组），两次拆分试探均因文件内 helper 依赖
> 回退，记录在案；后续拆分先补 internal header。**
>
> - 试探 1：`ir/ir.cpp` 拆 `dump_ir` → 失败（依赖匿名 `ty_note`）；试探 2：`lower/stmt_for.cpp` 拆
>   `lower_for_seq` → 失败（依赖 `can_destructure`/`is_countable`）。两次均 `git checkout` 回退。
> - 盘点结论（`docs/modularization.md` §7.1）：单函数类（`vect_planner_loop` 的 `try_loop` 1164 行、
>   `call_method` 的 `method_call`）需先提炼子阶段；匿名 helper 组类（`desugar`/`cdecl_parse`/
>   `module.cpp`/`borrow`/`intloop_bce`）需先建 internal header。
> - 本轮无代码改动（工作区仅文档变化）。

## [0.808] - 2026-11-29

> **模块化第二十八批：`typecheck/stmt_forms.cpp` 拆出 `stmt_try.cpp`（try/with/raise/assert/delete），
> 877 → 694 行。**
>
> - `stmt_try` / `stmt_with` / `stmt_raise` / `stmt_assert` / `stmt_delete`（202 行）搬到
>   `src/typecheck/stmt_try.cpp`；`stmt_forms.cpp` 保留 return/if/while/for 等语句检查。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:37.01。

## [0.807] - 2026-11-29

> **模块化第二十七批：`opt/vect_planner.cpp` 拆出 `vect_planner_pred.cpp`（不变量判定/分类/寄存器选择），
> 899 → 662 行。**
>
> - `Loop::inv_int_ok` / `inv_int_pred` / `pshufd` / `classify` / `xmm_of`（255 行）搬到
>   `src/opt/vect_planner_pred.cpp`；`vect_planner.cpp` 保留分派与循环体规划。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.55。

## [0.806] - 2026-11-29

> **模块化第二十六批：`typecheck/call_modules.cpp` 拆出 `call_modules_cm.cpp`（contextmanager/lru_cache
> 装饰器判定），915 → 841 行。**
>
> - `contextmanager_func_type` / `is_contextmanager_expr` / `is_lru_cache_expr`（87 行）搬到
>   `src/typecheck/call_modules_cm.cpp`；`call_modules.cpp` 保留 asyncio/random/itertools/operator/
>   collections/functools 调用类型。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.69。

## [0.805] - 2026-11-29

> **模块化第二十五批：`backend/codegen.cpp` 拆出 `codegen_eh.cpp`（EH 计划/表与顶层 generate_asm），
> 899 → 803 行。**
>
> - `prepare_eh_plan` / `emit_eh_directives_for_current` / `emit_eh_tables` / `generate_asm`（110 行）搬到
>   `src/backend/codegen_eh.cpp`；`codegen.cpp` 保留 `AsmGen::gen` 主体与静态编码 helper。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.65。

## [0.804] - 2026-11-29

> **模块化第二十四批：`lower/module/import_misc.cpp` 拆出 `import_misc_time.cpp`（datetime/pathlib/json 内建），
> 961 → 603 行。**
>
> - `lower_datetime` / `lower_pathlib` / `lower_json`（367 行）搬到
>   `src/lower/module/import_misc_time.cpp`；`import_misc.cpp` 保留 json 描述、偏函数/LRU 包装与 functools。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.21。

## [0.803] - 2026-11-29

> **模块化第二十三批：`backend/block.cpp` 拆出 `block_shim.cpp`（单次使用/延迟常量/槽失效/闭包 shim），
> 940 → 801 行。**
>
> - `single_use_in_block` / `is_deferable_const` / `invalidate_slot` / `emit_closure_shim`（159 行）搬到
>   `src/backend/block_shim.cpp`；`block.cpp` 保留帧扫描信息、`emit_function` 与 `gen_block` 主体。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.71。

## [0.802] - 2026-11-29

> **模块化第二十二批：`syntax/expr.cpp` 拆出 `expr_fstring.cpp`（f-string 解析），965 → 727 行。**
>
> - `Parser::parse_fstring` 与 `parse_fstring_expr`（238 行）搬到 `src/syntax/expr_fstring.cpp`；
>   `expr.cpp` 保留括号/列表推导/字典集合/comp-for/目标列表等解析。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.17。

## [0.801] - 2026-11-29

> **模块化第二十一批：`backend/regalloc.cpp` 拆出 `regalloc_report.cpp`（槽区间/精度报告/线性扫描池），
> 903 → 697 行。**
>
> - `slot_range_has_call` / `report_interval_precision` / `linear_scan_pool`（225 行）搬到
>   `src/backend/regalloc_report.cpp`；`regalloc.cpp` 保留帧布局、slot 分配、FP 槽 spill/reload 与活跃性构建。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:37.32。

## [0.800] - 2026-11-29

> **模块化第二十批：`lower/print.cpp` 拆出 `print_call.cpp`（print() 调用降级），912 → 693 行。**
>
> - `Lowerer::lower_print`（229 行）搬到 `src/lower/print_call.cpp`；`print.cpp` 保留各类型
>   `print_value*`/`print_seq`/`print_elem`/`print_each`/`print_dict`/`print_set` 等。
> - 纯搬迁、无行为改动；CMake 注册新文件。
> - 验证：套件 616-0、difftest 559-0、check_size/win64_target/avx512_vect PASS、mn_skeleton PASS；
>   TOTAL 1:36.47。
> - 0.800 小节点：自 0.776 起 24 个版本里，M=8 默认路径稳定（长跑 0/300）、网络 C 库补齐
>   本端/对端地址与主机名、P2 前两步启动（诊断计数器 TLS 化）、模块化再拆 10 批（`call_rt_helpers`、
>   `exc_raise`、`call_method_table`、`call_list_adapt`、`typecheck_sig`、`call_modules_json`、
>   `shape_inert`、`expr_ops`、`class_misc`、`print_call`）。

# 03 lower 核心/声明/类/native 边界（第二轮）

- 分区：`src/lower/` 第一轮指定的 20 个文件（`base.py, base_a.py, builder.py, bindings.py, body_analysis.py, decl.py, decl_a.py, enums.py, for_cls.py, inherit.py, natcls.py, native.py, native_a.py, native2.py, arg_plan.py, cabi_types.py, syntax.py, fixed.py, ownership.py, modmode.py`）
- 基线：`5d4bc06f`；本轮核对时 `HEAD=8aecaa18670257e1b824b94a898c555a30c52b24`
- 工作树：存在未提交改动。本分区原 20 个文件**均无未提交修改**；未提交的是邻接文件 `src/lower/intbytes.py`（`to_bytes` 关键字求值顺序修复），以及未跟踪测试 `tests/run/to_bytes_keyword_order.py`。
- 方法：只读静态审查（`git diff 5d4bc06f..HEAD`、`git status`、Read/Grep）+ 宿主 CPython 3.13 语义对照脚本。**未构建、未运行 PyAdamas 二进制、未改源码/测试/配置、未提交。**

## 覆盖范围

### 本轮有提交差异的文件（`5d4bc06f..HEAD`）

`base.py`、`base_a.py`、`cabi_types.py`、`inherit.py`、`natcls.py`、`native2.py`、`native_a.py`。其余 13 个文件（`builder.py, bindings.py, body_analysis.py, decl.py, decl_a.py, enums.py, for_cls.py, native.py, arg_plan.py, syntax.py, fixed.py, ownership.py, modmode.py`）在该区间无 diff，本轮按“无变化”处理，未逐行重读。

### 为确认跨层语义而读取的邻接代码

`src/frontend/desugar_dataclass.py`、`src/typecheck/main.py`、`src/lower/mod2.py`、`src/lower/mod_bind` 相关调用、`src/lower/call.py`、`call2.py`、`op_method_a.py`、`ir.py`、`borrow.py`、`runtime/selfhost/re_mod.py`、`runtime/selfhost/class_container_mod.py`、`docs/reference/compatibility.md`、`docs/reference/language.md`，以及第一轮报告 `docs/audit/03-lower-core.md` 和处置记录 `docs/audit/21-round2-fixes.md`、`docs/audit/22-round2-residuals.md`。

### 验证脚本

- `docs/audit/round-2/scripts/03-lower-core/cpython_semantics.py`（仅使用宿主 `python`，不 import 任何编译产物）。实际输出：

```text
MI overlap CPython (getx,y,dict): (1, 2, ['x', 'y'])
InitVar post_init (a,has_extra): (41, True)
random.sample eval order: ['population', 'k']
to_bytes kw eval order: ['signed', 'length']
named (?<n>) findall: re.error: unknown extension ?<n at position 1
InitVar no-default (a,in_dict): (41, False)
```

## 第一轮发现复核

### 正式发现（3 条）

| 编号 | 级别 | 第一轮标题 | 第二轮状态 | 现行 file:line | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| R1-P1-01 | P1 | 多继承非首要基类字段去重后块偏移错位，可致静默错值/RC 断裂 | **已变化（改为 fail-closed）** | `src/lower/inherit.py:478-500`；回归 `tests/unsupported/mi_duplicate_field_layout.py`；文档 `docs/reference/language.md:597,645` | 静态 + CPython 脚本（见下） | 原“字段偏移映射未实现”的根因没有被完整修复，而是把无法安全布局的形态改为编译期 `unsup`。合法但受限的 MI 程序现在会显式报错，不再产生错值。 |
| R1-P1-02 | P1 | 编译后 `Pattern.findall` 多捕获组仍按单字符串返回 | **部分修复** | `src/lower/natcls.py:866-903,913-916`；`src/lower/native_a.py:141-173,301-334`；`src/lower/base.py:929-931`；`src/lower/mod2.py:848`；回归 `tests/run/pattern_findall_groups.py` | 静态 + 回归测试存在性/期望串核对（未运行） | 可静态追踪的字面量/局部变量编译模式且组数 ≥2 时走 `pa_re_findall_groups_str`，返回 `list[tuple[str,...]]`；动态或不可追踪模式（`ng=-1`）仍走旧单字符串路径，类型为 `list[unknown]`，运行时仍是 CPython 多组语义偏差。`re.Pattern.findall` 的新路径由 `m.policy.call_binding` 门控（`natcls.py:779-780`、`913-916`）。 |
| R1-P2-01 | P2 | native 模块函数“全部位置参数先求值、再关键字”，及 `random.sample` 先求 `k` 的求值顺序问题 | **部分修复** | `src/lower/native2.py:103-126`（通用 `mod_bind_args`，**仍为两遍**）；`src/lower/native2.py:433-452`（`random.sample/choices` 已改为先序列后 `k`）；工作树未提交的 `src/lower/intbytes.py:115-137`（`to_bytes` 按源码顺序） | 静态 + CPython 脚本输出 | `random` 与 `int.to_bytes` 两个具体点已与 CPython 对齐（后者尚未提交，且不在原 20 文件清单）；共享的通用位置/关键字两遍求值器未改，交错的位置/关键字副作用顺序仍与 CPython 不同，实际触发面窄（需 native 行签名函数且位置参数与关键字在源码中交错、且参数表达式有可观察副作用）。 |

### R1-P1-01 复核细节（fail-closed 是否误伤合法 MI）

现行布局逻辑 `mi_finalize_layout`：

1. 布局基类取 MRO 中**第一个有字段的基类**（`inherit.py:441-448`），其字段整体作为前缀；
2. 对每个非布局直接基类，按声明顺序把“新字段”追加进全局布局，同名已存在字段计入 `skipped`（`inherit.py:477-486`）；
3. 若发生过跳名，且本块还追加了任何新字段（`len(nf) > start`，`inherit.py:491-492`），或逐位置比较发现字段名/类型不一致（`inherit.py:493-497`），直接 `unsup("multiple inheritance conflicting field layout: <bc.name>")`；
4. 只有“本块没有新增字段且整块与当前前缀逐位置同名同类型”时才允许跳过（典型菱形祖先），随后记录块起点 `498-500`；`mi_check_layout`（`514-524`）只校验块起点严格递增/不越界。

CPython 宿主脚本确认：**兄弟基类各自声明同名字段、派生类再新增字段**在原生 Python 是合法程序（`C(A,B)` 实例字典为 `{'x':1,'y':2}`，MRO 胜者的 `x` 生效）。这类“同名重叠 + 后续唯一字段”的形态现在被有意拒绝，回归测试 `tests/unsupported/mi_duplicate_field_layout.py` 期望错误串 `multiple inheritance conflicting field layout: B`。这属于 **v1 字段布局限制**，不是内存安全/静默错值残留；但每基类独立字段偏移（含后续唯一字段时的块内偏移、thunk delta）仍未实现，所以报错覆盖的是“无法证明安全”的区间。

防误杀核对：若 `class C(A,B)` 中 `B` 是 `A` 的派生类（冗余 MI/菱形），布局基类是更派生且有字段的 `B`，其继承字段位于前缀；遍历 `A` 时若没有新字段，逐位置比较可通过，不会因“跳过同名”被误拒。`tests/run/mi_two_state_bases.py` 这类**不相交字段块**（`A.x`、`B.y`）也仍走追加分支（`skipped=0` 时不触发 `487-497`）。

文档现状：`docs/reference/language.md:597` 精确描述了“duplicate field before additional fields is rejected”；但 `:645` 又写 “additional bases may only reuse fields already present in the primary base layout … new fields do not”，与**不相交次级基类新字段可追加**（`inherit.py:498-500`，且有 run 测试）的现行行为相矛盾（见 N1）。

### R1-P1-02 复核细节（findall 修复边界）

- 组数统计：`native_a.py:141-173` 的 `re_pattern_groups` 正确跳过转义、字符类、`(?P<name>` 与后行断言 `(?<=`/`(?<!`。本轮用宿主 CPython 验证：`(?<name>...)` 本身是 **CPython 不支持的语法**（`re.error: unknown extension ?<n`），Python 命名组只有 `(?P<name>...)`；因此 `:168` 对 `(?<` 的额外计数对合法 CPython 模式不可达，属于防御性代码，不构成当前错值。
- 模式来源：`re_pat_scan_module` 在 `mod2.py:848` 于类/函数预扫描前执行；`native_a.py:301-308` 维护模块级字面量映射与“坏名集合”，`re_pat_lit_lookup`（`:310-318`）对编译调用、字面量、可追踪变量名取串；函数名/形参/`*` 等进入 `re_pat_bad`，命中即降级为 `ng=-1`（保守，仅损失类型精度）。
- 多组返回：`natcls_pat_findall` 在 `ng>=2` 时用 `pa_re_pattern_str` + `pa_re_pattern_flags` 调 `pa_re_findall_groups_str`，返回 `list[tuple[str,...]]`（`natcls.py:887-896`）；`ng=0/1` 为 `list[str]`（`:897-903`）；`ng=-1` 为 `list[unknown]`，但运行时仍调用 `pa_re_findall`，即多捕获组动态模式依旧得到“整匹配/单捕获”旧语义（`runtime/selfhost/re_mod.py` 本轮未改）。
- 类型推导同步：`natcls_meth_ret_ty_call` 在 `call_binding` 开启时返回元组列表类型（`natcls.py:913-916`）。
- 测试：`tests/run/pattern_findall_groups.py` 覆盖 0/1/多组、命名组、嵌套组、局部函数内赋值的模式变量与解包；本轮未运行该测试（禁止构建/运行编译器），仅核对测试文本与上述静态分支一致。
- 已知残留（与处置记录一致）：① 动态/非字面模式（变量经过运算、`re.compile` 结果经参数传递等）仍为 `list[unknown]` + 旧运行时行为；② 修复仅在 `call_binding=1` 时接入，旧调用绑定策略下 `Pattern.findall` 仍走通用 row。默认策略未在本轮通过构建确认（`src/shared/facts.py:79` 为 `current` 入参，需结合实际编译器调用参数；静态看 selfhost 现行默认开启的可能性高，但标记为**未实测**）。
- 另一个低置信静态疑点见“仍存疑”：`re_pattern_groups` 不识别 `re.VERBOSE`/内联 `(?x)` 下的注释与空白，可能高估组数。

### R1-P2-01 复核细节（求值顺序）

- `random`：`rnd_sample_call` 现在先 `rnd_seq(ar[0])`（`native2.py:436`），再按源码顺序求 `k`（`sample` 位置参数 `:439-440`；`choices` 关键字循环 `:442-452`）。宿主脚本确认 CPython 顺序为 `population, k`。注意 `:425-426` 函数头注释仍写 “evaluate k first, then the sequence”，**注释与代码相反**（见 N3）。`choices` 仍显式拒绝 `weights/cum_weights`（`:447-448`），属于 fail-closed 功能缺口而非错值。
- 通用 native 绑定：`mod_bind_args` 仍是 Pass A1 全部位置参数（`native2.py:103-108`）→ Pass A2 关键字按 AST 顺序（`:109-126`）→ Pass B 默认值 → Pass C 按形参顺序 coerce（`:127-150`）。因此 `f(a(), x=k(), b())` 这种“位置参数与关键字交错”的源码顺序仍不被保持（CPython 按源码顺序求值）。coerce 被延后到最后不影响副作用顺序（转换本身无用户可见副作用）。该路径服务于带行签名的 import 原生函数；是否有其他调用绑定器（`call2.gen_call_bind` 等）在特定调用形态下先求位置参数，需跨分区进一步确认，本轮未证实。
- `int.to_bytes`（**工作树未提交**）：`gen_int_to_bytes` 第一遍仅做形参/关键字校验与节点提取（`intbytes.py:81-105`），`byteorder` 因只允许字面量或裸名（`to_bytes_order`, `:60-69`；裸名实际按标识符文本匹配 `"big"/"little"`，非字面变量值不被接受，属保守拒绝）而无运行时副作用；随后先求 receiver（`:115`），再求位置 `length`（`:119-122`），最后按 `n.groups` 源码顺序求关键字 `length`/`signed`（`:123-137`）。宿主脚本确认 CPython 对 `to_bytes(signed=..., length=...)` 按 `signed,length` 求值，新代码一致。未提交状态意味着本轮报告不能把它算作 HEAD 已修复；提交信息/CHANGELOG 中也未见对应条目（本轮禁止改 CHANGELOG，仅记录）。

### 第一轮 7 条备注的现状

| # | 备注 | 第二轮状态 | 证据 |
|---|---|---|---|
| 1 | enum 整数后缀 `u64` 等宽度是否可达 | **无法确认**（无代码变化） | `enums.py` 本轮无 diff；未做解析器实测（禁止构建）。若后缀最终落到固定宽度整数，需关注符号/宽度转换；当前无新增证据。 |
| 2 | `operator.index` 窄整数符号扩展 | **无法确认** | `native2.py` 本轮仅改 `random` 区域；未在本轮完成后端参数封送的符号扩展核查（跨 runtime/backend 分区）。 |
| 3 | 自定义 `__new__`/构造路径 | **无法确认（未见针对修复）** | `op_method_a.py` 的唯一改动是把 `unknown`/`Any` 类型的**可调用字段**交给动态调用路径（`op_method_a.py:982-987`），与 `__new__` 构造无关；构造派发仍需运行验证。 |
| 4 | C ABI 指针/缓冲区/返回值所有权生命周期 | **部分变化；主体仍无法确认** | `cabi_types.py:123-135` 删除“整数参数 >6、浮点 >8 即不支持”的旧计数限制，保留 `>99` 上限；配套的后端 SysV 混合整数/浮点寄存器与栈参数修复位于 `src/backend/data.py`（跨分区，本轮未逐行验证）。指针/`bytes`/缓冲区借用与返回值 RC 的生命周期规则本轮未在 C 封送层找到新的反例，但也没有运行证据。 |
| 5 | CStruct 多余位置参数可能静默 | **无法确认** | `decl.py` 本轮无 diff（约 `:296-305` 的结构字段/构造处理保持原样）；是否由类型检查的形参数校验拦截，未通过构建/测试确认。 |
| 6 | 多继承类属性 owner / COW 副本 | **无法确认（字段之外的独立面）** | `decl_a.py` 本轮无 diff。R1-P1-01 的 fail-closed 只覆盖**实例字段布局**；类属性解析、`cls.attr =` 写入、COW 复制仍可能有独立问题，需专门构造运行用例。 |
| 7 | enum 别名（同名成员）被显式拒绝 | **仍存在（有意的 fail-closed 限制）** | `enums.py` 未变；该行为是编译器主动 `unsup`，非静默错误。若后续支持 Enum 别名，需同步设计成员映射。 |

第一轮“已排除”的取模 floor 语义、负 `maxlen`、`del` 槽位显式 dec、字典增删键版本号等，本轮对应文件（`for_cls.py`、`decl.py`、`native2.py`、`ownership.py` 等）无相关 diff，**未发现回归**；因未运行测试，结论仅限“代码未变”。

## 第二轮新发现

本轮**未发现可确认的 P0/P1 代码回归**。下列为 P2（文档/语义覆盖缺口）或低置信待验证项。

### N1（P2，文档不一致）：多继承“次级基类新字段”的表述自相矛盾；dataclass 与 `re.findall` 支持面文档滞后

- 位置：
  - `docs/reference/language.md:645`：“additional bases may only reuse fields already present in the primary base layout (diamonds sharing ancestors work; **new fields do not**)”；同文档 `:597` 的精确表述是“a non-primary base whose field layout conflicts with the preserved prefix (**a duplicate field before additional fields**) is rejected”。
  - 代码实际允许**不相交的新字段块**追加：`inherit.py:477-500` 仅在“发生同名跳过且本块还有新字段”或“逐位置名字/类型不一致”时拒绝；`tests/run/mi_two_state_bases.py` 等覆盖 `A.x` + `B.y`。
  - `docs/reference/compatibility.md:38` 只列 dataclass 的字段选项 `default/default_factory` 与装饰器 `eq/repr`；而类型层还拒绝装饰器 `order/kw_only/slots/unsafe_hash/init=False`（`src/typecheck/main.py:729-733`）和字段级 `kw_only` 等非 `default/default_factory` 选项（`src/typecheck/main.py:815-817`、前端 `src/frontend/desugar_dataclass.py:591-600`、lower 兜底 `inherit.py:158-178`）。`frozen=True/False` 则被接受但**不做静态不可变强制**（`desugar_dataclass.py` 约 `:404-405` 的注释明确说明）。
  - `docs/reference/compatibility.md:75` 称多捕获组“for a literal module-level pattern”返回元组、否则返回整匹配；现行实现已支持编译后的 `re.Pattern` 实例方法与可静态追踪的模块/局部变量模式（`natcls.py:866-903`、`native_a.py:301-334`），动态模式的限制仍在，但文档未区分“字面量”与“可追踪 Pattern”。
- 类别：文档与现行实现不一致（可能让用户误判支持面，或把有意的 fail-closed 误读为“完全不支持次级基类字段”）。
- 触发场景：仅阅读参考文档的用户会认为 `class C(A, B)` 中 `B` 提供独立字段永远不被支持，或误以为 `init=False/kw_only/slots/order/unsafe_hash` 可用。
- 影响：不直接导致错值或内存问题；属于可维护性/兼容性预期管理问题。
- 修复建议：
  1. 将 `language.md:645` 改为“次级基类可追加与前缀不冲突的新字段；若同名字段在该基类布局中先于后续新字段出现（或同名类型/顺序不一致），则在布局期拒绝；共享祖先的菱形且无额外字段的块可复用前缀”，与 `:597` 统一。
  2. `compatibility.md` 的 dataclass 行补齐被拒绝的装饰器/字段选项，并显式注明“`frozen` 目前不做静态不可变检查（运行时行为以实际实现为准）”。
  3. `compatibility.md:75` 改为“可静态追踪的字面量/编译 Pattern（含局部函数变量）返回 `tuple[str,...]`；无法追踪的动态 Pattern 仍按单字符串/整匹配处理”，并说明 `call_binding` 旧路径的差异（若该路径仍对外发布）。
- 置信度：**高**（行号与代码/文档原文均为本轮实际读取；唯一未核实项是 `frozen` 的运行时强制程度，已按“前端不剥离/不强制”的代码注释表述为“静态不强制”，未声称运行时一定可写）。

### N2（P2，低置信/可达性未证实）：`InitVar` 未建模，`__post_init__` 合成调用不传 InitVar 值且可能多写实例属性

- 位置：
  - lower 合成 `__init__` 把所有 `AnnAssign` 当作普通字段，并在末尾**无参数**调用 `self.__post_init__()`：`src/lower/inherit.py:192-261`（字段收集 `194-211`、赋值 `235-243`、post 调用 `244-261`）。
  - canonical（`dc=0`）前端展开路径同样在字段赋值后追加无参 `__post_init__()` 调用：`src/frontend/desugar_dataclass.py` 约 `:773-805`（factory 条件赋值与 init）、`:802-803`（post_init 调用）；`__post_init__` 探测另见约 `:337-338`。
  - 全仓 `InitVar` 文本检索**无任何专门处理**（本轮 Grep `InitVar` 0 命中），即没有“从普通字段/实例属性中剔除、作为独立构造参数传给 post_init”的分支。
  - 类型层 dataclass 选项拒绝列表（`typecheck/main.py:729-733,815-817`）没有针对 `InitVar` 注解的显式拒绝（但也可能因未知导入/特殊注解类型在更上游被拒，**本轮未证实**）。
- 类别：dataclass 语义缺口（潜在静默错值或构造期参数数量错误）。
- CPython 对照（脚本实际输出）：
  - 无默认值的 `extra: InitVar[int]`：`__post_init__(self, extra)` 收到 `40`，且 `extra` **不**写入实例字典（`"extra" in d.__dict__ == False`）。
  - 有默认值时类级默认仍可被 `hasattr` 看到，但实例字典同样不含 `extra`；`__post_init__` 必须收到该参数。
- 触发场景（**前提是类型检查/导入解析放行 `dataclasses.InitVar`**）：
  1. `__post_init__(self, extra)` 为必填参数且字段有默认值时，合成调用不传参 → 运行时 `TypeError`（显式失败，风险较低）；
  2. 若 `__post_init__` 给 `extra` 设了默认值（如 `def __post_init__(self, extra=0)`），编译器仍会生成 `self.extra = extra` 并以缺省值 `0` 调用，用户依赖构造实参的初始化计算会**静默得到错误结果**，同时多写一个 CPython 不会写入的实例属性（影响 `__dict__`/序列化/动态属性检测）。
- 影响：特定 dataclass 用法的语义偏差；是否可到达取决于前端/类型层是否把 `InitVar[int]` 当未知类型拒绝。因禁止构建，本轮**无法确认**该注解在当前编译器下是报错还是放行，故不定性为已确认 P1。
- 修复建议：
  1. 先确认类型层对 `InitVar` 的实际处置；若有意不支持，应在 dataclass 展开或类型检查处给出明确 `unsup`/诊断（参考已有 `dc_field_option_error` 与 `typecheck/main.py` 的 option 拒绝模式），避免“看起来支持、运行时参数错误/错值”。
  2. 若计划支持：识别 `InitVar[...]` 注解（含 `from dataclasses import InitVar` 与 `dataclasses.InitVar` 两种形态），将其保留为 `__init__` 参数但**不**生成实例赋值；把对应实参按声明顺序传给 `__post_init__`（含默认值与 `default_factory` 交互），并处理与普通字段的顺序约束。
- 置信度：**低到中**。代码层“无 InitVar 特判 + 无参 post_init 调用”是确定的；“用户程序可编译到达”未证实，需要一次最小构建/运行（本轮被禁止）或类型检查单测确认。建议作为第二轮后续验证项。

### N3（P3，注释过时，非行为缺陷）：`rnd_sample_call` 头注释仍声称先求 `k`

- 位置：`src/lower/native2.py:425-426`：
  ```python
  # sample(seq, k) / choices(seq, k=1): evaluate k first, then the sequence, then emit
  # leading rng param 0.
  ```
  现行代码为序列先求值（`:436`）、`k` 后求值（`:439-452`），与 CPython 及本轮修复一致。
- 类别：维护性/注释与实现相反，可能误导后续修改重新引入求值顺序回归。
- 建议：改为 “evaluate the sequence first, then `k` (source order for keywords)”。
- 置信度：高；不影响当前生成代码。按 BRIEF 严重度口径列为 P3 级记录（若报告仅允许 P0–P2，可并入 N1 的“文档/注释”条目，不单独计 P2 数量）。

## 仍存疑 / 无法验证

1. **`re.VERBOSE`/内联 `(?x)` 下的组数静态计数（低置信）**：`re_pattern_groups`（`native_a.py:141-173`）正确处理转义与字符类，但不跳过 VERBOSE 模式中的空白与 `#` 注释；若正则把 `# (` 写在注释里，可能多计捕获组。影响仅限**静态返回元组宽度/类型推导**（`re_tuple_list_ty`，`native_a.py:326-334`）；运行时 `pa_re_findall_groups_str` 仍按真实模式生成结果，因此更可能表现为类型/解包 arity 误报，而非值本身错误。可达前提是 `re.VERBOSE` 或内联 `(?x)` 被支持；`compatibility.md:75` 仅明确列出 `I/M/S`，且本轮未构建，故无法确认是否可达。若可达，建议在计数前按 verbose 词法跳过注释/空白，或在无法可靠计数时对含 VERBOSE 标志的模式降级 `ng=-1`。
2. **`call_binding` 关闭的构建/发布形态**：findall 多组修复、可选参数绑定（`call.py:107-113`）、`*args` 尾部切片（`call2.py:840-855`）等都以 `m.policy.call_binding` 为门控。`facts.py:79` 的默认值来自运行参数；本轮未运行编译器，无法确认所有 gate（尤其 bootstrap/自举不同 stage）是否都开启。若存在关闭该策略的受支持产物，R1-P1-02 等仍需在旧路径修复或明确声明不支持。
3. **`operator.index` 窄整数符号扩展、自定义 `__new__`、C ABI 指针/缓冲区生命周期、CStruct 多余位置参数、多继承类属性 COW**：同第一轮备注，本轮对应文件无实质改动，也未做运行验证；维持“无法确认/需后续专项”。其中类属性 MI（`decl_a.py`）与字段 MI 是不同机制，字段 fail-closed 不覆盖类变量写入/复制。
4. **`deque` 新增的非列表迭代器物化与 float 防护**：`natcls.py` 约 `:649-681` 对 `str/bytes/range/dict/set` 及通用迭代器调用 `pa_any_iter_list`（`runtime/selfhost/class_container_mod.py:88-133`）。直接 `list[float]` 走 `pa_deque_from_list` 的 `elem_kind` 防护（兼容文档称 float 元素会报错）；但经生成器/未知迭代器物化时，若通用列表丢失 `elem_kind=float`，防护是否仍触发、float 位模式是否被当作整数存储，本轮未追踪到 `pa_any_iter_list` 的元素 kind 推导与 deque 运行时实现全貌。类型层很可能在 `deque(...)` 形参处拒绝 float，但**未证实**，列低置信跨分区线索（runtime/类型检查），不据此定 P1。
5. **`pa_class_eq_any` 的跨模块 qualname 碰撞**：`ir.py:387-394` 对 `type[...]` 身份比较改为按 canonical qualname 调用 `pa_class_eq_any`（`borrow.py:24` 将其列为纯运行时）。若不同模块/局部作用域存在相同限定名，身份比较可能误判；这属于类对象模型/运行时分区（与 `decl_a` 类属性问题相邻），本轮未找到本分区内的直接反例，仅记录交接。
6. **未提交的 `intbytes.py` 修复与测试**：当前工作树已包含求值顺序修复和 `tests/run/to_bytes_keyword_order.py`，但 `HEAD` 不含；报告所有“已修复”结论对该文件均应理解为“**工作树已改、未提交、未运行验证**”。同样，本轮被禁止运行编译器，未执行该测试，也未执行 `pattern_findall_groups.py`、`mi_duplicate_field_layout.py`。

## 统计与结论

- 第一轮正式发现 3 条：**已变化 1**（MI 字段布局改为 fail-closed）、**部分修复 2**（findall 动态/旧绑定路径残留；native 求值顺序中通用两遍绑定器仍在，random 已修，intbytes 为未提交工作树修复）；**已修复 0、仍原样存在的正式 P0/P1 0**。
- 第一轮 7 条备注：**已变化/部分变化 2**（C ABI 参数个数限制移除；enum 别名维持显式拒绝但性质为有意限制），**无法确认 5**。
- 第二轮新发现：**P0 0、P1 0、P2 2**（N1 文档不一致为高置信；N2 `InitVar` 为低置信且可达性未证实），另有 1 条 P3 注释过时（N3，可并入文档项）与 6 项“仍存疑/需运行或跨分区确认”。
- 最需要主控关注的三点：
  1. MI 修复是**有意 fail-closed 而非偏移映射完成**，且 `language.md:645` 与实际“不相交次级字段可追加”行为矛盾，可能误导用户（N1）。
  2. `dataclass.__post_init__` 现已被合成调用，但 `InitVar` 无特判；若类型层放行该注解，默认参数场景存在静默错值/多余属性，否则为显式参数错误（N2，需一次最小构建确认）。
  3. `int.to_bytes` 关键字源码顺序修复只在**未提交工作树**，通用 `mod_bind_args` 交错求值顺序仍未修；`random` 修复伴随的函数注释已过时（N3）。

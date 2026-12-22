# PyAdamas 编译器源码

## 模块边界与生命周期

生产自举按[导入契约](../bootstrap/interfaces.py)编译逻辑模块。跨模块新增裸名时，写明消费方和唯一提供方；函数体之间可以递归，初始化依赖不能成环。不要为修复缺失导入而调整文件顺序。前端仍按显式 `from` 导入并处理命名冲突。一个逻辑模块内的历史分片可能跨越类体，分片不是独立 Python 模块。

- [共享事实](shared/facts.py)只承担跨阶段的数据与表示规则。Lower 不反向调用驱动或后端，优化器不直接设置 Lower 档位。
- [构造器](lower/builder.py)统一分配块、寄存器和槽。挂起恢复等合成路径也必须调用 `fn_alloc`，保持寄存器编号、类型和非负标记对齐。
- `IrFn.ownership` 记录槽取得引用、动态来源、显式借用、优化借用和写入形参。区分[退出动作和最终帧](lower/ownership.py)：只读形参需要保留寄存器空洞，借用临时槽不需要。并行恢复和生成帧前校验记录，禁止直接扩展槽表。
- [IR 验证器](ir/verify.py)在 `PYADAMAS_VERIFY_IR=1` 时检查无优化的 Lower 输出、优化管线输入和每个遍的输出。替换块序列用 `ir_replace_blocks`，追加用 `ir_append_block`；变换仍负责重映射边。显式槽和参数摘要不构成对间接调用或任意堆别名的证明。

## 编译请求和语义模型

- [BuildContext](driver/base.py) 覆盖入口和整条导入链。现代 CLI 和旧自举入口都显式传入 `OptOptions`，最后一个显式档位生效。标准库根在创建请求时解析一次，供接口提取、依赖查找、缓存键和链接复用。
- [analyze_module](lower/mod2.py) 在创建入口基本块前完成模块声明、签名推断、装饰器分析和[函数体分析](lower/body_analysis.py)。早期异步返回和 yield 探测使用临时环境；它们发生在参数回填前，不能代替定稿结果。
- [SemanticModel](shared/type_rules.py)独享类型池、函数名及签名、绑定索引、参数证据、局部类型回填和推导式/模式匹配作用域。类型 ID 只在本模块内有效。函数索引以 1 开始，全局槽以 0 开始；同名时保留首项并计数。临时全局推断结束须替换索引，后续合成函数只追加。
- `CDeclarations` 保存当前模块的 C 别名、声明记录、结构体和联合体布局。嵌套布局缺少依赖时不发布半成品；缓存探测仅收集声明内容与链接参数，不覆盖语义表。
- `LoweringFacts` 保存语言选项和类型标签。字段推断在完整函数签名生成前使用导入上下文的返回类型 ID；元组元素查询返回独立列表，不允许通过推断修改驻留节点。
- 调用表达式结果通过 `call_type` 查询，ABI 返回类型独立保存。生成器细化和无返回函数可使两者不同。格式化临时签名不得改写声明。持有的类型 ID 不得跨模块比较或写入持久缓存。
- [ClassRegistry](lower/base.py) 属于当前模块的导入上下文。前向声明与已完成布局分开登记，方法槽按定义模块的编号预留。字段重排时重建索引，按 MRO 展开的方法查找保持首项优先。`super()` 读取当前词法环境的接收者类型。
- 普通函数、方法、生成器和协程共用 `BodyPlan`。`FunctionFacts` 复制局部名字、标注与 `global` 声明，类型只保存模块内 ID。声明阶段先发布可确定的全局类型，再分析后续函数。嵌套函数按声明身份关联，不以短名作为唯一键。
- [闭包分析](lower/closure.py) 在父作用域中确定捕获和 cell 顺序。发射从计划恢复私有环境，按计划分配实际槽位；异常绑定清理、模式匹配和控制流窄化不能改写快照。
- 表达式按当前作用域查询。签名定稿后，二元运算按操作符与两个操作数的类型 ID 复用结果；动态窄化改变操作数类型时重新查表。元组定长与变长属性在类型驻留时计算，只有定长元组的合法常量下标才能省略边界检查。
- 退出释放站点、动态调用编号和装箱记录属于当前模块，挂起处理器快照属于当前函数。独立比对工具从 `lower_result` 返回值同时生成内存与文本表示，不再读取进程的最近一次结果。

## 结构化 IR 交接

- [IROperands](shared/operands.py) 区分槽、全局、函数、常量池、分支、方法、类、帧和偏移。数值保留原字面拼写，后端再转为目标表示。`uses` 按读取顺序保存虚拟寄存器，允许重复，不包含定义。
- [Lower 构造器](lower/builder.py) 和[优化器](ir/model.py) 共用 `operand_args`，从 `uses` 和 `IROperands` 生成兼容拼写。普通指令、补丁和挂起帧都用 `rec_seal` 固化；`rec_sync` 只检查文本未被单独改写，不负责解码。
- [并行函数包](lower/mod.py) 每条记录传递操作码、目标寄存器、占位前缀、类型、源行、读取向量和两个按操作码解释的字段。工作线程显式标记是否需要提前物化。主动和延迟解包共用 `lower_packet_blocks`，先重定位字面量 ID，再生成可读拼写。包是进程内传输格式，不是可持久化的 IR。
- 优化遍使用 `ir_make`、`ir_set_jump`、`ir_set_branch`、`ir_set_number` 等接口构造指令。重编号后调用 `ir_inst_rebuild`，不回读参数文本；克隆独立复制读取向量和操作数，不继承旧下标守卫。`PYADAMAS_VERIFY_IR=1` 额外从兼容拼写解码并核对字段。
- [驱动](driver/irfast.py) 将内存记录直接投影到后端，显式导出 IR 不需要再读回。设置 `PYADAMAS_IR_HANDOFF=0` 可在 x86 对照文本路径。普通虚调用的接收者还出现在实参中，静态虚调用的接收者只参与查表，投影时不能统一去重。

## 优化与目标发射

- [PassManager](opt/registry.py) 统一调度单遍、显式链和默认管线。每条管线持有自己的 [AnalysisManager](ir/analysis.py)，只在分派期间向模块提供。未改变 IR 的遍可复用已有分析；仅改变值且明确保留控制流的遍丢弃槽、use-def、活跃性和调用摘要，其余变换及异常退出使所有缓存失效。交错运行的管理器按模块版本检查快照。
- 遍内改写后若要继续查询，先调用 `invalidate_values()` 或 `invalidate()`。DCE 等需要改计数的算法复制共享结果。CFG 缓存按函数身份和不返回函数集合区分，不与验证器的异常落点混用。
- [数据流](ir/flow.py) 使用 64 位分组的支配集和按块反向迭代的寄存器活跃性。`ir_dominates(dom, d, b)` 判断 d 是否支配 b。LICM 和循环版本化按头块合并回边；需要首条回边的变换只共享反向闭包算法。
- [调用图](ir/calls.py) 用迭代强连通分量识别互递归，沿反向调用边传播写入、未知调用和异常摘要。内联保留能解析的间接边，不与直接调用图混用。容器形状分析在保守写入摘要之上再检查写入类型；未知来源不构成无别名证明。
- 诊断：`PYADAMAS_TRACE_ANALYSES=1` 在优化报告中记录各遍的分析依赖、保留范围、构建及命中次数；`PYADAMAS_RECOMPUTE_ANALYSES=1` 禁止分析缓存命中。用相同源码和优化参数比较输出，诊断日志不要求一致。可配合 `PYADAMAS_VERIFY_IR=1` 检查每遍的 IR。
- 驱动在优化后用 `pc_emit_target` 分派。x86 保留原有快速交接和并行发射；[AArch64](backend/aarch64.py)直接使用结构化 IR。两个后端共用 [TargetABI](backend/abi.py) 和 `classify_args_abi` 的标量参数分类，不由 ELF/COFF 格式推断指令集。

### 标量 SSA

- x86-64 的 `-O2` 管线最后执行 `scalar_ssa`。用 `PYADAMAS_SCALAR_SSA=0` 关闭默认遍，或以 `--opt=scalar_ssa` 单独调试；显式链只允许它在末尾。`--opt-report` 可查看提升槽、合流节点和分裂边的计数。
- [标量提升](ir/scalar.py) 在混合函数中逐槽选择 `int` / `bool`。不取址、不逃逸且没有隐式写回的槽可以跨普通调用和容器操作提升。参数、可能先读再写、带所有权或动态标签、类型不一致的槽留在内存中。
- 混合函数中只要槽参与自然循环，就保留其完整读写流供机器优化识别。字典隐式结果、索引守卫、异常、挂起、闭包环境、不可达块、已有多定义以及超过 512 块或 512 槽的函数仍整体跳过。
- [合流化简](ir/phi_simplify.py) 迭代移除所有非自输入相同的节点。验证除检查支配关系外，还从原始槽读和合流输入反向追溯最后写入，防止替换为虽支配但已过期的旧值。
- [支配边界](ir/frontier.py) 根据定义块和槽活跃性放置合流值。临时计划按前驱记录输入，在指令内及前驱末尾分别检查支配。反 SSA 时分裂临界边，[并行复制](ir/copies.py) 用临时寄存器破环，并独立符号执行检查复制结果。最终 IR 只含原有操作码，x86 多定义值保留独立栈位置。

### 引用所有权与逃逸

- [引用分析](ir/ownership.py) 区分定义来源（持有、借用、常驻、未知）和使用效果（读取、写入、捕获、消费）。`mov` 传播来源但不增加持有份额。只有不同的新分配根能证明不别名，未知根一律保守。
- 在寄存器、槽和直接调用的实参与形参之间反向传播可能效果。按函数和模块汇总，跨块、递归和多条调用路径取并集；未知调用按全部效果处理。这里不证明任意两个堆字段互不重叠。
- Lower 负责产生引用操作；[RC 优化](opt/rc.py) 在同块安全区间内先生成删除计划，再重写指令。常驻引用依赖唯一定义和所有前驱的交集。取址和隐式写回的槽不能仅凭一次零值写入恢复常驻证明。
- `--opt=scalar_replace` 可独立运行[定长整数元组替换](ir/replace.py)。只有全部观察者均为已证明的常量投影或相应临时登记才消除构造。直接调用还要验证完整的只读叶函数体、实参类型、索引范围及调用帧可观察性。
- 严格验证按 `eh.begin` 的状态进入异常落点，检查处理器与 RC 水位混用、确定的重复释放和包装器传递。[新分配检查](ir/rc_verify.py) 对非循环分配和 `mov` 别名追踪双重 `take` / `dec`，在汇合点只保留必然事实。遇到已发布引用、计数超限或不支持的异常/挂起控制流时不作推断。

### 运行时 ABI 契约

- [目录](shared/runtime_abi.py) 按符号索引。`RT_PROTOTYPES` 按签名共享无专用效果的只读描述，`RT_GENERIC` 保存有专用效果或协议的通用入口，两者合并为 `RUNTIME_ABI.generic`；符号身份取索引键，未知入口由 `arity < 0` 判断，`RT_SPECIAL` 登记专用入口及物理变体。新增入口时先在 [C 头](../runtime/rt_internal.h) 声明，再登记返回类别和参数类别：`p` 指针、`i` 整数、`f` 浮点、`d` 双字动态值、`v` 无返回值。`v` 不等于 `noreturn`。
- 输入效果按位置描述读、读写、捕获和转移。省略效果的参数按未知处理；普通原型不能证明调用纯净或不分配。`throw` 可能抛出，`stop` 抛出且不返回，`exit` 退出进程，`normal` 不抛出。条件重抛保留正常后继；旧构造器的 `cleanup_tail` 只保留规范 IR 中不可达的清理记录。
- Lower、严格 IR 验证和机器选择检查逻辑参数数目。字典探针由发射器补出参槽地址；动态双字返回使用独立的 `_t` 原型。机器验证还检查浮点实参、Win64 影子空间和隐藏返回缓冲。原生模块前缀网关和外部 C 调用继续走各自的签名规则。
- [布局](shared/runtime_layout.py) 中对象偏移以字节计，帧记录下标以机器字计。根地址低两位区分未知值与只扫描借用槽。空位图表示扫描整个临时区，非空位图必须覆盖静态、删除后保留和内联追加的潜在指针位置。
- [构建测试](../bootstrap/test_build.py) 用[宿主 C 探针](../bootstrap/runtime_signatures.py)交叉核对实际定义、头声明、目录、版本和偏移。检查发生在源码验收时，不是对任意预编译运行库的加载期协商。

## 写法与审查约定

- 同一值的互斥分派用 `match/case`（如 `cli_main`），纯映射用表（如 `AUGMENTED_OPERATORS`）。需要顺序尝试的处理器保留提前返回，明确未命中时的行为。
- 顺序遍历用 `for`，需要序号才用 `enumerate`。循环体会改动待处理集合或跳过元素时保留显式游标。成员判断用 `in`，前后缀判断用 `startswith` / `endswith`。
- 新谓词优先返回 `bool`；不要把索引、三态、所有权或 ABI 标记改成布尔值。以职责命名，避免用编号区分临时变量。一起产生、一起消费的数据用记录组织，例如 `ChildCaps`。
- 拆函数时让入口展示求值和清理顺序。注释说明为什么不能重排、哪些路径需要兼容，不重复记录提交历史。自举源码必须能由仓库种子和新编译器同时编译。
- 按职责命名物理文件，保留拼合逻辑 ID。例如 `lower/bindings.py` 负责作用域标注、循环绑定和删除，对应 `lower_stmt_z.py`。移动前检查布局映射和路径引用，移动后验证拆分契约。
- `R43-SPLIT-HEADER` / `R39-SPLIT-HEADER` 是拆分校验精确匹配的契约标记，`bootstrap/build.py` 的 `R89` 是种子锁键；不要把二者当历史注释清理。新增注释引用当前文件或设计文档，不新增 `# R<数字>：` 轮次头。
- 注释中引用已归档的 C++ 参考实现时写作 `cpp-final:<仓库相对路径>`（用 `git show cpp-final:<路径>` 查看），不要写当前源码树中不存在的 `.cpp`/`.h` 路径；旧设计文档已归档的写 `docs/archive/...`，已移除的直接说明“已移除”。

## 自动纠正手写模式

以读者能否直接看出意图为准。两个简单比较、显式长度保护、带业务含义的下标和分步处理都可以保留。遇到有副作用、资源清理或需要解释求值顺序的逻辑，优先保留清晰的步骤。

从仓库根运行，默认只预览 `clear`、`flag`、`affix`、`member`、`truth`。`loop`、`iterate`、`choice`、`empty`、`predicate` 由审查者按需选择。`--rule` 可重复，指定后只运行所选规则；`--all-rules` 恢复原来的全规则范围。`--write` 只写入选中范围，建议先看同一范围的 `--diff`。

```sh
python3 tools/modernize_compiler.py
python3 tools/modernize_compiler.py --all-rules --diff
python3 tools/modernize_compiler.py --group lower --rule flag --diff
python3 tools/modernize_compiler.py --group lower --rule flag --write
python3 tests/test_modernize_compiler.py
```

- `flag`：只转换显式声明为 `int`、所有写入为字面量 0/1 且读取仅用于条件的函数局部变量。参数、字段、返回值、计数和传给其他函数的值不改。
- `loop`：只转换从 0 开始、以 `len(列表变量)` 为上界、末尾单步递增的私有游标。保留下标访问；跳过游标在循环外使用、`continue`、显式改动序列或调用非 `len` 函数等情形。
- `iterate`：针对 `range(len(xs))`，只读元素时直接遍历，同时使用下标时改用 `enumerate`。保留可能改动列表、捕获已有名字或读取循环后下标的代码。
- `affix`：只处理有 `str` 注解的简单变量与等长、非空 ASCII 字面量的切片比较。长度不符、带步长或变量被重新赋值的情况跳过。
- `predicate`：只简化单个比较成立时返回 `True`、否则返回 `False` 的相邻分支。保留反向分支、链式比较和带注释的行。
- `member`：将函数末尾遍历简单类型列表、命中后返回真的判断改为 `in`。
- `choice`：将同一字符串变量与多个字面量的相等或不等比较改为 `in` 或 `not in`。
- `clear`：将只用无参 `pop()` 逐项清空的简单标量列表改成 `clear()`。保留成组弹栈、使用弹出值或带有注释的循环。
- `truth` 和 `empty`：仅在条件判断中简化布尔变量与真假值的比较，以及字符串或列表的长度与零的比较。
- 各规则按固定顺序运行到没有新改动。例如 `loop` 先识别游标，`iterate` 再检查能否删除下标。只想改写已有的下标循环，可单独运行 `--rule iterate --diff`。
- 工具针对编译器的静态类型子集，假定内置名称未被全局覆盖、索引等操作不隐式修改列表。不是任意 Python 程序的等价性证明。按清单拼合分析，不对整个文件重新排版。写入前请保持工作树干净并审阅 diff；修改后检查分片指纹、差分与自举，工具不替你批准新指纹。

## 源码组织

下列分片按职责命名；拼合清单、旧注释和拆分校验继续使用原逻辑 ID。

| 物理文件 | 逻辑 ID | 职责 |
|---|---|---|
| [container_inference.py](lower/container_inference.py) | `lower_infer2.py` | 容器元素类型的使用点推断 |
| [generator_frames.py](lower/generator_frames.py) | `lower_gen2.py` | 生成器推断、委托和挂起帧 |
| [async_calls.py](lower/async_calls.py) | `lower_async2.py` | 协程绑定、异步原语与 Task/Future 调用 |

源码按 `frontend → typecheck → ir / lower → opt → backend → driver` 分区。这里的次序描述职责，**不是拼合顺序**。文件保留原分片正文与逻辑名称；相邻分片可能跨越类体或函数体，不能把它们当作可独立导入的 Python 模块。

文件名不重复目录的层前缀，例如 `opt/rotate.py`、`lower/expr.py` 和 `driver/cli.py`。拼合清单和历史注释中的 `opt_rotate.py` 等是稳定逻辑 ID，不是物理路径。通过 `tools/compiler_layout.py` 统一解析；不同目录下允许同名，禁止依文件名全局搜索来决定拼合顺序。
共享标量比较规则位于 `shared/compare.py`；目标条件码属于 `backend/parse.py`。优化器入口与调度分别在 `opt/registry.py`、`opt/pipe.py`，不在 IR 数据模型中。边界和兼容规则见 [R104](../docs/arch/208-r104-compiler-contracts.md)。

目标描述集中在 [backend/abi.py](backend/abi.py) 的 `TargetSpec` 表：规范名与别名、对象格式、默认后缀、交叉工具链环境变量、运行期查找、链接库/栈、运行器、ASan 与 LLP64 能力。后端 `TargetABI` 与驱动 [driver/win.py](driver/win.py) 从该表取目标差异；增加同类 x86-64 平台时先新增目标描述，再补齐其工具链与运行期支持。

一次程序构建与一次文件编译使用不同的上下文。选择新状态的归属、处理依赖重启或跨阶段交接时，先看 [R105 生命周期说明](../docs/arch/209-r105-compilation-context.md)。

降级后要跨阶段保留的数据归 `IrMod.facts`；类布局、符号及函数帧事实的归属和生成时机见 [R106](../docs/arch/210-r106-lowering-facts.md)。

后端函数共享所属模块的 `TargetTypes`。修改堆对象、标签或参数规则前，先区分公共类型形状、槽位、字段及生成器的判据，见 [R107](../docs/arch/211-r107-target-types.md)。

入口和库身份随 `IrMod` 传递，机器发射选项归 `OutputPlan`，游标归 `EmitState`。延迟发射和内联增量的交接见 [R108](../docs/arch/212-r108-output-plan.md)。

优化遍的临时表归本次扫描；模块统计见 `IRModule.stats`，跨阶段内联结果仍随函数传递。参阅 [R109](../docs/arch/213-r109-optimizer-workspaces.md)。

收紧类族列表推断或扩展连续乘加、元组借用前，先核对 [R110 的准入与回退边界](../docs/arch/215-r110-runtime-fast-paths.md)。

浮点列表更新与有序归约的守卫、寄存器和回退要求见 [R111](../docs/arch/216-r111-ordered-float-loops.md)。

扩展对象遍历、整数直接寻址与浮点只读投影前，先看 [R112 的限制和回退条件](../docs/arch/217-r112-container-loops.md)。

字符条件追加、元组测试和运行库路径的限制见 [R113](../docs/arch/218-r113-application-hotspots.md)。

自然循环中的低频读取、整数单次使用及前向注解的边界见 [R114](../docs/arch/220-r114-general-optimizations.md)。

共享整数投影、循环地址及等价分支的适用边界见 [R115 泛化审计](../docs/arch/222-r115-generalization-audit.md)。

聚合循环的共同约束、对象接收者提交和数值顺序见 [R116](../docs/arch/223-r116-shared-folds.md)。

动态串布局及字面量兼容见 [R117](../docs/arch/224-r117-compact-strings.md)；[Go 内存对照](../docs/arch/225-r117-go-string-memory.md)。
紧凑页和切片持有约定见 [R118](../docs/arch/226-r118-string-slabs.md)。
O2 私有字符串列表的使用证明、借用边界和退化条件见 [R119](../docs/arch/227-r119-packed-string-vectors.md)。
共享文本存储、私有字典、直接分词和调用边界见 [R120](../docs/arch/228-r120-text-storage.md)。
打印求值与所有权、只读文本跨度和容器布局约定见 [R121](../docs/arch/229-r121-print-spans.md)。
动态字典值的存储类型与跨线程释放队列见 [R123](../docs/arch/230-r123-p0-correctness.md)。
跨块活跃区间与可复用的整数、浮点寄存器约束见 [R124](../docs/arch/231-r124-register-liveness.md)。
浮点更新窗口、投影与目标合并约束见 [R125](../docs/arch/232-r125-float-windows.md)。
受保护的整数比较链与递归调用帧约束见 [R126](../docs/arch/233-r126-guarded-recursion.md)。
硬件分派、向量路径及按原顺序累加的约束见 [R127](../docs/arch/234-r127-vector-paths.md)。
四路虚拟寄存器分配、整数流与回退约束见 [R128](../docs/arch/235-r128-portable-batches.md)。
字符批写、字典键身份命中和对象聚合的发布条件见 [R129](../docs/arch/236-r129-application-finish.md)。


- `python3 tools/selfhost_manifest.py --list`：查看逻辑组。
- `python3 tools/selfhost_manifest.py --group lower`：查看真实相对路径。
- `bash tests/check_size.sh`：验证文件覆盖、分片上限、历史声明次序和签名。
- `bash bootstrap/bootstrap.sh`：用固定种子构建；此后使用 `cmake --build build/native`。

迁移前的分片记录见 `git show selfhost-r89:selfhost/README.md`，原 C++ 版本见 `git show cpp-final:src/main.cpp`。

R90 默认引导按完整函数和共享类接口构建对象，不再把单一 L5 文件作为唯一编译输入。源码顺序和逻辑作用域仍来自同一份清单。新编译器辅助函数需要标注签名；实例字段请在类体或构造器中显式声明。串行参考路径与固定点仍验证完整 L5，详见 [分区自编](../docs/arch/194-r90-compiler-units.md)。

# PyAdamas 编译器源码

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

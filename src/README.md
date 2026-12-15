# PyAdamas 编译器源码

源码按 `frontend → typecheck → ir / lower → opt → backend → driver` 分区。这里的次序描述职责，**不是拼合顺序**。文件保留原分片正文与逻辑名称；相邻分片可能跨越类体或函数体，不能把它们当作可独立导入的 Python 模块。

文件名不重复目录的层前缀，例如 `opt/rotate.py`、`lower/expr.py` 和 `driver/cli.py`。拼合清单和历史注释中的 `opt_rotate.py` 等是稳定逻辑 ID，不是物理路径。通过 `tools/compiler_layout.py` 统一解析；不同目录下允许同名，禁止依文件名全局搜索来决定拼合顺序。
共享标量比较规则位于 `shared/compare.py`；目标条件码属于 `backend/parse.py`。优化器入口与调度分别在 `opt/registry.py`、`opt/pipe.py`，不在 IR 数据模型中。边界和兼容规则见 [R104](../docs/arch/208-r104-compiler-contracts.md)。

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

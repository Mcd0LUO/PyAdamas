# P0 专项审计：优化、IR、类型、所有权和异常控制流

> **整改记录（0.954.0）**：下文保留原始反例和审计时观察，不代表当前行为。
> [折叠](../../bootstrap/test_fold_proofs.py) 对高半区无符号转换保留运行时指令，合流多定义不发布常量。
> [异常边](../../bootstrap/test_exception_edges.py) 使用保护区入口快照；[检查器](../../bootstrap/test_checker_proofs.py) 与生产 Lower 分别验证联合成员、类层次和[可达返回](../../bootstrap/test_return_coverage.py)。
> [引用转移](../../bootstrap/test_rc_transfers.py) 区分完整与局部检查，异常及挂起边不宣称完整证明；元组池补齐索引注销。
> `__aexit__` 保留 `bool` 或 `None` 两种返回签名，已修订语言说明。

## 结论与证据边界

| 顺序 | 专项 | 结论 | 最强证据 |
|---|---|---|---|
| 1 | Opt / 数值 | 高半区 `u64 → float` 折叠发生二次舍入 | 普通源码 O2、O3 发射了相同的错误双精度位型；O0 采用另一条路径 |
| 2 | Typecheck / Lower | 联合成员未经收窄就作为 `int` 返回；含循环、异常的函数可缺失返回 | 独立检查与生产入口均接受，能在 Lower IR 和调用者中追踪到表示不一致 |
| 3 | Opt / IR | 分支合流的两个定义被误当成一个常量 | 合成 IR 在变换前后均通过验证；单独运行 `fold` 就丢失一个答案 |
| 4 | IR / 异常 | 同块异常边获得了抛出点之后的定义 | 人工反例通过含往返的验证，跨块近邻有现成负例 |
| 5 | RC / GC | 引用转移检查存在整函数跳过与分配来源差异；池化元组的索引维护不对称 | 前者有成对 IR 实验，后者是源码契约审查，不是原生故障复现 |
| 6 | 控制流 / 诊断 | 异步退出只接受 `bool` / `None`；独立 Checker 与生产入口还有局部差异 | CPython 参考、项目诊断、两种 ABI 的发射与缓存对照 |

**如何读证据。** 所有“发射”均指 CPython 加载项目分片后，通过 `pc_compile_file` 在内存生成汇编字符串；不是已安装 CLI 或原生程序实跑。所有“通过验证”均只表示当前检查器未拒绝。下面特意区分真实源码、合成 IR 和静态推断。没有汇编、链接、运行目标程序，也没有执行 Gate、ASan、Windows 本机验收或并发压力测试。

**基线。** Linux x86_64，CPython 3.14.4，HEAD `6a58d3e2` 加并行修改。按项目相对路径排序，把每个路径、零字节、文件内容、零字节连续送入 SHA-256，取前 16 个十六进制字符。以下是复核时的工作树指纹，不是提交指纹。

| 输入 | 文件数 | 指纹 |
|---|---:|---|
| `src/opt/*.py` | 28 | `6700a02c462321c4` |
| `src/ir/*.py` | 14 | `6e5eea8f7b01980b` |
| `src/typecheck/*.py` | 7 | `19215c4c2e6acef0` |
| `src/lower/*.py` | 83 | `a1f5dfa7b78a6a2b` |
| `src/backend/*.py` | 37 | `1ff4c48d3dd36ac4` |
| `src/shared/*.py` | 7 | `03a8c23fccdc2084` |
| `runtime/rt_*.[ch]` | 51 | `15b03be0c1fa1d36` |

## 1. Opt：先区分值的位型和常量事实的有效范围

### 1.1 普通源码：无符号数转换错误

```python
print(float(9223372036854776833))
```

输入为 `2**63 + 1025`。这一数量级相邻双精度数相差 2048，输入比中点高 1，必须取上邻居。核验要看位型，不应只比格式化十进制。

| 层次 | 观察 |
|---|---|
| [Lower](../../src/lower/ir.py) | `const.int -9223372036854774783 ; u64` 接 `convert ; float`。负数是原整数的有符号字表示，尚未失真 |
| [x86 O0](../../src/backend/data.py) | `emit_u64_to_f64` 对高位为 1 的输入逻辑右移一位、并入原低位，转双精度后加自身。该算法在此输入得到 `0x43e0000000000001` |
| [O2 / O3](../../src/opt/fold.py) | `const.float 9223372036854776000`，实际发出 `movabsq $0x43e0000000000000, %rax`；比正确值低一个可表示间隔 |

`opt_fold_inst` 先把负的有符号字转成 `float`，再加 `18446744073709551616.0`。第一步丢掉了输入越过中点的那一位，第二步按中点取偶。[SCCP](../../src/opt/sccp.py) 的对应分支已经因相同风险放弃折叠，但不能保护先执行的 `fold`。

**定向计数。** 对 `x = 2**63 + k, 0 ≤ k < 4096`，逐个构造 `const.int ; u64 → convert ; float`，运行真实 `fold`，读回发射的浮点常量，与 CPython `float(x)` 比较：**1022 个不一致**。对同一批输入，模型 `float((x >> 1) | (x & 1)) * 2` 为 0 个不一致。该窗口特意覆盖两个舍入边界，不是全域错误率；模型比较不等于执行了 O0 汇编。

**建议。** 先让高半区转换保留到后端。恢复折叠前，共享明确的无符号转换实现，包含逻辑右移、粘滞位和一次有效舍入；不能直接对负的有符号宿主字算术右移。回归要包含半间隔两侧、偶/奇尾数、最大 `u64`、直接字面量和运行时输入，并同时断言二进制位型。

### 1.2 合成合法 IR：最后出现的定义不是支配定义

附录的菱形图中，参数非零走左支 `%1 = 13`，否则走右支 `%1 = 29`。合流后返回 `%1 + 1`，应分别得到 14 和 30。单跑 `PassManager.run("fold")` 后两支只剩跳转，合流处变为 `const.int 30`。前后都通过 `verify_stage_ir(..., True)`。

[常量表](../../src/opt/fold.py) 的 `opt_const_table` 按块枚举覆盖同一编号，`opt_def_types` 也按编号收集。后续 `opt_fold_inst` 还能追加事实，死值删除再移除原始定义。[验证器](../../src/ir/verify.py) 要求每条到达路径有定义，并不要求全函数只定义一次。与 [Backend 评审](backend-review.md) 的同形输入分开看：本例还没开始机器发射就已出错，单修后端不够。**尚未证明普通源码自然产生这个形状。**

先在全函数统计定义次数，并同时约束初始表和增量更新；多定义值在各路径被证明相同前不得提供全局常量。测试应交换左右块物理顺序、改变一支为非恒定计算、保留两支相同值的正例。不要为方便优化，直接把允许重定义的现有 IR 改成一律拒绝。

### 1.3 循环、别名、逃逸和分析失效

- [管线](../../src/opt/pipe.py) 的实际 `opt_pipeline_plan("pipe", False)` 有 32 步，首步 `fold`，`and_chain` 后再次 `fold`，末尾才是 `arg_hoist → scalar_ssa`。`pipe3` 在首次 `inline` 后插入 `escape`。`exc_direct` 实际在计划中，不能根据槽位上的 `default-off` 推断未运行。
- [LICM](../../src/opt/licm.py) 的 `licm_may_raise` 对调用和若干转换设防；[BCE](../../src/opt/bce.py) 对直接调用检查 `shape_inert`，对 runtime 调用要求白名单和已知 ABI。前者关注能否改变异常发生时机，后者关注容器形状，两者不能互作证明。建议给空循环中可能抛出的表达式、别名修改长度后再次索引分别留对照。
- [MemorySSA](../../src/ir/memoryssa.py) 的 `mem_alias` 对动态容器等保留 May，不能把不同 vreg 当作不同对象。[DSE](../../src/opt/dse.py) 将回写槽和受保护索引作为阻断条件。应继续以“同一对象两别名、仅一支覆盖、另一支先抛出”为联合回归，而不只断言最终写入数。
- [逃逸](../../src/opt/escape.py) 会对 handler、闭包与挂起形状回退；[局部对象替换](../../src/opt/escape_local.py) 还要核对定义、环与清理。拒绝替换是正当结果。第 5 节的 O3 样本通过不代表它们实际触发了替换；另跑的逃逸单测见第 6 节。
- [PassManager](../../src/opt/registry.py) 按模块版本、变换反馈和保留 CFG 的声明处理失效；[分析管理器](../../src/ir/analysis.py) 保留 CFG 时仍清除定义、内存与活跃性信息。第 5 节比较缓存和强制重算；结果相同只排除这些输入上可见的发射分歧，不能证明所有更新都正确。

## 2. IR：异常边必须携带正确的程序点

附录第二个函数在同一基本块内执行 `eh.begin`、`1 // 0`、`%1 = 2`、`eh.end`，landing pad 返回 `%1`。异常发生在赋值之前，但验证器放行。与之对照，[已有的 test_landing_pad](../../bootstrap/test_ir_verification.py) 让定义在另一个受保护块中，能正确拒绝。差别不是有无异常处理，而是定义与 `eh.begin` 是否同块。

[verify_definitions](../../src/ir/verify.py) 把块内到终结指令前的定义汇总成一张表，再把 landing 目标加入普通后继。逆向找定义时只知道前驱块号，不知道异常离开的位置。相反，同一文件的 `verify_exception_edges` 为资源流保留了 `eh.begin` 偏移。两套算法对同一条边使用了不同状态。

**修复边界。** 统一边记录为来源块、目的块、类别、离开偏移。现有区域模型下，异常入口至少应以进入保护区时的可用定义为保守下界；要接受更精细的值，必须对所有实际可抛点取交集。补三组对照：保护区前定义可用、抛出后定义不可用、分块前后结论相同。不可把所有 `return none` 都判错，应先判断块是否可达，见第 3、5 节。

另有三个形状探针也被阶段验证接受：单操作数 `bin.add`、孤立 `eh.begin`、`return` 后引用未定义值的尾部。它们是**检查职责边界**，不是三例源码错编译。建议先给操作数数量、异常区域配对和合法不可达尾部各自建立规则；[Builder](../../src/lower/builder.py) 对 `cleanup_tail` 有显式例外，不能用简单扫描抹除。

## 3. Typecheck：独立 Checker 不是生产入口的裁判

独立路径采用裸 AST 和 [Checker](../../src/typecheck/main.py)，生产路径走 `pc_compile_file` 的语义与 Lower 检查。以下均以当前工作树重跑，两档指 x86_64 SysV O0 / O2。

| 定向输入 | 独立 Checker | 生产两档 |
|---|---|---|
| `int \| str` 形参直接返回为 `int`，或先存入 `y: int` | 接受 | 发射 |
| 形参为 A，传入无继承关系的 B，函数不读取字段 | 接受 | 发射；仅说明接受范围，不能推断字段访问的结果 |
| `for` 循环体内是唯一 `return`，或 `try` 里仅条件返回、`except` 返回 | 接受 | 发射，均有可达的 `return none` |
| 普通 `if` 只有一支返回 | 拒绝 | 拒绝 |
| `def f(x:int)->int:` 仅有 `y=x+1` | 接受 | 拒绝，指出可能缺返回值 |
| 外层循环里的嵌套函数直接 `break` | 接受 | 拒绝 `break outside loop` |
| `x:int="s"` | 拒绝 | 拒绝 |
| `f(a:int, /, **kw:int)` 接收 `f(3,a=5)` | 接受 | 发射；[关键字检查](../../src/typecheck/methods.py) 已有相应分支，旧差异本轮未复现 |

### 3.1 从联合到具体表示缺少证明

```python
def f(x:int | str)->int:
    return x
print(f("s"))
```

[兼容性说明](../reference/compatibility.md) 要求按成员检查，并说明异质联合没有通用运行时标签。[assignable](../../src/typecheck/typecheck.py) 对目标联合和来源联合都采用“有一个成员匹配”。`int | str → int` 只凭 `int` 成员就成功。两端都是联合时也不能只判断是否有交集。类到类还有无条件接受分支；若类关系未建模，应明确标为未知而不是已证明兼容。

这个问题不只在独立 Checker 中。生产 Lower 的 [coerce](../../src/lower/base_a.py) 把联合归入 unknown 域。本例实测调用者从 `const.str` 经 `pa_dyn_from_optional` 传入；被调方从 `s0:int | str` 加载 `%3` 后直接 `return %3`。调用者把结果标成 `int` 送入 `pa_print_i64`。这条路径没有把字符串转换为整数或排除字符串的指令。将返回改成 `y:int=x; return y` 则可见直接 `store.slot`。这里只断言表示与声明不一致，不猜测具体打印数字。

建议两端共享规则：对每个可能的来源成员，至少存在一个允许的目标成员；先处理已有数值提升和已证明的收窄，再独立处理显式 `unknown` 策略。不能把未知类型、已知联合、已确定的机器表示都折成同一个“允许”。单改独立 Checker 无法修复生产入口。

### 3.2 缺返回与嵌套作用域

```python
def f(x:int)->int:
    for i in range(x):
        return i
print(f(0))
```

`range(0)` 无迭代，CPython 返回 `None`。[生产预检查](../../src/lower/mod2.py) 的 `cov_missing_return` 对含 `FOR`、`TRY`、`MATCH` 等复杂结构选择跳过。另一实测输入是 `try: if x: return 1` 配 `except ValueError: return 2`，`x=0` 也自然落底。两例 [implicit_return](../../src/lower/ir.py) 均生成 `return none`，与函数的 `-> int` 不符；第一例 O0 的该返回点发出 `xorl %eax, %eax`，见 [gen_return](../../src/backend/emit.py)。这与不可达合流块包含占位返回不同。

[独立终结分析](../../src/typecheck/main.py) 的 `_Checker_terminates` 有“不确定”结果；函数检查也未隔离外层循环深度。建议用能否从入口到达正常出口判断缺返回，显式处理零次迭代、`else`、异常边和 `finally` 覆盖；进出函数时保存、重置、恢复循环上下文。两入口对同一源串分别断言诊断，避免一个入口的通过掩盖另一个入口的漏报。

## 4. RC / GC：把检查覆盖与运行时生命周期分开

### 4.1 同一转移序列，验证结论随来源变化

以一个新列表为根，对同一 vreg 连续发出两次表中调用，后接整数返回。每格均单独解析并启用往返校验，未执行这些故意不规范的序列。

| 根的产生方式 | `handler_flag` | 两次 `pa_rc_dec` | 两次 `pa_rc_temp_take` |
|---|---:|---|---|
| `list.new{}` | 0 | 报 double | 报 double |
| `list.new{}` | 1 | 放行 | 放行 |
| `call.rt pa_list_new(0,0)`，两参数使用同一零值 vreg | 0 或 1 | 放行 | 放行 |

[引用转移验证](../../src/ir/rc_verify.py) 只把非环块上的 `list.new`、`tuple.new`、`obj.new` 作为根；handler 标志、EH、setjmp、生成器操作和部分 runtime 协议会令整个函数退出这项检查。其他验证仍可能运行。[ABI](../../src/shared/runtime_abi.py) 已把 `pa_list_new` 登记为 `fresh`，[所有权分析](../../src/ir/ownership.py) 也识别为 `REF_OWNED`，但根收集没有沿用。尤其注意，`rt_tempstack.c` 的 `take` 未命中可以直接结束，重复 take 的验证诊断不等价于重复释放。

建议输出每函数的“完整检查 / 部分检查 / 跳过及原因”，分别计根数与覆盖出口。复用 `fresh` 时仍要排除已发布、未知别名和环中多次执行的同一分配点。按普通、异常、挂起三类出口分别跟踪注册、转移和清理，不能直接删掉保守回退。

### 4.2 元组池归还与索引登记不对称

[SysV](../../src/backend/func.py) 与 [Win64](../../src/backend/win64.py) 的内联整数元组路径在 `unknown_index_on` 条件下调用 `pa_tuple_inline_finish`。原运行时核心 `runtime/rt_core.c`（已退役，现见 [runtime_selfhost_core_finish.c](../../bootstrap/runtime_selfhost_core_finish.c)）由此登记 `rc_index`，但 `rc_index_put_ctx` 在索引关闭或只读时直接返回。问题范围因此限定在**确有登记且需要维护**的路径。

[RC](../../runtime/rt_rc.c) 两个 ITUPLE 快速归还分支的注释均标明没有注销；普通 untracked 列表却有 `untracked_index_del` 或转慢路径。`rt_list.c` 也存在直接串入专用池的路径。`tuple_itup_pool_put` 自身负责入池或满池释放，没有统一配对注销。这是已有注释承认的生命周期维护缺口，不是本轮观察到的错误回收或泄漏。

建议先写清索引代表“活对象”还是“池拥有的存储”。若代表活对象，逐项检查普通归还、批量归还、满池和复用；若允许池成员登记，则要证明查询方会排除非活跃成员，且最终释放前完成注销。不能只更改一个慢路径。

### 4.3 根、复活与回收顺序

[GC](../../runtime/rt_gc.c) 的分组扫描区分精确槽、临时栈、保守槽、寄存器和停放线程寄存器，收集器还调用 `pa_vt_gc_scan`；非分组分支使用 `GC_FRAMES_ALL`。`gc_begin_sweep` 对每个非标记且非永久对象先调用弱引用钩子，再调用该对象的 release；后续阶段释放对象体。这不是“全部对象的弱引用先统一失效”。RC 降至零的路径则先处理析构复活，确认最终死亡后才通知弱引用。

后续原生验收应分别覆盖：只被挂起帧持有、仅由临时栈保护、析构复活后再次失去引用、循环中带弱引用以及异常退出回收。检查对象可见性和析构次数，不用进程退出时整体清扫替代运行中验证。更多背景见 [Runtime 评审](runtime-review.md)。

## 5. 异常与控制流：先验证出口，再比较优化结果

### 5.1 早退、覆盖与挂起

- [异常 Lower](../../src/lower/exc.py) 有零成本 EH 和 setjmp 两条路径。`try: print(x)` 配 `finally: return 9`，SysV Lower 可见 `eh.begin/end` 与 landing pad，Win64 使用 setjmp。把主体改成 `return x` 后，两边均看到 setjmp。不能用一个目标的结果替代另一个目标。
- [清理栈](../../src/lower/raises.py) 内联执行 `finally` 时临时截去当前项以免重入。上述 `return x` 样例的 Win64 正常早退先 `pa_handler_discard`，再返回 9；异常分支依次 leave、accept、done，返回 9。虽然源码中有生成清理体后再 `e_jump` 的调用，[builder_record](../../src/lower/builder.py) 会忽略已终结块的新记录。实测未出现第二个有效跳转，不应据此报错。该例的 `finally.end` 虽有 `return none`，但两条路径都已返回，不等同于第 3 节的可达落底。
- [同步 with](../../src/lower/with_stmt.py) 的异常路径先获取参数，`pa_exc_accept` 后调用退出方法，按结果决定 `pa_exc_done` 还是 `pa_reraise`。文件路径关闭后直接重抛 pending 异常。不要把两套重抛操作互换。
- 生成器运行时 `runtime/rt_gen.c`（已退役，现见 [runtime_selfhost_gen_finish.c](../../bootstrap/runtime_selfhost_gen_finish.c)）对委托 `GeneratorExit` 有先关闭委托对象再继续抛出的路径；显式 close 保存处理器与异常深度，并处理清理时再次 yield 的情况。[挂起用例](../../tests/run/exc_finally_suspend.py) 要求依次看到 `1`、`caller`、`original`。这里核对了源码契约和发射，不把用例中的期望注释算成运行输出。

### 5.2 异步退出：明确拒绝，不是忽略真值后继续执行

```python
class C:
    async def __aenter__(self) -> int:
        return 0
    async def __aexit__(self, a, b, c) -> int:
        return 1

async def main() -> int:
    async with C():
        raise ValueError("boom")
    return 7
```

CPython 用 `asyncio.run(main())` 得 7；返回整数 0 时原 `ValueError` 传播。当前 SysV O0/O2 在编译上述定义时均报 `unsupported: async with method type: C`，把 `__aexit__` 的注解和值分别改为 `bool / True` 或 `None / None` 均可发射。`awith_info` 明确限制返回类型，`gen_awith_item` 仅为布尔结果建立抑制分支。不是编译成功后对整数作了错误分支。

[语言文档](../reference/language.md) 将行为描述为返回真值即可吞掉异常或取消。建议明确子集为 `bool | None` 中的两种独立签名；若要扩展，需在 await 完成后用与同步路径一致的真值规则，并验证真值计算本身抛异常时原异常的保存和替换。

### 5.3 优化与缓存对照

从现有测试直接读取下列 10 个不含顶层导入的输入，逐个在内存作为单文件编译。目录为 `tests/run/`，下列名称省略 `.py`。

```text
finally_transfer
exc_finally_flow
exc_finally_suspend
finally_except_else_exit
finally_raise_early_exit
with_suppress
with_nested
generator_throw_yield_from
generator_yield_temp_lifetime
exc_binding_cleanup
```

`x86_64-sysv`、`x86_64-win64` 各跑 O0、O2、O3，并设置 `PYADAMAS_VERIFY_IR=2`。**60 个基础组合全部发射成功**。对 O2/O3 的 40 个组合再打开 `PYADAMAS_RECOMPUTE_ANALYSES=1`，逐字符比较同一目标同一优化档的汇编，**40 对完全相同**。比较的不是 O0 与 O2 的汇编，也没有用汇编相同替代运行结果。矩阵覆盖早退、break/continue、重抛、with 嵌套与抑制、yield 与委托；未把含 asyncio 导入的整套取消用例计入。

## 6. 验证记录与复核方式

- 在项目根目录以 `python3.14 -BIS` 载入 `bootstrap`、`tools` 的 unittest。八组共 **86 项通过**：`test_ir_verification`、`test_bce_safety`、`test_memoryssa`、`test_call_effects`、`test_sccp`、`test_gvn_dse`、`test_dse_paths`、`test_semantic_facts`。另在 [逃逸测试](../../bootstrap/test_escape.py) 与 [局部逃逸测试](../../bootstrap/test_local_escape.py) 中排除方法名以 `test_real_lower_` 或 `test_pipe3_full_pipeline` 开头的临时目录集成用例，余下 **21 项通过**。合计 107 项，不是全库测试。
- `cc -std=gnu11 -O2 -Wall -Wextra -Werror -I runtime -fsyntax-only runtime/rt_{rc,gc,tempstack,gen,eh,exc}.c` 通过。只检查这些 C 翻译单元，不涉及链接或行为。
- 建议修复时先落可失败的最小测试，再用 `--case` 比较 O0/O2；逃逸、挂起额外验证 O3。修改源码后按项目规定跑分片检查，合并前执行一次 `--merge`。涉及运行时生命周期的修复另用受影响的原生案例做 ASan，不能拿本次文档审计作为验收。

### 内存复核脚本

在项目根目录用 `python3.14 -BIS -` 执行下面的代码。使用 [项目载入器](../../tools/pc_irfast_check.py) 和 [分片清单](../../tools/selfhost_manifest.py)，替换拼接缓存与汇编输出，不写入目标文件。`check(src)`、`dump(src)` 可单独用于上文样例。关键观察点：两档高位立即数、合流常量、异常边是否被拒绝、转换窗口的不一致数、引用转移判定及矩阵计数。脚本用于记录当前现象，不应把错误结果固化为正确性断言。

```python
import io, sys, os, types, contextlib
from unittest.mock import patch
sys.path.insert(0, "tools")
import pc_irfast_check as pc, selfhost_manifest as mf
pc._splice_code = lambda text: compile(text, "L5_splice.py", "exec")
ns = pc.load_ns()
class Sink(io.StringIO):
    def close(self): pass
def emit(src, level, target="x86_64-sysv"):
    b = ns["BuildContext"](ns["OptOptions"]())
    b.set_level(str(level))
    b.target, b.link_closure, b.lower.exit_elide = target, 1, True
    b.verify_ir, b.parallel_lower, b.handoff = True, False, 1
    b.print_opt_summary = False
    ctx = ns["ModuleContext"](b, "")
    output = Sink()
    def sink(path, mode):
        assert (path,mode) == ("out.s","w")
        return output
    with patch.dict(ns, {"read_source": lambda path: src, "open": sink,
                         "pc_worker_count": lambda *a: 1}):
        assert ns["pc_compile_file"](ctx, "input.py", "out.s", False) == 0
    return output.getvalue()
def dump(src, win=False):
    node = ns["parse_source"](src)
    ns["desugar_module"](node, 0, "input.py")
    opts = ns["LowerOptions"](); opts.win64 = int(win); opts.exit_elide = True
    with patch.dict(ns, {"read_source": lambda path: src}):
        return ns["dump_ir"](ns["lower_result"](node, "input.py", opts))

parser = types.ModuleType("parser")
for k in "Lexer Parser Node Group Tok ArgRec".split(): setattr(parser, k, ns[k])
scope = {"__name__":"audit"}
with patch.dict(sys.modules, {"parser":parser}):
    exec(mf.group_text("typecheck", cut_main=True, standalone=False), scope)
def check(src):
    ck = scope["Checker"]("input.py")
    try: ck.check_module(ns["parse_source"](src))
    except ValueError as e:
        if not ck.err_seen: raise
    return ck.err_msg if ck.err_seen else "ok"

print(ns["opt_pipeline_plan"]("pipe",False))
for l in (0,2,3):
    asm = emit("print(float(9223372036854776833))\n", l)
    print(l,[s.strip() for s in asm.splitlines() if "cvtsi2sd" in s or "0x43e" in s or "const.float" in s])
def module(body, ret="int"):
    text = "; globals: 0\n\nfunc f0 probe(s0:int) -> " + ret + " {\n  slots: s0=int\n" + body + "\n}\n\n"
    m = ns["ir_parse_text"](text)
    ns["verify_stage_ir"](m, "audit", True)
    return m
def fold(m):
    ns["PassManager"](m).run("fold")
    ns["verify_stage_ir"](m, "after", True)
    return ns["ir_emit_text"](m)
print(fold(module("""bb0 (entry):
  %0 = load.slot s0  ; int
  branch %0, bb1, bb2
bb1 (left):
  %1 = const.int 13  ; int
  jump bb3
bb2 (right):
  %1 = const.int 29  ; int
  jump bb3
bb3 (join):
  %2 = const.int 1  ; int
  %3 = bin.add %1, %2  ; int
  return %3""")))
module("""bb0 (entry):
  %0 = const.int 1  ; int
  %2 = const.int 0  ; int
  eh.begin
  %3 = bin.floordiv %0, %2  ; int
  %1 = const.int 2  ; int
  eh.end
  return %1
bb1 (land):
  eh.landing.pad
  return %1""")
print("EH accepted")
bad = sticky = 0
for k in range(4096):
    x = (1 << 63) + k
    body = f"bb0 (entry):\n  %0 = const.int {x-(1<<64)}  ; u64\n  %1 = convert %0  ; float\n  return %1"
    out = fold(module(body, "float"))
    got = float(out.split("const.float ")[1].split()[0])
    bad += got != float(x)
    sticky += float((x >> 1) | (x & 1)) * 2 != float(x)
print(bad, sticky)

for alloc in ("list.new{}", "call.rt pa_list_new(%1, %1)"):
    for op in ("pa_rc_dec", "pa_rc_temp_take"):
        for flag in (0,1):
            body = "bb0 (entry):\n  %1 = const.int 0  ; int\n  %0 = " + alloc + "  ; list[int]\n"
            body += ("  _ = call.rt " + op + "(%0)\n") * 2 + "  return %1"
            m = ns["ir_parse_text"]("; globals: 0\n\nfunc f0 probe() -> int {\n  slots:\n" + body + "\n}\n\n")
            m.funcs[0].handler_flag = flag
            try: ns["verify_stage_ir"](m, "audit", True); print(alloc, op, flag, "accepted")
            except ValueError as e: print(alloc, op, flag, e)

from collections import Counter
counts=Counter()
for path in ["tests/run/finally_transfer.py","tests/run/exc_finally_flow.py","tests/run/exc_finally_suspend.py","tests/run/finally_except_else_exit.py","tests/run/finally_raise_early_exit.py","tests/run/with_suppress.py","tests/run/with_nested.py","tests/run/generator_throw_yield_from.py","tests/run/generator_yield_temp_lifetime.py","tests/run/exc_binding_cleanup.py"]:
    src=ns["read_source"](path)
    for target in ("x86_64-sysv","x86_64-win64"):
        for level in (0,2,3):
            try:
                with patch.dict(os.environ, {"PYADAMAS_VERIFY_IR":"2","PYADAMAS_RECOMPUTE_ANALYSES":"0"}): a=emit(src,level,target)
                counts["emit"]+=1
                if level:
                    with patch.dict(os.environ, {"PYADAMAS_VERIFY_IR":"2","PYADAMAS_RECOMPUTE_ANALYSES":"1"}): b=emit(src,level,target)
                    counts["same" if a==b else "different"]+=1
            except Exception as e:counts["error"]+=1;print(path[10:],target[7:],level,str(e)[:86])
print(counts)
```

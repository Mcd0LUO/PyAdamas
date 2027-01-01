# 08 优化器 A（第二轮）

## 覆盖范围

- 基线：`HEAD = 8aecaa18`；审计时 `git status --short -- src/opt` 为空，因此本轮没有未提交的 `src/opt` 改动。
- `5d4bc06f..HEAD` 中本分区实际改动 4 个文件：
  - `src/opt/cse.py`（`e70c6ce8`）：写回槽失效。
  - `src/opt/gpromote.py`（`9aa509dd`、`8aecaa18`）：循环非普通终结符放弃提升、模块级取址全局放弃提升。
  - `src/opt/licm.py`（`e70c6ce8`）：识别 `rw_slot` 写回。
  - `src/opt/vbounds.py`（`f0fccb23`）：同时拒绝 `index.set` 与 `index.set.unchecked`。
- 其余 13 个第一轮覆盖文件在该区间无改动：`and_chain.py`、`arg.py`、`bce.py`、`dse.py`、`exc.py`、`fold.py`、`gvn.py`、`ifconv.py`、`jump.py`、`parity.py`、`rotate.py`、`sccp.py`、`selfun.py`。本轮依据第一轮结论做了针对性调用链与当前 pass 顺序复核，未发现新的已确认差异触发点。
- 为核对写回协议、pass 顺序、IR 元数据和异常 lowering，另只读查阅：
  `src/opt/pipe.py`、`src/opt/dict.py`、`src/opt/arg.py`、`src/ir/model.py`、`src/ir/analysis.py`、`src/ir/memoryssa.py`、`src/lower/ir.py`、`src/lower/raises.py`、`src/lower/sets.py`、`src/shared/runtime_abi.py`。
- 运行的轻量脚本：
  - `docs/audit/round-2/scripts/08-opt-a/verify_cpython_loop_exits.py`
  - 用途：固定提前 `return`、`break`、正常退出、捕获异常以及字典 `contains+get` 循环的 CPython 语义。
  - 结果：5 个用例全部通过；关键输出为提前返回时 `result=2, g=2`，异常后 `g=2`，字典循环求和为 `30`。
  - 另用本机 CPython 直接执行新增回归测试 `tests/run/global_loop_early_return.py`，输出：
    ```text
    2
    2
    ```
  - 这些只验证 CPython 语言语义和测试脚本本身；按约束未编译或运行 PyAdamas 二进制。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| F1 | P0 | `gpromote` 不处理循环内提前 `return`，全局写回被跳过 | **已修复（静态核实；端到端编译运行未做）** | 逃逸终结符扫描 `src/opt/gpromote.py:230-242`；循环出口数检查后的拒绝逻辑 `:423-429`；唯一出口写回 `:588-611`；函数级 EH 放弃 `:342-343`；非入口函数调用/异常操作放弃 `:497-527`；回归测试 `tests/run/global_loop_early_return.py:1-37` | 静态 CFG/写回路径核对；CPython 语义脚本和现有测试的 CPython 执行 | `exitb` 本身的 `return` 仍会先执行前置写回；`break` 的汇聚块由循环体可达性遍历纳入，普通 `jump/branch` 仍走唯一出口边计数。`continue` 是回边/分支，不需要写回。生成器 `yield/await/rethrow/done` 等非普通终结符现在统一 fail-closed，可能少优化但不会跳过写回。显式 `raise` 经 `pa_raise_value` 等 runtime call 下降（`src/lower/raises.py:569-570`），非入口函数会被调用检查拒绝；带 `try/except/finally` 的函数整体因 EH marker 放弃。入口 `__pa_main` 未捕获异常的“调用方继续观察全局”场景未做运行验证，但按当前运行时模型通常是进程终止；这是残余运行时确认项，不是已发现的新错误。 |
| F2 | P2 | LICM 未把 `call.rt.rw_slot` 视为局部槽写入，显式 `dict_tryget,licm` 顺序可能提升陈旧加载 | **已修复（针对当前 `rw_slot` 写回契约）** | LICM 扫描写槽 `src/opt/licm.py:305-314`；字典融合设置隐藏槽和元数据 `src/opt/dict.py:405-412`；写回 runtime ABI `src/shared/runtime_abi.py:258-261`；`arg` 的通用 writeback 保守处理 `src/opt/arg.py:184-189`；当前默认顺序 `src/opt/pipe.py:18,23,26,31` | 静态数据流核对；CPython 固定字典循环期望结果 `30` | 默认流水线中 LICM 位于 `dict_tryget` 之前，因此原报告的显式逆序触发条件仍不是默认 `-O2` 路径。修复后，即使显式先字典融合后 LICM，`rw_slot` 也会阻止该槽加载提升。当前只有两个 `writeback` runtime entry；通用 ABI 协议未被 LICM/CSE 直接消费的低置信契约残留见“仍存疑”。 |
| R1 | 第一轮备注（原潜在 P2） | CSE 只在直接 `store.slot` 时失效槽状态，未处理 `rw_slot` | **已修复（防御性加固）** | `src/opt/cse.py:582-589`；槽状态批量失效实现 `:360-374` | 静态核对；CPython 不涉及该优化器内部状态 | 现在在处理普通 `store.slot` 前，对任意 `ins.rw_slot >= 0` 的指令调用 `cse_state_kill`，会移除依赖该槽的既有 CSE 表达式。默认顺序下 CSE 位于字典融合之后（`src/opt/pipe.py:26,31`），因此即使后续普通存储形态变化，也不再只依赖“隐藏槽后必有一次直接存储”的巧合。 |
| R2 | 第一轮备注（依赖 pass 顺序的潜在 P2） | VBounds 只拒绝已检查的 `index.set`，显式 `ilv,vbounds` 逆序可能漏掉 `index.set.unchecked` | **已修复（防御性加固；未新增专门回归测试）** | `src/opt/vbounds.py:48-66`，关键条件为 `:61-63`；默认顺序 VBounds 先于 ILV：`src/opt/pipe.py:28,35` | 静态 pass 顺序和循环写入前提核对 | 现在无论 `index.set` 还是 `index.set.unchecked`，只要出现在 VBounds 分析的循环体中就放弃该循环的边界版本化。该变化是 fail-closed，不会产生错误边界消除；代价是逆序或未来无检查集合写入路径下可能少优化。未找到对应的新自动化测试，测试覆盖仍可加强，但不影响当前默认顺序的正确性判断。 |

### 第一轮其他保守性结论

- `fold.py`、`sccp.py`、`bce.py`、`gvn.py`、`dse.py`、`ifconv.py`、`selfun.py`、`parity.py`、`rotate.py`、`jump.py`、`exc.py` 等文件在本区间无差异。本轮未找到能推翻第一轮“整数溢出/NaN/除零、副作用、别名、异常和循环形状均有保守回退”结论的新具体构造。
- 第一轮提到的默认 pass 顺序目前仍为：`licm` 在 `:18`，第一次 `dict_tryget` 在 `:23`，`gpromote` 在 `:25`，第二次 `dict_tryget` 在 `:26`，`vbounds` 在 `:28`，`ilv` 与 `bce` 在 `:35-36`，CSE 在 `:31`。因此“默认顺序不可达、显式顺序才可达”的范围判断没有因提交而改变；变化的是显式顺序下的写槽和集合写入防护。

## 第二轮新发现

**未发现可确认的 P0/P1/P2 新缺陷。**

本轮改动均为正确性方向上的保守加固，没有观察到放宽前提、错误删除检查或新增越界/别名合并的代码路径：

1. `gpromote` 的新扫描会把循环体内的 `return`、`gen.yield`、`gen.await`、`gen.rethrow`、`gen.done` 等非普通终结符视为逃逸并放弃提升（`src/opt/gpromote.py:230-242`）。这可能降低含生成器、异步状态机或异常式退出循环的优化收益，但不会漏写全局。
2. `gp_addr_taken_globals()` 按模块扫描任意 `global.addr`，并在模块级 pass 中向所有函数传入同一集合（`src/opt/gpromote.py:305-329,620-633`）。这是对“全局地址可能被指针写/间接调用别名”的保守拒绝；只有模块内确实取址的标量全局会被停止提升，未发现错误允许别名写的路径。
3. LICM、CSE、VBounds 的修改均扩大了失效/放弃条件，不会主动产生新的错误值。VBounds 放弃 `index.set.unchecked` 也可能减少显式逆序 pass 链中的优化机会，属于预期的 fail-closed 行为。

## 仍存疑 / 无法验证

- **端到端编译器行为未验证**：按第二轮约束没有构建、编译 `pyadamas`、运行生成二进制或完整语料。上述“修复正确”是当前 IR、CFG、pass 顺序和 lowering 的静态结论；实际机器码、寄存器分配、运行时异常展开和最终输出仍需在允许构建的环境中用最小用例确认。
- **`rw_slot` 不进入文本 IR**：`IRInst.rw_slot` 注释明确为 “absent from text IR”（`src/ir/model.py:104`）。正常单次内存 pass 流水线会保留该元数据；但如果未来支持“字典融合后序列化 IR、再由另一进程加载并运行 LICM/CSE”的文本 IR 工作流，且没有通过后续形状分析恢复写回槽，LICM/CSE 的新检查可能重新看不到写回。当前默认编译路径未证实存在这种跨进程文本 IR pass 链；这是低置信契约脆弱性，不是本轮可触发的新 P2。
- **通用 writeback ABI 未被 LICM/CSE 直接消费**：`src/opt/arg.py:184-189` 会依据 `runtime_abi.protocol == "writeback"` 保守标记全部局部槽，而 LICM/CSE 当前只检查 `ins.rw_slot`。当前 ABI 中仅 `pa_dict_try_get`、`pa_dict_try_get_str` 为 writeback（`src/shared/runtime_abi.py:260-261`），且字典融合路径会设置 `rw_slot`（`src/opt/dict.py:405-412`）。另一处 `dict.setdefault` lowering 虽未设置该字段，但命中/未命中分支中的默认值直接 `store.slot` 到输出槽（`src/lower/sets.py:705-718`），LICM 的循环体写槽扫描仍会看到该直接存储；CSE 又主要是块内状态。因此没有确认当前错误样本，但若未来新增无直接存储、依赖文本序列化或隐式输出指针的 writeback runtime entry，建议让 LICM/CSE 复用 `runtime_abi` 协议或 MemorySSA 调用效应，而不是只依赖 `rw_slot`。
- **入口函数跨运行时捕获异常的边界**：`__pa_main` 未捕获异常时是否一定不被外层 Python/宿主继续观察，需要运行时入口和异常传播实现的端到端测试；当前静态代码只证明函数内有 EH 或非入口调用/异常操作时会放弃提升。
- **VBounds 逆序回归测试缺失**：现有新增测试主要覆盖 `gpromote` 提前返回；未发现专门的 `ilv,vbounds` 或 `index.set.unchecked` 循环测试。建议后续在允许测试运行的环境补充显式 pass 链和“集合写入后边界读取”的最小语义用例。

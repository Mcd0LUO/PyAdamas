# 11 backend-o2（O2 优化与寄存器分配，第二轮）

审计日期：2027-01-01。基线 `5d4bc06f`，当前 HEAD `8aecaa18`，并以工作树磁盘内容为准。本轮只读审计；未构建、未运行 PyAdamas 生成二进制，未修改源码、测试或仓库状态。

## 覆盖范围

- 本轮核对的 15 个文件：`src/backend/o2.py`、`o2a.py`、`o2_append.py`、`o2_devirt.py`、`o2_fpslot.py`、`o2_fpwin.py`、`o2_idx.py`、`o2_idx_tail.py`、`o2_layout.py`、`o2_pin.py`、`o2_ra.py`、`o2_ra2.py`、`o2_vec.py`、`o2_vec2.py`、`o2_vec3.py`。
- 自 `5d4bc06f` 以来，本分区只有两个提交实际修改上述文件：
  - `e70c6ce8`：修复 O2 list 下标赋值的增量 GC 写屏障，改动 `o2_idx.py`、`o2_idx_tail.py`。
  - `f0fccb23`：修复异常 handler 深度的 CFG 传播，改动 `o2_fpslot.py`。
  - `src/backend/analysis.py` 的整数槽 handler hazard 工作列表也已在当前树中；`git log` 显示其在 `e70c6ce8`/`8aecaa18` 区间被触及。
- `git status --short -- src/backend` 仅显示未提交修改 `src/backend/parse.py`；**没有未提交的 `o2*.py` 改动**。`parse.py` 不在本轮指定的 15 个文件内，未展开。
- 为确认跨模块契约，只读复查了 `src/lower/ir.py`、`src/lower/expr_gen.py`、`src/lower/exc.py`、`src/lower/raises.py`、`src/backend/func.py`、`src/backend/emit.py`、`src/backend/function_body.py`、`src/backend/machine_frame.py`、`src/shared/facts.py`、`runtime/rt_gc.c`、`runtime/rt_rc.c`、`runtime/rt_api_memory.h`、`runtime/selfhost/list_core_mod.py`、`runtime/selfhost/dict_mod.py`、`runtime/selfhost/class_mod.py`。
- 第一轮后半段未逐行覆盖的 `o2_devirt.py` list fold、`o2_vec2.py` 字符串/流模板、`o2_layout.py` 块排序后半，本轮没有新提交改动；仅复查了主守卫和关键 IR 形状，未完成全量逐行证明。

### 轻量脚本

- 脚本：`docs/audit/round-2/scripts/11-backend-o2/verify_round2_o2.py`。
- 用途：只读取源码文本，检查两个 list 赋值 emitter 的 GC 门控与直接写/慢路径顺序、运行时 barrier、XMM 保存缺失、CFG handler 工作列表，并使用 CPython 3.13.16 做 i64 回绕和负索引归一化的独立算术对照。
- 运行结果（退出码 0）摘要：

```text
[PASS] SysV list[index]=heap gate: gate=592, first_direct_store=616, slow_label=642
[PASS] Win64 list[index]=heap gate: gate=60, first_direct_store=84, slow_label=110
[PASS] list runtime insertion barrier: barrier_call=57, set_entry=380
[PASS] C barrier is active only in incremental marking: definition=569
[PASS] FP_SLOT_REGS = xmm8..xmm15
[PASS] SysV prologue has no xmm save/restore: xorpd=168
[PASS] SysV epilogue has no xmm restore: epilogue_start=102
[PASS] modern frame handler depth uses CFG worklist: seen_depth=831
[PASS] ordinary i64 arithmetic overflow is documented wrap behavior: line=234
(9223372036854775807 + 1) mod 2^64 = 9223372036854775808
(-9223372036854775808 + -1) mod 2^64 = 9223372036854775807
INT64_MIN + 10 normalized unsigned=9223372036854775818; out_of_range=True
```

脚本不 import 编译产物，也不能证明生成机器码的运行时 GC 时序正确。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| 1 | P1 | O2 内联 `list[i] = 堆对象` 漏增量 GC 写屏障 | **已修复（静态核实）** | SysV：`src/backend/o2_idx.py:591-595` 在 `hk==1/2` 时读 `pa_gc_incr_mark_fast(%rip)`，非零跳 `slow`；直接数据槽写在 `612-616`，慢路径 `pa_list_set` 在 `642-646`。Win64：`src/backend/o2_idx_tail.py:59-64`、`80-84`、`110-113`。运行时：`runtime/selfhost/list_core_mod.py:55-58`、`380-394`；`runtime/rt_gc.c:569-576`；`runtime/rt_api_memory.h:133-142` | 只读文本/脚本；未做 GC 压力、ASan 或生成二进制运行 | 门控位于直接写和旧值释放之前。SysV 门控是内存操作数比较而非函数调用，因此不会破坏 `%rdi`/`%rsi`；Win64 同样不调用函数，`%rcx`/`%rdx` 在跳慢路径时仍为 list/index。`pa_list_set` 入口先做插入 barrier，且内部处理索引、kind、位图和旧值释放。标量 `int/float`（`hk==0/4`）不需要堆引用 barrier。该修复采用“增量模式开启时保守走运行时 setter”的策略；标记空闲期也可能有性能回退，但不影响正确性。 |
| 2 | P2 | SysV 浮点提升使用 `xmm8-xmm15`，prologue/epilogue 未保存恢复 | **仍存在（中置信，未端到端实测）** | 寄存器池：`src/backend/o2_fpslot.py:5-9`；整数 RA2 浮点池：`src/backend/o2_ra2.py:4-5`。prologue 只 `xorpd` 清零：`src/backend/function_body.py:140-151`、`168-170`；epilogue 仅 `popq` GPR：`src/backend/emit.py:102-127`。帧大小仅按 GPR 保存字数：`src/backend/machine_frame.py:8-16`。运行时把 `xmm6-xmm15` 作为 vthread 上下文保存：`runtime/rt_vthread_switch.c`（第一轮记录的 `19`、`45-47`、`68-70` 行）。误导性注释仍在：`src/backend/func.py:420` | 静态调用约定核对 + 文本脚本；未编译 C 回调样例 | 生成函数之间的调用点仍按活跃浮点掩码 spill/reload；`o2_fpslot.py` 的 `fpslot_call_mask`/`emit_fp_homes` 与 `fpslot_preserved_by_index` 可覆盖编译器内部调用。残余风险集中在 C 运行时/外部函数指针回调：C 调用者把活跃 double 放在 callee-saved `xmm8-xmm15`，而编译函数提升浮点槽并在返回前覆写。建议的独立 C 触发形状（本轮未编译）：C 侧在调用回调前把活 double 放入 `xmm12`，Python 回调使用至少 5 个可提升的 float 局部变量并在返回前保留其值，C 调用后读取该寄存器。当前缺少 cffi/C 扩展真实回调复现，因此不能把它升级为已观测崩溃。 |
| 3 | 待验证线索 | 异常 handler hazard 依赖线性块序，异常边可能未进入活跃分析 | **部分修复（默认 modern frame 已改为 CFG；legacy/seed 路径仍保留线性扫描）** | modern 整数 hazard：`src/backend/analysis.py:825-882`，worklist 与 `seen_depth` 在 `831-865`。modern 浮点 hazard：`src/backend/o2_fpslot.py:67-104`。legacy 线性实现：`src/backend/analysis.py:825-827` 调用 `o2_ra2.py:30-70`；`o2_fpslot.py:105-124` 也保留旧算法。策略开关：`src/shared/facts.py:71-89`，`modern_frames = not seed_format`。异常分支和 leave：`src/lower/exc.py:223-235`、`src/lower/raises.py:43-61`。块重排对 EH 函数保守放弃：`src/backend/o2_layout.py:636-643`。回归用例：`tests/run/handler_loop_carried_slot.py` | 静态 CFG/IR 形状核对；未运行测试二进制 | 当前普通构建（`modern_frames=True`）从块 0 沿 `jump`/`branch` 的两个目标传播 handler 深度；`setjmp` 的正常块和 landing 块均为 branch 后继，正常路径与异常 landing 都生成 `pa_handler_leave`。因此第一轮担心的普通 try/循环形状已有显式修复和回归脚本。残余：(a) 显式 `--seed-format`/canonical 序列化仍走旧块序算法；(b) 工作列表只处理块尾 `jump`/`branch`，没有单独处理无 terminator 的隐式 fallthrough 或非标准异常边，当前 lower 生成的块通常有 terminator，但未形式化证明所有 IR 构造都满足；(c) 深度在 `o2_fpslot.py:90-91`、`analysis.py:851-852` 被截断为 16。CPython 3.13 实测允许 17 层嵌套 try（40 层才报 “too many statically nested blocks”）。若同一基本块能连续执行超过截断值对应的多个 leave，理论上可能提前把后继标记为非 handler；但当前 lower 通常在每个 try 退出后立即 branch/跳转，未构造出“单块连续 leave 多个 handler 且后继仍在保护区”的具体 IR/源码触发，故仅列低置信残余。 |
| 4 | 待验证线索 | 整数向量累加/点乘溢出是否漏检查 | **仍存在，但按当前文档属于有意的 i64 回绕语义，不作为向量优化缺陷** | `docs/reference/compatibility.md:21` 明确普通 `int` 为 int64、溢出回绕是性能语义；`232-235` 附近有专门说明。标量加/乘发射为 `addq`/`imulq`：`src/backend/emit_alu.py:736-741`；向量路径的 `paddq` 等同样按模 `2^64` 运算（第一轮记录的 `o2_vec*.py` 行号本轮未逐行重扫）。 | 文档 + 静态指令核对 + CPython 算术脚本 | 脚本验证 `INT64_MAX+1` 与 `INT64_MIN-1` 的低 64 位结果。向量归约与标量按相同模数计算；模运算下结合律可保证最终低 64 位一致。只有期望 Python 任意精度提升、或依赖溢出 panic 的程序才会观察到差异；当前语言契约不提供该保证。 |
| 5 | 待验证线索 | `bytes` 下标在 O2 直接 `fail()` | **无法确认（主 lower 路径静态看不可达；未穷尽所有 IR 生成器）** | O2 防御性 fail：`src/backend/o2_idx.py:457-465`。正常 bytes 下标 lower 为 `pa_bytes_at`：`src/lower/expr_gen.py:240-250`。 | 静态调用链核对；未做非规范 IR 构造或测试运行 | 对普通源码中静态 `bytes` 下标，lower 已生成 runtime call，不会留下 `index.get` 给 O2。仍不能排除手写/早期 IR、动态类型降级或其他 shard 生成路径绕过该 lower；若可达，行为是编译失败而非错误值。建议后续由 IR/测试分区确认是否可删除或改为 runtime slow path。 |
| 6 | 待验证线索 | `o2_devirt.py` 后半 list fold 的 RC/权重/异常交互未逐行验证 | **无法确认；主去虚化守卫未发现新的误去虚化证据** | 类索引/MRO 与叶子条件：`o2_devirt.py` 前半（第一轮记录 `45-133`）。精确 vtable 比较、不匹配回退原始间接调用：`o2_devirt.py:179-241`、`280-330`。 | 静态复查主守卫；未逐行审计 `dv_try_list_fold` 后半 | 动态子类、鸭子类型、非预期 vtable 函数指针均会落到 `gen_vcall` 或 `pa_vcall_*`；字段偏移、单块/无调用/无 EH 等前置条件仍在。但 list fold 的 RC 计数、权重上界、异常/生成器交互本轮没有新的逐行证据，不能宣称已闭合。自 `5d4bc06f` 以来该文件无提交改动。 |

### 第一轮复核统计

- 按 6 条复核项：**已修复 1、部分修复 1、仍存在 2（其中 1 条是有意的 i64 回绕语义）、已变化 0、无法确认 2**。
- 若只统计第一轮正式 P0/P1/P2：P1 已修复 1；P2 仍存在 1。

## 第二轮新发现

### [P2 候选 / 跨分区，低置信] 静态对象字段与已知全局堆引用写入缺少显式插入屏障

- **位置（不在本轮 15 个 `o2*.py` 内，转交 lower/GC 分区核实）**：
  - 字段写入的 RC 顺序：`src/lower/ir.py:502-518`。
  - 已知全局写入：`src/lower/ir.py:569-579`；未知全局/源类型保留路径：`535-566`。
  - 原始全局存储 IR：`src/lower/ir.py:698-699`。
  - 后端字段裸写：`src/backend/func.py:270-291`；全局裸写：`src/backend/func.py:600-602`。
  - 对照的动态字典属性路径：`runtime/selfhost/class_mod.py:428-439` 调用 `pa_dict_set`，而 `runtime/selfhost/dict_mod.py:1036-1038` 对 key/value 执行 `_gc_insert_barrier`。
  - list 修复后的运行时屏障：`runtime/selfhost/list_core_mod.py:380-394`；C 侧屏障仅在增量标记状态激活：`runtime/rt_gc.c:569-576`。

- **类别**：RC-GC / 内存安全（潜在增量标记漏标、UAF），但当前证据不足以确认必然崩溃。

- **证据**：静态字段/全局写入的典型生成顺序是

  ```python
  if is_heap(...):
      if fresh_take(v) == 1:
          rc_temp_take(v)
      else:
          rc_inc(v)
  old = e_field_get(obj, off, ty)
  e_field_set(obj, off, v)   # 后端最终是 movq %rcx, off(%rax)
  rc_dec(old)
  ```

  即只做新值 RC 增加、旧值 RC 释放和裸存储，没有与 list 快路径一致的 `pa_gc_incr_mark_fast`/`pa_gc_write_barrier` 门控。`pa_rc_inc_fast` 本身不检查 GC phase（`runtime/rt_api_memory.h:153-172`）；旧值释放进入 GC phase 后走 `gc_phase_dec`/删除屏障（`runtime/rt_rc.c:124-131`），但删除屏障主要处理被移除的旧引用，不直接标记新写入的对象。

  可能的错误构造是：启用增量/并发标记后，父对象已被标记为黑色；新子对象在标记开始前已分配但仍为白色，且除即将写入的字段外没有其他精确根；字段覆盖发生在父对象扫描之后、本轮 sweep 之前；旧引用的 RC 释放触发标记推进，但新子对象未进入写屏障缓冲。若 sweep 不因其 RC 计数而保留，后续字段访问可能得到已释放内存。对应 Python 形状可写为：

  ```python
  class Node:
      __slots__ = ("next",)

  class Holder:
      __slots__ = ("child",)

  h = Holder()
  # 由 GC 压力/测试钩子使 h 先完成标记并进入黑色状态
  child = Node()
  h.child = child
  # 继续制造分配、触发增量标记完成与回收，再读取 h.child
  ```

  这只是静态时序构造；本轮没有 GC 测试钩子、ASan 或生成二进制，**未观测到 UAF/错误结果**。

- **重要缓解因素（降低置信度）**：
  1. 默认配置下增量标记开关可能关闭；`runtime/rt_gc.c:355-388` 附近显示需要 `PYADAMAS_GC_STRATEGY=incr` 或显式环境变量才启用。
  2. major GC 开始时扫描全局、异常保存、临时栈、精确帧槽、寄存器和 vthread 上下文（`runtime/rt_gc.c:890-900`、`717-731`）；当前写入前的临时值或参数可能仍由精确帧/临时根覆盖。
  3. 标记期间新分配对象不在本轮 major 快照集合中，`gc_alloc_black` 注释明确“stay live outside this cycle and rely on RC”（`runtime/rt_gc.c:552-556`）。
  4. 旧字段释放的 RC 慢路径、临时对象所有权转移和 `pa_rc_temp` 机制可能使常见“新对象当轮写入”场景不满足回收条件。
  5. 已有 `tests/run/gc_incremental_midwrite.py` 覆盖 `n.ref = target` 的字段写形状，但它没有强制精确标记相位，也没有 ASan/UAF 断言，不能证明屏障缺失无害；同时该用例中的 `target` 还由 list 持有，可能在父对象扫描时已被追踪。
  6. `gc_sweep_major` 的白对象释放循环没有显式再次检查 `h->rc`（`runtime/rt_gc.c:645-655`），但这是否会在 RC 仍为 1 时释放，取决于 RC 模式、GC 阶段和 `pa_rc_release_of` 的语义；本轮未完成该运行时状态机证明。

- **影响**：在特定 GC 相位、对象年龄、RC 所有权转移和根扫描时机同时成立时，可能出现增量标记漏标、提前回收、UAF 或堆破坏；也可能因上述根/世代/RC 机制而实际不可达。当前不能把它写成已证实 P1。

- **修复建议（若 GC/RC 分区确认存在缺口）**：与 list 一致，在增量标记启用时让堆字段/unknown 字段和已知堆全局写入走带插入屏障的 runtime setter，或在新值 `rc_inc` 后、裸写和旧值 `rc_dec` 前调用 `pa_gc_insert_barrier(v)`。对 `fresh_take` 的临时所有权转移路径，应先确认 `pa_rc_temp`/GC 根是否已提供等价保护，避免重复屏障和额外性能开销。建议补确定性增量标记相位 + GC 压力 + ASan/延迟释放回归，而不是只依赖普通功能测试。

- **置信度**：**低到中**。“没有字段/全局插入屏障、而动态字典和 list 有屏障”是静态确定的；但“存在可触发的回收时序”未验证，且有多个 RC/帧/世代缓解机制。若后续复现，应升级为 P1 内存安全问题。

## 仍存疑 / 无法验证

1. **字段/全局屏障的实际 GC 时序**：需要在允许构建的轮次中使用 GC 压力、强制增量标记开关、ASan 或 `gc_phase` 诊断钩子复现；本轮禁止编译和运行生成二进制，不能给出实际崩溃栈或错误输出。
2. **SysV XMM callee-saved ABI**：静态 ABI 违规确定，但缺少真实 C 回调/cffi 样例和 C 编译器生成的活跃寄存器证据。建议同时评估“保存实际使用的 `xmm8-xmm15` 并扩展帧对齐”和“把 SysV 浮点提升限制在 caller-saved 寄存器”两种方案；后者需确认所有调用点的浮点 spill 掩码。
3. **异常 handler 深度截断与非标准块边**：当前 IR 形状下未形成具体错误构造。若后续允许构造人工 IR 或发现一个块内连续多个 `pa_handler_leave`、隐式 fallthrough 无 terminator、或异常 landing 不经 `setjmp` branch 到达，应把 worklist 改为按 handler 区域支配/后支配关系计算，并移除/放宽 16 层截断或证明该截断只影响饱和值。legacy `seed_format` 路径仍需单独验证。
4. **bytes O2 `fail()` 的可达性**：普通源码路径已改走 `pa_bytes_at`，但未穷尽所有 IR 生成器、反射/动态降级和手写测试 IR。若存在绕过 lower 的输入，应改为 runtime slow path，而不是编译器硬失败。
5. **`o2_devirt.py` list fold 后半**：RC 增减、权重上界、异常/生成器和容器 alias 交互仍未逐行验证；本轮没有代码改动，也未发现误去虚化的新反例。
6. **未逐行复查的低概率区域**：`o2_vec2.py` 的字符串/流式 I/O 模板、`o2_layout.py` 的块排序和分支概率、`o2_append.py` 字典 bump 的完整哈希/容量边界，自基线以来无改动，本轮只确认了主守卫和关键调用。没有新的可复现错误结果，但不能排除低概率边界问题。
7. **生成代码的实际性能与寄存器分配正确性**：本轮未运行完整测试语料或生成二进制；所有“快路径在哪些类型/边界下回退”的结论均为静态控制流推断。

## 结论

本轮在 15 个 O2 文件的已提交改动中**未发现新的高置信 P0/P1 功能缺陷**：第一轮 P1 的 list 下标 GC 屏障已在 SysV/Win64 两条 emitter 上修复，且门控位置和慢路径参数保持正确；异常 handler  hazard 的默认 CFG 传播已修复，但 legacy 序列化路径和极端 handler 形状仍需保留观察。

最需要转交的是一条**跨文件低置信 P2 候选**：静态对象字段与已知全局堆写入缺少 list/dict 已有的显式插入屏障。它可能被精确帧根、RC 所有权、新对象世代隔离和删除屏障缓解，因此当前不应夸大为已证实 UAF；建议由 lower/GC/运行时分区补做确定性 GC 相位测试或统一插入屏障。第一轮 P2 的 SysV `xmm8-xmm15` 保存问题仍未修复，继续保留为跨语言 ABI 风险。

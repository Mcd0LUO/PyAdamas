# 18 · 前端/类型检查/lower 质量与优化上限

## 0. 汇总卡片

<!-- SUMMARY-CARD
partition: 18
status: done-with-limits
root: 标量已有 i64/f64 槽，但 bytes、buffer、dict、异常、闭包和部分容器/回调仍走运行时 helper、RC 或保守类型；循环范围/别名事实与局部类型回填不完整，限制 BCE、指针提升、内联和向量化。
gain: A5 9133.0ms，首轮连续 buffer 指针/边界/标量寄存器优化的静态估算为 4500–6500ms（约1.4–2.0x，难度L）；不含 FMA/SIMD。
patterns: 流敏感抽象解释；标注驱动 AOT 单态化；离线类型 profile+守卫；快速后端、分层 pass、增量缓存。
priority: P0 bytes 迭代/下标；P0 buffer 连续访存；P1 循环事实与容器推断；P1 dict 计数及 EH 冷路径；P2 类型反馈和编译度量。
missing: build/p37/report.json 不存在；无 unknown IR 节点计数和真实类型 profile，比例仅为标注的人工估算。
-->

- **根因**：`x:int`/`d:float` lower 后是未装箱的 `i64/f64` 槽，但“槽位提升、边界消除、容器专用、异常冷处理、调用内联”依赖的事实不完整；热点仍有 bytes 拷贝、buffer/bytes 运行时访问、dict 双哈希、逐轮异常处理和 RC。
- **最大单点估算（非实测）**：A5 `9133.0→4500–6500ms`，方案为 buffer 基址/宽度提升、索引边界与循环不变量、标量访存和寄存器分配，难度 **L**；向量化/FMA 另属 P41，不能承诺到 C++ `138.4ms`。
- **现代模式**：流敏感抽象解释（Pyright/mypy）、AOT 单态化（Cython/mypyc/Numba）、离线 profile 类型反馈、Cranelift/Go/LLVM 的快速代码生成与分层编译。
- **优先级**：P0 bytes/buffer 连续访问；P1 循环事实、容器回填、dict 计数和异常路径；P2 类型 profile、编译耗时与缓存。

## 1. 结论

1. 标注整数/浮点不是永久装箱，但也不保证驻留寄存器。探针中 `s` 为 `slot.i64`、`d` 为 `slot.f64`，pass23 `scalar_replace`、pass32 `scalar_ssa` 后仍可能有 phi 复制和栈访存；Win64 浮点槽受 `o2_fpslot.py:13-35` 的单槽及 EH/生成器排除限制。
2. bytes/buffer 的结构损失最直接。`for c in bytes` 会先 `pa_bytes_to_list`；`buffer[i]` 读改写分别调用 `pa_buffer_get/set_i64/f64`，运行时检查 magic、kind、索引和宽度；`bytes[i]` 走 `pa_bytes_at`。A5/A7/A8/B4/B8 均有这类密集访问。
3. dict 是“专用 helper + 窄模式融合”，不是硬件指令。理想 `get_or/add/set` 可由 `opt/dict.py` 合成 `pa_dict_bump`，但要求 receiver/key 加载、RC、set 和块形状满足严格顺序；本次带循环变量和键所有权的探针仍保留 `get_or+rc_inc+set`。G3 的插入/查询/删除不能记为 bump 收益。
4. 推断有固定点但不完整。模块参数、返回、方法证据最多四轮（`lower/infer.py:1068-1086`）；局部 list 洞只在证据一致时回填（`lower/decl.py:1021-1058`）。list 方法返回值、嵌套容器、回调、闭包、可变全局和跨模块签名仍可能 unknown/动态检查。`sum` 并非只看首元素，但 unknown 元素会使 float 判别和专用 reduction 失效。
5. 编译成本在大函数上非线性。P37 原始 JSON 当前缺失；已提交 self-host 数据为 35 模块/98129 行串行 `14.06s`、8 worker `4.96s`、热缓存 `0.35s`；5120 个顺序 if 时 O2 `3.59s` 对 O0 `0.59s`。不能用全局关 pass 换速度，应逐 pass 消融并保留独立开关。

## 2. 证据与现状

### 2.1 小实验

未改源码。用 `build/win/pyadamas.exe asm -O2` 编译 6 个最小探针，产物在 `docs/opt-explore/scripts/18/`：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'; $env:PYADAMAS_DUMP_DIR='D:\code\py\PyAdamas\docs\opt-explore\scripts\18\02_bytes.dump'
& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' asm -O2 -o 'D:\code\py\PyAdamas\docs\opt-explore\scripts\18\02_bytes.s' 'D:\code\py\PyAdamas\docs\opt-explore\scripts\18\02_bytes.py'
```

探针墙钟约 0.24–0.52s（含启动），**不是编译基准**；只看 IR、pass dump 和汇编。

| 形状 | 观察 | 边界 |
|---|---|---|
| 标量浮点 | `convert.int_to_float`、`pa_math_sqrt`、`fdiv`；汇编有 `sqrtsd` 和栈上 `addsd/divsd` | 后端能识别部分数学函数，但活跃浮点槽、转换和除法仍有成本；A2 为 `797.1ms`。 |
| bytes 迭代 | `pa_bytes_len`、`pa_bytes_to_list` 后按 list 迭代 | `lower/for_cls.py:74-80`；产生分配、拷贝和后续索引。 |
| buffer 读写 | `pa_buffer_get_f64/i64`、`pa_buffer_set_f64/i64` | 读：`expr_gen.py:244-247`；写：`call_b.py:722-730`；runtime 头见 `runtime/rt_api_memory.h:17-20,53-56`。`pa_buffer_data` 已存在但未普遍用于循环。 |
| bytes 下标 | `pa_bytes_at` | `lower/ir.py:663-665`、`expr_gen.py:248-250`；B4/B8 每字符多次调用。 |
| dict 计数 | 简单函数可进 bump 候选；主循环仍为 `pa_dict_get_or`、RC 和 `pa_dict_set` | `opt/dict.py:1-15,258-349,595-655`；只支持原始不可变键、整数值和无副作用形状。 |
| 热循环异常 | 每轮 `pa_handler_push`、`setjmp`、匹配、`pa_handler_leave` | `lower/exc.py`；DSE 等保守处理异常边（`opt/dse.py:26,42`）。`exc_direct` 默认关闭，`generalization-dependencies.md:203-207` 记录两个工作负载零变化。 |
| 闭包/生成器 | `pa_closure_new`、cell list、frame/恢复调用 | `lower/vthread.py:116-126`、`generator_frames.py:838-840`；捕获变量和可挂起状态增加堆与 RC。 |

### 2.2 类型推断精度

类型检查和 lower 推断是两套规则。typecheck 已支持 Optional、truthiness、`or`、赋值感知的流收窄（`docs/reference/type-narrowing.md:76-99`），但跨模块成员表可能编码 unknown，函数参数也不做全部 Optional 检查（同文 `:61-75`）。

lower 侧：

- 四轮外迭代只覆盖模块函数返回、全局刷新、参数和方法返回；之后从默认值、未用方法参数和未知槽收尾（`infer.py:1068-1086`）。
- 局部 list 洞仅在无 dirty、候选仍为空且所有证据一致时回填（`decl.py:1021-1058`）；循环目标还需额外登记，`container_inference.py:501-505` 明确指出 range 等变量可能漏掉。
- `list.append/extend/insert/remove/sort` 等在 `typecheck/main.py:122-153` 多返回 unknown；`pop` 返回元素类型，`dict.get` 可产生值类型/None union（`:156-172`）。append 成功后未见把新元素写回 receiver 元素类型的固定动作。
- `sum` 会扫描已知 list/tuple 元素找 float（`main.py:348-355`），但 homogeneous 专用路径要求 int/float 域；unknown、big、generator 等回退标量循环（`builtin3.py:4-55`）。
- 嵌套容器从动态边界进入静态视图可能逐元素/递归检查（`container-boundary.md:39-47,68-79`）。全局可变状态在调用后可能使范围和全局事实失效；闭包走 cell/heap。泛型和 cimport 等当前会保守降级（`typecheck/typecheck.py:9-12`），未检索到 Protocol 驱动的单态化规则。

**unknown 比例无精确值。** 人工抽样的热点函数签名缺口约低个位数到 10%；计入容器元素、方法返回、回调、闭包、全局、跨模块和 `pa_any_*` 槽后，文本/算法/JSON 负载可能达数十个百分点。此为保守估算，需类型统计和 profile 验证。

### 2.3 编译耗时

`driver/compiler.py:1086-1118` 依次记录 frontend、lower、opt（`irf_optimize`），后端在后续生成；`docs/development/testing.md:116-124` 支持 `PYADAMAS_PASS_TRACE=1` 输出阶段和每个实际 pass 的微秒数。

P37 `build/p37/report.json` 不存在，`roadmap.md:82-91` 仅确认第一轮完成。`bench/selfhost/results.md:20-51` 显示：5120 个 if 的 O2/O0 为 `3.59/0.59s`，4000 个小函数为 `4.11/3.13s`；35 模块/98129 行 JOBS=1/8 为 `14.06/4.96s`，热缓存 `0.35s`。单次非基准 trace 的 opt/backend 约 `20.8/15.1ms`（`generalization-dependencies.md:208-211`），未给 lower。

## 3. 根因排序

1. **逐元素运行时访问和检查（置信度高，影响大）。** A5/A7/A8 的 `buffer`、B4/B8 的 `bytes` 在内层循环反复进入 C ABI；runtime 还承担对象、宽度、索引、kind 或边界检查。具体占比需 perf/IR 计数，但调用密度和 benchmark 差距一致。
2. **范围、非负、别名和调用效应事实在 SSA/后端间断裂（置信度中高）。** `generalization-dependencies.md:138-150` 记录 counter 经 `scalar_ssa` 变成 phi 后，基于 `load.slot` 的证明失效；这会阻止 BCE、负索引修正、指针提升和部分向量优化。
3. **容器迭代、增长、切片、dict 和 RC 的结构成本（文本/算法类主因之一）。** B2/H2 同时有 bytes 切片、dict 计数/查找、排序和序列化；G3 有 250 万次 int dict 插入、查询和删除。dict bump 只覆盖计数窄模式，不能外推到所有字典操作。
4. **类型洞、容器写入效应和跨函数证据不足（置信度中，收益需度量）。** 对标注密集的数值内核，unknown 可能不是首要瓶颈；对 JSON/CSV/回调/嵌套容器/跨模块 API，动态检查、装箱、方法派发和保守调用效应可能更重要。
5. **Win64 浮点 ABI、异常边和生成器帧是局部限制。** 它们主要影响 A2/A3；异常边还阻碍 DSE、调度和循环不变量提升。编译成本则集中在超大 CFG、串行依赖和缓存失效。

## 4. 可借鉴模式（纯 AOT 等价形态）

1. **流敏感抽象解释**：Pyright/mypy 用分支、赋值、区间、别名和副作用分析获得比 Optional 收窄更完整的循环事实。PyAdamas 应把范围/非负/别名/逃逸/异常副作用做成 SSA 前后共享事实，供 BCE、指针提升、DSE 和调度使用。<https://mypy.readthedocs.io/en/stable/type_narrowing.html>
2. **标注驱动未装箱与单态化**：Cython 的 `cdef int/double` 和局部 C 变量可避免装箱；mypyc 保留类型化 IR 与动态守卫；Numba 为具体签名生成专用版本。落点是 `buffer[T]`、`bytes`、`list[T]`、`dict[K,V]` 的宽度、可变性、元素类型和生命周期完整传递到 lower/backend。<https://cython.readthedocs.io/en/latest/src/userguide/basic_interfaces.html>；<https://mypyc.readthedocs.io/en/latest/>；<https://numba.pydata.org/numba-doc/latest/user/types.html>
3. **离线类型反馈而非 JIT 重编译**：训练记录调用点类型、容器形状、异常和冷热路径，发布时生成有限专用版本，未命中走 fallback。现有 PGO 仅做 SysV 块布局（`docs/design/pgo.md:1-35`）；新反馈须绑定源码、选项、target、CFG 和类型摘要。<https://llvm.org/docs/PGO.html>；<https://rpython.readthedocs.io/en/latest/>
4. **快速后端与分层编译**：Cranelift ISLE 用决策表/规则匹配加速指令选择；Go 采用直接 SSA 与线性分配；LLVM 区分 O1/O2/O3。PyAdamas 已有 `irfast.py` 和缓存，应按函数大小、pass 耗时与命中率分层。<https://github.com/bytecodealliance/wasmtime/blob/main/cranelift/codegen/src/isle/README.md>；<https://go.dev/blog/ssa>；<https://llvm.org/docs/Passes.html#optimization-levels>

## 5. 落地建议

### P0-1 bytes 游标迭代与原始下标

- 改 `lower/for_cls.py:74-80`、`lower/ir.py:663-665`、`lower/expr_gen.py:248-250`，并在现有索引后端中支持 bytes 数据指针/长度。
- 难度 **M**；保留负索引、越界、只读、切片别名和 Unicode 边界，证明失败时回退 `pa_bytes_at`。估算 B4 `1599.5→1050–1350ms`、B8 `2182.2→1450–1800ms`；解析分支、整数转换和切片仍是独立成本。

### P0-2 buffer 基址、宽度和循环索引

- 改 `expr_gen.py:244-247`、`call_b.py:722-730`、`call_gen.py:386-387`，复用 `pa_buffer_data/len`，把基址、元素宽度和长度提升到循环外；对已证明的正索引使用裸偏移或无检查索引，未知/负索引/重分配/别名/回调保留慢路径。
- 难度 **L**；不得改变浮点结合、NaN、溢出、异常和写入前失败语义。估算 A5 `9133.0→4500–6500ms`、A7 `6185.3→3000–4300ms`、A8 `2258.3→1300–1800ms`；不含 SIMD/FMA、分块和缓存优化。

### P1-1 循环事实与容器/返回推断固定点

- 改 `infer.py:1068-1086`、`decl.py:1021-1058`、`container_inference.py:501-505`、`typecheck/main.py:122-172`；优化侧连接 `scalar_ssa`、`analysis.py`、`backend/analysis.py` 的 phi/范围/非负/别名传播。
- 难度 **L**；先做 list append/extend/for-target 和循环长度证据，动态容器、全局、闭包、跨模块摘要保持保守。不承诺单一 ms；以 unknown 槽、`pa_any_*`、RC call 和 BCE 命中率验收，B2/H2/G7 预期减少装箱、RC、派发和检查。

### P1-2 dict 计数融合与异常冷路径

- dict 改 `opt/dict.py:258-349,595-725` 的匹配顺序/RC 条件，或规范化 lower 输出；异常评估 `lower/exc.py`、`opt/dse.py` 与 `exc_direct` 开关。
- 难度 dict **M**、EH **L**；只允许无副作用原生键和整数累加，其他键、删除、可变默认值、迭代期修改和生成器异常回退。若 B2/H2 确为 `in/get+set` 热点，粗估 B2 `2651.6→2250–2520ms`、H2 `1930.1→1640–1830ms`；G3 是 insert/get/pop，不计 bump，应另做键布局和批量操作。

### P2 离线类型反馈与编译耗时分层

- 复用 `tools/pgo.py` 和 `docs/design/pgo.md` 的摘要、校验、profile 合并机制；新增类型/容器形状反馈，训练数据只用于离线选择，发布时保留通用守卫。编译度量复用 `PYADAMAS_PASS_TRACE`、`bench/selfhost/run_scale.py`、`bootstrap/compare_compile.py` 和 `compiler.py:1086-1125`。
- 难度 **L**；先补只读 unknown 节点、调用点类型、容器形状和 pass 成本统计，再决定是否做多版本特化。P37 需恢复逐单元、串行段、增量/冷构建、RSS、缓存和 jobs 报告。

## 6. 验证与度量

正确性覆盖 bytes/buffer 边界和宽度、dict 删除/RC/迭代修改、list append 跨函数传递、嵌套容器、Optional、闭包、全局和跨模块返回；复用 `tests/run/container_boundary_equiv.py`、`tests/run/narrow_optional.py`、`bootstrap/test_runtime_selfhost_buffer_complex.py`。IR 统计 `pa_bytes_*`、`pa_buffer_*`、`pa_dict_*`、`pa_handler_*`、`pa_any_*`、RC 和栈访存，并用 `PYADAMAS_VERIFY_IR=2` 验证。

性能只跑受影响用例的固定输入、绑核和多轮 min/median，同时记录编译、RSS、缓存和 jobs。每方案独立开关；噪声超约 10% 或语义失败不默认开启。禁止未验证 fast-math、浮点重关联、副作用推测和异常边删除，动态容器写入前检查不得省略。

## 7. 优先级

P0 先做 bytes 游标，语义面较小，可覆盖 B4/B8；buffer 连续访存收益最大，但需联动范围/别名事实。dict/EH 按 profile 做窄模式；类型反馈和编译度量先补统计，再做跨模块特化。

# 10 backend-asm（第二轮）

## 覆盖范围

- 审计基线：`HEAD=8aecaa18`，并包含当前未提交的 `src/backend/parse.py` 改动。
- 自 `5d4bc06f` 以来，本分区 8 个文件中实际有改动的只有：
  - `src/backend/analysis.py`（`+4/-1`，负 vreg 守卫、浮点无穷/溢出前置判断）；
  - `src/backend/emit.py`（`+11/-2`，Optional 字符串/字节比较分支、运行时白名单）；
  - `src/backend/emit_alu.py`（`+22/-4`，O2 浮点标志暂存改用 `%r10b`，Optional 比较分发）。
  - `src/backend/parse.py` 的未提交工作树改动：缺 RHS 的 `index.set` 由静默接受改为 `fail()`。
- `asm.py`、`emit_fixed.py`、`parse_meta.py`、`sort.py` 在该区间无提交改动；
  本轮仍对其关键契约做了静态复核，但没有新的 diff 可审。
- 为追踪 Optional 类型流，只读交叉阅读了：
  `src/lower/op_eq.py`、`src/lower/op_a.py`、`src/lower/ir.py`、
  `src/lower/conversion.py`、`src/lower/assertions.py`、`src/lower/stmt_a.py`、
  `src/shared/type_rules.py`、`src/driver/irfast.py`、`src/driver/compiler.py`、
  `runtime/win_min/rt_win_min.c`。
- 本轮运行的轻量脚本：
  `docs/audit/round-2/scripts/10-backend-asm/verify_optional_str_and_fixes.py`。
  脚本只使用 CPython 标准库做语义对照、源码行号定位和关键分支存在性检查；
  未导入编译器、未构建、未运行生成的二进制。
  输出确认：CPython 中 `None == "a"` 为 `False`、`None == None` 为 `True`、
  `None < "a"` 抛 `TypeError`；`float("1e999")` 得到 `inf`，且
  `x != x or x > MAX` 能在指数循环前拦截。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---:|---|---|---|---|---|
| R10-1 | P2（低置信） | 缺 RHS 的 `index.set` 以 `-1` 进入 use-count/活跃位图；`src_mop` 又将其当 `$0` | **部分修复** | 规范文本解析器已 fail-closed：`src/backend/parse.py:382-389`（`if " = " not in rhs: fail("missing value in " + opn)`）；分析侧已跳过负 use：`src/backend/analysis.py:44-47`（`if u < 0: continue`）。快速 IR 解析器仍保留 `-1`：`src/driver/irfast.py:193-201`，并在 `:218-224` 把它加入 `uses`。 | 静态阅读；脚本定位了上述行。未构造损坏 IR 实际运行编译器（禁止运行 pyadamas）。 | 主路径和负下标污染已修。残余是 `irfast` 仍接受缺 RHS 文本；不过 `analysis` 已不会再用 `-1` 索引数组，而 `analysis.py:101-102` 的 `src_mop` 仍把负数映射成 `$0`，因此极端损坏输入下可能从“编译器负索引崩溃”退化为“静默写零”。正常 IR 打印器/`e_index_set` 总会生成 RHS，触发概率仍低。是否应让 fast parser 也同步 `fail()`，取决于 `irfast` 是否存在“省略 RHS 即零”的合法紧凑语法；未证实。 |
| R10-2 | P2（低置信） | 越界十进制浮点文本使 `f64_bits` 进入死循环，后置溢出 `fail()` 不可达 | **已修复** | `src/backend/analysis.py:281-287`：先 `x = abs(v)`，再执行 `if x != x or x > 1.7976931348623157e308: fail(...)`；之后才是 `x == 0.0` 和 `while x >= 2.0`。精确 `nan/inf/-inf` token 仍在更早分支处理。 | 本机 CPython 3.13 脚本实测 `float("1e999") is inf`，且 NaN/溢出判断为真；静态确认循环前拦截。 | 未实测 PyAdamas 自身的 `const.float` 解析，但该修复不依赖编译器运行。 |
| 备注 | P2（他路已报） | 浮点真除法/取模除零不抛 `ZeroDivisionError` 而得 `inf/nan` | **仍存在（已知文档化差异）** | `emit_alu.py:786-827` 仍是 `divsd`/浮点取模修正；整数除零仍走 panic 路径。 | 第一轮已核对；本轮 diff 未改这部分。 | `docs/reference/compatibility.md` 已记录；第 04 路第二轮报告也可交叉确认。本轮不重复立为新缺陷。 |

第一轮没有 P0/P1 正式发现。第一轮报告末尾的其他“已排除误报”（对象布局、
定宽扩展、立即数 int32 折叠、global/string 解析、`linear_ra` 环境变量、
`types.local` 赋值、`bin.div` 整数不可达等）在本轮改动中均未被推翻，
不再逐条复制。

## 第二轮新发现

### [P1] 两个 `Optional[str]/bytes` 变量相等时，lower 未生成 NULL 安全比较；后端字符串快速路径会解引用空槽

- **位置**：
  - 后端新放宽的类型分发：
    `src/backend/emit.py:11-20`
    `src/backend/emit_alu.py:1188-1193`。
  - 实际字符串内联比较的无空指针保护解引用：
    `src/backend/emit_alu.py:1070-1080`：

    ```python
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), a0)
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), a1)
    emit2(st, "cmpq", a1, a0)
    emit1(st, "je", same)
    emit2(st, "cmpq", "$1", "8(" + a0 + ")")   # a0 == 0 时立即读 NULL+8
    emit1(st, "jne", slow)
    emit2(st, "cmpq", "$1", "8(" + a1 + ")")   # a1 == 0 且 a0 长度为 1 时读 NULL+8
    emit2(st, "movq", "24(" + a0 + ")", "%r10")
    emit2(st, "movq", "24(" + a1 + ")", "%r11")
    ```

  - lower 只处理“一个可选侧 + 一个精确 str/bytes 侧”，没有“两个可选侧”分支：
    `src/lower/op_eq.py:694-750`。关键条件只有
    `l_like and r_opt == 1`（`:729-732`）和
    `r_like and l_opt == 1`（`:734-738`）；
    两个可选时 `l_like`/`r_like` 均为假，最终在 `:747-750` 落入普通
    `e_cmp`。
  - 静态 Optional 字符串的 `None` 可表示为机器零：
    `src/backend/emit_alu.py:284-286` 对 `const.none` 发射 `move_to(d, "$0")`；
    `src/lower/ir.py:122-125` 也将其定义为 `const.none`。
  - 普通比较不经过动态装箱：`src/lower/conversion.py:13-21` 的
    `boxed_optional()` 只覆盖 `bool` 和 `float`，不覆盖 `str/bytes`；
    `src/lower/op_a.py:506-507` 的 `is_dyn_ty()` 只认 `unknown` 或其内层为
    `unknown`，因此 `str | None` 不会改走 `pa_any_cmp`。

- **类别**：内存安全 / 明确功能缺陷（合法输入下的生成代码空指针解引用；
  若某些路径使用非零 `None` 标签对象，则至少是 Optional 相等语义错误）。

- **证据**：
  1. CPython 对照脚本实测：

     ```text
     None == 'a': False
     None != 'a': True
     None == None: True
     ```

  2. 类型系统允许两个 Optional 字符串做相等比较；相等路径没有排序路径那样的
     精确类型拒绝（见下条）。
  3. 当结果不是直接 `if` 融合分支、而是被赋值/返回/打印时，后端进入
     `gen_cmp_str` 的长度与数据内联路径。第一个操作数为零且指针不相等时，
     指令 `cmpq $1, 8(%rax)` 会先解引用 NULL；第二个操作数为零且第一个串长度
     恰为 1 时，也会在 `24(%r11)` 处解引用。
  4. `if a == b` 的融合分支 `gen_cmp_branch_str` 在无字面量时可能直接调用
     `pa_str_eq`（`emit_alu.py:1124-1128`）。`runtime/win_min/rt_win_min.c:265-270`
     的实现有 `if (!a || !b) return 0;`，所以该子路径可能不崩溃；但这不能覆盖
     非融合的结果比较，且主运行时 `pa_str_eq` 的空值策略未在本轮完全定位，
     不能据此认为所有路径安全。
  5. 对两个非空字符串，本轮新放宽的 `str | None` 分发反而修正了旧后端只做
     指针比较的问题；但该修正没有同时补上“任一侧可能为 `None`”的分支，也没有
     要求调用点已做非空窄化。`emit.py:11-20` 的注释声称“lowering proved them
     non-None”，该保证只适用于经过 `is not None`/真值窄化的分支；未守卫的
     `a == b` 不会改变 slot 的宽类型，且 lower 仍可能生成普通 `cmp.eq`。

- **触发场景**：合法 Python 静态类型程序，例如：

  ```python
  def same(a: str | None, b: str | None) -> bool:
      return a == b
  ```

  以及 `!=`、`bytes | None` 对应形式；`a` 或 `b` 运行时为 `None`，并且比较
  结果被使用（返回、赋给变量、打印、传入函数等）。

- **影响**：
  - 最坏情况是生成的原生程序在比较处崩溃（NULL 解引用），而不是返回 CPython
    的 `True/False`。
  - 若 `None` 在某条 ABI/装箱路径上不是零而是带标签的非字符串对象，当前
    raw `cmp`/`pa_str_eq` 也可能给出错误相等结果或把非字符串元数据当作长度/数据
    读取。`pa_str_eq_unknown` 已为“可选 + 精确字符串”处理了零值、RC 与类型标签，
    但两个可选侧没有等价保护。
  - 本轮没有运行编译器生成二进制，因此“必然崩溃”的运行时表现未实测；但
    源码中的零值表示、lower 缺失分支和后端无条件长度读取构成完整静态链。

- **修复建议**：
  - 首选在 lower 层为两个 `str/bytes | None` 操作数生成 NULL 安全比较：
    扩展现有 `pa_str_eq_unknown` 语义或新增同时处理两个可空串的运行时入口
    （两个 NULL 为相等；一个 NULL 为不等；非空时再做内容比较），并让 `!=`
    取反。
  - 或在后端 `gen_cmp_str`/`gen_cmp_branch_str` 开头显式处理：

    ```asm
    testq a0, a0
    jz    a_null
    testq a1, a1
    jz    b_null
    ```

    两个 NULL 按 `eq/ne` 产生 `1/0`；仅一个 NULL 按 `eq/ne` 产生 `0/1`。
  - 对已经被 `is not None` 或真值分支窄化的操作数，可以保留快速路径，但应在
    IR/元数据中区分“静态保证非空”和“slot 类型仍为 Optional”，避免仅靠注释
    推断。

- **置信度**：**中**。静态调用链、CPython 语义和零常量表示均已核实；缺少的
  是禁止执行的端到端编译/运行验证，以及对主运行时 `pa_str_eq` 空指针行为、
  O2 优化器是否会把该比较改写为其他运行时调用的最终确认。若实际 IR 对双
  Optional 相等统一走动态 `pa_any_cmp`，则本发现不成立；但当前 `is_dyn_ty`、
  `boxed_optional` 与 `gen_str_cross_eq_v` 代码均未显示该路由。

### [P2] Optional 字符串排序被类型检查放行，但 lower 只接受精确 `str/bytes`，未窄化时硬失败

- **位置**：
  - 类型规则把任意 union 视为可排序：
    `src/shared/type_rules.py:170-173`：

    ```python
    def orderable(a: str, b: str) -> bool:
        if a == "str" or b == "str" or a == "bytes" or b == "bytes":
            return True
        return a.k == "union" or b.k == "union"
    ```

  - lower 对排序仅接受两侧都是精确 `str`/`bytes`，否则 `unsup`：
    `src/lower/op_a.py:439-453`：

    ```python
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        ...
    ```

- **类别**：工具链 / 类型系统与 lower 不一致（错误处理或语言功能缺口）；
  不是已确认的机器码错误。

- **证据**：CPython 对 `None < "a"` 抛 `TypeError`，但对非 `None` 的字符串
  排序是合法的。当前 `s: str | None` 且未先窄化时，类型检查因 union 分支放行，
  lower 却以 `unsup("comparison str with str | None/...")` 拒绝；用户无法得到
  类似“运行时 TypeError”或“非空路径可比较”的统一行为。若先执行
  `if s is not None:`，分支内类型会窄化为 `str`（`assertions.py`/
  `stmt_a.py`），随后可正常走 `emit_str_order`，所以这不是无条件的功能失效。

- **触发场景**：

  ```python
  def f(s: str | None) -> bool:
      return s < "x"
  ```

- **影响**：编译期内部不支持错误/诊断与类型检查预期不一致；不会生成错误的
  字符串排序代码。是否属于有意的“Optional 排序需显式窄化”限制，本轮未找到
  明确文档，因此定为低严重度。

- **修复建议**：明确契约并二选一：
  1. 若要求窄化，在类型检查期对未窄化的 Optional 排序给出用户可理解的
     `TypeError`/类型错误；或
  2. 若允许运行时语义，在 lower 为 Optional 排序插入 NULL 分支（None 按
     CPython 抛 `TypeError`），非空时调用现有 `pa_str_cmp`。

- **置信度**：**中**。代码不一致本身确定；但“这是否为有意的编译期限制”未获
  设计文档或维护者确认。

## 仍存疑 / 无法验证

- **R10-1 的 fast IR 语义**：未证实 `irfast.py` 中缺 RHS 的 `index.set` 是否对应
  某种合法省略写法。若 `irfast` 是生产默认快速解析路径（`compiler.py:1033-1037`
  显示 `PC_IRFAST_ON` 控制），建议补一个“缺 RHS 应报错或显式零常量”的回归测试；
  本轮禁止编译/运行，故未实际构造 IR 触发。
- **R10-新1 的运行时表现**：需要在允许构建后用最小源码分别验证
  `a="x", b="y"`、`a=None,b="y"`、`a="x",b=None`、`a=None,b=None`，并检查
  O0/O2 下 IR 是否仍为 `cmp.eq`、`const.none` 是否为 `$0`、结果是否被融合进
  条件分支。当前仅完成静态链和 CPython 语义对照。
- **`pa_str_eq` 主运行时实现**：只定位到 `runtime/win_min/rt_win_min.c` 的
  空指针检查；主 C11 实现可能在其他运行时源文件或由 selfhost 生成。若主实现
  也保证 NULL 安全，可降低“分支融合路径崩溃”的严重度，但不改变“双 Optional
  缺少统一 NULL 安全语义、非融合内联路径会先解引用”的判断。
- **O2 浮点 `%r10b` 改动**：静态看 `%r10` 是易失寄存器，且 O2 整数槽来自
  callee-saved/固定寄存器集合（`parse_meta.py:94-105`、
  `analysis.py:879-944`），未发现它与活跃 vreg 冲突；
  `tests/run/float_cmp_arg_reg.py` 是直接回归用例。但未运行 gate，不能替代
  O0/O2 实际语料结果。
- **`pa_class_eq_any` 加入 `emit.py:220-237` 运行时白名单**：该改动只会让
  含未知值/GC 栈元数据的函数更保守地保留帧与引用，未发现漏标记；
  其本身的类名比较和 RC 行为由运行时/类模型分区负责，本轮未深入。
- 第一轮备注中的 `parse_meta.py` 隐式字段扫描启发式、Linux `.rodata` 段切换、
  `driver/native.py` 重复除法发射路径，在 `5d4bc06f..HEAD` 中没有相关 diff；
  若后续需要闭环，仍建议由 driver/runtime 或对应轮次确认。

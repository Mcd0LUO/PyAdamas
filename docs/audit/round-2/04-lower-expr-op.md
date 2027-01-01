# 04 lower 表达式与运算符第二轮审计

- 审计分区：`src/lower/` 的 `expr.py`、`expr_a.py`、`expr_gen.py`、`expr_type.py`、`expr2.py`、`op.py`、`op_a.py`、`op_eq.py`、`op_method.py`、`op_method_a.py`、`augassign.py`、`conversion.py`
- 基线：`5d4bc06f`
- 当前 HEAD：`8aecaa18670257e1b824b94a898c555a30c52b24`
- 审计日期：2027-01-01
- 方法：只读静态复核；未构建、未运行 PyAdamas 二进制、未修改源码或测试。CPython 语义脚本仅使用标准库，分别在 `python`（3.13.x）与 `py -3`（3.14.x）下运行通过。

## 覆盖范围

12 个目标文件在当前工作树中均无未提交修改。`5d4bc06f..HEAD` 对这些文件的实际改动只有：

- `src/lower/op_eq.py`：+4 行；
- `src/lower/op_method.py`：净减少约 22 行，主要是 `to_bytes` 实现迁移和返回类型调整；
- `src/lower/op_method_a.py`：+3 行，为 `Any` 类型可调用字段增加动态调用回退。

另有两个直接影响本分区调用链的工作树改动：

- `src/lower/intbytes.py` 未提交修改：补齐 `to_bytes` 关键字参数、源码顺序求值和默认长度；
- `docs/reference/compatibility.md` 未提交修改：新增 float 真除法、dataclass 字段选项等契约说明。

第一轮报告位于 `docs/audit/04-lower-expr-op.md`。本轮逐条核对了当前 `file:line`，并复查了提交补丁、类型检查入口、运行时 ABI 与 CPython 3.13/3.14 行为。

验证脚本：

`docs/audit/round-2/scripts/04-lower-expr-op/cpython_reference_semantics.py`

该脚本只记录 CPython 期望语义，不导入或执行 PyAdamas 产物。

## 第一轮发现复核

| 第一轮编号/级别 | 复核状态 | 当前位置 | 复核证据与结论 |
|---|---|---|---|
| P1：dataclass `compare=False`、`repr=False` 等字段选项被静默忽略，生成的 `__eq__`/`__repr__` 仍包含全部字段 | **已变化：从静默错误值改为显式编译期拒绝（fail-closed）** | `src/typecheck/main.py:729-733`、`src/typecheck/main.py:809-818`；`src/lower/inherit.py:158-178`、`src/lower/inherit.py:281-283`；前端入口 `src/frontend/desugar_dataclass.py:168-177`、`src/frontend/desugar_dataclass.py:720-723`；回归测试 `tests/fail/dataclass_field_compare_unsupported.py` | 类型检查现在拒绝 dataclass 装饰器的 `init=False`、`repr=False`、`eq=False`，并拒绝字段级 `compare`、`repr`、`hash`、`init` 等选项。lower 层的 `dc_field_option_error()` 仍作为合成 `__init__` 路径上的防御检查；`dc_fields_of()`、`dc_repr_node()`、`dc_eq_node()` 本身仍按全部字段生成方法，但在正常类型检查失败后不应进入代码生成。CPython 基准输出为：`compare=False` 时 `CompareOff(1, 1) == CompareOff(1, 2)` 为 `True`，而 `repr=False` 时输出不包含该字段。因此这不是“已支持字段选项”，而是第一轮建议中的“显式不支持”；行为从错误结果变为编译诊断。残余理论缺口：若关闭类型检查且用户自定义 `__init__`，lower 不会调用 `dc_init_node()` 中的字段选项检查；当前正常编译入口未发现可关闭类型检查的 CLI 开关，因此不作为开放缺陷。 |
| P2：`True + 1.0` 等 bool/float 混合算术被 lower 拒绝 | **已修复（静态证据；未运行 PyAdamas 编译产物）** | `src/lower/base_a.py:141-152`；`src/lower/op.py:1167-1173`；`src/lower/conversion.py:346-354`；回归测试 `tests/run/bool_float_arithmetic.py` | `arith_ty()` 已删除 `bool/float arithmetic` 拒绝分支。float 任一操作数存在时结果为 `float`；`numeric_bin()` 前会把左右操作数 coerce 到结果类型。bool 到 int 的隐式数值转换仍由 `numeric_needs_convert()` 放行，而 float 上下文会进一步转成 float。CPython 输出为 `True + 1.0 == 2.0`、`True // 2.0 == 0.0`、`True % 2.0 == 1.0`。已有运行测试覆盖普通加法、整除、取模和真除法场景。 |
| P2：float 真除法除零不抛 `ZeroDivisionError`，而是产生 IEEE 754 `inf`/`nan` | **仍存在；但定性已变为“显式记录的有意契约”** | `src/lower/op.py:355-364`、`src/lower/op.py:1030-1032`；后端 `src/backend/emit_alu.py:786-794`；文档 `docs/reference/compatibility.md:208-230` | 普通 `/` 仍直接走 `e_bin_ty()`，float 后端对 `BIN_DIV` 直接发射 `divsd`，未增加分母为零检查。`//`、`%`、`pow` 的 float 路径仍进入 `pa_math_floor_div`、`pa_math_float_mod` 等辅助函数。CPython 3.13/3.14 对 `1.0/0.0`、`0.0/0.0`、`float("nan")/0.0` 均抛 `ZeroDivisionError`；当前文档明确说明 PyAdamas 有意保留 IEEE 结果，并要求差分测试避开该场景。因此运行时代码未修复，但第一轮所述“未文档化差异”已经变化，不建议继续作为待修代码缺陷计数。文档 `compatibility.md:223-225` 把 `INT64_MIN / -1` 与整数整除溢出并列描述为会检查；实测 CPython 真除法返回 `9.223372036854776e+18`，整数 `//` 才返回任意精度整数 `9223372036854775808`。该处更像把 `//` 误写成 `/` 的文档措辞问题，未发现真除法新增溢出检查。 |
| P3：bytes 的 `!s`/`!r`/`!a` 显式转换未走 bytes 表示，可能得到错误文本 | **已修复（静态证据；未运行 PyAdamas 编译产物）** | `src/lower/op_eq.py:168-180`；`src/lower/raises.py:703-731`，尤其 `718-721`；bytes 运行时表示入口 `pa_repr_bytes` | f-string 的 `!s`、`!r`、`!a` 均会调用 `convert_to_str()`。该函数新增 `from_ty == "bytes"` 分支，通过 `pa_repr_bytes()` 生成 `b'...'` 文本并压入临时栈。CPython 对 `b"abc"` 的三种转换均输出 `"b'abc'"`。本轮未检索到专门的 f-string bytes 转换回归测试；代码链路本身完整。 |

第一轮统计：**已修复 2 条**（bool/float 算术、bytes 显式转换），**已变化 1 条**（dataclass 字段选项改为 fail-closed），**仍存在 1 条**（float 真除法除零，但已文档化为有意契约）；部分修复 0 条，无法确认 0 条。

## 第二轮新发现

### N1（P2，窄触发；静态链路确认，未执行 PyAdamas）：`to_bytes()`/`from_bytes()` 把名为 `big`/`little` 的变量当成端序常量，不读取变量运行时值

- 位置：
  - `src/lower/intbytes.py:3-12`：`from_bytes_order_text()` 对 `Name` 直接返回标识符文本；
  - `src/lower/intbytes.py:36-43`：`to_bytes_order_text()` 有相同行为；
  - `src/lower/intbytes.py:72-138`：`gen_int_to_bytes()` 把该文本映射成 `little=0/1`；
  - `src/lower/builtin2.py:678-679`：`int.from_bytes` 调用入口；
  - `src/lower/op_method.py:768-769`：实例方法 `int.to_bytes` 调用入口；
  - 类型检查未对该参数做字符串字面量或取值校验：`src/typecheck/main.py:66-77` 在存在关键字参数时直接返回 `unknown`，无关键字时对 `int.to_bytes` 也只返回 `bytes` 类型。
- CPython 期望：

  ```python
  big = "little"
  print((256).to_bytes(2, big))  # b'\x00\x01'

  little = "big"
  print(int.from_bytes(b"\x00\x01", little))  # 1
  ```

  当前 lower 的静态行为是：只要 AST 中是名为 `big` 的 `Name`，就返回 `"big"` 并生成大端标志；名为 `little` 则生成小端标志，而不检查该变量的实际字符串值。因此上面的变量遮蔽会产生相反字节序或相反整数结果。
- 触发边界：
  - 普通变量名如 `order` 会因为不是 `big`/`little` 而在 lower 阶段明确报“must be a literal”，属于 fail-closed；
  - 只有标识符恰好是 `big` 或 `little`、且其运行值与标识符相反时才会静默错误；
  - 这也说明现有“bare name `big`/`little`”支持并非 CPython 语义：CPython 中没有内建全局 `big`/`little`，若用户未定义会抛出 `NameError`；用户定义成字符串后，lower 又错误地用名字代替值。
- 建议修复方向：
  1. 最小且安全的修复是只接受 `Constant("big")`/`Constant("little")`；对 `Name` 若不能证明其常量值等于端序字符串，应在编译期拒绝，而不是按标识符猜测。
  2. 若要支持运行时字符串变量，则应在运行时把实际 `byteorder` 字符串转换为端序标志，或扩展 ABI/辅助函数接收字符串。
  3. 增加误用变量名的差分测试：`big = "little"`、`little = "big"`，并保留现有字面量、关键字顺序和 `signed=` 布尔变量测试。
- 置信度：中高。源码分支、类型检查宽松路径和 CPython 输出均已确认；但按本轮约束未编译运行 PyAdamas，实际 IR/运行时结果仍需后续允许构建时验证。

该问题不是 `5d4bc06f..HEAD` 新引入的逻辑；旧 `op_method.py` 中已有同名 `to_bytes_order()` 行为。本轮提交把实现迁移到 `intbytes.py` 并补齐关键字求值，因此在复查迁移代码时识别出来。

## 本轮提交改动的回归检查

### `to_bytes` 关键字求值顺序：修复正确，未发现新的顺序回归

`src/lower/intbytes.py:115-138` 现在先求 receiver，再按位置参数求值；随后按 `n.groups` 的源码顺序处理 `length=` 和 `signed=` 关键字。CPython 3.13/3.14 实测：

```text
signed-before-length: ['signed', 'length']
length-before-signed: ['length', 'signed']
```

这与新增测试 `tests/run/to_bytes_keyword_order.py` 一致。`byteorder` 目前只接受字面量或上述特殊 `Name`，没有可观察副作用；`length` 默认值为 1 也与 CPython 签名 `length=1, byteorder='big', *, signed=False` 一致。`signed` 布尔值经 `coerce(..., IR_INT)` 转成整数标志。

`method_ret_ty()` 把 `to_bytes` 返回类型从 `unknown` 改为 `bytes`（`src/lower/op_method.py:73-75`），与 `src/typecheck/main.py:75-76` 和 `gen_int_to_bytes()` 的 `"bytes"` 返回类型一致。运行时仍使用字节透明堆表示（C 层 `PaAdamasStr*`），但类型层不再把结果当作未知字符串；现有 `bytes` 方法链和 `pa_bytes_*` 调用可继续工作。

### 类对象相等分支：方向合理，但存在一个低置信待验证候选

新增代码位于 `src/lower/op_eq.py:793-796`：

```python
if lt.startswith("type[") or rt.startswith("type["):
    ceq = e_call_rt(m, f, "pa_class_eq_any", IR_BOOL, [va, vb])
    return e_cmp(...)
```

跨模块导入的同一类可能有不同的运行时对象指针，使用模块限定名比较可以修正指针差异。`pa_class_eq_any()` 首先比较指针，然后比较类名字符串（`runtime/selfhost/class_mod.py:209-236`）。

仍需构建后验证的边缘：

- 类限定名由模块运行时名和类名拼接（`src/lower/expr.py:24-26`）；同名嵌套类或同模块类重定义理论上可能得到相同名字。
- CPython 中类相等本质是身份相等；脚本确认同一模块内重定义后，旧类和新类 `is` 为 `False`，但 `__qualname__` 相同。
- 不过 `op_eq.py:784-786` 会先尝试 `gen_dunder_eq_v()`；若右侧用户类提供了可接受的 `__eq__`，反射调用会先于该类名分支。类注册表是否为每次类声明分配独立 cid、类型检查是否拒绝重复/嵌套同名类，也尚未通过运行产物确认。

因此将其列为 **P3 低置信候选/待验证线索**，而不是已确认的 P1/P2：只有在“同名类对象可同时作为 `type[C]` 参与比较、且没有可调用的反射 `__eq__`、运行时又仅按名字判定”的组合可达时才会产生错误结果。若后续允许运行，可构造嵌套同名类、模块级类重定义和跨模块同名类三组差分用例。

### `Any` 可调用字段：动态回退符合预期

`src/lower/op_method_a.py:980-985` 对 `unknown`/`Any` 类型的函数字段返回 `"unknown"`，使调用进入动态方法路径。该改动避免静态类型不足时错误生成固定签名调用；没有发现确定的错误结果或参数顺序回归。

## 仍存疑或需要后续运行验证

1. **float 真除法的整数操作数与溢出措辞**：当前静态路径对所有 `/` 都转 float 并直接发射 `divsd`。CPython 对 `1/0` 抛 `ZeroDivisionError`，对 `INT64_MIN/-1` 正常得到浮点结果。文档 `compatibility.md:208-230` 的 IEEE 契约覆盖除零；但 `223-225` 行把 `INT64_MIN / -1` 与整数 `//` 溢出并列，建议后续校正为整数整除场景，避免把 float 真除法和固定宽度整数溢出混为一谈。
2. **`str` 与 `bytes` 的动态/未知类型比较**：已知静态 `str`/`bytes` 交叉类型在 `src/lower/op_eq.py:703-720` 直接返回不等，符合 CPython。但 `docs/reference/compatibility.md:111-115` 仍概括为“bytes 和 str 比较 compares bytes”，没有限定 `unknown`/动态值或共享运行时表示的场景。本轮未运行动态字节串用例，无法确认 `pa_any_cmp` 对未知操作数是否总能按类型标签区分；建议补充 `str | bytes`、Optional 和 `Any` 比较测试。
3. **负数移位、固定宽度溢出、容器别名与增强赋值**：这些路径在 `5d4bc06f..HEAD` 中没有目标文件改动，第一轮的主要静态结论仍成立。本轮未重新执行这些场景的 PyAdamas 产物；负数移位计数、`INT64_MIN // -1` 的溢出/异常形式仍建议在允许构建后按当前后端和运行时助手做差分验证。
4. **未提交的 `intbytes.py` 不在用户列出的 12 个文件内**：它是 `op_method.py` 的直接被调实现，因此只作为调用链交叉证据审查；没有对整个 `intbytes.py` 做独立审计。

## 结论

- 第一轮 4 条发现：**已修复 2、已变化 1、仍存在 1**；无部分修复或无法确认项。
- 第二轮新识别的正式 P0/P1/P2 数量：**P0=0，P1=0，P2=1**（N1，窄触发的 `byteorder` 变量名/运行值混淆，静态证据较充分但未编译执行）。
- 另有 1 个 **P3 低置信待验证线索**：`type[C]` 相等分支仅按类名字符串比较，可能无法区分同名重定义或嵌套类；需结合类注册表、类型检查和实际运行确认可达性。
- 本轮提交的 `to_bytes` 关键字求值顺序、返回类型统一和 `Any` 可调用字段回退未发现明确回归。

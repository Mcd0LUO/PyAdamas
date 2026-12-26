# 动态值矩阵审计（R144）：None / False / 0 / 浮点 / 字符串 / big 经各传播边界

> 2026-12-26 归档：R144 动态值矩阵历史审计；当前动态值实现以 [dynamic-representation.md](../dynamic-representation.md) 为准。

> 2026-12-16，R144 本地候选（父提交 `0cd08ce8e2cc83856fddd2f3e8ac2cc96623f619`，本地 HEAD `99d86d86434a426bb09e30c7d158077eec506246`）。
> 环境：Linux 7.0.0-44-generic x86_64、CPython 3.14.4、自举编译器为 `build/r144/dev/pyadamas`（无 C++ 回退）。
> 相关：[长期路线图](../long-term-roadmap.md)、[动态值表示当前实现](../dynamic-representation.md)、[语言规范](../language.md)、[兼容性说明](../compatibility.md)。
>
> **0.953.0 状态更新（2026-12-19）**：本文是 R144 历史审计，下面的矩阵与 §4 记录的是 R144 实测，不随实现回改。0.953.0 已用 8 字节动态域规范单例盒关闭 §4.1（None/False/0 无标签）、§4.2（dict/set 键合并）、§4.3（边界收窄泄漏）与 §4.5（闭包字面量 0 的 None 语义），并把 `dict.get`/JSON/`Optional[unknown]` 边界纳入回归；实现与仍保留的静态 `Optional[int]`/16 字节方案边界见 [dynamic-representation.md](../dynamic-representation.md)。

## 1. 范围与方法

本轮把 `None`、`False`、`True`、`0`、`1`、`0.0`、`-0.0`、空串、普通串、`2.5`、big、NaN、±inf 放进动态域（静态类型为 `object` 或 `unknown`），沿着以下边界检查：

| 边界 | 探针形式 |
|---|---|
| 局部 / 参数 / 返回 | 接收 `object` 参数并直接返回 |
| 闭包捕获 / 闭包默认值 | 内层读取捕获变量；默认参数取捕获值 |
| 容器值 / 容器键 / set | `list[object]`、`dict[str, object]`、`dict[object, int]`、`set[object]` |
| 类字段 | 字段静态类型为 `object` |
| JSON 动态路径 | `json.stringify` / `type` / `as_bool` / `len` / `as_int` |
| 模块边界 | 模块级变量跨函数读写 |

每个值检查身份（`is None`/`is False`）、相等、真值、`isinstance`、哈希、算术（`+1`、`*2`、`+0.5`）、打印、`%r` 以及容器的成员查询与长度。输入程序为 `build/r144/matrix_probe3.py`（195 行输出，13 个值 × 14 个观察项）；结果保存在 `build/r144/matrix_probe3.out`。**矩阵中的 `json_err` 只表示该复合行失败**：`json.len` 对裸 `None`/`False`/`0.0`/`2.5`/NaN/inf 抛 `TypeError`，同行的 `json.stringify`/`json.type` 即使已经求值也不会打印。另用逐项探针验证了这些值的 `json.stringify`、`json.type`、`json.as_bool` 可用；见 §2 与 §3。

口径：所有探针由最终 `build/r144/dev/pyadamas` 生成，普通构建（非 ASan）。`# --- expect ---` 只用于回归文件 `tests/run/dynamic_integer_boxes.py`；矩阵本身没有 CPython 对拍，结论以探针输出和父提交对照为准。注意对裸标量（§3）动态读回与静态读回不完全相同：例如 `json.type(9e999 * 0 + 0.0)` 的 NaN 在动态参数里经 `json.type` 识别为 `int`（JSON 侧把 NaN 当整数兜底），而 `json.stringify` 仍输出 `NaN`；这是既有 JSON 动态路径的边界，不在本轮修复。

## 2. R144 已修复的范围

父提交 `0cd08ce8` 上，`next(iter([0]), None)` 的整数 0 用借用的 BIGINT 盒保存，以便与裸 0（None）区分。动态算术会走任意精度路径：

```python
import json
it = iter([0, 1])
a = next(it, None)
print(a + 9223372036854775807 + 1)   # R143: 9223372036854775808；R144: -9223372036854775808
d = {}
d[a] = 1
print(d[0])                         # R143: KeyError；R144: 1
```

R144 新增 8 字节、无堆出边的动态整数盒 `PYADAMAS_RC_ANYINT`（不移动既有 kind 编号），由 `pa_any_box_int` / `pa_any_int_box_value` 生产/解盒。`pa_next_default` 中的 0 默认值改用该盒，不再借用 BIGINT。运行期在打印、`str`/`repr`、真值、动态算术、比较、哈希、list/dict/set、动态索引、JSON 动态路径、RC/GC 叶子和诊断 kind 名称中识别 ANYINT；字典键路径在 `dict[object]`/`set[object]` 与 `dict[int, str]` 中把整数盒规范化为裸 int（并按 `key_own` 释放原盒引用）。

验证结果（普通构建，均以手写期望比较）：

- `tests/run/dynamic_integer_boxes.py` 的 `-O0` 和 `-O2` 与期望逐字节一致。该文件覆盖局部、参数、返回、闭包捕获、闭包默认值、类字段、list/dict 值、`dict[int, str]`、`set[object]`、排序、布尔盒、JSON 动态访问与 `json.len`。
- 在 R143 二进制上，该文件 `-O2` 的第 5 行输出 `9223372036854775808`，并在第 47 行（`d[0]`）抛 `KeyError`，与 R144 的期望不同；因此该回归确实锁住了本轮修复。
- 新增回归已加入 `tests/gate/quick.list`，同时作为 `tests/run` 成员进入 848 例的全量套件、ASan 全量、O0/O2 覆盖和门禁语料。

## 3. 矩阵结论（核心格）

以下 "R144" 列是 `build/r144/dev/pyadamas` 的实测。

| 值 | `is None` | `is False` | `== 0` | 真值 | `isinstance(..., int)` | 动态 `+1` | 容器值/键/集合 | 备注 |
|---|---|---|---|---|---|---|---|---|
| `None` | True | True | True | False | False | `1` | 与 0/False 同格 | 裸机器字表示；见 4.1 节 |
| `False` | True | True | True | False | True | `1` | 与 0/None 同格 | 同上 |
| `0` | True | True | True | False | True | `1` | 与 None/False 同格 | 同上 |
| `True` | False | False | False | True | True | `2` | 可区分 | `hash(True) != hash(0)` |
| `1` | False | False | False | True | True | `2` | 可区分 | — |
| `0.0` | False | False | True | False | False | `1.0` | 独立 | `str` 为 `0.0`；R144 时 `hash(0.0) != hash(0)`，R145 已统一（见 [R145 表示决策](../dynamic-representation.md)） |
| `-0.0` | False | False | True | False | False | `1.0` | 与 `0.0` 同键 | 打印/字符串保留符号 `-0.0`；哈希同 `0.0` |
| 空串 | False | False | False | False | False | TypeError（`str + int`） | 独立 | 容器中与 None 不同值 |
| 普通串 / `2.5` / big / NaN / ±inf | 见矩阵 | 见矩阵 | 按类型 | 按类型 | big 为 True，float 为 False | 按动态算术 | 独立 | NaN 与自身不等；big 动态算术保持任意精度 |

确认点：

- **int64 回绕保持**：`next(..., None)` 的 0 盒和布尔盒经 `+ 9223372036854775807 + 1` 都回绕到 `-9223372036854775808`，没有提升成 big。`0 - 1`、`0 * -1` 与普通 0 一致。
- **动态打印/字符串化**：`print`、`str`、`repr`、f-string 对整数盒输出 `0`；`%r`/`%s` 输出 `0`。`%d` 仍是既有 `TypeError: %d format: a number is required`。
- **身份**：整数盒让 `next(..., None)` 的实际 0 结果与默认值 `None` 区分开（`a is None` 为 False）；其它实参/返回值（True、1、浮点、字符串、big、NaN 等）的身份仍按各自类型/盒的既有行为，见矩阵原样输出。
- **容器**：`set[object]` 中整数盒与裸 0 互相命中；`dict[object]` 中整数盒键与裸 0 互相命中；`dict[int, str]` 规范化成裸整数键，不再出现两个键或悬空键。
- **JSON 动态路径**：整数盒经 `json.stringify`/`json.type`/`json.as_int`/`json.as_bool`/`json.len` 可用；`json.len` 对整数盒返回 1（与 BIGINT 数值兜底一致），对 `None`/`False`/裸 int 仍抛 `TypeError`（既有不统一，非本轮回归）。
- **RC/ASan**：全量 O0 ASan 848/0、7 个定向例 O0/O2 ASan+LSan 均通过；详见第 6 节。

## 4. 仍存在的边界与未修缺陷（R144 不声称修复；0.953.0 状态见各节）

### 4.1 动态域裸机器字无法区分 None / False / 0（R144 历史；0.953.0 已修）

裸 `None`、`False`、`0` 在静态 `object` 参数中的基础表示完全相同。实测（`show('param', ...)`）三者给出同一组结果：`y is None`、`y is False`、`y == 0`、`bool(y)`、算术、哈希、字典/集合成员都一致；只有经过 R144 新整数盒的 `next(..., None)` 结果才能把真实 0 与默认 `None` 分开。这是裸机器字表示的既有根因，**不是 R144 新增或修复的问题**；见 [兼容性说明](../compatibility.md) 的 "None 与 0" 行和 [R145 决策](../dynamic-representation.md)。

### 4.2 整数盒与 None 在 `dict[object]` / `set[object]` 合并（R144 历史；0.953.0 已修）

R144 把 ANYINT 键规范化为裸 0 后，键域中 `a` 与 `None`（以及 `False`）合并：

```python
def mk(): return next(iter([0]), None)
a = mk()
d: dict[object, int] = {}
d[a] = 1
d[None] = 2
print(len(d), d)          # R144: 1 {0: 2}；R143: 2 {0: 1, 0: 2}
s: set[object] = set()
s.add(a); s.add(None)
print(len(s))             # R144: 1；R143: 2
```

`dict[int, str]` 与 `list[object]` 的规范化是修复目标；但 `dict[object]`/`set[object]` 因裸 0 与 None 同值而合并。R144 选择了"容器键不再悬空、可互相查询"的局部正确性，没有解决身份语义；R145 必须用统一动态标签/所有权处理。

### 4.3 unknown → 静态 int / bool 仍泄漏盒指针（R144 历史；0.953.0 已修）

`unknown`/`object` 返回值到静态 `int`/`bool` 的隐式转换没有拆整数盒：

```python
def f(x: object) -> int: return x
def g(n: int) -> int: return n + 1
a = next(iter([0]), None)
print(f(a), g(a), int(a), bool(a))   # R144: 105758919549120 105758919549121 0 False
xs: list[int] = [0]; xs[0] = a; print(xs)  # R144: [105758919549120]
```

（`int(a)` / `bool(a)` 这两条是显式转换，结果正确；泄漏发生在静态 int/bool 目标上的隐式接收路径。）float/bool 盒也类似地泄漏为指针值。R143 与 R144 行为相同，属于未修的转换缺陷（P1）。

### 4.4 能力缺口与被拒编的路径

以下为 R144 实测（同一探针在 R143 与 R144 行为一致）：

| 路径 | R144 结果 |
|---|---|
| `%d`（动态整数盒） | 运行期 `TypeError: %d format: a number is required` |
| `%r` / `%s` | 输出 `0` |
| `type(a)` | 编译期 `unsupported: type() on unknown` |
| `format(a)` | 编译期 `unsupported: format() with one argument on unknown` |
| `repr(list[unknown])` | 编译期 `unsupported: repr on list[unknown]` |
| `abs(a)` | 编译期 `unsupported: abs on unknown` |
| 位移、位运算、`round` | 编译期拒编（既有能力缺口） |

这些是类型检查/降级的能力面，不是 R144 引入；本轮没有把它们包装成"已支持"。

### 4.5 闭包中字面量 0 的 None 语义（R144 历史；0.953.0 已修）

```python
def make(x: object):
    def cap() -> object: return x
    def dflt(y: object = x) -> object: return y
    return cap, dflt
r, d = make(0)
print(r() is None, r(), d() is None, d())  # R144: True 0 True 0
```

当闭包捕获或默认值是**字面量 0** 时，参数槽中它与 `None` 仍不可区分（`r() is None` 为 True）。本轮修复的整数盒来自 `next(..., None)`；闭包默认值/捕获中字面量 0 的 None 分类留给 R145。

### 4.6 既有 P0：返回两个函数的 tuple 会 SIGSEGV

```python
def make(x: object):
    def cap() -> object: return x
    def dflt(y: object = x) -> object: return y
    return cap, dflt
cap, dflt = make(None)
print(cap(), dflt())
```

R143 与 R144 都段错误（exit 139，`build/r144/bd_crash.py`）。这不是 R144 改动造成的回归，也没有在本轮修复；按路线图的"先保存失败样本"原则在这里留下最小复现。`build/r144/cap4.py` / `cap5.py` 是同一复现。

### 4.7 模块边界：本地 import 在当前自举构建中拒编

`tests/modules/basic/main.py` 与临时 `import helper` 在 R143、R144 均报 `unsupported: import ...`。因此本矩阵的"模块边界"只覆盖**单模块内的模块级全局变量**跨函数读写（见 `glob1.py`–`glob3.py` 探针；整数盒经全局槽仍保持 `0`/回绕）。本地多模块导入不在当前 native 门禁语料内，本轮**没有**也不声称覆盖跨模块动态值边界；内置/原生模块路径只通过 `import json` 测过。

### 4.8 其它未统一处

- `json.len` 对裸 int/bool/None/float 抛 `TypeError`，对 BIGINT 与 R144 的 ANYINT 返回 1；这是既有不统一。
- `dict[object]` 查询能用裸 0/None 互查，但对象身份不保留（见 4.2 节）。**0.953.0 起已修**：`dict[object]`/`set[object]` 中 `None` 独立，`False`/`0`、`True`/`1` 按 Python 值语义共享键并保留首次插入的键对象；见 `dynamic_none_bool_identity.py`。
- `unknown` 元素列表中的裸 `0` 仍然打印为 `0`，与 `None` 同形；R144 的 `tests/run/dynamic_integer_boxes.py` 当时写了 `[0, 1, 0]`。**0.953.0 起已修**：期望改为 `[0, 1, None]`，动态域 `None` 为规范单例盒、`0` 为裸整数。

## 5. 变更清单

运行期共 12 个文件（相对父提交）：

`runtime/rt_internal.h`、`rt_core.c`、`rt_gen.c`、`rt_diag.c`、`rt_any.c`、`rt_str.c`、`rt_format.c`、`rt_cpy.c`、`rt_list.c`、`rt_dict.c`、`rt_json.c`、`rt_class.c`。

新增长期回归：`tests/run/dynamic_integer_boxes.py`。

## 6. 验证数字（2026-12-16，实跑）

| 检查 | 结果 |
|---|---|
| 新回归 `-O0` / `-O2`（普通构建，手写期望） | 均逐字节一致 |
| 定向用例（7 个：新回归、R142 两个、R143 的 `next_default_ownership`/自定义迭代器两个/生成器忙态）`-O0`/`-O2` | native 7/7、standalone 7/7 均 ok |
| 定向 ASan + LSan，同样 7 例，`-O0`/`-O2` | native 7/7、standalone 7/7 均 ok，无 sanitizer 报告 |
| 全量 O0 ASan（`tests/run` 全语料） | **848 例，0 失败**；seed sha256 `d7026638…`，rt_asan sha256 `4d91cb75…` |
| 门禁 `--merge`（记录于 `build/r144/dev/gate-merge.json`） | failures `[]`；14 lanes 全部 rc=0；O0/O2 各 848 例、0 失败；`planned_generations = {selfbuild: 1}` |
| 单代自举 | 1 generation、19 units、`smoke_matches_cpython=true`、verdict `selfbuilt`、cache 未启用 |
| `tests/run_tests.sh` | **未用**：当前自举编译器报 `unknown option '--rebuild'`（既有工具/接口不匹配），因此改用手写期望与 standalone/门禁脚本 |
| difftest | **未跑**：本轮只改 `runtime/**` 与 tests/docs，没有 `src/` codegen 改动；按 AGENTS 第 4 节，纯运行期改动不触发 difftest |

全量 ASan 与门禁的原始 JSON 在 `build/r144/dev/`（`asan-all.json`、`gate-merge.json`、`selfbuild.json`），本机工作目录与临时产物未提交。

## 7. 教训

1. **局部盒只能是过渡**：ANYINT 修复了"整数 0 被 None 吞掉"的一条路径，但长度、哈希、转换和容器键仍各自维护一份识盒逻辑；每新增一个消费点就会漏掉类似 `json.len` 的边界。
2. **未知边界的验收要列格子**：本轮的 13 值 × 14 观察项比单一 `is None` 更早暴露了 `dict[object]` + `None` 合并与 `json.len` 的不一致。
3. **同一表示错误会在另一路径重现**：unknown→静态 int 的泄漏与闭包字面量 0 的 None 语义，都是"没有统一标签"的同一根因，不能靠继续加盒关闭。
4. **先保存失败样本**：双闭包 tuple 的 SIGSEGV 在矩阵审计中被发现；本轮不修，但保留最小复现，避免下一轮重复排查。

下一步见 [动态值表示当前实现](../dynamic-representation.md)：0.953.0 采用 8 字节动态域规范单例盒（`None` → `PYADAMAS_RC_JSONNULL`、`True`/`False` → `PYADAMAS_RC_JSONBOOL`，整数保持裸字）替代散装 ANYINT/BIGINT/JSON 盒；16 字节 `PaDynamic`、容器槽宽与跨模块动态 ABI 迁移仍未实施。

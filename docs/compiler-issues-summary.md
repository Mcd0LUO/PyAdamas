# 编译器问题汇总（PyAdamas 0.953.2 + pya numpy dogfood）

- 复现文件目录：`D:/code/py/pya-dogfood/compiler-issues/`（当前阻塞项 11–23、`lib*.py`、`repro_pkg/`）；已修复项归档在 `resolved/`（01–10）。
- 运行环境：`D:/code/py/PyAdamas/build/win/pyadamas.exe`（win64 目标，MinGW-w64）。
- 变更日志式的逐轮记录在 `D:/code/py/.workbuddy/memory/2026-12-25.md`，对拍脚本 `D:/code/py/pya-dogfood/test_numpy.py`。
- 注意：改动类布局（如新增 `__matmul__` 等方法/dunder）后，旧 `%TEMP%/pyadamas-sh-modcache` 可能出现 vtable 槽位错位，清掉该缓存目录再跑即可。

## 一、已修复（归档于 resolved/，验证通过）

| 编号 | 原问题 | 复现 |
|---|---|---|
| 01 | 模块成员表未建模：`from m import 常量` / `m.常量` 失败 | `resolved/01_module_const_member.py` + `lib01.py` |
| 02 | `isinstance(x, np.ndarray)` 通过模块别名报 `isinstance target shape` | `resolved/02_isinstance_module_attr.py` + `lib02.py` |
| 03 | 多分支返回 int/float/bool 被收敛为 float，标量类型丢失 | `resolved/03_return_type_convergence.py` |
| 04 | unknown 分支赋值给 float 槽触发 `E3101 machine: direct argument class mismatch` | `resolved/04_branch_assign_abi_mismatch.py` |
| 05 | 整数循环变量复用 + `+=` 推断成 float，报 `subscript index type float` / `augassign` | `resolved/05_int_loop_var_float_index.py` |
| 06 | 未标注形参类型从首个调用点推断，多态 helper 编译失败 | `resolved/06_param_type_inference_from_callsite.py` |
| 07 | `ifexp` 分支 `list[int]` / `list[unknown]` 类型不统一 | `resolved/07_ifexp_branch_types.py` |
| 08 | 模块函数 `*args` 转发报 `expr bin Starred` | `resolved/08_starred_forward.py` |
| 09 | 类实例切片 `a[1:3]` / `isinstance(k, slice)` 不支持 | `resolved/09_class_slice.py` |
| 10 | 与内建同名的导出函数（`np.round`）经包别名调用崩溃 | `resolved/10_builtin_name_collision.py`（`round` 已恢复可用） |

## 二、仍存在（11–23）

### 11. 切片赋值语法未降级
- 文件：`11_slice_assign_syntax.py`
- 症状：`a[1:3] = 9.0` 报 `E2001 unsupported: slice assign base Arr`。
- 绕行：`a.__setitem__(slice(1, 3), 9.0)` 可工作。

### 12. 混合返回 `__getitem__` 的后续下标
- 文件：`12_chained_index_after_slice.py`
- 症状：`__getitem__` 同时返回标量/容器（如切片返回 Box、整数返回 int）后，`s = b[0:2]; s[0]` 运行期报 `TypeError: object is not subscriptable`；给返回值加 `ndarray | generic` 联合注解也无效。
- 影响：`np` 数组切片后再下标（`b[1:3][0]`）不可用，需先赋值/转 ndarray。

### 13. 包重导出类的外部构造链接失败
- 文件：`13_reexport_class_ctor.py` + `repro_pkg/`（`__init__.py` 里 `from .impl import Thing`）
- 症状：`from repro_pkg import Thing; Thing(1)` 链接报 `undefined reference to pyadamas$repro_pkg$v$0$n$Thing`。
- 标注、`isinstance` 等非构造用法正常；`np.generic(...)` 等外部构造也受此影响（库内构造不受影响）。

### 14. 跨模块类运算符的标量右操作数传成 0
- 文件：`14_operator_scalar_rhs_main.py` + `lib14_op.py`
- 症状：`c + 2.0` 进入 `__add__(self, other)` 时 `other == 0`；显式 `c.__add__(2.0)` 正常。
- 触发条件：`other` 未标注 / `object` / `unknown`。
- 绕行：`other: int | float | "C"` 联合标注 + 无标注 helper 内 `isinstance` 分发（注意：`int | None` 联合另有把 0 当 None 的问题，见 20）。

### 15. 无返回注解/跨模块返回标量损坏
- 文件：`15_unannotated_return.py` + `lib15_ret.py`
- 症状：无 `-> float` 注解、跨模块返回浮点的 classmethod 返回 `4617315517961601024`（位模式）。
- 延伸（第 5 批新发现，未单独建文件）：
  - 模块函数（尤其无返回注解或混合返回 ndarray/list、ndarray/tuple）直接返回新建 `ndarray` 时，首元素变成指针位（如 `[1.2e-311, 2.0]`）；
  - 未注解函数返回 `(float, float)` 元组同理（见 22）。
- 绕行：所有对外返回 `ndarray` / `float` 的函数写明确返回注解，且避免同一函数混合返回 `ndarray` 与 `list`/`tuple`（`np.gradient` 因此改为统一返回 `ndarray`：1D 同形数组，2D 为 `(ndim, *shape)` 堆叠；`np.slogdet` 返回 0 维数组）。

### 16. slice 省略字段是 INT64_MIN 哨兵而非 None
- 文件：`16_slice_sentinel.py`
- 症状：`x[1:4]` 的 `slice.start=1, stop=4, step=-9223372036854775808`；`if k.start is not None` 判断失效。
- 绕行：与 `-9223372036854775808` 比较。

### 18. `float(generic scalar)` 失败
- 文件：`18_float_generic_scalar.py`
- 症状：`a[0]` 返回的包内 `generic` 标量传给 `float()` / `math.floor()` 报 `must be real number, not object`（`float()` 不走 `__float__` 或经动态返回丢失类型）。
- 绕行：先 `.tolist()` / `.item()` 取原生 float；测试 helper `to_f` 做了分发。

### 19. 动态接收者调用带 `*args` 的方法
- 文件：`19_dynamic_varargs_method.py` + `lib19_idx.py`
- 症状：`isinstance(v, m.Box)` 收窄后调用 `v.item()`（方法签名 `item(self, *args)`）报 `dynamic method call: method 'item' has a signature that cannot be called dynamically yet`，即使有 `isinstance` 收窄。
- 绕行：改用无 `*args` 的方法（如 `.tolist()`）或先给静态类型标注。

### 20. `int | None` 联合把 0 当作 None
- 文件：`20_optional_union_zero.py`
- 症状：`def f(x: int | None = -1)` 中 `f(0)` 走 `x is None` 分支。
- 影响：不能把 `axis: int | None = -1` 用于 NumPy 风格的 `axis=0` / `axis=None`；`np.sort` 改用 `axis: object = "last"` 哨兵。
- 另：未标注参数默认 `-1` 时传 `None` 会被强转成 0；默认 `None` 无标注可区分 0/None（`object` 标注同样可区分）。

### 22. 跨模块返回 `(float, float)` 元组损坏
- 文件：`22_xmodule_float_tuple.py` + `lib22_tuple_float.py`
- 症状：返回值两个浮点变成 int 位模式（`-4616189618054758400 4615063718147915776`）。
- 绕行：元组内改返回 0 维 `ndarray`（`slogdet` 已这么做）。

### 23. `np.nan` 放进 list 传给重导出函数闪退
- 文件：`23_nan_in_list_arg.py`
- 症状：`np.array([np.nan])` 段错误（rc=127）；`float("nan")` 正常、`np.full((2,), np.nan)` 正常。
- 注意：需在 `pya-dogfood` 根目录运行；从 `compiler-issues/` 子目录 `import numpy` 会先报 `unsupported: import numpy`。
- 绕行：测试用 `float("nan")` 局部变量。

## 三、其他限制/规避（无单独复现文件）

- **函数值形参不能调用**：`def apply_one(func, x): return func(x)` 报 `call argument count mismatch: func`；`apply_along_axis` / `fromfunction` 等回调 API 未实现。
- **动态 `**kwargs` 函数不能从包导出**（`sort` 一度用 `*args, **kwargs` 报 `模块成员表未建模`）；普通 `*args` / `*args+仅关键字` 可用（`meshgrid`、`broadcast_arrays`、`gradient` 的旧写法）。
- **混合返回类型损坏**：同一函数返回 `ndarray` 与 `tuple`/`list` 时（`average(returned=True)`、`unique(..., return_counts=True)`、`gradient` 旧实现）会损坏结果；已改为单一返回类型或显式 `ValueError`。
- **`np.abs` 内建同名冲突仍在**：导出的 `abs` 经 `np.abs(ndarray)` 调用返回 0 维垃圾值；库只导出 `np.absolute`。`np.round` 现已正常。
- **子目录 `import numpy` 失败**：`compiler-issues/` 内直接 `import numpy` 报 `unsupported: import numpy`；测试脚本需放在 `pya-dogfood` 根目录或 `numpy/` 包链中。
- **模块缓存过期**：改动 `_ndarray` 等类定义后必须清 `%TEMP%/pyadamas-sh-modcache`，否则旧 vtable 导致方法槽位错位（如 `.ravel()` 误调到 `__rmatmul__`）或结果异常。
- **`float()/math.*` 不认 generic 标量**（见 18）；NumPy 的 `np.float64` 可直接进 `math`，本实现需 `.tolist()`。
- **`np.gradient` 2D 容器类型差异**：返回 `ndarray`（stack）而非 `list`，`g[0]/g[1]` 语义与 NumPy 对齐，但 `isinstance(g, list)` 为假。

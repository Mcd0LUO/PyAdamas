# 编译器问题汇总（PyAdamas 0.953.2 + pya numpy dogfood）

- 复现文件目录：`D:/code/py/pya-dogfood/compiler-issues/`（当前无编号阻塞项；`lib*.py`、`repro_pkg/`）；已修复项为 01–10（归档在 `resolved/`）、11–16、18–20、22、23，以及第三节的函数值形参调用、混合返回类型、内建同名遮蔽、子目录本地模块导入、模块缓存依赖失效与 `math` 泛型标量实参。
- 运行环境：`D:/code/py/PyAdamas/build/win/pyadamas.exe`（win64 目标，MinGW-w64）。
- 变更日志式的逐轮记录在 `D:/code/py/.workbuddy/memory/2026-12-25.md`，对拍脚本 `D:/code/py/pya-dogfood/test_numpy.py`。
- 模块缓存：改动类布局（如新增 `__matmul__` 等方法/dunder）后无需手工清 `%TEMP%/pyadamas-sh-modcache`；缓存条目会记录传递依赖源码哈希并在依赖变化时自动重编（旧条目缺少依赖记录时会重编一次）。

## 一、已修复（验证通过）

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
| 11 | 类实例切片赋值语法未降级（`a[1:3] = 9.0`）：`src/lower/stmt.py` 将 `__setitem__` 检查前移并在 `gen_cls_setitem` 内调用 `gen_slice_value` | `11_slice_assign_syntax.py`、`tests/run/class_slice_setitem.py` |
| 12 | 混合返回 `__getitem__` 后续下标报 `object is not subscriptable`：`runtime/rt_dyn.c` 新增 `pa_dyn_call_getitem`，`runtime/rt_class.c` `pa_any_index` 分发 `PYADAMAS_RC_INSTANCE` | `12_chained_index_after_slice.py`、`tests/run/class_chained_getitem_float.py` |
| 13 | 包重导出类构造链接符号错误：`src/lower/pymodcls.py` `pymodcls_construct` 改为使用定义模块 `layouts[ci].mod/name` | `13_reexport_class_ctor.py` |
| 14 | 跨模块类运算符标量右操作数传成 0：`src/lower/op.py` `emit_pm_dunder2` 在 `pt` 为空/`unknown` 时按 `(pt or "unknown") != aty` 做转换 | `14_operator_scalar_rhs_main.py` |
| 15 | 无返回注解/跨模块返回标量损坏：`src/lower/pymodimp.py` 回退查同模块顶层函数返回类型，`src/lower/pymod_dispatch.py` 扫描顶层函数后补推未标注方法返回类型 | `15_unannotated_return.py` |
| 16 | slice 省略字段是 `INT64_MIN` 哨兵而非 `None`：`slice` 对象字段改用 Optional[int] 表示（`pa_dyn_none()` 单例），`.start`/`.stop`/`.step` 静态类型为 `int \| None`，`slice()` 按 CPython 语义处理 `slice(stop)` 与 `None` 参数，下标边界经 `pa_slice_bound_opt` 映射回运行时哨兵；`pa_is_slice` 兼容 exact-RC 无索引模式 | `16_slice_sentinel.py`、`tests/run/class_slice_getitem.py` |
| 18 | `float(generic scalar)` 失败：`runtime/rt_dyn.c` 新增 `pa_dyn_call_float`，`runtime/rt_any.c` `pa_any_to_f64`/`pa_any_to_f64_t` 支持 `__float__` | `18_float_generic_scalar.py`、`tests/run/class_chained_getitem_float.py` |
| 19 | 动态接收者 `isinstance(v, m.Box)` 后调用 `*args` 方法失败：`src/lower/assertions.py` `narrow_isinstance` 支持属性表达式类目标收窄 | `19_dynamic_varargs_method.py` |
| 20 | `int | None` 联合把 `0` 当作 `None`：改为使用永生 `pa_dyn_none()` 单例盒表示 `None`、裸 `i64` 表示整数（`runtime/rt_any.c`、`rt_str.c`、`rt_core.c`、`rt_format.c`、`src/lower/{base_a,ir,op_eq,match,print_call,call_c,itertools,cimport,expr2,stmt}.py`）；`Optional[bool]`/`Optional[float]` 仍维持原哨兵边界；lowering 改动按 `EmissionPolicy.dynamic_values` 门控，`--mode=canonical` 保留 R89 旧序列化形状 | `20_optional_union_zero.py`、`tests/run/optional_int_none_zero.py` |
| 22 | 跨模块返回 `(float, float)` 元组损坏：`src/lower/promote.py` 新增 `tuple_box_targets`，`src/lower/base_a.py` 与 `src/lower/infer.py` 避免未装箱浮点位泄漏 | `22_xmodule_float_tuple.py` |
| 23 | `np.nan`（负 quiet NaN `0xFFF8000000000000`）进 list 触发段错误：`runtime/rt_internal.h` 与 `runtime/rt_any.c` 用 `pa_nanbox_on || pa_nanbox_int_tag` 保护 tag 判别；另修 `stdlib/struct.py` `_d_bits` 对 NaN 返回 `lo = 1` 的低字节偏差（改为 `0`，与 IEEE-754 / CPython `000000000000f8ff` / `000000000000f87f` 一致） | `23_nan_in_list_arg.py`、`tests/run/neg_quiet_nan_list.py` |

说明：修复验证期间同时发现并修复 `runtime/rt_core.c` `gc_scan_registers()` 未清零 `jmp_buf`（Win64 `pa_win_setjmp` 仅写前 80 字节，尾段 176 字节未初始化栈字被保守 GC 误扫，触发 `closure_cycle_gc_skips_finalizer.py` 的 `refcount decrement on a freed object`），以及 `tests/runtime/dyn_meta_test.c` 补 `int pa_nanbox_on;` stub（修复 Linux 链接）。

## 二、仍存在（无编号阻塞项）

原 #16 已修复并纳入 `tests/run/class_slice_getitem.py`（含 `slice()` 构造与 `.start/.stop/.step` 为 `None` 的断言）。

## 三、其他限制/规避（无单独复现文件）

已修复（回归覆盖）：
- **函数值形参不能调用**（原 `apply_one(func, x)` 报 `call argument count mismatch: func`）：推断每轮刷新模块函数签名并保留未定形参元数，局部槽/形参遮蔽同名模块函数时按局部函数值调用；`tests/run/function_value_param.py`。
- **混合返回类型损坏**（同一函数返回类实例与 `tuple`/`list`）：返回类型擦成 `unknown` 时，固定 `tuple` 中的 float/bool/None 元素（含嵌套 tuple）按 unknown 域装箱重建；`tests/run/mixed_return_tuple_unknown.py`。
- **内建同名冲突**：用户函数/全局/局部绑定遮蔽 `abs`/`round`/`len`/`str`/`max`/`sum`/`issubclass` 等内建名时，名字调用优先命中用户绑定；`np.abs` 包属性路径复测已正常；`tests/run/builtin_name_shadowing.py`。
- **子目录 `import numpy` 失败**（原 `compiler-issues/` 内直接 `import numpy` 报 `unsupported: import numpy`）：`src/lower/pymod.py` 的 `pymod_local_source`/`pymod_root_candidates` 先对源路径取 `abspath`，从脚本所在绝对目录逐级向上找本地模块，不再依赖进程 cwd。
- **模块缓存过期**（改动类定义后旧 vtable 槽位错位）：`src/driver/mod.py` 为每个模块缓存写入传递依赖源码哈希（`deps` 文件），命中缓存前校验所有传递依赖；依赖类布局/源码变化时自动重编受影响模块。
- **`math.*` 不认 generic 标量**：`src/lower/native.py` 的 `mod_coerce_raw` 在 `float` 形参上对 `unknown`/`object`/`Any`/联合值走 `pa_any_to_f64`（支持 `__float__`），已知类且声明 `__float__ -> float` 时直接按 vtable 调用。

仍存在：
- **动态 `**kwargs` 函数不能从包导出**（`sort` 一度用 `*args, **kwargs` 报 `模块成员表未建模`）；普通 `*args` / `*args+仅关键字` 可用（`meshgrid`、`broadcast_arrays`、`gradient` 的旧写法）。
- **`np.gradient` 2D 容器类型差异**：返回 `ndarray`（stack）而非 `list`，`g[0]/g[1]` 语义与 NumPy 对齐，但 `isinstance(g, list)` 为假。

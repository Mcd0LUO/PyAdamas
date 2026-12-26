# 容器边界：来源 × 目标 × 操作

本页记录“近期一：容器边界”的现行契约与实现。核心规则是：**动态值进入静态容器视图前必须经过运行期检查；静态具体容器与可变动态容器不能共享同一份存储；失败必须发生在写入前，原对象保持不变。**

对应实现：`src/lower/base.py`（别名冲突与动态检查码）、`src/lower/base_a.py`（`check_list_actual` / `coerce_declared`）、`src/lower/container_inference.py`（裸容器注解识别）、`src/lower/op.py` / `op_eq.py`（字面量、参数入口守卫）、`src/lower/sequence_ops.py`（extend/切片批量写入、嵌套描述串与类稳定 id、dict 键值域标记）、`runtime/rt_class.c`（`pa_dyn_check` / `pa_dyn_check_dict` / `pa_dyn_check_nested`）、`runtime/rt_dict.c`（`DICT_F_*` 形状快照与编译器标记）。

## 1. 术语与表示

| 标记 | 含义 | 例子 |
|---|---|---|
| S | 静态具体容器 | `list[int]`、`list[str]`、`dict[str, int]` |
| H | 裸容器/类型洞 | `x: list = []`、`x: dict = {}`、未标注变量 |
| D | 开放动态容器 | `list[object]`、`list[unknown]`、`dict[str, object]`、`dict[unknown, unknown]` |
| L | 字面量/新建容器 | `[1, 2]`、`{"x": 1}`、`{**src}` |
| U | 未声明注解的变量/参数（推断类型） | `def f(xs): ...` 中的 `xs` |

裸 `list`/`dict` 注解是类型洞，不等同于显式 `list[object]`/`dict[str, object]`：洞可以被填成具体类型，因此对洞的初始化保留既有宽容行为（`name_bare_container_ann`、`strict_lit`）；显式动态注解走严格别名检查。

## 2. 来源 × 目标 × 操作矩阵

| 来源 → 目标 | 操作/入口 | 判定与动作 | 失败后原对象 | 实现 |
|---|---|---|---|---|
| S → 显式 D（同层或嵌套 list/dict） | 直接传参、方法、回调、返回值、字典字面量值、显式变量声明 | **编译拒绝**（诊断沿用 `int list cannot share storage with a mutable dynamic list`）；字面量 L、裸洞 H、未标注 U 豁免；`list[float]` 动态视图与 open 元素豁免 | 不生成可执行文件 | `list_alias_conflict` / `dict_alias_conflict` / `check_list_actual` / `check_dynamic_list_param` / `gen_dict_literal` / 返回路径 |
| D `list[unknown]` → S `list[int]` | 直接调用、方法、回调/间接调用、导入函数、显式参数入口、`extend`、切片赋值 | **运行期逐元素校验**（kind 5）；合法共享同一列表并允许写入；错配抛 `TypeError` | 校验先于写入，原列表不变 | `check_int_list_words`、`emit_dyn_list_param_guards`、`check_list_bulk_write`、`pa_dyn_check` |
| D `list[unknown]` → S `list[str]` / `list[bytes]` | 显式参数入口（含方法/回调/导入函数）、`extend`、切片赋值 | **运行期逐元素校验**（kind 6，按类型码 4/5）；合法共享；错配抛 `TypeError` | 校验先于写入，原列表不变 | `emit_dyn_list_param_guards`、`check_list_bulk_write`、`pa_dyn_check` |
| D `dict[...]` → S `dict[str, int]` / `dict[str, str]` | 直接调用、方法、回调、导入函数、显式 dict 参数入口、`{**src}` 解包 | **运行期逐键/值校验**（`pa_dyn_check_dict`，按 dict 元数据 `key_kind` / `key_own` / `val_own` / `packed_keys` 区分静态字面量、堆值与动态值）；合法共享或复制；错配抛 `TypeError` | 校验先于写入/更新，原字典不变 | `check_int_list_words` dict 分支、`emit_dyn_list_param_guards`、`gen_dict_unpack`、`pa_dyn_check_dict` |
| D → S `dict[..., float/bool/big]` | 同上 | 非空动态字典 **fail-closed** 抛 `TypeError`（不能仅改静态类型）；空字典允许通过；编译器创建的静态 float/bool/big 键值表带 `DICT_F_*` 标记，可正常通过 | 写入前拒绝 | `dyn_elem_check_code` kind 7、`pa_dyn_check_dict`、`dict_mark_bits` / `mark_dict_typed` |
| D `list[unknown]` → S 嵌套 `list[list[...]]` / `list[dict[...]]` | 直接调用、方法、回调、导入函数、显式参数入口、赋值、`extend`、切片赋值 | **运行期递归校验**（`pa_dyn_check_nested` 描述串 `l…`/`d…`）：逐层验证内层容器类型、标量表示、类实例与空容器；合法共享；任一层错配抛 `TypeError` | 校验先于写入，原对象与内层容器不变 | `dyn_desc_of`、`dyn_emit_nested_check`、`check_int_list_words`、`emit_dyn_list_param_guards`、`check_list_bulk_write`、`dyn_assign_check`、`pa_dyn_check_nested` |
| D `dict[...]` → S 嵌套 `dict[..., list[...]]` / `dict[..., dict[...]]` | 参数入口、赋值/返回、`{**src}` 解包 | **运行期递归校验**：外层键值元数据快路 + 内层容器递归检查；合法共享/复制；错配抛 `TypeError` | 校验先于更新/复制，原字典不变 | `dyn_desc_of`、`gen_dict_unpack`、`pa_dyn_check_nested` |
| D `list[unknown]` / `dict[..., unknown]` → S `list[Cls]` / `list[list[Cls]]` / `dict[str, list[Cls]]` | 参数入口、赋值、批量写入、解包 | **运行期类实例校验**（稳定类 id = 类限定名 FNV-1a 64，与运行期类元数据同口径）；本地类与导入的用户模块类均支持；错配抛 `TypeError` | 校验先于写入，原对象不变 | `cls_boundary_hash`、`dyn_desc_of`（`c<id>;`）、`pa_is_instance_of`、`pa_dyn_check_nested` |
| D → S Optional 元素容器 | 传参/返回/批量写入 | 沿用既有 Optional 数值容器守卫路径，不叠加新检查 | 守卫先于写入 | `dynamic_numeric_optional_container_guard*` |
| D → D | 任意传递/写入 | **共享存储**，不重建、不转换 | 无失败路径 | 既有动态表示 |
| L / H / U → 任意 | 字面量构造、裸洞初始化、推断参数 | 字面量按目标构造；裸洞允许空容器填充；未标注推断参数保留既有宽容入口守卫 | 无失败路径 | `gen_list_typed_literal`、`gen_dict_unpack`、`emit_dyn_list_param_guards` |
| 静态 float 列表 ↔ 动态视图 | 传参/批量写入 | 保留 `elem_kind=4` 动态写入守卫；不按静态具体别名拒绝 | 守卫先于写入 | `list_alias_conflict` 豁免、`pa_dyn_list_arg_check` |

## 3. 检查、装箱、借用与转移约定

- **检查**：静态别名冲突在编译期拒绝；动态到静态的标量元素（int/str/bytes）与字典键值在运行期检查。`list[int]` 用 kind 5，`list[str]/bytes` 用 kind 6，`dict` 用 `pa_dyn_check_dict`；float/bool/big 目标检查编译器标记（静态类型表通过、动态表 fail-closed）。嵌套容器与类元素通过前缀描述串（`i/s/b/f/o/g/?/c<id>;/l<e>/d<k><v>`）调用 `pa_dyn_check_nested` 递归校验；字典键值先走 `key_kind` / `key_own` / `val_own` / `packed_keys` 元数据快路，再按需逐项检查。
- **字典键值域标记**：`DICT_F_KEYFLOAT/KEYBOOL/KEYBIG/VALFLOAT/VALBOOL/VALBIG` 由编译器在建表、提升和复制路径设置（`dict_mark_bits` / `mark_dict_typed`），`dict_refresh_flags` 在形状刷新与 packed 化时保留；未标记的动态字典保持 fail-closed。
- **装箱/转换**：动态 `int`/`str`/`bytes` 在确认类型码后按既有表示共享，不因“改成静态类型”而假定表示相同。`{**src}` 构造新字典时先校验，再通过 `pa_dict_update` 复制；`extend`/切片/下标写入先校验再修改。
- **借用/共享**：静态具体容器与显式动态容器不共享同一存储（编译拒绝）；动态容器通过检查后进入静态参数视图时共享同一对象，写入对原对象可见。裸洞、字面量和未标注推断参数保留既有的开放/推断语义。
- **转移/失败状态**：所有运行期守卫都放在写入、`append`、`extend`、切片赋值和字典更新之前；失败抛 `TypeError`，调用者持有的原列表/原字典不变。测试见 `tests/run/container_boundary_equiv.py` 与 manifest 中的跨模块用例 `run/container_boundary_import.py`。

## 4. 当前覆盖与验证

- 新增 `tests/run/container_boundary_equiv.py`：同一动态列表/字典经直接传参、方法、回调写入的合法值、错配值和失败后原对象检查；覆盖 `list[int]`、`list[str]`、`dict[str, int]`、`dict[str, str]`、`dict[str, float]`、`extend`、切片赋值、字典解包，以及第二阶段新增的 `list[list[int]]`、`list[list[str]]`、`list[dict[str, int]]`、`dict[str, list[int]]`、`dict[str, list[str]]`、`dict[str, dict[str, int]]`、空内外层容器、本地类 `list[Item]` / `list[list[Item]]`、嵌套解包/赋值/`extend` 与静态 float/bool/big 字典参数入口。
- manifest 跨模块用例 `run/container_boundary_import.py`：导入函数与间接函数值（`f = helper.write_int`）的列表/字典边界合法与错配路径；新增跨模块嵌套容器与导入类元素（`list[Box]`、`list[list[Box]]`、`dict[str, list[Box]]`）合法/错配路径。
- 实跑口径（Windows，`build/win/pyadamas.exe`）：
  - `python tools/table_suite.py --compiler build/win/pyadamas.exe --opt 0 --topic containers --jobs 8 --json ...` → `selected=117 ok=99 skipped=18 failed=0`
  - 同命令 `--opt 2` → `selected=117 ok=99 skipped=18 failed=0`
  - 相关回归主题 `p0_reject`、`typing`、`misc_container`、`p0_test_nested_list_aliases`、`p0_test_imported_bare_list_stays_open`、`p0_test_dict_*`、`p0_test_imported_mapping_promotions`、`p0_test_dynamic_float_list_view`、`collections`、`functions`、`classes`、`run/nested_container_promote.py` 等 22 个相关用例均通过。
  - 探针矩阵（仓库外临时用例）覆盖静态→动态拒绝（list/dict 顶层与嵌套）、动态→静态 list/dict/嵌套合法/错配、失败后原对象不变、跨模块直接/间接调用、静态 float/bool/big 字典参数、嵌套 bool/big 列表。

## 5. 已知边界与下一步

- 嵌套描述串当前覆盖 `int/str/bytes/float/bool/big`、本地类、导入用户模块类、`list[...]`、`dict[...]`；内层为 `Optional`/联合、元组、集合、函数、标准库原生类等未建模目标时 `dyn_desc_of` 返回空串并跳过新描述检查（保持既有行为，不新增 fail-closed）。
- 跨模块类稳定 id 依赖 `cls_id_hash` 与运行期类元数据第 8 字同口径；标准库原生类（`PY_MODULE_PATHS`）暂不进入描述串类校验，留待后续按类布局补全。
- 字典参数入口守卫与嵌套检查会在需要时遍历条目；标量键值已走 `key_kind` / `val_own` / `packed_keys` 快路，后续可在证明静态同型调用安全时缓存校验结果或跳过调用点已知同型的检查。
- 动态嵌套内层为 `list[float]` 时仅接受 `elem_kind=4`（静态 float 列表）或空表；动态混合内层列表保持 fail-closed。运行时自行创建（非编译器建表路径）的 float/bool/big 键值字典不带 `DICT_F_*` 标记，入口守卫仍按动态表 fail-closed。
- 后续继续补齐：更多标准库/导入模块边界、嵌套别名、`dict` 解包源为 `list[unknown]` 值时的嵌套转换、`Optional` 目标组合，以及把探针矩阵中尚未进入 `tests/run` 的路径转为固定用例。

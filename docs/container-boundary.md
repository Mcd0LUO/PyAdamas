# 容器边界：来源 × 目标 × 操作

本页记录“近期一：容器边界”的现行契约与实现。核心规则是：**动态值进入静态容器视图前必须经过运行期检查；静态具体容器与可变动态容器不能共享同一份存储；失败必须发生在写入前，原对象保持不变。**

对应实现：`src/lower/base.py`（别名冲突与动态检查码）、`src/lower/base_a.py`（`check_list_actual` / `coerce_declared`）、`src/lower/container_inference.py`（裸容器注解识别）、`src/lower/op.py` / `op_eq.py`（字面量、参数入口守卫）、`src/lower/sequence_ops.py`（extend/切片批量写入）、`runtime/rt_class.c`（`pa_dyn_check` / `pa_dyn_check_dict`）。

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
| D → S `dict[..., float/bool/big]` | 同上 | 非空动态字典 **fail-closed** 抛 `TypeError`（不能仅改静态类型）；空字典允许通过 | 写入前拒绝 | `dyn_elem_check_code` kind 7、`pa_dyn_check_dict` |
| D → S Optional 元素容器 | 传参/返回/批量写入 | 沿用既有 Optional 数值容器守卫路径，不叠加新检查 | 守卫先于写入 | `dynamic_numeric_optional_container_guard*` |
| D → D | 任意传递/写入 | **共享存储**，不重建、不转换 | 无失败路径 | 既有动态表示 |
| L / H / U → 任意 | 字面量构造、裸洞初始化、推断参数 | 字面量按目标构造；裸洞允许空容器填充；未标注推断参数保留既有宽容入口守卫 | 无失败路径 | `gen_list_typed_literal`、`gen_dict_unpack`、`emit_dyn_list_param_guards` |
| 静态 float 列表 ↔ 动态视图 | 传参/批量写入 | 保留 `elem_kind=4` 动态写入守卫；不按静态具体别名拒绝 | 守卫先于写入 | `list_alias_conflict` 豁免、`pa_dyn_list_arg_check` |

## 3. 检查、装箱、借用与转移约定

- **检查**：静态别名冲突在编译期拒绝；动态到静态的标量元素（int/str/bytes）与字典键值在运行期检查。`list[int]` 用 kind 5，`list[str]/bytes` 用 kind 6，`dict` 用 `pa_dyn_check_dict`；float/bool/big 目标非空即拒绝。
- **装箱/转换**：动态 `int`/`str`/`bytes` 在确认类型码后按既有表示共享，不因“改成静态类型”而假定表示相同。`{**src}` 构造新字典时先校验，再通过 `pa_dict_update` 复制；`extend`/切片/下标写入先校验再修改。
- **借用/共享**：静态具体容器与显式动态容器不共享同一存储（编译拒绝）；动态容器通过检查后进入静态参数视图时共享同一对象，写入对原对象可见。裸洞、字面量和未标注推断参数保留既有的开放/推断语义。
- **转移/失败状态**：所有运行期守卫都放在写入、`append`、`extend`、切片赋值和字典更新之前；失败抛 `TypeError`，调用者持有的原列表/原字典不变。测试见 `tests/run/container_boundary_equiv.py` 与 manifest 中的跨模块用例 `run/container_boundary_import.py`。

## 4. 当前覆盖与验证

- 新增 `tests/run/container_boundary_equiv.py`：同一动态列表/字典经直接传参、方法、回调写入的合法值、错配值和失败后原对象检查；覆盖 `list[int]`、`list[str]`、`dict[str, int]`、`dict[str, str]`、`dict[str, float]`、`extend`、切片赋值、字典解包。
- manifest 跨模块用例 `run/container_boundary_import.py`：导入函数与间接函数值（`f = helper.write_int`）的列表/字典边界合法与错配路径。
- 实跑口径（Windows，`build/win/pyadamas.exe`）：
  - `python tools/table_suite.py --compiler build/win/pyadamas.exe --opt 0 --topic containers --jobs 8 --json ...` → `selected=117 ok=99 skipped=18 failed=0`
  - 同命令 `--opt 2` → `selected=117 ok=99 skipped=18 failed=0`
  - 相关回归主题 `p0_reject`、`typing`、`misc_container`、`p0_test_nested_list_aliases`、`p0_test_imported_bare_list_stays_open`、`p0_test_dict_*`、`collections`、`functions`、`classes` 均通过。
  - 探针矩阵（仓库外临时用例）覆盖静态→动态拒绝（list/dict 顶层与嵌套）、动态→静态 list/dict 合法/错配、失败后原对象不变、跨模块直接/间接调用。

## 5. 已知边界与下一步

- 嵌套容器的深层元素校验仍是后续阶段：`list[list[...]]` / `dict[..., list[...]]` 当前外层别名检查已覆盖，动态内层逐元素/逐键的递归检查尚未全部落地。
- 类实例元素/键的 `kind 2` 运行期校验已有基础分支，但 list 显式类元素入口守卫、跨模块类布局尚未逐一补齐。
- 字典参数入口守卫为保持 fail-closed 会对每个非空字典做元数据/元素检查；后续可在证明静态同型调用安全时做性能收敛。
- 后续继续补齐：更多标准库/导入模块边界、嵌套别名、`dict` 解包的嵌套值与 `Optional` 目标组合，以及把探针矩阵中尚未进入 `tests/run` 的路径转为固定用例。

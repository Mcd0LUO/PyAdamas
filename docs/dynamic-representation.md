# 动态值表示：8 字节规范单例盒与未迁移的 16 字节方案

> 状态（2026-12-19，0.953.0 开发线）：动态 `object` / `unknown` 域已采用**8 字节规范单例盒**根治
> `None` / `False` / `0` 无标签同机器字的历史包袱。静态类型域（`int` / `bool` / `None`）仍按静态
> 机器字表示；**16 字节 `PaDynamic`、容器槽宽（仍 8 字节/槽）与跨模块动态 ABI 迁移均未实施**，
> 也不再是当前落地路线的一部分。R144 的整数盒只解决了 `int` 溢出/标签问题，不是完整方案。

## 当前实现（0.953.0）

8 字节机器字在动态域中的编码：

| 动态值 | 机器字编码 | 所有权 / 生命周期 |
| --- | --- | --- |
| `None` | 进程内唯一不可变的 `PYADAMAS_RC_JSONNULL` 单例盒 | interned，永不释放；`None is None` 恒真 |
| `True` / `False` | 进程内唯一不可变的 `PYADAMAS_RC_JSONBOOL` 单例盒（payload 1 / 0） | interned，永不释放；布尔恒等成立 |
| `int`（含 `0`、`1`） | 裸机器字 | 直接值，无箱 |
| `float` | `PYADAMAS_RC_CPYFLOAT` 盒 | RC 堆值（沿用既有实现） |
| `str` / `bytes` / 容器 / 实例 | RC 堆对象指针 | 沿用既有所有权规则 |

- 编码入口：静态↔动态边界由 lowering 的 `coerce` / `coerce_receiver` 生成转换。`None` 进
  `unknown` 发 `pa_dyn_none()`，`bool` 发 `pa_dyn_bool(v)`；`Optional[非数值 T]` 与 `unknown`
  之间通过 `pa_dyn_from_optional` / `pa_dyn_to_optional` 编解码。`int | None` 自 compiler-issues
  #20 起也用 `pa_dyn_none()` 表示 `None`、裸 `i64` 表示整数（正常构建；`--mode=canonical`
  保留 R89 旧形状）；`slice` 对象的 `start`/`stop`/`step` 字段同样采用该 Optional 表示（#16）；
  `Optional[bool]`/`Optional[float]` 仍按静态域 `False`/`0.0` 空值约定处理
  （见下「仍保留的边界」）。
- JSON：`json.parse` 的 `null` / `true` / `false` 与语言 `None` / `True` / `False` 共用同一组
  规范单例；`json.stringify`、`str`、`repr`、`print`、`isinstance`、身份/相等判断一致。
- 动态操作：`pa_any_is_none` 只认 `None` 单例（及 NaN-box 路径的 None 标签），不再把裸 `0`
  当 None；动态相等按 Python 值语义处理 `0 == False`/`0 == 0.0`（真）与 `0 is False`（假）。
- 容器键：`dict[object]` / `set[object]` 保留 Python 的等值/哈希行为（`None` 独立；
  `False` 与 `0`、`True` 与 `1` 等值共享键并保留首次插入的键对象），键的打印与 `is` 不再混同。
- 控制流与默认值：函数/方法默认值、跨模块模块函数与模块类方法缺省实参、`dict.get` 缺失、
  `Optional[unknown]` 打印/`str`/`repr`、闭包捕获字面量 `0`、生成器/异步生成器 `send(None)` 等
  边界发送/返回动态域时统一使用规范单例盒，不泄漏裸 `0`。
- 槽类型状态机：`unknown` 局部槽不再在写点被升级成裸标量类型，避免跨分支先后写入 `None` /
  `bool` 与标量时同一槽混用两种编码（`argparse` 的 `dp = None` 分支即此类回归）。

## 已验证的动态域矩阵

回归用例：`tests/run/dynamic_none_bool_identity.py`（已加入 `tests/gate/quick.list`），
并更新了旧期望：`tests/run/dynamic_integer_boxes.py`、`tests/run/517_json_dynamic.py`。

覆盖：

1. 动态 `object` 值展示：`print` / `str` / `repr` 对 `None`、`True`、`False`、`0`、`1`、`0.0`、
   浮点、字符串及空串的输出；`bool()` 真值与 `isinstance(..., bool/int/... )`。
2. 身份与相等：`is` / `is not` / `==` / `!=`，含静态 `None` 与动态值的比较、链式比较。
3. 容器：`list[object]`、`tuple[object, ...]`、`dict[object, int]`（键合并/顺序/长度）、
   `set[object]`（`len`/`in`）；`dict.get` 区分存在值 `0` 与缺失 `None`。
4. JSON：`parse` 后的 `null`/`true`/`false` 的 `is`/`==`/`bool`/`isinstance`/`stringify`/`str`/`repr`。
5. 边界：`Optional[unknown]` 的 `str`/`print`、typed `to_int`/`to_bool`、`list[int]`
   写入动态 `0`、闭包捕获/默认字面量 `0`、生成器与异步生成器 `yield`/`send` 的 `None`/`False`/`0`。

## P20–P21：数值查询与挂起点

- `dict[K, int/float/bool].get(k)` 先判断命中，再装箱；缺失才返回 `None`。异型默认值先求值一次，命中时保留原值类型，同型默认值仍走静态路径。
- `next` 的异型默认值与 `anext` 的双参形式共用动态标量规则。异构 `yield` 不做算术提升；`False`、整数和浮点在消费者端仍可区分。
- 闭包的间接调用结果只登记一次。直接 `await` 链从叶帧开始取消，解绑到重新入队之间保活；子协程若捕获取消并返回，父层接收该结果。
- [差分矩阵](../tests/diff/semantic_cases.py)覆盖键删除、重插、扩容与展开；双闭包共享同一对象，退出作用域只析构一次。
- 委托生成器重复关闭只执行一次内外清理；异步迭代提前退出后显式重复关闭，随后取值返回默认值。三层取消分别验证异常外传和内层捕获取消后正常返回。

## 仍保留的边界

- **静态数值可空槽**：`int | None` 已用永生 `pa_dyn_none()` 单例盒区分 `None` 与 `0`（compiler-issues #20；局部/全局、默认参数、返回值、类字段、`list`/`dict`、动态边界、`str()`/`print`/下标/tuple 元素均按新表示工作；`--mode=canonical` 保留 R89 旧 `0` 空值形状）；`Optional[bool]`/`Optional[float]` 仍用 `False`/`0.0` 作空值（P35 未改槽宽/ABI）。动态 `object/unknown` 中的带标签 `None` 写入 `Optional[bool]`/`Optional[float]` 槽时抛确定 `TypeError`（不再把动态盒子当整数/地址）；动态非字符串写入 `Optional[str]` 同样拒绝。`list[object]/list[unknown]` 直接赋给 `Optional[bool]`/`Optional[float]` 元素容器时在赋值边界拦截带标签 `None`；`list[int | None]` 因共享同一单例盒可直接接收动态 `None`/整数。`in list[int | None]`、`repr(int | None)` 与 `Optional[bool]`/`Optional[float]` 的旧数值 Optional 限制仍是明确 `E2001` 拒绝；未递归解码的嵌套容器与逐元素重建仍待表示/ABI 评审。
- **全局重绑定**：未标注的模块字典在不同具体数值类型之间重绑定会报错，避免沿用第一次的布局并静默截断。需要混存时可显式使用 `dict[K, object]`。
- **容器槽与跨模块 ABI**：容器元素仍为 8 字节槽，跨模块模块函数/模块类接口仍以简化静态类型
  表传递，不携带逐元素运行时标签；混合动态域容器依赖规范单例约定而非逐值 tag。
- **16 字节 `PaDynamic` 方案**：曾作为长期提案（统一 tag+payload、容器槽同步加宽、全 ABI
  迁移）；因迁移面与成本未实施，当前文档与实现以 8 字节规范单例盒为准。
- **既有能力缺口**：`hash(None)` 等动态内建仍未接入；本地模块导入（相对/绝对本地 `.py`）
  仍按既有文档拒编；`set[object]` 直接 `print` 仍沿用 `sets.py` 既有 stage0 口径
  （`<set object>`），语义通过 `len`/`in`/容器测试验证；静态注解到 `bool`/`float` 的强制
  转换仍按语言既有规则执行（不等同 CPython 忽略注解）。

## 为什么不用 R144 的整数盒继续加特例

R144 的 `PYADAMAS_RC_ANYINT` 只给溢出整数加盒，`None`/`False`/`0` 仍是同一个裸 0；继续为零散
标量加特殊盒会让相等/哈希/字典键/JSON 与类型内省到处分叉，且无法让 `is`/`isinstance`/`repr`
统一。0.953.0 改为把两个需要唯一身份的标量（`None`、`bool`）定为不可变规范单例，整数保持裸字，
这样动态域语义与 CPython 对齐，同时避免一次性推进 16 字节容器槽与全跨模块 ABI 的高风险迁移。

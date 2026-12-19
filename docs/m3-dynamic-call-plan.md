# M3 第二步：动态方法调用的 lowering（0.874 设计 / 0.875 已实现）

> **状态：0.875 方法调用已落地；0.877 属性读已落地、cache 升级 2 路。** 实现与本文一致：名字表条目 5 字（含 flags/min/max）、
> `pa_dyn_resolve_site` 单态缓存 + 可调用性校验、降级走 `call.rt pa_dyn_resolve_site` +
> 统一约定间接调用；float 签名/关键字实参暂不支持（运行期 TypeError）。**尚未做**：
> ~~per-method 动态入口包装器（放开 float 签名）~~（0.878 完成）、~~多态 inline cache~~（2 路，0.877）、~~动态属性读~~（字段，0.877）。~~属性写~~（字段，0.879）、~~Win64 包装器~~（`src/backend/win64.py` 的 `abi_emit_dynw_win64`，25bdfe20 完成）、property/dict、>5 参。

> 0.873 已把数据层做完（类名字表 + 模块注册 + 运行期 MRO 解析）。这一步让
> `unknown 接收者.method(...)` 从编译错误变成**可运行**的动态调用，并带单态 inline cache。

## 1. 调用点形状

```python
first = xs[0]          # first: unknown
first.get()            # 目前报「method not supported」
```

lowering 目标 IR：

```
clos = CallRt DynResolveSite(site_id, self, name_str)   # 返回 2 字闭包指针 {code, n_caps}
r    = Call(a=clos, args=[self, *args], dyn_boxed_args=?)
```

- `DynResolveSite` 在运行期按 `site_id` 查/填单态缓存（`{cid, fn}`），并返回指向
  该缓存里闭包槽的指针；`Call` 复用现有统一调用约定（实参放整型寄存器、返回值在 %rax、
  float 实参按 unknown 域装箱由 shim/包装器解盒）。
- 每个调用点一个 `site_id`（lowerer 计数），缓存由运行期固定数组托管（无需为每个
  调用点发 .bss）。

## 2. 方法侧：动态入口包装器（关键安全点）

真实方法体的 ABI 是按**静态签名**排的（float 走 xmm、int 走 GPR、返回值 float 在 xmm0）。
动态调用点不知道签名，直接按统一约定调用会错位。因此 codegen 为每个「可动态调用」的方法
发一个**动态入口包装器**（独立符号，正常函数帧 + CFI）：

- 入口：统一约定（self + 参数都按 8 字节字，浮点按 unknown 域装箱）；
- 体内：按真实签名把字解包——float 参数用 `pa_dyn_unbox_f64`，其余直接搬；
- 调用真实方法体（静态 vcall：包装器是 per-class 的，self 类型已知）；
- 返回：float 结果用 `pa_any_from_f64` 装箱，其余原样（None → 0）；
- 名字表里存包装器地址（不是方法体地址）。

## 3. 可动态调用条件（编译期标记）

名字表条目扩展为 `{name, slot, wrapper, min_args, max_args, flags}`：

- `flags` 位：has_float_params / has_float_ret / has_varargs / has_kwonly / has_defaults；
- 运行期 `DynResolveSite` 命中后检查：`argc` 在 [min_args, max_args] 且没有 float 相关
  不安全位；不满足时**抛 TypeError**（而不是静默错值）——这是 M2「正确性优先」的延续。
- 支持上限：self + 5 个参数（整型寄存器用尽后不做动态调用；报错并给出标注/isinstance 出路）。

## 4. 单态 inline cache

`pa_dyn_slot_cached(cache, vt, name)` 已实现（0.874）。`DynResolveSite` 内部就是它的
实例版：

1. 取 `obj` 的 vtable → `meta[8]` 稳定类 id；
2. 与 site 缓存的 cid 比较，命中直接返回包装器；
3. 未命中走 MRO 名字解析，校验可调用性后回填（类变化覆盖缓存 = 单态，语义正确，
   多态场景退化为每次解析，下一步再做 2–4 路缓存）。

## 5. 测试

- 正例：`first = xs[0]; first.get()`（xs 为 Any/list[Any] 元素）在 int 返回方法上跑通，
  与静态版逐字节一致；
- 负例：float 参数/返回方法、缺省参数调用不匹配 → 运行期 TypeError（消息含方法名与出路）；
- 缓存：同一调用点先后两种接收者类，结果都正确（覆盖缓存路径）；
- `PYADAMAS_DEBUG_DYN=1` 可观察 lookup/cache 命中。

## 6. 后续

- 多态 inline cache（2–4 路）；
- 动态属性读（`obj.attr`）走同一张表 + 缓存；
- 与 M2 Any 规则合并：显式 Any 成员访问默认走这条动态车道，隐式 unknown 仍报错。

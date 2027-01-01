# 02 类型检查与 IR（第二轮）

审计日期：2027-01-01。基线 `HEAD=8aecaa18`（"Fix P13-P15 runtime/backend findings and lowering/type edge cases"），工作树中 `src/typecheck/`、`src/ir/` **无未提交改动**（`git status --porcelain -- src/typecheck src/ir` 为空）。

## 覆盖范围

- 自 `5d4bc06f..HEAD` 本分区共有 5 个提交（`9aa509dd`、`9aa509dd..8aecaa18` 中的 `9aa509dd`、`fe838042`、`c5901edb`、`3786cfa9`、`8aecaa18`），改动 8 个文件、约 `+214/-54`：
  `ir/model.py`、`ir/verify.py`、`typecheck/{decl,expr,main,methods,stmt,typecheck}.py`。
  `ir/{analysis,calls,copies,flow,frontier,memoryssa,optmeta,ownership,phi_simplify,rc_verify,replace,scalar}.py` 与第一轮相比**无改动**。
- 本轮复查了上述 8 个文件的完整 diff，并按调用链重读关键函数现行代码（`methods.call_ty/check_call_sig/class_ctor_ty`、`main.method_ty/builtin_ty/check_funcdef`、`expr.check_annassign/assign_name/subscript_assign/class_is_sub`、`stmt.collect_module/collect_targets/scan_self_writes`、`typecheck.{t_ann,tc_assignable,join_ty,fixed_low,ann_ty,pat_names}`、`verify.{verify_resources,verify_definitions}`、`model.ir_func_check`）。
- 第一轮的 6 条发现（1 P1 + 5 P2）逐条复核。
- 轻量脚本（均为只读 CPython 3.13.16，不 import 编译产物、不写仓库）：
  - `scripts/02-typecheck-ir/cpython_semantics.py`：核对负整数字面量 AST、`dict.get/pop/setdefault`、`sum/divmod/round/pow`、`**` 重复绑定/缺参、闭包作用域等 CPython 行为。
  - `scripts/02-typecheck-ir/syntax_check.py`：用 `ast.parse` 对 21 个 shard 做语法检查，结果 **21/21 OK**（仅语法，不执行、不生成 `__pycache__`）。
- 未运行 gate/`--merge`/编译；新增回归测试只静态阅读（`tests/run/dict_unpack_call.py`、`int64_min_literal.py`、`method_keyword_args.py`、`tests/fail/method_unexpected_keyword.py` 等），未实际执行 PyAdamas。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| F1 | **P1** | `**dict` 解包调用被误报缺参/意外关键字 | **已修复** | `methods.py:874-893`（`kw_star`，`'**'` 不再入 `kw_names/kw_nodes`）、`922`（传入）、`972`（形参）、`1044-1054`（`kw_star!=0` 时跳过两处必填循环）；类构造 `methods.py:354,372,936,948`；方法 `main.py:33-60`、`decl.py:276-331` | 静态+CPython 语义脚本；回归用例 `tests/run/dict_unpack_call.py` | 普通函数、类构造、实例/类/静态方法三条路径均已贯通；`*args` 仍走 `star_unknown`。**残余**：`check_method_default_use` 不感知 `kw_star`（见 N3）；字面量 `**d` 与显式关键字重复绑定（CPython 运行时 `TypeError`，脚本已确认）不做静态重复检测，属有意保守。 |
| F2 | P2 | `dict.get/pop/setdefault`、`sum/divmod/round/pow` 返回类型丢失 None/默认值/浮点 | **部分修复** | `main.py:159-196`（get/pop/setdefault 的默认值与 `none` 合并，`unknown` 短路）、`347-366`（sum）、`371-375`（divmod）、`379-395`（round 区分 `ndigits=None`）、`397-410`（pow 第二参数/关键字浮点）；`typecheck.py:293-325`（`join_ty`） | 静态+CPython 脚本 | 已与 CPython 对齐的实测语义：`d.get("x")` 为 `int\|None`、`round(1.5)`/`round(1.5,None)` 为 `int`、`round(1.5,0)` 为 `float`、`round(1234,2)` 为 `int`、`divmod(1.5,.5)` 为 float 元组。**残余**：① 异构可迭代对象只看首元素（N2）；② `pow(2,-1)` 负整数指数运行时为 float（脚本确认），静态仍为 int（N2）；③ 调用结果为 `union` 时方法接收者仍整体 `unknown`（`main.py:3-4`），Optional 链调不报错也不特化，属 fail-closed 保守。嵌套 union 不拍平（如 `Optional[dict]` 再 merge），仅影响诊断可读性。 |
| F3 | P2 | 注解晚于首次赋值绕过 int/float 检查；容器元素 `locked` 未递归 | **部分修复** | 首次注解浮点冲突：`expr.py:878-881`；递归加锁：`typecheck.py:94-98`，注解容器构造 `624-676`；元素浮点下标写入不再被提前放行：`expr.py:1027-1033`；已声明变量赋值仍走 `986-999` | 静态；未运行编译（禁止） | ① 新检查仅在“旧类型或新类型为 float”且 `tc_assignable==0` 时失败；`int→float` 属可拓宽（assignable）不报错，非 float 的动态换型（如 `str`）按 Python 动态语义仍允许。② 递归 `t_ann` 对 `dict` 的 key/value、tuple/set 元素都生效；`Ty` 每次新建（`typecheck.py:43-86`），不存在共享单例被全局污染。③ **跨模块后果未闭环**：注解前的旧 float 槽在 lower 中是否需要转换、`locked` 是否被 lower 消费，本分区无法确认（第一轮已建议第 03/05 路验证）；目前更像“提前 fail-closed 拒绝 + 动态容器兜底”，未证实错值。另：`bind_param` 对 `unknown` 形参置 `dynamic=1`（`stmt.py:74-79`），而新注解检查未判 `dynamic`，理论上会把“来源未知但实际为 float 的动态值”的重新注解也判失败；方向是误拒而非错编译，置信度中。 |
| F4 | P2 | i64 最小字面量下界差 1、负数字面量不折叠 | **已修复** | 下界 `typecheck.py:143-146`（`-9223372036854775807 - 1`）；一元负号特判 `methods.py:573-580`（`lit_s=="9223372036854775808"` 时折叠为 `-2^63` 且 `lit_ok=1`）；定宽范围判定 `typecheck.py:254-262` | 静态+CPython AST 脚本（确认源码形态为 `UnaryOp(USub, Constant(2^63))`）；回归 `tests/run/int64_min_literal.py` | 十进制路径闭环。十六进制等非十进制文本在 `literal_ty` 中解析失败（`methods.py:62-68`），`lit_ok=0`，对定宽目标走 `typecheck.py:260-261` 的保守接受，不会误拒。`lit_in_range`/`==0` 等历史分支本轮未改，仍建议后续清理，但未观察到错误接受。 |
| F5 | P2 | RC/资源流启用门槛漏带参 `pa_handler_push`；复杂函数降级块内检查；`ir_func_check` undef 恒 0 | **部分修复** | 启用条件：`ir/verify.py:138-153`，现对任意 `protocol in ("mark","handler","cleanup")` 置 `acquired`，不再要求 `not inst.uses`；ABI 实测 `runtime_abi.py:194`（`pa_handler_push` 参数 `"p"`、protocol `handler`）、`251`（`pa_rc_mark`，参数 `"i"`）、`252`（`pa_rc_cleanup`，protocol `cleanup`）。undef 计数：`ir/model.py:1112-1116` 新增 `ud.def_blk[u] == -1` 判定 | 静态；运行时 RC 行为/门禁未实测（禁止构建） | ① `ir_func_check` **并非无调用方**（第一轮仅在 `src/` 内搜索）：`tools/selfhost_irframe_check.py:175`、`selfhost_bce_check.py:335`、`selfhost_optpipe_check.py:255`（断言 `[0,0,0]`）、`selfhost_licm_check.py:297` 均调用。新判定对“完全无定义”的 vreg 生效；函数参数走 slot/负编号（`verify.py:309-318` 仅对 `value<0` 豁免，且 `load.slot` 不进 `uses`），不会把参数误计为 undef。② **未修残余**：`rc_verify.py` 的 `local_only` 仍以空状态逐块分析（复杂函数跨块 RC 不变量仍弱）；`resource_summaries` 仍只分析块 0 前缀（`verify.py:186-250`）；`verify_ir_shape` 不查字段偏移/类 id 等语义布局。无法确认是否存在可触发的真实泄漏/UAF；`ownership/calls` 的默认全效应仍偏保守。 |
| F6 | P2 | 嵌套函数内 `self.x=` 不收集；多基类顺序合并、无 C3、重写签名不校验 | **部分修复** | 嵌套 `self` 写入：`stmt.py:773-775` 现在只跳过 `CLASSDEF`，`FUNCDEF/LAMBDA` 会继续递归（`793-797`）。多继承环保护：`expr.py:232-251` 由递归改为显式栈+`seen`。重写浮点默认值检查仍在 `expr.py:205-229`（`sig_slots_diff`，`244` 起）；`scan_globals` 仍跳过嵌套 `FUNCDEF`（`stmt.py:917-927`） | 静态；`tests/run/closure_capture_nonlocal.py:71-84` 覆盖嵌套方法 `self` 写 | ① 嵌套 `self` 修复对“外层 `self` 闭包捕获”正确；但内层若**形参遮蔽** `self`，其属性写也会被记到外层类（见 N4），属过度收集（偏向放行/多字段），非误拒。② 仍非 C3、普通重写参数/返回不校验；`global` 嵌套作用域仍可能误报。这些多为动态分派下的诊断/精度问题，未证实内存后果。 |

**统计**：已修复 **2**（F1、F4）；部分修复 **4**（F2、F3、F5、F6）；仍存在 **0**；已变化 **0**（F3 的“先报错”属于修复方向上的 fail-closed 收紧，已在备注标注；另有 F6 的循环继承由潜在无限递归变为有界遍历）。第一轮无 P0。

## 第二轮新发现

### [P2] `nonlocal` 名字从当前作用域删除后，首次赋值会重建局部 Var，绕过已声明类型/int-float 表示检查

- **位置**：`src/typecheck/main.py:684-694`（`check_funcdef` 中收集 `nonlocal` 名并从 `self.scopes[-1]` 过滤删除）；赋值目标的预绑定在 `stmt.py:935-942`（`collect_targets` 把所有 Assign/AnnAssign 的目标 `bind_scope(..., t_unknown())`）；正式赋值解析 `expr.py:982-1005`（`assign_name` 用 `find_in(cur_scope)`，找不到就 `Var(name)` 新建且 `declared=0`）。
- **类别**：类型检查/作用域模型缺陷（诊断漏报；代码生成后果未证实）。
- **证据**：

  ```python
  # main.py:684-694
  nl_names: list[str] = []
  tc_collect_nonlocals(body, nl_names)
  if len(nl_names) > 0:
      cur_scope = self.scopes[len(self.scopes) - 1]
      keep_scope = [v for v in cur_scope if not str_list_has(nl_names, v.name)]
      self.scopes[-1] = keep_scope
  ```

  内层函数 `nonlocal n; n = ...` 时，`collect_targets` 预建的局部 `n` 被删除；随后 `assign_name` 因 `find_in` 失败而走 `1003-1005` 的新建分支：新 Var `declared=0`、`ty=RHS`，于是 `986-991` 的“已声明变量类型不符”和 `995-997` 的 int/float 表示切换报错都不会触发。首次赋值之前的读取经 `find_var` 仍能找到外层（`expr.py:786-793` 的 nonlocal 绑定校验也只搜外层），造成“赋值前按外层类型、赋值后按新建局部类型”的不一致。
- **触发场景**：

  ```python
  def outer():
      n: int = 0
      def inner():
          nonlocal n
          n = 1.5        # 预期可能的 float/int 表示冲突诊断；实际被当新局部 float 放行
          return n
      return inner
  ```

  注：CPython 语义上 `nonlocal` 使该名字在整个内层函数静态绑定外层（脚本仅验证了“赋值前可读外层”，见 `cpython_semantics.py` 输出 `closure read before any write: 1`）。
- **影响**：对闭包可变状态的静态类型/表示一致性检查出现漏报或前后不一致。当前未证实错误代码生成：lower 有独立的作用域/闭包 cell 分析（`src/lower` 的 `cells/env_slots`），且闭包函数在 IR 侧被标为 handler/closure 并禁止标量提升与跨调用槽保留（第一轮已审 `scalar.py`、`calls.py` fail-closed），因此倾向“诊断缺陷”而非内存破坏/静默错值；若 lower 确实按 typecheck 的最终 `typ` 生成闭包写回 ABI，则可能升级，建议第 03/05 路用上述最小用例验证实际机器码与结果。
- **修复建议**：不要直接删除外层名字对应的当前作用域 Var；改为保留并标记 `is_nonlocal`（或把其类型/`decl_ty` 同步到内层），使 `assign_name` 能走已声明/外层校验路径；同时让 `find_in` 与赋值写回都能定位外层 cell。补一个“外层 int、内层赋 float”的 `tests/fail` 或行为用例。
- **置信度**：控制流推断为**高**（三段代码均已读、赋值新建分支明确）；实际运行时危害为**低—中**（缺 lower/运行验证，且闭包通常为装箱动态值）。

### [P2] `sum` 只检查可迭代对象首元素；`pow` 未识别负整数指数的 float 结果

- **位置**：`src/typecheck/main.py:347-360`（`sum` 仅在 `t0s.elems[0].k=='float'` 时返回 float；`start` 分支正确）；`397-410`（`pow` 仅按两个**实参的类型**判 float，不识别负整数指数）。异构 tuple 的元素类型逐位保留：`expr.py:583-590`（list/set 同样只取首元素，`591-596`）。
- **类别**：内置函数返回类型不精确（静态 int 与 CPython 实际 float 不符）。
- **证据（CPython 3.13.16 实测）**：

  ```text
  sum((1, 2.0)) = 3.0 float      # 首元素是 int，当前推断 int
  pow(2, -1)    = 0.5 float      # 指数为负整数字面量，当前推断 int
  ```

  `round/divmod` 的现行分支已覆盖同类场景，故这里是修复时遗漏的两个边界。
- **影响**：若结果进入要求定宽 int 的注解/槽位或被内联特化，可能产生类型假设偏差；但 `sum/pow` 通常是运行时调用、容器元素装箱，且 `calls.py` 对未知效果保守，未证实静默错值。主要为诊断与优化精度问题。
- **修复建议**：对可迭代元素做 `join_ty`/逐元素 float 扫描（注意空集合保持 int、`start` 优先）；`pow` 对“整数底 + 负整数指数字面量且无第三参数”返回 float（或保守地对非常量/负指数返回 unknown/float）。
- **置信度**：类型错误为**高**（脚本+元素类型构造路径）；错编译后果为**低**。

### [P2] `**dict` 解包未传递给方法默认值覆盖检查，`obj.m(**d)` 仍可能误报 float-slot override 冲突

- **位置**：`src/typecheck/expr.py:178-202`（`check_method_default_use` 在 `nkw > 0` 时直接 `return`；`nkw` 是**显式关键字数**，由 `main.py:2,29` 传入 `len(kw_names)`）；触发的具体报错在 `expr.py:205-229`（`check_method_float_defaults` 遍历父子类，`sig_slots_diff` 不等即 `self.fail`）。调用链 `main.py:29-37` 对实例方法先无条件调用 `check_method_default_use`，再 `check_call_sig(..., kw_star)`。
- **类别**：`**` 修复的残余误拒（合法解包调用被当作“未提供该默认值”）；需要很窄的类层级与浮点默认条件。
- **证据**：`f(**d)` 时 `kw_names` 不含伪名 `'**'`、`kw_star=1`，所以 `nkw==0`；若调用的位置参数少于带 float 字面量默认值的形参（`expr.py:188-202` 的 `pos_defs==1 and pos_deff==1`），且父子方法槽位签名有差异，就会在“默认值可能被实际使用”的推断下报 `default ... infers float slots incompatible with override`。运行时 `**d` 完全可能提供该参数（CPython 对缺参的报错已由脚本确认为运行时行为，但静态不应假定默认被使用）。
- **触发场景（示意，需实际编译验证）**：

  ```python
  class A:
      def m(self, x: float = 1.0): ...
  class B(A):
      def m(self, x: int = 1): ...   # 槽位/表示不同
  d = {"x": 2.0}
  B().m(**d)     # 可能在 check_method_float_defaults 被拒，尽管解包提供了 x
  ```

  同类问题对未知 `*args` 也已存在（`star_unknown` 不传给该函数），但 `*` 已知为字面 tuple 时会展开为 `unknown` 实参，误报概率更低。
- **影响**：窄条件下的合法程序误拒（编译期诊断），非错值；`check_call_sig` 的缺参循环已正确豁免，问题只在这套独立的 float 默认覆盖诊断。
- **修复建议**：`check_method_default_use` 增加 `kw_star`（或 `star_unknown`）参数，存在动态解包时跳过“默认被实际使用”的 float 槽位告警；或仅在能静态证明对应键未被 `**`/显式关键字提供时检查。
- **置信度**：中（控制流确定；是否真的产生用户可见报错取决于 `pos_deff` 置位条件、`sig_slots_diff` 与类层级，未编译验证）。

### [P2] 嵌套函数形参遮蔽 `self` 时，`self.x=` 会被过度收集为外层类字段

- **位置**：`src/typecheck/stmt.py:773-815`（`scan_self_writes` 现在对 `FUNCDEF/LAMBDA` 也递归；`collect_self_attrs` 只判断接收者是否为名为 `self` 的 `Name`，不跟踪该名字是否被内层函数参数/局部遮蔽）。
- **类别**：类模型精度/字段元数据过度收集（fail-open 方向）。
- **证据**：

  ```python
  class A:
      def m(self):
          def inner(self):   # 遮蔽外层 self
              self.x = 1     # 实际写的是 inner 的参数；仍被记入 A.dynamic/字段
          inner(None)
  ```

  `collect_self_attrs`（`800-815`）对任何 `Name('self')` 的属性写都 `ci.dynamic.append(an)`，没有词法作用域/绑定检查；而第一轮的原始实现是“遇到嵌套 `FUNCDEF` 整体跳过”，第二轮改为一律下钻，修复了闭包捕获但引入了遮蔽边界。
- **影响**：可能给外层类登记运行时并不存在（或类型不同）的属性/字段，影响属性存在性诊断与（若 lower 依据 `ClassInfo.fields` 分配固定布局）字段布局假设。当前未证实内存问题：未注解的 `self.x=` 多走动态属性表，且类字段布局/初始化由 lower 独立处理（建议第 03/06 路结合 `plain_class_fields` 与 `__init__` 发射验证）。主要现实后果是静态模型偏差（该报错的不报错、字段类型可能被错误收窄）。
- **修复建议**：下钻嵌套函数时维护“当前 `self` 绑定是否为外层捕获”的信息：若内层有 `self` 形参/赋值/`nonlocal` 以外的局部绑定，则不对该嵌套作用域的 `self.<attr>` 收集到外层；或把收集结果标记为 `dynamic` 而非固定字段（当前 `collect_self_attrs` 只进 `dynamic` 列表，注解字段走另一条 `AnnAssign` 路径，需确认二者合并方式）。
- **置信度**：中—低（代码路径成立；实际布局/运行时影响依赖 lower，且“内层把参数命名为 `self`”是少见写法）。

## 仍存疑 / 无法验证

1. **注解晚赋值与 nonlocal 写回的实际代码生成（最高优先级跨分区项）**：`expr.py:878-881` 的 float 重注解拒绝、`stmt.py:935-942` 预绑定与 `main.py:684-694` 的删除/重建，是否在 lower 产生转换、cell 写回或槽位复用，均无法在禁止编译的条件下确认；建议第 03/05 路用 `x=1.5; x:int=2; print(x+1)`、外层 `int` + 内层 `nonlocal` 赋 float、`closure_capture_nonlocal.py` 的 O2 结果对照 CPython。
2. **RC/资源流与门禁状态**：`verify_resources` 现已覆盖 `pa_handler_push/pa_rc_cleanup`（静态正确），但复杂函数的 `rc_verify.local_only` 块内降级、`resource_summaries` 块 0 前缀仍在；是否有真实跨块泄漏/重复释放、以及 `verify_pass_ir` 对 `partial/skipped` 的处理，需要构建/ASan 或 gate 报告确认（本轮被禁止运行）。
3. **`ir_func_check` 新 undef 计数的门禁影响**：它被 4 个 `tools/selfhost_*_check.py` 用于断言全零；静态分析认为合法 IR 的正 vreg 都有定义（参数走 slot/负编号），但未运行这些 host 检查，不能排除 phi/`eh.begin` 等特殊操作数存在无 `dst` 但经其他机制定义的情况。
4. **match 模式绑定**：新增 `tc_scan_pat_names`（`typecheck.py:982-987`）依赖迷你 `PatParser`（`800-949`）且只捕获 `ValueError`；已覆盖 seq/map/class/as/or/star/dstar。未覆盖的模式形态（或非 `ValueError` 异常）会静默少绑或抛出；需要真实语料/gate 验证（`tests/run/pattern_findall_groups.py` 等可作回归）。
5. **dataclass `field()` 收紧**：`main.py:808-822` 现在拒绝位置参数及 `default/default_factory` 以外的全部选项（`repr/compare/metadata` 等），并新增 `tests/fail/dataclass_field_{repr,compare}_unsupported.py`。这是显式 fail-closed 语言限制，但需确认 lower/文档是否确实不支持这些选项（`docs/reference/known-issues.md` 等），避免把“已实现但未在类型层建模”的特性误判为不支持。
6. **optmeta 与类字段元数据**：本轮 `ir/optmeta.py`、`memoryssa.py`、`calls.py` 无改动；第一轮“消费侧失败关闭、未发现可误信元数据导致错编译”的结论维持不变。`class_field_tys` 若与同次 lower 产物长度不一致仍会先越界/IndexError，属于内部一致性而非静默错值。
7. **未改动的第一轮备注**：`scan_globals` 对嵌套 `FUNCDEF` 的跳过（`stmt.py:917-927`）、多继承非 C3（`stmt.py` 的 `merge_class`）、重写签名仅比较 float 默认槽位（`expr.py:205-229`）依旧存在；它们偏向合法程序误拒/精度不足，未见内存安全证据。

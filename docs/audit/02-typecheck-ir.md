# 02 类型检查与 IR

审计日期：2026-12-30。范围：`src/typecheck/` 全部 7 个 shard 与 `src/ir/` 全部 14 个 shard。只读审计，未运行任何构建/测试，未修改任何文件。

## 覆盖范围

- **完整通读**：`typecheck/{decl,expr,helpers,main,methods,stmt,typecheck}.py`（7 个）、`ir/{analysis,calls,copies,flow,frontier,memoryssa,model,optmeta,ownership,phi_simplify,rc_verify,replace,scalar,verify}.py`（14 个）。
- 为确认跨层后果做了少量只读检索（`src/lower/`、`src/shared/runtime_abi.py`、`src/frontend/parser_methods2.py`），未逐行阅读这些目录。
- 类型检查器是“先收集/推断、后逐函数检查”的多轮结构：`stmt.py` 的 `check_module` 依次 `collect_module → collect_targets → build_types → infer_untyped → check_block`；`decl.py` 是方法桩，真实实现为 `_Checker_*` 模块级函数。
- **未发现可直接确认的 P0（已证实的静默错值/内存破坏）**。多数“静态类型与运行时值不符”的疑点在本分区内都有保守兜底（动态槽、RC 归属、`unknown` 传播、IR 侧非标量不做标量提升/跨调用优化）。但有若干**编译期误拒、Optional 推断缺口和验证器覆盖盲区**，其中个别问题的最终错值后果依赖 `lower/` 如何按静态类型生成代码，已在“待验证线索”中明确标注。

## 发现

### [P1] `**dict` 关键字解包调用被类型检查器误报“缺少必填参数/意外关键字”（`*args` 有豁免，`**kwargs` 没有）

- **位置**：
  - `src/typecheck/methods.py:862-910`（`_Checker_call_ty`），尤其 `877-909`：只有位置参数里的 `Starred` 会置 `star_unknown=1` 并在 `908` 跳过 `check_call_sig`；`keyword **:` 组在 `873-876` 被当作名为 `"**"` 的普通关键字加入 `kw_names/kw_tys`。
  - `src/typecheck/methods.py:959-1040`（`_Checker_check_call_sig`）：`1015-1029` 对未匹配形参的 `"**"` 报 unexpected keyword（无 `**kwargs` 时）；`1031-1035` 的位置必填校验只比对 `kw_names`，`1036-1040` 的仅限关键字必填校验只比对 `provided/kw_names`，均不识别“调用里存在 `**` 解包”这一事实。
  - 解析侧确实生成该组：`src/frontend/parser_methods2.py:94` `g.label = 'keyword **:'`；lower 侧也确实实现了解包：`src/lower/arg_plan.py:43`（`unpack=lab=="keyword **:"`）、`src/lower/call.py:381`、`src/lower/pymod_a.py:653`。
  - 对比：返回类型推断侧明确把 `**` 当作不完整证据（`src/typecheck/expr.py:369-387`，`star=1` 后 `all_calls_typed=0`），但**正式签名检查没有对应的动态豁免**。
- **类别**：工具链/编译器功能缺陷（误拒合法程序；非错误二进制）。
- **证据**：

  ```python
  # methods.py:873
  elif g.label.startswith('keyword '):
      kw_names.append(g.label[8:len(g.label) - 1])   # 'keyword **:' -> '**'
  ...
  if sig.name != '':
      if star_unknown == 0:                          # ** 不置位 star_unknown
          self.check_call_sig(...)                  # 仍做必填/意外参数检查
  ```

  当被调函数存在必填位置参数（或必填 kw-only 参数）时，`npos=0`、`kw_names=['**']`，`str_list_has(kw_names, 形参名)` 恒为假，于是 `main.py`/`methods.py` 的“missing required argument”被触发；若被调函数没有 `**kwargs`，`methods.py:1025-1029` 还会先报 `got an unexpected keyword argument '**'`。

- **触发场景**：

  ```python
  def f(a, b):
      return a + b

  d = {"a": 1, "b": 2}
  f(**d)          # 运行时合法；类型检查误报 unexpected keyword '**' / missing 'a','b'
  ```

  带默认值的必填 kw-only 参数、或 `f(x=1, **d)` 的组合同样受影响（`provided` 中只有字面关键字和伪名 `'**'`，无法证明解包提供了剩余参数）。
- **影响**：合法的字典解包调用（lower 已支持）在类型检查阶段被拒绝，属于与自身 lower/parser 能力不一致的假阴性编译错误；若测试语料几乎不使用 `**` 调用，该路径可能长期未被覆盖。
- **修复建议**：在 `call_ty` 中识别 `keyword **:` 并设置 `kw_star=1`（与 `*args` 的 `star_unknown` 同等待遇），存在解包时跳过必填形参的静态缺失判断和未知关键字报错（或仅对能静态证明的重复键报错）；`check_call_sig` 的两处必填循环也应在“存在 `**` 解包”时整体豁免。
- **置信度**：高（解析、类型检查、lower 三处代码路径均已读到）。唯一保留：若项目把 `**` 调用解包列为已知不支持的 lang-gap 并在更早阶段显式拦截，则降级为“诊断信息错误”；但当前在 `typecheck/` 内未见该拦截，且 lower 已实现。

### [P2] 字典 `get/pop/setdefault` 与若干内置函数的返回类型丢失 `None`/默认值/浮点分支，Optional 推断不完整

- **位置**：
  - `src/typecheck/main.py:150-164`（`dict.get` 只校验 key，直接返回 `vt`；`dict.pop`、`dict.setdefault` 同样直接返回 `vt`，**不合并第二个参数类型，也不合并 `None`**）：

    ```python
    if name == 'get':
        if len(arg_tys) > 0:
            ... key 兼容性检查 ...
        return vt                      # 即便 d.get(k, "x")，默认值是 str
    ...
    if name == 'pop': return vt
    if name == 'setdefault': return vt
    ```

  - `src/typecheck/main.py:316-337`：`sum` 恒为 `int`（`316-317`）；`divmod` 恒为 `(int,int)`（`328-329`）；`round`/`pow` 仅在**第一个**参数为 float 时返回 float（`334-337`），忽略 `sum([1.0])`、`divmod(1.5,0.5)`、`pow(2, 0.5)` 等 CPython 实际为 float 的情形。
  - Optional 收窄只覆盖二元运算、属性、下标：`src/typecheck/methods.py:229-241`（`union_maybe_none`）的调用点是 `methods.py:594-597`（binop）、`methods.py:261-320`（attr）、`methods.py:735-815`（subscript）；**函数调用结果（含 `dict.get`）没有对应的 `None` 合并/报错**。`method_ty` 对 union 接收者直接返回 `unknown`（`main.py:2-8`），也不会提示 `Optional` 方法调用。
- **类别**：静默错误值风险（静态类型不精确）/ Optional 类型系统缺口；当前可确认的是“类型与 CPython 不一致”，是否进一步变成错误代码生成见末尾“待验证”。
- **证据与触发**：

  ```python
  d: dict[str, int] = {}
  x = d.get("missing")          # 推断 int；CPython 为 int | None
  y = d.get("k", "fallback")   # 推断 int；实际可能是 str
  z = sum([1.0, 2.0])          # 推断 int；实际是 float 3.0
  ```

  随后 `x + 1` 不会得到 “可能为 None” 的诊断；`z` 进入要求 int 的位置时可能被当作整型值处理（是否真的产生无标签整数运算，取决于 lower/后端是否信任该 `typ`，本分区未能证实，故不定 P1）。
- **影响**：对带注解的专用容器/数值运算，检查器可能放过运行时 `None`/异类型默认值；若后续 lower 依据返回类型选择非动态 ABI（定宽槽、去标签整数运算），可能出现静默错值或类型混淆。运行时若仍为带标签对象则通常表现为异常而非错值，因此实际严重度需结合 lower 确认。
- **修复建议**：`get` 按 CPython 重载返回 `vt | type(default)`（无默认值时并入 `none`）；`setdefault`/`pop` 同理合并默认值/None；`sum/divmod/round/pow` 依据元素与指数类型推导数值族（`float` 运算优先）。对调用返回的 union 结果在方法调用/运算前复用 `union_maybe_none`。
- **置信度**：类型推断错误本身为**高**（行号与分支明确）；“导致错误二进制/内存问题”为**低—中**，缺 lower 消费证据。

### [P2] 首次赋值之后才出现的变量注解绕过 int/float 表示切换检查；容器元素的 `locked` 只标记外层

- **位置**：
  - `src/typecheck/expr.py:844-886`（`check_annassign`）：只有 `v.declared == 1` 时才把**注解类型**与已存在的 `v.ty` 比较（`867-869`）；首次注解（`declared==0`）时，先前赋值的实际类型不被复核，随后 `873-877` 直接用注解覆盖 `ty/decl_ty`。
  - `src/typecheck/expr.py:967-990`（`assign_name`）：未注解变量的 int↔float 切换保护在 `980-982`，但该保护只在**赋值语句**路径；注解赋值路径不经过它。
  - `src/typecheck/typecheck.py:88-96` 的 `t_ann` 只把外层类型 `locked=1`；`src/typecheck/methods.py` 的 `ann_ty` 对 `list[int]` 递归构造元素时，元素 `int` 仍为 `locked=0`。因此 `src/typecheck/expr.py:1012-1018` 的“int 列表写入 float 仅当 `e.locked==0` 时放行”对**注解过的 Python 列表同样成立**（注释本意似乎是区分“未注解的推断列表”）：

    ```python
    e = bty.elems[0]
    if e.k == 'none': return
    if e.k == 'int' and vty.k == 'float' and e.locked == 0:
        return                       # 注解 list[int] 的元素也是 locked=0
    if ... tc_assignable(...) == 0:
        self.fail(...)              # 这行被提前 return 跳过
    ```
- **类别**：类型收窄/表示契约缺口（潜在静默错值）。
- **触发场景**：

  ```python
  x = 1.5
  y = x + 1          # 此时按 float 推断/记录
  x: int = 2         # 首次注解：不复核 1.5，也不触发 int/float 切换错误；之后 x 静态为 int
  z = x + 1          # 若 lower 按最终 int 槽/类型生成无标签运算，而旧 float 存储未被转换，则可能错值
  ```

  ```python
  a: list[int] = [1]
  a[0] = 1.5         # 不报错（尽管元素类型是 int，且同一文件对返回嵌套槽有 float 冲突检查）
  ```

- **影响**：检查器在“先动态推断、后静态注解”的时序上留下与自身 ABI 注释不一致的漏洞。当前 IR 层 `locked` 没有任何读取方（全仓检索仅 `typecheck` 内使用），Python 容器元素在运行时大概率仍是带标签对象，故未证实内存破坏；但若 lower 对注解局部变量/定宽容器按静态类型做转换或去标签，中间读取可能产生错误结果。
- **修复建议**：首次注解时，若 `v.declared==0` 且存在已推断类型，复用 `assign_name` 的 int/float 表示一致性与赋值兼容性检查（或要求显式 `cast_*`）；若 `locked` 要表达“元素为定宽/已锁定 ABI”，应在 `ann_ty/fix_ann` 递归标记元素，或改用独立的定宽容器类型（`array`/`ptr`/`buffer`，它们走 `is_ext_kind` 分支，不受 `e.k=='int'` 放行影响）。
- **置信度**：检查器控制流缺陷为**高**；实际错值后果为**低—中**（需确认 lower 对“注解前的旧存储”是否插入转换；见待验证）。

### [P2] 有符号 64 位最小字面量 `-2^63` 的下界差 1，且负数字面量折叠要求 `lit_ok`，导致合法边界字面量被拒

- **位置**：
  - `src/typecheck/typecheck.py:145-160`：`fixed_low('i64')` 返回 `-9223372036854775807`（应为 `-9223372036854775808`；同函数 `i8/i16/i32` 的下界均正确，仅 i64 差 1）。
  - `src/typecheck/typecheck.py:243-261`：定宽目标对 int 字面量用 `fixed_low/high` 做范围判断；`lit_ok==0`（超过 i64 的十进制串）在 `258-259` 被当作“不解析、保守接受”，而 `src/typecheck/typecheck.py:199-210` 对带 `lit_s` 的 `(i64,u64]` 正数串又按 `lit_in_range(...) == 0` 判定（该返回值是 `-1/0/1`，等于 0 仅在“恰好等于目标正上界”时接受；对 >i64 的串、以及负数幅度，实际都会落到拒绝）。
  - 负号折叠：`src/typecheck/methods.py:555-573`（`unary_ty`）仅当 `is_lit==1 and lit_ok==1` 才把 `-` 折叠成负 `lit`；`src/typecheck/methods.py:55-78` 对 `2^63` 这种 19 位正数置 `lit_ok=0`（但保留 `lit_s`），因此一元负号不折叠，`lit` 保持 0/正数。
- **类别**：整数边界/编译期误拒（不产生错误代码，但属于与 C/CPython 数值语义不一致的兼容缺陷）。
- **触发场景**：

  ```python
  x: i64 = -9223372036854775808   # 可能报 out of range / cannot assign
  ```

  若解析器把负号并入常量（`Constant(-9223...)`），则因 `fixed_low` 少 1，范围比较仍会拒绝该合法最小值；若保留 `UnaryOp`，则因 `lit_ok=0` 且 `lit_s` 非空而在 `typecheck.py:206-209` 被拒。
- **影响**：无法表达/初始化有符号 64 位最小值；依赖该边界的 C 互操作、协议解析、数值算法会被误拒。不会把越界值静默截断成别的值（方向是“过严拒绝”）。
- **修复建议**：将 `fixed_low('i64')` 改为 `-9223372036854775808`；统一“负数字面量”的解析（在 `literal_ty` 识别前导 `-`，或在一元折叠时允许 `i64` 最小幅度），并复核 `lit_in_range` 分支条件（`==0` 看起来应是“未超上界”的比较，当前只在与正上界相等时接受，疑似死/反向条件；由于上游 `u64` 特判与 `lit_s` 阈值，当前未造成错误接受，但逻辑应清理）。
- **置信度**：中—高。唯一不确定是解析器对 `-2^63` 的具体 AST 形态；两种形态按现有代码都会拒绝，故结论不依赖该细节。

### [P2] RC/资源流验证在“复杂函数”上整体降级为块内检查；`verify_resources` 的启用门槛漏掉带参数的 `pa_handler_push`；`ir_func_check` 的未定义操作数计数为死逻辑

- **位置**：
  - `src/ir/rc_verify.py`（`ir_verify_reference_transfers`）：`local_only = len(report.reasons) != 0`（约 `326` 行）；一旦函数含 handler/generator/闭包/递归/非返回调用/不可判定别名等，`347` 起的跨块 CFG 状态传播被跳过，只在每个基本块上以**空状态**逐指令执行 `rcv_step`（约 `370-389`）。
  - `src/ir/verify.py:138-153`（`verify_resources`）：仅当存在 `call.rt` 且 **`not inst.uses`**（零参数）且 runtime protocol 为 `mark/handler` 时才置 `acquired=True`；否则直接 `return`，`resource_flow` 完全不跑。`pa_handler_push` 的 ABI 是 `"p"`（一个指针参数，`src/shared/runtime_abi.py:193`），即带一个 use；若某函数只通过 `pa_handler_push` 建立异常路径而没有零参 `pa_rc_mark()`，该函数的 handler/mark 配对与异常边资源状态不会被 `resource_flow` 检查。
  - `src/ir/verify.py:186-250`（`resource_summaries`）：只分析**块 0、且在首个 terminator/EH/可能抛异常指令之前**的无条件参数消费；条件分支、循环、EH 内的释放效应不进入跨函数摘要（`203-207` 遇到 terminator/eh 即 break，`240-241` 遇到 may-raise 即 break）。
  - `src/ir/model.py:1096-1116`（`ir_func_check`）：`undef` 的判定是 `ins.uses[k] >= nv`，而 `nv = ir_func_vreg_count(f)`（`1098`）本身按最大 vreg/操作数编号计算（`ir_func_use_def` 同样以该上界遍历，见 `1040-1081`）。因此**任何实际出现在 `uses` 中的编号都必然 `< nv`，该计数恒为 0**；它也没有检查“该 vreg 无定义”（`def_blk[v] == -1`，参数槽除外）。全仓检索未见 `ir_func_check` 的调用方。
- **类别**：RC-GC/测试设施/IR 验证器盲区（漏报真正的不变量破坏）。
- **证据与影响**：
  - 对普通直线/简单 CFG 函数，`verify_definitions`（`verify.py:253-337`，含支配性与逆向后退遍历）和块内 `rcv_step` 仍能抓住 use-before-def、块内重复 `dec` 等；但**跨基本块的过度释放/泄漏、EH 路径上的引用转移、handler 与 mark 错配**在复杂函数上缺少流敏感验证。这些恰是 EH/生成器/闭包最容易出错的区域。
  - `resource_summaries` 的保守前缀导致“某参数仅在异常/条件路径被消费”的 callee 不产出 `release/cleanup` 摘要；这偏向**少报消费**，可能使调用方优化或引用计数推断偏乐观（具体是否引发泄漏/UAF 取决于 lower 的实际释放发射，本分区未证实）。
  - `ir_func_check` 是“声称统计 undef uses”的死诊断；若未来把它接入门禁，会得到永远为 0 的虚假绿灯。真正的未定义使用目前主要靠 `verify_definitions` 与 `verify_ir_shape`（`verify.py:340-404`），而后者同样不校验 vreg 类型/槽宽/`field.offset` 越界/`class_id` 有效性等语义不变量（结构合法不代表布局正确）。
- **修复建议**：
  1. `acquired` 改为对任意 `protocol in ("mark","handler","cleanup")` 的调用（含 `pa_handler_push`）启用，或显式基于 `pa_handler_push` 建立 handler 状态；
  2. 为 `local_only` 降级路径保留“每个 block 以前驱合并状态（冲突即 unknown）”的尽力传播，而不是空状态；
  3. `resource_summaries` 对分支/EH 路径做 may-consume 保守并集（宁可多标 release）；
  4. 修正/删除 `ir_func_check` 的 undef 计数：对 `def_blk[v]==-1` 且非参数槽的 use 计数（或直接移除该函数，避免误导）。
- **置信度**：代码事实为**高**；“存在可触发的真实 RC 错误”为**低**（本分区未构造出 UAF/double-free 实例，且 `ownership.py`/`calls.py` 的调用效应默认 `REF_ALL`、未知 runtime op 全效应，整体偏保守）。

### [P2] 类模型：嵌套函数内的 `self.x` 写不参与属性收集，可能误报“no attribute”；多基类按声明顺序取首个，未做完整 C3 MRO 与重写签名兼容校验

- **位置**：
  - `src/typecheck/stmt.py:767-772`（`scan_self_writes`）：遇到 `FUNCDEF/CLASSDEF/LAMBDA` 直接 `return`，因此方法**内部嵌套函数/lambda** 中对 `self.attr` 的赋值不会加入 `ClassInfo.fields/dynamic`。
  - 读取侧 `src/typecheck/methods.py:261-320`（`attr_ty`）：当属性既非方法/已知字段、类又非 `uncertain/unknown_base/has_getattr`，且 `class_has_attr` 为假时，报 “has no attribute”（约 `305-317`）；赋值侧同样在 `src/typecheck/expr.py:948-959` 报错。
  - 继承合并 `src/typecheck/stmt.py:637-668`：按 `ci.bases` 顺序递归合并字段/方法，先出现的基类成员获胜；没有完整 C3 线性化（多继承菱形/深度>8 时直接 `uncertain=1`，`638-640`）。
  - 方法重写：唯一的签名差异比较 `sig_slots_diff`（`src/typecheck/expr.py:244-...`）只在 `expr.py:220-229` 的“浮点默认值与重写槽位不兼容”场景被调用；普通参数数量/类型/仅限关键字差异不产生诊断。
- **类别**：编译期误报/语言模型不完整（非内存安全；Python 运行时本身允许这些写法）。
- **触发场景**：

  ```python
  class A:
      def m(self):
          def inner():
              self.x = 1      # 嵌套函数内的 self 写被跳过
          inner()
      def f(self):
          return self.x       # 若 x 仅在嵌套函数中被写，可能误报 no attribute
  ```

  多继承下若不同基类提供同名方法且顺序与 C3 不一致，静态解析的方法可能与运行时 MRO 不同（当前动态调用通常仍按运行时分发，故多为诊断/优化假设问题，而非直接错值）。
- **影响**：合法的闭包延迟初始化模式被拒绝；多继承/重写的静态类型模型与 CPython 有偏差。由于属性访问在运行时是动态的、且 `uncertain/has_getattr` 会放宽检查，主要后果是**假阳性编译错误和静态精度下降**，没有证据表明会产生错误二进制。
- **修复建议**：`scan_self_writes` 对嵌套 `FUNCDEF/LAMBDA` 改为“继续扫描其 body”（或至少把 `self.x=` 登记为 `dynamic` 字段），因为 `self` 是闭包捕获的同一对象；继承合并若要支持多继承，应实现 C3 MRO 或明确文档化“仅支持单继承/顺序优先”；重写兼容性可作为可选诊断（不影响运行时，优先级低）。
- **置信度**：嵌套 `self` 收集遗漏为**高**（控制流明确）；MRO 偏差的实际触发与影响为**中**（需要多继承+同名冲突的具体语料）。

## 已审且未发现明显问题的关键点（供汇总参考）

- **条件收窄方向正确**：`narrow_cond/narrow_apply`（`methods.py:407-489`）对 `is None/is not None` 与真值分支只做“移除 `none`/收窄到 `none`”，并在 `exec_if`（`490-521`）按分支保存/恢复；`if x:` 的假分支刻意不移除 `None`（因为 `0/""` 同为假值），不会把 falsy 误当 None。
- **返回类型推断对 None/分支是保守的**：`infer_body_ret`（`expr.py:508-542`）把裸 `return` 当作 `none` 并与 int join 成 `unknown`；`infer_ret_types`（`expr.py:471-505`）要求无回退路径、无 yield、且所有调用点参数为已知字面量（动态 `*args/**kwargs` 会置 `all_calls_typed=0`，见 `expr.py:384-387, 878-898`）。因此“未注解函数被推断成纯 int 却在某路径返回 None”的强疑点在当前代码中不成立。残留的 `int + 显式 None 实参` 不拓宽状态（`expr.py:449-460`）只影响字面量调用图的返回推断，而未注解形参本身仍以 `unknown/dynamic` 检查。
- **IR 优化整体失败关闭**：MemorySSA 的字段别名只认可“唯一 `obj.new` 且被支配、偏移 8 字节对齐、类型为标量、`class_field_tys` 长度/字段名/类型全部匹配”的对象（`memoryssa.py:486-680, 788-810`）；任何未知调用、EH、生成器、地址逃逸、循环/不可约 CFG 都退化为 `UNKNOWN/CLOBBER` 或禁止跨块转发（`471-484, 682-751, 838-944`）。标量提升仅允许 int/bool、未取地址、未逃逸、非 RC 拥有、无 writeback/异常的槽（`scalar.py:36-97, 140-198, 239-264`），并有独立的源程序逐路径校验 `scalar_verify_sources`（`322-373`）。phi 并行拷贝有独立符号化校验（`copies.py`）。
- **调用效应与 optmeta 元数据**：`calls.py` 对未知 runtime op、间接调用、异常/分配/逃逸/捕获默认置全效应，递归或签名不符的 callee 会令 `trusted=0` 并反向污染所有调用者（`551-967`）；`ir_call_preserves_slots` 仅在 callee 无全局/堆/异常/分配/捕获、无参数写/捕获且签名匹配时允许“跨调用保留局部标量槽”（`974-1012`）。`optmeta.py:59-72` 只强校验函数数量并复制 `frame/vreg_size/handler/cells/env_slots/class_field_tys`；未校验逐函数数组长度与字段类型字符串，但 `frame` 访问有长度保护、`class_field_tys` 在 MemorySSA 按类长度/名字/标量白名单二次校验、`handler_flag/closure_flag` 与实际 EH/生成器操作的扫描结果一致才放行（`optmeta.py:21-56`、`calls.py:482-508`）。未发现“仅凭被污染的 optmeta 即可删除关键 RC/存储”的直接路径；`vreg_sizes/handlers/cells` 若与同一份 lowering 结果不一致会先 `IndexError`（崩溃而非静默错值），属于内部一致性问题，详见待验证。
- **容器协变**：`list/dict` 元素类型按协变递归（`typecheck.py:225-238`），这在可变容器上对 Python 本就不健全，但运行时元素为带标签对象、且 `locked` 不进 IR，未见由此产生的越界/类型混淆；真正的定宽数值容器走 `i8..f64` 分支并做字面量范围判断（`243-264`、`expr.py:890-910`）。

## 备注 / 待验证线索（本分区内不能闭环）

1. **静态类型→代码生成的 ABI 风险（最高优先级的跨模块确认项）**：本报告 P2-2/P2-3 与“`dict.get` 返回 int 但实际可能为 None/float”的最终危害，都取决于 `src/lower/` 与 `src/runtime/` 是否：(a) 对注解为 `int/float` 的局部槽、字典值、返回值使用去标签/定宽存储或无运行时类型检查的运算；(b) 在“注解晚于首次赋值”时为旧存储插入转换。已确认 `locked` 仅在 typecheck 内使用（全仓无 lower 读取），`index.get/set`、`dict.get` 等在 `calls.py` 中按内存/运行时调用处理，因此**当前更像“诊断缺失 + 动态运行时异常”，而非已证实的内存破坏或静默数值错误**；建议第 01/03 路（lower/runtime）用具体用例验证 `x=1.5; x:int=2; print(x+1)`、`d.get("k")` 后做整数运算等路径的实际机器码与结果。
2. **RC 跨块分析的实际触发面**：`pa_handler_push` 的参数个数/协议见 `src/shared/runtime_abi.py:193`；建议确认 EH lowering 中“仅 `pa_handler_push` 无 `pa_rc_mark`”的函数是否真实存在，以及 `resource_flow` 与 `ir_verify_reference_transfers` 的降级是否会被 gate 视为通过（`verify_pass_ir` 对 RC 校验只抛异常、不汇总 `report.status`，见 `verify.py:415-428`；`rc_verify.py` 中 `partial/skipped` 状态未在该处区分）。
3. **optmeta 一致性**：`ir_apply_opt_meta`（`optmeta.py:59-72`）假设 `facts.frames/vreg_sizes/handlers/cells/env_slots` 等长；`facts.plain_class_fields` 由 `src/lower/mod2.py:974-1030` 生成（注释明确“不改变编译布局”）。若未来允许文本 IR 与元数据分别来自不同构建（例如调试/补丁工具），建议补充长度、类名、字段偏移与类型白名单的显式校验和（目前主要靠消费侧 fail-closed 与 Python 异常）。
4. **`sum/round/divmod/pow` 的运行时语义**：`src/runtime/` 或 lower 是否有与 CPython 不同的数值实现（例如 `sum` 对 float 累加、`round` 银行家舍入、`pow` 负指数）。类型推断错误本身不改变带标签值，但如果 builtin 被内联/特化，可能放大为数值偏差。
5. **`check_call_sig` 的 `**` 之外的动态实参**：`*args` 已知为字面 list/tuple 时会把每个元素当 `unknown` 展开（`methods.py:885-895`），这是有意的宽松；但 `**dict` 没有对应处理（见 P1）。`methods.py:996-1005` 对“位置-only 形参经关键字传入且存在 `**kwargs`”的分支也不校验该位置形参的实参类型（归入 kwargs 字典），属诊断遗漏而非运行时错误。
6. **未使用/历史遗留**：`ir_func_check` 无调用方；`src/ir/` 中部分 `*_summary`/`ir_memory_summaries` 与 `calls.py` 的 effects 存在重复但口径不同（MemorySSA 把 direct call 记为 READ|WRITE|EXCEPTION，`calls.py` 另有全局/堆/RC 细分）。维护时注意不要误把其中一套当成另一套的证明。

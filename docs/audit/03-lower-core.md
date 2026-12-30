# 03 lower 核心/声明/类/native 边界

## 覆盖范围

- 审计日期：2026-12-30；工作树为当前未提交改动，以磁盘内容为准（只读审计，未修改/构建）。
- 实际**完整通读**的本分区文件（20/20，约 10.3k 行）：
  `base.py`、`base_a.py`、`builder.py`、`bindings.py`、`body_analysis.py`、`decl.py`、`decl_a.py`、`enums.py`、`for_cls.py`、`inherit.py`、`natcls.py`、`native.py`、`native_a.py`、`native2.py`、`arg_plan.py`、`cabi_types.py`、`syntax.py`、`fixed.py`、`ownership.py`、`modmode.py`。
- 为验证疑点而**抽样阅读**的分区外文件（只读）：`src/lower/ir.py`、`src/lower/op.py`、`src/lower/expr.py`、`src/lower/exc.py`、`src/typecheck/{stmt,expr,methods,typecheck}.py`、`src/backend/{emit_alu,machine_abi,nn}.py`、`runtime/arm64/scalar.c`、`runtime/rt_api_containers.h`、`runtime/selfhost/{re_mod,deque_mod,dict_mod}.py`、`tests/run/mi_*.py`。
- 未覆盖（属其他分区/其它 shard，仅在“待验证”中给出线索）：`call_b.py`、`mod_a.py`、`borrow.py`、`op_method_a.py`、`opt/rc.py` 的完整 RC 算法；C ABI 调用发射（`cabi_function` 等）与 `runtime/` 的 C 实现细节；`src/typecheck` 对多继承字段冲突的完整判定（已用关键词搜索，未见显式拦截）。

## 发现

### [P1] 多继承中“非首要基类含与前缀重名的字段且其后还有本类字段”时，字段偏移整体错位，可读错值/越界

- **位置**：
  - `src/lower/inherit.py:430-457`（`mi_finalize_layout` 构建子类物理布局，对非首要基类逐字段 `if not cls_name_in(nf, bc.fields[j])` 跳过重名字段，却把 `start=len(nf)` 记为该块起点）
  - `src/lower/inherit.py:738-775`（`mi_block_offset`/`mi_call_self_adjust` 只返回**一个块起始字段下标**，调用点统一 `self += 8*off`）
  - `src/lower/inherit.py:791-822`（`mi_build_thunk` 同样用单一 `delta` 平移 `self`）
  - 触发时机：`src/lower/expr.py:249-266`（MRO 构建、`mi_scan_prefix`→`imp_scan_class`→`mi_finalize_layout`→`mi_check_layout`），虚表 thunk 安装在 `inherit.py:824-883`。
- **类别**：静默错误 / 内存安全（字段偏移契约）。
- **证据**：

  布局阶段对非首要直接基类的处理是“去重后追加”，但块起点在去重前记录：

  ```python
  start: int = len(nf)                 # inherit.py:436
  j = 0
  while j < len(bc.fields):
      if not cls_name_in(nf, bc.fields[j]):   # 重名字段被跳过
          nf.append(bc.fields[j])
      j += 1
  if len(nf) > start:
      ci.blk_cids.append(b)
      ci.blk_starts.append(start)          # 443-445
  ```

  而基类方法体内的字段访问仍按**基类自己的字段序号**生成（`8*(1+fj)`，例如 `inherit.py` 中 thunk 仅平移首参）；调用点/虚函数 thunk 的平移量只有块起点：

  ```python
  if b == target:
      return start                      # inherit.py:757-758
  ...
  args[0] = e_bin(m, wf, "add", args[0], e_const_int(m, wf, 8 * delta))  # 818-819
  ```

  当非首要基类 `B` 的局部字段序列里存在“已在首要基类前缀中出现、因而被跳过”的字段，且该字段**不在 `B` 字段表末尾**时，`B` 后续字段的局部下标与它们在子类物理布局中的下标不再相差固定的 `start`，单一平移量无法修正。`mi_check_layout`（`inherit.py:459-469`）只检查块起点单调递增且不越界，发现不了这种“字段序号空洞”。

  一个可编译的最小形状（类型检查未拦截兄弟基类同名注解；`typecheck/stmt.py:641-696` 只处理基类解析/枚举标记）：

  ```python
  class A:
      x: int = 0

  class B:
      y: int = 0
      x: int = 0          # 与 A 重名；B 的局部下标 y=0, x=1
      def getx(self) -> int:
          return self.x

  class C(A, B):
      def __init__(self) -> None:
          self.x = 1
          self.y = 2

  c = C()
  print(c.getx())         # 期望 1；按当前偏移会读到 C 的 y 槽（=2）或越界
  ```

  推导：`C` 物理字段为 `[x(A), y(B)]`，`x` 在 `B` 中的字节偏移是 `8*(1+1)=16`；`B.getx` 的 thunk/直接调用调整把 `self` 再加 `8*start`（`start=1`），最终访问 `对象基址+24`。而 `C` 分配大小为“对象头 8 + 2 个槽 = 24 字节”，该地址恰为对象尾后 8 字节；若 `B` 在重名字段之后还有字段，错位会落到别的有效槽，形成**静默错值**，若写入则可能破坏相邻堆对象/元数据（ASan 下为 heap-buffer-overflow）。

  现有 MI 测试没有覆盖“两个有状态基类且字段名相交”的情形：`tests/run/mi_two_state_bases.py` 用的是不相交的 `B.y`/`A.x`；`mi_primary_base_fields.py` 明确只列“首要基类有状态、mixin 无字段”和菱形（次要基类无新字段）。`mi_finalize_layout` 头注释（`inherit.py:410-414`）声称“每个块使用基类**完整布局**（含其前缀/块），因此整体平移后相对偏移保持”，但实现用 `cls_name_in` 跳过了重复字段，与该不变量矛盾；只有“非首要基类字段全部唯一且连续追加”时块起点平移才成立。

- **触发场景**：多继承中，非首要直接基类声明了与首要基类（或更早块）同名的实例字段，且该基类存在访问这些字段的方法（虚调用经 `mi_install_thunks`，或显式/`super()` 经 `mi_call_self_adjust`）。
- **影响**：读取错误字段值（与 CPython 的单一实例属性语义不一致）、潜在堆越界读/写与 RC 槽位错配；具体是否崩溃取决于分配器与字段顺序。
- **修复建议**：不要用“整块起点 + 基类局部下标”的单一 delta。为每个基类字段建立“基类字段序号 → 子类物理偏移”的映射（重名字段映射到 MRO 胜出者的同一槽，其余字段按实际追加位置），方法体字段访问按该映射发射；或保留基类完整字段序号（重复名也占位/用偏移表），并让 `mi_block_offset` 按目标字段而不是仅按块返回字节差。同时补“兄弟基类同名字段 + 后续唯一字段 + 跨基类方法读写”的回归用例（O0/O2 都要跑）。
- **置信度**：中—高。偏移公式、去重、平移调用点和缺失的前置拦截均已在代码中确认；但本分区按只读约束**未实际编译运行**最小用例，且不排除存在我未找到的类型层/代码生成层拦截（如构造期对相交字段直接 `unsup`）。若实测可编译且发生越界写，严重度应升为 **P0**。

### [P1] 编译后的 `re.Pattern.findall` 对含 ≥2 个捕获组的模式仍按“单组/整匹配字符串”返回，结果类型与元素 RC 种类错误

- **位置**：
  - `src/lower/natcls.py:54`：`"re|Pattern|findall|pa_re_findall|s|list[str]|1|"`（静态返回 `list[str]`）。
  - `src/lower/natcls.py:768-800`：`natcls_meth_gen` 对 `Pattern.findall` 走通用表路径，未像模块级 `re.findall` 那样按捕获组数切换运行时函数/返回类型。
  - 对照模块级特判：`src/lower/natcls.py:683-688` 与 `src/lower/natcls.py:691-697`（`re_lit_group_count(...)>=2` 时改用 `pa_re_findall_groups_str`、返回 `list[tuple[str,...]]`）。
  - 运行时：`runtime/selfhost/re_mod.py:2163-2181`（`_collect_impl` 的 `kind` 分支：`0`=整匹配、`1`=`_findall_push` 单字符串、`2`=`_findall_push_tuple` 元组），`2192-2202`（`pa_re_findall_str`/`pa_re_findall` 均为 `kind=1`；只有 `pa_re_findall_groups_str` 是 `kind=2`）。
- **类别**：静默错误 / 类型与所有权契约不一致。
- **证据**：

  CPython 语义：`findall` 在有 0 或 1 个组时返回字符串列表，有 ≥2 个组时返回元组列表。`kind=1` 的 `_findall_push` 只压一个字符串（`re_mod.py:2128-2140`，单组时取 `caps[2..3]`，否则取整匹配）；`kind=2` 才逐组构造 tuple。编译后 Pattern 的调用链固定为：

  ```python
  v = e_call_rt(m, f, sym, ret, argv)   # natcls.py:797, sym="pa_re_findall", ret="list[str]"
  ```

  因此对：

  ```python
  import re
  pat = re.compile(r"(a)(b)")
  print(pat.findall("ab"))          # CPython: [("a","b")]；本编译器预期得到 ["a"]
  ```

  运行时返回的是 `list`，但其元素被当作 `str`（`list[str]` 的 `elem_kind`/RC 所有权按字符串处理）。若调用方再做 `for a, b in pat.findall(...)` 解包，循环变量推断与解包 lowering 会把元组当字符串序列，产生错误拆分/类型错误；即使不立即崩溃，打印与后续索引语义也与 CPython 不一致。模块级 `re.findall` 有专门的组数统计和 `groups_str` 符号，实例方法路径没有对应特判，属于两条路径行为不一致。

  附带低优先问题：`native_a.py:141-171` 的 `re_pattern_groups` 只识别 `(?P<name>` 形式的命名组；Python 3.11+ 的 `(?<name>...)` 不会被计数（`(?<` 不进入任何 `groups += 1` 分支）。这会让“≥2 组但其中一个是新语法命名组”的模块级调用也误选 `kind=1`。是否实际可触发取决于前端是否接受 `(?<name>` 语法（未验证，见“待验证”）。
- **触发场景**：`re.compile` 得到 `Pattern` 后调用 `.findall()`，且正则含两个及以上捕获组（常见于解析/抽取代码）。
- **影响**：确定性的错误返回值与错误静态元素类型，可能进一步导致错误解包或 RC 种类不匹配（tuple 与 str 同为堆对象时引用计数未必立即出错，但类型专用内联/字段访问会出错）。
- **修复建议**：为 `Pattern.findall` 增加与模块函数一致的静态组数判定（编译期字面量模式），≥2 组时调用元组版运行时函数（或让 `pa_re_findall` 按运行时组数量自行选择 push 策略），并把返回类型改为 `list[tuple[str,...]]`；同时修正命名组 `(?<name>` 的计数。补 `Pattern.findall` 多组、单组、零组及命名组（两种语法）的回归用例。
- **置信度**：高（调用链与运行时分支均已读通）；唯一未执行项是实际编译运行（只读约束）。

### [P2] 模块函数调用的实参求值顺序为“全部位置参数→关键字参数”，与 CPython 源码从左到右的交错求值不同

- **位置**：
  - `src/lower/native2.py:103-126`（`mod_bind_args`：Pass A 先按顺序求全部位置参数，Pass A2 再按关键字书写顺序求值）。
  - 同类问题：`src/lower/native2.py:424-459`（`rnd_sample_call` 对 `sample(seq, k)`/`choices(seq, k=...)` **先求 `k` 再求序列**，`k` 求值在 433-448，`seq` 求值在 452）；CPython 对 `random.sample(population, k)` 按 `population` 先、`k` 后的顺序求值。
- **类别**：静默错误（仅当参数表达式有副作用且顺序可观察时）。
- **证据**：

  ```python
  # native2.py:104-126 简化：先循环 args，再循环 n.groups 中的 keyword
  while i < len(args):
      vals[i] = mod_eval_arg(...); i += 1
  while j < len(n.groups):
      if label.startswith("keyword "): ...  # 关键字后求值
  ```

  CPython 按源码顺序对位置与关键字实参交错求值，例如 `f(a(), k=b(), c())` 的实际顺序是 `a()`、`b()`、`c()`；该 lowering 得到 `a()`、`c()`、`b()`。`random.sample` 则是固定 `k` 先于 `population`。当实参为可变对象、`print`/日志、修改全局/文件/网络状态的调用时，最终状态或异常时机可能不同。普通无副作用的变量/字面量实参不受影响，因此影响面有限，定为边界缺陷（P2）。

  注意：参数**类型转换**被刻意推迟到 Pass C（`native2.py:144-150`），这与 CPython“先求完所有实参、再在被调函数内转换”一致，不是问题；缺陷仅在“求值顺序”。
- **触发场景**：native 模块函数（`os.*`、`math.*`、`random.*` 等）混合位置/关键字参数，且交错位置上的表达式有顺序敏感副作用；`random.sample/choices` 的两个参数都有副作用时顺序确定相反。
- **影响**：罕见但可复现的副作用顺序差异、错误的全局状态或异常先报哪一个。
- **修复建议**：按 AST 中实参（位置+关键字）的源码顺序单遍求值并按形参名落槽，默认值仍可在缺失参数时于形参顺序阶段生成（默认值是无用户副作用的常量/符号，通常不影响可观察顺序）；`sample/choices` 改为先求序列再求 `k`。补“两个有副作用的实参 + 混合关键字”的顺序测试。
- **置信度**：高（代码顺序明确）；实际危害频率低。

## 已排除的疑似问题（避免重复审计）

- **整数 `%` 的符号语义**：`base_a.py:816-827` 的非负证明仅检查除数 `b`，初看像漏掉被除数符号；但整数取模在后端是 Python floor 语义。`runtime/arm64/scalar.c:51-56` 明确在 C 截断余数上按除数符号修正：
  `r=a%b; return r && (r<0)!=(b<0) ? r+b : r;`（x86 等价路径在 `src/backend`），且除零先抛错。故 `b>=0` 时结果非负的证明成立。
- **`deque(maxlen=负常量)`**：`for_cls.py` 的 `it_maxlen_check` 会把非 `-1` 的负常量规范化为 `-1`，但运行时 `runtime/selfhost/deque_mod.py:70-73` 仅对 `INT64_MIN`（省略 maxlen 的哨兵）放行，其余负数（含 `-1`）抛 `ValueError("maxlen must be non-negative")`；主机 CPython 3.14 实测 `-1` 也抛同样异常。因此不会静默变成无界队列。
- **`del x` 的槽位释放**：`bindings.py:275-285` 先 `local_read/load` 取旧值、`local_clear` 置 0（`ir.py:789-793` 给该 store 打 `local_clear=1` 标记，抑制存储自带的旧值释放），随后再按类型显式 `rc_dec`；与 `exc.py:150-155` 的 except 槽清理模式一致，未见双重释放。
- **字典迭代中“仅改已有键的值”**：`for_cls.py` 的迭代版本校验看似保守，但 `runtime/rt_api_containers.h:7` 注明版本号“+1 on key insert/delete”，值更新不增版本，因此不会误报“changed size during iteration”。
- **`enum_member_add` 拒绝重复 value**（`enums.py:131-142`）：CPython 允许同值别名（第二个成员名映射到同一成员对象），此处是显式 `unsup` 失败关闭，属于未实现特性而非静默错值；`@unique`/`__new__`/自定义 `__init__` 同样在文件头声明不支持。

## 备注 / 待验证线索

1. **枚举超大整数字面量的范围检查（低置信）**：`enums.py:119-128` 的 `enum_member_val` 注释称“Reject out-of-range big/u64 literals”，但对 `u64` 后缀实际只做 `int(...)`，没有上界检查；`e_const_int`（`ir.py:2-3`）直接把十进制字符串写入 IR，后端可能按 i64 截断。`enum_member_lit`（`enums.py:110-113`）拒绝 `big ` 前缀却放行 `u64` 后缀。需要确认：前端/解析器是否真的会给枚举成员的 Python 整数字面量生成 `u64` 后缀，以及 `typecheck` 是否对枚举值范围先行报错。若该后缀只用于 C 结构体/extern 而不会出现在枚举 RHS，则此分支为死代码，当前无实际错值。
2. **`operator.index` 与窄整数宽度/符号扩展（待验证）**：`native2.py:175-203` 对 `i8/i16/i32/u8...` 等 `fixed_int_ty` 直接返回原 vreg，没有显式 `coerce(..., IR_INT)`（对比 `dq_arg_int` 在 `native_a.py:10-12` 显式转换）。若后端在“调用/索引”参数传递时不依据 vreg 类型做符号或零扩展，负的窄有符号整数（如 C 结构体的 `int8=-1`）可能被当作无符号大正数用于下标。需查 `src/backend` 的调用参数 lowering（按 `f.vtypes`/C ABI 类型是否插入 `convert`/sext）以及 `e_index_get`（`ir.py:658+`）的参数规整。
3. **自定义 `__new__` 是否被调用（待验证，跨分区）**：`src/lower/op_method_a.py:360-363` 在存在 `__new__` 时让某条快速路径 `return -1`（回退通用路径），而本分区读到的构造快速路径（`inherit.py:531-679`、`expr.py:284+` 的 `init_slot`）主要围绕 `__init__`/`init_fidx`。需要在 `call_b.py`/`mod_a.py`/`op_method_a.py` 确认：含自定义 `__new__` 的类是走通用构造、显式调用 `__new__`，还是仅以 `unsup` 关闭；若被静默忽略，属于类语义缺口（当前未见“忽略且继续生成错误代码”的直接证据，故未列为正式发现）。
4. **C ABI 整数宽度与指针/缓冲区生命周期（待验证，跨分区）**：`cabi_types.py:42-103` 的类型映射把 `int`→`"i"`、`int32`→`"d"`、`long` 按 `table.long_bits` 在 32/64 位间选择（`71-78`），`cabi_cb_assignable`（`106-218`）只接受有限的标量/指针。本分区只覆盖类型文本与常量编码；`cffi`/`dylib` 的实际参数封送、`ptr[T]`/`bytes`/`str` 缓冲区在 C 调用期间的固定与释放、返回指针的所有权（是否拷贝/RC）在调用发射与 `runtime/` 的 C 实现中，建议由 native/C 边界分区重点核对。`cabi_const_emit` 对 `float32`（`"F"`）等非 `f` 分支似乎没有专门处理（可能落入 `unsup`），需结合 `cabi_function` 确认是否可达。
5. **`CStruct` 多余位置实参（低置信，可能已被类型层拦截）**：`decl.py` 的 `struct_construct` 对 `i >= nf` 的多余位置参数仍调用 `gen_expr` 求值后丢弃（约 `296-305`），没有像 `native.py`/`native2.py` 那样显式 `unsup("too many arguments")`。若类型检查的结构体构造 arity 校验（`typecheck/methods.py` 等）保证不可达，则仅为防御性差异；若存在绕过类型检查的 `unknown`/动态构造，会出现“副作用执行但参数被丢弃、且不报错”的 CPython 不兼容行为。建议确认 `unknown` 实参是否能到达该路径。
6. **类属性动态分派与多继承 MRO（已部分核查，建议结合 MI 发现复测）**：`decl_a.py:520-634` 的 `cls_cattr_overrides/load_dyn/store_dyn` 按“运行时 cid 精确匹配 + 类名排序”生成 if 链，并依赖 `base_cid` 单链 owner 与 `mi_mro_has`。对真正的多继承（多个直接基类），`cls_cattr_owner`/`cls_cattr_storage` 沿 `base_cid`（首个基类链）查找；如果某属性由非首要基类提供、且未被 `cattr_mark` 正确标记 COW，理论上可能漏选存储。当前 `mi_*` 代码已支持 MI 方法/字段，但类属性（class attribute）的多继承 owner 解析与 COW 写屏障缺少与 `inherit.py` 同级的多基块测试。建议用“首要基类无该类属性、次要基类定义类属性、子类写入/读取”的用例验证。
7. **枚举别名与 `Enum` 子类化**：`enums.py` 对重复值/别名直接 `unsup`（`131-142`），且文件头声明不支持 `auto()`、自定义 `__init__/__new__`；`decl_a.py`/`expr.py` 对 `IntEnum/Flag` 等有特殊处理（如 `expr.py:236-248` 的外部基字段前置）。这些是显式限制；若后续放开，需同步处理值去重（CPython 别名共享成员对象）与 `value/name` 隐式字段偏移（`enum_layout_fields` 固定追加在尾部，见 `enums.py:177-182`；当前仅在无字段布局的枚举基类上成立，若允许带 C 结构体字段的枚举基类需复核前缀偏移）。

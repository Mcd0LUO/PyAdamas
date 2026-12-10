# 81 — R34 自举 stage2 第一墙：class/self 数据面进 canonical（IR+asm 95/95 逐字节）

> 状态：R34（goal round 7）并行子代理 classself；分支 `p42-classself`；基线 `b80de472`；2026-12-11。
> stage0 = 主仓库 `build/lead/pyadamas`（唯一构建者；本轮**未构建 C++ 编译器**、未改 `src/`/`runtime/`）。
> 改动面：`selfhost/lower.py`（+632/−? 行）、`selfhost/asm.py`（+583 行）、`selfhost/pa_compiler.py`（+7 行接线）、
> 改动面：`selfhost/lower.py`（+622/−10）、`selfhost/asm.py`（+575/−8）、`selfhost/pa_compiler.py`（+7/−0）、
> 12 个 `tests/selfhost/asm_cases/cls_*.py`。

## 0. 结论（先看这个）

| 口径 | 基线 b80de472 | 本轮 |
|---|---|---|
| canonical IR+asm 逐字节（`tests/selfhost/asm_cases`） | 83/83 | ✅ **95/95**（+12 class 用例；IR 与 asm 双逐字节，运行等价 95/95，合计 **78761 行 asm**） |
| R29 IR→asm 模式（同一批用例） | 83/83 | ✅ **95/95** 逐字节 |
| native e2e / 负例 | 36/36 / 25/25 | ✅ 36/36 / 25/25（零回归） |
| io e2e（R33） | 10/10（+auto+fail-closed+负例） | ✅ 10/10 + auto 10/10 + canonical fail-closed 10/10 + 负例 3/3（零回归） |
| tests/run 真语料 canonical 接受 | 15/738（13 条逐字节，本轮同机实测） | 15/738（13 条逐字节，**持平**；见 §5 负结论） |
| `lexer.py` 首 blocker | `statement kind CLASSDEF (ClassDef(Lexer))` | **`class member type Name(str) (field Lexer.src)`** |

**一句话**：stage2 的「第一墙」——类定义 / self 字段 / self 方法 / 实例构造——已在 canonical 全链
（AST → lower.py → 忠实 stage0 IR → asm.py → 与 `asm -O0` 逐字节）打通，12 个类用例全部 IR+asm 双逐字节
且运行等价；`lexer.py` 的首个拒绝点从「整个 ClassDef」前进到**类成员的堆类型（str 字段/形参）**。

## 1. canonical 类子集（fail-closed 边界）

支持（且只支持）：

- **单层类**（无继承/无多继承/无嵌套类）、无类装饰器、无类属性赋值（类体只允许字段声明 + 方法 + `pass`）；
- **字段**：`int`/`bool`，无默认值；**方法**：普通方法（含 `__init__`），无 `@staticmethod`/`@classmethod`/`@property`/
  自定义装饰器、无默认参数/`*args`/`**kwargs`；
- 方法形参/返回：`int`/`bool`/`None`/类实例（str/list/dict 等堆类型继续 fail-closed）；
- 构造 `A(...)`：`obj.new` + 直接调用 `__init__`（`__init__` 已编译 → `call.direct`，否则 `vcall`）；
- 方法调用 `obj.m(...)` / `self.m(...)`：接收者静态类型是本模块类，槽已编译 → `call.direct`（devirt），
  否则 `vcall <recv>[slot](...)`；接收者先于实参求值；
- 字段读写 `obj.x` / `self.x = v`：固定偏移 `8*(1+idx)` 的 `field.get` / `field.set`，字段值不求值 RC（int/bool）。

每个类在模块里产生 3 个全局 + 2 段 IR：

1. `C : C`（类名全局，`hoist_globals` 按扫描序；只 dec 不写）；
2. `__pyadamas$new$C : func(<init 形参>) -> None`（隐藏 ctor 包装函数值）；
3. `__pyadamas$class$C : type[C]`（`pa_class_new(cid, ctor, class.addr, "__main__.<C>")` 的类对象）；
4. ctor 包装 `__pa_new_C_<N>`：`obj.new` → `vcall <slot0>(obj, args...)` → 返回实例（fresh take）；
5. 类定义点（`__pa_main` 内，语句 mark/cleanup 包住）：`func.addr` 写 `__new` 全局 → `class.addr` +
   `pa_class_new` → `pa_rc_temp`（借用的临时栈引用）→ `store.global` 类对象槽。

**方法槽是模块级共享的**：类型检查按方法名首现分配（`__init__` 恒 slot 0，不同类的同名方法同槽），
IR dump 的 `class c<c> C (<n> fields, vtable: f..)` 里 vtable 尺寸 = 模块方法名总数，空槽是 `f-1`。

## 2. IR 形态（-O0 探针对照，逐字节契约的一部分）

| 构造 | IR（`ir -O0`） |
|---|---|
| 实例创建 | `%v = obj.new c<c>`；结果堂 heap/fresh（`pa_rc_temp`；写槽时 `pa_rc_temp_take`） |
| 字段读 | `%d = field.get %base+<8*(1+idx)>`（`; <field ty>`） |
| 字段写 | `field.set %base+<off> = %val`（值先求、base 后求） |
| 构造点 | `obj.new` → `__init__` 的 `call.direct/vcall`（结果 vreg 类型 `None`，不参与 RC） |
| 方法调用 | `%d = call.direct f<midx>(%recv, ...)` 或 `%d = vcall %recv[slot](%recv, ...)` |
| ctor 包装 | `obj.new` → `vcall %obj[0](%obj, ...)` → `pa_rc_temp_take` → `pa_rc_cleanup(fn_mark)` → `return %obj` |
| 类注册 | `%ctor = load.global g<new>` → `%vt = class.addr c<c>` → `%cid = const.int <c>` → `%q = const.str #<qual>` → `pa_class_new(%cid,%ctor,%vt,%q)` |

细节（都会影响逐字节，lower.py 已复刻）：

- **vreg 空洞**：每条语句先占一个 mark vreg；方法形参 self 是堆类型时入口额外占一个借用 vreg（`, `
  指令被 borrow 收尾删除，只留空洞）；`const.int 0` 是出口 release_slots 里「清零 borrowed/owned 堆槽」的残影
  （int 方法里没有）。
- **行号口径**：方法的 fn_mark 行号是**进入方法编译前的 cur_line**（上一个方法体最后一行的行号），不是 def 行；
  ctor 包装/类注册的指令行号同理继承最后一个方法体的行号。
- **devirt 与否取决于编译顺序**：`def twice(): return self.get()` 里若 `get` 声明在 `twice` **之后**，编译
  `twice` 时 vtable 槽还是 -1 → 发 `vcall`；反之 `call.direct`。两种形态都在 12 个用例里钉住。
- **own_slots 顺序**：`lower_classdef` 从 `std::map<string,SlotPlan>` 刷新 own_slots，所以是**方法名字典序**；
  而 named_slots / named_fields 是声明序。
- **全局顺序**：类名全局进 `hoist_globals` 的扫描序；`__new`/`__class` 隐藏全局在类语句降级时追加，
  顺序是 `<每类>先 new 后 class`。
- **方法可见名**（`.Lfnname`）：`debug_display_name(irname)` = IR 函数名去掉 `$...` 与末尾 `_<数字>`，
  所以方法显示为 `C___init__` / `C_get`，ctor 包装为 `__pa_new_C`。

## 3. 实现改动

### `selfhost/lower.py`（AST → IR）

- 模块级类注册表 `Cls`（cid/qual/字段/方法/vtable/slot/fidx）+ `prescan_classes`：预扫模块级 ClassDef，
  先收全类名（注解可向前引用），再按类体声明序登记字段与方法、按方法名首现分配全局槽；
  只接受 `self` + 显式注解的普通方法，其余 fail-closed；
- 全局扫描：`ClassDef` 不再 unsup，类名按类类型进全局表；`is_heap`/`ann_ty` 认识类类型与 `type[C]`；
- 函数下标：顶层函数下标现在由 `fn_expected` 预计算（类语句插入的「方法数 + 1 个 ctor 包装」也计入），
  类定义之后的顶层函数不再错位（`cls_factory_func` 用例钉住）；
- 表达式：字段读写、构造、方法调用（devirt/vcall 两种）、`self` 作为普通类类型形参；
- 语句：`ClassDef` 降级 = 按声明序编译方法体 → 编译 ctor 包装并向主函数写 `func.addr` → 类对象注册；
  字段声明/`pass` 不产生指令；其它类体语句 fail-closed；
- vtable 槽在方法编译成功后立即填（后续方法体里的调用点据此决定 `call.direct` 还是 `vcall`）；
- `hoist_collect`/`infer_targets` 允许「属性赋值」目标（不绑定局部名），其余目标形态不变。

### `selfhost/asm.py`（IR → x86-64）

- `class c..` 行的解析（name/n_fields/vtable）；源代码补类体字段名（声明序）与方法名（声明序）；
- 类元数据发射（与 backend/codegen.cpp 同布局/同顺序）：`.Lvtmeta<i>` 十字（MRO 指针、cid、vtable、own_slots、
  限定名、动态属性槽=0、dunder 槽表、稳定类 id=FNV-1a64、dtor、gcrel）、`.Lvt<i>` 槽表（空槽 `.quad 0`）、
  `.Lvtmro<i>`、`.Lvtown<i>`（字典序）、`.Lvtdun<i>`（6×-1）、`.Lcname<i>`、`.Lvtnames<i>`/`.Lvtfields<i>`
  与模块级 `.Lvtnamesreg`（含 `pa_dyn_register_meta` 调用）；
- 新指令发射：`obj.new`（`pa_obj_new(8*(n_fields+1),0,0)` + 写 vtable 指针）、`field.get`/`field.set`、
  `class.addr`（`leaq .Lvt<i>`）、`vcall`（self 入 arg0、取 vtable 槽、`call *slot*8(%r11)`）；
- `call.rt pa_class_new` 进 GENERIC_RTS 白名单；
- 主函数序言判据：**有类 → 不发 `pa_disable_unknown_index`**（`ClassNew` 在 `ir_module_needs_unknown_index`
  注册表里，索引必须保留）且 `.Lvtnamesreg` 非空时发 `pa_dyn_register_meta`；
- ctor 包装的隐藏全局符号按 `module_class_new_symbol` 映射为 `$n$<C>`（其余全局仍是 `$g$<name>`）；
- 帧记录/槽提升/参数分类继续用类型字符串：类名与 `type[C]` 归为堆类型（owned 槽、不被 GC 按字扫描，
  与 `ir_is_heap`/`maybe_pointer` 同口径）。

### `selfhost/pa_compiler.py`

canonical 全链里在 `parse_ir` 之后调用 `build_class_meta(m, src)` 并填全局 `CLASS_TYPE_NAMES`（asm.py 里
的类型分类要用），native 路径零改动。

## 4. 实测与新增用例（12 个，全部 IR+asm 双逐字节 + 运行等价）

| 用例 | asm 行 | 钉住的形态 |
|---|---|---|
| `cls_ctor_field` | 1074 | 字段 + `__init__` + 方法（最小完整链） |
| `cls_field_rw` | 946 | 无 `__init__` 的 `A()` + 全局实例字段读写 |
| `cls_two_classes` | 1526 | 两个类、各自字段/构造、vtable 槽共享 |
| `cls_self_method` | 1174 | `self.get()` 且 get 已编译 → `call.direct` |
| `cls_vcall_order` | 1178 | get 声明在调用者之后 → `vcall`（编译顺序决定 devirt） |
| `cls_clone_ret` | 1276 | 方法 `return A(self.x)`（方法内构造 + 类返回类型） |
| `cls_factory_func` | 1282 | 类定义后的顶层函数返回类实例（函数下标错位钉住） |
| `cls_slots_shared` | 1824 | 两类的同名方法共享 vtable 槽 + 空槽 `-1` |
| `cls_void_method` | 1092 | `-> None` 方法 + 两次 `self.x` 自增 |
| `cls_method_args` | 1215 | 3 个 int 形参的方法调用 |
| `cls_if_method` | 1201 | 方法体 while+if（分支/循环块命名与行号） |
| `cls_global_instance` | 1322 | 全局类实例被顶层函数多次调方法 |

复现（同机 2026-12-11，48 核 Linux x86-64）：

```bash
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
bash tools/selfhost_asm_diff.sh "$STAGE0" --canonical   # → pass=95 fail=0 ir_ok=95 runtime_ok=95 total_asm_lines=78761
bash tools/selfhost_asm_diff.sh "$STAGE0"                # → pass=95 fail=0 runtime_ok=95 total_asm_lines=78761
SELFHOST_E2E_RT_O=/src/luo-proj/pyadamas/build/lead/rt.o bash tools/selfhost_e2e.sh "$STAGE0"  # 36/36 + 负例 25/25
bash tools/selfhost_io_e2e.sh "$STAGE0"                  # 10/10 + auto 10/10 + canonical fail-closed 10/10 + 负例 3/3
bash tools/selfhost_asm_diff.sh "$STAGE0" --corpus tests/run  # accepted=15 ir_identical=13（与基线同值）
```

## 5. 「编译 selfhost/lexer.py 还差什么」更新（第一墙已从类定义前移）

实际探针（`pa_compiler selfhost/lexer.py --mode=canonical`）：

- **R33**：`statement kind CLASSDEF (ClassDef(Lexer))`（整个类被拒绝）；
- **本轮**：`class member type Name(str) (field Lexer.src)`。

lexer.py 的 `Lexer` 类本体：**21 字段 / 33 方法**。类/self 数据面已进子集，剩余缺口集中到「类成员的堆类型」：

| 新缺口 | 处数 | 说明 / 下一步 |
|---|---|---|
| **堆类型字段** | 8/21 字段：`src:str`、`last_kind:str`、`indents:list[int]`、`out:list[str]`、`kw/two_ops/three_ops/one_ops:dict[str,str]` | **新的第一墙**。需要：字段 RC（`field.set` 对堆值 inc 并在覆盖前 dec 旧值；`field.get` 返回借用后由调用点按需 inc）+ IRClass.field_heap 位图 + 类元数据 dtor/gcrel（`.Ldtor<i>`/`.Lgcrel<i>`，探针已确认形态）+ obj dtor 与 GC 子引用路径；字典/列表字面量默认值另算 |
| **堆类型方法签名** | 22/33 方法（21 个 str 形参、7 个 str 返回） | 普通函数的堆形参/返回已有口径（borrow + fresh take），类内要逐字节核对 ctor 包装的堆形参收尾、方法返回处的 cleanup 顺序 |
| **类装饰器** | `asm.py`/`typecheck.py` 等模块的 `@dataclass` 类 | asm.py 首 blocker 是「类装饰器」；类型检查把 @dataclass 展开成方法后，lower 只需放行「无运行期语义的装饰器」并保持注册序列一致 |
| u64/bytes/异常/f-string/dict/Tuple | 8/6/23/8/4/4 处（lexer.py，与 R33 同） | 不变（`u64` 环绕语义、`bytes.decode(surrogateescape)`、Raise 22+Try 1、JoinedStr 8、dict 4、Tuple 4） |
| BoolOp 值语义 | 76 | 不变（bool 上下文已支持，非 bool 值语义仍 fail-closed） |

**负结论（如实记录）**：`tests/run` canonical 接受数 **15/738（13 条逐字节）**，与基线 `b80de472`
在同机实测**完全一致**——本轮新增能力（int/bool 字段的单层类）没有让 tests/run 的任何用例进子集：
该目录里的类测试用的是 str 字段/继承/装饰器/dataclass，都在本轮 fail-closed 边界之外。
因此本轮的价值不在 tests/run 计数，而在 12 个专门的逐字节类用例把「类数据面」钉进 canonical。

## 6. 未验证 / 风险

1. **堆类型字段未建模**（本轮的边界+下一墙）：`str/list/dict` 字段/默认值、`.Ldtor<i>`/`.Lgcrel<i>`、
   `pa_obj_new` 的 dtor 在这条路径上未发射；只接受 int/bool 字段（编译期 fail-closed）。
2. **只支持单层类**：继承/多继承/虚调用槽覆盖/MI thunk、`super()`、类属性（含类常量）、
   `@staticmethod`/`@classmethod`/`@property`、带装饰器的方法、`__str__` 等 dunder 槽、类体非声明语句
   全部 fail-closed；ctor 包装参数也限制为 int/bool（堆形参的 wrapper 收尾未建模）。
3. **asm.py 类元数据依赖源代码补名**：IR dump 只有类名/字段数/vtable，named slots/fields 的名字从源文件
   解析（顶层 `class` + 类体缩进的 `name: ty` / `def name(`）。字段默认值、方法默认参数、`*args` 在源解析里
   直接 fail-closed；但**多行方法签名/多行字段注解**或非 4 空格缩进风格不在覆盖内（会报 unsupported class body）。
4. **own_slots 的字典序**依赖 `std::map<std::string>` 的字节序比较（与 libstdc++ 一致）；方法名含非 ASCII 时
   pa 的 str 比较与 `char_traits<char>` 语义需要另验（本轮用例全 ASCII）。
5. **方法 flags/min_args/max_args 从 IR 形参数反推**：默认参数/float 形参在 asm.py 里 fail-closed；
   若给 ir 模式喂「有默认参数」的类 IR（canonical 不会产生），会漏判 min<max——ir 模式的输入契约仍是
   「canonical 能产生的 IR」。
6. **未跑 ASan/difftest**：本轮零 `runtime/`、零 C++/codegen 改动（只改 pa 写的 lower/asm/驱动 + 测试），
   按 AGENTS.md §3/§4 不需要；零回归证据 = 双模式 95/95 + native e2e 36/36 + 负例 25/25 + io e2e 10/10。
7. **测试预算**：canonical harness 每次运行先用 stage0 重编一次 pa_compiler（~2-3s），95 例对本机可接受；
   未给 harness 加编译缓存。

## 7. 复现

```bash
cd <worktree>/p42-classself
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
bash tools/selfhost_asm_diff.sh "$STAGE0" --canonical
bash tools/selfhost_asm_diff.sh "$STAGE0"
SELFHOST_E2E_RT_O=/src/luo-proj/pyadamas/build/lead/rt.o bash tools/selfhost_e2e.sh "$STAGE0"
bash tools/selfhost_io_e2e.sh "$STAGE0"
# 首 blocker 探针：先按 harness 的方式拼出 pa_compiler，再 run：
python3 tools/selfhost_gap_census.py selfhost/lexer.py   # 静态 census（节点/注解计数，不参与判定）
```

## 8. TODO（下一轮，未完成）

1. **堆类型字段（第一优先）**：`field.set` 堆值 inc + 覆盖前 dec 旧值、`field.get` 借用口径、
   `IRClass.field_heap` 位图、类元数据 `.Ldtor<i>`/`.Lgcrel<i>` 与 `obj.new` 的 dtor 接线；
   这是 lexer.py 新的第一墙（8/21 字段：str/list/list[str]/dict）。
2. **堆类型方法签名**：类内 str 形参/返回（lexer 22/33 方法）+ ctor 包装的堆形参 borrow 收尾。
3. **类装饰器**：`@dataclass` 展开后的类定义放行（asm.py/typecheck.py 等模块的首 blocker 是类装饰器）。
4. **继承与其余类语义**：继承/多继承虚槽、类属性、@staticmethod/@classmethod/property、dunder 槽。
5. **asm.py 源解析健壮性**：多行方法签名/字段注解、非 4 空格缩进风格。
6. tests/run 的类语料只有在 1+2+3 之后才可能进入子集（本轮 accepted 15/738 与基线持平）。

# PyAdamas

用 C++23 写的 Python 语法外壳编译器。**词法 → AST → 类型检查 → IR → x86-64 汇编 → 可执行文件**，整条链路自己实现，不生成 C。

目标不是兼容 CPython，而是借 Python 的语法做一门静态类型的编译型语言：类型在编译期定死，值不装箱，调用就是一条 `call`。

```python
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib(30))
```

```bash
$ cmake --preset dev && cmake --build --preset dev && ./build/dev/pyadamas run hello.py
832040
```

性能对比不把倍数写死在 README：逐用例结果按日期存档在 [bench/compare/](bench/compare/)（最新一份 [RESULTS-0.951.md](bench/compare/RESULTS-0.951.md) 生成于 2026-12-07，HEAD `d88fac8`；口径：Release `-O2`、每例 `--rebuild`、每种实现 5 次取最小值，机器与 Python 版本见文件头；12 个基准相对 CPython 5.69×–73.17×，输出与 CPython / Go / C++ 逐字节一致）。历史对照不是验收门槛，日常回归看 `tools/checkall.sh --perf` 的指令数基线，绝对耗时随机器和负载浮动。代价是类型要在编译期定下来：写了标注的变量不能改类型，`x: int = 1` 之后再 `x = "s"` 会被拒。

类和字段也一样：布局在编译期定死，属性访问退化成一条固定偏移的 `movq`。

```python
class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def norm2(self) -> int:
        return self.x * self.x + self.y * self.y
```

## 构建

```bash
cmake --preset dev                 # Debug + Ninja → build/dev/pyadamas
cmake --build --preset dev
cmake --preset release             # Release      → build/release/pyadamas
cmake --build --preset release
ctest --preset dev                 # 9 项：套件 / opt 档位 / 缓存 / 包 / 导入检查 / traceback / GC 等（见 docs/testing.md）
```

需要 CMake 3.28+、Ninja、g++ 13+（`<format>`、`<expected>`、`std::unreachable`）。`build/dev/compile_commands.json` 会生成给 clangd/IDE。编译器本身的运行时间只有十几毫秒，所以 dev 用 Debug；只有跑分才需要 release。模块缓存各自在 `build/<preset>/modcache`，清缓存用 `cmake --build build/dev --target clean-modcache`。

## 用法

```bash
pyadamas check    script.py   # 词法 + 语法 + 类型检查
pyadamas check --syntax script.py   # 只做词法/语法
pyadamas types    script.py   # 打印顶层名字的推断类型
pyadamas ast      script.py   # 打印语法树
pyadamas tokens   script.py   # 打印 token 流
pyadamas ir       script.py   # 打印降级后的 IR
pyadamas asm      script.py   # 打印生成的汇编
pyadamas build    script.py [-o out]   # 编译链接成可执行文件
pyadamas cdecl    header.h -o out.cpya # 从头文件子集生成 .cpya 声明
pyadamas run      script.py   # 编译、链接并运行（产物是临时文件，跑完即删）
```

生成代码优化等级：`-O0` 基础；`-O1` 只开降级/后端的选择性快路径（下标内联、
槽融合、浮点槽提升、循环免检查（含 `for k in range(len(a))` 的 `a[k]`）、块内临时寄存器），
**不跑 IR 优化**；`-O2`（默认）在 `-O1` 之上跑 IR 优化（常量折叠/DCE、静态小函数内联、
静态调用直接化、循环不变量外提、槽载入前移、if→累加器转换、循环旋转、
跨块公共子表达式消除、RC 冗余配对删除、全局提升、字典融合），后端另有跳转消除、
call 前 eax 清零裁剪、序言清零裁剪、函数入口与循环头 32 字节对齐，并默认开启
AVX2 自动向量化（当前 12 个对比基准里 5 个命中，见 [vectorization-coverage.md](docs/vectorization-coverage.md)）。
`--fast-math` 仍解析并参与模块缓存键，但当前不改变生成代码（float `sum` 一律走运行时
的补偿求和，与 CPython 3.12+ 对齐）。模块缓存按等级和 fast-math 区分。

`-O3`（0.847/0.849）在 `-O2` 之上默认打开四类实测非负的 opt-in 优化：`inline_opt`（内联/devirt
深化）、`borrow_opt`（只读借用槽免每轮 inc/dec）、`str_iadd`（`s = s + t` 唯一所有者原地
追加）、`list_suffix`（唯一持有者 list 的后缀原地收缩）；显式 `PYADAMAS_INLINE_OPT=0` / `PYADAMAS_BORROW_OPT=0` / `PYADAMAS_STR_IADD=0` / `PYADAMAS_LIST_SUFFIX=0` 仍可逐项关。
`RA_OPT` 与 `loop_opt` bit2 实测混合/负收益，不进 `-O3`，需要时用对应环境变量显式开。
默认仍是 `-O2`；模块缓存按等级和这些开关区分（清单行 `striadd`）。


`build` 默认把 DWARF 行号（`.file`/`.loc`）和 CFI（`.cfi_*` → `.eh_frame`）写进生成汇编；`addr2line -e prog -f <addr>` 或 `readelf --debug-dump=decodedline prog` 能把机器码映射回源码行。生成函数没有帧指针：`gdb`、libgcc 的展开器和运行时自己的未捕获异常回溯都靠 CFI 逐帧还原。未捕获异常会打印函数级 `Traceback (most recent call last)`（普通帧带文件:行，生成器/协程逻辑帧追加函数名）。中间汇编不靠环境变量保留：要看某个模块的汇编用 `pyadamas asm`，模块缓存的 `mod.s` 留在 `build/<preset>/modcache/<模块>/mod.s`（缓存根可用 `PYADAMAS_CACHE_DIR` 覆盖，见 [development.md](docs/development.md)）。出错时输出带源码行和插入符：

```
bad.py:1:7: error: expected parameter name, found ':'
      1 | def f(:
        |       ^
```

## 现在能做什么

标量、字符串、**bytes**（含迭代与 `%` 格式化）、列表、元组、**字典 / 集合**（字面量、下标读写、`len`、`in`、`for`、`get`/`keys`/`values`/`items`/`update`/`add`、删除类方法）、**切片（读与赋值）**、序列重复（`str`/`list`/`tuple` 乘 `int`）、函数（默认参数、递归、一等值、闭包、`nonlocal`、`lambda`、`*args`/`**kwargs`、装饰器）、推导式（含异步推导式）、`with`、`try/except/else/finally`、`raise`（异常值、`args`、`raise ... from`、自定义异常）、本地包/相对导入（`.py` → `.pya` + `.o`，惰性初始化、增量缓存）、`class`（字段、方法、C3 多继承、零参 `super()`、`@staticmethod`、`@classmethod`、`@property`、类属性）、`if` / `while` / `for`（含循环 `else`）、`break` / `continue`、`assert`、`global`、`del`、`match/case`、复数字面量、f-string（含格式说明）、dunder 协议、`open`/`input`/`sys.stdin`、`print`（含 `sep=` / `end=`）。`struct` 值类型、`cimport`/`cdecl` C 互操作（缓冲区、回调、可变参数、结构体按值）与跨模块继承也已支持。生成器支持 `yield from`；协程支持 `async def` / `await` / `asyncio.run` / `sleep` / `gather` / `create_task`、`Future`、异步生成器（`async for` / `async with`、`asend` / `athrow` / `__anext__` / `aclose`）。标准库内置 `math`/`sys`/`asyncio`/`random`/`os`/`os.path`/`subprocess`/`time`/`itertools`/`collections`/`functools`/`json`/`string`/`re`/`datetime`/`pathlib`/`csv`/`base64`/`binascii`/`heapq`/`bisect`/`hashlib`/`hmac`/`logging`/`statistics`/`textwrap`/`operator`/`fnmatch`/`copy`，以及封装 OpenBLAS 的 `linalg`。堆值用引用计数自动回收，循环收集器回收环和 unknown 容器泄漏；不含堆临时值的代码不会插入任何 RC 指令。

任意精度大整数 `big`（0.357 起落地，0.488/0.495 补齐容器、`divmod`、`round`/三参 `pow` 等）也已支持：超 u64 的十进制字面量、四则/整除/取模、位运算与移位、比较、格式化，`big` 标注与 `cast_big`/`cast_i64` 互转（实测 `a: big = 123456789012345678901234567890` 与 `a: big = 2` 后 `print(a ** 100)` 都可编译运行，见 [big-landing.md](docs/big-landing.md)）；`fractions`/`decimal`/`enum`/`abc` 已内置（`import` 实测通过，但 `Fraction`/`Decimal` 与 `int`/`float` 的混合运算仍受限，见 [stdlib-gaps.md](docs/stdlib-gaps.md)）。

完整的支持清单和语义定义见 [docs/language.md](docs/language.md)。

## 目录

```
src/
  common/token.h  syntax/lexer.h        词法：记号定义、缩进敏感分析器
  common/ast.h    syntax/parser.cpp     语法：AST 节点、递归下降解析器
  syntax/desugar.cpp             lambda 脱糖成合成嵌套 def
  typecheck*.cpp          类型：规则、推断、内置函数表（按语句/表达式/调用/内置拆分）
  ir/ir.h     lower*.cpp     IR：三地址码、AST → IR 降级（按语句/表达式/调用/内置/方法/打印/推导式/导入/匹配/生成器拆分）
  opt*.cpp                O2 优化：折叠/内联/LICM/下标版本化/循环旋转/跨块 CSE
  codegen*.cpp            x86-64：寄存器分配、基本块、指令选择、调用
  main.cpp                CLI 分派与前端入口
  driver/build.cpp        多模块解析、增量缓存、汇编与链接
runtime/
  rt_internal.h           运行时内部接口：类型、全局状态、内部函数声明
  rt_core.c rt_exc.c      引用计数/GC/闭包、异常与 handler 栈
  rt_gen.c rt_agen.c      生成器帧、异步生成器驱动
  rt_async.c rt_task.c    事件循环/协程、Task 与 Future、fd 等待
  rt_str.c rt_list.c      字符串/字符串方法、列表/排序/归约
  rt_dict.c rt_slice.c    字典/集合、查找/切片/range
  rt_class.c rt_complex.c 对象布局/类型检查、复数
  rt_math.c rt_format.c   math/sys/panic、f-string 格式化与 repr
  rt_file.c               文件对象与文本编码
  rt_random.c rt_os.c     MT19937、目录/环境
  rt_subprocess.c         子进程 run
  rt_time.c               时间与 sleep
  rt_stdlib.c             itertools/collections
  rt_functools.c          functools.reduce 与回调跳板
  rt_json.c               json dumps/loads
  rt_re.c                 re 回溯 VM、Pattern/Match
  rt_debug.c              调试表注册与未捕获异常 traceback
tests/                    正例 / 反例 / 运行 / 差分 / 模块 / 基准
docs/                     设计与参考文档（旧文档在 docs/archive/）
tools/                    工具脚本（差分 / 基准 / 同步 / IR dump）
```

## 设计要点

一句话版，展开在文档里：

- **不是 SSA**：Python 变量天生可变，先用「可变槽位 + vreg」；SSA 转换已评估并放弃（vreg 已全 SSA，零收益）。→ [IR](docs/ir.md#为什么不是-ssa)
- **热变量常驻寄存器**：整型槽按活跃区间做线性扫描分配（0.203，callee-saved 寄存器 + 无调用区间借用 r10/r11），浮点槽在无调用函数里用 `xmm8`–`xmm15`；临时值按块做别名与融合。不做图着色，换来的是一条规则就能保证分支、循环、调用全都正确。详见 [regalloc.md](docs/regalloc.md)。→ [代码生成](docs/codegen.md#寄存器策略)
- **前端宽、后端严**：`check` 对真实 Python 文件基本不误杀；`build` 才判断能不能真编译。→ [架构](docs/architecture.md#前端宽后端严)
- **类型挂在指令上**：前端推完的类型一路带到后端，宽度选择不靠猜。
- **类布局编译期定死**：对象是 `[RC 头][vtable][字段…]`，字段偏移和方法槽号都是常量，没有查表也没有哈希。→ [代码生成](docs/codegen.md#对象与虚调用)
- **引用计数不查栈**：所有权由静态类型决定，表达式临时值进运行时临时值栈；纯整数语句、循环、函数的 RC 脚手架在降级期删掉。→ [运行时](docs/runtime.md#内存模型)
- **闭包是 cell + 闭包对象**：被捕获变量转成单元素列表，闭包存代码和 cell 指针；函数值是一等堆值，静态闭包永生。`lambda` 脱糖成嵌套 `def`。→ [代码生成](docs/codegen.md#闭包)
- **RC + 保守循环收集**：堆对象进注册表，分代收集（minor trial-deletion + major 标记-清扫）按存活堆自适应阈值触发（下限 2MB）；根来自全局表、临时值栈、帧记录登记的 unknown 槽和 callee-saved 寄存器，纯类型化帧不扫整段栈。误报只延迟回收，不提前释放。→ [运行时](docs/runtime.md#循环收集器)
- **字典是开放寻址表**：entries 按插入顺序串成双向链表（`order` 只作遍历快照），`set` 复用同一结构；key/value 按静态类型接入 RC，未知类型交给 GC。字符串 key 按字节哈希、逐字节判等。删除用墓碑，摊还 O(1)。→ [运行时](docs/runtime.md#字典--集合)
- **语法糖各归其位**：`lambda` 在类型检查前脱糖成嵌套 `def`，推导式在降级期展开成独立作用域的循环，`with` 在正常/跳转/异常出口补 `__exit__`，装饰器按逆序做普通闭包调用。→ [IR](docs/ir.md#降级规则)
- **异常默认走表驱动零开销展开**：0.202 起非可挂起函数的 `try` 用 Itanium personality + LSDA（`--no-zero-cost-exc` 可回退）；setjmp/longjmp 只保留给可挂起函数（生成器/协程/异步生成器）、`with` 在 `try` 内、Win64，以及富异常实例/多参 `raise`（`src/lower/exc.cpp` 的永久排除清单）。旧口径「`try`/`with`/`finally` 压 handler 记录、`raise` 一次 `longjmp`」仅描述 setjmp 路径；含 handler 的函数关闭热变量寄存器提升，异常跳过的局部引用交给保守 GC。→ [代码生成](docs/codegen.md#异常展开) / [零开销异常](docs/zero-cost-exceptions.md)
- **生成器是状态机 + 堆帧**：含 `yield` 的函数拆成创建包装和 resume，局部槽位在堆帧里；yield 时把 handler 记录摘下，恢复时重新 setjmp；`close()` 和引用计数归零会按挂起点快照跑 `finally` / `__exit__`。→ [运行时](docs/runtime.md#生成器)
- **协程复用同一套状态机**：`async def` 的帧多一个 kind 标记，`await` 是第三种挂起；`asyncio.run` 驱动就绪队列 + 定时器，`gather` 并发启动，`create_task` 立即调度并可 `cancel()`（沿 await 链级联取消），`Future` 支持多等待者、Task 支持多个协程同时等待、`set_result`/`set_exception`/`add_done_callback`，`wait_readable`/`wait_writable` 把 fd 交给事件循环 `poll`；异常通过帧内注入跨 await 传播；异步生成器 + `async for` / `async with` / `asend` / `athrow` / `aclose` 也已接通。→ [运行时](docs/runtime.md#协程与事件循环)
- **模块独立编译 + 链接**：本地 `.py` 模块与内置 `math`/`sys`；每个 `.py` 编译成独立 `.o` 和二进制 `.pya` 接口，入口与依赖按 import 图链接；初始化惰性且只执行一次，源码哈希 + 依赖接口哈希决定是否复用缓存。→ [路线图](docs/roadmap.md)
- **运行时是纯 C**，只依赖 libc + libm，随产物一起链接。

## 已知限制（摘要）

语法层明确拒绝的边角很少，例如 `0x1L` 这类 Python 2 写法；PEP 695 语法（`def f[T](...)`、`class C[T]`、`type Alias = ...`）现在能解析并 build，但类型参数/别名未建模（不做泛型实例化）。整数不是「超 int64 一律拒」：超过 u64 的十进制字面量按 `big` 解析；但落在 `(INT64_MAX, UINT64_MAX]` 的十进制字面量在默认/`int` 上下文仍报 `integer literal too large for int64`（标注 `big` 可接收），`int` 运算溢出仍然是回绕。

能解析、能 `check`，但 `build`/降级期才报错的情况由 `tests/strict/`（22 个用例）钉住，例如未定义名字、`del` 后再读、类不存在的方法/属性、联合接收者的方法调用、非异常值当 `raise` 目标、C ABI 推断失败、异常 `__traceback__` 属性、`float`/`int` 类实例转换、buffer 宽度伪装、`time.struct_time` 不可变；完整清单以 `tests/strict/` 为准。生成器已支持 `yield`、`yield from` 与 `throw`，挂起点可以出现在任意子表达式、`except` 与 `finally` 体内，`finally` 体内的 `return`/`break`/`continue` 也支持；`Generator[Y, S, R]` 标注可收窄 `send` 实参与 `yield` 表达式的类型；生成器表达式是惰性的（脱糖成合成生成器函数，`sum`/`min`/`max`/`any`/`all` 流式消费），只有类体里仍按 list 构造。协程已支持 `async def` / `await` / `asyncio.run` / `sleep` / `gather` / `create_task`（`done()` / `cancel()`，取消级联）、`Future`、异步生成器（`async for`、`async with`、`asend`/`__anext__`/`aclose`）、`wait_readable`/`wait_writable`、Future 回调与 `set_exception`（回调同步执行，`set_exception` 接收异常实例或消息）、`athrow`，`await` 可以出现在任意子表达式与 `finally` 体内，异步推导式只能作为语句、赋值或 `return` 的根表达式。类支持多继承（C3 MRO；附加基类可复用主基类已有字段）、零参 `super().m()` / `super().__init__()`、`@staticmethod`、`@property`/setter/deleter、类属性、`@classmethod`、类装饰器；字段可以不写标注，由 `self.x = ...` 推断。闭包、`lambda`、`*args`/`**kwargs`、推导式、`with`、函数装饰器、`try/except/else/finally`、`raise`、`del`、`match/case`、复数字面量、字典/集合、`in`、容器方法与删除、切片（读与赋值）已支持；循环收集器是保守的，可能延迟回收；`__del__` 0.539 起支持（RC 归零时调用，GC 环回收不调用），弱引用仍不支持。异常值是对象：`except ... as e` 得到一个带 `args` 的异常值，支持 `raise e`、`raise ... from`、`__cause__`、`str(e)` 和 `ValueError("msg")` 构造；自定义异常类继承内置异常，也可以是带字段/方法的普通类（raise/except 绑定/字段/方法都有测试，见 [docs/exc-semantics.md](docs/exc-semantics.md)）；`args` 只保存消息，没有 traceback，`__traceback__`/`__context__` 未实现（build 期明确拒绝）。import 支持本地包与相对导入（需要 `__init__.py`）：`import pkg`、`import pkg.mod as m`、`from pkg import mod`、`from .mod import x`、`from ..pkg import y`，以及静态展开的 `from m import *`（按非下划线名字导出，暂不解析 `__all__`）；跨模块继承已支持（0.139/0.140，含导入基类的 vtable、`super()` 与 `isinstance`）；已内置 `math`/`sys`/`asyncio`/`random`/`os`/`os.path`/`subprocess`/`time`/`itertools`/`collections`/`functools`/`json`/`string`/`re`/`datetime`/`pathlib`/`csv`/`base64`/`binascii`/`heapq`/`bisect`/`hashlib`/`hmac`/`logging`/`statistics`/`textwrap`/`operator`/`fnmatch`/`copy`，以及封装 OpenBLAS 的 `linalg`；导入类可以构造、访问字段和调用方法，类类型出现在跨模块函数签名里也保留。空字典的 key 类型是 unknown，内容相同的动态字符串 key 可能按机器字不等；混合 value 类型会退化成 unknown；`keys()` / `values()` / `items()` 返回列表而不是视图。

语义上有意与 CPython 不同：容器相等是逐元素比较（元素类型未知时退回指针比较）、整数溢出回绕、字符串按 UTF-8 存储但长度/索引/切片按码点（`len("中文") == 2`，字节长度用 `len_bytes` 或 `s.encode()`）、读未初始化（但已声明）的局部变量得到 0（模块级未定义名字在 `build` 期拒绝）。引用计数处理不了的环和 `unknown` / `list[unknown]` / 混合元组引用由保守 GC 兜底；误报只延迟回收。`__del__` 0.539 起支持（RC 归零时调用，GC 环回收不调用），仍没有弱引用。

完整清单（含原因）在 [docs/compatibility.md](docs/compatibility.md)；下一阶段能力面的剩余项见 [docs/next-round-plan.md](docs/next-round-plan.md) 的 §3（能力面剩余，旧 P2 已归档）。

## 验证

| 组 | 数量 | 内容 |
|---|---|---|
| `tests/*.py` | 13（`ls tests/*.py \| wc -l`） | 前端正例，`check` 必须通过；13 个文件累计 40 函数 / 279 语句 / 1253 表达式（2026-11-27 按 `pyadamas check` 输出求和） |
| `tests/fail/*.py` | 107（`ls tests/fail/*.py \| wc -l`） | 反例，必须报出首行 `# expect:` 指定的错 |
| `tests/run/*.py` | 585（`ls tests/run/*.py \| wc -l`） | 编译 + 运行，输出与文件末尾的 `# --- expect ---` 逐行比对 |
| `tests/unsupported/*.py` | 1（`ls tests/unsupported/*.py \| wc -l`） | `check` 必须打「没建模」标记，且 `build` 必须拒绝 |
| `tests/strict/*.py` | 19（`ls tests/strict/*.py \| wc -l`） | 错误只在降级/构建期出现（`check` 看不到），必须 `build` 拒绝并给出指定消息 |
| `tests/diff/` | 7 个生成器（`generators.py` 的 `GENERATOR_NAMES`） | 随机程序与 CPython 比 stdout；默认 `--seeds 3` 共 840 个程序（每种子 280），本轮未重跑 |
| `tools/difftest.sh` | 584 个用例 / 1 个 BUILDFAIL（2026-12-06；521 的 `sorted(key=cmp_to_key(...))`，-O0/-O2 同因） | `tests/run` 的 -O0/-O2 输出自差分；自动跳过 `*_perf`，`PYADAMAS_TEST_JOBS` 调并行度 |
| `tests/modules/` | 57 个目录（`find tests/modules -mindepth 1 -maxdepth 1 -type d \| wc -l`） | 多模块编译 + 运行 + 二次构建缓存命中 |
| `tests/bench/` | 用例集 | 标准库与 RC/GC 基准：同一用例分别用 PyAdamas 与 CPython 跑，`python3 tests/bench/run_bench.py` |
| 零开销异常 | `tests/exc/` 4 套夹具 | `z1_rt` 116 项断言、`z2_codegen` 99 项断言、`z2_rt`、`sem_baseline.sh`（默认 42 个用例）；`tools/lsda_ref/` 做 LSDA 字节交叉校验。表驱动 try 不出现 `_setjmp`；生成器/协程/异步生成器、`with` 在 `try` 内、Win64、富异常实例/多参 `raise` 仍走 setjmp（`--no-zero-cost-exc` 可整体回退） |
| 内存验收 | — | 16MB 地址空间限制下跑拼接 / 对象 / 闭包 / 容器 / 切片 / 删除 / 推导式 / 变长实参 / `with` / 装饰器 / 异常展开 / 生成器 / `yield from` / 协程 / Task / Future / fd 等待 / 异步生成器 / 异步推导式 / 环 / unknown 泄漏 |

```bash
ctest --preset dev
bash tools/checkall.sh --quick --jobs 8      # 一键闸门：构建 + 套件 + difftest + check_size
./build/dev/pyadamas build -o /tmp/run_diff.prog tests/diff/run_diff.py
/tmp/run_diff.prog --pyadamas build/dev/pyadamas --cpython python3 --seeds 3   # 默认 840 个程序
```

本轮闸门记录（2026-12-07，0.951 树，`bash tools/checkall.sh --quick --jobs 8`）：全部 PASS，TOTAL 约 **1:22**（quick 子集：套件 **212 ran ok / 0 失败**、difftest **150 个用例 / 0 不一致**；check_size / win64_target / mn_skeleton 均 PASS；`avx512_vect` 的指令数比对在本机记 SKIP —— `perf_event_paranoid=4`，见 [docs/testing.md](docs/testing.md)）。**全量套件**：**659 ran ok / 0 失败**（0.951 修好了 487/488/503、tarfile 组、521、dict/set 相等、`len()` 段错误）；全量 difftest **596 / 0**；全量 ASan **659 / 0 报告**；`ctest` **12 项全过**。

前端鲁棒性基线必须用脚本现测，数字带日期：`bash tools/frontend_baseline.sh`（2026-12-07，CPython 3.14 标准库 626 个 `.py`）实测 syntax 626/626、default **504/626**、old **506/626**、imports 173/626。default/old 比 0.951 各少 1，是「未标注变量 int↔float 不许换表示」这条语义收紧的代价（新增失败仅 `ctypes/util.py`）。历次口径（0.158 起的 596 文件集、更早的 CPython 3.11 语料等）与明细见 [docs/compatibility.md](docs/compatibility.md)；不同 CPython 版本/文件集不可直接比较。

ASan/UBSan/LSan：最近一次全量记录是 0.699 的 602 rc=0（0 处 sanitizer/leak 报告，见 CHANGELOG）；本轮只跑 `--quick`，未跑全量 ASan。16MB `RLIMIT_AS` 内存验收的用例面与历史结果见 [docs/compatibility.md](docs/compatibility.md) 的验证一节，本轮未复跑。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/index.md](docs/index.md) | 文档地图、术语、维护规则 |
| [docs/architecture.md](docs/architecture.md) | 流水线、模块职责、错误处理、关键取舍 |
| [docs/language.md](docs/language.md) | 语法子集、类型系统、求值语义 |
| [docs/ir.md](docs/ir.md) | IR 指令表、不变量、降级规则 |
| [docs/codegen.md](docs/codegen.md) | 栈帧、调用约定、指令选择、汇编坑 |
| [docs/runtime.md](docs/runtime.md) | 对象布局、运行时函数表、内存模型 |
| [docs/compatibility.md](docs/compatibility.md) | 与 CPython 的差异、验证手段与基线 |
| [docs/testing.md](docs/testing.md) | 全闸门怎么跑：checkall 三种模式、并行度、性能基线 |
| [docs/development.md](docs/development.md) | 构建、测试、调试、扩展 checklist |
| [docs/roadmap.md](docs/roadmap.md) | 当前状态、下一步、技术债 |
| [docs/next-round-plan.md](docs/next-round-plan.md) | 当前轮路线图（0.72x 起）；能力面剩余项在 §3 |
| [docs/unknown-convergence.md](docs/unknown-convergence.md) | unknown 收敛：瓶颈、判负与下一步 |
| [docs/zero-cost-exceptions.md](docs/zero-cost-exceptions.md) | 零开销异常：LSDA/personality 与 Z1–Z5 |
| [docs/experiment-switches.md](docs/experiment-switches.md) | 实验开关默认值、结论与证据 |
| [docs/vectorization-coverage.md](docs/vectorization-coverage.md) | 向量化覆盖：命中与 0 触发基准的拒绝门 |
| [docs/big-landing.md](docs/big-landing.md) | 任意精度 `big` 的落地、动态域与剩余缺口 |
| [docs/str-codepoints.md](docs/str-codepoints.md) | 字符串码点语义 S1–S3 |
| [docs/stdlib-gaps.md](docs/stdlib-gaps.md) | 常用 CPython 模块的可用性与缺口 |
| [docs/concurrent-cycle-gc-design.md](docs/concurrent-cycle-gc-design.md) | 并发 GC（B 路线）设计与阶段结论 |
| [docs/package-management-design.md](docs/package-management-design.md) | 包管理设计与实现路线 |
| [docs/archive/README.md](docs/archive/README.md) | 已轮转出去的旧文档 |

变更记录见 [CHANGELOG.md](CHANGELOG.md)，参与开发见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

Apache License 2.0，见 [LICENSE](LICENSE) 和 [NOTICE](NOTICE)。

Copyright 2026 Mcd0_LUO。

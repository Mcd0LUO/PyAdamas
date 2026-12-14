# PyAdamas

用 PyAdamas 自身实现的原生编译器，采用 Python 风格语法。**词法 → AST → 类型检查 → IR → x86-64 汇编 → 可执行文件**，整条链路自己实现，不生成 C。

目标不是兼容 CPython，而是借 Python 的语法做一门静态类型的编译型语言：类型在编译期定死，值不装箱，调用就是一条 `call`。

```python
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib(30))
```

```bash
$ cmake --preset dev && cmake --build --preset dev && ./build/native/pyadamas run hello.py
832040
```

性能对比不把倍数写死在 README：逐用例结果按日期存档在 [bench/compare/](bench/compare/)（最新一份 [RESULTS-0.951.md](bench/compare/RESULTS-0.951.md) 生成于 2026-12-07，HEAD `d88fac8`；口径：Release `-O2`、每例 `--rebuild`、每种实现 5 次取最小值，机器与 Python 版本见文件头；12 个基准相对 CPython 5.69×–73.17×，输出与 CPython / Go / C++ 逐字节一致）。历史对照不是验收门槛，绝对耗时随机器和负载浮动。代价是类型要在编译期定下来：写了标注的变量不能改类型，`x: int = 1` 之后再 `x = "s"` 会被拒。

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

主线采用离线自举：默认使用已验收的 R93 种子编译 `src/`，R89 保留作[独立对照和回退](bootstrap/README.md)，C11 编译器构建运行时。支持 Linux x86-64；需要 CMake 3.28+、Ninja、Python 3.10+（含 `lzma`）、`cc` 和 binutils。无需安装 C++ 编译器或联网。

```bash
bash bootstrap/bootstrap.sh
export PATH="$PWD/build/native:$PATH"
pyadamas --version
ctest --test-dir build/native --output-on-failure
```

也可用 `cmake --preset dev && cmake --build --preset dev`。默认 `dev` 产物在 `build/native/`，`release` 在 `build/native-release/`。已有构建更新用 `cmake --build build/native`，不要在旧 C++ 构建目录上重配。种子的来源和验证方法见 [bootstrap](bootstrap/README.md)。

默认构建已启用 [R90 分区自编](docs/arch/194-r90-compiler-units.md)。普通函数体修改只会重编受影响的单元；需要比对时可在另一个构建目录使用 `-DPYADAMAS_SERIAL_BOOTSTRAP=ON`。

## 用法

```bash
pyadamas check script.py
pyadamas build -O0 -o /tmp/hello script.py
pyadamas run -O2 script.py
pyadamas asm -O2 script.py
pyadamas deps --json script.py
```

正式驱动支持 `-O0` 和 `-O2`，不再回退。`check` 检查当前编译器的可编译性，不是历史前端的语法扫描模式。旧驱动专有命令（如 `types`、`tokens`、`ir`、`cdecl`）不在当前 CLI 契约内。旧实现保存在 `archive/cpp-compiler` 分支和 `cpp-final` 标签。

## 现在能做什么

标量、字符串、**bytes**（含迭代与 `%` 格式化）、列表、元组、**字典 / 集合**（字面量、下标读写、`len`、`in`、`for`、`get`/`keys`/`values`/`items`/`update`/`add`、删除类方法）、**切片（读与赋值）**、序列重复（`str`/`list`/`tuple` 乘 `int`）、函数（默认参数、递归、一等值、闭包、`nonlocal`、`lambda`、`*args`/`**kwargs`、装饰器）、推导式（含异步推导式）、`with`、`try/except/else/finally`、`raise`（异常值、`args`、`raise ... from`、自定义异常）、本地包/相对导入（`.py` → `.pya` + `.o`，惰性初始化、增量缓存）、`class`（字段、方法、C3 多继承、零参 `super()`、`@staticmethod`、`@classmethod`、`@property`、类属性）、`if` / `while` / `for`（含循环 `else`）、`break` / `continue`、`assert`、`global`、`del`、`match/case`、复数字面量、f-string（含格式说明）、dunder 协议、`open`/`input`/`sys.stdin`、`print`（含 `sep=` / `end=`）。`struct` 值类型、`cimport`/`cdecl` C 互操作（缓冲区、回调、可变参数、结构体按值）与跨模块继承也已支持。生成器支持 `yield from`；协程支持 `async def` / `await` / `asyncio.run` / `sleep` / `gather` / `create_task`、`Future`、异步生成器（`async for` / `async with`、`asend` / `athrow` / `__anext__` / `aclose`）。标准库内置 `math`/`sys`/`asyncio`/`random`/`os`/`os.path`/`subprocess`/`time`/`itertools`/`collections`/`functools`/`json`/`string`/`re`/`datetime`/`pathlib`/`csv`/`base64`/`binascii`/`heapq`/`bisect`/`hashlib`/`hmac`/`logging`/`statistics`/`textwrap`/`operator`/`fnmatch`/`copy`，以及封装 OpenBLAS 的 `linalg`。堆值用引用计数自动回收，循环收集器回收环和 unknown 容器泄漏；不含堆临时值的代码不会插入任何 RC 指令。

任意精度大整数 `big`（0.357 起落地，0.488/0.495 补齐容器、`divmod`、`round`/三参 `pow` 等）也已支持：超 u64 的十进制字面量、四则/整除/取模、位运算与移位、比较、格式化，`big` 标注与 `cast_big`/`cast_i64` 互转（实测 `a: big = 123456789012345678901234567890` 与 `a: big = 2` 后 `print(a ** 100)` 都可编译运行，见 [big-landing.md](docs/big-landing.md)）；`fractions`/`decimal`/`enum`/`abc` 已内置（`import` 实测通过，但 `Fraction`/`Decimal` 与 `int`/`float` 的混合运算仍受限，见 [stdlib-gaps.md](docs/stdlib-gaps.md)）。

完整的支持清单和语义定义见 [docs/language.md](docs/language.md)。

## 目录

```
src/
  frontend/         词法、语法和脱糖
  typecheck/        类型分析
  ir/               中间表示、元数据
  lower/            语义降级、模块与外部调用
  opt/              优化遍
  backend/          x86-64 发射、ABI 与寄存器分配
  driver/           CLI、编译与链接
bootstrap/          固定种子、校验和离线构建
runtime/            C11 运行时
stdlib/             标准库与接口声明
tests/compiler/     自举、独立行为与规范输出夹具
tools/              拼合、测试、发布等辅助脚本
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

```bash
bash tools/checkall.sh --dev         # 只构建编译器与本机运行库
bash tools/checkall.sh               # 默认双档冒烟，不额外自编
bash tools/checkall.sh --case 122_gen_throw.py  # 指定用例
bash tools/checkall.sh --merge       # 一次生产自编及冒烟 + 完整双档和规范对照
bash tools/checkall.sh --release     # 发布：完整双档 + 两条三代冷固定点
bash tools/checkall.sh --fixedpoint  # 只排查单体固定点
```

完整运行语料按文件末尾的期望输出和用例声明的语言选项核验；程序运行与独立封装均不得借用旧编译器。固定点要求两次自应用的汇编和链接产物逐字节相同，并核对行为。当前范围和迁移前后的等待成本见 [正式交接记录](docs/arch/193-native-handoff.md)。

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
| [docs/testing.md](docs/testing.md) | 全闸门怎么跑：原生验证分级、并行度、性能基线 |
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

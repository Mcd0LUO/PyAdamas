# 与 CPython 的差异及验证方法

PyAdamas 不追求兼容 CPython：语义是按静态类型的需要重新定的。但**正确性**仍然拿 CPython 当基准——对同一段程序，两边 stdout 必须一致，除非差异在这份文档里写清楚了。

## 一、语义差异（故意的）

| 写法 | PyAdamas | CPython | 原因 |
|---|---|---|---|
| 异构容器的 `==`（如 `[1, "s"]`） | 按指针比较 | 逐元素比较 | 元素类型未知，编不出通用比较链 |
| 读未赋值的局部变量 | 得到 0 / `None` | `UnboundLocalError` | 槽位在栈上，初值是 0；做「已初始化」标记要额外一张表 |
| 整数溢出 | 回绕成 **int64**（具体表现见本节「int64 溢出、越界转换与越界算术」） | 自动升格为任意精度 | 裸 `int` 是 64 位；需要无符号/定宽用 `u32`/`u64`（`cast_u32`/`cast_u64`，见 language.md「整数宽度」），需要任意精度用 `big`（`cast_big`，见 big-landing.md）；回绕是性能来源，不是待修 bug |
| 未标注变量先存 float/str 再存另一类型 | 允许（实测 `v="x"; print(v); v=1.5; print(v)` 输出 `x`、`1.5`） | 允许，运行时换对象 | 槽表示/重绑已放开（此前“`cannot rebind to` 编译错误”描述已过时）；**显式类型标注**变量的跨域错赋（如 `x: int = "s"`）仍按声明类型在编译期拒绝 |
| `1 << 70` | `64` | `1180591620717411303424` | x86 的移位次数按 64 取模 |
| `2 ** -1` | `0` | `0.5` | 整数幂走整数实现，负指数直接返 0 |
| `x: float = 1; print(x)` | `1.0` | `1` | 标注决定存储类型，int 在 float 位置被真的转成 double |
| `print` 的求值顺序 | **边算边写**：每求值完一个实参就立刻写出，所以求值副作用会穿插进输出（`print(v(1), v(2))` 输出 `1 eval 2`，CPython 是 `eval 1`/`eval 2`/`1 2`）；`sep` 在第一个实参前求值、`end` 最后求值 | 先把全部实参和关键字算完再写 | `print` 是降级期展开的（`src/lower/print_call.py` 的 `gen_print`），不是函数调用。改成「先全算完再写」机制上是可行的（`new_temp_slot` + `store_slot` 暂存，RC 由降级侧暂存槽的 retain 与语句水位负责，不需要新不变量），但真难点是**借用值**：降级约定里 `list.get`/`field.get` 只是借用，`print(a[0], a.pop())` 的暂存窗口会悬垂。收益（求值顺序可见性）与代价（借用 retain 口径要逐一验证 + 每个 print 语句帧变大 + Starred 分支单独适配）不成比例，**2026-12-07 判负不修**。触发重审：值表示/RC 机制重构，或出现真实用户代码因此出错 |
| 自引用容器相等（`a.append(b); b.append(a); a == b`） | 返回 `False`（`depth > 32` 退回同一性，不崩） | 抛 `RecursionError` | PyAdamas 无解释器递归计数（`sys.setrecursionlimit` 未建模），按「宁可保守判不等，不可崩」处理。没有这条守卫时是栈溢出段错误（ASan `stack-overflow`）。旧 `unknown-convergence.md` 已随 C++ 文档移除 |
| `assert x, "msg"` | 抛 `AssertionError("msg")`；无消息时 `assertion failed` | 同 Python（消息文本一致） | 消息只保留字符串内容 |
| `except ... as e` | `e` 是异常值对象，`e.args` / `str(e)` 可用；`raise ... from cause` 会记录 `__cause__`（可判 `is None`） | `e` 是异常对象，有完整 `args` / traceback | `args` 只保存消息，多参构造（0.169 起可编译）的元素按字符串保存（0.723 实测 `ValueError(1,2,3).args` 打印 `('1', '2', '3',)`、`args[0] == "1"`）；异常值没有 traceback 对象（`e.__traceback__` 在 `build` 报未实现）；`__cause__` 能判空，但 `str(cause)` 取不到消息（0.723 实测，待复核） |
| 未捕获异常 | 先打印函数级 `Traceback (most recent call last)`（普通帧文件:行；生成器/协程逻辑帧仅函数名），再 `pyadamas: uncaught ValueError: msg`，`exit(1)` | traceback + `ValueError: msg`，退出码 1 | 没有异常对象 traceback；内联后归到调用者；async/generator 帧无挂起行号；`stdlib/traceback.py` 的显式 `limit=None` 按 CPython 语义表示不限制帧数（位置参数、关键字和动态调用一致） |
| 异常类型 | 内置异常名 + 继承匹配；`ValueError("msg")` 产生异常值，`raise e` / `raise ... from` 可用；自定义异常类支持**富类体**（字段、方法、`__init__`，如 `class MyError(ValueError)`），也可继承内置异常或另一个自定义异常 | 完整异常类层次、traceback | 富异常类按普通类机制工作（`tests/run/155_exc_value.py` 覆盖），但**不继承内置异常值的 `args` / `__traceback__` 属性**（`e.args` 在富类实例上编译报错）；`str(富异常实例)` 走默认对象文本（`<Rich object>`），不是继承的异常消息（0.723 实测）；没有 traceback 对象 |
| 运行时错误 | `IndexError` / `KeyError` / `ZeroDivisionError` / `OverflowError` / `ValueError` / `AssertionError` 可捕获 | 同类异常 | 内部不变量/OOM 仍然直接退出 |
| `range(a, b, c)` 的 `c` | `for ... in range(...)` 里必须是整数字面量；作为值使用时可以是任意 int 表达式 | 任意表达式 | 循环步长在降级期就要定下来；range 对象在构造时求值，没有这个限制 |
| 默认参数不是字面量 | `build` 报错 | 运行时求值 | 默认值在调用点内联填充 |
| `*args` | 形参是 `list[T]` | 形参是 tuple | 列表和元组在 PyAdamas 里表示相同；`len` / 下标 / 迭代一致 |
| 函数装饰器 | `@dec` 在定义点立即执行，包装函数必须用固定形参转发 | 任意可调用 | 没有运行时签名信息，`*args` 转发给 unknown 被装饰者无法绑定 |
| `with` | 只支持类实例的 `__enter__` / `__exit__`；正常、`return` / `break` / `continue` 和异常路径都调用 `__exit__` | 完整上下文管理协议 | `__exit__` 返回值只有真/假语义；异常路径传 `(type, message, None)` |
| import | 本地 `.py` 与包（包需要 `__init__.py`），支持相对导入与静态展开的 `import *`；`m.x` 直接读写模块全局；`from m import x` 是快照；模块别名不能当值 | 任意模块/包、运行时模块对象 | 支持包/相对导入/静态 `import *`（按非下划线导出）；**当前自举 gate/独立构建对本地模块/包导入仍拒编**（见 [dynamic-values-r144.md](archive/dynamic-values-r144.md) §4.7）；已解析模块的静态坐标元数据支持 `__name__`/`__file__`/`__package__`，入口补 `__package__ = None`、`__spec__ = None` 并把入口 `__file__` 规范化为绝对路径；native `math` 补 `__name__`/`__package__`（`math.__file__` 仍编译期拒绝）；没有 `__loader__`/`__path__`/`__dict__` 或模块对象；支持导入类作主基类或附加基类（字段、覆盖方法、`super()`、`isinstance`、字面量字段默认值、跨模块 classmethod 的 `cls(...)` 重绑定）；动态 classmethod 的 `cls.x` 仍按声明类解析、方法值暂不支持，子类 `__init__` 签名需与基类兼容 |
| 模块初始化 | 第一次执行 import 时惰性运行一次；循环导入编译期报错 | 支持循环导入和部分初始化 | 初始化失败的模块不会再重试；模块对象不可见 |
| 推导式 | list/set/dict 推导式按循环展开；生成器表达式脱糖成合成生成器函数，惰性求值；含 `async for` 的推导式在协程里可挂起；含 lambda 的推导式改写成生成器表达式 + 构造器，循环变量可被捕获 | 同 Python | 异步 list/set/dict 推导式只能作为语句/赋值/`return` 的根表达式；异步生成器表达式（`(x async for ...)`）已支持，可出现在任意表达式位置；类体里的生成器表达式仍按 list 构造；推导式内部不能引用循环变量的生成器表达式 |
| 生成器 | 状态机 + 堆帧；`for` / `next` / `send` / `throw` / `close` / `yield from`；`yield from` 把 `throw` 转发给子生成器；跨 `yield` 跑 `finally` / `__exit__`；挂起点可在任意子表达式、`except` 与 `finally` 体内；生成器/协程/异步生成器类型跨模块保留元素/结果类型；`Generator[Y, S, R]` 标注分别约束产出值、发送值和完成值 | 完整生成器协议 | 未标注 `Generator[Y, S, R]` 时 `send` 值与 `yield` 表达式静态是 unknown（`yield from` 可推断子生成器完成值，`StopIteration.value` 不检查） |
| 协程 / Task / Future | `async def` / `await` 复用生成器帧；`asyncio.run`/`sleep`/`gather`/`create_task`；`done()`/`cancel()`/`result()`/`exception()`；Future 多等待者、Task 多等待者、`set_exception`、`add_done_callback`；取消级联；`wait_readable`/`wait_writable` + poll；异步生成器 + `async for` + `async with`；异步推导式 | 完整 asyncio（Task 组/Future 回调/I/O 流） | `await` 可位于任意子表达式与 `finally` 体内（跨挂起的 vreg 由降级器溢写到帧槽）；异步生成器有 `asend`/`athrow`/`__anext__`/`aclose`，`aclose` 不会 await `async with` 的 `__aexit__`，停在 `async with` 里被直接回收时不 await 退出；Future 回调同步执行；`set_exception` 接收异常值或消息；`exception()` 返回异常值；`CancelledError` 是内置名；`wait_readable` 不是 CPython 标准 API；`gather` 结果元素所有权按静态类型（0.158）；Task 支持多等待者（0.158）；**事件循环是进程全局的**：同一时刻只有一个 `asyncio.run`，第二个（另一个 vthread 里）**确定性地**抛 `RuntimeError: event loop is already running` —— 不做 per-vthread 事件循环，因为 `loop_ready`/`loop_timers` 等是 GC 根，改成 TLS 会让非主 M 的循环对象对主 M 的 GC 不可见（0.951 起从「随机踩内存/随机 stalled」改成原子 test-and-set 的确定性拒绝）|
| 递归深度 | 受栈大小限制（万级） | 默认 1000，可调 | 没有解释器递归检查 |
| 字段初值 `x: int = []` | 每次构造重新求值，实例之间独立 | 类属性，所有实例共享 | 更安全；也避免可变默认值的经典 bug |
| 类体里的普通赋值 | 是类属性：所有实例共享一份存储，`C.x` / `cls.x` / `self.x` 都能读到；子类赋值走写时复制，基类不受影响 | 类体是独立命名空间，属性存在类对象上 | `if`/`for` 等其它类体语句仍按模块全局处理；`obj.类属性 = v` 不支持（对象布局编译期定死） |
| `@classmethod` | 支持；entry 模块本地方法 `cls` 静态绑定并在子类重编译；非入口 / 跨模块方法用运行期类对象（带 vtable 与构造器），`cls(...)` 构造实际子类、`cls.m(...)` 动态分派 | 运行期传入 `type(obj)` | 跨模块 `cls.x` 类属性仍按声明类解析；子类 `__init__` 签名需与基类兼容；动态 classmethod 作为方法值暂不支持 |
| 自定义方法装饰器 | 类创建时按从下到上应用，结果存成类属性；`obj.m(...)` 以 self 为第一个实参调用包装函数，继承沿 MRO 读同一份；`C.m(obj, ...)` 显式传 self，`super().m(...)` 自动补 self；走 `dunder_call` 的 dunder（算术/比较/str/len/hash/iter/contains）、构造（`__init__`）、`with`/`async with` 协议、`__call__` 也可装饰（装饰后不填 vtable 槽，调用点从类属性取包装函数并补 self） | 同 Python（方法装饰器返回的值按描述符绑定） | 装饰器必须返回已知签名的函数且用固定形参 |
| 方法值 `obj.m` / `C.m` | 合成闭包捕获接收者：普通方法 `vcall`（子类覆盖生效）、静态/类方法 `vcall_static`、类接收者的静态/类方法 `call_direct`；默认参数与关键字参数可用 | 同 Python（descriptor 绑定） | 类接收者上取普通方法的值不支持；跨模块 / 动态 classmethod 的方法值暂不支持 |
| 类的属性 | 声明过的字段，或 `self.x = ...` 就地长出来的字段 | 可随时给实例挂任意属性 | 偏移是编译期常量，没有运行时 `__dict__` |
| `print(obj)` | 有 `__str__`（或 `__repr__`）就调，否则 `<Point object>` | 同 Python（默认文本带模块名和地址） | 默认文本没有模块名和地址 |
| 协议 dunder | `__str__`/`__repr__`/`__eq__`/`__ne__`/`__len__`/`__hash__`/`__contains__`/`__iter__`/算术与比较类 dunder 走 vtable；`in` 需要 `__contains__`，`<` 等需要比较 dunder，算术需要对应 dunder，否则编译报错 | 完整数据模型 | `__format__`/`__bool__`/`__reversed__` 已建模（`format()`/f-string 格式说明、真值、`reversed()`）；`__eq__` 的 other 限 unknown 或类类型；只定义 `__eq__` 没定义 `__hash__` 的类在 **typed** dict/set 里按身份处理（unknown 域抛 unhashable，见 §一末尾 0.435 记录） |
| `random` | MT19937 与 CPython 同种子同序列；`random`/`seed`/`randint`/`uniform`/`choice`/`shuffle`/`randrange`/`getrandbits`/`gauss`/`expovariate`/`triangular`/`sample`/`choices`，以及 `Random` 实例方法 | 完整 random（`bytes`/`betavariate`/`gammavariate`/`choices` 的 `weights` 未实现） | `gauss`/`expovariate` 的算法与 CPython 不同，序列不保证一致；`choices` 的 `k` 是关键字参数（同 CPython）；省略种子时时间 + pid 播种 |
| `os` / `os.path` | `listdir([path])`（可无参默认 `"."`）、`getenv(key[, default])`、`mkdir`/`rmdir`/`remove`/`unlink`/`rename`/`replace`/`getcwd`/`cpu_count`/`getpid`/`getppid`/`chdir`/`chmod`/`access`/`makedirs`/`umask`/`system`/`urandom`；`stat`/`lstat` 与 `st_size`/`st_mode`/`st_nlink`/`st_mtime_ns`/`st_atime_ns`/`st_ctime_ns` 等字段；`walk`（返回 `list[tuple[str, list[str], list[str]]]`，兄弟目录顺序与 `dirs` 一致）；`open`/`read`/`write`/`close`/`lseek`/`dup`/`fdopen` 与 `O_*`；`environ` 读取及写回进程环境；`join`/`exists`/`isdir`/`isfile`/`islink`/`isabs`/`commonprefix`/`basename`/`dirname`/`normpath`/`abspath`/`expanduser`/`splitext`/`realpath`/`getsize`/`getmtime`/`split`/`samefile`/`relpath`；常量 `sep`/`altsep`/`linesep`/`F_OK`/`R_OK`/`W_OK`/`X_OK`；常用位置形参的关键字调用（`listdir(path)`、`getenv(key,default)`、`mkdir`/`rmdir`/`remove`/`unlink`/`chdir`/`stat`/`lstat(path)`、`chmod/access(path,mode)`、`rename/replace(src,dst)`、`open(path,flags,mode)`、`walk(top)`、`exists/isfile/islink(path)`、`isdir(s)`/`isabs(s)`） | 完整 os | `environ` 每次访问重新构造快照：通过静态 `os.environ`（含 `import os as o` 别名）的 `k=v` 下标赋值、`+=`/`*=`、`del`（含多目标）、`pop([default])`、`update(dict)`/`update(k=v, ...)` 写回真实进程环境且立即被后续读取/`getenv` 看到；`clear`/`popitem`/`setdefault` 与 `update(**d)` 等未实现形态编译期显式拒绝，`d = os.environ`/`d: dict[str, str] = os.environ` 别名赋值编译期拒绝（引导 `dict(os.environ)` 复制或直接写 `os.environ[k]`），`from os import environ` 编译期拒绝（引导 `import os` 后用 `os.environ`），Win64 键大小写不敏感/大写归一未建模；`walk` 返回立即物化的 list 而非惰性生成器，不支持 `topdown`/`onerror`/`followlinks`；`commonpath` 未实现；非清单内关键字不收（`join(path=)`、`makedirs(name=)`、`read`/`write`/`umask`/`commonprefix` 等位置-only 不收关键字）；`getenv` 缺失返回 `None`；Win64 `altsep` 为 `'/'`、`isabs` 在 Win64 与 CPython 3.14 `ntpath.isabs` 对齐（33 组边界路径对拍全一致；与 3.11 在 `\x`、`/`、`\\` 上有版本规则差异）、`getppid` 返回真实父 pid；`st_mtime`/`st_atime`/`st_ctime` 为 `int`，`st_mtime_ns`/`st_atime_ns`/`st_ctime_ns` 为纳秒整数（Win64 按秒字段 ×1e9，无亚秒精度）、`st_ino` 为 0；`join`/`relpath` 分隔符用 `'/'`；`OSError` 文本与 CPython 平台相关格式有差异（断言异常类型而非精确文本）；`os.path` 是独立模块别名：`import os.path as p`、`from os.path import ...` 与 `import os` 后的 `os.path.x` 都可用；裸 `import os.path`（不带 `as`）与用户包子模块链 `pkg.sub.x` 仍不支持（要 `import pkg.sub as s`） |
| `subprocess` | `run` 支持 `capture_output`/`text`/`timeout`/`check`/`shell`/`cwd`/`input`/`env`（`input` 收 `str`/`bytes`；`env` 为 `dict[str, str]` 整体替换子进程环境），`args` 可以是 `list[str]` 或字符串；`Popen` 支持 `shell`/`cwd`/`stdin`/`stdout`/`stderr`（`PIPE`/`DEVNULL`/`STDOUT`）/`env`，方法 `wait`（位置或 `timeout=`）、`communicate`（位置或 `input=`）、`poll`、`kill`/`terminate`/`send_signal`，属性 `pid`/`returncode`/`stdout`/`stderr`/`stdin`；`run` 在 `text=True` 时捕获输出 `\r\n`→`\n` 归一；`Popen` 句柄析构不再杀掉仍存活的子进程（fire-and-forget）；`TimeoutExpired`/`CalledProcessError`/`SubprocessError` 支持裸名捕获、`from subprocess import ...`（不带 `as`）及 `except subprocess.X`/`sp.X`；支持 `from subprocess import run, Popen`（含 `as` 别名）与 `from subprocess import PIPE, DEVNULL, STDOUT` | 完整 subprocess | 捕获流恒为 `str`（`text=False` 也不返回 `bytes`，`text` 不开启时不做 `\r\n` 折叠，`communicate` 不做换行折叠）；`Popen.returncode` 静态为 `int`，子进程未退出时返回 `0` 而非 `None`（判存活用 `p.poll() is None`）；`communicate()` 对没开管道的流返回 `""` 而非 `None`、类型为 `tuple[str, str]`，二次调用不缓存首次结果；`input` 先同步写尽并关 stdin 再泵 stdout/stderr（超大 `input` 且子进程不先读 stdin 而大量写 stdout 时可能阻塞）；`input` 与非默认 `stdin` 同用抛 `ValueError`；`preexec_fn`/`encoding`/`errors`/`start_new_session`/`communicate(timeout=)` 未实现，传入这些未支持关键字在编译期显式拒绝（不静默忽略）；不支持异常属性 `.returncode`；异常 from-import 用 `as` 别名后 `except 别名` 不支持；超时/`CalledProcessError` 的 `str(e)` 文本与 CPython 不同；POSIX exec 失败按退出码 127，Win64 `CreateProcessW` 失败抛 `OSError` |
| `time` | `time`/`monotonic`/`perf_counter`/`sleep`，秒为单位 | 完整 time | 没有 `localtime`/`gmtime`/`strftime`/`mktime` |
| `string` | 常量 + `capwords()`，随编译器分发 `stdlib/string.py`；常量纯 PyAdamas，`capwords` 走单遍 intrinsic | 完整 string | 子集；`capwords` 单遍扫描、只分配一个输出串 |
| `itertools` | `chain`/`repeat`/`islice`/`product`/`permutations`/`combinations`/`combinations_with_replacement`/`zip_longest`/`accumulate`，按实参静态特化，返回 list；`chain` 的实参静态类型必须是 `list`（非 list 迭代器编译期 fail-closed，不再把 generator 当 list 读出静默错值） | 完整 itertools | 立即求值，没有惰性迭代器；`islice` 只接受 `(x, stop)`；`zip_longest` 用 `Optional[T]` 补 `None`；Optional 元素在容器 repr 里按**裸值**打印（`[(1, 'a'), (2, None)]` 显示为 `[(1, a), (2, None)]`）；经典 `__iter__`/`__next__` 迭代器可作 `chain.from_iterable`/`islice` 实参（同样立即物化，见本节「经典 `__iter__`/`__next__` 迭代器物化消费」行） |
| `collections` | `Counter`/`most_common`、`OrderedDict()`（dict 本来就保序）、`deque([iterable[, maxlen]])` 的 append/appendleft/pop/popleft/rotate/clear/extend/extendleft/remove/count/index/insert/reverse/copy + `len`/下标/迭代/`.maxlen`、`defaultdict([factory[, initial]])`（工厂限内置零参类型） | 完整 collections | 没有 `namedtuple`；`Counter` 返回普通 dict；`OrderedDict` 只支持空构造；`defaultdict` 的 `default_factory` 属性不可读，静态类型仍是普通 dict；deque 只在元素明确是堆类型时才增减引用（字符串元素可能泄漏，不会崩）；**deque 不支持 float 元素**（0.951 起编译期报错 —— 以前 `deque([1.5])` 迭代会段错误、下标读静默给 0.0，因为裸 double 位模式被当 int 存；运行期对 unknown 路径也兜了一道 TypeError）；未指定 `maxlen` 时 `.maxlen` 返回 **-1**（不是 `None`） |
| `functools` | `reduce`/`wraps`/`partial`/`lru_cache`（装饰器） | 完整 functools | `partial` 不能作用于 `*args`/`**kwargs` 函数或方法值；`lru_cache` 只支持普通函数（不支持方法、零参函数），键类型限 `int`/`bool`/`float`/`str`，缓存无上限并忽略 `maxsize`；`wraps` 只作装饰器用（不建模 `__name__`/`__doc__`，装饰器链里整层跳过）；`reduce` 的 float 元素要求 f 形参是 float；经典 `__iter__`/`__next__` 迭代器可作 `reduce` 输入（见下行） |
| 经典 `__iter__`/`__next__` 迭代器物化消费 | `__iter__` 返回非生成器类实例且该类定义了 `__next__` 时：第一批支持 `list()`/`tuple()`，第二批扩展到 `set`/`frozenset`/`sorted`（含 `reverse`、`key=len`）/`sum`（含 `start`，支持 int/float 元素）/`any`/`all`/`min`/`max`（含 `key=len`）/`zip`/`enumerate`、`dict(pairs)`（`__next__` 标 `-> tuple[K, V]` 时静态 `dict[K, V]`，无返回注解时为 `dict[unknown, unknown]`）/`dict.fromkeys`、`functools.reduce`、立即求值的 `map`/`filter`、list/set/dict 推导式（含 `if` 过滤、嵌套/多层 `for`、循环目标对产出 tuple 解包），以及 `itertools.chain.from_iterable`/`islice` | 惰性迭代器协议：消费方按需取 `next`，`reversed`/`TypeError` 等在运行期发生 | 所有上述入口都在调用点**立即物化/消费**，不构造惰性迭代器包装：① `map`/`filter`/`zip`/`enumerate`/`chain`/`islice` 返回的是 list，对它们的结果再调 `next()` 不支持（CPython 返回惰性迭代器）；② 对单趟源做截断消费（如 `zip(it, [7, 8])` 只取 2 个、`islice` 截断）在 PyAdamas 会把源迭代器耗尽，CPython 只消费所需前缀，因此剩余状态不同；无限迭代器不能传给这些入口；③ `reversed(it)` 对无 `__reversed__` 的纯迭代器在**编译期**拒绝（`unsupported: reversed() over iterator without __reversed__`），CPython 是运行期 `TypeError`；④ 只有 `__iter__` 没有 `__next__` 的类在这些消费入口编译期 fail-closed（`iter(it)` 返回非迭代器），CPython 为运行期 `TypeError`；⑤ `any`/`all` 布尔结果与 CPython 一致，但走 `gen_agg_seq` 先把迭代器完整物化成 list 再循环判真值（与既有用户类可迭代对象 `any`/`all` 路径一致），**不短路底层 `__next__` 拉取次数**（实测对前 2 项为假值、后续递增的非零 int 序列 `Sc` 调 `any(it)`：CPython 拉取 2 次即停，PyAdamas `__next__` 被调用 6 次（5 个元素 + 1 次 `StopIteration`））。⑥ 对迭代器对象本身做元组/星号解包（`a, b = it`、`a, *r = it`）及 `iter(callable, sentinel)` 尚未支持（编译期拒绝）。回归 `tests/run/self_iterator_list_tuple.py`、`tests/run/self_iterator_consumers.py`、`tests/run/self_iterator_comprehensions.py` 及 `tests/fail/self_iterator_*.py` |
| `datetime` | `date`/`datetime` 构造、`now`/`today`、字段、`isoformat`/`strftime`/`weekday`、`date`/`datetime` 的 `replace`；`timedelta` 构造、字段、`total_seconds()`、加减、乘/除整数、取负、比较与打印 | 完整 datetime | 没有时区与 `fromtimestamp`；`datetime.datetime.now()` 这种链式类方法不支持，用 `datetime.now()` |
| `pathlib` | `Path` 构造、`/` 运算符、`str(p)`、`name`/`stem`/`suffix`/`parent`/`parents`/`parts`、`exists`/`is_file`/`is_dir`/`is_absolute`、`read_text`/`write_text`/`read_bytes`/`write_bytes`、`iterdir`/`glob`/`mkdir`、`joinpath`/`relative_to`/`resolve`/`absolute`/`touch`、`unlink`/`rmdir`/`with_suffix` | 完整 pathlib | `glob` 支持 `*`/`?`/`**`，不支持字符类 `[...]`；`mkdir` 只收关键字参数（同 CPython）；`parents` 返回可下标/迭代的 `list[pathlib.Path]`（绝对/相对/根/`.` 顺序同 CPython；Win64 保留输入分隔符风格） |
| `heapq` / `bisect` / `binascii` | 纯 PyAdamas 实现；`heapq` 的 push/pop/替代与 nlargest/nsmallest，`bisect` 的左右查找与 insort，`binascii` 的 hexlify/unhexlify | 完整模块 | `heapq` 的堆元素只接受 `list[int]`（`list[float]` 此前能编译但 `heappop` 返回位模式整数，0.476 起编译期拒绝）；`bisect` 目前只接受有序 `list[int]`，`hi` 省略或 0 表示列表末尾；`binascii` 没有 CRC/Base64 底层接口 |
| `base64` / `hashlib` / `hmac` | base64 的 b64/urlsafe/b16/b32/`encodebytes`；hashlib 的 `md5`/`sha1`/`sha256`；`hmac.new` + `update`/`digest`/`hexdigest` | 完整模块 | base64 不支持 `validate=`/`altchars=` 与 `str` 输入；hashlib 不支持 `usedforsecurity=`/`copy()`/`pbkdf2_hmac`；hmac 不接受 hash 构造函数或模块对象 |
| `logging` / `statistics` / `textwrap` / `operator` | 子集：logging 的等级常量、`basicConfig`、`getLogger` 与 Logger 方法；statistics 的均值/中位数/方差/标准差/调和与几何均值；textwrap 的 `wrap`/`fill`/`dedent`/`indent`/`shorten`；operator 的算术/比较/逻辑/容器包装与 `itemgetter` | 完整模块 | logging 没有 handler/filter/Formatter、文件输出与 `%` 参数展开；statistics 输入限 `list[float]`（`mode` 为 `list[int]`）；textwrap 没有 `TextWrapper` 类；operator 没有 `attrgetter` |
| `linalg` | `matmul`/`matmul_into`/`matvec`/`axpy`/`scal`/`norm`/`transpose`/`dot`，封装 OpenBLAS，数据按行主序拍平传入 | —（PyAdamas 自有模块） | 需要系统安装 OpenBLAS；维度非法或输入过短抛 `ValueError` |
| `slice` / `vars` / `dir` | `slice()` 只在下标位置（脱糖折成切片语法）；`vars(obj)` 返回字段 dict（value 统一 unknown），**含 setattr 挂的动态属性**（0.326）；`dir()` 列成员名 | 完整语义 | 没有运行期 slice 对象；`vars()` 无参（locals）不支持；`dir(模块)` 不支持 |
| `json` | `dumps(obj, indent=n, sort_keys=True)` / `loads(text, sample)`；默认分隔符 `", "`/`": "`；`loads` 用 sample 的静态类型决定目标结构 | 完整 json | 没有 `separators`/`ensure_ascii`/`default`；`loads` 必须给 sample（`None` 用于解析 null）；只覆盖 int/bool/float/str/None/list/dict/定长 tuple；dict 的 value 类型必须一致（混合 value 推不出静态类型） |
| `csv` | `reader(f, delimiter=",", quotechar='"')` 返回 `list[list[str]]`；`writer(f, delimiter=",", quotechar='"', quoting=0, lineterminator="\r\n")` 带 `writerow`/`writerows`；`QUOTE_*` 常量与 `Error` | 完整 csv | `reader` 只接受 `file` 且 eager 读完，不接受任意可迭代对象；`delimiter`/`quotechar` 按字节且必须单字节；`QUOTE_NONNUMERIC` 等同 `QUOTE_ALL`（字段都是 str）；没有 dialect / DictReader / DictWriter；`csv.Error` 跨模块按 `ValueError` 捕获 |
| `argparse` | `ArgumentParser`（prog/description/epilog/add_help/allow_abbrev/usage/argument_default/parents/exit_on_error）、`add_argument`（store/store_true/store_false/store_const/append/append_const/extend/count/help/version 与 `action=argparse.BooleanOptionalAction` 类对象；nargs None/?/*/+/N；type=int/float/str/bool/自定义函数/Path/`FileType`/可调用实例；choices/default/required/metavar（含匹配 nargs 长度的元组）/dest/help/const）、位置参数、负整数与负浮点参数值、`--long=value`、短选项 bundling、`--` 分隔、唯一前缀缩写（歧义报错保留完整 `--tok=val`）、多选项错误标签 `a/b` 连接、`parse_args`/`parse_known_args`/`parse_intermixed_args`、子命令 `subparsers`（dest/required/aliases/set_defaults 等）、互斥组与参数组、`exit_on_error=False`（参数级错误抛 `ArgumentError`）、`RawTextHelpFormatter` 与 `ArgumentDefaultsHelpFormatter`、`Namespace`（动态属性直读直写/getattr/setattr/hasattr/vars/in/repr）、usage/help 排版、error/exit（退出码 2） | 完整 argparse | `exit(2)` 走 C `exit`（不被 `except SystemExit` 捕获，错误路径用自子进程断言 rc=2）；help 宽度固定 78 且长 usage 折行点与 CPython 3.11 有差异（如 `-n, --num NUM` 调用形、CPython 3.11 为 `-n NUM, --num NUM`）；`type` 转换失败消息类型名用 `value`（函数无 `__name__`）；`type="int"/"float"/"str"/"bool"` 四个内建名字符串因装箱与 `type=int` 同形而按内建转换器接受（其它非可调用字符串/数值抛 `ValueError`）；字符串 `action="BooleanOptionalAction"` 抛 `ValueError`（需传类对象）；位置参数元组 `metavar` 的 `format_help` 输出非崩溃文本（CPython 3.11 自身抛错）；`prefix_chars` 支持自定义前缀（单前缀 bundling/精确多字符选项、双前缀长选项与唯一前缀缩写）、`fromfile_prefix_chars` 支持逐行/递归读文件与 `convert_arg_line_to_args`（读文件失败抛 `ArgumentError`）、`conflict_handler` 支持 `error`/`resolve`（`resolve` 移除旧 action 冲突选项串并在无选项串时摘除 action，非法值构造期 `ValueError`）；自定义 `Action` 子类不作分派（构造期显式 `ValueError`，不静默按 store）；单前缀多字符选项不支持缩写；详见 [dynamic-representation.md](dynamic-representation.md) |
| `configparser` | `ConfigParser`：read/read_string/read_file、sections/options/has_section/has_option、get/getint/getfloat/getboolean（raw/fallback/vars）、items/set/add_section/remove_section/remove_option、defaults/write、optionxform 可覆盖、DEFAULT 节、续行/空行/整行注释、BasicInterpolation %(key)s（%% 转义/10 层深度/before_set 校验）；11 个异常类消息逐字对齐 | 完整 configparser | 构造只区分 interpolation=None 与默认；fallback=None 与省略不可分；set 只收 str；SectionProxy 下标/read_dict/自定义 Interpolation/allow_no_values/inline_comment_prefixes 不做；错误对象属性不做 |
| `gzip` / `zlib` | gzip：compress（字节级同 CPython，mtime=0 默认）/decompress（多 member/零填充/FEXTRA/FNAME/FCOMMENT/FHCRC/CRC/ISIZE 校验）/open/GzipFile（rb/wb/rt/wt、read/readline/readlines/迭代/write/close/tell/上下文管理）；zlib：compress/decompress/crc32/adler32/error；系统 zlib 原生（cimport + C 胶水） | 完整 gzip/zlib | GzipFile 整读整写（非流式）；追加/创建模式与 fileobj 不做；zlib wbits 固定 15、无 compressobj；print(bytes) 直出内容（对拍用 hexlify）；详见 docs/stdlib-batch1.md |
| `math.fsum` | `list[float]` 的 Shewchuk 精确求和；`list[int]` 在 build 阶段报错 | CPython 接受任意数值可迭代 | 只收 `list[float]`；结果是正确舍入 |
| `re` | `compile`/`search`/`match`/`fullmatch`/`findall`/`sub`/`split`/`escape`，Pattern/Match 方法，`I`/`M`/`S` 标志；回溯 VM | 完整 re | v2 支持反向引用、四向断言、原子组、占有量词、内联标志；`findall` 只有一个捕获组时返回组内容（多个时返回整段匹配），`split` 按序插入捕获组；仍不支持条件组与 Unicode 属性类；字符串按字节匹配；`Match.groups()` 返回 `list[str]`（CPython 是 tuple） |
| `bytes` | 字面量 / 索引 / 切片 / `+` / `in` / 比较 / `decode` / `encode`；相邻字面量可隐式拼接；`for c in b"..."` 产出 int，`list`/`tuple`/`sum`/`min`/`max`/`any`/`all`/`sorted`/`enumerate` 也接受 bytes；printf 风格 `%`（`d/i/u/x/X/o/f/F/e/E/g/G/s/r/c`、`%%`、标志/宽度/精度）；方法 `upper`/`lower`/`strip`/`lstrip`/`rstrip`/`replace`/`find`/`rfind`/`count`/`index`/`split`/`startswith`/`endswith`/`join`，其中 `count`/`index` 支持 `start`/`end` 区间语义；`bytes(n<0)` 抛 `ValueError` | 完整 bytes | `%` 不支持 `#` 前缀、映射 key 和把 list 当多参数元组；与 `str` 不能混拼；`bytes` 标注与跨模块签名现在保留类型；`bytearray`/`memoryview` 尚无独立对象模型；`decode`/`encode` 支持 `utf-8`/`ascii`/`latin-1`（含常见别名）与 `strict`/`replace`/`ignore`，实参按源码顺序求值一次，未支持编码抛 `LookupError`、`errors` 未知名惰性到出错才抛 `LookupError`；其它编码（如 utf-16）和错误 handler（如 xmlcharrefreplace）未实现，`bytes` 构造暂不接受 `set`/生成器 |
| 方法调用 | 走 vtable，代价固定 | 走 `__dict__` / 描述符 | 没有去虚化，也不做内联 |
| 内存回收 | 引用计数 + 分代收集（minor trial-deletion / major 标记-清扫） | 分代 GC | 环和 unknown 泄漏由 GC 延迟回收；major 扫描全局根、异常、临时栈、帧中的已知堆槽和保守根、寄存器及挂起的虚拟线程；有 `__del__`（0.539 起：RC 归零时调用；GC 环回收不调用、重入时跳过；**0.951 起 `__del__` 里抛异常 = 立刻 abort**，而 CPython 是打一行 `Exception ignored` 后继续 —— 见 language.md「`__del__`（0.539）」一节）；支持基础 weakref，不支持手动释放 |
| 闭包捕获 | cell 按引用捕获；嵌套函数直接自引用用当前闭包 | cell 按引用捕获，晚绑定 | 父作用域之后重绑函数自己的名字时，PyAdamas 仍指向原闭包；相互递归闭包的环由 GC 回收 |
| `lambda` | 脱糖成插在语句前的合成嵌套 `def` | 每次求值新建函数对象 | 调用/捕获语义一致；条件/循环里的 lambda 只创建一次，对象身份与创建时机略有差异 |
| `nonlocal` | 必须显式声明；赋值解析到最近外层函数 | 同 Python | 没有 `nonlocal` 时赋值就是本地变量 |
| 字典 / 集合 | 开放寻址表，保留插入顺序；key 按静态类型哈希/判等；`dict[object]`/`set[object]` 的动态键支持 `None`/`bool`/`int`/`float`/`str` 并按 Python 等值/哈希合并（0.953.0 起 `None` 独立，`False`/`0`、`True`/`1` 共享键） | dict/set，任意 hashable | 空字典的 unknown key 按机器字比较；非动态键槽仍没有逐值通用类型标签，不能混用任意 key |
| `d[k]` 缺失 | panic `KeyError: key not found` | 抛 `KeyError(key)` | 运行时错误消息不带 key 内容 |
| `d == e` / `s == t` | 逐元素比较（dict 与顺序无关，同构嵌套容器逐层比） | 深比较 | 元素类型不同（异构容器）时退回指针比较 |
| `print(d)` / `print(s)` | 打印内容（`{'a': 1}` / `{1, 2}`） | 打印内容 | 元素类型未知（异构容器）时仍输出 `<dict object>` / `<set object>` 占位 |
| dict/set 方法 | `get`/`keys`/`values`/`items`/`update`/`add` 和删除类方法 `pop`/`remove`/`discard`/`clear`/`popitem` 可用 | 完整方法 | `keys()` 等返回 list 而不是视图；删除用墓碑 + 插入顺序双向链表，摊还 O(1)；`popitem` 固定 LIFO，`set.pop` 固定取最后插入项 |
| `d.get(k)` 缺失 | 返回 `None`；动态值及 `int`、`bool`、`float` 字典的查询可区分缺失与零值 | 返回 `None` | `int \| None` 已用 `pa_dyn_none()` 单例盒区分 `None` 与 `0`（compiler-issues #20）；`Optional[bool]`/`Optional[float]` 仍用 `False`/`0.0` 作空值，见[动态表示](dynamic-representation.md) |
| `None` 与 `0` | 动态 `object`/`unknown` 域已区分（0.953.0）：`None` 是进程唯一不可变 `JSONNULL` 单例盒，`True`/`False` 是唯一不可变 `JSONBOOL` 单例盒，整数含 `0`/`1` 保持裸机器字；静态 `int \| None` 自 compiler-issues #20 起也用同一 `pa_dyn_none()` 单例盒（正常构建；`--mode=canonical` 保留 R89 旧形状） | 完全不同 | 历史「无标签同机器字」根因已在动态域关闭；`Optional[bool]`/`Optional[float]` 的哨兵边界、容器 8 字节槽与 16 字节 `PaDynamic`/跨模块 ABI 迁移仍在，详见 [dynamic-representation.md](dynamic-representation.md)；R144 历史矩阵见 [archive/dynamic-values-r144.md](archive/dynamic-values-r144.md) |
| 切片 | str 按码点、bytes 按字节；list/tuple 返回新容器，语义同 CPython | 同 Python | `step == 0` panic；未知元素类型只做保守 GC |
| 切片赋值 | 仅 list；step 1 可改变长度，扩展切片长度必须一致；右侧可为 str | 任意可变序列，任意可迭代右值 | 没有通用迭代协议；tuple 不可变，拒绝赋值 |
| `range` | 惰性对象（`range[int]`），只存边界；不可变，赋值在编译期就报错 | 惰性对象，不可变，赋值是运行期 TypeError | 静态类型知道 range 不可变，直接拦在类型检查（消息与 CPython 一致） |

字符串已是 **UTF-8 存储 + 码点语义**：`len` / 索引 / 切片 / 迭代 / 方法 / 格式化
宽度全部按码点，`len` 仍是 O(1)（码点数缓存在对象头里，字面量在编译期算好），
`bytes` 全部按字节。字节长度出口是内置函数 **`len_bytes(s)`**（O(1)）。

仍存在的差异（都只影响非 ASCII）：

- 非 ASCII 的大小写映射与 Unicode 字符类别未实现（`"中".isalpha()` 仍 `False`，
  `"中a文".title()` 的词边界按「非字母」处理）；
- `str.strip()` 的默认空白仍只认 ASCII 六种，不认 Unicode 空白；
- `re` 的 `\w` / 字符类 / 大小写折叠继续只认 ASCII；
- `chr()` 拒绝代理码点（0xD800–0xDFFF，无法编成 UTF-8），CPython 允许；
- `open(..., 'rb').read()` 仍按 `str` 返回原始字节（内容可能不是合法 UTF-8），
  这类对象按「字节直通串」构造（`len` 等于字节数）；
- `bytes` 与 `str` 比较是按字节比较（CPython 是 `False`），因为两者共用同一套
  运行时表示、不带类型标签。

设计见 [str-codepoints.md](archive/str-codepoints.md)。

### `T | None` 的窄化与「可能为 None」诊断（0.498）

- `T | None`（含 `typing.Optional[T]`）在判空之后会**窄化**：`if x is not None:`、
  `if x is None: ... else:`、`if x is None: return`（提前返回）、`if xs:`、`assert x is not None`、
  `a and b` 的短路、`while x is not None:` 循环体、`if self.x is not None:` 之后的属性访问。
  设计细节与实现要点见 [type-narrowing.md](type-narrowing.md)。
- 没判空就**使用**（算术/排序比较/属性/下标）会报编译期错误：
  `error: 'x' may be None here; check it first (if x is not None:) or use assert`。
  函数实参不在此列（`assignable` 对 `Optional[T]` 仍反向放宽）。
- 窄化只改静态类型，运行期表示不变（仍是 8 字节字）。跨模块的联合/Optional 退化成 unknown
  （接口不序列化成员表），是已知边界。

### 联合类型与 unknown 域（0.489 定口径）

`A | B` 标注：数值塔内部（`int | float`、`int | big`）仍按 `join` 提升（前者 float、后者 big）；
成员互不可赋值的组合（`int | str`、`Fraction | int`）保留成**联合类型**，赋值/传参按成员
逐个判 —— **隐式转换只有 int→float、int/big→big 两条，float 永远进不了 int/big 成员**。

限制（与 0.487 判负的 Fraction 混合运算同源）：**联合在运行期没有标签**。
`isinstance(x, int)` 对 unknown/联合里的整数返回 **False**（装箱的 float 反而能被
`isinstance(x, float)` 认出）。因此「在 stdlib 里用 isinstance 把 int/big/float 分开」
这条路走不通：未装箱的 double 与 int 都是裸字，误判会把 double 位模式当 BigInt 指针读
（0.487 的 `Fraction + 0.5` 就是这样每次输出不同的数）。要支持 `Fraction + int` 这类混合，
必须做类型检查层的数值提升或给联合加运行期标签，不能在库代码里用 isinstance 兜。

**跨模块**：函数签名里的联合**不跨模块序列化**（`enc_type` 对带成员表的 Unknown 仍走 unknown 码），
所以 `from lib import take; take(1.5)` 目前仍会放行。方向是「check 比 build 宽」，
符合「宁可漏报不可误杀」，但要知道这条边界：跨模块校验收紧要等接口序列化带上成员表。

### `re` 的锚点与 `pos`/`endpos`（0.493 定口径）

- `Pattern.match(s)` / `re.match(pat, s)` 从 **offset 0** 起匹配（等价隐式 `\A`），`search` 才扫描；
  `fullmatch` 另要求消费到串尾。`\A` / `\Z` / `\z` 是锚点（0.493 复核，与 CPython 3.14 一致），
  `^` / `$` 仍是行首/行尾。
- **不支持** `Pattern.match(s, pos)` / `search(s, pos, endpos)` 这类带位置参数的写法：`Pattern.*`
  与模块级 `re.*` 都只收 1 个文本参数，多传是编译期错误（不是运行期 TypeError）。要偏移请先切片。
- `Match` 对象的 `str()`/`repr()` 还没有 CPython 的 `<re.Match object; span=(0, 3), match='abc'>`
  形式（打印出来是对象地址）；`group`/`groups`/`span`/`start`/`end` 这些取数接口是好的。

### 二进制模式 file 的 read/write 语义（0.484 定口径，pya-lsp 缺口 1）

`open(path, "rb")` 返回的 file 在**运行期按字节读写**，但值类型是 **str**：

- `f.read(n)` / `f.readline(size)` 返回「按字节计数的 str」（byte-transparent）：长度是
  字节数，内容是原始字节，不做换行翻译；`f.readlines()` 同理返回 `list[str]`。
- `f.write(s)` 只接受 str，写入的是它的原始字节；**`f.write(b"...")` 编译期报
  `write() expects a string argument`**。
- 因此 `f = open(p, "rb"); x: bytes = f.read(5)` 会报 `annotated as 'bytes' but assigned 'str'`。

**为什么还不改成 bytes**（0.484 的判负结论）：CPython 的 `open(..., "rb").read()` 返回
`bytes`，改成 bytes 是正确方向，但需要三件事同时做，任何一件单独做都是不安全的半成品：

1. **运行时**：`pa_file_read/readline/readlines` 在 `f->binary` 分支返回 `PyAdamasBytes*`
   （现在是 `str_new_bytes`）；`pa_file_write` 接受 bytes；`rt_file.c` 的这四条路径全族一致；
2. **类型与降级**：`Type` 上给 File 加 `binary` 标记（`open(..., "rb")` 的字面量模式推出），
   read/readline/readlines 返回 bytes、write 收 bytes —— 否则「类型 bytes、值是 str」
   会让 str 操作把 bytes 对象当字符串读（内存破坏级错误）；
3. **消费方**：`pya-lsp` 的 `lsp_protocol.py` 现在写的是 `body: str = inp.read(length)`，
   改 bytes 后那行必须先改成 `bytes` + `.decode()`，否则 LSP 自己编不过。

在 3 做完之前，PyAdamas 保持「二进制模式 = 按字节计数的 str」并在本页写明；
最小复现：`f = open(0, "rb", 0); chunk2: bytes = f.read(5)`（check/build 都报类型错，
运行期拿到的是 str）。改口径时本页要一起改。

### 待定：float 除零不抛异常（0.414 发现，0.723 复测仍在）

| 写法 | PyAdamas | CPython |
|---|---|---|
| `1.0 / 0.0` | `inf` | `ZeroDivisionError` |
| `-1.0 / 0.0` | `-inf` | `ZeroDivisionError` |
| `0.0 / 0.0` | `nan` | `ZeroDivisionError` |
| `1 / 0`（int，`/` 的结果类型是 float） | `inf` | `ZeroDivisionError` |
| `1.0 // 0.0` / `1.0 % 0.0` | `inf` / `nan` | `ZeroDivisionError` |
| `1 // 0` / `1 % 0`（整型路径） | `ZeroDivisionError` | `ZeroDivisionError` |

float 除法直接发 `divsd`，没有除零检查，于是按 IEEE 754 得到 `inf` / `nan`；
整型 `//`、`%` 仍抛 `ZeroDivisionError`（见上表「运行时错误」一行）。
**2026-11-27 在 HEAD 8099cc5（0.723）复测**：`1.0 / 0.0` 打印 `inf`，放进
`try: ... except ZeroDivisionError` 捕获不到。

**影响面**：

1. 依赖「除零抛异常」做输入校验/防御的数值代码会**静默**得到 `inf` / `nan` 并向下
   传播；打印出来是 `inf` / `nan`（与 CPython 输出不同）。
2. 与 CPython 对拍时测试数据必须避开除零（0.414 写向量化用例时就踩到：CPython 在
   `0/0` 处先抛 `ZeroDivisionError`，PyAdamas 继续算到越界）。
3. `nbody` / `spectral_norm` 等基准的除数恒为正，未受影响。

**是否已知/有意**：不是刻意行为——上表「运行时错误」只承诺 `ZeroDivisionError`
可捕获，并没有说 float 除法不抛。要消除差异有两条路：每次 float 除法加一条
`comisd` + 分支（热路径有代价），或只对「除数是字面量 0 / 静态可证为 0」在编译期
报错（覆盖常见笔误）。当前**未修**，待定（下一轮是否立项待复核）。


### int64 溢出、越界转换与越界算术的具体表现（0.426/0.427 补记）

「int 是 64 位、溢出回绕」这条之前只写了原则，下面把**具体后果**列全，避免下次又被当 bug 查一遍。

| 写法 | PyAdamas | CPython | 备注 |
|---|---|---|---|
| `MAX + 1`（`MAX = 9223372036854775807`） | `-9223372036854775808`（MIN） | `9223372036854775808` | 回绕 |
| `MIN - 1` | `9223372036854775807`（MAX） | `-9223372036854775809` | 回绕 |
| `MAX * 2` | `-2` | `18446744073709551614` | 回绕（模 2^64） |
| 溢出后再比较：`(MAX + 1) > MAX` | `False` | `True` | **静默错值**：溢出会污染后续比较/索引 |
| `MIN // -1` | 抛 `OverflowError` | `9223372036854775808` | int64 域内保守选择（回绕更糟） |
| `int(float(2**63))` / `int(1e300)` | 抛 `OverflowError` | 任意精度整数 | int64 设计的必然结果 |
| `int(float("inf"))` / `int(float("nan"))` | `OverflowError` / `ValueError` | 同（0.427 起对齐，文案一致） | 0.427 修复前静默得到 MIN |
| `math.floor/ceil/trunc(inf)` / `(nan)` | `OverflowError` / `ValueError` | 同 | 0.427 起对齐 |

**边界说明**：

- 合法下界不能误伤：`int(float(MIN))`（double 恰好是 -2^63）必须返回 MIN，0.427 的慢路径用
  `ucomisd` 区分「真等于 -2^63」与「`cvttsd2siq` 哨兵」；
- `-9223372036854775808` 这个字面量在 **`int` 上下文**里被拒绝（`integer literal too large for int64`），
  要写 `-9223372036854775807 - 1`；写 `x: big = -9223372036854775808` 则可用（见 big-landing.md）；
- 溢出回绕是**性能来源**（不做每次算术的溢出检查），不是待修 bug；需要大整数的场景用显式 `big`
  标注（`cast_big`/big 字面量，见 [big-landing.md](archive/big-landing.md)），不要依赖 int 自动升格。

### 其它已确认但未修的小差异（文案级，0.428 记录）

| 写法 | PyAdamas | CPython | 说明 |
|---|---|---|---|
| `d["missing"]` 的 `KeyError` 文案 | `key not found` | `'missing'`（key 的 repr） | 类型正确，仅 `str(e)` 不同；对齐需要 key 的 repr 分派，收益低 |
| float / str 下标（`a[1.5]`、`a["x"]`） | **编译期**拒绝 | 运行期 `TypeError` | 静态类型设计的直接结果，不是 bug |
| str 切片赋值 / tuple 元素赋值 | **编译期**拒绝 | 运行期 `TypeError` | 同上 |

### `del obj.attr` 与类实例排序（0.432 记录）

- **`del obj.attr` 是「重置为默认值」，不是移除属性**：删掉字段后对象布局不变，字段被写回
  None/0；之后 `p.x` 读得到 `0`/`None`，而不是 CPython 的 `AttributeError`。这是字段布局
  编译期定死的直接结果（`src/lower/bindings.py` 的属性删除分支：普通字段用 `store_field(..., const_none())` 写回），
  tests/run/41_decorators.py 的 expect 已按 `0` 钉住；语义是设计取舍，不改。
- **类实例列表的 `sorted()` / `list.sort()`**：0.432 起不再静默按机器字（堆指针）排；
  0.434 起 dunder 槽表打通后，**有 `__lt__` 槽的类实例按 `__lt__` 稳定排序**（CPython 口径，
  typed 与 unknown 域一致），**没有 `__lt__` 的类仍抛**
  `TypeError: '<' not supported between instances of 'object' and 'object'`
  （文案用 `object` 而非具体类名：运行时拿不到「实例 → 类名」映射，只按槽分派）。
  同类分派也覆盖 `==`/`!=`/`<`（unknown 域）与 typed `list[P]` 的 `in`/`index`/`remove`。
  0.435 起 **`__hash__` 在 unknown 域也按槽表分派**：无类型 dict/set 的实例键用 `__hash__`
  哈希、`__eq__` 比较（等值不同对象命中同一个键）；**只有 `__eq__` 没有 `__hash__` 的类在
  unknown 域抛 `TypeError: unhashable type`（CPython 口径）；typed 域保持既有文档化口径
  （只定义 `__eq__` 的类作 typed dict 键仍按身份处理，`hash()` 编译期报错）。
- **`sorted(xs, key=f)` 的键比较（0.463）**：`f` 的返回类型推不出来时按运行期键族
  比较，与 `list.sort()` 的 kind-3 同口径——全数值按数值、全 str 按字节、类实例键按
  `__lt__` 逐对分派；没有 `__lt__` 的实例仍是上面的 `object`/`object` TypeError。
  unknown 的**元组/列表键**明确报错（不静默按堆地址）；给 `f` 标注返回类型可走
  字典序描述符路径。

### 只定义 `__eq__` 的类作 dict 键：typed 域 vs unknown 域（0.435 记录）

同一个类在两条路径上的行为**有意不同**：

| 路径 | 判定方式 | 只定义 `__eq__`、没定义 `__hash__` 的类 |
|---|---|---|
| typed（`dict[K, int]` 等编译器能确定 key 类型） | 编译器在 dict 创建点传入 `hash_slot`/`eq_slot`（`pa_dict_new` 的后两个参数），运行时只按槽号分派 | **按身份（指针）哈希/比较**——编译期没有「不可哈希」概念，`hash()` 在编译期报错；0.425 起这是文档化口径 |
| unknown（`{}` + 裸 `dict` 注解 / `dict(bare_list)` → `key_kind=3`） | 运行时按「实例 → vtable → dunder 槽表」探测：有 `__hash__` 槽就用它，有 `__eq__` 槽就调它 | **抛 `TypeError: unhashable type`**（CPython 口径）；文案用 `object` 而不是具体类名（运行时只有 vtable 指针，没有「实例 → 类名」映射） |

为什么不做统一：typed 域的 `key_kind` 是编译期常量，一次分派不带运行期探测（热路径零额外开销），
而「不可哈希」在 typed 域会让所有只定义 `__eq__` 的类作键的既有程序编译失败或运行期报错——与 0.425 起
的文档化口径冲突；unknown 域本来就要运行期按种类分派（0.422/0.424/0.435 的 str/big/实例分支），
跟随 CPython 的 unhashable 判定不会引入新的性能代价。两条路径都不静默错值，差异只体现在「何时/是否报错」。


### `list[unknown]` / `dict[str, unknown]` 元素里的 float（0.450 记录，待做系统性修复）

**现象（静默错值）**：

```python
def f(xs: list[unknown]) -> unknown:
    return xs[0]

print(f([2.5]))   # 期望 2.5，实际打印 4612811918334230528（2.5 的 double 位模式）
```

**根因**：unknown 域里 float 的唯一正确表示是 `CPYFLOAT` 盒（8 字节 payload 存
double 位模式，靠堆探针/RC kind 识别）；而 `list[float]` 的元素是**裸 double 位模式**。
含 float 的静态容器被交给 `list[unknown]` / `dict[str, unknown]` 参数、unknown 容器变量、
或容器 → `unknown` 时，容器边界只做机器字直通，没有把裸 double 重建成 CPYFLOAT 盒；
之后按 unknown 读元素就把它当 int 解释。

**影响面**：只在「含 float 的容器被交给 unknown 容器 / unknown 参数」时触发（传参、赋值、
嵌套 `list[list[float]]`、`dict[str, float]` → `dict[str, unknown]`、容器进 `unknown` 变量）。
以下都正常：`list[float]`（静态元素）、裸 `list` 形参（元素类型按调用点回填）、`json.parse`
返回的 `dict[str, unknown]` / `list[unknown]`（运行时构造时已装箱）、`xs.append(2.5)` 到
`list[unknown]`（写入点逐元素装箱）。

**规避**：

- 需要 float 元素时用 `list[float]`（必要时显式标注），不要落到 `list[unknown]`；
- 形参写裸 `list` / `list[float]`（元素类型由调用点回填），实测正确；
- 走 json 动态路径（`json.parse` 返回值）或先装箱再放进 unknown 容器；
- 不要在 `list[unknown]` 里混放 int/float 后再依赖打印：`float` 在 unknown 域必须装箱为 `CPYFLOAT`（本条的根因）；`bool`/`None` 已由 0.953.0 规范单例盒解决（动态域打印为 `True`/`False`/`None`，不再裸成 `1`/`0`）。

**状态：待做系统性修复**。需要先定义「含 float 的静态容器进入 unknown 容器/参数时的统一编码契约」
（哪些容器元素必须装箱、边界由谁负责重建）；两次局部尝试（通用路径 / 窄入口）都因为改到 tag
传播的既有语义而无法在单个窗口内收敛，详见 docs/semantics-audit-playbook.md §14。0.953.0 的规范
单例盒已解决同节 `bool`/`None` 的展示与身份问题，但不改变 float 容器元素装箱这条边界。

## 二、尚未实现的构造

这些在 CPython 里合法，在 PyAdamas 里分两种情况：

**语法层就拒**（`check` 报错）：`int` 上下文里超出 int64 的字面量（报 `integer literal too large for int64`；写 `u64` 或 `big` 标注可保留全值）、Python 2 遗留写法、方法缺 `self`、字段赋值类型不符。

**能解析、能过类型检查，但 `build` 报错**：通过 unknown 函数值的 `*` / `**` 展开、`*` 位于固定形参之前且不是定长 tuple、非异常类名当异常用、导入基类/导入函数的非字面量默认值（0.727 起明确拒绝）、unknown 值上的数值/list/dict/tuple/set 内置类型模式、类体字段默认值里的 lambda，以及嵌在其它表达式里的异步推导式。跨模块继承（0.139/0.140）、函数内定义类与类体 lambda（0.135）、导入类字段子模式（0.135）、异步生成器表达式（0.135）都已支持，不再属于这一层。

清楚这个分层很重要：`pyadamas check` 尽量当通用 Python 语法/类型检查器用，检查器放宽的边界都记在 [CHANGELOG 0.6.1](archive/changelog-0.40.md)；`pyadamas build` 才是「能不能编译」的判据。

**0.490 取证：三项已知语义缺口的当前口径**（都在这一层：能过 check，`build` 或运行期行为不符 CPython）。

**① `for` + `__iter__` 是对的；缺的是内置构造函数。** `for x in obj` 对**装饰与未装饰**的
`__iter__` 都能跑（`src/lower/for_cls.py` 走 `__iter__` 动态分派，装饰器只影响方法表里的
签名记录，不影响这条路径）：

```python
class Box:
    def __iter__(self):
        yield 1
for v in Box(): print(v)    # ok（装饰后也一样）
```

**已关闭（0.952）**：`list(obj)` / `tuple(obj)` / `set(obj)` / `sorted(obj)` / `sum(obj)` /
`min(obj)` / `max(obj)` / 推导式 `[x for x in obj]` **全部支持**用户类可迭代对象（`__iter__`
返回生成器）。实现：`src/lower/for_cls.py` 的 `user_iter_to_list` / `user_iter_to_list_v`
复用 `for` 的迭代器构造，把任意迭代器物化成 list，再接到各入口（类型白名单检查之前）。
回归用例：`tests/run/user_iterable_builtins.py`、`tests/run/comprehension_user_iterable.py`、
`tests/run/list_user_iterable.py`。

**后续扩展（经典 `__iter__`/`__next__` 迭代器）**：`__iter__` 返回非生成器类实例且该类有 `__next__` 时，
`list()`/`tuple()` 及 `set`/`frozenset`/`sorted`/`sum`/`any`/`all`/`min`/`max`/`zip`/`enumerate`/`dict`/`dict.fromkeys`/
`functools.reduce`/立即求值 `map`/`filter`/list/set/dict 推导式均已支持（回归
`tests/run/self_iterator_list_tuple.py`、`tests/run/self_iterator_consumers.py`、
`tests/run/self_iterator_comprehensions.py`）；与 CPython 惰性迭代器在时序、`next()`、解包、`reversed()`
上的剩余差异见 §一「经典 `__iter__`/`__next__` 迭代器物化消费」行。

原记录（保留以便追溯）：
真正的缺口是 `list(obj)` / `tuple(obj)` / `set(obj)` / `sorted(obj)` / `sum(obj)`：

```python
print(list(Box()))          # error: list() cannot iterate over 'Box'（未装饰也一样）
print(sorted(Box()))        # error: sorted() cannot iterate over 'Box'
```

根因：`cpp-final:src/lower/builtin/builtin_container.cpp` 的迭代分支只认内建容器种类（list/tuple/str/bytes/dict/set/
file/range/generator），用户类不在其中。实测 `RtFn::AnyIterList`（动态物化入口）**只能吃内建容器**，
喂 `__iter__` 返回的生成器会 `TypeError: object is not iterable`，所以不能简单改成
「调 `__iter__` + AnyIterList」。正确修法：复用 `stmt_for` 的迭代器构造（`dunder_call` + 生成器循环），
把「任意迭代器物化成列表」做成一个新的降级形状，再接到这五个构造函数入口。工程量 = 一个新降级
形状 + 五处入口 + 回归，**判负（本轮不做）**。

**② 未初始化变量读成 0**（CPython 是 `UnboundLocalError`）：

```python
def f(c: bool) -> int:
    if c:
        x: int = 1
    return x
print(f(False))            # 打印 0；CPython: UnboundLocalError
```

根因：局部变量就是栈帧槽位，一律零初始化，没有「是否已赋值」位。两条路：① 每槽加 init 位 →
每次 load 都要判（热路径每读多一条 test/branch）；② 降级期做确定性赋值分析（CFG 已有，但要
保守处理 try/except、循环提前 return，且 unknown/容器元素的「已赋值」没有静态定义）。
**判负**：收益只是一条错误信息，代价是热路径或一遍数据流。（0.719–0.722 又试过「定值分析」路线，三版全部回退；旧 `unknown-convergence.md` 已随 C++ 文档移除。）

**③ 异常对象 traceback / 列号**：

```python
try:
    boom()
except ValueError as e:
    print(e.__traceback__)  # error: exception attribute '__traceback__' is not implemented yet
```

未捕获异常的回溯（`def inner(): raise ValueError("boom")` ← `def outer(): inner()` ← `outer()`）：

```text
Traceback (most recent call last):
  File "x.py", line 0, in inner      <- 只有一帧、行号是 0
pyadamas: uncaught ValueError: boom
```

- **行号已修（0.494）**：未捕获回溯现在给出**抛出点的真实行号**（以前一律 `line 0`）。根因不是
  合成指令没行号，而是**返回地址归因**：`.LdbgEnd` 哨兵紧跟 `raise` 的调用指令，回溯用 `ip` 查表
  时正好落在哨兵上（`func == NULL` → 查不到），只能回落到函数起点项（行 0）。改成先试 `ip`
  （内联点的 `.Ldbg`，函数名与行号都准）、再退回 `ip-1`。回归：`tests/traceback_lines.sh`
  （ctest `pyadamas_traceback_lines`，断言 `line 8` 且**不**出现 `line 0`）。
- **帧数仍受限（不修的边界）**：回溯的帧数等于**物理**调用栈。`-O2` 会把小函数内联（实测连带循环的
  `inner`/`outer` 都被内联），物理栈只剩一帧，所以默认只显示一帧；`-O0` 下能显示完整链（实测 3 帧）。
  要 CPython 那样的逻辑帧，得「不内联会抛的函数」或「抛点记录 IR 层调用链」，都是独立决策，本轮不做。
- **本轮不修**：列号（`.loc` 只写行号，要扩成 `.loc file line column` 并给出 DWARF 语句程序）；
  `__traceback__`（要把 `PyAdamasTraceFrame` 链暴露成 Python 对象；维持显式「未实现」错误，
  比静默返回 None 好）。

## 三、验证手段

当前验收以原生闸门 `bash tools/checkall.sh`（实现是 `bootstrap/gate.py`）为准；档位、组合规则与报告语义见 [testing.md](testing.md)。gate 的 `O0`/`O2` 双档行为语料主集来自 `tests/run/*.py`（当前 926 个，含历史编号与不编号用例）加 10 个固定命名专项（`bench/compare/nqueens.py` 与 `tests/compiler/standalone_cases/` 中 9 个），即 `select_cases(full=True)` 共 **936** 例，按各文件 `# --- expect ---` 比较；`tests/compiler/` 下的 `asm_cases`/`e2e_cases`/`io_cases` 等由 `bootstrap/check_cases.py`（`oracle` lane）与 CTest 按汇编/行为契约验收。旧套件 `tests/fail`、`tests/strict`、`tests/modules`、`tests/unsupported` 与 `tests/run_tests.sh`、`tools/difftest.sh` 不在当前 gate/CI 调用链（`tests/run_tests.sh` 手动运行时虽也会跑 `tests/run`，但命令与单跑口径与 gate 不同）。

| 层 | 入口 | 规模 / 口径 | 防的是什么 |
|---|---|---|---|
| 双档语料（gate） | `bash tools/checkall.sh`（默认 smoke）/ `--light`（全量双档）/ `--merge`（合并前冷编 + `REQUIRED+EXTRA` 核心 216 例）/ `--win64`（Win64 双档全集） | `tests/run/*.py` 926 个 + 10 个固定命名专项 = `select_cases(full=True)` **936** 例（2026-12-26 实测）；`--light`/`--merge`/`--full` 另有 `oracle` lane（`bootstrap/check_cases.py` 跑 `tests/compiler/` 的 asm/e2e/io 等对照组） | O0 与 O2 行为对照：静默错值、优化遍回归、与 `# --- expect ---` 的一致性 |
| 正例 / 反例 / 严格 / 未建模 / 模块（旧套件） | `bash tests/run_tests.sh <build-dir> <pyadamas>`（不在 gate） | 目录：`tests/*.py`、`tests/fail`、`tests/run`、`tests/strict`、`tests/modules`、`tests/unsupported`（其中 `tests/run` 同时是 gate 双档语料主集，经 `select_cases` 入列） | 旧负例类型检查口径（`fail` 当前大量依赖未接入主管线的 `Checker`）、严格模块口径、分模块编译/缓存 |
| 展开 / CFI | `tests/eh`、`tests/cfi/`、`tools/lsda_ref/` | 见目录内脚本 | LSDA 字节布局、personality 判据、生成代码的栈展开 |
| 内存 | `--asan` 生成程序 + 受限地址空间压力程序；分配器调试开关见 [memory-debug.md](memory-debug.md) | 见下文「内存验收」 | 引用计数/GC 漏插桩、重复释放、越界 |
| O0/O2 自差分（旧工具） | `bash tools/difftest.sh`（不在 gate） | 见 [tools/README.md](../tools/README.md) | 优化遍静默算错（gate 的双档语料已覆盖同类风险） |
| 随机程序差分 | `python3 tests/diff/run_diff.py`（或自举运行） | 7 个生成器，`--seeds N` 控制规模 | 语义漂移、边界错误 |
| 前端鲁棒性基线 | `bash tools/frontend_baseline.sh` | 本机 CPython 标准库 | 别把真实代码判错 |

> 历史快照（2026-11-27，HEAD 8099cc5，旧套件口径，仅供追溯）：`tests/run_tests.sh` 全量 603 ran ok / 0 失败（run 547 + modules 51 + cdecl/cfi/module-map 等）；`ls` 口径正例 13 / 反例 103 / 运行 547 / 严格 20 / 未建模 1 / 模块 51 目录；ASan 全量 602 ran ok；`difftest.sh` 546 用例 / 0 不一致。这些数字与当前 gate 不是同一口径，不要混用。

### 四类测试的写法

- `tests/*.py`：必须通过 `check`。文件里写清这段覆盖什么。
- `tests/fail/*.py`：首行 `# expect: <错误片段>`，`check` 必须报出包含该片段的错。
- `tests/run/*.py`：必须编译成可执行文件并运行，末尾 `# --- expect ---` 之后的注释行是期望输出，逐行比对。
- `tests/unsupported/*.py`：首行 `# unsupported: <标记>`，`check -v` 必须打出该标记，且 `build` 必须失败。

反例和运行用例是重点：只测「能通过」会让检查器越来越松，只测前端会让后端烂掉。

### 差分测试

`tests/diff/` 下七个生成器，覆盖不同侧面：

| 生成器 | 内容 | 每个种子用例数 |
|---|---|---|
| `expr` | 纯表达式：整数/浮点四则、位运算、整除取模 | 60 |
| `struct` | 函数、循环、分支、变量复用 | 40 |
| `float` | 浮点 `//` `%` 的符号修正、`print` 的 `sep`/`end` | 60 |
| `repr` | 浮点转字符串：固定边角值（0/-0、次正规、最大正规值）+ 十进制定标随机值 | 40 |
| `gen` | 生成器迭代、`next`/`StopIteration`、`close` 清理 | 40 |
| `async` | `asyncio.run`/`sleep(0)`/`gather`/`create_task`、异常跨 await、取消级联、Future、fd poll、异步生成器 + `async for`/`async with` | 30 |
| `range` | `range` 惰性对象：边界、负步长、下标、`in`、`min`/`max`/`sum`、物化与推导式 | 10 |

```bash
# 自举：runner 自己用 PyAdamas 编译执行（-- 之后是程序参数）
./build/native/pyadamas build -o /tmp/run_diff.prog tests/diff/run_diff.py
/tmp/run_diff.prog --pyadamas build/native/pyadamas --cpython python3 --seeds 3

# 同一份脚本也能用 CPython 执行（随机引擎逐位一致，生成的用例相同）
python3 tests/diff/run_diff.py --seeds 3
python3 tests/diff/run_diff.py --seeds 10      # 2800 个程序，建议每次改后端都跑
python3 tests/diff/run_diff.py --only repr     # 只跑浮点格式化
```

PyAdamas runner 串行执行（PyAdamas 没有线程/进程池），840 个程序约几分钟；CPython runner 也串行，行为与判定标准完全相同。

判定标准：PyAdamas 退出码必须为 0（编译期错误算失败），stdout 与 CPython **逐字节相同**，stderr 不比（panic 消息是我们自己的）。

### 内存验收

引用计数没有单测框架能直接断言的地方，用受限地址空间跑压力程序：

```bash
./build/native/pyadamas build stress.py -o stress
python3 - <<'PY'
import resource, subprocess
def lim():
    resource.setrlimit(resource.RLIMIT_AS, (16 << 20, 16 << 20))
p = subprocess.run(["./stress"], preexec_fn=lim)
print(p.returncode)
PY
```

`tests/run/10_rc.py` 负责别名、字段、列表、返回值、`continue` 跳过清理等
正确性；`tests/run/11_closure.py` 覆盖闭包捕获、`nonlocal`、多实例、多层
嵌套和自递归；`tests/run/12_lambda.py` 覆盖 lambda；`tests/run/14_dict.py`
覆盖字典/集合/`in`/方法；`tests/run/15_slice.py` 覆盖切片；
`tests/run/16_dict_del.py` ~ `tests/run/21_decorator.py` 分别覆盖删除类
方法、切片赋值、变长实参、推导式、`with` 和装饰器；
`tests/run/22_exception.py` 覆盖 try/except/else/finally、raise、层级
匹配、`with` 异常路径和运行时错误转换；`tests/run/23_generator.py` ~
`tests/run/32_exception_value.py` ~ `tests/run/34_exception_chain.py` 覆盖
异常值、内置函数、自定义异常与 `raise ... from`，并连同前面的用例覆盖
生成器、协程、Task、异步语言面、Future/取消/fd/回调、`yield from`、
异步推导式与异步生成器协议。
`tests/run/13_gc.py` 会真正触发收集器：对象环、字典自环、闭包垃圾和
unknown 容器。RSS 压力程序负责「长循环里内存不随迭代数增长」。历史记录（原文未标版本；
压力程序版本会变，重跑以脚本输出为准）：100 万次拼接 / 100 万次对象分配 /
30 万次带字符串字段的对象分配 / 20 万次闭包工厂 / 20 万次对象环 /
20 万次相互递归闭包 / 10 万次字典/集合创建 / 10 万次切片与容器方法 /
50 万次新构造循环 + 25 万次异常展开，峰值 RSS 约 8–9MB。

生成器刻意避开第一节列出的语义差异——那些是已知的、有意的，测了只会制造噪音。差分测试抓的是**我们以为一致、实际不一致**的地方，历史上抓到过：浮点 `%` 的符号、`10.0` 打成 `1e+01`、`-0.0 % 3.0` 的零符号。

### 前端鲁棒性基线

拿 CPython 标准库当输入，看 `check` 的通过率。这不是功能测试，是「别把真实代码判错」的护栏。

> **2026-11-27 重测（`bash tools/frontend_baseline.sh`，本机 CPython 3.14.4 标准库 626 个 `.py`）**：
> **syntax 626/626**；**default 507/626（81.0%）**；**old（`--no-imports --lenient-names`）509/626（81.3%）**；**imports（`check --imports`，opt-in）173/626（27.6%）**。
> 与 CHANGELOG 0.665 的四口径记录逐项相同（626/626、507、509、173），本轮无前端回归。
> 口径：文件数随本机 CPython 版本变（0.486 那次 628、0.499 那次 626），**不同轮不要逐文件对比**；
> `--imports` 会因 stdlib 签名表不全误杀，只给需要模块属性检查的工具（pya-lsp 等）用。
> 采集命令（仓库根执行；脚本内部 8 路并行跑四个口径）：
>
> ```bash
> PA=build/native/pyadamas
> bash tools/frontend_baseline.sh   # 四个口径一次输出（syntax / default / old / imports）
> ```

#### 历史记录（0.499 及更早，仅供对照，勿当现状）

> **0.499 重测（本机 CPython 3.14.4，626 个 `.py`；与 0.486 那次的 628 个相比文件集略有出入，两段不要逐文件对比）**：
> 语法通过 **621/626（99.2%）**；默认口径 **495/626（79.1%）**；旧范式（`--no-imports --lenient-names`）500/626（80.0%）。
> 默认口径相对 0.498 的 500/623（80.3%）**少 6 个文件**，全部是 0.499 新增的「未判空使用 `T | None`」诊断，
> 根因三类：walrus `(n := x) is None` 后的窄化未做、`isinstance` 窄化未做、模块全局「先定义后初始化」的假阳性；
> 逐例见 [type-narrowing.md](type-narrowing.md)（路线图 3.11 跟进）。
>
> 采集命令（仓库根执行，626 个文件、8 路并行约 3 秒）：
>
> ```bash
> PA=build/lead/pyadamas
> bash tools/frontend_baseline.sh   # 四个口径一次输出（syntax / default / old / imports）
> ```
>
> **0.486 重测（本机 CPython 3.14.4）**：628 个 `.py`（去 `test/` 560 个）。
> 语法通过 **623/628（99.2%）**。类型通过按口径分三行（**默认口径是第二行**）：
>
> | 口径 | 通过 | 说明 |
> |---|---|---|
> | `check --no-imports --lenient-names`（0.171 旧范式） | 505/623 = 81.1% | 只做语法 + 类型，不报模块级未定义名 |
> | **`check`（默认，0.486 起）** | **480/623 = 77.0%** | 多报「模块级未定义名字」；缺的 25 个文件 `build` 同样拒绝（如类体里 `__sub__ = difference` 的同类同层引用） |
> | `check --imports`（更严，opt-in） | 164/623 = 26.3%（0.502 复测；修好循环 import 栈溢出后不再崩，旧的 155 是**下界**） | 再加载 import 图做**模块属性**检查；**会因 stdlib 签名表不全误杀**，别用于通用 lint |
>
> `--imports` 为什么不能默认：0.484 曾默认打开，实测 20 个 stdlib 文件通过率 12/20 → 5/20，
> 误杀样例 `module 'subprocess' has no attribute 'check_output'`、`module 'sys' has no attribute
> 'version_info'`、`module 're' has no attribute 'Pattern'`。stdlib 签名表还没覆盖这些成员时，
> 默认开等于惩罚一切用到未建模成员的真实代码，违背「前端宽、后端严」；需要属性检查的工具
> （pya-lsp 等）显式传 `--imports`。
>
> **与 0.171（CPython 3.13.5：596 语法通过、501/596 = 84.1%）不可直接比较**：Python 版本、
> 文件集都不同（628 vs 598、3.14.4 vs 3.13.5）。同口径下趋势是持平（81.1% vs 84.1%），
> 差额主要来自 3.14 新引入的 `annotationlib`/`_colorize`/`compression.zstd` 等文件与新语法。
>
> 失败簇 top-10（旧口径 123 个失败文件，含 5 个语法失败；按首条错误归类）：
>
> | # | 簇 | 数量 | 代表文件 | 根因 |
> |---|---|---|---|---|
> | 1 | `cannot assign ... (annotated at line N)` | 14 | `fnmatch.py:163` | 生成器表达式被推成 `func(unknown)->None`，与标注的 `generator[...]` 不兼容 |
> | 2 | `X object has no method Y` | 11 | `concurrent/futures/process.py:892` | `X \| None` 在 `if x is not None:` 之后没有**类型窄化** |
> | 3 | `X takes no arguments (no __init__)` | 9 | `_colorize.py`、`uuid.SafeUUID` | enum/`__new__`/运行期构造的类，静态看不到构造器 |
> | 4 | `undefined name X` | 9 | `http/client.py:337`（`CONTINUE`） | 条件导入 / 平台分支里定义的名字（功能体内照样严格） |
> | 5 | `X object has no attribute Y` | 7 | `xmlrpc/client.py` | 同上（动态属性 / 条件定义） |
> | 6 | `decorating dunder method X is not supported yet` | 4 | `numbers.py:71`（`__complex__`） | 已知表示限制（装饰后的协议 dunder 不回填） |
> | 7 | `X is not sliceable` | 4 | `email/_parseaddr.py:187` | `tuple[...] \| None` 切片，同簇 2 的窄化缺失 |
> | 8 | `property X conflicts with a field` | 4 | `urllib/error.py` | 字段注解与 `@property` 同名（pyadamas 的注解会落成布局字段） |
> | 9 | `unsupported operand type(s) for +: X and Y` | 4 | `inspect.py` | unknown 参与算术、静态推不出结果 |
> | 10 | `super() has no method X after class Y` | 3 | `socketserver.py`（`ForkingMixIn`） | 协作式多继承：方法在运行期 MRO 的**兄弟类**里，静态基类链里没有 |
>
> **top-3 判负（要动的层与代价）**：
>
> 1. **类型窄化（簇 2+7，≈15 个文件）**：需要在 `if`/`while`/`assert` 条件上做 refinement
>    （`is None` / `is not None` / 真假判断），把窄化环境沿分支传下去、在汇合点做 join。
>    当前 typecheck 没有 refinement 状态（只有作用域与 `cur_class_`），这是**新增一层**；
>    汇合点 join 写错会变成静默漏报，风险高于收益。层：`cpp-final:src/typecheck/stmt.cpp` + `expr.cpp`。
> 2. **生成器表达式类型（簇 1，14 个文件）**：`(f(x) for x in xs)` 现在被当成 `func(...)->None`，
>    需要从 yield 元素推 `generator[E]` 并让标注兼容。层：`cpp-final:src/typecheck/expr.cpp`（生成器表达式）
>    + `assignable` 的 Func↔Generator 规则；中等改动、影响所有推导式。
> 3. **协作式多继承的 `super()`（簇 10，3 个文件）**：要整模块的子类图 + 运行期 MRO 才能知道
>    「下一个类」是谁；现有逃生口只覆盖 open/导入基类。层：typecheck 的类表（整模块遍）。
>    只值 3 个文件，不做。
>
> 另两个**故意的表示限制**（不修，见 [language.md](language.md)）：簇 6（装饰后的协议 dunder）
> 与簇 8（注解与 `@property` 同名）——前者是回填机制缺失，后者是「注解即布局」的取舍。
>
> 复现命令（本页口径，`$PYADAMAS` 指编译器）：
>
> ```bash
> STD=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["stdlib"])'); cd "$STD"
> find . -name '*.py' -print0 > /tmp/f.lst
> xargs -0 -P 8 -n 1 sh -c '$0 check --syntax "$1" >/dev/null 2>&1 && echo "$1"' "$PYADAMAS" < /tmp/f.lst | wc -l   # 语法通过
> xargs -0 -P 8 -n 1 sh -c '$0 check --no-imports --lenient-names "$1" >/dev/null 2>&1 || echo "$1"' "$PYADAMAS" < /tmp/f.lst > /tmp/fail.txt   # 旧口径失败
> python3 -c 'import sys; print(sys.version)'   # 记版本：本机 3.14.4
> ```
> 下列 501 / 596 是 0.171（2026-11-15，CPython 3.13.5）的历史记录，保留作对照。

```bash
cmake --preset dev && cmake --build --preset dev   # 先构建 build/native/pyadamas
export PYADAMAS="$PWD/build/native/pyadamas"
cd "$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["stdlib"])')"
find . -name '*.py' -print0 | xargs -0 -P 8 -n 1 sh -c \
  '"$PYADAMAS" check --syntax "$0" >/dev/null 2>&1 && \
   { "$PYADAMAS" check "$0" >/dev/null 2>&1 || echo "FAIL $0"; }' > /tmp/fail.txt

echo "语法通过:"; find . -name '*.py' -print0 | xargs -0 -P 8 -n 1 sh -c \
  '"$PYADAMAS" check --syntax "$0" >/dev/null 2>&1 && echo ok' | wc -l
echo "类型失败:"; wc -l < /tmp/fail.txt
```

`check --syntax` 只做语法，`check` 再做类型；统计口径是「语法通过的那些文件里，类型检查也通过的比例」。

**历史口径（0.6.1，CPython 3.11.1 + 本机 site-packages）**——保留作对照：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 1740 | 1289 | 1143 / 1289（88.7%） |
| 标准库 + site-packages | 38582 | 35693 | 29143 / 35693（81.6%） |

**0.6.1 那组数字也不能直接和 0.5 的 96.1% 比。** 0.6 之前根本没有类检查，`class` 语句只解析不分析，「通过」是虚高。0.6.0 刚加类检查时失败 **19064** 个文件（通过率 46.6%），把误杀逐条放宽（见 [CHANGELOG 0.6.1](archive/changelog-0.40.md)）之后降到 **6550** 个（81.6%）。也就是说，当时的下降主要是「多了一层以前没有的检查」，不是前端变严。

**上一次完整口径（0.81.1 重跑，Debian 打包的 CPython 3.13.5）**：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体（去掉 `test/`） | 533 | 532 | 251 / 532（47.2%） |
| 标准库本体 | 598 | 596 | 279 / 596（46.8%） |
| 标准库 + site-packages | 731 | 729 | 303 / 729（41.6%） |

**两段数字不能直接比较。** 0.6.1 那次用的是完整 CPython 3.11.1 安装（38582 个 `.py`）；
这次是 Debian 打包的 python3.13.5，标准库被拆成多个包（只剩 598 个 `.py`），而且
里面带着 CPython 自己的 `test/` 目录——那批文件是**故意写错**来测 NameError /
traceback 的，必然进失败清单。口径变了，趋势才可比。

0.133 复测（同一台 Debian 3.13.5）：标准库本体 598 个文件，语法通过 596，
类型通过 277 / 596（46.5%），比 0.81.1 少 2 个；失败项仍集中在
`__repr__` 返回 `str`、`getattr` 属性名必须是字面量、自定义异常类体等已知模式。

**0.158 复测（2026-11-14，同一 Debian 3.13.5）**：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体（去掉 `test/`） | 533 | 532 | 253 / 532（47.6%） |
| 标准库本体 | 598 | 596 | 281 / 596（47.1%） |

比 0.133 的 277 / 596 多 4 个。失败类型 top（不含 `test/`，错误消息归一）：

| 错误 | 文件数 | 性质 |
|---|---|---|
| `__repr__` / 返回值必须为 `str` | 52 | 标注是约束 |
| `hasattr()` 只支持类实例 | 43 | 未建模动态属性 |
| `isinstance()` 第二参数不是类 | 26 | 动态元组/类型值 |
| 实参数目 / 类型不符 | 26 | 装饰器改签名、元类构造等 |
| 自定义异常类字段/方法 | 24 | 类体只允许 `pass` |
| `super()` 找不到方法 | 23 | 外部基类/动态类 |
| `getattr()` 属性名非字面量 | 16 | 动态属性 |
| 对象没有该属性 | 14 | 外部类型成员表不可见 |
| undefined name | 11 | 运行时注入 |
| 返回值必须为 `bool` / `int` | 18 | 标注是约束 |

语法层的失败不再「全部是明确拒绝的那几类」：0.74 支持 complex / match、0.79 支持
bytes 之后，旧清单（bytes 2038 / complex 620 / int64 138 / match 91）已经不成立。
该口径下只剩 2 个文件：

| 构造 | 合计 | 不含 `test/` | `test/` 内 |
|---|---|---|---|
| PEP 695 泛型语法 | 2 | 1 | 1 |

都是 `class C[T]:` 没建模。

0.81.1 口径的类型失败分类（含 site-packages，供对照）：

| 错误 | 标准库（不含 `test/`） | + site-packages | 性质 |
|---|---|---|---|
| 返回值 / 标注不符 | 84 | 97 | 标注是约束：比如 `__repr__` 必须返回 `str` |
| 实参数目 / 类型不符 | 73 | 86 | 装饰器改变签名、元类构造、`getattr` 参数个数 |
| 对象没有该属性 / 方法 | 38 | 48 | 外部类型的成员表看不见（已按 `open` 放过大部分） |
| `hasattr()` 只支持类实例 | 37 | 45 | `hasattr` 目前只接受类实例 |
| 类体不支持的成员 | 22 | 27 | 自定义异常类只能有 `pass` 类体 |
| `undefined name` | 10 | 100 | 运行时注入：`exec` 动态生成、测试文件里故意写错的标识符 |

`undefined name` 在带 site-packages 的口径下从 10 条涨到 100 条——运行时注入的名字更多。
这是静态分析的固有盲区，再放宽就得牺牲「拼错变量名」这种本来该报的检查。CPython 的
标准库测试里专门有一批文件是**故意写错**的（测 NameError / traceback / 解包失败），
**0.164 复测（2026-11-14，同一 Debian 3.13.5）**：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体（去掉 `test/`） | 533 | 532 | 266 / 532（50.0%） |
| 标准库本体 | 598 | 596 | 294 / 596（49.3%） |

比 0.158 多 13 个（+2.2pp）。这一轮只放开两处**误判**，没有加新语法：

- `__str__`/`__repr__`/`__len__`/`__hash__`/`__bool__`/`__eq__` 等协议 dunder 的返回类型，改成函数体推理完之后统一校验（`check_dunder_returns()`）。定义处还看不到 return 的类型，以前按 unknown ≠ str 直接判死；
- `getattr(obj, name, default)` 的第三个参数：静态布局里属性集合固定，属性缺失时结果就是缺省值。

剩余失败的类型分布（归一化，596 口径）：

| 错误 | 文件数 | 性质 |
|---|---|---|
| `hasattr()` 只支持类实例 | 48 | 没建模动态属性（receivers 是模块/函数/unknown） |
| `super()` 在基类里找不到方法 | 41 | 基类来自别的模块，跨模块类没建模 |
| `isinstance()` 第二参数 | 32 | `bytes` 没有独立运行期种类、外部类、`(A, B)` 元组 |
| 自定义异常类的字段/方法 | 25 | 异常类类体只允许 `pass` |
| `getattr()` 属性名必须是字面量 | 21 | 动态属性名 |
| `getattr()` 只支持类实例 | 20 | 同 `hasattr` |
| undefined name | 20 | 类体作用域、运行时注入 |
| 对象没有该属性 | 19 | 外部类型成员表不可见（如异常对象的 `errno`） |
| 异常构造只接受一个消息参数 | 11 | 自定义异常类的 `__init__` |

**这些已经不是「判得比 CPython 严」，而是四项没建模的能力**：动态属性、跨模块类、异常类当普通类、`bytes` 的运行期标签。继续推基线得先做其中一项，靠放宽规则已经没有余量了——再放宽就会开始吞掉真正的错误。

**0.165 复测（2026-11-14，同一 Debian 3.13.5）**——把「动态属性」这一项落地：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体（去掉 `test/`） | 533 | 532 | 288 / 532（54.1%） |
| 标准库本体 | 598 | 596 | 320 / 596（53.7%） |

比 0.164 多 26 个（+4.4pp）。做了两件事：

- **实例动态属性**：类实例末尾可挂一个惰性分配的 `dict[str, unknown]`（偏移存进 vtable 元数据第 6 个字，0 = 没有、不用的类零开销）。`setattr`/`getattr`/`hasattr` 对静态没有的字段落到运行期查表；属性名非字面量（`getattr(a, name)`）也走查表。只有真的反射过的类才开槽——普通字段读取仍在编译期判死活，所以拼错的字段名照样报错（`f28` 保住）。
- **非类接收者的反射，check 阶段放过**：`hasattr(module, ...)` / `getattr(func, ...)` / unknown 接收者，静态证明不了有还是无（CPython 最常见的动态判别，标准库一半文件在用）。`check` 只打 `unsupported` 标记不再判死，`build` 遇到真正用模块对象当值才拒绝。

剩余失败（归一化，596 口径）：

| 错误 | 文件数 | 性质 |
|---|---|---|
| `super()` 在基类里找不到方法 | ~20 | 基类来自别的模块，跨模块类没建模 |
| `isinstance()` 第二参数 | 32 | `bytes` 没有独立运行期种类、外部类、`(A, B)` 元组 |
| 自定义异常类的字段/方法 | 25 | 异常类类体只允许 `pass` |
| 跨模块类的字段/方法可见性 | ~25 | 外部的类成员表看不见 |

**0.171 复测（2026-11-15）**——继续收口散簇：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 501 / 596（84.1%） |
| 标准库本体（去掉 `test/`） | 533 | 532 | 449 / 532（84.4%） |

比 0.170 多 66 个（+11.1pp）。批量放宽（多为「静态不可判定 / 编译期布局限制」，check 阶段 conservative 放过、build 再判）：

- **模块级 undefined name**：类体/模块体的名字可能后文或其它模块定义，只在函数体内确定性报错（f09 改成函数体用例保留诊断）。
- **None 接收者**：方法/属性访问、有序比较、成员测试、迭代、下标赋值一律放过（optional 守卫没窄化的误杀）。
- **类型对象**：`type(self).method()` 动态方法调用、`type(name, bases, dict)` 3 参造类、`__qualname__`/`__mro__` 等元数据属性、类实例无 `__call__` 当构造器调用。
- **super()**：类上下文丢失时放过；协议 dunder（`__new__`/`__init_subclass__`）找不到时放过；`super(Cls, self)` 当前类按零参。
- **多继承**：附加基类引入主基类没有的字段从硬错误降为 unsupported。
- **可重绑定**：推断形参、`*args`/`**kwargs` 不锁类型。
- **杂项**：`async with` 目标未知/跨模块放过、`print(file=)` 任意 file-like、`open(**kwargs)`、独立 `slice()`、`str.maketrans`/`bytes.partition`、file 方法名当值、切片赋值允许 Class/None、Exception/Class/Dict 可解包。

**剩余 95 个的性质**（到 596/596 的真实门槛）：剩余多数是「正确的检查结果」，不是误杀——例如 `tempfile` 里 59 处裸 `os.` 而模块只 `import os as _os`（CPython 运行时也会 NameError）、enum/timedelta/Decimal 的算术语义、跨模块类成员可见性。要全通需要**放宽真阳性诊断**或实现完整 import 图解析，前者会让 check 变差、后者是编译期大工程。


**0.170 复测（2026-11-14）**——一键扫荡剩余散簇：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 435 / 596（73.0%） |
| 标准库本体（去掉 `test/`） | 533 | 532 | 392 / 532（73.7%） |

比 0.169 多 24 个（+4.1pp）。批量收口：

- **2 参 super**：`super(Cls, self)` 当 Cls 是当前类时按零参处理。
- **no-`__init__` 带参实例化**：常量类的标记值实例化不再判死。
- **unpack 再放宽**：generator/range/str/Optional 目标可解包（元素类型逐个赋）。
- **type 对象元数据属性**：`__qualname__`/`__mro__`/`__doc__`/`__bases__` 等。
- **异常值方法**：`with_traceback`/`add_note`；异常/type 对象属性赋值、方法名 monkey-patch（仅函数值）放宽。
- **推断形参可重绑定**：inferred 参数 not annotated，`cannot assign` 簇 18→4。

剩余 top：`undefined name`（45，多为跨模块/条件导入常量）、`has no method`（22）、`has no attribute`（11）、`is not callable`（10）、`super() is only supported`（10）。


**0.169 复测（2026-11-14）**——getattr 非字面量 + 内置异常多参：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 411 / 596（68.9%） |
| 标准库本体（去掉 `test/`） | 533 | 532 | 370 / 532（69.5%） |

比 0.168 多 37 个（+6.1pp）。两块高优先级：

- **getattr/setattr/hasattr 属性名非字面量**：属性名是变量（`getattr(obj, name)`）的写法，之前只对类实例放行、其它接收者（模块/函数/unknown）直接报错。现在 check 一律放过（返回 unknown），build 阶段类实例走运行期动态属性表。
- **内置异常构造多参 + 关键字**：`ValueError(a, b, c)` 任意多个位置参、`Error(code=1)` 关键字构造不再拒绝。lower/运行时给异常值建 args 元组、消息取元组 repr（`(a, b, c)`）；在 raise→except 间保留 args（`pending_exc_args`），`e.args` 与 CPython 一致。新增用例（0.382 合并进 `tests/run/155_exc_value.py`，见该文件头「0.382 合并自 155_dunder_ret / 157_rich_exc / 159_exc_multi」；输出与 CPython 逐字一致）。

剩余失败的新 top：`undefined name`（39）、`has no method`（24）、`has no attribute`（21）、`cannot assign`（18）。isinstance/bytes/getattr/异常构造等高价值簇都已收口。


**0.168 复测（2026-11-14）**——isinstance/bytes：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 374 / 596（62.8%） |
| 标准库本体（去掉 `test/`） | 533 | 532 | 338 / 532（63.5%） |

比 0.167 多 26 个（+4.4pp）。两块：

- **isinstance 前端**：第二参数现在接受的内置类型扩展到 `bytes`/`bytearray`/`memoryview`/`type`/`slice`/`frozenset`/`property`/`classmethod`/`staticmethod`，以及 `(A, B, ...)` 元组/列表、unknown 与可迭代目标。运行时对元组/列表目标短路 OR：逐个元素检查，任一命中为真；known 类型静态判定（`isinstance(b'x', bytes)`→True 等）；unknown 值带运行期标签的内置（str/list/tuple/dict/complex）按标签查，无标签的保守返回 false。
- **bytes**：`bytes()` 构造接受 2 参（对象+编码，编码忽略）与 list/tuple/生成器/range 的 int 元素；`bytes.decode` 放宽到 0..2 参；`bytes * int` 重复、`bytes.translate`；内置类型名当值（`int_.from_bytes`）走类型级方法。新增用例（0.382 合并进 `tests/run/135_hetero_tuple.py`，见该文件头「0.382 合并自 … / 158_isinstance_bytes」；输出与 CPython 逐字一致）。

剩余失败已高度分散（undefined name、各类运算符、异常构造、跨模块类成员等），isinstance/bytes 两簇基本收口。


**0.167 复测（2026-11-14）**——自定义异常类当普通类：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 348 / 596（58.4%） |

比 0.166 多 13 个。有字段/方法的自定义异常类是真正的 vtable 实例，`raise Rich(args)`/`except Rich as e`/`e.field`/`e.method()` 都走普通类机制；pass-only 自定义异常和内置异常（含 `.args`/`str`）保持原状。内置异常的其它属性（`OSError.errno` 等）check 保守放过。

**0.166 复测（2026-11-14，同一 Debian 3.13.5）**——把「跨模块类」里的 super() 一项落地：

| 范围 | 文件数 | 语法通过 | 类型通过（占语法通过者） |
|---|---|---|---|
| 标准库本体 | 598 | 596 | 335 / 596（56.3%） |

比 0.165 多 15 个。`super()` 的跨模块基类：定义类的 MRO 里有导入基类时，它的方法在 check 阶段看不见。以前直接按「找不到方法」拍死，现在只在**纯本地继承链**都找不到时才报错；有导入基类（或 open 类）时返回 unknown，交给 build 沿运行期 MRO 分派。

剩下三项没建模的能力：跨模块类的字段/其它方法可见性、自定义异常类当普通类、`bytes` 的运行期标签。

### 语法对照

另有一次性的实验：拿 91 条语法边角用例同时喂给 `pyadamas check --syntax` 和 CPython 的 `compile()`，5 条不一致，全部是设计性拒绝（bytes / complex / match）或 PEP 701 已经允许而 CPython 3.11 还不认的 f-string 嵌套。这是一次性实验，结论属于当时的版本——bytes / complex / match 现在都已经支持了。这批用例没有进仓库（价值随时间下降），记在这里供参考。

## 四、当前性能

性能数字必须带口径，这里只保留指针，不滚动复制大表：

- **墙钟（跨语言对比）**：最近一次完整基线是 2026-12-24 的 P36（六任务五语言 + 经典 12 项长版，
  每项 15 轮安静环境、预热 1 轮、CPython oracle 校验；方案与长版 N 见 [bench/p36/README.md](../bench/p36/README.md)，
  结果摘要见 [archive/testing-round-records.md](archive/testing-round-records.md#p36-性能基线重建2026-12-24六任务五语言正式-15-轮)，
  原始报告在 `build/p36/` 不入库）。更早的四语言 0.480 对比见
  [bench/compare/RESULTS-0.480.md](../bench/compare/RESULTS-0.480.md)，仅作历史对照，不能当成当前 HEAD 实测。
- **指令数（用户态 `instructions:u`）**：[tools/perf_baseline.txt](../tools/perf_baseline.txt) 是 0.480 时期
  写入的 12 基准 `-O2` 基线（2026-11-24，HEAD `44ca045`），仅作历史口径参考；新改动用
  [bootstrap/compare_compile.py](../bootstrap/compare_compile.py) 做编译耗时回退检查，运行时对比按 P36 流程重测。
  **指令数跨机器可比、受调度噪声影响小；墙钟在多租户机器上单轮能差 2 倍** —— 两条口径不要混用。
  `tools/difftest.sh` 比的是 -O0/-O2 的**墙钟**，天然不同，不能用它判性能。
- **开关与覆盖**：优化开关与默认化边界见 [testing.md](testing.md) 的当前命令/诊断章节、
  [pgo.md](pgo.md)、[lto.md](lto.md) 与 [long-term-roadmap.md](long-term-roadmap.md)；0.480 时期的
  `PYADAMAS_VECT` 命中率等旧数字已随性能表归档到 [archive/compat-perf-0.480.md](archive/compat-perf-0.480.md)。

> 0.470/0.480 时代的旧性能细节（`-O0` 相对 CPython 倍数、逐个内置函数对比、`range` 惰性对象说明）
> 已逐字归档到 [archive/compat-perf-0.480.md](archive/compat-perf-0.480.md)。
> `range` 的当前语义见 [language.md](language.md) 与本页 §一 `range` 行。

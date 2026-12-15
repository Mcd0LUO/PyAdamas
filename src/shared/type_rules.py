# Language-level representation rules. No current module, target registers
# or driver options. Keep field layout and ABI tag policies in the backend.

BUILTIN_EXCEPTIONS: list[str] = ["Exception", "ValueError", "TypeError", "KeyError", "IndexError", "RuntimeError",
                             "ZeroDivisionError", "StopIteration", "AttributeError", "NameError", "AssertionError",
                             "OverflowError", "LookupError", "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit", "KeyboardInterrupt",
                             "BaseException", "MemoryError", "RecursionError", "SyntaxError", "ImportError",
                             "ModuleNotFoundError", "EnvironmentError", "ConnectionError", "EOFError",
                             "UnicodeDecodeError", "UnicodeEncodeError", "TimeoutError", "FileExistsError",
                             "PermissionError", "IsADirectoryError", "NotADirectoryError", "StopAsyncIteration",
                             "GeneratorExit", "CancelledError", "UnboundLocalError", "IOError", "QueueEmpty",
                             "QueueFull", "Warning", "DeprecationWarning", "UserWarning", "RuntimeWarning",
                             "FutureWarning", "PendingDeprecationWarning", "ResourceWarning", "SyntaxWarning",
                             "BytesWarning", "ImportWarning", "UnicodeWarning", "EncodingWarning", "ExceptionGroup",
                             "BaseExceptionGroup", "BrokenPipeError", "ReferenceError", "BufferError",
                             "IndentationError", "TabError", "SystemError", "FloatingPointError", "BlockingIOError",
                             "ChildProcessError", "ConnectionAbortedError", "ConnectionRefusedError",
                             "ConnectionResetError", "InterruptedError", "ProcessLookupError",
                             "UnicodeTranslateError", "WindowsError", "SubprocessError", "TimeoutExpired",
                             "CalledProcessError"]

SP_CLS_TY: str = "subprocess.CompletedProcess"
SP_POPEN_TY: str = "subprocess.Popen"
NAT_IR_TYS: list[str] = [
    "datetime", "timedelta", "pathlib.Path", "re.Pattern", "re.Match",
    "collections.deque", "re.Match | None", "random.Random",
    SP_CLS_TY, SP_POPEN_TY,
]

TYPING_ALIASES: list[str] = [
    "Any", "Dict", "Iterable", "List", "Optional", "Tuple", "Union",
    "Callable", "Set", "FrozenSet", "Iterator", "Sequence", "Mapping",
    "Generator", "Deque", "Type", "Text", "Pattern", "Match", "IO",
    "TextIO", "BinaryIO", "MutableSequence", "MutableMapping", "Collection",
    "Container", "Reversible", "AsyncGenerator", "AsyncIterable",
    "AsyncIterator", "Awaitable", "Coroutine", "Counter", "DefaultDict",
    "OrderedDict", "ChainMap", "KeysView", "ItemsView", "ValuesView",
]


def typing_alias_heap(t: str) -> int:
    # typing 注解别名的类型文本（stage0 全局槽类型 = 别名本身；堆值口径）。
    i: int = 0
    while i < len(TYPING_ALIASES):
        if TYPING_ALIASES[i] == t:
            return 1
        i += 1
    return 0


def async_prim_heap(t: str) -> int:
    # R59 B07：任务/Future/asyncio 原语都是 RC 堆值（stage0 traits heap 口径）；
    # 文本 = typecheck/query.h 的 type_name_impl（task[T]/future[T]/asyncio.*）。
    if t == "task" or t[0:5] == "task[" or t == "future" or t[0:7] == "future[":
        return 1
    if (t == "asyncio.Event" or t == "asyncio.Lock" or t == "asyncio.Semaphore" or
            t == "asyncio.Timeout" or t == "asyncio.TaskGroup" or
            t == "asyncio.Queue" or t[0:14] == "asyncio.Queue["):
        return 1
    return 0


def idx_in_list(nm: str, names: list[str]) -> int:
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            return i
        i += 1
    return -1


def generator_elem_ty(t: str) -> str:
    # generator[Y] → Y；非生成器返回空串。
    if t == "generator":
        return "unknown"
    if t[0:10] == "generator[" and t[len(t) - 1] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_elem_size(t: str) -> int:
    if t == "bool" or t == "i8" or t == "u8":
        return 1
    if t == "i16" or t == "u16":
        return 2
    if t == "i32" or t == "u32" or t == "f32" or t == "float32":
        return 4
    return 8


def type_trim(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


def type_split_args(inner: str) -> list[str]:
    # 在顶层逗号处分段（尊重 [] 嵌套）："dict[str, Node]" 的 inner 用。
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
            out.append(type_trim(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(type_trim(cur))
    return out


def ty_func_parts(ty: str) -> list[str]:
    # R57 R-COV：func(int, str) -> R 文本拆成 [形参..., 返回]；非函数值返回空表。
    # R59 T-COV cov-unk：形参本身可能是函数值类型（如嵌套 def 推断出的
    # func(func(int) -> int) -> int），闭合括号必须按括号深度配对，不能取文本里
    # 第一个右括号；本层返回分隔符必须是紧跟闭合括号的 " -> "。
    if ty[0:5] != "func(":
        return []
    depth: int = 0
    close: int = -1
    i: int = 4
    while i < len(ty):
        c: str = ty[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                close = i
                break
        i += 1
    if close < 0 or ty[close + 1:close + 5] != " -> ":
        return []
    inner: str = ty[5:close]
    out: list[str] = []
    if inner != "":
        out = type_split_args(inner)
    out.append(ty[close + 5:])
    return out

def ty_union_split(t: str) -> list[str]:
    # R69 B02：顶层 " | " 切分（尊重 [] () {} 嵌套，与 ann_split_bar 同口径）。
    out: list[str] = []
    if t.find(" | ") < 0:
        out.append(t)
        return out
    first: int = 0
    depth: int = 0
    i: int = 0
    n: int = len(t)
    while i < n:
        c: str = t[i]
        if c == "[" or c == "(" or c == "{":
            depth += 1
        elif c == "]" or c == ")" or c == "}":
            depth -= 1
        if c == " " and depth == 0 and i + 2 < n and t[i + 1] == "|" and t[i + 2] == " ":
            out.append(t[first:i])
            i += 3
            first = i
            continue
        i += 1
    out.append(t[first:])
    return out


def ty_union_domain(t: str) -> int:
    # 是否落在 unknown 值域（显式联合 = stage0 Unknown+成员表；"X | None" 是
    # Optional，有独立分派，不算）。
    if t == "unknown":
        return 1
    if t.find(" | ") < 0 or t.find(" | None") >= 0:
        return 0
    if len(ty_union_split(t)) > 1:
        return 1
    return 0


def common_heap_shape(t: str) -> int:
    # Input is already stripped of the optional suffix.
    if t == "str" or t == "bytes" or t == "big" or t == "complex" or t == "file":
        return 1
    if t == "vthread" or t[0:5] == "chan[" or t[0:7] == "buffer[":
        return 1
    if t == "tstring.template" or t == "tstring.interpolation":
        return 1
    if t[0:5] == "func(" or t[0:5] == "type[":
        return 1
    if t == "list" or t[0:5] == "list[" or t == "dict" or t[0:5] == "dict[":
        return 1
    if t == "tuple" or t[0:6] == "tuple[" or t == "set" or t[0:4] == "set[":
        return 1
    if t == "range" or t[0:6] == "range[":
        return 1
    if t == "generator" or t[0:10] == "generator[" or t == "asyncgen" or t[0:9] == "asyncgen[":
        return 1
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    return async_prim_heap(t)


def source_heap_shape(t: str) -> int:
    # The generator finalizer follows lowering semantics, not the target
    # slot classifier (bare type, system records, no generic asyncio.*).
    if t == "type" or t == "posix.uname_result" or t == "time.struct_time":
        return 1
    return common_heap_shape(t)


def tuple_shape(t: str) -> int:
    if t == "tuple":
        return 1
    if len(t) > 6 and t[0:6] == "tuple[" and t[len(t) - 1] == "]":
        return 1
    return 0

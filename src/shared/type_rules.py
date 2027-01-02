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
    # Type text for typing annotation aliases (global slot holds the heap alias value itself).
    i: int = 0
    while i < len(TYPING_ALIASES):
        if TYPING_ALIASES[i] == t:
            return 1
        i += 1
    return 0


def async_prim_heap(t: str) -> int:
    # Task/Future/asyncio primitives are RC heap values;
    # covers task[T], future[T], and asyncio.* forms.
    if t == "task" or t.startswith("task[") or t == "future" or t.startswith("future["):
        return 1
    if (t == "asyncio.Event" or t == "asyncio.Lock" or t == "asyncio.Semaphore" or
            t == "asyncio.Timeout" or t == "asyncio.TaskGroup" or
            t == "asyncio.Queue" or t.startswith("asyncio.Queue[")):
        return 1
    return 0


def idx_in_list(nm: str, names: list[str]) -> int:
    for i, item in enumerate(names):
        if item == nm:
            return i
    return -1


def generator_elem_ty(t: str) -> str:
    # Extract Y from generator[Y], or return empty string for non-generators.
    if t == "generator":
        return "unknown"
    if t.startswith("generator[") and t[len(t) - 1] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_elem_size(t: str) -> int:
    if t in ("bool", "i8", "u8"):
        return 1
    if t in ("i16", "u16"):
        return 2
    if t in ("i32", "u32", "f32", "float32"):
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
    # Nested callbacks and containers may both contain argument separators.
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c in ("[", "(", "{"):
            depth += 1
        elif c in ("]", ")", "}"):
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
    # Split func(int, str) -> R into [param..., ret]; return empty list otherwise.
    # Match the closing paren by depth because parameters may themselves be
    # function types such as func(func(int) -> int) -> int; require " -> " right after it.
    if not ty.startswith("func("):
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
    # Split on top-level " | ", respecting [] () {} nesting (matches ann_split_bar).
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
        if c in ("[", "(", "{"):
            depth += 1
        elif c in ("]", ")", "}"):
            depth -= 1
        if c == " " and depth == 0 and i + 2 < n and t[i + 1] == "|" and t[i + 2] == " ":
            out.append(t[first:i])
            i += 3
            first = i
            continue
        i += 1
    out.append(t[first:])
    return out


def boxed_optional(t: str) -> bool:
    # Neither zero nor a reserved NaN payload can represent a missing scalar.
    return t == "bool | None" or t == "float | None"


def ty_union_domain(t: str) -> int:
    # True if type belongs to the unknown value domain (explicit union = Unknown + members;
    # a single "X | None" is Optional with separate dispatch and does not count).
    if t == "unknown":
        return 1
    if t.find(" | ") < 0:
        return 0
    parts: list[str] = ty_union_split(t)
    nonnone: int = 0
    i: int = 0
    while i < len(parts):
        if parts[i] != "None":
            nonnone += 1
        i += 1
    if nonnone > 1:
        return 1
    return 0


def common_heap_shape(t: str) -> int:
    # Input is already stripped of the optional suffix.
    if t in ("str", "bytes", "big", "complex", "file", "slice"):
        return 1
    if t == "vthread" or t.startswith("chan[") or t.startswith("buffer["):
        return 1
    if t in ("tstring.template", "tstring.interpolation"):
        return 1
    if t.startswith("func(") or t.startswith("type["):
        return 1
    if t == "list" or t.startswith("list[") or t == "dict" or t.startswith("dict["):
        return 1
    if t == "tuple" or t.startswith("tuple[") or t == "set" or t.startswith("set["):
        return 1
    if t == "range" or t.startswith("range["):
        return 1
    if t == "generator" or t.startswith("generator[") or t == "asyncgen" or t.startswith("asyncgen["):
        return 1
    if t == "coroutine" or t.startswith("coroutine["):
        return 1
    return async_prim_heap(t)


def source_heap_shape(t: str) -> int:
    # The generator finalizer follows lowering semantics, not the target
    # slot classifier (bare type, system records, no generic asyncio.*).
    if t in ("type", "posix.uname_result", "time.struct_time"):
        return 1
    return common_heap_shape(t)


def tuple_shape(t: str) -> int:
    if t == "tuple":
        return 1
    if len(t) > 6 and t.startswith("tuple[") and t[len(t) - 1] == "]":
        return 1
    return 0


# IDs are local to one module. Preserve nominal spelling at serialization
# boundaries: struct and imported-class names are not interchangeable.
class TypeDescriptor:
    def __init__(self, text: str) -> None:
        self.text: str = text
        self.kind: str = "named"
        self.args: list[int] = []
        self.result: int = -1
        self.element_bytes: int = ty_elem_size(text)
        self.tuple_fixed: bool = False
        self.tuple_variadic: bool = False


class TypeContext:
    def __init__(self) -> None:
        self.ids: dict[str, int] = {}
        self.nodes: list[TypeDescriptor] = []

    def intern(self, text: str) -> int:
        found: int = self.ids.get(text, -1)
        if found >= 0:
            return found
        node: TypeDescriptor = TypeDescriptor(text)
        items: list[str] = []
        if text.startswith("func("):
            parts: list[str] = ty_func_parts(text)
            if parts:
                node.kind = "function"
                node.result = self.intern(parts[-1])
                items = parts[:-1]
        else:
            union_parts: list[str] = []
            if text.find(" | ") >= 0:
                union_parts = ty_union_split(text)
            if len(union_parts) > 1:
                node.kind = "union"
                items = union_parts
            elif text.endswith("]"):
                pos: int = text.find("[")
                if pos > 0:
                    node.kind = text[:pos]
                    if pos + 2 < len(text):
                        inner: str = text[pos+1:len(text) - 1]
                        if type_trim(inner) != "":
                            for part in type_split_args(inner):
                                if part != "":
                                    items.append(part)
            elif text in ("bool", "str", "bytes", "int", "float", "None", "unknown"):
                node.kind = text
        for item in items:
            child: int = self.intern(item)
            node.args.append(child)
        if node.kind == "tuple" and len(node.args) > 0:
            fixed: bool = True
            i: int = 0
            while i < len(node.args):
                if self.nodes[node.args[i]].text == "...":
                    fixed = False
                i += 1
            node.tuple_fixed = fixed
            if len(node.args) == 2 and self.nodes[node.args[1]].text == "...":
                node.tuple_variadic = True
        index: int = len(self.nodes)
        self.nodes.append(node)
        self.ids[text] = index
        return index

    def resolve(self, text: str) -> TypeDescriptor:
        index: int = self.intern(text)
        return self.nodes[index]

    def signature(self, text: str) -> list[str]:
        node: TypeDescriptor = self.resolve(text)
        out: list[str] = []
        if node.result >= 0:
            for child in node.args:
                out.append(self.nodes[child].text)
            out.append(self.nodes[node.result].text)
        return out

    def result_type(self, text: str) -> str:
        node: TypeDescriptor = self.resolve(text)
        if node.result < 0:
            return ""
        return self.nodes[node.result].text

    def tuple_elements(self, text: str) -> list[str]:
        # Bare and empty tuples have no element types. Return a fresh list:
        # inference may widen individual fields without changing the interned node.
        out: list[str] = []
        if not text.startswith("tuple[") or not text.endswith("]"):
            return out
        node: TypeDescriptor = self.resolve(text)
        if node.kind != "tuple":
            return out
        for child in node.args:
            out.append(self.nodes[child].text)
        return out


    def tuple_element(self, text: str, index: int) -> str:
        # Variadic tuple[T, ...] repeats T at every nonnegative index.
        # Fixed tuples report unknown past their end; other shapes also fail closed.
        if index < 0:
            return "unknown"
        if self.tuple_unchecked(text, index):
            node: TypeDescriptor = self.resolve(text)
            return self.nodes[node.args[index]].text
        return self.tuple_variadic_element(text)


    def tuple_unchecked(self, text: str, index: int) -> bool:
        # Only fixed tuples with a valid nonnegative index can skip bounds checks.
        # Variadic and malformed shapes stay on the checked path.
        if index < 0 or not text.startswith("tuple[") or not text.endswith("]"):
            return False
        node: TypeDescriptor = self.resolve(text)
        if not node.tuple_fixed or index >= len(node.args):
            return False
        return True


    def tuple_variadic_element(self, text: str) -> str:
        # Only canonical tuple[T, ...] has a repeated element type.
        if not text.startswith("tuple[") or not text.endswith("]"):
            return "unknown"
        node: TypeDescriptor = self.resolve(text)
        if not node.tuple_variadic:
            return "unknown"
        return self.nodes[node.args[0]].text


    def list_element(self, text: str) -> str:
        if not text.startswith("list[") or not text.endswith("]"):
            return ""
        node: TypeDescriptor = self.resolve(text)
        if node.kind == "list" and len(node.args) == 1:
            return self.nodes[node.args[0]].text
        return ""


    def subscript_result(self, text: str, sliced: bool) -> str:
        # Shared evidence only: no key validation, optional stripping or user
        # dispatch. Missing evidence is not the dynamic element type unknown.
        if text == "str":
            return text
        if sliced:
            if text == "list" or self.list_element(text) != "":
                return text
            return ""
        if text.startswith("list["):
            return self.list_element(text)
        return self.dict_value(text)


    def dict_key(self, text: str) -> str:
        if not text.startswith("dict[") or not text.endswith("]"):
            return ""
        node: TypeDescriptor = self.resolve(text)
        if node.kind == "dict" and len(node.args) == 2:
            return self.nodes[node.args[0]].text
        return ""


    def dict_value(self, text: str) -> str:
        if not text.startswith("dict[") or not text.endswith("]"):
            return ""
        node: TypeDescriptor = self.resolve(text)
        if node.kind == "dict" and len(node.args) == 2:
            return self.nodes[node.args[1]].text
        return ""


    def set_element(self, text: str) -> str:
        if text == "set":
            return "unknown"
        if not text.startswith("set[") or not text.endswith("]"):
            return ""
        node: TypeDescriptor = self.resolve(text)
        if node.kind == "set" and len(node.args) == 1:
            return self.nodes[node.args[0]].text
        return ""


class BindingIndex:
    # Declarations are append-only, including wrappers synthesized after inference.
    def __init__(self, base: int) -> None:
        self.base: int = base
        self.cursor: int = 0
        self.first: dict[str, int] = {}
        self.counts: dict[str, int] = {}

    def extend(self, names: list[str]) -> None:
        while self.cursor < len(names):
            name: str = names[self.cursor]
            count: int = self.counts.get(name, 0)
            if count == 0:
                self.first[name] = self.cursor + self.base
            self.counts[name] = count + 1
            self.cursor += 1

    def lookup(self, names: list[str], name: str) -> int:
        self.extend(names)
        return self.first.get(name, -1)


class ParameterEvidence:
    # Preserve encounter order; incompatible evidence never becomes precise again.
    def __init__(self) -> None:
        self.rejected: set[int] = set()
        self.positions: list[list[int]] = []
        self.index: dict[str, int] = {}

    def observe(self, fi: int, pos: int, type_id: int) -> None:
        key: str = str(fi) + ":" + str(pos)
        slot: int = self.index.get(key, -1)
        if slot < 0:
            self.index[key] = len(self.positions)
            self.positions.append([fi, pos, type_id])
        elif self.positions[slot][2] != type_id:
            self.positions[slot][2] = -1


class FunctionFacts:
    # Per-function snapshot: caller lists are copied, and type texts intern to
    # local type IDs; lookups resolve the last binding for a name.
    def __init__(self, types: TypeContext) -> None:
        self.types: TypeContext = types
        self.names: list[str] = []
        self.index: dict[str, int] = {}
        self.type_ids: list[int] = []
        self.annotations: list[str] = []
        self.declared_globals: list[str] = []

    def freeze(self, names: list[str], texts: list[str], annotations: list[str],
               declared_globals: list[str]) -> None:
        if len(names) != len(texts):
            raise ValueError("local name/type count mismatch")
        self.names = names[:]
        self.index = {}
        for idx, name in enumerate(self.names):
            self.index[name] = idx
        self.type_ids = []
        for text in texts:
            self.type_ids.append(self.types.intern(text))
        self.annotations = annotations[:]
        self.declared_globals = declared_globals[:]

    def type_of(self, name: str) -> str:
        i: int = self.index.get(name, -1)
        if i >= 0 and i < len(self.type_ids):
            return self.types.nodes[self.type_ids[i]].text
        return ""


class FunctionInfo:
    def __init__(self, types: TypeContext, line: int, pending_yield: bool, params: list[str], result: str) -> None:
        self.parent: int = 0
        self.free_names: list[str] = []
        self.locals: FunctionFacts = FunctionFacts(types)
        self.params: list[str] = params
        self.abi_return: str = result
        # Generator refinement can change the ABI without changing earlier call sites.
        self.call_result: int = types.intern(result)
        self.line: int = line
        self.pending_yield: bool = pending_yield
        self.wrapper: bool = False
        # Unannotated functions without a return use None at calls but unknown in the ABI.
        self.implicit_none: bool = False


class BindingScope:
    # Comprehensions and match captures share lexical shadowing rules.
    def __init__(self) -> None:
        self.names: list[str] = []
        self.index: dict[str, int] = {}
        self.types: list[str] = []
        self.slots: list[int] = []

    def bind(self, name: str, ty: str, slot: int) -> None:
        self.index[name] = len(self.names)
        self.names.append(name)
        self.types.append(ty)
        self.slots.append(slot)

    def find(self, name: str) -> int:
        return self.index.get(name, -1)


class CDeclaration:
    # A declaration owns its complete ABI, including callback and pointer metadata.
    def __init__(self, key: str, signature: str, value: str) -> None:
        self.key: str = key
        self.signature: str = signature
        self.value: str = value
        self.varargs: int = 0
        self.params: list[str] = []
        self.pointee: str = ""
        self.result_struct: str = ""


# Small SysV aggregates have at most two SSE bits; reserve bit 2 for MEMORY.
C_SYSV_MEMORY: int = 4


class CField:
    def __init__(self, name: str, ty: str, kind: str, offset: int, size: int) -> None:
        self.name: str = name
        self.ty: str = ty
        self.kind: str = kind
        self.offset: int = offset
        self.size: int = size


class CLayout:
    name: str
    union: int
    packed: int
    size: int
    align: int
    fields: list[CField]

    def __init__(self, name: str, union: int, packed: int) -> None:
        self.name: str = name
        self.union: int = union
        self.packed: int = packed
        self.size: int = 0
        self.align: int = 1
        self.fields: list[CField] = []

    def append_field(self, name: str, ty: str, kind: str, size: int, alignment: int) -> None:
        if self.packed == 1:
            alignment = 1
        offset: int = 0
        if self.union == 0:
            offset = (self.size + alignment - 1) // alignment * alignment
        self.fields.append(CField(name, ty, kind, offset, size))
        if alignment > self.align:
            self.align = alignment
        if offset + size > self.size:
            self.size = offset + size

    def finish(self) -> None:
        self.size = (self.size + self.align - 1) // self.align * self.align


class CDeclarations:
    def __init__(self) -> None:
        self.layouts: list[CLayout] = []
        self.layout_ids: dict[str, int] = {}
        self.aliases: set[str] = set()
        self.structs: set[str] = set()
        self.opaque_structs: set[str] = set()
        self.index: dict[str, int] = {}
        self.rows: list[CDeclaration] = []
        self.long_bits: int = 64
        self.has_callback: int = 0
        self.stdlib: str = ""

    def add(self, key: str, signature: str, value: str) -> CDeclaration:
        if key in self.index:
            raise ValueError("unsupported: duplicate cimport declaration " + key)
        entry: CDeclaration = CDeclaration(key, signature, value)
        self.index[key] = len(self.rows)
        self.rows.append(entry)
        if signature.find("C") >= 0:
            self.has_callback = 1
        return entry


class SemanticModel:
    """Shared semantic facts collected across type checking and lowering for one module."""

    def __init__(self) -> None:
        self.dynamic_big: bool = False
        self.scopes: list[BindingScope] = []
        self.signatures_ready: bool = False
        self.binary_results: dict[str, int] = {}
        self.types: TypeContext = TypeContext()
        self.c_imports: CDeclarations = CDeclarations()
        self.dataclasses: set[str] = set()
        self.local_names: dict[str, str] = {}
        self.names: list[str] = []
        self.signatures: list[FunctionInfo] = []
        self.functions: BindingIndex = BindingIndex(1)
        self.variables: BindingIndex = BindingIndex(0)
        self.param_names: dict[int, list[str]] = {}
        self.param_meta: dict[int, list[int]] = {}
        self.context_functions: set[int] = set()
        self.context_names: set[str] = set()
        self.evidence: ParameterEvidence = ParameterEvidence()
        self.fills: dict[str, int] = {}
        self.applied: list[int] = []

    def declare(self, name: str, line: int, parent: int, pending: bool, params: list[str],
                result: str, wrapper: bool) -> None:
        info: FunctionInfo = FunctionInfo(self.types, line, pending, params, result)
        info.parent = parent
        info.wrapper = wrapper
        self.names.append(name)
        self.signatures.append(info)
        # Publish first-definition identity alongside the signature. Call
        # resolution must not mutate a lazily populated declaration table.
        self.functions.extend(self.names)

    def function_id(self, name: str) -> int:
        return self.functions.first.get(name, -1)

    def call_type(self, index: int) -> str:
        return self.types.nodes[self.signatures[index].call_result].text

    def refine_call(self, index: int, text: str) -> None:
        self.signatures[index].call_result = self.types.intern(text)

    def record_fill(self, line: int, name: str, text: str) -> None:
        key: str = str(line) + ":" + name
        if key not in self.fills:
            self.fills[key] = self.types.intern(text)

    def lookup_fill(self, line: int, name: str) -> str:
        type_id: int = self.fills.get(str(line) + ":" + name, -1)
        if type_id < 0:
            return ""
        return self.types.nodes[type_id].text

    def clear_fills(self) -> None:
        self.fills.clear()
        self.applied.clear()

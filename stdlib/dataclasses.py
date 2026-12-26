"""Compile-time @dataclass support.

@dataclass is expanded by the compiler: the type checker synthesises
__init__/__repr__/__eq__ from the field annotations and injects them into the
class body (src/frontend/desugar_dataclass.py). The runtime decorator below is
therefore the identity function, and the lowering stage may even skip the call
when the language-gaps gate (PYADAMAS_LANG_GAPS) is enabled. With the gate
disabled, import and decoration still work, but a parameterised construction
does not get a synthesised __init__.

Supported shape: one class, literal defaults, field(default=...) and
field(default_factory=list|dict|set|str|bytes|zero-argument function), with
int/float/bool/str/bytes/list/dict/tuple/set fields. Inheriting from a
dataclass, and the frozen/order/kw_only/slots/unsafe_hash/ClassVar/InitVar
options, are rejected at compile time when the gate is enabled. field() only
falls back to the runtime path when the gate is off or the form is illegal.

The runtime only mirrors a few names: FrozenInstanceError, MISSING, KW_ONLY,
Field and InitVar. fields/is_dataclass/astuple/replace/make_dataclass need a
runtime field table or marker that the expansion does not emit, so they raise
an explicit NotImplementedError rather than silently returning wrong data.
"""


class FrozenInstanceError(AttributeError):
    """Exception CPython raises when a frozen dataclass field is assigned (frozen is not enforced here)."""


# Sentinels are unique string literals: the module constant table only exports
# literals/tuples/dicts, so a class-instance sentinel could not be read back
# through a from-import or a module attribute (it fails closed).
MISSING = "__pyadamas_dataclasses_MISSING__"
KW_ONLY = "__pyadamas_dataclasses_KW_ONLY__"


class Field:
    """Placeholder field descriptor; legal forms are consumed by the compile-time expansion."""

    name: str
    type: Any
    default: Any
    default_factory: Any

    def __init__(self) -> None:
        self.name = ""
        self.type = None
        self.default = MISSING
        self.default_factory = MISSING


class InitVar:
    """Placeholder InitVar marker (InitVar fields are rejected at compile time)."""

    pass


def dataclass(cls: unknown = None, **kwargs: object) -> unknown:
    """Identity decorator; the real expansion happens at compile time.

    The signature must accept CPython's keyword arguments (frozen/order/
    kw_only/...), otherwise loading the module interface reports "unexpected
    keyword argument 'frozen'" first and masks the more accurate "decorator
    option 'frozen' is not supported" raised by the expansion path. Option
    validity is decided by the type checker.
    """
    return cls


def field(*args, **kwargs) -> unknown:
    """field() descriptor: legal forms are expanded at compile time (default/default_factory).

    With the gate enabled the class-body initialiser is rewritten by the
    expansion and this function is never reached; it is only the fallback for a
    disabled gate or an illegal form (illegal forms already fail during the
    expansion).
    """
    raise NotImplementedError("dataclasses.field() is only supported inside a dataclass lang-gaps v2 expansion")


def asdict(obj: unknown) -> dict[str, unknown]:
    """asdict(instance): field dictionary of a @dataclass instance.

    Like @dataclass this is a compile-time expansion: the lowering stage builds
    the dict from the static field table of the argument's type (reusing the
    vars() path), so the runtime never reaches this function and the argument
    must have a statically known @dataclass type. Field values are moved as-is
    (no deep copy and no recursion into nested dataclasses); scalar and
    container field values match CPython's output.
    """
    raise NotImplementedError("dataclasses.asdict() is a compile-time expansion; the argument must have a statically known @dataclass type")


def astuple(obj: unknown) -> tuple:
    """astuple(instance): needs runtime field metadata, which the compiler does not emit."""
    raise NotImplementedError("dataclasses.astuple() requires runtime dataclass field metadata not emitted by the compiler")


def fields(class_or_instance: unknown) -> tuple:
    """fields(cls_or_obj): needs runtime field metadata, which the compiler does not emit."""
    raise NotImplementedError("dataclasses.fields() requires runtime dataclass field metadata not emitted by the compiler")


def is_dataclass(obj: unknown) -> bool:
    """is_dataclass(obj): no runtime marker is emitted, so this cannot be answered reliably."""
    raise NotImplementedError("dataclasses.is_dataclass() requires a runtime dataclass marker not emitted by the compiler")


def replace(obj: unknown, **changes: object) -> unknown:
    """replace(instance, **changes): needs a runtime field table and dynamic keyword construction."""
    raise NotImplementedError("dataclasses.replace() requires runtime dataclass field metadata not emitted by the compiler")


def make_dataclass(cls_name: str, fields: Any, **kwargs: object) -> unknown:
    """make_dataclass(...): needs runtime class creation; class layout is fixed at compile time."""
    raise NotImplementedError("dataclasses.make_dataclass() requires runtime class creation, which pyadamas does not model")

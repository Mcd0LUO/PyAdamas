"""The pyadamas subset of typing.

The annotation resolver recognizes the common typing names by name (List, Dict,
Tuple, Set, Optional, Union, Sequence, Iterable, Iterator, Mapping, Any and the
rest of TYPING_ALIASES in src/shared/type_rules.py): when one appears in a
function, variable or field annotation it maps straight to an internal type, so
annotated code does not need to import this module. It exists so that
`from typing import ...` compiles, and to provide the few value-level APIs:
type variables accepting CPython's constraint and keyword arguments, callable
ParamSpec/TypeVarTuple, a NewType returning an identity function (which also
passes str and other base types through), the dataclass_transform and
deprecated decorators, get_overloads/clear_overloads, no_type_check_decorator,
and assert_never, which raises AssertionError as in CPython.

Not covered, rather than silently computing the wrong answer:
- these names only serve annotations: Generic[T] bases, TypeVar constraints,
  NamedTuple, TypedDict and Protocol structural checks take no part in
  checking;
- cast() passes its argument through and TYPE_CHECKING is always False;
- value-level subscripts return meaningless values and exist only so that
  expressions such as cast(List[int], xs) compile;
- get_type_hints returns {}, get_args returns [], and get_origin returns 0,
  because type expression objects are not retained at run time; NewType returns
  an identity function instead of a CPython NewType instance; deprecated and
  dataclass_transform pass their argument through without emitting a warning;
- ParamSpec and TypeVarTuple return the placeholder 0 like TypeVar, and
  reveal_type prints its argument.
"""


class _SpecialForm:
    """Placeholder type expression: a value-level subscript returns 0."""

    def __getitem__(self, item: Any) -> int:
        return 0


# Names the annotation resolver special-cases by name. Value-level subscripts
# such as cast(List[int], xs) need a subscriptable object, so these are
# instances; the subscript result is meaningless and only keeps the expression
# compilable.
List = _SpecialForm()
Dict = _SpecialForm()
Set = _SpecialForm()
FrozenSet = _SpecialForm()
Tuple = _SpecialForm()
Optional = _SpecialForm()
Union = _SpecialForm()
Iterable = _SpecialForm()
Iterator = _SpecialForm()
Sequence = _SpecialForm()
MutableSequence = _SpecialForm()
Mapping = _SpecialForm()
MutableMapping = _SpecialForm()
Collection = _SpecialForm()
Container = _SpecialForm()
Reversible = _SpecialForm()
Callable = _SpecialForm()
Type = _SpecialForm()
Generator = _SpecialForm()
AsyncGenerator = _SpecialForm()
AsyncIterable = _SpecialForm()
AsyncIterator = _SpecialForm()
Awaitable = _SpecialForm()
Coroutine = _SpecialForm()
Deque = _SpecialForm()
Counter = _SpecialForm()
DefaultDict = _SpecialForm()
OrderedDict = _SpecialForm()
ChainMap = _SpecialForm()
KeysView = _SpecialForm()
ItemsView = _SpecialForm()
ValuesView = _SpecialForm()
Pattern = _SpecialForm()
Match = _SpecialForm()
IO = _SpecialForm()
TextIO = _SpecialForm()
BinaryIO = _SpecialForm()
Text = _SpecialForm()
Any = _SpecialForm()
Annotated = 0
AbstractSet = 0
MutableSet = 0
ContextManager = 0
AsyncContextManager = 0
MappingView = 0
ByteString = 0


# Names usually written bare in annotations (x: Final = 1). The annotation
# resolver has no special case for them and goes by the type of the symbol in
# scope: bound to a class or an instance they become a strict type check, bound
# to a plain int value they degrade to unknown (lenient). Hence the int
# placeholder.
Final = 0
ClassVar = 0
Literal = 0
TypeAlias = 0
NoReturn = 0
Never = 0
Required = 0
NotRequired = 0
Unpack = 0
AnyStr = 0
Hashable = 0
Sized = 0
SupportsInt = 0
Concatenate = 0
NamedTuple = 0
TypedDict = 0
Protocol = 0
Generic = 0
Self = 0
LiteralString = 0
TypeGuard = 0
TypeIs = 0

TYPE_CHECKING = False


def cast(ty: Any, v: Any) -> Any:
    """Pass the value through; the type only serves static checking."""
    return v


def TypeVar(name: str, *args: Any, bound: Any = None, covariant: bool = False,
            contravariant: bool = False, infer_variance: bool = False,
            default: Any = None) -> Any:
    """Type variable placeholder: returns 0.

    Constraint and variance keyword arguments are accepted and ignored.
    """
    return 0


def ParamSpec(name: str, *args: Any, bound: Any = None, covariant: bool = False,
              contravariant: bool = False, infer_variance: bool = False,
              default: Any = None) -> Any:
    """ParamSpec placeholder: returns 0."""
    return 0


def TypeVarTuple(name: str, *args: Any, default: Any = None) -> Any:
    """TypeVarTuple placeholder: returns 0."""
    return 0


def _identity(x: Any) -> Any:
    return x


def NewType(name: str, tp: Any) -> Any:
    """Return an identity callable.

    The argument passes through for int, str and any other base type.
    """
    return _identity


class _TypeAlias:
    name: str
    value: Any

    def __init__(self, name: str, value: Any) -> None:
        self.name = name
        self.value = value


def TypeAliasType(name: str, value: Any) -> Any:
    """Return a placeholder alias object.

    CPython's runtime TypeAliasType value cannot be evaluated here.
    """
    return _TypeAlias(name, value)


def overload(f: Any) -> Any:
    # CPython returns an _overload_dummy function; the compiler consumes and
    # strips @overload during type checking, so returning f is enough here (no
    # runtime dummy is modelled).
    return f


def final(f: Any) -> Any:
    return f


def override(f: Any) -> Any:
    return f


def runtime_checkable(f: Any) -> Any:
    return f


def no_type_check(f: Any) -> Any:
    return f


def no_type_check_decorator(decorator: Any) -> Any:
    return decorator


def dataclass_transform(*args: Any, eq_default: bool = True,
                        order_default: bool = False,
                        kw_only_default: bool = False,
                        frozen_default: bool = False,
                        field_specifiers: Any = None) -> Any:
    """Placeholder for @dataclass_transform, called or bare.

    Returns an identity decorator.
    """
    if len(args) > 0:
        return args[0]

    def _decorator(obj: Any) -> Any:
        return obj

    return _decorator


def deprecated(message: str, category: Any = None, stacklevel: int = 1) -> Any:
    """Placeholder for @deprecated(...): returns an identity decorator.

    No warning is emitted.
    """

    def _decorator(obj: Any) -> Any:
        return obj

    return _decorator


def get_overloads(func: Any) -> list:
    return []


def clear_overloads() -> None:
    pass


def get_type_hints(obj: Any) -> dict:
    return {}


def get_args(t: Any) -> list:
    return []


def get_origin(t: Any) -> int:
    return 0


def assert_type(v: Any, t: Any) -> Any:
    return v


def assert_never(x: Any) -> int:
    raise AssertionError("Expected code to be unreachable, but got: " + repr(x))


def reveal_type(x: Any) -> None:
    print(x)

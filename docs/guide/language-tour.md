# Language Tour

PyAdamas keeps Python's syntax and adds static types and native compilation.
This tour covers the most common features; the complete rules are in the
[language reference](../reference/language.md).

## Variables and types

Types are checked at compile time. Local variables infer their type from the
initializer; parameters and fields are usually annotated.

```python
count = 0                # inferred int
ratio: float = 1.5       # annotated float
names: list[str] = ["a", "b"]
table: dict[str, int] = {"a": 1}
```

Plain `int` and `float` are fixed-width machine scalars (`int64` wraps on
overflow). Use `big` for arbitrary-precision integers and `complex` for complex
numbers.

## Functions and closures

```python
def add(a: int, b: int) -> int:
    return a + b


def make_adder(base: int):
    def adder(x: int) -> int:
        return base + x
    return adder


print(add(2, 3), make_adder(10)(5))
```

Functions support default values, `*args`, `**kwargs`, keyword-only parameters,
and nested closures. Function values can be stored in variables and passed as
arguments when their type is known.

## Classes

```python
class Shape:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def area(self) -> float:
        return 0.0


class Circle(Shape):
    radius: float

    def __init__(self, radius: float) -> None:
        super().__init__("circle")
        self.radius = radius

    def area(self) -> float:
        return 3.141592653589793 * self.radius * self.radius


s = Shape("rect")
c = Circle(2.0)
print(s.name, c.area())
```

Classes support single and multiple inheritance, `super()`, class attributes,
methods, `@property`, `@classmethod`, `@staticmethod`, `__repr__` and other
special methods, and dataclass-style `@dataclass` declarations.

## Control flow and pattern matching

```python
def describe(x: int) -> str:
    if x < 0:
        return "negative"
    elif x == 0:
        return "zero"
    return "positive"


def classify(value: object) -> str:
    match value:
        case 0:
            return "zero"
        case int() as n if n > 0:
            return "positive int"
        case [first, *rest]:
            return "list"
        case {"kind": kind}:
            return "mapping"
        case _:
            return "other"
```

`for`, `while`, `break`, `continue`, `if`/`elif`/`else`, and `match`/`case`
with literals, sequences, mappings, class patterns, guards, and `as` bindings
are supported.

## Collections and comprehensions

```python
xs: list[int] = [1, 2, 3, 4]
ys = [x * x for x in xs if x % 2 == 0]
pairs = {k: v for k, v in [("a", 1), ("b", 2)]}
unique = {x for x in xs}
print(xs[1:3], ys, pairs, unique)
```

Lists, tuples, dicts, and sets support literals, indexing, slicing, iteration,
and common methods. Static container types carry element types (for example
`list[int]`), while dynamic containers use `unknown` element types and are
checked at runtime where they cross static boundaries.

## Exceptions and `with`

```python
def parse(s: str) -> int:
    try:
        return int(s)
    except ValueError as exc:
        print("bad input:", exc)
        return -1
    finally:
        pass


with open("data.txt", "r") as f:
    text = f.read()
```

`raise`, `try`/`except`/`else`/`finally`, `with` statements, and `assert` are
supported. On Linux (`x86_64-sysv`) exceptions use zero-cost table-driven
unwinding; see [exceptions design](../design/exceptions.md).

## Generators and async

```python
def countdown(n: int):
    while n > 0:
        yield n
        n -= 1


async def compute() -> int:
    return 42


async def main() -> None:
    print(await compute())


for value in countdown(3):
    print(value)
```

Generators support `yield`, `yield from`, `send`, `throw`, and `close`.
`async def`, `await`, `async for`, and `async with` are supported, including
module-level coroutine orchestration.

## Modules and imports

```python
import math
from math import sqrt

import mypackage.util as util
from .helpers import normalize
```

The compiler resolves imports at compile time: local `.py` files, packages with
`__init__.py`, relative imports, and the bundled standard library. See
[Standard library](stdlib.md) for available modules and
[Packages](packages.md) for third-party dependencies.

## C interop

PyAdamas can call C libraries directly without hand-written wrappers for every
function:

```python
cimport libc
from cdecl import c_int, c_char_p

# Bindings declared in .cpya files use cimport; cdecl names C types and
# calling conventions.
```

Existing `.cpya` binding files and `struct` layouts let code call system
libraries and pass data across the C ABI. See the language reference for
`cimport`/`cdecl` and `struct` details.

## Differences from CPython

PyAdamas is intentionally not a drop-in CPython runtime:

- Variables and fields have fixed types once inferred.
- `int` and `float` are fixed-width by default; use `big` when needed.
- Strings are UTF-8 backed with code-point indexing and `len()`.
- `eval`/`exec` and runtime mutation of class layouts are not supported.

See [CPython compatibility](../reference/compatibility.md) for the complete
list.

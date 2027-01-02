# PyAdamas Language Reference

PyAdamas borrows Python's syntactic shell but is not an implementation of CPython: its semantics are redefined to fit static typing and do not aim for behavioral parity. This reference states what can be written, what it means, and what is rejected.

For the concrete list of differences from CPython, see [compatibility.md](compatibility.md); for a guided walkthrough, see [language-tour.md](../guide/language-tour.md). Cross-cutting contracts live in their own documents: type narrowing in [type-narrowing.md](type-narrowing.md), container boundaries in [container-boundary.md](container-boundary.md), dynamic value representation in [dynamic-representation.md](dynamic-representation.md), exception handling in [exceptions.md](../design/exceptions.md), the compiler pipeline in [architecture.md](../design/architecture.md), and the runtime in [runtime.md](../design/runtime.md).

## Lexical structure

| Item | Rule |
|---|---|
| Newlines | `\r\n` / `\r` are normalized to `\n` at the entry point, so CRLF files get correct columns and string contents |
| Indentation | Mixing spaces and tabs expands tabs at tabstop=8; an indentation stack mismatch reports an `IndentationError`-style error |
| Line continuation | Implicit inside brackets; explicit with a trailing `\` |
| Comments | `#` to end of line; comments such as `# type: ignore` receive no special treatment |
| Numbers | Decimal / `0x` / `0o` / `0b`, with `_` separators allowed; floats accept `.5`, `5.`, and exponents; a `j` suffix is a complex literal |
| Strings | Single, double, and triple quotes; prefixes `r` `b` `f` `rb` `br` `rf` `fr` in any combination; a `t` prefix (optionally with `r`) is a t-string whose result type is `Template` (see "t-strings"). Adjacent literals concatenate automatically (`str` / f-string / `bytes` each form their own group; `bytes` cannot be mixed with `str`) |
| f-strings | Parsed per PEP 701: nested same-quote strings, self-documenting `f"{x=}"`, and `{}` inside a spec all work; format specs support fill/align/sign/`0`/width/precision, types `d,b,o,x,X,f,e,E,g,G,%`, and `!s/!r/!a` |

The lexer rejects Python 2 spellings that have no semantic counterpart (such as `0x1L`). Decimal literals beyond int64 are not rejected unconditionally: values beyond `u64` are inferred as `big` (`print(123456789012345678901234567890)` works), and values in the i64..u64 range are consumed only in a `u64` or `big` context; in any other default `int` context they still report `integer literal too large for int64`. Radix-prefixed literals (`0x`/`0o`/`0b`) follow the same rule: values beyond `u64` are inferred as `big`, and i64..u64 values are only consumed in a `u64`/`big` context. (`bytes` literals are supported; at runtime they reuse the `str` representation.)

`\N{NAME}` is special-cased: the lexer consumes it whole (otherwise `{` would be taken as an f-string replacement field) but does not consult the Unicode name table, so the literal text is preserved in the string.

## Syntax subset

### Statements

| Category | Supported |
|---|---|
| Simple statements | expression statements, assignment (including chained and unpacking), augmented assignment, annotated assignment, `pass`, `return`, `break`, `continue`, `raise`, `assert`, `global`, `import` / `from ... import` |
| Compound statements | `if` / `elif` / `else`, `while` (with `else`), `for` / `async for` (with `else`), `def` / `async def` (default parameters, `*`, `/`, keyword-only parameters, `*args` / `**kwargs`, decorators, generators/coroutines/async generators), `class` (multiple inheritance, C3 MRO, methods and fields), `with` / `async with` (multiple items, `as`), `try` / `except` / `else` / `finally` |
| Parseable but not generated | soft-keyword forms other than `match` |

When the `assert` condition is false, `AssertionError` is raised with the second argument as the message; without a message the message is `assertion failed`.

### Expressions

Supported: constants, names, binary/unary operations, boolean short-circuit, chained comparisons, conditional expressions, calls (positional + keyword + `*` / `**` expansion), subscripts (read and write), slices (read and assignment), list/tuple/dict/set literals, list/set/dict comprehensions (including `async for`), generator expressions (lazy), `in` / `not in`, f-strings, t-strings, `lambda`, the walrus operator, `range()`, `yield`, `yield from`, `await`, attribute reads and writes on user classes, and method calls on user classes.

Attribute access on builtin types is a method whitelist (see "Container methods", "String methods", and similar). Spellings outside the whitelist have no code generation: most report "no such attribute" during `check`; a few numeric attributes that `check` recognizes (such as `int.real` / `int.imag` / `int.numerator`) only report `attribute access is only supported as a method call` during `build`.

## Type system

### Representations

| Type | Description |
|---|---|
| `int` | 64-bit signed; overflow wraps (never promotes to arbitrary precision); `i64` is an alias |
| `big` | arbitrary-precision integer (heap object, no wraparound); decimal literals beyond `int` / `u64` range are inferred as `big` (see "Lexical structure") |
| `i8` / `i16` / `i32` / `u8` / `u16` / `u32` / `u64` | fixed-width integers (`i64` above); C aliases `char` / `short` / `long` / `uchar` / `ushort` / `uint` / `ulong`; mixed arithmetic with `int` promotes C-style (see "Integer width, overflow, and bitwise operations"); writing back to a fixed-width variable needs an explicit `cast_*` |
| `float` | IEEE double precision |
| `bool` | subtype of `int`, represented as 0/1 on the machine |
| `str` | immutable UTF-8 string; code-point length is cached, `len` is O(1) |
| `bytes` | immutable byte string; shares the runtime structure with `str`; length / indexing / slicing / methods operate on bytes (see "bytes") |
| `list[T]` | dynamic array with 8-byte element slots |
| `range[int]` | lazy sequence: stores only bounds and computes elements on demand (`range(10**9)` allocates no memory) |
| `tuple[...]` | fixed-length tuple; `tuple[T, ...]` is variable-length |
| `None` | single-valued type |
| `Optional[T]` / `T \| None` | nullable |
| `func(...) -> T` | function value |
| `generator[T]` | generator object; `for` / `next` produce `T`; `send` takes `unknown` (when written as `generator[Y, S, R]`, values are checked against `S`); has `throw(exc)` / `close()` |
| `coroutine[T]` | coroutine object; `await` / `asyncio.run` yields `T` |
| `task[T]` | task scheduled by `asyncio.create_task`; `await` yields `T`; has `done()` / `cancel()` |
| `asyncgen[T]` | async generator from `async def` + `yield`; consumed with `async for` or `asend` / `athrow` / `__anext__` / `aclose` |
| `future[T]` | `asyncio.Future`; can be awaited by several awaiters; after `set_result` it can be awaited or queried with `result` |
| `file` | file object returned by `open()` / a file descriptor (see "Files"); encoded as `unknown` across module interfaces |
| class name | class instance; field layout and vtable are fixed at compile time |
| struct name | `struct` value type; fields laid out by C rules; assignment, argument passing, and return all copy |
| `set[T]` / `dict[K, V]` | heap hash tables; `set` reuses `dict` (values always 0); insertion order is preserved |
| `unknown` | placeholder for failed inference; every check passes |

### Annotation rules

- **Function signatures must be annotated** (parameters and return type). Otherwise parameters inside `def` are `unknown` and call sites perform no checks. `unknown` values are passed as integers: mixed arithmetic with `float` such as `n * 1.1` or `n / 2` still computes as `float` (the unknown side gets an `int`->`double` conversion), but passing a float argument to an unannotated parameter is still unsupported.
- `float` elements inside `unknown` containers have a known representation limitation (a static container containing `float` passed to `list[unknown]` / `dict[str, unknown]` / `unknown` prints as double bit-pattern integers). For the symptom, root cause, and workarounds, see the `list[unknown]` / `dict[str, unknown]` float-element section in [compatibility.md](compatibility.md).
- Identity, equality, conversion, and container boundaries of dynamic values (`object`/`unknown`) are recorded in [dynamic-representation.md](dynamic-representation.md): in the dynamic domain `None` uses a process-wide immutable `JSONNULL` singleton box and `True`/`False` use `JSONBOOL` singleton boxes, while integers (including `0`/`1`) stay raw machine words; the static-to-dynamic boundary is boxed and unboxed by lowering. `int | None` also represents `None` with the `pa_dyn_none()` singleton box and integers as a raw `i64` (in normal builds; `--mode=canonical` keeps the legacy `0`-null shape); `Optional[bool]` and `Optional[float]` use the corresponding boxes in the same 8-byte slots. Rebuild dependent modules when changing representation.
- Local and module variables may optionally be annotated.
- Annotations are constraints: `x: int = "s"` is an error; so is `x: int = 1` followed by `x = "s"` (an annotated variable's type is fixed, which is what lets the backend pick i64/f64 slots).
- Assigning `None` to an annotated variable means "clear"; it is not an error and does not narrow the type to `None`.
- String annotations (forward references like `"Node"`) are re-parsed by the parser; nesting deeper than 8 levels degrades to `unknown`.

### Inference rules

Without annotations, types are inferred from use, following the principle "prefer missing an error to a false positive":

| Situation | Handling |
|---|---|
| `x = None` placeholder | keeps the existing type, does not narrow |
| `x = 1` then `x = "s"` | take the common upper bound; if none exists, the type becomes `unknown` and later checks pass |
| assignments in `if/elif/else` branches | each branch starts from the same point; the upper bound is taken at the join |
| variables modified in a `try` body | seen in `except` as the upper bound of the entry type |
| `if x is None: return` | afterwards `x` narrows to non-None (`is not None` narrows in both directions); supported patterns are listed in [type-narrowing.md](type-narrowing.md) |
| open containers (inferred from literals) | incompatible elements widen to `unknown`; annotated containers (`x: list[int]`) report errors |

### Implicit conversions

Only one numeric conversion exists: **int -> float**, applied at assignment, argument passing, return, and list/tuple literal construction.

```python
x: float = 1        # 1 becomes 1.0
def f(a: float) -> float: ...
f(2)                # 2 becomes 2.0
```

The reverse (float -> int) never happens implicitly; write `int(x)`.

Comparison and lookup are not assignments. A mixed `int`/`float` comparison
uses the original values, including beyond 2⁵³. For example,
`9007199254740993 > 9007199254740992.0` is true, and `1.5 in {1}` is false.
A `dict` read with an inexact numeric probe misses instead of rounding or
truncating the probe: `get` returns its default and ordinary subscripting
raises `KeyError`. NaN is unordered, so none of `<`, `<=`, `>`, `>=` or `==`
holds for a scalar NaN. An explicit conversion or earlier conversion into
typed storage can still round a value before it is compared.

List aliases do not perform per-element numeric promotion. `list[float]` can be read and written through `list[object]`, and the underlying storage still holds floats. Slice assignment and `extend` with a list source convert all new elements between float and dynamic representations first, and keep the original list if conversion fails. The same two bulk operations check elements first when writing a dynamic list into an annotated integer list; a float box cannot be stored as an integer. Conversely, a `list[object]` cannot be declared as `list[float]` directly; explicit per-element conversion is required. A `list[int]` also cannot be passed directly to an explicitly `list[object]` parameter as a mutable alias. This also applies to integer rows shared inside nested lists: `[row]` only creates the new outer list and does not copy `row`. The inferred type of a bare `list` differs from explicit `list[object]`. Nested annotations such as `list[list]` are refined only when a direct call site provides a consistent concrete type. When several element types share one dynamic parameter, a new boolean list literal is boxed according to the target representation; an existing `list[bool]` is not rewritten in place.

Dictionary `update`, `|=`, `|` and `{**d}` merge according to the target key and value types. Integer values written into a float dictionary are converted to floats item by item; float, bool, and `None` values written into an `object` value domain use the dynamic representation. Merging copies only the outer entries and does not deep-copy nested containers. Keys or values that cannot be converted safely are rejected at compile time. When an explicit keyword and a `**` expansion of `update` collide, `TypeError` is raised and positional arguments are not written first. Dictionary construction and comprehensions convert values to the explicit target; a heterogeneous scalar default for `get` and `pop` is not written into the dictionary, while a `setdefault` default must match the value domain.

Set methods may first convert a supported iterable to a set. Set comparisons preserve the numeric domains of the operands. Set-producing binary operations between integer and float sets promote to the float domain first; in-place operations keep the receiver's representation. Conversion between dynamic and float sets completes in a temporary set, leaving the target unmodified on failure. Fixed heterogeneous tuples are boxed by position in direct iteration, comprehensions, and dynamic subscript reads, with nested objects keeping their original references. Unpacking a list or dynamic sequence checks the length first and raises `ValueError` before assignment on mismatch. `iter`, `list`, `enumerate`, and `zip` also read fixed heterogeneous tuples positionally. In cross-module function calls, inherited method calls, and function-value calls, integer values of numeric-key dictionaries can be promoted item by item to float values; the promoted dictionary is stored separately from its source.

The container rules above are summarized here; the full contract is in [container-boundary.md](container-boundary.md).

Note the visible difference this creates: `x: float = 1; print(x)` prints `1.0`, whereas CPython prints `1`, because the value is genuinely converted to a double and is not boxed.

## Evaluation semantics

### Truthiness

Truthiness for `if` / `while` / `and` / `or` / `not`:

| Value | Truth |
|---|---|
| `None` | false |
| `0` / `0.0` / `False` | false |
| empty string / empty list / empty tuple (`len == 0`) | false |
| everything else | true |
| `NaN` | **true** (same as Python) |

### Arithmetic

| Operator | Semantics |
|---|---|
| `+ - *` | integer wraparound; IEEE for floats |
| `/` | **always returns float**, converting both operands first when they are integers |
| `//` | floor division (not truncation toward zero): `-7 // 3 == -3` |
| `%` | result has the sign of the divisor: `-7 % 3 == 2`; likewise for floats, `-0.0 % 3.0 == 0.0` |
| `**` | integer base and exponent use integer power; **a negative exponent returns 0** (CPython returns a float) |
| `& \| ^ ~ << >>` | int64 bitwise operations; **shift counts are taken modulo 64** (`1 << 70 == 64`; CPython is arbitrary precision) |

Integer `//` / `%`, `INT64_MIN / -1`, float `//` / `%` and `0.0 ** -1.0` are checked ahead of time and raise `ZeroDivisionError` rather than turning into a `#DE` signal. Float true division `/` deliberately follows IEEE 754: division by zero produces `inf` / `-inf` / `nan` and does **not** raise `ZeroDivisionError` (see [compatibility.md](compatibility.md)).

`*` between `str` / `list` / `tuple` and `int` is sequence repetition (either order: `"ab" * 3`, `3 * [0]`); a negative count yields an empty sequence; the result is allocated and copied once rather than built by repeated concatenation.

#### Integer width, overflow, and bitwise operations

`int` is **signed 64-bit** (not Python's arbitrary precision). This determines three things:

- `>>` is an **arithmetic** shift: `-8 >> 1 == -4` (C signed shift), not a logical shift;
- overflow **wraps** instead of raising: `2**63 - 1 + 1` yields `INT64_MIN`;
- shift counts are taken modulo 64 (see the table above).

There are two ways to do unsigned bit operations (CRC32, varint, bit packing, and similar):

**A. Use fixed-width unsigned types** (recommended; semantics map directly to C `uint32_t`/`uint64_t`):

```python
b: u32 = 4294967295
b = cast_u32(b + 1)      # 0 (wraps at 32 bits)
c: u64 = 18446744073709551615
c = cast_u64(c + 1)      # 0
d: u32 = 2147483648
print(d >> 1)            # 1073741824 (u32 shifts are logical)
print(cast_u32(-1))      # 4294967295
```

Note that mixed arithmetic between a fixed-width type and `int` promotes to `int` first, and writing back to a fixed-width variable requires an explicit `cast_u32(...)`; this is deliberate: no implicit truncation, so high bits are never silently dropped.

**B. Keep `int` and constrain width with a mask** (least effort when porting C code):

```python
MASK32: int = 0xFFFFFFFF
crc: int = (crc >> 1) & MASK32   # arithmetic shift then mask: equivalent to a logical shift
```

Both are valid; A carries more type information (width participates in type checking), while B maps line for line to C. Regression coverage: `tests/run/bitops_width.py` (u32/u64 wraparound, unsigned right shift, `cast_u32(-1)`, i64 arithmetic right shift).

### Comparisons

- `int` and `float` compare freely (promote first, then compare).
- `str` compares by byte order; UTF-8 byte order matches code-point order, so results agree with Python.
- `==` on `str` compares byte by byte; on `list` / `tuple` / `dict` / `set` it is an **element-wise comparison** - element types are known at compile time, so the comparison method follows (integers as integers, strings as bytes, floats by IEEE). `dict` comparison is order-independent. `list` and `tuple` are different types and never equal to each other (same runtime representation, but static types distinguish them). Homogeneous nested containers compare layer by layer: the compiler emits an "element comparison chain" as a constant string and the runtime recurses along it; heterogeneous containers fall back to pointer comparison.
- In float comparisons, `NaN` makes `<` `<=` `>` `>=` `==` all false and `!=` true.

### Strings

Immutable, stored internally as **UTF-8 bytes**, exposed **by code point**: `len("αβ") == 2`; indexing, slicing, iteration, methods, and format widths all count code points. `len` is still O(1) (the code-point count is cached at offset 0 of the object header, and literals are precomputed at compile time). Byte length is available through the builtin `len_bytes(s)` (O(1)); the standard spelling `len(s.encode())` is equivalent (O(n) copy).

Indexing accepts negative indices and panics out of bounds. `+` allocates a new object. Slicing `s[a:b:c]` works by code point; `bytes` slicing works by byte. Case conversion and character classes for non-ASCII still cover ASCII only (see [compatibility.md](compatibility.md)). `splitlines([keepends])` accepts a truth-valued positional or `keepends=` argument; `str` splits at `\n`, `\r`, `\r\n`, `\v`, `\f`, `\x1c`-`\x1e`, `\x85`, `\u2028` and `\u2029`, dropping the terminator unless `keepends` is true. `repr` escapes C0, DEL and C1 controls as `\xNN` and U+2028/U+2029 as `\uXXXX`.

### bytes

`bytes` literals (`b"..."` / `b'...'` / `rb"..."` / `br"..."`) share the same runtime struct as `str` (`PyAdamasStr`), but **length, indexing, slicing, and methods all operate on bytes**, selected by the static type during lowering. `len`, indexing, slicing, `+`, `in`, and comparison work on bytes; `encode()` / `decode()` are real conversions (zero copy for pure ASCII, one copy for non-ASCII). `b"\xff"` and `b"\377"` are both the raw byte; `\xNN` in `str` instead encodes U+00NN as UTF-8.

`b.decode([encoding[, errors]])` and `s.encode([encoding[, errors]])` support `utf-8` (the default when omitted), `ascii`, `latin-1`, and common aliases (`utf8`, `us-ascii`, `iso-8859-1`, etc.; encoding names ignore case and `-`/`_`/spaces), and `errors` supports `strict` (default), `replace`, `ignore`. Unsupported encoding names raise `LookupError` (`unknown encoding: ...`; `decode()` of an empty `bytes` returns `""` without looking up the name, as in CPython). Only those three `errors` handlers are implemented; other names follow CPython's lazy rule and raise `LookupError` (`unknown error handler name '...'`) only when an encoding or decoding error actually occurs. Positional and keyword arguments are evaluated exactly once each in source order before argument binding and type checking (too many arguments, duplicate binding, or a non-`str` `encoding`/`errors` raise `TypeError`).

Adjacent `bytes` literals concatenate implicitly (`b"a" b"b"` -> `b"ab"`), but cannot be mixed with `str`: `b"a" "b"` reports `cannot mix bytes and nonbytes literals` (the same message as CPython).

Supported methods: `upper` / `lower` / `strip` / `lstrip` / `rstrip` / `replace` (with an optional third argument limiting replacements) / `find` / `rfind` / `count` / `split` / `splitlines` / `startswith` / `endswith` / `join`. Behavior at the byte level is identical to `str`, except results are typed `bytes`: `split` and `splitlines` return `list[bytes]`, and `join` requires a `list[bytes]`. `bytes.splitlines([keepends])` splits only on `\r`, `\n` and `\r\n`; other bytes, including UTF-8 line-separator encodings, remain data. Empty `bytes` is falsy, and `list[bytes]` equality compares byte content rather than object identity.

`for c in b"..."` iterates byte by byte, producing `int` elements in 0..255 (internally converted to `list[int]`); list/set/dict comprehensions work the same way. `list()` / `tuple()` / `sum()` / `min()` / `max()` / `any()` / `all()` / `sorted()` / `enumerate()` also accept `bytes` and treat elements as int. printf-style `%` formatting is also supported:

```python
b"%d-%s" % (7, b"x")     # b'7-x'
b"%05d" % 42             # b'00042'
```

`%` supports `d/i/u/x/X/o/f/F/e/E/g/G/s/r/c`, `%%`, the `-`/`0`/`+`/space flags, width, and precision; it does not support `#` prefixes, mapping keys (`%(name)s`), or a list as a multi-argument tuple. `bytes` annotations (`x: bytes`) and cross-module function signatures preserve the `bytes` type instead of degrading to `unknown`.

`bytes(...)` converts a `list[int]` to a byte string (elements must be in 0..255, otherwise `ValueError`), `bytes(n)` produces `n` zero bytes (`n < 0` raises `ValueError`), `bytes()` is the empty byte string, and a `bytes` argument is returned as-is. The reverse direction uses `list(b)`.

### t-strings

A t-string (`t"..."`, optionally with `r`) has the same syntax as an f-string, but the result is a **structured template** rather than an assembled string:

```python
name = "world"
t = t"Hello {name}!"

t.strings                              # ['Hello ', '!']     static fragments (interpolations + 1)
len(t.interpolations)                  # 1
i = t.interpolations[0]
i.value                                # 'world'   evaluated value
i.expression                           # 'name'    source text
i.conversion                           # 'r' / 's' / 'a' / ''
i.format_spec                          # '' or '>10'
t.values                               # ['world']  values only
type(t)                                # <class 'Template'>
```

The purpose is to let downstream libraries (SQL drivers, HTML escaping, logging) receive the structure instead of a finished string, enabling parameterization and escaping.

Two simplifications relative to CPython: `strings`/`interpolations`/`values` are **lists** (CPython uses tuples), and `repr` is `Template(strings=N, interpolations=M)`. Iteration, `''.join(...)`, and similar uses are unaffected.

### Lists

`list[T]` is a dynamic array; `append` is amortized O(1); indexing accepts negative indices and panics out of bounds. The element type of a list literal is the upper bound of all elements (`[1, 2.5]` is `list[float]`, with integer elements converted to double at construction).

`l[i] = v` is supported; slice reads `l[a:b:c]` return a new list and take over the element references; slice assignment `l[i:j] = ...` is supported (details in "Slicing").

### Slicing

`str` / `list` / `tuple` support slice reads `x[a:b:c]`:

- missing bounds, negative bounds, and positive/negative steps are normalized at runtime following Python semantics;
- the result is always a new object (a new byte string for `str`, a new list for `list`/`tuple`); list slices retain elements according to their heap class;
- `step == 0` panics at runtime; out-of-range bounds are clamped to the valid range;
- **slice assignment** `l[a:b:c] = value` is supported for lists: with `step == 1` it can change the length (replace / insert / delete); extended slices require the right-hand side length to match the slice length, otherwise they panic; the right-hand side may be a list or tuple, or a `str` (split into a character list by code point);
- `del l[a:b]` supports `step=1` deletion; extended-slice deletion (`step != 1`) still reports `ValueError`. Slice assignment on tuples is still unsupported.

### Comprehensions

List / set / dict comprehensions and generator expressions are supported: multiple `for` clauses, an `if` filter per `for`, nested comprehensions, and `range()` as an iteration source.

```python
sq = [x * x for x in range(5)]
ev = [x for x in xs if x % 2 == 0]
pairs = [(x, y) for x in [1, 2] for y in [3, 4]]
index = {k: len(k) for k in ["a", "bb"]}
mods = {x % 3 for x in range(10)}
```

Comprehensions have their own variable scope: loop variables do not overwrite outer variables of the same name.

A generator expression `(elt for x in xs)` is **lazy**: desugaring expands it into a synthetic generator function plus one call; the outermost iteration source is evaluated at creation time (Python semantics), and the rest runs on `next()`. `sum` / `min` / `max` / `any` / `all` consume it directly as a stream (`any`/`all` stop on the first hit); `list` / `tuple` / `set` / `sorted` / `enumerate` / `zip` / `str.join` drain it into a list; `for` loops pull element by element. A generator expression can be consumed only once.

When the source is `range(...)`, the expression is lazy as well: desugaring passes the bounds into the synthetic generator function, which yields with a counting loop, so `(x for x in range(10**9))` builds no intermediate list and the first `next()` yields 0. `range` itself is a lazy object (type `range[int]`, storing only bounds): `range(10**9)` occupies a few dozen bytes, and `len` / subscript / `in` / comprehensions do not materialize it; only operations that need a real list, such as `list(r)` / `tuple(r)`, materialize. See [compatibility.md](compatibility.md) for the deliberate semantic differences.

```python
total = sum(x * x for x in range(1000))     # no intermediate list
first = next(x for x in xs if x > 0)
```

Restrictions: a generator expression inside a class body is still constructed eagerly as a list (class bodies support only simple values); a comprehension cannot contain a generator expression that references the comprehension's loop variable (the synthetic function is hoisted before the statement, when the loop variable does not exist yet). An asynchronous generator expression (`(x async for ...)`) desugars into an async generator function and may appear in any expression position.

A comprehension containing `async for` can only be used inside `async def`; synchronous and asynchronous clauses may be mixed; it may only be the root expression of a statement, an assignment, or `return` (suspension clears the temporary values of the current expression), and the element expression must not contain `await`. When a `lambda` appears in a comprehension, desugaring rewrites the comprehension into "generator expression + `list()` / `set()` / `dict()`": loop variables become locals of the synthetic generator function, closure capture takes the normal path, and semantics match CPython (all lambdas share the value at loop end). Comprehensions without lambdas are still compiled by in-place expansion. The walrus operator inside a comprehension still cannot write back to an outer scope.

### Functions

Functions are first-class values: they can be passed as arguments, returned, and stored in lists.

Function parameters and variables can be annotated with `Callable[[P...], R]` (the same annotation set as the C boundary syntax): when passed across modules they are called indirectly through the static signature instead of going through Any boxing. The equivalent arrow form is `func(P...) -> R` (`fn(...) -> R` also works), and it nests: `fs: list[func(int) -> int]`. Lambdas **infer parameter types from the expected type** in four contexts: argument position, annotated initializer, `return lambda ...` (function return annotation), and container literals (`list[func(int) -> int] = [lambda x: ...]`): `f: Callable[[int], int] = lambda x: x + 1` and `apply(lambda x: x * 2, 5)` both compile with an `int` parameter. Class fields can also be annotated as function values (`cb: Callable[[int], int]`); in a method, `self.cb = lambda x: x + 1` is inferred from the field annotation, and `self.cb(n)` goes through ordinary function-value indirect call (not method lookup). This inference **also applies to imported functions and imported class methods** (`from lib import apply; apply(lambda x: x + 1, 3)`): during type checking, unannotated synthetic lambdas are deferred to the call site and parameter types are inferred from the callee's signature before checking. In a measured workload of 100,000 cross-module float callbacks (single segment, including ~10 ms process startup), the `Callable` version takes 12-14 ms and the `f: Any` version about 24 ms. Default parameters **must be literal constants** (inlined at the call site because the signature is known at compile time). Recursion is supported directly.

**Closures** are supported: an inner function can read local variables of an outer function; writing back to an outer variable requires `nonlocal`. Capture has **reference** semantics: multiple closures created within the same outer call share one variable, and later assignments in the outer function are visible to the closures; different outer calls do not affect each other.

```python
def make_counter():
    n: int = 0
    def inc() -> int:
        nonlocal n
        n = n + 1
        return n
    return inc

f = make_counter()
g = make_counter()
print(f(), f(), g())    # 1 2 1
```

Internally, a captured variable becomes a single-element `list[T]` (a cell), and the closure object holds a pointer to the cell. A nested function that references its own name is treated as recursive and uses the current closure as the function value.

`lambda` is supported: it desugars into a synthetic nested `def` placed before the statement, so capture, default parameters, and reference-counting rules are identical to ordinary functions. Lambda parameters cannot carry annotations; lambdas as default field values in a class body are not supported yet.

`*args` / `**kwargs` are supported: in the IR the parameters are `list[T]` and `dict[str, V]` respectively (in Python `*args` is a tuple; here the two have the same representation). Call sites pack the extra arguments into a container. Forwarding forms such as `f(1, *lst)`, `f(*t)`, `f(**d)`, and `def wrapper(*args, **kw): inner(*args, **kw)` all work. Restrictions:

- `*` before fixed parameters cannot be expanded dynamically (the argument count must be known at compile time); the exception is when the right-hand side is a fixed-length tuple, which expands statically;
- calls through a function value of type `unknown` cannot use `*` / `**` (there is no runtime signature information for binding);
- through unknown function values or dynamic method calls, list arguments are not converted element-wise at the call site; the target function entry only performs coarse runtime validation for statically concrete list parameters. A definite conflict (for example a `list[int]` passed to a parameter annotated `list[float]`) raises `TypeError`, while identical representations continue to share the alias. Mixed / untyped / open lists, bare `list`, unknown or union elements, optional parameters, `dict`/`set`/`tuple`, and nested containers are outside validation; when automatic conversion or those containers are needed, use a statically visible function/method signature or a `Callable[...]` annotation;
- when a key in a `**mapping` collides with an explicit named parameter, CPython raises `TypeError`; here the explicit parameter wins silently and the key remains in `**kwargs`.

**Decorators**: function decorators `@d1` / `@d2` are applied bottom-up, equivalent to `f = d1(d2(f))`; a decorator must be a function value with a known signature. Wrapper functions must forward with fixed parameters matching the target (they cannot rely on `*args` forwarding to an unknown decoratee). Method decorators support `@staticmethod` (callable on instances and as `Class.method`, without passing self), `@property`, `@x.setter`, and `@x.deleter`; attribute access compiles to virtual calls on the getter/setter/deleter. `@classmethod` is also supported (in the entry module `cls` is statically bound to the defining class; non-entry modules and cross-module methods use a runtime class object, see "Class attributes and `@classmethod`" below). Custom method decorators are applied bottom-up at class creation and the result is stored as a class attribute; an instance call `obj.m(...)` passes `obj` as the first argument to the wrapper. The class receiver `C.m(obj, ...)` passes `self` explicitly per the wrapper's unbound signature; `super().m(...)` fetches the wrapper on the class declaring the method and fills in `self` automatically.

**Method values**: `obj.m` / `C.m` without parentheses yields a function value bound to the receiver, which can be stored in variables, put in containers, or passed as an argument, and then called as an ordinary function value. An ordinary method taken from an instance binds that instance (no `self` is passed at call time) and still dispatches through the object's vtable at runtime; static methods and class methods bind per their original semantics; decorated methods bind the instance and call the wrapper stored in the class attribute. On a class receiver only static/class method values are supported (take ordinary methods from an instance); method values for cross-module or dynamic classmethods are not supported yet. Taking a method value from an optional receiver performs a None check first. Decorators must return a function with a known signature; every dunder dispatched through `dunder_call` can be decorated (arithmetic/comparison/`__str__`/`__len__`/`__hash__`/`__iter__`/`__contains__`), as can construction (`__init__`), the `with` protocol (`__enter__`/`__exit__`), `async with` (`__aenter__`/`__aexit__`), and instance calls (`__call__`): a decorated implementation does not fill the vtable slot; call sites fetch the wrapper from the class attribute by name and pass the instance explicitly. The type of an `as` target or expression result is the wrapper's declared return type. Wrappers must use fixed parameters matching the target (no `*args` forwarding). Class decorators receive a runtime class object at the class definition point, and the return value continues as the class object for that class name; when a replacement class is returned, construction still uses the original class.

### enum / abc: compile-time class semantics

The standard library subsets `enum` and `abc` are implemented by the **compiler intercepting the `class` statement** (not by runtime metaclasses):

| Form | Semantics |
|---|---|
| `class Color(Enum): RED = 1` | member objects: `Color.RED.name` / `.value`; `Color(1)` looks up by value; `for c in Color` / `list(Color)`; members are singletons (`Color.RED is Color(1)`) |
| `@abstractmethod` method | marks the method abstract at compile time; a class with unimplemented abstract methods **fails on instantiation** (`cannot instantiate abstract class ...`), and becomes usable once a subclass implements them |

```python
from abc import ABC, abstractmethod
from enum import Enum

class Color(Enum):
    RED = 1
    GREEN = 2

class Shape(ABC):
    @abstractmethod
    def area(self) -> int:
        return 0

class Square(Shape):
    def area(self) -> int:
        return 1

print(Color.RED.name, Color.RED.value)   # RED 1
print(Color(2).name)                     # GREEN
print(len(list(Color)))                  # 2
Square()                                 # OK
```

Restrictions: `Enum` aliases (duplicate values), `auto()`, mixed int/str member values, `__members__`, custom `__init__`/`__new__`, and `metaclass=` are not supported. `IntEnum`/`IntFlag`/`StrEnum` keep int/str subclass semantics, and `Flag` keeps class-attribute constant semantics. `ABCMeta` cannot be used as a metaclass.

Mutually recursive nested closures form cell cycles; such cycles cannot be handled by reference counting and are reclaimed by the cycle collector described below.

### Generators

A function body containing `yield` becomes a generator function: calling it does not execute the body but returns `generator[T]`, where `T` is the upper bound of all yielded value types.

```python
def count(n: int):
    i = 0
    while i < n:
        yield i
        i += 1

for x in count(3):      # 0 1 2
    print(x)

g = count(2)
print(next(g), next(g)) # 0 1
```

Supported: `for` / `next()` / `.send(v)` / `.throw(exc)` / `.close()` / `.__next__()`. `next(it, default)` supports heterogeneous defaults (including custom `__next__` with a known return type). The default is evaluated once, and only a `StopIteration` from fetching the next item means exhaustion. The value sent by `send` becomes the value of `x` in `x = yield v` (`None` for a plain `next`); `throw` injects an exception at the current suspension point, which the generator's own `try` / `except` can catch. A generator function's `return` value is taken by an enclosing `yield from`; when iterated directly with `for` / `next()`, it is discarded (same as CPython).

In `x = yield v`, the static type of `x` defaults to `unknown`. When the function return annotation is `Generator[Y, S, R]` (no `typing` import needed; the bare names work): the type of a `yield` expression is `S`, `.send(v)` checks its argument against `S` and returns `Y`, and `R` is the type of the value `return`ed when the generator completes, which is also the type of a `yield from` expression delegating to that generator. When `R` is omitted it can be inferred from the body. `StopIteration.value` does not participate in type checking. With only `Generator[Y]`, `send` is unchecked. `AsyncGenerator` still accepts only one parameter.

```python
def g():
    try:
        x = yield 1
    except ValueError as e:
        print("caught", e)
    yield 2

it = g()
next(it)                 # 1
it.throw(ValueError("x"))  # caught x -> 2
```

If an exception injected by `throw` is not caught, the generator ends and the exception propagates to the caller; calling `throw` on an already finished generator raises directly in the caller, and on a generator that was never started it raises from the function entry (the body does not run). The argument may be an exception instance or an exception class: `throw(ValueError)` is equivalent to `throw(ValueError())`; the same applies to `athrow()`.

**`yield from`**: yields each value of the sub-iterator; when delegating to a generator, `send` values are forwarded to the sub-generator, and after the sub-generator finishes (or fails) the outer code continues. Generators, list / tuple / str / dict / set can be delegated to; other static types (`unknown`) are attempted via the generator protocol and raise `TypeError` on failure. When the outer generator is `close()`d, the reference to the sub-generator is released and its `finally` runs as usual. The expression value is the sub-generator's `return` value when delegating to a generator, and None when delegating to a sequence.

`throw()` is forwarded along the same path: when the outer generator is suspended in a delegation, the injected exception is handed to the sub-generator's `throw`; values the sub-generator yields after catching it are re-yielded by the outer generator; if the sub-generator ends, `yield from` takes its `return` value; if the sub-generator does not catch it, the exception propagates from the `yield from` into the outer generator (where the outer `try` can catch it). When delegating to a sequence, nothing is forwarded and the exception is raised directly at the outer suspension point. `GeneratorExit` is the exception: the sub-generator is closed first, then the original exception is re-raised at the delegation point. A value returned by the sub-generator while handling close does not become a normal `yield from` result.

```python
def inner():
    yield 1
    yield 2

def outer():
    yield from inner()
    yield from [3, 4]
```

**Cleanup across `yield`**: `yield` may appear inside `try` / `with` / `except` / `finally` bodies; active handler records are detached on suspension and re-attached in the original order on resume, re-establishing setjmp. Suspension inside an `except` body also requires the exception context to travel along: the resume entry swaps in the caller's `current_exc` / saved node and swaps them back on suspension, so while a generator is suspended in an except body the caller's own except state is unaffected, and after resuming a bare `raise` still re-raises the exception the generator is currently handling. `close()`, reference count reaching zero, and finalization before GC execute `finally` and `with.__exit__(None, None, None)` from a snapshot of the suspension point. When an exception escapes a generator, the generated landing path performs the cleanup and marks the frame aborted so destruction does not execute it twice.

When suspending inside a `finally` body, the normal path and the exception landing converge on a single finalbody, so each `yield` in the body has one resume state; the exception path converts the pending re-raise into an exception value stored in a frame slot before entering finalbody, so `raise` / nested `try/except` in the body do not overwrite it, and it is re-raised unchanged after finalbody ends. If replaying the finally body in `close()` hits another suspension point, CPython's error is reported: `RuntimeError: generator ignored GeneratorExit` (`coroutine ignored GeneratorExit` for coroutines).

Restrictions: `yield` / `yield from` / `await` may appear in any subexpression (`f(g(), yield x)`, `10 + (yield x)` both work): lowering finds values live across the suspension from the resume function's vreg liveness, retains a copy before suspending into a generator heap frame slot, and restores it on resume. `return` / `break` / `continue` inside a `finally` body can jump out (including in the generator `close()` replay path). `throw()` / `athrow()` accept exception instances as well as exception classes (equivalent to an instance without a message). Element and result types of generators / coroutines / async generators are preserved across module interfaces (the module format carries `send` and `return` value types for `Generator` as well).

### Coroutines

Calling an `async def` returns `coroutine[T]`, where `T` is the `return` type; `await` suspends the current coroutine until the awaited object completes and retrieves its result:

```python
import asyncio

async def double(x: int) -> int:
    return x * 2

async def add(a: int, b: int) -> int:
    x = await double(a)
    await asyncio.sleep(0.01)
    return x + b

print(asyncio.run(add(3, 4)))   # 10
```

The builtin `asyncio` provides:

- `asyncio.run(coro)`: runs the event loop until the root coroutine finishes and returns its result; exceptions from the root coroutine propagate to the synchronous caller.
- `asyncio.sleep(seconds)`: millisecond timer; `0` is immediately ready.
- `asyncio.gather(a, b, ...)`: starts concurrently and returns a list of results in argument order.
- `asyncio.create_task(coro)`: schedules the coroutine immediately and returns `task[T]`; `await task` retrieves the result, and the task can be awaited again after completion; one Task can be awaited by multiple coroutines at once, each receiving the result or exception; `task.done()` reports completion; `task.cancel()` requests cancellation (returns bool).
- `asyncio.Future()`: a manually completed future (`set_result` / `set_exception` / `add_done_callback` / `result` / `exception` / `cancel`).
- `asyncio.Event()`: `await ev.wait()`, `ev.set()`, `ev.is_set()`; supports `async with ev:` (waits for set on entry, no action on exit).
- `asyncio.Lock()`: `await lock.acquire()`, `lock.release()`, `lock.locked()`; waiters are woken FIFO; supports `async with lock:`.
- `asyncio.Queue([maxsize])`: `await q.put(v)`, `await q.get()`, `q.put_nowait(v)` / `q.get_nowait()` (raise `QueueFull` / `QueueEmpty`, caught by the builtin exception names), `q.qsize()`, `q.empty()`, `q.full()`, `await q.join()`, `q.task_done()`; with `maxsize > 0`, `put` on a full queue blocks, and waiters are admitted FIFO as `get` frees space; annotations such as `asyncio.Queue[float]` carry the element type into construction, and float elements are stored as raw values (no reference counting required); an unannotated `asyncio.Queue()` treats elements as unknown (the awaited result of `get` cannot be used with operations that require a concrete type, such as string methods).
- `asyncio.wait_for(aw, timeout)`: races an awaitable against a timeout; on timeout it cancels the inner task and raises `TimeoutError`; the inner object may be a coroutine, Task, or Future.
- `asyncio.timeout(delay)`: `async with asyncio.timeout(0.5):` injects `TimeoutError` into the current coroutine when the delay expires inside the block (a `try/except` outside the block can catch it), and cancels the timer on exit; `t.expired()` reports whether it has timed out.
- `asyncio.Semaphore([value=1])`: `await sem.acquire()`, `sem.release()`, `sem.locked()`; waiters are FIFO; supports `async with sem:`; extra releases accumulate permits following CPython semantics.
- `asyncio.TaskGroup()`: inside `async with ... as tg:`, start child tasks with `tg.create_task(coro)`; on exit it waits for all to finish, and if any fails it cancels the rest and raises the first exception to the caller (not CPython's `ExceptionGroup`).

`from asyncio import sleep, gather, run, create_task, Event, Lock, Queue, wait_for, timeout, TaskGroup, Semaphore` is also supported (call-site specialization is preserved within the same module; cross-module exported `run`/`wait_for` result types may still degrade to unknown). Async methods, `await` inside `with`, and `finally` across `await` all work; exceptions propagate across `await` by injection on resume, so `try/except` catches them normally. `await` may also appear in any subexpression, in `except` bodies, and in `finally` bodies (finalbody is compiled once, and the pending re-raise is kept in a frame slot across suspension).

Cancellation injects the builtin exception `CancelledError` into the task (its parent is `BaseException`, so `except Exception` does not swallow it): queued tasks are injected directly; suspended tasks are first unbound from the current awaitable and then injected; `finally` runs as usual. If a cancelled coroutine catches `CancelledError` and keeps running, the task completes normally.

**Async generators**: when an `async def` also contains `yield`, calling it returns `asyncgen[T]`, consumed with `async for`:

```python
async def agen(n: int):
    i = 0
    while i < n:
        await asyncio.sleep(0)
        yield i
        i += 1

async def main() -> int:
    s = 0
    async for v in agen(3):
        s += v
    return s
```

Inside an async generator, `await` and `yield` can be mixed; `await` results (including heap values such as `str` / `list`) are delivered back into the generator frame slot correctly, and exceptions raised by inner awaitables go through injection dispatch, so the generator's own `try/except` can catch them. After `return` or `break` ends iteration, `finally` runs synchronously when the generator object is reclaimed (an `await` inside `finally` is handled as a suspension point too: the normal path and the exception landing converge on one finalbody).

Protocol methods (all return coroutines and need `await`):

- `asend(v)`: sends `v` into `x = yield ...` and retrieves the next value; a non-None value can jump the generator's internal state (see `tests/run/asyncgen_asend_aclose.py` for an example).
- `__anext__()`: equivalent to `asend(None)`.
- Builtin async generators support `await anext(it, default)`. The default is evaluated at call time and returned only on natural exhaustion. A `StopAsyncIteration` raised directly inside the generator body is converted to `RuntimeError`.
- `athrow(exc)`: injects an exception value at the suspension point; if the generator catches it, it may continue to `yield`; otherwise the exception propagates outward; on a finished generator it raises `StopAsyncIteration`.
- `aclose()`: on a never-started generator the body does not run; when suspended at `yield`, `GeneratorExit` is injected, and `await`s in `finally` and `async with`'s `__aexit__` are awaited to completion. Cleanup exceptions propagate to the caller; yielding again during cleanup raises `RuntimeError`. While an operation on the same generator is awaiting an internal result, it cannot be driven concurrently. The awaitable returned by each operation may be awaited only once; `aclose()` may be called again on a finished generator. When the reference count reaches zero only cleanup that needs no suspension can run synchronously; when cleanup involves async operations, explicitly `await it.aclose()`.
- Cancelling a pending `anext()` forwards the cancellation request to the inner awaitable. `wait_for` reports a timeout only after the generator's async cleanup completes; when the generator handles cancellation itself, the caller resumes with the actual result.

**Async context managers**: define `async def __aenter__` / `async def __aexit__` on a class and enter with `async with`. If `__aenter__` does not succeed (including being cancelled while awaiting inside it), `__aexit__` is not called. After successful entry, normal exit, exception unwinding, cancellation, and `return` / `break` / `continue` all await `__aexit__` to completion; the supported exit annotations are `bool` and `None`. Only `True` suppresses an exception or cancellation; other return types are rejected. If a generator object is reclaimed directly while suspended in an `async with`, exit cannot be awaited (a limitation).

**Future**: `asyncio.Future()` creates an awaitable that another coroutine can complete with `set_result`, and that multiple coroutines can await concurrently:

```python
async def setter(f: Future[int]) -> None:
    await asyncio.sleep(0.01)
    f.set_result(42)

async def main() -> int:
    f = asyncio.Future()
    asyncio.create_task(setter(f))
    x = await f          # 42
    return f.result()
```

Methods: `set_result(v)`, `set_exception(exc)`, `add_done_callback(fn)`, `cancel()`, `done()`, `cancelled()`, `result()` (raises RuntimeError if not done; re-raises the original exception on failure/cancellation), `exception()` (returns None on success, the exception value on failure). Callbacks are invoked **synchronously** in registration order on completion with the future itself as argument; registering on an already completed Future invokes the callback immediately. `set_exception` accepts an exception instance (and also a message string for compatibility). Task also has `result()` / `exception()` / `cancelled()`.

**Cancellation cascade**: a directly awaited coroutine chain injects `CancelledError` only into the innermost coroutine, and cleanup completes from the inside out along the await chain; an inner coroutine may catch the cancellation and return normally. An awaited Task is cancelled recursively, `gather` cancels all child tasks, and Future/sleep/fd waits are marked cancelled. When an awaited Future is cancelled, other awaiters also receive `CancelledError`.

**fd waiting**: `asyncio.wait_readable(fd)` / `wait_writable(fd)` return awaitables; when the event loop is idle it waits with `poll`, using the nearest timer as the timeout; an invalid fd ends the wait with `OSError`. This is PyAdamas's own low-level interface (CPython uses `loop.add_reader`); there are no companion fd read/write functions.

Restrictions: async comprehensions may only be the root expression of a statement, an assignment, or `return`; `async for` supports `AsyncGenerator` and class instances defining `__aiter__` (`__aiter__` returns an `AsyncGenerator`, or returns itself / another object defining `async __anext__`); fd read/write and a thread-safe event loop are not supported; Future callbacks are invoked synchronously (CPython queues them with `call_soon`), the number of `gather` arguments is fixed in source; the element type of the result list is the upper bound of the argument results, ownership class is carried into the runtime with the static type; Tasks have no task name.

### Memory and lifetime

Heap values (strings, lists, tuples, dictionaries, sets, class instances, closures) are reclaimed automatically by **reference counting**; the language has no manual `free`, and destruction is triggered only by the optional `__del__` (see below).

- Assignment, argument passing, return, and field/list writes add a reference to heap values; overwriting a variable or leaving a scope releases the old reference.
- Expression temporaries are covered by the runtime temporary-value stack, cleaned up uniformly at statement, loop, and function boundaries. So `s = s + "x"` in a long loop does not grow without bound.
- **Reference cycles are reclaimed by a conservative GC**: cycles formed by `a.next = a` or mutually recursive closures are mark-swept once allocation exceeds a threshold (the live heap size since the last collection, with a 2 MB floor); the entire heap is also cleared at program exit. Strings and instances without heap fields cannot form cycles and do not participate in cycle collection in fully annotated programs (no `unknown`, no asyncio/generators), being managed by reference counting only.
- Values invisible to static types (`unknown`, `list[unknown]`, heterogeneous tuples) do not participate in precise counting; the GC scans conservatively and reclaims unreachable objects, but counts of objects that "point to something still rooted elsewhere" may be inflated and are only reclaimed in a later round. This is the "prefer delayed reclamation to false reclamation" trade-off.
- The optional `__del__` (see "`__del__`" below) and basic weak references `weakref.ref`, `getweakrefcount`, `WeakSet`, `WeakValueDictionary` are available; there is no manual release. When RC reaches zero, it first checks whether `__del__` resurrected the object, and invalidates weak references only after death is confirmed.
- GC is stop-the-world generational collection by default (minor trial-deletion + major mark-sweep), with roots registered by frame records; incremental marking (`PYADAMAS_GC_INCR_MARK`) and a background marking thread (`PYADAMAS_GC_THREAD`) are opt-in switches, off by default.

### Dictionaries and sets

`dict[K, V]` uses dense entries (insertion order) plus a 4-byte open-addressing index table; `set[T]` reuses the same table (values always 0). Both preserve **insertion order**; `len()` and truthiness are O(1). `==` is element-wise: dict checks that every key-value pair is found in the other (order-independent), set checks that every element is in the other. Supported:

- literals `{"a": 1}`, `{1, 2, 3}` (`{}` is the empty dict; there is no empty set literal);
- subscript read `d[k]` (missing key panics with `KeyError: key not found`) and write `d[k] = v`;
- `len(d)`, `if d:`, `for k in d`, `for x in s`;
- `in` / `not in`: dict/set by key, list/tuple linear scan, str substring;
- type annotations `dict[str, int]`, `set[str]`.

Key hashing and equality are selected by static type: int/bool use the machine word, str uses bytes (FNV-1a + byte-by-byte comparison), float uses the IEEE value (`0.0` and `-0.0` are the same key); class instances with `__hash__` and `__eq__` go through the vtable, otherwise by pointer; other types compare by machine word. Supported methods:

- `d.get(k)` / `d.get(k, default)`: returns the default when missing; without a default it returns `None` (the static return type is `Optional[V]`; `get(k, default)` returns `V`). Queries on dynamic values and on `int`/`bool`/`float` dictionaries can distinguish missing from zero values, and `int | None` also distinguishes `None` from `0` with `pa_dyn_none()`; `Optional[bool]` and `Optional[float]` preserve `False` and `0.0` as present values. See [dynamic-representation.md](dynamic-representation.md);
- `d.keys()` / `d.values()` / `d.items()`: return new lists (not views) in insertion order; `items()` elements are `(key, value)` tuples;
- `d.update(other)`;
- `s.add(x)`, `s.update(other_set)`.

Deletion methods are also supported:

- `d.pop(k)` / `d.pop(k, default)`: returns the value; panics when missing and no default is given;
- `d.popitem()`: removes the most recently inserted item (**LIFO**) and returns `(key, value)`;
- `d.clear()` / `s.clear()`;
- `s.remove(x)`: panics when missing; `s.discard(x)`: ignores when missing;
- `s.pop()`: removes the most recently inserted element (CPython removes an arbitrary element; here it is deterministic).

Deletion uses tombstones: the entry is unlinked from the chain and turned into a tombstone in place on the free chain, the index slot is set to -1, and insertion reuses tombstones first; a single deletion is amortized O(1). `order` is an index snapshot of the chain, invalidated by deletion and rebuilt on the next ordered access; ordered traversal itself is O(n) and adds no amortized cost. Growing rebuilds only the 4-byte index table; entries do not move; ordered traversal scans `order` directly.

An empty dict literal cannot infer its key type on its own. An annotated assignment such as `d: dict[str, int] = {}` constructs according to the annotation, and dynamic string keys work normally; without an annotation (or when declared first and assigned `d = {}` later), the key type of the empty dict remains `unknown`, and distinct dynamic string objects with equal content may compare unequal by machine word. With an annotation, or a `str` key inferred from a literal, this problem does not occur. `dict`/`set` `==` is element-wise (see "Comparisons" above), and homogeneous nested containers compare layer by layer.

#### `__del__`

A class that defines `__del__` has it called once **when the reference count reaches zero, before the object is freed** (through the vtable, with `self` passed).

```python
class V:
    def __init__(self, x: int) -> None:
        self.x = x
    def __del__(self) -> None:
        print("destroyed", self.x)

v: V = V(1)
print("before")      # before -> destroyed 1
```

Guarantees:

- called on the RC-zero release path; reading own fields and `del self.x` are legal inside `__del__`;
- an exception raised by `__del__` **aborts immediately** (SIGABRT, exit code 134) with a clear diagnostic on stderr. Rationale: destruction can be triggered during exception unwinding (any RC drop, possibly mid-unwind), and once a destructor throws, the state can no longer be trusted; silently swallowing the failure would hide it. Compiled languages agree on not continuing: C++ uses `noexcept` + `std::terminate`, Rust aborts on a panic during unwinding, and Swift's `deinit` cannot throw. Log or set a flag instead of `raise`;
- called at most once per object.

Not guaranteed (differences from CPython):

- **Not called during GC cycle reclamation**: when mutually referencing objects are freed by the cycle collector, `__del__` does **not** run (CPython 3.4+ with PEP 442 runs it); if deterministic release matters, keep objects out of cycles;
- **When `__del__` triggers destruction of another object, that object's `__del__` is skipped** (re-entrancy protection), to avoid re-entrant release during destruction;
- release timing matches RC reaching zero; it is not guaranteed to complete before interpreter exit.

### Classes

`class` uses **compile-time layout**: field offsets and vtable slot numbers are fixed at compile time; attribute access is a fixed-offset `movq`, and a method call is "load table, load slot, indirect jump".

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

| Item | Convention |
|---|---|
| Class body | method definitions, annotated field declarations, `pass`, docstrings; a plain assignment is a **class attribute**; other statements such as `if`/`for`/`print` execute at the class definition point (treated as module globals) |
| Class attributes | `x = 1` lives in a hidden module global and is shared by all instances; readable as `C.x` / `cls.x` / `self.x`; assignment through a subclass uses copy-on-write |
| Fields | annotation optional: `x: int` fixes the offset; `self.x = ...` can also grow a field; a same-named class attribute is copied into the field at construction |
| Field initializers | `n: int = 0` is evaluated **on every construction**, unlike CPython's class attribute |
| Construction | `Point(1, 2)` = allocate + initialize fields with initializers + call `__init__` |
| Inheritance | multiple inheritance (C3 MRO); the field/method slot prefix of the primary base is preserved; a non-primary base whose field layout conflicts with the preserved prefix (a duplicate field before additional fields) is rejected during lowering |
| Overriding | a same-named subclass method occupies the parent's slot, so a variable of the parent type can dispatch to the subclass implementation |
| `self` | an ordinary parameter, name unrestricted; when unannotated its type is the owning class |
| Attribute read | `p.x` -> `movq 8(%rax), %rax` |
| Method call | `p.m(...)` -> load vtable from the object header, load the address by constant slot number, indirect call |
| Printing | `print(p)` calls `__str__` if present, otherwise outputs `<Point object>` |

**Protocol methods** (vtable-dispatched, subclass overrides take effect; when the static type's MRO has no implementation, default behavior applies):

| Method | Requirement | Trigger |
|---|---|---|
| `__str__(self) -> str` | ordinary method, only self | `print`, `str()`, default f-string conversion; falls back to `__repr__` when absent |
| `__repr__(self) -> str` | ordinary method, only self | `repr()`, `!r`, elements inside list/tuple and other containers; falls back to `<class name object>` when absent |
| `__eq__(self, other) -> bool` | `other` may be unannotated (unknown) or annotated with the class type | `==`; if neither side implements it, pointer comparison is kept |
| `__ne__(self, other) -> bool` | same as above | `!=`; when undefined, negates `__eq__` |
| `__hash__(self) -> int` | ordinary method, only self, returns int | `hash()`; when the class is a dict/set key, goes through the vtable together with `__eq__` |
| `__len__(self) -> int` | ordinary method, only self | `len()`, truthiness (`if`/`while`/`not`/`and`/`or`/ternary/`bool()`/`assert`/comprehension filters); truthiness checks `__bool__` first, then `__len__`; calling `len()` on a class without `__len__` is a compile error |
| `__bool__(self) -> bool` | ordinary method, only self, returns bool | truthiness: `bool()`, `if`/`while`, `and`/`or`/`not`, `assert`, comprehension filters; falls back to whether `__len__` is non-zero |
| `__format__(self, spec) -> str` | ordinary method, self + format spec (str), returns str | `format(obj, spec)` and plain f-string format specs (`f"{obj:>5}"`), takes priority over `__str__` |
| `__reversed__(self) -> ...` | ordinary method, only self; returns an iterable | `reversed(obj)`: materialized into a list after the call, element type taken from the returned value |
| `__contains__(self, other) -> bool` | `other` may be unannotated or annotated with the class type, returns bool | `x in obj` / `not in`; compile error when no usable implementation exists |
| `__iter__(self) -> ...` | ordinary method, only self; any return type | `for x in obj`: calls `__iter__` first, then iterates the returned value (list/tuple/str/generator) with the existing machinery. Returning a list is accepted too (CPython requires an iterator; intentionally relaxed here) |
| `__add__` / `__sub__` / `__mul__` / `__truediv__` / `__floordiv__` / `__mod__` / `__pow__(self, other)` | ordinary method, two parameters; parameter and return types arbitrary | binary arithmetic |
| `__radd__` and other reflected forms | same as above | right operand is the class and the left is not (`3 * obj`) |
| `__iadd__` and other in-place forms | same as above | `obj += x` prefers `__iadd__`, then `__add__`, then the right operand's reflected form |
| `__lt__` / `__le__` / `__gt__` / `__ge__(self, other) -> bool` | two parameters; `other` must be unknown or the class type; returns bool | `<` / `<=` / `>` / `>=`; when the left side lacks it, the right operand's mirrored form is used (`a < b` may call `b.__gt__(a)`) |

Argument rules for two-parameter protocols: when `other` is annotated with a concrete class, the call site only uses the protocol if the actual argument's static type is assignable to it (or is unknown); otherwise it tries the other side or reports an error per the rules below, and never passes a wrongly typed value into the method body. Container printing uses the **element repr** (same as for string elements); the default text of a class instance is `<class name object>`, without CPython's module name and address. For an f-string with a format spec, a class instance with `__format__` gets it called; otherwise it is converted to a string with `__str__` and the spec is applied.

**Classes as dict/set keys**: when both `__hash__` and `__eq__` are implemented, hashing and equality go through the vtable (distinct instances with equal content hit the same key). When both are missing, it falls back to machine-word (pointer) hash + pointer comparison, equivalent to CPython's identity semantics for classes without `__eq__`. A class that defines only `__eq__` and no `__hash__` is unhashable in CPython; here dict/set still treat it by identity, while `hash()` reports a compile error.

**Wrong operator combinations do not silently compute on pointers**: when a class instance participates in arithmetic and neither side has a matching dunder (including reflected forms), compilation fails with `unsupported operand type(s)`; the same applies to ordering (`<`/`<=`/`>`/`>=`), where a missing comparison dunder reports `not orderable`. `==`/`!=` are the exception: without `__eq__`, pointer comparison is used (matching CPython's default identity comparison). `in` currently requires the class to implement `__contains__`; there is no CPython `__iter__` fallback.

Field initializers are evaluated at the construction point, which is simpler and safer than CPython's "class attribute + instance fallback": with `items: list[int] = []`, each instance gets an **independent** empty list, avoiding the classic bug of all instances sharing one list.

**Unannotated fields**. Python instance attributes are naturally grown in `__init__`, and requiring annotations first would lock out the standard library. So when `self.x = ...` assigns to an undeclared `x`, the compiler adds it to the layout in **first-assignment order**, with the type inferred from the right-hand side:

```python
class Connection:
    def __init__(self, host: str) -> None:
        self.host = host      # adds field host: str
        self.sock = None       # None is too weak; the field type is recorded as unknown
```

A field whose initial value is `None` is typed unknown rather than `None`; otherwise every later `self.sock.send(...)` would be rejected. Inferred fields are not type-checked on assignment (`self.x = 1` followed by `self.x = "s"` merely widens the type to unknown); only annotated fields are strict.

**Invisible base classes**. When a base class is an external type from a non-PyAdamas module (`unittest.TestCase`, `OrderedDict`), its fields and methods are invisible to us and the class is "open": an unresolved `self.xxx` / `self.method()` is allowed as unknown instead of reporting an error. Every test class in the standard library inherits `TestCase` and calls `self.assertEqual`, so rejecting these would cause widespread false positives.

**Multiple inheritance**. `class C(A, B)` computes the MRO with standard C3 linearization; method lookup, vtable filling, and `super()` all follow that chain. The first base class with fields provides the field layout prefix; additional bases may append disjoint new fields (diamonds sharing an ancestor without extra conflicting fields reuse the prefix), while a duplicate field appearing before additional fields or with a conflicting type/order is rejected at layout time. Method slots are allocated globally by name within a module, so same-name overrides write the same slot along any MRO path. Zero-argument `super().m(...)` supports cooperative calls: at runtime it finds the next implementation along the instance's real MRO; explicit `super(C, self)` is not supported yet. Classes from imported PyAdamas modules can serve both as primary base and as additional bases: field layout, method overriding, `super()`, and `isinstance` work through the cross-module interface; a same-name method occupying different slots in different modules gets an alias slot filled, while different names colliding on one slot are a compile-time error. Non-literal field defaults on imported base classes are not supported (rejected at build time; module-level literal constants are folded and exported through the interface). `super()` calls to methods of imported base classes are **lenient during `check`**: when the defining class's MRO includes an imported base (or an open class), the method may be defined in another interface, so `check` treats it as unknown instead of reporting "method not found" - only when no purely local inheritance chain has it is it an error (build still dispatches along the runtime MRO, so it runs correctly).

**Class attributes and `@classmethod`**. A plain assignment in a class body is a class attribute, stored in a hidden global in the module and shared by all instances:

```python
class Config:
    name = "base"
    tags = []                 # mutable: parent and child classes see the same list

    @classmethod
    def describe(cls):
        return cls.name       # local static path binds the called class; cross-module cls is a runtime class object
```

`C.x` / `cls.x` / `self.x` can all read a class attribute; an instance field of the same name takes priority. Assigning to an inherited class attribute from a subclass (`Sub.x = v` or `cls.x = v` inside a classmethod) uses **copy-on-write**: the subclass gets its own copy, the base's copy is unaffected, and reads before the assignment still see the base value. Locally inherited `@classmethod`s are re-specialized in the subclass; cross-module inherited classmethods use a runtime class object (the class object carries a vtable and constructor), and both paths make `cls(...)` inside `Sub.make()` construct `Sub`. In cross-module classmethods, `cls.x` class-attribute reads and writes still resolve against the declaring class, and the subclass `__init__` signature must be compatible with the base.

`self.x` reading a class attribute dispatches on the runtime class id: when the static type is the base and the value is a subclass, the subclass's overriding copy is read (a comparison chain is generated only when a subclass actually overrides it; otherwise it degrades to a single direct read).

Not supported: assigning to a class attribute through an instance (`obj.x = v` would require a new instance attribute, but object layout is fixed at compile time) and `super(C, self)`. There is no construction protocol other than `__init__` (`__new__`). Weak references do not support callbacks, `finalize`, or `WeakMethod`.

A class itself can be used as a value: `f = Point`, passing it as an argument, `f.__name__`, `print(f)`, and `isinstance(x, f)` are all supported; at runtime a class name is a class-object singleton; imported classes work too (`C = mod.Point`, `__name__` is the last segment). Class decorators execute at the class definition point and the return value continues as the class object for that class name. Restrictions: a class decorator must return a class; when it returns a replacement class, later `C(...)` still constructs the original class; exception classes do not support class decorators; a class value whose static type is unknown cannot be called as a constructor.

Without `__init__`, only zero-argument construction is possible - except for classes whose base is external, where `__init__` may live. Default and keyword parameters of `__init__` follow the same rules as ordinary functions.

An instance of a class defining `__call__` can be called like a function: `obj(1, 2)` uses the `__call__` call signature (without self in the parameters), returns the `__call__` return value, and chained forms such as `Maker(10)(1, 1)` are supported. The class name itself remains a constructor; a class name shadowed by a local variable is treated as an instance. `__call__` can carry custom decorators.

### with

`with expr as name:` requires `expr` to be a user class instance defining `__enter__` / `__exit__`: `__enter__` is called on entry and its return value is bound to the `as` target; on normal exit `__exit__(None, None, None)` is called, and on exceptional exit `__exit__(type_name, message, None)` is called. Normal completion, `return`, `break`, and `continue` all run `__exit__`; a true return value from `__exit__` suppresses the exception, otherwise it keeps propagating. Multiple `with` items are nested and exit in reverse order; if `__enter__` raises, the `__exit__` of already-entered outer items still runs. `open(path[, mode])` returns a file object (a separate `file` type) and can be used directly as `with open(...) as f:`; the file is closed on normal, exception, `return`, and `break`/`continue` paths (see "Files" below).

### Files

`open(file, mode='r', buffering=-1, encoding=None, errors=None, newline=None, closefd=True)` returns a file object; positional and keyword arguments bind by CPython's names. Text mode defaults to UTF-8. The file object currently supports only `str` reads and writes - passing `bytes` to `write()` is rejected (the file interface does not accept `bytes`): `file` is a path string or a file descriptor; `mode` validates combinations of `r/w/a/x` with `+`/`b`/`t`; `buffering` values 0/1/>1 map to unbuffered/line-buffered/fully buffered (0 is not allowed in text mode); `encoding` accepts any encoding name glibc iconv knows (case- and `-`/`_`-insensitive; aliases such as `latin-1`, `utf-16` resolve), text reads and writes convert between the source encoding and UTF-8 through iconv, and string contents are always UTF-8 bytes; an unknown encoding raises `LookupError`; `errors` supports `strict` (default; decode/encode failures raise `UnicodeDecodeError` / `UnicodeEncodeError`), `ignore`, `replace`; `newline` supports `None` (universal newlines on read: `\r\n` and `\r` fold to `\n`, correctly joined across read chunks), `""` (no translation), `"\n"`, `"\r"`, `"\r\n"` (the latter two translate `\n` on write); `closefd` applies only to fds; `opener=` is explicitly unsupported. Methods: `read([n])` / `readline([size])` / `readlines([hint])` / `write(str)` / `writelines(list[str])` / `seek(offset[, whence])` / `tell()` / `truncate([size])` / `fileno()` / `isatty()` / `readable()` / `writable()` / `seekable()` / `flush()` / `close()`; attributes `closed` / `name` / `mode` / `encoding` / `errors`. `tell()` in text mode returns the decoded logical position, and `seek()` accepts the same value (re-decoding from the start of the file to locate, O(n)); binary mode works on raw bytes. Writing after a read-ahead first returns the underlying handle to the logical position, so `seek` followed by `write` in `r+` mode matches CPython. `with open(...) as f:` closes the file on normal, exception, `return`, and `break`/`continue` paths; `for line in f:` iterates by line, and `list(f)` / `sorted(f)` / `enumerate(f)` / `zip(f)` follow readlines semantics; `iter(f)` returns the file itself, and `next(f)` reads the next line, raising `StopIteration` at EOF; `print(..., file=f)` and `print(..., file=f, flush=True)` redirect output to a file. `sys.stdin` / `sys.stdout` / `sys.stderr` are file objects (wrapping the C standard streams directly, sharing buffers with `print`, living forever); `sys.stdout.write(...)`, `print(..., file=sys.stderr)`, and `for line in sys.stdin:` all work.

**Streaming reads (pipes / ttys)**: on non-regular files (pipes, terminals, sockets), text read-ahead switches to one `read(2)` that takes whatever is available, instead of waiting for EOF to fill an 8 KB `fread` request as glibc does:

- `sys.stdin.readline()` / `for line in sys.stdin:` return a complete arrived line while the write end is still open (no longer blocking until the writer closes); at EOF `readline()` returns an empty string;
- `read(n)` reads exactly n **bytes** (UTF-8 counts bytes, matching `Content-Length`), waiting as data arrives in chunks until n bytes or EOF; `read()` reads until EOF;
- redirected regular files (`prog < file`) are unchanged (large `fread` blocks);
- `input()` uses the same `sys.stdin` path (no separate stdio `fgetc`), raising `EOFError` at EOF.

Request/response protocols such as LSP / REPL must call `sys.stdout.flush()` after writing a frame to `sys.stdout` (`write` does not auto-flush). To read binary frames byte by byte, use `open(0, "rb")` (a binary `file`; `read(n)` is exact by byte, `readline()` keeps `\r\n`), then hand the frame body to `json.parse`; `subprocess.Popen`'s `.stdout` / `.stderr` are also such binary `file` objects. A failed open raises `OSError`; reading or writing after close raises `ValueError`.

`file` can also be used as a parameter or field annotation; across module interfaces it is encoded as unknown (call sites no longer check argument types), while method calls inside the module still generate as `file`.

### print

`print` is not a function; it expands during lowering into a sequence of output calls:

- supports `sep=` / `end=` (any string expression) / `file=` (a file object) / `flush=`.
- Values print according to their static type: list/tuple print element by element recursively (`[1, 2]`; strings inside containers use repr with quotes); dict/set print their real contents too (`{'a': 1}` / `{1, 2}`), with keys and values following repr semantics. When the element type is unknown (heterogeneous containers), the output is still the placeholder `<dict object>` / `<set object>` - there are no runtime type tags, so float cannot be distinguished from int, and no value is preferred to a wrong value. An empty set prints as `set()` (`{}` is the empty dict in Python).
- Evaluation order: values are computed and written as it goes; `sep` is evaluated at the first comma and `end` last. CPython evaluates everything before writing.

### Imports

Local packages and relative imports are supported (a package directory must have `__init__.py`):

- `import m` / `import m as n` / `import pkg.mod as m`: `m` is a compile-time module alias.
- `from m import x as y`: snapshot binding; `x` may also be a submodule, bound as a module alias.
- `from pkg.mod import x`, `from . import mod`, `from .mod import x`, `from ..pkg import y`: relative levels resolve against the current package.
- `from m import *`: statically expands non-underscore names (`__all__` is not resolved yet).
- A dotted import without `as` requires `as` or `from ... import`; package initialization runs only on an explicit `import pkg` / `from pkg import ...`, and importing a submodule does not automatically run `__init__.py` first.
- Each module has its own `__name__` / `__file__`; the entry module's `__name__` is `"__main__"`.
- Builtin `math` / `sys`: `math` has constants `pi`/`e`/`tau`/`inf`/`nan` and functions `sqrt`/`floor`/`ceil`/`fabs`/`sin`/`cos`/`tan`/`asin`/`acos`/`atan`/`sinh`/`cosh`/`tanh`/`asinh`/`acosh`/`atanh`/`log`/`log2`/`log10`/`log1p`/`exp`/`exp2`/`expm1`/`pow`/`fmod`/`remainder`/`atan2`/`hypot`/`degrees`/`radians`/`trunc`/`copysign`/`nextafter`/`ulp`/`ldexp`/`fma`/`isnan`/`isinf`/`isfinite`/`isclose`/`erf`/`erfc`/`gamma`/`lgamma`/`factorial`/`gcd`/`lcm`/`comb`/`perm`/`isqrt`/`fsum`/`prod`/`sumprod`/`dist`/`frexp`/`modf`; `sys` provides `argv`/`exit`/`maxsize`/`stdin`/`stdout`/`stderr`; native functions can only be called directly. Signature narrowings: `hypot` and `isclose` take exactly two arguments (`isclose` uses CPython's default tolerances), `prod` accepts only `list[int]`, `sumprod` accepts only two equal-length `list[int]`, and `dist` accepts only two equal-length `list[float]`; `frexp`/`modf` return 2-tuples. `fsum` accepts only `list[float]` (`list[int]` is an error at build) and uses Shewchuk partial sums, matching CPython.
- Builtin `random`: `Random(seed)` objects and module-level `random()` / `seed()` / `randint(a, b)` / `uniform(a, b)` / `choice(seq)` / `shuffle(list)` with the same names as instance methods. The engine follows CPython's MT19937 implementation, and the same integer seed produces a sequence **identical** to CPython; omitting `seed` seeds from time + pid. `choice` accepts list/tuple/str and returns the element type; `shuffle` accepts only list.
- Builtin `os`: `mkdir` / `rmdir` / `remove` / `rename` / `getcwd` / `cpu_count`. Builtin `os.path`: `join` (variadic, posix semantics), `exists` / `isdir` / `isfile`. All three submodule spellings work: `import os.path as osp`, `from os.path import join, exists`, and `os.path.join(...)` directly after `import os` (the attribute chain expands to the full module name and lowers against the **builtin submodule**'s declarative signature). Note that this covers builtin submodules only; submodule chains of user packages (`pkg.sub.f()` after `import pkg`) are still unsupported - write `import pkg.sub as s` or `from pkg.sub import f`.
- Builtin `subprocess`: `run(args, capture_output=False, text=False, timeout=-1.0, check=False, shell=False, cwd="")` returns a `CompletedProcess` object with attributes `.returncode` / `.stdout` / `.stderr`. `args` may be `list[str]` or a single string (with `shell=True`). A negative `timeout` means no timeout; a timeout raises `TimeoutExpired`, and `check=True` with a non-zero exit code raises `CalledProcessError`. These two exceptions match by PyAdamas's builtin exception names, so write `except TimeoutExpired` directly; `from subprocess import TimeoutExpired` is not supported yet.
- Builtin `subprocess.Popen(args, shell=False, cwd="", stdin=None, stdout=None, stderr=None)`: stream arguments take `subprocess.PIPE` / `DEVNULL` / `STDOUT` (`STDOUT` is meaningful only for `stderr`). Methods `wait(timeout=...)` / `communicate(input=...)` / `kill()` / `terminate()` / `send_signal(n)`, attributes `pid` / `returncode` / `stdout` / `stderr` / `stdin` (the last three are `file` objects). `communicate()` returns `(stdout, stderr)` as two strings. There is no `poll()` (unimplemented; to poll, use `wait(timeout=...)` and catch `TimeoutExpired`).
- Deviations from CPython: bytes are never returned (`text=False` still returns `str`); when not captured, `.stdout` / `.stderr` are empty strings (CPython uses `None`); `input` / `env` / `preexec_fn` are unimplemented; exec failure returns exit code 127; when a `Popen` handle is reclaimed, the child process is SIGKILLed (CPython does not).
- Builtin `time`: `time` / `monotonic` / `perf_counter` / `sleep`, in seconds.
- Builtin `string`: `stdlib/string.py` ships with the compiler and provides `ascii_lowercase` / `ascii_uppercase` / `ascii_letters` / `digits` / `hexdigits` / `octdigits` / `punctuation` / `whitespace` / `printable` and `capwords()`. The constants are pure PyAdamas; `capwords` calls an internal intrinsic with a single-pass C implementation and builds no intermediate word list. `Template` supports `substitute`, `safe_substitute`, `is_valid` and `get_identifiers`.
- Builtin `itertools` (with Python extension layer `stdlib/itertools.py`): native provides `chain(a, b)` / `repeat(v, n)` / `islice(x, stop)`, plus `product` / `permutations` / `combinations` / `combinations_with_replacement` / `zip_longest` / `accumulate`; the extension layer adds `takewhile` / `dropwhile` / `filterfalse` / `starmap` (0–8 argument rows) / `tee` / `chain_iterables`. All are statically specialized per argument type (or take lists) and return lists (eager); `zip_longest` fills missing columns with `None` typed as `Optional[T]`.
- Builtin `collections`: `Counter(items)` returns a dict, and `most_common(n)` returns a list of `(key, count)`.
- Builtin `functools` (with Python extension layer `stdlib/functools.py`): native provides `reduce(f, xs[, init])` (int/str use an integer trampoline; for float, `f`'s parameters must be float or filled in by the call site from the element type), `wraps(f)` (decorator only — PyAdamas does not model `__name__`/`__doc__`, so this layer is skipped in the decorator chain), `partial(f, *args, **kwargs)` (binds leading arguments into a synthetic closure with a reduced signature; positional and keyword binding work, functions with `*args`/`**kwargs` are not supported), and `lru_cache` (decorator with an unchanged signature, building per-parameter nested dict caches; unbounded, `maxsize` is evaluated but never evicts, keys limited to `int`/`bool`/`float`/`str`, methods and zero-argument functions unsupported). The extension layer adds CPython 3.14 `WRAPPER_ASSIGNMENTS` / `WRAPPER_UPDATES`, `update_wrapper` (returns `wrapper`), `cache` (identity decorator — does not cache; use native `lru_cache(maxsize=None)` for caching), and `cmp_to_key` (returns `_Key` instances compared via `__lt__`).
- Builtin `operator`: `add`/`sub`/`mul`/`truediv`/`floordiv`/`mod`/`pow`/`and_`/`or_`/`xor`/`lshift`/`rshift`/`concat`, comparisons `eq`/`ne`/`lt`/`le`/`gt`/`ge`, `is_`/`is_not`, `neg`/`pos`/`abs`/`invert`, `truth`/`not_`, `contains`, `getitem`, `itemgetter` (single int key; multiple keys return a tuple). Wrappers are specialized at the call site by argument type; `attrgetter` is unimplemented.
- Builtin `datetime`: `date(y, m, d)` / `datetime(y, m, d[, hour[, minute[, second[, microsecond]]]])` constructors, `now()` / `today()` for the current time; `.year` / `.month` / `.day` / `.hour` / `.minute` / `.second` / `.microsecond` (datetime only) / `.weekday()` read fields, `.isoformat()` / `.strftime(fmt)` format, and `print()` outputs ISO form; `timedelta` supports construction (`days`/`seconds`/`microseconds`/`milliseconds`/`minutes`/`hours`/`weeks`), fields, `total_seconds()`, addition/subtraction, multiplication/division by integers, negation, comparison, and ISO-style printing; `date`/`datetime` also support `replace()`. Omitted fields are retained; explicit negative values are validated. Invalid years outside 1–9999 raise `ValueError`, while arithmetic outside this range raises `OverflowError`. Datetime arithmetic, comparison, `isoformat()` and `strftime("%f")` preserve microseconds. There are no time zones and no `fromtimestamp`; chained class methods such as `datetime.datetime.now()` are not supported yet - use `datetime.now()`.
- Builtin `pathlib`: `Path(s)` construction, `p / "x"` joining, `str(p)` for the path string; `.name` / `.stem` / `.suffix` / `.parent` / `.parts` for components; `.exists()` / `.is_file()` / `.is_dir()` / `.is_absolute()` query the filesystem; `.read_text()` / `.write_text(s)` / `.read_bytes()` / `.write_bytes(b)` read and write; `.iterdir()` / `.glob(pattern)` list directories (`*`, `?`, `**` recursive); `.mkdir(mode=0o777, parents=False, exist_ok=False)` creates directories; `.joinpath(...)` / `.relative_to(...)` / `.resolve()` / `.absolute()` manipulate paths; `.touch()` creates an empty file; `.unlink()` / `.rmdir()` remove; `.with_suffix(suffix)` replaces the suffix.
- Builtin `collections` (continued): `Counter(iterable)` counting plus `.most_common(n)`; `OrderedDict()` (PyAdamas dicts already preserve order); `deque([iterable[, maxlen]])` ring queue supporting `append`/`appendleft`/`pop`/`popleft`/`rotate`/`clear`/`extend`/`extendleft`/`remove`/`count`/`index`/`insert`/`reverse`/`copy`, `len`, subscript, iteration, and `.maxlen`; `defaultdict([factory[, initial]])` creates a value via the factory and inserts it on a missing subscript read, where the factory only supports `int`/`float`/`bool`/`str`/`list`/`dict`/`set`/`tuple` (arbitrary callables are not supported yet), and `get` / `in` do not trigger the factory. There is no `namedtuple`.
- Constructors of builtin modules can be imported directly with `from X import Y`: `from pathlib import Path`, `from collections import deque, OrderedDict, Counter, defaultdict`, `from datetime import date, datetime`.
- Builtin `json`: `dumps(obj)` generates JSON from the static type; `loads(text, sample)` uses the static type of `sample` to decide the result structure, covering int/bool/float/str/None/list/dict/fixed-length tuple; the default separators are `", "` / `": "`.
- Builtin `json`, dynamic path (for protocols such as LSP where the peer decides the shape): `json.parse(text)` needs no sample and returns **unknown** - at runtime it is `dict[str, unknown]` / `list[unknown]` / int / float / str, where JSON `null`/`true`/`false` are represented by small out-degree-free boxes (so a `parse` -> `stringify` round trip preserves true/false/null); integers beyond int64 raise `ValueError`; the nesting depth limit is 512; float samples match `json.loads` and CPython defaults, and `NaN` / `Infinity` / `-Infinity` are accepted (written back verbatim by `stringify`). `json.stringify(v)` accepts any static type: statically known parts are emitted precisely by type, and unknown positions are classified at runtime by the actual value kind (box / CPYFLOAT / str / list / dict); default separators match `dumps`. Access helpers (results are unknown unless noted): `get(v, key)` (str key for objects, int index for arrays; missing raises KeyError/IndexError), `get_or(v, key, default)`, `has(v, key)`, `path(v, list[str])`, `len(v)`, `keys(v) -> list[str]`, `type(v) -> str` (`"null"`/`"bool"`/`"int"`/`"float"`/`"str"`/`"list"`/`"dict"`), `is_null(v)`, `as_str` / `as_int` / `as_float` / `as_bool` (raise TypeError on type mismatch), `as_dict(v) -> dict[str, unknown]`, `as_list(v) -> list[unknown]`. For construction, `json.bool(b)` / `json.null()` produce the boxes (language values `True`/`False`/`None` and JSON `true`/`false`/`null` share the same canonical dynamic singletons; converting a float to unknown boxes automatically and needs no helper). Containers obtained from `as_dict`/`as_list` support `v["k"]` / `v[i]` / `len` / `for` iteration directly (the static container type is known). **Boundary**: container elements have no per-element runtime type tag, so a static `list[float]` placed into an unknown position can still degrade to bit patterns (see [compatibility.md](compatibility.md)); `None`/`True`/`False` entering the dynamic `object`/`unknown` domain are canonical singleton boxes, and `print`/`str`/`repr`/`json.stringify`/identity match CPython. To construct JSON values of exact types, `json.bool()`/`json.null()` remain available (the same singletons as the language values).
- Standard library `csv` (`stdlib/csv.py`): `reader(f, ...)` reads the whole input and returns `list[list[str]]`; `writer(f, ...)` is a class with `writerow` / `writerows`. Also provides `DictReader` (a function returning `list[dict[str, str]]`), `DictWriter` (requires explicit `fieldnames`, supports `restval` / `extrasaction`), and `DictWriterText` (in-memory variant). Parameters cover `delimiter` / `quotechar` / `quoting` (`QUOTE_MINIMAL` / `QUOTE_ALL` / `QUOTE_NONNUMERIC` / `QUOTE_NONE`) / `lineterminator` / `escapechar` / `doublequote` / `skipinitialspace`; `Error` is a `ValueError` subclass. `reader` and `DictReader` accept a file/object with `.read()` (such as `io.StringIO`) or a `list`/`tuple` of `str`. `QUOTE_NONNUMERIC` does not convert read fields to numbers (they stay `str`), `QUOTE_NONE` without `escapechar` raises `csv.Error`, and `DictReader` has no `.fieldnames` or `restkey`.
- Standard library `logging` (`stdlib/logging.py`): level constants `DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL`/`FATAL`/`WARN`/`NOTSET`, `getLevelName` (both directions), `addLevelName`, `getLevelNamesMapping`, `basicConfig(level=, filename=, filemode=, format=, datefmt=, stream=, handlers=, force=)`, `getLogger(name)`, `disable`, `shutdown`, `Logger` (level inheritance, `propagate`, `handlers`, `setLevel`, `isEnabledFor`, `addHandler`/`removeHandler`, `hasHandlers`, `getChild`, traceback appended on exception, printf-style `%` formatting in `_format_log_message`), `Handler` / `StreamHandler` / `FileHandler` / `NullHandler`, and `Formatter`. Without an installed handler, output falls back to `sys.stderr` with `LEVEL:name:message`. `Formatter` takes `(levelname, name, message[, levelno])` rather than a `LogRecord` (stack-frame fields render empty/`0`); `Filter`, `LoggerAdapter`, and `raiseExceptions` are not implemented.
- Standard library `statistics` (`stdlib/statistics.py`): `mean`/`fmean` (with `weights=`)/`median`/`median_low`/`median_high`/`median_grouped`/`mode`/`multimode`/`pvariance`/`variance`/`pstdev`/`stdev` (optional `mu`/`xbar`)/`harmonic_mean`/`geometric_mean`/`quantiles`/`covariance`/`correlation`/`linear_regression`; empty/invalid data raises `StatisticsError(ValueError)`. Uses `float` plus `math.fsum` (without exact rational intermediates), so a few results differ by 1 ulp from CPython (see `stdlib/statistics.py` docstring).
- Standard library `textwrap` (`stdlib/textwrap.py`): `wrap`/`fill`/`shorten`/`dedent`/`indent` and `TextWrapper` with CPython 3.14 parameters (`width`, `initial_indent`, `subsequent_indent`, `expand_tabs`, `tabsize`, `replace_whitespace`, `fix_sentence_endings`, `break_long_words`, `drop_whitespace`, `break_on_hyphens`, `max_lines`, `placeholder`). Word characters are ASCII-only, and `max_lines = -1` is the unlimited sentinel.
- Standard library `base64` (`stdlib/base64.py`): `b64encode` / `b64decode` / `urlsafe_b64encode` / `urlsafe_b64decode` / `standard_b64encode` / `standard_b64decode` / `b16encode` / `b16decode` / `b32encode` / `b32decode` / `b32hexencode` / `b32hexdecode` / `encodebytes` / `decodebytes`. Input accepts `bytes` or ASCII `str` (non-ASCII raises `ValueError`); decoders return `bytes`. `b64encode`/`b64decode` support `altchars=`, `b64decode` supports `validate=` (via `binascii.a2b_base64(strict_mode=)`), `b16decode` supports `casefold=`, and `b32decode` supports `casefold=`/`map01=`. `b64`/`urlsafe`/`standard` encoding uses `__pa_b64encode`, while `b16`/`b32` are pure PyAdamas. `a85`/`b85`/`z85` are not implemented.
- Standard library `binascii` (`stdlib/binascii.py`): `hexlify` / `unhexlify` / `b2a_hex` / `a2b_hex` (with `sep=` and `bytes_per_sep=`), `a2b_base64` (with `strict_mode=`) / `b2a_base64`, `crc32` / `crc_hqx`, and `Error(ValueError)`. `hexlify`/`a2b_hex` accept `bytes` or ASCII `str`; CRC uses pure-Python lookup tables.
- Standard library `heapq` (`stdlib/heapq.py`): `heappush` / `heappop` / `heapify` / `heappushpop` / `heapreplace` / `nlargest` / `nsmallest` (with `key=`) / `merge` (variadic lists, `key=`/`reverse=`, returns a `list`), plus CPython 3.14 max-heap variants `heappush_max` / `heappop_max` / `heapify_max` / `heappushpop_max` / `heapreplace_max`. Core heap operations type the heap as `list[int]` (rejecting `list[float]` at compile time).
- Standard library `bisect` (`stdlib/bisect.py`): `bisect_left` / `bisect_right` / `bisect` / `insort_left` / `insort_right` / `insort`, typed for sorted `list[int]`. Omitted `hi` (default `-1`) means end of list; explicit `hi=0` means an empty range; `lo < 0` raises `ValueError`. `key=` applies to list elements only (callers key the probe value themselves except in `insort`).
- Standard library `hashlib` (`stdlib/hashlib.py`): `md5` / `sha1` / `sha224` / `sha256` / `sha384` / `sha512` / `sha3_224` / `sha3_256` / `sha3_384` / `sha3_512` / `shake_128` / `shake_256`, plus `new`, `file_digest`, `pbkdf2_hmac`, `algorithms_guaranteed`, and `algorithms_available`. Digest objects provide `update` / `digest` / `hexdigest` / `copy` and `name` / `digest_size` / `block_size` (`digest(length)` / `hexdigest(length)` for SHAKE, `digest_size == 0`). SHA-256 uses `__pa_sha256` / `__pa_sha256_hex`; the other algorithms are pure PyAdamas implementations (`uint64` emulated with `int64` masks). `usedforsecurity=` is accepted as a no-op; `blake2b` / `blake2s` / `scrypt` are not implemented.
- Standard library `hmac` (`stdlib/hmac.py`): `hmac.new(key, msg=None, digestmod="")` returns an `HMAC` object with `update` / `digest` / `hexdigest` / `copy` and `name` / `digest_size` / `block_size`, plus `compare_digest`. `digestmod` accepts normalized hash name strings (`"sha256"`, `"sha-256"`, etc.) across MD5/SHA-1/SHA-2/SHA-3/SHAKE or known `hashlib` constructors (matched by identity); omitting `digestmod` raises `TypeError`. Module objects are not accepted.
- Standard library `tomllib` (`stdlib/tomllib.py`): read-only TOML v1.0.0 parser (`loads`, `load`, `TOMLDecodeError`, `LocalDate`, `LocalDateTime`, `LocalTime`). Integers must fit in signed int64; temporals return `LocalDate`/`LocalDateTime` (preserving `.offset`)/`LocalTime` because native `datetime` objects are untagged inside `dict[str, object]` and PyAdamas has no `datetime.time`/`tzinfo`.
- Standard library `ipaddress` (`stdlib/ipaddress.py`): `IPv4Address`/`IPv6Address` (128-bit `big`, RFC 5952 compression, `%zone` scope IDs, `ipv4_mapped`/`sixtofour`/`teredo`), `IPv4Network`/`IPv6Network`, `IPv4Interface`/`IPv6Interface`, factories (`ip_address`/`ip_network`/`ip_interface`), `summarize_address_range`, `collapse_addresses`, and Python 3.14 prefix tables. Generator-returning APIs return eager lists; use `addr.__int__()` for IPv4 integer conversion.
- Standard library `http` (`stdlib/http/{__init__,client,server}.py`): CPython 3.14 `HTTPStatus` (plain `int` constants + `status_phrase(code)` / `HTTP_PHRASES`) and `HTTPMethod`; `http.client` (`HTTPConnection`, `HTTPResponse`, chunked/Content-Length/keep-alive, CRLF guards, explicit `HTTPSConnection` `NotImplementedError`); `http.server` (`HTTPServer`, `BaseHTTPRequestHandler`, traversal-safe `SimpleHTTPRequestHandler`) built directly on native `net` with no extra C glue. `HTTPServer` takes a handler factory callable `(fd, addr, srv)`.
- Builtin `re`: `compile` / `search` / `match` / `fullmatch` / `findall` / `finditer` / `sub` / `subn` / `split` / `escape` / `purge`, corresponding search and transformation methods on `Pattern`, and `group`/`groups`/`start`/`end`/`span` on `Match`. `lastindex` identifies the last group to close, even when nested; `lastgroup` is its name. A missing index or name is `None`. After an empty match the engine retries a nonempty alternative at the same position. Zero `count`/`maxsplit` means unlimited; negative limits produce no substitutions or splits. Supports literals, `.`, character classes, `\d\w\s\D\W\S`, `\b`, `^ $`, groups (`(...)`/`(?:...)`/`(?P<name>...)`), alternation, `* + ? {m,n}` (including lazy forms), and the `I`/`M`/`S` flags; matching uses a UTF-8 byte engine (valid UTF-8 is self-synchronizing, so match positions always fall on code-point boundaries), with `.`/character classes/start positions stepping by code point; `\w` and case folding still cover ASCII only. The engine supports backreferences (`\1`..`\99`, `(?P=name)`), all four assertion directions, atomic groups `(?>)`, possessive quantifiers, inline flags (`(?i)` / `(?im-sx)` / `(?i:...)`), and `re.X`; `findall` returns the group content for a single capture; a literal module-level pattern with multiple captures returns tuples, and `Pattern.findall` does too when the pattern comes from a `compile("...")` literal (inline or through a conservatively bound variable); dynamically supplied module patterns and Pattern receivers whose literal cannot be resolved use the whole match for multiple captures, and `split` inserts capture groups in order. Conditional groups and Unicode property classes remain unsupported.

### sorted with a key

`sorted(xs, key=f)` sorts by `f(x)`. `f` must be a user function taking one parameter; among builtins only `len` works (other builtins have no closure object and would jump off into invalid code, so they are rejected explicitly).

How keys compare is determined by `f`'s return type. When the return type cannot be inferred (common), keys are compared by runtime key family, matching the kind-3 rule of `list.sort()`: all numeric (int/bool/float/big) compare numerically, all str compare by bytes, class instances use the `__lt__` slot; mixed families or instances without `__lt__` raise TypeError. Tuple/list keys require an annotated return type on `f` (the compiler generates a lexicographic descriptor from it); when it cannot be inferred, the error is explicit rather than silently sorting by address:

```python
def by_name(u: User) -> str:
    return u.name

print(sorted(users, key=by_name))   # keys are str, compared as strings
```

### Builtin functions

Generated code exists for: `print` / `len` / `int` / `float` / `str` / `bool` / `range` / `next` / `abs` / `min` / `max` / `sum` / `pow` / `any` / `all` / `complex` / `ord` / `chr` / `hex` / `bin` / `oct` / `round` / `divmod` / `repr` / `format` / `list` / `tuple` / `dict` / `set` / `frozenset` / `sorted` / `reversed` / `enumerate` / `zip` / `input` / `isinstance` / `getattr` / `setattr` / `hasattr` / `map` / `filter` / `callable` / `issubclass` / `hash`. `min` / `max` support multiple arguments and iteration over list/tuple/str/dict/set/range, raising `ValueError` on an empty sequence; `sum` supports an optional start value; `any` / `all` short-circuit; `abs` / `pow` support int and float, and `pow(x, y, m)` is `(x ** y) % m`; `int("42")` / `int("ff", 16)` / `float("1.5")` parse strings per CPython rules (raising `ValueError` on failure); `ord` / `chr` work **by byte** (`chr` accepts only 0..255); `round` uses round-half-to-even, `round(x)` returns int and `round(x, n)` returns float, and integers with negative ndigits also round to powers of 10; `divmod` returns `(quotient, remainder)` with CPython sign rules; `repr` supports strings/numbers/bool/None/tuples (tuples in CPython form with a trailing comma for single elements `(1,)`; heterogeneous tuples render each element by its own static type, and nested tuples recurse); `str(tuple)` equals `repr(tuple)`. `format` supports numeric and string format specs. The second argument of `isinstance(x, T)` supports builtin type names (int/float/str/bool/list/tuple/dict/set/complex/object) and local classes; when the static type is known it folds at compile time; on unknown values it performs a runtime check for types carrying runtime type tags (str/list/dict/complex) and an MRO check for classes; imported class targets match along the instance MRO by runtime qualified name. `getattr` / `setattr` / `hasattr` support two forms: `getattr`/`setattr` support fields and properties (property setters are not supported yet); static fields compile to fixed-offset field reads/writes or property virtual calls at compile time, with zero runtime overhead; fields not in the static layout, or attribute names that are not literals, fall into a lazy `dict[str, unknown]` at the end of the instance (only classes that are actually reflected get the slot); `hasattr` returns True/False at compile time for statically existing fields/methods/properties. `hasattr(module, ...)` / `getattr(func, ...)` / unknown receivers are let through as unsupported during `check` (static proof of presence or absence is impossible); `build` rejects only when a module is used as a value. `map(f, xs)` / `filter(f, xs)` are rewritten into list comprehensions during desugaring (results are eager): `f` must be a name (an ordinary function, a builtin conversion such as `int`/`str`, or a lambda); an arbitrary expression keeps the ordinary call and reports that codegen does not support it. `filter(None, xs)` keeps truthy elements. When `map`/`filter` names are bound in the module, no rewrite happens (treated as ordinary calls). `callable(x)` / `issubclass(A, B)` fold at compile time from static types (builtin names such as `callable(int)` are recognized; `callable` on unknown values is not supported yet). `hash(x)` supports int/bool/float/str and shares the dictionary key hash (same value, same hash; numeric values differ from CPython; unhashable types such as list/dict/set report an error). `type(x)` returns a static type token: `print(type(x))` outputs `<class 'int'>`, `type(x) == int` / `is` / `type(x) == type(y)` fold at compile time, `type(x).__name__` yields the type name; runtime tokens are interned strings, with no dynamic class object. `id(x)` returns the machine-word identity (heap pointer / the integer itself), stable within a process, with values differing from CPython; `id(float)` is rejected at compile time because unboxed floats have no stable object identity. `list(seq)` / `tuple(seq)` shallow-copy, `set(seq)` / `frozenset(seq)` deduplicate by key (frozenset reuses the set runtime and is not enforced immutable), `dict(**kw)` uses string keys, and `dict(iterable)` requires `(key, value)` 2-tuples; `sorted` supports int/float/str elements, with `key=` (sort by key) and `reverse=True` both supported; `enumerate` produces `[index, value]` pairs and `zip` supports two iterables; these iteration helpers all return concrete lists (generator arguments are drained), while generator expressions themselves remain lazy. Container methods: list has `append` / `extend` / `insert` / `remove` / `pop(i)` / `clear` / `index` / `count` / `copy` / `reverse` / `sort`; dict has `get` / `keys` / `values` / `items` / `update` / `pop` / `popitem` / `setdefault` / `clear` / `copy`; set has `add` / `update` / `remove` / `discard` / `pop` / `clear` / `copy`; tuple has `count` / `index`; int has `bit_length`. String methods (byte semantics, ASCII case): `upper` / `lower` / `capitalize` / `title` / `strip` / `lstrip` / `rstrip` / `split` / `splitlines` / `join` / `replace` / `find` / `rfind` / `index` / `startswith` / `endswith` / `count` / `zfill` / `ljust` / `rjust` / `center` / `removeprefix` / `removesuffix` / `isdigit` / `isalpha` / `isspace` / `isupper` / `islower` / `isalnum`. Other builtin names (`delattr`, etc.) pass the type level and report "not supported by the code generator yet" during lowering, instead of degrading into a call through a null pointer.

`slice(a, b, c)` in a subscript position is folded into slice syntax `xs[a:b:c]` during desugaring, so `xs[slice(1, 3)]` / `xs[slice(3)]` / `xs[slice(None, 2)]` all work, and likewise for slice assignment and `del`. It can also be used as a standalone value: `slice(stop)` / `slice(start, stop[, step])` (arguments may be `int` or `None`; omitted/`None` fields are `None`), passed to a class instance's `__getitem__`/`__setitem__`. The `.start`/`.stop`/`.step` attributes of a `slice` object have static type `int | None` (`isinstance(k, slice)` can test the type); when used as slice bounds, `None` means "unbounded on this end". Omitted fields return `None` rather than the `INT64_MIN` sentinel.

`vars(obj)` returns a dict of instance fields: keys are field names (including inherited ones), values are uniformly `unknown` (field types differ, and a dict cannot hold heterogeneous concrete types). `dir(obj)` returns field names + method names + class attribute names + property names (sorted and deduplicated); `dir()` without arguments returns local names in the current scope, or global names at module level.

`range(...)` returns a **lazy object** (type `range[int]`): it stores only start, stop, and step, computing elements on demand. `len(r)` / `r[i]` / `x in r` / `for x in r` / comprehensions do not materialize it; `range(10**9)` occupies only a few dozen bytes. Only operations needing a real list, such as `list(r)` / `tuple(r)` / `sorted(r)`, materialize it. A range is immutable: `r[0] = 1` is an error, and it has none of the list methods. `repr(r)` is `"range(0, 10)"`, as in CPython.

### Jumps and exceptions

`break` / `continue` only affect the textually nearest loop (the `else` of `for ... else` runs when the loop is not exited by `break`).

`try/except/else/finally` supports: multiple `except` clauses, `except (A, B)`, bare `except:`, `as e`, and `else`. Exceptions match by the builtin exception inheritance hierarchy (`KeyError` is caught by `LookupError` / `Exception`); `as e` binds an **exception value object**: `e.args` is the argument tuple, `print(e)` / `str(e)` is the message, and `e` can be concatenated into strings directly (treated as the message). `else` runs only when the try body ends normally; exceptions raised inside a handler keep propagating outward.

Exception constructors can be used as values: `e = ValueError("bad")`; `raise e` raises that instance, and `raise ValueError("bad")` is equivalent. Custom exception classes can inherit from builtin exceptions or from another custom exception; the class body can be a **rich class body** - fields, methods, and `__init__` are all available (instances are ordinary vtable objects, and `raise` and `except ... as e` operate on real instances). Differences from CPython: rich exception instances do not inherit the builtin exception value's `args` (`e.args` reports no such attribute during `check`), and `str()` uses the default object text (such as `<E object>`) instead of an inherited message (see [compatibility.md](compatibility.md)). Custom exceptions whose body is only `pass` / a docstring remain flat exception values, with `e.args` / `str(e)` matching builtin exceptions. Both kinds of class body are allowed:

```python
class MyError(ValueError):
    pass

raise MyError("bad")
```

Builtin and flat exception values preserve identity across `raise e`, `except ... as`, and bare re-raise; a no-argument exception has empty `args`, while an explicitly passed empty string yields one argument. `raise X from cause` preserves the identity of the explicit cause object; omitting `from` keeps the original cause, and the cause's arguments do not replace `X`'s own `args`. `raise ... from None` clears the cause. Builtin and flat exception values can read `__cause__`, `__context__`, and `__suppress_context__`. Raising one exception while handling another sets the latter's `__context__` to the former; an explicit `from` (including `from None`) sets `__suppress_context__` without deleting the implicit context. A flat exception class used as a cause is constructed without arguments. `str(e.__cause__)` and `str(e.__context__)` can be used directly on nullable exception references, returning `"None"` when absent. Uncaught exceptions print a function-level traceback (file:line + function name); exception values themselves still have no traceback object. When constructed with multiple arguments, `args` stores the string representation of each argument in order. `finally` runs on normal, exception, `return`, `break`, and `continue` paths; `return` / `break` / `continue` inside a `finally` body that jump out of the finally are also supported: the jumping path inlines a copy of finalbody, the final return value or jump is the one from the finally, and exceptions are swallowed by the jump in the finally. Replaying the finally body during generator `close()` also supports `break` / `continue` (the replay restores the loop the finally lexically belongs to).

The `__exit__` of `with` runs on `return` / `break` / `continue` and exception paths as well. The exception implementation is described in [exceptions.md](../design/exceptions.md).

## match / case

A practical subset of structural pattern matching is supported:

```python
class Point:
    x: int
    y: int
    __match_args__ = ("x", "y")

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

match value:
    case 0:
        ...
    case 1 | 2:
        ...
    case [a, b] if a == b:
        ...
    case [first, *rest]:
        ...
    case {"key": v, **rest}:
        ...
    case Point(0, y) as p:
        ...
    case Color.RED:
        ...
    case _:
        ...
```

- Literals (numbers/strings/True/False/None/complex), capture names, `_`, sequences (list/tuple, including `*rest`), OR patterns (each branch binds the same names), mappings (fixed keys + `**rest`), `as`, and `if` guards.
- Class patterns: positional sub-patterns map to fields in `__match_args__` order from the class body; keyword sub-patterns (`Point(x=0)`) map by field name. Matching a subclass reuses the parent's field offsets. Exception classes (builtin or custom) are written `case ValueError():` and checked by runtime exception type. Dotted imported classes (`shapes.Circle()`) perform a runtime class check (matching the MRO by module-qualified name); field sub-patterns (positional/keyword) use the field layout and `__match_args__` from the module interface, same as local classes.
- Value patterns: dotted names (`Color.RED`, `math.pi`) are evaluated and compared to the subject with `==`; None/numbers/strings/complex are supported. On unknown values, string/complex patterns use runtime-safe comparison.
- Builtin type patterns (`case int():`, etc.): decided at compile time when the static type is known; on unknown values `object()` / `str()` / `complex()` can be decided safely, raw int/float cannot be distinguished, and list/dict/tuple/set carriers have no tags either, so those forms still report an error.
- Capture names remain visible after the branch (joined from the branch types; unmatched branches approximately read 0/None); repeated captures within one pattern require equal values.
- Constant keys in mapping patterns are checked statically for duplicates.
- There is no exhaustiveness check (Python semantics); when no case matches, execution simply continues.

## Complex numbers

`3j` / `1.5j` literals, `complex(re, im)` construction, `+ - * /`, `abs()`, `==` / `!=`, truthiness, `print`, and f-strings are supported. A complex number is a heap object with an RC header; there is no `**`, no ordering, and no implicit storage conversion to or from int/float (promotion is allowed during operations).

## Value-type struct

At module top level, `struct` defines a value type (optional `@packed` and/or `@union` decorators are supported). `struct` is a soft keyword; only `struct NAME:` followed by an indented block is a definition, so the names remain usable for variables and modules.

```python
struct Point:
    x: float
    y: float

p = Point(1.0, 2.0)
print(p.x, sizeof(Point))    # 1.0 16
p.x += 0.5
```

Layout matches C: fields in declaration order with natural alignment and tail padding (`@packed` removes padding; `@union` overlays all fields at offset 0). Value `struct` fields accept `int` (`int64_t`/`i64`), `u64` (`uint64_t`), `i32`/`u32`/`i16`/`u16`/`i8`/`u8` (plus `int32`/`uint32`/`int16`/`uint16`/`int8`/`uint8`/`short`/`ushort`/`char`/`uchar`), `float` (`double`/`f64`), `f32`/`float32` (stored as 4 bytes, read as `float`), `bool` (`_Bool`), `ptr`/`ptr[T]` (including self-referential `ptr[Self]`, `ptr[c.Struct]` including opaque C structs like `ptr[c.FILE]`, and `ptr[ptr[T]]`), nested value `struct`s (forward declarations supported), `cimport` structs (`c.Struct`), and fixed-size inline arrays (`T[N]` for `N > 0`, returning a `ptr[T]` view on access). The `Point` above therefore has the same layout as C's `struct Point { double x; double y; }`, and `addr(p)` can be passed to C directly.

- `Point(...)` supports positional arguments, keyword arguments, and field default values (`x: float = 0.0`; non-default non-array fields cannot follow defaulted fields in non-union structs). Positional and keyword arguments evaluate left-to-right at the call site before defaults are applied. Nested struct fields copy by value; omitted fields with no default are zero-initialized; direct construction/assignment to fixed-size array fields is rejected.
- `sizeof(T)` / `sizeof(v)` and `offsetof(Struct, "field")` are compile-time byte constants.
- `addr(x)` yields `ptr[Struct]` for value structs, `ptr[T]` for struct fields (`addr(s.f)`, preserving storage width such as `ptr[f32]`, `ptr[i32]`, `ptr[u8]`, `ptr[ptr[T]]`, `ptr[Inner]`, and `ptr[elem]` for inline arrays), `ptr[T]` for local scalar variables (`int`/`float`/`bool`/fixed-width; module-global scalars are unsupported), and the contiguous buffer pointer for `list[int]`/`list[float]`/`buffer[int]`/`buffer[i32]`/`buffer[float]`/`buffer[f32]`/`bytes`/`str` (`ptr[u8]` for `bytes`/`str`; do not mutate interned strings/bytes). Field reads and writes dereference automatically.
- `p[i]` / `p[i] = v` dereferences `ptr[T]` across `i8`/`u8`/`i16`/`u16`/`i32`/`u32`/`f32`/`int`/`float`/`bool`; for `ptr[Struct]`, `p[i]` yields `ptr[Struct]` (enabling `p[i].field`) and `p[i] = s` copies the struct value into slot `i`. Non-`Optional` `ptr[T]` skips null guards; `ptr[T] | None` checks for `None`.
- `p + i`, `i + p`, `p - i`, `p += i`, `p -= i`, and `p - q` perform element-width pointer arithmetic.
- Annotated assignment (`b: ptr[u8] = p`), `cast(ptr[U], x)`, `cast(int, p)` / `cast(u64, p)`, and `int(p)` reinterpret pointers and integer addresses at zero runtime cost.
- **Value semantics**: assignment, argument passing, and return copy the whole block; modifying a copy does not affect the original. Storing in `list`/`dict` and similar containers still stores by reference (same as class instances).
- **Static methods (Go-style)**: plain `def` functions inside a `struct` body compile to top-level static functions called as `Struct.m(...)`; when a method's first parameter matches the receiver type (`S` or `ptr[S]`), `s.m(...)` forwards the receiver as argument 0 without hidden addressing or vtables. `async def`, decorated methods, and method/field name collisions are rejected.
- **Equality**: `==` and `!=` compare non-`union` structs field by field (recursing into nested structs and fixed-size inline arrays, ignoring padding bytes, and using IEEE-754 float comparison so `-0.0 == 0.0` and `NaN != NaN`). Distinct struct types and `None` compare unequal; `@union` equality is rejected.
- Field reads and writes use compile-time fixed offsets; a `bool` field occupies 1 byte.
- Raw pointers carry no memory-safety or internal-object-header stability guarantees; O2 preserves aliasing for `ptr.store*` writes.

Restrictions: inheritance, vtables, dynamic dispatch, and RC-managed fields (`str`/`bytes`/`list`/`dict`/`class`) in value `struct`s are not supported; `print(p)` is a direct error - print the fields instead.

## C interoperability (cimport)

`cimport` declares, **at module top level**, the C libraries to call; it produces no runtime object, and using it as a value is an error.

```
cimport m
cimport mylib as ml, other.lib

print(m.sqrt(2.0))
```

`a.b` refers to the declaration file `a/b.cpya` (looked up relative to the source file directory or an `-I` path). Without `as`, the bound name is the last segment (`cimport a.b` binds `b`, used as `b.fn`). Calling conventions and the platform support matrix are covered in [targets.md](targets.md).

**`.cpya` files are Python-syntax stubs**: there is no implementation and function bodies are only `pass`; the compiler reads them as "C declarations". The format matches `stdlib/sigs/*.pysig` (the same Lexer/Parser/annotations), except the annotation vocabulary is the C boundary types:

```python
# tests/run/clib.cpya
cmodule("clib")                 # optional: defaults to the name from cimport
link("m")                       # -> -lm; paths (containing / or ending in .c/.a/.so) or "-" prefixes are passed verbatim
PI: float = 3.141592653589793   # constant: annotated assignment, inlined at compile time

class FILE: pass                # opaque handle: class body is only pass
class pair:                     # C struct with fields: annotated assignments without value = fields (C layout)
    a: float
    b: float

def sqrt(x: float) -> float: pass                  # C symbol = Python name
@extern("strlen")                                   # decorator only needed when renaming
def slen(s: str) -> int: pass
@extern("qsort")
def qsort(base: ptr, n: int, size: int, cmp: Callable[[ptr[int], ptr[int]], int]) -> None: pass

stdout: ptr[FILE]                                  # no value = extern var (C name = py name)
optind: int32 = extern_var("optind")               # renamed: extern_var("c_name")
```

Rules:

- Only the following are allowed at top level: a module docstring, `cmodule("name")`, `link("arg")`, annotated constants, `class`, `def`, and annotated value-less extern vars. Other statements report an error with a line number.
- `cmodule(...)` may be omitted; when present it must equal the `cimport` name (a mismatch is a hard error).
- `link(...)` arguments are deduplicated and appended to the link command; `link("z")` -> `-lz`, while `link("tests/run/x.c")` is passed verbatim.
- `def` parameters and return types **must be annotated**; `*args` denotes C varargs (such as `printf`); `None` means no return value.
- The default C symbol is the Python name; rename with `@extern("c_name")`. A `def` body can only be `pass` (optionally with a docstring).
- `class NAME: pass` is an opaque handle (usable only as `ptr[NAME]`); `class NAME:` with annotated value-less assignments is a C struct with fields (C layout; fields of `ptr[NAME]` are readable and writable, and it can be passed/returned by value).
- extern var: `NAME: T` (no value, C name = py name) or `NAME: T = extern_var("c_name")` (renamed).
- The old line-based syntax (`cmodule m` / `extern def "x" as y(...)` / `struct NAME` ...) is removed and incompatible.

`extern var` reads a C global variable, and assignment writes back at the same width:

```python
optind: int32
program_invocation_name: str = extern_var("program_invocation_name")
```

```python
cimport clib as c
print(c.optind)   # initially 1
c.optind = 0      # writes back to the C global
```

Variable types support `int`/`int32`/`uint32`/`float`/`bool`/`ptr`/`ptr[Struct]`/`str`/`Optional[str]`. A `str` variable is read-only (writes report an error), because reading has already copied the `char*` into a `str`; by-value struct variables are not supported - declare them as `ptr[Struct]` and read/write fields.

| `.cpya` type | C type | Notes |
|---|---|---|
| `int` | `long` | 64-bit |
| `int32` / `uint32` | `int` / `unsigned` | return values are sign- or zero-extended respectively |
| `char`/`int8`, `short`/`int16`, `uchar`/`uint8`, `ushort`/`uint16`, `uint64`/`ulong` | corresponding C narrow/unsigned integers | boundary extends by width, signed or zero |
| `float` | `double` | |
| `float32` | `float` | boundary converts double<->float |
| `bool` | `_Bool` | return values are normalized to 0/1 |
| `str` | `char*` | passes `data`; copies into `str` on return |
| `ptr` / `ptr[T]` | `void*` / `T*` | `Optional[int]` in the type system; `None` on the PyAdamas side uses the `pa_dyn_none()` singleton, NULL on the C side is 0, converted automatically at the FFI boundary |
| `ptr[Struct]` | `Struct*` | when the struct has field declarations it is `Optional[ptr[Struct]]` with readable/writable fields; otherwise same as `Optional[int]` |
| `Struct` | `struct Struct` | a struct with fields can be passed/returned by value, see "Structs passed by value" |
| `Callable[[P...], R]` | function pointer `R (*)(P...)` | C callback parameter; only scalars/pointers allowed, and no stack arguments forwarded (at most 6 integer, 8 float) |
| `Struct` / `union` array fields | `T[N]` / `T[A][B]` | fixed-size arrays (row-major); elements may be scalars/ptr/struct/union. `p.buf[i]` reads and writes subscripts, and `p.buf` itself can be passed to C as `ptr` |
| `union` (class decorator) | `union U { ... }` | `@union` + `class U:`; all members at offset 0, size = max, align = max |
| `@packed` | `__attribute__((packed))` | no-padding layout (for `epoll_event` and similar); cannot be mixed with by-value ABI |
| `None` | `void` | |
| `Optional[str]` | nullable `char*` | NULL returns `None` |

Not supported: parsing C headers directly during `cimport` (use `pyadamas cdecl` offline to generate a `.cpya` first). `.cpya` files do not participate in the `.pya` module cache.

A `str` parameter requires a non-null value; `Optional[str]` cannot be passed to it directly (it may be NULL). Declare the parameter as `Optional[str]` when NULL must be accepted. `ptr` is an opaque address: NULL on the C side is 0 (`None` on the PyAdamas side, converted at the FFI boundary); it cannot be dereferenced or indexed as an array.

### Buffer arguments

Besides raw addresses, `ptr[T]` can directly accept PyAdamas buffers whose underlying layout is compatible; the compiler passes the contiguous `data` pointer to C:

| Parameter | Allowed arguments | Passed to C |
|---|---|---|
| `ptr[float]` | `list[float]` | `double*` |
| `ptr[int]` | `list[int]` | `long*` |
| `ptr` | `list[float]`, `list[int]`, `bytes` | contiguous `data` |
| `ptr` / `ptr[T]` | `int` / `Optional[int]` / `None` | integer value passed as an address verbatim; `None` (`pa_dyn_none()`) becomes NULL(0) at the FFI boundary |

`list[float]` slots are 8-byte doubles and `list[int]` slots are 8-byte longs; `bytes` `data` is contiguous and NUL-terminated. Mismatched combinations are rejected, for example `list[int]` cannot be passed to `ptr[float]`, and `bytes` cannot be passed to `ptr[float]`/`ptr[int]` (different element widths). An empty list's `data` may be NULL, passed as 0.

A pointer is valid only for the duration of the C call: the C function must not save it, and the list length must not change during the call. After C writes back through `data`, the PyAdamas list elements are immediately visible. Flatten multidimensional arrays yourself and pass the stride explicitly.

### Pointer dereference

Pointers with an element type (`ptr[int]`, `ptr[float]`, `ptr[int32]`, `ptr[uint32]`, `ptr[bool]`) support `p[i]` read and write; the address is computed by element width, with no bounds checking:

```
@extern("malloc")
def malloc_i(n: int) -> ptr[int]: pass
@extern("malloc")
def malloc_f(n: int) -> ptr[float]: pass
```

```python
cimport clib as c

p = c.malloc_i(24)
p[0] = 42
p[1] = -7
print(p[0], p[1])   # 42 -7
c.free(p)

q = c.malloc_f(16)
q[0] = 1.5
print(q[0])          # 1.5
c.free(q)
```

`int32` reads are sign-extended, `uint32` zero-extended, and `float` uses `movsd`. Dereferencing a pointer that is `None` raises `AttributeError`; an opaque `ptr` (no `[...]`) cannot be subscripted. The element type travels with the variable, but is lost after a hand-written `Optional[int]` annotation.

### Variadic arguments

A trailing `*args` in the parameter list declares a C variadic function (for example `printf`):

```
def printf(fmt: str, *args: unknown) -> int32: pass
```

```python
cimport clib as c

n = c.printf("x=%d y=%.2f s=%s\n", 3, 1.5, "ok")
print(n)   # 16
```

Extra arguments are marshaled by PyAdamas type: `int`/`bool` go in integer registers, `float` in `xmm`, `str` passes `data`, `Optional[str]` is nullable, and `ptr`/`Optional[int]` pass by address (`None` becomes 0 at the FFI boundary). Before the call `%al` is set to the number of vector registers used (required by SysV). `list`, structs, and similar values cannot be passed as variadic arguments.

### Callbacks

A parameter annotated `Callable[[P...], R]` denotes a C function pointer; a PyAdamas function or closure can be passed directly:

```
@extern("qsort")
def qsort(base: ptr, n: int, size: int, cmp: Callable[[ptr[int], ptr[int]], int]) -> None: pass
```

```python
cimport clib as c

p = c.malloc_i(40)
for i in range(5):
    p[i] = 5 - i


def cmp(a: ptr[int], b: ptr[int]) -> int:
    if a[0] < b[0]:
        return -1
    if a[0] > b[0]:
        return 1
    return 0


c.qsort(p, 5, 8, cmp)
c.free(p)
```

Callback signatures allow only scalars (`int`/`int32`/`uint32`/`float`/`bool`) and `ptr`/`ptr[T]`; a `None` return type means `void`. The compiler generates a trampoline and a closure slot for each callback parameter: before the call the closure is registered in the slot, and when C calls the trampoline it restores the closure environment (`%r10`) before entering the PyAdamas function, so closures that **capture an environment** work too. 32-bit and boolean parameters are widened to 64 bits according to the declared width.

Restrictions: C must call the callback synchronously during the current call and must not store the function pointer; the callback slot for a declaration position is shared, so re-entering the same C function from inside the callback overwrites the closure. Callback parameters are limited to 6 integer + 8 float, and declarations exceeding this are rejected.

Annotations such as `ptr[int]` are still `Optional[int]` in the type system, but retain the element kind so that `a[0]` dereference works inside function bodies.

### Generating declarations from headers (cdecl)

`pyadamas cdecl` converts a subset of C header declarations into a `.cpya` offline, saving manual transcription of function prototypes:

```
pyadamas cdecl /usr/include/foo.h -o foo.cpya --link "-lfoo"
```

Supported:

- `#define NAME 42` / `1.5` / `"text"` / `true` -> constant (expression macros and function-like macros are skipped)
- `typedef` (scalar aliases, `typedef struct {...} Name;`, `typedef struct Tag Alias;`)
- `struct` definitions (fixed-width scalars / pointer fields); unions, bitfields, arrays, and nested struct fields degrade to opaque `struct Name`
- `enum { A, B = 5 }` -> constant `A: int = ...` (constant expressions support `+ - * / % << >> & | ^ ~ !` and already-defined enums/macros)
- Function prototypes -> C function declarations with parameters named `p0`/`p1`...; `const char*` -> `str`, `T*` -> `ptr[T]`, `void*` -> `ptr`, function-pointer parameters -> `Callable[[...], R]`
- `extern` variables -> extern vars; `static`/`inline` function definitions are skipped
- `--link ARG` writes a `link` entry, suitable for passing `.c`/`.o`/`-lfoo` directly

Known limitations: macro functions and conditional compilation are not expanded (`#ifdef` contents are processed as written); C's 4-byte `float`, by-value `union`, and fixed-size arrays are not generated; review generated output manually before committing. See `tests/cdecl/sample.h` for a sample.

### Opaque struct pointers

`class NAME: pass` registers only a type name without describing a layout; `ptr[NAME]` means `NAME*`, used for handles such as `FILE*` or `sqlite3*`:

```
cmodule("cstdio")
class FILE: pass
@extern("tmpfile")
def tmpfile() -> ptr[FILE]: pass
@extern("fopen")
def fopen(path: str, mode: str) -> ptr[FILE]: pass
@extern("fputs")
def fputs(s: str, f: ptr[FILE]) -> int32: pass
@extern("fclose")
def fclose(f: ptr[FILE]) -> int32: pass
```

```python
cimport cstdio

f = cstdio.tmpfile()
if f is not None:
    cstdio.fputs("hello", f)
    cstdio.fclose(f)
```

Struct names may be used before they are declared (the parser scans all declarations first). An opaque `ptr[Struct]` is `Optional[int]` in the type system and can be tested with `is None`; it does **not** accept `list`/`bytes`, so a buffer is never mistaken for a handle.

### C structs with fields

`class NAME:` with indented fields gets a layout computed by C rules, and the fields of `ptr[NAME]` are directly readable and writable:

```
cmodule("clib")
class tm:
    tm_sec: int32
    tm_min: int32
    tm_hour: int32
    tm_mday: int32
    tm_mon: int32
    tm_year: int32
    tm_wday: int32
    tm_yday: int32
    tm_isdst: int32
    tm_gmtoff: int
    tm_zone: ptr
@extern("gmtime")
def gmtime(t: ptr[int]) -> ptr[tm]: pass
```

```python
cimport clib as c

p = c.malloc(8)
c.memset(p, 0, 8)
tm = c.gmtime(p)
print(tm.tm_year, tm.tm_mon, tm.tm_mday)
tm.tm_year = 70
c.free(p)
```

Field types allow only fixed-width scalars: `int` (8 bytes), `int32` / `uint32` (4 bytes), `float` (8-byte double), `bool` (1 byte), `ptr` (8 bytes). The layout algorithm is the same as C: fields in declaration order, offsets rounded up to field alignment, and the total size padded to the maximum alignment. `int32` reads are sign-extended, `uint32` zero-extended; field reads and writes use compile-time fixed offsets. A `ptr` field is `Optional[int]` in the type system and can be tested for null; NULL on the C side converts to and from `pa_dyn_none()` at the field read/write boundary.

Such structs can also be constructed by field in PyAdamas and passed to or returned from C by value as value types; field access performs a null pointer check. The actual C-side layout is still defined by the header; a wrong declaration reads wrong data.

### Unions, fixed-size arrays, and packed structs

```python
@union
class epoll_data:          # all members at offset 0, size = max(member)
    ptr: ptr
    fd: int32
    u32: uint32
    u64: uint64

@packed                    # no padding (C __attribute__((packed))), used by epoll_event
class epoll_event:
    events: uint32
    data: epoll_data

class sockaddr_un:
    sun_family: uint16
    sun_path: char[108]    # C char sun_path[108]

class matrix:
    grid: int32[2][3]      # C int32_t grid[2][3] (row-major)
```

Array field access: `p.sun_path[i]` reads and writes subscripts (`char` elements are `i8`; writes need `cast_i8(...)`); `p.sun_path` itself is the address of the first element and can be passed directly to C as `ptr`; multidimensional arrays `p.grid[i][j]` take addresses layer by layer and read the element at the last layer; arrays of struct/union elements `p.rows[k].a` take the element address first and then read/write the field. Union fields are read and written at their own offset (0) and width: writing `u.u64` then reading `u.u32` yields the low 32 bits, as in C. `@packed` only affects layout; ABI classification for structs containing `union`/arrays passed by value to C is not yet supported.

### Structs passed by value

A `struct` with fields can appear directly in `extern def` parameter and return types without `ptr[...]`:

```
class div_t:
    quot: int32
    rem: int32
class in_addr:
    s_addr: uint32

@extern("div")
def div(n: int32, d: int32) -> div_t: pass
@extern("inet_ntoa")
def inet_ntoa(a: in_addr) -> str: pass
```

```python
cimport clib as c

d = c.div(7, 3)          # the C-returned struct is directly a PyAdamas value
print(d.quot, d.rem)     # 2 1
a = in_addr(c.htonl(3232235777))
print(c.inet_ntoa(a))    # 192.168.1.1
```

Arguments and returns are marshaled by the SysV x86-64 aggregate rules: structs of 16 bytes or less are classified in 8-byte chunks, chunks containing only `double` go in `xmm`, the rest in integer registers; when registers run out the whole block goes on the stack; structs larger than 16 bytes are passed on the stack and returned through a hidden pointer (`rdi`). A PyAdamas struct value is binary-identical to the C struct; assignment, argument passing, and return copy the whole payload (value semantics), so modifying one variable does not affect another.

Opaque `class NAME: pass` (no fields) can still only be used as `ptr[NAME]`; using it by value reports `struct 'NAME' is opaque and cannot be passed by value`.

BLAS example (`cblas.cpya`; requires OpenBLAS installed on the system):

```
cmodule("cblas")
link("openblas")

ROW_MAJOR: int32 = 101
NO_TRANS: int32 = 111

@extern("cblas_dgemm")
def dgemm(layout: int32, trans_a: int32, trans_b: int32, m: int32, n: int32, k: int32, alpha: float, a: ptr[float], lda: int32, b: ptr[float], ldb: int32, beta: float, c: ptr[float], ldc: int32) -> None: pass
```

```python
cimport cblas

a = [1.0, 2.0, 3.0, 4.0]
b = [5.0, 6.0, 7.0, 8.0]
c = [0.0, 0.0, 0.0, 0.0]
cblas.dgemm(cblas.ROW_MAJOR, cblas.NO_TRANS, cblas.NO_TRANS,
            2, 2, 2, 1.0, a, 2, b, 2, 0.0, c, 2)
print(c)  # [19.0, 22.0, 43.0, 50.0]
```

The standard library wraps common operations (`stdlib/linalg.py`) so the 14 parameters need not be written by hand:

```python
import linalg

c = linalg.matmul([1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0], 2, 2, 2)
print(linalg.dot([1.0, 2.0], [3.0, 4.0]))  # 11.0
```

Common interfaces:

- `matmul(a, b, m, n, k, trans_a=False, trans_b=False)`: computes `op(A)(m*k) . op(B)(k*n)` and returns a `list[float]` of length `m*n`; with `trans_a`, A is stored as `k*m`; with `trans_b`, B is stored as `n*k`.
- `matmul_into(c, a, b, m, n, k, ...)`: same as `matmul`, writing the result into the existing `c` to avoid repeated allocation.
- `matvec(a, x, m, n, trans_a=False)`: computes `op(A) . x`.
- `axpy(alpha, x, y)`: in-place `y += alpha*x`; `scal(alpha, x)`: in-place `x *= alpha`; `norm(x)`: Euclidean norm.
- `transpose(a, m, n)`: transposes m*n row-major data to n*m.
- `dot(x, y)`: dot product of equal-length vectors.

Data is passed flattened in row-major order; invalid dimensions or too-short input raise `ValueError`.

A C struct declared in a `.cpya` can be **constructed** directly, with value semantics and C layout:

```python
cimport szstruct as c

p = c.pair(3.0, 4.0)    # in field order; passing only leading fields is allowed
q = c.pair()            # all zeros
print(p.a, sizeof(p))   # 3.0 16
```

### C array variables: `T[N]`

Fixed-size arrays in a `.cpya` are declared as `T[N]`, in the same order as the C declaration:

| C | .cpya |
|---|---|
| `int vals[3];` | `vals: int32[3]` |
| `long vals[3];` | `vals: int64[3]` (`int` also works; both are 8 bytes under LP64) |
| `char *names[2];` | `names: ptr[2]` |
| `struct pair pts[4];` | `pts: pair[4]` |

The result is a **symbol address** (in C an array name already decays to `&arr[0]`), typed as a **non-null** `ptr[T]` - a symbol address is a compile-time constant and can never be null, so no None check is needed:

```python
print(c.vals3[0], c.vals3[1], c.vals3[2])   # 10 20 30
c.vals3[1] = 99
```

`cdecl` generates exactly this form from real headers (`char *tzname[2]` in `time.h` -> `tzname: ptr[2]`).

### Bytes vs elements: C functions count bytes

Every size/length parameter of a C function is a **byte count**; PyAdamas does not multiply by element width for you (and cannot guess how C interprets it):

| Value | len(x) | Byte count passed to C |
|---|---|---|
| list[int] / list[float] | element count | len(x) * 8 |
| bytes | byte count | len(x) |
| buffer(n) | element count | len(x) * 8 |
| buffer_i32(n) / buffer_f32(n) | element count | len(x) * 4 |

```python
cimport clib as c
xs: list[int] = [1, 2, 3]
c.memcmp(xs, ys, len(xs) * 8)      # correct: 24 bytes
c.memcmp(xs, ys, len(xs))          # wrong: only the first 8 bytes (one int) are compared
```

`sizeof` gives these widths, so no magic numbers are needed (all are **compile-time constants** with zero runtime cost):

```python
sizeof(int)        # 8    sizeof(int32)   # 4
sizeof(int16)      # 2    sizeof(int8)    # 1
sizeof(uint64)     # 8    sizeof(bool)    # 1
sizeof(float)      # 8    sizeof(float32) # 4
sizeof(ptr)        # 8    sizeof(ptr[float])  # 8
sizeof(Point)      # actual layout size of a value-type struct
sizeof(c.pair)     # C struct declared in a .cpya (layout from declaration/header)
```

The call above can therefore be written `c.memcmp(xs, ys, len(xs) * sizeof(int))`: the width follows the type, and changing the type needs no numeric change.

This is **not** a compile-time error - `len()` yields an int, and the compiler cannot tell whether it should mean elements or bytes. When writing C calls, write `* 8` / `* 4` explicitly, or use a buffer (whose width is part of its type: an 8-byte buffer can be passed to `ptr[float]`, while a 4-byte one can only be passed to a bare `ptr`).

### `malloc`/`free` and raw pointers: arguments are byte counts

`malloc_f(n)` / `malloc_i(n)` in a `cimport` correspond directly to C's `malloc(size_t)` - **`n` is a byte count, not an element count**, and the compiler does not multiply by element width:

```python
cimport clib as c
p = c.malloc_f(40)     # 5 doubles (5 * 8 bytes)
i: int = 0
while i < 5:
    p[i] = i * 1.0     # subscripts address by element width; out-of-bounds writes are your responsibility
    i = i + 1
print(p[0], p[4])      # 0.0 4.0
c.free(p)
```

Writing `malloc_f(5)` allocates 5 bytes while writing 5 doubles, which **corrupts the heap** (`malloc(): corrupted top size`), and this is **independent of whether subscripts are constants or variables** - it is a usage error, not a missing compiler bounds check. For contiguous memory, prefer `buffer(n)` (see the next section): it has a length, bounds checks, and RAII, and needs no manual `free`.

### Generator/coroutine annotations need subscripts

`Generator`, `AsyncGenerator`, `Coroutine`, `Future`, and `Task` express element types **only in subscripted form**; a bare name annotation cannot infer the yielded type and stays `unknown` (calling `send`/`next` reports "requires a generator"):

```python
def count(n: int) -> Generator[int]:   # correct
    ...

def bad(n: int) -> Generator:          # bare name: yielded type is unknown
    ...
```

## Rejected constructs

**Syntax level** (reported by `check`):

- oversized decimal literals in a default `int` context: the i64..u64 range (such as `print(9223372036854775808)`) reports `integer literal too large for int64`; a literal that does not fit a fixed-width annotation also reports an error (such as `x: i8 = 200`). Decimal literals beyond u64 are inferred as `big` and are not rejected (see "Lexical structure").
- `await` outside a function, `break` outside a loop
- Python 2 leftovers (`0x1L`, `lambda (a, b):`, `except X, e`)
- PEP 695 generic syntax (`class C[T]:`)
- classes: methods missing `self`, field assignment with a mismatched type, access to nonexistent fields or methods (except `self.xxx` and members of external base classes)

**Code generation level** (`check` passes, `build` reports an error): `*` / `**` expansion through unknown function values; `*` before fixed parameters when the argument is not a fixed-length tuple; using a non-exception class name as an exception (`raise` of a non-exception class); method values of dynamic / cross-module classmethods (such as `k = C; k.cm`); non-literal field defaults on imported base classes; non-literal default values on imported functions (rejected at build time; module-level literal constants are folded first, such as `ZIP_STORED`); numeric/list/dict/tuple/set builtin type patterns on unknown values in `match`. Container-to-scalar conversions (`int([1, 2])`, `str({})`) are not here - they are reported by `check`, see above.

The layering exists because the front end is wide and the back end is strict: `check` answers "does the syntax and typing look obviously wrong" and can run on any Python file; `build` answers "can this language compile it right now".

## What type checking catches

| Category | Examples |
|---|---|
| undefined names | referencing a name that does not exist |
| call signatures | argument count, argument types, positional-only parameters, unknown keyword, missing argument, duplicate binding |
| operation types | `int + str`, `list * str`, `str < int` |
| subscripts | objects that do not support subscripting, mismatched dictionary key types |
| assignments | assigning a wrong type to an annotated variable, mismatched container element types |
| return values | declared return type vs the `return` expression |

**Not caught**: whether an attribute exists (`x.foo` is always let through), protocols other than callability, control-flow reachability, and whether a variable is definitely assigned. These are too costly statically or need a fuller object model, so they are let through for now.

## Contiguous memory: `buffer(n)`

`buffer(n)` allocates a block of **RC-managed contiguous memory** (`pa_buffer` in `runtime/selfhost/buffer_mod.py`) with 8-byte scalar elements (`float`/`int`), zero-initialized; `buffer_i32(n)` / `buffer_f32(n)` are the 4-byte element versions. `len(buf)` and subscript reads/writes `buf[i]` / `buf[i] = v` are supported (out of bounds panics, same as `list`); slices, iteration, and `in` are **not** supported.

Lifetime: a `buffer` is an ordinary RC object - assigning it to a local variable holds a reference; it is released when leaving scope or being reassigned, and the GC sweep path releases its data too. **Manual free is neither needed nor possible.**

Passing to C:

```python
cimport clib as c
b = buffer(4)          # 4 doubles
c.memset(b, 0, 32)     # ptr[float] parameters accept buffer directly
```

Width rule: elements of `buffer(n)` are 8 bytes and can be passed to `ptr[float]`; `buffer_i32` / `buffer_f32` have **4-byte** elements and **can only be passed to a bare `ptr`** (the caller supplies the correct byte count) - they are not allowed to masquerade as `ptr[float]`/`ptr[int]`, because C would read with an 8-byte stride and run out of bounds. A wrong width is a **compile-time error**, never a silent reinterpretation.

## Dynamic dispatch on unknown receivers

When the receiver's static type is `unknown` (typically an element read from an unannotated container, `first = xs[0]`), `first.method()` is resolved at runtime by name through the class method table with a monomorphic inline cache:

```python
def f(x: Any) -> int:
    return x.get()      # resolves the method by name at runtime, with a monomorphic inline cache
```

Conditions (when not met, a `TypeError` is raised at runtime; values are never silently wrong):

- receiver is not an instance (int/str, etc.) -> TypeError;
- method does not exist -> AttributeError;
- method signature has varargs/kwonly/kwargs, or more than 5 positional parameters -> TypeError (the uniform calling convention has too few registers); float parameters and returns are supported (the dynamic entry wrapper unboxes and boxes, and int arguments are converted to double automatically);
- actual argument count differs from formal parameter count (missing defaults or extra arguments) -> TypeError;
- arguments must be statically known non-float types; keyword arguments are not supported yet.

Union receivers (`C | D`) also use dynamic dispatch: the implementation is selected by the actual type (statically picking the first member would read fields at the wrong layout).

Attribute reads and writes on unknown receivers:

```python
def getx(p: Any) -> int:
    return p.x          # looks up the field table along the MRO chain at runtime
```

- supported: ordinary fields (including inherited fields, via field tables along the MRO chain); union receivers dispatch by actual type;
- heap field reads conservatively retain in the unknown domain (no premature release);
- attribute writes: `obj.attr = v` for ordinary fields uses the same dynamic lane (runtime field table, inc/dec, write barrier); a missing field or new attribute is written to the instance dict; normal builds reserve a dynamic attribute slot for every user class and emit field-type bits, so both imported and entry-module classes can have attributes added or reflected through `object`/unknown receivers in other modules;
- supported: property getters/setters (dynamic reads and writes dispatch to the getter/setter slots; bool/float fields and properties are returned boxed canonically in the unknown domain);
- supported: `getattr`, `setattr`, `hasattr` on unknown/`object` receivers (`setattr` writes new attributes into the instance dict);
- unsupported: the dynamic `__dict__` attribute (read or write) -> runtime `AttributeError` (the message suggests adding an annotation or using isinstance);
- non-instance receiver -> `TypeError`.

When a static type is available, prefer annotating the local variable (`first: Box = xs[0]`), annotating the parameter container (`def f(xs: list[Box]) -> int:`), or narrowing with `isinstance` first. The annotation takes effect only when the class name is visible in the current module (`from m import Box` or `m.Box`).

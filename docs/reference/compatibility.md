# CPython Compatibility

PyAdamas does not aim to be CPython-compatible: its semantics are redefined
around static typing. Correctness is still measured against CPython: for the
same program, stdout must match CPython unless a difference is documented on
this page.

This page lists the deliberate semantic differences, the unsupported
constructs, and how correctness is verified. For language rules see
[language.md](language.md), for target-specific behavior see
[targets.md](targets.md), and for the compiler structure see
[architecture.md](../design/architecture.md). New users should start with
[Getting started](../guide/getting-started.md).

## Semantic Differences (Deliberate)

| Construct | PyAdamas | CPython | Rationale / Notes |
|---|---|---|---|
| Equality (`==`) of heterogeneous containers (e.g. `[1, "s"]`) | pointer comparison | element-wise comparison | element types are unknown, so no generic comparison chain can be generated |
| Reading an unassigned local variable | yields 0 / `None` | `UnboundLocalError` | slots live on the stack and are zero-initialized; tracking "initialized" would need an extra table |
| Integer overflow | wraps in **int64** (concrete consequences in "int64 overflow, out-of-range conversions and out-of-range arithmetic" below) | automatically promotes to arbitrary precision | bare `int` is 64-bit; use `u32`/`u64` for unsigned/fixed width (`cast_u32`/`cast_u64`, see [language.md](language.md) "Integer widths") and `big` for arbitrary precision (`cast_big`, see [language.md](language.md)); wrapping is a performance source, not a bug to fix |
| Unannotated variable stores float/str, then another type | allowed (verified: `v="x"; print(v); v=1.5; print(v)` prints `x`, `1.5`) | allowed, runtime object swap | slot representation and rebinding are open; **explicitly annotated** variables still reject cross-domain assignment at compile time according to the declared type (e.g. `x: int = "s"`) |
| `1 << 70` | `64` | `1180591620717411303424` | x86 shift count is taken modulo 64 |
| `2 ** -1` | `0` | `0.5` | integer power uses the integer implementation; negative exponents return 0 |
| `x: float = 1; print(x)` | `1.0` | `1` | the annotation determines the storage type; an int in a float position is really converted to double |
| `print` evaluation order | **evaluate-and-write**: each argument is written as soon as it is evaluated, so side effects interleave with output (`print(v(1), v(2))` prints `1 eval 2`; CPython prints `eval 1` / `eval 2` / `1 2`); `sep` is evaluated before the first argument, `end` last | all arguments and keywords are evaluated first, then written | `print` is expanded during lowering (`gen_print` in `src/lower/print_call.py`), not a function call. Evaluating everything first is mechanically feasible (temporary slots via `new_temp_slot` + `store_slot`; RC is handled by the lowering temporary-slot retain and statement watermark, no new invariant needed), but the real difficulty is **borrowed values**: lowering treats `list.get`/`field.get` as borrows, and a temporary window in `print(a[0], a.pop())` would dangle. The benefit (visible evaluation order) is disproportionate to the cost (verify borrowed retain rules + larger frame per print statement + separate Starred branch adaptation); rejected, not being fixed. Revisit trigger: value-representation/RC redesign, or real user code breaking because of it |
| Self-referential container equality (`a.append(b); b.append(a); a == b`) | returns `False` (`depth > 32` falls back to identity, does not crash) | raises `RecursionError` | PyAdamas has no interpreter recursion counter (`sys.setrecursionlimit` is not modeled); conservative policy of "report unequal rather than crash". Without this guard it was a stack-overflow segfault (ASan `stack-overflow`) |
| `assert x, "msg"` | raises `AssertionError("msg")`; without a message, `assertion failed` | same as Python (message text matches) | only the string content is kept |
| `except ... as e` | `e` is the exception value object; `e.args` / `str(e)` work; `raise ... from cause` records `__cause__` on flat/builtin exceptions (testable with `is None`) | `e` is an exception object with full `args` / traceback | `args` stores only messages; multi-argument construction is compilable and its elements are stored as strings (`ValueError(1,2,3).args` prints `('1', '2', '3',)` and `args[0] == "1"`); exception values have no traceback object (`e.__traceback__` reports not implemented at `build`); `__cause__` can be tested for None, but `str(cause)` does not return the message (needs re-verification); rich custom exceptions currently reject `raise ... from cause` at compile time (`unsupported`). See [exceptions.md](../design/exceptions.md) |
| Uncaught exceptions | prints a function-level `Traceback (most recent call last)` (normal frames: file:line; generator/coroutine logical frames: function name only), then `pyadamas: uncaught ValueError: msg`, `exit(1)` | traceback + `ValueError: msg`, exit code 1 | no exception-object traceback; inlining attributes frames to the caller; async/generator frames have no suspended line number; `stdlib/traceback.py` explicit `limit=None` follows CPython semantics meaning no frame limit (positional, keyword, and dynamic calls are consistent) |
| Exception types | builtin exception names + inheritance matching; `ValueError("msg")` produces an exception value; `raise e` / `raise ... from` work; custom exception classes support **rich class bodies** (fields, methods, `__init__`, e.g. `class MyError(ValueError)`) and can inherit builtin exceptions or another custom exception | full exception class hierarchy, traceback | rich exception classes work through the normal class mechanism (`tests/run/exception_dunder_values.py` covers it), but do **not inherit the builtin exception value's `args` / `__traceback__` attributes** (`e.args` on a rich instance is a compile error); `str(rich_instance)` uses the default object text (`<Rich object>`), not the inherited exception message; no traceback object. See [exceptions.md](../design/exceptions.md) |
| Runtime errors | `IndexError` / `KeyError` / `ZeroDivisionError` / `OverflowError` / `ValueError` / `AssertionError` are catchable | same exceptions | internal invariant failures / OOM still exit directly |
| `range(a, b, c)` step `c` | inside `for ... in range(...)` it must be an integer literal; used as a value it can be any int expression | any expression | the loop step must be fixed during lowering; range objects evaluate at construction and have no such restriction |
| Default argument that is not a literal | `build` error | evaluated at runtime | defaults are inlined at call sites |
| `*args` | parameter is `list[T]` | parameter is a tuple | lists and tuples have the same representation; `len` / indexing / iteration are consistent |
| Function decorators | `@dec` runs immediately at the definition point; the wrapper must forward with fixed parameters | any callable | no runtime signature information; `*args` forwarding to an unknown decorated target cannot bind |
| `with` | only class instances' `__enter__` / `__exit__`; `__exit__` is called on normal, `return` / `break` / `continue`, and exception paths | full context manager protocol | the `__exit__` return value only has true/false meaning; the exception path passes `(type, message, None)` by default, and passes real exception class/value objects only when language-gaps is enabled (`# pyadamas: lang-gaps` or `PYADAMAS_LANG_GAPS=1`) and the `__exit__` parameter is unannotated / `object` / `Any` / a rich exception class; annotated `str` parameters and `async with` (`__aexit__`) always receive the string slots; the `with` target must be a simple name (complex targets such as `a[0] as x` / `a.b as x` are rejected at compile time), so the target store before handler registration cannot raise |
| `@dataclass` field options (`compare=`, `repr=`, etc.), `InitVar`, and decorator options (`eq=False`, `repr=False`, `init=False`, `order=`, `kw_only=`, `slots=`, `unsafe_hash=`) | rejected at compile time (`build` error) | honoured | field-level options other than `default` / `default_factory`, `InitVar[...]`, and those decorator options are not modeled and fail closed instead of silently generating CPython-divergent methods; `frozen=True` is accepted but immutability is not statically enforced |
| import | local `.py` files and packages (packages need `__init__.py`); relative imports and statically expanded `import *`; `m.x` directly reads/writes module globals; `from m import x` is a snapshot; module aliases cannot be used as values | arbitrary modules/packages, runtime module objects | packages, relative imports, and static `import *` are supported (by non-underscore exports); **the current self-host gate and standalone builds still reject local module/package imports**; static coordinates metadata for resolved modules supports `__name__` / `__file__` / `__package__`; the entry sets `__package__ = None`, `__spec__ = None` and normalizes the entry `__file__` to an absolute path; native `math` provides `__name__` / `__package__` (`math.__file__` is still rejected at compile time); there is no `__loader__` / `__path__` / `__dict__` or module object; importing a class as a main or additional base is supported (fields, overridden methods, `super()`, `isinstance`, literal field defaults, cross-module classmethod `cls(...)` rebinding); dynamic classmethod `cls.x` is still resolved against the declaring class, method values are not supported yet, and subclass `__init__` signatures must be compatible with the base class |
| Module initialization | lazily runs once at the first import; circular imports are compile errors | circular imports and partial initialization are supported | a module that fails initialization is not retried; module objects are not visible |
| Comprehensions | list/set/dict comprehensions expand as loops; generator expressions desugar to a synthesized generator function and are evaluated lazily; comprehensions containing `async for` can suspend inside coroutines; comprehensions containing lambda are rewritten to a generator expression + constructor so loop variables can be captured | same as Python | async list/set/dict comprehensions can only be the root expression of a statement/assignment/`return`; async generator expressions (`(x async for ...)`) are supported and may appear in any expression position; generator expressions in class bodies still construct as lists; a generator expression inside a comprehension cannot reference the loop variable |
| Generators | state machine + heap frame; `for` / `next` / `send` / `throw` / `close` / `yield from`; `yield from` forwards `throw` to subgenerators; `finally` / `__exit__` run across `yield`; suspension points can be in any subexpression, `except` and `finally` bodies; generator/coroutine/async-generator types preserve element/result types across modules; `Generator[Y, S, R]` annotations constrain yielded, sent, and return values separately | full generator protocol | without `Generator[Y, S, R]`, sent values and `yield` expressions are statically unknown (`yield from` can infer the subgenerator's completion value; `StopIteration.value` is not checked) |
| Coroutines / Task / Future | `async def` / `await` reuse generator frames; `asyncio.run` / `sleep` / `gather` / `create_task`; `done()` / `cancel()` / `result()` / `exception()`; multiple waiters for Future and Task, `set_exception`, `add_done_callback`; cancellation cascade; `wait_readable` / `wait_writable` + poll; async generators + `async for` + `async with`; async comprehensions | full asyncio (Task groups, Future callbacks, I/O streams) | `await` may appear in any subexpression and in `finally` bodies (vregs live across suspension are spilled to frame slots by the lowerer); async generators have `asend` / `athrow` / `__anext__` / `aclose`; `aclose` does not await the `async with` `__aexit__`, and a generator collected while suspended inside `async with` does not await exit; Future callbacks run synchronously; `set_exception` accepts an exception value or a message; `exception()` returns an exception value; `CancelledError` is a builtin name; `wait_readable` is not a CPython standard API; `gather` result element ownership follows static types; Task supports multiple waiters; **the event loop is process-global**: only one `asyncio.run` at a time, and a second one (in another vthread) deterministically raises `RuntimeError: event loop is already running` -- no per-vthread event loop, because `loop_ready` / `loop_timers` etc. are GC roots and moving them to TLS would make non-main-M loop objects invisible to main-M GC (an atomic test-and-set deterministic rejection replaced nondeterministic memory corruption/stalls) |
| Recursion depth | limited by stack size (tens of thousands) | default 1000, adjustable | no interpreter recursion check |
| Field initial value `x: int = []` | re-evaluated per construction, independent per instance | class attribute shared by all instances | safer; also avoids the classic mutable-default bug |
| Plain assignment in a class body | class attribute: one shared storage, readable via `C.x` / `cls.x` / `self.x`; subclass assignment is copy-on-write, base unaffected | class body is a separate namespace; attributes live on the class object | other class-body statements like `if` / `for` are still treated as module globals; `obj.class_attr = v` is unsupported (object layout is fixed at compile time) |
| `@classmethod` | supported; entry-module local methods bind `cls` statically and rebind in subclasses; non-entry / cross-module methods use a runtime class object (with vtable and constructor), `cls(...)` constructs the actual subclass, `cls.m(...)` dispatches dynamically | runtime `type(obj)` passed in | cross-module `cls.x` class attributes are still resolved against the declaring class; subclass `__init__` signatures must be compatible with the base class; dynamic classmethod method values are not supported yet |
| Custom method decorators | applied bottom-up at class creation, result stored as a class attribute; `obj.m(...)` calls the wrapper with self as the first argument; inheritance reads the same copy along the MRO; `C.m(obj, ...)` passes self explicitly, `super().m(...)` adds self automatically; dunders routed through `dunder_call` (arithmetic/comparison/str/len/hash/iter/contains), construction (`__init__`), the `with` / `async with` protocol, and `__call__` can also be decorated (decorated methods do not fill vtable slots; call sites fetch the wrapper from the class attribute and add self) | same as Python (the decorator result is bound as a descriptor) | the decorator must return a function with a known signature using fixed parameters |
| Method values `obj.m` / `C.m` | synthesized closure capturing the receiver: plain methods `vcall` (subclass overrides apply), static/class methods `vcall_static`, static/class methods on a class receiver `call_direct`; default and keyword arguments work | same as Python (descriptor binding) | plain method values on a class receiver are unsupported; cross-module / dynamic classmethod method values are unsupported yet |
| Class attributes | declared fields, or fields grown in place by `self.x = ...` | arbitrary attributes can be attached to instances at any time | offsets are compile-time constants; there is no runtime `__dict__` |
| `print(obj)` | calls `__str__` (or `__repr__`) if present, otherwise `<Point object>` | same as Python (default text has module name and address) | default text has no module name or address |
| Protocol dunders | `__str__` / `__repr__` / `__eq__` / `__ne__` / `__len__` / `__hash__` / `__contains__` / `__iter__` / arithmetic and comparison dunders go through the vtable; `in` requires `__contains__`, `<` etc. require comparison dunders, arithmetic requires the corresponding dunder, otherwise a compile error | full data model | `__format__` / `__bool__` / `__reversed__` are modeled (`format()` / f-string format specs, truthiness, `reversed()`); the `other` operand of `__eq__` is limited to unknown or class types; a class defining only `__eq__` without `__hash__` is handled by identity in **typed** dict/set (the unknown domain raises unhashable; see the typed vs unknown domain section below) |
| `random` | MT19937 with the same seed produces the same sequence as CPython; `random` / `seed` / `randint` / `uniform` / `choice` / `shuffle` / `randrange` / `getrandbits` / `gauss` / `expovariate` / `triangular` / `sample` / `choices`, plus `Random` instance methods | full random (`bytes` / `betavariate` / `gammavariate` / `choices` `weights` are unimplemented) | `gauss` / `expovariate` use different algorithms from CPython and their sequences are not guaranteed to match; `getrandbits` accepts 0–63 bits (larger values raise `ValueError` because `int` is signed 64-bit); `randint` over the full int64 range uses CPython's 65-bit rejection draw; `choices` `k` is a keyword argument (same as CPython); an omitted seed uses time + pid |
| `os` / `os.path` | `listdir([path])` (optional, defaults to `"."`), `getenv(key[, default])`, `mkdir` / `rmdir` / `remove` / `unlink` / `rename` / `replace` / `getcwd` / `cpu_count` / `getpid` / `getppid` / `chdir` / `chmod` / `access` / `makedirs` / `umask` / `system` / `urandom`; `stat` / `lstat` with fields `st_size` / `st_mode` / `st_nlink` / `st_mtime_ns` / `st_atime_ns` / `st_ctime_ns` etc.; `walk` (returns `list[tuple[str, list[str], list[str]]]`; sibling directory order matches `dirs`); `open` / `read` / `write` / `close` / `lseek` / `dup` / `fdopen` and `O_*`; `environ` reads and writes back to the process environment; `join` / `exists` / `isdir` / `isfile` / `islink` / `isabs` / `commonprefix` / `basename` / `dirname` / `normpath` / `abspath` / `expanduser` / `splitext` / `realpath` / `getsize` / `getmtime` / `split` / `samefile` / `relpath`; constants `sep` / `altsep` / `linesep` / `F_OK` / `R_OK` / `W_OK` / `X_OK`; keyword calls for common positional parameters (`listdir(path)`, `getenv(key,default)`, `mkdir` / `rmdir` / `remove` / `unlink` / `chdir` / `stat` / `lstat(path)`, `chmod/access(path,mode)`, `rename/replace(src,dst)`, `open(path,flags,mode)`, `walk(top)`, `exists/isfile/islink(path)`, `isdir(s)` / `isabs(s)`) | full os | `environ` reconstructs a snapshot on every access: through static `os.environ` (including the `import os as o` alias), `k=v` item assignment, `+=` / `*=`, `del` (including multiple targets), `pop([default])`, `update(dict)` / `update(k=v, ...)` write back to the real process environment and are immediately visible to subsequent reads / `getenv`; unimplemented forms `clear` / `popitem` / `setdefault` and `update(**d)` are explicitly rejected at compile time; alias assignment `d = os.environ` / `d: dict[str, str] = os.environ` is rejected at compile time (use `dict(os.environ)` to copy, or write `os.environ[k]` directly); `from os import environ` is rejected at compile time (use `import os` then `os.environ`); Win64 case-insensitive/uppercase normalization of keys is not modeled; `walk` returns an immediately materialized list rather than a lazy generator and does not support `topdown` / `onerror` / `followlinks`; `commonpath` is not implemented; keywords not in the list are rejected (`join(path=)`, `makedirs(name=)`, `read` / `write` / `umask` / `commonprefix` etc. are positional-only and do not accept keywords); `getenv` returns `None` when missing; on Win64 `altsep` is `'/'`, `isabs` matches CPython 3.14 `ntpath.isabs` (33 boundary path pairs compared, all equal; differs from 3.11 in version-rule differences on `\x`, `/`, `\\`), `getppid` returns the real parent pid; `st_mtime` / `st_atime` / `st_ctime` are `int`, `st_mtime_ns` / `st_atime_ns` / `st_ctime_ns` are nanosecond integers (on Win64 derived as the seconds field * 1e9, no sub-second precision), `st_ino` is 0; `join` / `relpath` use `'/'` as separator; `OSError` text differs from CPython's platform-specific format (assert the exception type, not the exact text); `os.path` is an independent module alias: `import os.path as p`, `from os.path import ...`, and `os.path.x` after `import os` all work; bare `import os.path` (without `as`) and user package submodule chains `pkg.sub.x` are still unsupported (use `import pkg.sub as s`) |
| `subprocess` | `run` supports `capture_output` / `text` / `timeout` / `check` / `shell` / `cwd` / `input` / `env` (`input` accepts `str` / `bytes`; `env` is a `dict[str, str]` that replaces the child environment entirely), `args` can be `list[str]` or a string; `Popen` supports `shell` / `cwd` / `stdin` / `stdout` / `stderr` (`PIPE` / `DEVNULL` / `STDOUT`) / `env`, methods `wait` (positional or `timeout=`), `communicate` (positional or `input=`), `poll`, `kill` / `terminate` / `send_signal`, attributes `pid` / `returncode` / `stdout` / `stderr` / `stdin`; `run` with `text=True` normalizes captured output `\r\n` -> `\n`; `Popen` handle destruction no longer kills still-running children (fire-and-forget); `TimeoutExpired` / `CalledProcessError` / `SubprocessError` support bare-name catch, `from subprocess import ...` (without `as`), and `except subprocess.X` / `sp.X`; supports `from subprocess import run, Popen` (with `as` aliases) and `from subprocess import PIPE, DEVNULL, STDOUT` | full subprocess | captured streams are always `str` (`text=False` does not return `bytes`; when `text` is not enabled, `\r\n` folding is not performed; `communicate` does not fold newlines); `Popen.returncode` is statically `int` and returns `0` instead of `None` while the child has not exited (use `p.poll() is None` to test liveness); `communicate()` returns `""` rather than `None` for streams without a pipe, typed as `tuple[str, str]`, and a second call does not cache the first result; `input` is pumped concurrently with stdout/stderr draining (including wrapped `.stdout` / `.stderr` file objects); `input` together with a non-default `stdin` raises `ValueError`; `preexec_fn` / `encoding` / `errors` / `start_new_session` / `communicate(timeout=)` are not implemented, and passing these unsupported keywords is explicitly rejected at compile time (not silently ignored); exception attributes such as `.returncode` are not supported; using `as` aliases on exception from-imports and then `except alias` is not supported; timeout / `CalledProcessError` `str(e)` text differs from CPython; a timeout kills only the direct child process, not a process group (`start_new_session` is not implemented) and `TimeoutExpired` carries only a message (no `.stdout` / `.stderr`); a `shell=True` single string is handed to the shell as-is (no quoting or escaping is added); POSIX exec failure exits with code 127, while Win64 `CreateProcessW` failure raises `OSError` |
| `time` | `time` / `monotonic` / `perf_counter` / `sleep`, in seconds | full time | no `localtime` / `gmtime` / `strftime` / `mktime` |
| `string` | constants, `Template` substitution and `capwords()`, shipped as `stdlib/string.py` with the compiler; constants are pure PyAdamas, `capwords` uses a single-pass intrinsic | full string | subset; `capwords` scans in a single pass and allocates one output string |
| `itertools` | native `chain` / `repeat` / `islice` / `product` / `permutations` / `combinations` / `combinations_with_replacement` / `zip_longest` / `accumulate` plus `stdlib/itertools.py` extension layer (`takewhile` / `dropwhile` / `filterfalse` / `starmap` / `tee` / `chain_iterables`), statically specialized per argument (or taking lists), returning lists; `chain` arguments must statically be `list` (non-list iterators fail closed at compile time; generators are no longer silently read as lists) | full itertools | eagerly evaluated, no lazy iterators; `islice` only accepts `(x, stop)`; `zip_longest` pads with `None` using `Optional[T]`; Optional elements in container repr print as **bare values** (`[(1, 'a'), (2, None)]` displays as `[(1, a), (2, None)]`); `starmap` accepts rows of 0–8 arguments; classic `__iter__` / `__next__` iterators can be passed to `chain.from_iterable` / `islice` (also materialized immediately; see the classic iterator row below) |
| `collections` | `Counter` / `most_common`, `OrderedDict()` (dict is already ordered), `deque([iterable[, maxlen]])` with append / appendleft / pop / popleft / rotate / clear / extend / extendleft / remove / count / index / insert / reverse / copy + `len` / indexing / iteration / `.maxlen`, `defaultdict([factory[, initial]])` (factory limited to builtin zero-argument types) | full collections | no `namedtuple`; `Counter` returns a plain dict; `OrderedDict` only supports empty construction; `defaultdict`'s `default_factory` attribute is unreadable and its static type is still a plain dict; deque only adjusts references when elements are definitely heap types (string elements may leak, never crash); **deque does not support float elements** (a compile-time error; previously `deque([1.5])` segfaulted on iteration and subscripting silently yielded 0.0 because the raw double bit pattern was stored as int; the runtime also guards unknown paths with a `TypeError`); when `maxlen` is omitted, `.maxlen` returns **-1** (not `None`) |
| `functools` | native `reduce` / `wraps` / `partial` / `lru_cache` (decorator) plus `stdlib/functools.py` extension layer (`WRAPPER_ASSIGNMENTS` / `WRAPPER_UPDATES` matching CPython 3.14, `update_wrapper`, `cache`, `cmp_to_key`) | full functools | `partial` cannot be applied to `*args` / `**kwargs` functions or method values; `lru_cache` only supports plain functions (not methods, not zero-argument functions), keys are limited to `int` / `bool` / `float` / `str`, the cache is unbounded and ignores `maxsize`; `wraps` only works as a decorator (does not model `__name__` / `__doc__`; skipped entirely in decorator chains); `update_wrapper` returns `wrapper` as-is; `cache` is an identity decorator (does not cache — use native `lru_cache(maxsize=None)`); `cmp_to_key` returns `_Key` instances compared via `__lt__`; `reduce` with float elements requires f's parameter to be float; classic `__iter__` / `__next__` iterators can be passed to `reduce` (see the next row) |
| Classic `__iter__` / `__next__` iterator materialized consumption | when `__iter__` returns a non-generator class instance whose class defines `__next__`: the first batch supports `list()` / `tuple()`, the second extends to `set` / `frozenset` / `sorted` (including `reverse`, `key=len`) / `sum` (including `start`, int/float elements) / `any` / `all` / `min` / `max` (including `key=len`) / `zip` / `enumerate`, `dict(pairs)` (`__next__` annotated `-> tuple[K, V]` yields static `dict[K, V]`; without a return annotation it is `dict[unknown, unknown]`) / `dict.fromkeys`, `functools.reduce`, eager `map` / `filter`, list/set/dict comprehensions (including `if` filters, nested/multi-level `for`, loop targets unpacking yielded tuples), and `itertools.chain.from_iterable` / `islice` | lazy iterator protocol: consumers call `next` on demand; `reversed` / `TypeError` etc. happen at runtime | all the above entry points **materialize/consume immediately** at the call site and do not build a lazy iterator wrapper: (1) `map` / `filter` / `zip` / `enumerate` / `chain` / `islice` return lists, and calling `next()` on their result is unsupported (CPython returns a lazy iterator); (2) truncated consumption of a single-pass source (e.g. `zip(it, [7, 8])` taking only 2, or `islice` truncation) exhausts the source iterator in PyAdamas, while CPython consumes only the needed prefix, so the remaining state differs; infinite iterators cannot be passed to these entry points; (3) `reversed(it)` on a pure iterator without `__reversed__` is rejected at **compile time** (`unsupported: reversed() over iterator without __reversed__`); CPython raises `TypeError` at runtime; (4) classes with `__iter__` but no `__next__` fail closed at compile time in these consumers (`iter(it)` returns a non-iterator); CPython raises `TypeError` at runtime; (5) `any` / `all` boolean results match CPython, but `gen_agg_seq` first materializes the iterator completely into a list and then loops for truthiness (consistent with the existing user-class iterable `any` / `all` path) and **does not short-circuit the number of underlying `__next__` pulls** (measured with `any(it)` on a sequence `Sc` whose first 2 items are falsy and subsequent items are increasing non-zero ints: CPython stops after 2 pulls, PyAdamas calls `__next__` 6 times: 5 elements + 1 `StopIteration`); (6) tuple/starred unpacking of the iterator object itself (`a, b = it`, `a, *r = it`) and `iter(callable, sentinel)` are not supported yet (compile-time rejection). Regressions: `tests/run/self_iterator_list_tuple.py`, `tests/run/self_iterator_consumers.py`, `tests/run/self_iterator_comprehensions.py`, and `tests/fail/self_iterator_*.py` |
| `datetime` | `date` / `datetime` construction (years 1–9999), naive microsecond arithmetic, `now` / `today`, fields, `isoformat` / `strftime` (including `%f`) / `weekday`, `replace` on `date` / `datetime`; `timedelta` construction, fields, `total_seconds()`, addition/subtraction, multiply/divide by integers, negation, comparison and printing | full datetime | no time zones and no `fromtimestamp`; chained class methods such as `datetime.datetime.now()` are unsupported; use `datetime.now()` |
| `pathlib` | `Path` construction, `/` operator, `str(p)`, `name` / `stem` / `suffix` / `parent` / `parents` / `parts`, `exists` / `is_file` / `is_dir` / `is_absolute`, `read_text` / `write_text` / `read_bytes` / `write_bytes`, `iterdir` / `glob` / `mkdir`, `joinpath` / `relative_to` / `resolve` / `absolute` / `touch`, `unlink` / `rmdir` / `with_suffix` | full pathlib | `glob` supports `*` / `?` / `**`, not character classes `[...]`; `mkdir` only accepts keyword arguments (same as CPython); `parents` returns a subscriptable/iterable `list[pathlib.Path]` (absolute/relative/root/`.` order matches CPython; Win64 preserves the input separator style) |
| `heapq` / `bisect` / `binascii` | pure PyAdamas implementations; `heapq` push/pop/replace plus `nlargest`/`nsmallest` (with `key=`), `merge` (with `key=`/`reverse=`), and CPython 3.14 `*_max` variants; `bisect` left/right search and insort (with `key=`); `binascii` `hexlify`/`unhexlify`/`b2a_hex`/`a2b_hex` (`sep=`, `bytes_per_sep=`), `a2b_base64` (`strict_mode=`)/`b2a_base64`, `crc32`/`crc_hqx` | full modules | `heapq` core heaps only accept `list[int]` (`list[float]` rejected at compile time) and `merge` takes lists and returns a list; `bisect` only accepts sorted `list[int]`, with omitted `hi` (default `-1`) meaning end of list and explicit `hi=0` meaning an empty range (`key=` applies to list elements only except in `insort`); `binascii` CRC uses pure-Python lookup tables and `hexlify`/`a2b_hex` accept `bytes` or ASCII `str` |
| `base64` / `hashlib` / `hmac` | `base64`: b64/urlsafe/standard/`b16`/`b32`/`b32hex`/`encodebytes`/`decodebytes` (`altchars=`, `validate=`, `casefold=`, `map01=`); `hashlib`: `md5` / `sha1` / `sha224` / `sha256` / `sha384` / `sha512` / `sha3_224/256/384/512` / `shake_128/256`, `new`, `file_digest`, `pbkdf2_hmac`, `copy()`, `algorithms_guaranteed`/`algorithms_available`; `hmac`: `new` + `update` / `digest` / `hexdigest` / `copy` + `compare_digest` | full modules | `base64` accepts `bytes` or ASCII `str` (non-ASCII raises `ValueError`) and lacks `a85`/`b85`/`z85`; `hashlib` accepts `usedforsecurity=` as a no-op, uses native `__pa_sha256` for SHA-256 and pure PyAdamas for the other digests, and lacks `blake2b`/`blake2s`/`scrypt`; `hmac.new` accepts normalized digest names and known `hashlib` constructors (matched by identity), not module objects (omitting `digestmod` raises `TypeError`) |
| `logging` / `statistics` / `textwrap` / `operator` | `logging`: level constants, `getLevelName`/`addLevelName`/`getLevelNamesMapping`, `basicConfig`, `getLogger`, `Logger`, `Handler`/`StreamHandler`/`FileHandler`/`NullHandler`, `Formatter`, printf-style `%` formatting; `statistics`: `mean`/`fmean`/`median`/`median_low`/`median_high`/`median_grouped`/`mode`/`multimode`/`pvariance`/`variance`/`pstdev`/`stdev`/`harmonic_mean`/`geometric_mean`/`quantiles`/`covariance`/`correlation`/`linear_regression`; `textwrap`: `wrap`/`fill`/`dedent`/`indent`/`shorten` and `TextWrapper` (CPython 3.14 options); `operator`: arithmetic/comparison/logical/container wrappers and `itemgetter` | full modules | `logging` `Formatter` takes `(levelname, name, message[, levelno])` instead of a `LogRecord` (stack-frame fields render empty/`0`), lacks `Filter`/`LoggerAdapter`/`raiseExceptions`, and falls back to `LEVEL:name:message` on `sys.stderr` without a handler; `statistics` uses `float` + `math.fsum` (no exact rational intermediates, so a few cases differ by 1 ulp from CPython); `textwrap` word characters are ASCII-only and `max_lines = -1` is the unlimited sentinel; `operator` has no `attrgetter` |
| `linalg` | `matmul` / `matmul_into` / `matvec` / `axpy` / `scal` / `norm` / `transpose` / `dot`, wrapping OpenBLAS, data flattened in row-major order | -- (PyAdamas-specific module) | requires OpenBLAS installed on the system; invalid dimensions or too-short input raise `ValueError` |
| `slice` / `vars` / `dir` | `slice()` only in subscript position (desugared to slice syntax); `vars(obj)` returns the field dict (values uniformly unknown), **including dynamic attributes attached via setattr**; `dir()` lists member names | full semantics | no runtime slice object; `vars()` without arguments (locals) is unsupported; `dir(module)` is unsupported |
| `json` | `dumps(obj, indent=n, sort_keys=True)` / `loads(text, sample)`; default separators `", "` / `": "`; `loads` uses the static type of sample to determine the target structure | full json | no `separators` / `ensure_ascii` / `default`; `loads` requires sample (`None` parses null); only covers int/bool/float/str/None/list/dict/fixed-length tuple; dict values must have a uniform type (mixed values cannot infer a static type) |
| `csv` | `reader(f, ...)` returns `list[list[str]]`; `writer(f, ...)` with `writerow` / `writerows`; `DictReader` (function returning `list[dict[str, str]]`), `DictWriter` (with `restval`/`extrasaction`), `DictWriterText`; `delimiter`/`quotechar`/`quoting`/`lineterminator`/`escapechar`/`doublequote`/`skipinitialspace`; `QUOTE_*` constants and `Error(ValueError)` | full csv | `reader` and `DictReader` accept a `.read()` object (file, `io.StringIO`) or a `list`/`tuple` of `str`, and read eagerly; `QUOTE_NONNUMERIC` does not convert read fields to numbers (they stay `str`); `QUOTE_NONE` without `escapechar` raises `csv.Error`; `DictReader` has no `.fieldnames` or `restkey`; `csv.Error` is caught as `ValueError` across modules |
| `argparse` | `ArgumentParser` (`prog` / `description` / `epilog` / `add_help` / `allow_abbrev` / `usage` / `argument_default` / `parents` / `exit_on_error`), `add_argument` (`store` / `store_true` / `store_false` / `store_const` / `append` / `append_const` / `extend` / `count` / `help` / `version` and `action=argparse.BooleanOptionalAction` class objects; `nargs` `None` / `?` / `*` / `+` / `N`; `type` int/float/str/bool/custom functions/Path/`FileType`/callable instances; choices/default/required/metavar (including tuples matching the `nargs` length)/dest/help/const), positional arguments, negative integer and negative float argument values, `--long=value`, short option bundling, `--` separator, unique prefix abbreviation (ambiguous errors keep the full `--tok=val`), multi-option error labels joined with `a/b`, `parse_args` / `parse_known_args` / `parse_intermixed_args`, subcommands `subparsers` (dest/required/aliases/set_defaults etc.), mutually exclusive groups and argument groups, `exit_on_error=False` (argument-level errors raise `ArgumentError`), `RawTextHelpFormatter` and `ArgumentDefaultsHelpFormatter`, `Namespace` (dynamic attribute read/write/getattr/setattr/hasattr/vars/in/repr), usage/help layout, error/exit (exit code 2) | full argparse | `exit(2)` goes through C `exit` (not caught by `except SystemExit`; error paths assert rc=2 with a child process); help width is fixed at 78 and long usage line breaks differ from CPython 3.11 (e.g. the `-n, --num NUM` invocation form; CPython 3.11 uses `-n NUM, --num NUM`); `type` conversion failure messages use the type name `value` (functions have no `__name__`); the four builtin name strings `type="int"` / `"float"` / `"str"` / `"bool"` are accepted as builtin converters because of boxing and `type=int` being the same shape (other non-callable strings/numbers raise `ValueError`); string `action="BooleanOptionalAction"` raises `ValueError` (pass the class object); positional tuple `metavar` `format_help` outputs non-crashing text (CPython 3.11 itself raises); `prefix_chars` supports custom prefixes (single-prefix bundling / exact multi-character options, double-prefix long options and unique prefix abbreviation); `fromfile_prefix_chars` supports line-by-line/recursive file reading and `convert_arg_line_to_args` (file read failure raises `ArgumentError`); `conflict_handler` supports `error` / `resolve` (`resolve` removes conflicting option strings of the old action and drops the action when no option strings remain; invalid values raise `ValueError` at construction); custom `Action` subclasses are not dispatched (explicit `ValueError` at construction, not silently treated as store); single-prefix multi-character options do not support abbreviation; see [dynamic-representation.md](dynamic-representation.md) for details |
| `configparser` | `ConfigParser` / `RawConfigParser` / `SectionProxy`: `read`/`read_string`/`read_file`/`read_dict`, mapping protocol (`c['sec']`), `sections`/`options`/`has_section`/`has_option`, `get`/`getint`/`getfloat`/`getboolean` (raw/fallback/vars; `_UNSET` sentinel keeps omitted `fallback` distinct from explicit `None`), `items`/`set`/`add_section`/`remove_section`/`remove_option`, `defaults`/`write`, strict duplicate detection, continuation lines / blank lines / full-line comments, `BasicInterpolation` `%(key)s` (10-level depth limit) | full configparser | `allow_no_value`, custom `delimiters`/`comment_prefixes`/`inline_comment_prefixes`, `empty_lines_in_values=False`, `dict_type`, `converters`, `ExtendedInterpolation`, `popitem`, `allow_unnamed_section`/`UNNAMED_SECTION`, and error object `.section`/`.option`/`.source` attributes are not implemented; `SectionProxy` is freshly created on each `c['sec']`; `strict=False` still raises `ParsingError` on syntax errors |
| `tomllib` | `loads` / `load` (`io.BytesIO` or binary `file`) / `TOMLDecodeError`; TOML v1.0.0 strings, multiline strings, escapes (`\u`/`\U`), dec/hex/oct/bin ints, floats (`inf`/`nan`, `parse_float`), dates/datetimes/offset datetimes/local times, arrays, inline tables, dotted keys, `[table]` / `[[array_of_tables]]` with strict redefinition checks | full tomllib | integers limited to signed int64 (out-of-range raises `TOMLDecodeError`); temporals return `tomllib.LocalDate`, `tomllib.LocalDateTime` (preserving the parsed RFC 3339 `offset` string), and `tomllib.LocalTime` because native `datetime.date`/`datetime.datetime` are untagged inside `dict[str, object]` and there is no `datetime.time`/`tzinfo` (construct `datetime.date(d.year, d.month, d.day)` / `datetime.datetime(...)` at the call site if native values are needed); fractional seconds truncate to microseconds |
| `ipaddress` | `IPv4Address` / `IPv6Address` (128-bit `big`, RFC 5952 compression, zone IDs, `ipv4_mapped`/`sixtofour`/`teredo`), `IPv4Network` / `IPv6Network`, `IPv4Interface` / `IPv6Interface`, `ip_address`/`ip_network`/`ip_interface`, `v4_int_to_packed`/`v6_int_to_packed`, `summarize_address_range`, `collapse_addresses`, Python 3.14 private/global/reserved tables | full ipaddress | `hosts()`, `subnets()`, `address_exclude()`, `summarize_address_range()`, and `collapse_addresses()` return eager lists rather than lazy generators; use `addr.__int__()` instead of `int(addr)` (PyAdamas does not lower `__int__` on custom classes); cross-version `==` returns `False`, ordering raises `TypeError` |
| `http` / `http.client` / `http.server` | `HTTPStatus` constants (CPython 3.14), `HTTPMethod`, `status_phrase`/`HTTP_PHRASES`; `http.client.HTTPConnection`/`HTTPResponse`/`HTTPException` hierarchy (Content-Length, chunked, EOF, keep-alive, HEAD/1xx/204/304, CRLF/header-limit guards); `http.server.HTTPServer`/`BaseHTTPRequestHandler`/`SimpleHTTPRequestHandler` (traversal-safe) built on native `net` | full http | `HTTPStatus` exposes plain `int` constants (use `status_phrase(code)` for phrases); `HTTPSConnection` raises `NotImplementedError` (use `urllib.request` for TLS); `http.server` is single-threaded synchronous (cooperates with vthreads via `net.wait_readable`), dispatches known verbs explicitly (`do_GET`..`do_PATCH`, else 501), and requires a handler factory callable `(fd, addr, srv)` rather than a bare class object |
| `gzip` / `zlib` | gzip: compress (byte-identical to CPython, mtime=0 default) / decompress (multi-member / zero padding / FEXTRA / FNAME / FCOMMENT / FHCRC / CRC / ISIZE validation) / open / GzipFile (rb/wb/rt/wt, read/readline/readlines/iteration/write/close/tell/context manager); zlib: compress/decompress/crc32/adler32/error; native system zlib (cimport + C glue) | full gzip/zlib | GzipFile reads and writes whole (not streaming); append/create modes and fileobj are not implemented; zlib wbits is fixed at 15, no compressobj; `print(bytes)` writes content directly (comparison uses hexlify); see the [standard library guide](../guide/stdlib.md) for details |
| `math.fsum` | Shewchuk exact summation for `list[float]`; `list[int]` errors at build | CPython accepts any numeric iterable | only accepts `list[float]`; the result is correctly rounded |
| `re` | `compile` / `search` / `match` / `fullmatch` / `findall` / `finditer` / `sub` / `subn` / `split` / `escape` / `purge`, Pattern/Match methods, capture closure order, empty-match retry, `I` / `M` / `S` flags; backtracking VM | full re | v2 supports backreferences, four-direction lookarounds, atomic groups, possessive quantifiers, and inline flags; `findall` returns a single capture directly; with multiple captures a statically traceable literal or compiled `re.Pattern` returns tuples, while untraceable dynamic patterns still return the whole match, `split` inserts capture groups in order; conditional groups and Unicode property classes are still unsupported; strings match by bytes; `Match.groups()` returns `list[str]` (CPython returns a tuple) |
| `bytes` | literals / indexing / slicing / `+` / `in` / comparison / `decode` / `encode`; adjacent literals implicitly concatenate; `for c in b"..."` yields int; `list` / `tuple` / `sum` / `min` / `max` / `any` / `all` / `sorted` / `enumerate` also accept bytes; printf-style `%` (`d/i/u/x/X/o/f/F/e/E/g/G/s/r/c`, `%%`, flags/width/precision); methods `upper` / `lower` / `strip` / `lstrip` / `rstrip` / `replace` / `find` / `rfind` / `count` / `index` / `split` / `splitlines` / `startswith` / `endswith` / `join`, where `count` / `index` support `start` / `end` range semantics; `bytes(n<0)` raises `ValueError` | full bytes | `%` does not support `#` prefix, mapping keys, or treating a list as a multi-argument tuple; cannot mix with `str`; `bytes` annotations and cross-module signatures now preserve the type; `bytearray` / `memoryview` have no independent object model yet; `decode` / `encode` support `utf-8` / `ascii` / `latin-1` (including common aliases) and `strict` / `replace` / `ignore`, arguments are evaluated once in source order, unsupported encodings raise `LookupError`, unknown `errors` names lazily raise `LookupError` only when an error occurs; other encodings (e.g. utf-16) and error handlers (e.g. xmlcharrefreplace) are not implemented; `bytes` construction does not yet accept `set` / generators |
| Method calls | through the vtable, fixed cost | through `__dict__` / descriptors | no devirtualization, no inlining |
| Memory reclamation | reference counting + generational collection (minor trial-deletion / major mark-sweep) | generational GC | cycles and unknown leaks are reclaimed lazily by GC; major scan covers global roots, exceptions, the temporary stack, known heap slots in frames and conservative roots, registers, and suspended virtual threads; `__del__` is called when RC drops to zero; GC cycle collection does not call it and reentrant calls are skipped; **an exception raised in `__del__` aborts immediately**, whereas CPython prints `Exception ignored` and continues -- see the `__del__` section in [language.md](language.md); basic weakref is supported, manual release is not |
| Closure capture | cells captured by reference; a nested function's direct self-reference uses the current closure | cells captured by reference, late binding | when the parent scope later rebinds the function's own name, PyAdamas still points to the original closure; mutually recursive closure cycles are reclaimed by GC |
| `lambda` | desugars to a synthesized nested `def` inserted before the statement | creates a new function object on each evaluation | call/capture semantics match; lambdas in conditions/loops are created only once, so object identity and creation timing differ slightly |
| `nonlocal` | must be explicitly declared; assignment resolves to the nearest enclosing function | same as Python | without `nonlocal`, assignment is a local variable |
| Dict / set | open-addressing table preserving insertion order; keys hashed/compared by static type; dynamic keys in `dict[object]` / `set[object]` support `None` / `bool` / `int` / `float` / `str` and merge by Python equality/hash (`None` is distinct; `False` / `0` and `True` / `1` share keys) | dict/set, any hashable | unknown keys in an empty dict compare by machine word; non-dynamic key slots still have no per-value generic type tag and cannot mix arbitrary keys |
| `d[k]` missing | panics `KeyError: key not found` | raises `KeyError(key)` | the runtime error message does not include the key content |
| `d == e` / `s == t` | element-wise comparison (dict is order-independent; isomorphic nested containers are compared layer by layer) | deep comparison | falls back to pointer comparison when element types differ (heterogeneous containers) |
| `print(d)` / `print(s)` | prints contents (`{'a': 1}` / `{1, 2}`) | prints contents | still prints `<dict object>` / `<set object>` placeholders when element types are unknown (heterogeneous containers) |
| dict/set methods | `get` / `keys` / `values` / `items` / `update` / `add` and deletion methods `pop` / `remove` / `discard` / `clear` / `popitem` are available | full methods | `keys()` etc. return lists rather than views; deletion uses tombstones + insertion-order doubly linked list, amortized O(1); `popitem` is fixed LIFO; `set.pop` always takes the last inserted item |
| `d.get(k)` missing | returns `None`; dynamic values and `int`, `bool`, `float` dicts can distinguish missing from zero | returns `None` | `int \| None` uses the `pa_dyn_none()` singleton box to distinguish `None` from `0` (compiler-issues #20, see [known-issues.md](known-issues.md)); `Optional[bool]` / `Optional[float]` distinguish both zero values from None using boxes, see [dynamic representation](dynamic-representation.md) |
| `None` and `0` | distinguished in the dynamic `object` / `unknown` domain: `None` is the process-unique immutable `JSONNULL` singleton box, `True` / `False` are the unique immutable `JSONBOOL` singleton boxes, and integers including `0` / `1` stay bare machine words; static `int \| None` uses the same `pa_dyn_none()` singleton box (normal builds; `--mode=canonical` keeps the old shape) | completely different | the historical "untagged same machine word" root cause is closed in the dynamic domain; nullable booleans and floats use boxed payloads in 8-byte slots without a 16-byte `PaDynamic` ABI migration, see [dynamic-representation.md](dynamic-representation.md) |
| Slicing | str by code points, bytes by bytes; list/tuple return new containers, semantics same as CPython | same as Python | `step == 0` panics; unknown element types only do conservative GC |
| Slice assignment | list only; step 1 can change length; extended slice length must match; right side can be str | any mutable sequence, any iterable RHS | no generic iteration protocol; tuple is immutable and rejects assignment |
| `range` | lazy object (`range[int]`) storing only bounds; immutable; assignment is a compile-time error | lazy object, immutable; assignment is a runtime TypeError | static types know range is immutable and reject at typecheck (message matches CPython) |
| `shutil.rmtree` | plain recursive removal: `lstat`-based symlink check, then `listdir` and per-entry `unlink` / recursion; a static symlink is detected and refused, never followed | CPython 3.12+ uses fd-based race-free removal (`os.scandir` with `dir_fd`) | **accepted TOCTOU boundary**: if a directory inside the tree is swapped for a symlink between the entry `lstat` check and the following `listdir` / per-entry operations, the removal can act through the link on files outside the intended tree. Do not call `rmtree` on a directory whose parent or children can be written by untrusted or shared users; create the tree to be removed under a private directory writable only by the current user. `onerror` / `onexc` are not implemented and `ignore_errors=True` also hides these failures. See [known-issues.md](known-issues.md) |
| `socket` / `net` (Win64) | Winsock2 streams with the same API as POSIX; `socketpair()` is emulated with a loopback TCP pair; blocking socket calls inside vthreads temporarily toggle `FIONBIO` and yield on `WSAEWOULDBLOCK`; a `poll` compatibility layer maps handles | POSIX `AF_UNIX` `socketpair`, per-fd non-blocking state, `poll` on pipes / files / ttys | **accepted Windows boundaries**: (1) `FIONBIO` is shared per-socket state, so one socket must not be used for concurrent blocking calls from several OS threads (`PYADAMAS_VT_M>1`); explicitly non-blocking sockets (`setblocking(False)`) do not toggle it. (2) `socketpair()` binds a temporary `127.0.0.1` listener and connects to it; the accepted peer's address and port are validated against the connecting socket and mismatches are closed and retried, but a local process racing the ephemeral port can still cause accept retries -- it is not a private channel against hostile local users. (3) `poll` reports non-socket handles (pipes, files, CRT fds) as ready for the requested `POLLIN` / `POLLOUT` without checking for data or EOF, so readiness can be spurious and readers must tolerate empty results / `EAGAIN`. (4) the network wait helpers (`wait_readable` / `wait_writable` and the socket layer) slice a finite timeout with `poll(0)` + `pa_vt_sleep(1)` so a vthread yields, but the generic `pa_vt_wait_fd` finite-timeout path still calls `poll` directly and blocks the whole M scheduler thread (no current caller passes a finite timeout to it); only infinite waits yield in that generic path (design note in [net.md](../design/net.md)). See [known-issues.md](known-issues.md) for workarounds |

Strings are stored as **UTF-8 with code-point semantics**: `len`, indexing,
slicing, iteration, methods, and format widths all count code points; `len` is
still O(1) (the code-point count is cached in the object header; literals are
computed at compile time), and `bytes` is byte-oriented throughout. The
byte-length accessor is the builtin `len_bytes(s)` (O(1)).

Remaining differences (all affect non-ASCII only):

- Non-ASCII case mapping and Unicode character categories are not implemented
  (`"\u4e2d".isalpha()` is still `False`; word boundaries in
  `"\u4e2da\u6587".title()` treat non-letters as boundaries);
- `str.strip()` default whitespace still recognizes only the six ASCII
  whitespace characters, not Unicode whitespace;
- `re` `\w`, character classes, and case folding remain ASCII-only;
- `chr()` rejects surrogate code points (0xD800-0xDFFF, cannot be encoded as
  UTF-8); CPython allows them;
- `open(..., 'rb').read()` still returns raw bytes as `str` (the content may not
  be valid UTF-8); such objects are constructed as "byte-transparent strings"
  (`len` equals the byte count);
- `bytes` and `str` comparison compares bytes (CPython returns `False`), because
  both share the same runtime representation without type tags.

### Narrowing of `T | None` and "may be None" Diagnostics

- `T | None` (including `typing.Optional[T]`) **narrows** after a None check:
  `if x is not None:`, `if x is None: ... else:`, `if x is None: return` (early
  return), `if xs:`, `assert x is not None`, short-circuit `a and b`,
  `while x is not None:` loop bodies, and attribute access after
  `if self.x is not None:`. Design details and implementation notes are in
  [type-narrowing.md](type-narrowing.md).
- Using a value without checking for None (arithmetic, ordering comparisons,
  attributes, subscripts) reports a compile-time error:
  `error: 'x' may be None here; check it first (if x is not None:) or use assert`.
  Function arguments are exempt (`assignable` remains permissive in the reverse
  direction for `Optional[T]`).
- Narrowing only changes static types; the runtime representation is unchanged
  (still 8 bytes). Cross-module unions/Optional degrade to unknown (interfaces
  do not serialize member tables), which is a known boundary.

### Union Types and the Unknown Domain

`A | B` annotations: within the numeric tower (`int | float`, `int | big`)
values are still promoted by `join` (float and big respectively); combinations
whose members are not mutually assignable (`int | str`, `Fraction | int`) are
kept as a **union type**, and assignment/argument passing checks each member
individually -- **the only implicit conversions are int->float and int/big->big;
float can never enter an int/big member**.

Limitation (same root cause as the rejected Fraction mixed arithmetic): **unions
have no runtime tag**. `isinstance(x, int)` returns **False** for integers inside
unknown/union (boxed floats can be recognized by `isinstance(x, float)`).
Therefore "use isinstance in stdlib to separate int/big/float" does not work:
unboxed double and int are both bare words, and a misjudgment reads a double bit
pattern as a BigInt pointer (that is why `Fraction + 0.5` used to print a
different number each time). Supporting mixes such as `Fraction + int` requires
numeric promotion in the typechecker or runtime tags on unions; library code
cannot use isinstance as a fallback.

**Cross-module**: unions in function signatures are **not serialized across
modules** (`enc_type` still uses the unknown code for Unknown with a member
table), so `from lib import take; take(1.5)` is still accepted. The direction is
"check is wider than build", consistent with "prefer a missed report over a
false positive", but be aware of this boundary: tightening cross-module checking
requires interface serialization to carry member tables.

### `re` Anchors and `pos`/`endpos`

- `Pattern.match(s)` / `re.match(pat, s)` match from **offset 0** (equivalent to
  an implicit `\A`); only `search` scans; `fullmatch` additionally requires
  consuming to the end of the string. `\A` / `\Z` / `\z` are anchors (consistent
  with CPython 3.14); `^` / `$` are still line start/end.
- **Unsupported**: `Pattern.match(s, pos)` / `search(s, pos, endpos)` with
  position arguments. Both `Pattern.*` and module-level `re.*` accept only 1 text
  argument; extra arguments are a compile-time error (not a runtime TypeError).
  Slice first to apply an offset.
- `Match` objects' `str()` / `repr()` do not yet have CPython's
  `<re.Match object; span=(0, 3), match='abc'>` form (the object address is
  printed); the `group` / `groups` / `span` / `start` / `end` accessors work.

### Binary-Mode File read/write Semantics

`open(path, "rb")` returns a file that reads and writes **bytes at runtime**, but
its value type is **str**:

- `f.read(n)` / `f.readline(size)` return a "byte-counted str" (byte-transparent):
  the length is the byte count, the content is raw bytes, and no newline
  translation is done; `f.readlines()` similarly returns `list[str]`.
- `f.write(s)` only accepts str and writes its raw bytes; **`f.write(b"...")` is
  a compile-time error** `write() expects a string argument`.
- Therefore `f = open(p, "rb"); x: bytes = f.read(5)` reports
  `annotated as 'bytes' but assigned 'str'`.

**Why it is not switched to bytes yet** (decision: rejected for now): CPython's
`open(..., "rb").read()` returns `bytes`, and switching to bytes is the right
direction, but it requires three things together; doing any one alone is an
unsafe half-measure:

1. **Runtime**: `pa_file_read/readline/readlines` return `PyAdamasBytes*` in the
   `f->binary` branch (currently `str_new_bytes`); `pa_file_write` accepts bytes;
   all four paths in `rt_file.c` must be consistent;
2. **Types and lowering**: add a `binary` flag on `File` (`Type`) (inferred from
   the literal mode of `open(..., "rb")`), read/readline/readlines return bytes,
   write accepts bytes -- otherwise "type bytes, value str" makes str operations
   read a bytes object as a string (a memory-corruption class error);
3. **Consumers**: `pya-lsp`'s `lsp_protocol.py` currently writes
   `body: str = inp.read(length)`; after switching to bytes, that line must first
   become `bytes` + `.decode()`, or the LSP itself will not compile.

Until step 3 is done, PyAdamas keeps "binary mode = byte-counted str" and
documents it here; minimal repro: `f = open(0, "rb", 0); chunk2: bytes = f.read(5)`
(both check and build report a type error; at runtime the value is str). When
the decision changes, this page must be updated too.

### Deliberate Contract: Float True Division Follows IEEE 754

| Expression | PyAdamas | CPython |
|---|---|---|
| `1.0 / 0.0` | `inf` | `ZeroDivisionError` |
| `-1.0 / 0.0` | `-inf` | `ZeroDivisionError` |
| `0.0 / 0.0` | `nan` | `ZeroDivisionError` |
| `1 / 0` (int operands; `/` result type is float) | `inf` | `ZeroDivisionError` |
| `1.0 // 0.0` / `1.0 % 0.0` | `ZeroDivisionError` | `ZeroDivisionError` |
| `0.0 ** -1.0` | `ZeroDivisionError` | `ZeroDivisionError` |
| `1 // 0` / `1 % 0` (integer path) | `ZeroDivisionError` | `ZeroDivisionError` |

Float true division emits `divsd` directly with no zero check, so IEEE 754
produces `inf` / `nan`; it is **deliberately not changed** to raise
`ZeroDivisionError`, because adding a per-division zero check would tax every
float division on the hot path. Float `//`, `%`, and `**` go through checked
runtime helpers and raise `ZeroDivisionError`, as do integer `//` / `%` and
`INT64_MIN / -1` (see the "Runtime errors" row above).

**Consequences**: code that relies on `1.0 / 0.0` raising must test the divisor
itself; differential tests against CPython must avoid float `/` by zero in
shared test data (CPython raises, PyAdamas keeps IEEE `inf` / `nan`). This is a
recorded language contract, not an unfixed defect.

### int64 Overflow, Out-of-Range Conversions and Out-of-Range Arithmetic

The "int is 64-bit, overflow wraps" rule only stated the principle; below are the
concrete consequences so they are not re-investigated as bugs.

| Expression | PyAdamas | CPython | Notes |
|---|---|---|---|
| `MAX + 1` (`MAX = 9223372036854775807`) | `-9223372036854775808` (MIN) | `9223372036854775808` | wraps |
| `MIN - 1` | `9223372036854775807` (MAX) | `-9223372036854775809` | wraps |
| `MAX * 2` | `-2` | `18446744073709551614` | wraps (mod 2^64) |
| Compare after overflow: `(MAX + 1) > MAX` | `False` | `True` | **silent wrong value**: overflow contaminates later comparisons/indexing |
| `MIN // -1` | raises `OverflowError` | `9223372036854775808` | conservative choice within int64 (wrapping would be worse) |
| `int(float(2**63))` / `int(1e300)` | raises `OverflowError` | arbitrary-precision integer | inevitable consequence of the int64 design |
| `int("9223372036854775808")` / out-of-range base string | raises `OverflowError` | arbitrary-precision integer | checked magnitude accumulation; `-9223372036854775808` is accepted |
| `int(float("inf"))` / `int(float("nan"))` | `OverflowError` / `ValueError` | same (aligned, same text) | previously silently returned MIN |
| `math.floor/ceil/trunc(inf)` / `(nan)` | `OverflowError` / `ValueError` | same | aligned |

**Boundary notes**:

- The valid lower bound must not be misjudged: `int(float(MIN))` (the double is
  exactly -2^63) must return MIN; the slow path uses `ucomisd` to distinguish
  "really equal to -2^63" from the `cvttsd2siq` sentinel;
- The literal `-9223372036854775808` is rejected in an **`int` context**
  (`integer literal too large for int64`); write `-9223372036854775807 - 1`
  instead; `x: big = -9223372036854775808` works (see [language.md](language.md));
- Overflow wrapping is a **performance source** (no per-arithmetic overflow
  check), not a bug to fix; for large integers use an explicit `big` annotation
  (`cast_big` / big literals) rather than relying on int auto-promotion.

### Other Confirmed Minor Differences (Message-Level)

| Expression | PyAdamas | CPython | Notes |
|---|---|---|---|
| `d["missing"]` `KeyError` text | `key not found` | `'missing'` (key repr) | type is correct, only `str(e)` differs; aligning needs key repr dispatch, low benefit |
| float / str subscript (`a[1.5]`, `a["x"]`) | **compile-time** rejection | runtime `TypeError` | direct result of static typing, not a bug |
| str slice assignment / tuple element assignment | **compile-time** rejection | runtime `TypeError` | same |

### `del obj.attr` and Class Instance Ordering

- **`del obj.attr` resets to the default value; it does not remove the
  attribute**: after deletion the object layout is unchanged and the field is
  written back to None/0; subsequent `p.x` reads `0` / `None`, not CPython's
  `AttributeError`. This is a direct result of the compile-time fixed field
  layout (attribute deletion branch in `src/lower/bindings.py`: plain fields use
  `store_field(..., const_none())`); `tests/run/property_staticmethod_inherit.py` pins the
  expectation to `0`. The semantics is a design tradeoff and will not change.
- **`sorted()` / `list.sort()` on class instance lists**: no longer silently
  sorts by machine word (heap pointer); with the dunder slot table connected,
  **class instances with an `__lt__` slot sort stably by `__lt__`** (CPython
  semantics, typed and unknown domains consistent), while **classes without
  `__lt__` still raise**
  `TypeError: '<' not supported between instances of 'object' and 'object'`
  (the text uses `object` rather than the concrete class
  name: the runtime has no instance-to-class-name mapping and dispatches only by
  slot). The same dispatch also covers `==` / `!=` / `<` (unknown domain) and
  typed `list[P]` `in` / `index` / `remove`. **`__hash__` also dispatches by
  slot table in the unknown domain**: instance keys in untyped dict/set hash
  with `__hash__` and compare with `__eq__` (equal distinct objects hit the same
  key); **classes with only `__eq__` and no `__hash__` raise
  `TypeError: unhashable type` in the unknown domain** (CPython semantics); the
  typed domain keeps the documented behavior (classes defining only `__eq__` as
  typed dict keys still use identity, and `hash()` is a compile-time error).
- **`sorted(xs, key=f)` key comparison**: when `f`'s return type cannot be
  inferred, keys are compared by runtime family, same as `list.sort()` kind-3 --
  all numeric compare numerically, all str bytewise, and class instance keys
  dispatch pairwise by `__lt__`; instances without `__lt__` still get the
  `object`/`object` TypeError. Unknown tuple/list keys explicitly error (no
  silent heap-address comparison); annotating `f`'s return type takes the
  lexicographic descriptor path.

### Classes That Define Only `__eq__` as Dict Keys: Typed vs Unknown Domain

The same class behaves **intentionally differently** on the two paths:

| Path | Decision mechanism | Class with only `__eq__` and no `__hash__` |
|---|---|---|
| typed (`dict[K, int]` etc., the compiler knows the key type) | the compiler passes `hash_slot` / `eq_slot` at dict creation (the last two arguments of `pa_dict_new`); the runtime dispatches only by slot number | **hashes/compares by identity (pointer)** -- compile time has no "unhashable" concept; `hash()` is a compile-time error; this is the documented behavior |
| unknown (`{}` + bare `dict` annotation / `dict(bare_list)` -> `key_kind=3`) | the runtime probes "instance -> vtable -> dunder slot table": uses the `__hash__` slot if present and calls the `__eq__` slot if present | **raises `TypeError: unhashable type`** (CPython semantics); the text uses `object` rather than the concrete class name (the runtime only has a vtable pointer, no instance-to-class-name mapping) |

Why not unify: in the typed domain `key_kind` is a compile-time constant, so one
dispatch carries no runtime probing (zero extra hot-path cost), while making
"unhashable" apply in the typed domain would make all existing programs using
classes that define only `__eq__` as keys fail to compile or raise at runtime --
conflicting with the documented behavior; the unknown domain already dispatches
by kind at runtime (the str/big/instance branches), so following CPython's
unhashable decision introduces no new performance cost. Neither path produces
silent wrong values; the difference is only "when/whether an error is reported".

### Floats in `list[unknown]` / `dict[str, unknown]` Elements (Open Item)

**Symptom (silent wrong value)**:

```python
def f(xs: list[unknown]) -> unknown:
    return xs[0]

print(f([2.5]))   # expected 2.5, actually prints 4612811918334230528 (double bit pattern of 2.5)
```

**Root cause**: in the unknown domain the only correct representation of a float
is a `CPYFLOAT` box (an 8-byte payload holding the double bit pattern, recognized
via heap probe / RC kind), while `list[float]` elements are **raw double bit
patterns**. When a static container containing floats is passed to a
`list[unknown]` / `dict[str, unknown]` parameter, an unknown container variable,
or container -> `unknown`, the container boundary only passes machine words
through and does not rebuild raw doubles into CPYFLOAT boxes; reading the element
as unknown then interprets it as int. See
[container-boundary.md](container-boundary.md) for the container boundary
contract.

**Impact**: only triggers when "a container containing floats is passed to an
unknown container / unknown parameter" (argument passing, assignment, nested
`list[list[float]]`, `dict[str, float]` -> `dict[str, unknown]`, a container
into an `unknown` variable). The following work correctly: `list[float]` (static
elements), bare `list` parameters (element type backfilled from the call site),
`json.parse` returning `dict[str, unknown]` / `list[unknown]` (already boxed at
runtime construction), and `xs.append(2.5)` to `list[unknown]` (boxed per element
at the write point).

**Workarounds**:

- Use `list[float]` (annotate explicitly if needed) when float elements are
  needed; do not fall back to `list[unknown]`;
- Write parameters as bare `list` / `list[float]` (element type backfilled from
  the call site), verified correct;
- Use the json dynamic path (`json.parse` return value) or box first before
  putting into an unknown container;
- Do not mix int/float in `list[unknown]` and rely on printing: `float` in the
  unknown domain must be boxed as `CPYFLOAT` (the root cause of this item);
  `bool` / `None` are handled by the canonical singleton boxes (printed as
  `True` / `False` / `None` in the dynamic domain, no longer bare `1` / `0`).

**Status: systemic fix pending.** It requires first defining a unified encoding
contract for "a static container containing floats entering an unknown
container/parameter" (which container elements must be boxed, who is responsible
for rebuilding at the boundary); two local attempts (generic path / narrow entry)
could not converge within a single window because they changed existing
tag-propagation semantics; see section 14 of the
[semantics audit](../development/semantics-audit.md). The canonical singleton
boxes solved the display and identity issues for `bool` / `None` in the same
section, but do not change this float container element boxing boundary.

## Unsupported Constructs

These are legal in CPython; in PyAdamas there are two cases:

**Rejected at the syntax level** (`check` reports an error): integer literals
outside int64 in an `int` context (`integer literal too large for int64`; write
a `u64` or `big` annotation to keep the full value), Python 2 legacy syntax,
methods missing `self`, and field assignments with mismatched types.

**Parse and typecheck, but `build` reports an error**: `*` / `**` unpacking
through an unknown function value, `*` before fixed parameters when it is not a
fixed-length tuple, a non-exception class name used as an exception, non-literal
default values of imported base classes/imported functions, numeric/list/dict/
tuple/set builtin type patterns on unknown values, lambdas in class-body field
default values, and async comprehensions nested inside other expressions.
Cross-module inheritance, classes defined inside functions and class-body
lambdas, imported class field sub-patterns, and async generator expressions are
already supported and are no longer in this layer.

This layering matters: `pyadamas check` aims to be a general Python syntax/type
checker; relaxed checker boundaries are recorded in the changelog, and
`pyadamas build` is the criterion for "can this compile".

### Known Semantic Gaps

**1. `for` + `__iter__` works; builtin constructors are now supported.**
`for x in obj` works for **decorated and undecorated** `__iter__`
(`src/lower/for_cls.py` dispatches dynamically through `__iter__`; decorators
only affect signature records in the method table, not this path):

```python
class Box:
    def __iter__(self):
        yield 1
for v in Box(): print(v)    # ok (same after decoration)
```

`list(obj)` / `tuple(obj)` / `set(obj)` / `sorted(obj)` / `sum(obj)` /
`min(obj)` / `max(obj)` / comprehension `[x for x in obj]` all support user-class
iterables (`__iter__` returning a generator). Implementation:
`user_iter_to_list` / `user_iter_to_list_v` in `src/lower/for_cls.py` reuse
`for`'s iterator construction to materialize any iterator into a list before the
type whitelist checks. Regressions: `tests/run/user_iterable_builtins.py`,
`tests/run/comprehension_user_iterable.py`,
`tests/run/list_user_iterable.py`.

**Later extension (classic `__iter__` / `__next__` iterators)**: when `__iter__`
returns a non-generator class instance with `__next__`, `list()` / `tuple()` and
`set` / `frozenset` / `sorted` / `sum` / `any` / `all` / `min` / `max` / `zip` /
`enumerate` / `dict` / `dict.fromkeys` / `functools.reduce` / eager `map` /
`filter` / list/set/dict comprehensions are all supported (regressions
`tests/run/self_iterator_list_tuple.py`,
`tests/run/self_iterator_consumers.py`,
`tests/run/self_iterator_comprehensions.py`); remaining differences from
CPython's lazy iterators in timing, `next()`, unpacking, and `reversed()` are in
the "Classic `__iter__` / `__next__` iterator materialized consumption" row
above.

**2. Uninitialized variables read as 0** (CPython: `UnboundLocalError`):

```python
def f(c: bool) -> int:
    if c:
        x: int = 1
    return x
print(f(False))            # prints 0; CPython: UnboundLocalError
```

Root cause: locals are stack frame slots, all zero-initialized, with no
"assigned" bit. Two options: (1) an init bit per slot, which adds a test/branch
to every load (hot path); (2) deterministic assignment analysis during lowering
(the CFG exists, but try/except, loops with early return, and "assigned" for
unknown/container elements need conservative treatment). **Rejected**: the
benefit is only one error message, while the cost is a hot-path branch or a
dataflow pass.

**3. Exception object traceback / column numbers**:

```python
try:
    boom()
except ValueError as e:
    print(e.__traceback__)  # error: exception attribute '__traceback__' is not implemented yet
```

For an uncaught exception (`def inner(): raise ValueError("boom")` <-
`def outer(): inner()` <- `outer()`), the current output has the shape:

```text
Traceback (most recent call last):
  File "x.py", line 2, in inner
pyadamas: uncaught ValueError: boom
```

- **Line numbers are fixed**: uncaught tracebacks now report the real line
  number of the raise site (previously always `line 0`). The root cause was not
  missing line info on synthesized instructions but **return-address
  attribution**: the `.LdbgEnd` sentinel immediately follows the `raise` call
  instruction, so an `ip` lookup landed on the sentinel (`func == NULL`) and
  could only fall back to the function-start entry (line 0). It now tries `ip`
  first (the inline point `.Ldbg`, with accurate function name and line) and
  falls back to `ip-1`. Regression: `tests/traceback_lines.sh` (ctest
  `pyadamas_traceback_lines`, asserts `line 8` and **not** `line 0`).
- **Frame count is still limited (boundary not being fixed)**: the traceback
  frame count equals the **physical** call stack. `-O2` inlines small functions
  (even `inner`/`outer` with loops were inlined), leaving only one physical
  frame, so by default only one frame is shown; `-O0` shows the full chain
  (3 frames). CPython-style logical frames would require either not inlining
  functions that can raise or recording the IR-level call chain at raise
  points; both are separate decisions and are not being done.
- **Not being fixed**: column numbers (`.loc` only writes line numbers; it would
  need `.loc file line column` and a DWARF statement program); `__traceback__`
  (would need to expose the `PyAdamasTraceFrame` chain as a Python object;
  keeping an explicit "not implemented" error is better than silently returning
  None).

## Verification

Current acceptance is the native gate `bash tools/checkall.sh` (implemented in
`bootstrap/gate.py`); tiers, combination rules, and report semantics are in
[testing.md](../development/testing.md). The gate's `O0`/`O2` behavior corpus is
`tests/run/*.py` plus 10 fixed-name special cases
(`bench/compare/nqueens.py` and 9 under `tests/compiler/standalone_cases/`), i.e.
`select_cases(full=True)`, compared against each file's
`# --- expect ---`. The `asm_cases`, `e2e_cases`, `io_cases` etc. under
`tests/compiler/` are accepted by `bootstrap/check_cases.py` (the `oracle` lane)
and CTest against assembly and behavior contracts. The `compile_suite` lane runs
`tools/compile_suite.py` over `tests/fail`, `tests/strict`, `tests/unsupported`,
and `tests/modules`; `tools/difftest.sh` remains a manual comparison tool and is
not in the gate/CI chain.

| Layer | Entry point | Scale / criteria | What it guards against |
|---|---|---|---|
| Dual-tier corpus (gate) | `bash tools/checkall.sh` (default smoke) / `--light` (full dual-tier) / `--merge` (pre-merge cold self-build + `REQUIRED+EXTRA` core) / `--win64` (Win64 full dual-tier corpus) | `tests/run/*.py` + 10 fixed-name special cases = `select_cases(full=True)`; `--light` / `--merge` / `--full` also run the `oracle` lane (`bootstrap/check_cases.py` over `tests/compiler/` asm/e2e/io comparison groups) | O0 vs O2 behavior comparison: silent wrong values, optimizer regressions, consistency with `# --- expect ---` |
| Compile-time and module suites (gate) | `python tools/compile_suite.py` (`compile_suite` lane) | `tests/fail`, `tests/strict`, `tests/unsupported` (rejection diagnostics) and `tests/modules` (multi-module output and module cache at O0/O2) | compile-time diagnostics, unsupported constructs, cross-module behavior and caching |
| Unwind / CFI | `tests/cfi/`, `tests/exc/z1_rt/`, `tests/exc/z2_codegen/`, `tools/lsda_ref/` | scripts in those directories | LSDA byte layout, personality criteria, stack unwinding of generated code |
| Memory | `--asan` generated programs + restricted address space stress programs; allocator debug switches in [debugging.md](../development/debugging.md) | see "Memory acceptance" below | missing RC/GC instrumentation, double free, out-of-bounds |
| O0/O2 self-diff (old tool) | `bash tools/difftest.sh` (not in gate) | see [tools/README.md](../../tools/README.md) | optimizer silent miscalculation (the gate's dual-tier corpus covers the same risk) |
| Random program differential | `python3 tests/diff/run_diff.py` (or self-hosted) | 7 generators, `--seeds N` controls scale | semantic drift, boundary errors |
| Frontend robustness baseline | `bash tools/frontend_baseline.sh` | local CPython standard library | not misclassifying real code |

### Writing the Four Test Kinds

- `tests/run/*.py`: must compile to an executable and run; comment lines after
  `# --- expect ---` are the expected output, compared line by line.
- `tests/fail/*.py`: first line `# expect: <error fragment>`; `check` must fail
  with a diagnostic containing that fragment.
- `tests/strict/*.py`: first line `# expect: <error fragment>`; `build` must fail
  with a diagnostic containing that fragment.
- `tests/unsupported/*.py`: first line `# unsupported: <tag>`; `check` must print
  that tag and `build` must fail.
- `tests/modules/<name>/main.py`: multi-module project with an expect block;
  compiled and run at O0/O2 with an isolated module cache.
- `tests/p0/<method>/<id>/main.py`: extracted P0 regression cases, indexed by
  `tests/table/manifest.json` and run through `tools/table_suite.py`.

Negative and run tests are the focus: testing only "it passes" makes the checker
looser over time, and testing only the frontend lets the backend rot.

### Differential Testing

`tests/diff/` contains seven generators covering different aspects:

| Generator | Content | Cases per seed |
|---|---|---|
| `expr` | pure expressions: integer/float arithmetic, bit operations, floor division and modulo | 60 |
| `struct` | functions, loops, branches, variable reuse | 40 |
| `float` | sign correction for float `//` and `%`, `print` `sep`/`end` | 60 |
| `repr` | float-to-string: fixed edge values (0/-0, subnormal, max normal) + decimal-scaled random values | 40 |
| `gen` | generator iteration, `next` / `StopIteration`, `close` cleanup | 40 |
| `async` | `asyncio.run` / `sleep(0)` / `gather` / `create_task`, exceptions across await, cancellation cascade, Future, fd poll, async generators + `async for` / `async with` | 30 |
| `range` | `range` lazy object: bounds, negative step, subscript, `in`, `min` / `max` / `sum`, materialization and comprehensions | 10 |

```bash
# self-host: the runner itself is compiled and executed by PyAdamas (arguments after --)
./build/native/pyadamas build -o /tmp/run_diff.prog tests/diff/run_diff.py
/tmp/run_diff.prog --pyadamas build/native/pyadamas --cpython python3 --seeds 3

# the same script also runs under CPython (the random engine is bit-identical, generating the same cases)
python3 tests/diff/run_diff.py --seeds 3
python3 tests/diff/run_diff.py --seeds 10      # 2800 programs; recommended after every backend change
python3 tests/diff/run_diff.py --only repr     # float formatting only
```

The PyAdamas runner executes serially (PyAdamas has no thread/process pool);
840 programs take a few minutes. The CPython runner is also serial, with
identical behavior and pass criteria.

Pass criteria: the PyAdamas exit code must be 0 (compile errors count as
failures), stdout must be **byte-identical** to CPython, and stderr is not
compared (panic messages are our own).

### Memory Acceptance

Reference counting has no unit-test framework that can assert it directly, so
stress programs run under a restricted address space:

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

`tests/run/refcount_string_field.py` covers correctness of aliases, fields, lists, return
values, and cleanup skipped by `continue`; `tests/run/closure_capture_nonlocal.py` covers
closure capture, `nonlocal`, multiple instances, multi-level nesting, and direct
self-recursion; `tests/run/lambda_desugar.py` covers lambda; `tests/run/dict_set_literals.py`
covers dict/set/`in`/methods; `tests/run/slice_read_bounds.py` covers slicing;
`tests/run/dict_set_delete_methods.py` through `tests/run/function_decorators.py` cover class
method deletion, slice assignment, variadic arguments, comprehensions, `with`,
and decorators; `tests/run/exception_flow_basics.py` covers try/except/else/finally,
raise, hierarchy matching, `with` exception paths, and runtime error
conversion; `tests/run/generator_yield_send_close.py` through `tests/run/exception_value_propagation.py`
and `tests/run/exception_hierarchy_chain.py` cover exception values, builtin functions,
custom exceptions, and `raise ... from`, and together with the earlier cases
cover generators, coroutines, Task, the async language surface,
Future/cancellation/fd/callbacks, `yield from`, async comprehensions, and the
async generator protocol. `tests/run/gc_cycle_collector.py` really triggers the collector:
object cycles, dict self-cycles, closure garbage, and unknown containers. The
RSS stress program checks that "memory does not grow with iteration count in
long loops"; re-run the script for current numbers.

The generators deliberately avoid the semantic differences listed in the first
section -- those are known and deliberate, and testing them only creates noise.
Differential tests target places where we **believe** behavior matches CPython
but it does not; past catches include the sign of float `%`, `10.0` printed as
`1e+01`, and the sign of `-0.0 % 3.0`.

### Frontend Robustness Baseline

Using the CPython standard library as input, measure the `check` pass rate. This
is not a feature test; it is a guardrail against misclassifying real code.

Historical baseline (local CPython 3.14.4 standard library, 626 `.py` files):

- **syntax**: 626/626
- **default**: 507/626 (81.0%)
- **old (`--no-imports --lenient-names`)**: 509/626 (81.3%)
- **imports (`check --imports`, opt-in)**: 173/626 (27.6%)

The four-mode measurements above are historical. Current `check` does not
accept `--syntax`, `--no-imports`, `--lenient-names` or `--imports`. The
[legacy collector](../../tools/frontend_baseline.sh) probes each mode before
counting files and stops if the selected compiler lacks one. Do not compare
those results with the production `check` pipeline.

Editors can request `check --diagnostics=json`. Diagnostic lines and columns
are one-based; columns count Unicode code points, not UTF-8 bytes or UTF-16
code units. Convert both endpoints against the original line if the editor
negotiated a different position encoding.

## Current Performance

Performance numbers must carry their criteria; this page keeps only pointers and
does not duplicate large tables:

- **Wall clock (cross-language)**: the latest full baseline is P36 (six tasks in
  five languages + the classic 12-item long version; 15 quiet-environment rounds
  per item, 1 warmup round, CPython oracle verification; plan and long-version N
  in [bench/p36/README.md](../../bench/p36/README.md), raw reports under
  `build/p36/` and not checked in). The earlier four-language 0.480 comparison
  in [bench/compare/RESULTS-0.480.md](../../bench/compare/RESULTS-0.480.md) is
  historical reference only and must not be treated as a current HEAD
  measurement.
- **Instruction count (user-mode `instructions:u`)**:
  [tools/perf_baseline.txt](../../tools/perf_baseline.txt) is a 12-benchmark
  `-O2` baseline recorded in the 0.480 era, historical reference only; for new
  changes use [bootstrap/compare_compile.py](../../bootstrap/compare_compile.py)
  for compile-time regression checks and re-measure runtime following the P36
  process. **Instruction counts are comparable across machines and less
  affected by scheduling noise; wall clock can vary by 2x in a single round on
  multi-tenant machines** -- do not mix the two. `tools/difftest.sh` compares
  -O0/-O2 **wall clock**, which is naturally different, and cannot be used to
  judge performance.
- **Switches and coverage**: optimization switches and defaulting boundaries are
  covered in [testing.md](../development/testing.md) (current commands and
  diagnostics) and the PGO/LTO notes ([pgo.md](../design/pgo.md),
  [lto.md](../design/lto.md)); old 0.480-era numbers such as
  `PYADAMAS_VECT` hit rates have been removed with the archive cleanup.

> `range` semantics are described in [language.md](language.md) and in the
> `range` rows of the first section.

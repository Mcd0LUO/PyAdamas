"""Utilities for the with statement.

Covers nullcontext, @contextmanager with _GeneratorContextManager, suppress,
closing and ExitStack.

Known limitations:
- @contextmanager cannot throw the with-body exception back into the
  generator: exception classes and instances passed through an unknown
  parameter degrade to a bare 8-byte value, while Generator.throw() only
  accepts a static exception name or instance. A decorated generator
  therefore never catches a with-body exception in its own try/except. The
  exception path calls close() so finally/with cleanup still runs, and the
  exception itself propagates outward unchanged (it is never swallowed).
- The wrapper only forwards 0 to 8 positional arguments; forwarding *args to
  an unknown decorated callable only works at fixed arity, and keyword
  arguments raise TypeError.
- suppress() and closing() need the language-gaps gate (PYADAMAS_LANG_GAPS)
  for exception classes to exist as values. suppress stores the class values
  in an unknown tuple and __exit__ matches the with-protocol type-name string
  through the __pa_exc_is_a(et, E) intrinsic, which follows the subclass chain
  by name. closing uses __pa_close(thing) for a zero-argument dynamic
  .close(): a direct call for file objects, a method-name to slot lookup along
  the MRO for class instances. closing.__enter__ returns unknown, so a value
  bound by `as g` supports no method calls; keep the original reference. With
  the gate off, exception class values degrade to 0 and suppress is unusable
  (__pa_exc_is_a raises TypeError).
- ExitStack supports enter_context, push, callback (up to 4 positional
  arguments), pop_all, close, __enter__ and __exit__, running callbacks LIFO.
  The exception path passes (et, ev, tb) to every exit callback, and once one
  returns true the remaining callbacks receive (None, None, None). A callback
  that raises stops the remaining ones, whereas CPython finishes them and
  re-raises afterwards; that exception-chain detail is not modelled.
- redirect_stdout/redirect_stderr/chdir (rebinding sys module attributes at
  runtime), ContextDecorator, AsyncExitStack, asynccontextmanager and aclosing
  (async generator protocol) are not implemented.
"""


class nullcontext:
    """Empty with context whose __enter__ returns enter_result unchanged."""

    enter_result: unknown

    def __init__(self, enter_result: unknown = None) -> None:
        self.enter_result = enter_result

    def __enter__(self) -> unknown:
        return self.enter_result

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        return False


class _GeneratorContextManager:
    """Context object produced by @contextmanager."""

    gen: Generator[unknown]

    def __init__(self, gen: Generator[unknown]) -> None:
        self.gen = gen

    def __enter__(self) -> unknown:
        g: Generator[unknown] = self.gen
        return next(g)

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        g: Generator[unknown] = self.gen
        if et is None:
            # Advance the generator with a for loop instead of next()+except
            # StopIteration: an exception value received by an __exit__ handler
            # lives until process exit here, which ASan detect_leaks=1 reports as
            # a 176-byte leak. A for loop's exhaustion path allocates none.
            extra = False
            for _ in g:
                extra = True
                break
            if not extra:
                return False
            g.close()
            raise RuntimeError("generator didn't stop")
        # The exception cannot be thrown back in (see the module docstring):
        # close() runs the generator's finally/with cleanup and the exception
        # itself propagates outward unchanged (never swallowed).
        g.close()
        return False


def _make_cm(func: unknown, args: unknown) -> _GeneratorContextManager:
    f = func
    n = len(args)
    if n == 0:
        g = f()
    elif n == 1:
        g = f(args[0])
    elif n == 2:
        g = f(args[0], args[1])
    elif n == 3:
        g = f(args[0], args[1], args[2])
    elif n == 4:
        g = f(args[0], args[1], args[2], args[3])
    elif n == 5:
        g = f(args[0], args[1], args[2], args[3], args[4])
    elif n == 6:
        g = f(args[0], args[1], args[2], args[3], args[4], args[5])
    elif n == 7:
        g = f(args[0], args[1], args[2], args[3], args[4], args[5], args[6])
    elif n == 8:
        g = f(args[0], args[1], args[2], args[3], args[4], args[5], args[6], args[7])
    else:
        raise TypeError("contextmanager supports at most 8 positional arguments")
    return _GeneratorContextManager(g)


def contextmanager(func: unknown):
    """Turn a generator function that yields exactly once into a with-context factory."""

    def helper(*args: Any) -> _GeneratorContextManager:
        return _make_cm(func, args)

    return helper


ContextManager = _GeneratorContextManager


class suppress:
    """Suppress the listed exceptions inside the with block (CPython contextlib.suppress).

    Exception classes are kept as runtime class values in an unknown tuple; the et
    passed to __exit__ is the with-protocol type-name string, matched by
    __pa_exc_is_a along the subclass chain. A non-matching exception propagates and
    the normal path (et is None) suppresses nothing.
    """

    _exceptions: unknown

    def __init__(self, *exceptions: Any) -> None:
        self._exceptions = exceptions

    def __enter__(self) -> None:
        return None

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        if et is None:
            return False
        for E in self._exceptions:
            if __pa_exc_is_a(et, E):
                return True
        return False


class closing:
    """Guarantee thing.close() when the with block ends (CPython contextlib.closing).

    thing goes through unknown: a file object is closed by a direct runtime call,
    while a class instance resolves close through the method-name to slot table along
    the MRO. Exceptions are never suppressed (__exit__ always returns False).
    """

    thing: unknown

    def __init__(self, thing: Any) -> None:
        self.thing = thing

    def __enter__(self) -> unknown:
        return self.thing

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        __pa_close(self.thing)
        return False


class _CmItem:
    cm: object

    def __init__(self, cm: object) -> None:
        self.cm = cm

    def exit(self, et: Any, ev: Any, tb: Any) -> bool:
        c = self.cm
        if et is None:
            if c.__exit__(None, None, None):
                return True
            return False
        if c.__exit__(str(et), str(ev), None):
            return True
        return False


class _PushItem:
    fn: object

    def __init__(self, fn: object) -> None:
        self.fn = fn

    def exit(self, et: Any, ev: Any, tb: Any) -> bool:
        f = self.fn
        if f(et, ev, tb):
            return True
        return False


class _CallbackItem:
    fn: object
    a0: Any
    a1: Any
    a2: Any
    a3: Any
    n: int

    def __init__(self, fn: object, args: Any) -> None:
        self.fn = fn
        self.n = len(args)
        if self.n > 4:
            raise TypeError("ExitStack.callback supports at most 4 positional arguments")
        self.a0 = None
        self.a1 = None
        self.a2 = None
        self.a3 = None
        if self.n > 0:
            self.a0 = args[0]
        if self.n > 1:
            self.a1 = args[1]
        if self.n > 2:
            self.a2 = args[2]
        if self.n > 3:
            self.a3 = args[3]

    def exit(self, et: Any, ev: Any, tb: Any) -> bool:
        f = self.fn
        if self.n == 0:
            f()
        elif self.n == 1:
            f(self.a0)
        elif self.n == 2:
            f(self.a0, self.a1)
        elif self.n == 3:
            f(self.a0, self.a1, self.a2)
        else:
            f(self.a0, self.a1, self.a2, self.a3)
        return False


class ExitStack:
    """Dynamically managed stack of with-entries (subset of CPython contextlib.ExitStack)."""

    _items: list[object]

    def __init__(self) -> None:
        self._items = []

    def __enter__(self) -> "ExitStack":
        return self

    def enter_context(self, cm: object) -> object:
        v = cm.__enter__()
        self._items.append(_CmItem(cm))
        return v

    def push(self, exit: Any) -> Any:
        self._items.append(_PushItem(exit))
        return exit

    def callback(self, fn: Any, *args: Any) -> Any:
        self._items.append(_CallbackItem(fn, args))
        return fn

    def pop_all(self) -> "ExitStack":
        new = ExitStack()
        new._items = self._items
        self._items = []
        return new

    def _run(self, et: Any, ev: Any, tb: Any) -> bool:
        suppressed = False
        while len(self._items) > 0:
            item = self._items.pop()
            if suppressed:
                item.exit(None, None, None)
            else:
                if et is None:
                    if item.exit(None, None, None):
                        suppressed = True
                else:
                    if item.exit(str(et), str(ev), None):
                        suppressed = True
                        et = None
                        ev = None
                        tb = None
        return suppressed

    def close(self) -> None:
        self._run(None, None, None)

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        if et is None:
            self.close()
            return False
        return self._run(et, ev, tb)

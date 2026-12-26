# PEP 479: StopIteration escaping a generator / async generator / coroutine frame is always converted
# to RuntimeError (CPython 3.7+); for/async for must not treat it as normal termination;
# normal catching of StopIteration inside the generator is unaffected (inner try catches it first).
import asyncio


def g_loop():
    yield 1
    raise StopIteration("x")


# 1) for loop: escaping StopIteration must become RuntimeError
try:
    for v in g_loop():
        print("loop", v)
except StopIteration:
    print("BAD loop: leaked StopIteration")
except RuntimeError as e:
    print("loop RuntimeError:", e)

# 2) next() direct drive
it = g_loop()
print("next1", next(it))
try:
    next(it)
except StopIteration:
    print("BAD next: leaked StopIteration")
except RuntimeError as e:
    print("next RuntimeError:", e)

# 3) StopIteration injected by throw() and not caught by the generator is converted too
def g_throw():
    yield 1
    yield 2


t = g_throw()
print("throw1", next(t))
try:
    t.throw(StopIteration("t"))
except StopIteration:
    print("BAD throw: leaked StopIteration")
except RuntimeError as e:
    print("throw RuntimeError:", e)

# 4) StopIteration raised while close() replays finally
def g_close():
    try:
        yield 1
    finally:
        raise StopIteration("f")


c = g_close()
print("close1", next(c))
try:
    c.close()
except StopIteration:
    print("BAD close: leaked StopIteration")
except RuntimeError as e:
    print("close RuntimeError:", e)

# 5) StopIteration subclasses are converted too
class MyStop(StopIteration):
    pass


def g_sub():
    yield 1
    raise MyStop("sub")


try:
    for v in g_sub():
        print("sub", v)
except StopIteration:
    print("BAD sub: leaked StopIteration")
except RuntimeError as e:
    print("sub RuntimeError:", e)

# 6) normal catch inside the generator: must not convert and must not affect for termination
def g_inner():
    yield 1
    try:
        raise StopIteration("inner")
    except StopIteration:
        yield "caught"
    yield 3


print("inner", list(g_inner()))

# 7) caught each round then normal yield, for terminates normally
def g_inner2():
    for i in range(3):
        try:
            raise StopIteration("boom")
        except StopIteration:
            yield i


print("inner2", list(g_inner2()))


async def ag_loop():
    yield 1
    raise StopIteration("a")


async def ag_throw():
    yield 1
    yield 2


async def ag_close():
    try:
        yield 1
    finally:
        raise StopIteration("f")


async def ag_inner():
    yield 1
    try:
        raise StopIteration("inner")
    except StopIteration:
        yield "caught"
    yield 3


async def c_stop():
    raise StopIteration("c")


async def main() -> None:
    # 8) async for
    try:
        async for v in ag_loop():
            print("asyncfor", v)
    except StopIteration:
        print("BAD asyncfor: leaked StopIteration")
    except RuntimeError as e:
        print("asyncfor RuntimeError:", e)

    # 9) __anext__
    a = ag_loop()
    print("anext1", await a.__anext__())
    try:
        await a.__anext__()
    except StopIteration:
        print("BAD anext: leaked StopIteration")
    except RuntimeError as e:
        print("anext RuntimeError:", e)

    # 10) athrow()
    b = ag_throw()
    print("athrow1", await b.asend(None))
    try:
        await b.athrow(StopIteration("t"))
    except StopIteration:
        print("BAD athrow: leaked StopIteration")
    except RuntimeError as e:
        print("athrow RuntimeError:", e)

    # 11) aclose()
    d = ag_close()
    print("aclose1", await d.__anext__())
    try:
        await d.aclose()
    except StopIteration:
        print("BAD aclose: leaked StopIteration")
    except RuntimeError as e:
        print("aclose RuntimeError:", e)

    # 12) normal catch inside async generator
    vals = []
    async for v in ag_inner():
        vals.append(v)
    print("ag inner", vals)

    # 13) StopIteration escaping a coroutine (CPython also converts to RuntimeError)
    try:
        await c_stop()
    except StopIteration:
        print("BAD coro: leaked StopIteration")
    except RuntimeError as e:
        print("coro RuntimeError:", e)


asyncio.run(main())

# 14) yield from: StopIteration escaping the subgenerator is also converted to RuntimeError before propagating
def g_sub2():
    yield 1
    raise StopIteration("s")


def g_outer():
    yield from g_sub2()
    yield 99


try:
    for v in g_outer():
        print("yf", v)
except StopIteration:
    print("BAD yf: leaked StopIteration")
except RuntimeError as e:
    print("yf RuntimeError:", e)

# --- expect ---
# loop 1
# loop RuntimeError: generator raised StopIteration
# next1 1
# next RuntimeError: generator raised StopIteration
# throw1 1
# throw RuntimeError: generator raised StopIteration
# close1 1
# close RuntimeError: generator raised StopIteration
# sub 1
# sub RuntimeError: generator raised StopIteration
# inner [1, 'caught', 3]
# inner2 [0, 1, 2]
# asyncfor 1
# asyncfor RuntimeError: async generator raised StopIteration
# anext1 1
# anext RuntimeError: async generator raised StopIteration
# athrow1 1
# athrow RuntimeError: async generator raised StopIteration
# aclose1 1
# aclose RuntimeError: async generator raised StopIteration
# ag inner [1, 'caught', 3]
# coro RuntimeError: coroutine raised StopIteration
# yf 1
# yf RuntimeError: generator raised StopIteration

"""Deterministic, terminating Python programs in the shared AOT/CPython domain."""
from pathlib import Path
import random
import runpy


MATRIX = {
    "integer_signs": """for x in [-17, -1, 0, 1, 17]:
    for d in [-5, -2, 2, 5]:
        print(x, d, x // d, x % d, (x // d) * d + x % d)
""",
    "dynamic_identity": """def observe(x: object) -> None:
    print(x is None, x is False, x is True, bool(x))

observe(None)
observe(False)
observe(0)
observe(True)
observe(1)
""",
    "slice_copy": """xs = [2, 3, 5, 7, 11]
ys = xs[:]
xs[0] = 0
print(ys[0], xs[::-1], xs[1:5:2], xs[-4:-1], xs[4:1])
print("abcdef"[::-2], "abcdef"[1:4])
""",
    "mapping_updates": """items = {1: 10, 2: 20}
items[1] = 11
del items[2]
items[2] = 22
for i in range(3, 40):
    items[i] = i + 1
print(len(items), items[1], items[2], items.get(40, -1), items[39])
""",
    "alias_and_bounds": """def visit(xs: list[int]) -> int:
    alias = xs
    n = len(xs)
    alias.append(13)
    total = 0
    i = 0
    while i < n:
        total += xs[i]
        i += 1
    return total

values = [3, 5, 7]
print(visit(values), len(values), values[-1])
""",
    "closure_capture": """def outer(x: int) -> int:
    def inner(y: int) -> int:
        return x + y
    x += 1
    return inner(3) + inner(-2)

print(outer(0), outer(-5))
""",
    "evaluation_order": """def mark(x: int) -> int:
    print(x)
    return x

print(mark(0) and mark(1))
print(mark(2) or mark(3))
print(mark(1) < mark(2) < mark(3))
""",
    "exception_cleanup": """def pick(xs: list[int], i: int) -> int:
    try:
        return xs[i]
    except IndexError:
        print("IndexError")
        return -1
    finally:
        print("finally", i)

print(pick([4], 0))
print(pick([4], 2))
""",
    "generator_close": """def values():
    try:
        yield 1
        yield 2
    finally:
        print("closed")

it = values()
print(next(it))
it.close()
print(list(values()))
""",
    "async_cleanup": """import asyncio

async def task() -> int:
    try:
        await asyncio.sleep(0)
        return 7
    finally:
        print("cleanup")

print(asyncio.run(task()))
""",
    "numeric_lookup": """def show(d: dict[str, int], key: str) -> None:
    v = d.get(key)
    print(v, v is None)
    if v is not None:
        print(v + 2)

d = {"x": 0, "y": 4}
show(d, "x")
show(d, "y")
show(d, "z")
b = {"f": False}
print(b.get("f"), b.get("?") is None)
f = {"z": 0.0, "n": -2.25}
print(f.get("z"), f.get("n"), f.get("?") is None)

def show_float(d: dict[str, float], k: str) -> None:
    v = d.get(k)
    if v is not None:
        print(v + 1.0, isinstance(v, float))
    print(v, v is None)
floats = {"a": 0.0, "b": -2.25}
show_float(floats, "a")
show_float(floats, "b")
show_float(floats, "c")
print(floats.get("c", False), floats.get("a", "missing"))

def take(x: int) -> int:
    return x + 2

def probe(d: dict[str, bool]) -> None:
    v = d.get("f")
    print(v is False, v is None, bool(v), int(v))
    if isinstance(v, bool):
        print(v, not v, v == False)
probe({"f": False})
print(take({"a":0}.get("a")))
""",
    "numeric_reinsert": """d: dict[object, int] = {}
d[0] = 1
d[False] = 2
d[0.0] = 3
d[None] = 4
print(len(d), d[False], d[0], d[0.0], d[None])
del d[0.0]
d[False] = 8
for i in range(2, 100):
    d[i] = i
print(len(d), d[0], d[False], d[0.0], d[None])
extra: dict[object, int] = {0: 10, False: 20, 2.0: 30}
other: dict[object, int] = {None: 2, 0.0: 42}
x = {**extra, **other}
print(len(x), x[False], x[0], x[2], x[None])
""",
    "closure_returns": """def make(x: object):
    def cap() -> object: return x
    def dflt(y: object = x) -> object: return y
    return cap, dflt

def use(x: object) -> None:
    a, b = make(x)
    print(a(), b())
use(False)
use(0)
use("hi")
use(1.25)
use(None)

class Token:
    def __init__(self, n: int) -> None:
        self.n = n
    def __del__(self) -> None:
        print("release", self.n)

def check_release() -> None:
    a, b = make(Token(7))
    print(a() is b())
    print("inside")

check_release()
print("outside")
""",
    "iterator_defaults": """class It:
    def __init__(self) -> None:
        self.i: int = 0
    def __iter__(self):
        return self
    def __next__(self) -> int:
        self.i += 1
        if self.i > 1:
            raise StopIteration
        return 0

def default() -> str:
    print("default")
    return "miss"
it = It()
print(next(it, default()))
print(next(it, default()))

def g():
    yield 1.25
    yield False
gi = g()
print(next(gi, None), next(gi, None), next(gi, None))

def fail() -> str:
    raise StopIteration("default")
try:
    print(next(it, fail()))
except StopIteration:
    print("not swallowed")

def bits():
    yield False
flags = bits()
print(next(flags, "end"))
print(next(flags, "end"))

def inner():
    try:
        yield 1.25
    finally:
        print("inner")
def outer():
    try:
        yield from inner()
        yield False
    finally:
        print("outer")
delegated = outer()
print(next(delegated))
delegated.close()
delegated.close()
print(next(delegated, None))
""",
    "async_defaults": """import asyncio

def default() -> str:
    print("fallback")
    return "ab" * 9

async def stream():
    try:
        await asyncio.sleep(0)
        yield False
        await asyncio.sleep(0)
        raise ValueError("bad")
    finally:
        print("cleanup")

async def main() -> None:
    it = stream()
    print(await anext(it, default()))
    try:
        print(await anext(it, default()))
    except ValueError:
        print("propagated")
    print(await anext(it, default()))
    print(await anext(it, default()))

async def bad_stop():
    yield 1
    raise StopAsyncIteration

async def check_stop() -> None:
    it = bad_stop()
    print(await anext(it, 0))
    try:
        print(await anext(it, 0))
    except RuntimeError:
        print("bad stop")
    print(await anext(it, 0))

async def gen():
    try:
        yield "hi" * 7
        yield 0
    finally:
        print("closed")
async def check_close() -> None:
    g = gen()
    async for x in g:
        print(x)
        break
    await g.aclose()
    await g.aclose()
    print(await anext(g, None))

async def run() -> None:
    await main()
    await check_stop()
    await check_close()
asyncio.run(run())
""",
    "cancel_chain": """import asyncio

async def child(suppress: bool) -> None:
    try:
        print("start")
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        if not suppress:
            raise
        print("suppressed")
    finally:
        print("end")

async def sub(suppress: bool) -> None:
    try:
        await child(suppress)
    finally:
        print("mid")

async def parent(suppress: bool) -> None:
    try:
        await sub(suppress)
    finally:
        print("outer")

async def cancel(suppress: bool) -> None:
    t = asyncio.create_task(parent(suppress))
    await asyncio.sleep(0)
    t.cancel()
    try:
        await t
        print("returned")
    except asyncio.CancelledError:
        print("cancelled")

async def main() -> None:
    await cancel(False)
    await cancel(True)
asyncio.run(main())
""",
}


def arithmetic(rng):
    # Bound both depth and leaves: even a full multiply tree fits in int64.
    def expr(depth):
        if not depth or rng.randrange(5) == 0:
            return rng.choice(["x", "y", str(rng.randint(-8, 8))])
        op = rng.choice(["+", "-", "*", "//", "%", "^", "&", "|"])
        left = expr(depth - 1)
        right = str(rng.choice([-5, -2, 2, 3])) if op in ("//", "%") else expr(depth - 1)
        return f"({left} {op} {right})"
    return "x = -5\ny = 3\n" + "".join(f"print({expr(3)})\n" for _ in range(12))


def containers(rng):
    lines = ["xs = [2, 4, 6]", "ys = xs"]
    for _ in range(10):
        a, b = rng.randint(-7, 7), rng.randint(-7, 7)
        step = rng.choice([-2, -1, 1, 2])
        name = rng.choice(["xs", "ys"])
        lines.append(rng.choice([f"{name}.append({a})", f"{name}[0] = {b}",
                                 f"print({name}[{a}:{b}:{step}])", f"print(len({name}), {name}[-1])"]))
    return "\n".join(lines + ["print(xs, ys)", ""])


def branches(rng):
    lines = ["def fold(x: int) -> int:", "    value = x"]
    for _ in range(4):
        d = rng.randint(2, 8)
        op = rng.choice(["+", "-", "^"])
        lines.extend([f"    for i in range({rng.randint(1, 5)}):",
                      f"        if value % {d} == {rng.randrange(d)}:",
                      f"            value = value {op} i",
                      f"        else:", f"            value += {rng.randint(-4, 4)}"])
    return "\n".join(lines + ["    return value", "", "print(fold(-3), fold(0), fold(7))", ""])


gen_ops = runpy.run_path(str(Path(__file__).with_name("generators.py")))["gen_ops"]
FAMILIES = {"arithmetic": arithmetic, "containers": containers, "branches": branches,
            "iteration": lambda rng: gen_ops(rng, 4)}


def programs(seed, count):
    yield from MATRIX.items()
    for number in range(seed, seed + count):
        for family, generate in FAMILIES.items():
            yield f"{family}-{number}", generate(random.Random(f"{family}:{number}"))

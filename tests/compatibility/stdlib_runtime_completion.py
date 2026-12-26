# stdlib runtime completion regression: logging / traceback / threading / queue /
# weakref / contextlib / functools / copy / dataclasses / enum / typing / abc / __future__
# Output matches CPython 3.14 byte for byte (no wall-clock time or paths printed).
from __future__ import annotations

import abc
import contextlib
import copy
import dataclasses
import functools
import io
import logging
import os
import queue
import sys
import threading
import traceback
import typing
import weakref
import __future__
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum, IntEnum, unique
from typing import Annotated, Self, LiteralString, TypeGuard, TypeIs
from typing import AbstractSet, MutableSet, ContextManager, AsyncContextManager
from typing import MappingView, ByteString, dataclass_transform
from typing import get_overloads, clear_overloads, ParamSpec, TypeVarTuple
from typing import NewType, TypeVar

# ── logging ──────────────────────────────────────────────────────────────
logging.addLevelName(25, "NOTICE")
print("log_levels", logging.getLevelName(25), logging.getLevelName("NOTICE"),
      logging.getLevelName(35), logging.getLevelName("NOPE"))
m = logging.getLevelNamesMapping()
print("log_map", sorted([k for k in m if k in ("NOTICE", "INFO", "WARN", "FATAL")]))

lg = logging.getLogger("completion.log")
lg.handlers = []
lg.propagate = False
lg.setLevel("DEBUG")
print("log_set", lg.level, lg.isEnabledFor(logging.DEBUG))
try:
    lg.setLevel("BOGUS")
except ValueError as e:
    print("log_badlevel", str(e))

buf = io.StringIO()
h = logging.StreamHandler(buf)
h.setFormatter(logging.Formatter("%(levelname)-8s|%(levelno)d|%(name)s|%(message)s|%%"))
lg.addHandler(h)
lg.info("value=%d", 42)
lg.debug("dbg %s %d", "x", 7)
print("log_fmt", repr(buf.getvalue()))
h.setLevel(logging.ERROR)
lg.info("hidden %d", 1)
lg.error("shown %d", 2)
print("log_handler_level", repr(buf.getvalue()))
print("log_has", lg.hasHandlers(), logging.getLogger("completion.other").hasHandlers())
lg.removeHandler(h)
print("log_has2", lg.hasHandlers())

pbuf = io.StringIO()
ph = logging.StreamHandler(pbuf)
ph.setFormatter(logging.Formatter("%(name)s|%(levelname)s|%(message)s"))
parent = logging.getLogger("completion.pkg")
parent.handlers = []
parent.propagate = False
parent.addHandler(ph)
parent.setLevel(logging.INFO)
child = logging.getLogger("completion.pkg.sub")
child.handlers = []
child.propagate = True
child.setLevel(logging.NOTSET)
print("log_eff", child.getEffectiveLevel())
child.info("child %d", 5)
child.debug("hidden")
print("log_prop", repr(pbuf.getvalue()))
print("log_child", child.getChild("leaf").name)

lbuf = io.StringIO()
lh = logging.StreamHandler(lbuf)
lh.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
exlog = logging.getLogger("completion.exc")
exlog.handlers = []
exlog.propagate = False
exlog.setLevel(logging.DEBUG)
exlog.addHandler(lh)
try:
    raise ValueError("boom")
except ValueError:
    exlog.exception("failed %s", 1)
s = lbuf.getvalue()
print("log_exc", s.startswith("ERROR:completion.exc:failed 1\n"),
      "Traceback (most recent call last):" in s, "ValueError: boom" in s,
      s.endswith("ValueError: boom\n"))
lbuf2 = io.StringIO()
lh2 = logging.StreamHandler(lbuf2)
lh2.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
exlog.handlers = [lh2]
exlog.exception("outside")
s2 = lbuf2.getvalue()
print("log_exc2", s2.startswith("ERROR:completion.exc:outside\n"),
      s2.endswith("NoneType: None\n"))

p = "/tmp/pa_stdlib_runtime_completion_log.txt"
try:
    os.remove(p)
except OSError:
    pass
f1 = logging.FileHandler(p, encoding="utf-8")
f1.setFormatter(logging.Formatter("%(message)s"))
flog = logging.getLogger("completion.file")
flog.handlers = []
flog.propagate = False
flog.setLevel(logging.DEBUG)
flog.addHandler(f1)
flog.info("one")
f1.close()
f2 = logging.FileHandler(p)
f2.setFormatter(logging.Formatter("%(message)s"))
flog.handlers = []
flog.addHandler(f2)
flog.info("two")
f2.close()
print("log_file", repr(open(p, "r").read()))
os.remove(p)
p2 = "/tmp/pa_stdlib_runtime_completion_delay.txt"
try:
    os.remove(p2)
except OSError:
    pass
fd = logging.FileHandler(p2, delay=True)
print("log_delay", os.path.exists(p2))
fd.setFormatter(logging.Formatter("%(message)s"))
flog.handlers = []
flog.addHandler(fd)
flog.info("later")
fd.close()
print("log_delay2", os.path.exists(p2), repr(open(p2, "r").read()))
os.remove(p2)

nh = logging.NullHandler()
nlog = logging.getLogger("completion.null")
nlog.handlers = [nh]
nlog.propagate = False
nlog.setLevel(logging.DEBUG)
nlog.info("nothing")
print("log_null", 1)

b1 = io.StringIO()
logging.basicConfig(level="INFO", stream=b1, format="%(levelname)s>%(message)s")
logging.info("bc %d", 3)
print("log_bc1", repr(b1.getvalue()))
b2 = io.StringIO()
logging.basicConfig(level="DEBUG", stream=b2, force=True,
                    format="%(levelname)s=%(message)s")
logging.debug("forced %s", "yes")
print("log_bc2", repr(b2.getvalue()))
print("log_bc3", repr(b1.getvalue()))

logging.disable(logging.ERROR)
rlog = logging.getLogger("root")
print("log_disable", rlog.isEnabledFor(logging.ERROR),
      rlog.isEnabledFor(logging.CRITICAL))
logging.disable(logging.NOTSET)
print("log_enable", rlog.isEnabledFor(logging.ERROR))
logging.shutdown()

# ── traceback ────────────────────────────────────────────────────────────
print("tb_list", traceback.format_list([("a.py", 3, "fn", "x = 1")]))
print("tb_list2", traceback.format_list([("a.py", 3, "fn", "")]))
print("tb_only", traceback.format_exception_only(ValueError("x")))
print("tb_only2", traceback.format_exception_only(ValueError, ValueError("y")))
print("tb_only_none", traceback.format_exception_only(None))
print("tb_exc_val", traceback.format_exception(ValueError("z")))
print("tb_exc_none", traceback.format_exception(None))
print("tb_exc_old", traceback.format_exception(ValueError, ValueError("w"), None))


def _tb_f():
    raise ValueError("x")


def _tb_g():
    _tb_f()


try:
    _tb_g()
except ValueError as e:
    t, v, tb = sys.exc_info()
    ex1 = traceback.extract_tb(tb, limit=1)
    ex2 = traceback.extract_tb(tb, limit=-1)
    print("tb_extract", len(ex1), ex1[0][2], len(ex2), ex2[0][2],
          len(traceback.extract_tb(tb, limit=0)))
    ftb = traceback.format_tb(tb, limit=1)
    print("tb_tb", len(ftb), "File" in ftb[0])
    fe1 = traceback.format_exception(e, limit=1)
    print("tb_fe", len(fe1), fe1[0] == "Traceback (most recent call last):\n",
          "ValueError: x" in fe1[len(fe1) - 1])
    print("tb_fe0", traceback.format_exception(e, limit=0))
    print("tb_exc0", repr(traceback.format_exc(limit=0)))
    se = traceback.format_exc(limit=1)
    print("tb_exc1", se.startswith("Traceback (most recent call last):\n"),
          "ValueError: x" in se)
    ptb_buf = io.StringIO()
    traceback.print_tb(tb, limit=1, file=ptb_buf)
    print("tb_ptb", "File" in ptb_buf.getvalue(),
          ptb_buf.getvalue().count("File") == 1)
    pe_buf = io.StringIO()
    traceback.print_exception(e, file=pe_buf)
    print("tb_pe", "Traceback (most recent call last):" in pe_buf.getvalue(),
          "ValueError: x" in pe_buf.getvalue())
    pxc_buf = io.StringIO()
    traceback.print_exc(file=pxc_buf)
    print("tb_pxc", "Traceback (most recent call last):" in pxc_buf.getvalue(),
          "ValueError: x" in pxc_buf.getvalue())
    print("tb_clear", traceback.clear_frames(tb))
print("tb_out", repr(traceback.format_exc()))

# ── threading ────────────────────────────────────────────────────────────
l = threading.Lock()
print("th_lock", l.locked(), l.acquire(False), l.locked(), l.acquire(False))
l.release()
print("th_lock2", l.locked(), l.acquire(True, 0.01))
l.release()
try:
    l.release()
except RuntimeError as e:
    print("th_rel", str(e))
try:
    l.acquire(False, 1.0)
except ValueError as e:
    print("th_to", str(e))
try:
    l.acquire(True, -2.0)
except ValueError as e:
    print("th_to2", str(e))

r = threading.RLock()
print("th_rl", r.acquire(), r.acquire())
r.release()
r.release()
try:
    r.release()
except RuntimeError as e:
    print("th_rl2", str(e))
with r:
    r.acquire()
    r.release()
    print("th_rl3", True)

ev = threading.Event()
print("th_ev", ev.is_set(), ev.wait(0.0), ev.wait(0.01))
ev.set()
print("th_ev2", ev.is_set(), ev.wait(0.0))
ev.clear()
print("th_ev3", ev.is_set())

c = threading.Condition()
c.acquire()
print("th_cond", c.wait(0.0), c.wait(0.01), c.wait_for(lambda: True, 0.01))


def _pred():
    return False


print("th_cond2", c.wait_for(_pred, 0.01))
c.notify()
c.notify_all()
c.release()
with c:
    print("th_cond3", True)

sem = threading.Semaphore(1)
print("th_sem", sem.acquire(False), sem.acquire(False), sem.acquire(True, 0.01))
sem.release()
print("th_sem2", sem.acquire(False))
sem.release()
try:
    threading.Semaphore(-1)
except ValueError as e:
    print("th_sem3", str(e))
bs = threading.BoundedSemaphore(1)
print("th_bs", bs.acquire(False), bs.acquire(False))
bs.release()
try:
    bs.release()
except ValueError as e:
    print("th_bs2", str(e))
with threading.Semaphore(1) as sx:
    print("th_sem4", sx is not None)

# ── queue ────────────────────────────────────────────────────────────────
q = queue.Queue(2)
q.put("a")
q.put("b")
try:
    q.put("c", True, -1.0)
except ValueError as e:
    print("q_v1", str(e))
try:
    q.get(True, -1.0)
except ValueError as e:
    print("q_v2", str(e))
try:
    q.put("c", False, 0.0)
except queue.Full:
    print("q_full")
print("q_get", q.get(False, 0.0))
q.shutdown()
print("q_drain", q.get())
try:
    q.get()
except queue.ShutDown:
    print("q_sd1")
try:
    q.put(1)
except queue.ShutDown:
    print("q_sd2")
try:
    queue.Queue().get(True, 0.01)
except queue.Empty:
    print("q_empty")
try:
    queue.Queue().get(False)
except queue.Empty:
    print("q_empty2")

q2 = queue.Queue()
q2.put(1)
q2.put(2)
q2.put(3)
q2.shutdown(True)
print("q_drained", q2.qsize(), q2.empty())
q2.join()
print("q_joined")
try:
    q2.task_done()
except ValueError as e:
    print("q_td", str(e))

q3 = queue.Queue(1)
q3.put(1)
try:
    q3.put(2, True, 0.01)
except queue.Full:
    print("q_full2")
try:
    queue.Queue(1).put(1, False, 0.0)
    print("q_put_nonblock_ok")
except Exception:
    print("q_never")

sq = queue.SimpleQueue()
try:
    sq.get(False)
except queue.Empty:
    print("sq_empty")
try:
    sq.get(True, 0.01)
except queue.Empty:
    print("sq_to")
try:
    sq.get(True, -2.0)
except ValueError as e:
    print("sq_v", str(e))
for i in range(100):
    sq.put(i)
v = 0
for i in range(100):
    v = sq.get_nowait()
print("sq_drained", sq.empty(), sq.qsize(), v)

lq = queue.LifoQueue()
lq.put(1)
lq.put(2)
lq.shutdown(True)
print("q_lifo", lq.qsize())
try:
    lq.get()
except queue.ShutDown:
    print("q_lifo_sd")
pq = queue.PriorityQueue()
pq.put(3)
pq.put(1)
pq.put(2)
print("q_pq", pq.get(), pq.get(), pq.get())
pq.shutdown()
try:
    pq.put(4)
except queue.ShutDown:
    print("q_pq_sd")

# ── weakref ──────────────────────────────────────────────────────────────
class Box:
    pass


a = Box()
b = Box()
c = Box()
ws = weakref.WeakSet([a, b])
print("wr_ws", len(ws), a in ws, c in ws)
ws.add(c)
ws.discard(b)
ws.update([b])
print("wr_ws2", len(ws), b in ws)
w2 = weakref.WeakSet([a])
print("wr_ops", len(ws.union(w2)), len(ws.intersection(w2)),
      len(ws.difference(w2)), len(ws.symmetric_difference(w2)))
print("wr_ops2", len(w2.union([b])), len(w2.intersection([a, b])),
      len(w2.symmetric_difference([a, b])))
print("wr_pred", w2.issubset(ws), ws.issuperset(w2),
      w2.isdisjoint(weakref.WeakSet()), ws.isdisjoint([b]))
ws2 = weakref.WeakSet([a, b])
ws2.difference_update([b])
print("wr_du", len(ws2), a in ws2)
ws2.intersection_update([a, c])
print("wr_iu", len(ws2), a in ws2)
ws2.symmetric_difference_update([a, c])
print("wr_su", len(ws2), c in ws2, a in ws2)
ws3 = weakref.WeakSet([a])
cp = ws3.copy()
cp.add(b)
print("wr_copy", len(ws3), len(cp))
popped = weakref.WeakSet([a]).pop()
print("wr_pop", popped is a)
try:
    weakref.WeakSet().pop()
except KeyError:
    print("wr_pop_empty")
try:
    weakref.WeakSet().remove(a)
except KeyError:
    print("wr_remove_missing")

d = weakref.WeakValueDictionary()
d["a"] = a
d["b"] = b
print("wr_wvd", len(d), d["a"] is a, d.get("zz") is None, d.get("zz", 5))
print("wr_wvd_keys", sorted(list(d.keys())), sorted(list(d)))
print("wr_wvd_pop", d.pop("a") is a, len(d), d.pop("zz", 9))
try:
    d.pop("zz")
except KeyError:
    print("wr_wvd_missing")
print("wr_wvd_sd", d.setdefault("b", a) is b, len(d))
print("wr_wvd_sd2", d.setdefault("c", c) is c, len(d))
d.update({"a": a})
print("wr_wvd_upd", len(d))
cp2 = d.copy()
print("wr_wvd_copy", len(cp2), cp2["a"] is a)
it = d.popitem()
print("wr_wvd_popitem", it[0] in ("a", "b", "c"), len(d))
d.clear()
print("wr_wvd_clear", len(d))

kd = weakref.WeakKeyDictionary()
kd[a] = 1
kd[b] = 2
print("wr_wkd", len(kd), kd[a], kd.get(b), kd.get(c, 7), a in kd)
print("wr_wkd_vals", sorted(list(kd.values())))
print("wr_wkd_pop", kd.pop(a), len(kd))
print("wr_wkd_sd", kd.setdefault(b, 9), kd.setdefault(c, 3), len(kd))
kdc = kd.copy()
print("wr_wkd_copy", len(kdc), kdc[b])
kd.update({a: 5})
print("wr_wkd_upd", len(kd), kd[a])
it2 = kd.popitem()
print("wr_wkd_popitem", it2[1] in (2, 3, 5), len(kd))
kd.clear()
print("wr_wkd_clear", len(kd))


def _wkd_cleanup():
    x = Box()
    y = Box()
    kd2 = weakref.WeakKeyDictionary()
    kd2[x] = 10
    kd2[y] = 20
    del x
    return len(kd2), sorted(list(kd2.values()))


print("wr_wkd_clean", _wkd_cleanup())


def _wvd_cleanup():
    x = Box()
    y = Box()
    d2 = weakref.WeakValueDictionary()
    d2[1] = x
    d2[2] = y
    del x
    return len(d2), d2[2] is y


print("wr_wvd_clean", _wvd_cleanup())

# ── contextlib ───────────────────────────────────────────────────────────
@contextlib.contextmanager
def _many(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int):
    print("cl_enter", a + h)
    yield a + b + c + d + e + f + g + h
    print("cl_exit", a + h)


with _many(1, 2, 3, 4, 5, 6, 7, 8) as v:
    print("cl_many", v)


class Ctx:
    tag: str
    suppress_it: bool

    def __init__(self, tag: str, suppress_it: bool = False) -> None:
        self.tag = tag
        self.suppress_it = suppress_it

    def __enter__(self) -> int:
        print("enter", self.tag)
        return 7

    def __exit__(self, et, ev, tb) -> bool:
        if et is None:
            print("exit", self.tag, "none")
        else:
            print("exit", self.tag, str(ev))
        return self.suppress_it


def _cb(x: int) -> None:
    print("cb", x)


def _cb2(a: int, b: str) -> None:
    print("cb2", a, b)


with contextlib.ExitStack() as st:
    v1 = st.enter_context(Ctx("a"))
    print("v1", v1)
    st.enter_context(Ctx("b"))
    st.callback(_cb, 5)
    st.callback(_cb2, 6, "x")
print("after stack")

with contextlib.ExitStack() as st:
    st.enter_context(Ctx("c"))
    st.enter_context(Ctx("d", True))
    st.enter_context(Ctx("e"))
    raise ValueError("boom")
print("after suppress")

st = contextlib.ExitStack()
st.enter_context(Ctx("f"))
st2 = st.pop_all()
st.close()
print("pop after close")
st2.close()
print("pop after st2 close")


def _exit_fn(et, ev, tb) -> bool:
    print("exit_fn", et is None)
    return False


with contextlib.ExitStack() as st:
    st.push(_exit_fn)
print("pushed")

with contextlib.ExitStack() as st:
    st.push(Ctx("g").__exit__)
    print("inside push method")
print("pushed method")


@contextlib.contextmanager
def _cleanup(log: list):
    try:
        yield 1
    finally:
        log.append("done")


log = []
try:
    with _cleanup(log):
        raise RuntimeError("bad")
except RuntimeError as e:
    print("caught", str(e))
print("log", log)
print("null", contextlib.nullcontext(9).__enter__())
with contextlib.suppress(ValueError):
    raise ValueError("ok")
print("suppress ok")


class Resource:
    closed: bool

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


res = Resource()
with contextlib.closing(res):
    print("cl_close", res.closed)
print("cl_close2", res.closed)

# ── functools ────────────────────────────────────────────────────────────
k1 = functools.cmp_to_key(lambda x, y: x - y)
k2 = functools.cmp_to_key(lambda x, y: y - x)
print("ft_asc", sorted([3, 1, 2], key=k1))
print("ft_desc", sorted([3, 1, 2], key=k2))
print("ft_both", sorted([2, 3, 1], key=k1), sorted([2, 3, 1], key=k2))
ka = k1(1)
kb = k1(2)
kc = k2(1)
kd = k2(2)
print("ft_cmp", ka < kb, ka > kb, ka <= kb, ka >= kb, ka == k1(1),
      ka != kb, kc < kd, kc > kd)
print("ft_str", sorted(["bbb", "a", "cc"],
                       key=functools.cmp_to_key(lambda s, t: len(s) - len(t))))
print("ft_dup", sorted([5, 2, 5, 1, 2], key=k1))


def _inc(x):
    return x + 1


w = functools.update_wrapper(_inc, _inc)
print("ft_wrap", w(41), functools.WRAPPER_ASSIGNMENTS[0],
      functools.WRAPPER_UPDATES[0], len(functools.WRAPPER_ASSIGNMENTS))


@functools.cache
def _cached(x: int) -> int:
    return x * 3


print("ft_cache", _cached(4))

# ── copy ─────────────────────────────────────────────────────────────────
xs = [1, 2, [3, 4]]
ys = copy.deepcopy(xs)
print("cp_deep", ys == xs, ys is xs, ys[2] is xs[2])
cs = {1, 2, 3}
css = copy.deepcopy(cs)
print("cp_set", sorted(list(css)), css is cs)
css.add(4)
print("cp_set2", sorted(list(cs)), sorted(list(css)))
ct = (1, 2, "a")
print("cp_tuple", copy.deepcopy(ct) is ct)
ct2 = (1, [2, 3])
cd2 = copy.deepcopy(ct2)
print("cp_tuple2", cd2 is ct2, cd2[1] is ct2[1], cd2[1] == ct2[1])
cd = {"a": [1, 2]}
cd["b"] = {"c": 3}
cdd = copy.deepcopy(cd)
print("cp_dict", cdd == cd, cdd is cd, cdd["a"] is cd["a"], cdd["b"] is cd["b"])
ca = [1]
shared = [ca, ca]
ds = copy.deepcopy(shared)
print("cp_shared", ds[0] is ds[1], ds[0] is ca)
cyc = [1]
cyc.append(cyc)
cyc2 = copy.deepcopy(cyc)
print("cp_cycle", cyc2 is cyc, cyc2[0], cyc2[1] is cyc2)
cst = {(1, 2), (3, 4)}
cst2 = copy.deepcopy(cst)
print("cp_settuple", sorted(list(cst2)), cst2 is cst)
sl = copy.copy(xs)
print("cp_shallow", sl is xs, sl[2] is xs[2])
print("cp_shallow2", copy.copy(cs) is cs, copy.deepcopy(5), copy.copy("x"))

# ── dataclasses ──────────────────────────────────────────────────────────
@dataclass
class Item:
    name: str
    qty: int = 2


item_dc = Item("a")
print("dc_basic", item_dc, item_dc == Item("a"), item_dc.qty,
      dataclasses.MISSING is not None, dataclasses.KW_ONLY is not None)
dit = dataclasses.asdict(item_dc)
print("dc_asdict", sorted(list(dit.keys())), dit["name"], dit["qty"])

# ── enum ─────────────────────────────────────────────────────────────────
@unique
class Color(Enum):
    RED = 1
    GREEN = 2


class Code(IntEnum):
    OK = 200
    ERR = 500


print("en_color", Color.RED.name, Color.RED.value, Color(2).name, len(list(Color)))
print("en_int", Code.OK == 200, Code.ERR > 400)

# ── typing ───────────────────────────────────────────────────────────────
print("ty_cast", typing.cast(int, 5), typing.TYPE_CHECKING)
print("ty_names", str(Annotated) != "", str(Self) != "",
      str(LiteralString) != "", str(TypeGuard) != "", str(TypeIs) != "",
      str(AbstractSet) != "", str(MutableSet) != "",
      str(ContextManager) != "", str(AsyncContextManager) != "",
      str(MappingView) != "", str(ByteString) != "")
T = typing.TypeVar("T", bound=int, covariant=True)
print("ty_tv", str(T) != "")
P = typing.ParamSpec("P")
Ts = typing.TypeVarTuple("Ts")
print("ty_params", str(P) != "", str(Ts) != "")
UserId = typing.NewType("UserId", int)
Name = typing.NewType("Name", str)
print("ty_newtype", UserId(5), Name("abc"))


@dataclass_transform()
def _deco() -> int:
    return 3


@dataclass_transform(eq_default=True)
def _deco2() -> int:
    return 4


@typing.override
def _old() -> int:
    return 7


print("ty_dec", _deco(), _deco2(), _old())
print("ty_ov", get_overloads(_old), clear_overloads() is None)
print("ty_at", typing.assert_type(3, int))
try:
    typing.assert_never(1)
except AssertionError as e:
    print("ty_never", str(e))
print("ty_alias", str(typing.TypeAliasType("X", int)) != "")

# ── abc ──────────────────────────────────────────────────────────────────
class Shape(ABC):
    @abstractmethod
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side


sq = Square(3)
print("abc_run", sq.area(), isinstance(sq, Shape),
      abc.get_cache_token() >= 0, abc.update_abstractmethods(Square) is Square)

# ── __future__ ───────────────────────────────────────────────────────────
print("fu_names", __future__.all_feature_names)
print("fu_check", "annotations" in __future__.all_feature_names,
      len(__future__.all_feature_names), __future__.annotations is not None)

# --- expect ---
# log_levels NOTICE 25 Level 35 Level NOPE
# log_map ['FATAL', 'INFO', 'NOTICE', 'WARN']
# log_set 10 True
# log_badlevel Unknown level: 'BOGUS'
# log_fmt 'INFO    |20|completion.log|value=42|%\nDEBUG   |10|completion.log|dbg x 7|%\n'
# log_handler_level 'INFO    |20|completion.log|value=42|%\nDEBUG   |10|completion.log|dbg x 7|%\nERROR   |40|completion.log|shown 2|%\n'
# log_has True False
# log_has2 False
# log_eff 20
# log_prop 'completion.pkg.sub|INFO|child 5\n'
# log_child completion.pkg.sub.leaf
# log_exc True True True True
# log_exc2 True True
# log_file 'one\ntwo\n'
# log_delay False
# log_delay2 True 'later\n'
# log_null 1
# log_bc1 'INFO>bc 3\n'
# log_bc2 'DEBUG=forced yes\n'
# log_bc3 'INFO>bc 3\n'
# log_disable False True
# log_enable True
# tb_list ['  File "a.py", line 3, in fn\n    x = 1\n']
# tb_list2 ['  File "a.py", line 3, in fn\n']
# tb_only ['ValueError: x\n']
# tb_only2 ['ValueError: y\n']
# tb_only_none ['NoneType: None\n']
# tb_exc_val ['ValueError: z\n']
# tb_exc_none ['NoneType: None\n']
# tb_exc_old ['ValueError: w\n']
# tb_extract 1 <module> 1 _tb_f 0
# tb_tb 1 True
# tb_fe 3 True True
# tb_fe0 ['ValueError: x\n']
# tb_exc0 'ValueError: x\n'
# tb_exc1 True True
# tb_ptb True True
# tb_pe True True
# tb_pxc True True
# tb_clear None
# tb_out 'NoneType: None\n'
# th_lock False True True False
# th_lock2 False True
# th_rel release unlocked lock
# th_to can't specify a timeout for a non-blocking call
# th_to2 timeout value must be a non-negative number
# th_rl True True
# th_rl2 cannot release un-acquired lock
# th_rl3 True
# th_ev False False False
# th_ev2 True True
# th_ev3 False
# th_cond False False True
# th_cond2 False
# th_cond3 True
# th_sem True False False
# th_sem2 True
# th_sem3 semaphore initial value must be >= 0
# th_bs True False
# th_bs2 Semaphore released too many times
# th_sem4 True
# q_v1 'timeout' must be a non-negative number
# q_v2 'timeout' must be a non-negative number
# q_full
# q_get a
# q_drain b
# q_sd1
# q_sd2
# q_empty
# q_empty2
# q_drained 0 True
# q_joined
# q_td task_done() called too many times
# q_full2
# q_put_nonblock_ok
# sq_empty
# sq_to
# sq_v 'timeout' must be a non-negative number
# sq_drained True 0 99
# q_lifo 0
# q_lifo_sd
# q_pq 1 2 3
# q_pq_sd
# wr_ws 2 True False
# wr_ws2 3 True
# wr_ops 3 1 2 2
# wr_ops2 2 1 1
# wr_pred True True True False
# wr_du 1 True
# wr_iu 1 True
# wr_su 1 True False
# wr_copy 1 2
# wr_pop True
# wr_pop_empty
# wr_remove_missing
# wr_wvd 2 True True 5
# wr_wvd_keys ['a', 'b'] ['a', 'b']
# wr_wvd_pop True 1 9
# wr_wvd_missing
# wr_wvd_sd True 1
# wr_wvd_sd2 True 2
# wr_wvd_upd 3
# wr_wvd_copy 3 True
# wr_wvd_popitem True 2
# wr_wvd_clear 0
# wr_wkd 2 1 2 7 True
# wr_wkd_vals [1, 2]
# wr_wkd_pop 1 1
# wr_wkd_sd 2 3 2
# wr_wkd_copy 2 2
# wr_wkd_upd 3 5
# wr_wkd_popitem True 2
# wr_wkd_clear 0
# wr_wkd_clean (1, [20])
# wr_wvd_clean (1, True)
# cl_enter 9
# cl_many 36
# cl_exit 9
# enter a
# v1 7
# enter b
# cb2 6 x
# cb 5
# exit b none
# exit a none
# after stack
# enter c
# enter d
# enter e
# exit e boom
# exit d boom
# exit c none
# after suppress
# enter f
# pop after close
# exit f none
# pop after st2 close
# exit_fn True
# pushed
# inside push method
# exit g none
# pushed method
# caught bad
# log ['done']
# null 9
# suppress ok
# cl_close False
# cl_close2 True
# ft_asc [1, 2, 3]
# ft_desc [3, 2, 1]
# ft_both [1, 2, 3] [3, 2, 1]
# ft_cmp True False True False True True False True
# ft_str ['a', 'cc', 'bbb']
# ft_dup [1, 2, 2, 5, 5]
# ft_wrap 42 __module__ __dict__ 6
# ft_cache 12
# cp_deep True False False
# cp_set [1, 2, 3] False
# cp_set2 [1, 2, 3] [1, 2, 3, 4]
# cp_tuple True
# cp_tuple2 False False True
# cp_dict True False False False
# cp_shared True False
# cp_cycle False 1 True
# cp_settuple [(1, 2), (3, 4)] False
# cp_shallow False True
# cp_shallow2 False 5 x
# dc_basic Item(name='a', qty=2) True 2 True True
# dc_asdict ['name', 'qty'] a 2
# en_color RED 1 GREEN 2
# en_int True True
# ty_cast 5 False
# ty_names True True True True True True True True True True True
# ty_tv True
# ty_params True True
# ty_newtype 5 abc
# ty_dec 3 4 7
# ty_ov [] True
# ty_at 3
# ty_never Expected code to be unreachable, but got: 1
# ty_alias True
# abc_run 9 True True True
# fu_names ['nested_scopes', 'generators', 'division', 'absolute_import', 'with_statement', 'print_function', 'unicode_literals', 'barry_as_FLUFL', 'generator_stop', 'annotations']
# fu_check True 10 True

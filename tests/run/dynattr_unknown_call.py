# P5 收尾（dynattr）：unknown 接收者的 obj.m(...) 在静态方法表失配后的
# 「取属性 → 调用可调用值」派发（实例 dict / __getattr__ / __getattribute__）。
#
# 旧实现：pa_dyn_resolve_site 在名字表失配后直接抛 AttributeError —— 即使
# 实例 dict 里挂着一个绑定方法、或 __getattr__ 会返回可调用值。
# 现在：取到「堆闭包」形态的可调用值就用站点 argc 生成的适配器调用（站点
# 统一约定传 self，适配器丢掉它再转给绑定好的闭包）；取到非可调用值报
# 清晰 TypeError（CPython 也是 TypeError）。
from typing import Any, Callable


class DictCaller:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _mul(self, n: int) -> int:
        return self.base * n


d = DictCaller(3)
# 实例 dict 里挂绑定方法（跨模块一样的堆闭包形态）
setattr(d, "mul", d._mul)
x: Any = d
print(x.mul(14))


class Hooked:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def _add(self, n: int) -> int:
        return self.base + n

    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._add


h = Hooked(10)
y: Any = h
print(y.plus(5))
z: Any = h
print(z.other(1))


class AnyHook:
    def __getattr__(self, name: str) -> Any:
        return self._twice

    def _twice(self, a: int, b: int) -> int:
        return (a + b) * 2


q: Any = AnyHook()
print(q.combine(1, 2))


class Zero:
    def __getattr__(self, name: str) -> Any:
        return self.relay

    def relay(self) -> int:
        return 7


w: Any = Zero()
print(w.go())


class Impl:
    def fixed(self) -> int:
        return 9


impl = Impl()


class ViaGetattribute:
    def __getattribute__(self, name: str) -> Any:
        return impl.fixed


g: Any = ViaGetattribute()
print(g.whatever())


class NotCallable:
    def __getattr__(self, name: str) -> int:
        return 1


n: Any = NotCallable()
try:
    n.boom()
except TypeError:
    print("not-callable")


# 实例 dict 里的非可调用值：同样清晰 TypeError，不把整数当代码指针调。
setattr(d, "num", 5)
m: Any = d
try:
    m.num()
except TypeError:
    print("dict-not-callable")


class Mixed:
    def _mix(self, a: float) -> float:
        return a + 0.5

    def __getattr__(self, name: str) -> Callable[[float], float]:
        return self._mix


mx: Any = Mixed()
# int 实参传给 float 形参：被调侧做 int→float（与静态派发口径一致）
print(mx.blend(2))
print(mx.blend(2.25))
# --- expect ---
# 42
# 15
# 11
# 6
# 7
# 9
# not-callable
# dict-not-callable
# 2.5
# 2.75

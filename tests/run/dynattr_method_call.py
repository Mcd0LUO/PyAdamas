# P5（dynattr 收尾）：方法调用点派发（CPython 语义）。
#
# obj.m(...) 静态方法表里没有 m 时，CPython 是「取属性 → 调用取到的值」：
# 实例 dict 优先，未命中走 __getattr__/__getattribute__。P3 的缺口是直接报
# 「object has no method」，__getattr__ 在调用点完全没参与。
from typing import Any


def answer() -> int:
    return 7


class Proxy:
    def __init__(self) -> None:
        self.base: int = 1

    def _impl(self, n: int) -> int:
        return self.base + n

    # 返回可调用对象：注解给出被调值的签名，调用点按它绑定实参/取返回类型
    def __getattr__(self, name: str) -> Callable[[int], int]:
        return self._impl


p = Proxy()
print(p.compute(41))


class Calc:
    def __getattr__(self, name: str) -> Any:
        return self._add

    def _add(self, a: int, b: int) -> int:
        return a + b


c = Calc()
# Any 返回：实参按机器字转发（静态类型无从得知形参）
print(c.total(20, 22))


class Holder:
    def __getattr__(self, name: str) -> Any:
        return answer


h = Holder()
print(h.get())


class Dyn:
    def __getattr__(self, name: str) -> Any:
        return 0


d = Dyn()
# 实例 dict 里挂了可调用对象：方法调用点同样 dict 优先
setattr(d, "run", answer)
print(d.run())


class Hooked:
    def __getattribute__(self, name: str) -> Any:
        if name == "size":
            return answer
        return 0


hh = Hooked()
# __getattribute__ 覆盖所有读：调用点取到的也是它返回的值
print(hh.size())
# --- expect ---
# 42
# 42
# 7
# 7
# 7

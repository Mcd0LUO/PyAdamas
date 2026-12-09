# P6 ②（dynattr 收尾）：unknown 接收者 obj.m(...) 在名字表失配、转发到
# 实例 dict / __getattr__ 取到的可调用值时，运行期检查实参数与目标签名。
#
# 旧行为：直接把调用实参按位置塞进目标闭包 —— 少实参让被调读错寄存器
# （垃圾值/崩溃），多实参被静默忽略，都是静默错值。CPython 对参数个数与
# 签名不符一律抛 TypeError（"xxx() missing 1 required positional argument"
# / "xxx() takes N positional arguments but M were given"）。
from typing import Any


def make_adder(init: int):
    def add2(a: int, b: int) -> int:
        return init + a + b
    return add2


class Box:
    def __init__(self) -> None:
        pass


b = Box()
setattr(b, "cb", make_adder(3))
x: Any = b
# 正确 arity：正常转发
print(x.cb(1, 2))
# 少一个实参：TypeError（旧实现静默算错值）
try:
    print(x.cb(1))
except TypeError:
    print("too-few")
# 多一个实参：TypeError
try:
    print(x.cb(1, 2, 3))
except TypeError:
    print("too-many")


class Hooked:
    def __getattr__(self, name: str) -> Any:
        return self._combine

    def _combine(self, a: int, b: int) -> int:
        return a * b


h: Any = Hooked()
print(h.go(6, 7))
try:
    print(h.go(6))
except TypeError:
    print("bound-too-few")


class Zero:
    def __getattr__(self, name: str) -> Any:
        return self._seven

    def _seven(self) -> int:
        return 7


z: Any = Zero()
print(z.any_name())
# --- expect ---
# 6
# too-few
# too-many
# 42
# bound-too-few
# 7

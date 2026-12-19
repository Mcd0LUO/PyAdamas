# P6 ①（dynattr 收尾）：内建 getattr() 的属性名是运行期值时，命中**方法**
# 返回绑定方法值（CPython 语义），而不是旧的 AttributeError。
#
# 旧行为：pa_dyn_get_attr_or/_need 的属性链只认实例 dict / 静态字段 /
# __getattr__，方法名 find_entry 命中也不返回 —— getattr(obj, "m") 抛
# AttributeError（同一属性的 hasattr 却是 True，自相矛盾）。
# 现在：运行期把「方法实现 + 绑好的 self」构造成闭包值返回；持有、传参、
# 调用都按普通函数值处理（self 由运行期插回第 0 个实参）。
from typing import Any, Callable


class Counter:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def add(self, n: int) -> int:
        return self.base + n

    def zero(self) -> int:
        return self.base

    def scale(self, x: float) -> float:
        return x * 1.5


c = Counter(10)
k_add = "add"
k_zero = "zero"
k_scale = "scale"
# 绑定 self：同一类、不同实例取到的方法值各自绑定自己的接收者
f_add = getattr(c, k_add)
print(f_add(5))
print(f_add(-3))
d = Counter(100)
g_add = getattr(d, k_add)
print(g_add(5), f_add(5))
# 零参方法
f_zero = getattr(c, k_zero)
print(f_zero())
# float 形参/返回：与动态方法调用同一套装箱/解盒
f_scale = getattr(c, k_scale)
print(f_scale(2.0))
# 带缺省值的形式：方法命中时返回方法值而不是缺省值
print(getattr(c, k_add, None)(1))
# hasattr 与 getattr 一致
print(hasattr(c, k_add))
# unknown 接收者的属性读走同一条链，同样返回绑定方法值
x: Any = c
h = x.add
print(h(2))
# 赋给静态签名的 Callable 变量：调用点按真实 ABI 传参/收返回值，
# 运行期跳板按「形参里哪些是 float」适配（裸 double ↔ unknown 域装箱）。
add_ref: Callable[[int], int] = f_add
print(add_ref(4))
scale_ref: Callable[[float], float] = f_scale
print(scale_ref(2.0))
# --- expect ---
# 15
# 7
# 105 15
# 10
# 3.0
# 11
# True
# 12
# 14
# 3.0

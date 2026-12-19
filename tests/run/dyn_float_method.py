# 0.878（M3）：动态方法调用支持 float 形参/返回（动态入口包装器）。
# 包装器按真实 ABI 解盒/装箱：boxed float、int→float 自动转换、float 返回装箱。
class F:
    def scale(self, a: float) -> float:
        return a * 2.0

    def addf(self, a: int, b: float) -> float:
        return float(a) + b

    def mix2(self, a: float, b: float) -> float:
        return a + b


def call_scale(x: Any, v: float) -> float:
    return x.scale(v)


def call_scale_int(x: Any, v: int) -> float:
    return x.scale(v)


def call_add(x: Any, a: int, b: float) -> float:
    return x.addf(a, b)


def call_mix(x: Any, a: float, b: float) -> float:
    return x.mix2(a, b)


print(call_scale(F(), 2.5))
print(call_scale_int(F(), 2))      # int → float 自动转换
print(call_add(F(), 1, 2.5))
print(call_mix(F(), 1.25, 2.75))

# 参数过多（统一约定只有 6 个整型寄存器）→ 运行期 TypeError。
class Big:
    def f(self, a: int, b: int, c: int, d: int, e: int, g: int) -> int:
        return a


def call_big(x: Any) -> int:
    return x.f(1, 2, 3, 4, 5, 6)


try:
    call_big(Big())
except TypeError:
    print("big-type-error")

# --- expect ---
# 5.0
# 4.0
# 3.5
# 4.0
# big-type-error

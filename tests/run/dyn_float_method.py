# 0.878 (M3): dynamic method calls support float parameters/returns (dynamic entry wrapper).
# The wrapper unboxes/boxes by real ABI: boxed float, automatic int->float conversion, boxed float return.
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
print(call_scale_int(F(), 2))      # Automatic int -> float conversion
print(call_add(F(), 1, 2.5))
print(call_mix(F(), 1.25, 2.75))

# Too many arguments (unified contract has only 6 integer registers) -> runtime TypeError.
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

from typing import Any, Callable

def take_float(xs: list[float]) -> int:
    xs[0] = xs[0] + 0.5
    return int(xs[0])

def take_int(xs: list[int]) -> int:
    xs.append(2)
    return len(xs)

def take_str(names: list[str]) -> int:
    return len(names)

def via_list(f: Any) -> int:
    xs: list[int] = [1]
    return f(xs)

def via_str(f: Any) -> int:
    names: list[str] = ["a", "b"]
    return f(names)

def typed(f: Callable[[list[float]], int]) -> int:
    xs: list[int] = [1]
    return f(xs)

class Box:
    def float_sum(self, xs: list[float]) -> int:
        xs[0] = xs[0] + 0.5
        return int(xs[0])

    def count(self, xs: list[int]) -> int:
        return len(xs)

def via_method(obj: Any) -> int:
    xs: list[int] = [1]
    return obj.float_sum(xs)

def via_method_same(obj: Any) -> int:
    xs: list[int] = [1, 2]
    return obj.count(xs)

class Defaulted:
    def count(self, names: list[str] = ["a"]) -> int:
        return len(names)

def insert_seven(xs: list[int]) -> None:
    xs.insert(0, 7)

# 静态直调与 Callable 路径仍会做 list[int] -> list[float] 转换。
print(take_float([1]))
print(typed(take_float))
# 同表示 list 经 unknown 函数值/动态方法继续共享。
print(via_list(take_int))
print(via_str(take_str))
print(via_method_same(Box()))
print(Defaulted().count())
# 未定型空表及其后的混合种类仍可与 list[int] 参数共享。
empty = []
insert_seven(empty)
insert_seven(empty)
print(empty)
# 无签名调用不做转换：目标函数入口按静态参数校验运行期表示。
try:
    print(via_list(take_float))
    print("unexpected-fn-float")
except TypeError:
    print("blocked-fn-float")
try:
    print(via_str(take_int))
    print("unexpected-fn-int")
except TypeError:
    print("blocked-fn-int")
try:
    print(via_method(Box()))
    print("unexpected-method-float")
except TypeError:
    print("blocked-method-float")

# --- expect ---
# 1
# 1
# 2
# 2
# 2
# 1
# [7, 7]
# blocked-fn-float
# blocked-fn-int
# blocked-method-float

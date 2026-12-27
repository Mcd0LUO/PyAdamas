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

# Static direct calls and Callable paths still convert list[int] -> list[float].
print(take_float([1]))
print(typed(take_float))
# Same-representation lists keep sharing through unknown function values / dynamic methods.
print(via_list(take_int))
print(via_str(take_str))
print(via_method_same(Box()))
print(Defaulted().count())
# Untyped empty lists and later mixed kinds still share with list[int] parameters.
empty = []
insert_seven(empty)
insert_seven(empty)
print(empty)
# Calls without a signature do not convert: the callee's entry checks the runtime representation against static parameters.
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

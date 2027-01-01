# Round-2 audit 02: CPython runtime semantics for typechecker inference edges.
# Read-only semantics probe; does not import or build PyAdamas.
import ast
import sys

print("python:", sys.version.split()[0])

# --- i64 minimum literal AST shape ---
src = "x: i64 = -9223372036854775808\n"
ann = ast.parse(src).body[0]
print("negative literal AST:", ast.dump(ann.value))
val = ast.literal_eval(ann.value)
print("literal_eval:", val, "is -2^63:", val == -(2 ** 63))

# --- dict.get/pop/setdefault ---
d = {"a": 1}
print("get missing:", repr(d.get("z")), type(d.get("z")).__name__)
print("get default:", repr(d.get("z", "s")))
print("get existing:", repr(d.get("a", "s")))
print("pop missing default:", repr(d.pop("z", 0)))
d2 = {"a": 1}
print("setdefault missing None:", repr(d2.setdefault("z", None)), "dict:", d2)
d3 = {"z": 5}
print("setdefault existing keeps value:", repr(d3.setdefault("z", None)))

# --- numeric builtins ---
print("sum heterogeneous tuple:", repr(sum((1, 2.0))), type(sum((1, 2.0))).__name__)
print("sum float start:", repr(sum([1, 2], 0.5)), type(sum([1, 2], 0.5)).__name__)
print("sum empty:", repr(sum([])), type(sum([])).__name__)
print("divmod float:", divmod(1.5, 0.5))
print("round float no ndigits:", repr(round(1.5)), type(round(1.5)).__name__)
print("round float ndigits=None:", repr(round(1.5, None)), type(round(1.5, None)).__name__)
print("round float ndigits=0:", repr(round(1.5, 0)), type(round(1.5, 0)).__name__)
print("round int ndigits=2:", repr(round(1234, 2)), type(round(1234, 2)).__name__)
print("pow float exp:", repr(pow(2, 0.5)), type(pow(2, 0.5)).__name__)
print("pow negative int exp:", repr(pow(2, -1)), type(pow(2, -1)).__name__)
print("pow three-arg int:", pow(2, 3, 5))

# --- **dict duplicate binding / missing required at runtime ---
def f(a, b=1):
    return a, b

try:
    f(a=1, **{"a": 2})
except TypeError as e:
    print("duplicate via ** TypeError:", e)

try:
    f(**{})
except TypeError as e:
    print("missing via empty ** TypeError:", e)

# --- nonlocal is static across the whole function (read before write) ---
def outer():
    n = 1
    def inner():
        return n
    return inner

print("closure read before any write:", outer()())

# CPython oracle for P2-08 math.isclose scalar kernel.
import math

print(math.isclose(1.0, 1.0))
print(math.isclose(1.0, 1.0 + 1e-10))
print(math.isclose(1.0, 1.1, rel_tol=0.2))
print(math.isclose(1.0, 1.1, rel_tol=0.05))
print(math.isclose(0.0, 1e-10, abs_tol=1e-9))
print(math.isclose(0.0, 1e-8, abs_tol=1e-9))
print(math.isclose(float("inf"), float("inf")))
print(math.isclose(float("inf"), float("-inf")))
print(math.isclose(float("inf"), 1e308))
print(math.isclose(float("nan"), float("nan")))
print(math.isclose(float("nan"), 1.0))
try:
    print(math.isclose(1.0, 1.0, rel_tol=-1.0))
except ValueError as e:
    print("err", str(e))
try:
    print(math.isclose(1.0, 1.0, abs_tol=-0.1))
except ValueError as e:
    print("err", str(e))

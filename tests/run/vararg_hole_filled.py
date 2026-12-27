# Type hole in *args bare container annotation: call-site arguments should fill it with a concrete element type.
#
# Background (old docs, removed, section 10.6): `def f(*xs: list)` has vararg_ty `list[fresh_hole]`,
# but the call.cpp vararg branch only did assignable and never filled the hole,
# so the *args form always stayed `func(*list[unknown])`. stdlib/heapq.py's
# `def merge(*iterables: list)` has exactly this shape.
#
# Fix follows ordinary parameters: after filling, heterogeneous arguments keep the structure per same_degradable_shell
# (list[int] + list[str] -> list[unknown]); inconsistent shells fall back to bare unknown.
#
# Comparison: python3 tests/run/vararg_hole_filled.py matches byte-for-byte.


def sum_all(*xs: list) -> int:
    total = 0
    for one in xs:
        for v in one:
            total = total + v
    return total


a: list[int] = [1, 2, 3]
b: list[int] = [4, 5]
print(sum_all(a, b))


# Multiple types: after filling, degradation must keep the container shell (list[unknown]), neither erroring nor dropping to bare unknown.
def count_all(*xs: list) -> int:
    return len(xs)


nums: list[int] = [1, 2]
words: list[str] = ['x']
print(count_all(nums, words))


# Scalar arguments: unknown can hold both containers and scalars.
def count_any(*xs) -> int:
    return len(xs)


print(count_any(1, 2, 3))

# --- expect ---
# 15
# 2
# 3

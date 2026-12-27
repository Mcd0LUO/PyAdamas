# Degradation of unannotated parameters under polymorphic container calls: must keep the container shell (list[unknown]),
# never degrade to bare unknown -- otherwise lowering cannot see it is a container and sorted()/for fail to compile.
#
# Background (old docs, removed, section 9.12): the polymorphic degradation branch in call.cpp used to write
# p.ty = t_unknown(), turning a parameter inferred from both list[int] and list[str] call sites into bare
# unknown. Lowering then reported "sorted() cannot iterate over 'unknown'" and a program that compiled before failed.
# The fix keeps the container shell and degrades only the element to unknown.
#
# But **inconsistent shells must fall back to bare unknown**: unknown is the dynamic channel and list[unknown] is a
# container ABI; the two are not interchangeable (tests/run/vt_isolate_runtime_guard.py's spawn_it(values) + spawn_it(7)
# segfaults without this predicate).
#
# Comparison: python3 tests/run/unannotated_poly_container.py matches byte-for-byte.


def sort_any(items) -> list:
    return sorted(items)


nums: list[int] = [3, 1, 2]
words: list[str] = ['c', 'a', 'b']
print(sort_any(nums))
print(sort_any(words))


def total_of(items) -> int:
    total = 0
    for x in items:
        total = total + x
    return total


a: list[int] = [1, 2, 3]
b: list[int] = [4, 5]
print(total_of(a))
print(total_of(b))


# Inconsistent shells (list then scalar) must still compile and run -- fall back to bare unknown.
def describe(v) -> str:
    if isinstance(v, list):
        return "list"
    return "scalar"


print(describe([1, 2]))
print(describe(7))

# --- expect ---
# [1, 2, 3]
# ['a', 'b', 'c']
# 6
# 9
# list
# scalar

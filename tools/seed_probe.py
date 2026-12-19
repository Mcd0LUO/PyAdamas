# Probe the seed separately: older compilers can crash on a skipped list operand.
def guard(dst: int, values: list[int]) -> bool:
    if dst >= 0 and values and values[0] == dst:
        return True
    return False


empty: list[int] = []
assert not guard(-1, empty)
assert not guard(1, empty)
assert guard(1, [1])
print("mixed short circuit: ok")

def relay(x: object) -> int:
    return x

def flag(x: object) -> bool:
    return x

def add(n: int) -> int:
    return n + 1

zero = next(iter([0]), None)
no = next(iter([False]), None)
values: list[int] = [3]
values[0] = zero
print(relay(zero), add(zero), values)
print(flag(no), flag(zero), flag(1))

# --- expect ---
# 0 1 [0]
# False False True

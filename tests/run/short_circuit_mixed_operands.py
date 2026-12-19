def matches(dst: int, xs: list[int]) -> bool:
    if dst >= 0 and xs and xs[0] == dst:
        return True
    return False


def fallback() -> bool:
    print("fallback")
    return True


def accepts(enabled: bool, xs: list[int]) -> bool:
    if enabled or xs or fallback():
        return True
    return False


empty: list[int] = []
print(matches(-1, empty), matches(-1, [1]))
print(matches(2, empty), matches(2, [2]), matches(2, [1]))
print(accepts(True, empty), accepts(False, [1]))
print(accepts(False, empty))
print(0 and [1] and 7, 9 or empty or 7)

# --- expect ---
# False False
# False True False
# True True
# fallback
# True
# 0 9

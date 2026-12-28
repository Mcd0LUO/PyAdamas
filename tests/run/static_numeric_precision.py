def compare(a: int, b: float) -> None:
    print(a == b, a != b, a < b, a <= b, a > b, a >= b)
    print(b == a, b != a, b < a, b <= a, b > a, b >= a)


def middle() -> float:
    print("once")
    return 9007199254740992.0


compare(9007199254740993, 9007199254740992.0)
compare(-9007199254740993, -9007199254740992.0)
compare(9223372036854775807, 9223372036854775808.0)
compare(-9223372036854775807 - 1, -9223372036854775808.0)
compare(0, -0.0)
compare(-1, -1.5)
compare(0, float("-inf"))
compare(0, float("nan"))
print(9007199254740991 < middle() < 9007199254740993)
print(9007199254740993 < middle() < 9007199254740994)

# --- expect ---
# False True False False True True
# False True True True False False
# False True True True False False
# False True False False True True
# False True True True False False
# False True False False True True
# True False False True False True
# True False False True False True
# True False False True False True
# True False False True False True
# False True False False True True
# False True True True False False
# False True False False True True
# False True True True False False
# False True False False False False
# False True False False False False
# once
# True
# once
# False

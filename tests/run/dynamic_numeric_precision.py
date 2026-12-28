def compare(a: object, b: object) -> None:
    print(a == b, a != b, a < b, a <= b, a > b, a >= b)


compare(9007199254740993, 9007199254740992.0)
compare(9007199254740992.0, 9007199254740993)
compare(-9007199254740993, -9007199254740992.0)
compare(9223372036854775807, 9223372036854775808.0)
compare(-9223372036854775807 - 1, -9223372036854775808.0)
compare(0, -0.0)
compare(-1, -1.5)
compare(1.25, 1)
compare(float("inf"), 9223372036854775807)
compare(0, float("-inf"))
compare(float("nan"), 0)
compare(0, float("nan"))
compare(float("nan"), float("nan"))

# --- expect ---
# False True False False True True
# False True True True False False
# False True True True False False
# False True True True False False
# True False False True False True
# True False False True False True
# False True False False True True
# False True False False True True
# False True False False True True
# False True False False True True
# False True False False False False
# False True False False False False
# False True False False False False

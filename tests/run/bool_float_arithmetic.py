# bool is an int subtype: mixed bool/float arithmetic converts bool to float.
def f(x: float) -> None:
    print(True + x)
    print(True - x)
    print(True * x)
    print(True / x)
    print(True // x)
    print(True % x)
    print(True ** x)
    print(False + x, False * x, False / x)
    print(x + True, x - True, x * True, x / True, x // True, x % True, x ** True)


f(2.0)
f(0.5)

# --- expect ---
# 3.0
# -1.0
# 2.0
# 0.5
# 0.0
# 1.0
# 1.0
# 2.0 0.0 0.0
# 3.0 1.0 2.0 2.0 2.0 0.0 2.0
# 1.5
# 0.5
# 0.5
# 2.0
# 2.0
# 0.0
# 1.0
# 0.5 0.0 0.0
# 1.5 -0.5 0.5 0.5 0.0 0.5 0.5
